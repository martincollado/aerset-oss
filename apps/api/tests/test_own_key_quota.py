# SPDX-License-Identifier: AGPL-3.0-or-later
"""A turn paid with the studio's OWN key is not a unit of the plan's cap (#612, D7).

Against a real PostgreSQL as `aerset_app`, reading the rows back as the owner:

  1. Over the plan's monthly cap, a platform turn is refused and an own-key turn passes.
  2. An own-key turn is recorded under `agent_query_byok`, which `monthly_usage` never
     counts, so spending a month of own-key turns leaves the platform's cap untouched.
  3. Two turns at once is the ceiling, for the own key on any plan and for the Gratis
     plan's own turns; the lease expires by itself, so a killed stream cannot lock a studio out.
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
from aerset_api.tenancy import AGENT_QUERY, AGENT_QUERY_BYOK, monthly_usage, reserve_agent_query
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
    t = f"ownkey-{uuid.uuid4().hex[:10]}"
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


async def _spend(owner, tenant, kind, n):
    async with owner.begin() as c:
        for _ in range(n):
            await c.execute(
                text("INSERT INTO usage_events (tenant_id, kind) VALUES (:t, :k)"),
                {"t": tenant, "k": kind},
            )


async def _reserve(factory, tenant, *, own_key):
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        return await reserve_agent_query(session, tenant, NOW, own_key=own_key)


async def test_over_the_plan_cap_a_platform_turn_is_refused_and_an_own_key_turn_passes(
    factory, tenant, owner
):
    await _set_plan(owner, tenant, "FREE")
    await _spend(owner, tenant, AGENT_QUERY, 10)  # Gratis allows 10 a month
    with pytest.raises(QuotaExceeded):
        await _reserve(factory, tenant, own_key=False)
    _, reservation = await _reserve(factory, tenant, own_key=True)
    assert reservation.id is not None
    async with owner.connect() as c:
        payer = (
            await c.execute(
                text("SELECT payer FROM quota_reservations WHERE id = :i"),
                {"i": str(reservation.id)},
            )
        ).scalar_one()
    assert payer == "byok"


async def test_own_key_turns_are_not_counted_against_the_plan(factory, tenant, owner):
    await _set_plan(owner, tenant, "FREE")
    await _spend(owner, tenant, AGENT_QUERY_BYOK, 50)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        assert await monthly_usage(session, tenant, AGENT_QUERY, NOW) == 0
    # …and the platform's own turn still has its whole month.
    await _reserve(factory, tenant, own_key=False)


async def test_two_own_key_turns_at_once_is_the_ceiling_on_any_plan(factory, tenant, owner):
    await _set_plan(owner, tenant, "PRO")
    held = [await _reserve(factory, tenant, own_key=True) for _ in range(2)]
    with pytest.raises(TooManyAtOnce):
        await _reserve(factory, tenant, own_key=True)
    await reservations.refund(factory, held[0][1])
    await _reserve(factory, tenant, own_key=True)  # a released lease frees the slot


async def test_the_race_cannot_open_a_third_turn(factory, tenant, owner):
    await _set_plan(owner, tenant, "PRO")
    results = await asyncio.gather(
        *[_reserve(factory, tenant, own_key=True) for _ in range(12)], return_exceptions=True
    )
    assert sum(not isinstance(r, BaseException) for r in results) == 2
    assert all(isinstance(r, TooManyAtOnce) for r in results if isinstance(r, BaseException))


async def test_the_free_plans_own_turns_are_bounded_too_and_paid_plans_are_not(
    factory, tenant, owner
):
    await _set_plan(owner, tenant, "FREE")
    await _reserve(factory, tenant, own_key=False)
    await _reserve(factory, tenant, own_key=False)
    with pytest.raises(TooManyAtOnce):
        await _reserve(factory, tenant, own_key=False)
    await _set_plan(owner, tenant, "PRO")
    await _reserve(factory, tenant, own_key=False)  # a paid plan keeps what it always had


async def test_a_lease_nobody_releases_expires(factory, tenant, owner):
    await _set_plan(owner, tenant, "PRO")
    for _ in range(2):
        await _reserve(factory, tenant, own_key=True)
    async with owner.begin() as c:
        await c.execute(
            text(
                "UPDATE quota_reservations SET expires_at = now() - interval '1 second' "
                "WHERE tenant_id = :t"
            ),
            {"t": tenant},
        )
    await _reserve(factory, tenant, own_key=True)


async def test_geocodings_left_counts_the_paid_calls_of_the_month_and_never_goes_negative(
    factory, tenant, owner
):
    from aerset_api.tenancy import GEOCODE_LOOKUP, geocodings_left

    await _set_plan(owner, tenant, "FREE")
    await _spend(owner, tenant, GEOCODE_LOOKUP, 30)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        assert await geocodings_left(session, tenant, NOW) == 20
    await _spend(owner, tenant, GEOCODE_LOOKUP, 40)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        assert await geocodings_left(session, tenant, NOW) == 0
    await _set_plan(owner, tenant, "PRO")
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        assert await geocodings_left(session, tenant, NOW) is None
