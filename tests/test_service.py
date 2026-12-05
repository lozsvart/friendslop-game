import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from friendslop import storage
from friendslop.db import GameStore
from friendslop.game import UnknownPlayer
from friendslop.service import BadRequest, GameLocked, GameService
from tests.helpers import GRID, MAP_ITEMS, ROPE, FakeClock


class ServiceTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "game.db"
        self.service = self.make_service()

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def make_service(self, **kwargs):
        self.clock = kwargs.setdefault("clock", FakeClock())
        return GameService(self.state, GRID, MAP_ITEMS, **kwargs)

    def saved(self):
        """What the database holds right now, in the JSON save format (easy to compare)."""
        store = GameStore(self.state)
        try:
            return json.loads(json.dumps(storage.to_dict(store.load())))
        finally:
            store.close()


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
        before = self.saved()
        result = self.service.move("alice", ["n"])
        self.assertEqual((result["ok"], result["messages"], result["version"]), (False, [], 0))
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.service.events()["events"], [])

    def test_bad_steps(self):
        for steps in ([], ["up"], ["se", "north"]):
            with self.assertRaises(BadRequest):
                self.service.move("alice", steps)

    def test_unknown_player(self):
        with self.assertRaises(UnknownPlayer):
            self.service.move("zed", ["se"])


