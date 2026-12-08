"""SQLite storage for a running game.

GameStore keeps the game in an SQLite file (default friendslop.db). The schema
lives in friendslop/migrations/NNNN_name.sql; files are applied in order, and
PRAGMA user_version records how far a database has got.

Every change is written by commit(game, events): one transaction that writes the
game's state and appends its events, so a crash leaves either the old state or
the new one, never half of each. Event ids are the game's version numbers; they
only grow, also across restarts.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

from .game import Game, TeamState
from .rules import make_item

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
MAX_EVENTS_PER_READ = 500


class SchemaTooNew(Exception):
    """The database was written by a newer version of the game."""


def migrations():
    """[(version, path)] for every migration file, in order."""
    found = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        number = path.name.split("_", 1)[0]
        if number.isdigit():
            found.append((int(number), path))
    return found


def latest_version():
    return max(v for v, _ in migrations())


def connect(path):
    """Open the database with the settings every connection should use."""
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")  # readers (e.g. a backup) don't block the game
    conn.execute("PRAGMA synchronous = FULL")  # a committed action survives a power cut
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def migrate(conn):
    """Apply the migrations the database hasn't had yet. Returns the versions applied."""
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    if current > latest_version():
        raise SchemaTooNew(
            f"the database has schema version {current}, but this version of the game only knows up to "
            f"{latest_version()}: update the game"
        )
    applied = []
    for version, path in migrations():
        if version <= current:
            continue
        # executescript commits on its own, so the migration and its version bump share one script.
        conn.executescript(f"BEGIN;\n{path.read_text()}\nPRAGMA user_version = {version};\nCOMMIT;")
        applied.append(version)
    return applied


