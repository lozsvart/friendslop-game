# Playing Friendslop

Friendslop is a slow, two-team game for coworkers: a few minutes a day for about two weeks. Two teams start at their bases, usually in opposite corners of the map. You explore, pick up items, throw them to teammates and carry them home. The first team to bring home **4 relics** wins.

## Joining

You need Python 3.12 or newer and [pipx](https://pipx.pypa.io/) (or [uv](https://docs.astral.sh/uv/)).

1. **Install the game**, from the file or link your game admin gives you:
   ```
   pipx install friendslop-0.1.0-py3-none-any.whl       # a wheel file the admin sent you
   pipx install git+https://…/friendslop.git            # or straight from the repository
   ```
   With uv, use `uv tool install …` instead. Check it worked with `friendslop --version`.
2. **Log in** with the server address and the secret the admin sent you (it starts with `ps_`). Keep the secret to yourself: it's your login.
   ```
   friendslop login https://friendslop.example ps_…
   ```
   Your login is saved in `~/.config/friendslop/login.json`, readable only by you.
3. **Play:**
   ```
   friendslop
   ```
   A terminal of 80 columns × 36 rows shows the whole of a 25×25 map. A smaller terminal works too: the map scrolls to follow the player you're looking at.

`friendslop logout` forgets the login. If the game later says your login no longer works, ask the admin for a new secret and log in again.

## Your day

Every day at **06:00** (the game's time zone, usually Budapest) every player gets **+20 action points (AP)**. Unspent AP carries over, up to your team's cap (40 at first).

A typical day takes a few minutes:
1. **Start `friendslop`.** The message line tells you what happened while you were away, e.g. `While you were away (6 updates, :news): erin threw you the rope…`. Type `:news` to see the whole list.
2. **Look at the map** and the status line: day, relics, AP, what your team can cross.
3. **Spend your AP:** move, pick things up, pass them along to teammates, bring them home.
4. **Quit with `:q`.** Everything is saved as you go.

Your teammates play when it suits them. The map updates live while you're playing, and anything that happens to you while you're away (a teammate throwing you an item, say) is waiting in your news next time.

## The screen

```
    0 1 2 3 4 5 6 7 …
 0  A . . . : . . .         A, B   the two bases (yours is A for team A, B for team B)
 1  . 1 . f : . R .         1 2 3  your team's players; @ = several on one tile
 2  . . 2 f : . . .         x      a player of the other team (only where your team can see)
                            .      plains   f/h  forest/hills   ~ # :  river / rock wall / chasm
>*1 alice  (1, 1)    AP 18  carrying: rope (w1)    plains
  2 bob    (2, 2)    AP 20  carrying: -            plains
```

- **Unseen tiles** are blank. Your team shares what it has seen.
- **The player lines:** `*` marks you and `>` marks the player you're looking at. Tab moves the `>` to look at teammates; you always act as yourself.

## Keys

| Key | Action |
|---|---|
| `h` `j` `k` `l` | move left / down / up / right |
| `y` `u` `b` `n` | move up-left / up-right / down-left / down-right |
| `5l` | repeat a move (stops at the first step that isn't allowed) |
| Tab / Shift+Tab | look at the next / previous teammate |
| `:` | type a command (Enter runs it, Esc cancels) |
| Esc | clear a half-typed count |

| Command | What it does |
|---|---|
| `:pick` | pick up the item on your tile (you carry one item at a time) |
| `:drop` | drop what you carry |
| `:throw bob` / `:throw 2` | throw what you carry to a teammate, by name or number |
| `:throw base` | throw it onto your team's base |
| `:news` | what happened while you were away |
| `:q` | quit (also `:q!`, `:wq`, `:x`) |

## Rules

**Moving** costs the terrain of the tile you step onto: plains 1 AP, forest or hills 2 AP. Carrying something adds its weight: rope 1, pickaxe and bridge kit 2, relic 3, most other things 1. Picking up costs 1 AP and throwing 2 AP. Dropping, catching and delivering are free.

**Obstacles** block you until your team delivers the right tool to its base:

| Obstacle | Tool |
|---|---|
| river `~` | rope `r` |
| rock wall `#` | pickaxe `p` |
| chasm `:` | bridge kit `b` |

The tools are found in that order: the pickaxe lies behind a river, the bridge kit behind a rock wall, and your relics behind chasms.

**Throwing** is how a team moves heavy things cheaply.
- An item flies **7 − its weight** tiles in any direction (a relic: 4), over anything, to a teammate whose hands are empty.
- A chain of teammates can pass a relic home for a few AP instead of carrying it at 4 AP a step.
- Throwing onto your own base, or to a teammate standing on it, delivers the item.

**Delivering** an item means bringing it to your base: walk onto the base with it, or throw it there. The item is used up and gives your team its effect:
- **rope, pickaxe, bridge kit:** your team can cross that obstacle.
- **vision lens:** your team sees one tile further.
- **satchel:** your team's AP cap goes up by 5.
- **relic:** counts towards the win. Relics from the other team's half count too.

**Winning:** the first team to deliver 4 relics wins.

## Tips

- **Ropes and pickaxes come first:** without them, most of your half is out of reach.
- **Plan throwing chains:** two or three teammates spaced along the way home save a lot of AP. The catcher has to be standing there with empty hands, and players stay where they are between turns.
- **Watch for `x`:** the other team may be after the same centre relic.
- **Short on AP?** Wait for 06:00, when everyone tops up.

## Problems

| You see | What to do |
|---|---|
| `Your login no longer works…` | Ask the admin for a new secret, then `friendslop login …` again. |
| `Server unreachable, retrying...` | The server is restarting or down. The game reconnects on its own; nothing you did is lost. |
| `The server asked to slow down` | You pressed keys very fast; wait a second. |
| `Make the terminal at least …` | Make the window bigger. |
