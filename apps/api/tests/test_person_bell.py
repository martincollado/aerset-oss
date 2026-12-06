# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bell that sums two fronts: the studio's and the person's (#231, F3).

`routes/notifications.py` used to count only `notifications`, by tenant. Since the
job-board alerts it also counts `user_notifications`, by user — a SEPARATE table
with a SEPARATE frontier. What is pinned here:

  - the badge is the SUM of the two exact counts, and the list MERGES both;
  - a person's notice reaches THIS person and not their studio colleague — RLS on
    `user_notifications` sees to it, so «any member» does not widen it;
  - marking one read finds it on whichever front it lives, and is idempotent;
  - marking all read clears both fronts.

The studio side is exercised by `test_notifications_read.py`; this file is the
person side and the sum. The person notices are written through the platform door
(`app_platform_notify_user`), exactly as the sweep does, because the application
role cannot insert them. Requires the local stack; skips when unreachable.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.routes.notifications import (
    list_notifications,
    mark_all_read,
    mark_read,
    summary,
)
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio


class _Principal:
    """The two fields the bell routes read: the tenant and the person."""

    def __init__(self, tenant_id: str, user_id: str) -> None:
        self.tenant_id = tenant_id
        self.user_id = user_id


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def app_factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


@pytest_asyncio.fixture
async def world(owner_engine):
    """A studio and two of its people, so «only this person» is a failing test and
    not a review. Cleaned up by cascade."""
    sfx = uuid.uuid4().hex[:8]
    d = {"tenant": f"bell-{sfx}", "ana": f"bell-ana-{sfx}", "luis": f"bell-luis-{sfx}"}
    async with owner_engine.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        for who in (d["ana"], d["luis"]):
            await conn.execute(
                text('INSERT INTO "user"(id,name,email) VALUES (:u,:u,:e)'),
                {"u": who, "e": f"{who}@example.test"},
            )
    yield d
    async with owner_engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await conn.execute(
            text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [d["ana"], d["luis"]]}
        )


async def _notify(owner_engine, user_id: str, key: str) -> None:
    """Write a person notice through the ONE door, as the sweep does."""
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                "SELECT app_platform_notify_user("
                ":u, 'JOB_ALERT', 'INFO', 'Nuevo rodaje', 'cuerpo', :href, :key)"
            ),
            {"u": user_id, "href": "/studio/bolsa/p1", "key": key},
        )


async def _bind(session, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def _studio_notice(session, tenant_id: str, key: str):
    """A studio notice, inserted by the application role (which may)."""
    row = (
        await session.execute(
            text(
                "INSERT INTO notifications (tenant_id, kind, severity, title, dedupe_key) "
                "VALUES (:t, 'DOCUMENT_EXPIRY', 'WARN', 'Caduca', :k) RETURNING id"
            ),
            {"t": tenant_id, "k": key},
        )
    ).scalar_one()
    return row


async def test_the_badge_sums_both_fronts(world, owner_engine, app_factory):
    await _notify(owner_engine, world["ana"], "job:a1")
    await _notify(owner_engine, world["ana"], "job:a2")
    async with app_factory() as session:
        await _bind(session, world["tenant"])
        principal = _Principal(world["tenant"], world["ana"])
        await _studio_notice(session, world["tenant"], "doc:1:30")
        await session.flush()

        counts = await summary(session, principal)
        # One studio notice + two person notices, all unread.
        assert counts.unread == 3
        assert counts.total == 3
        await session.rollback()


async def test_the_list_merges_both_and_a_person_notice_carries_its_href(
    world, owner_engine, app_factory
):
    await _notify(owner_engine, world["ana"], "job:b1")
    async with app_factory() as session:
        await _bind(session, world["tenant"])
        principal = _Principal(world["tenant"], world["ana"])
        await _studio_notice(session, world["tenant"], "doc:2:30")
        await session.flush()

        rows = await list_notifications(session, principal, unread_only=True)
        kinds = {r.kind for r in rows}
        assert "JOB_ALERT" in kinds and "DOCUMENT_EXPIRY" in kinds
        job = next(r for r in rows if r.kind == "JOB_ALERT")
        assert job.href == "/studio/bolsa/p1"
        await session.rollback()


async def test_a_persons_notice_is_only_theirs(world, owner_engine, app_factory):
    """Ana's alert is not Luis's, even though they share a studio: «any member»
    widens the studio warnings, never the person ones."""
    await _notify(owner_engine, world["ana"], "job:c1")
    async with app_factory() as session:
        await _bind(session, world["tenant"])
        luis = _Principal(world["tenant"], world["luis"])
        assert (await summary(session, luis)).total == 0
        assert await list_notifications(session, luis, unread_only=False) == []
        await session.rollback()


async def test_marking_a_person_notice_read_finds_it_and_is_idempotent(
    world, owner_engine, app_factory
):
    await _notify(owner_engine, world["ana"], "job:d1")
    async with app_factory() as session:
        await _bind(session, world["tenant"])
        principal = _Principal(world["tenant"], world["ana"])
        rows = await list_notifications(session, principal, unread_only=True)
        notice_id = rows[0].id

        first = await mark_read(notice_id, session, principal)
        assert first.read_at is not None
        again = await mark_read(notice_id, session, principal)
        assert again.read_at == first.read_at

        assert (await summary(session, principal)).unread == 0
        await session.rollback()


async def test_mark_all_read_clears_both_fronts(world, owner_engine, app_factory):
    await _notify(owner_engine, world["ana"], "job:e1")
    async with app_factory() as session:
        await _bind(session, world["tenant"])
        principal = _Principal(world["tenant"], world["ana"])
        await _studio_notice(session, world["tenant"], "doc:3:30")
        await session.flush()

        result = await mark_all_read(session, principal)
        # One studio + one person, both cleared.
        assert result.updated == 2
        assert (await summary(session, principal)).unread == 0
        await session.rollback()
