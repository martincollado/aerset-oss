# SPDX-License-Identifier: AGPL-3.0-or-later
"""The address released when the slug changes (issue #101, migration 0071).

Everything that decides here is SQL —the table and 0071's three functions— so a
double in Python would be checking that the string exists, not that PostgreSQL
understands it the same way. It is tested with the application role where the
product uses the application role (resolving a public portfolio) and with the
owner where it uses the owner (the Node process that renames).

The four properties, and each one is a decision of the issue:

  1. **A published link does not break.** The released address still resolves to
     the tenant, and it resolves to the TENANT and not to the next name, so it
     always leads to today's address: there is never a chain of hops.
  2. **Nobody else can take it.** It is the half that avoids inheriting somebody
     else's links with our domain in front, and it is the one that **failed in
     the first version of the migration**: this table's primary key looks at the
     name being RELEASED, not the one being asked for, so a perfectly clean `ok`
     gave another studio somebody's address. It was found by running it. That is
     the test that cannot be deleted.
  3. **Its own it can reclaim**, and doing so withdraws the reservation: it is
     the way out of having made a mistake, and that is why it does not spend
     budget.
  4. **The brake counts BURNT NAMES**, with the window as a parameter, so that
     the number lives in `apps/web/src/lib/slug.ts` and not baked into a body
     that has already been applied.

Requires the local stack. It skips (never passes silently) if it cannot reach it.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)
APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

#: The same values `lib/slug.ts` passes. They go here as literals on purpose: if
#: they change over there, this keeps checking the MECHANICS (that the cap exists
#: and that the window is respected), which is what lives in the SQL.
MAX = 3
WINDOW = 365


async def _engine(url: str):
    engine = build_engine(url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip("No se llega a la base")
    return engine


@pytest_asyncio.fixture
async def owner_engine():
    engine = await _engine(ADMIN_URL)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def app_engine():
    engine = await _engine(APP_URL)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def studios(owner_engine):
    """Two organizations with their slug, created by the owner."""
    suffix = uuid.uuid4().hex[:8]
    a, b = f"slug-a-{suffix}", f"slug-b-{suffix}"
    async with owner_engine.begin() as conn:
        for tid in (a, b):
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                {"id": tid},
            )
    yield a, b
    async with owner_engine.begin() as conn:
        # The table hangs off `organization` with `ON DELETE CASCADE`, so this
        # also takes the reservations — which is exactly what happens when an
        # account is deleted.
        await conn.execute(text('DELETE FROM "organization" WHERE id = ANY(:ids)'), {"ids": [a, b]})


async def _renombrar(conn, tenant: str, new_one: str, *, maximo: int = MAX, days: int = WINDOW):
    return (
        await conn.execute(
            text("SELECT app_rename_tenant_slug(:t,:n,:m,:d)"),
            {"t": tenant, "n": new_one, "m": maximo, "d": days},
        )
    ).scalar_one()


async def _slug(conn, tenant: str) -> str:
    return (
        await conn.execute(text('SELECT slug FROM "organization" WHERE id = :t'), {"t": tenant})
    ).scalar_one()


# --- The old address ---------------------------------------------------------


async def test_the_released_address_still_leads_to_the_studio(owner_engine, app_engine, studios):
    """With no tenant context, which is how a public request arrives."""
    a, _ = studios
    async with owner_engine.begin() as conn:
        assert await _renombrar(conn, a, f"{a}-nuevo") == "ok"

    async with app_engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    'SELECT o.id, o.slug FROM "organization" o '
                    "WHERE o.id = app_tenant_by_released_slug(:s)"
                ),
                {"s": a},
            )
        ).first()
    assert row is not None, "the old address has to keep resolving"
    assert row[0] == a
    # And it returns TODAY's address, which is where the page's 302 comes from.
    assert row[1] == f"{a}-nuevo"


async def test_there_are_no_redirect_chains(owner_engine, app_engine, studios):
    """Two changes in a row: the first address jumps to the LAST, not the second."""
    a, _ = studios
    async with owner_engine.begin() as conn:
        await _renombrar(conn, a, f"{a}-dos")
        await _renombrar(conn, a, f"{a}-tres")

    async with app_engine.begin() as conn:
        destination = (
            await conn.execute(
                text(
                    'SELECT o.slug FROM "organization" o '
                    "WHERE o.id = app_tenant_by_released_slug(:s)"
                ),
                {"s": a},
            )
        ).scalar_one()
    assert destination == f"{a}-tres"


async def test_a_name_nobody_has_released_does_not_resolve(app_engine, studios):
    async with app_engine.begin() as conn:
        empty = (
            await conn.execute(
                text("SELECT app_tenant_by_released_slug(:s)"), {"s": "esto-no-existe-nunca"}
            )
        ).scalar_one()
    assert empty is None


# --- Who can take it ---------------------------------------------------------


async def test_another_studio_CANNOT_take_a_released_address(owner_engine, studios):
    """The failure of 0071's first version, told as it would look.

    The row the rename writes carries the name being RELEASED, so the primary key
    never sees the one being asked for: without the explicit check, B took A's
    address and all its published links, and the function answered `ok`.
    """
    a, b = studios
    async with owner_engine.begin() as conn:
        await _renombrar(conn, a, f"{a}-nuevo")
        assert await _renombrar(conn, b, a) == "ocupado"
        assert await _slug(conn, b) == b, "a rejection cannot leave the change half done"


async def test_it_cannot_take_someone_elses_live_slug_either(owner_engine, studios):
    """The other half of the namespace, and the same verdict on purpose.

    The reason it is the same is in 0071's header: telling «lo tiene alguien
    vivo» apart from «lo soltó alguien» would turn the form into an oracle with
    which to enumerate who is inside the platform.
    """
    a, b = studios
    async with owner_engine.begin() as conn:
        assert await _renombrar(conn, b, a) == "ocupado"


async def test_the_studio_can_reclaim_its_own_and_the_reservation_is_withdrawn(
    owner_engine, studios
):
    a, _ = studios
    async with owner_engine.begin() as conn:
        await _renombrar(conn, a, f"{a}-nuevo")
        assert await _renombrar(conn, a, a) == "ok"
        assert await _slug(conn, a) == a
        reservadas = (
            (await conn.execute(text("SELECT slug FROM app_tenant_slug_releases(:t)"), {"t": a}))
            .scalars()
            .all()
        )
    assert a not in reservadas, "once claimed, its reservation stops existing"
    assert reservadas == [f"{a}-nuevo"]


async def test_asking_for_the_one_you_already_have_does_nothing(owner_engine, studios):
    """It neither spends budget nor leaves a row redirecting a name to itself."""
    a, _ = studios
    async with owner_engine.begin() as conn:
        assert await _renombrar(conn, a, a) == "sin_cambios"
        how_many = (
            await conn.execute(text("SELECT count(*) FROM app_tenant_slug_releases(:t)"), {"t": a})
        ).scalar_one()
    assert how_many == 0


# --- The brake ---------------------------------------------------------------


async def test_the_cap_counts_burnt_names_and_the_window_is_a_PARAMETER(owner_engine, studios):
    """Three debuts and not a fourth; and going back to one of your own is free.

    The window travels as a parameter for the same reason as 0067's cooldown:
    baked into the body, changing `lib/slug.ts`'s constant would stop changing
    who gets through, silently and without a single error.
    """
    a, _ = studios
    async with owner_engine.begin() as conn:
        assert await _renombrar(conn, a, f"{a}-1") == "ok"
        assert await _renombrar(conn, a, f"{a}-2") == "ok"
        # Going back to one that is already its own: the budget does not move,
        # because it reserves no new name.
        assert await _renombrar(conn, a, f"{a}-1") == "ok"
        assert await _renombrar(conn, a, f"{a}-3") == "ok"
        assert await _renombrar(conn, a, f"{a}-4") == "limite"
        assert await _slug(conn, a) == f"{a}-3"

        # With the window at zero there is nothing inside to count, so it gets
        # through. That is what proves the number is set by the caller.
        assert await _renombrar(conn, a, f"{a}-4", days=0) == "ok"


async def test_a_tenant_that_does_not_exist_writes_nothing(owner_engine):
    async with owner_engine.begin() as conn:
        assert await _renombrar(conn, "no-existe-jamas", "loquesea") == "desconocido"


# --- Who reaches the table ---------------------------------------------------


async def test_the_application_role_cannot_read_the_table(app_engine, studios):
    """Neither with context nor without it: the only door is the function.

    A read with no `WHERE` over this table is the list of names that are
    free-but-not, i.e. exactly what somebody hunting for one that another has
    released would want. It is the same decision 0067 took with the waiting
    list's addresses, and `permission denied` (and not zero rows) is what makes
    it a `REVOKE` and not a policy.
    """
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT count(*) FROM tenant_slug_release"))


async def test_the_application_role_cannot_rename_anybody(app_engine, studios):
    """The slug is written by Better Auth, i.e. the Node process, and nobody else.

    That the API could rename organizations would be the `tenant_id` exemption
    this repository forbids, with the difference that what moves here is a public
    hostname.
    """
    a, _ = studios
    with pytest.raises(ProgrammingError, match="permission denied"):
        async with app_engine.begin() as conn:
            await _renombrar(conn, a, f"{a}-lo-que-sea")


async def test_deleting_the_account_takes_its_reservations(owner_engine, studios):
    """`ON DELETE CASCADE`, and it is the decision.

    Deleting the account makes the organization disappear, so its CURRENT slug
    goes back to the pile anyway; leaving the old ones reserved for ever would
    protect links that no longer lead anywhere —the portfolio answers 404 from
    that very second— and would take names away from whoever is going to use
    them.
    """
    a, _ = studios
    async with owner_engine.begin() as conn:
        await _renombrar(conn, a, f"{a}-nuevo")
    async with owner_engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": a})
        remaining = (
            await conn.execute(
                text("SELECT count(*) FROM tenant_slug_release WHERE tenant_id = :t"), {"t": a}
            )
        ).scalar_one()
    assert remaining == 0
