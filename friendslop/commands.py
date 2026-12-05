"""The ':' command line: parsing typed commands and running them on a Game.

:pick           pick up the item on the character's tile
:drop           drop the carried item
:throw [who]    throw to a teammate by name or number (their place in the team)
:throw base     throw onto your team's base
:turn           start the next day now (admin/debug: days normally start at 06:00 Budapest)
"""

from .game import BASE


class CommandError(Exception):
    """The typed line isn't a valid command. str(error) is the message to show."""


def run_command(game, player, line):
    """Run a typed command for player.

    Returns the action's result, or None for an empty line. Raises CommandError
    for a bad command, or the game's ActionRefused when the action isn't allowed.
    """
    words = line.split()
    if not words:
        return None
    fn = COMMANDS.get(words[0].lower())
    if fn is None:
        raise CommandError(f"Not a command: {words[0]}  (commands: {', '.join(COMMANDS)})")
    return fn(game, player, words[1:])


def _pick(game, player, args):
    return game.pick(player)


def _drop(game, player, args):
    return game.drop(player)


def _throw(game, player, args):
    if game.carrying.get(player) is None:
        # Having nothing to throw is reported before any problem with the target.
        return game.throw(player, BASE)
    if args and args[0].lower() == "base":
        return game.throw(player, BASE)
    return game.throw(player, find_teammate(game, player, args))


def _turn(game, player, args):
    return game.end_day()


COMMANDS = {"pick": _pick, "drop": _drop, "throw": _throw, "turn": _turn}


def find_teammate(game, player, args):
    """Resolve the throw target: a name, a number (position in the team), or nothing
    when the player has only one teammate."""
    team = game.members(game.team_of[player])
    others = [n for n in team if n != player]
    if not args:
        if len(others) == 1:
            return others[0]
        raise CommandError(f"Throw to whom? :throw <{'|'.join(others)}|base>")
    who = args[0].lower()
    if who.isdigit() and 1 <= int(who) <= len(team):
        who = team[int(who) - 1]
    if who not in game.players:
        raise CommandError(f"No player called '{args[0]}'. Teammates: {', '.join(others)}")
    return who  # the game refuses yourself (SelfThrow) and the other team (NotTeammate)
