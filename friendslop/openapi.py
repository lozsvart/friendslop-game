"""The OpenAPI 3.1 description of the REST API, served at /v1/openapi.json.

Schemas come from the pydantic models in api.py; this module adds the paths,
parameters, responses and security around them.
"""

from importlib import metadata

from pydantic import BaseModel
from pydantic.json_schema import JsonSchemaMode, models_json_schema

from . import api

try:
    APP_VERSION = metadata.version("friendslop")
except metadata.PackageNotFoundError:  # running from a source tree that isn't installed
    APP_VERSION = "0.0.0"

REQUEST_MODELS: list[type[BaseModel]] = [
    api.AuthRequest,
    api.MoveRequest,
    api.ThrowRequest,
    api.CommandRequest,
    api.NewsSeenRequest,
]
RESPONSE_MODELS: list[type[BaseModel]] = [
    api.Error,
    api.AuthResult,
    api.Me,
    api.TeamMap,
    api.EventsPage,
    api.ActionResult,
    api.MoveResult,
    api.Scoreboard,
    api.News,
    api.NewsSeen,
    api.Health,
]


def _ref(model):
    return {"$ref": f"#/components/schemas/{model.__name__}"}


def _json(model, description):
    return {"description": description, "content": {"application/json": {"schema": _ref(model)}}}


def _errors(*statuses):
    words = {
        400: "Bad request: the body or a parameter is invalid",
        401: "No valid token",
        403: "Not allowed for this player",
        404: "No such player or team",
        409: "The game refused the action (see reason)",
        429: "Too many requests; see the Retry-After header",
    }
    return {str(s): _json(api.Error, words[s]) for s in statuses}


def _body(model):
    return {"required": True, "content": {"application/json": {"schema": _ref(model)}}}


_PLAYER = {
    "name": "name",
    "in": "path",
    "required": True,
    "schema": {"type": "string"},
    "description": "player",
}
_SECURED: list[dict[str, list[str]]] = [{"bearer": []}]
_USUAL = (400, 401, 403, 404, 429)


def spec():
    """The whole OpenAPI document as a dict."""
    modes: list[tuple[type[BaseModel], JsonSchemaMode]] = [(m, "validation") for m in REQUEST_MODELS]
    modes += [(m, "serialization") for m in RESPONSE_MODELS]
    _, schemas = models_json_schema(
        modes,
        ref_template="#/components/schemas/{model}",
    )

    def action(summary, body=None, result=api.ActionResult, ok="Done"):
        operation = {
            "summary": summary,
            "security": _SECURED,
            "parameters": [_PLAYER],
            "responses": {"200": _json(result, ok), **_errors(400, 401, 403, 404, 409, 429)},
        }
        if body:
            operation["requestBody"] = _body(body)
        return {"post": operation}

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Friendslop",
            "version": APP_VERSION,
            "description": "A two-team, asynchronous exploration game. Log in with POST /v1/auth, then send "
            "'Authorization: Bearer <token>'. Players act only as themselves and see only their own team; "
            "the admin secret works as a token for everything.",
        },
        "servers": [{"url": "/"}],
        "components": {
            "schemas": schemas["$defs"],
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
        },
        "paths": {
            "/healthz": {
                "get": {
                    "summary": "Is the server up? (no login needed)",
                    "responses": {"200": _json(api.Health, "Up"), "503": _json(api.Health, "Unhealthy")},
                }
            },
            "/v1/openapi.json": {
                "get": {
                    "summary": "This document",
                    "responses": {"200": {"description": "The OpenAPI document"}},
                }
            },
            "/v1/docs": {
                "get": {
                    "summary": "This document as a web page (Swagger UI); no login needed",
                    "responses": {"200": {"description": "HTML", "content": {"text/html": {}}}},
                }
            },
            "/docs": {
                "get": {
                    "summary": "Redirects to /v1/docs",
                    "responses": {"302": {"description": "To /v1/docs"}},
                }
            },
            "/v1/auth": {
                "post": {
                    "summary": "Log in: trade a player secret for a session token",
                    "requestBody": _body(api.AuthRequest),
                    "responses": {"200": _json(api.AuthResult, "Logged in"), **_errors(400, 401, 429)},
                }
            },
            "/v1/me": {
                "get": {
                    "summary": "Who the token belongs to",
                    "security": _SECURED,
                    "responses": {"200": _json(api.Me, "The caller"), **_errors(401, 429)},
                }
            },
            "/v1/news": {
                "get": {
                    "summary": "What the player missed since they last marked news as read (players only)",
                    "security": _SECURED,
                    "responses": {"200": _json(api.News, "The news"), **_errors(401, 403, 429)},
                }
            },
            "/v1/news/seen": {
                "post": {
                    "summary": "Mark the news as read up to a version (players only)",
                    "security": _SECURED,
                    "requestBody": _body(api.NewsSeenRequest),
                    "responses": {"200": _json(api.NewsSeen, "Recorded"), **_errors(400, 401, 403, 429)},
                }
            },
            "/v1/scoreboard": {
                "get": {
                    "summary": "Relics and items delivered per team",
                    "security": _SECURED,
                    "responses": {"200": _json(api.Scoreboard, "The score"), **_errors(401, 429)},
                }
            },
            "/v1/map": {
                "get": {
                    "summary": "The map as the caller's team sees it",
                    "description": "Players get their own team's view. "
                    "The admin has no team and must name one with ?team=a or ?team=b.",
                    "security": _SECURED,
                    "parameters": [
                        {
                            "name": "team",
                            "in": "query",
                            "required": False,
                            "schema": {"type": "string", "enum": ["a", "b"]},
                            "description": "admin only (and required for the admin): which team's map",
                        }
                    ],
                    "responses": {"200": _json(api.TeamMap, "The team's view"), **_errors(*_USUAL)},
                }
            },
            "/v1/events": {
                "get": {
                    "summary": "What happened since a version, a page at a time (players: own team only)",
                    "security": _SECURED,
                    "parameters": [
                        {
                            "name": name,
                            "in": "query",
                            "required": False,
                            "schema": schema,
                            "description": text,
                        }
                        for name, schema, text in (
                            (
                                "since",
                                {"type": "integer", "minimum": 0, "default": 0},
                                "events after this version",
                            ),
                            (
                                "limit",
                                {
                                    "type": "integer",
                                    "minimum": 1,
                                    "maximum": api.MAX_EVENTS_PER_READ,
                                    "default": 100,
                                },
                                "page size",
                            ),
                            ("team", {"type": "string", "enum": ["a", "b"]}, "admin only: one team's events"),
                        )
                    ],
                    "responses": {"200": _json(api.EventsPage, "A page of events"), **_errors(*_USUAL)},
                }
            },
            "/v1/players/{name}/move": action(
                "Move a number of steps; stops at the first step that isn't allowed",
                api.MoveRequest,
                api.MoveResult,
                "Moved (ok is false if the move stopped early)",
            ),
            "/v1/players/{name}/pick": action("Pick up the item on the player's tile"),
            "/v1/players/{name}/drop": action("Drop the carried item"),
            "/v1/players/{name}/throw": action(
                "Throw the carried item to a teammate or onto the base", api.ThrowRequest
            ),
            "/v1/players/{name}/command": action("Run a ':' command line", api.CommandRequest),
            "/v1/turn": {
                "post": {
                    "summary": "Start the next day now (admin only)",
                    "security": _SECURED,
                    "responses": {"200": _json(api.ActionResult, "A new day"), **_errors(401, 403, 429)},
                }
            },
        },
    }
