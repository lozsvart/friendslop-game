"""Admin tasks for a game database (the `friendslop-admin` command).

    friendslop-admin create-game --players players.csv [--map FILE | --seed N] [--db friendslop.db] [--force]
    friendslop-admin generate-map [--seed N] [--out FILE]
    friendslop-admin check-map FILE
    friendslop-admin reset-secret NAME... | --all | --admin [--db friendslop.db]
    friendslop-admin import friendslop-state.json [--db friendslop.db] [--force]
    friendslop-admin backup [--db friendslop.db] [--dir backups] [--keep 14]
    friendslop-admin restore backups/friendslop-20261207-030000.db [--db friendslop.db]
    friendslop-admin check [--db friendslop.db]

backup, check, generate-map and check-map work while the game is running. The
others need the game closed (no server or local terminal using it).

players.csv has a header line and one player per line:

    name,team
    alice,a
    erin,b
"""

import argparse
import csv
import json
import os
import random
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import auth, db, mapcheck, mapgen, storage
from .game import Game
from .mapfile import SAMPLE_MAP_FILE, MapError, format_map, load_map
from .rules import BASES
from .service import GameLocked, lock_game


def default_db():
    """$FRIENDSLOP_DB (as set in the Docker image), else friendslop.db in the current directory."""
    return Path(os.environ.get("FRIENDSLOP_DB", "").strip() or "friendslop.db")


LEGACY_JSON = Path("friendslop-state.json")
BACKUP_PREFIX = "friendslop-"
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,19}$")
MAX_PER_TEAM = 8  # the design plays 4 against 4


class AdminError(Exception):
    """A problem to report to the admin, without a traceback."""


def default_backup_dir(db_path):
    """$FRIENDSLOP_BACKUP_DIR, else backups/ next to the database (as the nightly backup uses)."""
    return Path(os.environ.get("FRIENDSLOP_BACKUP_DIR", "").strip() or Path(db_path).parent / "backups")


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


def read_roster(csv_path):
    """{team: [names]} from a players CSV (columns: name, team), in file order."""
    csv_path = Path(csv_path)
    if not csv_path.exists():
        raise AdminError(f"{csv_path} doesn't exist")
    with csv_path.open(newline="") as f:
        reader = csv.DictReader(line for line in f if line.strip() and not line.lstrip().startswith("#"))
        if not reader.fieldnames or {"name", "team"} - {h.strip().lower() for h in reader.fieldnames}:
            raise AdminError(f"{csv_path}: the first line must be the header 'name,team'")
        roster: dict[str, list[str]] = {team: [] for team in sorted(BASES)}
        seen = set()
        for n, row in enumerate(reader, 2):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
            name, team = row["name"].lower(), row["team"].lower()
            if not NAME_PATTERN.match(name):
                raise AdminError(
                    f"{csv_path}:{n}: '{row['name']}' isn't a valid name "
                    "(a lowercase letter, then up to 19 letters, digits, - or _)"
                )
            if team not in roster:
                raise AdminError(
                    f"{csv_path}:{n}: team must be one of {', '.join(roster)}, not '{row['team']}'"
                )
            if name in seen:
                raise AdminError(f"{csv_path}:{n}: '{name}' is listed twice")
            seen.add(name)
            roster[team].append(name)
    for team, names in roster.items():
        if not 1 <= len(names) <= MAX_PER_TEAM:
            raise AdminError(
                f"{csv_path}: team {team.upper()} needs 1 to {MAX_PER_TEAM} players, not {len(names)}"
            )
    return roster


def load_checked_map(map_path):
    """Read a map file and refuse it if mapcheck finds problems. Returns (grid, items)."""
    grid, items = load_map(Path(map_path))
    problems = mapcheck.check_map(grid, items)
    if problems:
        raise AdminError(f"{map_path} isn't playable:\n  " + "\n  ".join(problems))
    return grid, items


def generated_map(seed):
    """(grid, items) for seed, or an AdminError if the generator can't make one."""
    try:
        return mapgen.generate(seed)
    except mapgen.MapGenError as e:
        raise AdminError(str(e)) from None


