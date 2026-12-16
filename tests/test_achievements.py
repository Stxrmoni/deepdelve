import unittest

from deepdelve import achievements as ach
from deepdelve.game import Game
from deepdelve.hardcore import HardcoreGame
from deepdelve.runlog import apply_action


def stats(**kw):
    base = {"mode": "solo", "depth": 0, "kills": 0, "turns": 0, "daily": False,
            "potions": 0, "damage": 0, "lowest_hp": 20, "levels": None, "clean_levels": 0}
    base.update(kw)
    return base


class CatalogueTests(unittest.TestCase):
    def ids(self, **kw):
        if "depth" in kw and kw.get("levels", "x") == "x":
            kw["levels"] = kw["depth"]  # solo: levels descended == depth
        return {a.id for a in ach.earned(stats(**kw))}

    def test_ids_are_unique_and_have_flair(self):
        ids = [a.id for a in ach.CATALOGUE]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(a.flair and a.name and a.description for a in ach.CATALOGUE))

    def test_nothing_for_a_nothing_run(self):
        self.assertEqual(self.ids(), set())

    def test_depth_milestones(self):
        self.assertIn("deep_diver", self.ids(depth=5))
        self.assertNotIn("deep_diver", self.ids(depth=4))
        self.assertIn("abyss_walker", self.ids(depth=10))
        self.assertNotIn("abyss_walker", self.ids(depth=9))

    def test_kill_and_turn_milestones(self):
        self.assertIn("slayer", self.ids(kills=50))
        self.assertIn("marathon", self.ids(turns=1000))

    def test_teetotaler_needs_depth_and_no_potions(self):
        self.assertIn("teetotaler", self.ids(depth=5, potions=0))
        self.assertNotIn("teetotaler", self.ids(depth=5, potions=1))
        self.assertNotIn("teetotaler", self.ids(depth=4, potions=0))

    def test_untouchable_is_three_clean_levels_in_a_row(self):
        self.assertIn("untouchable", self.ids(clean_levels=3))
        self.assertNotIn("untouchable", self.ids(clean_levels=2))
        self.assertNotIn("untouchable", self.ids(mode="coop", clean_levels=None))

    def test_hardcore_does_not_hand_out_depth_for_free(self):
        # hardcore starts at level 5: dying on the first floor must earn nothing
        ids = self.ids(mode="hardcore", depth=5, levels=0, potions=0, lowest_hp=2)
        self.assertEqual(ids, set())
        self.assertIn("deep_diver", self.ids(mode="hardcore", depth=10, levels=5))

    def test_old_stored_stats_without_levels_still_work(self):
        s = stats(depth=5)
        del s["levels"]
        del s["clean_levels"]
        self.assertIn("deep_diver", {a.id for a in ach.earned(s)})

    def test_close_call(self):
        self.assertIn("close_call", self.ids(depth=5, lowest_hp=3))
        self.assertNotIn("close_call", self.ids(depth=5, lowest_hp=4))

    def test_daily_delver(self):
        self.assertIn("daily_delver", self.ids(daily=True))
        self.assertNotIn("daily_delver", self.ids())

    def test_hardcore_ones_need_hardcore(self):
        self.assertIn("hardcore_initiate", self.ids(mode="hardcore", depth=8))
        self.assertNotIn("hardcore_initiate", self.ids(mode="solo", depth=8))
        self.assertIn("hardcore_veteran", self.ids(mode="hardcore", depth=14))

    def test_coop_ones_need_their_mode(self):
        self.assertIn("duo", self.ids(mode="coop", depth=5))
        self.assertIn("linked", self.ids(mode="chained", depth=5))
        self.assertNotIn("duo", self.ids(mode="solo", depth=5))

    def test_untracked_stats_never_award_challenges(self):
        # co-op games don't track potions/damage: None must not count as zero
        self.assertNotIn("teetotaler", self.ids(mode="coop", depth=9, potions=None))
        self.assertNotIn("untouchable", self.ids(mode="coop", depth=9, damage=None))

    def test_lookup_and_unknown_ids(self):
        self.assertEqual(ach.get("slayer").id, "slayer")
        self.assertIsNone(ach.get("nope"))


