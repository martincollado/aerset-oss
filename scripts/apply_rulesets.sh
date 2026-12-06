#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Protect a PUBLIC repository: the rulesets in .github/rulesets/*.json (created, or updated in place by
# name: on aerset-oss the two applied by hand on 2026-12-06 carry these names) plus the merge settings the release scheme relies on (docs/releases.md). Idempotent.
#
#   scripts/apply_rulesets.sh OWNER/REPO            apply
#   DRY_RUN=1 scripts/apply_rulesets.sh OWNER/REPO  print what it would do
#
# - main: changes only through a pull request (no approval required: one maintainer), squash only,
#   the CI checks green, linear history, no force-push, no deletion. No bypass, not even for admins.
# - tags `*-v*` and `v*`: anyone with write can create one (the release workflow does), nobody can
#   move or delete one. A published version is immutable.
# - squash title = PR title, so the PR title is the conventional commit the version is computed from.
# GitHub refuses rulesets on a private repository without a paid plan (HTTP 403): run this right after
# making the repository public and BEFORE the first tag or image.
# Uses your local `gh` login (admin on the repository); no token travels on the command line.
set -euo pipefail
REPO="${1:?usage: scripts/apply_rulesets.sh OWNER/REPO}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.github/rulesets" && pwd)"
DRY_RUN="${DRY_RUN:-0}"
act() { if [ "$DRY_RUN" = 1 ]; then echo "[dry-run] $*"; else "$@"; fi; }

vis=$(gh repo view "$REPO" --json visibility --jq .visibility)
if [ "$vis" != PUBLIC ] && [ "$DRY_RUN" != 1 ]; then
  echo "error: $REPO is $vis; rulesets need it public (or a paid plan). Make it public first." >&2
  exit 1
fi

for f in "$DIR"/*.json; do
  name=$(jq -r .name "$f")
  # A private repository answers 403 even to the listing: a dry run goes on as if none existed.
  if ! id=$(gh api "repos/$REPO/rulesets" --jq ".[] | select(.name == \"$name\") | .id" 2>/dev/null); then
    [ "$DRY_RUN" = 1 ] || { echo "error: cannot list the rulesets of $REPO" >&2; exit 1; }
    id=""
  fi
  if [ -n "$id" ]; then
    echo "ruleset '$name': update #$id"
    act gh api -X PUT "repos/$REPO/rulesets/$id" --input "$f" --silent
  else
    echo "ruleset '$name': create"
    act gh api -X POST "repos/$REPO/rulesets" --input "$f" --silent
  fi
done

echo "merge settings: squash only, title = PR title, delete merged branches"
act gh api -X PATCH "repos/$REPO" --silent \
  -F allow_squash_merge=true -F allow_merge_commit=false -F allow_rebase_merge=false \
  -f squash_merge_commit_title=PR_TITLE -f squash_merge_commit_message=PR_BODY \
  -F delete_branch_on_merge=true
echo "secret scanning with push protection, private vulnerability reporting"
act gh api -X PATCH "repos/$REPO" --silent --input - <<'JSON'
{"security_and_analysis": {"secret_scanning": {"status": "enabled"}, "secret_scanning_push_protection": {"status": "enabled"}}}
JSON
act gh api -X PUT "repos/$REPO/private-vulnerability-reporting" --silent

[ "$DRY_RUN" = 1 ] || gh api "repos/$REPO/rulesets" --jq '.[] | "\(.id)\t\(.target)\t\(.enforcement)\t\(.name)"'
