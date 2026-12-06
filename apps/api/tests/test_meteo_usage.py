# SPDX-License-Identifier: AGPL-3.0-or-later
"""Calls to Open-Meteo are counted, and counted WHERE THEY ARE MADE (issue #191).

`usage_events` recorded `map_load`, `agent_query`, `agent_embedding`,
`storyboard` and `document_ocr`. The weather was not counted, and without that
number the independence forecast (#189), the licence negotiation (#182) and the
per-plan tiering (#98) rest on an invented figure: a provider's rate multiplied
by a volume nobody measures.

**What this file pins is a single property, and it is the one that decides
whether the counter is any use: what is counted are the calls TO THE PROVIDER,
not the requests to our API.** Open-Meteo bills its own, and the two counts are
not the same one by a factor that is not even constant:

  - `GET /v1/geo/airspace` is not a weather request and spends an Open-Meteo
    call all the same (the terrain elevation, Copernicus DEM through the same
    provider and under the same licence). A counter placed on the weather route
    would call it zero.
  - `GET /v1/geo/weather` with `date=` asks the provider for the COMPLETE
    16-day window even though the plan is only going to walk seven: the response
    does not allow what was asked for to be deduced.
  - A call that goes out and does not come back well has been spent all the
    same. The row does not hang off the response being served.

And the corollary for the future: the day there is a cache, **what is billable
will still be the outgoing call**. Counting above would make the cache look like
the saving it is instead of hiding it; counting below would not.

Needs the local stack (database). It is skipped —never silently passed— when it
is not there. No test here touches the network: the transport is substituted and
also COUNTS what goes out, which is what the rows are compared against.
"""

from __future__ import annotations

import os
import uuid
from datetime import date, timedelta

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.tenancy import TERRAIN_ELEVATION, WEATHER_FORECAST
from aerset_domain.costs import (
    METERED_PRICES,
    NO_COST_ON_THE_ROW,
    USAGE_KIND_LABELS,
    no_cost_reason,
    usage_kind_label,
)
from aerset_domain.enums import MemberRole, Plan
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

HOY = date.today()
DATES = [(HOY + timedelta(days=i)).isoformat() for i in range(16)]

#: The host that bills. What is counted is what goes out towards here, not what
#: comes in through our own door.
PROVEEDOR = "api.open-meteo.com"

#: Kept BEFORE anything replaces it. The route is exercised on the SAME event
#: loop as the database session —an async connection belongs to its loop and
#: `TestClient` starts another one on a separate thread—, so the test client is
#: this one, and the double only takes the place of the one `geo.py` uses.
_RealClient = httpx2.AsyncClient


def _forecast(days: int) -> dict:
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


class Salientes:
    """The counter of record: every GET that goes out, with its URL.

    It exists so that the rows are compared against the process's REAL calls and
    not against what this file believes ought to happen. If tomorrow somebody
    adds a second call to the provider inside one request, this counter goes up
    and the row comparison falls — which is exactly the warning that is wanted.
    """

    def __init__(self, forecast_days: int = 16, revienta: bool = False) -> None:
        self.urls: list[str] = []
        self.params: list[dict] = []
        self.forecast_days = forecast_days
        self.revienta = revienta

    @property
    def al_proveedor(self) -> list[str]:
        return [u for u in self.urls if PROVEEDOR in u]

    def client(self):
        contador = self

        class _Response:
            def __init__(self, body: dict) -> None:
                self._body = body

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return self._body

        class _Client:
            def __init__(self, *a, **k) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, params=None):
                contador.urls.append(str(url))
                contador.params.append(dict(params or {}))
                if PROVEEDOR in str(url) and contador.revienta:
                    # What a real network does when the provider does not answer.
                    raise RuntimeError("open-meteo no contesta")
                if "elevation" in str(url):
                    return _Response({"elevation": [30.0]})
                if "forecast" in str(url):
                    return _Response(_forecast(contador.forecast_days))
                # Everything else is ENAIRE: zones, NOTAM, frequencies, obstacles.
                return _Response({"features": []})

        return _Client


