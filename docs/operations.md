# Running a game: operations runbook

The step-by-step procedures for whoever runs the game. Setting the server up for the first time is in [deploy.md](deploy.md); the rules players see are in [playing.md](playing.md).

**Two kinds of command:**
- **`fly …` commands** are for the usual Fly.io setup. On another host, use the Docker or shell equivalent from [deploy.md](deploy.md#running-the-image-elsewhere).
- **`friendslop-admin` commands** run on the server machine (`fly ssh console -C "friendslop-admin …"`).
  - `create-game`, `reset-secret`, `import` and `restore` need the game closed, which means maintenance mode (see below).
  - `backup` and `check` work any time.

## Quick reference

| Task | How |
|---|---|
| Is it up? | `curl https://<app>.fly.dev/healthz` → `{"ok": true, …}` |
| Logs | `fly logs` (JSON lines; `friendslop.requests` is one line per request) |
| Score | `curl -H "Authorization: Bearer $ADMIN_SECRET" https://<app>.fly.dev/v1/scoreboard` |
| Database check | `fly ssh console -C "friendslop-admin check"` |
| Backup now | `fly ssh console -C "su friendslop -s /bin/sh -c 'friendslop-admin backup'"` |
| Maintenance on / off | `fly secrets set FRIENDSLOP_MAINTENANCE=1` / `fly secrets unset FRIENDSLOP_MAINTENANCE` |

`$ADMIN_SECRET` is the admin secret: either the `FRIENDSLOP_ADMIN_SECRET` Fly secret or the one `create-game` printed.

## Start and stop

- **Stop (planned downtime):** `fly machine stop`. Terminals show "Server unreachable, retrying…" and reconnect by themselves when it's back. Nothing is lost: every action is already saved.
- **Start:** `fly machine start`. The server picks up where it stopped. Days that began while it was stopped are applied on start: everyone gets their daily AP.
- **Restart:** `fly machine restart` (or `fly apps restart`).
- **Maintenance mode:** the machine runs, but without the game, so admin commands can open the database.
  ```
  fly secrets set FRIENDSLOP_MAINTENANCE=1
  fly ssh console -C "friendslop-admin …"
  fly secrets unset FRIENDSLOP_MAINTENANCE
  ```
  While it's on, `/healthz` doesn't answer, so expect your uptime monitor to complain. Tell the players first if it'll take more than a minute.
- **New version:** `fly deploy`. It causes a few seconds of downtime and applies schema changes automatically. Take a backup first if the release has a new file in `friendslop/migrations/`.

## Backups and restore

**What exists:**
- **Nightly backups:** written at 03:00 (game time) to `/data/backups/friendslop-YYYYmmdd-HHMMSS.db`, keeping the newest 7.
- **Off-machine copies:** with a bucket configured, each one is also copied to `s3://<bucket>/backups/`.
- **Fly snapshots:** Fly's own daily volume snapshots (`fly volumes snapshots list`).

**Checking that backups happen:** `fly logs | grep "backup written"`. With Sentry set up, a failed backup also arrives there as "nightly backup failed". It's worth looking once a week.

**Taking a backup by hand**, e.g. before a risky change:
```
fly ssh console -C "su friendslop -s /bin/sh -c 'friendslop-admin backup'"
```

**Restoring:** this puts the whole game back to the time of the backup. Every move since then is lost, so tell the players.
1. Pick the backup: `fly ssh console -C "ls -l /data/backups"`. Check it if you like: `fly ssh console -C "friendslop-admin check --db /data/backups/friendslop-….db"`.
2. If it's only in the bucket: download it and upload it with `fly ssh sftp shell` (`put friendslop-….db /data/backups/`).
3. Turn on maintenance mode: `fly secrets set FRIENDSLOP_MAINTENANCE=1`.
4. Restore and check:
   ```
   fly ssh console -C "friendslop-admin restore /data/backups/friendslop-….db"
   fly ssh console -C "friendslop-admin check"
   ```
5. Turn maintenance mode off: `fly secrets unset FRIENDSLOP_MAINTENANCE`.

The replaced database is kept as `/data/friendslop.db.before-restore-…`. Delete it once you're sure: `fly ssh console -C "rm /data/friendslop.db.before-restore-…"`.

Logins survive a restore only if they existed when the backup was taken. A player who logged in later gets "Your login no longer works"; they log in again with the same secret.

## Players and secrets

**A player lost their secret, or it leaked:** this gives the player a new secret. Their old secret stops working, and all their logged-in sessions are logged out.
```
fly secrets set FRIENDSLOP_MAINTENANCE=1
fly ssh console -C "friendslop-admin reset-secret alice"
fly secrets unset FRIENDSLOP_MAINTENANCE
```
Send the new secret privately; the player runs `friendslop login <url> <new secret>`.

**The admin secret leaked:**
- **The one `create-game` printed:** `friendslop-admin reset-secret --admin` (in maintenance mode).
- **The Fly secret:** `fly secrets set FRIENDSLOP_ADMIN_SECRET=as_…`. This restarts the machine with the new value; no maintenance mode needed.

**Everyone needs new secrets** (e.g. after importing an old save): `friendslop-admin reset-secret --all --admin` in maintenance mode. It prints all the new secrets once.

**Adding or removing a player mid-game** isn't supported yet. The roster is fixed when the game is created.

## Starting a game

1. Write `players.csv` (`name,team` header, one player per line, teams `a` and `b`, 1–8 players each). Copy it over: `fly ssh sftp shell`, then `put players.csv /data/players.csv`.
2. Turn on maintenance mode: `fly secrets set FRIENDSLOP_MAINTENANCE=1`.
3. Create the game:
   ```
   fly ssh console -C "friendslop-admin create-game --players /data/players.csv"
   ```
   **Choosing the map:**
   - Without `--map`, the game uses the sample map.
   - `--map /data/map.txt` uses a map file you've uploaded (with `put`, like the CSV).
   - To make your own map, start from `uv run friendslop-admin generate-map --out map.txt` on your own machine. It gives random terrain without items; add the items by hand, and try the map with `uv run friendslop --local --new --map map.txt`.
   - Keep the map file with the game's records.
   Add `--force` to replace a running game; take a backup first. It prints every player's secret once. Save them in a password manager and send each player their own, together with [playing.md](playing.md) and the server URL.
4. Turn maintenance mode off: `fly secrets unset FRIENDSLOP_MAINTENANCE`.

## Ending a game early

The game ends on its own when a team delivers its 4th relic; the scoreboard then shows the winner. There's no other way for it to end, so to stop a game before that:

1. **Settle the result:** look at the score (`/v1/scoreboard`). The game has no rule for this, so agree on one with the players, e.g. more relics delivered wins, then more items delivered (`items_delivered`).
2. **Take a final backup and keep it off the machine:**
   ```
   fly ssh console -C "su friendslop -s /bin/sh -c 'friendslop-admin backup --keep 0'"
   fly ssh sftp get /data/backups/friendslop-….db ./friendslop-final.db
   ```
3. **Announce the result** to the players.
4. **Stop the game.** Either `fly machine stop` (the game can be resumed later), or turn on maintenance mode and leave it on (the server keeps running without the game).
5. **Starting the next game:** follow [Starting a game](#starting-a-game) with `--force`, which replaces the old game and its event log. The final backup keeps the old one.

## When something's wrong

| Symptom | Likely cause | What to do |
|---|---|---|
| `/healthz` doesn't answer | maintenance mode is on, or the machine is stopped | `fly status`; `fly logs` says "not serving the game: …" with the reason |
| `fly logs` says "There is no game in /data/friendslop.db yet" | a new volume, or the game was never created | [Starting a game](#starting-a-game) |
| `/healthz` returns 503 | the database check failed | `fly ssh console -C "friendslop-admin check"`; if it reports damage, [restore](#backups-and-restore) the latest backup |
| "is open in another process" from an admin command | the server is running | turn maintenance mode on first |
| Players get "Your login no longer works" | their secret was reset, or a restore went back before their login | they log in again (with a new secret, if it was reset) |
| Players are rate-limited at login | many wrong secrets from one address (5 tries, then one per 10 s) | wait a minute; check `fly logs` for `POST /v1/auth 401` floods |
| `nightly backup failed` in the logs or Sentry | disk full, or bucket credentials | `fly ssh console -C "df -h /data"`; `fly secrets list` for the `AWS_*` / `BUCKET_NAME` values |
