# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/geo/weather` with a model, a ceiling and the station of now (issue #287).

Replays RECORDED Open-Meteo answers (`fixtures/open_meteo_models/`, written by
`scripts/record_meteo_fixtures.py` with the exact variable lists the route asks
for) through the real ASGI stack, the real database and the `aerset_app` role.
What it pins:

- the default request is byte-for-byte the pre-#287 shape (no `models=`), a
  chosen model goes out as `models=<key>`, and only its published heights are
  asked for;
- the AIFS answer — no gusts, no visibility, no rain probability — comes back
  with those factors UNJUDGED, never as a calm window;
- the ceiling picks the height, the hour carries the wind up there, the shear
  and the density altitude, and the window carries their worst;
- AEMET: every outgoing call is a `usage_events` row, the cache answers the
  second request without one, the key travels in a header and never in a URL,
  and each way AEMET fails (no key, the recorded empty 200, the recorded expired
  `datos`) is a reason and not a calm block.

Needs the database (the rows are what is asserted). Skipped, never silently
passed, when it is not there. No test touches the network.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import get_args

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api import aemet
from aerset_api.tenancy import AEMET_OBSERVATION, WEATHER_FORECAST
from aerset_domain.costs import NO_COST_ON_THE_ROW, USAGE_KIND_LABELS
from aerset_domain.enums import MemberRole
from aerset_domain.forecast_models import MODELS
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

FIXTURES = Path(__file__).parent / "fixtures"
SANTANDER = (43.4623, -3.8099)
#: A day inside every recorded file, and its daylight hours.
DAY = "2026-09-24"

_RealClient = httpx2.AsyncClient


def _recorded(name: str) -> dict:
    return json.loads((FIXTURES / "open_meteo_models" / name).read_text())


class _Response:
    def __init__(self, body: bytes, status: int = 200, content_type: str = "application/json"):
        self.content = body
        self.status_code = status
        self.headers = {"content-type": content_type}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx2.HTTPStatusError("error", request=None, response=None)  # pyright: ignore[reportArgumentType]  # ty: ignore[invalid-argument-type]

    def json(self):
        return json.loads(self.content)


class OpenMeteo:
    """The Open-Meteo double: answers the recorded file of the model asked for."""

    def __init__(self) -> None:
        self.params: list[dict] = []

    def client(self):
        outgoing = self

        class _Client:
            def __init__(self, *a, **k) -> None:
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, params=None, headers=None):
                if "open-meteo" not in str(url):
                    # NOAA's Kp goes through the same module client; it fails
                    # closed on its own and is not what this file measures.
                    return _Response(b"[]")
                outgoing.params.append(dict(params or {}))
                model = (params or {}).get("models", "best_match")
                body = _recorded(f"santander_{model}.json")
                return _Response(json.dumps(body).encode())

        return _Client


class Aemet:
    """The AEMET double. Records every call WITH its headers, to prove the key
    never rides in a URL, and answers from the fixtures directory."""

    def __init__(self, *, index: _Response | None = None, data: _Response | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.index = index or _Response(
            json.dumps(
                {
                    "descripcion": "exito",
                    "estado": 200,
                    "datos": "https://opendata.aemet.es/opendata/sh/test-datos",
                    "metadatos": "https://opendata.aemet.es/opendata/sh/test-meta",
                }
            ).encode()
        )
        self.data = data or _Response(
            (FIXTURES / "aemet" / "todas_datos.json").read_bytes(),
            content_type="application/json;charset=ISO-8859-15",
        )

    def client(self):
        outgoing = self

        class _Client:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def get(self, url, headers=None):
                outgoing.calls.append((str(url), dict(headers or {})))
                return outgoing.index if str(url) == aemet.OBSERVATIONS_URL else outgoing.data

        return _Client()


@pytest_asyncio.fixture
async def tenant():
    tid = f"t-meteo287-{uuid.uuid4().hex[:8]}"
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
    def __init__(self, session, tenant_id: str) -> None:
        self.session = session
        self.tenant_id = tenant_id

    async def get(self, path: str, meteo: OpenMeteo, station: Aemet | None = None):
        from aerset_api import deps
        from aerset_api.auth import Principal, current_principal
        from aerset_api.main import app
        from aerset_api.routes import geo

        live = self.session

        async def _session():
            yield live

        async def _principal():
            return Principal("u-meteo287", "u@example.com", self.tenant_id, MemberRole.OWNER)

        app.dependency_overrides[deps.get_session] = _session
        app.dependency_overrides[current_principal] = _principal
        previous_client = geo.httpx2.AsyncClient
        previous_aemet = aemet._client
        geo.httpx2.AsyncClient = meteo.client()
        if station is not None:
            aemet._client = station.client
        try:
            async with _RealClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://pruebas"
            ) as client:
                return await client.get(path)
        finally:
            geo.httpx2.AsyncClient = previous_client
            aemet._client = previous_aemet
            app.dependency_overrides.clear()

    async def rows(self, kind: str) -> int:
        result = await self.session.execute(
            text("SELECT count(*) FROM usage_events WHERE tenant_id = :t AND kind = :k"),
            {"t": self.tenant_id, "k": kind},
        )
        return int(result.scalar_one())


