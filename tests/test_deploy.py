"""Phase 5: settings from the environment, logs, proxies, backups, start-up and the
production app factory. The HTTP parts are skipped without Flask."""

import importlib.util
import io
import json
import logging
import os
import tempfile
import threading
import unittest
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from friendslop import backups, config, serve
from friendslop.config import ConfigError, Settings
from tests.helpers import GRID, MAP_ITEMS, service_with_logins

HAS_FLASK = importlib.util.find_spec("flask") is not None
BUDAPEST = ZoneInfo("Europe/Budapest")


class SettingsTest(unittest.TestCase):
    def test_defaults(self):
        s = Settings.from_env({})
        self.assertEqual(
            (s.db, s.admin_secret, s.timezone, s.ap_enabled), (Path("friendslop.db"), None, BUDAPEST, True)
        )
        self.assertEqual(
            (s.log_level, s.log_format, s.proxies, s.maintenance, s.port), ("INFO", "json", 0, False, 8080)
        )
        self.assertEqual(
            (s.backup_dir, s.backup_at, s.backup_keep, s.backup_bucket), (Path("backups"), time(3), 7, None)
        )

    def test_everything_set(self):
        s = Settings.from_env(
            {
                "FRIENDSLOP_DB": "/data/game.db",
                "FRIENDSLOP_ADMIN_SECRET": "as_env",
                "FRIENDSLOP_TIMEZONE": "America/New_York",
                "FRIENDSLOP_NO_AP": "yes",
                "FRIENDSLOP_LOG_LEVEL": "debug",
                "FRIENDSLOP_LOG_FORMAT": "TEXT",
                "FRIENDSLOP_PROXIES": "1",
                "FRIENDSLOP_MAINTENANCE": "1",
                "FRIENDSLOP_BACKUP_AT": "04:30",
                "FRIENDSLOP_BACKUP_KEEP": "3",
                "BUCKET_NAME": "tigris-bucket",
                "SENTRY_DSN": "https://key@sentry.example/1",
                "PORT": "9000",
            }
        )
        self.assertEqual((s.db, s.backup_dir), (Path("/data/game.db"), Path("/data/backups")))
        self.assertEqual(
            (s.admin_secret, s.timezone, s.ap_enabled), ("as_env", ZoneInfo("America/New_York"), False)
        )
        self.assertEqual((s.log_level, s.log_format, s.proxies, s.maintenance), ("DEBUG", "text", 1, True))
        self.assertEqual((s.backup_at, s.backup_keep, s.backup_bucket), (time(4, 30), 3, "tigris-bucket"))
        self.assertEqual((s.sentry_dsn, s.port), ("https://key@sentry.example/1", 9000))

    def test_backups_can_be_turned_off(self):
        self.assertIsNone(Settings.from_env({"FRIENDSLOP_BACKUP_AT": "off"}).backup_at)

    def test_bad_values_are_reported(self):
        for env, words in [
            ({"FRIENDSLOP_TIMEZONE": "Mars/Olympus"}, "isn't a known time zone"),
            ({"FRIENDSLOP_LOG_LEVEL": "LOUD"}, "FRIENDSLOP_LOG_LEVEL"),
            ({"FRIENDSLOP_LOG_FORMAT": "xml"}, "json or text"),
            ({"FRIENDSLOP_PROXIES": "one"}, "whole number"),
            ({"FRIENDSLOP_BACKUP_AT": "3am"}, "HH:MM or off"),
        ]:
            with self.assertRaisesRegex(ConfigError, words):
                Settings.from_env(env)

    def test_the_daily_reset_follows_the_configured_time_zone(self):
        from friendslop.rules import day_starts_between

        start = datetime(2026, 12, 7, 4, 0, tzinfo=UTC)  # 05:00 Budapest, 23:00 New York
        end = datetime(2026, 12, 7, 6, 0, tzinfo=UTC)  # 07:00 Budapest, 01:00 New York
        self.assertEqual(day_starts_between(start, end), 1)
        with mock.patch.dict(os.environ, {"FRIENDSLOP_TIMEZONE": "America/New_York"}):
            self.assertEqual(day_starts_between(start, end), 0)
            self.assertEqual(day_starts_between(start, datetime(2026, 12, 7, 11, 0, tzinfo=UTC)), 1)


