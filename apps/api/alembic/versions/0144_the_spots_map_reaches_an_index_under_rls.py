# SPDX-License-Identifier: AGPL-3.0-or-later
"""The spots map and `near=` reach an index under RLS: a B-tree on `(lat, lon)`.

Revision ID: 0144
Revises: 0143

Issue #302 (item 2), the next step #299 left written. `spots` has carried a GiST
index on its generated `geog` column since 0029, and **the application role has
never been able to use it**. `spots` is under `FORCE ROW LEVEL SECURITY`, and
PostgreSQL only lets a user predicate run BELOW the policies — which is what an
index condition is — when its operator is LEAKPROOF. `&&` and `ST_DWithin` over
`geography` are not (`proleakproof = f`, read in `pg_proc`), so from
`aerset_app` the planner evaluates them as a filter AFTER the policies and
reads every published spot. Measured on the ephemeral database, as
`aerset_app`, with `enable_seqscan = off`: the plan for an `ST_DWithin` of 10 km
is a Bitmap Heap Scan over `ix_spots_publicados` (the POLICY's index, i.e. all of
them) with `st_dwithin` in the Filter; the same statement as the superuser owner,
which RLS does not bind, goes straight to `ix_spots_geog`. On a laptop nothing
looks wrong.

## The index, and why its operators are the whole argument

`float8`'s `<=` and `>=` ARE leakproof (`float8le`, `float8ge`), so
`lat BETWEEN … AND lon BETWEEN …` can become an index condition under the
policies. The map route (`/v1/public/spots/map`) and the box path of
`/v1/public/spots` already ask with exactly that; the `near=` path now asks with
a rectangle around the circle first (`aerset_domain.spots.radius_box`) and
keeps `ST_DWithin` AFTER it, so the answer is still the exact circle — the
rectangle can only ever be too wide.

Measured 2026-09-23 on the ephemeral database (`scripts/ci_postgres.sh`, never a
shared one) with **50.000 synthetic spots** — 60 % in Gaussian clusters around
twelve Spanish cities, 40 % uniform over the peninsula's box — as `aerset_app`
with RLS on and `jit` off, `EXPLAIN (ANALYZE, BUFFERS)`, median of nine runs after
two warm-ups:

    query                                  before (seq scan)   after (this index)
    map, city box (0,25° x 0,30°, 121)         7,97 ms            0,35 ms
    map, province box (1,3° x 1,6°, 2.201)    12,03 ms            6,20 ms
    map, whole Spain (ceiling, 20.001)        45,06 ms           46,85 ms
    list, city box (500, ordered)              7,48 ms            0,28 ms
    list, province box (500, ordered)         10,61 ms            4,47 ms
    near= Madrid 10 km (56)                   85,45 ms            0,48 ms
    near= Madrid 50 km (500)                  83,41 ms            4,31 ms
    near= Madrid 150 km (500)                 80,11 ms           13,11 ms

(«before» for `near=` is the old statement, `ST_DWithin` alone.) The whole-Spain
box does not move and should not: it holds most of the table, and reading most of
a table is what a sequential scan is for. The index is 1,5 MB at 50k rows, half
of `ix_spots_geog`.

## What was NOT chosen, with its reason

- **A leakproof wrapper around `ST_DWithin`.** Marking a function LEAKPROOF is a
  superuser-only promise that it never reveals its arguments through an error or
  a side effect, and PostGIS's functions can raise on bad input. Making that
  promise for somebody else's C code to win an index is the wrong trade, and the
  migration role in the cluster could not make it anyway.
- **Generated numeric columns.** `lat` and `lon` are already the plain columns
  `geog` is generated FROM; a second copy would be a third place the same point
  lives.
- **A partial index `WHERE status = 'published'`.** The read policy is
  `status = 'published' OR created_by = app_current_user()`, which does not imply
  the partial predicate, so the planner could not use it for a signed-in reader.
- **`(lon, lat)`.** Spanish viewports are wider than they are tall; the order only
  decides which column bounds the scan and which is checked inside the index, and
  the city and `near=` cases are what the measurement above answers.
- **`CONCURRENTLY`.** Alembic runs a revision in one transaction and
  `CONCURRENTLY` cannot; the build takes a `SHARE` lock that holds off writers of
  `spots` for its duration — well under a second at the volumes the numbers below
  print where this runs, the same trade 0114 took.

## The `FORCE` notes

No `UPDATE` and no `DELETE` here, so nothing can match zero rows and finish
green. The COUNT this prints is the one read that goes through RLS: the owner is
bound by `FORCE` in the cluster, so it is counted with `app.platform` on (0052)
and the switch is put back off BEFORE the probe, which is meant to run under the
policies like any reader.

## The probes

1. **The premise, read back**: the two `float8` comparison functions are
   leakproof. The day that stops being true this index is useless under RLS
   again, in silence — so the migration fails instead.
2. **The plan**: with `enable_seqscan = off` the box predicate names this index.
   Locally the owner is a superuser and RLS does not bind it, so this proves the
   index answers the predicate; in the cluster the owner is `NOSUPERUSER` and
   `FORCE` binds it, so there it also proves it under the policies. The volume
   half, as `aerset_app`, is `apps/api/tests/test_spots_index_under_rls.py`,
   which seeds 50k spots and rolls them back.
3. **The index is the one this header measured**: a B-tree over `lat, lon`.
"""

