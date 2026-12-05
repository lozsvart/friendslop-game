"""HTTP tests for server.py. Skipped when Flask isn't installed (see requirements.txt)."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

from friendslop.service import GameService
from tests.helpers import GRID, MAP_ITEMS, ROPE

HAS_FLASK = importlib.util.find_spec("flask") is not None


@unittest.skipUnless(HAS_FLASK, "Flask isn't installed: .venv/bin/pip install -r requirements.txt")
class ServerTest(unittest.TestCase):
    def setUp(self):
        from friendslop.server import create_app

        self.tmp = tempfile.TemporaryDirectory()
        self.service = GameService(Path(self.tmp.name) / "state.json", GRID, MAP_ITEMS)
        self.client = create_app(self.service).test_client()

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def post(self, path, json=None, client=None):
        headers = {"X-Client": client} if client else {}
        return self.client.post(path, json=json, headers=headers)

    # --- reads ---

    def test_team_a_map(self):
        response = self.client.get("/teams/A/map")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual((body["team"], body["version"], body["ap_enabled"]), ("a", 0, True))
        self.assertEqual(body["terrain"][0][:3], "A..")

    def test_team_b_map(self):
        body = self.client.get("/teams/b/map").get_json()
        self.assertEqual((body["team"], body["base"]), ("b", {"x": 24, "y": 24}))
        self.assertEqual([p["name"] for p in body["players"]], ["erin", "frank", "grace", "heidi"])

    def test_unknown_team_is_404(self):
        response = self.client.get("/teams/x/map")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json()["error"], "unknown team 'x'")
        self.assertEqual(self.client.get("/events?team=x").status_code, 404)

    def test_events_for_one_team(self):
        self.post("/players/alice/move", {"steps": ["se"]})
        self.post("/players/erin/move", {"steps": ["nw"]})
        players = [e["player"] for e in self.client.get("/events?since=0&team=b").get_json()["events"]]
        self.assertEqual(players, ["erin"])

    def test_throw_to_the_other_team_is_409(self):
        self.service.game.players["erin"] = (1, 1)
        self.service.game.carrying["alice"] = {"sym": "r", "name": "rope", "weight": 1}
        response = self.post("/players/alice/throw", {"target": "erin"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("on the other team", response.get_json()["error"])

    def test_events(self):
        self.post("/players/alice/move", {"steps": ["se"]}, client="script")
        body = self.client.get("/events?since=0").get_json()
        self.assertEqual(body["version"], 1)
        self.assertEqual(body["events"][0]["client"], "script")
        self.assertEqual(self.client.get("/events?since=1").get_json()["events"], [])
        self.assertEqual(self.client.get("/events?since=x").status_code, 400)

    def test_default_client_name_is_api(self):
        self.post("/turn")
        self.assertEqual(self.client.get("/events").get_json()["events"][0]["client"], "api")

    # --- actions ---

    def test_move_changes_the_map(self):
        response = self.post("/players/alice/move", {"steps": ["SE", "se"]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["position"], {"x": 2, "y": 2})
        players = self.client.get("/teams/a/map").get_json()["players"]
        self.assertEqual((players[0]["x"], players[0]["y"]), (2, 2))

    def test_partly_refused_move_is_200_with_stopped(self):
        body = self.post("/players/alice/move", {"steps": ["e", "n"]})
        self.assertEqual(body.status_code, 200)
        self.assertEqual(body.get_json()["stopped"], "alice can't move: edge of the map.")

    def test_fully_refused_move_is_409(self):
        response = self.post("/players/alice/move", {"steps": ["n"]})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(response.get_json()["ok"])

    def test_bad_move_bodies_are_400(self):
        for body in (None, {}, {"steps": "se"}, {"steps": ["up"]}, ["se"]):
            self.assertEqual(self.post("/players/alice/move", body).status_code, 400, body)

    def test_unknown_player_is_404(self):
        response = self.post("/players/zed/pick")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json()["error"], "no player called 'zed'")

    def test_pick_then_throw_to_teammate_on_base(self):
        self.service.game.players["alice"] = ROPE
        self.assertEqual(self.post("/players/alice/pick").status_code, 200)
        response = self.post("/players/alice/throw", {"target": "bob"})  # bob is on base, 3 tiles away
        self.assertEqual(response.status_code, 200)
        self.assertIn("who caught it", response.get_json()["message"])
        self.assertEqual(self.client.get("/teams/a/map").get_json()["delivered"], ["rope"])

    def test_throw_onto_base_delivers(self):
        self.service.game.players["alice"] = ROPE
        self.post("/players/alice/pick")
        body = self.post("/players/alice/throw", {"target": "base"}).get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(self.client.get("/teams/a/map").get_json()["can_cross"], ["river"])

    def test_throw_without_target_is_400(self):
        self.assertEqual(self.post("/players/alice/throw", {}).status_code, 400)

    def test_refused_action_is_409(self):
        response = self.post("/players/alice/drop")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["error"], "alice isn't carrying anything.")

    def test_command_endpoint(self):
        self.assertEqual(self.post("/players/alice/command", {"line": "turn"}).status_code, 200)
        self.assertEqual(self.post("/players/alice/command", {"line": "dance"}).status_code, 409)
        self.assertEqual(self.post("/players/alice/command", {}).status_code, 400)

    def test_turn(self):
        body = self.post("/turn").get_json()
        self.assertEqual(body["message"], "Day 2 begins. Everyone gets +20 AP, up to their team's cap.")

    def test_wrong_method_and_unknown_path(self):
        self.assertEqual(self.client.post("/teams/a/map").status_code, 405)
        self.assertEqual(self.client.get("/players/alice/move").status_code, 405)
        self.assertEqual(self.client.get("/nope").get_json(), {"ok": False, "error": "not found"})


if __name__ == "__main__":
    unittest.main()
