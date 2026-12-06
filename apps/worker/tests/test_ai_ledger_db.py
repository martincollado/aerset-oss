# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ledger half of the daily reconciliation, against a real Postgres (aerset#610).

`test_ai_gateway_jobs.py` replaces `_ledger_usd` with a stub, so the SQL that reads the
ledger was never executed there. It asked `app_platform_usage_detail` for a column the
function had renamed in 0097 (`coste_conocido` -> `known_cost`) and failed in stg on the
first real run. This test runs the real statement.

The studio is this test's own: it is removed by id, and `DELETE FROM organization`
cascades to its `usage_events`.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
import pytest_asyncio
from aerset_worker.jobs import ai_gateway as job
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain.costs import NANO, USD_TO_EUR

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

DAY = date(2026, 12, 3)


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM usage_events LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible: {exc}")
    yield async_sessionmaker(bind=engine, expire_on_commit=False)
    await engine.dispose()


async def test_the_ledger_sums_the_known_cost_of_the_day_in_usd(factory):
    tenant = f"ledger-{uuid.uuid4().hex[:8]}"
    async with factory() as session:
        await session.execute(
            text('INSERT INTO "organization"(id, name, slug) VALUES (:t, :t, :t)'), {"t": tenant}
        )
        for nano, when in (
            (400_000_000, datetime(2026, 12, 3, 10, 0, tzinfo=UTC)),
            (600_000_000, datetime(2026, 12, 3, 23, 59, tzinfo=UTC)),
            (900_000_000, datetime(2026, 12, 4, 0, 0, tzinfo=UTC)),  # the next UTC day: outside
        ):
            await session.execute(
                text(
                    "INSERT INTO usage_events(id, tenant_id, kind, cost_nanoeuros, created_at) "
                    "VALUES (gen_random_uuid(), :t, 'agent_query', :n, :w)"
                ),
                {"t": tenant, "n": nano, "w": when},
            )
        await session.commit()
    try:
        ledger = await job._ledger_usd(factory, DAY)
    finally:
        async with factory() as session:
            await session.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": tenant})
            await session.commit()
    expected = Decimal(1_000_000_000) / Decimal(NANO) / Decimal(str(USD_TO_EUR))
    assert ledger[tenant] == expected
