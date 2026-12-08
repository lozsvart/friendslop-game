"""Saving and loading a game as JSON. Older save formats still load.

Older saves come from the one-team prototype: their seen/unlocked/delivered
lists belong to team A, and roster players they don't mention start at their
team's base.
"""

import json
import os
from datetime import datetime

from .game import Game, TeamState
from .rules import AP_PER_DAY, RELICS_TO_WIN, ROSTER, find_bases, make_item, reveal


def to_dict(game):
    return {
        "players": {p: list(xy) for p, xy in game.players.items()},
        "teams": dict(game.team_of),
        "seen": {t: sorted(list(xy) for xy in s.seen) for t, s in game.teams.items()},
        "items": [{"x": x, "y": y, **item} for (x, y), item in sorted(game.items.items())],
        "carrying": game.carrying,
        "delivered": {t: list(s.delivered) for t, s in game.teams.items()},
        "unlocked": {t: sorted(s.unlocked) for t, s in game.teams.items()},
        "ap": game.ap,
        "day": game.day,
        "winner": game.winner,
        "ap_updated_at": game.ap_updated_at.isoformat() if game.ap_updated_at else None,
    }


def from_dict(raw, grid, map_items, ap_enabled=True, roster=ROSTER):
    """Build a Game from saved data. map_items and roster fill gaps left by older saves."""
    bases = find_bases(grid)
    roster_team = {p: team for team, names in roster.items() for p in names}
    players = {p: tuple(xy) for p, xy in raw["players"].items()}
    team_of = {p: raw.get("teams", {}).get(p) or roster_team.get(p, "a") for p in players}
    for p, team in roster_team.items():  # roster players the save doesn't know yet
        if p not in players:
            players[p] = bases[team]
            team_of[p] = team

    def per_team(key):
        """Saved per-team data; older saves had one list, which was team A's."""
        value = raw.get(key)
        if value is None:
            return {}
        return value if isinstance(value, dict) else {"a": value}

    seen, unlocked, delivered = per_team("seen"), per_team("unlocked"), per_team("delivered")
    teams = {}
    for team in sorted(set(team_of.values())):
        team_seen = {tuple(xy) for xy in seen.get(team, [])}
        if not team_seen:  # a team new to this save sees around its base, as in a new game
            reveal(grid, team_seen, bases[team])
        teams[team] = TeamState(
            base=bases[team],
            seen=team_seen,
            unlocked=set(unlocked.get(team, [])),
            delivered=list(delivered.get(team, [])),
        )

    entries = raw.get("items")
    if entries is None:  # save from before items existed: all items in place
        entries = [{"x": x, "y": y, "name": n} for (x, y), n in map_items.items()]
    items = {}
    for entry in entries:
        if isinstance(entry, list):  # older save: [x, y, symbol]; take the name from the map
            name = map_items.get(tuple(entry[:2]))
            if name is None:
                continue
            entry = {"x": entry[0], "y": entry[1], "name": name}
        items[(entry["x"], entry["y"])] = make_item(entry["name"], entry.get("id"))

    carrying = {}
    for p in players:
        held = raw.get("carrying", {}).get(p)
        if isinstance(held, dict):
            carrying[p] = make_item(held["name"], held.get("id"))
        else:  # older saves stored only the name
            carrying[p] = make_item(held) if held else None

    winner = raw.get("winner")
    if "winner" not in raw:  # older saves: the only team won once it had 4 relics
        winner = next((t for t, s in teams.items() if s.relics_delivered >= RELICS_TO_WIN), None)
    saved_ap = raw.get("ap", {})  # saves from before AP existed start everyone at 20
    updated = raw.get("ap_updated_at")
    return Game(
        grid=grid,
        players=players,
        team_of=team_of,
        teams=teams,
        items=items,
        carrying=carrying,
        ap={p: saved_ap.get(p, AP_PER_DAY) for p in players},
        day=raw.get("day", 1),
        winner=winner,
        ap_updated_at=datetime.fromisoformat(updated) if updated else None,
        ap_enabled=ap_enabled,
    )


def save(game, path):
    """Write the save atomically, so a reader (e.g. server.py) never sees half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(to_dict(game)))
    os.replace(tmp, path)


def load(path, grid, map_items, ap_enabled=True):
    return from_dict(json.loads(path.read_text()), grid, map_items, ap_enabled)
