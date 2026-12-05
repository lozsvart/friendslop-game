"""Settings for running the server in production, read from environment variables.

FRIENDSLOP_DB               game database (default: friendslop.db)
FRIENDSLOP_ADMIN_SECRET     an admin secret that works besides the one in the database (e.g. a Fly secret)
FRIENDSLOP_TIMEZONE         the game's time zone: days start at 06:00 there (default: Europe/Budapest)
FRIENDSLOP_NO_AP            1 to make every action free
FRIENDSLOP_LOG_LEVEL        DEBUG, INFO (default), WARNING, ERROR
FRIENDSLOP_LOG_FORMAT       json (default) or text
FRIENDSLOP_PROXIES          how many reverse proxies stand in front (1 on Fly.io); their
                            X-Forwarded-For / -Proto headers are trusted for the client address
FRIENDSLOP_MAINTENANCE      1 to start without the server, so admin commands can run (see `friendslop-serve`)
FRIENDSLOP_BACKUP_DIR       where nightly backups go (default: backups next to the database)
FRIENDSLOP_BACKUP_AT        nightly backup time in the game's time zone, HH:MM (default 03:00), or "off"
FRIENDSLOP_BACKUP_KEEP      local backups to keep (default 7)
FRIENDSLOP_BACKUP_BUCKET    S3-compatible bucket to copy each backup to (or BUCKET_NAME, set by Fly's Tigris)
SENTRY_DSN                  report errors to Sentry (needs the `deploy` extra)
PORT                        port to listen on (default 8080)
"""

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "Europe/Budapest"


class ConfigError(Exception):
    """An environment variable has a value we can't use."""


def _flag(env, name):
    return env.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _int(env, name, default):
    value = env.get(name, "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, not {value!r}") from None


def timezone_from_env(env=None):
    """The game's time zone (FRIENDSLOP_TIMEZONE, default Europe/Budapest)."""
    env = os.environ if env is None else env
    name = env.get("FRIENDSLOP_TIMEZONE", "").strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(
            f"FRIENDSLOP_TIMEZONE {name!r} isn't a known time zone (e.g. Europe/Budapest)"
        ) from None


@dataclass
class Settings:
    db: Path = Path("friendslop.db")
    admin_secret: str | None = None
    timezone: ZoneInfo = field(default_factory=lambda: ZoneInfo(DEFAULT_TIMEZONE))
    ap_enabled: bool = True
    log_level: str = "INFO"
    log_format: str = "json"
    proxies: int = 0
    maintenance: bool = False
    backup_dir: Path = Path("backups")
    backup_at: time | None = time(3, 0)
    backup_keep: int = 7
    backup_bucket: str | None = None
    sentry_dsn: str | None = None
    port: int = 8080

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        db = Path(env.get("FRIENDSLOP_DB", "").strip() or "friendslop.db")
        level = (env.get("FRIENDSLOP_LOG_LEVEL", "").strip() or "INFO").upper()
        if level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
            raise ConfigError(f"FRIENDSLOP_LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR, not {level!r}")
        log_format = (env.get("FRIENDSLOP_LOG_FORMAT", "").strip() or "json").lower()
        if log_format not in ("json", "text"):
            raise ConfigError(f"FRIENDSLOP_LOG_FORMAT must be json or text, not {log_format!r}")
        backup_at_text = (env.get("FRIENDSLOP_BACKUP_AT", "").strip() or "03:00").lower()
        if backup_at_text == "off":
            backup_at = None
        else:
            try:
                backup_at = time.fromisoformat(backup_at_text)
            except ValueError:
                raise ConfigError(
                    f"FRIENDSLOP_BACKUP_AT must be HH:MM or off, not {backup_at_text!r}"
                ) from None
        backup_dir = env.get("FRIENDSLOP_BACKUP_DIR", "").strip()
        return cls(
            db=db,
            admin_secret=env.get("FRIENDSLOP_ADMIN_SECRET", "").strip() or None,
            timezone=timezone_from_env(env),
            ap_enabled=not _flag(env, "FRIENDSLOP_NO_AP"),
            log_level=level,
            log_format=log_format,
            proxies=_int(env, "FRIENDSLOP_PROXIES", 0),
            maintenance=_flag(env, "FRIENDSLOP_MAINTENANCE"),
            backup_dir=Path(backup_dir) if backup_dir else db.parent / "backups",
            backup_at=backup_at,
            backup_keep=_int(env, "FRIENDSLOP_BACKUP_KEEP", 7),
            backup_bucket=(env.get("FRIENDSLOP_BACKUP_BUCKET", "") or env.get("BUCKET_NAME", "")).strip()
            or None,
            sentry_dsn=env.get("SENTRY_DSN", "").strip() or None,
            port=_int(env, "PORT", 8080),
        )


# --- logging -------------------------------------------------------------------


class JsonFormatter(logging.Formatter):
    """One JSON object per line: time, level, logger, message, plus any `extra` fields."""

    STANDARD = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}

    def format(self, record):
        entry = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S") + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        entry.update(
            {k: v for k, v in vars(record).items() if k not in self.STANDARD and not k.startswith("_")}
        )
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


JsonFormatter.converter = __import__("time").gmtime  # timestamps in UTC, marked with Z


def setup_logging(level="INFO", log_format="json", stream=None):
    """Send all logs to stderr (or stream) in the chosen format, replacing other handlers."""
    handler = logging.StreamHandler(stream)
    if log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # the request log is ours (friendslop.requests)
    return handler
