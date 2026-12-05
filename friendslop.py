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
"""

import argparse
import curses
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAP_FILE = HERE / "sample-map.txt"
STATE_FILE = HERE / "friendslop-state.json"

SIZE = 25
VISION_RADIUS = 2  # king-moves; the design doc doesn't fix a number yet
PLAYERS = ["alice", "bob"]
BASE_A = (0, 0)

OBSTACLES = {"~": "river", "#": "rock wall", ":": "chasm"}
TERRAIN_NAMES = {".": "plains", "f": "forest", "h": "hills", "A": "base A", "B": "base B"}
# Items that can be delivered to base, and the obstacle each one unlocks for the team.
DELIVERY_UNLOCKS = {"rope": "~", "pickaxe": "#", "bridge kit": ":"}
RELICS_TO_WIN = 4  # first team to deliver 4 of the 7 relics wins

# Action points (design doc: "AP cost table (initial)")
AP_PER_DAY, AP_CAP, SATCHEL_AP_BONUS = 20, 40, 5
TERRAIN_COST = {"f": 2, "h": 2}  # everything else (plains, bases, crossed obstacles) costs 1
PICK_COST, DROP_COST, THROW_COST = 1, 0, 2
# Every kind of item a map can place: name -> (map symbol, weight).
# Weights of the keys and relics come from the design doc; it doesn't give the
# others yet, so they weigh 1.
ITEM_TYPES = {
    "rope": ("r", 1), "pickaxe": ("p", 2), "bridge kit": ("b", 2), "relic": ("R", 3),
    "satchel": ("*", 1), "vision lens": ("*", 1), "boots": ("*", 1), "toolkit": ("*", 1),
}
MAX_THROW = 7


def make_item(name):
    """An item is a small dict so it can move between tiles and players."""
    sym, weight = ITEM_TYPES[name]
    return {"sym": sym, "name": name, "weight": weight}


def throw_range(item):
    return MAX_THROW - item["weight"]


def king_distance(a, b):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))

# y grows downward, so "up" is -1.
KEYS = {
    "w": (0, -1), "a": (-1, 0), "s": (0, 1), "d": (1, 0),
    "q": (-1, -1), "e": (1, -1), "z": (-1, 1), "c": (1, 1),
}
TAB = 9
ESC = 27


# --- map and rules -------------------------------------------------------

TERRAIN_SYMBOLS = set(TERRAIN_NAMES) | set(OBSTACLES)


def load_map(path=MAP_FILE):
    """Return (grid, items) from a map file.

    The file has two sections. Lines starting with ';' are comments ('#' is a
    rock wall, so it can't start a comment) and blank lines are ignored.

        [terrain]
        25 lines of 25 terrain symbols, one per row, y going down
        [items]
        x y name        one item per line, e.g. "10 1 relic" or "2 17 bridge kit"

    grid is 25 strings of terrain. items maps (x, y) to an item name.
    """
    sections = {}
    current = None
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        text = line.strip()
        if not text or text.startswith(";"):
            continue
        if text.startswith("[") and text.endswith("]"):
            current = text[1:-1].strip().lower()
            if current not in ("terrain", "items"):
                sys.exit(f"{path.name}:{n}: unknown section [{current}]; use [terrain] and [items].")
            sections.setdefault(current, [])
        elif current is None:
            sys.exit(f"{path.name}:{n}: expected a [terrain] or [items] section first.")
        else:
            sections[current].append((n, text))
    return _parse_terrain(path, sections.get("terrain", [])), _parse_items(path, sections.get("items", []))


def _parse_terrain(path, lines):
    if len(lines) != SIZE:
        sys.exit(f"{path.name}: [terrain] needs {SIZE} rows, found {len(lines)}.")
    for y, (n, row) in enumerate(lines):
        if len(row) != SIZE:
            sys.exit(f"{path.name}:{n}: row {y} has {len(row)} tiles, expected {SIZE}.")
        bad = set(row) - TERRAIN_SYMBOLS
        if bad:
            sys.exit(f"{path.name}:{n}: row {y} has unknown terrain {' '.join(sorted(bad))}. "
                     f"Items go in the [items] section.")
    return [row for _, row in lines]


def _parse_items(path, lines):
    items = {}
    for n, text in lines:
        parts = text.split(maxsplit=2)
        if len(parts) < 3 or not (parts[0].isdigit() and parts[1].isdigit()):
            sys.exit(f"{path.name}:{n}: expected 'x y name', got '{text}'.")
        pos = (int(parts[0]), int(parts[1]))
        name = " ".join(parts[2].split()).lower()
        if not (0 <= pos[0] < SIZE and 0 <= pos[1] < SIZE):
            sys.exit(f"{path.name}:{n}: {pos} is off the {SIZE}x{SIZE} map.")
        if name not in ITEM_TYPES:
            sys.exit(f"{path.name}:{n}: unknown item '{name}'. Known: {', '.join(ITEM_TYPES)}.")
        if pos in items:
            sys.exit(f"{path.name}:{n}: there is already a {items[pos]} at {pos}; one item per tile.")
        items[pos] = name
    return items


def blocked(grid, x, y, unlocked=()):
    if not (0 <= x < SIZE and 0 <= y < SIZE):
        return True
    return grid[y][x] in OBSTACLES and grid[y][x] not in unlocked


def try_step(grid, pos, delta, unlocked=()):
    """Return (new_pos, None), or (pos, reason) if the step is not allowed.

    unlocked holds the obstacle symbols the team can already cross.
    """
    dx, dy = delta
    x, y = pos
    nx, ny = x + dx, y + dy
    if not (0 <= nx < SIZE and 0 <= ny < SIZE):
        return pos, "edge of the map"
    if blocked(grid, nx, ny, unlocked):
        return pos, f"{OBSTACLES[grid[ny][nx]]} at ({nx},{ny})"
    if dx and dy and blocked(grid, x + dx, y, unlocked) and blocked(grid, x, y + dy, unlocked):
        return pos, "can't squeeze diagonally between two obstacles"
    return (nx, ny), None


def reveal(seen, pos, radius=VISION_RADIUS):
    x, y = pos
    for vy in range(y - radius, y + radius + 1):
        for vx in range(x - radius, x + radius + 1):
            if 0 <= vx < SIZE and 0 <= vy < SIZE:
                seen.add((vx, vy))


def describe(game, pos):
    sym = game.grid[pos[1]][pos[0]]
    text = TERRAIN_NAMES.get(sym, sym)
    if pos in game.items:
        text += f", {game.items[pos]['name']} here"
    return text


# --- state ---------------------------------------------------------------

class Game:
    """Everything that is saved between sessions, plus the static map."""

    def __init__(self, grid, map_items, new=False, ap_enabled=True):
        self.grid = grid
        self.ap_enabled = ap_enabled  # a setting for this run, not saved
        if new or not STATE_FILE.exists():
            self.players = {p: BASE_A for p in PLAYERS}
            self.seen = set()
            reveal(self.seen, BASE_A)
            # (x, y) -> item lying on the map; one item per tile
            self.items = {pos: make_item(name) for pos, name in map_items.items()}
            self.carrying = {p: None for p in PLAYERS}  # player -> item or None
            self.delivered = []    # names of items delivered to base A
            self.unlocked = set()  # obstacle symbols the team can cross
            self.ap = {p: AP_PER_DAY for p in PLAYERS}
            self.day = 1
            return
        raw = json.loads(STATE_FILE.read_text())
        self.players = {p: tuple(xy) for p, xy in raw["players"].items()}
        self.seen = {tuple(xy) for xy in raw["seen"]}
        if "items" not in raw:  # save from before items existed: all items in place
            raw["items"] = [{"x": x, "y": y, "name": n} for (x, y), n in map_items.items()]
        self.items = {}
        for entry in raw["items"]:
            if isinstance(entry, list):  # older save: [x, y, symbol]; take the name from the map
                entry = {"x": entry[0], "y": entry[1], "name": map_items.get(tuple(entry[:2]))}
                if entry["name"] is None:
                    continue
            self.items[(entry["x"], entry["y"])] = make_item(entry["name"])
        self.carrying = {}
        for p in self.players:
            held = raw.get("carrying", {}).get(p)
            if isinstance(held, dict):
                held = held["name"]
            self.carrying[p] = make_item(held) if held else None
        self.delivered = raw.get("delivered", [])
        self.unlocked = set(raw.get("unlocked", []))
        saved_ap = raw.get("ap", {})  # saves from before AP existed start everyone at 20
        self.ap = {p: saved_ap.get(p, AP_PER_DAY) for p in self.players}
        self.day = raw.get("day", 1)

    def save(self):
        STATE_FILE.write_text(json.dumps({
            "players": {p: list(xy) for p, xy in self.players.items()},
            "seen": sorted(list(xy) for xy in self.seen),
            "items": [{"x": x, "y": y, **item} for (x, y), item in sorted(self.items.items())],
            "carrying": self.carrying,
            "delivered": self.delivered,
            "unlocked": sorted(self.unlocked),
            "ap": self.ap,
            "day": self.day,
        }))

    def spend(self, player, cost, action):
        """Take cost AP from player. Returns an error message if they can't afford it."""
        if not self.ap_enabled or cost == 0:
            return None
        if self.ap[player] < cost:
            return f"{player} needs {cost} AP to {action} but has {self.ap[player]}."
        self.ap[player] -= cost
        return None

    def ap_note(self, player, cost):
        """' (-3 AP, 12 left)' after an action, or '' when AP is off or free."""
        if not self.ap_enabled or cost == 0:
            return ""
        return f" (-{cost} AP, {self.ap[player]} left)"

    @property
    def relics_delivered(self):
        return self.delivered.count("relic")

    @property
    def won(self):
        return self.relics_delivered >= RELICS_TO_WIN

    @property
    def vision_radius(self):
        return VISION_RADIUS + self.delivered.count("vision lens")

    @property
    def ap_cap(self):
        return AP_CAP + SATCHEL_AP_BONUS * self.delivered.count("satchel")

    def reveal_around_players(self):
        for pos in self.players.values():
            reveal(self.seen, pos, self.vision_radius)

    def deliver(self, item):
        """Record an item arriving at base A, apply its effect, return the message."""
        name = item["name"]
        self.delivered.append(name)
        verb = "are" if name.endswith("s") else "is"
        text = f"The {name} {verb} delivered to base A! "
        if name in DELIVERY_UNLOCKS:
            obstacle = DELIVERY_UNLOCKS[name]
            self.unlocked.add(obstacle)
            return text + f"The team can now cross {OBSTACLES[obstacle]}s."
        if name == "vision lens":
            self.reveal_around_players()
            return text + f"Vision radius is now {self.vision_radius}."
        if name == "satchel":
            return text + f"AP cap is now {self.ap_cap}."
        if name == "relic":
            count = self.relics_delivered
            if count == RELICS_TO_WIN:
                return text + f"That's {count} relics: TEAM A WINS on day {self.day}!"
            if count > RELICS_TO_WIN:
                return text + f"That's {count} relics (team A has already won)."
            return text + f"Relics delivered: {count}/{RELICS_TO_WIN}."
        return text + "It has no effect yet."

    def deliver_if_home(self, player):
        """Deliver what the player carries if they stand on base A with a deliverable item."""
        held = self.carrying.get(player)
        if self.players[player] != BASE_A or not held:
            return None
        self.carrying[player] = None
        return self.deliver(held)


def move_cost(game, player, pos):
    """AP to step onto pos: terrain cost plus the weight of the carried item."""
    held = game.carrying.get(player)
    return TERRAIN_COST.get(game.grid[pos[1]][pos[0]], 1) + (held["weight"] if held else 0)


def move(game, player, delta):
    """Move player one step. Returns the message to show."""
    pos, reason = try_step(game.grid, game.players[player], delta, game.unlocked)
    if reason:
        return f"{player} can't move: {reason}."
    cost = move_cost(game, player, pos)
    error = game.spend(player, cost, f"move to {pos}")
    if error:
        return error
    game.players[player] = pos
    reveal(game.seen, pos, game.vision_radius)
    message = f"{player} moved to {pos}{game.ap_note(player, cost)}."
    if pos in game.items:
        message += f" There is a {game.items[pos]['name']} here (:pick)."
    delivered = game.deliver_if_home(player)
    if delivered:
        message += " " + delivered
    game.save()
    return message


# --- commands (typed after ':') --------------------------------------------

def cmd_pick(game, player, args):
    pos = game.players[player]
    held = game.carrying.get(player)
    if pos not in game.items:
        return f"{player}: there is nothing to pick up here."
    if held:
        return f"{player} is already carrying a {held['name']}. One item at a time."
    error = game.spend(player, PICK_COST, "pick up")
    if error:
        return error
    item = game.items.pop(pos)
    game.carrying[player] = item
    game.save()
    return f"{player} picked up the {item['name']}{game.ap_note(player, PICK_COST)}."


def cmd_drop(game, player, args):
    pos = game.players[player]
    held = game.carrying.get(player)
    if not held:
        return f"{player} isn't carrying anything."
    if pos in game.items:
        return f"There is already a {game.items[pos]['name']} here. Only one item per tile."
    error = game.spend(player, DROP_COST, "drop")
    if error:
        return error
    game.items[pos] = held
    game.carrying[player] = None
    game.save()
    return f"{player} dropped the {held['name']} at {pos}{game.ap_note(player, DROP_COST)}."


def find_teammate(game, player, args):
    """Resolve the throw target from a name, a number, or (with 2 players) nothing."""
    names = list(game.players)
    others = [n for n in names if n != player]
    if not args:
        if len(others) == 1:
            return others[0], None
        return None, f"Throw to whom? :throw <{'|'.join(others)}>"
    who = args[0].lower()
    if who.isdigit() and 1 <= int(who) <= len(names):
        who = names[int(who) - 1]
    if who not in names:
        return None, f"No player called '{args[0]}'. Players: {', '.join(names)}"
    if who == player:
        return None, f"{player} can't throw to themselves."
    return who, None


def throw_to_base(game, player, held):
    dist = king_distance(game.players[player], BASE_A)
    reach = throw_range(held)
    if dist > reach:
        return (f"Base A is {dist} tiles away; a {held['name']} (weight {held['weight']}) "
                f"only flies {reach}.")
    error = game.spend(player, THROW_COST, "throw")
    if error:
        return error
    game.carrying[player] = None
    message = (f"{player} threw the {held['name']} {dist} tile{'' if dist == 1 else 's'} onto "
               f"base A{game.ap_note(player, THROW_COST)}. " + game.deliver(held))
    game.save()
    return message


def cmd_throw(game, player, args):
    held = game.carrying.get(player)
    if not held:
        return f"{player} isn't carrying anything to throw."
    if args and args[0].lower() in ("base", "a"):
        return throw_to_base(game, player, held)
    target, error = find_teammate(game, player, args)
    if error:
        return error
    dist = king_distance(game.players[player], game.players[target])
    reach = throw_range(held)
    if dist > reach:
        return (f"{target} is {dist} tiles away; a {held['name']} (weight {held['weight']}) "
                f"only flies {reach}.")
    if game.carrying.get(target):
        return f"The throw fails: {target} is already carrying a {game.carrying[target]['name']}."
    error = game.spend(player, THROW_COST, "throw")
    if error:
        return error
    game.carrying[target] = held
    game.carrying[player] = None
    message = (f"{player} threw the {held['name']} {dist} tile{'' if dist == 1 else 's'} to "
               f"{target}, who caught it{game.ap_note(player, THROW_COST)}.")
    delivered = game.deliver_if_home(target)  # catcher standing on the base
    if delivered:
        message += " " + delivered
    game.save()
    return message


def cmd_turn(game, player, args):
    """Simulate the daily reset: every player gets AP_PER_DAY more, up to the cap."""
    game.day += 1
    if not game.ap_enabled:
        game.save()
        return f"Day {game.day} begins. (AP is switched off.)"
    for p in game.ap:
        game.ap[p] = min(game.ap_cap, game.ap[p] + AP_PER_DAY)
    game.save()
    summary = ", ".join(f"{p} {ap}" for p, ap in game.ap.items())
    return f"Day {game.day} begins. AP: {summary} (cap {game.ap_cap})."


COMMANDS = {"pick": cmd_pick, "drop": cmd_drop, "throw": cmd_throw, "turn": cmd_turn}


def run_command(game, player, line):
    words = line.split()
    if not words:
        return ""
    fn = COMMANDS.get(words[0].lower())
    if fn is None:
        return f"Not a command: {words[0]}  (commands: {', '.join(COMMANDS)})"
    return fn(game, player, words[1:])


# --- terminal UI ---------------------------------------------------------

# colour pair ids
C_PLAINS, C_ROUGH, C_RIVER, C_WALL, C_CHASM, C_BASE, C_ITEM, C_PLAYER, C_ACTIVE = range(1, 10)


def setup_colors():
    if not curses.has_colors():
        return
    curses.start_color()
    curses.use_default_colors()
    pairs = {
        C_PLAINS: (curses.COLOR_WHITE, -1),
        C_ROUGH: (curses.COLOR_GREEN, -1),
        C_RIVER: (curses.COLOR_BLUE, -1),
        C_WALL: (curses.COLOR_RED, -1),
        C_CHASM: (curses.COLOR_MAGENTA, -1),
        C_BASE: (curses.COLOR_CYAN, -1),
        C_ITEM: (curses.COLOR_YELLOW, -1),
        C_PLAYER: (curses.COLOR_BLACK, curses.COLOR_WHITE),
        C_ACTIVE: (curses.COLOR_BLACK, curses.COLOR_YELLOW),
    }
    for pid, (fg, bg) in pairs.items():
        curses.init_pair(pid, fg, bg)


def tile_attr(sym):
    if sym in ".":
        pid = C_PLAINS
    elif sym in "fh":
        pid = C_ROUGH
    elif sym == "~":
        pid = C_RIVER
    elif sym == "#":
        pid = C_WALL
    elif sym == ":":
        pid = C_CHASM
    elif sym in "AB":
        pid = C_BASE
    else:
        pid = C_ITEM
    attr = curses.color_pair(pid) if curses.has_colors() else 0
    return attr | (curses.A_DIM if sym == "." else 0)


def draw(scr, game, active, message, prompt=None):
    scr.erase()
    names = list(game.players)
    need_h, need_w = SIZE + 9, SIZE * 2 + 4
    h, w = scr.getmaxyx()
    if h < need_h or w < need_w:
        scr.addstr(0, 0, f"Make the terminal at least {need_w}x{need_h} (now {w}x{h}).")
        scr.refresh()
        return

    # column header
    scr.addstr(0, 4, " ".join(str(x % 10) for x in range(SIZE)), curses.A_DIM)
    occupants = {}
    for i, name in enumerate(names):
        occupants.setdefault(game.players[name], []).append(i)

    for y in range(SIZE):
        scr.addstr(y + 1, 0, f"{y:2d}", curses.A_DIM)
        for x in range(SIZE):
            col = 4 + x * 2
            here = occupants.get((x, y))
            if here:
                label = str(here[0] + 1) if len(here) == 1 else "@"
                pid = C_ACTIVE if names.index(active) in here else C_PLAYER
                attr = (curses.color_pair(pid) if curses.has_colors() else curses.A_REVERSE)
                scr.addstr(y + 1, col, label, attr | curses.A_BOLD)
            elif (x, y) in game.seen:
                item = game.items.get((x, y))
                sym = item["sym"] if item else game.grid[y][x]
                scr.addstr(y + 1, col, sym, tile_attr(sym))

    row = SIZE + 2
    for i, name in enumerate(names):
        pos = game.players[name]
        marker = ">" if name == active else " "
        attr = curses.A_BOLD if name == active else 0
        item = game.carrying.get(name)
        held = f"{item['name']} (w{item['weight']})" if item else "-"
        ap = f"AP {game.ap[name]:2d}  " if game.ap_enabled else ""
        line = (f"{marker} {i + 1} {name:6s} {str(pos):9s} {ap}"
                f"carrying: {held:12s} {describe(game, pos)}")
        scr.addstr(row + i, 0, line[: w - 1], attr)
    row += len(names) + 1
    if prompt is not None:
        scr.addstr(row, 0, (":" + prompt)[: w - 1])
        curses.curs_set(1)
    else:
        scr.addstr(row, 0, message[: w - 1])
        curses.curs_set(0)
    scr.addstr(row + 1, 0, "wasd move  qezc diagonal  Tab switch  : command  Esc quit",
               curses.A_DIM)
    scr.addstr(row + 2, 0, ". plains  f/h rough  ~ # : obstacles  A/B bases  r p b R * items",
               curses.A_DIM)
    ap = f"AP cap {game.ap_cap}" if game.ap_enabled else "AP off"
    relics = f"Relics {game.relics_delivered}/{RELICS_TO_WIN}" + ("  TEAM A WON!" if game.won else "")
    line = f"Day {game.day}  {relics}  {ap}  Vision {game.vision_radius}"
    if game.delivered:
        counts = Counter(game.delivered)
        delivered = ", ".join(n if c == 1 else f"{c}x {n}" for n, c in counts.items())
        crossable = ", ".join(OBSTACLES[o] + "s" for o in sorted(game.unlocked)) or "-"
        line += f"  Delivered: {delivered}.  Can cross: {crossable}."
    scr.addstr(row + 3, 0, line[: w - 1])
    if prompt is not None:
        scr.move(row, min(len(prompt) + 1, w - 1))
    scr.refresh()


def read_command(scr, game, active):
    """Vim-style command line. Returns the typed text, or None if cancelled."""
    text = ""
    while True:
        draw(scr, game, active, "", prompt=text)
        key = scr.get_wch()
        if key in ("\n", "\r", curses.KEY_ENTER):
            return text
        if key == "\x1b":
            return None
        if key in ("\x7f", "\b", curses.KEY_BACKSPACE):
            if not text:  # backspace on an empty line leaves command mode, like vim
                return None
            text = text[:-1]
        elif isinstance(key, str) and key.isprintable():
            text += key


def run(scr, game):
    curses.curs_set(0)
    setup_colors()
    names = list(game.players)
    active = names[0]
    message = f"{active}'s turn. Explore!"

    while True:
        draw(scr, game, active, message)
        key = scr.getch()
        if key in (ESC, 3):  # Esc or Ctrl-C
            return
        if key == TAB or key == curses.KEY_BTAB:
            step = -1 if key == curses.KEY_BTAB else 1
            active = names[(names.index(active) + step) % len(names)]
            message = f"Switched to {active}."
            continue
        if key == curses.KEY_RESIZE:
            continue
        ch = chr(key).lower() if 0 <= key < 256 else ""
        if ch == ":":
            line = read_command(scr, game, active)
            message = "" if line is None else run_command(game, active, line)
        elif ch in KEYS:
            message = move(game, active, KEYS[ch])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Friendslop movement prototype.")
    parser.add_argument("--new", action="store_true", help="start a new game at base A")
    parser.add_argument("--no-ap", action="store_true",
                        help="turn off action points: every action is free")
    args = parser.parse_args(argv)

    grid, map_items = load_map()
    game = Game(grid, map_items, new=args.new, ap_enabled=not args.no_ap)
    game.save()
    if hasattr(curses, "set_escdelay"):
        curses.set_escdelay(25)
    try:
        curses.wrapper(run, game)
    except KeyboardInterrupt:
        pass
    game.save()
    print("Game saved. Run again to continue, or with --new to start over.")


if __name__ == "__main__":
    main()
