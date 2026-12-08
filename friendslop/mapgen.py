"""Random terrain from a seed, as a starting point for a hand-made map.

The generator builds team A's half and mirrors it through the centre, so both
teams get the same terrain: plains, forest and hills patches, and a few straight
river, rock wall and chasm lines. Base A is in the top-left corner and base B in
the bottom-right one, with plains around them. It places no items and doesn't
check that the map is playable: that's up to whoever finishes the map by hand.

Maps can be any width and height (2 or more each). The same seed and size always
give the same terrain (for one GENERATOR_VERSION).
"""

import random

from .rules import king_distance

# Bump this when a change to the algorithm changes what a seed generates.
GENERATOR_VERSION = 3

DEFAULT_WIDTH = DEFAULT_HEIGHT = 25
MIN_SIDE = 2
# Patch and line counts are for a 25x25 map; other sizes get proportionally more or fewer.
FOREST_PATCHES, HILL_PATCHES = 4, 3
PATCH_SIZE = (4, 10)
OBSTACLE_LINES = (4, 7)
LINE_LENGTH = (3, 8)
BASE_RING = 2  # tiles around each base that stay plains


def generate(seed, width=DEFAULT_WIDTH, height=DEFAULT_HEIGHT):
    """Random mirrored terrain for seed: height rows of width terrain symbols, bases included."""
    if width < MIN_SIDE or height < MIN_SIDE:
        raise ValueError(f"a map needs at least {MIN_SIDE} tiles each way, not {width}x{height}")
    rng = random.Random(f"friendslop-map-v{GENERATOR_VERSION}:{seed}:{width}x{height}")
    terrain = {pos: "." for pos in _half_a(width, height)}
    scale = width * height / (DEFAULT_WIDTH * DEFAULT_HEIGHT)
    for sym, count in (("f", FOREST_PATCHES), ("h", HILL_PATCHES)):
        for _ in range(round(count * scale)):
            _grow_patch(rng, terrain, sym)
    low, high = OBSTACLE_LINES
    for _ in range(round(rng.randint(low, high) * scale)):
        _add_line(rng, terrain)
    terrain[(0, 0)] = "A"
    return _mirror(terrain, width, height)


def _half_a(width, height):
    """Team A's tiles: the first half in reading order. Tile i mirrors onto tile
    width*height-1-i, so the two halves mirror exactly; with an odd number of tiles
    the middle one belongs to neither and stays plains."""
    count = width * height // 2
    return [(i % width, i // width) for i in range(count)]


def _free(pos, terrain):
    """Tiles that may get forest, hills or obstacles: team A's, away from its base."""
    return pos in terrain and king_distance(pos, (0, 0)) > BASE_RING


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


def _mirror(terrain, width, height):
    rows = [["."] * width for _ in range(height)]
    for (x, y), sym in terrain.items():
        rows[y][x] = sym
        rows[height - 1 - y][width - 1 - x] = "B" if sym == "A" else sym
    return ["".join(row) for row in rows]
