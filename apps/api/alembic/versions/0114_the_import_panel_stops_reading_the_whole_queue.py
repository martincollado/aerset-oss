# SPDX-License-Identifier: AGPL-3.0-or-later
"""The import panel stops reading the whole queue: an index by `created_at`.

Revision ID: 0114
Revises: 0113

Issue #259. The backoffice's «Caja negra» reads the import queue through a
thirty-day window (`app_platform_flight_imports`, `app_platform_flight_import_failures`
and `app_platform_flight_import_fleet`, all three of them 0113), and that window
came out by **Seq Scan**: the two indexes `flight_import_jobs` had were
`(tenant_id, created_at)` — whose leading column is not what any of the three
filters on — and the queue's partial one, `WHERE status = 'queued'`.

## B-TREE and not BRIN, and the measurement is what decided it

Measured on 2026-09-09 against the local database with **50.000 synthetic jobs
inserted in a transaction that was then rolled back**, on top of the 1.494 real
ones, spread over eighteen months so the panel's window is the fraction it will be
in production (4.282 rows, 8,3%) rather than the whole table. The query is the
body of `app_platform_flight_imports(now() - interval '30 days')` verbatim, run
twice and read on the second (`EXPLAIN (ANALYZE, BUFFERS)`):

    BEFORE          Seq Scan .......... 9,57 / 8,63 ms   1.373 buffers
                    (4.282 rows returned, 47.212 removed by filter)
    B-TREE          Bitmap Index Scan .. 4,55 / 4,34 ms     179 buffers
                    (165 heap blocks, exact)                1.144 kB of index
    BRIN            Bitmap Index Scan .. 5,23 / 5,06 ms     354 buffers
                    (349 heap blocks, LOSSY, 4.652 rows rechecked)  24 kB

BRIN is forty-seven times smaller and it loses anyway, and the reason it loses is
the reason it is not the answer here: **this is not an append-only table, it is a
QUEUE, and every row is UPDATEd three or four times** — `queued` → `running` →
`done` (with the proposal and the telemetry written) → `confirmed`. Each update is
a new tuple version that lands wherever there is room, and BRIN's whole premise is
that a page range's minimum and maximum are narrow. Measured on the same bench,
running the three updates a real row goes through:

    correlation of `created_at` with physical order:  0,83  →  0,39
    BRIN over the churned heap ..... 875 heap blocks LOSSY, 12.795 rows rechecked
    B-TREE over the same heap ...... 333 heap blocks EXACT, 0 rechecked

And the first bench of that afternoon says the rest out loud: with the rows
written **out of order** (correlation -0,08) the planner **did not use the BRIN at
all** and fell back to the Seq Scan, with nothing anywhere saying so. An index
whose usefulness depends on a physical property that nobody maintains, and whose
failure mode is silence, is the wrong index for a table this product writes to
four times per row.

## What is NOT done here, with its reason

- **No partial index.** The three readers filter on `created_at` and nothing
  constant: the second adds `error_code IS NOT NULL` and the third
  `proposal IS NOT NULL`, which are two different predicates over the same window.
  One plain index serves all three; two partial ones would serve one each.
- **No `(created_at, status)`.** The grouping is by `(tenant_id, created_at::date,
  status)`, so no index can hand the aggregate a sorted stream — the second column
  would only be a wider index for a filter nobody writes.
- **`CREATE INDEX` and not `CONCURRENTLY`.** Alembic runs the whole revision in one
  transaction and `CONCURRENTLY` cannot; the `SHARE` lock it takes instead blocks
  writers, i.e. the queue's INSERT, for as long as the build lasts. That is
  seconds on the volumes this table has (the numbers this migration prints where
  it runs) and it is the same trade every index in this tree has taken. The day
  that stops being true, the shape is a revision of its own that does the build
  outside a transaction.
- **No `UPDATE` and no `DELETE`, so the `FORCE` trap does not apply here** — said
  rather than left implicit, because eleven chapters of `CLAUDE.md` are about it:
  there is nothing in this revision that can match zero rows and finish green. The
  only thing read is the catalogue and the planner, and neither goes through RLS.

## The probe

`CREATE INDEX` cannot fail quietly, so what is worth checking is not that it
exists but that **the query can use it**: an index over the wrong column, or a
partial one whose predicate does not match, is created just as happily. So the
probe forces the planner off the sequential scan and requires the plan for the
window's predicate to name this index — which is a property of the index and the
predicate, and therefore true at any volume, unlike «the planner prefers it», which
on a table with a thousand rows it correctly does not. The honest volume half is
`apps/api/tests/test_import_window_index.py`, which seeds and rolls back.
"""

