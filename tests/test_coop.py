import unittest

from deepdelve.coop import CoopGame
from deepdelve.game import KEYS_NEEDED, Monster, MONSTER_KINDS, monster_count
from deepdelve.mapgen import DIRS8, STAIRS, WALL
from deepdelve.runlog import ACTION_KEYS, replay_coop

RAT = MONSTER_KINDS[0]


def rounds(g, pairs):
    """Play rounds from strings like 'l.' (player 1's action, player 2's action)."""
    for pair in pairs:
        it = iter(pair)
        g.play_round(lambda i: next(it))


class SetupTests(unittest.TestCase):
    def test_two_players_start_apart_on_floor(self):
        g = CoopGame(1)
        a, b = g.players
        self.assertNotEqual((a.x, a.y), (b.x, b.y))
        self.assertTrue(g.level.walkable(a.x, a.y) and g.level.walkable(b.x, b.y))
        self.assertLessEqual(max(abs(a.x - b.x), abs(a.y - b.y)), 1)
        self.assertEqual((a.glyph, b.glyph), ("@", "&"))

    def test_entrance_is_quiet_and_deeper_has_more_monsters(self):
        g = CoopGame(2)
        self.assertEqual(g.monsters, [])
        g.keys = KEYS_NEEDED
        g.descend()
        self.assertEqual(len(g.monsters), round(monster_count(1) * 1.5))

    def test_names(self):
        g = CoopGame(1, names=("Star", "Bob"))
        self.assertEqual([p.name for p in g.players], ["Star", "Bob"])


class RoundTests(unittest.TestCase):
    def test_round_is_one_turn_and_records_both_actions(self):
        g = CoopGame(3)
        rounds(g, ["..", ".."])
        self.assertEqual((g.turns, g.actions), (2, "...."))

    def test_monsters_act_once_per_round(self):
        g = CoopGame(4)
        g.keys = KEYS_NEEDED
        g.descend()
        a = g.players[0]
        # put one fast-asleep-but-aware rat next to player 1, remove the rest
        spot = next((a.x + dx, a.y + dy) for dx, dy in DIRS8
                    if g.level.walkable(a.x + dx, a.y + dy)
                    and (a.x + dx, a.y + dy) != (g.players[1].x, g.players[1].y))
        g.monsters = [Monster(RAT, spot[0], spot[1], 99, 1, aware=True)]
        hp = a.hp + g.players[1].hp
        rounds(g, [".."])
        self.assertIn(hp - (a.hp + g.players[1].hp), (1, 2))  # exactly one rat hit (1 or 2 dmg)

    def test_keys_are_shared(self):
        g = CoopGame(5)
        b = g.players[1]
        key = next(iter(k for k, v in g.items.items() if v == "key"))
        b.x, b.y = key[0] - 1, key[1]
        if not g.level.walkable(b.x, b.y):
            b.x, b.y = key[0] + 1, key[1]
        d = "l" if b.x < key[0] else "h"
        rounds(g, ["." + d])
        self.assertEqual(g.keys, 1)

    def test_useless_moves_are_refused_before_they_count(self):
        g = CoopGame(6)
        a = g.players[0]
        a.x, a.y = next((x, y) for y in range(1, g.level.height) for x in range(g.level.width)
                        if g.level.tile(x, y) == "." and g.level.tile(x, y - 1) == WALL)
        wall = next(c for c, d in ACTION_KEYS.items()
                    if g.level.tile(a.x + d[0], a.y + d[1]) == WALL)
        self.assertIsNotNone(g.refusal(0, wall))
        self.assertEqual(g.refusal(0, "p"), f"{a.name} has no potions.")
        self.assertIsNone(g.refusal(0, "."))


class RefusalFeedbackTests(unittest.TestCase):
    def test_second_players_blocked_move_says_why(self):
        g = CoopGame(1, names=("Star", "Bob"))
        a, b = g.players
        for x in range(3, 9):
            for y in range(3, 9):
                g.level.tiles[y][x] = "."
        g.monsters, g.items = [], {}
        a.x, a.y, b.x, b.y = 5, 5, 6, 6
        # Both are allowed when picked: Star south into (5,6), Bob west into (5,6).
        # Star moves first, so Bob's move is blocked.
        self.assertIsNone(g.refusal(1, "h"))
        g.messages.clear()
        rounds(g, ["jh"])
        self.assertEqual(((a.x, a.y), (b.x, b.y)), ((5, 6), (6, 6)))
        self.assertIn("Star is in the way.", g.messages)

    def test_item_never_spawns_under_a_start_cell(self):
        for seed in range(1500):
            g = CoopGame(seed)
            for p in g.players:
                self.assertNotIn((p.x, p.y), g.items, seed)


