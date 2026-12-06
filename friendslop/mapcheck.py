"""Checking that a map is playable and fair, whether made by hand or by mapgen.

The rules come from the design doc: each team's keys open its half one tier at a
time (rope -> river, pickaxe -> rock wall, bridge kit -> chasm), its own relics sit
behind chasms, and the centre relic can be reached from the start.
"""

import heapq
from collections import Counter, deque

from .rules import BASES, DIRECTIONS, OBSTACLES, SIZE, king_distance, move_cost, try_step

# The order a team opens its half: what it can cross once it has delivered each key.
TIERS = [
    ("nothing", frozenset()),
    ("the rope", frozenset("~")),
    ("the rope and pickaxe", frozenset("~#")),
    ("all three keys", frozenset("~#:")),
]
# Which tier each key belongs to: reachable from that tier on, not before. A team's
# own relics must be locked away (not reachable with nothing unlocked) and reachable
# with all three keys. Generated maps put them behind chasms (tier 3); the sample
# map has one behind a rock wall, which is allowed.
ITEM_TIER = {"rope": 0, "pickaxe": 1, "bridge kit": 2, "relic": 3}
RELICS_ON_MAP = 7
CENTRE = (SIZE // 2, SIZE // 2)

# Pacing limits, in AP from the team's base with nothing unlocked. Tune after a playtest.
BASE_RING = 2  # tiles around each base that must be plains
ROPE_MAX_AP = 12  # the rope can be fetched on day 1
CENTRE_AP = (12, 20)  # the centre relic: not right next door, not out of reach


def mirror(pos):
    """The tile opposite pos through the centre: team A's tiles mirror onto team B's."""
    return (SIZE - 1 - pos[0], SIZE - 1 - pos[1])


def half(pos):
    """Which team's half pos is in: 'a', 'b', or None for the centre tile."""
    x, y = pos
    total = x + y
    if total != SIZE - 1:
        return "a" if total < SIZE - 1 else "b"
    if pos == CENTRE:
        return None
    return "a" if x < CENTRE[0] else "b"


def reachable(grid, start, unlocked=frozenset()):
    """Every tile a player can walk to from start, crossing only what is unlocked."""
    todo, seen = deque([start]), {start}
    while todo:
        pos = todo.popleft()
        for delta in DIRECTIONS.values():
            nxt, refused = try_step(grid, pos, delta, unlocked)
            if not refused and nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen


def walk_cost(grid, start, unlocked=frozenset()):
    """The cheapest AP (empty-handed) from start to every reachable tile."""
    best = {start: 0}
    todo = [(0, start)]
    while todo:
        cost, pos = heapq.heappop(todo)
        if cost > best[pos]:
            continue
        for delta in DIRECTIONS.values():
            nxt, refused = try_step(grid, pos, delta, unlocked)
            if refused:
                continue
            new = cost + move_cost(grid, nxt)
            if new < best.get(nxt, new + 1):
                best[nxt] = new
                heapq.heappush(todo, (new, nxt))
    return best


def is_symmetric(grid, items):
    """True if the map looks the same from both bases (point-symmetric through the centre)."""
    swap = {"A": "B", "B": "A"}
    for y in range(SIZE):
        for x in range(SIZE):
            mx, my = mirror((x, y))
            if swap.get(grid[y][x], grid[y][x]) != grid[my][mx]:
                return False
    return all(items.get(mirror(pos)) == name for pos, name in items.items())


def check_map(grid, items):
    """Everything wrong with a map, in plain words. An empty list means it's fine."""
    problems = []
    for team, base in BASES.items():
        if grid[base[1]][base[0]] != team.upper():
            problems.append(f"base {team.upper()} must be at {base}.")
    relics = sum(1 for name in items.values() if name == "relic")
    if relics != RELICS_ON_MAP:
        problems.append(f"the map needs {RELICS_ON_MAP} relics, not {relics}.")
    if items.get(CENTRE) != "relic":
        problems.append(f"the centre {CENTRE} needs a relic.")
    if problems:
        return problems  # the rest assumes bases and relics are in place
    for team, base in BASES.items():
        problems += _check_team(grid, items, team, base)
    return problems


def _check_team(grid, items, team, base):
    t = f"team {team.upper()}"
    problems = []
    ring = [
        (x, y)
        for y in range(SIZE)
        for x in range(SIZE)
        if 0 < king_distance((x, y), base) <= BASE_RING and grid[y][x] != "."
    ]
    if ring:
        problems.append(f"{t}: the {BASE_RING} tiles around the base must be plains, not at {ring[0]}.")

    own = {pos: name for pos, name in items.items() if half(pos) == team}
    kinds = Counter(own.values())
    for key in ("rope", "pickaxe", "bridge kit"):
        if kinds[key] != 1:
            problems.append(f"{t}: its half needs exactly one {key}, not {kinds[key]}.")
    if kinds["relic"] != 3:
        problems.append(f"{t}: its half needs 3 relics, not {kinds['relic']}.")

    open_tiles = [reachable(grid, base, unlocked) for _, unlocked in TIERS]
    for pos, name in sorted(own.items()):
        tier = ITEM_TIER.get(name)
        if tier is None:
            continue
        if name == "relic":
            if pos in open_tiles[0]:
                problems.append(f"{t}: the relic at {pos} can be reached with nothing unlocked.")
            continue
        if pos not in open_tiles[tier]:
            problems.append(f"{t}: the {name} at {pos} can't be reached even with {TIERS[tier][0]}.")
        elif tier and pos in open_tiles[tier - 1]:
            problems.append(f"{t}: the {name} at {pos} can be reached with only {TIERS[tier - 1][0]}.")
    for pos, name in sorted(items.items()):
        if pos not in open_tiles[-1]:
            problems.append(f"{t}: the {name} at {pos} can't be reached at all.")

    costs = walk_cost(grid, base)
    for pos, name in own.items():
        if name == "rope" and costs.get(pos, ROPE_MAX_AP + 1) > ROPE_MAX_AP:
            problems.append(f"{t}: the rope at {pos} must be within {ROPE_MAX_AP} AP of the base.")
    low, high = CENTRE_AP
    centre = costs.get(CENTRE)
    if centre is None:
        problems.append(f"{t}: the centre relic must be reachable with nothing unlocked.")
    elif not low <= centre <= high:
        problems.append(f"{t}: the centre relic is {centre} AP away; it should be {low} to {high}.")
    return problems


def summary(grid, items):
    """Lines of text: for each team, how far its keys and relics are (AP, empty-handed),
    each measured with the keys the team needs before it gets there."""
    lines = []
    for team, base in BASES.items():
        costs = [walk_cost(grid, base, unlocked) for _, unlocked in TIERS]
        parts = []
        for pos, name in sorted(items.items(), key=lambda kv: (ITEM_TIER.get(kv[1], 9), kv[0])):
            tier = ITEM_TIER.get(name)
            if tier is None or (half(pos) != team and pos != CENTRE):
                continue
            ap = costs[tier].get(pos)
            parts.append(f"{name} {pos} {'unreachable' if ap is None else f'{ap} AP'}")
        lines.append(f"Team {team.upper()} from {base}: " + ", ".join(parts))
    obstacles = Counter(sym for row in grid for sym in row if sym in OBSTACLES)
    lines.append("Obstacle tiles: " + ", ".join(f"{OBSTACLES[s]} {n}" for s, n in sorted(obstacles.items())))
    return lines
