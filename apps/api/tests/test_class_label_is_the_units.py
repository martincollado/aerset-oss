# SPDX-License-Identifier: AGPL-3.0-or-later
"""The class marking belongs to the UNIT, not to the model. Issue #232.

A modern DJI Mini 3 Pro leaves the factory with the C0 label stuck on it; the
SAME model bought before the certification does not carry it — and with no
physical label an aircraft is not a C0, it is an unmarked one under the
transitional regime, which is a different regime. Registering from the catalogue
used to copy the class across and call it `CATALOG`, i.e. a figure we had
checked, about a sticker nobody had ever looked at. That pair feeds the permit
engine, so it was a paperwork verdict resting on a label that may not exist.

## How this is tested, and why each choice

1. **Through the whole ASGI stack**, because the property is «the SERVER demands
   the answer». Calling the route function by hand would prove that a Python
   function raises, not that a request cannot get past it — and a form is a
   courtesy, never the frontier.
2. **Against a real PostgreSQL and with the APPLICATION role**, because half of
   what closes this is a `CHECK` in migration 0090. A fake session accepts any
   row and would pass with the door wide open.
3. **The forbidden coexistence is probed from the database side too**, with a
   direct write that does not go through any route. The rows migration 0086 had
   to repair had not come in through a route either.

It needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
"""

import os
import uuid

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

#: A catalogue row whose current production IS certified, which is the only case
#: where the bug could happen. Its numbers are the ones the aircraft below sends.
MARKED_MODEL = {"brand": "LOWLEVEL Test", "weight_g": 249, "eas_class": "C0"}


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
async def catalog_model(admin):
    """A throwaway catalogue row, written by the OWNER.

    `equipment_models` is reference data and the application role holds SELECT
    only, so this cannot be seeded from the session under test — which is itself
    part of the point: the catalogue is ours and the confirmation is not.
    """
    name = f"Mini de prueba {uuid.uuid4().hex[:8]}"
    async with admin.begin() as conn:
        row = await conn.execute(
            text(
                "INSERT INTO equipment_models(brand, model, category, weight_g, eas_class) "
                "VALUES (:b, :m, 'DRONE_STAB', :w, :c) RETURNING id"
            ),
            {"b": MARKED_MODEL["brand"], "m": name, "w": 249, "c": "C0"},
        )
        model_id = row.scalar_one()
    yield {"id": str(model_id), "model": name}
    async with admin.begin() as conn:
        await conn.execute(text("DELETE FROM equipment_models WHERE id = :i"), {"i": model_id})


@pytest_asyncio.fixture
async def tenant(admin):
    tid = f"class-{uuid.uuid4().hex[:8]}"
    async with admin.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"), {"t": tid}
        )
    yield tid
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})


@pytest_asyncio.fixture
async def client(tenant):
    """The real API, with a real session bound to this tenant under the app role."""
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")

    factory = build_session_factory(engine)
    principal = Principal("u-232", "u@example.test", tenant, MemberRole.OWNER)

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


def _from_catalog(catalog_model: dict, **extra) -> dict:
    """Exactly what the screen used to send: the catalogue's numbers, unanswered."""
    return {
        "category": "DRONE_STAB",
        "brand": MARKED_MODEL["brand"],
        "model": catalog_model["model"],
        "catalog_model_id": catalog_model["id"],
        "weight_g": MARKED_MODEL["weight_g"],
        "eas_class": MARKED_MODEL["eas_class"],
        **extra,
    }


