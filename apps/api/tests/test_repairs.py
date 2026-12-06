# SPDX-License-Identifier: AGPL-3.0-or-later
"""The repairs log: the frontier, the brakes and the bridge (issue #113).

Almost everything in here is a property of the DATABASE and not of the code, so
it runs against real PostgreSQL. What it defends, in order of weight:

  1. **A breakdown belongs to the tenant and RLS holds that up.** `FORCE`, like
     `clients` and `crew_members`. What is inside says which device from
     somebody's inventory was broken and what was wrong with it.
  2. **The foreign keys are COMPOSITE, all four of them.** Without the
     `tenant_id` inside, a repair of A's could hang off B's device —or carry the
     name of a person of B's— and no policy would look at it: referential actions
     do not go through RLS (measured in 0039). It is checked with the OWNER role,
     because the application one would not even see the other's row.
  3. **The coherence `CHECK` in BOTH directions.** A `CREW` with no person is not
     valid, and —the half that gets forgotten— an `OPERATOR` WITH a person is not
     either: that would store a third party's data where no screen shows it and
     no route deletes it.
  4. **The bridge with maintenance does not cross the tenant and does not take
     the service with it.** Deleting a breakdown's report does not undo the
     service that was done, and it is that service that moves the panel's
     threshold.

It needs the local stack: `docker compose up -d postgres` and
`alembic upgrade head`.
"""

import os
import uuid
from datetime import date

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aerset_domain.persistence.database import build_engine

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
async def app_engine():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def scenario(admin):
    """Two tenants with one drone each. A also has Ana and a battery."""
    suffix = uuid.uuid4().hex[:8]
    a, b = f"rep-a-{suffix}", f"rep-b-{suffix}"
    data: dict[str, object] = {"a": a, "b": b}
    async with admin.begin() as conn:
        for tid in (a, b):
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                {"id": tid},
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"),
                {"t": tid},
            )
        for key, tid in (("dron_a", a), ("dron_b", b)):
            data[key] = (
                await conn.execute(
                    text(
                        "INSERT INTO equipment(id,tenant_id,category,model,weight_g,eas_class,"
                        "status,specs_source) VALUES (gen_random_uuid(),:t,'DRONE_STAB','M3',900,"
                        "'C2','OPERATIONAL','USER') RETURNING id"
                    ),
                    {"t": tid},
                )
            ).scalar_one()
        data["bateria_a"] = (
            await conn.execute(
                text(
                    "INSERT INTO equipment(id,tenant_id,category,model,status,specs_source) "
                    "VALUES (gen_random_uuid(),:t,'BATTERY','BS3','OPERATIONAL','USER') "
                    "RETURNING id"
                ),
                {"t": a},
            )
        ).scalar_one()
        data["ana"] = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, first_surname) "
                    "VALUES (:t,'Ana','Ruiz') RETURNING id"
                ),
                {"t": a},
            )
        ).scalar_one()
    yield data
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = ANY(:ids)'), {"ids": [a, b]})


async def _averia(conn, tenant, equipment, **extra):
    fields = {
        "tenant_id": tenant,
        "equipment_id": equipment,
        "reported_on": date(2026, 8, 1),
        "failure": "Brazo delantero partido",
        "repaired_by": "OPERATOR",
        **extra,
    }
    columns = ", ".join(fields)
    values = ", ".join(f":{k}" for k in fields)
    return (
        await conn.execute(
            text(f"INSERT INTO repairs({columns}) VALUES ({values}) RETURNING id"), fields
        )
    ).scalar_one()


# --- the frontier --------------------------------------------------------------


async def test_a_breakdown_does_not_cross_the_tenant(app_engine, admin, scenario):
    async with admin.begin() as conn:
        await _averia(conn, scenario["a"], scenario["dron_a"])
        await _averia(conn, scenario["b"], scenario["dron_b"])
    async with app_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": scenario["b"]}
        )
        # A forgotten `WHERE tenant_id`: the policy answers for it.
        assert (await conn.execute(text("SELECT count(*) FROM repairs"))).scalar_one() == 1


