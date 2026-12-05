#!/usr/bin/env python3
"""Friendslop prototype: two team-A players moving around the sample map.

Each command is one "request", like the planned REST API. Game state lives in
a JSON file between commands, so players can take turns asynchronously.

    python3 friendslop.py new                 # start a game (players at base A)
    python3 friendslop.py map                 # team A's view of the map
    python3 friendslop.py move alice e e se   # move a player step by step
    python3 friendslop.py status              # player positions

Not in this prototype: AP, items, keys, throwing, stealing, team B.
"""

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAP_FILE = HERE / "sample-map.md"
STATE_FILE = HERE / "friendslop-state.json"

SIZE = 25
VISION_RADIUS = 2  # king-moves; the design doc doesn't fix a number yet
PLAYERS = ["alice", "bob"]
BASE_A = (0, 0)

OBSTACLES = {"~": "river", "#": "rock wall", ":": "chasm"}
TERRAIN_NAMES = {".": "plains", "f": "forest", "h": "hills", "A": "base A", "B": "base B"}
ITEM_SYMBOLS = set("rpbR*")

# y grows downward, so north is -1.
DIRECTIONS = {
    "n": (0, -1), "ne": (1, -1), "e": (1, 0), "se": (1, 1),
    "s": (0, 1), "sw": (-1, 1), "w": (-1, 0), "nw": (-1, -1),
}


def load_map(path=MAP_FILE):
    """Return a list of 25 strings, one per row, from the map code block."""
    text = path.read_text(encoding="utf-8")
    block = text.split("```")[1]
    rows = []
    for line in block.splitlines():
        m = re.match(r"^\s*(\d+)  (\S{%d})\s*$" % SIZE, line)
        if m:
            rows.append(m.group(2))
    if len(rows) != SIZE:
        sys.exit(f"Could not read a {SIZE}x{SIZE} map from {path} (got {len(rows)} rows).")
    return rows


def blocked(grid, x, y):
    if not (0 <= x < SIZE and 0 <= y < SIZE):
        return True
    return grid[y][x] in OBSTACLES


def try_step(grid, pos, direction):
    """Return (new_pos, None) or (pos, reason) if the step is not allowed."""
    dx, dy = DIRECTIONS[direction]
    x, y = pos
    nx, ny = x + dx, y + dy
    if not (0 <= nx < SIZE and 0 <= ny < SIZE):
        return pos, "edge of the map"
    if grid[ny][nx] in OBSTACLES:
        return pos, f"{OBSTACLES[grid[ny][nx]]} at ({nx},{ny})"
    if dx and dy and blocked(grid, x + dx, y) and blocked(grid, x, y + dy):
        return pos, "can't squeeze diagonally between two obstacles"
    return (nx, ny), None


def reveal(seen, pos):
    x, y = pos
    for vy in range(y - VISION_RADIUS, y + VISION_RADIUS + 1):
        for vx in range(x - VISION_RADIUS, x + VISION_RADIUS + 1):
            if 0 <= vx < SIZE and 0 <= vy < SIZE:
                seen.add((vx, vy))


# --- state ---------------------------------------------------------------

def new_state():
    seen = set()
    reveal(seen, BASE_A)
    return {"players": {p: list(BASE_A) for p in PLAYERS}, "seen": sorted(seen)}


def load_state():
    if not STATE_FILE.exists():
        sys.exit("No game yet. Start one with:  python3 friendslop.py new")
    raw = json.loads(STATE_FILE.read_text())
    players = {p: tuple(xy) for p, xy in raw["players"].items()}
    seen = {tuple(xy) for xy in raw["seen"]}
    return players, seen


def save_state(players, seen):
    data = {"players": {p: list(xy) for p, xy in players.items()},
            "seen": sorted(list(xy) for xy in seen)}
    STATE_FILE.write_text(json.dumps(data))


# --- rendering -----------------------------------------------------------

def render(grid, players, seen, reveal_all=False):
    markers = {}
    for i, (name, pos) in enumerate(players.items(), 1):
        markers.setdefault(pos, []).append(str(i))
    out = ["    " + "".join(str(x % 10) for x in range(SIZE))]
    for y in range(SIZE):
        row = []
        for x in range(SIZE):
            here = markers.get((x, y))
            if here:
                row.append(here[0] if len(here) == 1 else "@")
            elif reveal_all or (x, y) in seen:
                row.append(grid[y][x])
            else:
                row.append(" ")
        out.append(f"{y:2d}  " + "".join(row))
    legend = ", ".join(f"{i}={n}" for i, n in enumerate(players, 1))
    out.append("")
    out.append(f"{legend}, @=several players. Blank = not seen yet.")
    out.append(". plains  f forest  h hills  ~ river  # rock wall  : chasm  "
               "A/B bases  r p b R * items (not usable yet)")
    return "\n".join(out)


def describe(grid, pos):
    x, y = pos
    sym = grid[y][x]
    if sym in ITEM_SYMBOLS:
        return "an item (not usable in this prototype)"
    return TERRAIN_NAMES.get(sym, sym)


# --- commands ------------------------------------------------------------

def cmd_new(args, grid):
    if STATE_FILE.exists() and not args.force:
        sys.exit(f"A game already exists ({STATE_FILE.name}). Use 'new --force' to restart.")
    state = new_state()
    STATE_FILE.write_text(json.dumps(state))
    print(f"New game. {' and '.join(PLAYERS)} start at base A {BASE_A}.\n")
    players, seen = load_state()
    print(render(grid, players, seen))


def cmd_map(args, grid):
    players, seen = load_state()
    print(render(grid, players, seen, reveal_all=args.all))


def cmd_status(args, grid):
    players, _ = load_state()
    for name, pos in players.items():
        print(f"{name:6s} at {pos} on {describe(grid, pos)}")


def cmd_move(args, grid):
    players, seen = load_state()
    name = args.player.lower()
    if name not in players:
        sys.exit(f"Unknown player '{args.player}'. Players: {', '.join(players)}")
    bad = [d for d in args.steps if d.lower() not in DIRECTIONS]
    if bad:
        sys.exit(f"Unknown direction(s): {' '.join(bad)}. Use: {' '.join(DIRECTIONS)}")

    pos = players[name]
    taken = 0
    reason = None
    for d in args.steps:
        pos, reason = try_step(grid, pos, d.lower())
        if reason:
            break
        taken += 1
        reveal(seen, pos)
    players[name] = pos
    save_state(players, seen)

    print(f"{name} took {taken}/{len(args.steps)} steps and is at {pos} on {describe(grid, pos)}.")
    if reason:
        print(f"Stopped: {reason}.")
    print()
    print(render(grid, players, seen))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Friendslop movement prototype.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("new", help="start a new game")
    p.add_argument("--force", action="store_true", help="overwrite an existing game")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("map", help="show team A's map")
    p.add_argument("--all", action="store_true", help="ignore fog of war (debug)")
    p.set_defaults(func=cmd_map)

    p = sub.add_parser("status", help="show player positions")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("move", help="move a player: move <player> <dir> [<dir> ...]")
    p.add_argument("player", help=" or ".join(PLAYERS))
    p.add_argument("steps", nargs="+", metavar="dir", help=" ".join(DIRECTIONS))
    p.set_defaults(func=cmd_move)

    args = parser.parse_args(argv)
    args.func(args, load_map())


if __name__ == "__main__":
    main()
