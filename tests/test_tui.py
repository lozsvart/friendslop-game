"""The terminal's curses-free parts: text from views, and the polling Session."""

import tempfile
import unittest
from pathlib import Path

import tui
from client import BackendUnavailable
from service import GameService
from tests.helpers import FOREST, GRID, MAP_ITEMS, ROPE, give, new_game
from views import team_map


def view_of(game):
    view = team_map(game, "a")
    view.update(version=0, ap_enabled=game.ap_enabled)
    return view


class TextFromViewTest(unittest.TestCase):
    def test_describe(self):
        game = new_game()
        game.seen |= {ROPE, FOREST}
        view = view_of(game)
        self.assertEqual(tui.describe(view, (0, 0)), "base A")
        self.assertEqual(tui.describe(view, ROPE), "plains, rope here")
        self.assertEqual(tui.describe(view, FOREST), "forest")
        self.assertEqual(tui.describe(view, (20, 20)), "unseen")

    def test_player_line(self):
        game = new_game(alice=ROPE)
        game.seen.add(ROPE)  # a player's own tile is always seen in a real game
        give(game, "alice", "relic")
        view = view_of(game)
        self.assertEqual(tui.player_line(view, 0, view["players"][0], "alice"),
                         "> 1 alice  (3, 2)    AP 20  carrying: relic (w3)   plains, rope here")
        game.ap_enabled = False
        view = view_of(game)
        self.assertNotIn("AP", tui.player_line(view, 1, view["players"][1], "alice"))

    def test_status_line(self):
        game = new_game()
        self.assertEqual(tui.status_line(view_of(game)), "Day 1  Relics 0/4  AP cap 40  Vision 2")
        game.delivered += ["rope", "satchel", "satchel", "relic", "relic", "relic", "relic"]
        game.unlocked |= {"~", ":"}
        self.assertEqual(tui.status_line(view_of(game)),
                         "Day 1  Relics 4/4  TEAM A WON!  AP cap 50  Vision 2  "
                         "Delivered: rope, 2x satchel, 4x relic.  Can cross: chasms, rivers.")

    def test_action_message(self):
        self.assertEqual(tui.action_message({"messages": ["a.", "b."], "stopped": "c."}), "a. b. c.")
        self.assertEqual(tui.action_message({"ok": True, "message": "done."}), "done.")
        self.assertEqual(tui.action_message({"ok": False, "error": "no."}), "no.")

    def test_format_events(self):
        events = [{"client": "api", "message": "one."}, {"client": "api", "message": "two."}]
        self.assertEqual(tui.format_events(events), "[api] two.  (+1 earlier)")


class SessionTestCase(unittest.TestCase):
    """A Session on a local GameService; 'api' events stand in for other clients."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service = GameService(Path(self.tmp.name) / "state.json", GRID, MAP_ITEMS)
        self.session = tui.Session(self.service)

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def alice(self):
        p = self.session.view["players"][0]
        return (p["x"], p["y"])


class SessionTest(SessionTestCase):
    def test_own_move_updates_view_and_message(self):
        self.session.move("se")
        self.assertEqual(self.alice(), (1, 1))
        self.assertEqual(self.session.message, "alice moved to (1, 1) (-1 AP, 19 left).")

    def test_poll_shows_changes_from_other_clients(self):
        self.assertFalse(self.session.poll())  # nothing happened yet
        self.service.move("alice", ["se"], client="api")
        self.assertTrue(self.session.poll())
        self.assertEqual(self.alice(), (1, 1))
        self.assertEqual(self.session.message, "[api] alice moved to (1, 1) (-1 AP, 19 left).")
        self.assertFalse(self.session.poll())

    def test_own_events_do_not_replace_the_message(self):
        self.session.move("se")
        self.session.poll()
        self.assertEqual(self.session.message, "alice moved to (1, 1) (-1 AP, 19 left).")

    def test_command_and_switch(self):
        self.session.switch(1)
        self.assertEqual(self.session.active, "bob")
        self.session.command("drop")
        self.assertEqual(self.session.message, "bob isn't carrying anything.")

    def test_unreachable_backend_then_reconnect(self):
        real_events = self.service.events

        def down(since=0):
            raise BackendUnavailable("down")

        self.service.events = down
        self.assertTrue(self.session.poll())
        self.assertEqual(self.session.message, "Server unreachable, retrying...")
        self.assertFalse(self.session.poll())  # no redraw spam while down
        self.service.events = real_events
        self.assertTrue(self.session.poll())
        self.assertEqual(self.session.message, "Reconnected.")

    def test_server_restart_is_noticed(self):
        self.session.version = 99  # as if the server had more history before restarting
        self.assertTrue(self.session.poll())
        self.assertEqual(self.session.version, 0)
        self.assertIn("restarted", self.session.message)


class FakeScreen:
    """Just enough of a curses window to run tui.draw and tui.read_command headless."""

    def __init__(self, keys):
        self.keys = list(keys)  # each: a key, or a callable run on a timeout before raising
        self.lines = {}

    def getmaxyx(self):
        return 40, 100

    def erase(self):
        self.lines = {}

    def addstr(self, y, x, s, attr=0):
        row = self.lines.get(y, "")
        row = row.ljust(x) + s + row[x + len(s):]
        self.lines[y] = row

    def move(self, y, x):
        pass

    def refresh(self):
        pass

    def get_wch(self):
        key = self.keys.pop(0)
        if callable(key):
            key()
            raise tui.curses.error("no input")
        return key

    def text(self):
        return "\n".join(self.lines[y] for y in sorted(self.lines))


class PromptRedrawTest(SessionTestCase):
    def test_outside_changes_redraw_while_typing_a_command(self):
        from unittest import mock
        scr = FakeScreen(["t", lambda: self.service.end_day(client="api"), "u", "\x1b"])
        with mock.patch.object(tui.curses, "has_colors", return_value=False), \
                mock.patch.object(tui.curses, "curs_set"):
            self.assertIsNone(tui.read_command(scr, self.session))
        screen = scr.text()
        self.assertIn("Day 2  Relics 0/4", screen)  # redrawn after the outside change
        self.assertIn(":tu", screen)                # and the typed text was kept


if __name__ == "__main__":
    unittest.main()
