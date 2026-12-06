#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Las MISMAS puertas que corre el CI, en el mismo orden, en tu máquina.
#
# ## LA FUENTE ES `.github/workflows/ci.yaml`, NO ESTE FICHERO
#
# Los pasos de abajo están DERIVADOS de los `run:` de ese workflow, comando a
# comando y en su orden. No se inventan aquí y no se resumen: si añades o
# cambias un paso allí, cámbialo aquí. Un guion que se desincroniza del CI es
# peor que no tenerlo, porque da vía libre — y eso no es hipotético: hasta el
# 2026-08-14 este guion no corría ni `node --test` ni las dos puertas nuevas del
# panel (`biome` y `astro build`, que el CI recuperó con la #193), así que un
# lint roto o un panel que no construye pasaban por aquí **en verde**. La
# documentación decía que eso era lo correcto, con un número —«37 minutos»— que
# llevaba nueve días caducado: re-medido el 2026-08-12, ese build son 1,98 s ·
# 1,50 s · 1,06 s. Ver el repaso de la issue #171, hallazgo A1.
#
# Lo que impide que vuelva a pasar no es esta cabecera:
# `packages/shared-domain/tests/test_ci_local.py` cruza estas listas contra
# `ci.yaml` y se pone rojo cuando difieren.
#
# Existe, de origen, porque el pipeline estuvo en rojo once commits seguidos por
# dos cosas que nadie ejecutaba en local: `ruff format --check` (distinto de
# `ruff check`, que sí se corría) y `biome check`, que además revisa el formato
# de su propio `biome.json`. Ninguna de las dos era un fallo de código.
#
#   ./scripts/ci_local.sh          todo
#   ./scripts/ci_local.sh py       solo Python (con Cloud)
#   ./scripts/ci_local.sh core     solo el núcleo, sin Cloud (deja el entorno sin Cloud)
#   ./scripts/ci_local.sh ee       solo la edición Enterprise (ee/), con todo el workspace
#   ./scripts/ci_local.sh web      solo la web
#   ./scripts/ci_local.sh movil    solo la app
#
# ## LO QUE NO CORRE, CON SU MOTIVO
#
# El trabajo `manifests` del CI: renderiza los dos overlays de Kustomize y
# ejecuta cuatro guardas escritas como bloques de shell DENTRO del workflow.
# Traerlas aquí sería una segunda copia de una guarda —justo la clase de copia
# que este guion existe para detectar—, y encima exige `kustomize`. Antes de
# tocar `infra/kustomize/` se renderiza a mano:
#
#   kustomize build infra/kustomize/overlays/stg | kubectl --dry-run=client apply -f -
#   kustomize build infra/kustomize/overlays/pro | kubectl --dry-run=client apply -f -
#
# El trabajo `cambios` tampoco: es el filtro que decide qué jobs se saltan
# comparando contra un commit base, y en local se corre lo que se quiere correr.
#
set -uo pipefail
cd "$(dirname "$0")/.."
RAIZ=$PWD

QUE="${1:-todo}"
FALLOS=()

# ── Los pasos, derivados de `.github/workflows/ci.yaml` ──────────────────────
#
# Job `python` — sin `if:` en el CI y a propósito: 25 ficheros de test leen
# fuera de los árboles de Python, así que esto corre siempre.
PASOS_PY=(
  "uv sync --frozen"
  "uv run ruff check ."
  "uv run ruff format --check ."
  # Tipos (ADR-062): pyright y ty contra su línea base de `.typecheck/`. Solo un
  # error NUEVO, o uno arreglado sin anotar, los pone en rojo.
  "uv run python scripts/type_ratchet.py pyright"
  "uv run python scripts/type_ratchet.py ty"
  # Un Postgres efímero con la imagen y el rol del portátil (issue #190): así el
  # pytest de aquí corre contra la MISMA base que el del CI, y el contenedor
  # `worker` del compose no le come los trabajos. `paso` exporta las URL que
  # deja `start` antes de cada comando.
  "scripts/ci_postgres.sh start"
  "scripts/ci_postgres.sh migrate"
  # Sin los tests de red: viven en `.github/workflows/network-tests.yaml`.
  "uv run pytest -q -m 'not network'"
  "scripts/ci_postgres.sh stop"
  # El conserje barato (issue #446): contenedores `*-ci-pg-*` huérfanos de más
  # de 7 h, volúmenes ANÓNIMOS sueltos e imágenes colgantes. Los volúmenes con
  # nombre del compose no los toca.
  "scripts/runner_janitor.sh quick"
)

