# SPDX-License-Identifier: AGPL-3.0-or-later
"""Row-Level Security regression tests.

These exist because RLS failed silently once already: the API was connecting as
a superuser, which bypasses every policy, and the isolation looked implemented
while being completely inert. Each test asserts a property of the DATABASE, not
of the application code.

Requires the local stack: `docker compose up -d postgres` and
`alembic upgrade head`. Skipped when the app role cannot be reached.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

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
async def tenants():
    """Two tenants with one project each, created by the owner role."""
    suffix = uuid.uuid4().hex[:8]
    a, b = f"t-a-{suffix}", f"t-b-{suffix}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            for tid in (a, b):
                await conn.execute(
                    text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                    {"id": tid},
                )
                await conn.execute(
                    text(
                        "INSERT INTO projects(id,tenant_id,title,slug,status) "
                        "VALUES (gen_random_uuid(),:t,'P','p','IDEA')"
                    ),
                    {"t": tid},
                )
                await conn.execute(
                    text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"),
                    {"t": tid},
                )
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"database not available: {exc}")
    yield a, b
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = ANY(:ids)'), {"ids": [a, b]})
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


async def test_app_role_is_not_superuser(app_engine):
    """The whole isolation model rests on this. A superuser bypasses all RLS."""
    async with app_engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            )
        ).first()
    assert row == (False, False)


async def test_select_without_where_only_returns_own_tenant(app_engine, tenants):
    a, b = tenants
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
        rows = (await conn.execute(text("SELECT tenant_id FROM projects"))).scalars().all()
    assert set(rows) == {a}
    assert b not in rows


async def test_no_context_returns_nothing(app_engine, tenants):
    """Fail closed: an unset context must not be an open door."""
    async with app_engine.begin() as conn:
        count = (await conn.execute(text("SELECT count(*) FROM projects"))).scalar_one()
    assert count == 0


async def test_cannot_update_another_tenant(app_engine, tenants):
    a, b = tenants
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
        result = await conn.execute(
            text("UPDATE projects SET title='HACKED' WHERE tenant_id = :b"), {"b": b}
        )
    assert result.rowcount == 0


async def test_cannot_delete_another_tenant(app_engine, tenants):
    a, b = tenants
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
        result = await conn.execute(text("DELETE FROM projects WHERE tenant_id = :b"), {"b": b})
    assert result.rowcount == 0


async def test_cannot_insert_row_owned_by_another_tenant(app_engine, tenants):
    a, b = tenants
    with pytest.raises(ProgrammingError, match="row-level security"):
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
            await conn.execute(
                text(
                    "INSERT INTO projects(id,tenant_id,title,slug,status) "
                    "VALUES (gen_random_uuid(),:b,'X','x','IDEA')"
                ),
                {"b": b},
            )


async def test_billing_settings_are_isolated(app_engine, tenants):
    a, _ = tenants
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
        rows = (await conn.execute(text("SELECT tenant_id FROM tenant_settings"))).scalars().all()
    assert set(rows) == {a}


async def test_app_role_cannot_change_its_own_plan(app_engine, tenants):
    """Plan changes must only ever come from the billing path."""
    a, _ = tenants
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
            await conn.execute(
                text("UPDATE tenant_settings SET plan='EXPERT' WHERE tenant_id = :t"), {"t": a}
            )


async def test_app_role_can_edit_public_settings(app_engine, tenants):
    """The counterpart: non-billing columns stay editable by the tenant."""
    a, _ = tenants
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
        result = await conn.execute(
            text("UPDATE tenant_settings SET headline='ok' WHERE tenant_id = :t"), {"t": a}
        )
    assert result.rowcount == 1


async def test_global_permit_catalog_is_readable_by_tenants(app_engine, tenants):
    a, _ = tenants
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
        count = (
            await conn.execute(text("SELECT count(*) FROM permit_rules WHERE tenant_id IS NULL"))
        ).scalar_one()
    assert count > 0


async def test_tenant_cannot_write_global_permit_rules(app_engine, tenants):
    """A tenant must never be able to edit the shared regulation catalog."""
    a, _ = tenants
    with pytest.raises(ProgrammingError, match="row-level security"):
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": a})
            await conn.execute(
                text(
                    "INSERT INTO permit_rules"
                    "(id,tenant_id,code,title,checklist_label,conditions) "
                    "VALUES (gen_random_uuid(),NULL,'EVIL','x','x','{}'::jsonb)"
                )
            )


# ---------------------------------------------------------------------------
# The invariant of the SCHEMA, not of one particular table
#
# Everything above checks tables somebody remembered to name. What really fails
# is the one nobody named: that is how `extension_tokens` came out, carrying
# `tenant_id`, carrying no RLS and granting full DML to the application role
# since 0014 without a single test in this file saying so, because none of them
# mentioned it. These three walk the system catalog, so the table that arrives
# next month comes in on its own.
# ---------------------------------------------------------------------------

#: Tables with a `tenant_id` column and NO RLS, each with its reason written down.
#:
#: **This list may only SHRINK**, and `test_no_exception_is_left_over` enforces
#: it: as soon as a table is protected it has to come out of here, which is what
#: turns the debt into something you can watch shrink in a diff. Same discipline
#: as `PENDING` in `test_web_tokens.py` and the list in
#: `test_money_authority.py`.
#:
#: **It has been empty since migration 0060** (issue #151), which was the one
#: that took away the single entry it had. An empty dictionary here is not a hole
#: to fill: it is the assertion that in this repository `tenant_id` means an RLS
#: boundary with no exceptions.
NO_RLS_WITH_REASON: dict[str, str] = {}

#: Tables with RLS ENABLE but without FORCE. Without `FORCE`, the table's OWNER
#: skips the policies — which is exactly what the back office and the worker are.
NO_FORCE_WITH_REASON = {
    "permit_rules": "El catálogo global lo mantiene el dueño; los tenants solo leen y añaden los suyos.",
    "checklist_templates": "Igual que permit_rules: plantillas globales del catálogo.",
    "partner_agreements": "Acuerdos de partner, mantenidos por la plataforma como dueña.",
    "partner_placements": "Emplazamientos del acuerdo, misma frontera.",
    "partner_settlements": "Liquidaciones del acuerdo, misma frontera.",
    "partner_attributions": "La frontera aquí es el AUTOR (app_current_user), no el tenant.",
    "ai_gateway_keys": (
        "Migración 0169 (#610): el barrido de claves huérfanas y la conciliación del "
        "worker leen como dueño y cruzan tenants a propósito; con FORCE verían cero filas "
        "sin error. Sin FK a organization: la fila sobrevive al estudio hasta que se "
        "revoca la clave en LiteLLM. aerset_app queda atado por la política de tenant."
    ),
    "extension_tokens": (
        "Migración 0060, y es la decisión y no el olvido: los DOS caminos que "
        "leen esta tabla como dueño cruzan tenants a propósito — el barrido de "
        "credenciales del worker y `app_use_extension_token()`, que valida ANTES "
        "de que haya contexto porque es lo que lo establece. Con FORCE los dos "
        "devolverían cero sin error, y a cambio no protegería nada: FORCE solo "
        "ata al dueño, y `aerset_app` no lo es ni es miembro suyo."
    ),
    "api_keys": (
        "Migración 0166 (#585), la decisión de extension_tokens: `app_use_api_key()` "
        "resuelve la clave de un tercero ANTES de que haya contexto, porque es lo que "
        "lo establece; con FORCE contestaría «inválida» a toda clave sin error. "
        "`aerset_app` no es el dueño y ve solo lo suyo bajo la política."
    ),
    "lightwake_handoffs": (
        "Migración 0168 (#615), la decisión de api_keys: `app_lightwake_handoff_by_code()` "
        "resuelve el código opaco que canjea el SERVIDOR de Lightwake ANTES de que haya "
        "contexto; con FORCE contestaría «nada» a todo código vivo sin error. `aerset_app` "
        "no es el dueño y ve solo lo suyo bajo la política."
    ),
    "user_features": (
        "Migración 0149 (#341), la misma decisión que extension_tokens: el único "
        "lector que cruza personas es el PANEL, como dueño, a propósito (lista cada "
        "cuenta con su interruptor y lo escribe). Con FORCE le contestaría cero sin "
        "error; sin él no se abre nada, porque `aerset_app` no es el dueño y solo "
        "tiene SELECT bajo `user_id = app_current_user()`."
    ),
}


@pytest_asyncio.fixture
async def catalog(app_engine):
    """The system catalog exactly as the LIVE database sees it."""
    async with app_engine.connect() as conn:
        catalog_rows = (
            await conn.execute(
                text(
                    "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                    "  EXISTS (SELECT 1 FROM information_schema.columns col "
                    "          WHERE col.table_schema='public' AND col.table_name=c.relname "
                    "            AND col.column_name='tenant_id') "
                    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname='public' AND c.relkind='r'"
                )
            )
        ).all()
    return {f[0]: {"rls": f[1], "force": f[2], "tenant_id": f[3]} for f in catalog_rows}


async def test_every_table_with_tenant_id_carries_rls(catalog):
    """`tenant_id` in this repo MEANS an RLS boundary. With no policy, it lies."""
    desprotegidas = sorted(
        t
        for t, d in catalog.items()
        if d["tenant_id"] and not d["rls"] and t not in NO_RLS_WITH_REASON
    )
    assert not desprotegidas, (
        f"Tables with a `tenant_id` column and NO row-level security: {desprotegidas}. "
        "Either they get a policy, or they are listed in NO_RLS_WITH_REASON with the why. "
        "A column called `tenant_id` with nothing behind it is the exact shape of the "
        "trap this file exists to prevent."
    )


async def test_every_table_with_rls_carries_force(catalog):
    """`FORCE` binds the OWNER too, and the owner is the back office and the worker."""
    without_force = sorted(
        t
        for t, d in catalog.items()
        if d["rls"] and not d["force"] and t not in NO_FORCE_WITH_REASON
    )
    assert not without_force, (
        f"Tables with RLS but without FORCE: {without_force}. Without FORCE the owner role "
        "reads and writes straight past the policies, and that role is the back office "
        "one and the worker one — not a theoretical case. List it in NO_FORCE_WITH_REASON "
        "if it is deliberate."
    )


async def test_no_exception_is_left_over(catalog):
    """Both lists may only shrink: an entry that no longer applies, out."""
    ghosts = sorted(t for t in NO_RLS_WITH_REASON if t not in catalog)
    ghosts += sorted(t for t in NO_FORCE_WITH_REASON if t not in catalog)
    assert not ghosts, f"Exceptions for tables that no longer exist: {ghosts}"

    ya_protegidas = sorted(t for t in NO_RLS_WITH_REASON if catalog[t]["rls"])
    assert not ya_protegidas, (
        f"{ya_protegidas} already carry RLS: drop them from NO_RLS_WITH_REASON. The list "
        "is the debt, and a paid debt still written down stops being counted."
    )
    ya_forzadas = sorted(t for t in NO_FORCE_WITH_REASON if catalog[t]["force"])
    assert not ya_forzadas, (
        f"{ya_forzadas} already carry FORCE: drop them from NO_FORCE_WITH_REASON."
    )


async def test_every_forced_table_has_at_least_one_policy(app_engine, catalog):
    """A `FORCE` table with no policy is zero rows for everybody, with no error.

    It is 0052's bug seen from the other side: there `point_events` had a SELECT
    policy and none for INSERT, and the result was not a readable refusal but a
    `raise` from inside a function.
    """
    async with app_engine.connect() as conn:
        with_a_policy = set(
            (
                await conn.execute(
                    text("SELECT DISTINCT tablename FROM pg_policies WHERE schemaname='public'")
                )
            )
            .scalars()
            .all()
        )
    mudas = sorted(t for t, d in catalog.items() if d["force"] and t not in with_a_policy)
    assert not mudas, (
        f"Tables with FORCE ROW LEVEL SECURITY and NOT ONE policy: {mudas}. "
        "That is not a protected table, it is a table that is empty for everybody."
    )


async def test_the_app_role_cannot_open_the_platform_door(app_engine):
    """`app_platform_*` is the panel's ONLY door, and it is not the app role's.

    Two independent closures, and both are needed: the policies go `TO aerset`,
    so `aerset_app` does not match them whatever it puts in `app.platform`; and
    it does not hold EXECUTE on the functions either. Checked against production
    on 2026-08-11 — the switch can be set and it opens nothing.
    """
    async with app_engine.connect() as conn:
        functions = (
            (
                await conn.execute(
                    text(
                        # `app_platform_read` is left out and that is not a
                        # concession: it is the SWITCH, a boolean that reads a
                        # session variable and returns not one row. The app role
                        # being able to turn it on is harmless as long as the
                        # policies go `TO aerset`, and the next test checks
                        # that. The other `app_platform_*` DO return data from
                        # every tenant.
                        "SELECT p.oid::regprocedure::text FROM pg_proc p "
                        "JOIN pg_namespace n ON n.oid = p.pronamespace "
                        "WHERE n.nspname='public' AND p.proname LIKE 'app\\_platform\\_%' "
                        "AND p.proname <> 'app_platform_read'"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert functions, "there are no app_platform_* functions: has 0052 been reverted?"
        alcanzables = [
            f
            for f in functions
            if (
                await conn.execute(
                    text("SELECT has_function_privilege(current_user, :f, 'EXECUTE')"), {"f": f}
                )
            ).scalar_one()
        ]
    assert not alcanzables, (
        f"The application role can EXECUTE {alcanzables}. Those functions "
        "cross tenants on purpose and their only key is the owner role."
    )


async def test_the_platform_switch_is_of_no_use_to_the_app_role(app_engine, tenants):
    """The other half: setting `app.platform=on` shows `aerset_app` nothing."""
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform', 'on', true)"))
        seen = (await conn.execute(text("SELECT count(*) FROM tenant_settings"))).scalar_one()
    assert seen == 0, (
        "With `app.platform=on` and no tenant context, the application role sees "
        f"{seen} rows of tenant_settings. Platform policies have to be "
        "declared `TO aerset`."
    )


# ---------------------------------------------------------------------------
# The extension credentials (issue #151, migration 0060)
#
# The table the inventory above carried noted down as an exception. What is
# pinned here are BOTH halves at once, because each one without the other is a
# bug: if the RLS is not there, a forgotten `WHERE tenant_id` returns everybody's
# credentials; if it is there but the validation door does not work, the
# extension stops getting in for everybody.
#
# All three tests fail against yesterday's schema: the first because without RLS
# it would see the other tenant's row, the second because
# `app_use_extension_token()` did not exist, and the third because 0026 granted
# DELETE.
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def credentials(tenants):
    """One live credential per tenant, seeded by the owner role."""
    a, b = tenants
    unique_suffix = uuid.uuid4().hex[:8]
    uid = f"u-ext-{unique_suffix}"
    engine = build_engine(ADMIN_URL)
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO \"user\"(id,name,email) VALUES (:u,:u,:u || '@example.test')"),
            {"u": uid},
        )
        for tid in (a, b):
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens(tenant_id,user_id,token_hash,name) "
                    "VALUES (:t,:u,:h,'sonda')"
                ),
                {"t": tid, "u": uid, "h": f"hash-{unique_suffix}-{tid}"},
            )
    yield {
        "a": a,
        "b": b,
        "hash_a": f"hash-{unique_suffix}-{a}",
        "hash_b": f"hash-{unique_suffix}-{b}",
    }
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM extension_tokens WHERE user_id = :u"), {"u": uid})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})
    await engine.dispose()


async def test_a_forgotten_where_on_credentials_no_longer_sees_other_peoples(
    app_engine, credentials
):
    """Issue #151's hole, told as whoever opened it would see it.

    It was the only table in the product where this query —the one written by
    whoever forgets the `WHERE`— returned everybody else's rows instead of zero.
    """
    async with app_engine.begin() as conn:
        without_context = (
            await conn.execute(text("SELECT count(*) FROM extension_tokens"))
        ).scalar_one()
    assert without_context == 0, "with no tenant context a credential belongs to nobody"

    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": credentials["a"]}
        )
        vistos = (
            (await conn.execute(text("SELECT tenant_id FROM extension_tokens"))).scalars().all()
        )
    assert set(vistos) == {credentials["a"]}


async def test_validating_a_credential_still_works_WITHOUT_context(app_engine, credentials):
    """And this is the half RLS could have broken in silence.

    The query that validates is the one that ESTABLISHES the context, so it cannot
    filter by it. `app_use_extension_token()` is the only door: if somebody puts
    `FORCE` on the table, takes away its `GRANT EXECUTE` or goes back to querying
    `extension_tokens` from `auth.py`, the extension stops getting in for
    everybody and this test is what says so before a customer does.
    """
    async with app_engine.begin() as conn:
        found_row = (
            await conn.execute(
                text("SELECT tenant_id FROM app_use_extension_token(:h, 90)"),
                {"h": credentials["hash_b"]},
            )
        ).first()
    assert found_row is not None, "with no context, the validation door has to open"
    assert found_row[0] == credentials["b"]

    # And it does not enumerate: without the right hash it returns nothing, not
    # even with the context of a tenant that does have credentials.
    async with app_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": credentials["a"]}
        )
        how_many = (
            await conn.execute(text("SELECT count(*) FROM app_use_extension_token('nada', 90)"))
        ).scalar_one()
    assert how_many == 0


async def test_the_app_role_cannot_delete_credentials(app_engine, credentials):
    """Revoking is writing `revoked_at`; deleting the row is the worker's job.

    `permission denied` and not RLS: it is a `GRANT`, and 0060 takes it away
    because no route used it. It is asserted against `aerset_app`, which is the
    role built like production's — the local database grants more than it should
    through `ALTER DEFAULT PRIVILEGES`, so a privilege can only be asserted
    against a real role.
    """
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": credentials["a"]}
            )
            await conn.execute(
                text("DELETE FROM extension_tokens WHERE tenant_id = :t"),
                {"t": credentials["a"]},
            )
