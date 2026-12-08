"""The curses terminal UI.

The UI plays one team. It talks to a backend: either a local
service.GameService or a client.HttpBackend connected to server.py. Both offer
view(team), events(since, team),
move(player, steps) and command(player, line), and both return the same dicts,
so this module draws only from that data and never touches a Game directly.
While no key is pressed, it polls for events so changes made by other clients
(REST calls, other terminals) show up straight away.
"""

import curses

from .client import AuthFailed, BackendUnavailable, RateLimited
from .rules import ITEM_TYPES, OBSTACLES, TERRAIN_NAMES
from .views import UNSEEN

DEFAULT_TEAM = "a"
POLL_MS = 300

# Vim / roguelike movement keys -> rules.DIRECTIONS names.
#   y k u
#   h + l
#   b j n
KEYS = {
    "h": "w",
    "j": "s",
    "k": "n",
    "l": "e",
    "y": "nw",
    "u": "ne",
    "b": "sw",
    "n": "se",
}
MAX_COUNT = 99
QUIT_COMMANDS = {"q", "q!", "wq", "x", "quit"}
NEWS_COMMANDS = {"news", "n"}
TAB = 9
ESC = 27
CTRL_C = 3
SLOW_DOWN = "The server asked to slow down; try again in a moment."
LOGIN_LOST = (
    "Your login no longer works (the admin may have reset it). Log in again: friendslop login URL SECRET"
)
# The smallest map window the terminal must fit; bigger maps scroll to follow the player.
MIN_VIEW_COLS, MIN_VIEW_ROWS = 10, 8
HELP = "hjkl move  yubn diagonal  5l repeat  Tab switch  : command  :news  :q quit"

# colour pair ids
C_PLAINS, C_ROUGH, C_RIVER, C_WALL, C_CHASM, C_BASE, C_ITEM, C_PLAYER, C_ACTIVE, C_ENEMY = range(1, 11)


# --- session: what the terminal knows about the game ------------------------


class Session:
    """The latest view of the game plus the message line, kept up to date from a backend."""

    def __init__(self, backend, team=DEFAULT_TEAM, me=None):
        """me is the logged-in player: then every action is theirs, and Tab only changes
        which teammate the screen highlights. Without me (local mode) Tab picks who acts."""
        self.backend = backend
        self.team = team
        self.me = me
        self.view = backend.view(team)
        self.version = self.view["version"]  # last event seen
        self.names = [p["name"] for p in own_players(self.view)]
        self.active = me or self.names[0]  # the highlighted player
        if me:
            self.message = f"Team {team.upper()}: you are {me}. Explore!"
        else:
            self.message = f"Team {team.upper()}: {self.active}'s turn. Explore!"
        self.online = True
        self.count = ""  # digits typed before a movement key, e.g. "5" for 5l
        self.news = []  # lines of "while you were away" news, shown by :news
        self.overlay = None  # lines shown over the map until a key is pressed
        if me:
            self._catch_up()

    def _catch_up(self):
        """Fetch what the player missed, summarise it in the message line, keep the full list
        for :news, and mark it as read."""
        try:
            news = self.backend.news(self.me)
        except (AuthFailed, BackendUnavailable):
            return  # news is a nicety: the game itself still works
        if "events" not in news:  # e.g. an error answer
            return
        self.news = news_lines(news)
        summary = news_summary(news, self.me)
        if summary:
            self.message = summary
        if news["version"] > news["since"]:
            try:
                self.backend.mark_news_seen(self.me, news["version"])
            except (AuthFailed, BackendUnavailable):
                pass

    def show_news(self):
        self.overlay = self.news or ["No news: nothing happened while you were away."]

    @property
    def actor(self):
        """Who moves and runs commands."""
        return self.me or self.active

    def press(self, ch):
        """Handle a normal-mode key: a count digit, a movement key or Esc.

        Returns False for keys it doesn't handle (the caller deals with those).
        """
        if ch.isdigit() and (self.count or ch != "0"):
            self.count = str(min(int(self.count + ch), MAX_COUNT))
            self.message = self.count
            return True
        if ch in KEYS:
            steps = int(self.count or 1)
            self.count = ""
            self.move(KEYS[ch], steps)
            return True
        if ch == "\x1b":  # Esc: forget a half-typed count, clear the message line
            self.count = ""
            self.message = ""
            return True
        return False

    def switch(self, step):
        self.count = ""
        self.active = self.names[(self.names.index(self.active) + step) % len(self.names)]
        if not self.me:
            self.message = f"Switched to {self.active}."
        elif self.active == self.me:
            self.message = f"Back to you, {self.me}."
        else:
            self.message = f"Looking at {self.active}. You control {self.me}."

    def move(self, direction, steps=1):
        self._act(lambda: self.backend.move(self.actor, [direction] * steps), steps)

    def command(self, line):
        self._act(lambda: self.backend.command(self.actor, line))

    def poll(self):
        """Check for changes by other clients. Returns True if the screen needs redrawing."""
        try:
            changes = self.backend.events(self.version, self.team)
        except AuthFailed:
            changed = self.message != LOGIN_LOST
            self.message = LOGIN_LOST
            return changed
        except RateLimited:
            return False  # just skip this poll; the next one comes soon
        except BackendUnavailable:
            if self.online:
                self.online = False
                self.message = "Server unreachable, retrying..."
                return True
            return False
        if not self.online:
            self.online = True
            self.message = "Reconnected."
        elif changes["version"] == self.version:
            return False
        if changes["version"] < self.version:  # the server restarted
            self.message = "The server restarted; showing its game."
        others = [e for e in changes["events"] if e["client"] != self.backend.client_id]
        if others:
            self.message = format_events(others)
        self.version = changes["version"]
        self._reload()
        return True

    def _act(self, call, steps=None):
        try:
            result = call()
        except AuthFailed:
            self.message = LOGIN_LOST
            return
        except RateLimited:
            self.message = SLOW_DOWN
            return
        except BackendUnavailable as e:
            self.online = False
            self.message = f"Server unreachable: {e}"
            return
        self.message = action_message(result, steps)
        self._reload()

    def _reload(self):
        try:
            self.view = self.backend.view(self.team)
        except AuthFailed:
            self.message = LOGIN_LOST
        except BackendUnavailable:
            self.online = False


