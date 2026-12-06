import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from friendslop import admin, auth, cli, db, mapgen
from friendslop.db import GameStore
from friendslop.mapfile import SAMPLE_MAP_FILE
from friendslop.service import GameService
from tests.helpers import GRID, MAP_ITEMS, FakeClock

NOW = datetime(2026, 12, 7, 3, 0, tzinfo=UTC)

# A save in the one-team JSON format of earlier versions.
OLD_SAVE = {
    "players": {"alice": [4, 4], "bob": [8, 8]},
    "seen": [[0, 0], [4, 4], [8, 8]],
    "items": [{"x": 10, "y": 1, "sym": "R", "name": "relic", "weight": 3}],
    "carrying": {"alice": None, "bob": {"sym": "r", "name": "rope", "weight": 1}},
    "delivered": ["pickaxe"],
    "unlocked": ["#"],
    "ap": {"alice": 13, "bob": 8},
    "day": 8,
}


class AdminTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db = self.dir / "friendslop.db"
        self.json = self.dir / "friendslop-state.json"
        self.json.write_text(json.dumps(OLD_SAVE))

    def tearDown(self):
        self.tmp.cleanup()

    def stored(self, path=None):
        store = GameStore(path or self.db)
        try:
            return store.load()
        finally:
            store.close()

    def service(self):
        return GameService(self.db, GRID, MAP_ITEMS, clock=FakeClock())

    def run_main(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            admin.main(list(argv))
        return out.getvalue()


PLAYERS_CSV = """name,team
# a comment line, and a blank line follow

Anna,a
bela,a
cili,b
"""


class CreateGameTest(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.csv = self.dir / "players.csv"
        self.csv.write_text(PLAYERS_CSV)

    def test_create_game_with_secrets(self):
        game, secrets, admin_secret = admin.create_game(self.csv, self.db, now=NOW)
        self.assertEqual((game.members("a"), game.members("b")), (["anna", "bela"], ["cili"]))
        self.assertEqual(set(secrets), {"anna", "bela", "cili"})
        self.assertEqual(len(set(secrets.values())), 3)
        self.assertTrue(admin_secret.startswith("as_"))
        service = self.service()
        try:
            self.assertEqual(service.login(secrets["cili"])["team"], "b")
            self.assertTrue(service.identify(admin_secret).admin)
            stored = [r[0] for r in service.store.conn.execute("SELECT secret_hash FROM players")]
            self.assertNotIn(secrets["anna"], stored)  # only hashes are kept
        finally:
            service.close()
        self.assertEqual(self.stored().players["cili"], (24, 24))

    def test_roster_errors(self):
        bad = {
            "name,colour\nanna,a\n": "header",
            "name,team\nAnna Smith,a\ncili,b\n": "isn't a valid name",
            "name,team\nanna,c\ncili,b\n": "team must be one of a, b",
            "name,team\nanna,a\nanna,b\n": "listed twice",
            "name,team\nanna,a\nbela,a\n": "team B needs 1 to 8 players, not 0",
            "name,team\n" + "".join(f"p{i},a\n" for i in range(9)) + "cili,b\n": "team A needs 1 to 8",
        }
        for text, message in bad.items():
            self.csv.write_text(text)
            with self.assertRaisesRegex(admin.AdminError, message):
                admin.read_roster(self.csv)
        with self.assertRaisesRegex(admin.AdminError, "doesn't exist"):
            admin.read_roster(self.dir / "missing.csv")

    def test_create_game_does_not_replace_a_game_without_force(self):
        admin.create_game(self.csv, self.db, now=NOW)
        with self.assertRaisesRegex(admin.AdminError, "already has a game"):
            admin.create_game(self.csv, self.db, now=NOW)
        admin.create_game(self.csv, self.db, force=True, now=NOW)

    def test_create_game_refuses_while_open(self):
        admin.create_game(self.csv, self.db, now=NOW)
        service = self.service()
        try:
            with self.assertRaisesRegex(admin.AdminError, "open in another process"):
                admin.create_game(self.csv, self.db, force=True, now=NOW)
        finally:
            service.close()

    def test_reset_secret(self):
        _, secrets, admin_secret = admin.create_game(self.csv, self.db, now=NOW)
        service = self.service()
        token = service.login(secrets["anna"])["token"]
        service.close()
        new = admin.reset_secrets(self.db, ["anna"], admin=True)
        self.assertEqual(set(new), {"anna", "(admin)"})
        service = self.service()
        try:
            self.assertIsNone(service.identify(token))  # her sessions were logged out
            with self.assertRaises(auth.NotAuthenticated):
                service.login(secrets["anna"])  # the old secret no longer works
            self.assertEqual(service.login(new["anna"])["player"], "anna")
            self.assertTrue(service.login(secrets["bela"])["token"])  # others are untouched
            self.assertIsNone(service.identify(admin_secret))
            self.assertTrue(service.identify(new["(admin)"]).admin)
        finally:
            service.close()

    def test_reset_secret_for_everyone_and_errors(self):
        admin.create_game(self.csv, self.db, now=NOW)
        self.assertEqual(set(admin.reset_secrets(self.db, everyone=True)), {"anna", "bela", "cili"})
        with self.assertRaisesRegex(admin.AdminError, "no player called 'zed'"):
            admin.reset_secrets(self.db, ["zed"])
        with self.assertRaisesRegex(admin.AdminError, "doesn't exist"):
            admin.reset_secrets(self.dir / "nope.db", everyone=True)

    def test_create_game_command_prints_secrets(self):
        out = self.run_main("create-game", "--players", str(self.csv), "--db", str(self.db))
        self.assertIn("3 players", out)
        self.assertRegex(out, r"anna\s+team A\s+ps_\S+")
        self.assertRegex(out, r"\(admin\)\s+as_\S+")
        self.assertIn("shown only once", out)
        out = self.run_main("reset-secret", "bela", "--db", str(self.db))
        self.assertRegex(out, r"bela\s+ps_\S+")
        with self.assertRaises(SystemExit):
            admin.main(["reset-secret", "--db", str(self.db)])  # nobody named


class MapsTest(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.csv = self.dir / "players.csv"
        self.csv.write_text(PLAYERS_CSV)
        self.map = self.dir / "map.txt"

    def test_generate_map_then_check_it_and_play_on_it(self):
        out = self.run_main("generate-map", "--seed", "7", "--out", str(self.map))
        self.assertIn("Wrote the map for seed 7 to", out)
        self.assertIn("Team A from (0, 0): rope", out)
        self.assertIn("; Friendslop map, generated: seed 7, generator v1", self.map.read_text())
        out = self.run_main("check-map", str(self.map))
        self.assertIn("Symmetric: yes", out)
        self.assertIn("is playable.", out)
        game, _, _ = admin.create_game(self.csv, self.db, map_path=self.map, now=NOW)
        self.assertEqual(game.grid, mapgen.generate(7)[0])

    def test_generate_map_prints_it_with_a_random_seed(self):
        out = self.run_main("generate-map")
        self.assertRegex(out, r"^; Friendslop map, generated: seed \d+, generator v1")
        self.assertIn("[terrain]", out)

    def test_create_game_on_a_generated_map(self):
        out = self.run_main("create-game", "--players", str(self.csv), "--db", str(self.db), "--seed", "7")
        self.assertIn("on a generated map (seed 7)", out)
        grid, items = mapgen.generate(7)
        stored = self.stored()
        self.assertEqual(stored.grid, grid)
        self.assertEqual({pos: item["name"] for pos, item in stored.items.items()}, items)

    def test_a_broken_map_is_refused(self):
        text = SAMPLE_MAP_FILE.read_text().replace("3  2   rope", "8  11  rope")
        self.map.write_text(text)
        with self.assertRaisesRegex(
            admin.AdminError, "isn't playable:\n  team A: the rope at \\(8, 11\\) must be"
        ):
            admin.create_game(self.csv, self.db, map_path=self.map, now=NOW)
        store = GameStore(self.db)
        self.addCleanup(store.close)
        self.assertFalse(store.has_game())
        with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stdout(io.StringIO()):
            admin.main(["check-map", str(self.map)])
        self.assertIn("the rope at (8, 11)", str(ctx.exception.code))

    def test_map_and_seed_dont_mix(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            admin.main(["create-game", "--players", "x.csv", "--map", "m.txt", "--seed", "1"])

    def test_a_seed_with_no_map(self):
        with mock.patch.object(mapgen, "generate", side_effect=mapgen.MapGenError("seed 1: no playable map")):
            with self.assertRaisesRegex(admin.AdminError, "no playable map"):
                admin.create_game(self.csv, self.db, seed=1, now=NOW)


class ImportTest(AdminTestCase):
    def test_import_an_old_save(self):
        admin.import_json(self.json, self.db, now=NOW)
        game = self.stored()
        self.assertEqual((game.day, game.players["alice"], game.ap["bob"]), (8, (4, 4), 8))
        self.assertEqual(game.carrying["bob"]["name"], "rope")
        self.assertEqual((game.teams["a"].delivered, game.teams["a"].unlocked), (["pickaxe"], {"#"}))
        self.assertEqual(game.items[(10, 1)]["name"], "relic")
        self.assertEqual(len(game.players), 8)  # the rest of the roster joins at the bases
        self.assertEqual(db.check(self.db), [])

    def test_the_imported_game_plays_on(self):
        admin.import_json(self.json, self.db, now=NOW)
        service = self.service()
        try:
            self.assertEqual(service.view("a")["day"], 8)
            self.assertTrue(service.move("alice", ["se"])["ok"])
        finally:
            service.close()

    def test_import_does_not_replace_a_game_without_force(self):
        admin.import_json(self.json, self.db, now=NOW)
        with self.assertRaisesRegex(admin.AdminError, "already has a game"):
            admin.import_json(self.json, self.db, now=NOW)
        OLD_SAVE_DAY_9 = dict(OLD_SAVE, day=9)
        self.json.write_text(json.dumps(OLD_SAVE_DAY_9))
        admin.import_json(self.json, self.db, force=True, now=NOW)
        self.assertEqual(self.stored().day, 9)

    def test_import_refuses_while_the_game_is_open(self):
        service = self.service()
        try:
            with self.assertRaisesRegex(admin.AdminError, "open in another process"):
                admin.import_json(self.json, self.db, force=True, now=NOW)
        finally:
            service.close()

    def test_missing_json(self):
        with self.assertRaisesRegex(admin.AdminError, "doesn't exist"):
            admin.import_json(self.dir / "nope.json", self.db)


class BackupRestoreTest(AdminTestCase):
    def setUp(self):
        super().setUp()
        admin.import_json(self.json, self.db, now=NOW)
        self.backups = self.dir / "backups"

    def test_backup_while_the_game_runs(self):
        service = self.service()
        try:
            service.move("alice", ["se"])
            target = admin.backup(self.db, self.backups, now=NOW)
        finally:
            service.close()
        self.assertEqual(target.name, "friendslop-20261207-030000.db")
        self.assertEqual(self.stored(target).players["alice"], (5, 5))

    def test_old_backups_are_pruned(self):
        for hour in range(5):
            admin.backup(self.db, self.backups, keep=3, now=NOW.replace(hour=hour))
        names = sorted(p.name for p in self.backups.iterdir())
        self.assertEqual(names, [f"friendslop-20261207-0{h}0000.db" for h in (2, 3, 4)])

    def test_restore_brings_back_the_backup_and_keeps_the_current_file(self):
        backup = admin.backup(self.db, self.backups, now=NOW)
        service = self.service()
        service.move("alice", ["se", "se"])  # play on after the backup
        service.close()
        kept = admin.restore(backup, self.db, now=NOW)
        self.assertEqual(self.stored().players["alice"], (4, 4))  # as in the backup
        self.assertEqual(self.stored(kept).players["alice"], (6, 6))  # what was replaced
        self.assertEqual(db.check(self.db), [])

    def test_restore_refuses_while_the_game_is_open(self):
        backup = admin.backup(self.db, self.backups, now=NOW)
        service = self.service()
        try:
            with self.assertRaisesRegex(admin.AdminError, "open in another process"):
                admin.restore(backup, self.db)
        finally:
            service.close()

    def test_restore_refuses_a_bad_backup(self):
        junk = self.dir / "junk.db"
        junk.write_bytes(b"x" * 4096)
        with self.assertRaisesRegex(admin.AdminError, "isn't a usable backup"):
            admin.restore(junk, self.db)
        self.assertEqual(self.stored().day, 8)  # untouched

    def test_restore_into_an_empty_place(self):
        backup = admin.backup(self.db, self.backups, now=NOW)
        fresh = self.dir / "fresh.db"
        self.assertIsNone(admin.restore(backup, fresh))
        self.assertEqual(self.stored(fresh).day, 8)


class CommandLineTest(AdminTestCase):
    def test_check(self):
        admin.import_json(self.json, self.db, now=NOW)
        self.assertIn(
            f"ok (schema {db.latest_version()}, day 8, 8 players, version 0)",
            self.run_main("check", "--db", str(self.db)),
        )
        with self.assertRaises(SystemExit) as ctx:
            admin.main(["check", "--db", str(self.dir / "missing.db")])
        self.assertIn("doesn't exist", str(ctx.exception.code))

    def test_import_backup_restore_commands(self):
        out = self.run_main("import", str(self.json), "--db", str(self.db))
        self.assertIn("day 8, 8 players", out)
        out = self.run_main("backup", "--db", str(self.db), "--dir", str(self.dir / "b"))
        backup = out.split(" to ")[1].strip()
        out = self.run_main("restore", backup, "--db", str(self.db))
        self.assertIn("The previous database is kept as", out)

    def test_backup_goes_next_to_the_database_by_default(self):
        admin.import_json(self.json, self.db, now=NOW)
        out = self.run_main("backup", "--db", str(self.db))
        self.assertIn(str(self.dir / "backups" / "friendslop-"), out)
        other = self.dir / "elsewhere"
        with mock.patch.dict(os.environ, {"FRIENDSLOP_BACKUP_DIR": str(other)}):
            self.assertIn(str(other / "friendslop-"), self.run_main("backup", "--db", str(self.db)))

    def test_file_errors_are_messages_not_tracebacks(self):
        admin.import_json(self.json, self.db, now=NOW)
        blocked = self.dir / "not-a-folder"
        blocked.write_text("a file where the backup folder should be")
        with self.assertRaises(SystemExit) as ctx:
            admin.main(["backup", "--db", str(self.db), "--dir", str(blocked)])
        self.assertTrue(str(ctx.exception.code).startswith("friendslop-admin: "))

    def test_legacy_hint(self):
        self.assertIn("friendslop-admin import", admin.legacy_hint(self.db))
        admin.import_json(self.json, self.db, now=NOW)
        self.assertIsNone(admin.legacy_hint(self.db))  # the database exists now

    def test_terminal_refuses_to_start_over_an_unimported_save(self):
        with self.assertRaises(SystemExit) as ctx:
            cli.main(["--db", str(self.db)])
        self.assertIn("friendslop-admin import", str(ctx.exception.code))
        self.assertFalse(self.db.exists())  # no empty game was created


if __name__ == "__main__":
    unittest.main()
