import json
import tempfile
import threading
import unittest
from pathlib import Path

from friendslop.game import UnknownPlayer
from friendslop.service import BadRequest, GameLocked, GameService
from tests.helpers import GRID, MAP_ITEMS, ROPE, FakeClock


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "state.json"
        self.service = self.make_service()

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def make_service(self, **kwargs):
        self.clock = kwargs.setdefault("clock", FakeClock())
        return GameService(self.state, GRID, MAP_ITEMS, **kwargs)

    def saved(self):
        return json.loads(self.state.read_text())


class StartupTest(ServiceTestCase):
    def test_new_game_is_saved_straight_away(self):
        self.assertEqual(self.saved()["players"]["alice"], [0, 0])
        self.assertEqual(self.service.version, 0)

    def test_second_service_on_the_same_save_is_refused(self):
        with self.assertRaises(GameLocked):
            self.make_service()

    def test_closing_releases_the_save(self):
        self.service.move("alice", ["se"])
        self.service.close()
        reopened = self.make_service()
        self.assertEqual(reopened.game.players["alice"], (1, 1))
        self.service = reopened  # closed in tearDown

    def test_new_flag_starts_over(self):
        self.service.move("alice", ["se"])
        self.service.close()
        self.service = self.make_service(new=True)
        self.assertEqual(self.service.game.players["alice"], (0, 0))


class ViewTest(ServiceTestCase):
    def test_view_has_version_and_ap_setting(self):
        view = self.service.view("a")
        self.assertEqual((view["version"], view["ap_enabled"]), (0, True))
        self.assertEqual(view["players"][0]["name"], "alice")


class MoveTest(ServiceTestCase):
    def test_steps_apply_in_order(self):
        result = self.service.move("alice", ["se", "se"])
        self.assertEqual(result["ok"], True)
        self.assertEqual(len(result["messages"]), 2)
        self.assertEqual((result["position"], result["version"]), ({"x": 2, "y": 2}, 2))
        self.assertEqual(self.saved()["players"]["alice"], [2, 2])

    def test_stops_at_the_first_refused_step(self):
        result = self.service.move("alice", ["e", "n", "e"])
        self.assertEqual(result["ok"], False)
        self.assertEqual(result["messages"], ["alice moved to (1, 0) (-1 AP, 19 left)."])
        self.assertEqual(result["stopped"], "alice can't move: edge of the map.")
        self.assertEqual(result["position"], {"x": 1, "y": 0})

    def test_fully_refused_move_changes_nothing(self):
        before = self.state.read_text()
        result = self.service.move("alice", ["n"])
        self.assertEqual((result["ok"], result["messages"], result["version"]), (False, [], 0))
        self.assertEqual(self.state.read_text(), before)
        self.assertEqual(self.service.events()["events"], [])

    def test_bad_steps(self):
        for steps in ([], ["up"], ["se", "north"]):
            with self.assertRaises(BadRequest):
                self.service.move("alice", steps)

    def test_unknown_player(self):
        with self.assertRaises(UnknownPlayer):
            self.service.move("carol", ["se"])


class CommandTest(ServiceTestCase):
    def test_pick_drop_throw_and_turn(self):
        self.service.game.players["alice"] = ROPE
        self.assertEqual(self.service.pick("alice")["message"], "alice picked up the rope (-1 AP, 19 left).")
        thrown = self.service.throw("alice", "base")
        self.assertTrue(thrown["ok"])
        self.assertIn("The rope is delivered to base A!", thrown["message"])
        self.assertTrue(self.service.end_day()["message"].startswith("Day 2 begins."))
        self.assertEqual(self.saved()["delivered"], ["rope"])
        self.assertEqual(self.saved()["day"], 2)

    def test_refusal_is_an_error_without_event(self):
        result = self.service.drop("alice")
        self.assertEqual(result, {"ok": False, "error": "alice isn't carrying anything.", "version": 0})
        self.assertEqual(self.service.events()["events"], [])

    def test_bad_command(self):
        result = self.service.command("alice", "dance")
        self.assertEqual((result["ok"], result["error"][:15]), (False, "Not a command: "))

    def test_empty_command_does_nothing(self):
        self.assertEqual(self.service.command("alice", "  "), {"ok": True, "message": "", "version": 0})

    def test_throw_needs_a_target(self):
        with self.assertRaises(BadRequest):
            self.service.throw("alice", None)


class EventTest(ServiceTestCase):
    def test_events_record_time_client_player_and_message(self):
        self.service.move("alice", ["se"], client="api")
        self.clock.advance(hours=1)
        self.service.end_day()
        events = self.service.events(0)
        self.assertEqual(events["version"], 2)
        self.assertEqual(
            events["events"],
            [
                {
                    "version": 1,
                    "time": "2026-12-07T09:00:00+00:00",
                    "client": "api",
                    "player": "alice",
                    "message": "alice moved to (1, 1) (-1 AP, 19 left).",
                },
                {
                    "version": 2,
                    "time": "2026-12-07T10:00:00+00:00",
                    "client": "local",
                    "player": None,
                    "message": "Day 2 begins. AP: alice 39, bob 40 (cap 40).",
                },
            ],
        )

    def test_since_returns_only_newer_events(self):
        self.service.move("alice", ["se", "se", "se"])
        self.assertEqual([e["version"] for e in self.service.events(1)["events"]], [2, 3])
        self.assertEqual(self.service.events(3)["events"], [])

    def test_default_clock_is_utc_now(self):
        from datetime import UTC, datetime

        from friendslop.service import utc_now

        now = utc_now()
        self.assertEqual(now.tzinfo, UTC)
        self.assertLess(abs((datetime.now(UTC) - now).total_seconds()), 5)

    def test_old_events_are_dropped(self):
        from friendslop import service as service_module

        old, service_module.MAX_EVENTS = service_module.MAX_EVENTS, 3
        try:
            for _ in range(5):
                self.service.end_day()
        finally:
            service_module.MAX_EVENTS = old
        self.assertEqual([e["version"] for e in self.service.events(0)["events"]], [3, 4, 5])


class ConcurrencyTest(ServiceTestCase):
    def test_parallel_actions_are_not_lost(self):
        self.service.close()
        self.service = self.make_service(ap_enabled=False, new=True)

        def back_and_forth(player):
            for _ in range(50):
                self.service.move(player, ["se"])
                self.service.move(player, ["nw"])

        threads = [threading.Thread(target=back_and_forth, args=(p,)) for p in ("alice", "bob")]
        threads += [threading.Thread(target=lambda: [self.service.end_day() for _ in range(50)])]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(self.service.version, 2 * 100 + 50)
        self.assertEqual(self.service.game.day, 51)
        self.assertEqual(self.service.game.players, {"alice": (0, 0), "bob": (0, 0)})
        self.assertEqual(self.saved()["day"], 51)


if __name__ == "__main__":
    unittest.main()