class CommandTest(ServiceTestCase):
    def test_pick_drop_throw_and_turn(self):
        self.service.game.players["alice"] = ROPE
        self.assertEqual(self.service.pick("alice")["message"], "alice picked up the rope (-1 AP, 19 left).")
        thrown = self.service.throw("alice", "base")
        self.assertTrue(thrown["ok"])
        self.assertIn("The rope is delivered to base A!", thrown["message"])
        self.assertTrue(self.service.end_day()["message"].startswith("Day 2 begins."))
        self.assertEqual(self.saved()["delivered"], {"a": ["rope"], "b": []})
        self.assertEqual(self.saved()["day"], 2)

    def test_refusal_is_an_error_without_event(self):
        result = self.service.drop("alice")
        self.assertEqual(
            result,
            {"ok": False, "error": "alice isn't carrying anything.", "reason": "not_carrying", "version": 0},
        )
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
                    "team": "a",
                    "message": "alice moved to (1, 1) (-1 AP, 19 left).",
                    "about": None,
                },
                {
                    "version": 2,
                    "time": "2026-12-07T10:00:00+00:00",
                    "client": "local",
                    "player": None,
                    "team": None,
                    "message": "Day 2 begins. Everyone gets +20 AP, up to their team's cap.",
                    "about": None,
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

    def test_events_come_in_pages(self):
        for _ in range(5):
            self.service.end_day()
        with mock.patch("friendslop.db.MAX_EVENTS_PER_READ", 3):
            from friendslop import db

            first = self.service.store.events(0, limit=db.MAX_EVENTS_PER_READ)
        self.assertEqual([e["version"] for e in first], [1, 2, 3])
        self.assertEqual([e["version"] for e in self.service.events(3)["events"]], [4, 5])


class ApiDataTest(ServiceTestCase):
    def test_refusal_reasons(self):
        self.assertEqual(self.service.command("alice", "dance")["reason"], "bad_command")
        self.service.game.ap["alice"] = 0
        result = self.service.move("alice", ["se"])
        self.assertEqual((result["reason"], result["ok"]), ("not_enough_ap", False))
        self.assertIsNone(self.service.move("bob", ["se"])["reason"])

    def test_event_pages(self):
        for _ in range(5):
            self.service.end_day()
        first = self.service.events(0, limit=2)
        self.assertEqual(
            ([e["version"] for e in first["events"]], first["more"], first["next_since"]), ([1, 2], True, 2)
        )
        last = self.service.events(4, limit=2)
        self.assertEqual(
            ([e["version"] for e in last["events"]], last["more"], last["next_since"]), ([5], False, None)
        )
        self.assertEqual(len(self.service.events(0, limit=10_000)["events"]), 5)  # capped, not an error

    def test_scoreboard(self):
        self.service.game.teams["b"].delivered += ["relic", "rope"]
        board = self.service.scoreboard()
        self.assertEqual((board["day"], board["winner"], board["relics_to_win"]), (1, None, 4))
        self.assertEqual(
            board["teams"],
            [
                {
                    "team": "a",
                    "players": ["alice", "bob", "carol", "dave"],
                    "relics": 0,
                    "items_delivered": 0,
                },
                {
                    "team": "b",
                    "players": ["erin", "frank", "grace", "heidi"],
                    "relics": 1,
                    "items_delivered": 2,
                },
            ],
        )

    def test_health(self):
        from friendslop.db import latest_version

        self.assertEqual(self.service.health(), {"ok": True, "schema": latest_version(), "version": 0})


class TeamEventTest(ServiceTestCase):
    def test_teams_only_see_their_own_events_and_new_days(self):
        self.service.move("alice", ["se"])
        self.service.move("erin", ["nw"])
        self.service.end_day()

        def who(team):
            return [e["player"] for e in self.service.events(0, team)["events"]]

        self.assertEqual(who("a"), ["alice", None])
        self.assertEqual(who("B"), ["erin", None])
        self.assertEqual(who(None), ["alice", "erin", None])

    def test_unknown_team(self):
        from friendslop.views import UnknownTeam

        with self.assertRaises(UnknownTeam):
            self.service.events(0, "x")

    def test_view_of_each_team(self):
        self.assertEqual(self.service.view("b")["base"], {"x": 24, "y": 24})


class DailyResetTest(ServiceTestCase):
    """The clock starts at 09:00 UTC on 2026-12-07; the next day starts at 05:00 UTC (06:00 Budapest)."""

    def test_new_day_arrives_with_the_next_request(self):
        self.service.game.ap["alice"] = 5
        self.clock.advance(hours=20)  # 05:00 UTC next day
        view = self.service.view("a")
        self.assertEqual((view["day"], view["players"][0]["ap"]), (2, 25))
        events = self.service.events(0)["events"]
        self.assertEqual(
            [(e["client"], e["message"]) for e in events],
            [("clock", "Day 2 begins. Everyone gets +20 AP, up to their team's cap.")],
        )
        self.assertEqual(self.saved()["day"], 2)

    def test_no_new_day_before_six(self):
        self.clock.advance(hours=19, minutes=59)
        self.assertEqual(self.service.view("a")["day"], 1)
        self.assertEqual(self.service.events(0)["events"], [])

    def test_actions_use_the_new_days_ap(self):
        self.service.game.ap["alice"] = 0
        self.assertFalse(self.service.move("alice", ["se"])["ok"])
        self.clock.advance(days=1)
        self.assertTrue(self.service.move("alice", ["se"])["ok"])

    def test_days_that_passed_while_closed_are_applied_on_open(self):
        self.service.close()
        self.clock.advance(days=3)
        self.service = self.make_service(clock=self.clock)
        self.assertEqual(self.service.game.day, 4)
        self.assertIn("(3 days have passed)", self.service.events(0)["events"][0]["message"])

    def test_new_game_starts_the_clock(self):
        self.assertEqual(self.saved()["ap_updated_at"], "2026-12-07T09:00:00+00:00")


class PersistenceTest(ServiceTestCase):
    def reopen(self):
        self.service.close()
        self.service = self.make_service(clock=self.clock)

    def test_state_events_and_version_survive_a_restart(self):
        self.service.move("alice", ["se", "se"], client="api")
        self.service.game.players["bob"] = ROPE
        self.service.pick("bob")
        before = self.saved()
        self.reopen()
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.service.version, 3)
        events = self.service.events(0)["events"]
        self.assertEqual(
            [(e["version"], e["client"], e["player"]) for e in events],
            [(1, "api", "alice"), (2, "api", "alice"), (3, "local", "bob")],
        )
        self.assertEqual(self.service.move("alice", ["se"])["version"], 4)  # versions keep counting

    def test_new_game_starts_a_new_event_log(self):
        self.service.move("alice", ["se"])
        self.service.close()
        self.service = self.make_service(clock=self.clock, new=True)
        self.assertEqual((self.service.version, self.service.events(0)["events"]), (0, []))
        self.assertEqual(self.saved()["players"]["alice"], [0, 0])

    def test_a_failed_write_changes_nothing_in_memory_or_on_disk(self):
        before = self.saved()
        with mock.patch.object(self.service.store, "_write_state", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.service.move("alice", ["se"])
        self.assertEqual(self.service.game.players["alice"], (0, 0))  # reloaded from the database
        self.assertEqual(self.saved(), before)
        self.assertEqual((self.service.version, self.service.events(0)["events"]), (0, []))
        self.assertTrue(self.service.move("alice", ["se"])["ok"])  # and the game carries on

    def test_events_are_written_with_the_state(self):
        statements = []
        self.service.store.conn.set_trace_callback(lambda sql: statements.append(sql.split()[0]))
        try:
            self.service.move("alice", ["se", "se"])
        finally:
            self.service.store.conn.set_trace_callback(None)
        self.assertEqual(statements.count("BEGIN"), 1)  # two steps and their events: one transaction
        self.assertEqual(statements.count("COMMIT"), 1)

    def test_item_ids_are_stable(self):
        self.service.game.players["alice"] = ROPE
        rope_id = self.service.game.items[ROPE]["id"]
        self.service.pick("alice")
        self.reopen()
        self.assertEqual(self.service.game.carrying["alice"]["id"], rope_id)


class LoginTest(unittest.TestCase):
    def setUp(self):
        from tests.helpers import service_with_logins

        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "game.db"
        self.service, self.secrets, self.admin_secret = service_with_logins(self.path, clock=FakeClock())

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def test_login_and_identify(self):
        answer = self.service.login(self.secrets["grace"])
        self.assertEqual((answer["player"], answer["team"]), ("grace", "b"))
        identity = self.service.identify(answer["token"])
        self.assertEqual((identity.player, identity.team, identity.admin), ("grace", "b", False))
        self.assertTrue(identity.may_act_as("grace") and not identity.may_act_as("erin"))
        self.assertTrue(identity.may_see_team("b") and not identity.may_see_team("a"))

    def test_bad_secrets(self):
        from friendslop.auth import NotAuthenticated

        for secret in ("ps_wrong", "", None, 7, self.admin_secret):
            with self.assertRaises(NotAuthenticated):
                self.service.login(secret)

    def test_identify_unknown_tokens(self):
        for token in ("tk_nope", "", None, self.secrets["alice"]):
            self.assertIsNone(self.service.identify(token))

    def test_admin(self):
        identity = self.service.identify(self.admin_secret)
        self.assertTrue(identity.admin and identity.may_act_as("erin") and identity.may_see_team("a"))

    def test_only_hashes_are_stored(self):
        token = self.service.login(self.secrets["alice"])["token"]
        dump = "\n".join(self.service.store.conn.iterdump())
        for value in (token, self.secrets["alice"], self.admin_secret):
            self.assertNotIn(value, dump)

    def test_sessions_survive_a_restart(self):
        token = self.service.login(self.secrets["alice"])["token"]
        self.service.close()
        self.service = GameService(self.path, GRID, MAP_ITEMS, clock=FakeClock())
        self.assertEqual(self.service.identify(token).player, "alice")

    def test_can_log_in(self):
        self.assertTrue(self.service.can_log_in())
        self.service.close()
        self.service = GameService(Path(self.tmp.name) / "other.db", GRID, MAP_ITEMS)
        self.assertFalse(self.service.can_log_in())

    def test_missing_game_is_not_created_when_asked_not_to(self):
        with self.assertRaises(LookupError):
            GameService(Path(self.tmp.name) / "empty.db", GRID, MAP_ITEMS, create_if_missing=False)
        GameService(Path(self.tmp.name) / "empty.db", GRID, MAP_ITEMS).close()  # the lock was released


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
        self.assertEqual(
            (self.service.game.players["alice"], self.service.game.players["bob"]), ((0, 0), (0, 0))
        )
        self.assertEqual(self.saved()["day"], 51)


if __name__ == "__main__":
    unittest.main()
