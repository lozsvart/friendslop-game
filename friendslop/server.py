"""REST API for the game (the `friendslop-server` command). The server owns the
game: it keeps it in memory, saves after every change, and terminals connect to
it as clients.

    friendslop-admin create-game --players players.csv     # once, to create the game
    friendslop-server [--host 127.0.0.1] [--port 8000] [--db PATH] [--no-ap]

The API lives under /v1 and is described by /v1/openapi.json. Every endpoint
except POST /v1/auth, /healthz and the spec needs `Authorization: Bearer <token>`:
a session token from POST /v1/auth (a player), or the admin secret. Players act
only as themselves and see only their own team.
"""

import argparse
import functools
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from flask import Flask, g, jsonify, redirect, request
from pydantic import ValidationError
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import api
from .admin import default_db, legacy_hint
from .auth import Forbidden, NotAuthenticated, digest
from .db import SchemaTooNew
from .docs_page import CONTENT_SECURITY_POLICY, HTML
from .game import UnknownPlayer
from .mapfile import SAMPLE_MAP_FILE, MapError, load_map
from .openapi import APP_VERSION, spec
from .ratelimit import RateLimiter
from .service import BadRequest, GameLocked, GameService
from .views import UnknownTeam, check_team

ADMIN_COMMANDS = {"turn"}  # ':' commands only the admin may run
VERSION_HEADER = "X-Friendslop-Version"
log = logging.getLogger("friendslop.server")
request_log = logging.getLogger("friendslop.requests")

_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
}


@dataclass
class Limits:
    """Rate limits. A terminal polls about 3 times a second, well inside the default."""

    burst: int = 60  # requests a token (or address) can make at once
    per_second: float = 10  # ... refilling at this rate
    login_burst: int = 5  # POST /v1/auth per client address: guessing secrets is pointless
    login_per_second: float = 0.1  # one more try every 10 seconds
    clock: object = None  # for tests: a () -> seconds function


class InvalidRequest(Exception):
    """A request that fails validation; details lists each problem."""

    def __init__(self, message, details):
        super().__init__(message)
        self.details = details


