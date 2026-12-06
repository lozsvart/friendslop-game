"""The `friendslop` command: login, logout and choosing between online and local play."""

import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from friendslop import cli, client, mapgen
from friendslop.client import AuthFailed, BackendUnavailable
from friendslop.db import GameStore


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.dict(os.environ, {"FRIENDSLOP_CONFIG_DIR": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(list(argv))
        return out.getvalue()


class LoginTest(CliTestCase):
    def test_login_saves_the_token(self):
        with mock.patch.object(cli.HttpBackend, "login", autospec=True) as login:
            login.return_value = {"token": "tk_1", "player": "erin", "team": "b"}
            out = self.run_cli("login", "http://game:8000/", "ps_secret")
        login.assert_called_once_with(mock.ANY, "ps_secret")
        self.assertIn("Logged in to http://game:8000 as erin (team B)", out)
        self.assertEqual(
            client.load_login(),
            {"server": "http://game:8000", "token": "tk_1", "player": "erin", "team": "b"},
        )

    def test_login_with_a_wrong_secret(self):
        with mock.patch.object(cli.HttpBackend, "login", side_effect=AuthFailed("unknown secret")):
            with self.assertRaises(SystemExit) as ctx:
                cli.main(["login", "http://game:8000", "ps_bad"])
        self.assertIn("didn't accept that secret", str(ctx.exception.code))
        self.assertIsNone(client.load_login())

    def test_login_to_an_unreachable_server(self):
        with mock.patch.object(cli.HttpBackend, "login", side_effect=BackendUnavailable("can't reach it")):
            with self.assertRaises(SystemExit) as ctx:
                cli.main(["login", "http://game:8000", "ps_x"])
        self.assertIn("can't reach it", str(ctx.exception.code))

    def test_logout(self):
        client.save_login("http://game:8000", "tk_1", "erin", "b")
        self.assertIn("Logged out (erin on http://game:8000)", self.run_cli("logout"))
        self.assertIn("weren't logged in", self.run_cli("logout"))


class PlayTest(CliTestCase):
    def test_logged_in_plays_online_as_yourself(self):
        client.save_login("http://game:8000", "tk_1", "erin", "b")
        with mock.patch.object(
            cli.HttpBackend, "me", return_value={"player": "erin", "team": "b", "admin": False}
        ):
            with mock.patch.object(cli.tui, "play") as play:
                cli.main([])
        backend, team, me = play.call_args.args
        self.assertEqual((backend.url, backend.token, team, me), ("http://game:8000", "tk_1", "b", "erin"))

    def test_expired_login(self):
        client.save_login("http://game:8000", "tk_old", "erin", "b")
        with mock.patch.object(cli.HttpBackend, "me", side_effect=AuthFailed("unknown token")):
            with self.assertRaises(SystemExit) as ctx:
                cli.main([])
        self.assertIn("friendslop login http://game:8000 <secret>", str(ctx.exception.code))

    def test_local_options_play_locally_even_when_logged_in(self):
        client.save_login("http://game:8000", "tk_1", "erin", "b")
        for argv in (["--local"], ["--team", "b"], ["--no-ap"], ["--db", f"{self.tmp.name}/x.db"]):
            with (
                mock.patch.object(cli, "play_local") as local,
                mock.patch.object(cli, "play_online") as online,
            ):
                cli.main(argv)
            self.assertTrue(local.called and not online.called, argv)

    def test_local_game_on_a_generated_map_or_a_map_file(self):
        from friendslop.mapfile import SAMPLE_MAP_FILE, load_map

        db = f"{self.tmp.name}/x.db"
        for argv, expected in (
            (["--new", "--seed", "3"], mapgen.generate(3)),
            (["--new", "--map", str(SAMPLE_MAP_FILE)], load_map(SAMPLE_MAP_FILE)),
        ):
            with mock.patch.object(cli.tui, "play"), contextlib.redirect_stdout(io.StringIO()):
                cli.main([*argv, "--db", db])
            store = GameStore(db)
            try:
                self.assertEqual(store.load().grid, expected[0], argv)
            finally:
                store.close()

    def test_a_map_needs_a_new_game(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()) as err:
            cli.main(["--seed", "3"])
        self.assertIn("add --new", err.getvalue())

    def test_a_broken_map_file_is_played_with_a_warning(self):
        from friendslop.mapfile import SAMPLE_MAP_FILE

        broken = f"{self.tmp.name}/m.txt"
        with open(broken, "w") as f:
            f.write(SAMPLE_MAP_FILE.read_text().replace("12 12  relic", ""))
        err = io.StringIO()
        with mock.patch.object(cli.tui, "play") as play, contextlib.redirect_stdout(io.StringIO()):
            with contextlib.redirect_stderr(err):
                cli.main(["--new", "--map", broken, "--db", f"{self.tmp.name}/x.db"])
        self.assertTrue(play.called)
        self.assertIn("isn't playable as a real game:\n  the map needs 7 relics, not 6.", err.getvalue())

    def test_without_a_login_plays_locally(self):
        with mock.patch.object(cli, "play_local") as local:
            cli.main([])
        self.assertTrue(local.called)


if __name__ == "__main__":
    unittest.main()


class MissingExtrasTest(unittest.TestCase):
    """Players install only the client; the server commands then explain what's missing."""

    def run_without(self, module, entry):
        import sys

        from friendslop import entry as entries

        hidden = {module: None, "friendslop.server": None, "friendslop.serve": None, "friendslop.wsgi": None}
        with mock.patch.dict(sys.modules, hidden):
            with self.assertRaises(SystemExit) as ctx:
                getattr(entries, entry)()
        return str(ctx.exception.code)

    def test_server_without_flask(self):
        message = self.run_without("flask", "server")
        self.assertIn("friendslop-server needs more than the terminal client", message)
        self.assertIn("pipx install 'friendslop[server]'", message)

    def test_serve_without_gunicorn(self):
        message = self.run_without("gunicorn", "serve")
        self.assertIn(
            "friendslop-serve needs more than the terminal client (gunicorn isn't installed)", message
        )
        self.assertIn("friendslop[server,deploy]", message)

    def test_version(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--version"])
        self.assertRegex(out.getvalue(), r"^friendslop \d+\.\d+\.\d+")
