"""The map generator: same seed, same map; every map playable, fair and gated."""

import unittest
from unittest import mock

from friendslop import mapcheck, mapgen
from friendslop.mapcheck import TIERS, half
from friendslop.mapfile import format_map, parse_map
from friendslop.rules import BASES

SEEDS = range(100)


class GeneratorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.maps = {seed: mapgen.generate(seed) for seed in SEEDS}

    def test_same_seed_same_map(self):
        self.assertEqual(mapgen.generate(7), self.maps[7])

    def test_different_seeds_different_maps(self):
        grids = {tuple(grid) for grid, _ in self.maps.values()}
        self.assertEqual(len(grids), len(SEEDS))

    def test_every_map_is_playable_and_symmetric(self):
        for seed, (grid, items) in self.maps.items():
            self.assertEqual(mapgen.problems(grid, items), [], seed)
            self.assertTrue(mapcheck.is_symmetric(grid, items), seed)

    def test_relics_are_behind_chasms(self):
        for seed, (grid, items) in self.maps.items():
            for team, base in BASES.items():
                before = mapcheck.reachable(grid, base, TIERS[2][1])
                after = mapcheck.reachable(grid, base, TIERS[3][1])
                for pos, name in items.items():
                    if name == "relic" and half(pos) == team:
                        self.assertTrue(pos not in before and pos in after, (seed, pos))

    def test_the_items_of_a_half(self):
        grid, items = self.maps[0]
        own = sorted(name for pos, name in items.items() if half(pos) == "a")
        self.assertEqual(
            own,
            sorted(
                ["rope", "pickaxe", "bridge kit", "relic", "relic", "relic"]
                + ["satchel", "vision lens", "boots", "toolkit", "satchel", "vision lens"]
            ),
        )
        self.assertEqual(sum(name == "relic" for name in items.values()), 7)

    def test_the_map_file_reads_back_the_same(self):
        for seed in (0, 1, 2):
            grid, items = self.maps[seed]
            self.assertEqual(parse_map(format_map(grid, items, ["a header"])), (grid, items))

    def test_gives_up_when_no_map_fits(self):
        with mock.patch.object(mapgen, "MAX_ATTEMPTS", 3), mock.patch.object(mapgen, "POCKET_KEEP_OUT", 30):
            with self.assertRaisesRegex(mapgen.MapGenError, "seed 1: no playable map after 3 attempts"):
                mapgen.generate(1)

    def test_a_draw_that_fails_the_check_is_retried(self):
        real = mapgen.problems
        calls = []

        def fail_first(grid, items):
            calls.append(1)
            return ["made up"] if len(calls) == 1 else real(grid, items)

        with mock.patch.object(mapgen, "problems", fail_first):
            grid, items = mapgen.generate(7)
        self.assertNotEqual((grid, items), self.maps[7])  # the second attempt's map
        self.assertEqual(mapgen.problems(grid, items), [])


if __name__ == "__main__":
    unittest.main()
