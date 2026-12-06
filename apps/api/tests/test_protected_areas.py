# SPDX-License-Identifier: AGPL-3.0-or-later
"""Protected-area lookup, asserted against known-positive fixtures.

These exist because the failure mode is silent. IEPNB declares
`urn:ogc:def:crs:EPSG::4326`, which orders coordinates lat/lon, so a query built
lon/lat returns zero rows and no error. In this product a zero-row answer means
telling an operator that a protected space is not protected.

So a test that only checks "the query ran" is worthless here. Each case pins a
real place with a known answer, and one case deliberately swaps the arguments to
prove the wrong order is detectable rather than merely wrong.

Requires the database with migrations applied. With the MITECO import run
(`uv run python -m aerset_api.scripts.import_protected_areas`) it asserts against
the full dataset; on a database nobody imported into — the ephemeral Postgres of
the CI — it seeds the RECORDED sample of `miteco_sample.py` (eight real features
around these same places) instead of skipping, and removes it afterwards (#285).
"""

import os

import pytest
import pytest_asyncio
from miteco_sample import SEEDED, protected_areas_or_sample
from sqlalchemy import text

from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

LOOKUP = text(
    """
    SELECT source, designation_code, name, authority
    FROM protected_areas
    WHERE ST_Intersects(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
    """
)


@pytest_asyncio.fixture
async def dataset():
    """The engine, and which dataset is behind it: the full import or the sample."""
    eng = build_engine(ADMIN_URL)
    try:
        async with eng.connect() as conn:
            await conn.execute(text("SELECT 1 FROM protected_areas LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await eng.dispose()
        pytest.skip(f"database not available: {exc}")
    try:
        async with protected_areas_or_sample(eng) as which:
            yield eng, which
    finally:
        await eng.dispose()


@pytest.fixture
def engine(dataset):
    return dataset[0]


async def test_marismas_de_santona_is_protected(engine):
    """The case ENAIRE misses entirely: Natura 2000 + Parque Natural."""
    async with engine.connect() as conn:
        rows = (await conn.execute(LOOKUP, {"lat": 43.42, "lon": -3.46})).all()

    assert rows, "Marismas de Santoña must resolve to at least one protected area"
    codes = {r[1] for r in rows}
    assert "ZEPA" in codes or "ZEC" in codes, f"expected a Natura 2000 designation, got {codes}"
    # The regulation requires asking the manager, so the manager must be present.
    assert all(r[3] for r in rows), (
        "every hit must name the authority to request authorisation from"
    )


async def test_picos_de_europa_is_protected(engine):
    async with engine.connect() as conn:
        rows = (await conn.execute(LOOKUP, {"lat": 43.1856, "lon": -4.8536})).all()
    assert rows, "Picos de Europa must resolve to a protected area"


async def test_city_centre_is_not_protected(engine):
    """A true negative, so the fixtures cannot pass by matching everything."""
    async with engine.connect() as conn:
        rows = (await conn.execute(LOOKUP, {"lat": 43.4623, "lon": -3.8099})).all()
    assert rows == [], f"central Santander should hit no protected area, got {rows}"


async def test_swapped_coordinates_return_nothing(engine):
    """Pins the trap itself.

    Feeding lat/lon where lon/lat is expected lands in the Indian Ocean and
    returns an empty set with no error. If this test ever starts failing, the
    query's coordinate convention changed and every caller needs rechecking.
    """
    async with engine.connect() as conn:
        rows = (await conn.execute(LOOKUP, {"lat": -3.46, "lon": 43.42})).all()
    assert rows == [], "swapped coordinates must not accidentally match"


async def test_attribution_data_is_present(engine):
    """The licence requires naming the source and the vintage wherever shown."""
    async with engine.connect() as conn:
        missing = (
            await conn.execute(
                text("SELECT count(*) FROM protected_areas WHERE dataset_vintage IS NULL")
            )
        ).scalar_one()
    assert missing == 0, f"{missing} rows carry no dataset vintage to attribute"


async def test_the_full_import_is_there(dataset):
    """A property of the IMPORT, so it is only measurable where the import ran.

    3.796 rows was the full MITECO import when it was measured; the eight-feature
    sample seeded on a fresh database cannot stand in for that, and pretending it
    does would turn this into a test of the fixture's length.
    """
    engine, which = dataset
    if which == SEEDED:
        pytest.skip(
            "protected_areas held nothing, so this run seeded the eight-feature recorded "
            "sample: the row count belongs to the full MITECO import, which only exists "
            "where `import_protected_areas` ran"
        )
    async with engine.connect() as conn:
        total = (await conn.execute(text("SELECT count(*) FROM protected_areas"))).scalar_one()
    assert total > 3000, f"expected the full MITECO import, found {total} rows"
