"""Shared test helpers: the sample map and fresh games built from it."""

from pathlib import Path

from game import Game
from mapfile import load_map
from rules import make_item

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_MAP = ROOT / "sample-map.txt"

GRID, MAP_ITEMS = load_map(SAMPLE_MAP)

# Handy spots on the sample map.
ROPE = (3, 2)
PICKAXE = (20, 1)
BRIDGE_KIT = (2, 17)
SATCHEL = (6, 5)
LENS = (9, 10)
BOOTS = (18, 2)
RELIC = (10, 1)
FOREST = (2, 4)
PLAINS = (7, 5)


def new_game(ap_enabled=True, **positions):
    """A fresh game on the sample map; keyword args place players, e.g. alice=(3, 2)."""
    game = Game.new(GRID, MAP_ITEMS, ap_enabled=ap_enabled)
    for name, pos in positions.items():
        game.players[name] = pos
    return game


def give(game, player, name):
    """Put an item of the given kind in a player's hands."""
    game.carrying[player] = make_item(name)
    return game.carrying[player]


def snapshot(game):
    """A copy of everything an action could change, to check refusals change nothing."""
    return (dict(game.players), set(game.seen), dict(game.items), dict(game.carrying),
            list(game.delivered), set(game.unlocked), dict(game.ap), game.day)
