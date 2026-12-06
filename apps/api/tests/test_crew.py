# SPDX-License-Identifier: AGPL-3.0-or-later
"""The crew and third-party operators: the frontier and the brakes (issue #114).

Everything here is a property of the DATABASE, not of the application code, and
that is why it runs against a real PostgreSQL. What it defends, in order of
weight:

  1. **A person's record belongs to the tenant and RLS holds that up.** It is
     the table with a third party's ID number and certificates; a forgotten
     `WHERE` here cannot show anything. `FORCE`, like `clients`.
  2. **The foreign keys are COMPOSITE.** Without the `tenant_id` inside them, an
     assignment of tenant A's could hang off tenant B's person and no policy
     would look at it: referential actions do not go through RLS (measured in
     0039). It is checked with the OWNER role, because the application's would
     not even see the other one's row.
  3. **The deletion brakes.** A paper of that person's always stops it; a shoot
     stops it unless somebody confirms. Both are `NO ACTION` and not `RESTRICT`
     for what 0065 measured: `RESTRICT` is checked immediately and can fire in
     the middle of `app_delete_account()`'s cascade.
  4. **One filing, one signature**, and only a pilot's. Both are imposed by the
     database and not by an `if` in the API.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
"""

import os
import uuid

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
    """Two tenants. A has a project, a location, a shoot and Ana; B has Bruno."""
    suffix = uuid.uuid4().hex[:8]
    a, b = f"crew-a-{suffix}", f"crew-b-{suffix}"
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
        data["ana"] = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, first_surname, doc_number) "
                    "VALUES (:t,'Ana','Ruiz','12345678Z') RETURNING id"
                ),
                {"t": a},
            )
        ).scalar_one()
        data["bruno"] = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, first_surname) "
                    "VALUES (:t,'Bruno','Sáez') RETURNING id"
                ),
                {"t": b},
            )
        ).scalar_one()
        project = (
            await conn.execute(
                text(
                    "INSERT INTO projects(id,tenant_id,title,slug,status) "
                    "VALUES (gen_random_uuid(),:t,'P',:slug,'IDEA') RETURNING id"
                ),
                {"t": a, "slug": f"p-{suffix}"},
            )
        ).scalar_one()
        loc = (
            await conn.execute(
                text(
                    "INSERT INTO locations(id,tenant_id,name,environment) "
                    "VALUES (gen_random_uuid(),:t,'L','RURAL') RETURNING id"
                ),
                {"t": a},
            )
        ).scalar_one()
        data["rodaje"] = (
            await conn.execute(
                text(
                    "INSERT INTO shoots(id,tenant_id,project_id,location_id,scheduled_date,status)"
                    " VALUES (gen_random_uuid(),:t,:p,:l,'2026-09-15','PLANNED') RETURNING id"
                ),
                {"t": a, "p": project, "l": loc},
            )
        ).scalar_one()
    yield data
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = ANY(:ids)'), {"ids": [a, b]})


# --- the frontier --------------------------------------------------------------


async def test_a_person_record_does_not_cross_the_tenant(app_engine, scenario):
    """A third party's ID number and certificates, behind the hardest frontier the
    product knows how to put up."""
    async with app_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": scenario["b"]}
        )
        visible_ones = (await conn.execute(text("SELECT count(*) FROM crew_members"))).scalar_one()
        assert visible_ones == 1  # only Bruno
        names = (await conn.execute(text("SELECT first_name FROM crew_members"))).scalars().all()
        assert names == ["Bruno"]


async def test_with_no_context_not_one_record_is_visible(app_engine, scenario):
    """Fails closed, like everything else: an unset context = zero rows."""
    async with app_engine.connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM crew_members"))).scalar_one() == 0
        assert (await conn.execute(text("SELECT count(*) FROM flight_operators"))).scalar_one() == 0
        assert (await conn.execute(text("SELECT count(*) FROM shoot_crew"))).scalar_one() == 0


# --- the composite keys ---------------------------------------------------------


async def test_an_assignment_cannot_hang_off_another_tenants_person(admin, scenario):
    """The whole reason the FK is composite.

    It is tested with the OWNER role on purpose: with the application's, the
    other tenant's row would not even be visible, so the `INSERT` would fail for
    the wrong reason and the test would say nothing. What is asserted is that
    **not even the owner** can write that state — because a referential action
    does not go through RLS and, without this, deleting Bruno would take a row
    of A's down with it.
    """
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO shoot_crew(tenant_id, shoot_id, crew_member_id, role) "
                    "VALUES (:t, :s, :m, 'PILOT')"
                ),
                {"t": scenario["a"], "s": scenario["rodaje"], "m": scenario["bruno"]},
            )


async def test_a_document_cannot_hang_off_another_tenants_person(admin, scenario):
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO documents(id,tenant_id,category,kind,title,storage_key,filename,"
                    "crew_member_id) VALUES (gen_random_uuid(),:t,'PILOT','QUALIFICATION','X',"
                    "'k','f.pdf',:m)"
                ),
                {"t": scenario["a"], "m": scenario["bruno"]},
            )


# --- the brakes -----------------------------------------------------------------


