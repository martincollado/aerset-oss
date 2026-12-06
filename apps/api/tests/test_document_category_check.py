# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder outside the vocabulary bounces off the DATABASE, not off a form.

Review #167, wave 35b, finding 1 — closed by migration **0089**. `documents.kind`
has had a `CHECK` since 0066 and `documents.category` had none: 0012 created it
as a bare `varchar(30)` and nothing behind `_validate_slot` ever narrowed it.

**The front door was never the problem.** `_validate_slot` refuses an unknown
folder on upload and always has, which is exactly why this stayed inert for two
years and why a test that went through the route would have passed with the
column wide open. What got in was a DIRECT write — `scripts/rls_query_audit.py`
seeded a row under `OPERATOR`, a folder this product does not have, and
`/studio/documentos` matched its groups with `d.category === key`, so the paper
was not drawn, not downloadable, not deletable and nothing errored anywhere. The
script was fixed in `bd97c6a`; the column that accepted it is what 0089 closes.

So the assertion here is deliberately made **against the database and with the
`aerset_app` role**, going nowhere near the API: what is being pinned is that
the refusal survives a caller that does not ask the enum first.

`packages/shared-domain/tests/test_document_categories.py` is the other half, one
floor up: it crosses the vocabulary against the web's copy and against the screen
that groups by it. Neither file replaces the other — that one asserts the three
copies agree, this one asserts the database enforces one of them.

Requires the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.enums import DocumentCategory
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

CONSTRAINT = "ck_documents_category"

_INSERT = (
    "INSERT INTO documents (tenant_id, category, kind, title, storage_key, filename) "
    "VALUES (:org, :category, 'QUALIFICATION', 'Licencia', :key, 'l.pdf')"
)


@pytest_asyncio.fixture
async def tenant():
    """One organization with its `tenant_settings`, created by the owner role."""
    suffix = uuid.uuid4().hex[:8]
    org = f"org-cat-{suffix}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    'INSERT INTO organization (id, name, slug, "createdAt") '
                    "VALUES (:id, :id, :id, now())"
                ),
                {"id": org},
            )
            await conn.execute(
                text("INSERT INTO tenant_settings (tenant_id) VALUES (:id)"), {"id": org}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not reachable: {exc}")
    yield org
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM organization WHERE id = :id"), {"id": org})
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


async def test_a_direct_write_of_an_unknown_folder_bounces_naming_the_constraint(
    app_engine, tenant
):
    """The write that got past `_validate_slot`, refused one floor down.

    The assertion is on the CONSTRAINT'S NAME and not merely on «it raised»,
    because a `NOT NULL`, a foreign key or the `varchar(30)` truncation would all
    raise too and none of them would mean the vocabulary is enforced.
    """
    with pytest.raises(Exception) as caught:
        async with app_engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
            await conn.execute(
                text(_INSERT),
                {"org": tenant, "category": "OPERATOR", "key": f"{tenant}/ghost"},
            )
    assert CONSTRAINT in str(caught.value), (
        f"an unknown folder was refused, but not by {CONSTRAINT}: {caught.value}"
    )


async def test_every_folder_of_the_vocabulary_is_still_writable(app_engine, tenant):
    """The other direction, which is what stops the fix from being a wall.

    A `CHECK` copied out by hand into a migration can disagree with the enum in
    the direction nobody tests: refusing a folder the product offers. Every value
    of `DocumentCategory` is written here, so a copy that drifts short fails.
    """
    async with app_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        for category in DocumentCategory:
            await conn.execute(
                text(_INSERT),
                {"org": tenant, "category": category.value, "key": f"{tenant}/{category.value}"},
            )
        written = (
            await conn.execute(
                text("SELECT count(DISTINCT category) FROM documents WHERE tenant_id = :t"),
                {"t": tenant},
            )
        ).scalar_one()
    assert written == len(DocumentCategory)


async def test_the_constraint_is_there_and_validated(app_engine):
    """0089 asserts something about the rows that were ALREADY written, and that
    half only holds while the constraint stays validated.

    Dropping it would put the column back to a free `varchar(30)`; putting it
    back to `NOT VALID` would keep binding new writes and stop asserting anything
    about the old ones. `test_validated_constraints.py` catches the second on
    its own — this catches both, by name.
    """
    async with app_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT c.convalidated FROM pg_constraint c "
                    "JOIN pg_class rel ON rel.oid = c.conrelid "
                    "JOIN pg_namespace n ON n.oid = rel.relnamespace "
                    "WHERE n.nspname='public' AND rel.relname='documents' "
                    "  AND c.conname=:name"
                ),
                {"name": CONSTRAINT},
            )
        ).first()
    assert row is not None, (
        f"`{CONSTRAINT}` is gone. Without it `documents.category` is a free "
        "varchar(30) again and a paper can be filed where no screen reaches it."
    )
    assert row[0], f"`{CONSTRAINT}` went back to NOT VALID: see migration 0089."
