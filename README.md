# Aerset

Multi-tenant platform for aerial audiovisual creators: a studio back office with a Spanish drone-permit
engine (rules with sources and review dates, deadline-aware checklists), shoot and flight planning, equipment
inventory, and a public portfolio page per tenant. **Community edition, AGPL-3.0-or-later.**

> Aerset plans and documents regulatory requirements. It is **not legal advice**: every rule carries its
> `source_url` and `reviewed_at`, and every surface that shows a deadline says so.

## Editions

- **Community (this repository)** — AGPL-3.0-or-later. One organization, a small number of members, no
  billing. Self-hostable.
- **Enterprise (`ee/`, when present)** — source-visible, commercial license, activated by a signed license key.
- **Cloud** — the hosted service operated by the maintainer; billing, plans and the operator console are
  private. Editions plug in through the extension points in [`docs/extension-points.md`](docs/extension-points.md);
  the core never imports them.

## Layout

`apps/api` (FastAPI) · `apps/worker` · `apps/mcp` (public read-only MCP server, ADR-056) · `apps/agent` (the
assistant) · `apps/web` (Astro 7) · `apps/mobile` (Expo) · `packages/shared-domain` (domain, permit engine,
persistence) · `docs/adr` (architecture decisions).

## Run it locally

```sh
uv sync --all-packages        # Python 3.15
docker compose up -d postgres # PostgreSQL 18 + PostGIS + pgvector, with the restricted app role
scripts/ci_postgres.sh migrate
cd apps/web && pnpm install && pnpm dev
```

Configuration is read from the environment; `.env.example` lists every variable with its default and what it
does. Row-level security is mandatory: the API connects as the restricted `aerset_app` role.

## The permit rules that ship

Every lead time was checked against the BOE; a rule is born `lead_time_verified = false` because verifying is
an act somebody performs, never a default.

| code | applies when | authority | lead | verified |
|---|---|---|---|---|
| `URBAN_CLASS_MARKING` | urban + unmarked drone ≥ 250 g | AESA | — (blocking) | n/a |
| `AESA_OPERATOR` | always | AESA | — | n/a |
| `INSURANCE_RC` | operation in A2, specific or certified (unknown aircraft ⇒ applies) | AESA | — | ✅ RD 517/2024 art. 8: no filing, so no lead time |
| `URBAN_INTERIOR` | urban (**any weight**) | Ministerio del Interior | 5 d | ✅ RD 517/2024 art. 40 |
| `DRI_REMOTE_ID` | urban + drone ≥ 250 g | AESA | — | n/a |
| `SPECIFIC_CATEGORY_DECL` | urban + drone ≥ 250 g | AESA | 30 d | ❌ no published figure |
| `CTR_COORDINATION` | inside CTR, above the zone floor (VLOS up to 60 m is exempt, art. 42.2.a) | ENAIRE / ATS | 30 d | ✅ RD 517/2024 art. 43 |
| `AERODROME_PROXIMITY` | near aerodrome | ENAIRE | 30 d | ✅ RD 517/2024 art. 43 |
| `PROTECTED_AREA_AUTH` | protected natural area (a consultation to the manager, not an authorisation) | órgano gestor | 30 d | ❌ no state-wide figure |
| `NIGHT_OPS` | night flight | AESA | — | ✅ no filing exists |

## Contributing, security, license

[`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) ·
[`LICENSE`](LICENSE) · third-party notices in [`NOTICE`](NOTICE). The CLA in
[`docs/legal/CLA-DRAFT.md`](docs/legal/CLA-DRAFT.md) is a draft pending legal review and not in force.