def generate_map_text(seed):
    """The map file for seed, with a header saying how it was made."""
    grid, items = generated_map(seed)
    header = [
        f"Friendslop map, generated: seed {seed}, generator v{mapgen.GENERATOR_VERSION}",
        f"Make it again with:  friendslop-admin generate-map --seed {seed}",
        "25x25, point-symmetric: (x,y) mirrors to (24-x, 24-y). x goes right, y goes down.",
    ]
    return format_map(grid, items, header)


def check_map_file(map_path):
    """(problems, report lines) for a map file."""
    grid, items = load_map(Path(map_path))
    problems = mapcheck.check_map(grid, items)
    report = mapcheck.summary(grid, items)
    report.append("Symmetric: " + ("yes" if mapcheck.is_symmetric(grid, items) else "no"))
    return problems, report


def create_game(csv_path, db_path, map_path=SAMPLE_MAP_FILE, force=False, now=None, seed=None):
    """Start a new game with the players in csv_path, on the map in map_path, or on a
    generated map if seed is given. A map file with problems is refused.

    Returns (game, {player: secret}, admin_secret). The secrets exist only in what
    this returns: the database keeps their hashes.
    """
    roster = read_roster(csv_path)
    db_path = Path(db_path)
    now = now or datetime.now(UTC)
    with _game_closed(db_path):
        store = db.GameStore(db_path)
        try:
            if store.has_game() and not force:
                raise AdminError(
                    f"{db_path} already has a game; add --force to replace it (and its event log)"
                )
            if seed is not None:
                grid, map_items = generated_map(seed)
            else:
                grid, map_items = load_checked_map(map_path)
            game = Game.new(grid, map_items, roster=roster, now=now)
            store.create(game, now)
            secrets = {}
            for player in game.players:
                secrets[player] = auth.new_player_secret()
                store.set_secret(player, auth.digest(secrets[player]))
            admin_secret = auth.new_admin_secret()
            store.set_admin_hash(auth.digest(admin_secret))
            return game, secrets, admin_secret
        finally:
            store.close()


def reset_secrets(db_path, players=(), everyone=False, admin=False):
    """Give players (or everyone, or the admin) new secrets. Old secrets stop working and
    the players' sessions are logged out. Returns {name: secret}, the admin as '(admin)'."""
    db_path = Path(db_path)
    if not db_path.exists():
        raise AdminError(f"{db_path} doesn't exist")
    with _game_closed(db_path):
        store = db.GameStore(db_path)
        try:
            if not store.has_game():
                raise AdminError(f"{db_path} has no game yet; create one with create-game")
            known = [r[0] for r in store.conn.execute("SELECT name FROM players ORDER BY team, seat")]
            names = known if everyone else list(players)
            unknown = [n for n in names if n not in known]
            if unknown:
                raise AdminError(
                    f"no player called {', '.join(repr(n) for n in unknown)}; players: {', '.join(known)}"
                )
            new = {}
            for name in names:
                new[name] = auth.new_player_secret()
                store.set_secret(name, auth.digest(new[name]))
            if admin:
                new["(admin)"] = auth.new_admin_secret()
                store.set_admin_hash(auth.digest(new["(admin)"]))
            return new
        finally:
            store.close()


