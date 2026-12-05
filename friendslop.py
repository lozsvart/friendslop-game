#!/usr/bin/env python3
"""Friendslop terminal game: entry point.

    python3 friendslop.py [--new] [--no-ap]               # local mode
    python3 friendslop.py --server http://127.0.0.1:8000  # play a game that server.py runs

See README.md for the keys, commands, rules and code layout.
"""

import argparse
import sys
from pathlib import Path

import tui
from client import BackendUnavailable, HttpBackend
from mapfile import MapError, load_map
from service import GameLocked, GameService

HERE = Path(__file__).resolve().parent
MAP_FILE = HERE / "sample-map.txt"
STATE_FILE = HERE / "friendslop-state.json"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Friendslop terminal game.")
    parser.add_argument("--server", metavar="URL", help="connect to a running server.py")
    parser.add_argument("--new", action="store_true", help="local mode: start a new game at base A")
    parser.add_argument("--no-ap", action="store_true",
                        help="local mode: turn off action points, every action is free")
    args = parser.parse_args(argv)

    if args.server:
        if args.new or args.no_ap:
            parser.error("--new and --no-ap are server options when using --server")
        backend = HttpBackend(args.server)
        try:
            backend.view(tui.TEAM)
        except BackendUnavailable as e:
            sys.exit(str(e))
        tui.play(backend)
        return

    try:
        grid, map_items = load_map(MAP_FILE)
        service = GameService(STATE_FILE, grid, map_items, ap_enabled=not args.no_ap, new=args.new)
    except (MapError, GameLocked) as e:
        sys.exit(str(e))
    try:
        tui.play(service)
    finally:
        service.close()
    print("Game saved. Run again to continue, or with --new to start over.")


if __name__ == "__main__":
    main()
