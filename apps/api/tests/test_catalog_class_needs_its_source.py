# SPDX-License-Identifier: AGPL-3.0-or-later
"""A catalogue class with no source behind it, and the units that leaned on it.

Migration **0091**, the sequel to #232 with #134's rule applied to the column 0090
had just redefined: `equipment_models.eas_class` is «the class certification that
exists for this model's CURRENT production, **according to this row's own
`source_url`**», so a row may only carry what its own page says. Four rows carried
one their page does not publish anywhere.

`test_catalog_sources.py` pins the DATA — the list in `seed.py`, read without
bringing Postgres up. This file pins what each ENVIRONMENT actually holds, which
is the other half and the one 0091 writes: a row already in the database is not
touched by `seed.py`, which only ever creates what is missing.

## The two assertions, and why the second is the interesting one

Clearing the catalogue's class leaves a claim in `equipment` stale rather than
wrong: a unit stored as `specs_source = 'CATALOG'` that asserts a class its
catalogue row no longer publishes. `resolve_specs_source` compares the two
normalised classes and would answer `USER`, so what is stored stops deriving from
what is there. It cannot break the 0090 `CHECK` — that constraint reads three
columns of `equipment` and never names `equipment_models` — so nothing would have
failed; the row would simply keep printing «verified by us» about a class we no
longer publish.

**It is read with the platform switch ON**, because `equipment` is `FORCE` and
this connection is the owner: with the switch off the query answers zero rows and
no error, which is the exact failure the assertion exists to catch. And the query
is PROVED to bite before it is trusted — `test_the_query_finds_a_stale_claim_when_there_is_one`
builds one on purpose and requires it to be found. A catalogue walk that finds
nothing is green for ever and measures nothing (the vacuity of #196).

Requires the local stack: `docker compose up -d postgres` and `alembic upgrade head`.
"""

from __future__ import annotations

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

pytestmark = pytest.mark.asyncio

#: The four rows, with the class each one used to carry. Same list as the
#: migration's, on purpose: two copies of a decision that disagree is how one of
#: them stops being enforced.
CLEARED = (
    ("DJI", "Mavic 3", "C1"),
    ("DJI", "Mavic 3 Cine", "C1"),
    ("Autel", "EVO Nano+", "C0"),
    ("Autel", "EVO Lite+", "C1"),
)

#: The negation of the line in `resolve_specs_source` that compares the two
#: normalised classes: a unit announcing itself as verified by us while claiming a
#: class its catalogue row does not publish.
_STALE = """
    SELECT e.id, e.brand, e.model, e.eas_class
      FROM equipment e
      JOIN equipment_models m ON m.id = e.catalog_model_id
     WHERE e.specs_source = 'CATALOG'
       AND upper(coalesce(nullif(btrim(e.eas_class), ''), 'LEGACY')) <> 'LEGACY'
       AND NOT (upper(coalesce(nullif(btrim(m.eas_class), ''), 'LEGACY')) <> 'LEGACY')
"""


@pytest_asyncio.fixture
async def admin():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not reachable: {exc}")
    yield engine
    await engine.dispose()


@pytest.mark.parametrize("row", CLEARED, ids=lambda r: f"{r[0]} {r[1]}")
async def test_the_row_holds_no_class_in_this_environment(admin, row):
    """What 0091 wrote, checked where it was written.

    `seed.py` never updates a row that already exists, so changing the list there
    reaches a fresh database and nothing else. This is the assertion that covers
    the environments that were already running.
    """
    brand, model, carried = row
    async with admin.connect() as conn:
        found = (
            await conn.execute(
                text("SELECT eas_class FROM equipment_models WHERE brand = :b AND model = :m"),
                {"b": brand, "m": model},
            )
        ).first()
    assert found is not None, f"{brand} {model} is not in this catalogue at all"
    assert found[0] is None, (
        f"{brand} {model} carries {found[0]!r} again, and its own source publishes no "
        f"class (it used to say {carried}). Migration 0091 cleared it; putting it back "
        "means opening that page and reading it."
    )


async def test_no_unit_claims_a_catalogue_class_the_catalogue_no_longer_publishes(admin):
    """The stale claim 0091 repaired, and the reason the switch is turned on.

    `equipment` is `FORCE` and this connection is the owner, so without
    `app_platform_read()` the query below answers zero rows with no error — and a
    zero that means «RLS hid everything» reads exactly like a zero that means
    «there is nothing wrong».
    """
    async with admin.begin() as conn:
        await conn.execute(text("SELECT set_config('app.platform', 'on', true)"))
        stale = (await conn.execute(text(_STALE))).all()
    assert not stale, (
        "units still announcing themselves as verified by us over a class their "
        f"catalogue row no longer publishes: {[(r.brand, r.model, r.eas_class) for r in stale]}. "
        "See migration 0091."
    )


async def test_the_query_finds_a_stale_claim_when_there_is_one(admin):
    """The probe, without which the test above is green for ever and measures nothing.

    A catalogue model that publishes NO class plus a unit claiming one and stored
    as `CATALOG` is precisely the state 0091 removes. It is built and rolled back,
    so nothing is left behind — and the confirmation date is set because the 0090
    `CHECK` refuses that pair without it, which is also what proves the two
    constraints are about different things.
    """
    suffix = uuid.uuid4().hex[:8]
    org = f"org-cls-{suffix}"
    conn = await admin.connect()
    transaction = await conn.begin()
    try:
        await conn.execute(text("SELECT set_config('app.platform', 'on', true)"))
        await conn.execute(
            text(
                'INSERT INTO organization (id, name, slug, "createdAt") VALUES (:i, :i, :i, now())'
            ),
            {"i": org},
        )
        await conn.execute(text("INSERT INTO tenant_settings (tenant_id) VALUES (:i)"), {"i": org})
        model_id = (
            await conn.execute(
                text(
                    "INSERT INTO equipment_models (brand, model, category, weight_g, eas_class) "
                    "VALUES (:b, :m, 'DRONE_STAB', 249, NULL) RETURNING id"
                ),
                {"b": "LOWLEVEL Probe", "m": f"Unsourced {suffix}"},
            )
        ).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO equipment "
                "(id, tenant_id, category, brand, model, weight_g, status, eas_class, "
                " catalog_model_id, specs_source, class_label_confirmed_at) "
                "VALUES (uuidv7(), :org, 'DRONE_STAB', :b, :m, 249, 'ACTIVE', 'C0', "
                " :model_id, 'CATALOG', now())"
            ),
            {"org": org, "b": "LOWLEVEL Probe", "m": f"Unsourced {suffix}", "model_id": model_id},
        )
        found = (await conn.execute(text(_STALE))).all()
        assert len(found) == 1, (
            "the walk did not see a stale claim built on purpose, so a zero from it "
            "says nothing about the catalogue"
        )
        assert found[0].model == f"Unsourced {suffix}"
    finally:
        await transaction.rollback()
        await conn.close()
