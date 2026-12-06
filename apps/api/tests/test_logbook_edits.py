# SPDX-License-Identifier: AGPL-3.0-or-later
"""Editing the logbook must not rewrite history.

Correcting an entry is the ordinary case — a wrong landing time, a typo in the
tasks — and two of those corrections are traps:

- A maintenance entry stores `total_minutes_at`: the airborne time the aircraft
  had WHEN THE SERVICE WAS DONE. Recomputing it on every edit would silently
  turn it into "hours today", so a book that recorded a 300-minute service would
  claim it happened at 900 once more flights were logged. It is only recomputed
  when the entry moves to a different aircraft, because then the stored number
  belongs to something else entirely.
- A flight's duration is derived from the clock unless a real battery time was
  typed. Fixing the landing time must therefore fix the airborne time too, and
  an explicitly typed duration must survive the same edit.

Requires the local stack: `docker compose up -d --build migrate`.
Skipped (never silently passed) when the database is unreachable.
"""

import os
import uuid
from datetime import date, time

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.routes.logbook import (
    FlightIn,
    MaintenanceIn,
    _minutes_between,
    create_flight,
    create_maintenance,
    update_flight,
    update_maintenance,
)
from aerset_domain.enums import EquipmentCategory
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.persistence.models import Equipment

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)


class _Principal:
    """Only the fields the routes read.

    `locale` since 2026-08-25 (issue #226, class (a) of F5): the maintenance
    route composes its one refusal in the reader's language now, so a double
    that could not answer that question would be a double proving the sentence
    and not the CABLE. Same shape as `test_flight_log_import.py`'s.
    """

    def __init__(self, tenant_id: str, locale: str = "es") -> None:
        self.tenant_id = tenant_id
        self.locale = locale


@pytest_asyncio.fixture
async def tenant():
    tid = f"t-log-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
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


async def _drone(session, tenant_id: str, model: str) -> Equipment:
    item = Equipment(
        tenant_id=tenant_id, category=EquipmentCategory.DRONE_STAB, model=model, weight_g=900
    )
    session.add(item)
    await session.flush()
    return item


@pytest.mark.asyncio
async def test_an_update_can_read_its_own_updated_at(tenant, session_factory) -> None:
    """Every PATCH route serialises `updated_at`, and that used to 500.

    `updated_at` is `onupdate=func.now()`, a SQL expression: after the flush the
    attribute is expired, and reading it under the async driver lazy-loads
    outside the greenlet — `MissingGreenlet`, surfaced as a bare 500. Reading the
    timestamp right after a flush is the whole test; `eager_defaults` on the Base
    is what makes it pass.
    """
    from aerset_api.routes.locations import LocationIn, update_location
    from aerset_domain.enums import Environment
    from aerset_domain.persistence.models import Location

    async with session_factory() as session:
        await _bind(session, tenant)
        principal = _Principal(tenant)
        loc = Location(tenant_id=tenant, name="Sitio", environment=Environment.URBAN)
        session.add(loc)
        await session.flush()

        updated = await update_location(
            loc.id,
            LocationIn(name="Sitio corregido", environment=Environment.RURAL, ctr_floor_m=61),
            session,
            principal,
        )
        # Touching the timestamp is the assertion — it raised before.
        assert updated.updated_at is not None
        assert updated.name == "Sitio corregido"
        assert updated.ctr_floor_m == 61

        await session.rollback()


def test_minutes_between_wraps_past_midnight() -> None:
    assert _minutes_between(time(10, 0), time(10, 30)) == 30
    # A night shoot that lands after midnight is 40 minutes, not minus 1400.
    assert _minutes_between(time(23, 50), time(0, 30)) == 40
    assert _minutes_between(time(10, 0), None) is None


@pytest.mark.asyncio
async def test_editing_a_service_keeps_the_hours_it_was_done_at(tenant, session_factory) -> None:
    async with session_factory() as session:
        await _bind(session, tenant)
        principal = _Principal(tenant)
        drone = await _drone(session, tenant, "Mavic")

        await create_flight(
            FlightIn(equipment_id=drone.id, flown_on=date.today(), duration_min=120),
            session,
            principal,
        )
        log = await create_maintenance(
            MaintenanceIn(equipment_id=drone.id, performed_on=date.today(), kind="200h"),
            session,
            principal,
        )
        assert log.total_minutes_at == 120

        # More flying happens AFTER the service.
        await create_flight(
            FlightIn(equipment_id=drone.id, flown_on=date.today(), duration_min=300),
            session,
            principal,
        )

        edited = await update_maintenance(
            log.id,
            MaintenanceIn(
                equipment_id=drone.id, performed_on=date.today(), kind="Revisión de 200 horas"
            ),
            session,
            principal,
        )
        assert edited.kind == "Revisión de 200 horas"
        # The whole point: still 120, not the 420 the aircraft has now.
        assert edited.total_minutes_at == 120

        await session.rollback()