class LoggingTest(unittest.TestCase):
    def tearDown(self):
        config.setup_logging("WARNING", "text")

    def test_json_lines_with_extra_fields(self):
        stream = io.StringIO()
        config.setup_logging("INFO", "json", stream)
        logging.getLogger("friendslop.test").info(
            "hello %s", "there", extra={"player": "alice", "status": 200}
        )
        logging.getLogger("friendslop.test").debug("hidden at INFO")
        lines = stream.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 1)
        entry = json.loads(lines[0])
        self.assertEqual(
            {k: entry[k] for k in ("level", "logger", "message", "player", "status")},
            {
                "level": "INFO",
                "logger": "friendslop.test",
                "message": "hello there",
                "player": "alice",
                "status": 200,
            },
        )
        self.assertTrue(entry["time"].endswith("Z"))

    def test_exceptions_are_included(self):
        stream = io.StringIO()
        config.setup_logging("INFO", "json", stream)
        try:
            raise ValueError("boom")
        except ValueError:
            logging.getLogger("friendslop.test").exception("failed")
        self.assertIn("ValueError: boom", json.loads(stream.getvalue())["exception"])

    def test_text_format(self):
        stream = io.StringIO()
        config.setup_logging("INFO", "text", stream)
        logging.getLogger("friendslop.test").warning("plain")
        self.assertIn("WARNING friendslop.test: plain", stream.getvalue())


@unittest.skipUnless(HAS_FLASK, "Flask isn't installed: uv sync --all-extras")
class ServerOpsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service, self.secrets, self.admin_secret = service_with_logins(
            Path(self.tmp.name) / "game.db", admin_secret="as_from_env"
        )

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def app(self, proxies=0):
        from friendslop.server import Limits, create_app

        return create_app(
            self.service, Limits(login_burst=2, login_per_second=0.001), proxies=proxies
        ).test_client()

    def test_the_environment_admin_secret_works_beside_the_stored_one(self):
        client = self.app()
        for secret in ("as_from_env", self.admin_secret):
            me = client.get("/v1/me", headers={"Authorization": f"Bearer {secret}"}).get_json()
            self.assertTrue(me["admin"], secret)

    def test_requests_are_logged_without_secrets(self):
        client = self.app()
        with self.assertLogs("friendslop.requests", "INFO") as logs:
            token = client.post("/v1/auth", json={"secret": self.secrets["alice"]}).get_json()["token"]
            client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
            client.get("/healthz")  # not logged: health checks would drown the log
        records = [r for r in logs.records]
        self.assertEqual(
            [(r.method, r.path, r.status) for r in records],
            [("POST", "/v1/auth", 200), ("GET", "/v1/me", 200)],
        )
        self.assertEqual(records[1].player, "alice")
        self.assertIsInstance(records[1].duration_ms, float)
        everything = " ".join(str(vars(r)) for r in records)
        self.assertNotIn(token, everything)
        self.assertNotIn(self.secrets["alice"], everything)

    def test_client_address_comes_from_the_proxy_only_when_trusted(self):
        headers = {"X-Forwarded-For": "203.0.113.7"}
        for proxies, expected in ((0, "127.0.0.1"), (1, "203.0.113.7")):
            client = self.app(proxies)
            with self.assertLogs("friendslop.requests", "INFO") as logs:
                client.get("/v1/me", headers=headers)
            self.assertEqual(logs.records[0].client, expected, proxies)

    def test_login_limit_counts_each_real_client_behind_the_proxy(self):
        client = self.app(proxies=1)

        def login(address):
            return client.post("/v1/auth", json={"secret": "ps_wrong"}, headers={"X-Forwarded-For": address})

        self.assertEqual([login("203.0.113.7").status_code for _ in range(3)], [401, 401, 429])
        self.assertEqual(login("198.51.100.2").status_code, 401)  # someone else isn't locked out


