import json
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from friendslop import db, storage
from friendslop.db import GameStore, SchemaTooNew
from tests.helpers import GRID, ROPE, give, new_game

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)


def event(message, player=None, team=None, client="test"):
    return {"time": NOW.isoformat(), "client": client, "player": player, "team": team, "message": message}


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "game.db"
        self.store = GameStore(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def as_json(self, game):
        return json.loads(json.dumps(storage.to_dict(game)))


class MigrationTest(StoreTestCase):
    def test_new_database_gets_the_latest_schema(self):
        version = self.store.conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(version, db.latest_version())
        tables = {
            r[0] for r in self.store.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        for table in ("game", "tiles", "teams", "players", "items", "team_vision", "team_unlocks", "events"):
            self.assertIn(table, tables)

    def test_migrating_again_does_nothing(self):
        self.assertEqual(db.migrate(self.store.conn), [])

    def test_migrations_are_numbered_from_one_without_gaps(self):
        self.assertEqual([v for v, _ in db.migrations()], list(range(1, db.latest_version() + 1)))

    def test_a_newer_schema_is_refused(self):
        self.store.conn.execute(f"PRAGMA user_version = {db.latest_version() + 1}")
        with self.assertRaises(SchemaTooNew):
            db.migrate(self.store.conn)


class GameRoundTripTest(StoreTestCase):
    def test_new_game_round_trips(self):
        game = new_game()
        self.store.create(game, NOW)
        self.assertEqual(self.as_json(self.store.load()), self.as_json(game))
        self.assertEqual(self.store.load().grid, GRID)

    def test_a_played_game_round_trips(self):
        game = new_game(alice=(5, 5), erin=(20, 20))
        self.store.create(game, NOW)
        give(game, "bob", "relic")
        del game.items[ROPE]
        game.teams["a"].delivered += ["rope", "satchel", "rope"]
        game.teams["a"].unlocked.add("~")
        game.teams["b"].seen.add((10, 10))
        game.ap.update(alice=7, erin=3)
        game.day, game.winner, game.ap_updated_at = 4, "b", NOW
        self.store.commit(game)
        loaded = self.store.load(ap_enabled=False)
        self.assertEqual(self.as_json(loaded), self.as_json(game))
        self.assertFalse(loaded.ap_enabled)
        self.assertEqual(loaded.members("b"), ["erin", "frank", "grace", "heidi"])

    def test_load_without_a_game(self):
        self.assertFalse(self.store.has_game())
        with self.assertRaises(LookupError):
            self.store.load()

    def test_items_keep_their_ids_and_new_ones_get_fresh_ids(self):
        game = new_game()
        self.store.create(game, NOW)
        ids = {item["id"] for item in game.items.values()}
        self.assertEqual(len(ids), 25)
        give(game, "alice", "relic")  # an item without an id
        self.store.commit(game)
        self.assertEqual(game.carrying["alice"]["id"], max(ids) + 1)
        self.assertEqual(self.store.load().carrying["alice"]["id"], max(ids) + 1)

    def test_the_database_refuses_impossible_items(self):
        self.store.create(new_game(), NOW)
        with self.assertRaises(sqlite3.IntegrityError):  # both on a tile and carried
            self.store.conn.execute("INSERT INTO items (kind, x, y, carrier) VALUES ('rope', 1, 1, 'alice')")
        with self.assertRaises(sqlite3.IntegrityError):  # a second item on the rope's tile
            self.store.conn.execute("INSERT INTO items (kind, x, y) VALUES ('relic', 3, 2)")

    def test_creating_again_replaces_the_game_and_its_events(self):
        self.store.create(new_game(), NOW)
        self.store.commit(new_game(), [event("one"), event("two")])
        self.store.create(new_game(alice=(1, 1)), NOW)
        self.assertEqual((self.store.version(), self.store.events()), (0, []))
        self.assertEqual(self.store.load().players["alice"], (1, 1))


class RectangularGameTest(StoreTestCase):
    def test_a_rectangular_game_round_trips(self):
        from friendslop.game import Game

        grid = ["A" + "." * 39] + ["." * 40] * 10 + ["." * 39 + "B"]
        game = Game.new(grid, {(39, 0): "relic"}, now=NOW)
        self.store.create(game, NOW)
        loaded = self.store.load()
        self.assertEqual(loaded.grid, grid)
        self.assertEqual(loaded.teams["b"].base, (39, 11))
        self.assertEqual(self.as_json(loaded), self.as_json(game))


class EventStoreTest(StoreTestCase):
    def setUp(self):
        super().setUp()
        self.store.create(new_game(), NOW)

    def test_commit_numbers_events_and_returns_them(self):
        stored = self.store.commit(new_game(), [event("a"), event("b")])
        self.assertEqual([e["version"] for e in stored], [1, 2])
        self.assertEqual(self.store.version(), 2)
        self.assertEqual([e["message"] for e in self.store.events(1)], ["b"])

    def test_team_filter_keeps_game_wide_events(self):
        self.store.commit(new_game(), [event("A", "alice", "a"), event("B", "erin", "b"), event("day")])
        self.assertEqual([e["message"] for e in self.store.events(0, "a")], ["A", "day"])
        self.assertEqual([e["message"] for e in self.store.events(0, "b")], ["B", "day"])

    def test_limit(self):
        self.store.commit(new_game(), [event(str(i)) for i in range(5)])
        self.assertEqual([e["version"] for e in self.store.events(0, limit=2)], [1, 2])

    def test_a_failed_commit_writes_nothing(self):
        game = new_game(alice=(9, 9))
        bad = [event("ok"), {"time": NOW.isoformat()}]  # the second event is missing fields
        with self.assertRaises(KeyError):
            self.store.commit(game, bad)
        self.assertEqual((self.store.version(), self.store.load().players["alice"]), (0, (0, 0)))


class BackupAndCheckTest(StoreTestCase):
    def test_backup_of_an_open_database_has_the_latest_commit(self):
        game = new_game()
        self.store.create(game, NOW)
        game.players["alice"] = (4, 4)
        self.store.commit(game, [event("moved")])
        target = Path(self.tmp.name) / "copy.db"
        db.backup(self.path, target)
        copy = GameStore(target)
        try:
            self.assertEqual((copy.load().players["alice"], copy.version()), ((4, 4), 1))
        finally:
            copy.close()

    def test_backup_never_overwrites(self):
        self.store.create(new_game(), NOW)
        target = Path(self.tmp.name) / "copy.db"
        target.write_text("precious")
        with self.assertRaises(FileExistsError):
            db.backup(self.path, target)
        self.assertEqual(target.read_text(), "precious")

    def test_check(self):
        self.store.create(new_game(), NOW)
        self.assertEqual(db.check(self.path), [])
        self.assertEqual(
            db.check(Path(self.tmp.name) / "missing.db"),
            [f"{Path(self.tmp.name) / 'missing.db'} doesn't exist"],
        )
        empty = Path(self.tmp.name) / "empty.db"
        GameStore(empty).close()
        self.assertEqual(db.check(empty), ["no game in the database"])
        junk = Path(self.tmp.name) / "junk.db"
        junk.write_bytes(b"not a database at all" * 100)
        self.assertEqual(len(db.check(junk)), 1)
        self.assertTrue(db.check(junk)[0].startswith("not a game database"))


if __name__ == "__main__":
    unittest.main()