async def test_with_no_context_not_one_breakdown_is_visible(app_engine, admin, scenario):
    """It fails closed, like everything else."""
    async with admin.begin() as conn:
        await _averia(conn, scenario["a"], scenario["dron_a"])
    async with app_engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM repairs"))).scalar_one() == 0
        assert (await conn.execute(text("SELECT count(*) FROM repair_parts"))).scalar_one() == 0


# --- the composite keys ---------------------------------------------------------


async def test_a_breakdown_cannot_hang_off_someone_elses_device(admin, scenario):
    """The whole reason the FK is composite.

    With the OWNER role on purpose: with the application one the other tenant's
    row would not even be visible, so the `INSERT` would fail for the wrong
    reason. What is asserted is that **not even the owner** can write that state
    — because a referential action does not go through RLS and, without this,
    deleting B's drone would take A's breakdown history with it.
    """
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await _averia(conn, scenario["a"], scenario["dron_b"])


async def test_a_breakdown_cannot_carry_someone_elses_persons_name(admin, scenario):
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            other = (
                await conn.execute(
                    text(
                        "INSERT INTO crew_members(tenant_id, first_name) VALUES (:t,'Bruno') "
                        "RETURNING id"
                    ),
                    {"t": scenario["b"]},
                )
            ).scalar_one()
            await _averia(
                conn,
                scenario["a"],
                scenario["dron_a"],
                repaired_by="CREW",
                crew_member_id=other,
            )


async def test_a_part_cannot_point_at_someone_elses_inventory(admin, scenario):
    async with admin.begin() as conn:
        repair = await _averia(conn, scenario["b"], scenario["dron_b"])
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO repair_parts(tenant_id, repair_id, description, "
                    "part_equipment_id) VALUES (:t,:r,'Batería',:e)"
                ),
                {"t": scenario["b"], "r": repair, "e": scenario["bateria_a"]},
            )


# --- the vocabulary, in both directions -----------------------------------------


async def test_a_crew_repair_needs_a_person(admin, scenario):
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await _averia(conn, scenario["a"], scenario["dron_a"], repaired_by="CREW")


async def test_an_OPERATOR_repair_cannot_carry_a_person(admin, scenario):
    """The half that gets forgotten.

    Without this direction, a row marked as the operator's could carry somebody
    from the crew linked to it: a third party's personal data stored where no
    screen shows it —so nobody knows it is there— and no route deletes it.
    """
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await _averia(
                conn,
                scenario["a"],
                scenario["dron_a"],
                repaired_by="OPERATOR",
                crew_member_id=scenario["ana"],
            )


async def test_a_workshop_with_no_name_is_not_a_workshop(admin, scenario):
    """And neither is the empty string: `NOT NULL` does not cover it."""
    for taller in (None, "   "):
        with pytest.raises(IntegrityError):
            async with admin.begin() as conn:
                await _averia(
                    conn,
                    scenario["a"],
                    scenario["dron_a"],
                    repaired_by="WORKSHOP",
                    workshop=taller,
                )


async def test_it_is_not_closed_before_it_broke(admin, scenario):
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await _averia(conn, scenario["a"], scenario["dron_a"], closed_on=date(2026, 7, 1))


# --- the brakes and the bridge --------------------------------------------------


async def test_something_recorded_as_a_part_is_not_deleted_from_the_inventory(admin, scenario):
    """`NO ACTION` from `repair_parts`: the line cannot be left pointing at nothing.

    What the API does with this is count it and answer 409; without the brake the
    `DELETE` would blow up against the key with a 500 on a screen that does not
    talk about repairs — the trap 0065 measured, one floor below.
    """
    async with admin.begin() as conn:
        repair = await _averia(conn, scenario["a"], scenario["dron_a"])
        await conn.execute(
            text(
                "INSERT INTO repair_parts(tenant_id, repair_id, description, part_equipment_id) "
                "VALUES (:t,:r,'Batería',:e)"
            ),
            {"t": scenario["a"], "r": repair, "e": scenario["bateria_a"]},
        )
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text("DELETE FROM equipment WHERE id = :e"), {"e": scenario["bateria_a"]}
            )


