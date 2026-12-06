# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipment that is not in the catalog: it works for everything, and where it came from is known.

Issue #78. Two properties, and the first one is the one that matters:

1. **A device outside the catalog works just like any other.** It is stored,
   flights are logged against it, maintenance is logged against it and it goes
   into a shoot. If this fails, the catalog is still the locked door the issue
   describes.
2. **And the engine says what it is leaning on.** Weight and class marking decide
   paperwork; when the operator is the one who typed them, the requirement that
   comes out of them carries it written down, and so does the whole shoot —
   because a datum from the operator can PREVENT a rule from firing, and then
   there would be no requirement to hang it off.

Against a real database and through the APPLICATION ROLE, with RLS on, which is
how the API runs. It skips (never passes in silence) if the database is not up:
`docker compose up -d --build migrate`.
"""

import os
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.orm import selectinload

from aerset_api.services import build_context, evaluate_shoot
from aerset_domain.catalog import resolve_specs_source
from aerset_domain.enums import (
    Environment,
    EquipmentCategory,
    PermitRequestStatus,
    SpecSource,
)
from aerset_domain.permits.engine import unverified_facts
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.persistence.models import (
    Equipment,
    Flight,
    Location,
    MaintenanceLog,
    PermitRequest,
    Project,
    Shoot,
)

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
async def tenant():
    tid = f"t-own-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield tid
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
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


def _homemade(tenant_id: str) -> Equipment:
    """A home-made build: no brand in the catalog has it, and it weighs more than
    enough for the 250 g threshold to decide something."""
    return Equipment(
        tenant_id=tenant_id,
        category=EquipmentCategory.DRONE_FPV,
        brand="Taller propio",
        model=f"Cinelifter 7 pulgadas {uuid.uuid4().hex[:4]}",
        weight_g=1450,
        eas_class="LEGACY",
        specs_source=SpecSource.USER,
    )


async def _load(session, shoot_id: uuid.UUID) -> Shoot:
    return (
        await session.execute(
            select(Shoot)
            .options(
                selectinload(Shoot.equipment),
                selectinload(Shoot.location),
                selectinload(Shoot.permit_requests),
                selectinload(Shoot.checklist_items),
            )
            .where(Shoot.id == shoot_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def test_a_device_outside_the_catalog_works_for_everything(session_factory, tenant):
    """The property the issue asks for: register it and have it work for EVERYTHING.

    Flight logbook, maintenance and shoot, in the same transaction and with the
    application role. There is no intermediate check against the catalog that
    could reject it, and this test is what stops anybody from adding one.
    """
    async with session_factory() as session:
        await _bind(session, tenant)
        drone = _homemade(tenant)
        session.add(drone)
        await session.flush()
        assert drone.catalog_model_id is None, "it comes from no catalogue row at all"

        # 1. Flight logbook.
        session.add(
            Flight(
                tenant_id=tenant,
                equipment_id=drone.id,
                flown_on=date.today(),
                duration_min=12,
                place="Cabo Mayor",
            )
        )
        # 2. Maintenance.
        session.add(
            MaintenanceLog(
                tenant_id=tenant,
                equipment_id=drone.id,
                performed_on=date.today(),
                kind="Revisión general",
            )
        )
        await session.flush()

        # 3. Shoot.
        project = Project(tenant_id=tenant, title="P", slug=f"p-{uuid.uuid4().hex[:6]}")
        location = Location(tenant_id=tenant, name="L", environment=Environment.RURAL)
        session.add_all([project, location])
        await session.flush()
        shoot = Shoot(
            tenant_id=tenant,
            project_id=project.id,
            location_id=location.id,
            scheduled_date=date.today() + timedelta(days=30),
        )
        session.add(shoot)
        await session.flush()
        shoot = await _load(session, shoot.id)
        shoot.equipment = [drone]
        await session.flush()

        result = await evaluate_shoot(session, await _load(session, shoot.id))
        assert result["applicable_rules"], "the engine has to answer for this drone"
        # And it has answered WITH its weight, not by ignoring it.
        assert result["context"]["max_drone_weight_g"] == 1450

        flights = await session.scalar(
            select(text("count(*)")).select_from(Flight).where(Flight.equipment_id == drone.id)
        )
        reviews = await session.scalar(
            select(text("count(*)"))
            .select_from(MaintenanceLog)
            .where(MaintenanceLog.equipment_id == drone.id)
        )
        assert (flights, reviews) == (1, 1)


async def test_the_requirement_that_depends_on_the_datum_says_so(session_factory, tenant):
    """Against the REAL RULE CATALOG, not against toy rules.

    And that is why this test shows something a made-up rule would have hidden:
    in the real catalog, `URBAN_INTERIOR` does **not** look at the weight (its
    trigger is registering, not weighing 250 g), and the ones that do look at it
    are `DRI_REMOTE_ID` and `SPECIFIC_CATEGORY_DECL`. The warning has to land
    exactly there.

    And it is written down on the row, like a spot's GIS verdict, so that whoever
    looks at it three days later sees the same thing.
    """
    async with session_factory() as session:
        await _bind(session, tenant)
        drone = _homemade(tenant)
        project = Project(tenant_id=tenant, title="P", slug=f"p-{uuid.uuid4().hex[:6]}")
        # URBAN: it is the environment where the weight decides.
        location = Location(tenant_id=tenant, name="L", environment=Environment.URBAN)
        session.add_all([drone, project, location])
        await session.flush()
        shoot = Shoot(
            tenant_id=tenant,
            project_id=project.id,
            location_id=location.id,
            scheduled_date=date.today() + timedelta(days=30),
        )
        session.add(shoot)
        await session.flush()
        shoot = await _load(session, shoot.id)
        shoot.equipment = [drone]
        await session.flush()

        await evaluate_shoot(session, await _load(session, shoot.id))
        rows = {
            p.rule_code: p.unverified_inputs
            for p in (
                await session.execute(
                    select(PermitRequest).where(
                        PermitRequest.shoot_id == shoot.id,
                        PermitRequest.status != PermitRequestStatus.NOT_REQUIRED,
                    )
                )
            ).scalars()
        }
        assert rows, "there have to be procedures"
        # The ones that read the weight say so…
        assert rows["DRI_REMOTE_ID"] == ["weight"]
        assert rows["SPECIFIC_CATEGORY_DECL"] == ["weight"]
        # The urban blocker comes out of the class AND the weight, and names both.
        assert rows["URBAN_CLASS_MARKING"] == ["class_marking", "weight"]
        # …and the ones that do not read it keep quiet: a warning everywhere is a
        # warning nobody reads.
        assert rows["AESA_OPERATOR"] == []
        assert rows["URBAN_INTERIOR"] == []


async def test_the_shoot_warning_does_not_depend_on_a_rule_firing(session_factory, tenant):
    """The dangerous direction, and the reason there is a shoot-level warning.

    With a weight below the threshold not a single weight requirement comes out:
    if the warning only hung off the requirements, the case where the operator's
    datum REMOVES paperwork would be exactly the one that warns about nothing.
    """
    async with session_factory() as session:
        await _bind(session, tenant)
        ligero = Equipment(
            tenant_id=tenant,
            category=EquipmentCategory.DRONE_STAB,
            brand="Marca que no cubrimos",
            model=f"Nano {uuid.uuid4().hex[:4]}",
            weight_g=240,
            eas_class="LEGACY",
            specs_source=SpecSource.USER,
        )
        project = Project(tenant_id=tenant, title="P", slug=f"p-{uuid.uuid4().hex[:6]}")
        location = Location(tenant_id=tenant, name="L", environment=Environment.URBAN)
        session.add_all([ligero, project, location])
        await session.flush()
        shoot = Shoot(
            tenant_id=tenant,
            project_id=project.id,
            location_id=location.id,
            scheduled_date=date.today() + timedelta(days=30),
        )
        session.add(shoot)
        await session.flush()
        shoot = await _load(session, shoot.id)
        shoot.equipment = [ligero]
        await session.flush()

        cargado = await _load(session, shoot.id)
        ctx = build_context(cargado)
        # Neither blocker nor urban notification: 240 g does not reach the threshold.
        assert ctx.unmarked_drone_over_250g is False
        # And the shoot warns all the same, because that "no" leans on the
        # operator's data.
        assert set(unverified_facts(ctx)) == {"weight", "class_marking"}


async def test_the_worst_provenance_of_the_assigned_aircraft_wins(session_factory, tenant):
    """A shoot with two drones: one from the catalog and one of the operator's own.

    The weight the engine uses is the LARGEST, so if the provenance followed that
    device, a lighter hand-typed drone would go through without warning — and it
    is exactly the one that would hide paperwork if its real weight were another.
    """
    async with session_factory() as session:
        await _bind(session, tenant)
        pesado = Equipment(
            tenant_id=tenant,
            category=EquipmentCategory.DRONE_STAB,
            brand="DJI",
            model=f"Del catálogo {uuid.uuid4().hex[:4]}",
            weight_g=958,
            eas_class="C2",
            specs_source=SpecSource.CATALOG,
            # Since #232 the pair `CATALOG` + a real class marking cannot exist
            # without its owner having confirmed the physical label — migration
            # 0090 refuses it in the database, so a row built here has to be a row
            # that could exist. The date is what makes this aircraft the CATALOG
            # one, which is the whole premise of the test below.
            class_label_confirmed_at=datetime.now(UTC),
        )
        ligero = _homemade(tenant)
        ligero.weight_g = 300
        project = Project(tenant_id=tenant, title="P", slug=f"p-{uuid.uuid4().hex[:6]}")
        location = Location(tenant_id=tenant, name="L", environment=Environment.URBAN)
        session.add_all([pesado, ligero, project, location])
        await session.flush()
        shoot = Shoot(
            tenant_id=tenant,
            project_id=project.id,
            location_id=location.id,
            scheduled_date=date.today() + timedelta(days=30),
        )
        session.add(shoot)
        await session.flush()
        shoot = await _load(session, shoot.id)
        shoot.equipment = [pesado, ligero]
        await session.flush()

        ctx = build_context(await _load(session, shoot.id))
        assert ctx.max_drone_weight_g == 958  # the catalog one sets it
        assert ctx.spec_sources["weight"] is SpecSource.USER  # and it warns all the same


async def test_the_new_column_is_writable_by_the_application_role(session_factory, tenant):
    """The per-column GRANT trap, checked where it shows.

    A new column does not inherit a per-column privilege, and the symptom is not
    that the field gets lost: it is a `permission denied` that brings the whole
    UPDATE down. Here it is written with the application role, which is the only
    one that proves it.
    """
    async with session_factory() as session:
        await _bind(session, tenant)
        drone = _homemade(tenant)
        session.add(drone)
        await session.flush()
        drone.specs_source = SpecSource.CATALOG
        drone.notes = "y el resto de la sentencia también"
        await session.flush()
        assert drone.specs_source == SpecSource.CATALOG


async def test_the_provenance_is_not_accepted_from_the_client_but_derived() -> None:
    """The contract that holds up everything else.

    `specs_source` is an assertion about OUR verification work, so it cannot come
    from a form. The API computes it with this function; the test lives here,
    next to the rest of the property, so that it reads whole.
    """
    assert (
        resolve_specs_source(
            catalog_weight_g=249,
            catalog_eas_class="C0",
            weight_g=249,
            eas_class="C0",
            # And the label answered, which since #232 is the other half of it:
            # matching the catalog's two numbers is not enough when one of them
            # is a sticker on an airframe the catalog never saw.
            class_label_confirmed=True,
        )
        is SpecSource.CATALOG
    )
    assert (
        resolve_specs_source(
            catalog_weight_g=249,
            catalog_eas_class="C0",
            weight_g=251,
            eas_class="C0",
            class_label_confirmed=True,
        )
        is SpecSource.USER
    )