@pytest_asyncio.fixture
async def tenant():
    """A FREE tenant, deleted at the end.

    FREE on purpose: it is the plan that trims the response the MOST, so it is
    where the difference between «lo que se enseña» and «lo que se pidió» is
    greatest.
    """
    tid = f"t-meteo-{uuid.uuid4().hex[:8]}"
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
            )
            await conn.execute(
                text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield tid
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
        # And the rate-limit buckets (issue #88): ever since `_open_meteo` brakes
        # as well as counts, every test here leaves one row per tenant in
        # `rate_limit`, which **nobody sweeps**. Without this an afternoon of
        # `pytest` leaves hundreds of dead rows in the local database.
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


class Bench:
    """The real API, with the real database and with no network.

    The session is a single live one across requests, so the rows can be read
    afterwards with the same transaction that wrote them — and it is rolled back
    at the end, which is what leaves the local database as it was.
    """

    def __init__(self, session, tenant_id: str) -> None:
        self.session = session
        self.tenant_id = tenant_id

    async def pedir(self, path: str, outgoing: Salientes) -> dict:
        from aerset_api import deps
        from aerset_api.auth import Principal, current_principal
        from aerset_api.main import app
        from aerset_api.routes import geo

        live_session = self.session

        async def _session():
            yield live_session

        async def _principal():
            return Principal("u-meteo", "u@example.com", self.tenant_id, MemberRole.OWNER)

        app.dependency_overrides[deps.get_session] = _session
        app.dependency_overrides[current_principal] = _principal
        previous = geo.httpx2.AsyncClient
        geo.httpx2.AsyncClient = outgoing.client()
        try:
            async with _RealClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://pruebas"
            ) as client:
                return (await client.get(path)).json()
        finally:
            geo.httpx2.AsyncClient = previous
            app.dependency_overrides.clear()

    async def rows(self, kind: str | None = None) -> list[dict]:
        sql = (
            "SELECT kind, model, cost_nanoeuros, unit_prices, input_tokens "
            "FROM usage_events WHERE tenant_id = :t "
        )
        params: dict = {"t": self.tenant_id}
        if kind is not None:
            sql += "AND kind = :k "
            params["k"] = kind
        rows = await self.session.execute(text(sql + "ORDER BY created_at, id"), params)
        return [dict(r) for r in rows.mappings().all()]


@pytest_asyncio.fixture
async def bench(tenant, session_factory):
    async with session_factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        yield Bench(session, tenant)
        # The local database is left as it was found.
        await session.rollback()


class TestCallsToTheProviderAreCounted:
    """The heart of the issue. Every test here fails if somebody goes back to
    counting incoming requests."""

    async def test_an_airspace_request_spends_weather_without_being_weather(self, bench) -> None:
        """`/v1/geo/airspace` is not the weather route and pays a call all the same.

        It is the case that makes clearest why counting requests is no use:
        whoever instrumented «peticiones de previsión» would see ZERO here, and
        the provider would have served an elevation call — same host, same
        licence, and the one #182 has to be able to quantify.
        """
        outgoing = Salientes()
        body = await bench.pedir("/v1/geo/airspace?lat=43.47&lon=-3.79&height_m=100", outgoing)
        assert body["available"] is True

        assert [u for u in outgoing.al_proveedor if "elevation" in u], (
            "this route has to have called Open-Meteo"
        )
        assert len(await bench.rows(TERRAIN_ELEVATION)) == len(outgoing.al_proveedor)
        # And it has not invented a forecast nobody asked for.
        assert await bench.rows(WEATHER_FORECAST) == []

    async def test_the_row_does_not_deduce_what_was_asked_from_what_is_shown(self, bench) -> None:
        """A base plan sees seven days, and sixteen were asked of the provider.

        With `date=` set, the whole window is requested so that THAT day's
        verdict exists on all four plans (issue #98). The response, on the other
        hand, comes out trimmed — so a counter that read the response would
        undercount precisely on the cheap plans, which are the most numerous.
        The row is written where the call goes out and does not depend on that.
        """
        outgoing = Salientes()
        body = await bench.pedir(f"/v1/geo/weather?lat=43.47&lon=-3.79&date={DATES[12]}", outgoing)

        assert body["limited_by_plan"] is True
        assert len(body["days"]) < 16, "the base plan trims the forecast window"
        # What was asked of the provider: the whole window.
        (pedido,) = [
            p for u, p in zip(outgoing.urls, outgoing.params, strict=True) if "forecast" in u
        ]
        assert pedido["forecast_days"] == 16
        # One call, one row. Not one per day shown, not one per day requested.
        assert len(await bench.rows(WEATHER_FORECAST)) == 1

    async def test_a_call_that_blows_up_is_counted_all_the_same(self, bench) -> None:
        """`agent/retrieval.py`'s precedent: the call already went out.

        The request degrades to `available=false` —this route's fail-closed— and
        the row stays. Hanging the record off the response being served would
        leave uncounted precisely the calls of the days the provider is going
        badly, which are the ones one would want to be able to look at later.
        """
        outgoing = Salientes(revienta=True)
        body = await bench.pedir("/v1/geo/weather?lat=43.47&lon=-3.79", outgoing)

        assert body["available"] is False
        assert len(await bench.rows(WEATHER_FORECAST)) == 1

    async def test_the_rows_equal_the_outgoing_calls_of_a_whole_screen(self, bench) -> None:
        """The joined-up check: a shoot's weather screen.

        Two requests of ours, and what is asserted is not «dos» but that the
        rows are EXACTLY the calls that went out towards the provider, counted by
        the transport. If somebody adds a second call inside one of the two
        routes tomorrow, this test stays true and the figure goes up on its own —
        which is what has to happen.
        """
        outgoing = Salientes()
        await bench.pedir(f"/v1/geo/weather?lat=43.47&lon=-3.79&date={DATES[3]}", outgoing)
        await bench.pedir("/v1/geo/airspace?lat=43.47&lon=-3.79&height_m=100", outgoing)

        rows = await bench.rows()
        assert len(rows) == len(outgoing.al_proveedor)
        # Unordered: `created_at` is `now()`, that is, the instant of the
        # TRANSACTION, so two rows written in the same one are worth the same.
        # What matters here is that both are there, each with its `kind`.
        assert sorted(f["kind"] for f in rows) == sorted([WEATHER_FORECAST, TERRAIN_ELEVATION])
        # And the two calls went out to the SAME provider with two different
        # `kind`s: that is what allows them to be priced separately the day #182
        # brings a price, without reinterpreting the history.
        assert all(PROVEEDOR in u for u in outgoing.al_proveedor)


