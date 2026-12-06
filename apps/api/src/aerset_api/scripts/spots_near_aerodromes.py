# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which STORED spots sit within 8 km of an aerodrome carrying a permissive verdict.

    uv run python -m aerset_api.scripts.spots_near_aerodromes
    kubectl exec deploy/aerset-api -- python -m aerset_api.scripts.spots_near_aerodromes

Wave 84, lane a. `aerset_domain.spots.classify` used to be told nothing when the
aerodromes lookup failed —`nearest_aerodrome_km=None` meant both "the query never
ran" and "nothing within 40 km"— so a point inside `AERODROME_RESTRICTED_KM` could
be stored `libre` with `complete=True`. The code is fixed; the ROWS written before
the fix are what this counts.

## Why this is a script and NOT a migration

Because there is nothing a migration could honestly write. Recomputing a verdict
means calling ENAIRE, Google Geocoding and Open-Meteo, and issue #195 decided —
after enumerating the three exits and taking none of them — that **no automatic
job reclassifies a spot**: `usage_events.tenant_id` is `NOT NULL` and a job has no
tenant to charge the Open-Meteo call to. A migration that re-derived the verdict
from the `aerodromes` table alone would be inventing the other two lookups; one
that degraded the rows to `desconocido` would relabel rows that may well be right,
since the distance rule only fires inside 8 km and most of these points are not.

So this MEASURES and decides nothing. **The remedy is per spot and it already
exists**: the «Volver a comprobar» button on the spot sheet (migration 0086, any
session, rate-limited `RECLASSIFY_SPOT` 20/h per user), which re-runs the whole
classification with a person to charge it to — or `app_reclassify_spot` by hand
with a verdict computed the same way. A row listed here with `permisivo` in the
last column is one to press that button on.

## Read-only, and the switch is on for a reason

It runs as the OWNER because `spots` carries `ENABLE` + `FORCE ROW LEVEL SECURITY`
(0029) and `FORCE` binds the owner too: without `app.platform = 'on'` the obvious
`SELECT` goes through `spots_lectura` and counts **published rows only**, so a
hidden or draft spot with a hollow verdict would not be seen and the count would
be a quiet lie. That is the trap this repository has written down ten times, and
here it would show up as a reassuring zero.

`app.platform` is set with `SET LOCAL` inside a transaction that only reads, so it
cannot outlive the script. **The vacuity is guarded rather than assumed**: both
counts are printed — what RLS alone shows and what the platform switch shows — so
if `spots_platform_select` (0052) ever disappears, the two numbers stop matching
instead of the script silently under-reporting.

Nothing here writes. No `UPDATE`, no `INSERT`, no DDL: the only statement that is
not a `SELECT` is the `SET LOCAL`.

## Two verdict columns, and neither is redundant

`stored` is the row as written; `served` is what `displayable_verdict` lets a
screen paint. They differ exactly where migration 0086's rule bites, and both are
needed for the decision this script exists to inform: `stored` is what the
constraint let in and what `app_reclassify_spot` would replace, `served` is what a
person flying there actually reads today. A row whose stored verdict is permissive
but is already served as `desconocido` is less urgent than one shown green — and
collapsing the two columns would hide precisely that difference.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import text

from aerset_api.config import get_settings
from aerset_domain.persistence.database import build_engine
from aerset_domain.spots import (
    AERODROME_RESTRICTED_KM,
    PERMISSIVE_VERDICTS,
    displayable_verdict,
)

#: The nearest non-abandoned aerodrome to every spot, by the SAME great-circle
#: expression `community.classification._nearest_aerodrome` uses — deliberately,
#: because a second formula here would measure a different question. No bounding
#: box: 582 aerodromes against a handful of spots is a cross join nobody notices,
#: and the box is an optimisation for the live path, not a part of the rule.
_QUERY = """
WITH pairs AS (
    SELECT s.slug,
           s.status,
           s.difficulty,
           s.classified_at,
           s.classification,
           coalesce(s.classification -> 'aerodromes_available' = 'true'::jsonb, false)
               AS aerodromes_checked,
           a.icao,
           a.name AS aerodrome,
           (6371 * acos(LEAST(1, GREATEST(-1,
               cos(radians(s.lat)) * cos(radians(a.lat))
               * cos(radians(a.lon) - radians(s.lon))
               + sin(radians(s.lat)) * sin(radians(a.lat))
           )))) AS km
      FROM spots s
      JOIN aerodromes a ON a.kind <> 'ABANDONED'
)
SELECT DISTINCT ON (slug)
       slug, status, difficulty, classified_at, classification, aerodromes_checked,
       coalesce(icao, aerodrome) AS aerodrome, km
  FROM pairs
 ORDER BY slug, km
"""


async def main() -> None:
    settings = get_settings()
    engine = build_engine(settings.admin_database_url)
    permissive = {v.value for v in PERMISSIVE_VERDICTS}
    try:
        async with engine.begin() as conn:
            # 1. What the obvious query answers: whatever RLS lets the owner see.
            #    Taken FIRST and printed, so the difference is visible.
            apparent = (await conn.execute(text("SELECT count(*) FROM spots"))).scalar_one()

            # 2. The switch. `SET LOCAL`, inside this read-only transaction.
            await conn.execute(text("SET LOCAL app.platform = 'on'"))
            total = (await conn.execute(text("SELECT count(*) FROM spots"))).scalar_one()

            rows = (await conn.execute(text(_QUERY))).mappings().all()

        print(
            f"spots: RLS alone showed {apparent}, with app.platform on there are {total}"
            + (
                ""
                if apparent == total
                else "  ← the difference is the rows `spots_lectura` hides (draft/hidden)"
            )
        )
        if not rows:
            print("No spots stored. Nothing to measure.")
            return

        near = [r for r in rows if r["km"] <= AERODROME_RESTRICTED_KM]
        affected = [r for r in near if r["difficulty"] in permissive]

        width = max(len(r["slug"]) for r in rows)
        print(
            f"\n{'slug'.ljust(width)}  {'status':9}  {'stored':13}  {'served':13}"
            f"  {'nearest aerodrome':34}  {'km':>7}  {'classified_at':26}  aerodromes"
        )
        for r in sorted(rows, key=lambda r: r["km"]):
            flag = "permisivo ≤8 km" if r in affected else ""
            checked = "sí" if r["aerodromes_checked"] else "NO"
            stamp = (
                r["classified_at"].isoformat(sep=" ", timespec="seconds")
                if r["classified_at"]
                else "—"
            )
            served = displayable_verdict(r["difficulty"], r["classification"])
            print(
                f"{r['slug'].ljust(width)}  {r['status']:9}  {r['difficulty']:13}  {served:13}"
                f"  {(r['aerodrome'] or '—')[:34]:34}"
                f"  {r['km']:7.2f}  {stamp:26}  {checked:9}  {flag}"
            )

        print(
            f"\nWithin {AERODROME_RESTRICTED_KM:.0f} km of an aerodrome: {len(near)}.\n"
            f"Of those, carrying a permissive verdict ({', '.join(sorted(permissive))}): "
            f"{len(affected)}."
        )
        if affected:
            print(
                "\nEach of those is a spot to press «Volver a comprobar» on (spot sheet,\n"
                "any session) — or `SELECT app_reclassify_spot(...)` with a verdict\n"
                "computed the same way. There is no automatic refresh, on purpose (#195)."
            )
        else:
            print(
                "\nNothing to do. The `aerodromes` column says whether each stored\n"
                "classification recorded `aerodromes_available: true`; a `NO` on a row\n"
                "further out than 8 km changes no verdict, which is why it is reported\n"
                "and not repaired."
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
