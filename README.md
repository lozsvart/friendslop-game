# Friendslop prototype

A playable prototype of the Friendslop game (see [`friendslop-game-design.md`](friendslop-game-design.md)): two team-A players explore the sample map, pick up and throw items, deliver them to base, and race to bring home 4 relics. You can play it in the terminal, or run it as a REST API server that terminals and scripts connect to.

Not in this prototype yet: stealing, outposts, team B, and the 14-day deadline.

## Playing in the terminal

The terminal game needs only Python 3 (standard library).

```
python3 friendslop.py            # continue the saved game (or start one)
python3 friendslop.py --new      # start over at base A
python3 friendslop.py --no-ap    # play without action points (nothing costs AP)
python3 friendslop.py --server http://127.0.0.1:8000   # play a game that server.py runs
```

Without `--server`, the terminal runs the game itself (local mode). With `--server`, the server owns the game and the terminal is one of its clients. Changes made through the REST API or other terminals show up within a fraction of a second.

The game is saved to `friendslop-state.json` after every action. Only one process can have the save open at a time: local mode refuses to start while the server has the game open.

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
| Tab | switch character (Shift+Tab: back) |
| `:` | enter a command (Enter runs it, Esc cancels) |
| Esc | clear a half-typed count |
| `:q` | quit (also `:q!`, `:wq`, `:x`); the game is saved after every action |

### Commands

| Command | Effect |
|---|---|
| `:pick` | pick up the item on the character's tile (one item at a time) |
| `:drop` | drop the carried item on the character's tile |
| `:throw [who]` | throw the carried item to a teammate (name or number) within 7 − weight king-moves; with two players, `who` can be left out |
| `:throw base` | throw the carried item onto base A, delivering it |
| `:turn` | end the day: every player gets +20 AP (up to the AP cap) |

## Rules in this prototype

**Action points.** Each player starts with 20 AP.
- Moving costs the terrain cost of the tile you step onto (plains 1, forest/hills 2), plus the weight of the item you carry.
- Picking up costs 1 and throwing costs 2. Dropping, catching and delivering are free.
- Unspent AP banks up to the cap: 40, plus 5 for each satchel delivered.

**Delivery.** Bring an item to base A in one of three ways: walk onto the base carrying it, catch it while standing there, or throw it onto the base. The item is used up and gives the team its effect:

| Item | Effect |
|---|---|
| rope / pickaxe / bridge kit | the team can cross rivers / rock walls / chasms |
| vision lens | +1 vision radius (stacks) |
| satchel | +5 AP cap |
| boots, toolkit | no effect yet (the design doc doesn't define one) |
| relic | counts towards the win: deliver 4 relics and team A wins |

## REST API

The server needs Flask; the terminal game doesn't.

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python server.py [--host 127.0.0.1] [--port 8000] [--state PATH] [--new] [--no-ap]
```

The server owns the game: it keeps it in memory, saves after every change, and terminals connect to it as clients with `python3 friendslop.py --server http://127.0.0.1:8000`. `--new` and `--no-ap` are server options in this mode.

All endpoints use JSON. Refused actions answer 409 with `{"ok": false, "error": ...}`. Unknown players and teams answer 404, and malformed requests answer 400.

| Endpoint | Body | Purpose |
|---|---|---|
| `GET /teams/<team>/map` | | team A's view; `?` marks unseen tiles |
| `GET /events?since=N` | | changes after version N, for clients to follow along |
| `POST /players/<name>/move` | `{"steps": ["ne", "e"]}` | move; stops at the first refused step |
| `POST /players/<name>/pick` | | pick up |
| `POST /players/<name>/drop` | | drop |
| `POST /players/<name>/throw` | `{"target": "bob" \| "2" \| "base"}` | throw |
| `POST /players/<name>/command` | `{"line": "throw base"}` | same syntax as the `:` line |
| `POST /turn` | | end the day |

Directions are `n ne e se s sw w nw`. An optional `X-Client` header names the caller in events (default `api`).

```
curl -s localhost:8000/teams/a/map
curl -X POST localhost:8000/players/bob/move -H 'Content-Type: application/json' \
     -d '{"steps": ["se", "se"]}'
```

There is no authentication yet, so the server only listens on localhost unless `--host` says otherwise.

## Map files

The map is read from `sample-map.txt`. It has two sections. Lines starting with `;` are comments (`#` is a rock wall, so it can't start a comment), and blank lines are ignored.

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

## Code layout

| File | Contents |
|---|---|
| `rules.py` | constants and pure helpers (movement, ranges, costs) |
| `mapfile.py` | reading map files |
| `game.py` | game state and actions; returns results or raises `ActionRefused`; no I/O or text |
| `storage.py` | saving and loading the game as JSON |
| `text.py` | messages for players |
| `commands.py` | parsing `:` commands |
| `views.py` | read-only views of the game for one team |
| `service.py` | the single owner of a running game: locking, saving, event log |
| `server.py` | REST API over `service.py` (Flask) |
| `client.py` | HTTP client for `server.py` (standard library only) |
| `tui.py` | the curses terminal UI; draws from views, local or over HTTP |
| `friendslop.py` | the terminal game's entry point |

## Tests

```
python3 -m unittest              # everything except the API tests (skipped without Flask)
.venv/bin/python -m unittest     # everything, including the API tests
```