@pytest.mark.asyncio
async def test_moving_a_service_to_another_aircraft_recomputes_the_hours(
    tenant, session_factory
) -> None:
    async with session_factory() as session:
        await _bind(session, tenant)
        principal = _Principal(tenant)
        one = await _drone(session, tenant, "Uno")
        two = await _drone(session, tenant, "Dos")

        await create_flight(
            FlightIn(equipment_id=one.id, flown_on=date.today(), duration_min=120),
            session,
            principal,
        )
        await create_flight(
            FlightIn(equipment_id=two.id, flown_on=date.today(), duration_min=45),
            session,
            principal,
        )
        log = await create_maintenance(
            MaintenanceIn(equipment_id=one.id, performed_on=date.today()), session, principal
        )
        assert log.total_minutes_at == 120

        moved = await update_maintenance(
            log.id,
            MaintenanceIn(equipment_id=two.id, performed_on=date.today()),
            session,
            principal,
        )
        # The snapshot belonged to the other aircraft, so it is taken again.
        assert moved.equipment_id == two.id
        assert moved.total_minutes_at == 45

        await session.rollback()


@pytest.mark.asyncio
async def test_fixing_the_landing_time_fixes_the_airborne_time(tenant, session_factory) -> None:
    async with session_factory() as session:
        await _bind(session, tenant)
        principal = _Principal(tenant)
        drone = await _drone(session, tenant, "Mavic")

        flight = await create_flight(
            FlightIn(
                equipment_id=drone.id,
                flown_on=date.today(),
                start_time=time(10, 0),
                end_time=time(10, 20),
            ),
            session,
            principal,
        )
        assert flight.duration_min == 20

        corrected = await update_flight(
            flight.id,
            FlightIn(
                equipment_id=drone.id,
                flown_on=date.today(),
                start_time=time(10, 0),
                end_time=time(10, 35),
            ),
            session,
            principal,
        )
        assert corrected.duration_min == 35

        # An explicitly typed duration is the battery's, and it wins over the clock.
        explicit = await update_flight(
            flight.id,
            FlightIn(
                equipment_id=drone.id,
                flown_on=date.today(),
                start_time=time(10, 0),
                end_time=time(10, 35),
                duration_min=28,
            ),
            session,
            principal,
        )
        assert explicit.duration_min == 28

        await session.rollback()


# ---------------------------------------------------------------------------
# What a person CALLS a flight (migration 0106, for the replay screen)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_flight_can_be_named_and_coloured_and_the_colour_is_lowercased(
    tenant, session_factory
) -> None:
    """`display_name` and `color` ride on the whole-flight body, and the colour is
    folded to lower case at the ONE door that turns a body into columns.

    The `CHECK` of 0106 takes either case — a colour picker emits `#FF0000` and the
    schema has no business having an opinion about that — so without the fold the
    same colour would sit in the column in two spellings. `_human_fields` is where
    it happens and this is what says so, on the way in and on the way back.
    """
    async with session_factory() as session:
        await _bind(session, tenant)
        principal = _Principal(tenant)
        drone = await _drone(session, tenant, "Mini 3 Pro nombre")

        flight = await create_flight(
            FlightIn(
                equipment_id=drone.id,
                flown_on=date.today(),
                duration_min=12,
                display_name="Faro de Cabo Mayor · amanecer",
                color="#FF6467",
            ),
            session,
            principal,
        )
        assert flight.display_name == "Faro de Cabo Mayor · amanecer"
        assert flight.color == "#ff6467", "the colour was stored in the case it arrived in"

        # Renaming means re-sending the body, which is `update_flight`'s contract
        # and the reason there is no PATCH of its own — a second, narrower writer
        # of these columns is how one of them silently clears something.
        renamed = await update_flight(
            flight.id,
            FlightIn(
                equipment_id=drone.id,
                flown_on=date.today(),
                duration_min=12,
                display_name="Cabo Mayor",
                color="#0d9488",
            ),
            session,
            principal,
        )
        assert renamed.display_name == "Cabo Mayor"
        assert renamed.color == "#0d9488"

        # And `None` is a state and not a hole: a flight nobody renamed must not
        # read as one somebody blanked.
        cleared = await update_flight(
            flight.id,
            FlightIn(equipment_id=drone.id, flown_on=date.today(), duration_min=12),
            session,
            principal,
        )
        assert cleared.display_name is None and cleared.color is None

        await session.rollback()


@pytest.mark.asyncio
async def test_a_colour_that_is_not_a_colour_is_refused_by_BOTH_floors(
    tenant, session_factory
) -> None:
    """The model refuses it as a 422 and the database refuses it as a constraint.

    The second floor is the one that matters, because `FlightIn` is a courtesy and
    not a frontier: anything writing that column by another door — a script, a
    migration, a future importer — meets `ck_flights_color_is_a_hex` instead. It is
    asserted with the APP role, which is the only role a request can use.
    """
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        FlightIn(equipment_id=uuid.uuid4(), flown_on=date.today(), color="rojo")

    async with session_factory() as session:
        await _bind(session, tenant)
        drone = await _drone(session, tenant, "Mini 3 Pro color")
        await session.flush()
        with pytest.raises(Exception) as raised:
            await session.execute(
                text(
                    "INSERT INTO flights (tenant_id, equipment_id, flown_on, duration_min, color) "
                    "VALUES (:t, :e, DATE '2026-05-14', 6, 'rojo')"
                ),
                {"t": tenant, "e": drone.id},
            )
        assert "ck_flights_color_is_a_hex" in str(raised.value)
        await session.rollback()
