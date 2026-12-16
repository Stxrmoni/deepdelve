import json
import os
import random
import shutil
import stat
import subprocess
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

from deepdelve import __version__
from deepdelve.game import Game
from deepdelve.runlog import apply_action, daily_seed

from tools import verify_runs
from tools.verify_runs import build_boards, check_run, local_replayer

ROOT = Path(__file__).resolve().parent.parent


def rmtree_force(path):
    """rmtree that also removes git's read-only object files (Windows refuses them)."""
    def unlock(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onerror=unlock)


def play(seed, steps=300, daily_date=None):
    g = Game(seed, daily_date=daily_date)
    rng = random.Random(seed)
    for _ in range(steps):
        apply_action(g, rng.choice("hjklyubn..p"))
    return g


_DIED = None


def died():
    """A real run that ends in death (the replay bot, seed 1: dies at 400m in 556 moves)."""
    global _DIED
    if _DIED is None:
        from tools.replay import play as bot
        _DIED = bot(1, max_turns=1500)
        assert _DIED.dead
    return _DIED


def record(g, name="Tester", version=__version__, **changes):
    rec = {"id": "r1", "name": name, "key": "", "seed": g.seed, "daily_date": g.daily_date or "",
           "actions": g.actions, "claimed_depth": g.depth, "claimed_turns": g.turns,
           "version": version, "status": "pending", "created": "2026-12-16 10:00:00.000Z"}
    rec.update(changes)
    return rec


def in_process(version, seed, actions, daily_date, mode="solo"):
    if version != __version__:
        raise LookupError(version)
    from deepdelve.runlog import replay, replay_chained, replay_coop, replay_hardcore
    g = {"coop": replay_coop, "chained": replay_chained,
         "hardcore": replay_hardcore}.get(mode, replay)(seed, actions, daily_date)
    return g.depth, g.turns, g.dead


_COOP = None


def coop_died():
    """A real finished co-op run (reckless bot, seed 1: dies at 200m after 231 rounds)."""
    global _COOP
    if _COOP is None:
        from tests.coopbot import play_bot
        _COOP = play_bot(1)
        assert _COOP.dead
    return _COOP


def coop_record(**changes):
    g = coop_died()
    rec = record(g, partner="Bob", mode="coop")
    rec.update(changes)
    return rec


class CoopCheckTests(unittest.TestCase):
    def test_verifies_honest_coop_run(self):
        g = coop_died()
        self.assertEqual(check_run(coop_record(), in_process), ("verified", g.depth, ""))

    def test_coop_run_is_not_a_solo_run(self):
        # The same keypresses re-played as solo don't match, so the mode can't be swapped.
        self.assertEqual(check_run(coop_record(mode="solo"), in_process)[0], "rejected")

    def test_rejects_inflated_coop_depth(self):
        rec = coop_record()
        rec["claimed_depth"] += 1
        self.assertEqual(check_run(rec, in_process)[2], "claim mismatch")

    def test_rejects_bad_partner_name(self):
        for bad in ["", "two words", "admin", "x" * 17, "Tester", "TESTER"]:
            self.assertEqual(check_run(coop_record(partner=bad), in_process)[2], "bad name", bad)

    def test_rejects_unknown_mode(self):
        self.assertEqual(check_run(coop_record(mode="trio"), in_process)[2], "bad mode")

    def test_half_a_round_is_bad_actions(self):
        # both players are alive at the Entrance, so one action is only half a round
        self.assertEqual(check_run(coop_record(actions="."), in_process)[2], "bad actions")

    def test_solo_runs_still_need_no_partner(self):
        self.assertEqual(check_run(record(died(), mode="solo", partner=""), in_process)[0],
                         "verified")
        self.assertEqual(check_run(record(died(), mode="", partner=""), in_process)[0], "verified")

    def test_coop_run_from_a_version_without_coop_is_unknown_version(self):
        d = tempfile.mkdtemp()
        self.addCleanup(rmtree_force, d)
        repo = Path(d) / "repo"
        shutil.copytree(ROOT / "deepdelve", repo / "deepdelve",
                        ignore=shutil.ignore_patterns("__pycache__", "coop.py"))
        runlog = repo / "deepdelve" / "runlog.py"
        runlog.write_text(runlog.read_text().split("def replay_coop")[0])
        (repo / "deepdelve" / "__init__.py").write_text('__version__ = "26.1"\n')
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", "old"], check=True)
        subprocess.run(git + ["tag", "v26.1"], check=True)
        replayer = local_replayer(repo, Path(d) / "cache")
        self.assertEqual(check_run(coop_record(version="26.1"), replayer)[2],
                         "unknown version")


