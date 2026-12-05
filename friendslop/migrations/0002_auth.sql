-- Identity and access (Phase 3). Only hashes are stored: a leaked database
-- doesn't let anyone log in.

-- The secret a player logs in with (handed out by the admin).
ALTER TABLE players ADD COLUMN secret_hash TEXT;
CREATE UNIQUE INDEX players_by_secret ON players (secret_hash) WHERE secret_hash IS NOT NULL;

-- The admin secret, used directly as a bearer token for admin actions.
ALTER TABLE game ADD COLUMN admin_hash TEXT;

-- Session tokens, one per login (a player can be logged in on several machines).
CREATE TABLE tokens (
    token_hash TEXT PRIMARY KEY,
    player     TEXT NOT NULL REFERENCES players (name),
    created_at TEXT NOT NULL
);
