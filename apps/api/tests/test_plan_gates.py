# SPDX-License-Identifier: AGPL-3.0-or-later
"""The September plan gates in BOTH states of the switch (issue #306).

The owner's decision of 2026-09-23: the features built in September get a plan,
printed on `/precios`, and **no gate closes during the closed beta**. One
environment key, `PLAN_GATES_ENFORCED`, switches them on when it ends. This file
drives each gated route through the real ASGI stack, the real database and the
`aerset_app` role, with the switch OFF and then ON, and pins the two halves of
the decision:

- **OFF, a Gratis gets exactly what it got before these columns existed**: the
  chosen model and the air at height, the GNSS terrain, the flight's 3D scene,
  the Catastro's heights.
- **ON, a Gratis gets LESS and never something different** (#98's rule): the
  default model and the SAME verdict — computed with the wind at the shoot's
  height — without the figures beside it; an open sky said as the plan's; the
  Catastro not asked at all. The flight's 3D view, whose whole answer is the
  capability, is a 402 naming the plan. A Piloto keeps everything.
- **A gated answer spends nothing on a third party**: no AEMET call, no terrain
  call, no Catastro call, no row in `usage_events` for them.

Every third party is a double (the ones the route's own tests use), so no test
here touches the network. Skipped, never silently passed, without a database.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import replace

import pytest
import pytest_asyncio
from sqlalchemy import text
from test_flight_scene_route import _forget as forget_flight
from test_flight_scene_route import _get as get_flight_scene
from test_flight_scene_route import _studio_with_a_flight, _track_north
from test_gnss_route import VALLEY, Elevation, _ask, _orbits, _path
from test_scene_cadastre_route import FakeCatastro, _get_shoot
from test_scene_route import POINT, FakeElevation, FakeServais, _studio
from test_scene_route import _forget as forget_shoot
from test_weather_models_and_nowcast import WEATHER, Aemet, Bench, OpenMeteo, _with_key

from aerset_api import aemet, cadastre, gnss_sky, zone_cache
from aerset_api.config import get_settings
from aerset_api.routes import geo, scene
from aerset_api.tenancy import TERRAIN_ELEVATION
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.rate_limits import ZONES_ENAIRE_PER_HOUR, ZONES_ENAIRE_PER_MINUTE

pytestmark = pytest.mark.usefixtures("requires_database")

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)


# ---------------------------------------------------------------------------
# The switch and the studio
# ---------------------------------------------------------------------------


@pytest.fixture
def gates(monkeypatch):
    """Set `PLAN_GATES_ENFORCED` for this test, and leave no cached settings behind.

    The settings are an `lru_cache`, so the env var alone would reach nobody; and
    a cache left holding `true` would close the gates for every test after this
    one — the failure this whole file is about, turned on the suite.
    """

    def set_to(on: bool) -> None:
        monkeypatch.setenv("PLAN_GATES_ENFORCED", "true" if on else "false")
        get_settings.cache_clear()

    yield set_to
    monkeypatch.delenv("PLAN_GATES_ENFORCED", raising=False)
    get_settings.cache_clear()


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    yield engine
    await engine.dispose()


async def _set_plan(owner, tenant_id: str, plan: str) -> None:
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})
        await conn.execute(
            text("UPDATE tenant_settings SET plan = :p WHERE tenant_id = :t"),
            {"p": plan, "t": tenant_id},
        )


@pytest_asyncio.fixture
async def studio(owner):
    """A Gratis studio of this file's own, torn down by id."""
    tid = f"t-gates306-{uuid.uuid4().hex[:8]}"
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization"(id,name,slug) VALUES (:id,:id,:id)'), {"id": tid}
        )
        await conn.execute(
            text("INSERT INTO tenant_settings(tenant_id,plan) VALUES (:t,'FREE')"), {"t": tid}
        )
    yield tid
    async with owner.begin() as conn:
        await conn.execute(text('DELETE FROM "organization" WHERE id = :id'), {"id": tid})
        await conn.execute(
            text("DELETE FROM rate_limit WHERE bucket LIKE 'meteo:%' || :id"), {"id": tid}
        )


@pytest_asyncio.fixture
async def app_session(studio):
    """The request's session as `aerset_app`, with the studio's context, rolled back."""
    engine = build_engine(APP_URL)
    factory = build_session_factory(engine)
    async with factory() as live:
        await live.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": studio})
        yield live
        await live.rollback()
    await engine.dispose()


async def _rows(session, tenant_id: str, kind: str) -> int:
    return (
        await session.execute(
            text("SELECT count(*) FROM usage_events WHERE tenant_id = :t AND kind = :k"),
            {"t": tenant_id, "k": kind},
        )
    ).scalar_one()