class DeathAndStairsTests(unittest.TestCase):
    def setUp(self):
        self.g = CoopGame(7, names=("Star", "Bob"))
        self.g.keys = KEYS_NEEDED

    def stand_next_to_stairs(self, p):
        sx, sy = self.g.level.stairs
        for dx, dy in DIRS8:
            c = (sx + dx, sy + dy)
            others = [(q.x, q.y) for q in self.g.players if q is not p]
            if self.g.level.walkable(*c) and self.g.level.tile(*c) != STAIRS and c not in others:
                p.x, p.y = c
                return next(k for k, d in ACTION_KEYS.items() if d == (-dx, -dy))
        raise AssertionError

    def test_stairs_need_living_partner_close(self):
        a, b = self.g.players
        step = self.stand_next_to_stairs(a)
        self.assertEqual(self.g.refusal(0, step), "Wait for Bob at the stairs.")
        self.stand_next_to_stairs(b)
        self.assertIsNone(self.g.refusal(0, step))
        rounds(self.g, [step + "."])
        self.assertEqual(self.g.depth, 1)
        self.assertEqual(self.g.actions, step)  # going down ended the round

    def test_fallen_player_is_skipped_then_revived_on_the_stairs(self):
        a, b = self.g.players
        b.hp, b.dead = 0, True
        rounds(self.g, ["."])  # only the living player acts
        self.assertEqual(self.g.actions, ".")
        step = self.stand_next_to_stairs(a)
        self.assertIsNone(self.g.refusal(0, step))  # dead partners don't have to come
        rounds(self.g, [step])
        self.assertFalse(b.dead)
        self.assertEqual(b.hp, b.max_hp // 2)
        self.assertFalse(self.g.dead)

    def test_run_ends_when_both_are_dead(self):
        for p in self.g.players:
            p.hp, p.dead = 0, True
        self.assertTrue(self.g.dead)

    def test_monster_chases_nearest_player(self):
        g = CoopGame(8)
        g.keys = KEYS_NEEDED
        g.descend()
        a, b = g.players
        m = g.monsters[0]
        target = g.target_for(m)
        da = g.walk_distance(a, m)
        db = g.walk_distance(b, m)
        self.assertIs(target, a if da <= db else b)


class ReplayTests(unittest.TestCase):
    def test_replay_matches_a_played_game(self):
        g = CoopGame(9)
        g.keys = KEYS_NEEDED
        moves = "hjklyubn.p"
        i = 0
        for _ in range(300):
            if g.dead:
                break

            def pick(p):
                nonlocal i
                for _ in range(10):
                    i += 1
                    c = moves[i * 7 % len(moves)]
                    if g.refusal(p, c) is None:
                        return c
                return "."
            g.play_round(pick)
        # g was given the keys, so re-play the same way
        r2 = CoopGame(9)
        r2.keys = KEYS_NEEDED
        it = iter(g.actions)
        while True:
            try:
                r2.play_round(lambda p: next(it))
            except StopIteration:
                break
        self.assertEqual((r2.depth, r2.turns, r2.kills, [(p.x, p.y, p.hp) for p in r2.players]),
                         (g.depth, g.turns, g.kills, [(p.x, p.y, p.hp) for p in g.players]))

    def test_replay_of_plain_rounds(self):
        g = CoopGame(9)
        rounds(g, ["..", "l.", ".h"])
        r = replay_coop(9, g.actions)
        self.assertEqual((r.turns, [(p.x, p.y) for p in r.players]),
                         (g.turns, [(p.x, p.y) for p in g.players]))

    def test_replay_rejects_half_a_round(self):
        with self.assertRaises(ValueError):
            replay_coop(1, "...")

    def test_replay_rejects_unknown_action(self):
        with self.assertRaises(ValueError):
            replay_coop(1, ".x")


if __name__ == "__main__":
    unittest.main()
