# SPDX-License-Identifier: AGPL-3.0-or-later
"""A quota is RESERVED before the money is spent (issue #543).

What this file is, and why each choice matters:

  1. **The `aerset_app` role on a real PostgreSQL**, never the owner: locally the
     owner is a superuser and skips RLS, so a reservation written with it would
     pass while the real role is refused.
  2. **More parallel requests than the pool has connections.** Every `reserve` opens
     its own session; with N above the pool size the queue is real, and an advisory
     lock that is held across a connection wait would deadlock instead of passing.
  3. **Money first.** Every test that counts units reads them back from
     `usage_events` / `quota_reservations` as the OWNER, so what is asserted is the
     rows and not what the code believes it wrote.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from aerset_api import reservations
from aerset_api.tenancy import AGENT_QUERY, QUOTA_WEIGHTS
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)
WEIGHTS = QUOTA_WEIGHTS[AGENT_QUERY]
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
    # A SMALL pool on purpose: 40 parallel reservations over 5 connections.
    engine = create_async_engine(APP_URL, pool_size=5, max_overflow=0, pool_pre_ping=True)
    yield build_session_factory(engine)
    await engine.dispose()


@pytest_asyncio.fixture
async def tenant(owner):
    """A studio with NO `tenant_settings` row: the lazy-row case the advisory lock exists for."""
    t = f"quota-{uuid.uuid4().hex[:10]}"
    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": t},
        )
    yield t
    async with owner.begin() as c:
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": t})


async def _rows(owner, tenant, sql):
    async with owner.connect() as c:
        return (await c.execute(text(sql), {"t": tenant})).scalar_one()


async def _reserve(factory, tenant, **kw):
    kw.setdefault("cap", 10)
    return await reservations.reserve(factory, tenant, AGENT_QUERY, weights=WEIGHTS, when=NOW, **kw)


async def test_parallel_requests_cannot_pass_the_cap(factory, tenant, owner):
    results = await asyncio.gather(*[_reserve(factory, tenant) for _ in range(40)])
    ok = [r for r in results if r.status == "ok"]
    assert len(ok) == 10, "N parallel requests read 9 of 10 and all went through"
    assert {r.status for r in results} == {"ok", "cap"}
    held = await _rows(
        owner, tenant, "SELECT count(*) FROM quota_reservations WHERE tenant_id = :t"
    )
    assert held == 10


async def test_the_count_includes_what_was_already_spent(factory, tenant, owner):
    async with owner.begin() as c:
        for _ in range(8):
            await c.execute(
                text("INSERT INTO usage_events (tenant_id, kind) VALUES (:t, 'agent_query')"),
                {"t": tenant},
            )
    results = await asyncio.gather(*[_reserve(factory, tenant) for _ in range(12)])
    assert sum(r.status == "ok" for r in results) == 2


async def test_a_clip_weighs_its_units_and_the_video_rows_count(factory, tenant, owner):
    async with owner.begin() as c:
        await c.execute(
            text("INSERT INTO usage_events (tenant_id, kind) VALUES (:t, 'preflight_video')"),
            {"t": tenant},
        )  # weighs 2
    # 2 used of 5: reservations of 2 units pass at 2 and at 4, and refuse at 6.
    results = [await _reserve(factory, tenant, cap=5, units=2) for _ in range(3)]
    assert [r.status for r in results] == ["ok", "ok", "cap"]
    assert [r.used for r in results] == [2, 4, 6]


async def test_a_refund_gives_the_unit_back_and_only_once(factory, tenant, owner):
    first = await _reserve(factory, tenant, cap=1)
    assert first.reservation is not None
    assert (await _reserve(factory, tenant, cap=1)).status == "cap"
    await reservations.refund(factory, first.reservation)
    await reservations.refund(factory, first.reservation)  # idempotent
    assert (await _reserve(factory, tenant, cap=1)).status == "ok"


async def test_settling_in_the_request_transaction_counts_once_not_twice(factory, tenant, owner):
    got = await _reserve(factory, tenant, cap=2)
    assert got.reservation is not None
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await session.execute(
            text("INSERT INTO usage_events (tenant_id, kind) VALUES (:t, 'agent_query')"),
            {"t": tenant},
        )
        await reservations.settle(session, got.reservation)
        await session.commit()
    # One used, none pending: one unit left of two, not zero (double count) nor two.
    assert (await _reserve(factory, tenant, cap=2)).status == "ok"
    assert (await _reserve(factory, tenant, cap=2)).status == "cap"


async def test_abandon_keeps_the_unit_counted_unpriced(factory, tenant, owner):
    """The client closing the stream mid-turn must not give the turn back."""
    got = await _reserve(factory, tenant, cap=1)
    await reservations.abandon(factory, got.reservation, kind=AGENT_QUERY)
    await reservations.abandon(factory, got.reservation, kind=AGENT_QUERY)  # no second row
    rows = await _rows(
        owner,
        tenant,
        "SELECT count(*) FROM usage_events WHERE tenant_id = :t AND kind = 'agent_query' "
        "AND cost_nanoeuros IS NULL",
    )
    assert rows == 1
    assert (await _reserve(factory, tenant, cap=1)).status == "cap"


async def test_an_expired_reservation_stops_counting(factory, tenant, owner):
    got = await _reserve(factory, tenant, cap=1, ttl_s=60)
    assert got.status == "ok"
    async with owner.begin() as c:
        await c.execute(
            text(
                "UPDATE quota_reservations SET expires_at = now() - interval '1 second' "
                "WHERE tenant_id = :t"
            ),
            {"t": tenant},
        )
    assert (await _reserve(factory, tenant, cap=1)).status == "ok"


async def test_simultaneous_turns_are_bounded_apart_from_the_cap(factory, tenant):
    results = await asyncio.gather(
        *[_reserve(factory, tenant, cap=None, max_concurrent=2) for _ in range(9)]
    )
    assert sum(r.status == "ok" for r in results) == 2
    assert {r.status for r in results} == {"ok", "concurrency"}


async def test_one_tenant_cannot_spend_anothers_cap(factory, tenant, owner):
    other = f"quota-{uuid.uuid4().hex[:10]}"
    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": other},
        )
    try:
        await asyncio.gather(*[_reserve(factory, other, cap=3) for _ in range(5)])
        assert (await _reserve(factory, tenant, cap=1)).status == "ok"
    finally:
        async with owner.begin() as c:
            await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": other})


# --- the platform's budget ----------------------------------------------------


async def _spent_today(owner) -> int:
    """What the platform has spent today in THIS database (other tests priced rows too)."""
    async with owner.connect() as c:
        return int(
            (await c.execute(text("SELECT spent_nanoeuros FROM app_budget_state()"))).scalar_one()
        )


@pytest_asyncio.fixture
async def budget(owner):
    reservations.forget_budget_cache()
    async with owner.connect() as c:
        before = (
            await c.execute(text("SELECT enabled, daily_budget_nanoeuros FROM platform_budget"))
        ).one()

    async def set_(enabled: bool, budget_nano: int) -> None:
        async with owner.begin() as c:
            await c.execute(
                text("UPDATE platform_budget SET enabled = :e, daily_budget_nanoeuros = :b"),
                {"e": enabled, "b": budget_nano},
            )
        reservations.forget_budget_cache()

    yield set_
    await set_(before.enabled, before.daily_budget_nanoeuros)


async def test_the_switch_closes_the_tap_without_a_release(factory, budget):
    await budget(False, 25_000_000_000)
    with pytest.raises(reservations.PlatformPaused) as raised:
        await reservations.check_platform_budget(factory)
    assert raised.value.code == "platform.ai_paused"
    assert raised.value.status_code == 503


async def test_the_daily_budget_counts_what_was_spent_today_across_tenants(
    factory, tenant, owner, budget
):
    await budget(True, 10_000_000_000)  # 10 EUR
    await reservations.check_platform_budget(factory)  # nothing spent: open
    async with owner.begin() as c:
        await c.execute(
            text(
                "INSERT INTO usage_events (tenant_id, kind, cost_nanoeuros) "
                "VALUES (:t, 'agent_query', 10000000000)"
            ),
            {"t": tenant},
        )
    reservations.forget_budget_cache()
    with pytest.raises(reservations.PlatformPaused) as raised:
        await reservations.check_platform_budget(factory)
    assert raised.value.code == "platform.ai_budget_spent"


async def test_yesterdays_spend_does_not_close_today(factory, tenant, owner, budget):
    await budget(True, 10_000_000_000)
    async with owner.begin() as c:
        await c.execute(
            text(
                "INSERT INTO usage_events (tenant_id, kind, cost_nanoeuros, created_at) "
                "VALUES (:t, 'agent_query', 99000000000, :y)"
            ),
            {"t": tenant, "y": datetime.now(UTC) - timedelta(days=2)},
        )
    await reservations.check_platform_budget(factory)


async def test_reservations_in_flight_count_towards_the_day_and_byok_does_not(
    factory, tenant, owner, budget
):
    await budget(True, await _spent_today(owner) + 1_000_000_000)  # 1 EUR of room
    for _ in range(2):  # 2 x 0.5 EUR estimated, platform pays: the whole euro
        await _reserve(factory, tenant, cap=None, est_nanoeuros=500_000_000)
    with pytest.raises(reservations.PlatformPaused):  # the third finds the day spent
        await _reserve(factory, tenant, cap=None, est_nanoeuros=500_000_000)
    reservations.forget_budget_cache()
    with pytest.raises(reservations.PlatformPaused):
        await reservations.check_platform_budget(factory)
    # And a BYOK reservation of the same size is not the platform's money.
    byok = f"quota-{uuid.uuid4().hex[:10]}"
    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": byok},
        )
        await c.execute(text("DELETE FROM quota_reservations WHERE tenant_id = :t"), {"t": tenant})
    try:
        await _reserve(factory, byok, cap=None, est_nanoeuros=0, payer=reservations.BYOK)
        reservations.forget_budget_cache()
        await reservations.check_platform_budget(factory)
    finally:
        async with owner.begin() as c:
            await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": byok})


async def test_the_app_role_cannot_write_the_budget_directly(factory):
    async with factory() as session:
        with pytest.raises(Exception, match="permission denied"):
            await session.execute(text("UPDATE platform_budget SET enabled = false"))


async def test_the_app_role_cannot_read_every_tenants_reservations_by_setting_the_switch(
    factory, tenant, owner
):
    """`platform_read` is scoped TO the owner role (as 0052's policies are): `aerset_app`
    setting `app.platform` itself must still see only its own tenant's rows."""
    await _reserve(factory, tenant, cap=5)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform', 'on', true)"))
        await session.execute(text("SELECT set_config('app.tenant_id', 'somebody-else', true)"))
        seen = (await session.execute(text("SELECT count(*) FROM quota_reservations"))).scalar_one()
    assert seen == 0


# --- the count reads ONE snapshot (the Places race, #543) ----------------------


async def test_a_half_committed_settle_is_never_invisible_to_the_count(factory, tenant, owner):
    """A request's settle (flip to `settled`) and its usage row commit TOGETHER. While that
    transaction is open the unit must count as pending; after its COMMIT, as used."""
    got = await _reserve(factory, tenant, cap=2)
    assert got.reservation is not None
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        await session.execute(
            text("INSERT INTO usage_events (tenant_id, kind) VALUES (:t, 'agent_query')"),
            {"t": tenant},
        )
        await reservations.settle(session, got.reservation)
        # Not committed: the other request still sees the reservation and not the row.
        mid = await _reserve(factory, tenant, cap=2)
        assert (mid.status, mid.used) == ("ok", 1)
        await session.commit()
    after = await _reserve(factory, tenant, cap=3)
    assert (after.status, after.used) == ("ok", 2)  # 1 used + 1 pending, none lost


async def test_the_count_is_one_statement_and_so_one_snapshot(owner):
    """READ COMMITTED snapshots per STATEMENT: used and pending read in two statements let a
    COMMIT slip between them and the unit be counted by neither. Guard the shape."""
    async with owner.connect() as c:
        src = (
            await c.execute(text("SELECT prosrc FROM pg_proc WHERE proname = 'app_reserve_quota'"))
        ).scalar_one()
    assert "INTO v_used, v_pending, v_open" in src
    assert "INTO v_used;" not in src


async def test_parallel_reservations_never_pass_the_cap_across_many_rounds(factory, owner):
    """The race was ~1 run in 6 with ten requests: loop it so a regression cannot hide."""
    for _ in range(25):
        t = f"quota-{uuid.uuid4().hex[:10]}"
        async with owner.begin() as c:
            await c.execute(
                text(
                    'INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'
                ),
                {"t": t},
            )
        try:

            async def one(t=t):
                got = await _reserve(factory, t, cap=3)
                if got.reservation is None:
                    return got
                async with factory() as session:
                    await session.execute(
                        text("SELECT set_config('app.tenant_id', :t, true)"), {"t": t}
                    )
                    await session.execute(
                        text(
                            "INSERT INTO usage_events (tenant_id, kind) VALUES (:t, 'agent_query')"
                        ),
                        {"t": t},
                    )
                    await reservations.settle(session, got.reservation)
                    await session.commit()
                return got

            results = await asyncio.gather(*[one() for _ in range(12)])
            assert sum(r.status == "ok" for r in results) == 3
        finally:
            async with owner.begin() as c:
                await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": t})


async def test_parallel_reservations_cannot_overshoot_the_daily_budget(
    factory, tenant, owner, budget
):
    """The budget is decided INSIDE the reservation, under a global lock: with 1 EUR left and
    0.5 EUR estimated per call, exactly two get in however many arrive together."""
    await budget(True, await _spent_today(owner) + 1_000_000_000)  # exactly 1 EUR of room
    reservations.forget_budget_cache()

    async def one():
        try:
            return await _reserve(factory, tenant, cap=None, est_nanoeuros=500_000_000)
        except reservations.PlatformPaused as paused:
            return paused

    for _ in range(5):
        async with owner.begin() as c:
            await c.execute(
                text("DELETE FROM quota_reservations WHERE tenant_id = :t"), {"t": tenant}
            )
        results = await asyncio.gather(*[one() for _ in range(20)])
        ok = [r for r in results if not isinstance(r, reservations.PlatformPaused)]
        assert len(ok) == 2, [type(r).__name__ for r in results]
        refused = [r for r in results if isinstance(r, reservations.PlatformPaused)]
        assert {r.code for r in refused} == {"platform.ai_budget_spent"}


async def test_the_switch_also_closes_the_reservation_itself(factory, tenant, budget):
    await budget(False, 25_000_000_000)
    with pytest.raises(reservations.PlatformPaused) as raised:
        await _reserve(factory, tenant, cap=None)
    assert raised.value.code == "platform.ai_paused"
    # A BYOK reservation is not the platform's money: the switch does not stop it.
    assert (await _reserve(factory, tenant, cap=None, payer=reservations.BYOK)).status == "ok"
