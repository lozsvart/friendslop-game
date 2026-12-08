"""Random terrain from a seed, as a starting point for a hand-made map.

The generator builds team A's half and mirrors it through the centre, so both
teams get the same terrain: plains, forest and hills patches, and a few straight
river, rock wall and chasm lines. The bases sit in their corners with plains
around them. It places no items and doesn't check that the map is playable:
that's up to whoever finishes the map by hand.

The same seed always gives the same terrain (for one GENERATOR_VERSION).
"""

import random

from .rules import BASES, SIZE, king_distance

# Bump this when a change to the algorithm changes what a seed generates.
GENERATOR_VERSION = 2

FOREST_PATCHES, HILL_PATCHES = 4, 3
PATCH_SIZE = (4, 10)
OBSTACLE_LINES = (4, 7)
LINE_LENGTH = (3, 8)
BASE_RING = 2  # tiles around each base that stay plains
CENTRE = (SIZE // 2, SIZE // 2)


def generate(seed):
    """Random mirrored terrain for seed: 25 rows of 25 terrain symbols, bases included."""
    rng = random.Random(f"friendslop-map-v{GENERATOR_VERSION}:{seed}")
    terrain = {pos: "." for pos in _half_a()}
    for sym, count in (("f", FOREST_PATCHES), ("h", HILL_PATCHES)):
        for _ in range(count):
            _grow_patch(rng, terrain, sym)
    for _ in range(rng.randint(*OBSTACLE_LINES)):
        _add_line(rng, terrain)
    terrain[BASES["a"]] = "A"
    return _mirror(terrain)


def _mirror_pos(pos):
    return (SIZE - 1 - pos[0], SIZE - 1 - pos[1])


def _half_a():
    """Team A's tiles: closer to base A than to base B (ties on the diagonal split at the centre)."""
    return [
        (x, y)
        for y in range(SIZE)
        for x in range(SIZE)
        if x + y < SIZE - 1 or (x + y == SIZE - 1 and x < CENTRE[0])
    ]


def _free(pos, terrain):
    """Tiles that may get forest, hills or obstacles: not near the base or on the centre."""
    return pos in terrain and king_distance(pos, BASES["a"]) > BASE_RING


def _grow_patch(rng, terrain, sym):
    """A blob of forest or hills by random walk."""
    pos = rng.choice(list(terrain))
    for _ in range(rng.randint(*PATCH_SIZE)):
        if _free(pos, terrain) and terrain[pos] == ".":
            terrain[pos] = sym
        dx, dy = rng.choice([(1, 0), (-1, 0), (0, 1), (0, -1)])
        if (pos[0] + dx, pos[1] + dy) in terrain:
            pos = (pos[0] + dx, pos[1] + dy)


def _add_line(rng, terrain):
    """A straight horizontal or vertical line of one obstacle."""
    sym = rng.choice("~#:")
    dx, dy = rng.choice([(1, 0), (0, 1)])
    x, y = rng.choice(list(terrain))
    for i in range(rng.randint(*LINE_LENGTH)):
        pos = (x + dx * i, y + dy * i)
        if _free(pos, terrain):
            terrain[pos] = sym


def _mirror(terrain):
    rows = [["."] * SIZE for _ in range(SIZE)]  # the centre tile stays plains
    for (x, y), sym in terrain.items():
        rows[y][x] = sym
        mx, my = _mirror_pos((x, y))
        rows[my][mx] = "B" if sym == "A" else sym
    return ["".join(row) for row in rows]
