"""The curses terminal UI: drawing the map and turning keys into game actions."""

import curses
from collections import Counter

import text
from commands import CommandError, run_command
from game import ActionRefused
from rules import OBSTACLES, RELICS_TO_WIN, SIZE

# Movement keys -> rules.DIRECTIONS names.
KEYS = {
    "w": "n", "a": "w", "s": "s", "d": "e",
    "q": "nw", "e": "ne", "z": "sw", "c": "se",
}
TAB = 9
ESC = 27

# colour pair ids
C_PLAINS, C_ROUGH, C_RIVER, C_WALL, C_CHASM, C_BASE, C_ITEM, C_PLAYER, C_ACTIVE = range(1, 10)


def play(game, save):
    """Run the UI until the player quits. save() is called after every successful action."""
    if hasattr(curses, "set_escdelay"):
        curses.set_escdelay(25)
    try:
        curses.wrapper(run, game, save)
    except KeyboardInterrupt:
        pass


def perform(action, save):
    """Run action(); save if it succeeded. Returns the message to show."""
    try:
        result = action()
    except ActionRefused as e:
        return text.message(e)
    except CommandError as e:
        return str(e)
    if result is None:  # empty command line
        return ""
    save()
    return text.message(result)


def run(scr, game, save):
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
            if line is None:
                message = ""
            else:
                message = perform(lambda: run_command(game, active, line), save)
        elif ch in KEYS:
            message = perform(lambda: game.move(active, KEYS[ch]), save)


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


def status_line(game):
    """Bottom line: day, relics, AP cap, vision, deliveries."""
    ap = f"AP cap {game.ap_cap}" if game.ap_enabled else "AP off"
    relics = f"Relics {game.relics_delivered}/{RELICS_TO_WIN}" + ("  TEAM A WON!" if game.won else "")
    line = f"Day {game.day}  {relics}  {ap}  Vision {game.vision_radius}"
    if game.delivered:
        counts = Counter(game.delivered)
        delivered = ", ".join(n if c == 1 else f"{c}x {n}" for n, c in counts.items())
        crossable = ", ".join(OBSTACLES[o] + "s" for o in sorted(game.unlocked)) or "-"
        line += f"  Delivered: {delivered}.  Can cross: {crossable}."
    return line


def player_line(game, i, name, active):
    pos = game.players[name]
    marker = ">" if name == active else " "
    item = game.carrying.get(name)
    held = f"{item['name']} (w{item['weight']})" if item else "-"
    ap = f"AP {game.ap[name]:2d}  " if game.ap_enabled else ""
    return (f"{marker} {i + 1} {name:6s} {str(pos):9s} {ap}"
            f"carrying: {held:12s} {text.describe(game, pos)}")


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
        attr = curses.A_BOLD if name == active else 0
        scr.addstr(row + i, 0, player_line(game, i, name, active)[: w - 1], attr)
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
    scr.addstr(row + 3, 0, status_line(game)[: w - 1])
    if prompt is not None:
        scr.move(row, min(len(prompt) + 1, w - 1))
    scr.refresh()


def read_command(scr, game, active):
    """Vim-style command line. Returns the typed text, or None if cancelled."""
    typed = ""
    while True:
        draw(scr, game, active, "", prompt=typed)
        key = scr.get_wch()
        if key in ("\n", "\r", curses.KEY_ENTER):
            return typed
        if key == "\x1b":
            return None
        if key in ("\x7f", "\b", curses.KEY_BACKSPACE):
            if not typed:  # backspace on an empty line leaves command mode, like vim
                return None
            typed = typed[:-1]
        elif isinstance(key, str) and key.isprintable():
            typed += key
