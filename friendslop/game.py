"""Core game state and actions.

No file access and no text for players: actions change the state and return a
result object describing what happened, or raise an ActionRefused subclass
(leaving the state untouched) when the action isn't allowed. text.py turns
both into messages.

Two teams play on one map. Each team has its own base, fog of war, unlocked
obstacles and delivered items (TeamState); players belong to one team.
"""

from dataclasses import dataclass, field
from datetime import datetime

from .rules import (
    AP_CAP,
    AP_PER_DAY,
    DELIVERY_UNLOCKS,
    DIRECTIONS,
    DROP_COST,
    PICK_COST,
    RELICS_TO_WIN,
    ROSTER,
    SATCHEL_AP_BONUS,
    THROW_COST,
    VISION_RADIUS,
    day_starts_between,
    find_bases,
    king_distance,
    make_item,
    move_cost,
    reveal,
    throw_range,
    try_step,
)

Pos = tuple[int, int]
BASE = "base"  # throw target meaning the thrower's own base


# --- delivery effects ------------------------------------------------------


@dataclass
class Unlocked:
    obstacle: str  # obstacle symbol the team can now cross


@dataclass
class VisionUp:
    radius: int


@dataclass
class ApCapUp:
    cap: int


@dataclass
class RelicCounted:
    count: int  # relics this team has delivered
    day: int
    won_now: bool  # this relic made the team the winner
    winner: str | None  # the winning team after this delivery (maybe an earlier winner)


@dataclass
class NoEffect:
    pass


Effect = Unlocked | VisionUp | ApCapUp | RelicCounted | NoEffect


@dataclass
class Delivered:
    item: dict
    effect: Effect
    team: str  # whose base it arrived at


# --- results ---------------------------------------------------------------
# cost is the AP charged (0 when AP is off); ap_left is what the player has after.


@dataclass
class Moved:
    player: str
    to: Pos
    cost: int
    ap_left: int
    item_here: dict | None = None
    delivery: Delivered | None = None


@dataclass
class Picked:
    player: str
    item: dict
    cost: int
    ap_left: int


@dataclass
class Dropped:
    player: str
    item: dict
    pos: Pos
    cost: int
    ap_left: int


@dataclass
class Thrown:
    player: str
    item: dict
    distance: int
    target: str  # a player name, or BASE
    cost: int
    ap_left: int
    delivery: Delivered | None = None


@dataclass
class DayStarted:
    day: int  # the new day number
    days: int  # how many days started at once (more than 1 after a quiet spell)
    gain: int  # AP each player got (before the cap)
    ap: dict[str, int]
    ap_enabled: bool


# --- refusals --------------------------------------------------------------


class ActionRefused(Exception):
    """An action that isn't allowed. The game state is unchanged."""

    def __init__(self, **fields):
        self.__dict__.update(fields)
        super().__init__(", ".join(f"{k}={v!r}" for k, v in fields.items()))


# Each subclass declares the fields it is raised with, e.g. Blocked(player=..., reason=...).


class Blocked(ActionRefused):
    player: str
    reason: str  # rules.EDGE / OBSTACLE / SQUEEZE
    target: Pos  # the tile the player tried to step onto
    obstacle: str | None  # obstacle symbol, for OBSTACLE


class NotEnoughAp(ActionRefused):
    player: str
    cost: int
    have: int
    action: str  # 'move' / 'pick' / 'drop' / 'throw'
    target: Pos | None  # the tile, for a move


class NothingHere(ActionRefused):
    player: str


class AlreadyCarrying(ActionRefused):
    player: str
    item: dict


class NotCarrying(ActionRefused):
    player: str
    action: str  # 'drop' / 'throw'


class TileOccupied(ActionRefused):
    player: str
    item: dict  # the one already on the tile


class OutOfRange(ActionRefused):
    player: str
    item: dict
    distance: int
    reach: int
    target: str  # player name or BASE
    team: str  # the thrower's team (whose base BASE means)


class CatcherBusy(ActionRefused):
    player: str
    target: str
    item: dict  # what the target already carries


class SelfThrow(ActionRefused):
    player: str


class NotTeammate(ActionRefused):
    player: str
    target: str


class UnknownPlayer(ActionRefused):
    name: str


