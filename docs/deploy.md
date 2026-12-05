# Deploying Friendslop on Fly.io

The server runs as one Fly.io machine with one volume.
- **Fly's proxy** terminates HTTPS and forwards to the app on port 8080.
- **The game** lives in an SQLite database on the volume (`/data/friendslop.db`).
- **The container** runs `friendslop-serve`: gunicorn with one worker process and eight threads (the game is held in memory by one process).

Files: [`Dockerfile`](../Dockerfile), [`fly.toml`](../fly.toml), [`deploy/entrypoint.sh`](../deploy/entrypoint.sh).

Everything below uses [`flyctl`](https://fly.io/docs/flyctl/install/) (`fly`), run from the project folder.

## First-time setup

1. **Create the app and its volume.** Pick a name and a region near the players (`fly platform regions`).
   Put the name in `fly.toml` (`app = "…"`) and set `primary_region` to the same region.
   ```
   fly apps create <name>
   fly volumes create friendslop_data --region ams --size 1
   ```
2. **Set the secrets.** The admin secret works as an admin login token, besides the one `create-game` prints. Maintenance mode makes the first start wait for the game to be created.
   ```
   fly secrets set --stage FRIENDSLOP_ADMIN_SECRET="as_$(openssl rand -base64 18 | tr '+/' '-_')"
   fly secrets set --stage FRIENDSLOP_MAINTENANCE=1
   ```
   Keep the admin secret somewhere safe, such as a password manager.
3. **Optional: off-machine backups.** This creates a Tigris bucket and sets `BUCKET_NAME` and the `AWS_*` credentials as secrets; the nightly backup then also uploads there:
   ```
   fly storage create
   ```
   To keep the bucket from growing forever, add a lifecycle rule in the Tigris dashboard, for example "delete `backups/` objects after 30 days".
4. **Optional: error reports.** Create a Sentry project and set its DSN: `fly secrets set --stage SENTRY_DSN=https://…`.
5. **Deploy.** In maintenance mode the machine starts but doesn't serve the game yet.
   ```
   fly deploy
   ```
6. **Create the game.** Copy the players list onto the volume, then create the game. This prints every login secret once; send each player their own.
   ```
   fly ssh sftp shell          # then: put players.csv /data/players.csv   (and exit)
   fly ssh console -C "friendslop-admin create-game --players /data/players.csv"
   ```
7. **Start serving.** This restarts the machine without maintenance mode:
   ```
   fly secrets unset FRIENDSLOP_MAINTENANCE
   curl https://<name>.fly.dev/healthz
   ```
   Players log in with `friendslop login https://<name>.fly.dev <secret>`.

To move an existing local game there, use `friendslop-admin import` or `restore` in step 6 instead of `create-game`. Copy the file over with `fly ssh sftp shell` first.

## Admin tasks: maintenance mode

`create-game`, `reset-secret`, `import` and `restore` need the game closed, so they run in maintenance mode:

```
fly secrets set FRIENDSLOP_MAINTENANCE=1                 # restarts without the server
fly ssh console -C "friendslop-admin reset-secret alice"  # or any other admin command
fly secrets unset FRIENDSLOP_MAINTENANCE                  # restarts serving the game
```

While in maintenance mode, `/healthz` doesn't answer, so expect a downtime alert. `fly logs` shows the reason every hour.

`backup` and `check` work while the game is running:

```
fly ssh console -C "friendslop-admin check"
fly ssh console -C "su friendslop -s /bin/sh -c 'friendslop-admin backup'"
```

Admin commands over `fly ssh` run as root, so files they create are owned by root. The container gives `/data` back to the game user on every start.

## Deploying a new version

```
fly deploy
```

`strategy = "immediate"` stops the old machine before the new one starts, so only one process ever has the game open. Expect a few seconds of downtime: terminals show "Server unreachable, retrying…" and then carry on. Schema migrations run automatically when the new version opens the database. Take a backup first if the release changes the schema (a new file in `friendslop/migrations/`).

## Backups and restore

There are three layers of backup:
1. **Nightly backup:** every night at `FRIENDSLOP_BACKUP_AT` (03:00 game time by default), the server writes `/data/backups/friendslop-YYYYmmdd-HHMMSS.db` and keeps the newest `FRIENDSLOP_BACKUP_KEEP` (7).
2. **Off-machine copy:** with a bucket configured, each nightly backup is also uploaded to `s3://<bucket>/backups/`. This is the copy that survives losing the volume.
3. **Fly snapshots:** Fly also takes its own daily volume snapshots (`fly volumes snapshots list`).

**Restoring:**
1. Put the machine in maintenance mode: `fly secrets set FRIENDSLOP_MAINTENANCE=1`.
2. If the backup is only in the bucket, copy it onto the volume first, e.g. download it locally and upload it with `fly ssh sftp shell`.
3. Restore it, then check: `fly ssh console -C "friendslop-admin restore /data/backups/friendslop-….db"`, followed by `friendslop-admin check`.
4. Leave maintenance mode: `fly secrets unset FRIENDSLOP_MAINTENANCE`.

The replaced database stays next to it as `friendslop.db.before-restore-…` until you delete it.

## Monitoring

- **Logs:** `fly logs`. Every line is a JSON object: gunicorn messages, start-up and shutdown, backups, and one `friendslop.requests` line per request (method, path, status, duration, client address, player). Tokens, secrets and request bodies are never logged. `/healthz` isn't logged.
- **Health:** Fly checks `/healthz` every 30 seconds and stops routing to an unhealthy machine. For alerts, add an external uptime monitor (UptimeRobot, Better Stack, …) on `https://<name>.fly.dev/healthz`. It answers 200 with `{"ok": true, …}`, or 503 when the database check fails.
- **Errors:** with `SENTRY_DSN` set, unexpected errors and failed backups go to Sentry, without personal data (no client addresses or Authorization headers).

## Settings

Set these in `fly.toml` (`[env]`) or, for secrets, with `fly secrets set`.

| Variable | Default | Meaning |
|---|---|---|
| `FRIENDSLOP_DB` | `/data/friendslop.db` (in the image) | the game database |
| `FRIENDSLOP_ADMIN_SECRET` | | an extra admin secret (a Fly secret) |
| `FRIENDSLOP_TIMEZONE` | `Europe/Budapest` | days start at 06:00 here; also the time zone of the nightly backup |
| `FRIENDSLOP_NO_AP` | | `1` makes every action free |
| `FRIENDSLOP_PROXIES` | `0` (`1` in `fly.toml`) | reverse proxies in front; their `X-Forwarded-For` gives the client address for rate limits and logs. Never set it higher than the real number, or clients could fake their address |
| `FRIENDSLOP_MAINTENANCE` | | `1` starts without the server, for admin commands |
| `FRIENDSLOP_BACKUP_AT` | `03:00` | nightly backup time (game time zone), or `off` |
| `FRIENDSLOP_BACKUP_KEEP` | `7` | local backups to keep |
| `FRIENDSLOP_BACKUP_DIR` | `backups/` next to the database | where backups go |
| `FRIENDSLOP_BACKUP_BUCKET` / `BUCKET_NAME` | | S3-compatible bucket for off-machine copies (credentials from the usual `AWS_*` variables) |
| `SENTRY_DSN` | | report errors to Sentry |
| `FRIENDSLOP_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `FRIENDSLOP_LOG_FORMAT` | `json` | `json` or `text` |
| `FRIENDSLOP_THREADS` | `8` | gunicorn threads |
| `PORT` | `8080` | the port to listen on |

## Running the image elsewhere

The image runs on any machine with Docker. Put a TLS-terminating proxy (Caddy, nginx, …) in front and set `FRIENDSLOP_PROXIES=1`:

```
docker build -t friendslop .
docker run -d --name friendslop -v friendslop_data:/data -p 127.0.0.1:8080:8080 \
    -e FRIENDSLOP_PROXIES=1 -e FRIENDSLOP_ADMIN_SECRET=as_… friendslop
```

Maintenance mode works the same way: start with `-e FRIENDSLOP_MAINTENANCE=1` and run admin commands with `docker exec friendslop friendslop-admin …`.