# Job `python-core` — el núcleo SOLO (ADR-065): sin `aerset-cloud`, sin `stripe`, sin la app
# Cloud. En el CI `UV_NO_SYNC=1` y `AERSET_TEST_EDITION=core` son del job; aquí los pone la
# sección que lo corre, más abajo. **Deja el entorno sin Cloud**: el job `python` (que corre
# después) vuelve a sincronizar el workspace entero con su primer paso.
PASOS_PY_CORE=(
  "uv sync --frozen --no-install-package aerset-cloud --no-install-package aerset-agent-admin --no-install-package stripe"
  "scripts/ci_postgres.sh start"
  "scripts/ci_postgres.sh migrate"
  "uv run pytest -q -m 'not network' packages/shared-domain/tests apps/api/tests apps/worker/tests apps/mcp/tests apps/agent/tests"
  "scripts/ci_postgres.sh stop"
  "scripts/runner_janitor.sh quick"
)

# Job `ee` — la edición Enterprise (ADR-066, `ee/`): todo el workspace sincronizado, `aerset-ee`
# incluido, y sus tests contra la base efímera. **Deja el entorno con `ee`**: el job `python`
# (que corre después) vuelve a sincronizar el workspace con su primer paso.
PASOS_EE=(
  "uv sync --frozen --all-packages"
  "scripts/ci_postgres.sh start"
  "scripts/ci_postgres.sh migrate"
  "uv run pytest -q ee/aerset_ee/tests"
  "scripts/ci_postgres.sh stop"
  "scripts/runner_janitor.sh quick"
)

# Job `web` — `working-directory: apps/web`.
PASOS_WEB=(
  "pnpm install --frozen-lockfile"
  "pnpm run lint:check"
  "pnpm run check"
  "pnpm run build"
  # `test` DESPUES de `build` desde la oleada 78: dos guardias leen el HTML
  # construido y revientan sin `dist/`.
  "pnpm run test"
)

# Job `mobile` — `working-directory: apps/mobile`. La app de Expo (#261). No
# lleva `build`: no hay imagen que construir y el binario de tienda lo hace EAS.
PASOS_MOBILE=(
  "pnpm install --frozen-lockfile"
  "pnpm run lint:check"
  "pnpm run check"
  "pnpm run test"
)

paso() {
  local nombre="$1" dir="$2" comando="$3"
  printf '\033[2m··\033[0m %s' "$nombre"
  # Las URL del Postgres efímero, si `scripts/ci_postgres.sh start` ya corrió:
  # en el CI las pone $GITHUB_ENV, aquí las pone este fichero.
  if output=$( { set -a; [ -f "$RAIZ/.ci-postgres/env" ] && . "$RAIZ/.ci-postgres/env"; set +a; } 2>/dev/null; cd "$dir" && eval "$comando" 2>&1); then
    printf '\r\033[32m✓\033[0m %s\n' "$nombre"
  else
    printf '\r\033[31m✗\033[0m %s\n' "$nombre"
    # Solo la cola: el log entero de pytest tapa el resto de los pasos.
    printf '%s\n' "$output" | tail -25 | sed 's/^/    /'
    FALLOS+=("$nombre")
  fi
}

correr() {
  local etiqueta="$1" dir="$2"; shift 2
  for comando in "$@"; do
    paso "$etiqueta · $comando" "$dir" "$comando"
  done
}

# El núcleo ANTES que el job `python`: `python` empieza por `uv sync --frozen`, que devuelve Cloud.
if [[ "$QUE" == "todo" || "$QUE" == "core" ]]; then
  UV_NO_SYNC=1 AERSET_TEST_EDITION=core correr "python-core" "." "${PASOS_PY_CORE[@]}"
fi

if [[ "$QUE" == "todo" || "$QUE" == "ee" ]]; then
  correr "ee" "." "${PASOS_EE[@]}"
fi

if [[ "$QUE" == "todo" || "$QUE" == "py" ]]; then
  AERSET_TEST_EDITION=cloud correr "python" "." "${PASOS_PY[@]}"
fi

if [[ "$QUE" == "todo" || "$QUE" == "web" ]]; then
  correr "web" "apps/web" "${PASOS_WEB[@]}"
fi

if [[ "$QUE" == "todo" || "$QUE" == "movil" ]]; then
  correr "movil" "apps/mobile" "${PASOS_MOBILE[@]}"
fi

echo
if (( ${#FALLOS[@]} )); then
  printf '\033[31mCI en rojo: %s\033[0m\n' "${FALLOS[*]}"
  # Casi siempre son los dos formateadores, y casi siempre se arreglan solos.
  printf 'Para los de formato: \033[1muv run ruff format .\033[0m · '
  printf '\033[1mpnpm --dir apps/web exec biome check --write .\033[0m · '
  printf '\033[1mpnpm --filter mobile lint\033[0m\n'
  exit 1
fi
printf '\033[32mTodo en verde — esto es lo que verá el CI (menos `manifests`).\033[0m\n'