class GameStore:
    def __init__(self, path):
        self.path = Path(path)
        self.conn = connect(self.path)
        migrate(self.conn)

    def close(self):
        self.conn.close()

    # --- whole game --------------------------------------------------------

    def has_game(self):
        return self.conn.execute("SELECT COUNT(*) FROM game").fetchone()[0] == 1

    def create(self, game, now: datetime):
        """Store a new game, replacing any game (and event log) already in the file."""
        with self._transaction():
            tables = ("events", "deliveries", "team_unlocks", "team_vision", "items", "tokens", "players")
            for table in tables:
                self.conn.execute(f"DELETE FROM {table}")
            self.conn.execute("DELETE FROM game")
            self.conn.execute("DELETE FROM teams")
            self.conn.execute("DELETE FROM tiles")
            self.conn.execute("DELETE FROM sqlite_sequence WHERE name = 'events'")
            self.conn.executemany(
                "INSERT INTO tiles (x, y, terrain) VALUES (?, ?, ?)",
                [(x, y, sym) for y, row in enumerate(game.grid) for x, sym in enumerate(row)],
            )
            self.conn.executemany(
                "INSERT INTO teams (team, base_x, base_y) VALUES (?, ?, ?)",
                [(team, *state.base) for team, state in game.teams.items()],
            )
            self.conn.execute(
                "INSERT INTO game (id, day, created_at) VALUES (1, ?, ?)", (game.day, now.isoformat())
            )
            self._write_state(game)

    def load(self, ap_enabled=True):
        """Read the stored game. ap_enabled is a setting of the run, not of the game."""
        c = self.conn
        meta = c.execute("SELECT day, winner, ap_updated_at FROM game").fetchone()
        if meta is None:
            raise LookupError(f"{self.path} has no game yet")
        cols, rows = c.execute("SELECT MAX(x) + 1, MAX(y) + 1 FROM tiles").fetchone()
        grid = [[""] * cols for _ in range(rows)]
        for row in c.execute("SELECT x, y, terrain FROM tiles"):
            grid[row["y"]][row["x"]] = row["terrain"]
        teams = {
            row["team"]: TeamState(base=(row["base_x"], row["base_y"]))
            for row in c.execute("SELECT team, base_x, base_y FROM teams ORDER BY team")
        }
        for row in c.execute("SELECT team, x, y FROM team_vision"):
            teams[row["team"]].seen.add((row["x"], row["y"]))
        for row in c.execute("SELECT team, obstacle FROM team_unlocks"):
            teams[row["team"]].unlocked.add(row["obstacle"])
        for row in c.execute("SELECT team, kind FROM deliveries ORDER BY id"):
            teams[row["team"]].delivered.append(row["kind"])
        players, team_of, ap = {}, {}, {}
        for row in c.execute("SELECT name, team, x, y, ap FROM players ORDER BY team, seat"):
            players[row["name"]] = (row["x"], row["y"])
            team_of[row["name"]] = row["team"]
            ap[row["name"]] = row["ap"]
        items, carrying = {}, dict.fromkeys(players)
        for row in c.execute("SELECT id, kind, x, y, carrier FROM items ORDER BY id"):
            item = make_item(row["kind"], row["id"])
            if row["carrier"] is None:
                items[(row["x"], row["y"])] = item
            else:
                carrying[row["carrier"]] = item
        updated = meta["ap_updated_at"]
        return Game(
            grid=["".join(row) for row in grid],
            players=players,
            team_of=team_of,
            teams=teams,
            items=items,
            carrying=carrying,
            ap=ap,
            day=meta["day"],
            winner=meta["winner"],
            ap_updated_at=datetime.fromisoformat(updated) if updated else None,
            ap_enabled=ap_enabled,
        )

    def commit(self, game, events=()):
        """Write the game's current state and append events, in one transaction.

        events are dicts with time, client, player, team, message and (optionally) about.
        Returns them with their version (event id) filled in.
        """
        stored = []
        with self._transaction():
            self._write_state(game)
            for event in events:
                event = {"about": None, **event}
                cur = self.conn.execute(
                    "INSERT INTO events (time, client, player, team, message, about) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        event["time"],
                        event["client"],
                        event["player"],
                        event["team"],
                        event["message"],
                        event["about"],
                    ),
                )
                stored.append({"version": cur.lastrowid, **event})
        return stored

    # --- secrets and tokens (only their hashes are stored) ---------------------

    def set_secret(self, player, secret_hash):
        """Give a player a new login secret; this logs out all their sessions."""
        with self._transaction():
            if (
                self.conn.execute(
                    "UPDATE players SET secret_hash = ? WHERE name = ?", (secret_hash, player)
                ).rowcount
                != 1
            ):
                raise LookupError(f"no player called '{player}'")
            self.conn.execute("DELETE FROM tokens WHERE player = ?", (player,))

    def set_admin_hash(self, admin_hash):
        with self._transaction():
            self.conn.execute("UPDATE game SET admin_hash = ? WHERE id = 1", (admin_hash,))

    def admin_hash(self):
        row = self.conn.execute("SELECT admin_hash FROM game").fetchone()
        return row[0] if row else None

    def player_for_secret(self, secret_hash):
        row = self.conn.execute("SELECT name FROM players WHERE secret_hash = ?", (secret_hash,)).fetchone()
        return row[0] if row else None

    def players_with_secrets(self):
        return [r[0] for r in self.conn.execute("SELECT name FROM players WHERE secret_hash IS NOT NULL")]

    def add_token(self, token_hash, player, now: datetime):
        with self._transaction():
            self.conn.execute(
                "INSERT INTO tokens (token_hash, player, created_at) VALUES (?, ?, ?)",
                (token_hash, player, now.isoformat()),
            )

    def tokens(self):
        """{token_hash: player} for every live session."""
        return {r[0]: r[1] for r in self.conn.execute("SELECT token_hash, player FROM tokens")}

    # --- events ------------------------------------------------------------

    def version(self):
        """The newest event id: the game's version."""
        return self.conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0]

    def events(self, since=0, team=None, limit=MAX_EVENTS_PER_READ):
        """Up to limit events after version since, oldest first; with a team, that team's and
        game-wide events only."""
        query = f"SELECT {_EVENT_COLUMNS} FROM events WHERE id > ?"
        args: list = [since]
        if team is not None:
            query += " AND (team IS NULL OR team = ?)"
            args.append(team)
        query += " ORDER BY id LIMIT ?"
        args.append(limit)
        return [_event(r) for r in self.conn.execute(query, args)]

    # --- news: what a player missed ------------------------------------------

    def news_seen(self, player):
        row = self.conn.execute("SELECT news_seen FROM players WHERE name = ?", (player,)).fetchone()
        return row[0] if row else 0

    def set_news_seen(self, player, version):
        """Record that player has read up to version (it never goes back)."""
        with self._transaction():
            self.conn.execute(
                "UPDATE players SET news_seen = MAX(news_seen, ?) WHERE name = ?", (version, player)
            )

    def news(self, player, team, since, limit):
        """What player missed after version since: (newest `limit` of the team's and game-wide
        events not done by them, oldest first; how many there are in all; events about them)."""
        where = "id > ? AND (team IS NULL OR team = ?) AND (player IS NULL OR player != ?)"
        args = (since, team, player)
        total = self.conn.execute(f"SELECT COUNT(*) FROM events WHERE {where}", args).fetchone()[0]
        newest = self.conn.execute(
            f"SELECT {_EVENT_COLUMNS} FROM events WHERE {where} ORDER BY id DESC LIMIT ?", (*args, limit)
        ).fetchall()
        about = self.conn.execute(
            f"SELECT {_EVENT_COLUMNS} FROM events WHERE id > ? AND about = ? ORDER BY id", (since, player)
        ).fetchall()
        return [_event(r) for r in reversed(newest)], total, [_event(r) for r in about]

    # --- internals ---------------------------------------------------------

    def _transaction(self):
        return _Transaction(self.conn)

    def _write_state(self, game):
        """Replace everything that changes during play with the game's current state."""
        c = self.conn
        c.execute(
            "UPDATE game SET day = ?, winner = ?, ap_updated_at = ? WHERE id = 1",
            (game.day, game.winner, game.ap_updated_at.isoformat() if game.ap_updated_at else None),
        )
        for table in ("items", "deliveries", "team_unlocks", "team_vision"):
            c.execute(f"DELETE FROM {table}")
        seats: dict[str, int] = {}
        rows = []
        for name, (x, y) in game.players.items():
            team = game.team_of[name]
            seats[team] = seats.get(team, -1) + 1
            rows.append((name, team, seats[team], x, y, game.ap[name]))
        # Updated in place, not replaced: a player's row also holds their login secret.
        c.executemany(
            "INSERT INTO players (name, team, seat, x, y, ap) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (name) DO UPDATE SET team = excluded.team, seat = excluded.seat, "
            "x = excluded.x, y = excluded.y, ap = excluded.ap",
            rows,
        )
        next_id = 1 + max(
            [i["id"] for i in game.items.values() if i.get("id")]
            + [i["id"] for i in game.carrying.values() if i and i.get("id")]
            + [0]
        )
        item_rows = []
        for (x, y), item in game.items.items():
            next_id = _ensure_id(item, next_id)
            item_rows.append((item["id"], item["name"], x, y, None))
        for name, item in game.carrying.items():
            if item:
                next_id = _ensure_id(item, next_id)
                item_rows.append((item["id"], item["name"], None, None, name))
        c.executemany("INSERT INTO items (id, kind, x, y, carrier) VALUES (?, ?, ?, ?, ?)", item_rows)
        for team, state in game.teams.items():
            c.executemany(
                "INSERT INTO team_vision (team, x, y) VALUES (?, ?, ?)", [(team, x, y) for x, y in state.seen]
            )
            c.executemany(
                "INSERT INTO team_unlocks (team, obstacle) VALUES (?, ?)", [(team, o) for o in state.unlocked]
            )
            c.executemany(
                "INSERT INTO deliveries (team, kind) VALUES (?, ?)", [(team, k) for k in state.delivered]
            )


