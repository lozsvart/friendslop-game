"""`friendslop-serve`: start the production server (gunicorn), configured from the
environment (see config.py). This is what the Docker image and Fly.io run.

Before starting, it checks that there is a game to serve. When there isn't one,
or FRIENDSLOP_MAINTENANCE=1 is set, it doesn't start the server but stays up
idle, so you can log in to the machine (`fly ssh console`) and run admin
commands, which need the game closed: create-game, reset-secret, import, restore.
"""

import logging
import os
import signal
import sys
import threading

from .admin import legacy_hint
from .config import ConfigError, Settings, setup_logging
from .db import GameStore, SchemaTooNew
from .service import GameLocked, lock_game

log = logging.getLogger("friendslop.serve")

GUNICORN = [
    "gunicorn",
    "--config",
    "python:friendslop.gunicorn_conf",
    "friendslop.wsgi:create_app_from_env()",
]


def problem_with_game(settings):
    """Why the server can't start yet (as advice for the admin), or None if it can."""
    hint = legacy_hint(settings.db)
    if hint:
        return hint
    if not settings.db.exists():
        return (
            f"There is no game in {settings.db} yet. Create one: friendslop-admin create-game --players FILE"
        )
    try:
        handle = lock_game(settings.db)
    except GameLocked:
        return f"{settings.db} is open in another process (an admin command or a server)"
    try:
        store = GameStore(settings.db)  # also applies schema migrations
        try:
            if not store.has_game():
                return (
                    f"There is no game in {settings.db} yet. Create one:  "
                    "friendslop-admin create-game --players FILE.csv"
                )
        finally:
            store.close()
    except SchemaTooNew as e:
        return str(e)
    finally:
        handle.close()
    return None


def idle(reason):
    """Stay up without the server until stopped (SIGTERM/SIGINT), saying why every hour."""
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        log.warning("not serving the game: %s", reason, extra={"maintenance": True})
        stop.wait(3600)
    log.info("stopped")


def main(argv=None):
    try:
        settings = Settings.from_env()
    except ConfigError as e:
        sys.exit(f"friendslop-serve: {e}")
    setup_logging(settings.log_level, settings.log_format)
    if settings.maintenance:
        return idle("maintenance mode (FRIENDSLOP_MAINTENANCE=1): run admin commands, then unset it to serve")
    problem = problem_with_game(settings)
    if problem:
        return idle(problem + "; then restart")
    log.info("starting gunicorn", extra={"db": str(settings.db), "port": settings.port})
    os.execvp(GUNICORN[0], GUNICORN)


if __name__ == "__main__":
    main()