async def test_deleting_the_device_takes_its_breakdowns(admin, scenario):
    """`CASCADE`, like maintenance: a device's breakdown history means nothing
    without the device. And with the composite key that cascade cannot reach
    another tenant's row, which was 0039's trap."""
    async with admin.begin() as conn:
        await _averia(conn, scenario["a"], scenario["dron_a"])
    async with admin.begin() as conn:
        await conn.execute(text("DELETE FROM equipment WHERE id = :e"), {"e": scenario["dron_a"]})
    async with admin.begin() as conn:
        remaining = (
            await conn.execute(
                text("SELECT count(*) FROM repairs WHERE tenant_id = :t"), {"t": scenario["a"]}
            )
        ).scalar_one()
    assert remaining == 0


async def test_a_service_cannot_come_out_of_another_tenants_breakdown(admin, scenario):
    async with admin.begin() as conn:
        foreign = await _averia(conn, scenario["b"], scenario["dron_b"])
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO maintenance_logs(tenant_id, equipment_id, performed_on, "
                    "repair_id) VALUES (:t,:e,'2026-08-05',:r)"
                ),
                {"t": scenario["a"], "e": scenario["dron_a"], "r": foreign},
            )


async def test_deleting_the_breakdown_cannot_take_the_service_with_it(admin, scenario):
    """The bridge is `NO ACTION` ON PURPOSE, and this is what that buys.

    The service is what moves the panel's threshold. If the bridge were
    `CASCADE`, deleting a breakdown's report —a correction, a duplicate— would
    take with it the service that really was done and the panel would ask again
    for a service already carried out, without a single error. The route unties
    first and deletes afterwards; the database prevents the opposite order.
    """
    async with admin.begin() as conn:
        repair = await _averia(conn, scenario["a"], scenario["dron_a"])
        await conn.execute(
            text(
                "INSERT INTO maintenance_logs(tenant_id, equipment_id, performed_on, repair_id, "
                "next_due_minutes) VALUES (:t,:e,'2026-08-05',:r,6000)"
            ),
            {"t": scenario["a"], "e": scenario["dron_a"], "r": repair},
        )
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(text("DELETE FROM repairs WHERE id = :r"), {"r": repair})

    # And the path the API does follow: untie and then delete. The service —with
    # its threshold— stays.
    async with admin.begin() as conn:
        await conn.execute(
            text("UPDATE maintenance_logs SET repair_id = NULL WHERE repair_id = :r"),
            {"r": repair},
        )
        await conn.execute(text("DELETE FROM repairs WHERE id = :r"), {"r": repair})
    async with admin.begin() as conn:
        umbral = (
            await conn.execute(
                text(
                    "SELECT next_due_minutes FROM maintenance_logs WHERE tenant_id = :t "
                    "AND equipment_id = :e"
                ),
                {"t": scenario["a"], "e": scenario["dron_a"]},
            )
        ).scalar_one()
    assert umbral == 6000


async def test_deleting_the_account_takes_everything_without_tripping_the_brakes(admin, scenario):
    """The difference between `NO ACTION` and `RESTRICT`, really exercised.

    The organization's cascade takes `equipment`, `repairs`, `repair_parts` and
    `crew_members` at once, in an order PostgreSQL does not guarantee. With
    `RESTRICT` this could fire halfway through and leave somebody unable to close
    their account, with a foreign key error on a screen that does not talk about
    this.
    """
    async with admin.begin() as conn:
        repair = await _averia(
            conn,
            scenario["a"],
            scenario["dron_a"],
            repaired_by="CREW",
            crew_member_id=scenario["ana"],
        )
        await conn.execute(
            text(
                "INSERT INTO repair_parts(tenant_id, repair_id, description, part_equipment_id) "
                "VALUES (:t,:r,'Batería',:e)"
            ),
            {"t": scenario["a"], "r": repair, "e": scenario["bateria_a"]},
        )
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": scenario["a"]})
    async with admin.begin() as conn:
        assert (
            await conn.execute(
                text("SELECT count(*) FROM repairs WHERE tenant_id = :t"), {"t": scenario["a"]}
            )
        ).scalar_one() == 0
