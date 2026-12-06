# SPDX-License-Identifier: AGPL-3.0-or-later
"""A `SECURITY DEFINER` that reads a `FORCE` table has to turn something on.

Third file of the family of `test_tenant_isolation.py` (the application role does
not get out of its tenant) and `test_platform_cross_tenant.py` (the owner role
does see the platform through its doors). This one measures the third face of the
same cube: **what a function sees when its OWNER is an ordinary role**, which is
what happens in stg and in pro and happens on no laptop.

## Why `test_platform_cross_tenant.py`'s probe is not enough here

There the probe runs the queries itself, and with that it reproduces production.
Not here: `SECURITY DEFINER` switches to the function's OWNER, and the local owner
is a superuser. It does not matter who calls it — calling it from the probe
measures the local owner just as calling it from the owner does. **That already
happened**: 0021, 0048 and 0039 have tests that pass green with the bug in front
of them, and they had been that way for months.

So this file's probe is the same creature —`NOSUPERUSER NOBYPASSRLS`, a member of
the owner— but **made the OWNER of a copy of the function**. And the copy is not
transcribed: it comes out of `pg_get_functiondef()`, i.e. out of the body that is
deployed. A copy written by hand here would be a second truth that separates from
the first the day somebody edits the migration.

## It skips, it never passes silently

With no PostgreSQL in front this cannot be asserted. Same criterion as the rest of
the isolation tests.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: As in `test_platform_cross_tenant.py`: the role lives as long as the test
#: session and only listens on the development database.
PROBE_PASSWORD = "probe"

#: The functions whose production shape is to be measured. They are cloned under
#: an ordinary owner and called by the cloned name.
CLONED = (
    "app_tenant_by_domain",
    "app_attribution_for_customer",
    "app_delete_account",
    "app_account_deletion_plan",
)

#: `SECURITY DEFINER` functions that name a `FORCE` table and turn NOTHING on,
#: with the reason written down. **It may only shrink.** It is empty and that is
#: the assertion: every entry would be a function that in production answers zero.
WITHOUT_THE_SWITCH_WITH_REASON: dict[str, str] = {}

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def owner_engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def ordinary_owner(owner_engine):
    """The production shape: a role with no `SUPERUSER` and no `BYPASSRLS`, OWNER
    of a copy of each function.

    `GRANT <owner> TO <probe>` gives it the privileges over the tables and makes
    the policies aimed at the owner apply to it; the attributes are not inherited,
    which is exactly what is needed. It returns the prefix of the clones.
    """
    mark = uuid.uuid4().hex[:8]
    role = f"rls_definer_{mark}"
    prefix = f"clon_{mark}_"

    async with owner_engine.begin() as conn:
        owner_role = (await conn.execute(text("SELECT current_user"))).scalar_one()
        # Inline and not as a parameter: `CREATE ROLE` is a utility statement and
        # PostgreSQL does not accept `$1` there. This file generates the name.
        await conn.execute(
            text(
                f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await conn.execute(text(f'GRANT "{owner_role}" TO "{role}"'))

        for name in CLONED:
            definition, signature = (
                await conn.execute(
                    text(
                        "SELECT pg_get_functiondef(p.oid), "
                        "pg_get_function_identity_arguments(p.oid) "
                        "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                        "WHERE n.nspname = 'public' AND p.proname = :n"
                    ),
                    {"n": name},
                )
            ).one()
            # The header only: `count=1`, so as not to touch any of the body.
            clon = definition.replace(
                f"FUNCTION public.{name}(", f"FUNCTION public.{prefix}{name}(", 1
            )
            await conn.execute(text(clon))
            kinds = ", ".join(a.split()[-1] for a in signature.split(", ")) if signature else ""
            await conn.execute(
                text(f'ALTER FUNCTION public.{prefix}{name}({kinds}) OWNER TO "{role}"')
            )

    yield prefix

    async with owner_engine.begin() as conn:
        for name in CLONED:
            await conn.execute(text(f"DROP FUNCTION IF EXISTS public.{prefix}{name} CASCADE"))
        await conn.execute(text(f'DROP ROLE IF EXISTS "{role}"'))


@pytest_asyncio.fixture
async def data(owner_engine):
    """A tenant with a custom domain and a Stripe customer, and a spot of ANOTHER
    person's rated by whoever is going to be deleted.

    The second one is the whole case of 0039: the spots that have to be
    recalculated when an account is deleted are exactly the ones that account did
    NOT create.
    """
    mark = uuid.uuid4().hex[:8]
    tenant = f"df-{mark}"
    ana, bea = f"df-ana-{mark}", f"df-bea-{mark}"
    domain = f"{mark}.agl.studio"
    client = f"cus_{mark}"
    acuerdo = uuid.uuid4()
    attribution = uuid.uuid4()
    spot = uuid.uuid4()

    async with owner_engine.begin() as conn:
        for uid, name in ((ana, "Ana"), (bea, "Bea")):
            await conn.execute(
                text(
                    'INSERT INTO "user"(id,name,email,"emailVerified","createdAt","updatedAt") '
                    "VALUES (:u,:n,:mail,true,now(),now())"
                ),
                {"u": uid, "n": name, "mail": f"{uid}@example.test"},
            )
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:t,:t,:t,now())'),
            {"t": tenant},
        )
        # Ana is the studio's GENESIS member, and since migration 0103 that is
        # what makes her landing count for the tenant: `app_attribution_for_customer`
        # joins `member` and demands `member."createdAt" = organization."createdAt"`
        # inside a one-hour window (issue #199). The timestamp is read back from
        # the organization instead of calling `now()` again — in one transaction
        # the two only happen to agree, and the equality is the rule.
        await conn.execute(
            text(
                'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                "SELECT :i,:t,:u,'owner',o.\"createdAt\" "
                'FROM "organization" o WHERE o.id = :t'
            ),
            {"i": uuid.uuid4().hex, "t": tenant, "u": ana},
        )
        await conn.execute(
            text(
                "INSERT INTO tenant_settings"
                "(tenant_id,plan,custom_domain,public_enabled,stripe_customer_id) "
                "VALUES (:t,'PRO',:d,true,:c)"
            ),
            {"t": tenant, "d": domain, "c": client},
        )
        await conn.execute(
            text(
                "INSERT INTO partner_agreements(id,organization_id,direction,code,rate,status) "
                "VALUES (:id,:t,'outbound',:code,0.20,'active')"
            ),
            {"id": acuerdo, "t": tenant, "code": f"DF{mark}"},
        )
        await conn.execute(
            text(
                "INSERT INTO partner_attributions(id,agreement_id,tenant_id,user_id,landed_at) "
                "VALUES (:id,:ag,:t,:u,now())"
            ),
            {"id": attribution, "ag": acuerdo, "t": tenant, "u": ana},
        )
        # The spot is created by BEA and rated by ANA: deleting Ana has to
        # recalculate it.
        await conn.execute(
            text(
                "INSERT INTO spots(id,slug,name,lat,lon,status,created_by,"
                "rating_avg,rating_count) "
                "VALUES (:id,:slug,'Sonda',28.1,-15.4,'published',:u,5.00,1)"
            ),
            {"id": spot, "slug": f"df-spot-{mark}", "u": bea},
        )
        await conn.execute(
            text("INSERT INTO spot_ratings(spot_id,user_id,rating) VALUES (:s,:u,5)"),
            {"s": spot, "u": ana},
        )

    yield {
        "tenant": tenant,
        "ana": ana,
        "bea": bea,
        "dominio": domain,
        "cliente": client,
        "spot": spot,
    }

    async with owner_engine.begin() as conn:
        await conn.execute(text("DELETE FROM spot_ratings WHERE spot_id = :s"), {"s": spot})
        await conn.execute(text("DELETE FROM spots WHERE id = :s"), {"s": spot})
        await conn.execute(
            text("DELETE FROM partner_attributions WHERE id = :id"), {"id": attribution}
        )
        await conn.execute(text("DELETE FROM partner_agreements WHERE id = :id"), {"id": acuerdo})
        await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": tenant})
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:u)'), {"u": [ana, bea]})


async def _one(engine, sql: str, **params):
    async with engine.begin() as conn:
        return (await conn.execute(text(sql), params)).scalar_one()


# --- The premise ------------------------------------------------------------


async def test_the_owner_of_the_clones_is_not_a_superuser_and_does_not_skip_rls(
    owner_engine, ordinary_owner
):
    """If this fails, everything else in this file is measuring the laptop."""
    role = await _one(
        owner_engine,
        f"SELECT pg_get_userbyid(proowner) FROM pg_proc "
        f"WHERE proname = '{ordinary_owner}app_tenant_by_domain'",
    )
    row = await _one(
        owner_engine,
        "SELECT (rolsuper, rolbypassrls)::text FROM pg_roles WHERE rolname = :r",
        r=role,
    )
    assert row == "(f,f)"


async def test_the_local_owner_is_a_superuser_and_that_is_why_this_is_needed(owner_engine):
    """The other half of the premise, written so nobody has to remember it.

    The day the local database stops creating the owner as a superuser, this test
    falls — and then the clones are redundant, because the real function would
    already measure the same thing.
    """
    assert (
        await _one(
            owner_engine,
            "SELECT rolsuper FROM pg_roles WHERE rolname = current_user",
        )
        is True
    )


# --- The custom domain (issue #154, and #102 depends on this) ----------------


async def test_a_custom_domain_resolves_to_its_tenant(owner_engine, ordinary_owner, data):
    """`tenant_settings` carries `FORCE`, here there is NO context —the domain is
    what is going to establish it— and neither of its two policies matches on its
    own.

    Without turning `app_platform_read()` on this returns NULL for a domain that
    exists and is published.
    """
    assert (
        await _one(
            owner_engine,
            f"SELECT {ordinary_owner}app_tenant_by_domain(:d)",
            d=data["dominio"],
        )
        == data["tenant"]
    )


async def test_the_query_the_portfolio_makes_returns_the_row(owner_engine, ordinary_owner, data):
    """The literal query of `routes/portfolio.py::_resolve_tenant`.

    Without this, `_resolve_tenant` finds no row and a tenant's portfolio on its
    own domain comes out **404** — with the DNS, the HTTPRoute and the certificate
    perfect, which is where it would have been looked for.
    """
    async with owner_engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    'SELECT o.id, o.name, o.slug FROM "organization" o '
                    f"WHERE o.id = {ordinary_owner}app_tenant_by_domain(:domain)"
                ),
                {"domain": data["dominio"]},
            )
        ).first()
    assert row is not None, "the portfolio on its own domain would come out 404"
    assert row[0] == data["tenant"]


async def test_the_domain_is_compared_in_lowercase(owner_engine, ordinary_owner, data):
    """A `Host` arrives however the browser writes it. The comparison has been
    `lower()` since 0001 and still is; it is pinned because the body was
    rewritten."""
    assert (
        await _one(
            owner_engine,
            f"SELECT {ordinary_owner}app_tenant_by_domain(:d)",
            d=data["dominio"].upper(),
        )
        == data["tenant"]
    )


async def test_an_unpublished_domain_does_not_resolve(owner_engine, ordinary_owner, data):
    """The switch opens the table for as long as the function lasts, so it has to
    be checked that the `WHERE` is still the `WHERE` — a portfolio that is turned
    off cannot start being served because RLS got fixed."""
    async with owner_engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": data["tenant"]}
        )
        await conn.execute(
            text("UPDATE tenant_settings SET public_enabled = false WHERE tenant_id = :t"),
            {"t": data["tenant"]},
        )
        resuelto = (
            await conn.execute(
                text(f"SELECT {ordinary_owner}app_tenant_by_domain(:d)"),
                {"d": data["dominio"]},
            )
        ).scalar_one()
    assert resuelto is None


async def test_the_switch_is_left_as_it_was(owner_engine, ordinary_owner, data):
    """Turning it on and not off would leave the door open for the rest of the
    transaction, which in the back office is a whole request."""
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(f"SELECT {ordinary_owner}app_tenant_by_domain(:d)"),
            {"d": data["dominio"]},
        )
        encendido = (await conn.execute(text("SELECT app_platform_read()"))).scalar_one()
    assert encendido is False


# --- The partner's commission -----------------------------------------------


async def test_the_attribution_for_the_stripe_customer_is_found(owner_engine, ordinary_owner, data):
    """0048 exists so a webhook with no user can accrue the commission, and it
    left it broken one table further along: it enters through `tenant_settings`,
    which does carry `FORCE`.

    Returning zero, the webhook answers 200, nobody gets paid and nothing says so.
    """
    async with owner_engine.begin() as conn:
        row = (
            (
                await conn.execute(
                    text(f"SELECT * FROM {ordinary_owner}app_attribution_for_customer(:c)"),
                    {"c": data["cliente"]},
                )
            )
            .mappings()
            .first()
        )
    assert row is not None, "not a single commission would be accrued, and without one single error"
    assert float(row["rate"]) == 0.20
    assert row["already_accrued"] == 0


# --- Account deletion --------------------------------------------------------


async def test_deleting_an_account_recalculates_ANOTHER_persons_spot(
    owner_engine, ordinary_owner, data
):
    """Point 2 of 0039's header, which was exactly what was not happening.

    `spots_edicion` asks for `created_by = app_current_user()` and the spots to
    recalculate are the ones the person rated, not the ones they created. And the
    bug was not even entirely silent: the function returned
    `spots_recalculados = 1` without having touched the row.
    """
    recalculados = await _one(
        owner_engine,
        f"SELECT spots_recalculados FROM {ordinary_owner}app_delete_account(:u)",
        u=data["ana"],
    )
    async with owner_engine.begin() as conn:
        media, votos, live_ones = (
            await conn.execute(
                text(
                    "SELECT rating_avg, rating_count, "
                    "(SELECT count(*) FROM spot_ratings r WHERE r.spot_id = s.id) "
                    "FROM spots s WHERE s.id = :s"
                ),
                {"s": data["spot"]},
            )
        ).one()
    assert recalculados == 1
    assert votos == 0, "the average was still counting a vote that no longer exists"
    assert media is None
    assert live_ones == 0


# --- Two organizations on one's own, which is what charges (issue #158) ------


@pytest_asyncio.fixture
async def two_organizations(owner_engine):
    """One person alone in TWO organizations, each with its own subscription.

    It is the case of #158 and the only one that shows the bug: with a single
    organization, the capped query got it right by chance.
    """
    mark = uuid.uuid4().hex[:8]
    ana = f"df2-ana-{mark}"
    orgs = [f"df2-a-{mark}", f"df2-b-{mark}"]

    async with owner_engine.begin() as conn:
        await conn.execute(
            text(
                'INSERT INTO "user"(id,name,email,"emailVerified","createdAt","updatedAt") '
                "VALUES (:u,'Ana',:mail,true,now(),now())"
            ),
            {"u": ana, "mail": f"{ana}@example.test"},
        )
        for i, org in enumerate(orgs):
            await conn.execute(
                text(
                    'INSERT INTO "organization"(id,name,slug,"createdAt") VALUES (:o,:o,:o,now())'
                ),
                {"o": org},
            )
            await conn.execute(
                text(
                    'INSERT INTO member(id,"organizationId","userId",role,"createdAt") '
                    "VALUES (:m,:o,:u,'owner',now())"
                ),
                {"m": f"m-{org}", "o": org, "u": ana},
            )
            await conn.execute(
                text(
                    "INSERT INTO tenant_settings(tenant_id,plan,stripe_subscription_id) "
                    "VALUES (:o,'PRO',:s)"
                ),
                {"o": org, "s": f"sub_{mark}_{i}"},
            )
            await conn.execute(
                text(
                    "INSERT INTO documents(tenant_id,category,kind,title,storage_key,filename) "
                    "VALUES (:o,'PILOT','QUALIFICATION','Licencia',:k,'l.pdf')"
                ),
                {"o": org, "k": f"{org}/doc"},
            )

    yield {
        "ana": ana,
        "orgs": orgs,
        "suscripciones": {f"sub_{mark}_0", f"sub_{mark}_1"},
        "claves": {f"{orgs[0]}/doc", f"{orgs[1]}/doc"},
    }

    async with owner_engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = ANY(:o)'), {"o": orgs})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": ana})


async def test_deleting_returns_BOTH_subscriptions_and_their_files(
    owner_engine, ordinary_owner, two_organizations
):
    """The #158 fix, measured with the production shape.

    The function reads `tenant_settings` and `documents`, both with `FORCE`, and
    runs as its owner. Without turning the switch on this returns **two empty
    arrays** where the owner is an ordinary role — i.e. the route would cancel
    NOTHING in Stripe and would delete not one file, and would still answer 204.

    It is the same damage as the route's capped query, one floor below: that is
    why the chosen way out leaves both reads inside the function that deletes,
    where a single thing —the switch— makes both of them true.
    """
    async with owner_engine.begin() as conn:
        row = (
            (
                await conn.execute(
                    text(f"SELECT * FROM {ordinary_owner}app_delete_account(:u)"),
                    {"u": two_organizations["ana"]},
                )
            )
            .mappings()
            .one()
        )
    assert row["orgs_borradas"] == 2
    assert set(row["suscripciones"]) == two_organizations["suscripciones"], (
        "a subscription that is not returned is a subscription that keeps charging "
        "an organization whose rows no longer exist"
    )
    assert set(row["claves_de_fichero"]) == two_organizations["claves"], (
        "a file that is not returned stays in the bucket with the personal data "
        "of somebody who asked for nothing to be left behind"
    )


async def test_the_preview_counts_both_organizations(
    owner_engine, ordinary_owner, two_organizations
):
    """What somebody is shown BEFORE being asked whether they are sure.

    With the capped count, the screen could say «no hay ninguna suscripción» in
    front of one that was being charged. Without the switch, 0 documents come out
    here and `con_suscripcion` false.
    """
    async with owner_engine.begin() as conn:
        row = (
            (
                await conn.execute(
                    text(f"SELECT * FROM {ordinary_owner}app_account_deletion_plan(:u)"),
                    {"u": two_organizations["ana"]},
                )
            )
            .mappings()
            .one()
        )
    assert (row["organizaciones"], row["documentos"]) == (2, 2)
    assert row["con_suscripcion"] is True
    assert row["bloqueada_por"] is None


async def test_the_switch_is_left_as_it_was_after_the_preview(
    owner_engine, ordinary_owner, two_organizations
):
    """The same property demanded of the rest: turning it on and not off would
    leave the door open for the rest of the transaction."""
    async with owner_engine.begin() as conn:
        await conn.execute(
            text(f"SELECT * FROM {ordinary_owner}app_account_deletion_plan(:u)"),
            {"u": two_organizations["ana"]},
        )
        encendido = (await conn.execute(text("SELECT app_platform_read()"))).scalar_one()
    assert encendido is False


# --- And the one that prevents a fourth --------------------------------------


#: `FORCE` tables and, IN ADDITION, the views that read them: `stored_objects` is
#: `security_invoker`, so a function that queries it inherits the problem without
#: naming any table.
_SURFACE = """
WITH forzadas AS (
    SELECT c.relname
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relforcerowsecurity
), vistas AS (
    SELECT c.relname
      FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'v'
       AND EXISTS (
            SELECT 1 FROM forzadas f
             WHERE pg_get_viewdef(c.oid, true)
                   ~ ('(^|[^a-zA-Z0-9_])' || f.relname || '([^a-zA-Z0-9_]|$)')
       )
), superficie AS (
    SELECT relname FROM forzadas UNION SELECT relname FROM vistas
)
SELECT p.proname,
       string_agg(DISTINCT s.relname, ', ') AS tablas
  FROM pg_proc p
  JOIN pg_namespace n ON n.oid = p.pronamespace
  JOIN superficie s
    ON p.prosrc ~ ('(^|[^a-zA-Z0-9_])' || s.relname || '([^a-zA-Z0-9_]|$)')
 WHERE n.nspname = 'public'
   AND p.prosecdef
   AND p.prosrc !~ 'set_config\\(''app\\.(platform|tenant_id)'''
 GROUP BY p.proname
 ORDER BY p.proname