import sqlalchemy as sa
from alembic import op

revision = "0114"
down_revision = "0113"
branch_labels = None
depends_on = None

_TABLE = "flight_import_jobs"
_INDEX = "ix_flight_import_jobs_created_at"

#: The window the backoffice reads, which is the predicate all three readers of
#: 0113 share. Written once and used by the probe, so what is checked is the shape
#: the panel really asks for and not a simplification of it.
_WINDOW = f"SELECT count(*) FROM public.{_TABLE} j WHERE j.created_at >= now() - interval '30 days'"


def upgrade() -> None:
    conn = op.get_bind()

    # The numbers where this runs. Local, stg and production hold different
    # queues and only stg and production hold the one that matters; a migration
    # that prints them leaves the measurement in the deploy log instead of in
    # somebody's terminal (the discipline of 0089, 0090 and 0103).
    total, window = conn.execute(
        sa.text(
            f"SELECT count(*), count(*) FILTER (WHERE created_at >= now() - interval '30 days') "
            f"FROM {_TABLE}"
        )
    ).one()

    op.execute(f"CREATE INDEX {_INDEX} ON {_TABLE} (created_at)")

    # --- The probe: the plan for the window names THIS index ------------------
    #
    # `enable_seqscan = off` and not a seeded table: what is being asserted is
    # that the index answers this predicate, which is what a wrong column or a
    # mismatched partial predicate would break. `SET LOCAL` so it dies with the
    # revision's transaction and cannot leak into anything the deploy runs next.
    conn.execute(sa.text("SET LOCAL enable_seqscan = off"))
    plan = "\n".join(
        row[0] for row in conn.execute(sa.text(f"EXPLAIN (COSTS OFF) {_WINDOW}")).all()
    )
    conn.execute(sa.text("RESET enable_seqscan"))
    if _INDEX not in plan:
        raise RuntimeError(
            f"the thirty-day window does not reach {_INDEX} even with the sequential "
            f"scan switched off, so the panel would keep reading the whole queue. "
            f"Plan:\n{plan}"
        )

    # And read the index back off the catalogue, because «it is there» and «it is
    # the index this file describes» are two statements: a B-tree over
    # `created_at` is what the measurement in the header was taken with, and a
    # BRIN over the same column would pass the probe above and lose the argument.
    kind, columns = conn.execute(
        sa.text(
            "SELECT am.amname, pg_get_indexdef(i.indexrelid, 1, true) "
            "  FROM pg_index i "
            "  JOIN pg_class c ON c.oid = i.indexrelid "
            "  JOIN pg_am am ON am.oid = c.relam "
            " WHERE c.relname = :name"
        ),
        {"name": _INDEX},
    ).one()
    if kind != "btree" or columns.strip() != "created_at":
        raise RuntimeError(
            f"{_INDEX} came out as {kind} over {columns!r}: the header's measurement "
            "is about a B-tree over `created_at` alone, so anything else needs its "
            "own measurement before it ships."
        )

    print(
        f"0114 · {_TABLE} indexed by created_at (btree). {total} rows here, "
        f"{window} of them inside the panel's thirty-day window."
    )


def downgrade() -> None:
    """The index goes and the panel goes back to the Seq Scan it had.

    Nothing else depends on it: no constraint, no foreign key, no query written
    against a hint. Dropping it is a slower panel, never a wrong one.
    """
    op.execute(f"DROP INDEX IF EXISTS {_INDEX}")
