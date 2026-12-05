"""The single owner of a running game.

GameService holds the only live Game, serialises every change with a lock, and
stores each change in SQLite (db.GameStore): the new state and the events it
produced are written in one transaction. Clients poll the event log to see what
others did; event ids are the game's version and survive restarts. It is used
by server.py (HTTP) and by the terminal in local mode. No Flask here.

Every method returns plain JSON-ready dicts:
    actions -> {"ok": True, "message": ..., "version": n}
               {"ok": False, "error": ..., "version": n}   (refused: nothing changed)
"""

import fcntl
import re
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from . import auth, text
from .commands import CommandError, run_command
from .db import MAX_EVENTS_PER_READ, GameStore, latest_version
from .game import BASE, ActionRefused, Game, Thrown, UnknownPlayer
from .rules import DIRECTIONS, RELICS_TO_WIN
from .views import check_team, team_map

NEWS_LIMIT = 50  # events listed in a player's news; older ones are only counted


def utc_now() -> datetime:
    return datetime.now(UTC)


class GameLocked(Exception):
    """Another process already has this game open."""


class BadRequest(ValueError):
    """The request itself is malformed (e.g. an unknown direction)."""


class GameService:
    def __init__(
        self,
        db_path,
        grid,
        map_items,
        ap_enabled=True,
        new=False,
        create_if_missing=True,
        client_id="local",
        admin_secret=None,
        clock: Callable[[], datetime] = utc_now,
    ):
        """Open the game in db_path, or start one from grid and map_items if there is none
        (or new is set, which replaces the stored game and its event log)."""
        self.db_path = Path(db_path)
        self.client_id = client_id  # default client name for events from this process
        # Where time comes from. Time-based rules (daily AP reset, cooldowns, the
        # deadline) must call self.now() rather than datetime.now(), so tests can
        # inject a fake clock.
        self.now = clock
        self.ap_enabled = ap_enabled
        self._lock = threading.Lock()
        self._file_lock = lock_game(self.db_path)
        self._pending: list[dict] = []  # events of the change in progress
        try:
            self.store = GameStore(self.db_path)
        except BaseException:
            self._file_lock.close()
            raise
        try:
            if not new and not create_if_missing and not self.store.has_game():
                raise LookupError(f"{self.db_path} has no game yet")
            if new or not self.store.has_game():
                self.game = Game.new(grid, map_items, ap_enabled=ap_enabled, now=self.now())
                self.store.create(self.game, self.now())
            else:
                self.game = self.store.load(ap_enabled=ap_enabled)
            self.version = self.store.version()
            # Logins are cached: secrets and the admin secret can only change while the
            # game is closed (friendslop-admin), so these can't go stale.
            self._token_players = self.store.tokens()
            self._admin_hash = self.store.admin_hash()
            # An extra admin secret from the environment (e.g. a Fly secret), besides the stored one.
            self._extra_admin_hash = auth.digest(admin_secret) if admin_secret else None
            self._tick()  # days that started while the game was closed
        except BaseException:
            self.close()
            raise

    def close(self):
        """Release the game so another process can open it."""
        if self._file_lock:
            self.store.close()
            self._file_lock.close()
            self._file_lock = None

    # --- identity ----------------------------------------------------------

    def login(self, secret):
        """Trade a player's secret for a new session token. Raises auth.NotAuthenticated."""
        with self._lock:
            player = self.store.player_for_secret(auth.digest(secret)) if isinstance(secret, str) else None
            if player is None:
                raise auth.NotAuthenticated("unknown secret")
            token = auth.new_token()
            token_hash = auth.digest(token)
            self.store.add_token(token_hash, player, self.now())
            self._token_players[token_hash] = player
            return {"token": token, "player": player, "team": self.game.team_of[player]}

    def identify(self, token):
        """The Identity behind a bearer token (a session token or the admin secret), or None."""
        if not isinstance(token, str) or not token:
            return None
        token_hash = auth.digest(token)
        with self._lock:
            if auth.same_digest(token_hash, self._admin_hash) or auth.same_digest(
                token_hash, self._extra_admin_hash
            ):
                return auth.ADMIN
            player = self._token_players.get(token_hash)
            return auth.Identity(player=player, team=self.game.team_of[player]) if player else None

    def can_log_in(self):
        """Whether any player could log in: at least one of them has a secret."""
        with self._lock:
            return bool(self.store.players_with_secrets())

    # --- reads -------------------------------------------------------------

    def view(self, team):
        """The team's view of the map (views.team_map) plus version and ap_enabled."""
        with self._lock:
            self._tick()
            data = team_map(self.game, team)
            data["version"] = self.version
            data["ap_enabled"] = self.game.ap_enabled
            return data

    def events(self, since=0, team=None, limit=MAX_EVENTS_PER_READ):
        """A page of events newer than version since, oldest first.

        Returns {version, events, more, next_since}: when more is true, ask again with
        since=next_since for the next page. A since above the current version means
        the client saw a different game; it should reload.

        With a team, only that team's events and game-wide ones (a new day) are
        returned, so a team can't follow the other team's moves.
        """
        limit = max(1, min(limit, MAX_EVENTS_PER_READ))
        with self._lock:
            self._tick()
            if team is not None:
                team = check_team(self.game, team)
            events = self.store.events(since, team, limit + 1)
            more = len(events) > limit
            events = events[:limit]
            return {
                "version": self.version,
                "events": events,
                "more": more,
                "next_since": events[-1]["version"] if more else None,
            }

    def scoreboard(self):
        """Relics and items delivered per team: what decides the game (no positions)."""
        with self._lock:
            self._tick()
            game = self.game
            return {
                "day": game.day,
                "relics_to_win": RELICS_TO_WIN,
                "winner": game.winner,
                "teams": [
                    {
                        "team": team,
                        "players": game.members(team),
                        "relics": state.relics_delivered,
                        "items_delivered": len(state.delivered),
                    }
                    for team, state in sorted(game.teams.items())
                ],
                "version": self.version,
            }

    def news(self, player, limit=NEWS_LIMIT):
        """What player missed since they last marked news as read.

        Returns {since, version, total, events, for_you}: events are the newest `limit`
        of their team's and game-wide events not done by them (total counts them all);
        for_you are the events about them, such as a teammate's throw they caught.
        """
        with self._lock:
            self._tick()
            self._check_player(player)
            since = self.store.news_seen(player)
            events, total, for_you = self.store.news(player, self.game.team_of[player], since, limit)
            return {
                "since": since,
                "version": self.version,
                "total": total,
                "events": events,
                "for_you": for_you,
            }

    def mark_news_seen(self, player, version):
        """Record that player has read the news up to version (capped at the current version)."""
        with self._lock:
            self._check_player(player)
            seen = max(0, min(int(version), self.version))
            self.store.set_news_seen(player, seen)
            return {"ok": True, "seen": max(seen, self.store.news_seen(player)), "version": self.version}

    def health(self):
        """A cheap liveness check: the game is loaded and the database answers."""
        with self._lock:
            schema = self.store.conn.execute("PRAGMA user_version").fetchone()[0]
            return {"ok": schema == latest_version(), "schema": schema, "version": self.version}

    # --- actions -----------------------------------------------------------

    def move(self, player, steps, client=None):
        """Apply steps (direction names) in order, stopping at the first refusal."""
        bad = [s for s in steps if s not in DIRECTIONS]
        if not steps or bad:
            raise BadRequest(f"steps must be a non-empty list of: {' '.join(DIRECTIONS)}")
        with self._lock:
            self._tick()
            self._check_player(player)
            messages, stopped, reason = [], None, None
            for step in steps:
                try:
                    result = self.game.move(player, step)
                except ActionRefused as e:
                    stopped, reason = text.message(e), refusal_reason(e)
                    break
                messages.append(self._record(player, text.message(result), client))
            if messages:
                self._commit()
            x, y = self.game.players[player]
            return {
                "ok": stopped is None,
                "messages": messages,
                "stopped": stopped,
                "reason": reason,
                "position": {"x": x, "y": y},
                "version": self.version,
            }

    def command(self, player, line, client=None):
        """Run a ':' command line (pick, drop, throw [who|base], turn) as player."""
        with self._lock:
            self._tick()
            self._check_player(player)
            return self._apply(player, lambda: run_command(self.game, player, line), client)

    def pick(self, player, client=None):
        return self.command(player, "pick", client)

    def drop(self, player, client=None):
        return self.command(player, "drop", client)

    def throw(self, player, target, client=None):
        if not isinstance(target, str) or not target.strip():
            raise BadRequest("target must be a player name or number, or 'base'")
        return self.command(player, f"throw {target}", client)

    def end_day(self, client=None):
        with self._lock:
            self._tick()
            return self._apply(None, self.game.end_day, client)

    # --- internals (call with self._lock held) -----------------------------

    def _tick(self):
        """Apply daily resets (06:00 Budapest) that happened since the last call.

        Called at the start of every read and action, so AP is always current
        even though nothing runs in the background.
        """
        before = self.game.ap_updated_at
        started = self.game.refresh_ap(self.now())
        if started:
            self._record(None, text.message(started), "clock")
        if started or before is None:  # also store the clock's first start
            self._commit()

    def _check_player(self, player):
        if player not in self.game.players:
            raise UnknownPlayer(name=player)

    def _apply(self, player, action, client):
        try:
            result = action()
        except (ActionRefused, CommandError) as e:
            error = text.message(e) if isinstance(e, ActionRefused) else str(e)
            return {"ok": False, "error": error, "reason": refusal_reason(e), "version": self.version}
        if result is None:  # empty command line
            return {"ok": True, "message": "", "version": self.version}
        about = result.target if isinstance(result, Thrown) and result.target != BASE else None
        message = self._record(player, text.message(result), client, about)
        self._commit()
        return {"ok": True, "message": message, "version": self.version}

    def _record(self, player, message, client, about=None):
        """Queue an event for the change in progress; _commit stores it. about names a player
        the event concerns besides the actor (e.g. who caught a throw), for their news."""
        self._pending.append(
            {
                "time": self.now().isoformat(),
                "client": client or self.client_id,
                "player": player,
                "team": self.game.team_of.get(player) if player else None,
                "message": message,
                "about": about,
            }
        )
        return message

    def _commit(self):
        """Store the game and the queued events in one transaction.

        If that fails, the change is undone in memory too (the game is reloaded
        from the database), so memory and disk never disagree.
        """
        pending, self._pending = self._pending, []
        try:
            stored = self.store.commit(self.game, pending)
        except BaseException:
            self.game = self.store.load(ap_enabled=self.ap_enabled)
            raise
        if stored:
            self.version = stored[-1]["version"]


def refusal_reason(error):
    """A machine-readable reason for a refusal: NotEnoughAp -> 'not_enough_ap'."""
    if isinstance(error, CommandError):
        return "bad_command"
    return re.sub(r"(?<!^)(?=[A-Z])", "_", type(error).__name__).lower()


def lock_game(db_path):
    """Take the exclusive lock on <db>.lock that marks a game as open; keep the returned
    handle open for as long as the game is in use. Raises GameLocked if it's taken."""
    handle = open(db_path.with_name(db_path.name + ".lock"), "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise GameLocked("the game is already open in another process; connect to it with --server") from None
    return handle
