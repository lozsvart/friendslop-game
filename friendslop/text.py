"""Turning game results and refusals into messages for players."""

from . import game as g
from .rules import OBSTACLES, RELICS_TO_WIN, TERRAIN_NAMES


def message(result):
    """The message for an action result, or for an ActionRefused error."""
    if isinstance(result, g.ActionRefused):
        return refusal(result)
    fn = _RESULTS.get(type(result))
    if fn is None:
        raise TypeError(f"no message for {type(result).__name__}")
    return fn(result)


def describe(game, pos):
    """What's at a tile, e.g. 'forest, satchel here'."""
    sym = game.grid[pos[1]][pos[0]]
    text = TERRAIN_NAMES.get(sym, sym)
    if pos in game.items:
        text += f", {game.items[pos]['name']} here"
    return text


def ap_note(cost, ap_left):
    """' (-3 AP, 12 left)' after an action, or '' when it was free or AP is off."""
    return f" (-{cost} AP, {ap_left} left)" if cost else ""


def _tiles(n):
    return f"{n} tile{'' if n == 1 else 's'}"


# --- results ---------------------------------------------------------------


def _moved(r):
    text = f"{r.player} moved to {r.to}{ap_note(r.cost, r.ap_left)}."
    if r.item_here:
        text += f" There is a {r.item_here['name']} here (:pick)."
    if r.delivery:
        text += " " + delivery(r.delivery)
    return text


def _picked(r):
    return f"{r.player} picked up the {r.item['name']}{ap_note(r.cost, r.ap_left)}."


def _dropped(r):
    return f"{r.player} dropped the {r.item['name']} at {r.pos}{ap_note(r.cost, r.ap_left)}."


def _thrown(r):
    note = ap_note(r.cost, r.ap_left)
    if r.target == g.BASE and r.delivery:
        base = r.delivery.team.upper()
        return (
            f"{r.player} threw the {r.item['name']} {_tiles(r.distance)} onto base {base}{note}. "
            + delivery(r.delivery)
        )
    text = f"{r.player} threw the {r.item['name']} {_tiles(r.distance)} to {r.target}, who caught it{note}."
    if r.delivery:
        text += " " + delivery(r.delivery)
    return text


def _day_started(r):
    begins = f"Day {r.day} begins" + (f" ({r.days} days have passed)" if r.days > 1 else "") + "."
    if not r.ap_enabled:
        return f"{begins} (AP is switched off.)"
    return f"{begins} Everyone gets +{r.gain} AP, up to their team's cap."


_RESULTS = {
    g.Moved: _moved,
    g.Picked: _picked,
    g.Dropped: _dropped,
    g.Thrown: _thrown,
    g.DayStarted: _day_started,
}


def delivery(d):
    name = d.item["name"]
    verb = "are" if name.endswith("s") else "is"
    text = f"The {name} {verb} delivered to base {d.team.upper()}! "
    e = d.effect
    if isinstance(e, g.Unlocked):
        return text + f"The team can now cross {OBSTACLES[e.obstacle]}s."
    if isinstance(e, g.VisionUp):
        return text + f"Vision radius is now {e.radius}."
    if isinstance(e, g.ApCapUp):
        return text + f"AP cap is now {e.cap}."
    if isinstance(e, g.RelicCounted):
        if e.won_now:
            return text + f"That's {e.count} relics: TEAM {d.team.upper()} WINS on day {e.day}!"
        if e.winner:
            return text + f"Relics delivered: {e.count} (team {e.winner.upper()} has already won)."
        return text + f"Relics delivered: {e.count}/{RELICS_TO_WIN}."
    return text + "It has no effect yet."


# --- refusals --------------------------------------------------------------

_ACTION_WORDS = {"pick": "pick up", "drop": "drop", "throw": "throw"}


def refusal(e):
    if isinstance(e, g.Blocked):
        if e.reason == "edge":
            why = "edge of the map"
        elif e.reason == "obstacle":
            name = OBSTACLES.get(e.obstacle or "", "obstacle")
            why = f"{name} at ({e.target[0]},{e.target[1]})"
        else:
            why = "can't squeeze diagonally between two obstacles"
        return f"{e.player} can't move: {why}."
    if isinstance(e, g.NotEnoughAp):
        action = f"move to {e.target}" if e.action == "move" else _ACTION_WORDS[e.action]
        return f"{e.player} needs {e.cost} AP to {action} but has {e.have}."
    if isinstance(e, g.NothingHere):
        return f"{e.player}: there is nothing to pick up here."
    if isinstance(e, g.AlreadyCarrying):
        return f"{e.player} is already carrying a {e.item['name']}. One item at a time."
    if isinstance(e, g.NotCarrying):
        return f"{e.player} isn't carrying anything" + (" to throw." if e.action == "throw" else ".")
    if isinstance(e, g.TileOccupied):
        return f"There is already a {e.item['name']} here. Only one item per tile."
    if isinstance(e, g.OutOfRange):
        who = f"Base {e.team.upper()}" if e.target == g.BASE else e.target
        return (
            f"{who} is {e.distance} tiles away; a {e.item['name']} "
            f"(weight {e.item['weight']}) only flies {e.reach}."
        )
    if isinstance(e, g.CatcherBusy):
        return f"The throw fails: {e.target} is already carrying a {e.item['name']}."
    if isinstance(e, g.SelfThrow):
        return f"{e.player} can't throw to themselves."
    if isinstance(e, g.NotTeammate):
        return f"{e.player} can only throw to teammates, and {e.target} is on the other team."
    if isinstance(e, g.UnknownPlayer):
        return f"No player called '{e.name}'."
    return str(e)
