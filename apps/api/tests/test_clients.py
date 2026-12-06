# SPDX-License-Identifier: AGPL-3.0-or-later
"""Clients: the frontier, the deletion brake and the two duplicates (issue #46).

Everything here is a property of the DATABASE, not of the application code, and
that is why it runs against a real PostgreSQL. The four that matter:

  1. **A client's record belongs to the tenant and RLS holds that up.** It is a
     table with the CIF/NIF and a third party's contact details; a forgotten
     `WHERE` here cannot show anything.
  2. **The foreign key is COMPOSITE.** Without the `tenant_id` inside it, a
     project of A's could hang off B's client and no policy would look at it:
     referential actions do not go through RLS (measured in 0039, corrected for
     `agent_messages` in 0061). It is checked with the OWNER role, because the
     application's would not even see the other tenant's row.
  3. **`NO ACTION` and not `RESTRICT`, and the difference only shows when
     deleting an account.** Both brake a loose deletion; `RESTRICT` is checked
     immediately, so in the cascade of `app_delete_account()` —which takes
     `projects` and `clients` at the same time, in an order PostgreSQL does not
     guarantee— it can fire and leave somebody unable to close their account.
     This is the proof that justifies the choice.
  4. **The two unique indexes fold what has to be folded.** Case and spaces in
     the name; separators and case in the tax identifier.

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
    """Two tenants. A has a client with a project hanging off it; B, its client."""
    suffix = uuid.uuid4().hex[:8]
    a, b = f"cli-a-{suffix}", f"cli-b-{suffix}"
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
        client_a = (
            await conn.execute(
                text(
                    "INSERT INTO clients(tenant_id,name,tax_id) "
                    "VALUES (:t,'Ayuntamiento de Santander','B39123456') RETURNING id"
                ),
                {"t": a},
            )
        ).scalar_one()
        client_b = (
            await conn.execute(
                text("INSERT INTO clients(tenant_id,name) VALUES (:t,'Cliente de B') RETURNING id"),
                {"t": b},
            )
        ).scalar_one()
        proyecto_a = (
            await conn.execute(
                text(
                    "INSERT INTO projects(id,tenant_id,title,slug,status,client_id) "
                    "VALUES (gen_random_uuid(),:t,'Spot','spot','IDEA',:c) RETURNING id"
                ),
                {"t": a, "c": client_a},
            )
        ).scalar_one()
    yield {"a": a, "b": b, "cliente_a": client_a, "cliente_b": client_b, "proyecto_a": proyecto_a}
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = ANY(:ids)'), {"ids": [a, b]})


# ──────────────────────────────────────────────────────── 1. the tenant frontier ──


async def test_the_table_carries_FORCED_rls(admin):
    """`ENABLE` **and** `FORCE`. Without the second, the owner role reads it whole.

    `test_tenant_isolation.py` already walks the system catalog and would demand
    this anyway; it is written separately because what lives in this particular
    table —a third party's CIF and contact details— is what makes it impossible
    to loosen later «just for one screen».
    """
    async with admin.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relname = 'clients'"
                )
            )
        ).first()
    assert row == (True, True)


async def test_with_no_context_no_client_is_visible(app_engine, scenario):
    """Fails closed: an unset context is zero rows, never all of them."""
    async with app_engine.begin() as conn:
        how_many = (await conn.execute(text("SELECT count(*) FROM clients"))).scalar_one()
    assert how_many == 0


async def test_a_forgotten_where_only_sees_its_own(app_engine, scenario):
    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": scenario["a"]}
        )
        names = (await conn.execute(text("SELECT name FROM clients"))).scalars().all()
    assert names == ["Ayuntamiento de Santander"]


async def test_a_client_cannot_be_inserted_into_another_tenant(app_engine, scenario):
    """The policy's `WITH CHECK`, which is the half everyone forgets."""
    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": scenario["a"]}
        )
        with pytest.raises(Exception) as exc:
            await conn.execute(
                text("INSERT INTO clients(tenant_id,name) VALUES (:t,'Colado')"),
                {"t": scenario["b"]},
            )
    assert "row-level security" in str(exc.value).lower()


# ───────────────────────────────────────────────── 2. the composite foreign key ──


async def test_a_project_cannot_hang_off_another_tenants_client(admin, scenario):
    """With the OWNER role, which is where a plain FK would have left the hole.

    A `FOREIGN KEY (client_id) REFERENCES clients(id)` accepts this row without
    a complaint: referential actions do not go through the policies, so RLS
    would never have seen it. What rejects it is the key carrying the
    `tenant_id` inside.
    """
    async with admin.begin() as conn:
        with pytest.raises(IntegrityError) as exc:
            await conn.execute(
                text(
                    "INSERT INTO projects(id,tenant_id,title,slug,status,client_id) "
                    "VALUES (gen_random_uuid(),:t,'Cruzado','cruzado','IDEA',:c)"
                ),
                {"t": scenario["a"], "c": scenario["cliente_b"]},
            )
    assert "fk_projects_client" in str(exc.value)


