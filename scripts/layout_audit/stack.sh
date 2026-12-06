#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# The local stack the layout sweep (ADR-058) measures, from THIS checkout.
#
#   scripts/layout_audit/stack.sh up      Postgres efímero + migraciones + siembra,
#                                         API y web en modo desarrollo y datos del
#                                         estudio (el panel vive en martincollado/backoffice)
#   scripts/layout_audit/stack.sh down    lo tira todo
#
# Its own ports (13000 web, 18000 API) and its own
# Postgres (`scripts/ci_postgres.sh`, puerto libre), so it lives next to a
# `docker compose up` on 3000/4322 without touching it, and next to other
# checkouts doing the same. Nothing here reads a `.env`: every value is a local
# default written below, and the studio opens through `DEV_AUTH_BYPASS`, which
# only works with `ENVIRONMENT=local`.
#
# Logs and pids in `.layout-audit/` (ignored by git).
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$PWD
STATE=.layout-audit
mkdir -p "$STATE"

WEB_PORT=${LAYOUT_WEB_PORT:-13000}
API_PORT=${LAYOUT_API_PORT:-18000}
OWNER=owner@example.com

wait_for() {
  local url=$1 name=$2
  for _ in $(seq 1 120); do
    if curl -s -o /dev/null --max-time 5 "$url"; then return 0; fi
    sleep 1
  done
  echo "$name no contesta en $url — mira $STATE/$name.log" >&2
  return 1
}

start() {
  local name=$1; shift
  nohup "$@" >"$ROOT/$STATE/$name.log" 2>&1 &
  echo $! >"$ROOT/$STATE/$name.pid"
}

case "${1:?up|down}" in
  up)
    if [ ! -f .ci-postgres/env ]; then
      scripts/ci_postgres.sh start
      scripts/ci_postgres.sh migrate
    fi
    set -a; . .ci-postgres/env; set +a
    pg_port=$(echo "$ADMIN_DATABASE_URL" | sed -E 's/.*:([0-9]+)\/.*/\1/')
    auth_db="postgres://aerset:aerset@127.0.0.1:${pg_port}/aerset"

    # The media library and the storage add-on (#383) are ON, as in stg: their
    # screens are part of what the sweep measures.
    DEV_AUTH_BYPASS=true ENVIRONMENT=local LOG_FORMAT=console AGENT_URL= \
      MEDIA_LIBRARY_ENABLED=true STORAGE_ADDON_ENABLED=true \
      start api uv run granian --interface asgi --host 127.0.0.1 --port "$API_PORT" \
      aerset_api.main:app
    (
      cd apps/web
      API_URL="http://127.0.0.1:$API_PORT" AUTH_DATABASE_URL=$auth_db \
        DEV_AUTH_BYPASS=true ENVIRONMENT=local JOB_BOARD_UI=true OWNER_EMAIL=$OWNER \
        MEDIA_LIBRARY_ENABLED=true STORAGE_ADDON_ENABLED=true \
        BETTER_AUTH_SECRET=local-development-secret-not-for-production-use \
        NOTICE_LINK_SECRET=local-development-notice-secret-not-for-production-use \
        BETTER_AUTH_URL="http://localhost:$WEB_PORT" \
        start web pnpm exec astro dev --host 127.0.0.1 --port "$WEB_PORT"
    )
    wait_for "http://127.0.0.1:$API_PORT/healthz" api
    LAYOUT_API_URL="http://127.0.0.1:$API_PORT" uv run python scripts/layout_audit/seed_local.py
    wait_for "http://127.0.0.1:$WEB_PORT/" web
    echo "web http://localhost:$WEB_PORT"
    echo "ahora: pnpm layout:audit"
    ;;
  down)
    # Astro 7's `astro dev` DETACHES: the pid we kept is a launcher that has
    # already exited, and the server lives on recorded in `.astro/dev.json`.
    # `astro dev stop` is the one thing that knows where it went.
    for app in web; do
      (cd "apps/$app" && pnpm exec astro dev stop >/dev/null 2>&1) || true
    done
    for name in web api; do
      if [ -f "$STATE/$name.pid" ]; then
        pid=$(cat "$STATE/$name.pid")
        # The process group: `pnpm exec` and `uv run` leave a child serving.
        pkill -P "$pid" 2>/dev/null || true
        kill "$pid" 2>/dev/null || true
        rm -f "$STATE/$name.pid"
      fi
    done
    scripts/ci_postgres.sh stop
    rm -f "$STATE/panel-cookie"
    ;;
  *) echo "uso: $0 up|down" >&2; exit 2 ;;
esac
