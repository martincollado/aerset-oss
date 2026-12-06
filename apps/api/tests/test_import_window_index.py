# SPDX-License-Identifier: AGPL-3.0-or-later
"""The panel's thirty-day window reaches an index AT VOLUME (issue #259, 0114).

Migration 0114 probes the property that is true at any volume — that the window's
predicate can use `ix_flight_import_jobs_created_at` at all — because on a table
with a thousand rows the planner correctly prefers to read the whole thing, and a
migration that demanded an index scan there would fail for the right reason at the
wrong moment.

This is the other half, and it is the one that answers the issue: with the volume
this queue will have, does the plan use it? It seeds fifty thousand synthetic jobs
spread over eighteen months **inside a transaction it rolls back**, so the numbers
are the ones the header of 0114 was measured with and the database is left exactly
as it was found.

**The probe that stops it passing vacuously is the FIRST assertion**, not an
afterthought: with the index switched off in the planner, the same query over the
same rows has to come out as a Seq Scan. Without that, a test asserting «the plan
mentions an index» would be green on a plan that mentions it for any reason at
all — and green forever if somebody dropped the index, because the fallback plan
would be the very thing this file exists to have replaced.
"""

from __future__ import annotations

import os

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.asyncio

ADMIN_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

INDEX = "ix_flight_import_jobs_created_at"

#: Fifty thousand, which is the errand's number and the one 0114's header quotes.
#: Spread at fifteen and a half minutes apart so eighteen months of queue fit and
#: the panel's window lands on about eight per cent of the table — the fraction
#: that makes an index a question at all.
ROWS = 50_000

#: The body of `app_platform_flight_imports(now() - interval '30 days')`, copied
#: from migration 0113 rather than called: a `SECURITY DEFINER` is a black box to
#: `EXPLAIN`, and what has to be read here is the plan.
WINDOW = """
SELECT j.tenant_id, j.created_at::date, j.status::text, count(*)::bigint,
       percentile_cont(0.5) WITHIN GROUP (
           ORDER BY extract(epoch FROM (j.finished_at - j.created_at))
       )::numeric(12, 2),
       min(j.created_at)
  FROM public.flight_import_jobs j
 WHERE j.created_at >= now() - interval '30 days'
 GROUP BY j.tenant_id, j.created_at::date, j.status
"""

SEED = f"""
INSERT INTO flight_import_jobs
    (tenant_id, status, created_at, started_at, finished_at, error_code)
SELECT (SELECT id FROM organization ORDER BY id LIMIT 1),
       (ARRAY['done','failed','confirmed','queued'])[1 + (g % 4)],
       now() - ({ROWS} - g) * interval '15.5 minutes',
       now() - ({ROWS} - g) * interval '15.5 minutes' + interval '2 s',
       now() - ({ROWS} - g) * interval '15.5 minutes' + interval '9 s',
       CASE WHEN (g % 4) = 1 THEN 'dji.unavailable' ELSE NULL END
  FROM generate_series(1, {ROWS}) AS g
"""


@pytest_asyncio.fixture
async def a_queue_with_volume():
    """Fifty thousand jobs, and every one of them rolled back.

    The connection stays inside one transaction for the whole test: the seed, the
    `ANALYZE` —whose statistics are rows in `pg_statistic` and therefore go back
    with it— and the two plans. Nothing here is committed, which is what lets a
    measurement this size run against the same database everything else uses.
    """
    engine = create_async_engine(ADMIN_URL, poolclass=None)
    try:
        conn = await engine.connect()
    except Exception:
        await engine.dispose()
        pytest.skip("Postgres no está disponible")
    try:
        present = (
            await conn.execute(
                text("SELECT count(*) FROM pg_class WHERE relname = :n"), {"n": INDEX}
            )
        ).scalar_one()
        if not present:
            pytest.skip(f"`{INDEX}` does not exist: apply migration 0114")
        await conn.execute(text(SEED))
        await conn.execute(text("ANALYZE flight_import_jobs"))
        yield conn
    finally:
        await conn.rollback()
        await conn.close()
        await engine.dispose()


async def _plan(conn, *, with_the_index: bool) -> str:
    await conn.execute(text(f"SET LOCAL enable_indexscan = {'on' if with_the_index else 'off'}"))
    await conn.execute(text(f"SET LOCAL enable_bitmapscan = {'on' if with_the_index else 'off'}"))
    rows = (await conn.execute(text(f"EXPLAIN (COSTS OFF) {WINDOW}"))).all()
    return "\n".join(row[0] for row in rows)


async def test_without_the_index_the_panel_reads_the_WHOLE_queue(a_queue_with_volume) -> None:
    """The «before», reproduced: this is what #259 measured and what 0114 replaced.

    It runs first because it is the control. A test that only asserted the good
    plan would go green the day somebody dropped the index — on the bad plan.
    """
    plan = await _plan(a_queue_with_volume, with_the_index=False)
    assert "Seq Scan on flight_import_jobs" in plan, (
        "with the index scans switched off the window did not fall back to a "
        f"sequential scan, so this bench is not reproducing the «before». Plan:\n{plan}"
    )


async def test_at_volume_the_plan_uses_the_index_0114_created(a_queue_with_volume) -> None:
    """And the «after», with the planner free to choose.

    Fifty thousand rows, of which the window holds about four thousand: the shape
    where an index stops being an opinion. What is asserted is the index BY NAME —
    the one 0114 shipped, not «some index» — because `(tenant_id, created_at)` was
    already there and is exactly the one that could not answer this predicate.
    """
    plan = await _plan(a_queue_with_volume, with_the_index=True)
    assert INDEX in plan, (
        f"the panel's thirty-day window still reads the whole queue at {ROWS} rows. Plan:\n{plan}"
    )
    assert "Seq Scan on flight_import_jobs" not in plan, (
        f"the plan reaches {INDEX} and reads the table whole anyway. Plan:\n{plan}"
    )