import sqlalchemy as sa
from alembic import op

revision = "0144"
down_revision = "0143"
branch_labels = None
depends_on = None

_TABLE = "spots"
_INDEX = "ix_spots_lat_lon"

#: The predicate every reader of the index writes: the map route, the box path of
#: `/v1/public/spots` and the rectangle `near=` now asks with first.
_BOX = (
    f"SELECT id FROM public.{_TABLE} "
    "WHERE lat BETWEEN 40.30 AND 40.55 AND lon BETWEEN -3.85 AND -3.55"
)

#: `<=` and `>=` over `float8` — what `BETWEEN` expands to.
_COMPARISONS = ("float8le", "float8ge")


def upgrade() -> None:
    conn = op.get_bind()

    # --- 1 · the premise: the operators are leakproof -------------------------
    not_leakproof = [
        name
        for name, leakproof in conn.execute(
            sa.text("SELECT proname, proleakproof FROM pg_proc WHERE proname = ANY(:n)"),
            {"n": list(_COMPARISONS)},
        ).all()
        if not leakproof
    ]
    if not_leakproof:
        raise RuntimeError(
            f"{not_leakproof} are not LEAKPROOF here, so under RLS the planner cannot "
            f"turn `lat BETWEEN …` into an index condition and {_INDEX} would never be "
            "used by the application role. Measure again before shipping this."
        )

    # The number where this runs, read with the platform switch ON because the
    # owner is bound by FORCE in the cluster (0052) and would count zero.
    conn.execute(sa.text("SELECT set_config('app.platform', 'on', true)"))
    total = conn.execute(sa.text(f"SELECT count(*) FROM {_TABLE}")).scalar_one()
    conn.execute(sa.text("SELECT set_config('app.platform', '', true)"))

    op.execute(f"CREATE INDEX {_INDEX} ON {_TABLE} (lat, lon)")

    # --- 2 · the plan: the box predicate reaches THIS index -------------------
    conn.execute(sa.text("SET LOCAL enable_seqscan = off"))
    plan = "\n".join(row[0] for row in conn.execute(sa.text(f"EXPLAIN (COSTS OFF) {_BOX}")).all())
    conn.execute(sa.text("RESET enable_seqscan"))
    if _INDEX not in plan:
        raise RuntimeError(
            f"the viewport predicate does not reach {_INDEX} even with the sequential "
            f"scan switched off, so the map would keep reading every spot. Plan:\n{plan}"
        )

    # --- 3 · the index is the one the header measured -------------------------
    kind, first, second = conn.execute(
        sa.text(
            "SELECT am.amname, pg_get_indexdef(i.indexrelid, 1, true), "
            "       pg_get_indexdef(i.indexrelid, 2, true) "
            "  FROM pg_index i "
            "  JOIN pg_class c ON c.oid = i.indexrelid "
            "  JOIN pg_am am ON am.oid = c.relam "
            " WHERE c.relname = :name"
        ),
        {"name": _INDEX},
    ).one()
    if (kind, first.strip(), second.strip()) != ("btree", "lat", "lon"):
        raise RuntimeError(
            f"{_INDEX} came out as {kind} over ({first}, {second}): the header's "
            "measurement is about a B-tree over (lat, lon), so anything else needs its "
            "own measurement before it ships."
        )

    print(
        f"0144 · {_TABLE} indexed by (lat, lon) (btree, float8 comparisons leakproof). "
        f"{total} spots here."
    )


def downgrade() -> None:
    """The index goes and the map goes back to reading every published spot.

    Nothing depends on it: no constraint, no key. The `near=` statement keeps its
    rectangle and stays exact — it is only slower without the index, never wrong.
    """
    op.execute(f"DROP INDEX IF EXISTS {_INDEX}")