"""


async def test_no_definer_reads_a_forced_table_without_turning_anything_on(owner_engine):
    """It walks the CATALOGUE, not a hand-written list.

    It is the same thing `test_tenant_isolation.py`'s sweep does and for the same
    reason: the hand-written list never contains what was forgotten. This query
    found the three of #154 —one from 0001, one from 0039 and one from 0048—
    after 0052 fixed fifteen by hand and never looked again.

    **What it measures is textual and therefore conservative**: it names the table
    and turns on neither `app.platform` nor `app.tenant_id`. A function that
    reaches a forced table by a path that does not name it —a dynamic `EXECUTE`,
    an intermediate function— slips underneath. The views are covered.
    """
    async with owner_engine.begin() as conn:
        rows = (await conn.execute(text(_SURFACE))).all()

    culprits = {name: tables for name, tables in rows}
    for name in WITHOUT_THE_SWITCH_WITH_REASON:
        culprits.pop(name, None)

    assert not culprits, (
        "SECURITY DEFINER functions that read a table with FORCE ROW LEVEL "
        "SECURITY without setting the context or switching on app_platform_read(). "
        "In production, where the owner is not a superuser, they return zero rows "
        "and no error at all: " + "; ".join(f"{k} → {v}" for k, v in sorted(culprits.items()))
    )


async def test_the_exemption_list_may_only_shrink(owner_engine):
    """Same discipline as `NO_RLS_WITH_REASON` and `NO_CEILING_ACCEPTED`: a new
    entry in there is a function that in production answers zero, so it has to
    cost a red test and a conversation."""
    assert WITHOUT_THE_SWITCH_WITH_REASON == {}


async def test_the_domain_door_is_not_open_to_everybody(owner_engine):
    """`app_tenant_by_domain` came out of 0001 with PostgreSQL's default
    `EXECUTE`, that is, granted to `PUBLIC` — measured, its `proacl` was NULL.

    ADR-006 cites it as the model of «`EXECUTE` revocado de `PUBLIC`» and that
    half was never fulfilled.
    """
    acl = await _one(
        owner_engine,
        "SELECT coalesce(proacl::text, '<por defecto: PUBLIC>') FROM pg_proc p "
        "JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'public' AND p.proname = 'app_tenant_by_domain'",
    )
    assert "PUBLIC" not in acl
    assert "aerset_app=X" in acl
