"""Generating maps from a seed.

The generator builds team A's half of the map and mirrors it through the centre,
so both teams get the same map. It then checks the result with mapcheck. When a
draw fails the check it tries again with the next attempt number of the same
seed, so a seed always gives the same map (for one GENERATOR_VERSION).

Team A's half:
- terrain: plains with a few forest and hills patches, plains around the base;
- pockets: rectangles walled in by one obstacle type, or by it and the map edge:
  a river pocket (pickaxe, boots), a rock-wall pocket (bridge kit, toolkit) and
  three chasm pockets (one relic each);
- a few short obstacle lines that enclose nothing, for variety;
- in the open: the rope near the base, a satchel and a vision lens.
The centre tile gets the 7th relic, with a pair of vision lenses and a pair of
satchels around it.
"""

import random

from . import mapcheck
from .mapcheck import CENTRE, half, mirror
from .rules import BASES, SIZE, king_distance, on_map

# Bump this when a change to the algorithm changes what a seed generates.
GENERATOR_VERSION = 1
MAX_ATTEMPTS = 200

FOREST_PATCHES, HILL_PATCHES = 4, 3
PATCH_SIZE = (4, 10)
POCKET_INSIDE = (2, 4)  # width and height of a pocket's inside, in tiles
POCKETS = [  # obstacle, items inside
    ("~", ["pickaxe", "boots"]),
    ("#", ["bridge kit", "toolkit"]),
    (":", ["relic"]),
    (":", ["relic"]),
    (":", ["relic"]),
]
POCKET_MAX_SUM = SIZE - 4  # every pocket tile has x + y at most this: away from the mirror line
POCKET_KEEP_OUT = 4  # pockets stay this many king-moves from the base
DECORATIONS = (2, 4)  # how many short obstacle lines
DECORATION_LENGTH = (3, 6)
ROPE_DISTANCE = (3, 6)  # king-moves from the base
CENTRE_ITEMS = ["vision lens", "satchel"]  # each gets a mirrored pair near the centre


class MapGenError(Exception):
    """No playable map came out of this seed (the limits can't be met)."""


def generate(seed):
    """A playable map for seed: (grid, items), as mapfile.load_map returns them."""
    for attempt in range(MAX_ATTEMPTS):
        rng = random.Random(f"friendslop-map-v{GENERATOR_VERSION}:{seed}:{attempt}")
        drawn = _draw(rng)
        if drawn is None:
            continue
        grid, items = drawn
        if not problems(grid, items):
            return grid, items
    raise MapGenError(f"seed {seed}: no playable map after {MAX_ATTEMPTS} attempts")


def problems(grid, items):
    """mapcheck's problems, plus the generator's stricter rule: relics need the chasm."""
    found = mapcheck.check_map(grid, items)
    if found:
        return found
    for team, base in BASES.items():
        before_chasm = mapcheck.reachable(grid, base, mapcheck.TIERS[2][1])
        for pos, name in items.items():
            if name == "relic" and half(pos) == team and pos in before_chasm:
                found.append(f"team {team.upper()}: the relic at {pos} isn't behind a chasm.")
    return found


def _draw(rng):
    """One try at a map, or None if the pieces didn't fit."""
    base = BASES["a"]
    terrain = {pos: "." for pos in _half_a()}
    terrain[base] = "A"
    items = {}

    for sym, count in (("f", FOREST_PATCHES), ("h", HILL_PATCHES)):
        for _ in range(count):
            _grow_patch(rng, terrain, sym)

    taken = set()  # pocket tiles and their surroundings: nothing else goes there
    for obstacle, contents in POCKETS:
        placed = _place_pocket(rng, terrain, taken, obstacle)
        if placed is None:
            return None
        inside = placed
        for name, pos in zip(contents, rng.sample(inside, len(contents)), strict=True):
            items[pos] = name

    for _ in range(rng.randint(*DECORATIONS)):
        _add_decoration(rng, terrain, taken)

    open_tiles = [
        pos
        for pos, sym in terrain.items()
        if sym in ".fh" and pos not in taken and king_distance(pos, base) > mapcheck.BASE_RING
    ]
    near = [pos for pos in open_tiles if ROPE_DISTANCE[0] <= king_distance(pos, base) <= ROPE_DISTANCE[1]]
    if not near:
        return None
    items[rng.choice(near)] = "rope"
    spots = [pos for pos in open_tiles if pos not in items and king_distance(pos, CENTRE) > 3]
    for name, pos in zip(["satchel", "vision lens"], rng.sample(spots, 2), strict=True):
        items[pos] = name

    terrain[CENTRE] = "."
    items[CENTRE] = "relic"
    around = [
        pos
        for pos in _half_a()
        if 1 <= king_distance(pos, CENTRE) <= 3 and pos not in items and pos not in taken
    ]
    for name, pos in zip(CENTRE_ITEMS, rng.sample(around, len(CENTRE_ITEMS)), strict=True):
        items[pos] = name
        terrain[pos] = "."
    return _mirror(terrain, items)