def create_app(service, limits=None, proxies=0):
    """The Flask app over a GameService.

    proxies is how many reverse proxies stand in front (1 on Fly.io): their
    X-Forwarded-For and X-Forwarded-Proto headers are trusted, so rate limits and
    logs see the real client address. Never set it higher than the real count, or
    clients could fake their address.
    """
    limits = limits or Limits()
    clock_kwargs = {"clock": limits.clock} if limits.clock else {}
    limiter = RateLimiter(limits.burst, limits.per_second, **clock_kwargs)
    login_limiter = RateLimiter(limits.login_burst, limits.login_per_second, **clock_kwargs)
    app = Flask(__name__)
    if proxies:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxies, x_proto=proxies)  # type: ignore[method-assign]
    app.json.sort_keys = False

    # --- helpers -------------------------------------------------------------

    def error(message, status, code, headers=None, **extra):
        body = {
            "ok": False,
            "error": message,
            "code": code,
            **{k: v for k, v in extra.items() if v is not None},
        }
        return jsonify(body), status, headers or {}

    def client():
        return request.headers.get("X-Client", "api")

    def parse(model, data):
        """Validate data against a pydantic model; a problem becomes a 400 with details."""
        try:
            return model.model_validate(data if data is not None else {})
        except ValidationError as e:
            details = [
                {"field": ".".join(str(p) for p in err["loc"]) or "body", "problem": err["msg"]}
                for err in e.errors()
            ]
            raise InvalidRequest(
                "; ".join(f"{d['field']}: {d['problem']}" for d in details), details
            ) from None

    def body(model):
        data = request.get_json(silent=True)
        if request.data and data is None:
            raise InvalidRequest("the body must be JSON", [{"field": "body", "problem": "not valid JSON"}])
        return parse(model, data)

    def reply(result):
        """200 for a done action (and a move that took at least one step), 409 if refused."""
        if result["ok"] or result.get("messages"):
            return jsonify(result), 200
        refused = {**result, "code": "refused", "error": result.get("error") or result.get("stopped")}
        return jsonify(refused), 409

    def bearer_token():
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        return token.strip() if scheme.lower() == "bearer" else None

    def authenticated(view):
        """Require a bearer token; the caller's Identity is then in g.identity."""

        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            identity = service.identify(bearer_token())
            if identity is None:
                raise NotAuthenticated("log in first: POST /v1/auth with your secret, then send the token")
            g.identity = identity
            return view(*args, **kwargs)

        return wrapper

    def act_as(name):
        if not g.identity.may_act_as(name):
            raise Forbidden(f"you are {g.identity.player}; you can't act for {name}")

    # --- around every request --------------------------------------------------

    @app.before_request
    def start_timer():
        g.started = time.perf_counter()

    @app.before_request
    def rate_limit():
        if request.path in ("/healthz", "/v1/openapi.json", "/v1/docs", "/docs"):
            return None
        address = request.remote_addr or "unknown"
        if request.path == "/v1/auth":
            wait = login_limiter.take(f"ip:{address}")
        else:
            token = bearer_token()
            wait = limiter.take(f"token:{digest(token)}" if token else f"ip:{address}")
        if wait:
            seconds = RateLimiter.retry_after(wait)
            return error(
                f"too many requests; try again in {seconds} s",
                429,
                "rate_limited",
                {"Retry-After": str(seconds)},
            )
        return None

    @app.after_request
    def version_header(response):
        response.headers[VERSION_HEADER] = APP_VERSION
        return response

    @app.after_request
    def log_request(response):
        """One structured line per request. Never logs tokens, secrets or bodies."""
        if request.path != "/healthz":  # health checks every few seconds would drown the log
            identity = g.get("identity")
            request_log.info(
                "%s %s %s",
                request.method,
                request.path,
                response.status_code,
                extra={
                    "method": request.method,
                    "path": request.path,
                    "status": response.status_code,
                    "duration_ms": round(
                        (time.perf_counter() - g.get("started", time.perf_counter())) * 1000, 1
                    ),
                    "client": request.remote_addr,
                    "player": "admin"
                    if identity and identity.admin
                    else (identity.player if identity else None),
                },
            )
        return response

    # --- errors ----------------------------------------------------------------

    @app.errorhandler(NotAuthenticated)
    def not_authenticated(e):
        return error(str(e), 401, "unauthorized", {"WWW-Authenticate": "Bearer"})

    @app.errorhandler(Forbidden)
    def forbidden(e):
        return error(str(e), 403, "forbidden")

    @app.errorhandler(InvalidRequest)
    def invalid_request(e):
        return error(str(e), 400, "bad_request", details=e.details)

    @app.errorhandler(BadRequest)
    def bad_request(e):
        return error(str(e), 400, "bad_request")

    @app.errorhandler(UnknownPlayer)
    def unknown_player(e):
        return error(f"no player called '{e.name}'", 404, "not_found")

    @app.errorhandler(UnknownTeam)
    def unknown_team(e):
        return error(str(e), 404, "not_found")

    @app.errorhandler(HTTPException)
    def http_error(e):
        status = e.code or 500
        message = {404: "not found", 405: "method not allowed"}.get(status, e.description)
        return error(message, status, _HTTP_CODES.get(status, "bad_request"))

    @app.errorhandler(Exception)
    def unexpected(e):
        log.exception("unexpected error in %s %s", request.method, request.path)
        return error("something went wrong on the server", 500, "internal_error")

    # --- endpoints ---------------------------------------------------------------

    @app.get("/healthz")
    def get_health():
        try:
            health = service.health()
        except Exception:
            log.exception("health check failed")
            health = {"ok": False, "schema": -1, "version": -1}
        body = {
            "ok": health["ok"],
            "app_version": APP_VERSION,
            "schema_version": health["schema"],
            "game_version": health["version"],
        }
        return jsonify(body), 200 if health["ok"] else 503

    @app.get("/v1/docs")
    def get_docs():
        """The spec as a web page (Swagger UI)."""
        return (
            HTML,
            200,
            {"Content-Type": "text/html; charset=utf-8", "Content-Security-Policy": CONTENT_SECURITY_POLICY},
        )

    @app.get("/docs")
    def get_docs_redirect():
        return redirect("/v1/docs", 302)

    @app.get("/v1/openapi.json")
    def get_openapi():
        return jsonify(spec())

    @app.post("/v1/auth")
    def post_auth():
        return jsonify(service.login(body(api.AuthRequest).secret))

    @app.get("/v1/me")
    @authenticated
    def get_me():
        i = g.identity
        return jsonify({"player": i.player, "team": i.team, "admin": i.admin})

    def player_only():
        if not g.identity.player:
            raise Forbidden("news is for players; the admin has none")
        return g.identity.player

    @app.get("/v1/news")
    @authenticated
    def get_news():
        return jsonify(service.news(player_only()))

    @app.post("/v1/news/seen")
    @authenticated
    def post_news_seen():
        player = player_only()
        return jsonify(service.mark_news_seen(player, body(api.NewsSeenRequest).version))

    @app.get("/v1/scoreboard")
    @authenticated
    def get_scoreboard():
        return jsonify(service.scoreboard())

    @app.get("/v1/map")
    @authenticated
    def get_map():
        """The map as the caller's team sees it. The admin has no team and names one: ?team=a."""
        team = parse(api.MapQuery, request.args.to_dict()).team
        if g.identity.admin:
            if team is None:
                raise BadRequest("the admin has no team: say which map with ?team=a or ?team=b")
            team = check_team(service.game, team)
        else:
            if team is not None and team.lower() != g.identity.team:
                raise Forbidden(
                    f"you are on team {g.identity.team.upper()}; you can only see your own team's map"
                )
            team = g.identity.team
        return jsonify(service.view(team))

    @app.get("/v1/events")
    @authenticated
    def get_events():
        query = parse(api.EventsQuery, request.args.to_dict())
        team = query.team
        if not g.identity.admin:  # players only ever get their own team's events
            if team is not None and team.lower() != g.identity.team:
                raise Forbidden("you can only follow your own team's events")
            team = g.identity.team
        return jsonify(service.events(query.since, team, query.limit))

    @app.post("/v1/players/<name>/move")
    @authenticated
    def post_move(name):
        act_as(name)
        return reply(service.move(name, list(body(api.MoveRequest).steps), client()))

    @app.post("/v1/players/<name>/pick")
    @authenticated
    def post_pick(name):
        act_as(name)
        return reply(service.pick(name, client()))

    @app.post("/v1/players/<name>/drop")
    @authenticated
    def post_drop(name):
        act_as(name)
        return reply(service.drop(name, client()))

    @app.post("/v1/players/<name>/throw")
    @authenticated
    def post_throw(name):
        act_as(name)
        return reply(service.throw(name, body(api.ThrowRequest).target, client()))

    @app.post("/v1/players/<name>/command")
    @authenticated
    def post_command(name):
        act_as(name)
        line = body(api.CommandRequest).line
        words = line.split()
        if words and words[0].lower() in ADMIN_COMMANDS and not g.identity.admin:
            raise Forbidden(f"only the game admin can use :{words[0].lower()}")
        return reply(service.command(name, line, client()))

    @app.post("/v1/turn")
    @authenticated
    def post_turn():
        if not g.identity.admin:
            raise Forbidden("only the game admin can start a new day")
        return reply(service.end_day(client()))

    return app


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="friendslop-server", description="Friendslop REST API (owns the game)."
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--db", default=str(default_db()), help="game database (default: $FRIENDSLOP_DB or friendslop.db)"
    )
    parser.add_argument("--no-ap", action="store_true", help="every action is free")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    hint = legacy_hint(args.db)
    if hint:
        sys.exit(hint)
    try:
        grid, map_items = load_map(SAMPLE_MAP_FILE)
        service = GameService(
            Path(args.db), grid, map_items, ap_enabled=not args.no_ap, create_if_missing=False
        )
    except LookupError:
        sys.exit(
            f"There is no game in {args.db} yet. Create one (it prints everyone's login secret):\n"
            f"    friendslop-admin create-game --players players.csv --db {args.db}"
        )
    except (MapError, GameLocked, SchemaTooNew) as e:
        sys.exit(str(e))
    try:
        if not service.can_log_in():
            print(
                f"Warning: no player in {args.db} has a login secret, so nobody can log in.\n"
                f"Give them secrets with:  friendslop-admin reset-secret --all --admin --db {args.db}",
                file=sys.stderr,
            )
        create_app(service).run(host=args.host, port=args.port, threaded=True)
    finally:
        service.close()


if __name__ == "__main__":
    main()
