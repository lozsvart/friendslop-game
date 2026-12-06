# Plan: from prototype to a production-ready Friendslop

## Context
The user asked what is missing before the game can run "for real": coworkers playing a two-week game, a few minutes a day, over the internet (design doc v0.4, `friendslop-game-design.md`).

Today it is a solid prototype:
- About 3,000 lines of Python with 165 unit tests.
- Clean layers: `rules` / `game` / `service` / `server` / `client` / `tui`.
- A Flask REST API that owns the game in memory, saved to a JSON file.
- A vim-style terminal client that follows changes live.

But it only implements part of the design. It also runs as a single-user localhost tool: no authentication, no deployment, Flask's development server, and Python 3.9, which is past end of life.

This plan lists the gaps and orders the work into phases. Each phase ends with something playable and tested.

## Status

| Phase | Status |
|---|---|
| 0. Foundations | **Done** (2026-12-05) |
| 1. Complete the core game | **In progress**: points 1 (teams), 2 (daily AP) done (2026-12-05) and 4 (map generation) done (2026-12-06) |
| 2. Persistence (SQLite) | **Done** (2026-12-05) |
| 3. Identity and access | **Done** (2026-12-05) |
| 4. API for real use | **Done** (2026-12-05), except team chat/markers (left out for now) |
| 5. Deployment and operations | **Done** (2026-12-05), ready to deploy to Fly.io; not deployed yet (needs a Fly account) |
| 6. Player experience and docs | **Done** (2026-12-05), except the optional read-only web map |
| 7. Playtest and harden | not started |

## What is missing

### A. Gameplay (design doc vs. prototype)
| Design doc | Prototype today |
|---|---|
| 2 teams × 4 players, bases at (0,0) and (24,24) | ~~team A only, 2 players~~ **Done** (Phase 1.1): `rules.ROSTER`, `rules.BASES` |
| Per-team fog of war, unlocks, deliveries, AP | ~~single team state~~ **Done** (Phase 1.1): `game.TeamState` |
| 20 AP/day, reset at 06:00 Europe/Budapest, computed lazily | ~~manual `:turn`~~ **Done** (Phase 1.2): `Game.refresh_ap`; `:turn` is admin/debug |
| Bonuses such as −1 item weight; boots and toolkit effects | boots/toolkit do nothing; non-key weights guessed as 1 |
| Seeded, mirrored map generation | ~~one hand-made `sample-map.txt`~~ **Done** (Phase 1.4): `mapgen.generate(seed)`, checked by `mapcheck.check_map` |
| Events feed, scoreboard, team chat and markers | events stored in SQLite (Phase 2) and paged (Phase 4); scoreboard done (Phase 4); no chat or markers |
| Vision radius (open question) | 2, plus lenses |
| Several items per tile? | one item per tile (prototype simplification) |

### B. Platform and operations
- **Identity and auth:** ~~no login; anyone can move anyone; a terminal controls a whole team; team views open to all~~. Done in Phase 3: per-player secrets and tokens, per-team access, admin-only actions. Brute-force protection on `/auth` comes with rate limiting (Phase 4); HTTPS with Phase 5.
- **Persistence:** ~~JSON save with no backups; events lost on restart; SQLite still to come~~. Done in Phase 2: SQLite with migrations, a persistent event log, backups and restore. Off-machine backup copies are part of Phase 5.
- **Serving:** ~~development server, no HTTPS, no health check, no environment config~~. Done in Phases 4 and 5: gunicorn (one worker, several threads), HTTPS on Fly.io, `/healthz`, settings from environment variables.
- **Game lifecycle:**
  - No way to create a game, invite players, start, end or archive it.
  - Only one game per server; no admin tools to fix a stuck game.
