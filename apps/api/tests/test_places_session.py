# SPDX-License-Identifier: AGPL-3.0-or-later
"""Places sessions are authorised, counted and capped before Google is called (#543).

Through the REAL ASGI stack with the `aerset_app` role and a real `session` row: the
identity, the plan, the reservation and the usage row all come out of the database.
"""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover
        await engine.dispose()
        pytest.skip(f"no database: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def studio(owner):
    sfx = uuid.uuid4().hex[:10]
    d = {"tenant": f"places-{sfx}", "user": f"u-{sfx}", "token": f"tk-{sfx}"}
    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": d["tenant"]},
        )
        await c.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"),
            {"t": d["tenant"]},
        )
        await c.execute(
            text('INSERT INTO "user"(id,name,email) VALUES (:u,:n,:e)'),
            {"u": d["user"], "n": "Ana", "e": f"{d['user']}@ejemplo.test"},
        )
        await c.execute(
            text('INSERT INTO "member"(id,"organizationId","userId",role) VALUES (:i,:o,:u,:r)'),
            {"i": f"m-{sfx}", "o": d["tenant"], "u": d["user"], "r": "owner"},
        )
        await c.execute(
            text(
                'INSERT INTO "session"(id,"expiresAt",token,"userId","activeOrganizationId") '
                "VALUES (:i, now() + interval '1 day', :tk, :u, :o)"
            ),
            {"i": f"s-{sfx}", "tk": d["token"], "u": d["user"], "o": d["tenant"]},
        )
    yield d
    async with owner.begin() as c:
        await c.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": d["tenant"]})
        await c.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": d["user"]})


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    os.environ["DEV_AUTH_BYPASS"] = "false"
    os.environ["ENVIRONMENT"] = "local"
    try:
        with TestClient(app) as c:
            yield c
    finally:
        get_settings.cache_clear()


async def _spend(owner, tenant: str, n: int) -> None:
    async with owner.begin() as c:
        for _ in range(n):
            await c.execute(
                text(
                    "INSERT INTO usage_events (tenant_id, kind, ref_id) "
                    "VALUES (:t, 'places_session', :r)"
                ),
                {"t": tenant, "r": uuid.uuid4()},
            )


def _post(client, studio, token):
    return client.post(
        "/v1/places/session",
        json={"session": str(token)},
        headers={"Authorization": f"Bearer {studio['token']}"},
    )


async def _rows(owner, tenant) -> int:
    async with owner.connect() as c:
        return (
            await c.execute(
                text(
                    "SELECT count(*) FROM usage_events WHERE tenant_id=:t AND kind='places_session'"
                ),
                {"t": tenant},
            )
        ).scalar_one()


@pytest.mark.asyncio
async def test_a_session_is_counted_once_however_many_requests_ride_on_it(client, studio, owner):
    token = uuid.uuid4()
    assert [_post(client, studio, token).status_code for _ in range(5)] == [204] * 5
    assert await _rows(owner, studio["tenant"]) == 1
    async with owner.connect() as c:
        cost = (
            await c.execute(
                text(
                    "SELECT cost_nanoeuros FROM usage_events WHERE tenant_id=:t AND kind='places_session'"
                ),
                {"t": studio["tenant"]},
            )
        ).scalar_one()
    assert cost and cost > 0, "the session must carry its price so it enters the daily budget"


@pytest.mark.asyncio
async def test_the_monthly_cap_refuses_with_a_402(client, studio, owner):
    await _spend(owner, studio["tenant"], 30)  # FREE: 30
    r = _post(client, studio, uuid.uuid4())
    assert r.status_code == 402
    assert r.json()["code"] == "quota.places_exhausted"
    # A session already counted still works: it is one unit, and it is spent.
    assert await _rows(owner, studio["tenant"]) == 30


@pytest.mark.asyncio
async def test_parallel_new_sessions_cannot_pass_the_cap(client, studio, owner):
    await _spend(owner, studio["tenant"], 27)  # three left of 30
    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(lambda _: _post(client, studio, uuid.uuid4()).status_code, range(10)))
    assert codes.count(204) == 3, codes
    assert set(codes) <= {204, 402}
    assert await _rows(owner, studio["tenant"]) == 30


@pytest.mark.asyncio
async def test_a_token_that_is_not_a_uuid_is_refused_before_anything_is_counted(
    client, studio, owner
):
    r = client.post(
        "/v1/places/session",
        json={"session": "x&fields=*"},
        headers={"Authorization": f"Bearer {studio['token']}"},
    )
    assert r.status_code == 422
    assert await _rows(owner, studio["tenant"]) == 0


@pytest.mark.asyncio
async def test_no_session_no_authorisation(client):
    r = client.post("/v1/places/session", json={"session": str(uuid.uuid4())})
    assert r.status_code in (401, 403)


@pytest.mark.asyncio
async def test_a_counted_token_is_not_free_forever(client, studio, owner):
    token = uuid.uuid4()
    assert _post(client, studio, token).status_code == 204
    async with owner.begin() as c:
        await c.execute(
            text(
                "UPDATE usage_events SET created_at = now() - interval '11 minutes' "
                "WHERE tenant_id = :t AND kind = 'places_session'"
            ),
            {"t": studio["tenant"]},
        )
    assert _post(client, studio, token).status_code == 204
    assert await _rows(owner, studio["tenant"]) == 2, "an old token is a NEW session for Google"
