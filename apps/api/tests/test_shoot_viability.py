# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/shoots/{id}/viability` through the real ASGI stack (#278).

The composition itself is pinned by `packages/shared-domain/tests/test_viability.py`
without a network or a clock. What is measured HERE is the wiring, which is the
half a pure test cannot see:

- **every layer comes through its EXISTING door** — the fakes below stand in for
  `geo.airspace`, `geo.protected_areas`, `geo.weather` and NOAA's cache, and they
  record what they were asked, so the shoot's own height, date, hours and id are
  proven to reach them. A route that asked Open-Meteo on its own would not call
  the weather door at all, and the counting and braking inside `_open_meteo`
  would be skipped with nothing to say so;
- **a provider gone dark makes its layer UNKNOWN and the answer is still a 200**,
  and `NOTHING_FLAGGED` is then impossible;
- **a weather 429 does not become a 429 for the panel**: the layer says to wait;
- **the paperwork is the engine run now** over the seeded global catalogue;
- **another studio's shoot is a 404**, like every shoot route;
- **the reasons are composed in the reader's language**.

And since #286, the two rows more: **ENAIRE's infrastructure zones** come through
`enaire_infrastructure.lookup` (substituted here), and **the A3 row NEVER calls
the Catastro** — `cadastre._client` is replaced by one that fails the test if it
is ever built; the row reads the caches or says «sin consultar».