def action_message(result, steps=None):
    """The message line for a backend action result.

    For a move of several steps (a count like 5l), show the last step and how
    many steps were taken, plus any delivery or item found on the way.
    """
    if "messages" in result:  # a move
        messages, stopped = list(result["messages"]), result.get("stopped")
        if not steps or steps == 1:
            return " ".join(messages + ([stopped] if stopped else []))
        notable = [m for m in messages[:-1] if "delivered" in m or "There is a" in m]
        done = len(messages)
        tag = f"[{done} steps]" if done == steps else f"[{done}/{steps} steps]"
        return " ".join(notable + messages[-1:] + [tag] + ([stopped] if stopped else []))
    if result.get("ok"):
        return result.get("message", "")
    return result.get("error", "")


def format_events(events):
    """'[api] bob moved to (1, 1).' for the newest event from another client."""
    last = events[-1]
    text = f"[{last['client']}] {last['message']}"
    if len(events) > 1:
        text += f"  (+{len(events) - 1} earlier)"
    return text


# --- text derived from a view ------------------------------------------------


def tile_at(view, pos):
    return view["terrain"][pos[1]][pos[0]]


def item_at(view, pos):
    return next((i for i in view["items"] if (i["x"], i["y"]) == tuple(pos)), None)


def describe(view, pos):
    """What's at a tile, e.g. 'forest, satchel here'."""
    sym = tile_at(view, pos)
    text = TERRAIN_NAMES.get(sym, OBSTACLES.get(sym, "unseen" if sym == UNSEEN else sym))
    item = item_at(view, pos)
    if item:
        text += f", {item['name']} here"
    return text


def own_players(view):
    """The viewing team's players (the view also lists enemies it can see)."""
    return [p for p in view["players"] if p["team"] == view["team"]]


def player_line(view, i, player, active, me=None):
    """'> 1 alice …': > marks the highlighted player, * the logged-in player."""
    pos = (player["x"], player["y"])
    marker = (">" if player["name"] == active else " ") + ("*" if player["name"] == me else " ")
    held = player["carrying"]
    held = f"{held['name']} (w{held['weight']})" if held else "-"
    ap = f"AP {player['ap']:2d}  " if view["ap_enabled"] else ""
    return f"{marker}{i + 1} {player['name']:6s} {str(pos):9s} {ap}carrying: {held:12s} {describe(view, pos)}"


