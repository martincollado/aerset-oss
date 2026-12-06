# SPDX-License-Identifier: AGPL-3.0-or-later
"""Marking a warning as read has to be exact, not approximately right.

The studio draws an unread counter on every page. If that number and the list it
links to can disagree, the counter is worse than nothing: it sends the operator
looking for a warning that is not there. So the count is asserted against the
same rows the list returns, and both are asserted to stop at the tenant.

The other property here is that reading is recorded once. A double submit — the
browser retrying a POST, an operator clicking twice — must not move the
timestamp that says when the warning was actually seen.

Requires the local stack: `docker compose up -d --build migrate`.
Skipped (never silently passed) when the database is unreachable.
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
from aerset_domain.persistence.models import Notification

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio


class _Principal:
    """The fields the routes read.

    `user_id` arrived with the two-front bell (#231, F3): the routes now also set
    `app.user_id` and count the person's own `user_notifications`. A fresh id per
    instance owns none of those rows, so the studio-only counts these tests
    assert are unchanged — the person side contributes zero here, and its own
    coverage lives in `test_person_bell.py`.
    """

    def __init__(self, tenant_id: str, user_id: str | None = None) -> None:
        self.tenant_id = tenant_id
        self.user_id = user_id or f"u-ntf-{uuid.uuid4().hex[:8]}"


@pytest_asyncio.fixture
async def tenants():
    """Two tenants, so cross-tenant leakage is a failing test and not a review."""
    suffix = uuid.uuid4().hex[:8]
    a, b = f"t-ntf-a-{suffix}", f"t-ntf-b-{suffix}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            for tid in (a, b):
                await conn.execute(
                    text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                    {"id": tid},
                )
                await conn.execute(
                    text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"),
                    {"t": tid},
                )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield a, b
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = ANY(:ids)'), {"ids": [a, b]})
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


async def _bind(session, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def _notify(session, tenant_id: str, key: str) -> Notification:
    n = Notification(
        tenant_id=tenant_id,
        kind="DOCUMENT_EXPIRY",
        severity="WARN",
        title=f"Aviso {key}",
        dedupe_key=key,
    )
    session.add(n)
    await session.flush()
    return n


async def test_marking_one_read_is_recorded_once(tenants, session_factory) -> None:
    tenant, _ = tenants
    async with session_factory() as session:
        await _bind(session, tenant)
        principal = _Principal(tenant)
        n = await _notify(session, tenant, "doc:1:7")

        first = await mark_read(n.id, session, principal)
        assert first.read_at is not None

        # A second submit must not rewrite when the warning was seen.
        again = await mark_read(n.id, session, principal)
        assert again.read_at == first.read_at

        await session.rollback()


async def test_read_ones_leave_the_unread_list_but_not_the_history(
    tenants, session_factory
) -> None:
    tenant, _ = tenants
    async with session_factory() as session:
        await _bind(session, tenant)
        principal = _Principal(tenant)
        keep = await _notify(session, tenant, "doc:2:30")
        gone = await _notify(session, tenant, "doc:3:30")

        await mark_read(gone.id, session, principal)

        unread = await list_notifications(session, principal, unread_only=True)
        assert [n.id for n in unread] == [keep.id]

        history = await list_notifications(session, principal, unread_only=False)
        assert {n.id for n in history} == {keep.id, gone.id}

        await session.rollback()


async def test_summary_matches_the_list_and_stops_at_the_tenant(tenants, session_factory) -> None:
    """The navigation badge comes from this count; the page comes from the list."""
    tenant, other = tenants
    async with session_factory() as session:
        await _bind(session, tenant)
        principal = _Principal(tenant)
        await _notify(session, tenant, "doc:4:30")
        await _notify(session, tenant, "doc:5:30")
        read_one = await _notify(session, tenant, "doc:6:30")
        await mark_read(read_one.id, session, principal)

        counts = await summary(session, principal)
        unread = await list_notifications(session, principal, unread_only=True)
        assert counts.unread == len(unread) == 2
        assert counts.total == 3

        # The other tenant's context sees none of it, and its own rows are not
        # counted into this one.
        await session.rollback()

    async with session_factory() as session:
        await _bind(session, other)
        assert (await summary(session, _Principal(other))).total == 0
        await session.rollback()


async def test_mark_all_read_clears_the_backlog_and_only_the_backlog(
    tenants, session_factory
) -> None:
    tenant, other = tenants
    async with session_factory() as session:
        await _bind(session, other)
        await _notify(session, other, "doc:9:30")
        await session.commit()

    async with session_factory() as session:
        await _bind(session, tenant)
        principal = _Principal(tenant)
        already = await _notify(session, tenant, "doc:7:30")
        await mark_read(already.id, session, principal)
        seen_at = already.read_at
        await _notify(session, tenant, "doc:8:30")

        result = await mark_all_read(session, principal)
        assert result.updated == 1

        counts = await summary(session, principal)
        assert counts.unread == 0
        assert counts.total == 2
        # The one that was already read keeps the moment it was read.
        await session.refresh(already)
        assert already.read_at == seen_at

        await session.rollback()

    # The other tenant's warning is still waiting for it.
    async with session_factory() as session:
        await _bind(session, other)
        assert (await summary(session, _Principal(other))).unread == 1
        await session.rollback()
