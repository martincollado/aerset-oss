#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# GitHub Release of one existing tag `<service>-vX.Y.Z`, with git-cliff notes: the commits since the
# service's previous tag that touch its paths (release.toml), minus the files that never reach an
# image ([images] exclude). Idempotent: an existing Release is left alone.
# Needs GH_TOKEN with contents:write and a full clone (fetch-depth 0). Run from the repository root.
set -euo pipefail
TAG="${1:?usage: scripts/release_notes.sh <service>-vX.Y.Z}"
services=$(python3 -c 'import tomllib; print("|".join(tomllib.load(open("release.toml", "rb"))["services"]))')
[[ "$TAG" =~ ^($services)-v([0-9]+\.[0-9]+\.[0-9]+)$ ]] || { echo "::error::not a release tag: $TAG"; exit 1; }
svc=${BASH_REMATCH[1]} ver=${BASH_REMATCH[2]}
git rev-parse -q --verify "refs/tags/$TAG" >/dev/null || { echo "::error::tag $TAG does not exist"; exit 1; }
if gh release view "$TAG" >/dev/null 2>&1; then echo "release $TAG exists"; exit 0; fi
src=$(git rev-list -n 1 "$TAG")
tmp=$(mktemp -d)
sed "s/@SERVICE@/$svc/g" cliff.toml > "$tmp/cliff.toml"
# The previous release of the service: its latest tag before the commit being released (none for the
# first one, which then lists the whole history of its paths).
base=""
if git rev-parse -q --verify "${src}^" >/dev/null; then
  base=$(git tag --list "$svc-v*" --merged "${src}^" | sort -V | tail -1 || true)
fi
args=(--config "$tmp/cliff.toml" --tag "$TAG" --tag-pattern "^$svc-v[0-9]+\\.[0-9]+\\.[0-9]+\$" --strip header)
while IFS= read -r g; do args+=(--include-path "$g"); done < <(python3 scripts/next_version.py paths "$svc")
while IFS= read -r g; do args+=(--exclude-path "$g"); done < <(python3 scripts/next_version.py excludes)
if [ -n "$base" ]; then args+=("$base..$src"); fi
uvx git-cliff@2.14.2 "${args[@]}" --output "$tmp/notes.md"
gh release create "$TAG" --verify-tag --latest=false --title "$svc v$ver" --notes-file "$tmp/notes.md"
