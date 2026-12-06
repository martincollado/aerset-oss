# SPDX-License-Identifier: AGPL-3.0-or-later
"""The planetary Kp index rides inside `/geo/weather` (issue #240).

Three properties are pinned here and each one is a trap the issue named, not a
smoke test of a field being present:

1. **The value is served with its provenance**, like the other three sources
   this router carries — and it says of itself that it is PLANETARY, inside a
   response whose every other figure is about one coordinate.
2. **The cache is not multiplied by tenant.** Kp is one global number that moves
   every three hours; a per-tenant cache — which is what the code beside it does
   for the forecast, for reasons that do not apply here — would turn a free
   datum into a hammering of a public service. Two tenants, one call.
3. **A NOAA failure neither breaks the forecast nor invents a number.** The wind
   still arrives, and the Kp comes back `available: false` with `kp: null`.
   Never zero: zero is the quietest reading the scale has.

And a fourth that is about what is NOT built: no verdict is published over the
Kp. It is not an input of `flight_conditions.assess`, so it can appear in no
`concerns` list and change no `worst`.

Needs the local stack (database, port 5433). It is skipped —never silently
passed— when it is not there. No test here touches the network: the transport is
substituted for both providers and COUNTS what goes out, which is what the
single-call assertion is made against.
"""

from __future__ import annotations

import os
import uuid
from datetime import date, timedelta

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_domain.enums import MemberRole
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

TODAY = date.today()
DATES = [(TODAY + timedelta(days=i)).isoformat() for i in range(16)]

#: The two hosts the route talks to. They are counted apart because the whole
#: point of the cache test is that our traffic to one of them does NOT scale
#: with our traffic to the other.
FORECAST_HOST = "api.open-meteo.com"
KP_HOST = "services.swpc.noaa.gov"

#: Kept BEFORE anything replaces it, for the same reason `test_meteo_usage.py`
#: keeps it: the route is exercised on the SAME event loop as the database
#: session, so the ASGI client has to be the real class while the doubles stand
#: in for what the route uses.
_RealClient = httpx2.AsyncClient


def _forecast(days: int = 3) -> dict:
    dates = DATES[:days]
    return {
        "daily": {
            "time": dates,
            "weather_code": [1] * len(dates),
            "temperature_2m_min": [12.0] * len(dates),
            "temperature_2m_max": [24.0] * len(dates),
            "precipitation_sum": [0.0] * len(dates),
            "precipitation_probability_max": [10] * len(dates),
            "wind_speed_10m_max": [5.0] * len(dates),
            "wind_gusts_10m_max": [11.0] * len(dates),
            "sunrise": [f"{d}T07:10" for d in dates],
            "sunset": [f"{d}T21:30" for d in dates],
        },
        "hourly": {
            "time": [f"{d}T{h:02d}:00" for d in dates for h in (9, 12, 18)],
            "wind_speed_10m": [5.0] * (len(dates) * 3),
            "wind_gusts_10m": [11.0] * (len(dates) * 3),
            "precipitation_probability": [10] * (len(dates) * 3),
            "visibility": [9000.0] * (len(dates) * 3),
            "temperature_2m": [21.0] * (len(dates) * 3),
        },
    }


#: A real answer of the NOAA product, trimmed and reordered. Reordered on
#: purpose: the newest record is NOT last, so a reader that took `[-1]` instead
#: of the maximum by timestamp would publish a six-hour-old figure here.
KP_SERIES = [
    {"time_tag": "2026-09-08T00:00:00", "Kp": 2.0, "a_running": 7, "station_count": 8},
    {"time_tag": "2026-09-08T06:00:00", "Kp": 6.0, "a_running": 48, "station_count": 8},
    {"time_tag": "2026-09-08T03:00:00", "Kp": 4.0, "a_running": 27, "station_count": 8},
]


