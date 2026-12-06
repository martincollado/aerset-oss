# SPDX-License-Identifier: AGPL-3.0-or-later
"""`ai_gateway_keys` against a real PostgreSQL, as the role the API runs as (aerset#610).

The issuer is exercised with a mock proxy; everything else is the database: the tenant policy
(one studio cannot read another's sealed token), the first-use mint under the advisory lock,
and `prune` (the owner's session, across tenants) deleting the key and the row of a studio
that no longer exists while leaving a live one alone. Skipped, never silently passed, when the
database is unreachable.
"""

from __future__ import annotations

import json
import os
import uuid
from decimal import Decimal

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.ai_gateway import alias_for
from aerset_domain.ai_gateway_keys import GatewayKeys, IssuerSettings
from aerset_domain.persistence.database import build_engine

APP_URL = os.environ.get(
    "TEST_DATABASE_URL",
    os.environ.get(
        "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
    ),
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)

pytestmark = pytest.mark.asyncio


#: The organizations this file minted a key for, so the cleanup deletes THEM and not "whatever
#: starts with it610:" (test_tests_own_their_rows.py: a prefix is a convention, not ownership).
_MINE: list[str] = []


def _own(*tenants: str) -> None:
    _MINE.extend(tenants)


@pytest_asyncio.fixture
async def engines():
    app, owner = build_engine(APP_URL), build_engine(ADMIN_URL)
    try:
        async with owner.connect() as conn:
            await conn.execute(text("SELECT 1 FROM ai_gateway_keys LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await app.dispose()
        await owner.dispose()
        pytest.skip(f"database not available: {exc}")
    yield app, owner
    async with owner.begin() as conn:
        await conn.execute(
            text(
                "DELETE FROM ai_gateway_keys WHERE tenant_id = ANY(:mine) AND key_alias LIKE 'it610:%'"
            ),
            {"mine": list(_MINE)},
        )
        _MINE.clear()
    await app.dispose()
    await owner.dispose()


def _proxy(calls: list[httpx2.Request]) -> httpx2.MockTransport:
    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        body = json.loads(request.content)
        if request.url.path == "/key/generate":
            return httpx2.Response(200, json={"key": f"sk-{body['key_alias']}"})
        return httpx2.Response(200, json={"deleted_keys": body.get("key_aliases", [])})

    return httpx2.MockTransport(handler)


def _keys(app_engine, calls) -> GatewayKeys:
    factory = async_sessionmaker(app_engine, class_=AsyncSession, expire_on_commit=False)
    settings = IssuerSettings(
        admin_url="http://backend:4001",
        issuer_key="sk-issuer",
        team_id="team",
        alias_prefix="it610",
        secret="s",
        budget_usd=Decimal("2"),
    )
    return GatewayKeys(settings, factory, transport=_proxy(calls))


async def test_first_use_mints_once_and_a_studio_cannot_read_anothers_row(engines):
    app, _owner = engines
    calls: list = []
    keys = _keys(app, calls)
    a, b = f"t-{uuid.uuid4().hex[:8]}", f"t-{uuid.uuid4().hex[:8]}"
    _own(a, b)
    ka, kb = await keys.key_for(a), await keys.key_for(b)
    assert ka == f"sk-{alias_for('it610', a)}" and kb != ka
    assert await keys.key_for(a) == ka
    assert [c.url.path for c in calls].count("/key/generate") == 2

    # The tenant policy, as the API role: with A's context, only A's row exists.
    async with app.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
        seen = (await conn.execute(text("SELECT tenant_id FROM ai_gateway_keys"))).scalars().all()
        assert seen == [a]
        unscoped_b = (
            await conn.execute(
                text("SELECT count(*) FROM ai_gateway_keys WHERE tenant_id = :t"), {"t": b}
            )
        ).scalar_one()
        assert unscoped_b == 0
    # And with no context at all: nothing (fail closed).
    async with app.begin() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM ai_gateway_keys"))).scalar_one() == 0


async def test_prune_revokes_the_key_of_a_deleted_studio_and_spares_a_live_one(engines):
    app, owner = engines
    calls: list = []
    keys = _keys(app, calls)
    live = "dev-tenant"  # exists in `organization` (seeded)
    ghost = f"t-{uuid.uuid4().hex[:8]}"
    # `dev-tenant`'s alias must carry the test prefix for the cleanup; mint both.
    _own(ghost, live)
    await keys.key_for(ghost)
    await keys.key_for(live)
    calls.clear()
    async with AsyncSession(owner) as session:
        removed = await keys.prune(session)
    assert removed >= 1
    deleted = [
        json.loads(c.content)["key_aliases"][0] for c in calls if c.url.path == "/key/delete"
    ]
    assert alias_for("it610", ghost) in deleted
    assert alias_for("it610", live) not in deleted
    async with owner.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text("SELECT tenant_id FROM ai_gateway_keys WHERE tenant_id IN (:g, :l)"),
                    {"g": ghost, "l": live},
                )
            )
            .scalars()
            .all()
        )
    assert rows == [live]
