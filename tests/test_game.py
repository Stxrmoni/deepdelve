import unittest

from deepdelve.game import (
    KEYS_NEEDED,
    MONSTER_KINDS,
    Game,
    Monster,
    depth_label,
    monster_count,
    scaled_stats,
)
from deepdelve.mapgen import DIRS8


def free_neighbour(g: Game):
    """A walkable, empty floor tile next to the player."""
    for dx, dy in DIRS8:
        x, y = g.px + dx, g.py + dy
        if g.level.tile(x, y) == "." and not g.monster_at(x, y) and (x, y) not in g.items:
            return dx, dy
    raise AssertionError("player boxed in")


class DepthTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(depth_label(0), "Entrance")
        self.assertEqual(depth_label(1), "100m")
        self.assertEqual(depth_label(7), "700m")

    def test_entrance_has_no_monsters(self):
        for seed in range(20):
            self.assertEqual(Game(seed).monsters, [])

    def test_difficulty_increases_with_depth(self):
        counts = [monster_count(d) for d in range(1, 15)]
        self.assertEqual(counts, sorted(counts))
        self.assertGreater(counts[-1], counts[0])
        rat = MONSTER_KINDS[0]
        self.assertGreater(scaled_stats(rat, 10), scaled_stats(rat, 1))

    def test_deeper_levels_spawn_monsters(self):
        g = Game(3)
        g.keys = KEYS_NEEDED
        g.descend()
        self.assertEqual(g.depth, 1)
        self.assertGreater(len(g.monsters), 0)
        self.assertTrue(all(m.kind.min_depth <= 1 for m in g.monsters))


class KeyAndStairsTests(unittest.TestCase):
    def setUp(self):
        self.g = Game(7)

    def _stand_next_to_stairs(self):
        sx, sy = self.g.level.stairs
        for dx, dy in DIRS8:
            if self.g.level.tile(sx + dx, sy + dy) == ".":
                self.g.px, self.g.py = sx + dx, sy + dy
                return -dx, -dy
        raise AssertionError("stairs have no floor next to them")

    def test_stairs_sealed_without_keys(self):
        step = self._stand_next_to_stairs()
        self.g.keys = KEYS_NEEDED - 1
        self.assertFalse(self.g.move_player(*step))
        self.assertEqual(self.g.depth, 0)
        self.assertIn("sealed", self.g.messages[-1])

    def test_stairs_open_with_all_keys(self):
        step = self._stand_next_to_stairs()
        self.g.keys = KEYS_NEEDED
        self.assertTrue(self.g.move_player(*step))
        self.assertEqual(self.g.depth, 1)
        self.assertEqual(self.g.keys, 0, "keys reset on the new level")

    def test_picking_up_a_key(self):
        key = self.g.level.keys[0]
        for dx, dy in DIRS8:
            x, y = key[0] - dx, key[1] - dy
            if self.g.level.tile(x, y) == "." and (x, y) not in self.g.items:
                self.g.px, self.g.py = x, y
                self.g.move_player(dx, dy)
                break
        self.assertEqual(self.g.keys, 1)
        self.assertNotIn(key, self.g.items)


class CombatTests(unittest.TestCase):
    def _game_with_monster(self, hp=3, dmg=2):
        g = Game(11)
        dx, dy = free_neighbour(g)
        m = Monster(MONSTER_KINDS[0], g.px + dx, g.py + dy, hp, dmg, aware=True)
        g.monsters.append(m)
        return g, m, (dx, dy)

    def test_walking_into_monster_attacks_it(self):
        g, m, step = self._game_with_monster(hp=100)
        start = (g.px, g.py)
        g.move_player(*step)
        self.assertEqual((g.px, g.py), start, "attacking doesn't move you")
        self.assertLess(m.hp, 100)

    def test_killing_a_monster(self):
        g, m, step = self._game_with_monster(hp=1)
        g.move_player(*step)
        self.assertNotIn(m, g.monsters)
        self.assertEqual(g.kills, 1)

    def test_adjacent_monster_hits_back(self):
        g, m, _ = self._game_with_monster(hp=100, dmg=3)
        hp = g.hp
        g.wait()
        self.assertLess(g.hp, hp)

    def test_death(self):
        g, m, _ = self._game_with_monster(hp=100, dmg=50)
        g.wait()
        self.assertTrue(g.dead)
        self.assertEqual(g.killed_by, "rat")
        self.assertFalse(g.move_player(1, 0))

    def test_aware_monster_chases(self):
        g = Game(11)
        # put a rat a few steps away along a known path
        from deepdelve.mapgen import distance_map
        dist = distance_map(g.level, (g.px, g.py))
        far = next(p for p, d in dist.items() if d == 4 and p not in g.items)
        m = Monster(MONSTER_KINDS[0], far[0], far[1], 50, 1, aware=True)
        g.monsters.append(m)
        g.wait()
        self.assertEqual(distance_map(g.level, (g.px, g.py))[(m.x, m.y)], 3)


class PotionTests(unittest.TestCase):
    def test_potion_heals(self):
        g = Game(5)
        g.potions = 1
        g.hp = 5
        self.assertTrue(g.drink_potion())
        self.assertEqual(g.hp, 15)
        self.assertEqual(g.potions, 0)

    def test_no_potion_no_turn(self):
        g = Game(5)
        g.hp = 5
        self.assertFalse(g.drink_potion())
        self.assertEqual(g.turns, 0)


class SeedTests(unittest.TestCase):
    def test_same_seed_same_game(self):
        a, b = Game(99), Game(99)
        self.assertEqual(a.level.tiles, b.level.tiles)
        self.assertEqual(a.items, b.items)


if __name__ == "__main__":
    unittest.main()
