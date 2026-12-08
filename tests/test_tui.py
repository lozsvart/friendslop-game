"""The terminal's curses-free parts: text from views, and the polling Session."""

import tempfile
import unittest
from pathlib import Path

from friendslop import tui
from friendslop.client import BackendUnavailable
from friendslop.service import GameService
from friendslop.views import team_map
from tests.helpers import FOREST, GRID, MAP_ITEMS, ROPE, give, new_game


def view_of(game):
    view = team_map(game, "a")
    view.update(version=0, ap_enabled=game.ap_enabled)
    return view


class TextFromViewTest(unittest.TestCase):
    def test_describe(self):
        game = new_game()
        game.teams["a"].seen |= {ROPE, FOREST}
        view = view_of(game)
        self.assertEqual(tui.describe(view, (0, 0)), "base A")
        self.assertEqual(tui.describe(view, ROPE), "plains, rope here")
        self.assertEqual(tui.describe(view, FOREST), "forest")
        self.assertEqual(tui.describe(view, (20, 20)), "unseen")

    def test_player_line(self):
        game = new_game(alice=ROPE)
        game.teams["a"].seen.add(ROPE)  # a player's own tile is always seen in a real game
        give(game, "alice", "relic")
        view = view_of(game)
        self.assertEqual(
            tui.player_line(view, 0, view["players"][0], "alice"),
            "> 1 alice  (3, 2)    AP 20  carrying: relic (w3)   plains, rope here",
        )
        game.ap_enabled = False
        view = view_of(game)
        self.assertNotIn("AP", tui.player_line(view, 1, view["players"][1], "alice"))

    def test_status_line(self):
        game = new_game()
        self.assertEqual(tui.status_line(view_of(game)), "Day 1  Relics 0/4  AP cap 40  Vision 2")
        game.teams["a"].delivered += ["rope", "satchel", "satchel", "relic", "relic", "relic", "relic"]
        game.teams["a"].unlocked |= {"~", ":"}
        game.winner = "a"
        self.assertEqual(
            tui.status_line(view_of(game)),
            "Day 1  Relics 4/4  TEAM A WON!  AP cap 50  Vision 2  "
            "Delivered: rope, 2x satchel, 4x relic.  Can cross: chasms, rivers.",
        )

    def test_status_line_shows_the_other_teams_win(self):
        game = new_game()
        game.winner = "b"
        self.assertIn("Relics 0/4  TEAM B WON!", tui.status_line(view_of(game)))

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

        def down(since=0, team=None):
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


class VimKeysTest(SessionTestCase):
    def press(self, keys):
        for ch in keys:
            self.session.press(ch)

    def test_every_vim_key_moves_in_its_direction(self):
        expected = {
            "h": (4, 5),
            "j": (5, 6),
            "k": (5, 4),
            "l": (6, 5),
            "y": (4, 4),
            "u": (6, 4),
            "b": (4, 6),
            "n": (6, 6),
        }
        for key, pos in expected.items():
            self.service.game.players["alice"] = (5, 5)
            self.session.press(key)
            self.assertEqual(self.alice(), pos, key)

    def test_old_wasd_keys_do_nothing(self):
        for key in "wasdqezc":
            self.assertFalse(self.session.press(key), key)
        self.assertEqual(self.alice(), (0, 0))
        self.assertEqual(self.service.version, 0)

    def test_single_move_message(self):
        self.press("l")
        self.assertEqual(self.session.message, "alice moved to (1, 0) (-1 AP, 19 left).")

    def test_count_moves_in_one_backend_call(self):
        calls = []
        real_move = self.service.move
        self.service.move = lambda player, steps: calls.append(steps) or real_move(player, steps)
        self.press("5l")
        self.assertEqual(calls, [["e"] * 5])
        self.assertEqual(self.alice(), (5, 0))
        self.assertEqual(self.session.message, "alice moved to (5, 0) (-1 AP, 15 left). [5 steps]")

    def test_count_shows_while_typing(self):
        self.press("1")
        self.assertEqual(self.session.message, "1")
        self.press("2")
        self.assertEqual(self.session.message, "12")

    def test_count_stops_at_an_obstacle(self):
        self.press("9l")  # chasm at (7,0)
        self.assertEqual(self.alice(), (6, 0))
        self.assertEqual(
            self.session.message,
            "alice moved to (6, 0) (-1 AP, 14 left). [6/9 steps] alice can't move: chasm at (7,0).",
        )

    def test_multi_digit_count_is_capped(self):
        self.press("12")
        self.assertEqual(self.session.count, "12")
        self.press("345")
        self.assertEqual(self.session.count, "99")

    def test_zero_does_not_start_a_count(self):
        self.assertFalse(self.session.press("0"))
        self.press("10")
        self.assertEqual(self.session.count, "10")

    def test_esc_clears_a_pending_count(self):
        self.press("5\x1bl")
        self.assertEqual(self.alice(), (1, 0))
        self.assertEqual(self.session.message, "alice moved to (1, 0) (-1 AP, 19 left).")

    def test_switching_character_drops_the_count(self):
        self.press("5")
        self.session.switch(1)
        self.press("l")
        self.assertEqual(self.session.view["players"][1]["x"], 1)  # bob moved one step

    def test_quit_commands(self):
        for line in ("q", "q!", "wq", "x", "quit", " q "):
            self.assertTrue(tui.is_quit(line), line)
        for line in ("pick", "qq", "", "throw q"):
            self.assertFalse(tui.is_quit(line), line)

    def test_multi_step_message_keeps_deliveries_on_the_way(self):
        result = {
            "messages": [
                "alice moved to (0, 0). The rope is delivered to base A! X.",
                "alice moved to (1, 0).",
                "alice moved to (2, 0).",
            ],
            "stopped": None,
        }
        self.assertEqual(
            tui.action_message(result, 3),
            "alice moved to (0, 0). The rope is delivered to base A! X. alice moved to (2, 0). [3 steps]",
        )


