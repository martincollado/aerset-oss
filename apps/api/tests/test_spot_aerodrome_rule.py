# SPDX-License-Identifier: AGPL-3.0-or-later
"""The 8 km aerodrome rule, and the `gather` that could switch it off in silence.

Wave 84, lane a. Lane 83c fixed the same shape on
`routes/public_regulation.py`'s requirements route and left the finding that
`community/classification.py` still ran `_protected` and `_nearest_aerodrome`
side by side on ONE `AsyncSession`.

## What was measured on 2026-09-14, against the local stack

Two different behaviours, and only one of them is a bug — which is why the
finding had to be measured before it was repaired:

  - **On a session that already holds a connection the `gather` works.**
    SQLAlchemy's asyncpg dialect serialises statements behind an
    `_execute_mutex`, so the second query queues rather than failing: a gathered
    `pg_sleep(0.5)` plus a trivial `SELECT` took 0,514 s wall and the trivial one
    reported 0,514 s of its own. The concurrency was never real. The local
    database shows the consequence in the other direction too: the spot
    `audit79a-borrado-medido`, classified on 2026-09-12 at 3,08 km from LEXJ, is
    stored `restringido` **with** the reason «Aeródromo a 3.1 km», so the rule
    has in fact been biting through the API.
  - **On a session that does not hold one yet it fails, and silently.**
    `InvalidRequestError: This session is provisioning a new connection;
    concurrent operations are not permitted` — caught by `_nearest_aerodrome`'s
    own `except Exception`, which returns `(None, False)`. `classify` then
    received `nearest_aerodrome_km=None`, indistinguishable from «nothing within
    40 km», and produced **`libre` with `complete=True`** for a point 3,3 km from
    an aerodrome. The session survives, so nothing anywhere goes red.

## Why the cold session is not a laboratory condition

`classify_point` warms the session through `_terrain_elevation`, which writes a
`usage_events` row — **except when Open-Meteo's cap is exceeded**, where issue #88
decided that the terrain figure DEGRADES: the brake raises before `record_usage`
is reached, `_terrain_elevation` answers `None`, and on `GET /spots/classify`
nothing else has touched the session yet. The path built to degrade gently is the
one that turned the rule off. That is exactly the state these tests set up, by
doubling `_terrain_elevation` to `None`.

## And the stored verdict passed 0086

The three proof marks of migration 0086 describe the OTHER two lookups, so the
hollow `libre` above carries `covered`, `zones_available` and
`protected_available` all `true`: it is **proven**, it is stored, it is served
verbatim as a green pin, and #195 means nothing ever re-checks it. That is the
whole reason this is a fix in `classify` and not only in the `gather`.

Without a database it skips. It never passes in silence.
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.community import classification as module
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.spots import (
    AERODROME_RESTRICTED_KM,
    Difficulty,
    classify,
    verdict_is_proven,
)

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)
APP_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

#: Sanabria: measured to have ZERO protected areas over it and no real aerodrome
#: inside 15,9 km, so the probe below is unambiguously the nearest one and the
#: verdict before the fix is `libre` rather than `sencillo`.
SANABRIA = (42.10, -6.72)

#: 3,30 km east of that point (measured with the same great-circle expression
#: `_nearest_aerodrome` uses), i.e. inside `AERODROME_RESTRICTED_KM` and far
#: enough from it that a rounding change cannot move it across the line.
PROBE_AERODROME = (42.10, -6.68)

CONSTRAINT = "ck_spots_permissive_verdict_proven"


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def probe(owner):
    """An aerodrome this test owns, 3,3 km from a point with nothing else over it.

    A row in `aerodromes` and not a double: what is under test is a query on that
    table run through a real `AsyncSession`, and a double would remove the only
    thing that can go wrong.
    """
    sfx = uuid.uuid4().hex[:10]
    d = {"source_id": f"probe-84a-{sfx}", "icao": "XX84", "name": f"Probe 84a {sfx}"}
    async with owner.begin() as c:
        await c.execute(
            text(
                """
                INSERT INTO aerodromes (source_id, icao, name, kind, lat, lon, source)
                VALUES (:sid, :icao, :name, 'AD', :lat, :lon, 'probe-84a')
                """
            ),
            {
                "sid": d["source_id"],
                "icao": d["icao"],
                "name": d["name"],
                "lat": PROBE_AERODROME[0],
                "lon": PROBE_AERODROME[1],
            },
        )
    yield d
    async with owner.begin() as c:
        await c.execute(
            text("DELETE FROM aerodromes WHERE source_id = :sid"), {"sid": d["source_id"]}
        )


@pytest_asyncio.fixture
async def app_sessions(owner):
    """A factory for sessions as the APPLICATION role, the one production uses.

    Each session comes out COLD — no connection checked out — which is what the
    route's `DbSession` looks like on `GET /spots/classify`.
    """
    engine = build_engine(APP_URL)
    yield build_session_factory(engine)
    await engine.dispose()


@pytest.fixture
def no_third_parties(monkeypatch):
    """The three outbound calls doubled, and each for a stated reason.

    - `_country` because there may be no `GOOGLE_GEOCODING_API_KEY` here, and
      without a country the verdict would be `sin_cobertura` and the aerodrome
      rule would never be reached.
    - `_zones` because what is under test is our own table, not ENAIRE's mood; an
      empty zone list is also the honest shape of «outside any CTR polygon»,
      which is the case the 8 km rule exists for.
    - `_terrain_elevation` to `None` **without touching the session**, which is
      not a convenience: it is literally what happens when Open-Meteo's cap is
      exceeded (#88), and it is what leaves the session cold.
    """

    async def country(client, lat, lon):
        return "ES"

    async def zones(client, lat, lon, terrain_m):
        return []

    async def terrain(client, lat, lon, *, session, tenant_id):
        return None

    monkeypatch.setattr(module, "_country", country)
    monkeypatch.setattr(module, "_zones", zones)
    monkeypatch.setattr(module, "_terrain_elevation", terrain)


# ────────────────────────────────────────────── the rule bites, end to end ──


async def test_a_point_within_8_km_of_an_aerodrome_is_restricted(
    probe, app_sessions, no_third_parties
):
    """The regression. Outside every CTR polygon, 3,3 km from an aerodrome.

    Before the fix this returned `libre`: the aerodrome query lost the race
    inside the `gather` and `classify` was told nothing about it.
    """
    async with app_sessions() as session:
        result = await module.classify_point(
            session, *SANABRIA, tenant_id="probe-84a", environment=None
        )

    assert result.difficulty == Difficulty.RESTRINGIDO.value, (
        f"A point 3,3 km from an aerodrome came out `{result.difficulty}`. The 8 km "
        "rule did not run — see this file's header for the two ways that happens."
    )
    assert any("Aeródromo a 3" in r for r in result.verdict.reasons), result.verdict.reasons
    assert result.detail["aerodromes_available"] is True
    assert result.detail["nearest_aerodrome"]["icao"] == probe["icao"]
    assert result.verdict.complete is True


async def test_the_detail_records_that_the_aerodromes_were_checked(
    probe, app_sessions, no_third_parties
):
    """`aerodromes_available` is the mark, and it was ALREADY being written.

    It is not a new key: `classify_point` has stored it since the classifier
    existed. What was missing is that anybody read it — `classify` now does, which
    is why a failed lookup can no longer pass for «no aerodrome nearby»."""
    async with app_sessions() as session:
        result = await module.classify_point(session, *SANABRIA, tenant_id="probe-84a")
    assert set(result.detail) >= {
        "covered",
        "zones_available",
        "protected_available",
        "aerodromes_available",
        "nearest_aerodrome",
    }


# ───────────────────────────────────── the shape that lost it, reproduced ──


async def test_the_gather_over_ONE_session_is_what_lost_the_aerodrome(probe, app_sessions):
    """The probe, and it is the measurement rather than an argument.

    This is the composition `classify_point` shipped with until wave 84, written
    out here so the fix cannot become vacuous: if somebody puts the two queries
    back side by side, the test above goes red and this one explains why.

    If a future SQLAlchemy serialises a COLD session too, this stops holding —
    and then the right move is to DELETE this test, not to weaken it: the `gather`
    bought no concurrency in the first place (0,514 s, header), so the sequential
    shape stays correct either way.
    """
    async with app_sessions() as session:
        zones, protected, aerodrome_result = await asyncio.gather(
            asyncio.sleep(0, result=[]),
            module._protected(session, *SANABRIA),
            module._nearest_aerodrome(session, *SANABRIA),
        )
    aerodrome, aerodrome_ok = aerodrome_result

    assert protected == [], "The race went the other way; the measurement below is about the loser."
    assert aerodrome is None and aerodrome_ok is False, (
        "The concurrent query survived. Then the cold-session failure measured on "
        "2026-09-14 no longer reproduces — read this test's docstring before "
        "touching anything."
    )

    # And this is the verdict that reached the database: `classify` was told
    # nothing at all about the failure, because the old call site collapsed «did
    # not run» and «nothing within 40 km» into the same `None`.
    old = classify(
        airspace_available=True,
        zones=zones,
        protected_available=protected is not None,
        protected_areas=protected or [],
        nearest_aerodrome_km=None,
        aerodromes_available=True,
        covered=True,
    )
    assert old.difficulty is Difficulty.LIBRE
    assert old.complete is True
    assert verdict_is_proven(
        {"covered": True, "zones_available": True, "protected_available": True}
    ), (
        "And it was PROVEN under migration 0086 — the three marks describe the "
        "other two lookups — so it was stored, served verbatim as a green pin, and "
        "never re-checked (#195). That is why the fix is in `classify` too."
    )


async def test_the_two_queries_in_sequence_both_answer_on_a_cold_session(probe, app_sessions):
    """The other half: sequential, on the same cold session, nothing is lost.

    Two round trips to our own Postgres, which is what the `gather` was supposedly
    saving.
    """
    async with app_sessions() as session:
        protected = await module._protected(session, *SANABRIA)
        aerodrome, aerodrome_ok = await module._nearest_aerodrome(session, *SANABRIA)
    assert protected == []
    assert aerodrome_ok is True
    assert aerodrome is not None and aerodrome["icao"] == probe["icao"]
    assert aerodrome["distance_km"] < AERODROME_RESTRICTED_KM


# ──────────────────────────── what a fourth proof mark would cost, measured ──


async def test_the_0086_CHECK_names_THREE_KEYS_and_ignores_the_rest(owner):
    """Measured, because the question was whether a fourth mark could be added.

    `ck_spots_permissive_verdict_proven` is not a jsonpath over the whole object:
    it extracts three named keys with `->` and compares each to `'true'::jsonb`.
    So a `classification` carrying extra keys — which every real one does, and
    which a future `aerodromes_checked` would be — passes untouched.

    **No fourth mark was added in wave 84**, and the reason is a count rather than
    a preference: ZERO stored spots in local carry a permissive verdict within
    8 km of an aerodrome (`python -m aerset_api.scripts.spots_near_aerodromes`),
    so degrading permissive rows at serve time would relabel rows that are not
    wrong. This test keeps the measurement that the option is open.
    """
    user = f"probe-84a-{uuid.uuid4().hex[:8]}"
    slug = f"probe-84a-{uuid.uuid4().hex[:8]}"
    detail = {
        "covered": True,
        "zones_available": True,
        "protected_available": True,
        # The extra keys: one this product writes today, one it does not write at
        # all. Neither is named by the constraint.
        "aerodromes_available": True,
        "una_clave_que_el_CHECK_no_nombra": "hola",
        "reasons": [],
        "complete": True,
    }
    async with owner.begin() as c:
        await c.execute(
            text('INSERT INTO "user"(id,name,email) VALUES (:u,:u,:e)'),
            {"u": user, "e": f"{user}@ejemplo.test"},
        )
    try:
        async with owner.begin() as c:
            await c.execute(
                text(
                    """
                    INSERT INTO spots (slug, name, lat, lon, created_by, status,
                                       difficulty, classified_at, classification)
                    VALUES (:s, 'Probe 84a', 42.0, -4.0, :u, 'published', 'libre',
                            now(), CAST(:c AS jsonb))
                    """
                ),
                {"s": slug, "u": user, "c": json.dumps(detail)},
            )
        async with owner.begin() as c:
            stored = (
                await c.execute(text("SELECT difficulty FROM spots WHERE slug = :s"), {"s": slug})
            ).scalar_one()
        assert stored == "libre"
        # And the belt is still there: the same row without the three marks bounces.
        with pytest.raises(Exception) as failure:
            async with owner.begin() as c:
                await c.execute(
                    text(
                        "INSERT INTO spots (slug, name, lat, lon, created_by, status, "
                        "difficulty, classification) VALUES (:s, 'Probe 84a', 42.0, "
                        "-4.0, :u, 'published', 'libre', '{}'::jsonb)"
                    ),
                    {"s": f"{slug}-hollow", "u": user},
                )
        assert CONSTRAINT in str(failure.value)
    finally:
        async with owner.begin() as c:
            await c.execute(text("DELETE FROM spots WHERE created_by = :u"), {"u": user})
            await c.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": user})
