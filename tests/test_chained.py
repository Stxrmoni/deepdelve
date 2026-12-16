import curses
import unittest
from unittest import mock

from deepdelve.coop import ACTIONS
from deepdelve.chained import (CHAIN_MAX, ChainedGame, START_HP, STRAIN_AT_4, STRAIN_AT_5)
from deepdelve.game import KEYS_NEEDED, Monster, MONSTER_KINDS, monster_count
from deepdelve.mapgen import DIRS8, STAIRS
from deepdelve.runlog import replay_chained

RAT = MONSTER_KINDS[0]


def rounds(g, pairs):
    for pair in pairs:
        it = iter(pair)
        g.play_round(lambda i: next(it))


def open_hall(g, length=14):
    """Carve a straight corridor for both players and clear monsters and items."""
    y = g.level.start[1]
    x0 = g.level.start[0]
    for x in range(x0 - 2, x0 + length):
        g.level.tiles[y][x] = "."
    g.monsters, g.items = [], {}
    a, b = g.players
    a.x, a.y, b.x, b.y = x0, y, x0 + 1, y
    return y


def apart(g, steps):
    """Stand the players `steps` apart along the corridor."""
    a, b = g.players
    b.x = a.x + steps


class SetupTests(unittest.TestCase):
    def test_one_shared_pool_and_potions(self):
        g = ChainedGame(1, names=("Star", "Bob"))
        self.assertEqual((g.hp, g.max_hp, g.potions, g.mode), (START_HP, START_HP, 0, "chained"))
        self.assertEqual(START_HP, 30)
        self.assertFalse(g.dead)

    def test_monster_count_is_a_quarter_over_solo(self):
        g = ChainedGame(2)
        g.keys = KEYS_NEEDED
        g.descend()
        self.assertEqual(len(g.monsters), round(monster_count(1) * 1.25))


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.g = ChainedGame(3, names=("Star", "Bob"))
        open_hall(self.g)

    def test_chain_distance_follows_the_floor(self):
        apart(self.g, 4)
        self.assertEqual(self.g.chain_distance(), 4)

    def test_slack_does_nothing(self):
        apart(self.g, 3)
        rounds(self.g, [".."])
        self.assertEqual(self.g.hp, START_HP)

    def test_taut_chain_strains_one_hp_a_round(self):
        apart(self.g, 4)
        rounds(self.g, ["..", ".."])
        self.assertEqual(self.g.hp, START_HP - 2 * STRAIN_AT_4)
        self.assertEqual(STRAIN_AT_4, 1)

    def test_full_stretch_strains_two_hp_a_round(self):
        apart(self.g, 5)
        rounds(self.g, [".."])
        self.assertEqual(self.g.hp, START_HP - STRAIN_AT_5)
        self.assertEqual((STRAIN_AT_5, CHAIN_MAX), (2, 5))

    def test_moves_past_the_chain_are_refused(self):
        apart(self.g, 5)
        self.assertEqual(self.g.refusal(1, "l"), "The chain is taut.")  # Bob away from Star
        self.assertEqual(self.g.refusal(0, "h"), "The chain is taut.")  # Star away from Bob

    def test_moves_that_close_the_gap_or_hold_it_are_fine(self):
        apart(self.g, 5)
        self.assertIsNone(self.g.refusal(0, "l"))
        self.assertIsNone(self.g.refusal(1, "h"))
        self.assertIsNone(self.g.refusal(0, "."))

    def test_a_wall_between_you_is_the_long_way_round(self):
        g = self.g
        a, b = g.players
        # A 3-tall wall between you, open rows above and below it: two tiles apart in a
        # straight line, but four steps of walking.
        x, y = a.x, a.y
        for dy in (-2, -1, 1, 2):
            for xx in range(x - 1, x + 4):
                g.level.tiles[y + dy][xx] = "."
        for dy in (-1, 0, 1):
            g.level.tiles[y + dy][x + 1] = "#"
        b.x = x + 2
        self.assertEqual(g.chain_distance(), 4)

    def test_the_chain_can_kill(self):
        g = self.g
        apart(g, 5)
        g.hp = 2
        rounds(g, [".."])
        self.assertTrue(g.dead)
        self.assertEqual(g.killed_by, "chain")

    def test_death_says_the_chain(self):
        g = self.g
        apart(g, 5)
        g.hp = 1
        rounds(g, [".."])
        self.assertIn("killed by the chain", " ".join(g.messages))

    def test_chain_path_joins_the_players(self):
        apart(self.g, 4)
        a, b = self.g.players
        path = self.g.chain_path()
        self.assertEqual(len(path), 3)  # the tiles between them
        self.assertTrue(all(a.x < x < b.x for x, _ in path))


class PlanningTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(curses, "color_pair", lambda n: n << 8, create=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.g = ChainedGame(3, names=("Star", "Bob"))
        open_hall(self.g)
        apart(self.g, 4)

    def test_player_two_is_checked_against_where_player_one_will_be(self):
        # Alone each move is fine (the gap goes to 5), but both together make it 6.
        self.assertIsNone(self.g.refusal(0, "h"))
        self.assertIsNone(self.g.refusal(1, "l"))
        self.assertEqual(self.g.refusal_after(1, "l", {0: "h"}), "The chain is taut.")
        self.assertIsNone(self.g.refusal_after(1, "l", {}))
        self.assertIsNone(self.g.refusal_after(1, "h", {0: "h"}))

    def test_player_two_cant_pick_the_tile_player_one_is_taking(self):
        g = ChainedGame(3, names=("Star", "Bob"))
        open_hall(g)
        a, b = g.players
        a.x, b.x = a.x, a.x + 2  # one empty tile between them
        self.assertEqual(g.refusal_after(1, "h", {0: "l"}), "Star is moving there.")

    def test_choose_round_refuses_the_pair_move_and_asks_again(self):
        from deepdelve import ui
        from .test_ui_submit import FakeWin
        win = FakeWin([ord("a"), curses.KEY_RIGHT, ord("0")])
        self.assertEqual(ui.choose_round(win, self.g), {0: "h", 1: "."})
        self.assertIn("The chain is taut.", self.g.messages)

    def test_a_pick_made_first_is_dropped_if_the_other_player_makes_it_impossible(self):
        from deepdelve import ui
        from .test_ui_submit import FakeWin
        win = FakeWin([curses.KEY_RIGHT, ord("a"), ord("0")])  # Bob picks first, then Star
        self.assertEqual(ui.choose_round(win, self.g), {0: "h", 1: "."})
        self.assertIn("The chain is taut. Bob, pick again.", self.g.messages)


class SharedLifeTests(unittest.TestCase):
    def setUp(self):
        self.g = ChainedGame(4, names=("Star", "Bob"))
        open_hall(self.g)

    def aware_rat_next_to(self, p, dmg=3, hp=99):
        g = self.g
        g.monsters = [Monster(RAT, p.x, p.y - 1, hp, dmg, aware=True)]
        g.level.tiles[p.y - 1][p.x] = "."

    def test_a_hit_on_either_player_comes_off_the_pool(self):
        for who in (0, 1):
            g = ChainedGame(4)
            open_hall(g)
            m = Monster(RAT, 0, 0, 99, 5, aware=True)
            p = g.players[who]
            g.level.tiles[p.y - 1][p.x] = "."
            m.x, m.y = p.x, p.y - 1
            g.monsters = [m]
            rounds(g, [".."])
            self.assertLess(g.hp, START_HP, who)

    def test_run_ends_when_the_pool_empties_and_nobody_revives(self):
        g = self.g
        g.hp = 1
        self.aware_rat_next_to(g.players[0], dmg=9)
        rounds(g, [".."])
        self.assertTrue(g.dead)
        self.assertEqual(g.hp, 0)
        self.assertEqual(g.killed_by, "rat")

    def test_potions_are_shared(self):
        g = self.g
        g.potions, g.hp = 1, 10
        self.assertIsNone(g.refusal(1, "p"))
        rounds(g, [".p"])  # Bob drinks the pair's potion
        self.assertEqual((g.potions, g.hp), (0, 20))
        self.assertEqual(g.refusal(0, "p"), "You have no potions.")

    def test_no_drinking_at_full_health(self):
        g = self.g
        g.potions = 1
        self.assertEqual(g.refusal(0, "p"), "You are already at full health.")

    def test_picking_up_a_potion_adds_to_the_shared_count(self):
        g = self.g
        a = g.players[0]
        g.items = {(a.x - 1, a.y): "potion"}
        rounds(g, ["h."])
        self.assertEqual(g.potions, 1)

    def test_a_charm_raises_the_pool(self):
        g = self.g
        a = g.players[0]
        g.items = {(a.x - 1, a.y): "charm"}
        rounds(g, ["h."])
        self.assertEqual((g.max_hp, g.hp), (START_HP + 3, START_HP + 3))

    def test_going_down_grows_and_heals_the_pool(self):
        g = self.g
        g.hp = 10
        g.keys = KEYS_NEEDED
        g.descend()
        self.assertEqual(g.max_hp, START_HP + 4)
        self.assertEqual(g.hp, 10 + round((START_HP + 4) * 0.4))
        self.assertEqual(g.depth, 1)


class StairsTests(unittest.TestCase):
    def test_both_must_be_at_the_stairs(self):
        g = ChainedGame(5, names=("Star", "Bob"))
        g.keys = KEYS_NEEDED
        sx, sy = g.level.stairs
        near = next((sx + dx, sy + dy) for dx, dy in DIRS8
                    if g.level.walkable(sx + dx, sy + dy) and g.level.tile(sx + dx, sy + dy) != STAIRS)
        g.players[0].x, g.players[0].y = near
        step = next(k for k, d in ACTIONS.items() if d == (sx - near[0], sy - near[1]))
        self.assertEqual(g.refusal(0, step), "Wait for Bob at the stairs.")


class ReplayTests(unittest.TestCase):
    def test_replay_matches_a_bot_run(self):
        from .coopbot import play_bot
        g = play_bot(1, cls=ChainedGame)
        self.assertTrue(g.dead)
        r = replay_chained(1, g.actions)
        self.assertEqual((r.depth, r.turns, r.hp, r.killed_by),
                         (g.depth, g.turns, g.hp, g.killed_by))

    def test_replay_rejects_half_a_round(self):
        with self.assertRaises(ValueError):
            replay_chained(1, "...")


if __name__ == "__main__":
    unittest.main()