- **API quality:** ~~no versioning, no OpenAPI spec, no rate limiting, no event paging~~. Done in Phase 4.
- **Client:** ~~can't log in or remember a login; not installable~~. Done in Phases 3 and 6: login, a saved login, and the client as a pipx-installable package with no server dependencies. Not on PyPI.
- **Engineering:**
  - ~~Python 3.9 is past end of life.~~ Done in Phase 0: Python 3.12.
  - ~~No `pyproject.toml` or locked dependencies.~~ Done in Phase 0.
  - ~~No CI, linter, type checks or coverage.~~ Done in Phase 0.
  - ~~No structured logging or error reporting.~~ Done in Phase 5: JSON logs and optional Sentry. Still no metrics (request counts and latencies are only in the logs).
- **Docs:** ~~no player guide, no API reference, no runbook~~. Done: `docs/playing.md` (Phase 6), the OpenAPI spec (Phase 4), `docs/operations.md` (Phase 6) and `docs/deploy.md` (Phase 5).

## Phases

### Phase 0: Foundations (small, do first): **done**
- [x] Move to Python 3.12+.
  - Python 3.12 is pinned in `.python-version`, with `requires-python = ">=3.12"`.
- [x] Add `pyproject.toml` (package `friendslop`, console scripts `friendslop` and `friendslop-server`) and a lock file (`uv` or `pip-tools`).
  - The modules moved into the `friendslop/` package, with the sample map at `friendslop/maps/`.
  - `python -m friendslop` works too.
  - Flask is the optional `server` extra; the terminal client needs only the standard library.
  - The lock file is `uv.lock` (uv), which replaces `requirements.txt`.
  - The save file defaults to the current directory, with a `--state` option on both commands.
- [x] Add `ruff` (lint and format), `mypy` on the core modules, and coverage.
  - Configured in `pyproject.toml`. The whole code base is ruff-formatted.
  - `mypy` (with `check_untyped_defs`) covers `rules`, `mapfile`, `game`, `storage`, `text`, `commands`, `views` and `service`.
  - Typing fix: refusal exceptions now declare their fields.
  - Coverage was 84% at the start, and the floor is 83%. Most uncovered code is curses drawing and the entry points.
- [x] Add GitHub Actions to run tests, lint and types on every push or pull request.
  - `.github/workflows/ci.yml` runs `uv sync --locked`, then lint, the format check, mypy, and the tests with coverage.
  - Every step was checked locally on a clean copy of the repo. The workflow hasn't run on GitHub yet: the repo has no remote.
- [x] Inject a clock: a `now()` parameter on the service, so time-based rules (such as the daily AP reset) can be tested.
  - `GameService(clock=...)` provides `service.now()`, which defaults to UTC now.
  - Events record their `time`.
  - Tests use `FakeClock` from `tests/helpers.py`.

### Phase 1: Complete the core game (pure logic in `rules.py` / `game.py`, unit-tested first)
1. [x] **Teams** (done 2026-12-05).
   - [x] Players carry a team (`Game.team_of`).
   - [x] Per-team `seen`, `unlocked`, `delivered` and base, with base B at (24,24) (`game.TeamState`). AP caps are per team too.
   - [x] Throw and delivery rules work per team: own base only, teammates only (`NotTeammate`). Relics from the other half count for the team that brings them home. `Game.winner` records the first team to 4 relics.
   - [x] Views show enemy players only on tiles the team can see, without their AP. `GET /events?team=` hides the other team's moves too.
   - [x] The configured roster is 4 + 4 players (`rules.ROSTER`; placeholder names). The terminal plays one team (`--team a|b`) and draws visible enemies as `x`.
   - Older one-team saves load as team A, keeping a win; the new players start at their bases.
2. [x] **Daily AP** (done 2026-12-05): a lazy reset at 06:00 Europe/Budapest from the stored `ap_updated_at`, which replaces `:turn`. `:turn` stays as an admin or debug action.
   - `rules.day_starts_between` counts the resets, with daylight saving handled. `Game.refresh_ap(now)` adds +20 AP per day, up to each team's cap.
   - `GameService` applies it at the start of every read and action, using the injected clock. Days that passed while the game was closed are applied when it reopens. A new day is logged as a `clock` event.
   - Difference from the design doc: `ap_updated_at` is stored once per game, not per player. Everyone is refreshed together, so a per-player timestamp would add nothing yet.
