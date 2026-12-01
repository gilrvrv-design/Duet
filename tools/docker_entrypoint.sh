#!/bin/sh
# The container's first process (the Dockerfile's ENTRYPOINT). Started as root, it gives
# the user duet the data volume (Fly mounts it owned by root, and earlier deploys wrote
# its database as root), then runs its arguments as duet, with no way back to root.
# Started as duet already, it runs them as they are.
set -eu
if [ "$(id -u)" = 0 ]; then
    if [ -d /data ]; then
        chown -R duet:duet /data
    fi
    export HOME=/home/duet USER=duet
    exec setpriv --reuid=duet --regid=duet --init-groups -- "$@"
fi
exec "$@"