def print_secrets(secrets, teams=None):
    width = max(len(n) for n in secrets)
    for name, secret in secrets.items():
        team = f"  team {teams[name].upper()}" if teams and name in teams else ""
        print(f"  {name:<{width}}{team}  {secret}")
    print(
        "\nThese secrets are shown only once (the database keeps only their hashes). Send each player\n"
        "their own secret privately; they log in with:  friendslop login <server URL> <secret>"
    )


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

    p = sub.add_parser("create-game", help="start a new game and print each player's login secret")
    p.add_argument("--players", required=True, help="CSV with a 'name,team' header and one player per line")
    p.add_argument("--db", default=str(default_db()))
    where = p.add_mutually_exclusive_group()
    where.add_argument(
        "--map", default=str(SAMPLE_MAP_FILE), help="map file to play on (default: the sample map)"
    )
    where.add_argument("--seed", type=int, help="play on a generated map instead (see generate-map)")
    p.add_argument("--force", action="store_true", help="replace a game already in the database")

    p = sub.add_parser("generate-map", help="make a new map from a seed and print it (or save it with --out)")
    p.add_argument("--seed", type=int, help="the same seed always makes the same map (default: a random one)")
    p.add_argument("--out", help="write the map file here instead of printing it")

    p = sub.add_parser("check-map", help="check that a map file is playable and show how far things are")
    p.add_argument("map", help="the map file")

    p = sub.add_parser("reset-secret", help="give players (or the admin) new secrets; old ones stop working")
    p.add_argument("players", nargs="*", help="player names")
    p.add_argument("--all", action="store_true", help="every player")
    p.add_argument("--admin", action="store_true", help="the admin secret")
    p.add_argument("--db", default=str(default_db()))

    p = sub.add_parser("import", help="load an old friendslop-state.json save into the database")
    p.add_argument("json", help="the JSON save to import")
    p.add_argument("--db", default=str(default_db()))
    p.add_argument("--map", default=str(SAMPLE_MAP_FILE), help="map the save was played on")
    p.add_argument("--force", action="store_true", help="replace a game already in the database")

    p = sub.add_parser("backup", help="copy the database to a timestamped file (safe while running)")
    p.add_argument("--db", default=str(default_db()))
    p.add_argument(
        "--dir", help="where backups go (default: $FRIENDSLOP_BACKUP_DIR, else backups/ next to the database)"
    )
    p.add_argument("--keep", type=int, default=14, help="newest backups to keep; 0 keeps all (default: 14)")

    p = sub.add_parser("restore", help="replace the database with a backup (stop the game first)")
    p.add_argument("backup", help="the backup file to restore")
    p.add_argument("--db", default=str(default_db()))

    p = sub.add_parser("check", help="check the database's integrity and show a summary")
    p.add_argument("--db", default=str(default_db()))

    args = parser.parse_args(argv)
    try:
        if args.command == "create-game":
            game, secrets, admin_secret = create_game(
                args.players, args.db, args.map, force=args.force, seed=args.seed
            )
            on = f"a generated map (seed {args.seed})" if args.seed is not None else args.map
            print(
                f"Created a new game in {args.db} on {on} with {len(game.players)} players. Login secrets:\n"
            )
            print_secrets({**secrets, "(admin)": admin_secret}, game.team_of)
        elif args.command == "generate-map":
            seed = args.seed if args.seed is not None else random.randrange(1_000_000)
            text = generate_map_text(seed)
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8")
                print(f"Wrote the map for seed {seed} to {args.out}.")
            else:
                print(text)
            grid, items = generated_map(seed)
            print("\n".join(mapcheck.summary(grid, items)))
        elif args.command == "check-map":
            problems, report = check_map_file(args.map)
            print("\n".join(report))
            if problems:
                sys.exit(f"friendslop-admin: {args.map} isn't playable:\n  " + "\n  ".join(problems))
            print(f"{args.map} is playable.")
        elif args.command == "reset-secret":
            if not (args.players or args.all or args.admin):
                parser.error("name the players, or use --all or --admin")
            new = reset_secrets(args.db, args.players, everyone=args.all, admin=args.admin)
            print("New secrets (the old ones no longer work, and these players are logged out):\n")
            print_secrets(new)
        elif args.command == "import":
            game = import_json(args.json, args.db, args.map, force=args.force)
            print(f"Imported {args.json} into {args.db}: day {game.day}, {len(game.players)} players.")
            print("Nobody can log in to it over the server yet: give everyone secrets with")
            print(f"    friendslop-admin reset-secret --all --admin --db {args.db}")
        elif args.command == "backup":
            backup_dir = args.dir or default_backup_dir(args.db)
            print(f"Backed up {args.db} to {backup(args.db, backup_dir, args.keep)}")
        elif args.command == "restore":
            kept = restore(args.backup, args.db)
            print(f"Restored {args.db} from {args.backup}.")
            if kept:
                print(f"The previous database is kept as {kept}.")
        elif args.command == "check":
            print(check(args.db))
    except (AdminError, MapError, db.SchemaTooNew, OSError) as e:
        sys.exit(f"friendslop-admin: {e}")


if __name__ == "__main__":
    main()