class GameStatsTests(unittest.TestCase):
    def test_clean_levels_counts_levels_cleared_without_damage(self):
        g = Game(3)
        g.keys = 5
        g.descend()
        g.keys = 5
        g.descend()
        self.assertEqual(g.best_clean, 2)
        g.damage_taken += 1
        g.level_damage = 1  # hurt on this level
        g.keys = 5
        g.descend()
        self.assertEqual(g.clean_streak, 0)
        self.assertEqual(g.best_clean, 2)
        self.assertEqual(ach.stats_of(g)["clean_levels"], 2)

    def test_levels_descended_in_hardcore(self):
        h = HardcoreGame(2)
        self.assertEqual(ach.stats_of(h)["levels"], 0)
        h.keys = 5
        h.descend()
        self.assertEqual(ach.stats_of(h)["levels"], 3)

    def test_game_tracks_potions_damage_and_lowest_hp(self):
        g = Game(3)
        self.assertEqual((g.potions_drunk, g.damage_taken, g.lowest_hp), (0, 0, 20))
        g.potions, g.hp = 1, 10
        g.drink_potion()
        self.assertEqual(g.potions_drunk, 1)
        m = type("M", (), {"name": "rat", "dmg": 5})()
        g.rng.seed(1)
        g._monster_attacks(m)
        self.assertGreater(g.damage_taken, 0)
        self.assertLess(g.lowest_hp, g.max_hp)

    def test_stats_of_a_game(self):
        g = HardcoreGame(2)
        for c in "llkkhh.":
            apply_action(g, c)
        s = ach.stats_of(g)
        self.assertEqual((s["mode"], s["depth"], s["turns"], s["daily"]), ("hardcore", 5, g.turns, False))
        self.assertEqual(s["potions"], 0)

    def test_stats_of_coop_has_none_for_untracked(self):
        from deepdelve.coop import CoopGame
        s = ach.stats_of(CoopGame(1))
        self.assertIsNone(s["potions"])
        self.assertEqual(s["mode"], "coop")


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------- verifier side
import hashlib  # noqa: E402

from deepdelve.leaderboard import key_hash  # noqa: E402
from tools import verify_runs  # noqa: E402
from tools.verify_runs import apply_equips, build_boards, check_run  # noqa: E402
from tests.test_verify import in_process, record, row  # noqa: E402


def with_stats(version, seed, actions, daily_date, mode="solo"):
    depth, turns, dead = in_process(version, seed, actions, daily_date, mode)
    return depth, turns, dead, {"mode": mode, "depth": depth, "kills": 3, "turns": turns,
                                "daily": bool(daily_date), "potions": 0, "damage": 7, "lowest_hp": 5}


def a_dead_solo():
    from tests.test_verify import died
    return died()


class VerifierStatsTests(unittest.TestCase):
    def test_check_run_reports_stats_when_the_replayer_gives_them(self):
        g = a_dead_solo()
        out = {}
        self.assertEqual(check_run(record(g), with_stats, stats_out=out)[0], "verified")
        self.assertEqual(out["damage"], 7)

    def test_three_value_replayers_still_work(self):
        out = {}
        self.assertEqual(check_run(record(a_dead_solo()), in_process, stats_out=out)[0], "verified")
        self.assertEqual(out, {})

    def test_real_replay_snippet_returns_stats(self):
        # run the real snippet in a child process against this checkout
        from pathlib import Path
        import tempfile
        rep = verify_runs.local_replayer(Path(verify_runs.ROOT), Path(tempfile.mkdtemp()))
        g = a_dead_solo()
        depth, turns, dead, stats = rep("26.1", g.seed, g.actions, None)
        self.assertEqual((depth, turns, dead), (g.depth, g.turns, True))
        self.assertEqual(stats["damage"], g.damage_taken)
        self.assertEqual(stats["mode"], "solo")


class ForgeryTests(unittest.TestCase):
    def test_client_supplied_stats_are_always_overwritten(self):
        class PB:
            def __init__(self):
                self.patched = {}

            def records(self, f, fields="", collection="runs"):
                if collection == "runs":
                    g = a_dead_solo()
                    r = record(g)
                    r["stats"] = {"depth": 99}
                    return [r]
                if collection == "players":
                    return [{"id": "p", "name": "Tester", "key_hash": key_hash(""), "recovery_hash": "x"}]
                return []

            def call(self, m, p, b=None):
                if "runs" in p:
                    self.patched = b
                return {}

        pb = PB()
        verify_runs.process(pb, in_process, budget=60)  # replayer gives no stats
        self.assertEqual(pb.patched["stats"], {})


class LoginRetryTests(unittest.TestCase):
    def test_login_waits_out_the_servers_rate_limit(self):
        import urllib.error
        from unittest import mock
        pb = verify_runs.PocketBase("http://x")
        answers = [urllib.error.HTTPError("u", 429, "slow down", {}, None), {"token": "T"}]

        def call(method, path, body=None):
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return a

        pb.call = call
        with mock.patch.object(verify_runs.time, "sleep") as sleep:
            pb.login("a@b", "pw")
        self.assertEqual(pb.token, "T")
        sleep.assert_called_once()


