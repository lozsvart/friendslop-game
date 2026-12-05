import unittest

from friendslop.rules import SIZE
from friendslop.views import UNSEEN, TeamNotInGame, UnknownTeam, team_map
from tests.helpers import RELIC, ROPE, give, new_game


class TeamMapTest(unittest.TestCase):
    def test_only_seen_tiles_show_terrain(self):
        view = team_map(new_game(), "a")
        self.assertEqual(len(view["terrain"]), SIZE)
        self.assertEqual(view["terrain"][0], "A.." + UNSEEN * 22)
        self.assertEqual(view["terrain"][3], UNSEEN * SIZE)

    def test_moving_reveals_more_terrain(self):
        game = new_game()
        game.move("alice", "se")
        self.assertEqual(team_map(game, "a")["terrain"][3], "...." + UNSEEN * 21)

    def test_items_on_unseen_tiles_are_hidden(self):
        game = new_game()
        self.assertEqual(team_map(game, "a")["items"], [])
        game.seen.add(ROPE)
        self.assertEqual(team_map(game, "a")["items"], [{"x": 3, "y": 2, "name": "rope", "weight": 1}])

    def test_items_are_listed_row_by_row(self):
        game = new_game()
        game.seen |= {(x, y) for x in range(SIZE) for y in range(SIZE)}
        items = team_map(game, "a")["items"]
        self.assertEqual(len(items), 25)
        self.assertEqual([(i["y"], i["x"]) for i in items], sorted((i["y"], i["x"]) for i in items))

    def test_players_with_ap_and_carried_item(self):
        game = new_game(alice=(4, 2))
        give(game, "alice", "relic")
        game.ap["alice"] = 12
        players = team_map(game, "a")["players"]
        self.assertEqual(
            players,
            [
                {"name": "alice", "x": 4, "y": 2, "ap": 12, "carrying": {"name": "relic", "weight": 3}},
                {"name": "bob", "x": 0, "y": 0, "ap": 20, "carrying": None},
            ],
        )

    def test_carried_item_is_not_listed_on_the_map(self):
        game = new_game(alice=RELIC)
        game.seen.add(RELIC)
        game.ap_enabled = False
        game.pick("alice")
        self.assertNotIn("relic", [i["name"] for i in team_map(game, "a")["items"]])

    def test_progress_fields(self):
        game = new_game(alice=(1, 1))
        give(game, "alice", "rope")
        game.move("alice", "nw")  # deliver the rope
        game.delivered += ["relic", "satchel"]
        view = team_map(game, "a")
        self.assertEqual(view["can_cross"], ["river"])
        self.assertEqual(view["delivered"], ["rope", "relic", "satchel"])
        self.assertEqual(view["relics"], {"delivered": 1, "to_win": 4, "won": False})
        self.assertEqual((view["ap_cap"], view["vision_radius"], view["day"]), (45, 2, 1))
        self.assertEqual(view["base"], {"x": 0, "y": 0})

    def test_team_id_is_case_insensitive(self):
        self.assertEqual(team_map(new_game(), "A")["team"], "a")

    def test_team_b_is_not_in_the_game_yet(self):
        with self.assertRaises(TeamNotInGame) as ctx:
            team_map(new_game(), "b")
        self.assertEqual(str(ctx.exception), "team B isn't in the game yet")

    def test_unknown_team(self):
        with self.assertRaises(UnknownTeam):
            team_map(new_game(), "x")

    def test_view_does_not_change_the_game(self):
        from tests.helpers import snapshot

        game = new_game()
        before = snapshot(game)
        team_map(game, "a")
        self.assertEqual(snapshot(game), before)


if __name__ == "__main__":
    unittest.main()
