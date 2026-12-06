# SPDX-License-Identifier: AGPL-3.0-or-later
"""Creating a piece of equipment: 201 and a BODY that tells the truth (issue #181).

This file exists because of an absence. `POST /v1/equipment` had been answering
**500** since #113 and the 1733 tests were green, because not one of them created
anything: the suite covered the `GET`, which is exactly the path where
`lazy="selectin"` works.

Three decisions about HOW this is tested, and all three are the reason the bug
was seen so late:

1. **Against a real PostgreSQL, never with a fake session.** What was failing was
   a `MissingGreenlet`: a property of what the asynchronous driver allows and
   when, not of the shape of the code. A fake session returns whatever list it is
   asked for and passes the test with the creation broken — which is exactly the
   situation we come from.
2. **Through the whole ASGI stack, not by calling the route function.** The error
   happened AFTER the handler returned its object, while serialising the response
   against `response_model`. `create_equipment(...)` invoked by hand returns a
   perfectly valid `Equipment` and asserts nothing about what goes out on the
   wire.
3. **The BODY is inspected, not the status code.** A 201 with a made-up
   `open_repairs` would be the other half of the same bug, and a more expensive
   one: zero open repairs is the figure that reads as «this aircraft can fly».

It needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
"""

import os
import uuid
from datetime import date

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api import deps
from aerset_api.auth import Principal, current_principal, set_tenant_context
from aerset_api.main import app
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_engine, build_session_factory

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def admin():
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
async def tenant(admin):
    """A newborn tenant, with a plan and nothing inside."""
    tid = f"equip-{uuid.uuid4().hex[:8]}"
    async with admin.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
        )
    yield tid
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})


@pytest_asyncio.fixture
async def client(tenant):
    """The real API, with a real session bound to this tenant.

    The only two dependencies that are not the object of the test are replaced:
    who is calling and where the session comes from. The session handed over is an
    `AsyncSession` against the local database with the APPLICATION role —the one
    subject to RLS— and with `app.tenant_id` set, which is what
    `current_principal` does in production. Everything else runs as it is.
    """
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")

    factory = build_session_factory(engine)
    principal = Principal("u-181", "u@example.test", tenant, MemberRole.OWNER)

    async def _session():
        async with factory() as session:
            await set_tenant_context(session, tenant)
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def _principal():
        return principal

    app.dependency_overrides[deps.get_session] = _session
    app.dependency_overrides[current_principal] = _principal
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test/v1") as http:
        yield http
    app.dependency_overrides.clear()
    await engine.dispose()


NEW_EQUIPMENT = {"category": "CAMERA", "model": "Repro 181", "serial": "SN-181"}


class TestCreatingAPieceOfEquipment:
    async def test_it_answers_201_and_not_a_500(self, client):
        """The reproduction of the issue, as it was.

        Before #181 this was a 500 with `ResponseValidationError` over
        `open_repairs`, because the freshly created object never went through a
        `select()` and serialising the property tried to reach the database
        outside the asynchronous context.
        """
        r = await client.post("/equipment", json=NEW_EQUIPMENT)
        assert r.status_code == 201, r.text

    async def test_the_body_carries_what_was_sent_and_what_is_derived(self, client):
        body = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        assert body["model"] == "Repro 181"
        assert body["category"] == "CAMERA"
        assert body["serial"] == "SN-181"
        assert uuid.UUID(body["id"])
        # Derived on the server and never accepted from a body: with no catalog
        # model behind it, what there is are the numbers the operator typed.
        assert body["specs_source"] == "USER"

    async def test_a_new_device_comes_with_ZERO_open_repairs(self, client):
        """The zero the issue asked for, and which here is a datum and not filler.

        It comes from counting against the database the repairs of this row with
        no closing date. That it is read and not asserted is what makes it stay
        true the day the device has a history — see the test below.
        """
        body = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        assert body["open_repairs"] == 0

    async def test_the_creation_answers_the_SAME_as_the_read(self, client):
        """The property that is really being bought with the re-read.

        The body of the POST and that of the GET come from the same `select()`,
        so they match by construction and not because somebody squared them by
        hand.
        """
        created_doc = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        read_text = (await client.get(f"/equipment/{created_doc['id']}")).json()
        assert created_doc == read_text


class TestTheCounterREALLYCounts:
    """A constant zero would also pass the tests above. Not here."""

    async def test_an_open_repair_is_visible_from_the_device(self, client):
        equipment = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        r = await client.post(
            "/repairs",
            json={
                "equipment_id": equipment["id"],
                "reported_on": date(2026, 8, 10).isoformat(),
                "failure": "Objetivo rayado",
            },
        )
        assert r.status_code == 201, r.text
        read_text = (await client.get(f"/equipment/{equipment['id']}")).json()
        assert read_text["open_repairs"] == 1

    async def test_a_CLOSED_repair_does_not_count(self, client):
        """Open is `closed_on IS NULL` and nothing else. Without this, the counter
        would say «this device is broken» for ever as soon as it broke once."""
        equipment = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        await client.post(
            "/repairs",
            json={
                "equipment_id": equipment["id"],
                "reported_on": date(2026, 8, 1).isoformat(),
                "closed_on": date(2026, 8, 3).isoformat(),
                "failure": "Cambio de hélice",
            },
        )
        read_text = (await client.get(f"/equipment/{equipment['id']}")).json()
        assert read_text["open_repairs"] == 0


class TestEditingDoesNotFallOverEither:
    """The other write route of the file. It was not failing today —its row does
    arrive through a `select()`— and it is pinned all the same, because what is
    being asserted is that EVERY write route answers by the same path as the
    read."""

    async def test_the_patch_answers_200_with_the_counter_set(self, client):
        equipment = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        r = await client.patch(
            f"/equipment/{equipment['id']}", json={**NEW_EQUIPMENT, "model": "Repro 181 bis"}
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["model"] == "Repro 181 bis"
        assert body["open_repairs"] == 0

    async def test_the_patch_does_not_wipe_the_repair_history(self, client):
        equipment = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        await client.post(
            "/repairs",
            json={
                "equipment_id": equipment["id"],
                "reported_on": date(2026, 8, 10).isoformat(),
                "failure": "Objetivo rayado",
            },
        )
        body = (
            await client.patch(
                f"/equipment/{equipment['id']}", json={**NEW_EQUIPMENT, "model": "Repro 181 c"}
            )
        ).json()
        assert body["open_repairs"] == 1


class TestTheValueCannotCOMEFromTheBody:
    async def test_sending_open_repairs_does_not_change_it(self, client):
        """It is derived, like `specs_source`. That a body could declare there are
        no open repairs would be a way of switching off the pre-flight warning by
        writing one extra field."""
        equipment = (await client.post("/equipment", json=NEW_EQUIPMENT)).json()
        await client.post(
            "/repairs",
            json={
                "equipment_id": equipment["id"],
                "reported_on": date(2026, 8, 10).isoformat(),
                "failure": "Objetivo rayado",
            },
        )
        body = (
            await client.patch(
                f"/equipment/{equipment['id']}",
                json={**NEW_EQUIPMENT, "open_repairs": 0, "specs_source": "CATALOG"},
            )
        ).json()
        assert body["open_repairs"] == 1
        assert body["specs_source"] == "USER"