The database is real (the app role, RLS context really set) and it skips — never
silently passes — without it.
"""

from __future__ import annotations

import uuid
from contextlib import ExitStack
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

from aerset_api import cadastre, enaire_infrastructure
from aerset_api import geomagnetic as kp_source
from aerset_api.ratelimit import RateExceeded
from aerset_api.routes import geo
from aerset_domain import buildings, infrastructure

pytestmark = pytest.mark.asyncio

HERE = (43.4623, -3.8099)


def _airspace(*, available: bool = True, zones=(), notams=()):
    calls: list[dict] = []

    async def fake(**kwargs):
        calls.append(kwargs)
        return geo.AirspaceLookup(
            available=available,
            lat=kwargs["lat"],
            lon=kwargs["lon"],
            zones=list(zones),
            notams=list(notams),
        )

    return fake, calls


def _protected(*, available: bool = True, names=()):
    async def fake(**kwargs):
        return geo.ProtectedAreaLookup(
            available=available,
            lat=kwargs["lat"],
            lon=kwargs["lon"],
            areas=[
                geo.ProtectedAreaHit(
                    source="RN2000",
                    name=n,
                    designation=None,
                    designation_code=None,
                    authority=None,
                    region=None,
                )
                for n in names
            ],
            dataset_vintage="2024",
        )

    return fake


def _weather(*, when: date, concerns=(), raise_429: bool = False):
    calls: list[dict] = []

    async def fake(**kwargs):
        calls.append(kwargs)
        if raise_429:
            raise RateExceeded("espera 12 s", retry_after=12, limit=300)
        return geo.WeatherForecast(
            available=True,
            lat=kwargs["lat"],
            lon=kwargs["lon"],
            days=[],
            window=geo.WindowAssessment(
                date=when.isoformat(),
                start=kwargs.get("start"),
                end=kwargs.get("end"),
                worst="CAUTION" if concerns else None,
                concerns=[geo.Concern(factor=f, severity="CAUTION", message="…") for f in concerns],
                sunset="21:02",
            ),
        )

    return fake, calls


def _gnss(*, reason: str = "ok", worst_pdop: float | None = 0.9, terrain: str = "applied"):
    calls: list[dict] = []

    async def fake(**kwargs):
        calls.append(kwargs)
        return geo.GnssLookup(
            available=reason == "ok",
            reason=reason,
            lat=kwargs["lat"],
            lon=kwargs["lon"],
            date=kwargs["date"].isoformat(),
            mask_deg=kwargs["mask_deg"],
            worst_pdop=worst_pdop if reason == "ok" else None,
            worst_time="10:00" if reason == "ok" else None,
            fewest=28 if reason == "ok" else None,
            terrain=geo.GnssTerrainOut(status=terrain if reason == "ok" else "off"),
            orbits_epoch="2026-09-22",
        )

    return fake, calls


async def _kp_quiet():
    return kp_source.PlanetaryKp(available=True, kp=2.33, observed_at="2026-09-23T06:00:00+00:00")


def _zone(name: str, kind: str, applies: bool | None = True) -> geo.AirspaceZone:
    return geo.AirspaceZone(
        name=name,
        identifier=None,
        kind=kind,
        reasons=None,
        message=None,
        lower=0.0,
        lower_reference="AGL",
        upper=120.0,
        upper_reference="AGL",
        updated="2026-06-08T10:30:47",
        applies_at_height=applies,
    )


@pytest_asyncio.fixture
async def a_shoot(black_box_admin_engine, black_box_studios):
    """A project, a located place and a shoot a week ahead, 09:00 to 11:00 at 60 m."""
    tenant = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    when = date.today() + timedelta(days=7)
    async with black_box_admin_engine.begin() as conn:
        project = (
            await conn.execute(
                text(
                    "INSERT INTO projects(id, tenant_id, title, slug, status) "
                    "VALUES (gen_random_uuid(), :t, 'Viabilidad', :s, 'ACTIVE') RETURNING id"
                ),
                {"t": tenant, "s": f"via-{uuid.uuid4().hex[:8]}"},
            )
        ).scalar_one()
        location = (
            await conn.execute(
                text(
                    "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                    "VALUES (gen_random_uuid(), :t, 'La Magdalena', 'RURAL', :lat, :lon) "
                    "RETURNING id"
                ),
                {"t": tenant, "lat": HERE[0], "lon": HERE[1]},
            )
        ).scalar_one()
        unlocated = (
            await conn.execute(
                text(
                    "INSERT INTO locations(id, tenant_id, name, environment) "
                    "VALUES (gen_random_uuid(), :t, 'Sin pin', 'RURAL') RETURNING id"
                ),
                {"t": tenant},
            )
        ).scalar_one()
        shoot = (
            await conn.execute(
                text(
                    "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                    "status, start_time, end_time, max_height_m) VALUES (gen_random_uuid(), :t, "
                    ":p, :l, :d, 'PLANNED', '09:00', '11:00', 60) RETURNING id"
                ),
                {"t": tenant, "p": project, "l": location, "d": when},
            )
        ).scalar_one()
        blind = (
            await conn.execute(
                text(
                    "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                    "status) VALUES (gen_random_uuid(), :t, :p, :l, :d, 'PLANNED') RETURNING id"
                ),
                {"t": tenant, "p": project, "l": unlocated, "d": when},
            )
        ).scalar_one()
    yield {
        "tenant": tenant,
        "other": black_box_studios["tenants"][1],
        "user": user,
        "shoot": str(shoot),
        "blind": str(blind),
        "when": when,
    }
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM shoots WHERE id IN (:s, :b)"), {"s": shoot, "b": blind}
        )
        await conn.execute(
            text("DELETE FROM locations WHERE id IN (:l, :u)"), {"l": location, "u": unlocated}
        )
        await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": project})


def _square(lat: float, lon: float, *, east_m: float, size_m: float) -> tuple:
    """A ring `(lon, lat)`, `size_m` wide, whose west edge is `east_m` east of the point."""
    import math

    m_lat = 111_320.0
    m_lon = m_lat * math.cos(math.radians(lat))
    west, east = lon + east_m / m_lon, lon + (east_m + size_m) / m_lon
    south, north = lat - (size_m / 2) / m_lat, lat + (size_m / 2) / m_lat
    return ((west, south), (west, north), (east, north), (east, south), (west, south))


def _infrastructure(*, zones=(), fail: bool = False):
    calls: list[tuple[float, float]] = []

    async def fake(lat: float, lon: float):
        calls.append((lat, lon))
        if fail:
            raise enaire_infrastructure.Unavailable("down")
        return enaire_infrastructure.InfrastructureLookup(tuple(zones), datetime.now(UTC))

    return fake, calls


def _a_zone(name: str, ring: tuple) -> infrastructure.InfrastructureZone:
    return infrastructure.InfrastructureZone(
        identifier="INF-TEST",
        name=name,
        family=infrastructure.ZoneFamily.FACILITY,
        kind="REQ_AUTHORIZATION",
        purpose="AUTHORIZATION",
        holder=None,
        site_url=None,
        lower=0.0,
        lower_reference="AGL",
        upper=80.0,
        upper_reference="AGL",
        uom="M",
        updated="2026-01-29",
        rings=(ring,),
    )


def _never_the_catastro():
    def build():
        raise AssertionError("the viability panel called the Catastro")

    return build


@pytest.fixture(autouse=True)
def _empty_caches():
    for cache in (cadastre.CACHE, cadastre.WIDE_CACHE, enaire_infrastructure.CACHE):
        cache.clear()
    yield
    for cache in (cadastre.CACHE, cadastre.WIDE_CACHE, enaire_infrastructure.CACHE):
        cache.clear()


def _doors(stack: ExitStack, *, airspace, protected, weather, gnss=None, infra=None) -> None:
    stack.enter_context(patch.object(geo, "gnss_sky_route", gnss or _gnss()[0]))
    stack.enter_context(patch.object(geo, "airspace", airspace))
    stack.enter_context(patch.object(geo, "protected_areas", protected))
    stack.enter_context(patch.object(geo, "weather", weather))
    stack.enter_context(patch.object(kp_source, "planetary_kp", _kp_quiet))
    stack.enter_context(
        patch.object(enaire_infrastructure, "lookup", infra or _infrastructure()[0])
    )
    stack.enter_context(patch.object(cadastre, "_client", _never_the_catastro()))


def _row(body: dict, layer: str) -> dict:
    return next(row for row in body["layers"] if row["layer"] == layer)


async def test_every_layer_comes_through_its_door_with_the_shoots_own_facts(
    black_box_engine, a_shoot
):
    airspace, air_calls = _airspace(zones=[_zone("CTR SANTANDER", "REQ_AUTHORIZATION")])
    weather, wx_calls = _weather(when=a_shoot["when"], concerns=("WIND",))
    gnss, gnss_calls = _gnss()
    with ExitStack() as stack:
        _doors(stack, airspace=airspace, protected=_protected(), weather=weather, gnss=gnss)
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            answer = await http.get(f"/shoots/{a_shoot['shoot']}/viability")
    assert answer.status_code == 200, answer.text
    body = answer.json()

    assert len(air_calls) == 1 and len(wx_calls) == 1
    assert air_calls[0]["height_m"] == 60
    assert air_calls[0]["date"] == a_shoot["when"].isoformat()
    assert (air_calls[0]["start"], air_calls[0]["end"]) == ("09:00", "11:00")
    assert str(wx_calls[0]["shoot_id"]) == a_shoot["shoot"]
    assert (wx_calls[0]["start"], wx_calls[0]["end"]) == ("09:00", "11:00")
    # The satellites are worked out over the shoot's OWN slot, with the terrain.
    assert len(gnss_calls) == 1
    assert gnss_calls[0]["date"] == a_shoot["when"]
    assert (gnss_calls[0]["start"], gnss_calls[0]["end"]) == ("09:00", "11:00")
    assert gnss_calls[0]["terrain"] is True

    assert [row["layer"] for row in body["layers"]] == [
        "paperwork",
        "airspace",
        "infrastructure",
        "protected_areas",
        "a3_areas",
        "notam",
        "weather",
        "geomagnetic",
        "gnss",
    ]
    assert _row(body, "airspace")["state"] == "CONDITIONS"
    assert "CTR SANTANDER" in _row(body, "airspace")["reason"]
    assert _row(body, "airspace")["published"] == "2026-06-08"
    assert _row(body, "weather")["state"] == "CONDITIONS"
    assert "viento" in _row(body, "weather")["reason"]
    # A week ahead, the Kp is a reading of NOW and cannot speak for the date.
    assert _row(body, "geomagnetic")["reason_key"] == "viability.kp.not_the_day"
    assert "geomagnetic" in body["unknown_layers"]
    # The forecast the panel is painted from is the one the verdict was judged on.
    assert body["forecast"]["window"]["concerns"][0]["factor"] == "WIND"
    # The GNSS row: judged on the lookup served beside it, named after CelesTrak.
    assert _row(body, "gnss")["reason_key"] == "viability.gnss.none"
    assert _row(body, "gnss")["source"] == "celestrak"
    assert _row(body, "gnss")["published"] == "2026-09-22"
    assert body["gnss"]["worst_pdop"] == 0.9
    # Every row names a source key and carries a date.
    assert all(row["source"] and row["checked_at"] for row in body["layers"])


async def test_the_paperwork_is_the_engine_run_now(black_box_engine, a_shoot):
    """No aircraft assigned: the engine fails closed and the catalogue asks for things."""
    airspace, _ = _airspace()
    weather, _ = _weather(when=a_shoot["when"])
    with ExitStack() as stack:
        _doors(stack, airspace=airspace, protected=_protected(), weather=weather)
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            body = (await http.get(f"/shoots/{a_shoot['shoot']}/viability")).json()
    paperwork = _row(body, "paperwork")
    assert paperwork["state"] in {"PAPERWORK_PENDING", "BLOCKED_BY_SOURCES"}
    assert paperwork["source"] == "aerset_catalogue"
    assert body["state"] == paperwork["state"]


async def test_a_dark_provider_is_unknown_and_nothing_flagged_is_impossible(
    black_box_engine, a_shoot
):
    airspace, _ = _airspace(available=False)
    weather, _ = _weather(when=a_shoot["when"])
    with ExitStack() as stack:
        _doors(stack, airspace=airspace, protected=_protected(available=False), weather=weather)
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            answer = await http.get(f"/shoots/{a_shoot['shoot']}/viability")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    for layer in ("airspace", "protected_areas", "notam"):
        assert _row(body, layer)["state"] == "UNKNOWN"
        assert _row(body, layer)["available"] is False
        assert layer in body["unknown_layers"]
    assert body["state"] != "NOTHING_FLAGGED"


async def test_a_weather_429_is_a_row_that_says_to_wait_not_a_429(black_box_engine, a_shoot):
    airspace, _ = _airspace()
    weather, _ = _weather(when=a_shoot["when"], raise_429=True)
    with ExitStack() as stack:
        _doors(stack, airspace=airspace, protected=_protected(), weather=weather)
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            answer = await http.get(f"/shoots/{a_shoot['shoot']}/viability")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert _row(body, "weather")["reason_key"] == "viability.weather.rate_limited"
    assert body["forecast"] is None


async def test_a_place_without_coordinates_asks_nobody_and_says_so(black_box_engine, a_shoot):
    airspace, air_calls = _airspace()
    weather, wx_calls = _weather(when=a_shoot["when"])
    with ExitStack() as stack:
        _doors(stack, airspace=airspace, protected=_protected(), weather=weather)
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            body = (await http.get(f"/shoots/{a_shoot['blind']}/viability")).json()
    assert air_calls == [] and wx_calls == []
    assert _row(body, "airspace")["reason_key"] == "viability.airspace.no_point"
    assert _row(body, "weather")["reason_key"] == "viability.weather.no_point"
    assert _row(body, "gnss")["reason_key"] == "viability.gnss.no_point"
    assert body["gnss"] is None
    assert body["state"] != "NOTHING_FLAGGED"


async def test_the_reasons_are_composed_in_the_readers_language(black_box_engine, a_shoot):
    airspace, _ = _airspace()
    weather, _ = _weather(when=a_shoot["when"])
    with ExitStack() as stack:
        _doors(stack, airspace=airspace, protected=_protected(), weather=weather)
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"], locale="en") as http:
            body = (await http.get(f"/shoots/{a_shoot['shoot']}/viability")).json()
    assert _row(body, "airspace")["reason"].startswith("Our sources (ENAIRE)")


async def test_another_studios_shoot_is_a_404(black_box_engine, a_shoot):
    airspace, air_calls = _airspace()
    weather, _ = _weather(when=a_shoot["when"])
    with ExitStack() as stack:
        _doors(stack, airspace=airspace, protected=_protected(), weather=weather)
        async with as_(black_box_engine, a_shoot["other"], a_shoot["user"]) as http:
            answer = await http.get(f"/shoots/{a_shoot['shoot']}/viability")
    assert answer.status_code == 404
    assert air_calls == []


async def test_a_poor_geometry_is_conditions_and_missing_orbits_are_unknown(
    black_box_engine, a_shoot
):
    airspace, _ = _airspace()
    weather, _ = _weather(when=a_shoot["when"])
    for gnss, state, key in (
        (_gnss(worst_pdop=8.2)[0], "CONDITIONS", "viability.gnss.high_pdop"),
        (_gnss(reason="no_elements")[0], "UNKNOWN", "viability.gnss.no_elements"),
        (_gnss(terrain="rate_limited")[0], "NOTHING_FLAGGED", "viability.gnss.none_open_sky"),
    ):
        with ExitStack() as stack:
            _doors(stack, airspace=airspace, protected=_protected(), weather=weather, gnss=gnss)
            async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
                body = (await http.get(f"/shoots/{a_shoot['shoot']}/viability")).json()
        row = _row(body, "gnss")
        assert (row["state"], row["reason_key"]) == (state, key)
        assert ("gnss" in body["unknown_layers"]) is (state == "UNKNOWN")


# ---------------------------------------------------------------------------
# Issue #286: the infrastructure zones and A3's 150 m
# ---------------------------------------------------------------------------


async def _assign_an_a3_only_drone(black_box_admin_engine, tenant: str, shoot: str) -> str:
    """An unmarked 900 g aircraft: article 20's regime, A3 only, so the 150 m reaches it."""
    async with black_box_admin_engine.begin() as conn:
        drone = (
            await conn.execute(
                text(
                    "INSERT INTO equipment (id, tenant_id, category, brand, model, status, "
                    "weight_g) VALUES (gen_random_uuid(), :t, 'DRONE_STAB', 'DJI', 'Mavic Pro', "
                    "'OPERATIONAL', 900) RETURNING id"
                ),
                {"t": tenant},
            )
        ).scalar_one()
        await conn.execute(
            text("INSERT INTO shoot_equipment (shoot_id, equipment_id) VALUES (:s, :e)"),
            {"s": shoot, "e": drone},
        )
    return str(drone)


