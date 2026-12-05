import unittest

from friendslop import game as g
from friendslop.commands import CommandError, run_command
from tests.helpers import ROPE, give, new_game


class CommandTest(unittest.TestCase):
    def test_empty_line_does_nothing(self):
        self.assertIsNone(run_command(new_game(), "alice", "   "))

    def test_unknown_command(self):
        with self.assertRaises(CommandError) as ctx:
            run_command(new_game(), "alice", "dance")
        self.assertEqual(str(ctx.exception), "Not a command: dance  (commands: pick, drop, throw, turn)")

    def test_commands_ignore_case_and_spaces(self):
        game = new_game(alice=ROPE)
        self.assertIsInstance(run_command(game, "alice", "  PICK "), g.Picked)

    def test_drop_and_turn(self):
        game = new_game()
        give(game, "alice", "rope")
        self.assertIsInstance(run_command(game, "alice", "drop"), g.Dropped)
        self.assertIsInstance(run_command(game, "alice", "turn"), g.DayStarted)


class ThrowCommandTest(unittest.TestCase):
    def throw(self, line, **positions):
        game = new_game(**positions)
        give(game, "alice", "rope")
        return run_command(game, "alice", line)

    def test_without_target_throws_to_the_only_teammate(self):
        game = g.Game.new(new_game().grid, {}, roster={"a": ["alice", "bob"], "b": ["erin"]})
        give(game, "alice", "rope")
        self.assertEqual(run_command(game, "alice", "throw").target, "bob")

    def test_needs_target_with_several_teammates(self):
        with self.assertRaises(CommandError) as ctx:
            self.throw("throw")
        self.assertEqual(str(ctx.exception), "Throw to whom? :throw <bob|carol|dave|base>")

    def test_target_by_name_or_number(self):
        self.assertEqual(self.throw("throw bob").target, "bob")
        self.assertEqual(self.throw("throw BOB").target, "bob")
        self.assertEqual(self.throw("throw 2").target, "bob")
        self.assertEqual(self.throw("throw 4", dave=(1, 1)).target, "dave")

    def test_numbers_count_within_the_team(self):
        game = new_game(erin=(20, 20), frank=(21, 21))
        give(game, "erin", "rope")
        self.assertEqual(run_command(game, "erin", "throw 2").target, "frank")

    def test_base_target(self):
        self.assertEqual(self.throw("throw base", alice=(2, 2)).target, g.BASE)

    def test_throw_to_yourself_is_refused_by_the_game(self):
        with self.assertRaises(g.SelfThrow):
            self.throw("throw 1")

    def test_unknown_player(self):
        with self.assertRaises(CommandError) as ctx:
            self.throw("throw zed")
        self.assertEqual(str(ctx.exception), "No player called 'zed'. Teammates: bob, carol, dave")

    def test_out_of_range_number_is_an_unknown_player(self):
        with self.assertRaises(CommandError):
            self.throw("throw 5")

    def test_enemy_target_is_refused_by_the_game(self):
        with self.assertRaises(g.NotTeammate):
            self.throw("throw erin", erin=(1, 1))

    def test_empty_hands_reported_before_bad_target(self):
        with self.assertRaises(g.NotCarrying):
            run_command(new_game(), "alice", "throw zed")


if __name__ == "__main__":
    unittest.main()
