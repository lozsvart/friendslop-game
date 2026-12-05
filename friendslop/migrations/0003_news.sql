-- News for players coming back (Phase 6): which player an event is about (e.g. the
-- teammate who caught a throw), and how far each player has read.

ALTER TABLE events ADD COLUMN about TEXT;           -- a player the event concerns, besides the actor
CREATE INDEX events_about ON events (about, id);

ALTER TABLE players ADD COLUMN news_seen INTEGER NOT NULL DEFAULT 0;  -- the last version they've read
