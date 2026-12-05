"""HTTP client for server.py with the same methods as service.GameService.

Uses only the standard library, so the terminal needs no Flask to connect.
"""

import json
import uuid
from urllib import error, request


class BackendUnavailable(Exception):
    """The server can't be reached."""


class HttpBackend:
    def __init__(self, url, client_id=None, timeout=3):
        self.url = url.rstrip("/")
        self.client_id = client_id or f"terminal-{uuid.uuid4().hex[:4]}"
        self.timeout = timeout

    def view(self, team):
        return self._call("GET", f"/teams/{team}/map")

    def events(self, since=0, team=None):
        query = f"since={since}" + (f"&team={team}" if team else "")
        return self._call("GET", f"/events?{query}")

    def move(self, player, steps):
        return self._call("POST", f"/players/{player}/move", {"steps": steps})

    def command(self, player, line):
        return self._call("POST", f"/players/{player}/command", {"line": line})

    def _call(self, method, path, payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        req = request.Request(
            self.url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json", "X-Client": self.client_id},
        )
        try:
            with request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read())
        except error.HTTPError as e:  # 4xx answers still carry a JSON body
            try:
                return json.loads(e.read())
            except ValueError:
                raise BackendUnavailable(f"server error {e.code}") from None
        except (error.URLError, OSError) as e:
            raise BackendUnavailable(f"can't reach {self.url}: {getattr(e, 'reason', e)}") from None