def _half_a():
    return [(x, y) for y in range(SIZE) for x in range(SIZE) if half((x, y)) == "a"]


def _in_base_ring(pos):
    return king_distance(pos, BASES["a"]) <= mapcheck.BASE_RING


def _grow_patch(rng, terrain, sym):
    """A blob of forest or hills by random walk."""
    pos = rng.choice(list(terrain))
    for _ in range(rng.randint(*PATCH_SIZE)):
        if pos in terrain and not _in_base_ring(pos) and terrain[pos] == ".":
            terrain[pos] = sym
        dx, dy = rng.choice([(1, 0), (-1, 0), (0, 1), (0, -1)])
        nxt = (pos[0] + dx, pos[1] + dy)
        if nxt in terrain:
            pos = nxt


def _place_pocket(rng, terrain, taken, obstacle):
    """Wall in a rectangle with obstacle (the map edge counts as wall). Returns its inside
    tiles, or None if it didn't fit after a few tries."""
    for _ in range(50):
        w, h = rng.randint(*POCKET_INSIDE), rng.randint(*POCKET_INSIDE)
        # Pockets against an edge are common in the sample map: pull some onto it.
        x0 = 0 if rng.random() < 0.3 else rng.randint(1, SIZE - w)
        y0 = 0 if rng.random() < 0.3 else rng.randint(1, SIZE - h)
        inside = [(x, y) for y in range(y0, y0 + h) for x in range(x0, x0 + w)]
        wall = [
            (x, y)
            for y in range(y0 - 1, y0 + h + 1)
            for x in range(x0 - 1, x0 + w + 1)
            if on_map(x, y) and (x, y) not in inside
        ]
        tiles = inside + wall
        if any(x + y > POCKET_MAX_SUM for x, y in tiles):
            continue
        if any(king_distance(pos, BASES["a"]) < POCKET_KEEP_OUT for pos in tiles):
            continue
        if any(pos in taken for pos in tiles):
            continue
        for pos in inside:
            terrain[pos] = terrain[pos] if terrain[pos] in ".fh" else "."
        for pos in wall:
            terrain[pos] = obstacle
        # Keep one free tile around the wall so pockets never share or touch walls.
        taken.update((x + dx, y + dy) for x, y in tiles for dx in (-1, 0, 1) for dy in (-1, 0, 1))
        return inside
    return None


def _add_decoration(rng, terrain, taken):
    """A short straight line of one obstacle that closes nothing off on its own."""
    sym = rng.choice("~#:")
    length = rng.randint(*DECORATION_LENGTH)
    dx, dy = rng.choice([(1, 0), (0, 1)])
    x, y = rng.choice(list(terrain))
    line = [(x + dx * i, y + dy * i) for i in range(length)]
    if all(
        pos in terrain and pos not in taken and not _in_base_ring(pos) and king_distance(pos, CENTRE) > 2
        for pos in line
    ):
        for pos in line:
            terrain[pos] = sym


def _mirror(terrain, items):
    swap = {"A": "B"}
    rows = [[""] * SIZE for _ in range(SIZE)]
    for (x, y), sym in terrain.items():
        rows[y][x] = sym
        mx, my = mirror((x, y))
        rows[my][mx] = swap.get(sym, sym)
    rows[CENTRE[1]][CENTRE[0]] = terrain[CENTRE] if CENTRE in terrain else "."
    full = dict(items)
    full.update({mirror(pos): name for pos, name in items.items()})
    return ["".join(row) for row in rows], full
