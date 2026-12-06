#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Un Postgres EFÍMERO con la imagen y el rol del portátil, para `pytest` (issue #190).
#
#   scripts/ci_postgres.sh start     construye `infra/db` y arranca un contenedor
#                                    con nombre propio y puerto libre; deja las
#                                    URL en `.ci-postgres/env` (y en $GITHUB_ENV
#                                    cuando existe)
#   scripts/ci_postgres.sh migrate   `alembic upgrade head` + la siembra, contra él
#   scripts/ci_postgres.sh stop      lo tira CON su volumen y borra el estado
#
# Lo que `stop` no alcanza (un run matado antes de llegar a él) lo recoge
# `scripts/runner_janitor.sh`.
#
# Es UN guion y no tres bloques de shell dentro de `ci.yaml` por
# `test_ci_local.py`: cada `run:` del job `python` tiene que ser una línea que
# `scripts/ci_local.sh` pueda ejecutar igual, así que lo que se corre aquí es lo
# mismo en el CI y en un portátil — la misma imagen (`postgres:18` + PostGIS +
# pgvector), el mismo `01-app-role.sql` que crea el rol `aerset_app` sin
# superusuario (sin él la RLS es inerte y los tests pasan sin comprobar nada),
# las mismas migraciones y la misma siembra.
#
# El contenedor lleva el id del RUN en el nombre y toma un puerto libre: el
# runner es propio y de larga vida, así que dos runs a la vez no pueden
# compartir base — es lo que el cerrojo del `conftest.py` raíz guarda en un
# portátil. En local el sufijo es la hora, y `.ci-postgres/` está ignorado.
#
# Medido el 2026-09-22: `migrate` sobre una base vacía, 17 s en el runner.
set -euo pipefail
cd "$(dirname "$0")/.."

STATE=.ci-postgres/env

case "${1:?start|migrate|stop}" in
  start)
    mkdir -p .ci-postgres
    # `GITHUB_JOB` too: `python` and `python-core` run in the same run, on runners that
    # share one Docker daemon, and the run id alone made the second `docker run` collide.
    name="aerset-ci-pg-${GITHUB_RUN_ID:-local}-${GITHUB_RUN_ATTEMPT:-$(date +%s)}${GITHUB_JOB:+-$GITHUB_JOB}"
    # One image tag per run: runners share the Docker daemon, and a fixed tag
    # lets a parallel job's build re-point it between our build and our run.
    image="aerset-ci-pg:${name#aerset-ci-pg-}"
    docker build -q -t "$image" infra/db >/dev/null
    docker run -d --rm --init --name "$name" \
      -e POSTGRES_USER=aerset -e POSTGRES_PASSWORD=aerset -e POSTGRES_DB=aerset \
      -v "$PWD/infra/db/init:/docker-entrypoint-initdb.d:ro" \
      -p 127.0.0.1::5432 "$image" >/dev/null
    # The name goes into the state file BEFORE waiting, so a `start` that dies
    # below still leaves `stop` something to remove instead of an orphan.
    printf 'CI_PG_NAME=%s\nCI_PG_IMAGE=%s\n' "$name" "$image" > "$STATE"
    port=$(docker port "$name" 5432/tcp | head -1 | sed 's/.*://')
    # Over TCP (`-h 127.0.0.1`) and never over the socket: the image's entrypoint
    # first runs a TEMPORARY server with `listen_addresses=''` to apply
    # `docker-entrypoint-initdb.d`, stops it and starts the real one. A socket
    # probe answers «accepting» from the temporary server, and the next command
    # lands in the restart — measured on 2026-09-23, `start` exiting 1 with
    # «rejecting connections». Only the final server listens on TCP.
    for _ in $(seq 1 60); do
      docker exec "$name" pg_isready -h 127.0.0.1 -U aerset -d aerset >/dev/null 2>&1 && break
      sleep 1
    done
    docker exec "$name" pg_isready -h 127.0.0.1 -U aerset -d aerset
    {
      echo "ADMIN_DATABASE_URL=postgresql+asyncpg://aerset:aerset@127.0.0.1:${port}/aerset"
      echo "DATABASE_URL=postgresql+asyncpg://aerset_app:aerset_app@127.0.0.1:${port}/aerset"
      # The three names a hundred test files read their OWN engines from. Without
      # them those files fall back to `localhost:5433` — the compose Postgres —
      # so on a laptop they seed rows into the shared database while the app
      # under test reads this one (measured 2026-09-23: 258 red, all «not
      # found»), and on the runner, where nothing listens there, they SKIP
      # (1.349 of the 1.385 skips of a CI-shaped run, issue #285). The roles are
      # the ones their defaults name: `TEST_ADMIN_*` the owner, the other two
      # `aerset_app`. `test_ci_database_urls.py` fails when a test reads a
      # database URL from a name this block does not write.
      echo "TEST_ADMIN_DATABASE_URL=postgresql+asyncpg://aerset:aerset@127.0.0.1:${port}/aerset"
      echo "TEST_APP_DATABASE_URL=postgresql+asyncpg://aerset_app:aerset_app@127.0.0.1:${port}/aerset"
      echo "TEST_DATABASE_URL=postgresql+asyncpg://aerset_app:aerset_app@127.0.0.1:${port}/aerset"
    } >> "$STATE"
    if [ -n "${GITHUB_ENV:-}" ]; then cat "$STATE" >> "$GITHUB_ENV"; fi
    echo "postgres $name en 127.0.0.1:$port"
    ;;
  migrate)
    set -a; . "$STATE"; set +a
    export DEV_AUTH_BYPASS=true OWNER_EMAIL=owner@example.com
    (cd apps/api && uv run alembic upgrade head)
    uv run python -m aerset_api.scripts.seed
    ;;
  stop)
    if [ -f "$STATE" ]; then
      . "$STATE"
      # `-v`, or the image's anonymous `VOLUME /var/lib/postgresql` outlives
      # the container: `--rm` only takes it on a natural exit, never on
      # `rm -f`. Without it every run left a whole data directory behind — 91
      # GB of orphaned volumes on the Mac runner on 2026-10-02 (issue #446).
      docker rm -f -v "$CI_PG_NAME" >/dev/null 2>&1 || true
      docker rmi "${CI_PG_IMAGE:-}" >/dev/null 2>&1 || true
      rm -f "$STATE"
    fi
    ;;
  *) echo "uso: $0 start|migrate|stop" >&2; exit 2 ;;
esac
