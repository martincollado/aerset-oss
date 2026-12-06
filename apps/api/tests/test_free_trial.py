# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one-time trial of OUR assistant for a studio on Gratis (F2, #612, D4: «10 ok»).

Against a real PostgreSQL as `aerset_app`, rows written as the owner. The trial is a bucket of
its own — a reservation quota counted over the studio's whole life — spent BEFORE the monthly
allowance, recorded under a `kind` the monthly counter never reads.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from aerset_api import reservations
from aerset_api.refusals import TooManyAtOnce
from aerset_api.tenancy import (
    AGENT_QUERY,
    AGENT_QUERY_TRIAL,
    AGENT_TRIAL_QUOTA,
    monthly_usage,
    reserve_agent_query,
)
from aerset_domain.entitlements import FREE_TRIAL_TURNS, Plan, limits_for
from aerset_domain.errors import QuotaExceeded
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)
NOW = datetime.now(UTC)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        await engine.dispose()
        pytest.skip(f"no database: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine(APP_URL, pool_size=30, max_overflow=0, pool_pre_ping=True)
    yield build_session_factory(engine)
    await engine.dispose()


@pytest_asyncio.fixture
async def tenant(owner):
    t = f"trial-{uuid.uuid4().hex[:10]}"
    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": t},
        )
    yield t
    async with owner.begin() as c:
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": t})


async def _set_plan(owner, tenant, plan):
    async with owner.begin() as c:
        await c.execute(
            text(
                "INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, :p) "
                "ON CONFLICT (tenant_id) DO UPDATE SET plan = :p"
            ),
            {"t": tenant, "p": plan},
        )


async def _spend(owner, tenant, kind, n, *, days_ago=0):
    async with owner.begin() as c:
        for _ in range(n):
            await c.execute(
                text(
                    "INSERT INTO usage_events (tenant_id, kind, created_at) "
                    "VALUES (:t, :k, now() - make_interval(days => :d))"
                ),
                {"t": tenant, "k": kind, "d": days_ago},
            )


async def _reserve(factory, tenant, **kw):
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        return await reserve_agent_query(session, tenant, NOW, **kw)


async def test_a_new_free_studio_takes_the_trial_before_its_monthly_allowance(
    factory, tenant, owner
):
    await _set_plan(owner, tenant, "FREE")
    plan, reservation = await _reserve(factory, tenant, trial_ok=True)
    assert plan == Plan.FREE and reservation.quota == AGENT_TRIAL_QUOTA


async def test_once_the_trial_is_spent_the_monthly_allowance_serves_and_then_the_cap_refuses(
    factory, tenant, owner
):
    await _set_plan(owner, tenant, "FREE")
    # Rows from months ago still count: the bucket is for the studio's whole life.
    await _spend(owner, tenant, AGENT_QUERY_TRIAL, FREE_TRIAL_TURNS, days_ago=70)
    _, reservation = await _reserve(factory, tenant, trial_ok=True)
    assert reservation.quota != AGENT_TRIAL_QUOTA
    await _spend(owner, tenant, AGENT_QUERY, limits_for(Plan.FREE).agent_queries_per_month)
    await reservations.refund(factory, reservation)
    with pytest.raises(QuotaExceeded):
        await _reserve(factory, tenant, trial_ok=True)


async def test_trial_rows_never_count_against_the_monthly_counter(factory, tenant, owner):
    await _set_plan(owner, tenant, "FREE")
    await _spend(owner, tenant, AGENT_QUERY_TRIAL, 4)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        assert await monthly_usage(session, tenant, AGENT_QUERY, NOW) == 0


async def test_parallel_requests_cannot_pass_the_ten(factory, tenant, owner):
    await _set_plan(owner, tenant, "FREE")
    await _spend(owner, tenant, AGENT_QUERY_TRIAL, FREE_TRIAL_TURNS - 1)
    results = await asyncio.gather(
        *[_reserve(factory, tenant, trial_ok=True) for _ in range(8)], return_exceptions=True
    )
    took = [
        r for r in results if not isinstance(r, BaseException) and r[1].quota == AGENT_TRIAL_QUOTA
    ]
    assert len(took) == 1, "one trial turn was left, however many asked at once"


async def test_a_refunded_trial_turn_goes_back_to_the_bucket(factory, tenant, owner):
    await _set_plan(owner, tenant, "FREE")
    await _spend(owner, tenant, AGENT_QUERY_TRIAL, FREE_TRIAL_TURNS - 1)
    _, first = await _reserve(factory, tenant, trial_ok=True)
    assert first.quota == AGENT_TRIAL_QUOTA
    await reservations.refund(factory, first)
    _, again = await _reserve(factory, tenant, trial_ok=True)
    assert again.quota == AGENT_TRIAL_QUOTA


async def test_a_paid_plan_at_its_cap_gets_no_trial(factory, tenant, owner):
    await _set_plan(owner, tenant, "BASIC")
    await _spend(owner, tenant, AGENT_QUERY, limits_for(Plan.BASIC).agent_queries_per_month)
    with pytest.raises(QuotaExceeded):
        await _reserve(factory, tenant, trial_ok=True)


async def test_an_own_key_turn_never_touches_the_trial(factory, tenant, owner):
    await _set_plan(owner, tenant, "FREE")
    _, reservation = await _reserve(factory, tenant, trial_ok=True, own_key=True)
    assert reservation.quota != AGENT_TRIAL_QUOTA


async def test_the_other_surfaces_do_not_spend_the_trial(factory, tenant, owner):
    await _set_plan(owner, tenant, "FREE")
    _, reservation = await _reserve(factory, tenant)  # briefing and the rest: trial_ok is False
    assert reservation.quota != AGENT_TRIAL_QUOTA


async def test_the_trial_keeps_the_two_simultaneous_turns_lease(factory, tenant, owner):
    await _set_plan(owner, tenant, "FREE")
    for _ in range(2):
        await _reserve(factory, tenant, trial_ok=True)
    with pytest.raises(TooManyAtOnce):
        await _reserve(factory, tenant, trial_ok=True)
