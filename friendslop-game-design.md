# Friendslop game: design v0.4

A two-team, asynchronous, REST-API-only exploration game for coworkers. A few minutes of play per day, about two weeks per game.

## Decisions so far
- 4 players per team (8 total).
- Map is 25x25.
- Movement is 8-direction. Diagonal steps cost the same as straight steps, and all distances (throw range, sanctuary radius, vision) are measured in king-moves (Chebyshev distance: the larger of the x and y differences).
- Stealing is allowed from day 1. The 24h per-item steal cooldown is considered enough to prevent ping-pong over the centre relic.
- Win condition is relic-based only. There is a deadline fallback, but no separate score race.
- Relics are discovered, not visible from the start.
- No Slack digest.
- No fatigue. Cooperation comes from throwing items to teammates (see below).
- Throw range is 7 - weight.
- Throws cannot be intercepted. Contesting the catcher's tile is the only counter-play.

## Core loop
1. Each player gets 20 AP per day. Unspent AP banks up to a cap of 40. Reset at 06:00 Europe/Budapest, computed lazily on each request.
2. Players explore from their base, reveal tiles (shared team fog of war), pick up items, and carry them back to base.
3. Items only take effect once delivered to the team's base.
4. Keys unlock obstacle types for the whole team. Relics are the win condition.

## Map
- 25x25 grid, mirrored, bases in opposite corners. With 8-direction movement the centre is 12 steps from each base on open terrain.
- Terrain move cost: plains 1, rough (forest/hills) 2. The cost depends on the tile you step onto, not on the direction.
- Obstacles: river (needs rope), rock wall (needs pickaxe), chasm (needs bridge kit). Delivering the key to base unlocks that obstacle type for the team.
- Diagonal steps may not cut between two blocked tiles (no squeezing through a corner where both neighbouring tiles are obstacles).
- Each side has its own keys on its half. The centre holds a few contested one-of-a-kind items.
- Tier gating: better items and all relics sit behind higher-tier obstacles.
- Items, including relics, are hidden until a tile with the item enters your team's vision. /map only lists items on tiles your team has seen.

## Win condition
- 7 relics: 3 behind gates on each team's half, 1 in the centre.
- First team to deliver 4 wins. Enemy relics can be carried to your own base and count for you.
- At the deadline (about 14 days), the team with more delivered relics wins. Tie-break: total items delivered.

## Cooperation: throwing and supply lines
- Items have weight 0 to 3. Relics weigh 3. A player carries one item at a time.
- Carrying costs terrain cost + item weight per tile. There is no fatigue.
- **Throw:** a player can throw the item they carry to a tile within range, if a teammate is standing on that tile.
  - Range = 7 - weight tiles, measured in king-moves (a relic flies 4 tiles).
  - Cost: 2 AP flat for the thrower.
  - Catching is automatic and free: the item goes into the catcher's inventory, even if the catcher is offline. If the catcher already carries an item, the throw fails.
  - Your own base tile accepts throws. The item counts as delivered.
  - Obstacles between thrower and catcher do not block a throw. Only the catcher's tile matters.
  - A throw needs a teammate on the target tile, so nobody can leapfrog an item alone.
  - Throws are never intercepted in flight. An enemy's only option is to contest the catcher's tile.
- Throwing moves items, not people. Keys still gate who can reach and pick up an item, so a relic behind a gate still needs someone to get through it. Once picked up, it can cross a river or chasm to a teammate on the far side.
- Example, weight-3 relic carried 12 tiles on plains:

| Approach | AP cost |
|---|---|
| Solo carry (4 AP per tile) | 48 AP |
| 3 throws (6 AP) + 1 pickup | 7 AP |

- The catchers must first walk into position: about 12 AP of unencumbered walking, once. After that, a standing supply line moves every later item on that route for about 7 AP.
- Players stay on their tile after acting, which is what makes this asynchronous. A chain may take a few days depending on when people log in.
- Supply lines are strung out and can be raided or cut: an outnumbered catcher leaves the item exposed.

## Stealing (day 1)
- A tile's controller is the team with more players on it. Empty tiles are uncontrolled.
- You can steal an item from a tile (carried or dropped) if your team has more players on it than the owner's team, or the owner's team has none.
- Cost 3 AP. The stolen item goes to the thief and must be carried home (the thief pays the carry cost).
- Anti-grief rules (tune in playtests):
  - Base sanctuary: no stealing within 2 king-moves of a team's own base.
  - Per-item steal cooldown of 24h after it changes hands.
  - Outposts (build cost 10 AP) are defended tiles that need +1 extra player to contest.

## AP cost table (initial)
| Action | AP |
|---|---|
| Move (any of 8 directions) | terrain cost of the destination tile (+ item weight if carrying) |
| Pick up | 1 |
| Drop | 0 |
| Throw (to a teammate in range) | 2 |
| Catch | free (automatic) |
| Guard (hold tile, counts as presence bonus until next reset) | 2 |
| Steal | 3 |
| Build outpost | 10 |
| Look/scan | free (revealed automatically on move) |

## Bonuses delivered to base (examples)
- +5 AP cap, bigger vision radius, -1 item weight (which also adds +1 throw range), outpost discount.

## API sketch
| Endpoint | Purpose |
|---|---|
| POST /auth | Exchange a player secret for a token |
| GET /me | Position, AP, inventory, team |
| GET /map | Tiles your team has discovered, and the items on them |
| POST /move | Path of steps (each one of 8 directions). Applies as many as AP allows and returns where you stopped |
| POST /pickup, /drop, /guard, /steal, /build | Actions on the current tile |
| POST /throw | Throw the carried item to a target tile (needs a teammate there, within range) |
| GET /events?since= | Event feed |
| GET /scoreboard | Relics delivered per team |
| POST /team/chat, /team/markers | Team coordination |

Delivery is automatic when you step onto your own base while carrying items, or when an item is thrown onto your base tile.

## Data model (SQLite)
- players(id, team, x, y, ap, ap_updated_at, token_hash)
- tiles(x, y, terrain, obstacle)
- items(id, kind, weight, x, y, carrier_id, stolen_at)
- team_unlocks(team, obstacle)
- team_vision(team, x, y)
- structures(id, team, kind, x, y)
- events(id, ts, team, kind, payload)

## Build order
1. Map generation with a mirrored layout and a seed.
2. Players, lazy AP and /move.
3. Items, pickup/drop and delivery.
4. Obstacles and key unlocks.
5. Throwing and catching.
6. Stealing and presence.
7. Events feed.
8. OpenAPI spec and a tiny CLI client.

## Open tuning questions
None right now. Revisit map size, steal cooldown and throw range after the first playtest.
