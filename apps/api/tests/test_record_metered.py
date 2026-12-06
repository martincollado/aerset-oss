# SPDX-License-Identifier: AGPL-3.0-or-later
"""`record_metered`: a row priced PER CALL, frozen, rounded up — the path that did not exist.

Wave 91, lane B. Measured on 2026-09-17 before building it: `record_usage` prices
a row only when BOTH `usage` and `model` are given (`price_for(model)` over
tokens); the per-call kinds that existed — `map_load`, `weather_forecast`,
`terrain_elevation` — are written UNPRICED on purpose (`NO_COST_ON_THE_ROW`); and
`METERED_PRICES` was read only when sizing a plan. There was no path that put a
price on a row per call, and the geocoding the assistant buys from Google
(`GEOCODE_LOOKUP`, dossier §5.3) needs exactly one. This pins the five things that
function has to do and the two it must not.

The half that touches the database runs as `aerset_app` with the tenant context
set, the way the product writes the row. It skips — never silently passes — when
the local stack is not there.
"""

from __future__ import annotations

import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.tenancy import AGENT_QUERY, GEOCODE_LOOKUP, monthly_usage, record_metered
from aerset_domain.costs import (
    METERED_PRICES,
    NANO,
    NO_COST_ON_THE_ROW,
    PRICES_REVIEWED_AT,
    USAGE_KIND_LABELS,
    USD_TO_EUR,
    MeteredPrice,
)
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

GEOCODING = METERED_PRICES["google_geocoding"]

#: One Google Geocoding call at the first tier: 0,0046 € → 4.600.000 nanoeuros.
ONE_CALL_NANOEUROS = 4_600_000


# ---------------------------------------------------------------------------
# 1 · The kind itself, without a database
# ---------------------------------------------------------------------------


def test_the_kind_has_a_label_and_the_row_is_expected_to_carry_a_price() -> None:
    """Two lists, two opposite statements, both required.

    A label, or `/analitica` prints a database slug where somebody is deciding
    whether a feature pays for itself. And NOT in `NO_COST_ON_THE_ROW`: that list
    names the kinds where an empty `cost_nanoeuros` is expected — here it would
    be missing data, because the row is priced.
    """
    assert GEOCODE_LOOKUP in USAGE_KIND_LABELS
    assert GEOCODE_LOOKUP not in NO_COST_ON_THE_ROW


def test_the_tariff_it_is_priced_from_is_the_geocoding_one() -> None:
    """The price is `METERED_PRICES["google_geocoding"]`, per call, with a free
    allowance written and not subtracted (it is per account, see the docstring)."""
    assert GEOCODING.unit == "geocodificación"
    assert GEOCODING.free_per_month == 10_000
    assert GEOCODING.eur_per_unit * NANO == pytest.approx(ONE_CALL_NANOEUROS)


# ---------------------------------------------------------------------------
# 2 · The row, through the app role
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def tenant():
    """A PRO tenant — the plan with an assistant cap — deleted at the end."""
    tid = f"t-metered-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'PRO')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield tid
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
    await engine.dispose()


@pytest_asyncio.fixture
async def session_factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


