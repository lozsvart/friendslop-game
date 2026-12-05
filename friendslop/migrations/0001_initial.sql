-- Initial schema, following the data model in friendslop-game-design.md.
-- Positions are (x, y) with y going down. Team ids are 'a' and 'b'.

-- The single running game: one row.
CREATE TABLE game (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    day           INTEGER NOT NULL,
    winner        TEXT REFERENCES teams (team),
    ap_updated_at TEXT,                      -- ISO 8601 with timezone; last daily-reset check
    created_at    TEXT NOT NULL
);

-- The map's terrain, copied in when the game is created, so a running game
-- doesn't change if the map file does.
CREATE TABLE tiles (
    x       INTEGER NOT NULL,
    y       INTEGER NOT NULL,
    terrain TEXT    NOT NULL,                -- a map symbol: . f h A B ~ # :
    PRIMARY KEY (x, y)
);

CREATE TABLE teams (
    team   TEXT PRIMARY KEY,
    base_x INTEGER NOT NULL,
    base_y INTEGER NOT NULL
);

CREATE TABLE players (
    name    TEXT PRIMARY KEY,
    team    TEXT    NOT NULL REFERENCES teams (team),
    seat    INTEGER NOT NULL,                -- order in the roster
    x       INTEGER NOT NULL,
    y       INTEGER NOT NULL,
    ap      INTEGER NOT NULL
);

-- Every item is either on a tile (x, y) or carried by a player.
CREATE TABLE items (
    id      INTEGER PRIMARY KEY,
    kind    TEXT NOT NULL,                   -- rope, pickaxe, relic, ...
    x       INTEGER,
    y       INTEGER,
    carrier TEXT REFERENCES players (name),
    CHECK ((carrier IS NULL) = (x IS NOT NULL AND y IS NOT NULL))
);
CREATE UNIQUE INDEX items_one_per_tile ON items (x, y) WHERE carrier IS NULL;
CREATE UNIQUE INDEX items_one_per_carrier ON items (carrier) WHERE carrier IS NOT NULL;

CREATE TABLE team_vision (
    team TEXT    NOT NULL REFERENCES teams (team),
    x    INTEGER NOT NULL,
    y    INTEGER NOT NULL,
    PRIMARY KEY (team, x, y)
) WITHOUT ROWID;

CREATE TABLE team_unlocks (
    team     TEXT NOT NULL REFERENCES teams (team),
    obstacle TEXT NOT NULL,                  -- ~ # :
    PRIMARY KEY (team, obstacle)
) WITHOUT ROWID;

-- Items delivered to a team's base, in order.
CREATE TABLE deliveries (
    id   INTEGER PRIMARY KEY,
    team TEXT NOT NULL REFERENCES teams (team),
    kind TEXT NOT NULL
);

-- The event log that clients poll. id is the game version: it only grows.
CREATE TABLE events (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    time    TEXT NOT NULL,
    client  TEXT NOT NULL,
    player  TEXT,
    team    TEXT,                            -- NULL for game-wide events such as a new day
    message TEXT NOT NULL
);
CREATE INDEX events_by_team ON events (team, id);
