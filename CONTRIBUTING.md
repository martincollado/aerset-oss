# Contributing

Thanks for helping. Aerset is licensed under **AGPL-3.0-or-later**; by contributing you agree that
your work is released under the same license. Source files carry the header
`# SPDX-License-Identifier: AGPL-3.0-or-later` (or the `//` equivalent). Everything under `ee/`
(when present) is **not** AGPL: see `ee/LICENSE`.

## Contributor License Agreement (CLA)

Aerset follows an open-core model (ADR-065): the Community edition is AGPL-3.0-or-later and the
maintainer also publishes other editions. For that, external contributions need a Contributor
License Agreement. The text in [`docs/legal/CLA-DRAFT.md`](docs/legal/CLA-DRAFT.md) is a **draft
pending legal review and is not in force yet**; no CLA bot is active. Until it is, please open an
issue to discuss a larger change before investing time in it. When the CLA is in force, this
section will say so and the pull request check will explain what to do.

## Ground rules

- **Code, identifiers, comments, API and commit messages are in English.** UI text goes through the
  i18n catalogs (Spanish and English); never hard-code a user-facing string.
- **Conventional commits**: `feat(domain): ...`, `fix(api): ...`, `docs: ...`, `chore(ci): ...`.
  One logical change per branch and pull request. Database migrations go in their own commit.
- **No secrets and no personal data** in the repository, issues or fixtures: no keys, tokens,
  private paths, real names, private photos or video. Example data is invented.
- New dependencies need a license compatible with AGPL-3.0 and a version ceiling. Non-commercial,
  source-available or "no redistribution" licenses (Polyform, BUSL, SSPL, CC-BY-NC) are not accepted.
- Architecture decisions that touch the data model, auth, money or several services need an ADR in
  `docs/adr/`.
- Row-level security is mandatory: every table with a tenant column is `ENABLE`d and `FORCE`d with a
  policy, and requests run as the restricted `aerset_app` role.
- The core never imports `aerset_cloud` or `aerset_ee`: editions plug in through the extension points
  (`docs/extension-points.md`).

## Setup

See [`README.md`](README.md) and `docker-compose.yml` for the local stack, `uv sync --all-packages`
for Python and `pnpm install` for the web apps.

## Before you open a pull request

```sh
uv run ruff format --check $(git ls-files '*.py') && uv run ruff check $(git ls-files '*.py')
uv run python scripts/ty_ratchet.py
uv run pytest   # per package; the CI runs them as separate jobs
```

CI must be green. Add or update tests with your change. Security issues go through
[SECURITY.md](SECURITY.md), not public issues.

## Conduct

Participation is governed by the [Code of Conduct](CODE_OF_CONDUCT.md).