3. **Open design decisions** (needs the designer's input): vision radius, weights and effects for boots, toolkit, satchel and lens (e.g. boots give −1 weight), and multiple items per tile.
4. [x] **Map generation** (done 2026-12-06): a seeded, mirrored generator that is checked with the existing reachability approach (the key-chain test in `tests/test_game.py`). `sample-map.txt` stays as a fixture.
   - **The check:** `friendslop/mapcheck.py` (`check_map`) checks any map, for both teams:
     - bases, the plains ring around them, the keys and 3 relics in each half, and the centre relic;
     - the key chain (rope → pickaxe → bridge kit → relics);
     - pacing: the rope within 12 AP, the centre relic 12–20 AP.
     - `reachable` moved there from the tests.
   - **Relic rule:** hand-made maps need a team's relics locked (not reachable at the start). Generated maps are stricter: every relic is behind a chasm. The sample map has one relic behind a rock wall, so the general check allows that.
   - **The generator:** `friendslop/mapgen.py` (`generate(seed)`) builds team A's half and mirrors it.
     - Terrain patches; walled pockets (river: pickaxe and boots; rock wall: bridge kit and toolkit; 3 chasms: one relic each); short obstacle lines; open items; the centre relic and two mirrored pairs.
     - A draw that fails the check is redrawn with the next attempt number, so a seed always gives the same map (`GENERATOR_VERSION = 1`).
     - Seeds 0–99 are tested: playable, symmetric, relics behind chasms, distinct.
   - **Commands:**
     - `friendslop-admin generate-map [--seed N] [--out FILE]` and `check-map FILE`.
     - `create-game --seed N` (or `--map FILE`, which is now refused if the check fails).
     - `friendslop --local --new --seed N | --map FILE` to try a map out.
     - `mapfile.format_map` writes map files, the inverse of `parse_map`.
   - **Not done:** the thresholds (pocket sizes, patch counts, pacing limits) are first guesses, to be tuned in the playtest (Phase 7). The pockets are boxes, not the long barrier lines of the sample map. The seed isn't stored in the database: note it with the game's records.

### Phase 2: Persistence (SQLite): **done** (2026-12-05)
- [x] A `storage` backend on SQLite following the design's data model, plus an `events` table so the event log and versions survive restarts.
  - `friendslop/db.py` (`GameStore`) stores the game in `friendslop.db`. Tables: `game`, `tiles`, `teams`, `players`, `items`, `team_vision`, `team_unlocks`, `deliveries` and `events`.
  - The terrain is copied in when a game is created, so a running game doesn't change if the map file does.
  - Items have stable ids.
  - The database enforces one item per tile and one per carrier.
  - Event ids are the game's version: they keep counting across restarts, and `--new` starts a fresh log.
- [x] Each action is one transaction. Schema migrations, starting with a plain versioned SQL file per migration.
  - `GameStore.commit(game, events)` writes the state and the action's events in one `BEGIN IMMEDIATE … COMMIT`. A multi-step move is one transaction too.
  - If a write fails, the service reloads the game from the database, so memory and disk never disagree.
  - Settings: WAL mode and `synchronous = FULL`.
  - Migrations are `friendslop/migrations/NNNN_name.sql`, tracked with `PRAGMA user_version`. A database from a newer game version is refused.
- [x] An import tool for the existing `friendslop-state.json` format (reuse `storage.from_dict`).
  - `friendslop-admin import`. The terminal and the server refuse to start next to an unimported JSON save, so no game silently starts over.
- [x] Nightly backup with `sqlite3 .backup`, and a documented restore.
  - `friendslop-admin backup` uses SQLite's online backup API (what `.backup` uses), is safe while the game runs, checks each backup and keeps the newest 14.
  - The README has the cron line and the restore steps. `friendslop-admin restore` refuses while the game is open, checks the backup, and keeps the replaced file.
  - `friendslop-admin check` runs the integrity and foreign-key checks.
- [x] The service still serialises writes. With SQLite as the source of truth, the server can restart at any time without losing anything.
  - Checked end to end: `kill -9` of the server, restart, and the state, events and version all survived.
  - A move takes about 1 ms over HTTP, including the commit.
  - On macOS, `synchronous = FULL` doesn't force the disk's own cache to flush (`PRAGMA fullfsync` would). The Linux host planned for Phase 5 doesn't need it.

### Phase 3: Identity and access: **done** (2026-12-05)
- [x] **Game setup:** admin CLI `friendslop-admin create-game --players players.csv` creates the game and prints one secret per player, to send privately.
  - The CSV is validated: lowercase names, teams a/b, 1–8 per team, no duplicates.
  - It also prints an admin secret.
  - `friendslop-admin reset-secret NAME | --all | --admin` rotates secrets and logs that player's sessions out. Imported games get their first secrets this way.
  - Admin changes need the game closed, like the other admin commands. So rotating a leaked secret means a short server restart.
- [x] **Login:** `POST /v1/auth` turns a secret into a token. Store only token hashes (`players.token_hash` in the design).
  - Implemented as `POST /auth`, with `GET /me`. The `/v1` prefix for every endpoint comes with Phase 4's versioning.
  - Migration `0002_auth.sql` adds `players.secret_hash`, `game.admin_hash` and a `tokens` table with one row per login, so a player can be logged in on several machines.
  - Only SHA-256 hashes are stored; the secrets and tokens are 24 random characters.
  - Players are now updated in place instead of being deleted and re-inserted on every save, so their secrets survive.
- [x] **Permissions:**
  - [x] Every action is for the token's own player (403 otherwise).
  - [x] Map and events are visible only for the token's team. `/events` always filters to the player's team.
  - [x] Admin endpoints and tools need an admin token. `POST /turn` and `:turn` are admin-only, and the admin secret works as a bearer token. Admin tools run locally on the server machine.
  - Missing or invalid tokens get 401 with `WWW-Authenticate: Bearer`.
  - The server no longer creates games: it refuses to start without one, and warns when nobody has a secret.
- [x] **Terminal client:** `friendslop login <server> <secret>` stores the server and token in `~/.config/friendslop`. The client then controls only its own player and shows teammates read-only. Tab cycles the view, not control.
  - The login is stored in `login.json`, readable only by the user (mode 600). `$FRIENDSLOP_CONFIG_DIR` or `$XDG_CONFIG_HOME` move it.
  - `friendslop logout`.
  - If the token stops working, the terminal says so and how to log in again.
  - Local mode (`--local`, or any local option) stays for single-machine play without login.

### Phase 4: API for real use: **done** (2026-12-05), except the endpoints for features that don't exist yet
- [x] **Versioning:** a `/v1` prefix. Keep a consistent error shape and add request validation (e.g. pydantic or marshmallow).
  - Every endpoint is under `/v1`; the old unprefixed paths are gone. `/healthz` stays unversioned.
  - Every error is `{"ok": false, "error", "code"}`. The codes are bad_request, unauthorized, forbidden, not_found, method_not_allowed, refused, rate_limited and internal_error.
  - Refusals add a machine-readable `reason` (e.g. `not_enough_ap`).
  - Validation errors add `details` listing each field and its problem.
  - Unexpected errors become a JSON 500 that never shows internals (the details go to the server log).
  - Validation uses pydantic (`friendslop/api.py`) and rejects unknown fields. Moves are capped at 99 steps and command lines at 200 characters.
- [x] **OpenAPI spec:** generated or hand-written and served at `/v1/openapi.json`; this replaces the API section of the README.
  - The spec is OpenAPI 3.1, built in `friendslop/openapi.py` from the pydantic models.
  - The tests validate it with `openapi-spec-validator`, check that every route is documented, and check real responses against its schemas.
  - The README's endpoint table is replaced by a short summary and a pointer to the spec.
  - Later addition: the spec is also a web page at `/v1/docs` (Swagger UI, loaded from a pinned CDN version with integrity hashes and a strict Content-Security-Policy).
- [ ] **New endpoints:**
  - [x] `GET /v1/me`, `GET /v1/scoreboard`. The scoreboard shows relics and items delivered per team, plus the winner; any logged-in player can see it.
  - [ ] Team chat and markers: **not done** (deliberately left out of Phase 4). They need new tables, endpoints and terminal display.
  - [x] `GET /v1/events` with cursor pagination, per team. `?since=N&limit=M` (up to 500) answers with `more` and `next_since`. Players always get their own team's events.
- [x] **Rate limiting:** per token (e.g. `flask-limiter`).
  - It's an in-memory token bucket (`friendslop/ratelimit.py`, no new dependency), keyed by token.
  - Defaults: bursts of 60, refilled at 10 per second. `POST /v1/auth` is limited per client address (5 tries, then one every 10 s) against secret guessing.
  - 429 responses carry `Retry-After`. The terminal skips a poll when limited rather than showing an error.
  - **Phase 5 note:** behind a reverse proxy, every client has the proxy's address. The login limit then needs the real client address (e.g. werkzeug's `ProxyFix`, trusting only the proxy).
