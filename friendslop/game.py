"""Core game state and actions.

No file access and no text for players: actions change the state and return a
result object describing what happened, or raise an ActionRefused subclass
(leaving the state untouched) when the action isn't allowed. text.py turns
both into messages.
"""

from dataclasses import dataclass, field

from .rules import (
    AP_CAP,
    AP_PER_DAY,
    BASE_A,
    DELIVERY_UNLOCKS,
    DIRECTIONS,
    DROP_COST,
    PICK_COST,
    PLAYERS,
    RELICS_TO_WIN,
    SATCHEL_AP_BONUS,
    THROW_COST,
    VISION_RADIUS,
    king_distance,
    make_item,
    move_cost,
    reveal,
    throw_range,
    try_step,
)

Pos = tuple[int, int]
BASE = "base"  # throw target meaning base A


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
    count: int
    day: int
    won_now: bool  # this relic was the winning one
    already_won: bool  # the team had won before this relic


@dataclass
class NoEffect:
    pass


Effect = Unlocked | VisionUp | ApCapUp | RelicCounted | NoEffect


@dataclass
class Delivered:
    item: dict
    effect: Effect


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
    day: int
    ap: dict[str, int]
    ap_cap: int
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


class CatcherBusy(ActionRefused):
    player: str
    target: str
    item: dict  # what the target already carries


class SelfThrow(ActionRefused):
    player: str


class UnknownPlayer(ActionRefused):
    name: str


# --- the game --------------------------------------------------------------


@dataclass
class Game:
    grid: list  # 25 strings of terrain
    players: dict[str, Pos]
    seen: set  # tiles team A has seen
    items: dict[Pos, dict]  # items lying on the map; one per tile
    carrying: dict[str, dict | None]
    delivered: list = field(default_factory=list)  # names of items delivered to base A
    unlocked: set = field(default_factory=set)  # obstacle symbols the team can cross
    ap: dict[str, int] = field(default_factory=dict)
    day: int = 1
    ap_enabled: bool = True  # a setting for this run, not part of the saved game

    @classmethod
    def new(cls, grid, map_items, ap_enabled=True, players=PLAYERS):
        """A fresh game: everyone at base A with 20 AP, all items in place."""
        seen: set[Pos] = set()
        reveal(seen, BASE_A)
        return cls(
            grid=grid,
            players={p: BASE_A for p in players},
            seen=seen,
            items={pos: make_item(name) for pos, name in map_items.items()},
            carrying={p: None for p in players},
            ap={p: AP_PER_DAY for p in players},
            ap_enabled=ap_enabled,
        )

    # derived values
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

    # --- actions -----------------------------------------------------------

    def move(self, player, direction):
        """Move one step in a named direction (see rules.DIRECTIONS)."""
        self._check_player(player)
        here = self.players[player]
        delta = DIRECTIONS[direction]
        to, reason = try_step(self.grid, here, delta, self.unlocked)
        if reason:
            target = (here[0] + delta[0], here[1] + delta[1])
            obstacle = self.grid[target[1]][target[0]] if reason == "obstacle" else None
            raise Blocked(player=player, reason=reason, target=target, obstacle=obstacle)
        cost = self._charge(player, move_cost(self.grid, to, self.carrying[player]), "move", to)
        self.players[player] = to
        reveal(self.seen, to, self.vision_radius)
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
        """Throw the carried item to a teammate, or onto base A with target=BASE."""
        self._check_player(player)
        held = self.carrying[player]
        if not held:
            raise NotCarrying(player=player, action="throw")
        if target == BASE:
            return self._throw_to_base(player, held)
        self._check_player(target)
        if target == player:
            raise SelfThrow(player=player)
        dist = king_distance(self.players[player], self.players[target])
        reach = throw_range(held)
        if dist > reach:
            raise OutOfRange(player=player, item=held, distance=dist, reach=reach, target=target)
        if self.carrying[target]:
            raise CatcherBusy(player=player, target=target, item=self.carrying[target])
        cost = self._charge(player, THROW_COST, "throw")
        self.carrying[target] = held
        self.carrying[player] = None
        return Thrown(
            player, held, dist, target, cost, self.ap[player], delivery=self._deliver_if_home(target)
        )  # catcher standing on the base

    def end_day(self):
        """Simulate the daily reset: every player gets AP_PER_DAY more, up to the cap."""
        self.day += 1
        if self.ap_enabled:
            for p in self.ap:
                self.ap[p] = min(self.ap_cap, self.ap[p] + AP_PER_DAY)
        return DayStarted(self.day, dict(self.ap), self.ap_cap, self.ap_enabled)

    # --- internals ---------------------------------------------------------

    def _check_player(self, name):
        if name not in self.players:
            raise UnknownPlayer(name=name)

    def _charge(self, player, cost, action, target=None):
        """Take cost AP from player and return what was charged (0 when AP is off)."""
        if not self.ap_enabled or cost == 0:
            return 0
        if self.ap[player] < cost:
            raise NotEnoughAp(player=player, cost=cost, have=self.ap[player], action=action, target=target)
        self.ap[player] -= cost
        return cost

    def _throw_to_base(self, player, held):
        dist = king_distance(self.players[player], BASE_A)
        reach = throw_range(held)
        if dist > reach:
            raise OutOfRange(player=player, item=held, distance=dist, reach=reach, target=BASE)
        cost = self._charge(player, THROW_COST, "throw")
        self.carrying[player] = None
        return Thrown(player, held, dist, BASE, cost, self.ap[player], delivery=self._deliver(held))

    def _deliver_if_home(self, player):
        held = self.carrying[player]
        if self.players[player] != BASE_A or not held:
            return None
        self.carrying[player] = None
        return self._deliver(held)

    def _deliver(self, item):
        """Record an item arriving at base A and apply its effect."""
        name = item["name"]
        already_won = self.won
        effect: Effect
        self.delivered.append(name)
        if name in DELIVERY_UNLOCKS:
            self.unlocked.add(DELIVERY_UNLOCKS[name])
            effect = Unlocked(DELIVERY_UNLOCKS[name])
        elif name == "vision lens":
            for pos in self.players.values():
                reveal(self.seen, pos, self.vision_radius)
            effect = VisionUp(self.vision_radius)
        elif name == "satchel":
            effect = ApCapUp(self.ap_cap)
        elif name == "relic":
            effect = RelicCounted(
                self.relics_delivered, self.day, won_now=self.won and not already_won, already_won=already_won
            )
        else:
            effect = NoEffect()
        return Delivered(item, effect)