# ---------------------------------------------------------------------------
# The extended weather (#287) — `advanced_weather`
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def weather(studio, app_session):
    aemet.forget()
    yield Bench(app_session, studio)
    aemet.forget()
    engine = build_engine(ADMIN_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM rate_limit WHERE bucket = 'aemet:min'"))
    await engine.dispose()


ASKED = f"{WEATHER}&model=ecmwf_aifs025_single&height_m=120"


class TestTheExtendedWeather:
    async def test_OFF_a_free_studio_gets_the_extended_weather_as_before(
        self, weather, gates, monkeypatch
    ):
        gates(False)
        _with_key(monkeypatch)
        meteo, station = OpenMeteo(), Aemet()
        body = (await weather.get(ASKED, meteo, station)).json()
        (params,) = meteo.params
        assert params["models"] == "ecmwf_aifs025_single"
        assert body["model"] == "ecmwf_aifs025_single"
        assert body["aloft"] is not None
        assert any(h["wind_aloft_ms"] is not None for h in body["hours"])
        assert any(h["density_altitude_m"] is not None for h in body["hours"])
        assert body["nowcast"]["reason"] != "plan"
        assert station.calls, "the station was not asked with the gates open"
        assert body["advanced_limited_by_plan"] is False

    async def test_ON_a_free_studio_gets_less_and_never_a_different_verdict(
        self, weather, gates, monkeypatch
    ):
        # The reference: what the switch OFF serves for the DEFAULT model at the
        # same ceiling — the verdict a gated plan must still receive.
        gates(False)
        reference = (await weather.get(f"{WEATHER}&height_m=120", OpenMeteo(), Aemet())).json()

        gates(True)
        _with_key(monkeypatch)
        meteo, station = OpenMeteo(), Aemet()
        body = (await weather.get(ASKED, meteo, station)).json()
        (params,) = meteo.params
        # The default model whatever was asked: the one the traffic light uses.
        assert "models" not in params
        assert body["model"] == "best_match"
        # The SAME verdict, computed with the wind at 120 m like for everybody.
        assert body["window"]["worst"] == reference["window"]["worst"]
        assert body["window"]["concerns"] == reference["window"]["concerns"]
        assert [h["worst"] for h in body["hours"]] == [h["worst"] for h in reference["hours"]]
        # The wind at height and the shear are SAFETY and stay on every plan
        # (#98: hiding them beside the 10 m wind invites a flight); only the
        # density altitude is withheld.
        assert body["aloft"] is not None
        assert any(h["wind_aloft_ms"] is not None for h in body["hours"])
        assert [h["wind_aloft_ms"] for h in body["hours"]] == [
            h["wind_aloft_ms"] for h in reference["hours"]
        ]
        assert [h["shear_ms"] for h in body["hours"]] == [h["shear_ms"] for h in reference["hours"]]
        assert body["window"]["wind_aloft_max_ms"] == reference["window"]["wind_aloft_max_ms"]
        assert body["window"]["shear_max_ms"] == reference["window"]["shear_max_ms"]
        for hour in body["hours"]:
            assert hour["density_altitude_m"] is None
        assert body["window"]["density_altitude_max_m"] is None
        # The station: not shown AND not asked — a call nobody may read is spent
        # on nothing.
        assert body["nowcast"] == {**body["nowcast"], "available": False, "reason": "plan"}
        assert station.calls == []
        assert body["advanced_limited_by_plan"] is True

    async def test_ON_a_basic_studio_keeps_all_of_it(self, weather, gates, owner, studio):
        await _set_plan(owner, studio, "BASIC")
        gates(True)
        meteo = OpenMeteo()
        body = (await weather.get(ASKED, meteo)).json()
        assert meteo.params[0]["models"] == "ecmwf_aifs025_single"
        assert body["model"] == "ecmwf_aifs025_single"
        assert body["aloft"] is not None
        assert body["advanced_limited_by_plan"] is False

    async def test_ON_the_days_gate_is_the_one_it_always_was(self, weather, gates):
        """The switch is not `extended_forecast`: a Gratis browses seven days in
        both states, and the extended weather's flag says nothing about it."""
        for on in (False, True):
            gates(on)
            body = (
                await weather.get("/v1/geo/weather?lat=43.4623&lon=-3.8099&days=16", OpenMeteo())
            ).json()
            assert body["horizon_days"] == 7
            assert body["limited_by_plan"] is True


# ---------------------------------------------------------------------------
# GNSS with terrain (#288) — `gnss_terrain`
# ---------------------------------------------------------------------------


@pytest.fixture
def _empty_gnss_caches():
    gnss_sky.forget_everything()
    yield
    gnss_sky.forget_everything()


class TestTheGnssTerrain:
    async def test_OFF_a_free_studio_gets_the_terrain(
        self, app_session, studio, gates, _empty_gnss_caches
    ):
        gates(False)
        elevation = Elevation()
        body = await _ask(
            app_session, studio, _path(*VALLEY), orbits=_orbits(), elevation=elevation
        )
        assert body["terrain"]["status"] == "applied"
        assert len(elevation.calls) == 1

    async def test_ON_a_free_studio_gets_an_open_sky_said_as_the_plans(
        self, app_session, studio, gates, _empty_gnss_caches
    ):
        gates(True)
        elevation = Elevation()
        body = await _ask(
            app_session, studio, _path(*VALLEY), orbits=_orbits(), elevation=elevation
        )
        # Served, not refused: the open-sky count and its DOP are everybody's.
        assert body["available"] is True and body["hours"]
        assert body["terrain"]["status"] == "plan"
        assert body["terrain"]["horizon_deg"] == []
        assert all(h["hidden_by_terrain"] == 0 for h in body["hours"])
        # And the terrain call is not made at all.
        assert elevation.calls == []
        assert await _rows(app_session, studio, TERRAIN_ELEVATION) == 0

    async def test_ON_a_basic_studio_gets_the_terrain(
        self, app_session, studio, owner, gates, _empty_gnss_caches
    ):
        await _set_plan(owner, studio, "BASIC")
        gates(True)
        elevation = Elevation()
        body = await _ask(
            app_session, studio, _path(*VALLEY), orbits=_orbits(), elevation=elevation
        )
        assert body["terrain"]["status"] == "applied"


# ---------------------------------------------------------------------------
# The flight in 3D (#303) — `flight_3d` — and the Catastro's heights
# ---------------------------------------------------------------------------


@pytest.fixture
def scene_doubles(monkeypatch):
    """servAIS and the elevation as the scene's own tests substitute them, with
    ENAIRE brakes of this test's own prefix and an empty zone cache."""
    zone_cache.ZONES.clear()
    tag = uuid.uuid4().hex[:8]
    monkeypatch.setattr(
        geo, "ZONES_ENAIRE_PER_MINUTE", replace(ZONES_ENAIRE_PER_MINUTE, prefix=f"f{tag}:min")
    )
    monkeypatch.setattr(
        geo, "ZONES_ENAIRE_PER_HOUR", replace(ZONES_ENAIRE_PER_HOUR, prefix=f"f{tag}:hour")
    )
    servais, elevation = FakeServais(), FakeElevation()
    monkeypatch.setattr(geo, "_zones_from_servais", servais)
    monkeypatch.setattr(scene, "_client", elevation.client())
    yield tag, servais
    zone_cache.ZONES.clear()


@pytest_asyncio.fixture
async def flight(owner, scene_doubles):
    tag, _ = scene_doubles
    d = await _studio_with_a_flight(owner, track=_track_north(300))
    yield d
    await forget_flight(owner, d, tag)


class TestTheFlightIn3D:
    async def test_OFF_a_free_studio_opens_it(self, flight, scene_doubles, gates):
        gates(False)
        r = get_flight_scene(flight["token"], flight["flight"])
        assert r.status_code == 200, r.text
        assert r.json()["available"] is True

    async def test_ON_a_free_studio_is_told_the_plan_and_nobody_is_asked(
        self, flight, scene_doubles, gates
    ):
        _, servais = scene_doubles
        gates(True)
        r = get_flight_scene(flight["token"], flight["flight"])
        assert r.status_code == 402, r.text
        body = r.json()
        assert "Gratis" in body["detail"]
        assert body.get("upgradable") is True
        assert servais.calls == 0

    async def test_ON_a_basic_studio_opens_it(self, flight, scene_doubles, gates, owner):
        await _set_plan(owner, flight["org"], "BASIC")
        gates(True)
        r = get_flight_scene(flight["token"], flight["flight"])
        assert r.status_code == 200, r.text


@pytest.fixture
def _clean_cadastre():
    cadastre.CACHE.clear()
    cadastre.PARTS_CACHE.clear()
    yield
    cadastre.CACHE.clear()
    cadastre.PARTS_CACHE.clear()


@pytest_asyncio.fixture
async def shoot(owner):
    tag = uuid.uuid4().hex[:8]
    d = await _studio(owner, lat=POINT[0], lon=POINT[1])
    yield d
    await forget_shoot(owner, d, tag)


class TestTheCatastroHeights:
    async def test_OFF_a_free_studio_gets_the_heights(
        self, shoot, gates, monkeypatch, _clean_cadastre
    ):
        gates(False)
        fake = FakeCatastro()
        monkeypatch.setattr(cadastre, "_client", fake.client())
        body = _get_shoot(shoot["token"], shoot["shoot"]).json()
        assert body["available"] is True
        assert len(fake.requests) == 1

    async def test_ON_a_free_studio_keeps_openstreetmap_and_the_catastro_is_not_asked(
        self, shoot, gates, monkeypatch, owner, _clean_cadastre
    ):
        gates(True)
        fake = FakeCatastro()
        monkeypatch.setattr(cadastre, "_client", fake.client())
        r = _get_shoot(shoot["token"], shoot["shoot"])
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["available"] is False and body["reason"] == "plan"
        assert body["parts"] == []
        # The box still travels: the view knows where the heights WOULD be.
        assert body["box"] is not None
        assert fake.requests == []
        async with owner.begin() as conn:
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": shoot["org"]}
            )
            lookups = (
                await conn.execute(
                    text(
                        "SELECT count(*) FROM usage_events WHERE tenant_id = :t "
                        "AND kind = 'cadastre_lookup'"
                    ),
                    {"t": shoot["org"]},
                )
            ).scalar_one()
        assert lookups == 0
