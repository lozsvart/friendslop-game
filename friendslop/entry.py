"""Console-script entry points for the server commands.

They need the `server` extra (Flask, pydantic) and, for friendslop-serve, the
`deploy` extra (gunicorn). A player who installed only the terminal client
(`pipx install friendslop`) gets a clear message instead of an import error.
"""

import sys

HINTS = {
    "server": "pipx install 'friendslop[server]'   (or: uv sync --extra server)",
    "deploy": "pipx install 'friendslop[server,deploy]'   (or: uv sync --extra server --extra deploy)",
}


def _missing(command, extra, error):
    sys.exit(
        f"{command} needs more than the terminal client ({error.name} isn't installed). "
        f"Install it with:\n    {HINTS[extra]}"
    )


def server():
    try:
        from .server import main
    except ImportError as e:
        _missing("friendslop-server", "server", e)
    main()


def serve():
    try:
        import gunicorn  # noqa: F401  (checked here, used by the command friendslop-serve starts)

        from .serve import main
        from .wsgi import create_app_from_env  # noqa: F401  (needs the server extra)
    except ImportError as e:
        _missing("friendslop-serve", "deploy", e)
    main()