class TestHereCallsAreCountedNotEuros:
    async def test_the_row_goes_with_no_model_no_tokens_and_no_cost(self, bench) -> None:
        """Today's zero is a REAL RATE, not a missing datum.

        And that is why no zero is written into `cost_nanoeuros`: a priced zero
        would add into the totals as if it were money and the panel could not
        tell it apart from a measured cost. The gap travels with its reason
        written down, which is what separates it from a real gap.
        """
        await bench.pedir("/v1/geo/weather?lat=43.47&lon=-3.79", Salientes())
        (row,) = await bench.rows(WEATHER_FORECAST)
        assert row["model"] is None
        assert row["input_tokens"] is None
        assert row["cost_nanoeuros"] is None
        assert row["unit_prices"] is None


class TestWhatTheAnalyticsHasToKnow:
    """No database: these are properties of the domain."""

    def test_the_two_kinds_have_a_name_and_stay_separate(self) -> None:
        assert usage_kind_label(WEATHER_FORECAST) == USAGE_KIND_LABELS[WEATHER_FORECAST]
        assert usage_kind_label(TERRAIN_ELEVATION) == USAGE_KIND_LABELS[TERRAIN_ELEVATION]
        assert USAGE_KIND_LABELS[WEATHER_FORECAST] != USAGE_KIND_LABELS[TERRAIN_ELEVATION]

    def test_their_cost_gap_is_foreseen_and_says_why(self) -> None:
        """That they show up in `/analitica` without being painted in red, and
        without anybody inventing a cost for them."""
        for kind in (WEATHER_FORECAST, TERRAIN_ELEVATION):
            reason = no_cost_reason(kind)
            assert reason, f"{kind} with no reason written down would read as a genuine gap"
            assert "cero" in reason.lower(), reason
        assert NO_COST_ON_THE_ROW[WEATHER_FORECAST] != NO_COST_ON_THE_ROW[TERRAIN_ELEVATION]

    def test_open_meteo_still_has_NO_price(self) -> None:
        """Counting is not pricing, and putting it in `METERED_PRICES` would be
        pricing.

        That dictionary is what a plan is sized with. The only price known today
        for Open-Meteo is the FREE tier's, which is for non-commercial use:
        writing a 0 there would take as sustainable a rate this product cannot
        use. It goes in when #182 brings the commercial one, with its date and
        its source — and that day this test is changed by hand, which is the
        conversation.
        """
        assert not [k for k in METERED_PRICES if "meteo" in k or "forecast" in k]

    def test_weather_still_has_no_quota_and_no_402(self) -> None:
        """Counting is not capping. A quota here would turn query number eleven
        into a refusal in front of somebody about to take off, and it would
        protect against no invoice because today there is none."""
        from aerset_domain.entitlements import limits_for

        for plan in Plan:
            fields = limits_for(plan).__dict__
            assert not [c for c in fields if "forecast" in c and "per_month" in c]