async def test_a_null_client_id_checks_nothing(admin, scenario):
    """The association is OPTIONAL, and `MATCH SIMPLE` is what lets it be."""
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO projects(id,tenant_id,title,slug,status) "
                "VALUES (gen_random_uuid(),:t,'Propio','propio','IDEA')"
            ),
            {"t": scenario["a"]},
        )


# ──────────────────────────────────────────────────────── 3. the deletion brake ──


async def test_a_client_with_projects_is_not_deleted(admin, scenario):
    """The database forbids it. The API explains it with the count in view; this is the brake."""
    async with admin.begin() as conn:
        with pytest.raises(IntegrityError) as exc:
            await conn.execute(
                text("DELETE FROM clients WHERE id = :c"), {"c": scenario["cliente_a"]}
            )
    assert "fk_projects_client" in str(exc.value)


async def test_unlinking_then_deleting_is_the_way(admin, scenario):
    """What `DELETE /v1/clients/{id}?unlink=true` does, in one transaction."""
    async with admin.begin() as conn:
        await conn.execute(
            text("UPDATE projects SET client_id = NULL WHERE client_id = :c"),
            {"c": scenario["cliente_a"]},
        )
        await conn.execute(text("DELETE FROM clients WHERE id = :c"), {"c": scenario["cliente_a"]})
        live = (
            await conn.execute(
                text("SELECT count(*) FROM projects WHERE id = :p"), {"p": scenario["proyecto_a"]}
            )
        ).scalar_one()
    assert live == 1, "deleting the client record cannot delete the work"


async def test_closing_the_account_still_works_with_clients_hanging_off_it(admin, scenario):
    """**The proof that decides `NO ACTION` instead of `RESTRICT`.**

    `app_delete_account()` deletes the organization, and the cascade takes
    `projects` and `clients` at the same time. With `RESTRICT` the check is
    immediate and can run before the project has disappeared, so the brake meant
    for «do not delete a client with work on it» would end up stopping somebody
    from closing their account — and the symptom would be a foreign-key error on
    a screen that does not talk about clients.

    Here the cascade is exercised directly, which is what that function does.
    """
    async with admin.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": scenario["a"]})
        remaining = (
            await conn.execute(
                text("SELECT count(*) FROM clients WHERE tenant_id = :t"), {"t": scenario["a"]}
            )
        ).scalar_one()
    assert remaining == 0


# ───────────────────────────────────────────────────── 4. the two duplicates ──


async def test_the_same_name_in_another_case_is_the_same_client(admin, scenario):
    """It is literally the issue's own example: «Ayuntamiento de Santander» and
    «ayuntamiento santander  » cannot be two records."""
    async with admin.begin() as conn:
        with pytest.raises(IntegrityError) as exc:
            await conn.execute(
                text(
                    "INSERT INTO clients(tenant_id,name) VALUES (:t,'  ayuntamiento DE santander')"
                ),
                {"t": scenario["a"]},
            )
    assert "ux_clients_tenant_nombre" in str(exc.value)


async def test_the_same_tax_id_with_dots_and_hyphens_is_the_same_entity(admin, scenario):
    """The only equality that can be ASSERTED without guessing spelling variants."""
    async with admin.begin() as conn:
        with pytest.raises(IntegrityError) as exc:
            await conn.execute(
                text(
                    "INSERT INTO clients(tenant_id,name,tax_id) VALUES (:t,'Otro','b-39.123.456')"
                ),
                {"t": scenario["a"]},
            )
    assert "ux_clients_tenant_nif" in str(exc.value)


async def test_two_tenants_may_have_the_same_client(admin, scenario):
    """Both indexes are PER TENANT. Two production companies work for the same
    town council and neither has any business finding out about the other."""
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO clients(tenant_id,name,tax_id) "
                "VALUES (:t,'Ayuntamiento de Santander','B39123456')"
            ),
            {"t": scenario["b"]},
        )


async def test_with_no_tax_id_there_is_no_collision(admin, scenario):
    """The tax-id index is PARTIAL: most records do not carry one, and `NULL`
    does not collide but the empty string would."""
    async with admin.begin() as conn:
        for name in ("Sin NIF uno", "Sin NIF dos"):
            await conn.execute(
                text("INSERT INTO clients(tenant_id,name) VALUES (:t,:n)"),
                {"t": scenario["a"], "n": name},
            )


async def test_a_blank_name_is_not_a_client(admin, scenario):
    """`NOT NULL` does not cover three spaces, and a nameless record in a list
    sorted by name is a row nobody can even point at."""
    async with admin.begin() as conn:
        with pytest.raises(IntegrityError) as exc:
            await conn.execute(
                text("INSERT INTO clients(tenant_id,name) VALUES (:t,'   ')"),
                {"t": scenario["a"]},
            )
    assert "clients_nombre_no_vacio" in str(exc.value)
