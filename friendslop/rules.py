"""Game constants and small pure helpers. No state, no I/O, no text for players."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

VISION_RADIUS = 2  # king-moves; the design doc doesn't fix a number yet

# Two teams of four (design doc). Each team's base is the 'A' / 'B' tile of the map,
# wherever it's drawn. Maps can be any width and height.
TEAMS = ("a", "b")
ROSTER = {
    "a": ["alice", "bob", "carol", "dave"],
    "b": ["erin", "frank", "grace", "heidi"],
}

OBSTACLES = {"~": "river", "#": "rock wall", ":": "chasm"}
TERRAIN_NAMES = {".": "plains", "f": "forest", "h": "hills", "A": "base A", "B": "base B"}
TERRAIN_SYMBOLS = set(TERRAIN_NAMES) | set(OBSTACLES)

# Items that can be delivered to base, and the obstacle each one unlocks for the team.
DELIVERY_UNLOCKS = {"rope": "~", "pickaxe": "#", "bridge kit": ":"}
RELICS_TO_WIN = 4  # first team to deliver 4 of the 7 relics wins

# Action points (design doc: "AP cost table (initial)")
AP_PER_DAY, AP_CAP, SATCHEL_AP_BONUS = 20, 40, 5
# Each day starts at 06:00 in the game's time zone (FRIENDSLOP_TIMEZONE, default
# Budapest): every player then gets AP_PER_DAY more.
GAME_TZ = ZoneInfo("Europe/Budapest")  # the default; see game_timezone()
DAY_STARTS_AT = time(6, 0)
TERRAIN_COST = {"f": 2, "h": 2}  # everything else (plains, bases, crossed obstacles) costs 1
PICK_COST, DROP_COST, THROW_COST = 1, 0, 2

# Every kind of item a map can place: name -> (map symbol, weight).
# Weights of the keys and relics come from the design doc; it doesn't give the
# others yet, so they weigh 1.
ITEM_TYPES = {
    "rope": ("r", 1),
    "pickaxe": ("p", 2),
    "bridge kit": ("b", 2),
    "relic": ("R", 3),
    "satchel": ("*", 1),
    "vision lens": ("*", 1),
    "boots": ("*", 1),
    "toolkit": ("*", 1),
}
MAX_THROW = 7

# y grows downward, so north is -1.
DIRECTIONS = {
    "n": (0, -1),
    "ne": (1, -1),
    "e": (1, 0),
    "se": (1, 1),
    "s": (0, 1),
    "sw": (-1, 1),
    "w": (-1, 0),
    "nw": (-1, -1),
}

# Reasons try_step can refuse a step.
EDGE, OBSTACLE, SQUEEZE = "edge", "obstacle", "squeeze"


def make_item(name, item_id=None):
    """An item is a small dict so it can move between tiles and players.

    item_id identifies it in the database; storage assigns one if it's missing.
    """
    sym, weight = ITEM_TYPES[name]
    return {"id": item_id, "sym": sym, "name": name, "weight": weight}


def throw_range(item):
    return MAX_THROW - item["weight"]


def king_distance(a, b):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def width(grid):
    return len(grid[0]) if grid else 0


def height(grid):
    return len(grid)


def on_map(grid, x, y):
    return 0 <= y < len(grid) and 0 <= x < len(grid[y])


def find_bases(grid):
    """Each team's base: where its 'A' / 'B' tile is drawn. {team: (x, y)}; a team whose
    tile is missing is left out (mapfile refuses such maps)."""
    bases: dict[str, tuple[int, int]] = {}
    for y, row in enumerate(grid):
        for x, sym in enumerate(row):
            if sym in ("A", "B"):
                bases.setdefault(sym.lower(), (x, y))
    return bases


def blocked(grid, x, y, unlocked=()):
    if not on_map(grid, x, y):
        return True
    return grid[y][x] in OBSTACLES and grid[y][x] not in unlocked


def try_step(grid, pos, delta, unlocked=()):
    """Return (new_pos, None), or (pos, reason) with reason EDGE, OBSTACLE or SQUEEZE.

    unlocked holds the obstacle symbols the team can already cross.
    """
    dx, dy = delta
    x, y = pos
    nx, ny = x + dx, y + dy
    if not on_map(grid, nx, ny):
        return pos, EDGE
    if blocked(grid, nx, ny, unlocked):
        return pos, OBSTACLE
    if dx and dy and blocked(grid, x + dx, y, unlocked) and blocked(grid, x, y + dy, unlocked):
        return pos, SQUEEZE
    return (nx, ny), None


def reveal(grid, seen, pos, radius=VISION_RADIUS):
    """Add every tile of grid within radius king-moves of pos to the set seen."""
    x, y = pos
    for vy in range(y - radius, y + radius + 1):
        for vx in range(x - radius, x + radius + 1):
            if on_map(grid, vx, vy):
                seen.add((vx, vy))


def move_cost(grid, pos, held=None):
    """AP to step onto pos: terrain cost plus the weight of the carried item."""
    return TERRAIN_COST.get(grid[pos[1]][pos[0]], 1) + (held["weight"] if held else 0)


def game_timezone():
    """The game's time zone: FRIENDSLOP_TIMEZONE, or Europe/Budapest."""
    from .config import timezone_from_env  # read each time, so tests (and restarts) can change it

    return timezone_from_env()


def day_starts_between(start: datetime, end: datetime) -> int:
    """How many daily resets (06:00 in the game's time zone) fall in (start, end].

    Both times must be timezone-aware. Daylight saving is handled: the reset is
    always at 06:00 local time.
    """
    if end <= start:
        return 0
    tz = game_timezone()
    first, last = start.astimezone(tz), end.astimezone(tz)
    count = 0
    day = first.date()
    while day <= last.date():
        reset = datetime.combine(day, DAY_STARTS_AT, tzinfo=tz)
        if first < reset <= last:
            count += 1
        day += timedelta(days=1)
    return count