class BackupScheduleTest(unittest.TestCase):
    def test_next_backup(self):
        at = time(3, 0)
        winter_evening = datetime(2026, 12, 7, 20, 0, tzinfo=UTC)  # 21:00 Budapest
        self.assertEqual(
            backups.next_backup(winter_evening, at, BUDAPEST), datetime(2026, 12, 8, 3, 0, tzinfo=BUDAPEST)
        )
        early = datetime(2026, 12, 7, 1, 0, tzinfo=UTC)  # 02:00 Budapest
        self.assertEqual(
            backups.next_backup(early, at, BUDAPEST), datetime(2026, 12, 7, 3, 0, tzinfo=BUDAPEST)
        )
        exactly = datetime(2026, 12, 7, 3, 0, tzinfo=BUDAPEST)
        self.assertEqual(
            backups.next_backup(exactly, at, BUDAPEST), datetime(2026, 12, 8, 3, 0, tzinfo=BUDAPEST)
        )


class BackupRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "game.db"
        self.service, _, _ = service_with_logins(self.db)
        self.settings = Settings.from_env({"FRIENDSLOP_DB": str(self.db), "FRIENDSLOP_BACKUP_KEEP": "2"})

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def test_backup_while_running_and_upload(self):
        uploaded = []

        class Uploader:
            def upload(self, path):
                uploaded.append(path.name)
                return f"s3://bucket/backups/{path.name}"

        path = backups.run_backup(
            self.settings, now=datetime(2026, 12, 7, 2, 0, tzinfo=UTC), uploader=Uploader()
        )
        self.assertEqual(path, Path(self.tmp.name) / "backups" / "friendslop-20261207-020000.db")
        self.assertEqual(uploaded, [path.name])
        for hour in (3, 4):
            backups.run_backup(self.settings, now=datetime(2026, 12, 7, hour, 0, tzinfo=UTC))
        self.assertEqual(len(list(path.parent.iterdir())), 2)  # FRIENDSLOP_BACKUP_KEEP

    def test_s3_uploader(self):
        fake_boto3 = mock.MagicMock()
        with mock.patch.dict("sys.modules", {"boto3": fake_boto3}):
            uploader = backups.S3Uploader("my-bucket")
            where = uploader.upload(Path("/data/backups/friendslop-1.db"))
        fake_boto3.client.assert_called_once_with("s3")
        fake_boto3.client.return_value.upload_file.assert_called_once_with(
            "/data/backups/friendslop-1.db", "my-bucket", "backups/friendslop-1.db"
        )
        self.assertEqual(where, "s3://my-bucket/backups/friendslop-1.db")

    def test_scheduler_runs_when_due_and_survives_failures(self):
        clock = {"now": datetime(2026, 12, 7, 1, 59, 59, tzinfo=BUDAPEST)}

        class FastForward(threading.Event):
            """Waiting moves the fake clock forward instead of sleeping."""

            def wait(self, timeout=None):
                clock["now"] += timedelta(seconds=timeout or 0)
                return self.is_set()

        calls = []

        def fake_run(settings, uploader=None):
            calls.append(clock["now"])
            if len(calls) == 1:
                raise OSError("disk full")  # logged; the thread carries on
            if len(calls) == 2:
                scheduler._stop.set()

        settings = Settings.from_env({"FRIENDSLOP_DB": str(self.db), "FRIENDSLOP_BACKUP_AT": "02:00"})
        scheduler = backups.BackupScheduler(settings, lambda: clock["now"])
        scheduler._stop = FastForward()
        with (
            mock.patch.object(backups, "run_backup", fake_run),
            self.assertLogs("friendslop.backups", "INFO") as logs,
        ):
            scheduler.start()
            scheduler._thread.join(5)
        self.assertFalse(scheduler._thread.is_alive())
        self.assertEqual([c.strftime("%d %H:%M") for c in calls], ["07 02:00", "08 02:00"])
        self.assertTrue(any("nightly backup failed" in m for m in logs.output))


class ServeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "game.db"
        patcher = mock.patch.dict(
            os.environ, {"FRIENDSLOP_DB": str(self.db), "FRIENDSLOP_LOG_FORMAT": "text"}
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(config.setup_logging, "WARNING", "text")

    def test_problems_that_keep_the_server_from_starting(self):
        settings = Settings.from_env()
        self.assertIn("no game", serve.problem_with_game(settings))
        (Path(self.tmp.name) / "friendslop-state.json").write_text("{}")
        self.assertIn("friendslop-admin import", serve.problem_with_game(settings))
        (Path(self.tmp.name) / "friendslop-state.json").unlink()
        service, _, _ = service_with_logins(self.db)
        self.assertIn("open in another process", serve.problem_with_game(settings))
        service.close()
        self.assertIsNone(serve.problem_with_game(settings))

    def test_starts_gunicorn_when_there_is_a_game(self):
        service_with_logins(self.db)[0].close()
        with mock.patch.object(serve.os, "execvp") as execvp:
            serve.main()
        execvp.assert_called_once_with("gunicorn", serve.GUNICORN)

    def test_idles_without_a_game_or_in_maintenance(self):
        for env in ({}, {"FRIENDSLOP_MAINTENANCE": "1"}):
            with mock.patch.dict(os.environ, env), mock.patch.object(serve, "idle") as idle:
                with mock.patch.object(serve.os, "execvp") as execvp:
                    serve.main()
            self.assertFalse(execvp.called)
            self.assertIn("maintenance" if env else "no game", idle.call_args.args[0])

    def test_idle_waits_until_stopped(self):
        stop_event = threading.Event()
        with (
            mock.patch.object(serve.threading, "Event", return_value=stop_event),
            mock.patch.object(serve.signal, "signal"),
        ):
            stop_event.set()
            with self.assertLogs("friendslop.serve", "INFO") as logs:
                serve.idle("testing")
        self.assertIn("stopped", logs.output[-1])

    def test_bad_settings_stop_with_a_message(self):
        with mock.patch.dict(os.environ, {"FRIENDSLOP_TIMEZONE": "Nowhere/Land"}):
            with self.assertRaises(SystemExit) as ctx:
                serve.main()
        self.assertIn("FRIENDSLOP_TIMEZONE", str(ctx.exception.code))


@unittest.skipUnless(HAS_FLASK, "Flask isn't installed: uv sync --all-extras")
class WsgiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "game.db"
        service_with_logins(self.db)[0].close()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(config.setup_logging, "WARNING", "text")

    def test_production_app_from_settings(self):
        from friendslop import wsgi

        settings = Settings.from_env(
            {
                "FRIENDSLOP_DB": str(self.db),
                "FRIENDSLOP_ADMIN_SECRET": "as_ops",
                "FRIENDSLOP_LOG_FORMAT": "text",
            }
        )
        app = wsgi.create_app_from_env(settings)
        try:
            client = app.test_client()
            self.assertEqual(client.get("/healthz").status_code, 200)
            me = client.get("/v1/me", headers={"Authorization": "Bearer as_ops"}).get_json()
            self.assertTrue(me["admin"])
            self.assertIn("backups", wsgi._running)  # the nightly backup thread is running
        finally:
            wsgi.shutdown()
        self.assertEqual(wsgi._running, {})
        from friendslop.service import GameService

        GameService(self.db, GRID, MAP_ITEMS).close()  # the game was released

    def test_sentry_is_set_up_when_a_dsn_is_given(self):
        from friendslop import wsgi

        fake_sdk = mock.MagicMock()
        modules = {"sentry_sdk": fake_sdk, "sentry_sdk.integrations.flask": fake_sdk.integrations.flask}
        with mock.patch.dict("sys.modules", modules):
            self.assertTrue(wsgi.init_sentry("https://key@sentry.example/1"))
        kwargs = fake_sdk.init.call_args.kwargs
        self.assertEqual((kwargs["dsn"], kwargs["send_default_pii"]), ("https://key@sentry.example/1", False))

    def test_sentry_missing_is_a_warning(self):
        from friendslop import wsgi

        with (
            mock.patch.dict("sys.modules", {"sentry_sdk": None}),
            self.assertLogs("friendslop.wsgi", "WARNING"),
        ):
            self.assertFalse(wsgi.init_sentry("https://key@sentry.example/1"))


if __name__ == "__main__":
    unittest.main()
