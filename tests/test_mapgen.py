"""The terrain generator: same seed, same terrain; mirrored, any size, bases and no items."""

import unittest

from friendslop import mapgen
from friendslop.mapfile import format_map, parse_map
from friendslop.rules import TERRAIN_SYMBOLS, find_bases, king_distance

SIZES = [(25, 25), (40, 20), (7, 3), (2, 2)]
SEEDS = range(20)


class GeneratorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grids = {(seed, w, h): mapgen.generate(seed, w, h) for seed in SEEDS for w, h in SIZES}

    def test_same_seed_same_terrain_different_seeds_differ(self):
        self.assertEqual(mapgen.generate(7), self.grids[(7, 25, 25)])
        self.assertEqual(len({tuple(self.grids[(seed, 25, 25)]) for seed in SEEDS}), len(SEEDS))

    def test_shape_and_symbols(self):
        for (seed, w, h), grid in self.grids.items():
            self.assertEqual(len(grid), h, (seed, w, h))
            for row in grid:
                self.assertEqual(len(row), w, (seed, w, h))
                self.assertLessEqual(set(row), TERRAIN_SYMBOLS, (seed, w, h))

    def test_mirrored(self):
        swap = {"A": "B", "B": "A"}
        for key, grid in self.grids.items():
            _, w, h = key
            for y in range(h):
                for x in range(w):
                    sym = grid[y][x]
                    self.assertEqual(grid[h - 1 - y][w - 1 - x], swap.get(sym, sym), (key, x, y))

    def test_bases_in_the_corners_with_plains_around(self):
        for key, grid in self.grids.items():
            _, w, h = key
            bases = find_bases(grid)
            self.assertEqual(bases, {"a": (0, 0), "b": (w - 1, h - 1)}, key)
            self.assertEqual("".join(grid).count("A") + "".join(grid).count("B"), 2, key)
            for base in bases.values():
                ring = [
                    grid[y][x]
                    for y in range(h)
                    for x in range(w)
                    if 0 < king_distance((x, y), base) <= mapgen.BASE_RING and grid[y][x] not in "AB"
                ]
                self.assertLessEqual(set(ring), {"."}, key)

    def test_there_is_varied_terrain_and_obstacles(self):
        symbols = set("".join(self.grids[(0, 25, 25)]))
        self.assertTrue({"f", "h"} & symbols)
        self.assertTrue({"~", "#", ":"} & symbols)

    def test_too_small(self):
        with self.assertRaisesRegex(ValueError, "at least 2 tiles each way, not 1x5"):
            mapgen.generate(0, 1, 5)

    def test_the_map_file_has_terrain_and_no_items(self):
        grid = self.grids[(1, 40, 20)]
        text = format_map(grid, header=["a header"])
        self.assertTrue(text.startswith("; a header\n"))
        self.assertEqual(parse_map(text), (grid, {}))

    def test_items_round_trip(self):
        grid = self.grids[(2, 25, 25)]
        items = {(3, 2): "rope", (12, 12): "relic", (0, 24): "bridge kit"}
        self.assertEqual(parse_map(format_map(grid, items)), (grid, items))


if __name__ == "__main__":
    unittest.main()
