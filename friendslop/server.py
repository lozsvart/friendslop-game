"""REST API for the game (the `friendslop-server` command). The server owns the
game: it keeps it in memory, saves after every change, and terminals connect to
it as clients.

    friendslop-server [--host 127.0.0.1] [--port 8000] [--db PATH] [--new] [--no-ap]

See README.md for the endpoints and examples.
"""

import argparse
import sys
from pathlib import Path

from flask import Flask, jsonify, request

from .admin import DB_FILE, legacy_hint
from .db import SchemaTooNew
from .game import UnknownPlayer
from .mapfile import SAMPLE_MAP_FILE, MapError, load_map
from .service import BadRequest, GameLocked, GameService
from .views import UnknownTeam


def create_app(service):
    app = Flask(__name__)

    def error(message, status):
        return jsonify({"ok": False, "error": message}), status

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

    @app.get("/teams/<team>/map")
    def get_team_map(team):
        return jsonify(service.view(team))

    @app.get("/events")
    def get_events():
        try:
            since = int(request.args.get("since", 0))
        except ValueError:
            raise BadRequest("since must be a number") from None
        return jsonify(service.events(since, request.args.get("team")))

    @app.post("/players/<name>/move")
    def post_move(name):
        steps = body().get("steps")
        if not isinstance(steps, list):
            raise BadRequest('expected {"steps": ["ne", "e", ...]}')
        return reply(service.move(name, [str(s).lower() for s in steps], client()))

    @app.post("/players/<name>/pick")
    def post_pick(name):
        return reply(service.pick(name, client()))

    @app.post("/players/<name>/drop")
    def post_drop(name):
        return reply(service.drop(name, client()))

    @app.post("/players/<name>/throw")
    def post_throw(name):
        return reply(service.throw(name, body().get("target"), client()))

    @app.post("/players/<name>/command")
    def post_command(name):
        line = body().get("line")
        if not isinstance(line, str):
            raise BadRequest('expected {"line": "throw base"}')
        return reply(service.command(name, line, client()))

    @app.post("/turn")
    def post_turn():
        return reply(service.end_day(client()))

    return app


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="friendslop-server", description="Friendslop REST API (owns the game)."
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", default=str(DB_FILE), help="game database (default: friendslop.db)")
    parser.add_argument("--new", action="store_true", help="start a new game")
    parser.add_argument("--no-ap", action="store_true", help="every action is free")
    args = parser.parse_args(argv)
    hint = legacy_hint(args.db)
    if hint and not args.new:
        sys.exit(hint + "\nOr start a new game with --new.")
    try:
        grid, map_items = load_map(SAMPLE_MAP_FILE)
        service = GameService(Path(args.db), grid, map_items, ap_enabled=not args.no_ap, new=args.new)
    except (MapError, GameLocked, SchemaTooNew) as e:
        sys.exit(str(e))
    try:
        create_app(service).run(host=args.host, port=args.port, threaded=True)
    finally:
        service.close()


if __name__ == "__main__":
    main()