class MigrationRulesTests(unittest.TestCase):
    def test_server_rules_block_client_stats_and_flair(self):
        from pathlib import Path
        js = (Path(verify_runs.ROOT) / "server/pb_migrations/1766275200_achievements.js").read_text()
        self.assertIn("@request.body.stats:isset = false", js)
        self.assertIn("@request.body.flair:isset = false", js)
        self.assertIn("a-z0-9_", js)


class PlayersMapTests(unittest.TestCase):
    def rows(self):
        s = {"mode": "solo", "depth": 5, "kills": 60, "turns": 100, "daily": False,
             "potions": 0, "damage": 4, "lowest_hp": 9}
        a = row("Star", 5, 100)
        a["stats"] = s
        b = row("Star", 2, 50)
        b["stats"] = {**s, "depth": 2, "kills": 1}
        c = row("Old", 9, 80)  # verified before stats existed
        c["stats"] = {}
        return [a, b, c]

    def test_players_collect_achievements_over_all_verified_runs(self):
        out = build_boards(self.rows(), "2026-12-16", flairs={"star": "slayer"})
        star = out["players"]["star"]
        self.assertEqual(star["name"], "Star")
        self.assertIn("slayer", star["achievements"])
        self.assertIn("teetotaler", star["achievements"])
        self.assertEqual(star["flair"], "slayer")

    def test_players_without_stats_have_none_and_no_flair(self):
        out = build_boards(self.rows(), "2026-12-16")
        self.assertEqual(out["players"]["old"]["achievements"], [])
        self.assertEqual(out["players"]["old"]["flair"], "")

    def test_catalogue_is_published(self):
        out = build_boards([], "2026-12-16")
        self.assertEqual({a["id"] for a in out["catalogue"]}, {a.id for a in ach.CATALOGUE})
        self.assertTrue(all({"id", "name", "flair", "description"} <= set(a) for a in out["catalogue"]))


class EquipPB:
    def __init__(self, players, equips):
        self.players, self.equips, self.patches = players, equips, []

    def records(self, filter_, fields="", collection="runs"):
        if collection == "players":
            return self.players
        assert collection == "equips"
        return [e for e in self.equips if e["status"] == "pending"]

    def call(self, method, path, body=None):
        self.patches.append((method, path, body))
        return {}


class EquipTests(unittest.TestCase):
    KEY = "ab" * 32

    def setUp(self):
        self.players = [{"id": "p1", "name": "Star", "key_hash": key_hash(self.KEY), "flair": ""}]
        s = {"mode": "solo", "depth": 10, "kills": 60, "turns": 5, "daily": False,
             "potions": 1, "damage": 1, "lowest_hp": 9}
        r = row("Star", 10, 5)
        r["stats"] = s
        self.verified = [r]

    def equip(self, **kw):
        rec = {"id": "e1", "name": "star", "key": self.KEY, "flair": "slayer", "status": "pending"}
        rec.update(kw)
        pb = EquipPB(self.players, [rec])
        apply_equips(pb, self.verified)
        return pb

    def result(self, pb):
        return [b for m, p, b in pb.patches if "equips" in p][0]["status"]

    def test_earned_achievement_is_equipped(self):
        pb = self.equip()
        self.assertEqual(self.result(pb), "applied")
        self.assertIn(("PATCH", "/api/collections/players/records/p1", {"flair": "slayer"}), pb.patches)
        self.assertEqual([b for m, p, b in pb.patches if "equips" in p][0]["key"], "")

    def test_unearned_achievement_is_rejected(self):
        pb = self.equip(flair="bottomless")
        self.assertEqual(self.result(pb), "rejected")
        self.assertFalse([1 for m, p, b in pb.patches if "players" in p])

    def test_wrong_key_is_rejected(self):
        self.assertEqual(self.result(self.equip(key="cd" * 32)), "rejected")

    def test_empty_flair_unequips(self):
        pb = self.equip(flair="")
        self.assertEqual(self.result(pb), "applied")
        self.assertIn(("PATCH", "/api/collections/players/records/p1", {"flair": ""}), pb.patches)

    def test_unknown_player_is_rejected(self):
        self.assertEqual(self.result(self.equip(name="ghost")), "rejected")