async def _bind(session, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def _rows(session, tenant_id: str, kind: str) -> list[dict]:
    result = await session.execute(
        text(
            "SELECT kind, model, input_tokens, output_tokens, reasoning_tokens, "
            "cost_nanoeuros, unit_prices, ref_id "
            "FROM usage_events WHERE tenant_id = :t AND kind = :k ORDER BY created_at, id"
        ),
        {"t": tenant_id, "k": kind},
    )
    return [dict(r) for r in result.mappings().all()]


@pytest.mark.asyncio
async def test_one_call_is_one_row_priced_and_frozen(tenant, session_factory) -> None:
    """The row of a single paid geocoding, field by field.

    No model and no tokens — it is not a model call — and the tariff FROZEN
    beside the cost with the five keys the docstring names, so the day Google
    reprices the history still says what this call cost at the time.
    """
    async with session_factory() as session, session.begin():
        await _bind(session, tenant)
        await record_metered(session, tenant, GEOCODE_LOOKUP, price=GEOCODING)
    async with session_factory() as session:
        await _bind(session, tenant)
        rows = await _rows(session, tenant, GEOCODE_LOOKUP)
    assert len(rows) == 1
    row = rows[0]
    assert row["cost_nanoeuros"] == ONE_CALL_NANOEUROS
    assert row["model"] is None
    assert row["input_tokens"] is None and row["output_tokens"] is None
    assert row["reasoning_tokens"] is None
    assert row["ref_id"] is None
    assert row["unit_prices"] == {
        "eur_per_unit": GEOCODING.eur_per_unit,
        "unit": GEOCODING.unit,
        "free_per_month": GEOCODING.free_per_month,
        "usd_to_eur": USD_TO_EUR,
        "reviewed_at": PRICES_REVIEWED_AT,
    }


@pytest.mark.asyncio
async def test_units_multiply_and_the_rounding_is_UP_never_down(tenant, session_factory) -> None:
    """The rule of `costs.cost_nanoeuros`, applied per unit.

    Three prices chosen so each lands on a different side of an integer: one
    that is exact (must NOT be bumped), one just above (bumped to the next
    nanoeuro), one at a half (bumped, not rounded to nearest-even). And `units`
    multiplies before the rounding, so three calls at a price that is exact per
    call stay exact.
    """
    exact = MeteredPrice(0.001, "unidad", "https://ejemplo.test")  # 1.000.000 exactly
    just_above = MeteredPrice(1.0000000001 / NANO, "unidad", "https://ejemplo.test")  # 1,0…1 → 2
    a_half = MeteredPrice(1.5 / NANO, "unidad", "https://ejemplo.test")  # 1,5 → 2
    async with session_factory() as session, session.begin():
        await _bind(session, tenant)
        await record_metered(session, tenant, "metered_probe_exact", price=exact)
        await record_metered(session, tenant, "metered_probe_above", price=just_above)
        await record_metered(session, tenant, "metered_probe_half", price=a_half)
        await record_metered(session, tenant, "metered_probe_units", price=exact, units=3)
        await record_metered(session, tenant, "metered_probe_zero", price=exact, units=0)
    async with session_factory() as session:
        await _bind(session, tenant)
        got = {
            kind: (await _rows(session, tenant, kind))[0]["cost_nanoeuros"]
            for kind in (
                "metered_probe_exact",
                "metered_probe_above",
                "metered_probe_half",
                "metered_probe_units",
                "metered_probe_zero",
            )
        }
    assert got["metered_probe_exact"] == 1_000_000, "an exact amount was bumped"
    assert got["metered_probe_above"] == 2, "a fraction of a nanoeuro was rounded DOWN"
    assert got["metered_probe_half"] == 2, "a half was rounded to even instead of up"
    assert got["metered_probe_units"] == 3_000_000
    assert got["metered_probe_zero"] == 0, "zero units is a counted call that cost nothing"


@pytest.mark.asyncio
async def test_negative_units_are_refused(tenant, session_factory) -> None:
    """A refund is not a usage row. The append-only table has no shape for it."""
    async with session_factory() as session, session.begin():
        await _bind(session, tenant)
        with pytest.raises(ValueError):
            await record_metered(session, tenant, GEOCODE_LOOKUP, price=GEOCODING, units=-1)


@pytest.mark.asyncio
async def test_the_ref_id_travels_when_given(tenant, session_factory) -> None:
    ref = uuid.uuid4()
    async with session_factory() as session, session.begin():
        await _bind(session, tenant)
        await record_metered(session, tenant, GEOCODE_LOOKUP, price=GEOCODING, ref_id=ref)
    async with session_factory() as session:
        await _bind(session, tenant)
        rows = await _rows(session, tenant, GEOCODE_LOOKUP)
    assert rows[0]["ref_id"] == ref


@pytest.mark.asyncio
async def test_it_does_NOT_count_against_the_assistants_cap(tenant, session_factory) -> None:
    """`monthly_usage` filters on `AGENT_QUERY`; a geocoding is cost, not quota.

    Docking a plan's queries for a decision of the model's — resolving a place
    twice because the name was ambiguous — would be charging the tenant for
    something ours, the rule `AGENT_EMBEDDING` already carries.
    """
    from datetime import UTC, datetime

    async with session_factory() as session, session.begin():
        await _bind(session, tenant)
        for _ in range(3):
            await record_metered(session, tenant, GEOCODE_LOOKUP, price=GEOCODING)
    async with session_factory() as session:
        await _bind(session, tenant)
        counted = await monthly_usage(session, tenant, AGENT_QUERY, datetime.now(UTC))
        geocoded = await monthly_usage(session, tenant, GEOCODE_LOOKUP, datetime.now(UTC))
    assert counted == 0
    assert geocoded == 3
