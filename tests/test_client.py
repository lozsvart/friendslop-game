"""client.HttpBackend against a real server thread. Skipped when Flask isn't installed."""

import importlib.util
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from friendslop.client import BackendUnavailable, HttpBackend
from friendslop.service import GameService
from tests.helpers import GRID, MAP_ITEMS

HAS_FLASK = importlib.util.find_spec("flask") is not None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(HAS_FLASK, "Flask isn't installed: .venv/bin/pip install -r requirements.txt")
class HttpBackendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import logging

        from werkzeug.serving import make_server

        from friendslop.server import create_app

        logging.getLogger("werkzeug").setLevel(logging.ERROR)  # no request log in test output
        cls.tmp = tempfile.TemporaryDirectory()
        cls.service = GameService(Path(cls.tmp.name) / "state.json", GRID, MAP_ITEMS)
        cls.http = make_server("127.0.0.1", 0, create_app(cls.service), threaded=True)
        cls.url = f"http://127.0.0.1:{cls.http.server_port}"
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.service.close()
        cls.tmp.cleanup()

    def setUp(self):
        self.backend = HttpBackend(self.url, client_id="test-term")

    def test_view(self):
        view = self.backend.view("a")
        self.assertEqual(view["team"], "a")
        self.assertIn("version", view)

    def test_move_and_events_carry_the_client_id(self):
        since = self.backend.events()["version"]
        result = self.backend.move("bob", ["se"])
        self.assertTrue(result["ok"])
        events = self.backend.events(since)["events"]
        self.assertEqual([(e["client"], e["player"]) for e in events], [("test-term", "bob")])
        self.backend.move("bob", ["nw"])

    def test_refusals_come_back_as_dicts(self):
        self.assertEqual(self.backend.command("alice", "drop")["ok"], False)
        self.assertEqual(self.backend.move("alice", ["n"])["stopped"], "alice can't move: edge of the map.")
        self.assertEqual(self.backend.view("x")["error"], "unknown team 'x'")

    def test_events_for_one_team(self):
        since = self.backend.events()["version"]
        self.backend.move("erin", ["nw"])
        self.backend.move("alice", ["se"])
        self.assertEqual([e["player"] for e in self.backend.events(since, "b")["events"]], ["erin"])
        self.backend.move("erin", ["se"])
        self.backend.move("alice", ["nw"])

    def test_command(self):
        self.assertTrue(self.backend.command("alice", "turn")["message"].startswith("Day "))

    def test_default_client_ids_are_unique(self):
        self.assertNotEqual(HttpBackend(self.url).client_id, HttpBackend(self.url).client_id)


class UnreachableTest(unittest.TestCase):
    def test_unreachable_server(self):
        backend = HttpBackend(f"http://127.0.0.1:{free_port()}", timeout=1)
        with self.assertRaises(BackendUnavailable):
            backend.view("a")


if __name__ == "__main__":
    unittest.main()