class CheckRunTests(unittest.TestCase):
    def test_verifies_honest_run(self):
        g = died()
        self.assertEqual(check_run(record(g), in_process), ("verified", g.depth, ""))

    def test_rejects_unfinished_run(self):
        self.assertEqual(check_run(record(play(21)), in_process), ("rejected", 0, "not finished"))

    def test_rejects_versions_before_26_1_even_if_tagged(self):
        with tempfile.TemporaryDirectory() as d:
            replayer = local_replayer(ROOT, Path(d))
            self.assertEqual(check_run(record(died(), version="0.2.0"), replayer)[2],
                             "unknown version")

    def test_replayer_crash_is_rejected_not_raised(self):
        def broken(*a):
            raise RuntimeError("boom")
        self.assertEqual(check_run(record(died()), broken), ("rejected", 0, "verify error"))

    def test_replay_timeout_is_rejected(self):
        def slow(*a):
            raise subprocess.TimeoutExpired("python", 1)
        self.assertEqual(check_run(record(died()), slow), ("rejected", 0, "too long"))

    def test_rejects_inflated_depth(self):
        g = died()
        status, _, reason = check_run(record(g, claimed_depth=g.depth + 1), in_process)
        self.assertEqual((status, reason), ("rejected", "claim mismatch"))

    def test_rejects_wrong_turns(self):
        g = died()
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

        def finished(*a):  # this short run doesn't die; the daily-seed check is what's tested
            depth, turns, _ = in_process(*a)
            return depth, turns, True
        self.assertEqual(check_run(record(g), finished)[0], "verified")

    def test_rejects_bad_daily_date(self):
        self.assertEqual(check_run(record(play(26), daily_date="yesterday"), in_process)[2],
                         "wrong daily seed")

    def test_rejects_garbage_actions(self):
        self.assertEqual(check_run(record(play(27), actions="lzz"), in_process)[2], "bad actions")
        self.assertEqual(check_run(record(play(27), actions=""), in_process)[2], "bad actions")
        self.assertEqual(check_run(record(play(27), actions="." * 200_001), in_process)[2],
                         "bad actions")


def row(name, depth, turns, version="26.1", daily_date="", created="2026-12-16 10:00:00.000Z",
        seed=1, mode="", partner=""):
    return {"name": name, "verified_depth": depth, "claimed_turns": turns, "version": version,
            "daily_date": daily_date, "created": created, "seed": seed, "mode": mode,
            "partner": partner}


_CHAINED = None


def chained_died():
    global _CHAINED
    if _CHAINED is None:
        from deepdelve.chained import ChainedGame
        from tests.coopbot import play_bot
        _CHAINED = play_bot(1, cls=ChainedGame)
        assert _CHAINED.dead
    return _CHAINED