- [x] **Health and version:** `GET /healthz`, plus a game version in responses.
  - `/healthz` needs no login. It returns the app version, schema version and game version, and answers 503 if the database check fails.
  - Every response has an `X-Friendslop-Version` header. The game's state version is already in the bodies (`version`).

### Phase 5: Deployment and operations: **done** (2026-12-05), not deployed yet
Target chosen: **Fly.io** (one machine with one volume). The guide is `docs/deploy.md`.

- [x] **Production server:** gunicorn with **one worker and several threads**, because the service lock is per process. Alternatively, rely on SQLite transactions and allow more workers.
  - `friendslop-serve` runs gunicorn (gthread, 1 worker, 8 threads) with `friendslop.wsgi:create_app_from_env()`, and releases the game cleanly on SIGTERM.
  - It doesn't start the server when there's no game, or when `FRIENDSLOP_MAINTENANCE=1` is set. It stays up idle instead, so admin commands can run over `fly ssh`: those need the game closed.
- [x] **HTTPS:** behind Caddy, with automatic TLS.
  - On Fly.io, Fly's proxy terminates TLS (`force_https`), so Caddy isn't needed.
  - `FRIENDSLOP_PROXIES=1` trusts exactly one proxy's `X-Forwarded-For`/`-Proto` (werkzeug `ProxyFix`), which gives the login rate limit and the logs the real client address. This settles the Phase 4 note.
  - `docs/deploy.md` also says how to run the image behind Caddy or nginx elsewhere.
