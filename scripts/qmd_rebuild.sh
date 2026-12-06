#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Reindexa la PROSA de este repositorio en qmd (búsqueda híbrida local).
#
# Uso, desde cualquier sitio:
#
#     scripts/qmd_rebuild.sh
#
# qmd NO es una dependencia de este repositorio y no debe llegar a serlo. Es una
# herramienta de máquina, instalada global con pnpm:
#
#     pnpm add -g @tobilu/qmd
#
# El mismo trato que graphify recibe con `uv tool` y por la misma razón: así no
# entra en `pnpm-lock.yaml`, no viaja a ninguna imagen y no tiene que responder
# ante las reglas de licencia y de techo de versión que atan a todo lo que sí
# está en un `package.json`. El índice y los modelos viven fuera del árbol
# (`~/.config/qmd/index.yml` y `~/.cache/qmd/`), no en `.qmd/`, para que un
# `git status` después de reindexar siga limpio.
#
# POR QUÉ EXISTE ESTO
# -------------------
# `CLAUDE.md` pesa 1,01 MB de prosa en castellano. Cada oleada que necesita un
# capítulo lee el fichero entero para encontrarlo. graphify no ayuda aquí: su
# grafo es AST, y su propio `graphify-out/FRESHNESS.json` declara
# `semantic_coverage: "0/88"` — nunca se ha corrido la pasada semántica, así que
# de los 88 documentos del corpus el grafo conoce la estructura y CERO prosa.
# Eso es exactamente la mitad que cubre qmd.
#
# LISTA BLANCA, NO LISTA NEGRA
# ----------------------------
# `--mask` de abajo enumera lo que SÍ se indexa. Es deliberado: una lista negra
# ("todo menos node_modules") deja que cualquier fichero nuevo entre solo, y
# este árbol tiene 2.531 ficheros `.md` de los que solo 86 están versionados —
# el resto son `node_modules`, `.venv` y los worktrees de `.claude`. Con lista
# blanca, lo que no se nombra no puede colarse.
#
# Queda fuera a propósito, y la guarda del final lo VERIFICA en vez de confiar:
#   * `AGENTS.md` y `.codex/` — del dueño, sin versionar, no son documentación
#     del proyecto.
#   * `graphify-out/` — salida generada; `GRAPH_REPORT.md` son 145 KB de tablas
#     que ahogarían el BM25 con ruido de nombres de nodo.
#   * `node_modules`, `.venv`, `.claude/worktrees/` — ni son nuestros ni son prosa.
#   * `PLAN-UI-STUDIO.md` — plan de una oleada ya cerrada; se puede añadir al
#     mask si vuelve a estar vivo.
#
# LOS `.astro` DE `apps/backoffice-web/src/pages/docs/` NO ESTÁN
# -------------------------------------------------------------
# Son 16 páginas de onboarding y sí son prosa, pero qmd solo trocea markdown y
# código por AST (`.ts/.tsx/.js/.jsx/.py/.go/.rs`); cualquier otra extensión cae
# a troceado por regex, que sobre un `.astro` parte por el medio del frontmatter
# y del JSX y devuelve fragmentos que no son ni el párrafo ni el componente.
# Indexarlos daría aciertos peores que no tenerlos. Si esas páginas han de ser
# buscables, lo correcto es que su texto salga de markdown, no forzar el mask.
#
# Medido el 2026-09-14 en un M4 (Metal): 86 ficheros versionados, 3,55 MB.
set -euo pipefail

COLLECTION="aerset-docs"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# La union de máscaras: exactamente la prosa del proyecto, nada más.
# `apps/*/README.md` y `packages/*/README.md` son de UN solo nivel a propósito —
# `apps/**/README.md` arrastraría los ~1.200 README de `node_modules`.
MASK="CLAUDE.md,README.md,DESIGN.md,docs/**/*.md,apps/*/README.md,packages/*/README.md,infra/**/*.md,.github/**/*.md,apps/api/src/aerset_api/agent/AISLAMIENTO.md,scripts/RUNNER-VM.md,apps/extension/FIELD-MAP.md"

