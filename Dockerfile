# The Friendslop server, as run on Fly.io (see fly.toml and docs/deploy.md).
# The game lives in /data (a volume): the database, its lock and local backups.

FROM python:3.12-slim AS build
RUN pip install --no-cache-dir uv==0.13.13
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
# Dependencies first (cached until uv.lock changes), then the game itself.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra server --extra deploy --no-install-project
COPY friendslop ./friendslop
RUN uv sync --frozen --no-dev --extra server --extra deploy --no-editable

FROM python:3.12-slim
RUN groupadd --gid 10001 friendslop \
    && useradd --uid 10001 --gid friendslop --no-create-home --shell /usr/sbin/nologin friendslop \
    && mkdir -p /data && chown friendslop:friendslop /data
COPY --from=build /app/.venv /app/.venv
COPY deploy/entrypoint.sh /usr/local/bin/entrypoint.sh
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    FRIENDSLOP_DB=/data/friendslop.db \
    PORT=8080
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz', timeout=4)" || exit 1
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["friendslop-serve"]
