"""Friendslop terminal game: entry point (the `friendslop` command).

    friendslop login http://game.example:8000 ps_…   # log in with the secret the admin gave you
    friendslop                                         # play as yourself on that server
    friendslop logout

    friendslop --local [--team a|b] [--new] [--no-ap] [--db PATH]   # one machine, no server, no login
    friendslop --local --new --seed 7          # try out a generated map (or --map FILE)

See README.md for the keys, commands, rules and code layout.
"""

import argparse
import sys
from pathlib import Path

from . import mapcheck, tui
from .admin import AdminError, default_db, generated_map, legacy_hint
from .client import AuthFailed, BackendUnavailable, HttpBackend, forget_login, load_login, save_login
from .db import SchemaTooNew
from .mapfile import SAMPLE_MAP_FILE, MapError, load_map
from .service import GameLocked, GameService


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["login"]:
        return login(argv[1:])
    if argv[:1] == ["logout"]:
        return logout(argv[1:])

    parser = argparse.ArgumentParser(
        prog="friendslop",
        description="Friendslop terminal game. Log in with `friendslop login URL SECRET`, then run "
        "`friendslop` to play; or play a local game on this machine with --local.",
    )
    parser.add_argument("--version", action="version", version=f"friendslop {version()}")
    parser.add_argument("--local", action="store_true", help="play a local game (no server, no login)")
    parser.add_argument("--team", choices=["a", "b"], help="local mode: the team to play (default: a)")
    parser.add_argument("--new", action="store_true", help="local mode: start a new game")
    parser.add_argument(
        "--no-ap", action="store_true", help="local mode: turn off action points, every action is free"
    )
    parser.add_argument("--db", help="local mode: game database (default: friendslop.db)")
    where = parser.add_mutually_exclusive_group()
    where.add_argument(
        "--map", help="local mode, with --new: the map file to play on (default: the sample map)"
    )
    where.add_argument(
        "--seed", type=int, help="local mode, with --new: play on the map generated from this seed"
    )
    args = parser.parse_args(argv)
    if (args.map or args.seed is not None) and not args.new:
        parser.error("--map and --seed choose the map of a new game: add --new")

    local_options = args.team or args.new or args.no_ap or args.db or args.map or args.seed is not None
    saved = load_login()
    if args.local or local_options or not saved:
        return play_local(args)
    return play_online(saved)


def version():
    from importlib import metadata

    try:
        return metadata.version("friendslop")
    except metadata.PackageNotFoundError:
        return "unknown"


def login(argv):
    parser = argparse.ArgumentParser(prog="friendslop login", description="Log in to a Friendslop server.")
    parser.add_argument("server", help="the server's URL, e.g. http://game.example:8000")
    parser.add_argument("secret", help="your secret from the game admin")
    args = parser.parse_args(argv)
    backend = HttpBackend(args.server)
    try:
        answer = backend.login(args.secret)
    except AuthFailed:
        sys.exit("The server didn't accept that secret. Check it with the game admin.")
    except BackendUnavailable as e:
        sys.exit(str(e))
    path = save_login(backend.url, answer["token"], answer["player"], answer["team"])
    print(f"Logged in to {backend.url} as {answer['player']} (team {answer['team'].upper()}).")
    print(f"Your login is saved in {path}. Run `friendslop` to play.")


def logout(argv):
    argparse.ArgumentParser(prog="friendslop logout", description="Forget the saved login.").parse_args(argv)
    saved = load_login()
    if forget_login() and saved:
        print(f"Logged out ({saved['player']} on {saved['server']}).")
    else:
        print("You weren't logged in.")


def play_online(saved):
    backend = HttpBackend(saved["server"], token=saved["token"])
    try:
        me = backend.me()
    except AuthFailed:
        sys.exit(
            f"Your saved login for {saved['server']} no longer works (the admin may have reset it).\n"
            f"Log in again:  friendslop login {saved['server']} <secret>"
        )
    except BackendUnavailable as e:
        sys.exit(str(e))
    tui.play(backend, me["team"], me["player"])


def play_local(args):
    db = args.db or str(default_db())
    hint = legacy_hint(db)
    if hint and not args.new:
        sys.exit(hint + "\nOr start a new game with --new.")
    try:
        grid, map_items = local_map(args)
        service = GameService(Path(db), grid, map_items, ap_enabled=not args.no_ap, new=args.new)
    except (MapError, AdminError, GameLocked, SchemaTooNew) as e:
        sys.exit(str(e))
    try:
        tui.play(service, args.team or tui.DEFAULT_TEAM)
    finally:
        service.close()
    print("Game saved. Run again to continue, or with --new to start over.")


def local_map(args):
    """The map for a local game: generated from --seed, read from --map, or the sample map.
    A map file with problems is still played (it may be work in progress), with a warning."""
    if args.seed is not None:
        return generated_map(args.seed)
    grid, map_items = load_map(Path(args.map) if args.map else SAMPLE_MAP_FILE)
    problems = mapcheck.check_map(grid, map_items)
    if problems:
        print(
            f"Warning: {args.map or 'the sample map'} isn't playable as a real game:\n  "
            + "\n  ".join(problems),
            file=sys.stderr,
        )
    return grid, map_items


if __name__ == "__main__":
    main()
