"""Read-only views of the game for one team, as JSON-ready data. No Flask here."""

from .rules import BASE_A, OBSTACLES, RELICS_TO_WIN, SIZE

UNSEEN = "?"
TEAMS_IN_GAME = {"a"}
ALL_TEAMS = {"a", "b"}


class UnknownTeam(Exception):
    def __init__(self, team):
        self.team = team
        super().__init__(f"unknown team '{team}'")


class TeamNotInGame(Exception):
    def __init__(self, team):
        self.team = team
        super().__init__(f"team {team.upper()} isn't in the game yet")


def check_team(team):
    """Normalise a team id ('A' -> 'a'); raise if it isn't playable."""
    team = team.lower()
    if team not in ALL_TEAMS:
        raise UnknownTeam(team)
    if team not in TEAMS_IN_GAME:
        raise TeamNotInGame(team)
    return team


def team_map(game, team):
    """The map as a team sees it: terrain and items only on tiles the team has seen."""
    team = check_team(team)
    terrain = [
        "".join(game.grid[y][x] if (x, y) in game.seen else UNSEEN for x in range(SIZE)) for y in range(SIZE)
    ]
    items = [
        {"x": x, "y": y, "name": item["name"], "weight": item["weight"]}
        for (x, y), item in sorted(game.items.items(), key=lambda kv: (kv[0][1], kv[0][0]))
        if (x, y) in game.seen
    ]
    players = []
    for name, (x, y) in game.players.items():
        held = game.carrying.get(name)
        players.append(
            {
                "name": name,
                "x": x,
                "y": y,
                "ap": game.ap[name],
                "carrying": {"name": held["name"], "weight": held["weight"]} if held else None,
            }
        )
    return {
        "team": team,
        "day": game.day,
        "size": SIZE,
        "base": {"x": BASE_A[0], "y": BASE_A[1]},
        "terrain": terrain,
        "items": items,
        "players": players,
        "can_cross": [OBSTACLES[o] for o in sorted(game.unlocked)],
        "delivered": list(game.delivered),
        "relics": {"delivered": game.relics_delivered, "to_win": RELICS_TO_WIN, "won": game.won},
        "vision_radius": game.vision_radius,
        "ap_cap": game.ap_cap,
    }
