import unittest

from friendslop.views import UNSEEN, UnknownTeam, team_map
from tests.helpers import GRID, RELIC, ROPE, give, new_game, snapshot

SIZE = len(GRID)


def names(view):
    return [p["name"] for p in view["players"]]


class TeamMapTest(unittest.TestCase):
    def test_only_seen_tiles_show_terrain(self):
        view = team_map(new_game(), "a")
        self.assertEqual(len(view["terrain"]), SIZE)
        self.assertEqual((view["width"], view["height"]), (25, 25))
        self.assertEqual(view["terrain"][0], "A.." + UNSEEN * 22)
        self.assertEqual(view["terrain"][3], UNSEEN * SIZE)

    def test_moving_reveals_more_terrain(self):
        game = new_game()
        game.move("alice", "se")
        self.assertEqual(team_map(game, "a")["terrain"][3], "...." + UNSEEN * 21)

    def test_items_on_unseen_tiles_are_hidden(self):
        game = new_game()
        self.assertEqual(team_map(game, "a")["items"], [])
        game.teams["a"].seen.add(ROPE)
        self.assertEqual(team_map(game, "a")["items"], [{"x": 3, "y": 2, "name": "rope", "weight": 1}])

    def test_items_are_listed_row_by_row(self):
        game = new_game()
        game.teams["a"].seen |= {(x, y) for x in range(SIZE) for y in range(SIZE)}
        items = team_map(game, "a")["items"]
        self.assertEqual(len(items), 25)
        self.assertEqual([(i["y"], i["x"]) for i in items], sorted((i["y"], i["x"]) for i in items))

    def test_own_players_with_ap_and_carried_item(self):
        game = new_game(alice=(4, 2))
        give(game, "alice", "relic")
        game.ap["alice"] = 12
        players = team_map(game, "a")["players"]
        self.assertEqual(names(team_map(game, "a")), ["alice", "bob", "carol", "dave"])
        self.assertEqual(
            players[:2],
            [
                {
                    "name": "alice",
                    "team": "a",
                    "x": 4,
                    "y": 2,
                    "carrying": {"name": "relic", "weight": 3},
                    "ap": 12,
                },
                {"name": "bob", "team": "a", "x": 0, "y": 0, "carrying": None, "ap": 20},
            ],
        )

    def test_carried_item_is_not_listed_on_the_map(self):
        game = new_game(alice=RELIC)
        game.teams["a"].seen.add(RELIC)
        game.ap_enabled = False
        game.pick("alice")
        self.assertNotIn("relic", [i["name"] for i in team_map(game, "a")["items"]])

    def test_progress_fields(self):
        game = new_game(alice=(1, 1))
        give(game, "alice", "rope")
        game.move("alice", "nw")  # deliver the rope
        game.teams["a"].delivered += ["relic", "satchel"]
        view = team_map(game, "a")
        self.assertEqual(view["can_cross"], ["river"])
        self.assertEqual(view["delivered"], ["rope", "relic", "satchel"])
        self.assertEqual(view["relics"], {"delivered": 1, "to_win": 4, "won": False, "winner": None})
        self.assertEqual((view["ap_cap"], view["vision_radius"], view["day"]), (45, 2, 1))
        self.assertEqual(view["base"], {"x": 0, "y": 0})

    def test_team_id_is_case_insensitive(self):
        self.assertEqual(team_map(new_game(), "A")["team"], "a")

    def test_unknown_team(self):
        with self.assertRaises(UnknownTeam):
            team_map(new_game(), "x")

    def test_view_does_not_change_the_game(self):
        game = new_game()
        before = snapshot(game)
        team_map(game, "a")
        team_map(game, "b")
        self.assertEqual(snapshot(game), before)


class TeamBViewTest(unittest.TestCase):
    def test_team_b_sees_its_own_corner(self):
        view = team_map(new_game(), "b")
        self.assertEqual(view["base"], {"x": 24, "y": 24})
        self.assertEqual(view["terrain"][24], UNSEEN * 22 + "..B")
        self.assertEqual(view["terrain"][0], UNSEEN * SIZE)
        self.assertEqual(names(view), ["erin", "frank", "grace", "heidi"])

    def test_progress_is_per_team(self):
        game = new_game()
        game.teams["a"].delivered += ["relic", "satchel"]
        game.teams["a"].unlocked.add("~")
        view = team_map(game, "b")
        self.assertEqual((view["delivered"], view["can_cross"], view["ap_cap"]), ([], [], 40))
        self.assertEqual(view["relics"]["delivered"], 0)

    def test_winner_is_shown_to_both_teams(self):
        game = new_game()
        game.winner = "b"
        self.assertEqual(
            team_map(game, "a")["relics"], {"delivered": 0, "to_win": 4, "won": False, "winner": "b"}
        )
        self.assertTrue(team_map(game, "b")["relics"]["won"])


class EnemyVisibilityTest(unittest.TestCase):
    def test_enemies_on_unseen_tiles_are_hidden(self):
        self.assertNotIn("erin", names(team_map(new_game(), "a")))

    def test_enemies_on_seen_tiles_are_shown_without_ap(self):
        game = new_game(erin=(2, 2))
        give(game, "erin", "relic")
        enemy = next(p for p in team_map(game, "a")["players"] if p["name"] == "erin")
        self.assertEqual(
            enemy, {"name": "erin", "team": "b", "x": 2, "y": 2, "carrying": {"name": "relic", "weight": 3}}
        )

    def test_an_enemy_walking_out_of_sight_disappears(self):
        game = new_game(erin=(2, 2))
        game.ap_enabled = False
        game.move("erin", "se")  # to (3,3): team A hasn't seen it
        self.assertNotIn("erin", names(team_map(game, "a")))


if __name__ == "__main__":
    unittest.main()
