"""HTTP tests for server.py. Skipped when Flask isn't installed (see pyproject.toml's server extra)."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

from tests.helpers import ROPE, service_with_logins

HAS_FLASK = importlib.util.find_spec("flask") is not None


@unittest.skipUnless(HAS_FLASK, "Flask isn't installed: uv sync --all-extras")
class ServerTestCase(unittest.TestCase):
    def setUp(self):
        from friendslop.server import Limits, create_app

        self.tmp = tempfile.TemporaryDirectory()
        self.service, self.secrets, self.admin_secret = service_with_logins(Path(self.tmp.name) / "game.db")
        self.client = create_app(self.service, Limits(burst=10_000, login_burst=10_000)).test_client()
        self.tokens = {}

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def token(self, player):
        """Log player in (once) and return their session token."""
        if player not in self.tokens:
            response = self.client.post("/v1/auth", json={"secret": self.secrets[player]})
            self.tokens[player] = response.get_json()["token"]
        return self.tokens[player]

    def headers(self, who, client=None):
        token = self.admin_secret if who == "admin" else self.token(who)
        return {"Authorization": f"Bearer {token}", **({"X-Client": client} if client else {})}

    def get(self, path, who="alice"):
        return self.client.get(path, headers=self.headers(who))

    def post(self, path, json=None, who="alice", client=None):
        return self.client.post(path, json=json, headers=self.headers(who, client))


class AuthTest(ServerTestCase):
    def test_login_with_a_secret(self):
        response = self.client.post("/v1/auth", json={"secret": self.secrets["erin"]})
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual((body["player"], body["team"]), ("erin", "b"))
        self.assertTrue(body["token"].startswith("tk_"))
        me = self.client.get("/v1/me", headers={"Authorization": f"Bearer {body['token']}"}).get_json()
        self.assertEqual(me, {"player": "erin", "team": "b", "admin": False})

    def test_wrong_secret_is_401_and_malformed_login_is_400(self):
        self.assertEqual(self.client.post("/v1/auth", json={"secret": "ps_wrong"}).status_code, 401)
        for body in ({}, {"secret": 42}, {"secret": ""}, None, {"secret": "ps_x", "extra": 1}):
            self.assertEqual(self.client.post("/v1/auth", json=body).status_code, 400, body)

    def test_each_login_gets_its_own_token(self):
        first = self.client.post("/v1/auth", json={"secret": self.secrets["alice"]}).get_json()["token"]
        second = self.client.post("/v1/auth", json={"secret": self.secrets["alice"]}).get_json()["token"]
        self.assertNotEqual(first, second)
        for token in (first, second):
            self.assertEqual(
                self.client.get("/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code, 200
            )

    def test_secrets_are_not_tokens(self):
        headers = {"Authorization": f"Bearer {self.secrets['alice']}"}
        self.assertEqual(self.client.get("/v1/me", headers=headers).status_code, 401)

    def test_requests_without_a_valid_token_are_401(self):
        for headers in (
            {},
            {"Authorization": "Bearer tk_nope"},
            {"Authorization": f"Basic {self.token('alice')}"},
        ):
            response = self.client.get("/v1/map", headers=headers)
            self.assertEqual(response.status_code, 401, headers)
            self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
        self.assertEqual(self.client.post("/v1/players/alice/move", json={"steps": ["se"]}).status_code, 401)

    def test_admin_identity(self):
        me = self.get("/v1/me", who="admin").get_json()
        self.assertEqual(me, {"player": None, "team": None, "admin": True})

    def test_tokens_survive_a_restart(self):
        token = self.token("alice")
        self.service.close()
        from friendslop.server import Limits, create_app
        from friendslop.service import GameService
        from tests.helpers import GRID, MAP_ITEMS

        self.service = GameService(Path(self.tmp.name) / "game.db", GRID, MAP_ITEMS)
        client = create_app(self.service, Limits(login_burst=10_000)).test_client()
        self.assertEqual(client.get("/v1/me", headers={"Authorization": f"Bearer {token}"}).status_code, 200)


class PermissionTest(ServerTestCase):
    def test_players_act_only_as_themselves(self):
        response = self.post("/v1/players/bob/move", {"steps": ["se"]}, who="alice")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.get_json()["error"], "you are alice; you can't act for bob")
        for action in ("pick", "drop", "throw", "command"):
            self.assertEqual(
                self.post(f"/v1/players/bob/{action}", {"target": "base", "line": "pick"}).status_code, 403
            )
        self.assertEqual(self.service.game.players["bob"], (0, 0))

    def test_players_get_their_own_teams_map_without_naming_it(self):
        self.assertEqual(self.get("/v1/map", who="alice").get_json()["team"], "a")
        self.assertEqual(self.get("/v1/map", who="erin").get_json()["team"], "b")
        self.assertEqual(
            self.get("/v1/map?team=A", who="alice").get_json()["team"], "a"
        )  # allowed, changes nothing

    def test_players_cannot_ask_for_the_other_teams_map(self):
        for query in ("?team=b", "?team=x"):
            response = self.get(f"/v1/map{query}", who="alice")
            self.assertEqual(response.status_code, 403, query)
            self.assertEqual(
                response.get_json()["error"], "you are on team A; you can only see your own team's map"
            )

    def test_players_get_only_their_own_teams_events(self):
        self.post("/v1/players/alice/move", {"steps": ["se"]}, who="alice")
        self.post("/v1/players/erin/move", {"steps": ["nw"]}, who="erin")
        self.assertEqual(
            [e["player"] for e in self.get("/v1/events?since=0", who="alice").get_json()["events"]], ["alice"]
        )
        self.assertEqual([e["player"] for e in self.get("/v1/events?team=a").get_json()["events"]], ["alice"])
        self.assertEqual(self.get("/v1/events?team=b", who="alice").status_code, 403)

    def test_admin_can_do_everything(self):
        self.assertEqual(self.get("/v1/map?team=b", who="admin").get_json()["team"], "b")
        self.assertEqual(self.post("/v1/players/bob/move", {"steps": ["se"]}, who="admin").status_code, 200)
        self.post("/v1/players/erin/move", {"steps": ["nw"]}, who="erin")
        players = [e["player"] for e in self.get("/v1/events?since=0", who="admin").get_json()["events"]]
        self.assertEqual(players, ["bob", "erin"])
        self.assertEqual(
            [e["player"] for e in self.get("/v1/events?team=b", who="admin").get_json()["events"]], ["erin"]
        )

    def test_only_the_admin_starts_a_new_day(self):
        self.assertEqual(self.post("/v1/turn", who="alice").status_code, 403)
        response = self.post("/v1/players/alice/command", {"line": "turn"}, who="alice")
        self.assertEqual(
            (response.status_code, response.get_json()["error"]), (403, "only the game admin can use :turn")
        )
        self.assertEqual(self.service.game.day, 1)
        body = self.post("/v1/turn", who="admin").get_json()
        self.assertEqual(body["message"], "Day 2 begins. Everyone gets +20 AP, up to their team's cap.")
        self.assertEqual(
            self.post("/v1/players/alice/command", {"line": "TURN"}, who="admin").status_code, 200
        )


class GameEndpointTest(ServerTestCase):
    def test_map(self):
        response = self.get("/v1/map")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual((body["team"], body["version"], body["ap_enabled"]), ("a", 0, True))
        self.assertEqual(body["terrain"][0][:3], "A..")

    def test_the_admin_must_name_a_known_team(self):
        response = self.get("/v1/map", who="admin")
        self.assertEqual((response.status_code, response.get_json()["code"]), (400, "bad_request"))
        self.assertIn("?team=a", response.get_json()["error"])
        response = self.get("/v1/map?team=x", who="admin")
        self.assertEqual((response.status_code, response.get_json()["error"]), (404, "unknown team 'x'"))
        self.assertEqual(self.get("/v1/events?team=x", who="admin").status_code, 404)

    def test_events(self):
        self.post("/v1/players/alice/move", {"steps": ["se"]}, client="script")
        body = self.get("/v1/events?since=0").get_json()
        self.assertEqual((body["version"], body["events"][0]["client"]), (1, "script"))
        self.assertEqual(self.get("/v1/events?since=1").get_json()["events"], [])
        self.assertEqual(self.get("/v1/events?since=x").status_code, 400)

    def test_default_client_name_is_api(self):
        self.post("/v1/players/alice/move", {"steps": ["se"]})
        self.assertEqual(self.get("/v1/events").get_json()["events"][0]["client"], "api")

    def test_move_changes_the_map(self):
        response = self.post("/v1/players/alice/move", {"steps": ["SE", "se"]})
        self.assertEqual((response.status_code, response.get_json()["position"]), (200, {"x": 2, "y": 2}))
        players = self.get("/v1/map").get_json()["players"]
        self.assertEqual((players[0]["x"], players[0]["y"]), (2, 2))

    def test_partly_refused_move_is_200_with_stopped(self):
        body = self.post("/v1/players/alice/move", {"steps": ["e", "n"]})
        self.assertEqual(body.status_code, 200)
        self.assertEqual(body.get_json()["stopped"], "alice can't move: edge of the map.")

    def test_fully_refused_move_is_409(self):
        response = self.post("/v1/players/alice/move", {"steps": ["n"]})
        self.assertEqual(response.status_code, 409)
        self.assertFalse(response.get_json()["ok"])

    def test_bad_move_bodies_are_400(self):
        for body in (None, {}, {"steps": "se"}, {"steps": ["up"]}, ["se"]):
            self.assertEqual(self.post("/v1/players/alice/move", body).status_code, 400, body)

    def test_unknown_player_is_404_for_the_admin(self):
        response = self.post("/v1/players/zed/pick", who="admin")
        self.assertEqual(
            (response.status_code, response.get_json()["error"]), (404, "no player called 'zed'")
        )

    def test_pick_then_throw_to_teammate_on_base(self):
        self.service.game.players["alice"] = ROPE
        self.assertEqual(self.post("/v1/players/alice/pick").status_code, 200)
        response = self.post("/v1/players/alice/throw", {"target": "bob"})  # bob is on base, 3 tiles away
        self.assertEqual(response.status_code, 200)
        self.assertIn("who caught it", response.get_json()["message"])
        self.assertEqual(self.get("/v1/map").get_json()["delivered"], ["rope"])

    def test_throw_onto_base_delivers(self):
        self.service.game.players["alice"] = ROPE
        self.post("/v1/players/alice/pick")
        self.assertTrue(self.post("/v1/players/alice/throw", {"target": "base"}).get_json()["ok"])
        self.assertEqual(self.get("/v1/map").get_json()["can_cross"], ["river"])

    def test_throw_to_the_other_team_is_409(self):
        self.service.game.players["erin"] = (1, 1)
        self.service.game.carrying["alice"] = {"id": None, "sym": "r", "name": "rope", "weight": 1}
        response = self.post("/v1/players/alice/throw", {"target": "erin"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("on the other team", response.get_json()["error"])

    def test_throw_without_target_is_400(self):
        self.assertEqual(self.post("/v1/players/alice/throw", {}).status_code, 400)

    def test_refused_action_is_409(self):
        response = self.post("/v1/players/alice/drop")
        self.assertEqual(
            (response.status_code, response.get_json()["error"]), (409, "alice isn't carrying anything.")
        )

    def test_command_endpoint(self):
        self.assertEqual(self.post("/v1/players/alice/command", {"line": "drop"}).status_code, 409)
        self.assertEqual(self.post("/v1/players/alice/command", {"line": "dance"}).status_code, 409)
        self.assertEqual(self.post("/v1/players/alice/command", {}).status_code, 400)

    def test_wrong_method_and_unknown_path(self):
        self.assertEqual(self.client.post("/v1/map").status_code, 405)
        self.assertEqual(self.get("/v1/teams/a/map").status_code, 404)  # the old path is gone
        self.assertEqual(self.client.get("/v1/players/alice/move").status_code, 405)
        self.assertEqual(
            self.client.get("/nope").get_json(), {"ok": False, "error": "not found", "code": "not_found"}
        )


if __name__ == "__main__":
    unittest.main()