- [x] **Packaging:** a Dockerfile (or a systemd unit), with config from the environment: DB path, admin token, game timezone, log level.
  - `Dockerfile`: a multi-stage build that installs the locked dependencies with uv and runs as a non-root user (uid 10001), with the game on the `/data` volume.
  - `deploy/entrypoint.sh` gives `/data` to that user on every start (Fly volumes and `fly ssh` admin commands are root-owned).
  - Settings come from the environment (`friendslop/config.py`): `FRIENDSLOP_DB`, `FRIENDSLOP_ADMIN_SECRET` (an extra admin secret, for Fly secrets), `FRIENDSLOP_TIMEZONE` (the daily reset now follows it), the log level and format, proxies, maintenance and backups.
  - New `deploy` extra: gunicorn, sentry-sdk, boto3. The image is also built in CI.
- [x] **Hosting:** one small VM or a Fly.io / Render instance with a persistent volume. That's enough for 8 players.
  - `fly.toml`: shared-cpu-1x with 256 MB, a `friendslop_data` volume, always on (it holds the game and runs the nightly backup).
  - Deploys use `strategy = "immediate"`, so only one machine ever has the game open.
  - The first-time setup, maintenance mode, deploys and restores are written up in `docs/deploy.md`.
- [x] **Monitoring:** structured JSON logs, error reporting (e.g. Sentry), an uptime check on `/healthz`, and backups copied off the machine.
  - Logs are JSON lines, with one `friendslop.requests` line per request (method, path, status, duration, client, player). Tokens and secrets are never logged, and `/healthz` isn't logged.
  - Sentry reports errors when `SENTRY_DSN` is set, without personal data.
  - Fly checks `/healthz` every 30 s. An external uptime monitor is a setup step in the guide.
  - Nightly backups run at `FRIENDSLOP_BACKUP_AT` in-process (Fly has no cron), keep 7, and upload to an S3-compatible bucket (`fly storage create`, i.e. Tigris) when one is configured. Fly's own daily volume snapshots come on top.