class TestTheServerDemandsTheAnswer:
    """A form is a courtesy; this is the frontier."""

    async def test_registering_from_the_catalogue_cannot_write_a_class_unanswered(
        self, client, catalog_model
    ):
        """The reproduction, as the screen used to do it.

        Before #232 this was a 201 with `eas_class = C0` and
        `specs_source = CATALOG` on a unit nobody had looked at.
        """
        r = await client.post("/equipment", json=_from_catalog(catalog_model))
        assert r.status_code == 422, r.text
        assert "etiqueta" in r.text

    async def test_the_same_is_true_of_an_aircraft_that_is_NOT_in_the_catalogue(self, client):
        """The rule keys on the CLASS and not on the catalogue link, which is the
        half that would otherwise stay open: a `C1` typed by hand claims exactly
        what one inherited from the picker claims."""
        r = await client.post(
            "/equipment",
            json={
                "category": "DRONE_FPV",
                "brand": "Taller propio",
                "model": f"Cinelifter {uuid.uuid4().hex[:6]}",
                "weight_g": 1450,
                "eas_class": "C1",
            },
        )
        assert r.status_code == 422, r.text

    async def test_an_explicit_NO_is_not_the_same_as_no_answer(self, client, catalog_model):
        """Sending `false` beside a class is a client contradiction and is
        refused out loud, never silently downgraded: `LEGACY` over 250 g BLOCKS
        urban flight, and a change that decides a verdict cannot happen with
        nobody saying so."""
        r = await client.post(
            "/equipment", json=_from_catalog(catalog_model, class_label_confirmed=False)
        )
        assert r.status_code == 422, r.text

    async def test_editing_demands_it_too(self, client, catalog_model):
        """`PATCH` recomputes the provenance on every edit, so a route that only
        asked on creation would let the second save restore the claim."""
        created = (
            await client.post(
                "/equipment", json=_from_catalog(catalog_model, class_label_confirmed=True)
            )
        ).json()
        r = await client.patch(f"/equipment/{created['id']}", json=_from_catalog(catalog_model))
        assert r.status_code == 422, r.text

    async def test_confirming_a_label_that_does_not_exist_is_refused(self, client):
        """There is no label to confirm on an unmarked aircraft, so the date
        would end up backing nothing — which reads as a datum."""
        r = await client.post(
            "/equipment",
            json={
                "category": "DRONE_STAB",
                "model": f"Legacy {uuid.uuid4().hex[:6]}",
                "weight_g": 900,
                "eas_class": "LEGACY",
                "class_label_confirmed": True,
            },
        )
        assert r.status_code == 422, r.text


class TestWhatTheAnswerWrites:
    async def test_yes_keeps_the_class_and_dates_the_confirmation(self, client, catalog_model):
        body = (
            await client.post(
                "/equipment", json=_from_catalog(catalog_model, class_label_confirmed=True)
            )
        ).json()
        assert body["eas_class"] == "C0"
        assert body["class_label_confirmed_at"] is not None
        # And only NOW may the row claim the catalogue: both numbers are still
        # the catalogue's and somebody has looked at the airframe.
        assert body["specs_source"] == "CATALOG"

    async def test_the_answer_itself_never_comes_back(self, client, catalog_model):
        """`class_label_confirmed` goes in and never out; what comes out is its
        DATE. `EquipmentOut` descends from `EquipmentBase` and not from
        `EquipmentIn` precisely so the two cannot both appear, one of them
        eternally blank."""
        body = (
            await client.post(
                "/equipment", json=_from_catalog(catalog_model, class_label_confirmed=True)
            )
        ).json()
        assert "class_label_confirmed" not in body
        assert "class_label_confirmed_at" in body

    async def test_the_date_cannot_be_dictated_by_the_body(self, client, catalog_model):
        """Whoever could date it by hand could date in 2019 the confirmation of an
        aircraft bought yesterday. It is derived, like `specs_source`."""
        body = (
            await client.post(
                "/equipment",
                json=_from_catalog(
                    catalog_model,
                    class_label_confirmed=True,
                    class_label_confirmed_at="2019-01-01T00:00:00Z",
                ),
            )
        ).json()
        assert not body["class_label_confirmed_at"].startswith("2019")

    async def test_an_edit_that_does_not_touch_the_class_keeps_the_ORIGINAL_date(
        self, client, catalog_model
    ):
        """Re-stamping on every save would turn «confirmada el 12 de marzo» into
        «confirmada hoy» for somebody who only came to fix the wind figure — a
        date that person never gave."""
        created = (
            await client.post(
                "/equipment", json=_from_catalog(catalog_model, class_label_confirmed=True)
            )
        ).json()
        edited = (
            await client.patch(
                f"/equipment/{created['id']}",
                json=_from_catalog(
                    catalog_model, class_label_confirmed=True, notes="corrijo una nota"
                ),
            )
        ).json()
        assert edited["class_label_confirmed_at"] == created["class_label_confirmed_at"]

    async def test_withdrawing_the_class_clears_the_confirmation(self, client, catalog_model):
        """A confirmation surviving the class it confirmed would be the state the
        second `CHECK` of 0090 forbids, reached from the front door."""
        created = (
            await client.post(
                "/equipment", json=_from_catalog(catalog_model, class_label_confirmed=True)
            )
        ).json()
        edited = (
            await client.patch(
                f"/equipment/{created['id']}",
                json=_from_catalog(catalog_model, eas_class="LEGACY"),
            )
        ).json()
        assert edited["class_label_confirmed_at"] is None
        assert edited["eas_class"] == "LEGACY"


