"""REST API for the game (the `friendslop-server` command). The server owns the
game: it keeps it in memory, saves after every change, and terminals connect to
it as clients.

    friendslop-admin create-game --players players.csv     # once, to create the game
    friendslop-server [--host 127.0.0.1] [--port 8000] [--db PATH] [--no-ap]

Every endpoint except POST /auth needs `Authorization: Bearer <token>`: a
session token from POST /auth (a player), or the admin secret. Players act only
as themselves and see only their own team. See README.md for the endpoints.
"""

import argparse
import functools
import sys
from pathlib import Path

from flask import Flask, g, jsonify, request

from .admin import DB_FILE, legacy_hint
from .auth import Forbidden, NotAuthenticated
from .db import SchemaTooNew
from .game import UnknownPlayer
from .mapfile import SAMPLE_MAP_FILE, MapError, load_map
from .service import BadRequest, GameLocked, GameService
from .views import UnknownTeam, check_team

ADMIN_COMMANDS = {"turn"}  # ':' commands only the admin may run


def create_app(service):
    app = Flask(__name__)

    def error(message, status, **headers):
        return jsonify({"ok": False, "error": message}), status, headers

    def client():
        return request.headers.get("X-Client", "api")

    def body():
        data = request.get_json(silent=True)
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise BadRequest("the body must be a JSON object")
        return data

    def reply(result):
        status = 200 if result["ok"] or result.get("messages") else 409
        return jsonify(result), status

    def authenticated(view):
        """Require a bearer token; the caller's Identity is then in g.identity."""

        @functools.wraps(view)
        def wrapper(*args, **kwargs):
            header = request.headers.get("Authorization", "")
            scheme, _, token = header.partition(" ")
            identity = service.identify(token.strip()) if scheme.lower() == "bearer" else None
            if identity is None:
                raise NotAuthenticated("log in first: POST /auth with your secret, then send the token")
            g.identity = identity
            return view(*args, **kwargs)

        return wrapper

    def act_as(name):
        if not g.identity.may_act_as(name):
            raise Forbidden(f"you are {g.identity.player}; you can't act for {name}")

    @app.errorhandler(NotAuthenticated)
    def not_authenticated(e):
        return error(str(e), 401, **{"WWW-Authenticate": "Bearer"})

    @app.errorhandler(Forbidden)
    def forbidden(e):
        return error(str(e), 403)

    @app.errorhandler(BadRequest)
    def bad_request(e):
        return error(str(e), 400)

    @app.errorhandler(UnknownPlayer)
    def unknown_player(e):
        return error(f"no player called '{e.name}'", 404)

    @app.errorhandler(UnknownTeam)
    def unknown_team(e):
        return error(str(e), 404)

    @app.errorhandler(404)
    def not_found(e):
        return error("not found", 404)

    @app.errorhandler(405)
    def not_allowed(e):
        return error("method not allowed", 405)

    @app.post("/auth")
    def post_auth():
        return jsonify(service.login(body().get("secret")))

    @app.get("/me")
    @authenticated
    def get_me():
        i = g.identity
        return jsonify({"player": i.player, "team": i.team, "admin": i.admin})

    @app.get("/teams/<team>/map")
    @authenticated
    def get_team_map(team):
        team = check_team(service.game, team)
        if not g.identity.may_see_team(team):
            raise Forbidden(
                f"you are on team {g.identity.team.upper()}; you can't see team {team.upper()}'s map"
            )
        return jsonify(service.view(team))

    @app.get("/events")
    @authenticated
    def get_events():
        try:
            since = int(request.args.get("since", 0))
        except ValueError:
            raise BadRequest("since must be a number") from None
        team = request.args.get("team")
        if not g.identity.admin:  # players only ever get their own team's events
            if team is not None and team.lower() != g.identity.team:
                raise Forbidden("you can only follow your own team's events")
            team = g.identity.team
        return jsonify(service.events(since, team))

    @app.post("/players/<name>/move")
    @authenticated
    def post_move(name):
        act_as(name)
        steps = body().get("steps")
        if not isinstance(steps, list):
            raise BadRequest('expected {"steps": ["ne", "e", ...]}')
        return reply(service.move(name, [str(s).lower() for s in steps], client()))

    @app.post("/players/<name>/pick")
    @authenticated
    def post_pick(name):
        act_as(name)
        return reply(service.pick(name, client()))

    @app.post("/players/<name>/drop")
    @authenticated
    def post_drop(name):
        act_as(name)
        return reply(service.drop(name, client()))

    @app.post("/players/<name>/throw")
    @authenticated
    def post_throw(name):
        act_as(name)
        return reply(service.throw(name, body().get("target"), client()))

    @app.post("/players/<name>/command")
    @authenticated
    def post_command(name):
        act_as(name)
        line = body().get("line")
        if not isinstance(line, str):
            raise BadRequest('expected {"line": "throw base"}')
        words = line.split()
        if words and words[0].lower() in ADMIN_COMMANDS and not g.identity.admin:
            raise Forbidden(f"only the game admin can use :{words[0].lower()}")
        return reply(service.command(name, line, client()))

    @app.post("/turn")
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
    parser.add_argument("--db", default=str(DB_FILE), help="game database (default: friendslop.db)")
    parser.add_argument("--no-ap", action="store_true", help="every action is free")
    args = parser.parse_args(argv)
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
