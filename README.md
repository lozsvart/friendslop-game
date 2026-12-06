# Friendslop prototype

A playable prototype of the Friendslop game (see [`friendslop-game-design.md`](friendslop-game-design.md)): two teams of four explore the sample map from opposite corners, pick up and throw items, deliver them to their base, and race to be the first to bring home 4 relics. You can play it in the terminal, or run it as a REST API server that terminals and scripts connect to.

Progress towards production is tracked in [`tasks/production-readiness.md`](tasks/production-readiness.md).

**Guides:**
- **Players:** [docs/playing.md](docs/playing.md) covers installing, logging in, the daily routine, rules and keys.
- **Whoever runs a game:** [docs/operations.md](docs/operations.md) is the runbook, and [docs/deploy.md](docs/deploy.md) covers deploying.
- **Developers:** read on.

## Setup

The project uses [uv](https://docs.astral.sh/uv/) and Python 3.12+ (pinned in `.python-version`). uv installs the right Python and the locked dependencies (`uv.lock`):

```
brew install uv                  # or see the uv docs for other systems
uv sync --all-extras             # creates .venv with Python 3.12, the server extra and dev tools
```

`uv run <command>` runs a command inside that environment.

## Playing in the terminal

The terminal game and client need only the standard library; Flask is only for the server (the `server` extra). `python -m friendslop` works as well as `friendslop`.

**Giving players the client.** Players don't need this repository. Build the package and send them the wheel (or a git URL); they install it with pipx:

```
uv build                                   # dist/friendslop-<version>-py3-none-any.whl
pipx install dist/friendslop-*.whl         # what players run; or: pipx install git+https://…/friendslop.git
```

The plain package is the terminal client only: no Flask, no server dependencies. `friendslop-server` and `friendslop-serve` say which extra to install if someone runs them (`friendslop[server]`, `friendslop[server,deploy]`). It isn't on PyPI.

**Playing on a server (the normal way).** The game admin gives you a secret (it starts with `ps_`). Log in once, then play as yourself:

```
uv run friendslop login http://game.example:8000 ps_…   # saved in ~/.config/friendslop/login.json
uv run friendslop                                        # play
uv run friendslop logout
```

You control only your own player. Tab moves the highlight (`>`) to a teammate so you can look at them; your own line is marked `*`. Changes made by teammates, through the REST API or by the daily reset, show up within a fraction of a second. If the admin resets your secret, the game asks you to log in again.

**Local mode.** One machine, no server and no login: the terminal runs the game itself, and Tab picks which of the team's players acts.

```
uv run friendslop --local        # continue the local game (or start one), playing team A
uv run friendslop --team b       # play team B
uv run friendslop --new          # start a new game
uv run friendslop --new --seed 7 # start a new game on a generated map (or --map FILE)
uv run friendslop --no-ap        # play without action points (nothing costs AP)
uv run friendslop --db PATH      # use another game database
```

Any of these options means local mode; without a saved login, `friendslop` alone does too.

Your team's players are numbered on the map. Players of the other team show as `x` when they stand on a tile your team can see.

The game is stored in an SQLite database, `friendslop.db` in the current directory, after every action (see [Game data](#game-data-backups-and-restore)). Only one process can have the game open at a time: local mode refuses to start while the server has the game open.

### Keys (vim style)

```
y k u
h . l
b j n
```

| Key | Action |
|---|---|
| `h` `j` `k` `l` | move left / down / up / right |
| `y` `u` `b` `n` | move up-left / up-right / down-left / down-right |
| `5l` | a count repeats a move; it stops at the first step that isn't allowed |
| Tab | switch to the next player of your team (Shift+Tab: back) |
| `:` | enter a command (Enter runs it, Esc cancels) |
| Esc | clear a half-typed count |
| `:q` | quit (also `:q!`, `:wq`, `:x`); the game is saved after every action |

### Commands

| Command | Effect |
|---|---|
| `:pick` | pick up the item on the character's tile (one item at a time) |
| `:drop` | drop the carried item on the character's tile |
| `:throw <who>` | throw the carried item to a teammate (name, or number 1–4 in the team) within 7 − weight king-moves |
| `:throw base` | throw the carried item onto your team's base, delivering it |
| `:turn` | start the next day now (admin/debug; days normally start at 06:00 Budapest time) |
| `:news` | what happened while you were away (shown in short when you start, logged in) |

## Rules in this prototype

**Teams.** Team A (alice, bob, carol, dave) starts at base A in the top-left corner (0,0); team B (erin, frank, grace, heidi) at base B in the bottom-right corner (24,24). Each team has its own fog of war, unlocked obstacles and delivered items. You can only throw to your own teammates.

**Action points.** Each player starts with 20 AP.
- Every day starts at **06:00 Budapest time**: every player gets +20 AP. Unspent AP banks up to the team's cap: 40, plus 5 for each satchel the team delivered.
- Nothing runs in the background: the new day is applied the next time anyone looks at or changes the game, including days that passed while the game was closed. Terminals show it as `[clock] Day 3 begins. …`.
- Moving costs the terrain cost of the tile you step onto (plains 1, forest/hills 2), plus the weight of the item you carry.
- Picking up costs 1 and throwing costs 2. Dropping, catching and delivering are free.

**Delivery.** Bring an item to your team's base in one of three ways: walk onto the base carrying it, catch it while standing there, or throw it onto the base. Items from the other team's half count too. The item is used up and gives your team its effect:

| Item | Effect |
|---|---|
| rope / pickaxe / bridge kit | the team can cross rivers / rock walls / chasms |
| vision lens | +1 vision radius (stacks) |
| satchel | +5 AP cap |
| boots, toolkit | no effect yet (the design doc doesn't define one) |
| relic | counts towards the win: the first team to deliver 4 relics wins |

## REST API

The server needs Flask and pydantic (the `server` extra, installed by `uv sync --all-extras`); the terminal game doesn't.

```
uv run friendslop-admin create-game --players players.csv    # once: prints everyone's login secret
uv run friendslop-server [--host 127.0.0.1] [--port 8000] [--db PATH] [--no-ap]
```

The server owns the game: it keeps it in memory, saves after every change, and terminals connect to it as clients (`friendslop login …`). The server doesn't create games; `friendslop-admin create-game` does (see [Running a game](#running-a-game)).

**The reference is the OpenAPI spec**, served by the running server at **`/v1/openapi.json`** (OpenAPI 3.1). Read it as a web page at **`/v1/docs`** (or just `/docs`), where "Authorize" takes a token or the admin secret so you can try requests from the browser. It describes every endpoint with its parameters, request bodies, responses and errors; you can also generate a client from it. The tests check real responses against it, so it stays accurate. In short:
- **Unversioned:** `GET /healthz` (no login: app version, schema version, game version), and `GET /docs`, which redirects to `/v1/docs`.
- **Logging in:** `POST /v1/auth` (`{"secret": "ps_…"}` gives a token) and `GET /v1/me`.
- **Reading the game:** `GET /v1/scoreboard`, `GET /v1/map` (your team's view; the admin adds `?team=a` or `?team=b`), and `GET /v1/events?since=N&limit=M`, which is paged: follow `next_since` while `more` is true.
- **Acting:** `POST /v1/players/{name}/move|pick|drop|throw|command`, and `POST /v1/turn` (admin only).

**Logging in and permissions:**
- Every `/v1` endpoint except `/v1/auth` needs `Authorization: Bearer <token>`. The admin secret (`as_…`) works directly as a bearer token.
- A player acts only as themselves and sees only their own team's map and events.
- Starting a new day is admin-only. The admin can do everything.

**Errors** are JSON: `{"ok": false, "error": "<words>", "code": "<code>"}`.

| Status | `code` | Notes |
|---|---|---|
| 400 | `bad_request` | `details` lists each problem, e.g. `{"field": "steps.1", "problem": "Input should be 'n', …"}` |
| 401 | `unauthorized` | no valid token |
| 403 | `forbidden` | not allowed for this player |
| 404 | `not_found` | unknown player, team or path |
| 405 | `method_not_allowed` | |
| 409 | `refused` | the game refused the action; `reason` says why (e.g. `not_enough_ap`, `blocked`, `out_of_range`) |
| 429 | `rate_limited` | see the `Retry-After` header |
| 500 | `internal_error` | details are logged on the server, never sent |

**Rate limits:**
- Each token gets bursts of 60 requests, refilled at 10 per second. A terminal polls about 3 times a second, well inside that.
- `POST /v1/auth` allows 5 tries per client address, then one every 10 seconds, so guessing secrets is pointless.

Every response carries an `X-Friendslop-Version` header with the app version. An optional `X-Client` header names the caller in events (default `api`).

```
TOKEN=$(curl -s -X POST localhost:8000/v1/auth -H 'Content-Type: application/json' \
        -d '{"secret": "ps_…"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -s localhost:8000/v1/map -H "Authorization: Bearer $TOKEN"
curl -X POST localhost:8000/v1/players/bob/move -H "Authorization: Bearer $TOKEN" \
     -H 'Content-Type: application/json' -d '{"steps": ["se", "se"]}'
curl -s localhost:8000/v1/openapi.json > friendslop-openapi.json
```

`friendslop-server` is the development server: it only listens on localhost unless `--host` says otherwise, and it speaks plain HTTP. **For a real game, deploy the production setup** (gunicorn behind HTTPS, on Fly.io or any Docker host): see [`docs/deploy.md`](docs/deploy.md).

## Running a game

1. Write `players.csv`: a `name,team` header, then one player per line. Names are lowercase (a letter, then up to 19 letters, digits, `-` or `_`); teams are `a` and `b`, with 1 to 8 players each (the design plays 4 against 4). Lines starting with `#` are ignored.
   ```
   name,team
   alice,a
   erin,b
   ```
2. `uv run friendslop-admin create-game --players players.csv` creates the game and prints a secret for each player plus the admin secret. It plays on the sample map; add `--seed N` for a generated map (see [Generated maps](#generated-maps)) or `--map FILE` for your own. They're shown only once (the database keeps only hashes), so send each player their own secret privately.
3. `uv run friendslop-server --host …` and tell players the URL; they run `friendslop login URL SECRET`.
4. Lost or leaked secret: stop the server, then `uv run friendslop-admin reset-secret NAME` (or `--all`, `--admin`), and start the server again. The old secret stops working and that player's sessions are logged out.

A game imported from a JSON save has no secrets yet: run `reset-secret --all --admin` once.

## Map files

Maps are text files; the sample map is `friendslop/maps/sample-map.txt`. A map file has two sections. Lines starting with `;` are comments (`#` is a rock wall, so it can't start a comment), and blank lines are ignored.

```
[terrain]
25 lines of 25 terrain symbols, one per row, y going down
[items]
x y name        one item per line, e.g. "10 1 relic" or "2 17 bridge kit"
```

| Terrain symbol | Meaning |
|---|---|
| `.` | plains |
| `f`, `h` | forest, hills |
| `~` | river |
| `#` | rock wall |
| `:` | chasm |
| `A`, `B` | bases |

Item names: rope, pickaxe, bridge kit, relic, satchel, vision lens, boots, toolkit. Mistakes in the file stop the game with the file name, line number and the problem.

**Playable maps.** `create-game` refuses a map that breaks the design's rules, and lists what's wrong. For each team, from its base:
- **Bases** in their corners, with plains on the 2 tiles around them.
- **Its half** (the tiles closer to its base than to the other) has one rope, pickaxe and bridge kit and 3 relics; the centre tile (12, 12) has the 7th relic.
- **The key chain:** the rope can be reached from the start, within 12 AP. The pickaxe needs the rope, and the bridge kit needs the rope and pickaxe. Its relics can't be reached at the start, but can with all three keys.
- **The centre relic** can be reached from the start, 12 to 20 AP away.

`uv run friendslop-admin check-map FILE` runs the same check and shows how many AP each key and relic is from each base. A map doesn't have to be symmetric; the check says whether it is.

### Generated maps

`uv run friendslop-admin generate-map --seed 42 --out map.txt` makes a new map and writes it as a map file. Without `--seed`, it picks a random seed and prints it. The same seed always gives the same map (for the same generator version, written in the file's first line).

How a map is made:
- **One half, mirrored.** The generator builds team A's half and mirrors it through the centre, so both teams get the same map.
- **Terrain:** plains with forest and hills patches.
- **Walled-in pockets:**
  - one inside a river (the pickaxe and boots);
  - one inside a rock wall (the bridge kit and toolkit);
  - three inside chasms (one relic each).
- **For variety:** a few short obstacle lines.
- **In the open:** the rope near the base, a satchel and a vision lens.
- **The centre:** the 7th relic, with two vision lenses and two satchels around it.
- **Checked:** every map passes the check above, with every relic behind a chasm. A draw that fails is redrawn, so it's still the same map for the same seed.

Then either use the file (`create-game --map map.txt`; you can edit it first), or skip it and create the game straight from the seed: `create-game --seed 42`. To try a map before a real game, play it locally: `uv run friendslop --local --new --seed 42` (or `--map map.txt`).
## Game data, backups and restore

The game lives in `friendslop.db`, an SQLite database:
- **What's stored:** the map's terrain, teams, players, items, each team's vision, unlocks and deliveries, and the event log.
- **Writes:** every action is one transaction that writes the new state and its events together, so a crash leaves either the state before the action or the state after it.
- **Restarts:** the event log and version numbers carry on across restarts, so connected terminals just keep going.

**Upgrading from a JSON save.** Versions before the database saved to `friendslop-state.json`. If that file is in the current directory and there's no database yet, the game refuses to start and asks you to import it (or to start over with `--new`):

```
uv run friendslop-admin import friendslop-state.json
```

**Admin commands** (`friendslop-admin`, all with `--db PATH`, default `friendslop.db`):

| Command | What it does |
|---|---|
| `create-game --players FILE.csv [--map FILE \| --seed N] [--force]` | start a new game and print every login secret; `--force` replaces a game already in the database |
| `generate-map [--seed N] [--out FILE]` | make a map from a seed (see [Generated maps](#generated-maps)) |
| `check-map FILE` | check that a map file is playable, and show how far the keys and relics are |
| `reset-secret NAME... \| --all \| --admin` | new secrets for players (or the admin); the old ones stop working |
| `import FILE.json [--force]` | load an old JSON save; `--force` replaces a game already in the database |
| `backup [--dir backups] [--keep 14]` | copy the database to `backups/friendslop-YYYYmmdd-HHMMSS.db` and keep the newest 14; safe while the game is running |
| `restore BACKUP` | replace the database with a backup; the current file is kept as `friendslop.db.before-restore-…` |
| `check` | integrity check plus a summary (schema, day, players, version) |

`create-game`, `reset-secret`, `import` and `restore` refuse to run while the game is open, so stop the server (and local terminals) first. `backup`, `check`, `generate-map` and `check-map` work any time.

**Nightly backup.** The production server (`friendslop-serve`, see [`docs/deploy.md`](docs/deploy.md)) backs itself up every night at 03:00. It can also copy each backup off the machine to an S3-compatible bucket. When you run the development server or local mode instead, run `backup` from cron, e.g. at 03:00:

```
0 3 * * * cd /path/to/game && /path/to/uv run friendslop-admin backup --keep 14 >> backups/backup.log 2>&1
```

Each backup is checked right after it's written. By default backups go to `backups/` next to the database (or `$FRIENDSLOP_BACKUP_DIR`).

**Restoring a backup:**
1. Stop the server and any terminal playing in local mode.
2. Optionally run `uv run friendslop-admin check --db backups/friendslop-….db` to look at the backup first.
3. Run `uv run friendslop-admin restore backups/friendslop-….db`.
4. Start the server again. The game continues from the backup, and actions after the backup are lost. The replaced database stays next to it until you delete it.

**Schema changes.** The schema is defined by numbered SQL files in `friendslop/migrations/` (`0001_initial.sql`, …). On start-up, the files a database hasn't had yet are applied in order, and `PRAGMA user_version` records the last one. To change the schema, add the next numbered file; never edit one that has been released. A database from a newer version of the game is refused rather than misread.

## Deploying

See [`docs/deploy.md`](docs/deploy.md). The game runs on Fly.io (or any Docker host) with HTTPS, JSON logs, health checks, nightly off-machine backups and optional Sentry error reports. The files involved are [`Dockerfile`](Dockerfile), [`fly.toml`](fly.toml) and [`deploy/`](deploy/).

## Code layout

Everything is in the `friendslop` package:

| File | Contents |
|---|---|
| `rules.py` | constants and pure helpers (movement, ranges, costs) |
| `mapfile.py` | reading and writing map files |
| `mapcheck.py` | checking that a map is playable: the key chain, relics, distances |
| `mapgen.py` | generating mirrored maps from a seed |
| `game.py` | game state and actions; returns results or raises `ActionRefused`; no I/O or text |
| `db.py` | SQLite storage: schema migrations, one transaction per action, event log, backup and check |
| `migrations/` | the numbered SQL schema files |
| `storage.py` | the old JSON save format, used to import saves from earlier versions |
| `admin.py` | the `friendslop-admin` command: create-game, generate-map, check-map, reset-secret, import, backup, restore, check |
| `auth.py` | secrets, tokens (stored only as hashes) and who may do what |
| `text.py` | messages for players |
| `commands.py` | parsing `:` commands |
| `views.py` | read-only views of the game for one team |
| `service.py` | the single owner of a running game: locking, storing each change, the event log |
| `server.py` | REST API over `service.py` (Flask): routes, auth checks, errors, rate limits |
| `api.py` | the API's request and response shapes (pydantic models) |
| `openapi.py` | the OpenAPI 3.1 spec served at `/v1/openapi.json`, built from `api.py` |
| `ratelimit.py` | the token-bucket rate limiter |
| `config.py` | production settings from environment variables, and JSON logging |
| `serve.py` | `friendslop-serve`: starts gunicorn, or waits in maintenance mode |
| `wsgi.py`, `gunicorn_conf.py` | the production app (from the settings) and gunicorn's configuration |
| `backups.py` | the nightly backup thread and the upload to an S3-compatible bucket |
| `client.py` | HTTP client for `server.py` (standard library only) and the saved login |
| `tui.py` | the curses terminal UI; draws from views, local or over HTTP |
| `cli.py` | the `friendslop` command: login, logout, online and local play (also `python -m friendslop`) |
| `maps/sample-map.txt` | the sample map |

Tests are in `tests/`; the production-readiness plan is in [`tasks/production-readiness.md`](tasks/production-readiness.md).

## Development checks

These are the same checks CI runs on every push and pull request (`.github/workflows/ci.yml`):

```
uv run ruff check .              # lint
uv run ruff format .             # format (CI runs it with --check)
uv run mypy                      # type-check the core modules (listed in pyproject.toml)
uv run python -m unittest        # tests
uv run coverage run -m unittest && uv run coverage report   # tests with coverage; fails below 83%
```

Time-based rules must take the time from `GameService.now()`, not `datetime.now()`. Tests pass a `FakeClock` (`tests/helpers.py`) to control time.
