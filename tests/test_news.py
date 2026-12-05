"""News for players coming back: what they missed, what's about them, and marking it read."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from friendslop import tui
from tests.helpers import ROPE, FakeClock, service_with_logins

HAS_FLASK = importlib.util.find_spec("flask") is not None


class NewsTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "game.db"
        self.clock = FakeClock()
        self.service, self.secrets, self.admin_secret = service_with_logins(self.path, clock=self.clock)

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def throw_rope_to_bob(self):
        """alice picks up the rope and throws it to bob (who isn't on the base)."""
        game = self.service.game
        game.players["alice"], game.players["bob"] = ROPE, (5, 2)
        self.service.pick("alice")
        return self.service.throw("alice", "bob")


class ServiceNewsTest(NewsTestCase):
    def test_nothing_missed_at_the_start(self):
        news = self.service.news("bob")
        self.assertEqual((news["since"], news["total"], news["events"], news["for_you"]), (0, 0, [], []))

    def test_teammates_actions_and_new_days_but_not_your_own_or_the_enemys(self):
        self.service.move("alice", ["se"])
        self.service.move("bob", ["se"])
        self.service.move("erin", ["nw"])
        self.service.end_day()
        news = self.service.news("bob")
        self.assertEqual([e["player"] for e in news["events"]], ["alice", None])
        self.assertEqual((news["total"], news["version"]), (2, 4))

    def test_a_throw_you_caught_is_for_you(self):
        self.assertTrue(self.throw_rope_to_bob()["ok"])
        news = self.service.news("bob")
        self.assertEqual([e["about"] for e in news["for_you"]], ["bob"])
        self.assertIn("to bob, who caught it", news["for_you"][0]["message"])
        self.assertEqual(self.service.news("carol")["for_you"], [])  # carol just sees it as team news
        self.assertEqual(len(self.service.news("carol")["events"]), 2)

    def test_marking_read(self):
        self.service.move("alice", ["se"])
        self.service.move("alice", ["se"])
        self.assertEqual(self.service.mark_news_seen("bob", 2)["seen"], 2)
        self.assertEqual(self.service.news("bob")["total"], 0)
        self.service.move("alice", ["se"])
        news = self.service.news("bob")
        self.assertEqual((news["since"], news["total"]), (2, 1))

    def test_marking_read_never_goes_back_or_beyond_now(self):
        self.service.move("alice", ["se"])
        self.assertEqual(self.service.mark_news_seen("bob", 999)["seen"], 1)  # capped at the current version
        self.assertEqual(self.service.mark_news_seen("bob", 0)["seen"], 1)  # never goes back

    def test_only_the_newest_are_listed_but_all_are_counted(self):
        for _ in range(4):
            self.service.end_day()
        news = self.service.news("bob", limit=2)
        self.assertEqual((news["total"], [e["version"] for e in news["events"]]), (4, [3, 4]))

    def test_news_survives_a_restart(self):
        from friendslop.service import GameService
        from tests.helpers import GRID, MAP_ITEMS

        self.throw_rope_to_bob()
        self.service.mark_news_seen("carol", 1)
        self.service.close()
        self.service = GameService(self.path, GRID, MAP_ITEMS, clock=self.clock)
        self.assertEqual(len(self.service.news("bob")["for_you"]), 1)
        self.assertEqual(self.service.news("carol")["since"], 1)


class TerminalNewsTest(NewsTestCase):
    def test_summary_puts_what_is_about_you_first_and_marks_read(self):
        self.throw_rope_to_bob()
        self.service.end_day()
        session = tui.Session(self.service, "a", me="bob")
        self.assertTrue(
            session.message.startswith("While you were away (3 updates, :news): alice threw the rope")
        )
        self.assertEqual(self.service.news("bob")["total"], 0)  # read now
        self.assertEqual(tui.Session(self.service, "a", me="bob").message, "Team A: you are bob. Explore!")

    def test_summary_without_anything_about_you(self):
        self.service.move("alice", ["se"])
        session = tui.Session(self.service, "a", me="bob")
        self.assertEqual(
            session.message,
            "While you were away (1 update, :news). Latest: alice moved to (1, 1) (-1 AP, 19 left).",
        )

    def test_news_command_shows_the_list(self):
        self.throw_rope_to_bob()
        session = tui.Session(self.service, "a", me="bob")
        session.show_news()
        self.assertEqual(session.overlay[0], "While you were away (2 updates):")
        self.assertTrue(any(line.startswith("* [alice] alice threw the rope") for line in session.overlay))
        self.assertTrue(
            any(line.startswith("  [alice] alice picked up the rope") for line in session.overlay)
        )
        self.assertTrue(tui.is_news(" NEWS ") and tui.is_news("n") and not tui.is_news("pick"))

    def test_news_command_with_nothing_new(self):
        session = tui.Session(self.service, "a", me="bob")
        session.show_news()
        self.assertEqual(session.overlay, ["No news: nothing happened while you were away."])

    def test_older_updates_are_counted(self):
        lines = tui.news_lines(
            {
                "total": 60,
                "for_you": [],
                "events": [{"version": 60, "player": None, "message": "Day 9 begins."}],
            }
        )
        self.assertIn("  ... 59 older updates not shown", lines)

    def test_local_mode_has_no_news(self):
        self.service.move("alice", ["se"])
        session = tui.Session(self.service, "a")
        self.assertEqual((session.news, session.message), ([], "Team A: alice's turn. Explore!"))

    def test_news_failing_does_not_stop_the_game(self):
        from friendslop.client import BackendUnavailable

        with mock.patch.object(self.service, "news", side_effect=BackendUnavailable("down")):
            session = tui.Session(self.service, "a", me="bob")
        self.assertEqual(session.message, "Team A: you are bob. Explore!")

    def test_overlay_is_drawn_and_any_key_closes_it(self):
        from tests.test_tui import FakeScreen

        self.throw_rope_to_bob()
        session = tui.Session(self.service, "a", me="bob")
        session.show_news()
        scr = FakeScreen([])
        with (
            mock.patch.object(tui.curses, "has_colors", return_value=False),
            mock.patch.object(tui.curses, "curs_set"),
        ):
            tui.draw(scr, session)
        self.assertIn("| While you were away (2 updates):", scr.text())


@unittest.skipUnless(HAS_FLASK, "Flask isn't installed: uv sync --all-extras")
class NewsApiTest(NewsTestCase):
    def setUp(self):
        super().setUp()
        from friendslop.server import Limits, create_app

        self.client = create_app(self.service, Limits(burst=10_000, login_burst=10_000)).test_client()

    def headers(self, who):
        if who == "admin":
            return {"Authorization": f"Bearer {self.admin_secret}"}
        token = self.client.post("/v1/auth", json={"secret": self.secrets[who]}).get_json()["token"]
        return {"Authorization": f"Bearer {token}"}

    def test_news_and_marking_read(self):
        self.throw_rope_to_bob()
        bob = self.headers("bob")
        news = self.client.get("/v1/news", headers=bob).get_json()
        self.assertEqual((news["total"], len(news["for_you"]), news["version"]), (2, 1, 2))
        answer = self.client.post("/v1/news/seen", json={"version": news["version"]}, headers=bob).get_json()
        self.assertEqual(answer, {"ok": True, "seen": 2, "version": 2})
        self.assertEqual(self.client.get("/v1/news", headers=bob).get_json()["total"], 0)

    def test_events_say_who_they_are_about(self):
        self.throw_rope_to_bob()
        events = self.client.get("/v1/events", headers=self.headers("carol")).get_json()["events"]
        self.assertEqual([e["about"] for e in events], [None, "bob"])

    def test_admin_has_no_news_and_bad_bodies_are_400(self):
        self.assertEqual(self.client.get("/v1/news", headers=self.headers("admin")).status_code, 403)
        bob = self.headers("bob")
        for body in ({}, {"version": -1}, {"version": "x"}):
            self.assertEqual(self.client.post("/v1/news/seen", json=body, headers=bob).status_code, 400, body)
        self.assertEqual(self.client.get("/v1/news").status_code, 401)

    def test_http_client(self):
        import threading

        from werkzeug.serving import make_server

        from friendslop.client import HttpBackend
        from friendslop.server import Limits, create_app

        http = make_server("127.0.0.1", 0, create_app(self.service, Limits(login_burst=100)), threaded=True)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            backend = HttpBackend(f"http://127.0.0.1:{http.server_port}")
            backend.login(self.secrets["bob"])
            self.throw_rope_to_bob()
            news = backend.news("bob")
            self.assertEqual(len(news["for_you"]), 1)
            self.assertEqual(backend.mark_news_seen("bob", news["version"])["seen"], news["version"])
        finally:
            http.shutdown()


if __name__ == "__main__":
    unittest.main()