# Lo que la guarda del final se niega a ver indexado.
FORBIDDEN='^(AGENTS\.md|PLAN-UI-STUDIO\.md|\.codex/|graphify-out/|node_modules/|\.venv/|\.claude/)|/node_modules/'

say() { printf '\n\033[1m== %s\033[0m\n' "$1"; }

# ---------------------------------------------------------------- prerrequisitos
command -v qmd >/dev/null 2>&1 || {
  echo "qmd no está en el PATH. Instálalo con:  pnpm add -g @tobilu/qmd" >&2
  echo "pnpm 11 deja los binarios globales en \$PNPM_HOME/bin; asegúrate de que" >&2
  echo "ese directorio esté en el PATH (no solo \$PNPM_HOME)." >&2
  exit 1
}

node_major="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
[ "$node_major" -ge 22 ] || { echo "qmd exige Node >= 22; hay $(node -v 2>/dev/null || echo ninguno)." >&2; exit 1; }

# macOS: qmd carga la extensión sqlite-vec, y el SQLite del sistema viene sin
# soporte de extensiones. Sin el de Homebrew, `qmd embed` falla al cargarla.
if [ "$(uname)" = "Darwin" ] && ! brew list sqlite >/dev/null 2>&1; then
  echo "Falta el SQLite de Homebrew (sqlite-vec no carga en el del sistema): brew install sqlite" >&2
  exit 1
fi

# ------------------------------------------------------------------- colección
say "Colección"
if qmd collection show "$COLLECTION" >/dev/null 2>&1; then
  echo "ya existe; se reutiliza (el mask se refresca abajo si cambió)"
else
  qmd collection add "$REPO_ROOT" --name "$COLLECTION" --mask "$MASK"
fi

# `collection add` NO reescribe el mask de una colección que ya existe — medido
# el 2026-09-14: tras ensanchar $MASK con tres ficheros, `collection list` seguía
# enseñando el patrón viejo y 77 ficheros. La única forma de que un cambio en
# $MASK tenga efecto es soltar la colección y volver a crearla (cuesta la
# reindexación completa, ~2,5 min en frío), y por eso se compara antes.
# Sin `exit` dentro del awk a propósito: con `pipefail`, un awk que sale al primer
# acierto deja a `qmd collection list` escribiendo contra una tubería cerrada
# (SIGPIPE, 141) y la asignación entera falla bajo `set -e` — el guion moría aquí
# sin una línea de error el 2026-09-22, en cuanto la lista creció.
CURRENT=$(qmd collection list 2>/dev/null | awk -v c="$COLLECTION" '$1==c{f=1;next} f&&!p&&/Pattern:/{sub(/^[ ]*Pattern:[ ]*/,"");print;p=1}')
if [ -n "$CURRENT" ] && [ "$CURRENT" != "$MASK" ]; then
  echo "el mask cambió; se recrea la colección:"; echo "  antes: $CURRENT"; echo "  ahora: $MASK"
  qmd collection remove "$COLLECTION" >/dev/null 2>&1 || true
  qmd collection add "$REPO_ROOT" --name "$COLLECTION" --mask "$MASK"
fi

# --------------------------------------------------------------------- contexto
# El contexto viaja con cada acierto y es lo que deja al agente elegir bien entre
# dos documentos que hablan de lo mismo. El prefijo más largo gana.
say "Contexto"
qmd context add "qmd://$COLLECTION" \
  "Aerset, SaaS de drones (Astro + FastAPI + PostgreSQL 18 con RLS). Prosa del proyecto en castellano con identificadores en inglés: reglas de trabajo, arquitectura, decisiones y runbooks."
qmd context add "qmd://$COLLECTION/CLAUDE.md" \
  "Las reglas de la casa: cómo se trabaja, las trampas que ya costaron algo y el plan de oleadas. Es la fuente para 'por qué se hace así'."
