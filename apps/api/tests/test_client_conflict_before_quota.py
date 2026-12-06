# SPDX-License-Identifier: AGPL-3.0-or-later
"""With the cap full, an existing client answers 409 and not 402 (review #164, B3).

Measured in the review: with the three FREE slots taken, `POST /v1/clients` with
`AYUNTAMIENTO DE SANTANDER` —a name already on file, in another case— answered
**402 «mejora de plan»**. So somebody who does not lack room, but already has the
record in front of them, was asked for money; and the 402 sends them to
`/precios` to solve something paying does not solve. The diagnosis was false,
which is what makes it expensive.

## What is pinned, and why it takes two tests and not one

The bug is an ORDER, so a single assertion cannot see it: what has to hold is
that **in the same state** —cap full— a duplicate name comes out 409 and a new
one comes out 402. Checking only the first would pass with the quota removed
altogether, which is the opposite mistake.

The prior query added by the fix is a courtesy and NOT the frontier: the index is
still what refuses a duplicate, because a query before the write is not atomic
(two tabs cross it and the index decides anyway) and because the day a client
arrives through an import it will not pass this route at all. `test_clients.py`
defends that half against the database, with SQL, and it stays exactly as it was.

It goes through the real ASGI stack with the `aerset_app` role, because what is
being asserted is which of two guards speaks first, and both live in the route.
It needs the local stack (`docker compose up -d postgres` + `alembic upgrade
head`) and it SKIPS —never passes silently— when unreachable.
"""

from __future__ import annotations

import importlib.util
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.entitlements import limits_for
from aerset_domain.enums import Plan
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

DEV_TENANT = "dev-tenant"

#: The published constant of the development shortcut (`DEV_BYPASS_TOKEN`).
AUTH = {"Authorization": "Bearer dev-bypass-token"}

pytestmark = pytest.mark.asyncio

# The 402 these assert is the PLAN's (Cloud, #611 F1b): Community has no plan to refuse with.
needs_cloud = pytest.mark.skipif(
    importlib.util.find_spec("aerset_cloud") is None, reason="plan limits are Cloud (ADR-065)"
)


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def full_book(owner):
    """The tenant's cap, full, with one known name inside.

    Seeded with the OWNER role: the point is to arrive at the route with the cap
    already reached, not to test the route's own writes. It TOPS UP rather than
    emptying — a developer's local database may have its own clients and this
    test has no business deleting them — and it only removes what it added.
    """
    cap = limits_for(Plan.FREE).clients
    assert cap is not None, "FREE stopped capping clients: this test no longer measures anything"

    suffix = uuid.uuid4().hex[:8]
    taken = f"Ayuntamiento de Prueba {suffix}"
    # A fiscal id unique per run: `dev-tenant` carries seeded clients and 0065's
    # index is per tenant, so a fixed one collides with whatever is already there.
    tax_id = f"B{uuid.uuid4().int % 100_000_000:08d}"
    created: list[str] = []

    async with owner.begin() as conn:
        # The plan has to be the one whose cap is being exercised. `seed.py` puts
        # `dev-tenant` on EXPERT, so on a freshly seeded database —the CI's— this
        # used to SKIP, i.e. the order it pins was never checked there (#285). It is
        # moved to FREE for the test and put back in the teardown, whatever happens:
        # a developer's studio must come out on the plan it went in on. The owner
        # writes it with the tenant's context set, which is what `FORCE` asks of an
        # owner that is not a superuser.
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": DEV_TENANT})
        plan = (
            await conn.execute(
                text("SELECT plan FROM tenant_settings WHERE tenant_id = :t"), {"t": DEV_TENANT}
            )
        ).scalar_one()
        await conn.execute(
            text("UPDATE tenant_settings SET plan = :p WHERE tenant_id = :t"),
            {"p": Plan.FREE.value, "t": DEV_TENANT},
        )

        already = (
            await conn.execute(
                text("SELECT count(*) FROM clients WHERE tenant_id = :t"), {"t": DEV_TENANT}
            )
        ).scalar_one()
        names = [(taken, tax_id)] + [
            (f"Relleno {suffix} {i}", None) for i in range(max(0, cap - already - 1))
        ]
        for name, fiscal in names:
            row = (
                await conn.execute(
                    text(
                        "INSERT INTO clients (tenant_id, name, tax_id) "
                        "VALUES (:t, :n, :f) RETURNING CAST(id AS text)"
                    ),
                    {"t": DEV_TENANT, "n": name, "f": fiscal},
                )
            ).scalar_one()
            created.append(row)

    try:
        yield {"name": taken, "tax_id": tax_id}
    finally:
        async with owner.begin() as conn:
            # `CAST(... AS uuid[])` and not `:ids::uuid[]`: the `::` right after a
            # bind parameter is read by SQLAlchemy as another parameter.
            await conn.execute(
                text("DELETE FROM clients WHERE id = ANY(CAST(:ids AS uuid[]))"), {"ids": created}
            )
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": DEV_TENANT}
            )
            await conn.execute(
                text("UPDATE tenant_settings SET plan = :p WHERE tenant_id = :t"),
                {"p": plan, "t": DEV_TENANT},
            )


@pytest.fixture
def client(monkeypatch):
    """The real ASGI stack with the development shortcut on.

    `DEV_AUTH_BYPASS` **and** `ENVIRONMENT`, because the effective flag is the
    AND of the two (audit #94), and with `monkeypatch` rather than by writing
    `os.environ`: pytest walks the files alphabetically and a flag left set turns
    red the test that checks the default is off, in a file that has nothing to do
    with this one.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("ENVIRONMENT", "local")
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c
    monkeypatch.undo()
    get_settings.cache_clear()


async def test_an_existing_client_is_a_409_even_with_the_cap_full(client, full_book):
    """The one that was 402. Whoever already has the record needs the way out,
    not a price list — and the message says which way out it is."""
    r = client.post("/v1/clients", headers=AUTH, json={"name": full_book["name"].upper()})
    assert r.status_code == 409, r.text
    assert "Ábrelo en vez de crear otro" in r.json()["detail"]


@needs_cloud
async def test_a_new_client_is_still_a_402_with_the_cap_full(client, full_book):
    """The other half, and without it the test above would pass with no cap at
    all. Same state, different name: here the plan IS what is in the way."""
    r = client.post(
        "/v1/clients", headers=AUTH, json={"name": f"Cliente nuevo {uuid.uuid4().hex[:6]}"}
    )
    assert r.status_code == 402, r.text
    # And it still offers the way out it does have: there is a rung above FREE.
    assert r.json().get("upgradable") is True


async def test_the_same_tax_id_is_also_a_409_before_the_cap(client, full_book):
    """The other unique index of 0065. Two records with the same fiscal id are
    the same entity, which is the only equality that can be AFFIRMED — so it is
    the only other duplicate that gets answered without guessing.

    Written in another case and with dots and hyphens, which is how somebody
    copies it off an invoice: the folding is the index's, never one of our own,
    or the prior query would say «no duplicate» half a second before the index
    disagrees — and the 409 would go back to arriving after the 402.
    """
    fiscal = full_book["tax_id"]
    disguised = f"{fiscal[0].lower()}-{fiscal[1:4]}.{fiscal[4:]}"
    r = client.post(
        "/v1/clients",
        headers=AUTH,
        json={"name": f"Otro name {uuid.uuid4().hex[:6]}", "tax_id": disguised},
    )
    assert r.status_code == 409, r.text
    assert "CIF/NIF" in r.json()["detail"]
