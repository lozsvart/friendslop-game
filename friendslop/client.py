"""HTTP client for server.py with the same methods as service.GameService, plus
logging in and the saved login (credentials) the `friendslop` command uses.

Uses only the standard library, so the terminal needs no Flask to connect.
"""

import json
import os
import uuid
from pathlib import Path
from urllib import error, parse, request


class BackendUnavailable(Exception):
    """The server can't be reached."""


class AuthFailed(Exception):
    """The server didn't accept the secret or token (HTTP 401)."""


class RateLimited(BackendUnavailable):
    """The server asked us to slow down (HTTP 429); retry_after is in seconds."""

    def __init__(self, message, retry_after):
        super().__init__(message)
        self.retry_after = retry_after


API = "/v1"


class HttpBackend:
    def __init__(self, url, token=None, client_id=None, timeout=3):
        self.url = url.rstrip("/")
        self.token = token
        self.client_id = client_id or f"terminal-{uuid.uuid4().hex[:4]}"
        self.timeout = timeout

    def login(self, secret):
        """Trade a player secret for a token; the backend then uses it. Returns the server's answer."""
        answer = self._call("POST", f"{API}/auth", {"secret": secret})
        self.token = answer["token"]
        return answer

    def me(self):
        return self._call("GET", f"{API}/me")

    def scoreboard(self):
        return self._call("GET", f"{API}/scoreboard")

    def news(self, player):
        """What the logged-in player missed (player is for the same signature as GameService)."""
        return self._call("GET", f"{API}/news")

    def mark_news_seen(self, player, version):
        return self._call("POST", f"{API}/news/seen", {"version": version})

    def view(self, team=None):
        """The map as the logged-in player's team sees it. team is only needed with the admin
        secret (players always get their own team; naming it is allowed but changes nothing)."""
        query = f"?{parse.urlencode({'team': team})}" if team else ""
        return self._call("GET", f"{API}/map{query}")

    def events(self, since=0, team=None):
        query = {"since": since, **({"team": team} if team else {})}
        return self._call("GET", f"{API}/events?{parse.urlencode(query)}")

    def move(self, player, steps):
        return self._call("POST", f"{API}/players/{parse.quote(player)}/move", {"steps": steps})

    def command(self, player, line):
        return self._call("POST", f"{API}/players/{parse.quote(player)}/command", {"line": line})

    def _call(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        headers = {"Content-Type": "application/json", "X-Client": self.client_id}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except error.HTTPError as e:  # 4xx answers still carry a JSON body
            try:
                body = json.loads(e.read())
            except ValueError:
                raise BackendUnavailable(f"server error {e.code}") from None
            if e.code == 401:
                raise AuthFailed(body.get("error", "not logged in")) from None
            if e.code == 429:
                retry = int(e.headers.get("Retry-After") or 1)
                raise RateLimited(body.get("error", "too many requests"), retry) from None
            return body
        except (error.URLError, OSError) as e:
            raise BackendUnavailable(f"can't reach {self.url}: {getattr(e, 'reason', e)}") from None


# --- the saved login -----------------------------------------------------------


def config_dir():
    """Where the login is kept: $FRIENDSLOP_CONFIG_DIR, else $XDG_CONFIG_HOME/friendslop,
    else ~/.config/friendslop."""
    if os.environ.get("FRIENDSLOP_CONFIG_DIR"):
        return Path(os.environ["FRIENDSLOP_CONFIG_DIR"])
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "friendslop"


def credentials_file():
    return config_dir() / "login.json"


def save_login(server, token, player, team):
    """Store the login, readable only by the user (it holds the session token)."""
    path = credentials_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"server": server, "token": token, "player": player, "team": team}, f)
    os.chmod(path, 0o600)  # also when the file already existed with other permissions
    return path


def load_login():
    """The saved login as a dict (server, token, player, team), or None."""
    path = credentials_file()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except ValueError:
        return None
    return data if {"server", "token", "player", "team"} <= set(data) else None


def forget_login():
    """Delete the saved login. Returns whether there was one."""
    path = credentials_file()
    if path.exists():
        path.unlink()
        return True
    return False
