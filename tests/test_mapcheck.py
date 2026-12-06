"""The map checker: the sample map passes, and broken maps say what's wrong."""

import unittest

from friendslop import mapcheck
from friendslop.mapcheck import check_map, half, mirror
from tests.helpers import GRID, MAP_ITEMS, PICKAXE, ROPE


def edit(grid, changes):
    """A copy of grid with {(x, y): symbol} applied, mirrored onto team B's half too."""
    rows = [list(row) for row in grid]
    for (x, y), sym in changes.items():
        rows[y][x] = sym
        mx, my = mirror((x, y))
        rows[my][mx] = sym
    return ["".join(row) for row in rows]


def problems_with(grid=GRID, **changes):
    """check_map on the sample map with items moved: name=pos (mirrored for team B)."""
    items = dict(MAP_ITEMS)
    for name, pos in changes.items():
        name = name.replace("_", " ")
        for old in [p for p, n in items.items() if n == name and half(p) == "a"][:1]:
            del items[old], items[mirror(old)]
        items[pos] = items[mirror(pos)] = name
    return check_map(grid, items)


class SampleMapTest(unittest.TestCase):
    def test_the_sample_map_is_playable_and_symmetric(self):
        self.assertEqual(check_map(GRID, MAP_ITEMS), [])
        self.assertTrue(mapcheck.is_symmetric(GRID, MAP_ITEMS))

    def test_summary(self):
        lines = mapcheck.summary(GRID, MAP_ITEMS)
        self.assertTrue(lines[0].startswith("Team A from (0, 0): rope (3, 2) 3 AP, pickaxe (20, 1) 20 AP"))
        self.assertIn("relic (12, 12) 15 AP", lines[1])
        self.assertEqual(lines[2], "Obstacle tiles: rock wall 44, chasm 50, river 12")

    def test_halves_and_mirror(self):
        self.assertEqual(
            [half(p) for p in [(0, 0), (11, 13), (12, 12), (13, 11), (24, 24)]], ["a", "a", None, "b", "b"]
        )
        self.assertEqual(mirror((3, 2)), (21, 22))


class BrokenMapTest(unittest.TestCase):
    def test_a_gap_in_the_river_lets_the_pickaxe_out_early(self):
        grid = edit(GRID, {(16, 2): "."})  # the river line that keeps team A from the pickaxe
        self.assertIn(
            "team A: the pickaxe at (20, 1) can be reached with only nothing.", check_map(grid, MAP_ITEMS)
        )

    def test_a_pickaxe_in_the_open(self):
        self.assertIn(
            "team A: the pickaxe at (7, 5) can be reached with only nothing.", problems_with(pickaxe=(7, 5))
        )

    def test_a_walled_in_rope(self):
        found = problems_with(
            edit(GRID, {(x, y): "#" for x in range(2, 5) for y in range(1, 4) if (x, y) != ROPE})
        )
        self.assertIn("team A: the rope at (3, 2) can't be reached even with nothing.", found)
        self.assertTrue(any("tiles around the base must be plains" in p for p in found))

    def test_a_relic_in_the_open(self):
        found = problems_with(relic=(7, 5))
        self.assertIn("team A: the relic at (7, 5) can be reached with nothing unlocked.", found)

    def test_wrong_relic_count_and_missing_centre_relic(self):
        items = {p: n for p, n in MAP_ITEMS.items() if p != (12, 12)}
        self.assertEqual(
            check_map(GRID, items),
            ["the map needs 7 relics, not 6.", "the centre (12, 12) needs a relic."],
        )

    def test_bases_must_be_in_their_corners(self):
        grid = edit(GRID, {(0, 0): "."})
        self.assertEqual(
            check_map(grid, MAP_ITEMS)[:2], ["base A must be at (0, 0).", "base B must be at (24, 24)."]
        )

    def test_squeezing_through_a_corner(self):
        # A diagonal rock wall closes the corner off: stepping across it would squeeze
        # between two blocked tiles...
        plains = ["." * 25] * 25
        wall = {(x, 6 - x): "#" for x in range(7)}
        self.assertNotIn((4, 4), mapcheck.reachable(edit(plains, wall), (1, 1)))
        # ...until one wall tile is gone.
        self.assertIn((4, 4), mapcheck.reachable(edit(plains, {**wall, (3, 3): "."}), (1, 1)))

    def test_pacing(self):
        found = problems_with(rope=(7, 11))
        self.assertIn("team A: the rope at (7, 11) must be within 12 AP of the base.", found)

    def test_an_asymmetric_map_is_checked_for_both_teams(self):
        items = dict(MAP_ITEMS)
        del items[mirror(PICKAXE)]
        items[(17, 17)] = "pickaxe"
        self.assertFalse(mapcheck.is_symmetric(GRID, items))
        self.assertEqual(
            check_map(GRID, items), ["team B: the pickaxe at (17, 17) can be reached with only nothing."]
        )


if __name__ == "__main__":
    unittest.main()