async def _unassign(black_box_admin_engine, drone: str) -> None:
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM shoot_equipment WHERE equipment_id = :e"), {"e": drone}
        )
        await conn.execute(text("DELETE FROM equipment WHERE id = :e"), {"e": drone})


async def test_an_infrastructure_zone_over_the_point_is_a_row_with_its_name(
    black_box_engine, a_shoot
):
    airspace, _ = _airspace()
    weather, _ = _weather(when=a_shoot["when"])
    around = _square(HERE[0], HERE[1], east_m=-20, size_m=40)
    infra, calls = _infrastructure(zones=[_a_zone("GLP_Prueba", around)])
    with ExitStack() as stack:
        _doors(stack, airspace=airspace, protected=_protected(), weather=weather, infra=infra)
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            body = (await http.get(f"/shoots/{a_shoot['shoot']}/viability")).json()
    row = _row(body, "infrastructure")
    assert calls == [HERE]
    assert (row["state"], row["reason_key"]) == ("CONDITIONS", "viability.infrastructure.inside")
    assert "GLP_Prueba" in row["reason"]
    assert row["source"] == "enaire_infrastructure"
    assert row["published"] == "2026-01-29"


async def test_nothing_published_names_the_gap_and_enaire_dark_is_unknown(
    black_box_engine, a_shoot
):
    airspace, _ = _airspace()
    weather, _ = _weather(when=a_shoot["when"])
    far = _square(HERE[0], HERE[1], east_m=400, size_m=20)
    with ExitStack() as stack:
        _doors(
            stack,
            airspace=airspace,
            protected=_protected(),
            weather=weather,
            infra=_infrastructure(zones=[_a_zone("Lejos", far)])[0],
        )
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            quiet = (await http.get(f"/shoots/{a_shoot['shoot']}/viability")).json()
    row = _row(quiet, "infrastructure")
    assert (row["state"], row["reason_key"]) == (
        "NOTHING_FLAGGED",
        "viability.infrastructure.none_published",
    )
    assert "no consta" in row["reason"] and "críticas no son públicas" in row["reason"]

    with ExitStack() as stack:
        _doors(
            stack,
            airspace=airspace,
            protected=_protected(),
            weather=weather,
            infra=_infrastructure(fail=True)[0],
        )
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            dark = (await http.get(f"/shoots/{a_shoot['shoot']}/viability")).json()
    row = _row(dark, "infrastructure")
    assert (row["state"], row["available"]) == ("UNKNOWN", False)
    assert "infrastructure" in dark["unknown_layers"]


