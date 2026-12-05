#!/usr/bin/env python3
"""Friendslop prototype: move two team-A players around the sample map.

    python3 friendslop.py          # continue the saved game (or start one)
    python3 friendslop.py --new    # start over at base A
    python3 friendslop.py --no-ap  # play without action points (nothing costs AP)
    python3 friendslop.py --server http://127.0.0.1:8000   # play a game that server.py runs

Without --server the terminal runs the game itself (local mode). With --server
the server owns the game and the terminal is one of its clients: changes made
through the REST API or other terminals show up within a fraction of a second.

Keys (vim style):
    h j k l     move left / down / up / right               y k u
    y u b n     move up-left / up-right / down-left /       h . l
                down-right                                  b j n
    5l          a count repeats a move; it stops at the first step that isn't allowed
    Tab         switch character (Shift+Tab: back)
    :           enter a command (Enter runs it, Esc cancels)
    Esc         clear a half-typed count
    :q          quit (also :q!, :wq, :x); the game is saved after every action

Commands:
    :pick           pick up the item on the character's tile (one item at a time)
    :drop           drop the carried item on the character's tile
    :throw [who]    throw the carried item to a teammate (name or number) within
                    7 - weight king-moves; with two players, 'who' can be left out
    :throw base     throw the carried item onto base A, delivering it
    :turn           end the day: every player gets +20 AP (up to the AP cap)

Action points: each player starts with 20 AP. Moving costs the terrain cost of
the tile you step onto (plains 1, forest/hills 2) plus the weight of the item
you carry. Pick up costs 1, throw 2; dropping, catching and delivering are free.
Unspent AP banks up to the cap (40, +5 per satchel delivered).

Delivery: bring an item to base A (walk onto the base carrying it, catch it
while standing there, or throw it onto the base). It is used up and gives the
team its effect:
    rope -> cross rivers,  pickaxe -> cross rock walls,  bridge kit -> cross chasms
    vision lens -> +1 vision radius (stacks)
    satchel -> +5 AP cap
    boots, toolkit -> no effect yet (the design doc doesn't define one)
    relic -> counts towards the win: deliver 4 relics and team A wins

Not in this prototype: stealing, outposts, team B, the 14-day deadline.

Code layout:
    rules.py      constants and pure helpers (movement, ranges, costs)
    mapfile.py    reading map files (sample-map.txt)
    game.py       game state and actions; returns results / raises ActionRefused, no I/O or text
    storage.py    saving and loading the game as JSON
    text.py       messages for players
    commands.py   parsing ':' commands
    views.py      read-only views of the game for one team
    service.py    the single owner of a running game: locking, saving, event log
    server.py     REST API over service.py (Flask)
    client.py     HTTP client for server.py (standard library only)
    tui.py        the curses terminal UI; draws from views, local or over HTTP
    friendslop.py this entry point

REST API (needs Flask; the terminal game doesn't):
    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python server.py [--new] [--no-ap]    # http://127.0.0.1:8000
    See server.py for the endpoints (map, events, move, pick, drop, throw, turn).

Tests: python3 -m unittest   (use .venv/bin/python to include the API tests)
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