- **Checked locally:** gunicorn via `friendslop-serve` (JSON logs, the proxy address, graceful stop).
  - The Docker image under Podman: maintenance mode, `create-game` as root, start as non-root with ownership fixed, login and moves, a manual backup while running, the scheduled nightly backup firing, a graceful stop, and the data surviving a restart.
- **Not checked (needs accounts):** a real `fly deploy`, a real upload to a bucket (tested with a mocked S3 client only), and Sentry receiving events.

### Phase 6: Player experience and docs: **done** (2026-12-05), except the optional web map
- [x] **Player guide:** how to join, the daily routine, the rules summary and the keys. `docs/playing.md` also covers the screen, tips and common problems.
- [x] **Install:** the terminal client installable with `pipx install friendslop`.
  - `uv build` gives a wheel that players install with `pipx install friendslop-<version>-py3-none-any.whl` (or from a git URL).
  - The plain package is the client only, without Flask. The map and migrations are included.
  - `friendslop-server` and `friendslop-serve` explain which extra to install if it's missing. `friendslop --version` is new.
  - Checked with a real pipx install into an empty environment: login, play and news work, and the server command shows its hint.
  - **Not published to PyPI**, so `pipx install friendslop` by name doesn't work yet. Publishing is a one-off decision: package name, account, licence.
- [ ] Optionally a minimal read-only web map page: **not done** (optional).
- [x] **Notifications:** e.g. "your teammate threw you an item" shown on the next login (from events).
  - Migration `0003_news.sql` adds `events.about` (the player an event concerns, e.g. who caught a throw) and `players.news_seen`.
  - New endpoints: `GET /v1/news` (what the player missed: team events not their own, plus new days, with `for_you` for events about them) and `POST /v1/news/seen`. Both are documented in the OpenAPI spec.
  - When the terminal starts logged in, it shows "While you were away (N updates, :news): …", with events about you first, then marks them read. `:news` shows the list over the map.
- [x] **Operations runbook:** start and stop, backup and restore, rotating a player's secret, ending a game early.
  - `docs/operations.md` also covers starting a game, maintenance mode, a quick-reference table and troubleshooting.
  - "Ending a game early" is a procedure (settle the result, final backup, announce, stop), because the game only ends on its own when a team delivers its 4th relic.

### Phase 7: Playtest and harden
- A private playtest with 8 people for a few days, then tune AP, throw range and map size (the design doc's open tuning list).
- A load and concurrency test: 8 to 50 simulated clients hitting move and poll.
- A security review: auth, authorisation per endpoint, input validation, secrets.

## Suggested order and size
Phases 0–1 are the bulk of the game work. Phases 2–5 are infrastructure that can partly overlap. Phase 6 runs alongside, and Phase 7 comes last. A minimum "playable with coworkers" release is Phases 0, 1 (1–2), 2, 3 and a basic version of 5.

## Verification (per phase)
- **Every phase:** CI green on tests, lint, types and coverage. New rules are unit-tested in `tests/test_game.py` and friends, with the injected clock.
- **Phase 1:** a scripted 8-player simulated game runs to a winner.
- **Phase 2:** kill and restart the server mid-game; state, events and versions survive. A backup restore works.
- **Phase 3:** a player's token can't move another player or read the other team's map.
- **Phase 5:** a staging deployment over HTTPS; `friendslop login` and play from a second machine, then a backup and restore drill.
- **Phase 7:** the playtest runs for at least 3 days with no data loss, and the issues found are triaged.
