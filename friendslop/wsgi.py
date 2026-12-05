"""The production app, configured from the environment (see config.py).

gunicorn loads it with the factory `friendslop.wsgi:create_app_from_env()`; the
`friendslop-serve` command does that for you. The game runs in one worker
process (the game lock is per process), with threads for concurrent requests.
"""

import logging

from .backups import BackupScheduler, S3Uploader
from .config import Settings, setup_logging
from .mapfile import SAMPLE_MAP_FILE, load_map
from .openapi import APP_VERSION
from .server import create_app
from .service import GameService

log = logging.getLogger("friendslop.wsgi")

_running: dict = {}  # what shutdown() needs to stop: the service and the backup thread


def init_sentry(dsn, environment="production"):
    """Report errors (including logged exceptions) to Sentry. Returns whether it's on."""
    try:
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration
    except ImportError:
        log.warning("SENTRY_DSN is set but sentry-sdk isn't installed (install the deploy extra)")
        return False
    sentry_sdk.init(
        dsn=dsn,
        integrations=[FlaskIntegration()],
        release=f"friendslop@{APP_VERSION}",
        environment=environment,
        send_default_pii=False,  # no client addresses, cookies or Authorization headers
        traces_sample_rate=0,
    )
    return True


def create_app_from_env(settings=None):
    settings = settings or Settings.from_env()
    setup_logging(settings.log_level, settings.log_format)
    if settings.sentry_dsn:
        init_sentry(settings.sentry_dsn)
    grid, map_items = load_map(SAMPLE_MAP_FILE)
    service = GameService(
        settings.db,
        grid,
        map_items,
        ap_enabled=settings.ap_enabled,
        create_if_missing=False,
        admin_secret=settings.admin_secret,
    )
    _running["service"] = service
    if not service.can_log_in() and not settings.admin_secret:
        log.warning("no player has a login secret yet: run friendslop-admin reset-secret --all --admin")
    if settings.backup_at:
        uploader = S3Uploader(settings.backup_bucket) if settings.backup_bucket else None
        _running["backups"] = BackupScheduler(settings, service.now, uploader).start()
    log.info(
        "friendslop is up",
        extra={"app_version": APP_VERSION, "db": str(settings.db), "game_version": service.version},
    )
    return create_app(service, proxies=settings.proxies)


def shutdown():
    """Stop the backup thread and release the game (gunicorn calls this when the worker exits)."""
    scheduler = _running.pop("backups", None)
    if scheduler:
        scheduler.stop()
    service = _running.pop("service", None)
    if service:
        service.close()
        log.info("friendslop stopped")
