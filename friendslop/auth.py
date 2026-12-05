"""Secrets, tokens and who may do what.

- The admin gives each player a secret (friendslop-admin create-game prints them).
- A player trades their secret for a session token at POST /auth; every other
  request sends the token as `Authorization: Bearer <token>`.
- The admin secret is used directly as a bearer token for admin-only actions.

Secrets and tokens are long random strings, so a plain SHA-256 is enough to
store them safely: only the hashes are kept in the database.
"""

import hashlib
import hmac
import secrets
from dataclasses import dataclass

SECRET_BYTES = 18  # 24 characters of base64: far too many to guess


def new_secret(prefix):
    """A fresh random secret, e.g. 'ps_…' for a player or 'as_…' for the admin."""
    return f"{prefix}_{secrets.token_urlsafe(SECRET_BYTES)}"


def new_player_secret():
    return new_secret("ps")


def new_admin_secret():
    return new_secret("as")


def new_token():
    return new_secret("tk")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def same_digest(a, b):
    """Compare two digests without leaking timing information."""
    return a is not None and b is not None and hmac.compare_digest(a, b)


@dataclass(frozen=True)
class Identity:
    """Who a request comes from: a player (with their team) or the admin."""

    player: str | None = None
    team: str | None = None
    admin: bool = False

    def may_act_as(self, player):
        return self.admin or player == self.player

    def may_see_team(self, team):
        return self.admin or team == self.team


ADMIN = Identity(admin=True)


class NotAuthenticated(Exception):
    """No valid token or secret was given."""


class Forbidden(Exception):
    """The caller is known but isn't allowed to do this."""
