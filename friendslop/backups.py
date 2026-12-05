"""Nightly backups while the server runs, copied off the machine.

Fly.io machines have no cron, so the server itself takes the nightly backup: a
background thread wakes at FRIENDSLOP_BACKUP_AT (in the game's time zone), runs
the same online backup as `friendslop-admin backup`, and, if a bucket is
configured, uploads the file to S3-compatible storage (on Fly: Tigris, which
`fly storage create` sets up, including the AWS_* credentials boto3 reads).
"""

import logging
import threading
from datetime import datetime, timedelta

from . import admin

log = logging.getLogger("friendslop.backups")


def next_backup(now: datetime, at, tz) -> datetime:
    """The next time the clock in tz shows `at` after now (now must be timezone-aware)."""
    local = now.astimezone(tz)
    candidate = datetime.combine(local.date(), at, tzinfo=tz)
    if candidate <= local:
        candidate = datetime.combine(local.date() + timedelta(days=1), at, tzinfo=tz)
    return candidate


class S3Uploader:
    """Copies backups to an S3-compatible bucket with boto3 (part of the `deploy` extra)."""

    def __init__(self, bucket, prefix="backups/"):
        import boto3  # type: ignore[import-untyped]  # only needed when a bucket is configured

        self.bucket = bucket
        self.prefix = prefix
        self.client = boto3.client("s3")

    def upload(self, path):
        key = f"{self.prefix}{path.name}"
        self.client.upload_file(str(path), self.bucket, key)
        return f"s3://{self.bucket}/{key}"


def run_backup(settings, now=None, uploader=None):
    """Back up the database now, and upload the copy if there's an uploader. Returns the local file."""
    path = admin.backup(settings.db, settings.backup_dir, keep=settings.backup_keep, now=now)
    log.info("backup written", extra={"backup": str(path)})
    if uploader:
        where = uploader.upload(path)
        log.info("backup uploaded", extra={"backup": str(path), "uploaded_to": where})
    return path


class BackupScheduler:
    """A daemon thread that runs run_backup every day at settings.backup_at."""

    def __init__(self, settings, clock, uploader=None):
        self.settings = settings
        self.clock = clock  # () -> aware datetime, e.g. GameService.now
        self.uploader = uploader
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="friendslop-backups", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=5)

    def _loop(self):
        while not self._stop.is_set():
            due = next_backup(self.clock(), self.settings.backup_at, self.settings.timezone)
            log.info("next backup scheduled", extra={"at": due.isoformat()})
            # Wake at least hourly: a sleeping machine or a clock jump shouldn't skip a night.
            while not self._stop.is_set() and self.clock() < due:
                self._stop.wait(min(3600.0, max(1.0, (due - self.clock()).total_seconds())))
            if self._stop.is_set():
                return
            try:
                run_backup(self.settings, uploader=self.uploader)
            except Exception:
                log.exception("nightly backup failed")  # reaches Sentry too, if it's set up