class ChainedCheckTests(unittest.TestCase):
    def rec(self, **changes):
        r = record(chained_died(), partner="Bob", mode="chained")
        r.update(changes)
        return r

    def test_verifies_an_honest_chained_run(self):
        g = chained_died()
        self.assertEqual(check_run(self.rec(), in_process), ("verified", g.depth, ""))

    def test_a_chained_run_is_not_a_coop_run(self):
        self.assertEqual(check_run(self.rec(mode="coop"), in_process)[0], "rejected")

    def test_chained_needs_a_valid_partner(self):
        self.assertEqual(check_run(self.rec(partner="two words"), in_process)[2], "bad name")
        self.assertEqual(check_run(self.rec(partner=""), in_process)[2], "bad name")

    def test_inflated_chained_depth_is_rejected(self):
        rec = self.rec()
        rec["claimed_depth"] += 1
        self.assertEqual(check_run(rec, in_process)[2], "claim mismatch")


class ChainedBoardTests(unittest.TestCase):
    def test_chained_has_its_own_board(self):
        boards = build_boards(
            [row("A", 5, 90), row("A", 4, 80, mode="coop", partner="B"),
             row("A", 3, 70, mode="chained", partner="B"),
             row("C", 6, 70, mode="chained", partner="D", daily_date="2026-12-16")],
            "2026-12-16", current="26.1")["versions"]["26.1"]
        self.assertEqual([(r["name"], r["depth"]) for r in boards["chained"]["all_time"]],
                         [("C + D", 6), ("A + B", 3)])
        self.assertEqual([r["name"] for r in boards["chained"]["daily"]["runs"]], ["C + D"])
        self.assertEqual([r["name"] for r in boards["coop"]["all_time"]], ["A + B"])
        self.assertEqual([r["name"] for r in boards["all_time"]], ["A"])

    def test_current_version_has_an_empty_chained_board(self):
        board = build_boards([], "2026-12-16", current="26.1")["versions"]["26.1"]
        self.assertEqual(board["chained"]["all_time"], [])


