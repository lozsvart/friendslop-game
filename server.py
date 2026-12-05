#!/usr/bin/env python3
"""Read-only REST API for the game.

    .venv/bin/python server.py [--host 127.0.0.1] [--port 8000] [--state PATH]

Endpoints:
    GET /teams/<team>/map   the map as the team sees it (team 'a'; team B isn't in the game yet)

The server reads the save file on every request, so it shows the game as it is
being played in the terminal. It never writes the save. There is no
authentication yet, so it only listens on localhost unless --host says otherwise.
"""

import argparse
from pathlib import Path

from flask import Flask, jsonify

import storage
from mapfile import load_map
from views import TeamNotInGame, UnknownTeam, check_team, team_map

HERE = Path(__file__).resolve().parent
MAP_FILE = HERE / "sample-map.txt"
STATE_FILE = HERE / "friendslop-state.json"


def create_app(state_file=STATE_FILE, map_file=MAP_FILE):
    app = Flask(__name__)
    grid, map_items = load_map(Path(map_file))
    state_file = Path(state_file)

    def error(message, status):
        return jsonify({"error": message}), status

    @app.get("/teams/<team>/map")
    def get_team_map(team):
        try:
            team = check_team(team)
            if not state_file.exists():
                return error("no game yet: start one with python3 friendslop.py", 404)
            game = storage.load(state_file, grid, map_items)
            return jsonify(team_map(game, team))
        except (UnknownTeam, TeamNotInGame) as e:
            return error(str(e), 404)

    @app.errorhandler(404)
    def not_found(e):
        return error("not found", 404)

    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description="Friendslop read-only REST API.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--state", default=str(STATE_FILE), help="save file to read")
    args = parser.parse_args(argv)
    create_app(args.state).run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
