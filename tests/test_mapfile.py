import unittest

from mapfile import MapError, parse_map
from tests.helpers import GRID, MAP_ITEMS, SAMPLE_MAP

SAMPLE_TEXT = SAMPLE_MAP.read_text()


def parse_variant(old, new):
    """Parse the sample map with one piece of text replaced."""
    assert old in SAMPLE_TEXT, old
    return parse_map(SAMPLE_TEXT.replace(old, new, 1))


class SampleMapTest(unittest.TestCase):
    def test_size_and_bases(self):
        self.assertEqual(len(GRID), 25)
        self.assertTrue(all(len(row) == 25 for row in GRID))
        self.assertEqual(GRID[0][0], "A")
        self.assertEqual(GRID[24][24], "B")

    def test_items(self):
        self.assertEqual(len(MAP_ITEMS), 25)
        self.assertEqual(MAP_ITEMS[(3, 2)], "rope")
        self.assertEqual(MAP_ITEMS[(2, 17)], "bridge kit")
        self.assertEqual(list(MAP_ITEMS.values()).count("relic"), 7)

    def test_centre_relic_is_on_hills(self):
        self.assertEqual(MAP_ITEMS[(12, 12)], "relic")
        self.assertEqual(GRID[12][12], "h")

    def test_map_is_point_symmetric(self):
        for (x, y), name in MAP_ITEMS.items():
            self.assertEqual(MAP_ITEMS.get((24 - x, 24 - y)), name)
        for y in range(25):
            for x in range(25):
                a, b = GRID[y][x], GRID[24 - y][24 - x]
                if {a, b} != {"A", "B"}:
                    self.assertEqual(a, b, (x, y))


class MapErrorTest(unittest.TestCase):
    def assertMapError(self, old, new, text_part, line=None):
        with self.assertRaises(MapError) as ctx:
            parse_variant(old, new)
        self.assertIn(text_part, ctx.exception.message)
        if line is not None:
            self.assertEqual(ctx.exception.line, line)

    def test_unknown_item(self):
        self.assertMapError("3  2   rope", "3  2   banana", "unknown item 'banana'", line=38)

    def test_duplicate_tile(self):
        self.assertMapError("3  2   rope", "3  2   rope\n3 2 relic", "already a rope at (3, 2)", line=39)

    def test_off_the_map(self):
        self.assertMapError("3  2   rope", "30 2   rope", "off the 25x25 map", line=38)

    def test_bad_item_line(self):
        self.assertMapError("3  2   rope", "rope at 3 2", "expected 'x y name'", line=38)

    def test_item_symbol_in_terrain(self):
        self.assertMapError("A......:.....:..~........", "A..r...:.....:..~........",
                            "unknown terrain r", line=7)

    def test_row_too_short(self):
        self.assertMapError("A......:.....:..~........", "A......:.....:..~.......",
                            "row 0 has 24 tiles", line=7)

    def test_missing_row(self):
        self.assertMapError("A......:.....:..~........\n", "", "needs 25 rows, found 24")

    def test_unknown_section(self):
        self.assertMapError("[items]", "[stuff]", "unknown section [stuff]")

    def test_text_before_any_section(self):
        with self.assertRaises(MapError) as ctx:
            parse_map("A....\n" + SAMPLE_TEXT)
        self.assertEqual(ctx.exception.line, 1)

    def test_item_names_ignore_case_and_extra_spaces(self):
        _, items = parse_variant("2  17  bridge kit", "2 17   Bridge   Kit")
        self.assertEqual(items[(2, 17)], "bridge kit")

    def test_error_message_names_file_and_line(self):
        with self.assertRaises(MapError) as ctx:
            parse_map("oops", source="my.txt")
        self.assertEqual(str(ctx.exception), "my.txt:1: expected a [terrain] or [items] section first.")


if __name__ == "__main__":
    unittest.main()