async def test_somebody_assigned_to_a_shoot_is_not_deleted(admin, scenario):
    """The database puts up the brake; the API is what explains it and offers the way out.

    And it is `NO ACTION`, so it is checked at the end of the statement: that is
    why `app_delete_account()`'s cascade can take the whole organization without
    tripping on this (see the test below).
    """
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO shoot_crew(tenant_id, shoot_id, crew_member_id, role) "
                "VALUES (:t, :s, :m, 'PILOT')"
            ),
            {"t": scenario["a"], "s": scenario["rodaje"], "m": scenario["ana"]},
        )
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text("DELETE FROM crew_members WHERE id = :m"), {"m": scenario["ana"]}
            )


async def test_deleting_the_account_takes_everything_without_tripping_on_the_brakes(
    admin, scenario
):
    """The difference between `NO ACTION` and `RESTRICT`, actually exercised.

    The organization's cascade takes `crew_members`, `shoot_crew`, `documents`
    and `shoots` at the same time, in an order PostgreSQL does not guarantee.
    With `RESTRICT` this could fire halfway through and leave somebody unable to
    close their account, with a foreign-key error on a screen that does not talk
    about any of this.
    """
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO shoot_crew(tenant_id, shoot_id, crew_member_id, role) "
                "VALUES (:t, :s, :m, 'PILOT')"
            ),
            {"t": scenario["a"], "s": scenario["rodaje"], "m": scenario["ana"]},
        )
        await conn.execute(
            text(
                "INSERT INTO documents(id,tenant_id,category,kind,title,storage_key,filename,"
                "crew_member_id) VALUES (gen_random_uuid(),:t,'PILOT','QUALIFICATION','A2',"
                "'k','a2.pdf',:m)"
            ),
            {"t": scenario["a"], "m": scenario["ana"]},
        )
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": scenario["a"]})
        restantes = (
            await conn.execute(
                text("SELECT count(*) FROM crew_members WHERE tenant_id = :t"),
                {"t": scenario["a"]},
            )
        ).scalar_one()
        assert restantes == 0


async def test_an_operator_with_shoots_is_not_deleted(admin, scenario):
    async with admin.begin() as conn:
        operator = (
            await conn.execute(
                text(
                    "INSERT INTO flight_operators(tenant_id, legal_name, registration_number) "
                    "VALUES (:t,'PRODUCTORA SL','ESP.OP.999') RETURNING id"
                ),
                {"t": scenario["a"]},
            )
        ).scalar_one()
        await conn.execute(
            text("UPDATE shoots SET operator_id = :o WHERE id = :s"),
            {"o": operator, "s": scenario["rodaje"]},
        )
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(text("DELETE FROM flight_operators WHERE id = :o"), {"o": operator})


# --- one filing, one signature --------------------------------------------------


async def test_only_a_pilot_may_sign(admin, scenario):
    """An observer does not file the notification. The `CHECK` forbids it, not an
    `if` in the API — which is what keeps it true the day the row comes in by
    another route."""
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO shoot_crew(tenant_id, shoot_id, crew_member_id, role, signs) "
                    "VALUES (:t, :s, :m, 'OBSERVER', true)"
                ),
                {"t": scenario["a"], "s": scenario["rodaje"], "m": scenario["ana"]},
            )


async def test_at_most_one_signature_per_shoot(admin, scenario):
    async with admin.begin() as conn:
        other = (
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name) VALUES (:t,'Carla') "
                    "RETURNING id"
                ),
                {"t": scenario["a"]},
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO shoot_crew(tenant_id, shoot_id, crew_member_id, role, signs) "
                "VALUES (:t, :s, :m, 'PILOT', true)"
            ),
            {"t": scenario["a"], "s": scenario["rodaje"], "m": scenario["ana"]},
        )
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO shoot_crew(tenant_id, shoot_id, crew_member_id, role, signs) "
                    "VALUES (:t, :s, :m, 'PILOT', true)"
                ),
                {"t": scenario["a"], "s": scenario["rodaje"], "m": other},
            )


async def test_one_person_one_role_in_the_same_shoot(admin, scenario):
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO shoot_crew(tenant_id, shoot_id, crew_member_id, role) "
                "VALUES (:t, :s, :m, 'PILOT')"
            ),
            {"t": scenario["a"], "s": scenario["rodaje"], "m": scenario["ana"]},
        )
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO shoot_crew(tenant_id, shoot_id, crew_member_id, role) "
                    "VALUES (:t, :s, :m, 'OBSERVER')"
                ),
                {"t": scenario["a"], "s": scenario["rodaje"], "m": scenario["ana"]},
            )


# --- the duplicate --------------------------------------------------------------


async def test_two_records_with_the_same_document_are_the_same_person(admin, scenario):
    """And separators do not count: `12.345.678-Z` is the same document."""
    with pytest.raises(IntegrityError):
        async with admin.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, doc_number) "
                    "VALUES (:t,'Otra','12.345.678-z')"
                ),
                {"t": scenario["a"]},
            )


async def test_two_people_CAN_share_a_name(admin, scenario):
    """What is NOT copied from `clients`, and it is the difference that matters.

    A client's name IS the entity; a person's is not. A unique index on the
    folded name would reject the second Juan García, which is a false positive
    about somebody real — exactly what `identity.py` has written down that this
    product cannot afford.
    """
    async with admin.begin() as conn:
        for _ in range(2):
            await conn.execute(
                text(
                    "INSERT INTO crew_members(tenant_id, first_name, first_surname) "
                    "VALUES (:t,'Juan','García')"
                ),
                {"t": scenario["a"]},
            )
        how_many = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM crew_members WHERE tenant_id = :t AND first_name='Juan'"
                ),
                {"t": scenario["a"]},
            )
        ).scalar_one()
        assert how_many == 2
