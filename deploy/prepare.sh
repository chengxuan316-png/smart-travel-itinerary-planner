#!/bin/sh
# Builds what compose mounts: the frontend bundle and the local Postgres password.
set -eu
cd "$(dirname "$0")"
sh init-env.sh
[ -f pgpass ] || (umask 077; openssl rand -hex 32 > pgpass)
# Only a reviewed catalog may be served (see knowledge/approved.sha256).
shasum -a 256 ../backend/app/tokyo.json | cut -d" " -f1 | cmp - ../knowledge/approved.sha256
cd ../frontend
export VITE_API_BASE_URL=''
export VITE_MAPBOX_TOKEN=$(sed -n 's/^VITE_MAPBOX_TOKEN=//p' .env.local | tr -d "\"'\r")
case "$VITE_MAPBOX_TOKEN" in pk.*) ;; *) echo "Expected public Mapbox token" >&2; exit 1;; esac
npm run build