qmd context add "qmd://$COLLECTION/DESIGN.md" \
  "Diseño de producto y de marca: tipografía, color, componentes y las razones de cada elección."
qmd context add "qmd://$COLLECTION/docs/decisiones" \
  "Dossiers de decisión: el problema, las opciones que se miraron y lo que se decidió, con fecha."
qmd context add "qmd://$COLLECTION/docs/adr" \
  "Architecture Decision Records, formato corto."
qmd context add "qmd://$COLLECTION/docs/blog" \
  "Artículos publicados del blog: material de cara al público, no documentación interna."
qmd context add "qmd://$COLLECTION/docs/blog-drafts" \
  "Borradores de blog sin publicar. No citar como si fueran decisiones tomadas."
qmd context add "qmd://$COLLECTION/infra" \
  "Infraestructura y operación: despliegue, runbooks, gateway, base de datos, monitorización, SES."

# ----------------------------------------------------------------- reindexación
say "Indexando"
qmd update

say "Embeddings"
qmd embed

# Cada reindexado deja atrás los vectores de los trozos que cambiaron, y en este
# árbol `CLAUDE.md` cambia varias veces al día: medido tras tres pasadas, **734
# trozos huérfanos, el 29% del índice**. No dan resultados falsos, pero engordan
# el fichero y ensucian el recuento de `qmd status`, que es justo lo que aquí se
# usa como fuente de verdad. `cleanup` los suelta y compacta el FTS.
say "Limpieza"
qmd cleanup

# ------------------------------------------------------------------- la guarda
# No basta con declarar las exclusiones en el mask: hay que comprobar que el
# índice no tiene lo que no debe. Si esto salta, el mask se ha ensuciado.
#
# `qmd ls` imprime «tamaño  fecha  qmd://col/ruta», así que la URI NO está al
# principio de la línea: hay que recortarla con `grep -o` antes de quitarle el
# prefijo. Anclar el `sed` con `^` no falla — no casa nunca y la guarda pasa en
# verde sin mirar nada, que es la peor forma de romperse.
say "Guarda de exclusiones"
indexed="$(qmd ls "$COLLECTION" 2>/dev/null | grep -o "qmd://$COLLECTION/.*" | sed "s|qmd://$COLLECTION/||")"
[ -n "$indexed" ] || { echo "FALLO: la colección salió vacía de 'qmd ls'." >&2; exit 1; }
leaked="$(printf '%s\n' "$indexed" | grep -E "$FORBIDDEN" || true)"
if [ -n "$leaked" ]; then
  echo "FALLO: el índice contiene rutas excluidas:" >&2
  echo "$leaked" >&2
  exit 1
fi
echo "ok: nada excluido se ha colado"

# --------------------------------------------------------------------- frescura
# Mismo trato que `graphify-out/FRESHNESS.json`: el índice sin el commit que
# indexó es un índice que miente en cuanto alguien hace `git pull`. Aquí no se
# escribe ningún fichero al repositorio (el índice vive en `~/.cache/qmd`), así
# que el sello se IMPRIME y la fuente de verdad es `qmd status`.
say "Frescura"
commit="$(git -C "$REPO_ROOT" rev-parse HEAD 2>/dev/null || echo 'sin-git')"
dirty="$(git -C "$REPO_ROOT" status --porcelain 2>/dev/null | wc -l | tr -d ' ')"
files="$(printf '%s\n' "$indexed" | grep -c . || true)"
printf 'commit      %s%s\n' "$commit" "$([ "$dirty" != 0 ] && echo "  (+$dirty ficheros sin confirmar)")"
printf 'indexado    %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf 'colección   %s (%s ficheros)\n' "$COLLECTION" "$files"
printf 'reconstruir scripts/qmd_rebuild.sh\n'

say "Estado (la fuente de verdad)"
qmd status