class LoggedInSessionTest(SessionTestCase):
    """A terminal logged in as one player: it acts only as them; Tab only changes the highlight."""

    def setUp(self):
        super().setUp()
        self.session = tui.Session(self.service, "a", me="bob")

    def test_starts_on_the_logged_in_player(self):
        self.assertEqual((self.session.active, self.session.actor), ("bob", "bob"))
        self.assertEqual(self.session.message, "Team A: you are bob. Explore!")

    def test_tab_looks_at_teammates_but_bob_still_acts(self):
        self.session.switch(1)
        self.assertEqual(self.session.active, "carol")
        self.assertEqual(self.session.message, "Looking at carol. You control bob.")
        self.session.press("l")
        self.assertEqual(self.service.game.players["bob"], (1, 0))
        self.assertEqual(self.service.game.players["carol"], (0, 0))
        self.session.switch(-1)
        self.assertEqual(self.session.message, "Back to you, bob.")

    def test_player_line_marks_you(self):
        view = self.session.view
        bob = next(p for p in view["players"] if p["name"] == "bob")
        self.assertTrue(tui.player_line(view, 1, bob, "carol", "bob").startswith(" *2 bob"))
        self.assertTrue(tui.player_line(view, 1, bob, "bob", "bob").startswith(">*2 bob"))

    def test_lost_login_is_reported(self):
        from friendslop.client import AuthFailed

        def refused(*args, **kwargs):
            raise AuthFailed("unknown token")

        self.service.events = refused
        self.assertTrue(self.session.poll())
        self.assertEqual(self.session.message, tui.LOGIN_LOST)
        self.assertFalse(self.session.poll())  # said once, not on every poll
        self.service.move = refused
        self.session.press("l")
        self.assertEqual(self.session.message, tui.LOGIN_LOST)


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
        row = row.ljust(x) + s + row[x + len(s) :]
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
        with (
            mock.patch.object(tui.curses, "has_colors", return_value=False),
            mock.patch.object(tui.curses, "curs_set"),
        ):
            self.assertIsNone(tui.read_command(scr, self.session))
        screen = scr.text()
        self.assertIn("Day 2  Relics 0/4", screen)  # redrawn after the outside change
        self.assertIn(":tu", screen)  # and the typed text was kept


class TeamSessionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service = GameService(Path(self.tmp.name) / "state.json", GRID, MAP_ITEMS)

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def test_team_b_session_plays_team_b(self):
        session = tui.Session(self.service, "b")
        self.assertEqual((session.names, session.active), (["erin", "frank", "grace", "heidi"], "erin"))
        session.press("y")
        self.assertEqual(self.service.game.players["erin"], (23, 23))
        session.switch(1)
        self.assertEqual(session.active, "frank")

    def test_other_teams_events_are_not_shown(self):
        session = tui.Session(self.service, "a")
        before = session.message
        self.service.move("erin", ["nw"], client="api")
        session.poll()  # redraws (an enemy may have walked into view) but says nothing about it
        self.assertEqual(session.message, before)
        self.service.move("bob", ["se"], client="api")
        self.assertTrue(session.poll())
        self.assertIn("[api] bob moved", session.message)

    def test_enemies_are_drawn_as_x_and_not_listed(self):
        from unittest import mock

        self.service.game.players["erin"] = (2, 2)
        session = tui.Session(self.service, "a")
        scr = FakeScreen([])
        with (
            mock.patch.object(tui.curses, "has_colors", return_value=False),
            mock.patch.object(tui.curses, "curs_set"),
        ):
            tui.draw(scr, session)
        screen = scr.text().splitlines()
        self.assertEqual(screen[3][4 + 2 * 2], "x")  # row y=2 is screen line 3, column 4 + 2x
        self.assertNotIn("erin", scr.text())
        self.assertIn("4 dave", scr.text())
        self.assertIn("x enemy", scr.text())


class ViewportTest(unittest.TestCase):
    def view(self, x, y, width=60, height=40):
        return {
            "width": width,
            "height": height,
            "base": {"x": 0, "y": 0},
            "players": [{"name": "bob", "x": x, "y": y}],
        }

    def test_centred_on_the_player(self):
        self.assertEqual(tui.viewport(self.view(30, 20), "bob", rows=10, cols=20), (20, 15))

    def test_clamped_at_the_edges(self):
        self.assertEqual(tui.viewport(self.view(1, 2), "bob", rows=10, cols=20), (0, 0))
        self.assertEqual(tui.viewport(self.view(59, 39), "bob", rows=10, cols=20), (40, 30))

    def test_a_map_that_fits_never_scrolls(self):
        self.assertEqual(tui.viewport(self.view(20, 20, 25, 25), "bob", rows=25, cols=25), (0, 0))

    def test_without_the_player_it_shows_the_base(self):
        self.assertEqual(tui.viewport(self.view(30, 20), "nobody", rows=10, cols=20), (0, 0))


class BigMapDrawTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        grid = ["A" + "." * 59] + ["." * 60] * 38 + ["." * 59 + "B"]
        self.service = GameService(Path(self.tmp.name) / "big.db", grid, {(31, 21): "relic"}, new=True)

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def draw(self, session, h, w):
        from unittest import mock

        scr = FakeScreen([])
        scr.getmaxyx = lambda: (h, w)
        with (
            mock.patch.object(tui.curses, "has_colors", return_value=False),
            mock.patch.object(tui.curses, "curs_set"),
        ):
            tui.draw(scr, session)
        return scr.text().splitlines()

    def test_the_window_follows_the_player(self):
        self.service.game.players["alice"] = (30, 20)
        self.service.game.teams["a"].seen |= {(x, y) for x in range(60) for y in range(40)}
        session = tui.Session(self.service, "a")
        screen = self.draw(session, 30, 80)  # 30 - 11 = 19 rows and (80 - 4) // 2 = 38 columns of map
        self.assertTrue(any(line.startswith("map 60x40, scrolls with you") for line in screen))
        self.assertTrue(screen[0].startswith("    1 2 3 4"))  # columns 11 onwards
        self.assertTrue(screen[1].startswith("11"))  # rows 11 onwards
        self.assertEqual(screen[10][4 + 2 * (30 - 11)], "1")  # alice, at (30, 20)
        self.assertEqual(screen[11][4 + 2 * (31 - 11)], "R")  # the relic at (31, 21)

    def test_a_map_that_fits_has_no_scroll_note(self):
        session = tui.Session(self.service, "a")
        self.assertFalse(any("scrolls" in line for line in self.draw(session, 60, 130)))

    def test_too_small_a_terminal(self):
        session = tui.Session(self.service, "a")
        self.assertIn("Make the terminal at least 24x19", self.draw(session, 15, 80)[0])


if __name__ == "__main__":
    unittest.main()
