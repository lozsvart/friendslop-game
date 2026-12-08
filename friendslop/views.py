"""Read-only views of the game for one team, as JSON-ready data. No Flask here."""

from .rules import OBSTACLES, RELICS_TO_WIN, height, width

UNSEEN = "?"


class UnknownTeam(Exception):
    def __init__(self, team):
        self.team = team
        super().__init__(f"unknown team '{team}'")


def check_team(game, team):
    """Normalise a team id ('A' -> 'a'); raise UnknownTeam if the game has no such team."""
    team = team.lower()
    if team not in game.teams:
        raise UnknownTeam(team)
    return team


def team_map(game, team):
    """The map as a team sees it.

    Terrain and items only on tiles the team has seen. The team's own players
    are always listed with their AP; players of the other team only when they
    stand on a tile the team can see, and without their AP.
    """
    team = check_team(game, team)
    state = game.teams[team]
    seen = state.seen
    terrain = [
        "".join(sym if (x, y) in seen else UNSEEN for x, sym in enumerate(row))
        for y, row in enumerate(game.grid)
    ]
    items = [
        {"x": x, "y": y, "name": item["name"], "weight": item["weight"]}
        for (x, y), item in sorted(game.items.items(), key=lambda kv: (kv[0][1], kv[0][0]))
        if (x, y) in seen
    ]
    players = []
    for name, (x, y) in game.players.items():
        own = game.team_of[name] == team
        if not own and (x, y) not in seen:
            continue
        held = game.carrying.get(name)
        entry = {
            "name": name,
            "team": game.team_of[name],
            "x": x,
            "y": y,
            "carrying": {"name": held["name"], "weight": held["weight"]} if held else None,
        }
        if own:
            entry["ap"] = game.ap[name]
        players.append(entry)
    return {
        "team": team,
        "day": game.day,
        "width": width(game.grid),
        "height": height(game.grid),
        "base": {"x": state.base[0], "y": state.base[1]},
        "terrain": terrain,
        "items": items,
        "players": players,
        "can_cross": [OBSTACLES[o] for o in sorted(state.unlocked)],
        "delivered": list(state.delivered),
        "relics": {
            "delivered": state.relics_delivered,
            "to_win": RELICS_TO_WIN,
            "won": game.winner == team,
            "winner": game.winner,
        },
        "vision_radius": state.vision_radius,
        "ap_cap": state.ap_cap,
    }