# --- the game --------------------------------------------------------------


@dataclass
class TeamState:
    """What one team has: its base, what it has seen, unlocked and delivered."""

    base: Pos
    seen: set[Pos] = field(default_factory=set)
    unlocked: set[str] = field(default_factory=set)  # obstacle symbols the team can cross
    delivered: list[str] = field(default_factory=list)  # names of items delivered to the base

    @property
    def relics_delivered(self):
        return self.delivered.count("relic")

    @property
    def vision_radius(self):
        return VISION_RADIUS + self.delivered.count("vision lens")

    @property
    def ap_cap(self):
        return AP_CAP + SATCHEL_AP_BONUS * self.delivered.count("satchel")


@dataclass
class Game:
    grid: list  # rows of terrain, all the same length (any width and height)
    players: dict[str, Pos]
    team_of: dict[str, str]  # player -> team id
    teams: dict[str, TeamState]
    items: dict[Pos, dict]  # items lying on the map; one per tile
    carrying: dict[str, dict | None]
    ap: dict[str, int] = field(default_factory=dict)
    day: int = 1
    winner: str | None = None  # the first team to deliver RELICS_TO_WIN relics
    ap_updated_at: datetime | None = None  # last time daily AP resets were counted
    ap_enabled: bool = True  # a setting for this run, not part of the saved game

    @classmethod
    def new(cls, grid, map_items, ap_enabled=True, roster=ROSTER, now=None):
        """A fresh game: every player at their team's base with 20 AP, all items in place."""
        bases = find_bases(grid)
        teams = {team: TeamState(base=bases[team]) for team in roster}
        for state in teams.values():
            reveal(grid, state.seen, state.base)
        players = {p: bases[team] for team, names in roster.items() for p in names}
        return cls(
            grid=grid,
            players=players,
            team_of={p: team for team, names in roster.items() for p in names},
            teams=teams,
            items={pos: make_item(name, i) for i, (pos, name) in enumerate(sorted(map_items.items()), 1)},
            carrying={p: None for p in players},
            ap={p: AP_PER_DAY for p in players},
            ap_updated_at=now,
            ap_enabled=ap_enabled,
        )

    # --- queries -----------------------------------------------------------

    def team(self, player) -> TeamState:
        return self.teams[self.team_of[player]]

    def members(self, team):
        """The team's players, in roster order."""
        return [p for p in self.players if self.team_of[p] == team]

    # --- time --------------------------------------------------------------

    def refresh_ap(self, now: datetime):
        """Apply the daily resets (06:00 Budapest) that happened since the last call.

        Returns a DayStarted result if at least one day started, else None. The
        first call on a game that has never been refreshed only starts the clock.
        """
        last = self.ap_updated_at
        if last is None:
            self.ap_updated_at = now
            return None
        if now <= last:
            return None
        self.ap_updated_at = now
        days = day_starts_between(last, now)
        return self._start_days(days) if days else None

    def end_day(self):
        """Start the next day straight away (an admin/debug shortcut for the 06:00 reset)."""
        return self._start_days(1)

    # --- actions -----------------------------------------------------------

    def move(self, player, direction):
        """Move one step in a named direction (see rules.DIRECTIONS)."""
        self._check_player(player)
        team = self.team(player)
        here = self.players[player]
        delta = DIRECTIONS[direction]
        to, reason = try_step(self.grid, here, delta, team.unlocked)
        if reason:
            target = (here[0] + delta[0], here[1] + delta[1])
            obstacle = self.grid[target[1]][target[0]] if reason == "obstacle" else None
            raise Blocked(player=player, reason=reason, target=target, obstacle=obstacle)
        cost = self._charge(player, move_cost(self.grid, to, self.carrying[player]), "move", to)
        self.players[player] = to
        reveal(self.grid, team.seen, to, team.vision_radius)
        return Moved(
            player,
            to,
            cost,
            self.ap[player],
            item_here=self.items.get(to),
            delivery=self._deliver_if_home(player),
        )

    def pick(self, player):
        self._check_player(player)
        pos = self.players[player]
        if pos not in self.items:
            raise NothingHere(player=player)
        if self.carrying[player]:
            raise AlreadyCarrying(player=player, item=self.carrying[player])
        cost = self._charge(player, PICK_COST, "pick")
        item = self.items.pop(pos)
        self.carrying[player] = item
        return Picked(player, item, cost, self.ap[player])

    def drop(self, player):
        self._check_player(player)
        pos = self.players[player]
        held = self.carrying[player]
        if not held:
            raise NotCarrying(player=player, action="drop")
        if pos in self.items:
            raise TileOccupied(player=player, item=self.items[pos])
        cost = self._charge(player, DROP_COST, "drop")
        self.items[pos] = held
        self.carrying[player] = None
        return Dropped(player, held, pos, cost, self.ap[player])

    def throw(self, player, target):
        """Throw the carried item to a teammate, or onto the own base with target=BASE."""
        self._check_player(player)
        held = self.carrying[player]
        if not held:
            raise NotCarrying(player=player, action="throw")
        if target == BASE:
            return self._throw_to_base(player, held)
        self._check_player(target)
        if target == player:
            raise SelfThrow(player=player)
        if self.team_of[target] != self.team_of[player]:
            raise NotTeammate(player=player, target=target)
        dist = king_distance(self.players[player], self.players[target])
        reach = throw_range(held)
        if dist > reach:
            raise OutOfRange(
                player=player, item=held, distance=dist, reach=reach, target=target, team=self.team_of[player]
            )
        if self.carrying[target]:
            raise CatcherBusy(player=player, target=target, item=self.carrying[target])
        cost = self._charge(player, THROW_COST, "throw")
        self.carrying[target] = held
        self.carrying[player] = None
        return Thrown(
            player, held, dist, target, cost, self.ap[player], delivery=self._deliver_if_home(target)
        )  # catcher standing on their base

    # --- internals ---------------------------------------------------------

    def _check_player(self, name):
        if name not in self.players:
            raise UnknownPlayer(name=name)

    def _start_days(self, days):
        self.day += days
        gain = AP_PER_DAY * days
        if self.ap_enabled:
            for p in self.ap:
                self.ap[p] = min(self.team(p).ap_cap, self.ap[p] + gain)
        return DayStarted(self.day, days, gain, dict(self.ap), self.ap_enabled)

    def _charge(self, player, cost, action, target=None):
        """Take cost AP from player and return what was charged (0 when AP is off)."""
        if not self.ap_enabled or cost == 0:
            return 0
        if self.ap[player] < cost:
            raise NotEnoughAp(player=player, cost=cost, have=self.ap[player], action=action, target=target)
        self.ap[player] -= cost
        return cost

    def _throw_to_base(self, player, held):
        team = self.team_of[player]
        dist = king_distance(self.players[player], self.teams[team].base)
        reach = throw_range(held)
        if dist > reach:
            raise OutOfRange(player=player, item=held, distance=dist, reach=reach, target=BASE, team=team)
        cost = self._charge(player, THROW_COST, "throw")
        self.carrying[player] = None
        return Thrown(player, held, dist, BASE, cost, self.ap[player], delivery=self._deliver(team, held))

    def _deliver_if_home(self, player):
        team = self.team_of[player]
        held = self.carrying[player]
        if self.players[player] != self.teams[team].base or not held:
            return None
        self.carrying[player] = None
        return self._deliver(team, held)

    def _deliver(self, team_id, item):
        """Record an item arriving at a team's base and apply its effect for that team."""
        team = self.teams[team_id]
        name = item["name"]
        team.delivered.append(name)
        effect: Effect
        if name in DELIVERY_UNLOCKS:
            team.unlocked.add(DELIVERY_UNLOCKS[name])
            effect = Unlocked(DELIVERY_UNLOCKS[name])
        elif name == "vision lens":
            for p in self.members(team_id):
                reveal(self.grid, team.seen, self.players[p], team.vision_radius)
            effect = VisionUp(team.vision_radius)
        elif name == "satchel":
            effect = ApCapUp(team.ap_cap)
        elif name == "relic":
            won_now = self.winner is None and team.relics_delivered >= RELICS_TO_WIN
            if won_now:
                self.winner = team_id
            effect = RelicCounted(team.relics_delivered, self.day, won_now=won_now, winner=self.winner)
        else:
            effect = NoEffect()
        return Delivered(item, effect, team_id)