def status_line(view):
    """Bottom line: day, relics, AP cap, vision, deliveries."""
    ap = f"AP cap {view['ap_cap']}" if view["ap_enabled"] else "AP off"
    relics = view["relics"]
    won = f"  TEAM {relics['winner'].upper()} WON!" if relics["winner"] else ""
    line = (
        f"Day {view['day']}  Relics {relics['delivered']}/{relics['to_win']}{won}  "
        f"{ap}  Vision {view['vision_radius']}"
    )
    if view["delivered"]:
        counts = {}
        for name in view["delivered"]:
            counts[name] = counts.get(name, 0) + 1
        delivered = ", ".join(n if c == 1 else f"{c}x {n}" for n, c in counts.items())
        crossable = ", ".join(o + "s" for o in view["can_cross"]) or "-"
        line += f"  Delivered: {delivered}.  Can cross: {crossable}."
    return line


# --- curses ------------------------------------------------------------------


def play(backend, team=DEFAULT_TEAM, me=None):
    """Run the UI for one team until the player quits."""
    if hasattr(curses, "set_escdelay"):
        curses.set_escdelay(25)
    try:
        curses.wrapper(run, Session(backend, team, me))
    except KeyboardInterrupt:
        pass


def run(scr, session):
    curses.curs_set(0)
    setup_colors()
    scr.timeout(POLL_MS)
    redraw = True
    while True:
        if redraw:
            draw(scr, session)
        key = scr.getch()
        if key == -1:  # no key pressed: look for changes from other clients
            redraw = session.poll()
            continue
        redraw = True
        if key == CTRL_C:
            return
        if session.overlay is not None:  # any key closes the news
            session.overlay = None
            continue
        if key in (TAB, curses.KEY_BTAB):
            session.switch(-1 if key == curses.KEY_BTAB else 1)
            continue
        if key == curses.KEY_RESIZE:
            continue
        ch = chr(key) if 0 <= key < 256 else ""
        if ch == ":":
            session.count = ""
            line = read_command(scr, session)
            if line is None:
                session.message = ""
            elif is_quit(line):
                return
            elif is_news(line):
                session.show_news()
            else:
                session.command(line)
        else:
            session.press(ch)


def news_summary(news, me):
    """One line about what the player missed; None if nothing. The count and the :news hint
    come first, because the message line cuts long text off at the screen's edge."""
    count = news["total"]
    if not count:
        return None
    head = f"While you were away ({count} update{'s' if count != 1 else ''}, :news)"
    if news["for_you"]:
        return f"{head}: {news['for_you'][-1]['message']}"
    latest = news["events"][-1]["message"] if news["events"] else ""
    return f"{head}. Latest: {latest}"


def news_lines(news):
    """The :news list: events about you (marked *), then the rest, oldest first."""
    if not news["total"]:
        return []
    about = {e["version"] for e in news["for_you"]}
    lines = [f"While you were away ({news['total']} update{'s' if news['total'] != 1 else ''}):", ""]
    hidden = news["total"] - len(news["events"])
    if hidden > 0:
        lines.append(f"  ... {hidden} older update{'s' if hidden != 1 else ''} not shown")
    for event in news["events"]:
        who = f"[{event['player']}] " if event["player"] else ""
        lines.append(f"{'*' if event['version'] in about else ' '} {who}{event['message']}")
    lines += ["", "Press any key to go back to the map."]
    return lines


def is_news(line):
    return line.strip().lower() in NEWS_COMMANDS


def is_quit(line):
    """True for vim's quit commands (:q, :q!, :wq, :x, :quit). The game is saved already."""
    return line.strip() in QUIT_COMMANDS


def read_command(scr, session):
    """Vim-style command line. Returns the typed text, or None if cancelled.

    Other clients' changes keep redrawing the map while the player types.
    """
    typed = ""
    while True:
        draw(scr, session, prompt=typed)
        try:
            key = scr.get_wch()
        except curses.error:  # timeout: no key pressed
            session.poll()
            continue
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
        C_ENEMY: (curses.COLOR_WHITE, curses.COLOR_RED),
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


