# Friendslop prototype

A playable prototype of the Friendslop game (see [`friendslop-game-design.md`](friendslop-game-design.md)): two teams of four explore the sample map from opposite corners, pick up and throw items, deliver them to their base, and race to be the first to bring home 4 relics. You can play it in the terminal, or run it as a REST API server that terminals and scripts connect to.

Not in this prototype yet: stealing, guard and outposts, and the 14-day deadline. Progress towards production is tracked in [`tasks/production-readiness.md`](tasks/production-readiness.md).

## Setup

The project uses [uv](https://docs.astral.sh/uv/) and Python 3.12+ (pinned in `.python-version`). uv installs the right Python and the locked dependencies (`uv.lock`):

```
brew install uv                  # or see the uv docs for other systems
uv sync --all-extras             # creates .venv with Python 3.12, the server extra and dev tools
```

`uv run <command>` runs a command inside that environment.

## Playing in the terminal

The terminal game and client need only the standard library; Flask is only for the server (the `server` extra).

```
uv run friendslop                # continue the saved game (or start one), playing team A
uv run friendslop --team b       # play team B
uv run friendslop --new          # start a new game
uv run friendslop --no-ap        # play without action points (nothing costs AP)
uv run friendslop --db PATH      # use another game database
uv run friendslop --server http://127.0.0.1:8000   # play a game that friendslop-server runs
```

`python -m friendslop` works too.

A terminal plays one team: Tab cycles through that team's four players, numbered 1–4 on the map. Players of the other team show as `x` when they stand on a tile your team can see.

Without `--server`, the terminal runs the game itself (local mode). With `--server`, the server owns the game and the terminal is one of its clients. Changes made through the REST API or other terminals show up within a fraction of a second.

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

The server needs Flask (the `server` extra, installed by `uv sync --all-extras`); the terminal game doesn't.

```
uv run friendslop-server [--host 127.0.0.1] [--port 8000] [--db PATH] [--new] [--no-ap]
```

The server owns the game: it keeps it in memory, saves after every change, and terminals connect to it as clients with `uv run friendslop --server http://127.0.0.1:8000`. `--new` and `--no-ap` are server options in this mode.

All endpoints use JSON. Refused actions answer 409 with `{"ok": false, "error": ...}`. Unknown players and teams answer 404, and malformed requests answer 400.

| Endpoint | Body | Purpose |
|---|---|---|
| `GET /teams/<team>/map` | | the team's view (`a` or `b`): `?` marks unseen tiles; enemies are listed only on seen tiles |
| `GET /events?since=N&team=T` | | changes after version N, for clients to follow along; with `team`, only that team's events and new days |
| `POST /players/<name>/move` | `{"steps": ["ne", "e"]}` | move; stops at the first refused step |
| `POST /players/<name>/pick` | | pick up |
| `POST /players/<name>/drop` | | drop |
| `POST /players/<name>/throw` | `{"target": "bob" \| "2" \| "base"}` | throw |
| `POST /players/<name>/command` | `{"line": "throw base"}` | same syntax as the `:` line |
| `POST /turn` | | start the next day now (admin/debug) |

Directions are `n ne e se s sw w nw`. An optional `X-Client` header names the caller in events (default `api`).

```
curl -s localhost:8000/teams/a/map
curl -X POST localhost:8000/players/bob/move -H 'Content-Type: application/json' \
     -d '{"steps": ["se", "se"]}'
```

There is no authentication yet, so the server only listens on localhost unless `--host` says otherwise.

## Map files

The map is read from `friendslop/maps/sample-map.txt`. It has two sections. Lines starting with `;` are comments (`#` is a rock wall, so it can't start a comment), and blank lines are ignored.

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
| `import FILE.json [--force]` | load an old JSON save; `--force` replaces a game already in the database |
| `backup [--dir backups] [--keep 14]` | copy the database to `backups/friendslop-YYYYmmdd-HHMMSS.db` and keep the newest 14; safe while the game is running |
| `restore BACKUP` | replace the database with a backup; the current file is kept as `friendslop.db.before-restore-…` |
| `check` | integrity check plus a summary (schema, day, players, version) |

`import` and `restore` refuse to run while the game is open, so stop the server (and local terminals) first.

**Nightly backup.** Run `backup` from cron on the machine that hosts the game, e.g. at 03:00:

```
0 3 * * * cd /path/to/game && /path/to/uv run friendslop-admin backup --keep 14 >> backups/backup.log 2>&1
```

Each backup is checked right after it's written. Copying the `backups/` folder off the machine is part of Phase 5 (deployment).

**Restoring a backup:**
1. Stop the server and any terminal playing in local mode.
2. Optionally run `uv run friendslop-admin check --db backups/friendslop-….db` to look at the backup first.
3. Run `uv run friendslop-admin restore backups/friendslop-….db`.
4. Start the server again. The game continues from the backup, and actions after the backup are lost. The replaced database stays next to it until you delete it.

**Schema changes.** The schema is defined by numbered SQL files in `friendslop/migrations/` (`0001_initial.sql`, …). On start-up, the files a database hasn't had yet are applied in order, and `PRAGMA user_version` records the last one. To change the schema, add the next numbered file; never edit one that has been released. A database from a newer version of the game is refused rather than misread.

## Code layout

Everything is in the `friendslop` package:

| File | Contents |
|---|---|
| `rules.py` | constants and pure helpers (movement, ranges, costs) |
| `mapfile.py` | reading map files |
| `game.py` | game state and actions; returns results or raises `ActionRefused`; no I/O or text |
| `db.py` | SQLite storage: schema migrations, one transaction per action, event log, backup and check |
| `migrations/` | the numbered SQL schema files |
| `storage.py` | the old JSON save format, used to import saves from earlier versions |
| `admin.py` | the `friendslop-admin` command: import, backup, restore, check |
| `text.py` | messages for players |
| `commands.py` | parsing `:` commands |
| `views.py` | read-only views of the game for one team |
| `service.py` | the single owner of a running game: locking, storing each change, the event log |
| `server.py` | REST API over `service.py` (Flask) |
| `client.py` | HTTP client for `server.py` (standard library only) |
| `tui.py` | the curses terminal UI; draws from views, local or over HTTP |
| `cli.py` | the terminal game's entry point (`friendslop` command; also `python -m friendslop`) |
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
