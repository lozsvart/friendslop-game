import unittest

from friendslop.rules import (
    EDGE,
    OBSTACLE,
    SQUEEZE,
    find_bases,
    height,
    king_distance,
    make_item,
    move_cost,
    on_map,
    reveal,
    throw_range,
    try_step,
    width,
)
from tests.helpers import FOREST, GRID, PLAINS


class TryStepTest(unittest.TestCase):
    def test_step_onto_plains(self):
        self.assertEqual(try_step(GRID, (0, 0), (1, 1)), ((1, 1), None))

    def test_edge_of_map(self):
        self.assertEqual(try_step(GRID, (0, 0), (-1, 0)), ((0, 0), EDGE))
        self.assertEqual(try_step(GRID, (24, 24), (1, 1)), ((24, 24), EDGE))

    def test_each_obstacle_blocks(self):
        self.assertEqual(try_step(GRID, (6, 0), (1, 0)), ((6, 0), OBSTACLE))  # chasm (7,0)
        self.assertEqual(try_step(GRID, (15, 0), (1, 0)), ((15, 0), OBSTACLE))  # river (16,0)
        self.assertEqual(try_step(GRID, (17, 5), (1, 0)), ((17, 5), OBSTACLE))  # rock wall (18,5)

    def test_unlocked_obstacle_can_be_crossed(self):
        self.assertEqual(try_step(GRID, (15, 0), (1, 0), {"~"}), ((16, 0), None))
        self.assertEqual(try_step(GRID, (15, 0), (1, 0), {"#", ":"}), ((15, 0), OBSTACLE))

    def test_no_diagonal_squeeze_between_two_obstacles(self):
        # (3,8) -> (4,7): both (4,8) and (3,7) are chasm.
        self.assertEqual(try_step(GRID, (3, 8), (1, -1)), ((3, 8), SQUEEZE))
        self.assertEqual(try_step(GRID, (3, 8), (1, -1), {":"}), ((4, 7), None))


class HelpersTest(unittest.TestCase):
    def test_king_distance(self):
        self.assertEqual(king_distance((0, 0), (3, 7)), 7)
        self.assertEqual(king_distance((5, 5), (5, 5)), 0)

    def test_throw_range_is_seven_minus_weight(self):
        self.assertEqual(throw_range(make_item("rope")), 6)
        self.assertEqual(throw_range(make_item("pickaxe")), 5)
        self.assertEqual(throw_range(make_item("relic")), 4)

    def test_move_cost_is_terrain_plus_carried_weight(self):
        self.assertEqual(move_cost(GRID, PLAINS), 1)
        self.assertEqual(move_cost(GRID, FOREST), 2)
        self.assertEqual(move_cost(GRID, FOREST, make_item("relic")), 5)
        self.assertEqual(move_cost(GRID, (16, 0)), 1)  # a crossed river costs like plains

    def test_reveal_stays_on_the_map(self):
        seen = set()
        reveal(GRID, seen, (0, 0), 2)
        self.assertEqual(seen, {(x, y) for x in range(3) for y in range(3)})
        seen = set()
        reveal(["A....", "....B"], seen, (4, 1), 2)  # a 5x2 map
        self.assertEqual(seen, {(x, y) for x in range(2, 5) for y in range(2)})

    def test_on_map_and_bases_of_a_rectangular_map(self):
        grid = ["..A....", ".......", "B......"]
        self.assertTrue(on_map(grid, 6, 2) and on_map(grid, 0, 0))
        self.assertFalse(on_map(grid, 7, 0) or on_map(grid, 0, 3) or on_map(grid, -1, 0))
        self.assertEqual(find_bases(grid), {"a": (2, 0), "b": (0, 2)})
        self.assertEqual((width(grid), height(grid)), (7, 3))
        self.assertEqual(find_bases(GRID), {"a": (0, 0), "b": (24, 24)})


if __name__ == "__main__":
    unittest.main()
