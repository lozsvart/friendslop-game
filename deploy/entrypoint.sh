#!/bin/sh
# Runs as root only long enough to make /data writable for the game user, then
# drops to that user. Volumes on Fly.io are mounted owned by root, and admin
# commands run over `fly ssh console` run as root, so this fixes ownership on
# every start.
set -eu
if [ "$(id -u)" = "0" ]; then
    mkdir -p /data
    chown -R friendslop:friendslop /data
    exec setpriv --reuid=friendslop --regid=friendslop --init-groups "$@"
fi
exec "$@"