async def test_the_a3_row_never_asks_the_catastro_and_reads_what_the_page_left(
    black_box_engine, black_box_admin_engine, a_shoot
):
    airspace, _ = _airspace()
    weather, _ = _weather(when=a_shoot["when"])
    # Without an aircraft nobody can say whether A3 applies.
    with ExitStack() as stack:
        _doors(stack, airspace=airspace, protected=_protected(), weather=weather)
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            none = (await http.get(f"/shoots/{a_shoot['shoot']}/viability")).json()
    assert _row(none, "a3_areas")["reason_key"] == "viability.a3.no_aircraft"

    drone = await _assign_an_a3_only_drone(
        black_box_admin_engine, a_shoot["tenant"], a_shoot["shoot"]
    )
    try:
        # Nothing in the cache: «sin consultar», and the Catastro was NOT called
        # (`_never_the_catastro` would have failed the request).
        with ExitStack() as stack:
            _doors(stack, airspace=airspace, protected=_protected(), weather=weather)
            async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
                cold = (await http.get(f"/shoots/{a_shoot['shoot']}/viability")).json()
        row = _row(cold, "a3_areas")
        assert (row["state"], row["reason_key"], row["available"]) == (
            "UNKNOWN",
            "viability.a3.not_consulted",
            False,
        )
        assert row["source"] == "catastro_inspire"
        # Nobody asked, so nothing is stamped as «consultado».
        assert row["checked_at"] is None

        # The buildings page asked: a residential footprint 40 m east is in the cache.
        house = buildings.Footprint(
            reference="0000001AA0000A",
            current_use="1_residential",
            condition="functional",
            polygons=((_square(HERE[0], HERE[1], east_m=40, size_m=10),),),
        )
        cadastre.CACHE.put(
            buildings.cache_key(*HERE), cadastre.Lookup((house,), True, datetime.now(UTC))
        )
        with ExitStack() as stack:
            _doors(stack, airspace=airspace, protected=_protected(), weather=weather)
            async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
                warm = (await http.get(f"/shoots/{a_shoot['shoot']}/viability")).json()
        row = _row(warm, "a3_areas")
        assert (row["state"], row["reason_key"]) == ("CONDITIONS", "viability.a3.areas")
        assert "residencial" in row["reason"] and "40 m" in row["reason"]
        assert "Estimación" in row["reason"]
    finally:
        await _unassign(black_box_admin_engine, drone)


