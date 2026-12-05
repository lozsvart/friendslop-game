"""Friendslop terminal game: entry point (the `friendslop` command).

    friendslop [--new] [--no-ap] [--state PATH]     # local mode
    friendslop --server http://127.0.0.1:8000       # play a game that friendslop-server runs

See README.md for the keys, commands, rules and code layout.
"""

import argparse
import sys
from pathlib import Path

from . import tui
from .client import BackendUnavailable, HttpBackend
from .mapfile import SAMPLE_MAP_FILE, MapError, load_map
from .service import GameLocked, GameService

STATE_FILE = Path("friendslop-state.json")  # in the current directory


def main(argv=None):
    parser = argparse.ArgumentParser(prog="friendslop", description="Friendslop terminal game.")
    parser.add_argument("--server", metavar="URL", help="connect to a running friendslop-server")
    parser.add_argument("--team", choices=["a", "b"], default="a", help="the team to play (default: a)")
    parser.add_argument("--new", action="store_true", help="local mode: start a new game")
    parser.add_argument(
        "--no-ap", action="store_true", help="local mode: turn off action points, every action is free"
    )
    parser.add_argument("--state", default=str(STATE_FILE), help="local mode: save file")
    args = parser.parse_args(argv)

    if args.server:
        if args.new or args.no_ap or args.state != str(STATE_FILE):
            parser.error("--new, --no-ap and --state are server options when using --server")
        backend = HttpBackend(args.server)
        try:
            backend.view(args.team)
        except BackendUnavailable as e:
            sys.exit(str(e))
        tui.play(backend, args.team)
        return

    try:
        grid, map_items = load_map(SAMPLE_MAP_FILE)
        service = GameService(Path(args.state), grid, map_items, ap_enabled=not args.no_ap, new=args.new)
    except (MapError, GameLocked) as e:
        sys.exit(str(e))
    try:
        tui.play(service, args.team)
    finally:
        service.close()
    print("Game saved. Run again to continue, or with --new to start over.")


if __name__ == "__main__":
    main()
