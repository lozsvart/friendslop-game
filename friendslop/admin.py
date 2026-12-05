"""Admin tasks for a game database (the `friendslop-admin` command).

    friendslop-admin import friendslop-state.json [--db friendslop.db] [--force]
    friendslop-admin backup [--db friendslop.db] [--dir backups] [--keep 14]
    friendslop-admin restore backups/friendslop-20261207-030000.db [--db friendslop.db]
    friendslop-admin check [--db friendslop.db]

backup works while the game is running. import and restore need the game
closed (no server or local terminal using it).
"""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import db, storage
from .mapfile import SAMPLE_MAP_FILE, MapError, load_map
from .service import GameLocked, lock_game

DB_FILE = Path("friendslop.db")  # in the current directory
LEGACY_JSON = Path("friendslop-state.json")
BACKUP_PREFIX = "friendslop-"


class AdminError(Exception):
    """A problem to report to the admin, without a traceback."""


def legacy_hint(db_path):
    """A hint for people upgrading: an old JSON save sits where the database should be."""
    db_path = Path(db_path)
    json_path = db_path.with_name(LEGACY_JSON.name)
    if not db_path.exists() and json_path.exists():
        return (
            f"Found {json_path.name} from an older version. To keep playing that game, import it first:\n"
            f"    friendslop-admin import {json_path} --db {db_path}"
        )
    return None


def import_json(json_path, db_path, map_path=SAMPLE_MAP_FILE, force=False, now=None):
    """Load an old JSON save into the database. Returns the imported game."""
    json_path, db_path = Path(json_path), Path(db_path)
    if not json_path.exists():
        raise AdminError(f"{json_path} doesn't exist")
    with _game_closed(db_path):
        store = db.GameStore(db_path)
        try:
            if store.has_game() and not force:
                raise AdminError(
                    f"{db_path} already has a game; add --force to replace it (and its event log)"
                )
            grid, map_items = load_map(Path(map_path))
            game = storage.from_dict(json.loads(json_path.read_text()), grid, map_items)
            store.create(game, now or datetime.now(UTC))
            return game
        finally:
            store.close()


def backup(db_path, backup_dir, keep=14, now=None):
    """Copy the database to backup_dir/friendslop-YYYYmmdd-HHMMSS.db and delete all but the
    newest keep backups there. Safe while the game is running. Returns the new file."""
    db_path, backup_dir = Path(db_path), Path(backup_dir)
    if not db_path.exists():
        raise AdminError(f"{db_path} doesn't exist")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
    target = backup_dir / f"{BACKUP_PREFIX}{stamp}.db"
    db.backup(db_path, target)
    problems = db.check(target)
    if problems:
        target.unlink()
        raise AdminError(f"the backup failed its check: {'; '.join(problems)}")
    if keep > 0:
        for old in sorted(backup_dir.glob(f"{BACKUP_PREFIX}*.db"))[:-keep]:
            old.unlink()
    return target


def restore(backup_path, db_path, now=None):
    """Replace the game database with a backup. The current database is kept next to it
    as <db>.before-restore-<time>. Returns that file's path (or None if there was none)."""
    backup_path, db_path = Path(backup_path), Path(db_path)
    problems = db.check(backup_path)
    if problems:
        raise AdminError(f"{backup_path} isn't a usable backup: {'; '.join(problems)}")
    with _game_closed(db_path):
        kept = None
        if db_path.exists():
            # Fold any write-ahead log into the file before moving it, so nothing is lost
            # and no stale log is left to be applied to the restored file.
            conn = db.connect(db_path)
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.close()
            stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
            kept = db_path.with_name(f"{db_path.name}.before-restore-{stamp}")
            os.replace(db_path, kept)
            for side in ("-wal", "-shm"):
                db_path.with_name(db_path.name + side).unlink(missing_ok=True)
        db.backup(backup_path, db_path)
        return kept


def check(db_path):
    """A short report on the database; raises AdminError if something is wrong."""
    db_path = Path(db_path)
    problems = db.check(db_path)
    if problems:
        raise AdminError(f"{db_path}: " + "; ".join(problems))
    conn = db.connect(db_path)
    try:
        day, winner = conn.execute("SELECT day, winner FROM game").fetchone()
        players = conn.execute("SELECT COUNT(*) FROM players").fetchone()[0]
        version = conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]
    finally:
        conn.close()
    won = f", team {winner.upper()} has won" if winner else ""
    return (
        f"{db_path}: ok (schema {db.latest_version()}, day {day}, {players} players, version {version}{won})"
    )


class _game_closed:
    """Hold the game lock for the duration of the block, or fail if the game is open."""

    def __init__(self, db_path):
        self.db_path = db_path

    def __enter__(self):
        try:
            self.handle = lock_game(self.db_path)
        except GameLocked:
            raise AdminError(
                f"{self.db_path} is open in another process (a server or a terminal); stop it first"
            ) from None

    def __exit__(self, *exc):
        self.handle.close()
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(prog="friendslop-admin", description="Friendslop game database admin.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("import", help="load an old friendslop-state.json save into the database")
    p.add_argument("json", help="the JSON save to import")
    p.add_argument("--db", default=str(DB_FILE))
    p.add_argument("--map", default=str(SAMPLE_MAP_FILE), help="map the save was played on")
    p.add_argument("--force", action="store_true", help="replace a game already in the database")

    p = sub.add_parser("backup", help="copy the database to a timestamped file (safe while running)")
    p.add_argument("--db", default=str(DB_FILE))
    p.add_argument("--dir", default="backups", help="where backups go (default: backups)")
    p.add_argument("--keep", type=int, default=14, help="newest backups to keep; 0 keeps all (default: 14)")

    p = sub.add_parser("restore", help="replace the database with a backup (stop the game first)")
    p.add_argument("backup", help="the backup file to restore")
    p.add_argument("--db", default=str(DB_FILE))

    p = sub.add_parser("check", help="check the database's integrity and show a summary")
    p.add_argument("--db", default=str(DB_FILE))

    args = parser.parse_args(argv)
    try:
        if args.command == "import":
            game = import_json(args.json, args.db, args.map, force=args.force)
            print(f"Imported {args.json} into {args.db}: day {game.day}, {len(game.players)} players.")
        elif args.command == "backup":
            print(f"Backed up {args.db} to {backup(args.db, args.dir, args.keep)}")
        elif args.command == "restore":
            kept = restore(args.backup, args.db)
            print(f"Restored {args.db} from {args.backup}.")
            if kept:
                print(f"The previous database is kept as {kept}.")
        elif args.command == "check":
            print(check(args.db))
    except (AdminError, MapError, db.SchemaTooNew) as e:
        sys.exit(f"friendslop-admin: {e}")


if __name__ == "__main__":
    main()
