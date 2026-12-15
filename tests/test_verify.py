import json
import random
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from deepdelve import __version__
from deepdelve.game import Game
from deepdelve.runlog import apply_action, daily_seed

from tools import verify_runs
from tools.verify_runs import build_boards, check_run, local_replayer

ROOT = Path(__file__).resolve().parent.parent


def play(seed, steps=300, daily_date=None):
    g = Game(seed, daily_date=daily_date)
    rng = random.Random(seed)
    for _ in range(steps):
        apply_action(g, rng.choice("hjklyubn..p"))
    return g


def record(g, name="Tester", version=__version__, **changes):
    rec = {"id": "r1", "name": name, "seed": g.seed, "daily_date": g.daily_date or "",
           "actions": g.actions, "claimed_depth": g.depth, "claimed_turns": g.turns,
           "version": version, "status": "pending", "created": "2026-12-16 10:00:00.000Z"}
    rec.update(changes)
    return rec


def in_process(version, seed, actions, daily_date):
    if version != __version__:
        raise LookupError(version)
    from deepdelve.runlog import replay
    g = replay(seed, actions, daily_date)
    return g.depth, g.turns


class CheckRunTests(unittest.TestCase):
    def test_verifies_honest_run(self):
        g = play(21)
        self.assertEqual(check_run(record(g), in_process), ("verified", g.depth, ""))

    def test_rejects_inflated_depth(self):
        g = play(22)
        status, _, reason = check_run(record(g, claimed_depth=g.depth + 1), in_process)
        self.assertEqual((status, reason), ("rejected", "claim mismatch"))

    def test_rejects_wrong_turns(self):
        g = play(22)
        self.assertEqual(check_run(record(g, claimed_turns=g.turns - 1), in_process)[2],
                         "claim mismatch")

    def test_rejects_unknown_version(self):
        self.assertEqual(check_run(record(play(23), version="1.0"), in_process),
                         ("rejected", 0, "unknown version"))

    def test_rejects_bad_name(self):
        for bad in ["", "two words", "admin", "A" * 17]:
            self.assertEqual(check_run(record(play(24), name=bad), in_process)[2], "bad name", bad)

    def test_rejects_wrong_daily_seed(self):
        g = play(25, daily_date="2026-12-16")
        self.assertEqual(check_run(record(g), in_process)[2], "wrong daily seed")

    def test_verifies_daily_run(self):
        day = date(2026, 12, 16)
        g = play(daily_seed(day), daily_date=day.isoformat())
        self.assertEqual(check_run(record(g), in_process)[0], "verified")

    def test_rejects_bad_daily_date(self):
        self.assertEqual(check_run(record(play(26), daily_date="yesterday"), in_process)[2],
                         "wrong daily seed")

    def test_rejects_garbage_actions(self):
        self.assertEqual(check_run(record(play(27), actions="lzz"), in_process)[2], "bad actions")
        self.assertEqual(check_run(record(play(27), actions=""), in_process)[2], "bad actions")
        self.assertEqual(check_run(record(play(27), actions="." * 200_001), in_process)[2],
                         "bad actions")


def row(name, depth, turns, version="26.1", daily_date="", created="2026-12-16 10:00:00.000Z",
        seed=1):
    return {"name": name, "verified_depth": depth, "claimed_turns": turns, "version": version,
            "daily_date": daily_date, "created": created, "seed": seed}


class BoardTests(unittest.TestCase):
    def test_best_run_per_name(self):
        boards = build_boards([row("A", 2, 50), row("A", 5, 90), row("A", 5, 70), row("B", 3, 10)],
                              "2026-12-16", current="26.1")
        top = boards["versions"]["26.1"]["all_time"]
        self.assertEqual([(r["name"], r["depth"], r["turns"]) for r in top],
                         [("A", 5, 70), ("B", 3, 10)])

    def test_top_fifty(self):
        boards = build_boards([row(f"p{i}", i, 1) for i in range(80)], "2026-12-16", current="26.1")
        top = boards["versions"]["26.1"]["all_time"]
        self.assertEqual((len(top), top[0]["depth"], top[-1]["depth"]), (50, 79, 30))

    def test_daily_board_only_today(self):
        boards = build_boards([row("A", 4, 9, daily_date="2026-12-15"),
                               row("B", 2, 9, daily_date="2026-12-16"),
                               row("C", 9, 9)], "2026-12-16", current="26.1")
        daily = boards["versions"]["26.1"]["daily"]
        self.assertEqual([r["name"] for r in daily["runs"]], ["B"])
        self.assertEqual((daily["date"], daily["seed"]),
                         ("2026-12-16", daily_seed(date(2026, 12, 16))))

    def test_boards_are_per_version_newest_first(self):
        boards = build_boards([row("A", 1, 1, version="26.2"), row("B", 1, 1, version="26.10"),
                               row("C", 1, 1, version="27.1")], "2026-12-16", current="27.1")
        self.assertEqual(list(boards["versions"]), ["27.1", "26.10", "26.2"])
        self.assertEqual(boards["current"], "27.1")

    def test_current_version_always_listed(self):
        boards = build_boards([], "2026-12-16", current="26.1")
        self.assertEqual(boards["versions"]["26.1"]["all_time"], [])

    def test_row_shape(self):
        r = build_boards([row("A", 3, 40, seed=99)], "2026-12-16", current="26.1")
        self.assertEqual(r["versions"]["26.1"]["all_time"][0],
                         {"name": "A", "depth": 3, "turns": 40, "seed": 99, "date": "2026-12-16"})


class OlderVersionTests(unittest.TestCase):
    """A run from an older release is re-played with that release's own code."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        repo = self.tmp / "repo"
        shutil.copytree(ROOT / "deepdelve", repo / "deepdelve",
                        ignore=shutil.ignore_patterns("__pycache__"))
        # The "old" version counted two turns per action.
        game = repo / "deepdelve" / "game.py"
        game.write_text(game.read_text().replace("self.turns += 1", "self.turns += 2"))
        (repo / "deepdelve" / "__init__.py").write_text('__version__ = "26.0"\n')
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", "old"], check=True)
        subprocess.run(git + ["tag", "v26.0"], check=True)
        self.replayer = local_replayer(repo, self.tmp / "cache")

    def old_run(self):
        g = Game(31)
        for _ in range(5):
            g.wait()
        return record(g, version="26.0", claimed_turns=10)

    def test_verifies_run_from_older_tag(self):
        self.assertEqual(check_run(self.old_run(), self.replayer), ("verified", 0, ""))

    def test_old_run_fails_with_current_code(self):
        self.assertEqual(check_run(self.old_run(), in_process)[2], "unknown version")
        rec = self.old_run()
        rec["version"] = __version__
        self.assertEqual(check_run(rec, self.replayer)[2], "claim mismatch")

    def test_old_version_bad_actions(self):
        self.assertEqual(check_run(dict(self.old_run(), actions="l?"), self.replayer)[2],
                         "bad actions")

    def test_missing_tag_is_unknown_version(self):
        self.assertEqual(check_run(dict(self.old_run(), version="25.9"), self.replayer)[2],
                         "unknown version")


class MainWithoutServerTests(unittest.TestCase):
    def test_skips_and_writes_empty_board(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "lb.json"
            self.assertEqual(verify_runs.main(["--out", str(out)], env={}), 0)
            data = json.loads(out.read_text())
            self.assertEqual(data["versions"][__version__]["all_time"], [])


if __name__ == "__main__":
    unittest.main()
