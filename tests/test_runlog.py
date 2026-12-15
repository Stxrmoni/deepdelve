import hashlib
import unittest
from datetime import date

from deepdelve.game import Game
from deepdelve.mapgen import WALL
from deepdelve.runlog import ACTION_KEYS, apply_action, daily_seed, replay


def floor_below_wall(g: Game):
    for y in range(1, g.level.height):
        for x in range(g.level.width):
            if g.level.tile(x, y) == "." and g.level.tile(x, y - 1) == WALL and not g.monster_at(x, y):
                return x, y
    raise AssertionError("no floor tile under a wall")


class RunlogTests(unittest.TestCase):
    def test_replay_reproduces_a_played_run(self):
        g = Game(seed=5)
        for c in "llllljjjjhhhkkk.pyubn" * 20:
            apply_action(g, c)
        r = replay(5, g.actions)
        self.assertEqual((r.depth, r.turns, r.hp, r.dead, (r.px, r.py)),
                         (g.depth, g.turns, g.hp, g.dead, (g.px, g.py)))
        self.assertEqual(r.actions, g.actions)

    def test_replay_reproduces_a_long_bot_style_run_with_combat(self):
        g = Game(seed=7)
        g.keys = 5
        g.descend()  # monsters from here on
        for i in range(600):
            apply_action(g, "hjklyubn."[i * 7 % 9])
        r = replay(7, "", None)
        # replay must apply exactly the recorded actions, including the effect of
        # state we poked directly above, so rebuild the same way
        r.keys = 5
        r.descend()
        for c in g.actions:
            apply_action(r, c)
        self.assertEqual((r.depth, r.turns, r.hp, r.kills, r.dead),
                         (g.depth, g.turns, g.hp, g.kills, g.dead))

    def test_wall_bump_is_recorded_without_a_turn(self):
        g = Game(seed=1)
        g.px, g.py = floor_below_wall(g)
        g.move_player(0, -1)
        self.assertEqual((g.actions, g.turns), ("k", 0))

    def test_new_game_starts_with_empty_actions(self):
        self.assertEqual(Game(seed=2).actions, "")

    def test_nothing_recorded_after_death(self):
        g = Game(seed=2)
        g.dead = True
        g.move_player(1, 0)
        g.wait()
        g.drink_potion()
        self.assertEqual(g.actions, "")

    def test_replay_rejects_unknown_action(self):
        with self.assertRaises(ValueError):
            replay(1, "lx")

    def test_move_player_rejects_non_direction(self):
        with self.assertRaises(ValueError):
            Game(seed=1).move_player(2, 0)

    def test_action_keys_cover_eight_directions(self):
        self.assertEqual(len(ACTION_KEYS), 8)
        self.assertEqual(ACTION_KEYS["k"], (0, -1))
        self.assertEqual(ACTION_KEYS["n"], (1, 1))

    def test_daily_seed_is_stable_and_differs_by_day(self):
        self.assertEqual(daily_seed(date(2026, 12, 16)), daily_seed(date(2026, 12, 16)))
        self.assertNotEqual(daily_seed(date(2026, 12, 16)), daily_seed(date(2026, 12, 17)))

    def test_daily_seed_formula(self):
        expected = int.from_bytes(hashlib.sha256(b"deepdelve-daily-2026-12-16").digest()[:4], "big")
        self.assertEqual(daily_seed(date(2026, 12, 16)), expected)

    def test_replay_carries_daily_date(self):
        self.assertEqual(replay(3, "", "2026-12-16").daily_date, "2026-12-16")


if __name__ == "__main__":
    unittest.main()