class ClientTests(unittest.TestCase):
    def test_equip_posts_to_the_inbox(self):
        from deepdelve import leaderboard
        sent = []

        def opener(req, timeout=None):
            import json
            sent.append((req.full_url, json.loads(req.data)))
            import contextlib
            return contextlib.nullcontext()

        ok, _ = leaderboard.equip("Star", "k" * 64, "slayer", url="http://x", opener=opener)
        self.assertTrue(ok)
        url, body = sent[0]
        self.assertTrue(url.endswith("/api/collections/equips/records"))
        self.assertEqual(body, {"name": "Star", "key": "k" * 64, "flair": "slayer", "status": "pending"})

    def test_fetch_earned_reads_the_public_board(self):
        from deepdelve import leaderboard
        import io, json

        def opener(url, timeout=None):
            return io.BytesIO(json.dumps({"players": {"star": {"achievements": ["slayer"], "flair": "slayer"}}}).encode())

        self.assertEqual(leaderboard.fetch_earned("Star", opener=opener), (["slayer"], "slayer"))
        self.assertEqual(leaderboard.fetch_earned("Nobody", opener=opener), ([], ""))

        def broken(url, timeout=None):
            raise OSError

        self.assertIsNone(leaderboard.fetch_earned("Star", opener=broken))


# ------------------------------------------------------------------- terminal UI
import curses  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

from deepdelve import leaderboard, ui  # noqa: E402
from tests.test_ui_submit import FakeWin, dead_game, keys  # noqa: E402


class AchievementUITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Path(self.tmp.name) / "cfg.json"
        for p in [mock.patch.object(leaderboard, "CONFIG_PATH", self.cfg),
                  mock.patch.object(curses, "color_pair", lambda n: n << 8, create=True)]:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_death_screen_lists_what_the_run_earned(self):
        g = dead_game()
        g.depth, g.kills = 5, 60
        win = FakeWin(keys("q"))
        ui.death_screen(win, g)
        self.assertIn("Deep Diver", win.screen())
        self.assertIn("Slayer", win.screen())

    def test_death_screen_has_no_line_when_nothing_earned(self):
        win = FakeWin(keys("q"))
        ui.death_screen(win, dead_game())
        self.assertNotIn("Achievements this run", win.screen())

    def test_screen_needs_a_claimed_name(self):
        win = FakeWin(keys(" "))
        ui.achievements_screen(win, fetch=lambda n: self.fail("no name, no fetch"))
        self.assertIn("name", win.screen())

    def test_screen_offline(self):
        leaderboard.save_config({"name": "Star", "key": "k" * 64})
        win = FakeWin(keys(" "))
        ui.achievements_screen(win, fetch=lambda n: None)
        self.assertIn("Couldn't reach", win.screen())

    def test_equip_the_selected_earned_achievement(self):
        leaderboard.save_config({"name": "Star", "key": "k" * 64})
        sent = []
        first = ach.CATALOGUE[0].id
        win = FakeWin(keys("\n") + keys("q"))
        ui.achievements_screen(win, fetch=lambda n: ([first], ""),
                               equip=lambda n, k, f: sent.append((n, k, f)) or (True, "Sent!"))
        self.assertEqual(sent, [("Star", "k" * 64, first)])

    def test_equipping_the_worn_one_takes_it_off(self):
        leaderboard.save_config({"name": "Star", "key": "k" * 64})
        sent = []
        first = ach.CATALOGUE[0].id
        win = FakeWin(keys("\n") + keys("q"))
        ui.achievements_screen(win, fetch=lambda n: ([first], first),
                               equip=lambda n, k, f: sent.append(f) or (True, "ok"))
        self.assertEqual(sent, [""])

    def test_cannot_equip_a_locked_one(self):
        leaderboard.save_config({"name": "Star", "key": "k" * 64})
        win = FakeWin(keys("\n") + keys("q"))
        ui.achievements_screen(win, fetch=lambda n: ([], ""),
                               equip=lambda *a: self.fail("locked"))
        self.assertIn("not earned", win.screen())

    def test_cursor_moves_and_menu_opens_the_screen(self):
        leaderboard.save_config({"name": "Star", "key": "k" * 64})
        sent = []
        second = ach.CATALOGUE[1].id
        win = FakeWin(keys("j") + keys("\n") + keys("q"))
        ui.achievements_screen(win, fetch=lambda n: ([second], ""),
                               equip=lambda n, k, f: sent.append(f) or (True, "ok"))
        self.assertEqual(sent, [second])
        with mock.patch.object(ui, "achievements_screen") as scr:
            self.assertEqual(ui.menu(FakeWin(keys("a") + keys("1"))), "solo")
            scr.assert_called_once()