class CoopBoardTests(unittest.TestCase):
    def test_one_submitter_gets_one_coop_row(self):
        rows = [row("A", 5, 10, mode="coop", partner=p) for p in ("x", "y", "z")]
        board = build_boards(rows, "2026-12-16", current="26.1")["versions"]["26.1"]["coop"]
        self.assertEqual(len(board["all_time"]), 1)

    def test_same_pair_either_way_round_is_one_row(self):
        rows = [row("A", 5, 10, mode="coop", partner="B"), row("B", 4, 10, mode="coop", partner="a")]
        board = build_boards(rows, "2026-12-16", current="26.1")["versions"]["26.1"]["coop"]
        self.assertEqual([r["name"] for r in board["all_time"]], ["A + B"])

    def test_coop_has_its_own_board(self):
        boards = build_boards(
            [row("A", 5, 90), row("A", 2, 50, mode="coop", partner="B"),
             row("A", 4, 80, mode="coop", partner="B"), row("A", 3, 10, mode="coop", partner="C"),
             row("A", 1, 10, mode="solo")], "2026-12-16", current="26.1")
        v = boards["versions"]["26.1"]
        self.assertEqual([r["name"] for r in v["all_time"]], ["A"])
        # one row per player: A's best co-op run is the one with B
        self.assertEqual([(r["name"], r["depth"]) for r in v["coop"]["all_time"]],
                         [("A + B", 4)])

    def test_coop_daily_only_today(self):
        boards = build_boards(
            [row("A", 5, 1, mode="coop", partner="B", daily_date="2026-12-16"),
             row("C", 6, 1, mode="coop", partner="D", daily_date="2026-12-15"),
             row("E", 9, 1, daily_date="2026-12-16")], "2026-12-16", current="26.1")
        coop = boards["versions"]["26.1"]["coop"]["daily"]
        self.assertEqual([r["name"] for r in coop["runs"]], ["A + B"])
        self.assertEqual(coop["date"], "2026-12-16")

    def test_current_version_always_has_a_coop_board(self):
        boards = build_boards([], "2026-12-16", current="26.1")
        self.assertEqual(boards["versions"]["26.1"]["coop"]["all_time"], [])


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
        self.addCleanup(rmtree_force, self.tmp)
        repo = self.tmp / "repo"
        shutil.copytree(ROOT / "deepdelve", repo / "deepdelve",
                        ignore=shutil.ignore_patterns("__pycache__"))
        # The "old" version counted two turns per action.
        game = repo / "deepdelve" / "game.py"
        game.write_text(game.read_text().replace("self.turns += 1", "self.turns += 2"))
        (repo / "deepdelve" / "__init__.py").write_text('__version__ = "26.1"\n')
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", "old"], check=True)
        subprocess.run(git + ["tag", "v26.1"], check=True)
        self.replayer = local_replayer(repo, self.tmp / "cache")

    def old_run(self):
        g = died()
        return record(g, version="26.1", claimed_turns=2 * g.turns)

    def test_verifies_run_from_tag(self):
        self.assertEqual(check_run(self.old_run(), self.replayer), ("verified", died().depth, ""))

    def test_extracts_tag_on_a_python_without_tar_filters(self):
        # Python 3.10.11 (the last 3.10 installer on Windows and macOS) has no `filter=`.
        import tarfile
        real = tarfile.TarFile.extractall

        def old_extractall(self, path=".", members=None, *, numeric_owner=False):
            return real(self, path, members, numeric_owner=numeric_owner)

        with mock.patch.object(tarfile.TarFile, "extractall", old_extractall):
            replayer = local_replayer(self.tmp / "repo", self.tmp / "cache-old-python")
            self.assertEqual(check_run(self.old_run(), replayer)[0], "verified")

    def test_tag_wins_over_current_code_with_same_version(self):
        # Development continues on main before the version number changes: runs from the
        # released version must still be re-played with the released (tagged) code.
        with mock.patch.object(verify_runs, "__version__", "26.1"):
            replayer = local_replayer(self.tmp / "repo", self.tmp / "cache2")
            self.assertEqual(check_run(self.old_run(), replayer)[0], "verified")

    def test_untagged_current_version_uses_current_code(self):
        empty = self.tmp / "empty"
        subprocess.run(["git", "init", "-q", str(empty)], check=True)
        replayer = local_replayer(empty, self.tmp / "cache3")
        honest = record(died())
        self.assertEqual(check_run(honest, replayer)[0], "verified")
        self.assertEqual(check_run(dict(self.old_run(), version=__version__), replayer)[2],
                         "claim mismatch")

    def test_old_version_bad_actions(self):
        self.assertEqual(check_run(dict(self.old_run(), actions="l?"), self.replayer)[2],
                         "bad actions")

    def test_missing_tag_is_unknown_version(self):
        self.assertEqual(check_run(dict(self.old_run(), version="26.9"), self.replayer)[2],
                         "unknown version")