@pytest_asyncio.fixture
async def bench(tenant, session_factory, monkeypatch):
    aemet.forget()
    async with session_factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        yield Bench(session, tenant)
        await session.rollback()
    aemet.forget()
    engine = build_engine(ADMIN_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM rate_limit WHERE bucket = 'aemet:min'"))
    await engine.dispose()


def _with_key(monkeypatch, key: str = "a.b.c") -> None:
    from aerset_api.config import get_settings

    monkeypatch.setattr(get_settings(), "aemet_api_key", key)


WEATHER = f"/v1/geo/weather?lat={SANTANDER[0]}&lon={SANTANDER[1]}&date={DAY}&start=09:00&end=18:00"


# ---------------------------------------------------------------------------
# The model
# ---------------------------------------------------------------------------


class TestTheModelGoesOutAsAsked:
    async def test_the_default_is_the_request_it_always_was(self, bench) -> None:
        meteo = OpenMeteo()
        body = (await bench.get(WEATHER, meteo)).json()
        (params,) = meteo.params
        assert "models" not in params
        assert body["model"] == "best_match"
        assert body["unpublished"] == []
        assert {m["key"] for m in body["models"]} == set(MODELS)

    async def test_a_chosen_model_asks_only_for_its_heights(self, bench) -> None:
        meteo = OpenMeteo()
        body = (await bench.get(f"{WEATHER}&model=ecmwf_aifs025_single&height_m=120", meteo)).json()
        (params,) = meteo.params
        assert params["models"] == "ecmwf_aifs025_single"
        assert "wind_speed_100m" in params["hourly"]
        assert "wind_speed_120m" not in params["hourly"]
        assert body["aloft"] == {"asked_m": 120.0, "height_m": 100, "below_ceiling": True}

    async def test_an_unknown_model_is_refused_before_any_call(self, bench) -> None:
        meteo = OpenMeteo()
        response = await bench.get(f"{WEATHER}&model=gfs_seamless", meteo)
        assert response.status_code == 422
        assert meteo.params == []

    async def test_one_call_one_row_whatever_the_model(self, bench) -> None:
        await bench.get(f"{WEATHER}&model=ecmwf_aifs025_single", OpenMeteo())
        assert await bench.rows(WEATHER_FORECAST) == 1


class TestAMissingColumnIsNotACalmOne:
    async def test_the_aifs_window_names_what_it_could_not_judge(self, bench) -> None:
        body = (await bench.get(f"{WEATHER}&model=ecmwf_aifs025_single", OpenMeteo())).json()
        window = body["window"]
        assert set(window["unjudged"]) == {"GUSTS", "VISIBILITY", "RAIN"}
        assert set(body["unpublished"]) == {"GUSTS", "VISIBILITY", "RAIN"}
        assert not [c for c in window["concerns"] if c["factor"] in window["unjudged"]]

    async def test_the_default_window_judged_everything(self, bench) -> None:
        body = (await bench.get(WEATHER, OpenMeteo())).json()
        assert body["window"]["unjudged"] == []


# ---------------------------------------------------------------------------
# The ceiling, the shear and the density altitude
# ---------------------------------------------------------------------------


class TestTheAirAtTheShootsHeight:
    async def test_the_hour_carries_the_wind_up_there_and_its_shear(self, bench) -> None:
        recorded = _recorded("santander_best_match.json")["hourly"]
        body = (await bench.get(f"{WEATHER}&height_m=90", OpenMeteo())).json()
        assert body["aloft"] == {"asked_m": 90.0, "height_m": 100, "below_ceiling": False}
        hour = next(h for h in body["hours"] if h["time"] == f"{DAY}T12:00")
        i = recorded["time"].index(f"{DAY}T12:00")
        assert hour["wind_aloft_ms"] == recorded["wind_speed_100m"][i]
        assert hour["shear_ms"] == pytest.approx(
            recorded["wind_speed_100m"][i] - recorded["wind_speed_10m"][i], abs=0.01
        )
        assert hour["density_altitude_m"] is not None

    async def test_the_window_carries_the_worst_of_its_hours(self, bench) -> None:
        body = (await bench.get(f"{WEATHER}&height_m=120", OpenMeteo())).json()
        window = body["window"]
        hours = [h for h in body["hours"] if h["date"] == DAY and "09:00" <= h["hour"] <= "18:00"]
        assert window["wind_aloft_max_ms"] == max(h["wind_aloft_ms"] for h in hours)
        assert window["shear_max_ms"] == max(h["shear_ms"] for h in hours)
        assert window["density_altitude_max_m"] == max(h["density_altitude_m"] for h in hours)
        assert body["elevation_m"] == _recorded("santander_best_match.json")["elevation"]

    async def test_without_a_ceiling_nothing_aloft_is_judged(self, bench) -> None:
        body = (await bench.get(WEATHER, OpenMeteo())).json()
        assert body["aloft"] is None
        assert all(h["wind_aloft_ms"] is None for h in body["hours"])
        assert not [c for c in body["window"]["concerns"] if c["factor"] in ("WIND_ALOFT", "SHEAR")]
        # The density altitude is information and is there anyway.
        assert body["window"]["density_altitude_max_m"] is not None


# ---------------------------------------------------------------------------
# AEMET: the station of now
# ---------------------------------------------------------------------------


class TestTheStationOfNow:
    async def test_without_a_key_it_says_so_and_calls_nobody(self, bench, monkeypatch) -> None:
        _with_key(monkeypatch, "")
        station = Aemet()
        body = (await bench.get(WEATHER, OpenMeteo(), station)).json()
        assert body["nowcast"]["available"] is False
        assert body["nowcast"]["reason"] == "not_configured"
        assert station.calls == []
        assert await bench.rows(AEMET_OBSERVATION) == 0

    async def test_the_nearest_station_beside_the_forecasts_hour(self, bench, monkeypatch) -> None:
        _with_key(monkeypatch)
        station = Aemet()
        body = (await bench.get(WEATHER, OpenMeteo(), station)).json()
        now = body["nowcast"]
        assert now["available"] is True
        # The later of X0001's two readings, the ñ intact (ISO-8859-15 decoded).
        assert now["station_id"] == "X0001"
        assert now["wind_ms"] == 4.2 and now["gusts_ms"] == 7.9
        assert 3 < now["distance_km"] < 5
        # 09:00 UTC ends the hour that started at 10:00 local in Santander.
        recorded = _recorded("santander_best_match.json")["hourly"]
        i = recorded["time"].index("2026-09-23T10:00")
        assert now["forecast_wind_ms"] == recorded["wind_speed_10m"][i]
        assert now["attribution"] == "© AEMET"

    async def test_every_outgoing_call_is_a_row_and_the_cache_spends_none(
        self, bench, monkeypatch
    ) -> None:
        _with_key(monkeypatch)
        station = Aemet()
        await bench.get(WEATHER, OpenMeteo(), station)
        await bench.get(WEATHER, OpenMeteo(), station)
        assert len(station.calls) == 2, "index + datos once; the second request is the cache"
        assert await bench.rows(AEMET_OBSERVATION) == len(station.calls)

    async def test_the_key_travels_in_a_header_and_never_in_a_url(self, bench, monkeypatch) -> None:
        _with_key(monkeypatch, "secret.key.value")
        station = Aemet()
        await bench.get(WEATHER, OpenMeteo(), station)
        for url, headers in station.calls:
            assert "secret" not in url
            assert headers.get("api_key") == "secret.key.value"

    async def test_the_recorded_empty_200_is_a_failure_not_an_empty_table(
        self, bench, monkeypatch
    ) -> None:
        _with_key(monkeypatch)
        empty = (FIXTURES / "aemet" / "no_key.txt").read_bytes()
        station = Aemet(index=_Response(empty, content_type="text/plain; charset=UTF-8"))
        body = (await bench.get(WEATHER, OpenMeteo(), station)).json()
        assert body["nowcast"] == body["nowcast"] | {"available": False, "reason": "unavailable"}
        assert body["available"] is True, "the forecast does not pay for AEMET's outage"

    async def test_the_recorded_expired_data_link_is_a_failure(self, bench, monkeypatch) -> None:
        _with_key(monkeypatch)
        expired = (FIXTURES / "aemet" / "datos_expired.json").read_bytes()
        station = Aemet(
            data=_Response(expired, content_type="application/json;charset=ISO-8859-15")
        )
        body = (await bench.get(WEATHER, OpenMeteo(), station)).json()
        assert body["nowcast"]["reason"] == "unavailable"

    async def test_a_data_url_off_aemets_host_is_not_followed(self, bench, monkeypatch) -> None:
        """The second URL comes out of a third party's body and the key would go
        with it: off `opendata.aemet.es` it is refused before the call."""
        _with_key(monkeypatch)
        index = _Response(
            json.dumps({"estado": 200, "datos": "https://evil.example/steal"}).encode()
        )
        station = Aemet(index=index)
        body = (await bench.get(WEATHER, OpenMeteo(), station)).json()
        assert body["nowcast"]["reason"] == "unavailable"
        assert [url for url, _ in station.calls] == [aemet.OBSERVATIONS_URL]

    async def test_an_expired_key_is_said_and_not_spent(self, bench, monkeypatch) -> None:
        import base64

        claims = base64.urlsafe_b64encode(json.dumps({"exp": 1_000_000_000}).encode()).decode()
        _with_key(monkeypatch, f"h.{claims.rstrip('=')}.s")
        station = Aemet()
        body = (await bench.get(WEATHER, OpenMeteo(), station)).json()
        assert body["nowcast"]["reason"] == "key_expired"
        assert station.calls == []


# ---------------------------------------------------------------------------
# Without a database
# ---------------------------------------------------------------------------


class TestWithoutADatabase:
    def test_the_route_type_and_the_catalogue_name_the_same_models(self) -> None:
        from aerset_api.routes.geo import ModelKey

        assert set(get_args(ModelKey)) == set(MODELS)

    def test_the_aemet_kind_is_counted_and_never_priced(self) -> None:
        assert USAGE_KIND_LABELS[AEMET_OBSERVATION]
        assert "cero" in NO_COST_ON_THE_ROW[AEMET_OBSERVATION]

    def test_the_nearest_station_stops_at_the_distance_a_station_speaks_for(self) -> None:
        rows = json.loads(
            (FIXTURES / "aemet" / "todas_datos.json").read_bytes().decode("iso-8859-15")
        )
        stations = aemet.parse_observations(rows)
        assert {s.station_id for s in stations} == {"X0001", "X0002", "X0004"}
        assert any("LOGROÑO" in s.name for s in stations)
        # Seville is far from every synthetic station: nobody speaks for it.
        assert aemet.nearest(stations, 37.39, -5.98) is None
