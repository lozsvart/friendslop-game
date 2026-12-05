"""The single owner of a running game.

GameService holds the only live Game, serialises every change with a lock,
saves after each change, and records an event log that clients poll to see
what others did. It is used by server.py (HTTP) and by the terminal in local
mode. No Flask here.

Every method returns plain JSON-ready dicts:
    actions -> {"ok": True, "message": ..., "version": n}
               {"ok": False, "error": ..., "version": n}   (refused: nothing changed)
"""

import fcntl
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from . import storage, text
from .commands import CommandError, run_command
from .game import ActionRefused, Game, UnknownPlayer
from .rules import DIRECTIONS
from .views import check_team, team_map

MAX_EVENTS = 500


def utc_now() -> datetime:
    return datetime.now(UTC)


class GameLocked(Exception):
    """Another process already has this save open."""


class BadRequest(ValueError):
    """The request itself is malformed (e.g. an unknown direction)."""


class GameService:
    def __init__(
        self,
        state_file,
        grid,
        map_items,
        ap_enabled=True,
        new=False,
        client_id="local",
        clock: Callable[[], datetime] = utc_now,
    ):
        self.state_file = state_file
        self.client_id = client_id  # default client name for events from this process
        # Where time comes from. Time-based rules (daily AP reset, cooldowns, the
        # deadline) must call self.now() rather than datetime.now(), so tests can
        # inject a fake clock.
        self.now = clock
        self._lock = threading.Lock()
        self._file_lock = _lock_file(state_file)
        self.version = 0
        self._events: list[dict] = []
        if new or not state_file.exists():
            self.game = Game.new(grid, map_items, ap_enabled=ap_enabled, now=self.now())
        else:
            self.game = storage.load(state_file, grid, map_items, ap_enabled=ap_enabled)
            self._tick()  # days that started while the game was closed
        storage.save(self.game, state_file)

    def close(self):
        """Release the save so another process can open it."""
        if self._file_lock:
            self._file_lock.close()
            self._file_lock = None

    # --- reads -------------------------------------------------------------

    def view(self, team):
        """The team's view of the map (views.team_map) plus version and ap_enabled."""
        with self._lock:
            self._tick()
            data = team_map(self.game, team)
            data["version"] = self.version
            data["ap_enabled"] = self.game.ap_enabled
            return data

    def events(self, since=0, team=None):
        """Events newer than version since. A since above the current version means
        the client saw an earlier run of the server; it should reload.

        With a team, only that team's events and game-wide ones (a new day) are
        returned, so a team can't follow the other team's moves.
        """
        with self._lock:
            self._tick()
            if team is not None:
                team = check_team(self.game, team)
            events = [
                e
                for e in self._events
                if e["version"] > since and (team is None or e["team"] in (None, team))
            ]
            return {"version": self.version, "events": events}

    # --- actions -----------------------------------------------------------

    def move(self, player, steps, client=None):
        """Apply steps (direction names) in order, stopping at the first refusal."""
        bad = [s for s in steps if s not in DIRECTIONS]
        if not steps or bad:
            raise BadRequest(f"steps must be a non-empty list of: {' '.join(DIRECTIONS)}")
        with self._lock:
            self._tick()
            self._check_player(player)
            messages, stopped = [], None
            for step in steps:
                try:
                    result = self.game.move(player, step)
                except ActionRefused as e:
                    stopped = text.message(e)
                    break
                messages.append(self._record(player, text.message(result), client))
            if messages:
                storage.save(self.game, self.state_file)
            x, y = self.game.players[player]
            return {
                "ok": stopped is None,
                "messages": messages,
                "stopped": stopped,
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
        started = self.game.refresh_ap(self.now())
        if started:
            self._record(None, text.message(started), "clock")
            storage.save(self.game, self.state_file)

    def _check_player(self, player):
        if player not in self.game.players:
            raise UnknownPlayer(name=player)

    def _apply(self, player, action, client):
        try:
            result = action()
        except (ActionRefused, CommandError) as e:
            error = text.message(e) if isinstance(e, ActionRefused) else str(e)
            return {"ok": False, "error": error, "version": self.version}
        if result is None:  # empty command line
            return {"ok": True, "message": "", "version": self.version}
        message = self._record(player, text.message(result), client)
        storage.save(self.game, self.state_file)
        return {"ok": True, "message": message, "version": self.version}

    def _record(self, player, message, client):
        self.version += 1
        self._events.append(
            {
                "version": self.version,
                "time": self.now().isoformat(),
                "client": client or self.client_id,
                "player": player,
                "team": self.game.team_of.get(player) if player else None,
                "message": message,
            }
        )
        del self._events[:-MAX_EVENTS]
        return message


def _lock_file(state_file):
    """Hold an exclusive lock on <save>.lock for as long as the service lives."""
    handle = open(state_file.with_name(state_file.name + ".lock"), "w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        raise GameLocked("the game is already open in another process; connect to it with --server") from None
    return handle