def _ensure_id(item, next_id):
    """Give an item without an id (e.g. one made in a test) the next free id."""
    if not item.get("id"):
        item["id"] = next_id
        next_id += 1
    return next_id


_EVENT_COLUMNS = "id, time, client, player, team, message, about"


def _event(row):
    return {
        "version": row["id"],
        "time": row["time"],
        "client": row["client"],
        "player": row["player"],
        "team": row["team"],
        "message": row["message"],
        "about": row["about"],
    }


class _Transaction:
    """BEGIN IMMEDIATE ... COMMIT, or ROLLBACK if the block raises."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        return False


def backup(source_path, target_path):
    """Copy a database consistently, even while the game is running (SQLite's online backup)."""
    target_path = Path(target_path)
    if target_path.exists():
        raise FileExistsError(f"{target_path} already exists")
    source_path = Path(source_path)
    if not source_path.exists():
        raise FileNotFoundError(f"{source_path} doesn't exist")
    src = connect(source_path)
    dst = sqlite3.connect(target_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def check(path):
    """Problems found in a database file: [] when it's healthy."""
    if not Path(path).exists():
        return [f"{path} doesn't exist"]
    try:
        return _check(path)
    except sqlite3.DatabaseError as e:
        return [f"not a game database ({e})"]


def _check(path):
    conn = connect(path)
    try:
        problems = [r[0] for r in conn.execute("PRAGMA integrity_check") if r[0] != "ok"]
        problems += [f"foreign key problem in {r[0]}" for r in conn.execute("PRAGMA foreign_key_check")]
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version != latest_version():
            problems.append(f"schema version {version}, expected {latest_version()}")
        elif conn.execute("SELECT COUNT(*) FROM game").fetchone()[0] != 1:
            problems.append("no game in the database")
        return problems
    finally:
        conn.close()
