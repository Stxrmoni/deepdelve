import json
import random
import unittest

from deepdelve import webapi
from deepdelve.game import Game, depth_label
from deepdelve.hardcore import START_DEPTH, STEP, HardcoreGame
from deepdelve.runlog import apply_action, replay_hardcore
from tools.verify_runs import build_boards, check_run
from tests.test_verify import in_process, record, row


def descend_with_keys(g):
    g.keys = 5
    g.descend()


class HardcoreRulesTests(unittest.TestCase):
    def test_starts_deep_with_a_kit(self):
        g = HardcoreGame(3)
        self.assertEqual(g.mode, "hardcore")
        self.assertEqual((g.depth, g.potions, g.hp, g.max_hp), (START_DEPTH, 1, 32, 32))
        self.assertEqual(depth_label(g.depth), "500m")
        self.assertTrue(g.monsters)

    def test_each_staircase_goes_three_levels(self):
        g = HardcoreGame(3)
        descend_with_keys(g)
        self.assertEqual(g.depth, START_DEPTH + STEP)
        self.assertEqual(g.max_hp, 35)

    def test_monsters_are_more_numerous_and_tougher_than_solo_at_the_same_depth(self):
        from deepdelve.game import monster_count, scaled_stats
        for seed in range(5, 25):
            h, s = HardcoreGame(seed), Game(seed)
            s.depth = h.depth
            s.new_level()
            self.assertGreater(len(h.monsters), len(s.monsters))
            kinds = {m.kind for m in h.monsters}
            for m in h.monsters:
                base_hp, base_dmg = scaled_stats(m.kind, h.depth)
                self.assertGreater(m.hp, base_hp)
                self.assertGreater(m.dmg, base_dmg)
        self.assertEqual(len(HardcoreGame(1).monsters), round(monster_count(5) * 1.6))
        self.assertTrue(kinds)

    def test_fewer_potions_lie_around_and_monsters_notice_from_further(self):
        potions = lambda g: sum(1 for v in g.items.values() if v == "potion")
        h = sum(potions(HardcoreGame(s)) for s in range(30))
        g = Game(1)
        g.depth = START_DEPTH
        solo = 0
        for s in range(30):
            g = Game(s)
            g.depth = START_DEPTH
            g.new_level()
            solo += potions(g)
        self.assertLess(h, solo)
        self.assertGreater(HardcoreGame.notice_radius, Game.notice_radius)

    def test_solo_is_unchanged(self):
        g = Game(3)
        self.assertEqual((g.depth, g.potions, g.max_hp, g.attack), (0, 0, 20, 2))
        descend_with_keys(g)
        self.assertEqual(g.depth, 1)

    def test_replay_matches_a_live_game(self):
        rng = random.Random(1)
        g = HardcoreGame(11)
        while not g.dead and len(g.actions) < 400:
            apply_action(g, rng.choice("hjklyubn.p"))
        r = replay_hardcore(11, g.actions)
        self.assertEqual((r.depth, r.turns, r.dead, r.hp), (g.depth, g.turns, g.dead, g.hp))


def died(seed=2):
    rng = random.Random(seed)
    g = HardcoreGame(seed)
    while not g.dead:
        apply_action(g, rng.choice("hjklyubn"))
    return g


class HardcoreVerifyTests(unittest.TestCase):
    def rec(self, **ch):
        r = record(died(), mode="hardcore")
        r.update(ch)
        return r

    def test_verifies_an_honest_run(self):
        g = died()
        self.assertEqual(check_run(self.rec(), in_process), ("verified", g.depth, ""))

    def test_a_hardcore_run_is_not_a_solo_run(self):
        self.assertEqual(check_run(self.rec(mode="solo"), in_process)[0], "rejected")

    def test_inflated_depth_rejected(self):
        r = self.rec()
        r["claimed_depth"] += 3
        self.assertEqual(check_run(r, in_process)[2], "claim mismatch")

    def test_own_board(self):
        boards = build_boards(
            [row("A", 5, 90), row("A", 8, 80, mode="hardcore"),
             row("B", 11, 70, mode="hardcore", daily_date="2026-12-16")],
            "2026-12-16")["versions"]["26.1"]
        self.assertEqual([r["name"] for r in boards["all_time"]], ["A"])
        self.assertEqual([r["name"] for r in boards["hardcore"]["all_time"]], ["B", "A"])


class HardcoreUiTests(unittest.TestCase):
    def test_play_again_stays_hardcore(self):
        from deepdelve import ui
        self.assertIsInstance(ui.next_game(HardcoreGame(1)), HardcoreGame)
        self.assertNotIsInstance(ui.next_game(Game(1)), HardcoreGame)


class HardcoreWebTests(unittest.TestCase):
    def test_web_can_start_hardcore(self):
        webapi.start(seed=4, mode="hardcore")
        h = json.loads(webapi.view(21, 13))["hud"]
        self.assertEqual((h["depth"], h["hp"], h["potions"]), ("500m", 32, 1))


if __name__ == "__main__":
    unittest.main()
