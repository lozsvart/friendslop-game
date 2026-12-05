"""gunicorn settings for the production server (used by `friendslop-serve`).

One worker process, because the game lives in memory in one process and the
database lock is per process; threads serve requests concurrently (the game
service serialises changes itself).
"""

import os

from friendslop import wsgi

bind = f"0.0.0.0:{os.environ.get('PORT', '8080')}"
workers = 1
worker_class = "gthread"
threads = int(os.environ.get("FRIENDSLOP_THREADS", "8"))
timeout = 30
graceful_timeout = 20  # finish in-flight requests on deploys and restarts
keepalive = 5
accesslog = None  # friendslop logs each request itself, as JSON (friendslop.requests)
errorlog = "-"
loglevel = os.environ.get("FRIENDSLOP_LOG_LEVEL", "info").lower()
logconfig_dict = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "friendslop.config.JsonFormatter"}},
    "handlers": {
        "stderr": {"class": "logging.StreamHandler", "formatter": "json", "stream": "ext://sys.stderr"}
    },
    # gunicorn merges this with its defaults, so the root logger must be defined here too.
    "root": {"handlers": ["stderr"], "level": loglevel.upper()},
    "loggers": {
        "gunicorn.error": {"handlers": ["stderr"], "level": loglevel.upper(), "propagate": False},
        "gunicorn.access": {"handlers": ["stderr"], "level": "WARNING", "propagate": False},
    },
}


def worker_exit(server, worker):
    wsgi.shutdown()