class _ENAIREAndTerrain:
    """ENAIRE (zones, NOTAM, frequencies, obstacles) and Open-Meteo's elevation,
    as one double of `httpx2.AsyncClient` for the REAL `geo.airspace`."""

    def __init__(self) -> None:
        self.urls: list[str] = []

    def client(self):
        outer = self

        class _Response:
            def __init__(self, body: dict) -> None:
                self.status_code = 200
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
                outer.urls.append(str(url))
                if "elevation" in str(url):
                    return _Response({"elevation": [30.0]})
                return _Response({"features": []})

        return _Client


async def test_a_database_error_inside_the_terrain_call_does_not_500_the_traffic_light(
    black_box_engine, a_shoot
):
    """#302 (the #288 note): `_terrain_elevation` writes the brake and the usage
    row through the REQUEST's session, and the traffic light calls the REAL
    `geo.airspace` with its own. A database error in there used to abort the
    transaction: the terrain degraded to `None` as designed, and then the next
    statement of the panel — or the commit — answered 500.

    Injected the way it happens: `record_usage` runs a statement the database
    refuses (`SELECT 1/0`) for the terrain kind only, and the doors that read the
    database after the airspace one (protected areas, GNSS) are the REAL ones.
    With the savepoint the airspace layer is still answered from ENAIRE, the rest
    of the panel reads its tables, and the answer is a 200. Checked the other
    way: without it this test goes red with a 500.
    """
    from aerset_api.tenancy import TERRAIN_ELEVATION

    real_airspace, real_protected, real_gnss = geo.airspace, geo.protected_areas, geo.gnss_sky_route
    real_record = geo.record_usage
    failures: list[str] = []

    async def record_that_fails(session, tenant_id, kind, *args, **kwargs):
        if kind == TERRAIN_ELEVATION:
            failures.append(kind)
            await session.execute(text("SELECT 1/0"))
        return await real_record(session, tenant_id, kind, *args, **kwargs)

    outgoing = _ENAIREAndTerrain()
    weather, _ = _weather(when=a_shoot["when"])
    # The test's own client is built BEFORE the double replaces
    # `httpx2.AsyncClient` (it is the module's attribute, so every caller sees it).
    async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
        with ExitStack() as stack:
            # The REAL doors that read the database after the airspace one, so a
            # transaction left aborted would show — as a 500 or as layers gone dark.
            _doors(
                stack,
                airspace=real_airspace,
                protected=real_protected,
                weather=weather,
                gnss=real_gnss,
            )
            stack.enter_context(patch.object(geo.httpx2, "AsyncClient", outgoing.client()))
            stack.enter_context(patch.object(geo, "record_usage", record_that_fails))
            answer = await http.get(f"/shoots/{a_shoot['shoot']}/viability")

    # At least the airspace's terrain call (the GNSS door's horizon, when there
    # are orbits to draw, is the second and has had its savepoint since #288).
    assert failures, "the failure was never injected: the test proves nothing"
    assert any("elevation" in u for u in outgoing.urls)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert _row(body, "airspace")["state"] != "UNKNOWN"
    assert "airspace" not in body["unknown_layers"]
    print(
        "DEBUG",
        body["unknown_layers"],
        [(r["layer"], r["state"], r["reason_key"]) for r in body["layers"]],
    )