class Outgoing:
    """Every GET that leaves the process, with its URL.

    The counter of record: the assertions below compare against the calls this
    saw, not against what the test believes ought to have happened.
    """

    def __init__(self, *, kp_breaks: bool = False) -> None:
        self.urls: list[str] = []
        self.kp_breaks = kp_breaks

    def calls_to(self, host: str) -> list[str]:
        return [u for u in self.urls if host in u]

    def client(self):
        counter = self

        class _Response:
            def __init__(self, body) -> None:
                self._body = body

            def raise_for_status(self) -> None:
                return None

            def json(self):
                return self._body

        class _Client:
            def __init__(self, *a, **k) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, params=None):
                counter.urls.append(str(url))
                if KP_HOST in str(url):
                    if counter.kp_breaks:
                        raise RuntimeError("NOAA no contesta")
                    return _Response(KP_SERIES)
                if "elevation" in str(url):
                    return _Response({"elevation": [30.0]})
                if "forecast" in str(url):
                    return _Response(_forecast())
                return _Response({"features": []})

        return _Client


@pytest_asyncio.fixture
async def tenants():
    """TWO tenants, on two different plans, deleted at the end.

    Two because the property under test is about what happens ACROSS tenants,
    and different plans because the forecast is tiered per plan — if the Kp were
    ever tangled up with `_por_plan` this is where it would show.
    """
    ids = [f"t-kp-{uuid.uuid4().hex[:8]}" for _ in range(2)]
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            for tid, plan in zip(ids, ("FREE", "PRO"), strict=True):
                await conn.execute(
                    text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'),
                    {"id": tid},
                )
                await conn.execute(
                    text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,:p)"),
                    {"t": tid, "p": plan},
                )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield ids
    async with engine.begin() as conn:
        for tid in ids:
            await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
            # The rate-limit buckets `_open_meteo` leaves behind. Nobody sweeps
            # that table — same reason as in `test_meteo_usage.py`.
            await conn.execute(
                text("DELETE FROM rate_limit WHERE bucket LIKE 'meteo:%' || :id"), {"id": tid}
            )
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


@pytest_asyncio.fixture(autouse=True)
def _cold_cache():
    """The Kp cache is a module GLOBAL, so it outlives a test unless it is told
    not to. Cleared on both sides: a reading left here would make the next test
    pass without a call, and one left behind would make somebody else's."""
    from aerset_api import geomagnetic

    geomagnetic.reset_cache()
    yield
    geomagnetic.reset_cache()


async def _ask(session, tenant_id: str, path: str, outgoing: Outgoing) -> dict:
    """One request to the real app, with the real database and no network."""
    from aerset_api import deps
    from aerset_api.auth import Principal, current_principal
    from aerset_api.main import app

    live_session = session
    # RLS reads the tenant from the connection, and this suite reuses ONE live
    # session across two tenants so that the calls of both can be counted
    # together. So the GUC moves with the principal instead of being set once by
    # a fixture — the tenant of the row and the tenant of the request are the
    # same tenant on every call, which is the property RLS is there to enforce.
    await live_session.execute(
        text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
    )

    async def _session():
        yield live_session

    async def _principal():
        return Principal("u-kp", "u@example.com", tenant_id, MemberRole.OWNER)

    app.dependency_overrides[deps.get_session] = _session
    app.dependency_overrides[current_principal] = _principal
    # Replaced on the `httpx2` MODULE, which is the one object both `routes/geo.py`
    # and `aerset_api/geomagnetic.py` reach through: patching one name here
    # covers both providers, which is what makes a single counter meaningful.
    previous = httpx2.AsyncClient
    httpx2.AsyncClient = outgoing.client()
    try:
        async with _RealClient(
            transport=httpx2.ASGITransport(app=app), base_url="http://pruebas"
        ) as client:
            return (await client.get(path)).json()
    finally:
        httpx2.AsyncClient = previous
        app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def session(session_factory, tenants):
    """The live session every request in a test shares.

    **It depends on `tenants` even though it does not use it**, and that is not
    an oversight: pytest tears fixtures down in reverse order of setup, so
    naming it here is what guarantees this transaction is rolled back BEFORE the
    fixture that deletes the organisations tries to. The other way round, the
    `DELETE` waits on a row lock this session is still holding and the suite
    hangs instead of failing — measured, on the first run of this file.
    """
    async with session_factory() as s:
        yield s
        await s.rollback()


