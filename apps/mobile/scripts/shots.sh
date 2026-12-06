#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# The app's screenshots, in both schemes, into `docs/mobile/shots/`.
#
# ## What it needs, and none of it is set up here
#
# A booted simulator with Expo Go installed and the app ALREADY LINKED, plus
# Metro serving on `$LL_METRO_HOST:8081`. That is a deliberate line: linking
# requires a device credential minted in the studio, and a script that took one
# as an argument would be a script that puts a live credential in a shell
# history. `docs/MOBILE.md` («En el simulador de iOS con Expo Go») is the setup.
#
# ## Why the address carries `/--/` and why the host is not `localhost`
#
# Expo Go's scheme is `exp://`, not `aerset://`, and the app's own path travels
# behind `/--/` — measured on 2026-09-10 and written down in `docs/MOBILE.md`.
# And the simulator reaches Metro over the LAN address rather than `localhost`,
# because `EXPO_PUBLIC_API_URL` is baked at bundling time with that host: opening
# the same bundle through `127.0.0.1` gets a second Metro session and a cache
# that may carry a different API address.
#
# ## Every capture is a COLD START, and that is not caution
#
# `openurl` on a route the app is already showing navigates and leaves the scroll
# where it was, so the first pass of this script photographed the logbook halfway
# down its own list — measured, and it is exactly the failure a screenshot cannot
# report about itself. Killing Expo Go first (`simctl terminate`) mounts every
# screen from its top. The pause AFTER the kill is load-bearing too: opening the
# address while the process is still shutting down hands it to the old one, which
# is how the first fix looked like it had not worked.
#
# ## The simulator is SHARED while a wave is running, and this script cannot tell
#
# Several agents drive the same device at once, so an address opened here can be
# navigated away from by somebody else three seconds later — measured on
# 2026-09-10, twice in a row, on a run that was doing nothing wrong. There is
# nothing to synchronise on and nothing to lock, so what this does is what a
# person would: it says which route it asked for, and whoever runs it READS the
# captures. A screenshot of the wrong screen is a rerun of that route
# (`LL_SHOT_ROUTES`), not a file to keep.
#
# ## The wait is a wait and not a poll, and that is the honest version
#
# There is nothing on the outside of the simulator that says «this screen has
# finished painting»: a cold start downloads and evaluates the bundle, and then
# the routes fetch. So the script sleeps, and whoever runs it READS the captures
# — a screen caught mid-load or showing an error is a rerun, not a file to keep.
set -euo pipefail

readonly DEVICE="${LL_SIMULATOR_UDID:-DB4C4773-4C0B-471C-930E-1FBF0E23939A}"
readonly HOST="${LL_METRO_HOST:-192.0.2.1}"
readonly PORT="${LL_METRO_PORT:-8081}"
# Every open pays for the bundle, because every open is a cold start. Twenty-six
# seconds was measured to be short: the logbook came out as Expo Go's «Opening
# project…», which is a photograph of the launcher and not of the app.
readonly SETTLE_S="${LL_SHOT_SETTLE_S:-34}"
# Expo Go has to be gone before the address is opened, or the address reaches the
# process that is on its way out.
readonly KILL_S="${LL_SHOT_KILL_S:-3}"
readonly EXPO_GO_BUNDLE_ID='host.exp.Exponent'

readonly HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly OUT="$(cd "$HERE/../../.." && pwd)/docs/mobile/shots"

