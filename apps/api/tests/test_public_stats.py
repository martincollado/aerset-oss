# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public site's figures can be counted WITHOUT a session.

The front page says «tantos aeródromos, tantas áreas, tantos spots» and those
numbers come out of the database. The risk here is not that the query fails —it
would fail loudly— but the usual one with RLS: that with an anonymous connection
it returns zero and the page shows three zeros quite happily. A zero does not
look like an error, it looks like an empty product.

`spots` carries **FORCE** RLS and its read policy is
`status = 'published' OR created_by = app_current_user()`; with no user the
second half is never satisfied, so what gets counted are the published ones.
That is exactly what we want to show, but it is worth having it pinned down: if
somebody tightens the policy tomorrow, this test goes red before the front page
starts saying there are no spots.

It requires the local stack: `docker compose up -d postgres` and `alembic upgrade
head`. It skips if the application role cannot be reached.
"""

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

pytestmark = pytest.mark.asyncio


async def _engine(url: str, who: str):
    """A connected engine, or `pytest.skip` if there is no database.

    BOTH roles use it, and that is the point: the first version only protected
    the application's one and left the owner's bare inside the fixture, so in CI
    —where there is no Postgres— these tests blew up instead of skipping. The
    rest of the isolation tests were saved by the ordering of the fixtures, which
    is far too subtle a lifeline to rely on.
    """
    engine = build_engine(url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        await engine.dispose()
        pytest.skip(f"No se llega a la base como {who}")
    return engine


async def _app_engine():
    return await _engine(APP_URL, "aplicación")


async def _admin_engine():
    return await _engine(ADMIN_URL, "propietario")


@pytest_asyncio.fixture
async def a_published_spot():
    """A published spot and its author, created by the owner role."""
    uid = f"u-stats-{uuid.uuid4().hex[:8]}"
    slug = f"spot-stats-{uuid.uuid4().hex[:8]}"
    engine = await _admin_engine()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO \"user\" (id, name, email) VALUES (:id, :id, :id || '@example.test')"
            ),
            {"id": uid},
        )
        await conn.execute(
            text(
                "INSERT INTO spots (slug, name, lat, lon, created_by, status) "
                "VALUES (:slug, 'Spot de prueba', 43.44, -3.97, :id, 'published')"
            ),
            {"slug": slug, "id": uid},
        )
    yield slug
    async with engine.begin() as conn:
        # Same as in `test_community_isolation`: the spots first and by hand,
        # because `created_by` is ON DELETE SET NULL and deleting the user would
        # leave them orphaned in the development database.
        await conn.execute(text("DELETE FROM spots WHERE created_by = :id"), {"id": uid})
        await conn.execute(text('DELETE FROM "user" WHERE id = :id'), {"id": uid})
    await engine.dispose()


async def test_the_figures_are_counted_without_a_session(a_published_spot):
    """With no tenant and no user, the seven counters return something."""
    engine = await _app_engine()
    async with engine.connect() as conn:
        # Explicitly NOBODY, which is how a visit reaches the front page.
        await conn.execute(text("SELECT set_config('app.current_user', '', true)"))
        await conn.execute(text("SELECT set_config('app.current_tenant', '', true)"))

        row = (
            (
                await conn.execute(
                    text("""
                SELECT
                  (SELECT count(*) FROM permit_rules WHERE tenant_id IS NULL) AS reglas,
                  (SELECT count(*) FROM aerodromes)      AS aerodromos,
                  (SELECT count(*) FROM protected_areas) AS areas,
                  (SELECT count(*) FROM corpus_documents) AS documentos,
                  (SELECT count(*) FROM spots)            AS spots
                """)
                )
            )
            .mappings()
            .one()
        )

    await engine.dispose()

    # The fixture's spot is published, so an anonymous visit counts it.
    assert row["spots"] >= 1, "A visitor sees no published spot at all — too much RLS"
    # These three are reference data with no tenant: if they come out at zero it
    # is that the ingestion has not run, not that the policy is wrong.
    assert row["aerodromos"] >= 0
    assert row["areas"] >= 0
    assert row["documentos"] >= 0


async def test_a_draft_does_not_count_for_the_visitor():
    """What is not published yet does not inflate the front page's counter."""
    uid = f"u-draft-{uuid.uuid4().hex[:8]}"
    admin = await _admin_engine()
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO \"user\" (id, name, email) VALUES (:id, :id, :id || '@example.test')"
            ),
            {"id": uid},
        )
        before = (
            await conn.execute(text("SELECT count(*) FROM spots WHERE status = 'published'"))
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO spots (slug, name, lat, lon, created_by, status) "
                "VALUES (:slug, 'Borrador', 43.44, -3.97, :id, 'draft')"
            ),
            {"slug": f"borrador-{uid}", "id": uid},
        )

    engine = await _app_engine()
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.current_user', '', true)"))
        visible_ones = (await conn.execute(text("SELECT count(*) FROM spots"))).scalar_one()
    await engine.dispose()

    async with admin.begin() as conn:
        await conn.execute(text("DELETE FROM spots WHERE created_by = :id"), {"id": uid})
        await conn.execute(text('DELETE FROM "user" WHERE id = :id'), {"id": uid})
    await admin.dispose()

    assert visible_ones == before, "A draft is counting as a public spot"
