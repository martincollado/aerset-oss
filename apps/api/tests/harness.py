# SPDX-License-Identifier: AGPL-3.0-or-later
"""One studio, real accounts, and an ASGI client bound to a PERSON of it.

Wave **70**. `black_box.py` already publishes exactly this shape (`as_`), and the
three fixtures beside it are the ones this file deliberately does NOT reuse: they
skip the whole module when migration 0105 is missing, because the black box needs
its four tables. The routes measured here need none of them, so inheriting that
skip would make a suite go green on a schema where these routes were never
exercised — the failure mode `CLAUDE.md` records for every test that talks to
PostgreSQL.

So the CLIENT is imported from `black_box` and never copied: `as_` is what binds a
`Principal` to a session on the `aerset_app` engine with the RLS context really
set, and two of those in the tree would be two different claims about what a
request looks like. What is local here is only the seeding.

**It is not named `test_…` on purpose**, so nothing collects it; the fixtures reach
the suite through `conftest.py`, which imports them.

## Why the accounts are REAL rows and not doubles

Three of the six things wave 70 added are read out of `"user"` — the person's name
and their two switches — and one of them is WRITTEN there. A double would prove
that a route returns what a double was told to say. The rows are written with the
OWNER engine, which is who writes Better Auth's tables in production.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

APP_URL = os.environ.get(
    "TEST_APP_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)
ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)


@pytest_asyncio.fixture
async def wave70_owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"owner role not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def wave70_app_engine():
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
async def wave70_studio(wave70_owner):
    """One studio with TWO people in it, and a second studio beside it.

    Two people because every «this is the person's own» assertion is vacuous with
    one account: their value and the default are the same line. A second studio
    because a frontier that is only ever asked about one tenant is a frontier
    nothing has crossed.
    """
    mark = uuid.uuid4().hex[:10]
    tenant, other = f"w70-{mark}", f"w70-other-{mark}"
    ana, luis = f"w70-ana-{mark}", f"w70-luis-{mark}"
    async with wave70_owner.begin() as conn:
        for org in (tenant, other):
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:t,:t,:t)'),
                {"t": org},
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id, plan) VALUES (:t,'FREE')"),
                {"t": org},
            )
        # Ana has chosen English; Luis has never been asked. That asymmetry is the
        # only shape in which «resolved on the way out» can be told from «the
        # catalogue happens to have two entries».
        await conn.execute(
            text(
                'INSERT INTO "user"(id, name, email, "preferredLanguage") '
                "VALUES (:u, 'Ana Ruiz', :e, 'en')"
            ),
            {"u": ana, "e": f"{ana}@example.test"},
        )
        await conn.execute(
            text('INSERT INTO "user"(id, name, email) VALUES (:u, :n, :e)'),
            {"u": luis, "n": "Luis Sáez", "e": f"{luis}@example.test"},
        )
        for who in (ana, luis):
            await conn.execute(
                text(
                    'INSERT INTO "member"(id,"organizationId","userId",role,"createdAt") '
                    "VALUES (:id,:org,:u,'owner', now())"
                ),
                {"id": f"m-{who}", "org": tenant, "u": who},
            )
    yield {"tenant": tenant, "other": other, "ana": ana, "luis": luis}
    async with wave70_owner.begin() as conn:
        for org in (tenant, other):
            await conn.execute(text('DELETE FROM "organization" WHERE id = :t'), {"t": org})
        await conn.execute(text('DELETE FROM "user" WHERE id = ANY(:ids)'), {"ids": [ana, luis]})
