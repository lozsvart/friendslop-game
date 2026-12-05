"""Saving and loading a game as JSON. Older save formats still load."""

import json
import os

from .game import Game
from .rules import AP_PER_DAY, make_item


def to_dict(game):
    return {
        "players": {p: list(xy) for p, xy in game.players.items()},
        "seen": sorted(list(xy) for xy in game.seen),
        "items": [{"x": x, "y": y, **item} for (x, y), item in sorted(game.items.items())],
        "carrying": game.carrying,
        "delivered": game.delivered,
        "unlocked": sorted(game.unlocked),
        "ap": game.ap,
        "day": game.day,
    }


def from_dict(raw, grid, map_items, ap_enabled=True):
    """Build a Game from saved data. map_items fills gaps left by older saves."""
    players = {p: tuple(xy) for p, xy in raw["players"].items()}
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
        items[(entry["x"], entry["y"])] = make_item(entry["name"])
    carrying = {}
    for p in players:
        held = raw.get("carrying", {}).get(p)
        if isinstance(held, dict):
            held = held["name"]
        carrying[p] = make_item(held) if held else None  # older saves stored only the name
    saved_ap = raw.get("ap", {})  # saves from before AP existed start everyone at 20
    return Game(
        grid=grid,
        players=players,
        seen={tuple(xy) for xy in raw["seen"]},
        items=items,
        carrying=carrying,
        delivered=list(raw.get("delivered", [])),
        unlocked=set(raw.get("unlocked", [])),
        ap={p: saved_ap.get(p, AP_PER_DAY) for p in players},
        day=raw.get("day", 1),
        ap_enabled=ap_enabled,
    )


def save(game, path):
    """Write the save atomically, so a reader (e.g. server.py) never sees half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(to_dict(game)))
    os.replace(tmp, path)


def load(path, grid, map_items, ap_enabled=True):
    return from_dict(json.loads(path.read_text()), grid, map_items, ap_enabled)
