"""Spot checks of message wording. The game logic itself is tested in test_game.py."""

import unittest

from friendslop import game as g
from friendslop import text
from tests.helpers import FOREST, ROPE, give, new_game


def message_of(action):
    try:
        return text.message(action())
    except g.ActionRefused as e:
        return text.message(e)


class TextTest(unittest.TestCase):
    def test_move_with_ap_note_and_item_hint(self):
        game = new_game(alice=(2, 2))
        self.assertEqual(
            message_of(lambda: game.move("alice", "e")),
            "alice moved to (3, 2) (-1 AP, 19 left). There is a rope here (:pick).",
        )

    def test_no_ap_note_when_ap_is_off(self):
        game = new_game(ap_enabled=False)
        self.assertEqual(message_of(lambda: game.move("alice", "se")), "alice moved to (1, 1).")

    def test_blocked_messages(self):
        game = new_game(alice=(6, 0))
        self.assertEqual(message_of(lambda: game.move("alice", "e")), "alice can't move: chasm at (7,0).")
        self.assertEqual(message_of(lambda: game.move("alice", "n")), "alice can't move: edge of the map.")

    def test_not_enough_ap(self):
        game = new_game(alice=(FOREST[0] - 1, FOREST[1]))
        game.ap["alice"] = 1
        self.assertEqual(
            message_of(lambda: game.move("alice", "e")), "alice needs 2 AP to move to (2, 4) but has 1."
        )
        game.players["alice"] = ROPE
        game.ap["alice"] = 0
        self.assertEqual(message_of(lambda: game.pick("alice")), "alice needs 1 AP to pick up but has 0.")

    def test_throw_onto_base_and_delivery(self):
        game = new_game(alice=(1, 0))
        give(game, "alice", "rope")
        self.assertEqual(
            message_of(lambda: game.throw("alice", g.BASE)),
            "alice threw the rope 1 tile onto base A (-2 AP, 18 left). "
            "The rope is delivered to base A! The team can now cross rivers.",
        )

    def test_plural_item_name(self):
        game = new_game(alice=(1, 1))
        give(game, "alice", "boots")
        self.assertTrue(
            message_of(lambda: game.move("alice", "nw")).endswith(
                "The boots are delivered to base A! It has no effect yet."
            )
        )

    def test_win_message(self):
        game = new_game(alice=(1, 1))
        game.teams["a"].delivered += ["relic"] * 3
        give(game, "alice", "relic")
        self.assertIn("That's 4 relics: TEAM A WINS on day 1!", message_of(lambda: game.move("alice", "nw")))

    def test_team_b_messages(self):
        game = new_game(erin=(23, 23), frank=(19, 19))
        game.teams["b"].delivered += ["relic"] * 3
        give(game, "erin", "relic")
        self.assertIn(
            "The relic is delivered to base B! That's 4 relics: TEAM B WINS on day 1!",
            message_of(lambda: game.move("erin", "se")),
        )
        give(game, "frank", "relic")
        self.assertEqual(
            message_of(lambda: game.throw("frank", g.BASE)),
            "Base B is 5 tiles away; a relic (weight 3) only flies 4.",
        )
        game.players["frank"] = (20, 20)
        self.assertEqual(
            message_of(lambda: game.throw("frank", g.BASE)),
            "frank threw the relic 4 tiles onto base B (-2 AP, 18 left). The relic is delivered to "
            "base B! Relics delivered: 5 (team B has already won).",
        )

    def test_other_team_already_won(self):
        game = new_game(alice=(1, 1))
        game.winner = "b"
        give(game, "alice", "relic")
        self.assertIn(
            "Relics delivered: 1 (team B has already won).", message_of(lambda: game.move("alice", "nw"))
        )

    def test_not_teammate(self):
        game = new_game(erin=(1, 1))
        give(game, "alice", "rope")
        self.assertEqual(
            message_of(lambda: game.throw("alice", "erin")),
            "alice can only throw to teammates, and erin is on the other team.",
        )

    def test_out_of_range(self):
        game = new_game(alice=(10, 1), bob=(15, 1))
        give(game, "alice", "relic")
        self.assertEqual(
            message_of(lambda: game.throw("alice", "bob")),
            "bob is 5 tiles away; a relic (weight 3) only flies 4.",
        )

    def test_day_messages(self):
        self.assertEqual(
            text.message(new_game().end_day()), "Day 2 begins. Everyone gets +20 AP, up to their team's cap."
        )
        started = g.DayStarted(day=5, days=3, gain=60, ap={}, ap_enabled=True)
        self.assertEqual(
            text.message(started),
            "Day 5 begins (3 days have passed). Everyone gets +60 AP, up to their team's cap.",
        )
        self.assertEqual(
            text.message(new_game(ap_enabled=False).end_day()), "Day 2 begins. (AP is switched off.)"
        )

    def test_describe(self):
        game = new_game()
        self.assertEqual(text.describe(game, (0, 0)), "base A")
        self.assertEqual(text.describe(game, ROPE), "plains, rope here")
        self.assertEqual(text.describe(game, FOREST), "forest")


if __name__ == "__main__":
    unittest.main()