WEATHER = "/v1/geo/weather?lat=43.46&lon=-3.80"


async def test_the_kp_is_served_with_its_provenance(session, tenants):
    """The number, the scale, the instant it was observed, and who says so."""
    outgoing = Outgoing()
    body = await _ask(session, tenants[0], WEATHER, outgoing)

    kp = body["planetary_kp"]
    assert kp["available"] is True
    # The NEWEST record of the series, which is not its last element.
    assert kp["kp"] == 6.0
    assert kp["scale"] == "G2"
    assert kp["observed_at"].startswith("2026-09-08T06:00:00")
    assert "NOAA" in kp["attribution"]
    assert kp["source_url"].startswith("https://services.swpc.noaa.gov/")


async def test_the_field_says_it_is_planetary_and_not_of_the_coordinate(session, tenants):
    """Trap 1. The envelope is about a point; this figure is about the planet,
    and it says so in the payload and not only in the name of the field."""
    outgoing = Outgoing()
    body = await _ask(session, tenants[0], WEATHER, outgoing)

    assert body["lat"] == 43.46 and body["lon"] == -3.80
    assert body["planetary_kp"]["scope"] == "planetary"
    # It carries no coordinate of its own, which is the other half of the same
    # statement: there is nothing here for a map layer to be drawn from.
    assert "lat" not in body["planetary_kp"]
    assert "lon" not in body["planetary_kp"]


async def test_the_cache_is_not_multiplied_by_tenant(session, tenants):
    """Trap 2. Two tenants, two forecasts, ONE call to NOAA."""
    outgoing = Outgoing()
    first = await _ask(session, tenants[0], WEATHER, outgoing)
    second = await _ask(session, tenants[1], "/v1/geo/weather?lat=40.41&lon=-3.70", outgoing)

    assert len(outgoing.calls_to(KP_HOST)) == 1
    # And the second tenant is served the cached reading rather than nothing:
    # a cache that only worked by not answering would also pass the count.
    assert first["planetary_kp"]["kp"] == second["planetary_kp"]["kp"] == 6.0
    # The forecast, which IS per coordinate, went out twice. Stated so that the
    # count above cannot be satisfied by the route simply not calling anybody.
    assert len(outgoing.calls_to(FORECAST_HOST)) == 2


async def test_a_noaa_failure_neither_breaks_the_forecast_nor_invents_a_number(session, tenants):
    """Trap 3 of the failure mode: `available: false`, and `kp` is null."""
    outgoing = Outgoing(kp_breaks=True)
    body = await _ask(session, tenants[0], WEATHER, outgoing)

    assert body["available"] is True
    assert len(body["days"]) > 0
    kp = body["planetary_kp"]
    assert kp["available"] is False
    assert kp["kp"] is None, "a broken lookup must never be served as a reading"
    assert kp["kp"] != 0, "zero is the quietest reading the scale has, not an absence"
    assert kp["scale"] is None
    assert kp["observed_at"] is None


async def test_no_verdict_is_published_over_the_kp(session, tenants):
    """The Kp is shown, never judged. It reaches no verdict of this product's.

    Read at the two places a verdict could leak from: the deterministic engine's
    inputs, and the concerns the route publishes for a window.
    """
    from aerset_domain import flight_conditions

    source = (
        __import__("pathlib").Path(flight_conditions.__file__).read_text(encoding="utf-8").lower()
    )
    assert "kp" not in source.replace("skip", ""), "the Kp is not an input of assess()"

    outgoing = Outgoing()
    body = await _ask(
        session, tenants[0], f"{WEATHER}&date={DATES[1]}&start=09:00&end=13:00", outgoing
    )
    concerns = body["window"]["concerns"]
    assert all("kp" not in c["factor"].lower() for c in concerns)
    assert all("geomagn" not in c["message"].lower() for c in concerns)
