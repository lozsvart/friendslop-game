"""client.HttpBackend against a real server thread (skipped without Flask), and the saved login."""

import importlib.util
import os
import socket
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from friendslop import client
from friendslop.client import AuthFailed, BackendUnavailable, HttpBackend
from tests.helpers import service_with_logins

HAS_FLASK = importlib.util.find_spec("flask") is not None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(HAS_FLASK, "Flask isn't installed: uv sync --all-extras")
class HttpBackendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import logging

        from werkzeug.serving import make_server

        from friendslop.server import Limits, create_app

        logging.getLogger("werkzeug").setLevel(logging.ERROR)  # no request log in test output
        cls.tmp = tempfile.TemporaryDirectory()
        cls.service, cls.secrets, cls.admin_secret = service_with_logins(Path(cls.tmp.name) / "game.db")
        cls.http = make_server(
            "127.0.0.1", 0, create_app(cls.service, Limits(burst=10_000, login_burst=10_000)), threaded=True
        )
        cls.url = f"http://127.0.0.1:{cls.http.server_port}"
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.service.close()
        cls.tmp.cleanup()

    def logged_in(self, player):
        backend = HttpBackend(self.url, client_id=f"test-{player}")
        backend.login(self.secrets[player])
        return backend

    def test_login_and_me(self):
        backend = HttpBackend(self.url)
        answer = backend.login(self.secrets["erin"])
        self.assertEqual((answer["player"], answer["team"], backend.token), ("erin", "b", answer["token"]))
        self.assertEqual(backend.me(), {"player": "erin", "team": "b", "admin": False})

    def test_bad_secret_or_token_raises_auth_failed(self):
        with self.assertRaises(AuthFailed):
            HttpBackend(self.url).login("ps_nope")
        with self.assertRaises(AuthFailed):
            HttpBackend(self.url, token="tk_nope").view("a")
        with self.assertRaises(AuthFailed):
            HttpBackend(self.url).events()  # no token at all

    def test_view(self):
        view = self.logged_in("alice").view("a")
        self.assertEqual(view["team"], "a")
        self.assertIn("version", view)

    def test_move_and_events_carry_the_client_id(self):
        bob = self.logged_in("bob")
        since = bob.events()["version"]
        self.assertTrue(bob.move("bob", ["se"])["ok"])
        events = bob.events(since)["events"]
        self.assertEqual([(e["client"], e["player"]) for e in events], [("test-bob", "bob")])
        bob.move("bob", ["nw"])

    def test_refusals_and_forbidden_come_back_as_dicts(self):
        alice = self.logged_in("alice")
        self.assertEqual(alice.command("alice", "drop")["ok"], False)
        self.assertEqual(alice.move("alice", ["n"])["stopped"], "alice can't move: edge of the map.")
        self.assertEqual(alice.view()["team"], "a")  # no team needed
        self.assertEqual(
            HttpBackend(self.url, token=self.admin_secret).view("x")["error"], "unknown team 'x'"
        )
        self.assertIn("can't act for bob", alice.move("bob", ["se"])["error"])
        self.assertIn("you can only see your own team's map", alice.view("b")["error"])

    def test_events_are_limited_to_the_players_team(self):
        erin, alice = self.logged_in("erin"), self.logged_in("alice")
        since = erin.events()["version"]
        erin.move("erin", ["nw"])
        alice.move("alice", ["se"])
        self.assertEqual([e["player"] for e in erin.events(since)["events"]], ["erin"])
        erin.move("erin", ["se"])
        alice.move("alice", ["nw"])

    def test_admin_secret_works_as_a_token(self):
        admin = HttpBackend(self.url, token=self.admin_secret)
        self.assertTrue(admin.command("alice", "turn")["message"].startswith("Day "))

    def test_default_client_ids_are_unique(self):
        self.assertNotEqual(HttpBackend(self.url).client_id, HttpBackend(self.url).client_id)


class UnreachableTest(unittest.TestCase):
    def test_unreachable_server(self):
        backend = HttpBackend(f"http://127.0.0.1:{free_port()}", timeout=1)
        with self.assertRaises(BackendUnavailable):
            backend.view("a")


class SavedLoginTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.dict(os.environ, {"FRIENDSLOP_CONFIG_DIR": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_save_load_forget(self):
        self.assertIsNone(client.load_login())
        path = client.save_login("http://game:8000", "tk_x", "alice", "a")
        self.assertEqual(path, Path(self.tmp.name) / "login.json")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)  # only the user can read the token
        self.assertEqual(
            client.load_login(),
            {"server": "http://game:8000", "token": "tk_x", "player": "alice", "team": "a"},
        )
        self.assertTrue(client.forget_login())
        self.assertFalse(client.forget_login())
        self.assertIsNone(client.load_login())

    def test_existing_file_gets_private_permissions(self):
        path = Path(self.tmp.name) / "login.json"
        path.write_text("{}")
        path.chmod(0o644)
        client.save_login("http://game:8000", "tk_x", "alice", "a")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_broken_file_is_ignored(self):
        (Path(self.tmp.name) / "login.json").write_text("not json")
        self.assertIsNone(client.load_login())

    def test_config_dir_defaults(self):
        with mock.patch.dict(os.environ, {"FRIENDSLOP_CONFIG_DIR": "", "XDG_CONFIG_HOME": "/xdg"}):
            self.assertEqual(client.config_dir(), Path("/xdg/friendslop"))
        with mock.patch.dict(os.environ, {"FRIENDSLOP_CONFIG_DIR": "", "XDG_CONFIG_HOME": ""}):
            self.assertEqual(client.config_dir(), Path.home() / ".config" / "friendslop")


if __name__ == "__main__":
    unittest.main()
