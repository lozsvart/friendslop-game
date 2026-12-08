"""The terrain generator: same seed, same terrain; mirrored, with bases and no items."""

import unittest

from friendslop import mapgen
from friendslop.mapfile import format_map, parse_map
from friendslop.rules import BASES, SIZE, TERRAIN_SYMBOLS, king_distance

SEEDS = range(50)


class GeneratorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.grids = {seed: mapgen.generate(seed) for seed in SEEDS}

    def test_same_seed_same_terrain_different_seeds_differ(self):
        self.assertEqual(mapgen.generate(7), self.grids[7])
        self.assertEqual(len({tuple(grid) for grid in self.grids.values()}), len(SEEDS))

    def test_shape_and_symbols(self):
        for seed, grid in self.grids.items():
            self.assertEqual(len(grid), SIZE, seed)
            for row in grid:
                self.assertEqual(len(row), SIZE, seed)
                self.assertLessEqual(set(row), TERRAIN_SYMBOLS, seed)

    def test_mirrored(self):
        swap = {"A": "B", "B": "A"}
        for seed, grid in self.grids.items():
            for y in range(SIZE):
                for x in range(SIZE):
                    sym = grid[y][x]
                    self.assertEqual(grid[SIZE - 1 - y][SIZE - 1 - x], swap.get(sym, sym), (seed, x, y))

    def test_bases_in_the_corners_with_plains_around_and_a_plain_centre(self):
        for seed, grid in self.grids.items():
            for team, base in BASES.items():
                self.assertEqual(grid[base[1]][base[0]], team.upper(), seed)
                ring = [
                    grid[y][x]
                    for y in range(SIZE)
                    for x in range(SIZE)
                    if 0 < king_distance((x, y), base) <= mapgen.BASE_RING
                ]
                self.assertEqual(set(ring), {"."}, seed)
            self.assertEqual(grid[12][12], ".", seed)

    def test_there_is_varied_terrain_and_obstacles(self):
        symbols = set("".join(self.grids[0]))
        self.assertTrue({"f", "h"} & symbols)
        self.assertTrue({"~", "#", ":"} & symbols)

    def test_the_map_file_has_terrain_and_no_items(self):
        text = format_map(self.grids[1], header=["a header"])
        self.assertTrue(text.startswith("; a header\n"))
        self.assertEqual(parse_map(text), (self.grids[1], {}))

    def test_items_round_trip(self):
        items = {(3, 2): "rope", (12, 12): "relic", (0, 24): "bridge kit"}
        self.assertEqual(parse_map(format_map(self.grids[2], items)), (self.grids[2], items))


if __name__ == "__main__":
    unittest.main()