# EVERY ROUTE THE APP HAS THAT CAN BE OPENED BY ADDRESS ALONE.
#
# One entry per screen, `ruta|nombre`; the name is the file's, with the slash
# already turned into a dash so a nested route does not need a directory. It is
# written out rather than derived from `find app -name '*.tsx'` on purpose: a
# layout is not a screen, `app/index.tsx` is the fork between `Loading` and a
# redirect, and the whole point of the list is that adding a screen is a line
# somebody writes and not something that happens.
#
# ## What is NOT here, and it is not an oversight
#
# The detail screens — a flight, its replay, a shoot, a client, a piece of
# equipment, a location, a project — take an id in their address, and an id is a
# row of whichever database this simulator is linked to. A capture of
# `/flights/<uuid>` is a capture of one machine's seed, so it would go stale the
# first time somebody re-seeds and it could not be reproduced by anyone else.
# They are reached from their index, which IS here.
#
# `fly` appears twice on purpose: bare, which is the phone's own position, and
# with a point in the address, which is the handoff a shoot or a location makes.
# The two answer different questions and the second says so on screen, so a
# capture of one is not a capture of the other.
readonly DEFAULT_ROUTES=(
  'field|field'
  'fly|fly'
  'fly?lat=43.4623&lon=-3.8100|fly-punto'
  'flights|flights'
  'flights/import|flights-import'
  'notices|notices'
  'settings|settings'
  'studio|studio'
  'studio/asistente|studio-asistente'
  'studio/bolsa|studio-bolsa'
  'studio/catalogo|studio-catalogo'
  'studio/clientes|studio-clientes'
  'studio/cuenta|studio-cuenta'
  'studio/equipo|studio-equipo'
  'studio/formacion|studio-formacion'
  'studio/localizaciones|studio-localizaciones'
  'studio/normativa|studio-normativa'
  'studio/papeles|studio-papeles'
  'studio/plan|studio-plan'
  'studio/proyectos|studio-proyectos'
  'studio/rodajes|studio-rodajes'
  'studio/soporte|studio-soporte'
  'studio/spots|studio-spots'
  'studio/sucesos|studio-sucesos'
  'studio/sucesos/nuevo|studio-sucesos-nuevo'
  'studio/tripulacion|studio-tripulacion'
  'link|link'
  'dev/tokens|dev-tokens'
)

# A subset, for when one screen changed and the other twenty-seven did not: the
# whole set is TWO THEMES times the list times the settle, which is a little over
# half an hour of a simulator nobody else can use meanwhile.
#
#     LL_SHOT_ROUTES='studio/papeles|studio-papeles' apps/mobile/scripts/shots.sh
if [[ -n "${LL_SHOT_ROUTES:-}" ]]; then
  # shellcheck disable=SC2206 — word splitting on spaces is exactly what is wanted.
  readonly ROUTES=(${LL_SHOT_ROUTES})
else
  readonly ROUTES=("${DEFAULT_ROUTES[@]}")
fi

log() { printf '%s %s\n' "$(date +%H:%M:%S)" "$*"; }

if ! xcrun simctl list devices booted | grep -q "$DEVICE"; then
  echo "The simulator $DEVICE is not booted. Boot it and open the app first." >&2
  exit 1
fi

if ! curl -fsS -m 5 -o /dev/null "http://$HOST:$PORT/status"; then
  echo "Metro does not answer on http://$HOST:$PORT — see docs/MOBILE.md." >&2
  exit 1
fi

mkdir -p "$OUT"

for scheme in light dark; do
  log "appearance → $scheme"
  xcrun simctl ui "$DEVICE" appearance "$scheme"
  for entry in "${ROUTES[@]}"; do
    route="${entry%%|*}"
    name="${entry##*|}-$scheme"
    # `|| true`: terminating an app that is not running is not a failure here,
    # and `set -e` would read it as one.
    xcrun simctl terminate "$DEVICE" "$EXPO_GO_BUNDLE_ID" >/dev/null 2>&1 || true
    sleep "$KILL_S"
    log "opening /$route"
    xcrun simctl openurl "$DEVICE" "exp://$HOST:$PORT/--/$route"
    sleep "$SETTLE_S"
    xcrun simctl io "$DEVICE" screenshot "$OUT/$name.png"
    log "wrote $name.png"
  done
done

# Left as it was found: the scheme is a property of the simulator and outlives
# this script, so a dark simulator would silently colour the next person's work.
xcrun simctl ui "$DEVICE" appearance light

log 'done'
ls -lh "$OUT"
