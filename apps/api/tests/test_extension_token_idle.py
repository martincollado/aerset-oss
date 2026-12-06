# SPDX-License-Identifier: AGPL-3.0-or-later
"""An unused extension credential stops being valid.

The rule lives in `aerset_domain.tokens` and is applied in TWO places: the
validation door —`app_use_extension_token()` since migration 0060, which is the
one that closes— and the worker's daily sweep, which only marks it. Both are
pinned, and above all that they say the same thing: they are different SQL
expressions written separately, and the migration's one can no longer be
corrected.

It is tested against the real database and not with a double: the condition is
SQL, and a double in Python would check that the string exists, not that Postgres
understands it the same way. The window is crossed by ageing the row, which is the
only way to produce the case without waiting ninety days.

It needs the local stack. It skips when the database is unreachable.
"""

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine
from aerset_domain.tokens import EXTENSION_TOKEN_IDLE_DAYS, idle_cutoff_sql

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio


async def _engine():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        await engine.dispose()
        pytest.skip("No se llega a la base")
    return engine


@pytest_asyncio.fixture
async def credentials():
    """Three: just granted, used yesterday, and unused since before the window."""
    engine = await _engine()
    suffix = uuid.uuid4().hex[:8]
    uid = f"u-tok-{suffix}"
    tenant = f"t-tok-{suffix}"

    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO \"user\" (id, name, email) VALUES (:i, :i, :i || '@example.test')"),
            {"i": uid},
        )
        await conn.execute(
            text(
                'INSERT INTO organization (id, name, slug, "createdAt") VALUES (:t, :t, :t, now())'
            ),
            {"t": tenant},
        )
        # **The membership is part of the fixture since migration 0120**, and it
        # is not scenery: that migration moved issue #184's door INTO
        # `app_use_extension_token`'s `WHERE` as an `EXISTS`, so the definer now
        # refuses a credential whose owner is not in the studio — with
        # `no-longer-member`, which is one of the four reasons carril A1 could
        # not tell apart. A studio seeded without it measures that refusal and
        # not the idle window this file is about.
        await conn.execute(
            text(
                'INSERT INTO "member" (id, "organizationId", "userId", role, "createdAt") '
                "VALUES (:i, :t, :u, 'owner', now())"
            ),
            {"i": f"m-tok-{suffix}", "t": tenant, "u": uid},
        )
        casos = {
            "nueva": ("now()", "NULL"),
            "usada_ayer": (
                f"now() - INTERVAL '{EXTENSION_TOKEN_IDLE_DAYS + 10} days'",
                "now() - INTERVAL '1 day'",
            ),
            "abandonada": (f"now() - INTERVAL '{EXTENSION_TOKEN_IDLE_DAYS + 10} days'", "NULL"),
        }
        for name, (creada, usada) in casos.items():
            await conn.execute(
                text(
                    "INSERT INTO extension_tokens "
                    "(tenant_id, user_id, token_hash, name, created_at, updated_at, last_used_at) "
                    f"VALUES (:t, :u, :h, :n, {creada}, now(), {usada})"
                ),
                {"t": tenant, "u": uid, "h": f"hash-{suffix}-{name}", "n": name},
            )

    yield {"tenant": tenant, "sufijo": suffix, "casos": list(casos)}

    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM extension_tokens WHERE tenant_id = :t"), {"t": tenant})
        await conn.execute(text('DELETE FROM "member" WHERE "userId" = :u'), {"u": uid})
        await conn.execute(text("DELETE FROM organization WHERE id = :t"), {"t": tenant})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": uid})
    await engine.dispose()


async def _live_by_condition(engine, tenant: str) -> set[str]:
    """What `idle_cutoff_sql()` accepts, which is what the sweep applies."""
    async with engine.connect() as conn:
        return {
            r[0]
            for r in (
                await conn.execute(
                    text(
                        "SELECT name FROM extension_tokens "
                        f"WHERE tenant_id = :t AND revoked_at IS NULL AND {idle_cutoff_sql()}"
                    ),
                    {"t": tenant},
                )
            ).all()
        }


async def test_the_abandoned_one_does_not_pass_validation(credentials):
    """The same condition the sweep uses, against Postgres."""
    engine = await _engine()
    live = await _live_by_condition(engine, credentials["tenant"])
    await engine.dispose()

    assert "nueva" in live, "a freshly granted credential has to work"
    # Used yesterday even though it was granted months ago: the window measures
    # USE, not age.
    assert "usada_ayer" in live, "the window has to be measured against the last use"
    assert "abandonada" not in live, "an abandoned credential still gets in"


async def test_the_validation_door_understands_the_same_by_expired(credentials):
    """The TWO expressions of «caducado» have to agree, row by row.

    Since migration 0060 there are two: the string from `idle_cutoff_sql()` that
    the worker's sweep uses, and the `WHERE` of `app_use_extension_token()`, which
    is the one that decides whether somebody gets in. The NUMBER cannot part ways
    —it travels as a parameter from `EXTENSION_TOKEN_IDLE_DAYS`— but the CONDITION
    can, because it is written twice, and the one in the migration's SQL can no
    longer be edited. So they are compared over the same rows instead of being
    read and believed.
    """
    engine = await _engine()
    expected = await _live_by_condition(engine, credentials["tenant"])

    through_the_door = set()
    async with engine.begin() as conn:
        for name in credentials["casos"]:
            # **`refusal IS NULL` and no longer «a row came back»**: migration
            # 0120 widened this function so a refusal comes back WITH its reason
            # (carril A1's debt), so the row is now the answer in both
            # directions and it is the column that says which. Reading presence
            # here would report every credential as live, which is the shape of
            # vacuity this file exists to prevent.
            row = (
                await conn.execute(
                    text("SELECT tenant_id, refusal FROM app_use_extension_token(:h, :d)"),
                    {
                        "h": f"hash-{credentials['sufijo']}-{name}",
                        "d": EXTENSION_TOKEN_IDLE_DAYS,
                    },
                )
            ).first()
            if row is not None and row.refusal is None:
                through_the_door.add(name)
    await engine.dispose()

    assert through_the_door == expected, (
        "The sweep and the validation do not mean the same thing by «expired»: "
        f"sweep={sorted(expected)}, door={sorted(through_the_door)}. A "
        "credential the door lets in and the sweep revokes —or the other way round— "
        "is a token that works one day and stops working for no visible reason."
    )
