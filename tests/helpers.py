"""Shared test helpers: the sample map and fresh games built from it."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from friendslop.game import Game
from friendslop.mapfile import SAMPLE_MAP_FILE, load_map
from friendslop.rules import make_item

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_MAP = SAMPLE_MAP_FILE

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
    """A fresh game on the sample map (teams of four); keyword args place players, e.g. alice=(3, 2)."""
    game = Game.new(GRID, MAP_ITEMS, ap_enabled=ap_enabled)
    for name, pos in positions.items():
        game.players[name] = pos
    return game


def give(game, player, name):
    """Put an item of the given kind in a player's hands."""
    game.carrying[player] = make_item(name)
    return game.carrying[player]


class FakeClock:
    """A clock for GameService(clock=...) that only moves when told to."""

    def __init__(self, start=datetime(2026, 12, 7, 9, 0, tzinfo=UTC)):
        self.time = start

    def __call__(self):
        return self.time

    def advance(self, **kwargs):
        self.time += timedelta(**kwargs)


def snapshot(game):
    """A copy of everything an action could change, to check refusals change nothing."""
    teams = {t: (set(s.seen), set(s.unlocked), list(s.delivered)) for t, s in game.teams.items()}
    return (
        dict(game.players),
        teams,
        dict(game.items),
        dict(game.carrying),
        dict(game.ap),
        game.day,
        game.winner,
    )


def service_with_logins(db_path, **kwargs):
    """A GameService on a new sample game in which every player has a login secret.

    Returns (service, {player: secret}, admin_secret). Secrets are set while the
    game is closed, as friendslop-admin does, then the game is opened again.
    """
    from friendslop import auth
    from friendslop.service import GameService

    service = GameService(db_path, GRID, MAP_ITEMS, **kwargs)
    secrets = {p: auth.new_player_secret() for p in service.game.players}
    for player, secret in secrets.items():
        service.store.set_secret(player, auth.digest(secret))
    admin_secret = auth.new_admin_secret()
    service.store.set_admin_hash(auth.digest(admin_secret))
    service.close()
    return GameService(db_path, GRID, MAP_ITEMS, **kwargs), secrets, admin_secret