class MainWithoutServerTests(unittest.TestCase):
    def test_skips_and_writes_empty_board(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "lb.json"
            self.assertEqual(verify_runs.main(["--out", str(out)], env={}), 0)
            data = json.loads(out.read_text())
            self.assertEqual(data["versions"][__version__]["all_time"], [])




from deepdelve import leaderboard as lb  # noqa: E402
from tools.verify_runs import apply_recoveries  # noqa: E402

OWNER_KEY = "1" * 64
CODE = "ABCD2345EFGH"


def players_dict(name="Star", key=OWNER_KEY, code=CODE):
    return {name.lower(): {"id": "p1", "name": name, "key_hash": lb.key_hash(key),
                           "recovery_hash": lb.recovery_hash(code, name)}}


class FakePB:
    def __init__(self, recoveries):
        self.recoveries = recoveries
        self.patches = []

    def records(self, filter_, fields="", collection="runs"):
        assert collection == "recoveries"
        return [r for r in self.recoveries if r["status"] == "pending"]

    def call(self, method, path, body=None):
        self.patches.append((method, path, body))
        return {}


class OrderPB:
    """Records which collections are read, in order."""

    def __init__(self):
        self.reads = []

    def records(self, filter_, fields="", collection="runs"):
        self.reads.append((collection, filter_))
        return []

    def call(self, method, path, body=None):
        return {}


class AccountVerifyTests(unittest.TestCase):
    def test_pending_runs_and_recoveries_fetched_before_players(self):
        # A player is always created before their run; reading runs first means every
        # fetched run's player is already there when players are loaded.
        pb = OrderPB()
        verify_runs.process(pb, in_process, budget=60)
        order = [c for c, f in pb.reads]
        self.assertLess(order.index("runs"), order.index("players"))
        self.assertLess(order.index("recoveries"), order.index("players"))

    def finished(self, *a):
        depth, turns, _ = in_process(*a)
        return depth, turns, True

    def run_rec(self, name="Star", key=OWNER_KEY):
        return record(play(40), name=name, key=key)

    def test_owner_run_verified(self):
        self.assertEqual(check_run(self.run_rec(), self.finished, players_dict())[0], "verified")

    def test_name_matches_ignoring_case(self):
        self.assertEqual(check_run(self.run_rec(name="STAR"), self.finished, players_dict())[0],
                         "verified")

    def test_rejects_wrong_key(self):
        self.assertEqual(check_run(self.run_rec(key="2" * 64), self.finished, players_dict()),
                         ("rejected", 0, "wrong key"))
        self.assertEqual(check_run(self.run_rec(key=""), self.finished, players_dict())[2],
                         "wrong key")

    def test_rejects_unclaimed_name(self):
        self.assertEqual(check_run(self.run_rec(name="Nobody"), self.finished, players_dict())[2],
                         "unknown player")

    def test_recovery_moves_name(self):
        players = players_dict()
        new_key = "3" * 64
        pb = FakePB([{"id": "r1", "name": "star", "code": CODE, "status": "pending",
                      "new_key_hash": lb.key_hash(new_key)}])
        apply_recoveries(pb, players)
        self.assertEqual(check_run(self.run_rec(key=new_key), self.finished, players)[0],
                         "verified")
        self.assertEqual(check_run(self.run_rec(key=OWNER_KEY), self.finished, players)[2],
                         "wrong key")
        self.assertIn(("PATCH", "/api/collections/players/records/p1",
                       {"key_hash": lb.key_hash(new_key)}), pb.patches)

    def test_wrong_recovery_code_changes_nothing(self):
        players = players_dict()
        pb = FakePB([{"id": "r1", "name": "Star", "code": "ZZZZ2345EFGH", "status": "pending",
                      "new_key_hash": lb.key_hash("3" * 64)}])
        apply_recoveries(pb, players)
        self.assertEqual(check_run(self.run_rec(), self.finished, players)[0], "verified")
        self.assertEqual(pb.patches, [("PATCH", "/api/collections/recoveries/records/r1",
                                       {"status": "rejected", "code": ""})])

    def test_recovery_code_cleared(self):
        pb = FakePB([{"id": "r1", "name": "Star", "code": CODE, "status": "pending",
                      "new_key_hash": lb.key_hash("3" * 64)}])
        apply_recoveries(pb, players_dict())
        self.assertIn(("PATCH", "/api/collections/recoveries/records/r1",
                       {"status": "applied", "code": ""}), pb.patches)

    def test_recovery_for_unknown_name_rejected(self):
        pb = FakePB([{"id": "r1", "name": "Ghost", "code": CODE, "status": "pending",
                      "new_key_hash": lb.key_hash("3" * 64)}])
        apply_recoveries(pb, players_dict())
        self.assertEqual(pb.patches[-1][2]["status"], "rejected")


class PurgePB:
    """Stateful fake: rooms and room_events with a created time; deletes really remove."""
    def __init__(self, missing=(), fail_delete=False, rooms=(), events=()):
        self.missing, self.fail_delete = missing, fail_delete
        self.data = {"rooms": [dict(r) for r in rooms], "room_events": [dict(e) for e in events]}
        self.reads, self.calls = [], []

    def records(self, filter_, fields="", collection="runs"):
        self.reads.append((collection, filter_))
        if collection in self.missing:
            raise urllib.error.HTTPError("u", 404, "not found", {}, None)
        items = self.data[collection]
        if filter_:
            cutoff = filter_.split('"')[1]
            items = [r for r in items if r["created"] < cutoff]
        return [dict(r) for r in items]

    def call(self, method, path, body=None):
        self.calls.append((method, path))
        if self.fail_delete:
            raise OSError("down")
        _, _, _, collection, _, rid = path.split("/")
        self.data[collection] = [r for r in self.data[collection] if r["id"] != rid]
        return {}


OLD, NEW = "2026-12-16 05:00:00.000Z", "2026-12-16 11:00:00.000Z"


class PurgeRoomsTests(unittest.TestCase):
    NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)

    def test_deletes_old_events_then_idle_old_rooms(self):
        pb = PurgePB(rooms=[{"id": "r1", "code": "AAAA2", "created": OLD}],
                     events=[{"id": "e1", "room": "AAAA2", "created": OLD}])
        verify_runs.purge_old_rooms(pb, now=self.NOW)
        self.assertEqual(pb.calls, [("DELETE", "/api/collections/room_events/records/e1"),
                                    ("DELETE", "/api/collections/rooms/records/r1")])
        self.assertEqual(pb.reads[0], ("room_events", 'created < "2026-12-16 06:00:00.000Z"'))

    def test_old_room_with_recent_events_survives(self):
        pb = PurgePB(rooms=[{"id": "r1", "code": "AAAA2", "created": OLD}],
                     events=[{"id": "e1", "room": "AAAA2", "created": OLD},
                             {"id": "e2", "room": "AAAA2", "created": NEW}])
        verify_runs.purge_old_rooms(pb, now=self.NOW)
        self.assertEqual([r["id"] for r in pb.data["rooms"]], ["r1"])
        self.assertEqual([e["id"] for e in pb.data["room_events"]], ["e2"])  # old event still goes

    def test_old_room_without_events_is_deleted_and_new_room_kept(self):
        pb = PurgePB(rooms=[{"id": "r1", "code": "AAAA2", "created": OLD},
                            {"id": "r2", "code": "BBBB3", "created": OLD},
                            {"id": "r3", "code": "CCCC4", "created": NEW}],
                     events=[{"id": "e1", "room": "BBBB3", "created": NEW}])
        verify_runs.purge_old_rooms(pb, now=self.NOW)
        self.assertEqual([r["id"] for r in pb.data["rooms"]], ["r2", "r3"])

    def test_old_server_without_the_collections_is_harmless(self):
        pb = PurgePB(missing=("rooms", "room_events"))
        verify_runs.purge_old_rooms(pb, now=self.NOW)
        self.assertEqual(pb.calls, [])

    def test_failures_never_raise(self):
        verify_runs.purge_old_rooms(PurgePB(fail_delete=True), now=self.NOW)

        class Broken:
            def records(self, *a, **k):
                raise RuntimeError("boom")
        verify_runs.purge_old_rooms(Broken(), now=self.NOW)

    def test_main_still_publishes_when_purge_fails(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "lb.json"
            with mock.patch.object(verify_runs, "PocketBase") as PB, \
                    mock.patch.object(verify_runs, "process", return_value=0), \
                    mock.patch.object(verify_runs, "apply_equips"), \
                    mock.patch.object(verify_runs, "load_players", return_value={}), \
                    mock.patch.object(verify_runs, "purge_old_rooms", side_effect=RuntimeError("x")):
                PB.return_value.records.return_value = []
                env = {"PB_URL": "http://x", "PB_ADMIN_EMAIL": "a", "PB_ADMIN_PASSWORD": "b"}
                self.assertEqual(verify_runs.main(["--out", str(out)], env=env), 0)
            self.assertTrue(out.exists())


if __name__ == "__main__":
    unittest.main()
