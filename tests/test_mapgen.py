import random
import unittest

from deepdelve.mapgen import FLOOR, STAIRS, distance_map, generate


class MapGenTests(unittest.TestCase):
    def test_everything_reachable_across_many_seeds(self):
        for seed in range(200):
            level = generate(random.Random(seed))
            dist = distance_map(level, level.start)
            self.assertIn(level.stairs, dist, f"seed {seed}: stairs unreachable")
            for key in level.keys:
                self.assertIn(key, dist, f"seed {seed}: key {key} unreachable")

    def test_five_distinct_keys_on_floor(self):
        for seed in range(50):
            level = generate(random.Random(seed))
            self.assertEqual(len(level.keys), 5)
            self.assertEqual(len(set(level.keys)), 5)
            for x, y in level.keys:
                self.assertEqual(level.tile(x, y), FLOOR)
                self.assertNotEqual((x, y), level.start)

    def test_stairs_tile_placed(self):
        level = generate(random.Random(1))
        self.assertEqual(level.tile(*level.stairs), STAIRS)
        self.assertNotEqual(level.stairs, level.start)

    def test_same_seed_same_map(self):
        a = generate(random.Random(42))
        b = generate(random.Random(42))
        self.assertEqual(a.tiles, b.tiles)
        self.assertEqual(a.keys, b.keys)


if __name__ == "__main__":
    unittest.main()
