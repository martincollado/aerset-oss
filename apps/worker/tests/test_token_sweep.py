# SPDX-License-Identifier: AGPL-3.0-or-later
"""The extension-credential sweep, against a real database.

A `DELETE` with one condition too many or too few cannot be seen by reading it:
it is seen when it deletes a row it should not have. These tests exist for both
directions of the error — deleting too much (a live credential, or a freshly
revoked one the user still has to be able to see) and deleting too little (the
list going on filling up with dead things).

It skips, it never passes in silence, when there is no Postgres: same criterion
as `test_tenant_isolation.py`.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from aerset_worker.jobs.token_sweep import sweep_extension_tokens
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from aerset_domain.tokens import EXTENSION_TOKEN_PURGE_DAYS

URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)


@pytest.fixture
async def factory():
    engine = create_async_engine(URL, poolclass=None)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        pytest.skip("Postgres no está disponible")
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _seed(factory, *, revoked_at, last_used_at) -> str:
    """A credential in whatever state the test asks for. Returns its unique name."""
    name = f"prueba-{uuid.uuid4().hex[:12]}"
    async with factory() as session:
        tenant = (
            await session.execute(text("SELECT tenant_id FROM tenant_settings LIMIT 1"))
        ).scalar()
        if tenant is None:
            pytest.skip("La base no tiene ningún tenant sembrado")
        user = (await session.execute(text('SELECT id FROM "user" LIMIT 1'))).scalar()
        await session.execute(
            text(
                "INSERT INTO extension_tokens "
                "(id, tenant_id, user_id, token_hash, name, created_at, updated_at, "
                " last_used_at, revoked_at) "
                "VALUES (uuidv7(), :t, :u, :h, :n, now(), now(), :lu, :rv)"
            ),
            {
                "t": tenant,
                "u": user,
                "h": uuid.uuid4().hex,
                "n": name,
                "lu": last_used_at,
                "rv": revoked_at,
            },
        )
        await session.commit()
    return name


async def _exists(factory, name: str) -> bool:
    async with factory() as session:
        return (
            await session.execute(
                text("SELECT count(*) FROM extension_tokens WHERE name = :n"), {"n": name}
            )
        ).scalar() > 0


async def _clean(factory, name: str) -> None:
    async with factory() as session:
        await session.execute(text("DELETE FROM extension_tokens WHERE name = :n"), {"n": name})
        await session.commit()


async def test_it_deletes_what_was_revoked_long_ago(factory) -> None:
    old = datetime.now(tz=UTC) - timedelta(days=EXTENSION_TOKEN_PURGE_DAYS + 1)
    name = await _seed(factory, revoked_at=old, last_used_at=old)
    await sweep_extension_tokens(factory)
    assert not await _exists(factory, name)


async def test_it_keeps_what_was_revoked_recently(factory) -> None:
    """The grace window is the point: «lo he revocado sin querer»."""
    yesterday = datetime.now(tz=UTC) - timedelta(days=1)
    name = await _seed(factory, revoked_at=yesterday, last_used_at=yesterday)
    try:
        await sweep_extension_tokens(factory)
        assert await _exists(factory, name)
    finally:
        await _clean(factory, name)


async def test_it_does_not_touch_a_live_credential(factory) -> None:
    """The worst one to delete: in use and not revoked."""
    now = datetime.now(tz=UTC)
    name = await _seed(factory, revoked_at=None, last_used_at=now)
    try:
        await sweep_extension_tokens(factory)
        assert await _exists(factory, name)
    finally:
        await _clean(factory, name)


async def test_what_is_revoked_now_survives_its_own_pass(factory) -> None:
    """Revoking for disuse and deleting can NOT happen in the same sweep.

    If they did, a credential would go from alive to non-existent without anybody
    getting to see it revoked, and the user would be left not knowing what
    happened.
    """
    long_ago = datetime.now(tz=UTC) - timedelta(days=365)
    name = await _seed(factory, revoked_at=None, last_used_at=long_ago)
    try:
        result = await sweep_extension_tokens(factory)
        assert result["revoked"] >= 1
        assert await _exists(factory, name)
    finally:
        await _clean(factory, name)
