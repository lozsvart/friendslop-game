"""HTTP tests for server.py. Skipped when Flask isn't installed (see requirements.txt)."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

import storage
from tests.helpers import SAMPLE_MAP, new_game

HAS_FLASK = importlib.util.find_spec("flask") is not None


@unittest.skipUnless(HAS_FLASK, "Flask isn't installed: .venv/bin/pip install -r requirements.txt")
class ServerTest(unittest.TestCase):
    def setUp(self):
        from server import create_app
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "state.json"
        self.client = create_app(self.state, SAMPLE_MAP).test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def save(self, game):
        storage.save(game, self.state)

    def test_team_a_map(self):
        self.save(new_game(alice=(2, 2)))
        response = self.client.get("/teams/a/map")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content_type, "application/json")
        body = response.get_json()
        self.assertEqual(body["team"], "a")
        self.assertEqual(body["players"][0]["x"], 2)
        self.assertEqual(body["terrain"][0][:3], "A..")

    def test_team_id_is_case_insensitive(self):
        self.save(new_game())
        self.assertEqual(self.client.get("/teams/A/map").status_code, 200)

    def test_team_b_is_404(self):
        self.save(new_game())
        response = self.client.get("/teams/b/map")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json(), {"error": "team B isn't in the game yet"})

    def test_unknown_team_is_404(self):
        self.save(new_game())
        response = self.client.get("/teams/x/map")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json(), {"error": "unknown team 'x'"})

    def test_no_game_yet(self):
        response = self.client.get("/teams/a/map")
        self.assertEqual(response.status_code, 404)
        self.assertIn("no game yet", response.get_json()["error"])

    def test_unknown_path_is_json_404(self):
        response = self.client.get("/nope")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json(), {"error": "not found"})

    def test_follows_the_save_between_requests(self):
        game = new_game()
        self.save(game)
        self.assertEqual(self.client.get("/teams/a/map").get_json()["players"][0]["x"], 0)
        game.move("alice", "e")
        self.save(game)
        self.assertEqual(self.client.get("/teams/a/map").get_json()["players"][0]["x"], 1)

    def test_only_get_is_allowed(self):
        self.save(new_game())
        self.assertEqual(self.client.post("/teams/a/map").status_code, 405)

    def test_server_does_not_write_the_save(self):
        self.save(new_game())
        before = self.state.read_bytes()
        self.client.get("/teams/a/map")
        self.assertEqual(self.state.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