class TestTheDatabaseRefusesTheForbiddenPAIR:
    """Migration 0090, probed with a write that goes through no route at all.

    The rows migration 0086 had to repair had not come in through a route
    either, which is why the frontier is a `CHECK` and not an `if`.
    """

    async def test_CATALOG_cannot_coexist_with_an_unconfirmed_class(self, client, tenant):
        engine = build_engine(APP_URL)
        try:
            factory = build_session_factory(engine)
            async with factory() as session:
                await set_tenant_context(session, tenant)
                with pytest.raises(Exception, match="ck_equipment_catalog_class_is_confirmed"):
                    await session.execute(
                        text(
                            "INSERT INTO equipment(id, tenant_id, category, model, weight_g, "
                            "eas_class, specs_source, status) "
                            "VALUES (uuidv7(), :t, 'DRONE_STAB', 'A pelo', 249, 'C0', 'CATALOG', 'OPERATIONAL')"
                        ),
                        {"t": tenant},
                    )
        finally:
            await engine.dispose()

    async def test_a_confirmation_cannot_hang_off_an_unmarked_aircraft(self, client, tenant):
        engine = build_engine(APP_URL)
        try:
            factory = build_session_factory(engine)
            async with factory() as session:
                await set_tenant_context(session, tenant)
                with pytest.raises(Exception, match="ck_equipment_confirmation_needs_a_class"):
                    await session.execute(
                        text(
                            "INSERT INTO equipment(id, tenant_id, category, model, weight_g, "
                            "eas_class, specs_source, status, class_label_confirmed_at) "
                            "VALUES (uuidv7(), :t, 'DRONE_STAB', 'A pelo', 900, 'LEGACY', 'USER', 'OPERATIONAL', now())"
                        ),
                        {"t": tenant},
                    )
        finally:
            await engine.dispose()

    async def test_the_SQL_and_the_PYTHON_read_a_class_the_same_way(self, client, tenant):
        """The condition is written twice — `claims_a_class_label` in the domain
        and its mirror inside 0090's `CHECK`, because a migration cannot import
        from the domain — so they are crossed over the same values. Migration
        0055 carries the same duplication for `normalize_eas_class`, and this is
        what keeps the pair from drifting apart in silence.
        """
        from aerset_domain.catalog import claims_a_class_label

        engine = build_engine(APP_URL)
        try:
            factory = build_session_factory(engine)
            async with factory() as session:
                for value in ["C0", " c5 ", "LEGACY", "legacy", "", None]:
                    sql = (
                        await session.execute(
                            text(
                                "SELECT upper(coalesce(nullif(btrim(:v), ''), 'LEGACY')) "
                                "<> 'LEGACY'"
                            ),
                            {"v": value},
                        )
                    ).scalar_one()
                    assert sql is claims_a_class_label(value), value
        finally:
            await engine.dispose()
