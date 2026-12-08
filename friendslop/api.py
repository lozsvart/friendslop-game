"""The shapes of the REST API (/v1), as pydantic models.

Request models validate what clients send. Response models describe what the
server answers; they feed the OpenAPI spec (openapi.py), and the tests check
real responses against them so the documentation can't drift from the code.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .db import MAX_EVENTS_PER_READ

Direction = Literal["n", "ne", "e", "se", "s", "sw", "w", "nw"]
MAX_STEPS = 99


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt field is an error, not silently ignored


class AuthRequest(Request):
    secret: str = Field(min_length=1, max_length=200, description="the player's secret from the admin (ps_…)")


class MoveRequest(Request):
    steps: list[Direction] = Field(
        min_length=1, max_length=MAX_STEPS, description="directions, applied in order; case doesn't matter"
    )

    @field_validator("steps", mode="before")
    @classmethod
    def lowercase(cls, value):
        return [s.lower() if isinstance(s, str) else s for s in value] if isinstance(value, list) else value


class ThrowRequest(Request):
    target: str = Field(
        min_length=1,
        max_length=40,
        description="a teammate's name, their number in the team (1–4), or 'base'",
    )


class CommandRequest(Request):
    line: str = Field(max_length=200, description="a ':' command line without the colon, e.g. 'throw base'")


class NewsSeenRequest(Request):
    version: int = Field(ge=0, description="the version read up to: the 'version' of GET /v1/news")


class MapQuery(Request):
    team: str | None = Field(
        default=None, description="admin only (and required for the admin): which team's map"
    )


class EventsQuery(Request):
    since: int = Field(default=0, ge=0, description="return events after this version")
    limit: int = Field(default=100, ge=1, le=MAX_EVENTS_PER_READ, description="page size")
    team: str | None = Field(default=None, description="admin only: one team's events")


# --- responses -------------------------------------------------------------


class Error(BaseModel):
    ok: Literal[False] = False
    error: str = Field(description="what went wrong, in words")
    code: Literal[
        "bad_request",
        "unauthorized",
        "forbidden",
        "not_found",
        "method_not_allowed",
        "refused",
        "rate_limited",
        "internal_error",
    ]
    reason: str | None = Field(default=None, description="for refused actions: why, e.g. not_enough_ap")
    details: list[dict[str, Any]] | None = Field(default=None, description="for bad requests: each problem")


class AuthResult(BaseModel):
    token: str = Field(description="send as 'Authorization: Bearer <token>'")
    player: str
    team: str


class Me(BaseModel):
    player: str | None
    team: str | None
    admin: bool


class Point(BaseModel):
    x: int
    y: int


class Carried(BaseModel):
    name: str
    weight: int


class Item(Point):
    name: str
    weight: int


class Player(Point):
    name: str
    team: str
    carrying: Carried | None
    ap: int | None = Field(default=None, description="only for the viewer's own team")


class Relics(BaseModel):
    delivered: int
    to_win: int
    won: bool = Field(description="this team has won")
    winner: str | None = Field(description="the team that has won, if any")


class TeamMap(BaseModel):
    team: str
    day: int
    width: int = Field(description="tiles per row")
    height: int = Field(description="number of rows")
    base: Point
    terrain: list[str] = Field(description="one string per row; '?' marks tiles the team hasn't seen")
    items: list[Item] = Field(description="items on tiles the team has seen")
    players: list[Player] = Field(description="the team's players, and enemies on tiles the team can see")
    can_cross: list[str]
    delivered: list[str]
    relics: Relics
    vision_radius: int
    ap_cap: int
    version: int = Field(description="the game version this view shows")
    ap_enabled: bool


class Event(BaseModel):
    version: int
    time: str = Field(description="ISO 8601")
    client: str
    player: str | None
    team: str | None = Field(description="null for game-wide events such as a new day")
    message: str
    about: str | None = Field(
        description="a player the event concerns besides the actor, e.g. who caught a throw"
    )


class EventsPage(BaseModel):
    version: int = Field(description="the game's current version")
    events: list[Event]
    more: bool = Field(description="there are more events after this page")
    next_since: int | None = Field(description="when more is true: pass this as since for the next page")


class News(BaseModel):
    since: int = Field(description="the version the player had read up to")
    version: int = Field(description="the current version: mark this as read once shown")
    total: int = Field(description="how many events the player missed")
    events: list[Event] = Field(
        description="the newest of them (teammates' actions and new days), oldest first"
    )
    for_you: list[Event] = Field(description="events about the player, e.g. a throw they caught")


class NewsSeen(BaseModel):
    ok: bool
    seen: int
    version: int


class ActionResult(BaseModel):
    ok: bool
    message: str | None = None
    error: str | None = None
    reason: str | None = None
    version: int


class MoveResult(BaseModel):
    ok: bool = Field(description="every step was taken")
    messages: list[str] = Field(description="one per step taken")
    stopped: str | None = Field(description="why the move stopped early")
    reason: str | None = Field(description="machine-readable reason for stopping")
    position: Point
    version: int


class ScoreTeam(BaseModel):
    team: str
    players: list[str]
    relics: int
    items_delivered: int = Field(description="items of any kind delivered to the base so far")


class Scoreboard(BaseModel):
    day: int
    relics_to_win: int
    winner: str | None
    teams: list[ScoreTeam]
    version: int


class Health(BaseModel):
    ok: bool
    app_version: str
    schema_version: int
    game_version: int
