#!/usr/bin/env python3
"""Friendslop prototype: move two team-A players around the sample map.

    python3 friendslop.py          # continue the saved game (or start one)
    python3 friendslop.py --new    # start over at base A
    python3 friendslop.py --no-ap  # play without action points (nothing costs AP)

Keys:
    w a s d     move up / left / down / right
    q e z c     move diagonally (up-left, up-right, down-left, down-right)
    Tab         switch character
    :           enter a command (Enter runs it, Esc cancels)
    Esc         save and quit (the game is also saved after every action)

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
    tui.py        the curses terminal UI
    views.py      read-only views of the game for one team (used by the API)
    server.py     read-only REST API (Flask)
    friendslop.py this entry point

REST API (needs Flask; the terminal game doesn't):
    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python server.py          # http://127.0.0.1:8000
    GET /teams/a/map                    # team A's view: '?' marks unseen tiles

Tests: python3 -m unittest   (use .venv/bin/python to include the API tests)
"""

import argparse
import sys
from pathlib import Path

import storage
import tui
from game import Game
from mapfile import MapError, load_map

HERE = Path(__file__).resolve().parent
MAP_FILE = HERE / "sample-map.txt"
STATE_FILE = HERE / "friendslop-state.json"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Friendslop movement prototype.")
    parser.add_argument("--new", action="store_true", help="start a new game at base A")
    parser.add_argument("--no-ap", action="store_true",
                        help="turn off action points: every action is free")
    args = parser.parse_args(argv)

    try:
        grid, map_items = load_map(MAP_FILE)
    except MapError as e:
        sys.exit(str(e))
    ap_enabled = not args.no_ap
    if args.new or not STATE_FILE.exists():
        game = Game.new(grid, map_items, ap_enabled=ap_enabled)
    else:
        game = storage.load(STATE_FILE, grid, map_items, ap_enabled=ap_enabled)

    def save():
        storage.save(game, STATE_FILE)

    save()
    tui.play(game, save)
    save()
    print("Game saved. Run again to continue, or with --new to start over.")


if __name__ == "__main__":
    main()