def viewport(view, active, rows, cols):
    """The top-left tile (x0, y0) of a rows x cols window onto the map: centred on the
    active player, but never past the map's edges."""
    me = next((p for p in view["players"] if p["name"] == active), None)
    px, py = (me["x"], me["y"]) if me else (view["base"]["x"], view["base"]["y"])

    def start(centre, shown, total):
        return max(0, min(centre - shown // 2, total - shown))

    return start(px, cols, view["width"]), start(py, rows, view["height"])


def draw(scr, session, prompt=None):
    view, active = session.view, session.active
    map_w, map_h = view["width"], view["height"]
    scr.erase()
    own = own_players(view)
    label_w = max(2, len(str(map_h - 1)))  # row numbers
    left = label_w + 2  # the map's first column on screen
    chrome_h = 7 + len(own)  # column numbers, player lines, message and help
    need_h = min(map_h, MIN_VIEW_ROWS) + chrome_h
    need_w = left + 2 * min(map_w, MIN_VIEW_COLS)
    h, w = scr.getmaxyx()
    if h < need_h or w < need_w:
        scr.addstr(0, 0, f"Make the terminal at least {need_w}x{need_h} (now {w}x{h})."[: max(w - 1, 1)])
        scr.refresh()
        return
    rows, cols = min(map_h, h - chrome_h), min(map_w, (w - left) // 2)
    x0, y0 = viewport(view, active, rows, cols)

    header = " ".join(str(x % 10) for x in range(x0, x0 + cols))
    scr.addstr(0, left, header[: max(w - left - 1, 0)], curses.A_DIM)
    names = [p["name"] for p in own]
    occupants = {}  # tile -> own player indexes; enemies as None
    for p in view["players"]:
        index = names.index(p["name"]) if p["name"] in names else None
        occupants.setdefault((p["x"], p["y"]), []).append(index)
    items = {(i["x"], i["y"]): ITEM_TYPES[i["name"]][0] for i in view["items"]}

    for y in range(y0, y0 + rows):
        screen_y = y - y0 + 1
        scr.addstr(screen_y, 0, f"{y:{label_w}d}", curses.A_DIM)
        for x in range(x0, x0 + cols):
            col = left + (x - x0) * 2
            here = occupants.get((x, y))
            if here:
                mine = [i for i in here if i is not None]
                if not mine:
                    label, pid = "x", C_ENEMY  # only players of the other team
                else:
                    label = str(mine[0] + 1) if len(here) == 1 else "@"
                    pid = C_ACTIVE if names.index(active) in mine else C_PLAYER
                attr = curses.color_pair(pid) if curses.has_colors() else curses.A_REVERSE
                scr.addstr(screen_y, col, label, attr | curses.A_BOLD)
            else:
                sym = items.get((x, y), view["terrain"][y][x])
                if sym != UNSEEN:
                    scr.addstr(screen_y, col, sym, tile_attr(sym))

    row = rows + 2
    for i, p in enumerate(own):
        attr = curses.A_BOLD if p["name"] == active else 0
        scr.addstr(row + i, 0, player_line(view, i, p, active, session.me)[: w - 1], attr)
    row += len(names) + 1
    if prompt is not None:
        scr.addstr(row, 0, (":" + prompt)[: w - 1])
        curses.curs_set(1)
    else:
        scr.addstr(row, 0, session.message[: w - 1])
        curses.curs_set(0)
    scr.addstr(row + 1, 0, HELP[: w - 1], curses.A_DIM)
    legend = ". plains  f/h rough  ~ # : obstacles  A/B bases  r p b R * items  x enemy"
    if (rows, cols) != (map_h, map_w):
        legend = f"map {map_w}x{map_h}, scrolls with you  " + legend
    scr.addstr(row + 2, 0, legend[: w - 1], curses.A_DIM)
    scr.addstr(row + 3, 0, status_line(view)[: w - 1])
    if session.overlay is not None:
        draw_overlay(scr, session.overlay, h, w)
    if prompt is not None:
        scr.move(row, min(len(prompt) + 1, w - 1))
    scr.refresh()


def draw_overlay(scr, lines, h, w):
    """A box of text over the map; the newest lines win when it doesn't all fit."""
    width = min(w - 4, max(len(line) for line in lines) + 4)
    room = h - 4
    shown = lines if len(lines) <= room else [lines[0], "  ..."] + lines[-(room - 2) :]
    top = 1
    for i, line in enumerate(
        ["-" * width] + [f"| {line[: width - 4]:<{width - 4}} |" for line in shown] + ["-" * width]
    ):
        scr.addstr(top + i, 2, line[: w - 3], curses.A_REVERSE if i == 0 or i == len(shown) + 1 else 0)
