# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/shoots/{id}/scene` against a real PostgreSQL, with every third party substituted (#292).

Three doubles, each at ONE name: servAIS at `geo._zones_from_servais` (so the
route really goes through the public map's cache and its two ENAIRE brakes, which
get prefixes of their own), Open-Meteo's elevation at `scene._client`, and
OpenFreeMap at `building_tiles._client`, which serves the REAL tile recorded in
`packages/shared-domain/tests/fixtures/openfreemap/`. What runs for real: the
route, the principal from a session row, the RLS context, the usage rows.

What is asserted is what the two screens receive:

- **the conversion**: an AGL band as published, an AMSL limit converted with the
  terrain figure of ITS zone and flagged approximate, feet turned into metres, a
  flight level listed and never drawn, and everything clipped to the 3 km square;
- **one elevation call** for the take-off point plus every AMSL zone's anchor;
- **the buildings**: the recorded tile's merged sheds, measured to the nearest one;
- **every failure says so** — servAIS, the terrain and the tiles each fail into a
  reason, never into an empty list that reads as «nothing here»;
- **the cache**: a second look spends no second tile.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api import building_tiles, zone_cache
from aerset_api.routes import geo, scene
from aerset_domain import scene3d, vector_tile
from aerset_domain.persistence.database import build_engine
from aerset_domain.rate_limits import ZONES_ENAIRE_PER_HOUR, ZONES_ENAIRE_PER_MINUTE

pytestmark = pytest.mark.usefixtures("requires_database")

ADMIN_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
TILE = (
    Path(__file__).resolve().parents[3]
    / "packages"
    / "shared-domain"
    / "tests"
    / "fixtures"
    / "openfreemap"
    / "14_7968_6160.pbf"
)
TILE_XY = (7968, 6160)
#: Next to the third of the recorded tile's sheds, west of Ávila.
POINT = (40.7056, -4.9030)
TEMPLATE = "https://tiles.openfreemap.org/planet/20260913_164504_pt/{z}/{x}/{y}.pbf"


def _rect(west: float, south: float, east: float, north: float) -> list[list[list[float]]]:
    return [[[west, south], [west, north], [east, north], [east, south], [west, south]]]


def _feature(name, family, rings, lower, lower_ref, upper, upper_ref, uom="M") -> dict:
    return {
        "attributes": {
            "identifier": f"ID-{name}",
            "name": name,
            "type": "REQ_AUTHORIZATION",
            "extendedProperties": family,
            "lower": lower,
            "lowerReference": lower_ref,
            "upper": upper,
            "upperReference": upper_ref,
            "uom": uom,
            "updateDateTime": "2026-06-08T10:30:47",
        },
        "geometry": {"rings": rings},
    }


LAT, LON = POINT
#: Zones as servAIS would return them for the snapped cell.
FEATURES = [
    # Over the point and far beyond the square: must come back clipped.
    _feature(
        "CTR PRUEBA",
        "CTR",
        _rect(LON - 0.2, LAT - 0.2, LON + 0.2, LAT + 0.2),
        60,
        "AGL",
        305,
        "AGL",
    ),
    # East of the point, AGL floor and AMSL ceiling.
    _feature(
        "ATZ PRUEBA",
        "ATZ",
        _rect(LON + 0.005, LAT - 0.005, LON + 0.012, LAT + 0.005),
        60,
        "AGL",
        1372,
        "AMSL",
    ),
    # Published in feet.
    _feature(
        "RVF PRUEBA",
        "RVF",
        _rect(LON - 0.012, LAT - 0.004, LON - 0.004, LAT + 0.004),
        0,
        "AGL",
        3000,
        "AGL",
        uom="FT",
    ),
    # A pressure altitude: listed, never drawn.
    _feature(
        "FL PRUEBA",
        "TMA",
        _rect(LON - 0.01, LAT + 0.006, LON + 0.01, LAT + 0.01),
        0,
        "AGL",
        9500,
        "STD",
        uom="FT",
    ),
    # Outside the square: not served.
    _feature(
        "LEJOS", "CTR", _rect(LON + 0.05, LAT + 0.05, LON + 0.06, LAT + 0.06), 0, "AGL", 120, "AGL"
    ),
]


class FakeServais:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    async def __call__(self, key):
        self.calls += 1
        if self.fail:
            return None
        parsed, _ = geo._parse_zones({"features": FEATURES})
        return parsed


class FakeElevation:
    """Answers one elevation per coordinate: 1.000 m at the take-off, 700 m elsewhere."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.requests: list[dict] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        query = parse_qs(urlparse(str(request.url)).query)
        self.requests.append(query)
        if self.fail:
            return httpx2.Response(500, content=b"down")
        n = len(query["latitude"][0].split(","))
        return httpx2.Response(200, json={"elevation": [1000.0] + [700.0] * (n - 1)})

    def client(self):
        transport = httpx2.MockTransport(self.handler)
        return lambda: httpx2.AsyncClient(transport=transport)


class FakeTiles:
    """The TileJSON, the recorded tile at its own address, and an empty tile elsewhere."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.urls: list[str] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        self.urls.append(url)
        if self.fail:
            raise httpx2.ConnectError("openfreemap down")
        if url == building_tiles.TILEJSON_URL:
            return httpx2.Response(200, json={"tiles": [TEMPLATE], "maxzoom": 14})
        if url.endswith(f"/14/{TILE_XY[0]}/{TILE_XY[1]}.pbf"):
            return httpx2.Response(200, content=TILE.read_bytes())
        return httpx2.Response(200, content=b"")

    def client(self):
        transport = httpx2.MockTransport(self.handler)
        return lambda: httpx2.AsyncClient(transport=transport)


@pytest.fixture(autouse=True)
def _own_caches_and_buckets(monkeypatch):
    zone_cache.ZONES.clear()
    building_tiles.CACHE.clear()
    tag = uuid.uuid4().hex[:8]
    monkeypatch.setattr(
        geo, "ZONES_ENAIRE_PER_MINUTE", replace(ZONES_ENAIRE_PER_MINUTE, prefix=f"s{tag}:min")
    )
    monkeypatch.setattr(
        geo, "ZONES_ENAIRE_PER_HOUR", replace(ZONES_ENAIRE_PER_HOUR, prefix=f"s{tag}:hour")
    )
    yield tag
    zone_cache.ZONES.clear()
    building_tiles.CACHE.clear()


@pytest.fixture
def doubles(monkeypatch):
    servais, elevation, tiles = FakeServais(), FakeElevation(), FakeTiles()
    monkeypatch.setattr(geo, "_zones_from_servais", servais)
    monkeypatch.setattr(scene, "_client", elevation.client())
    monkeypatch.setattr(building_tiles, "_client", tiles.client())
    return servais, elevation, tiles


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    yield engine
    await engine.dispose()


async def _studio(owner, *, lat: float | None, lon: float | None, height: int | None = 90):
    s = uuid.uuid4().hex[:10]
    d: dict[str, str] = {"org": f"org-3d-{s}", "user": f"u-3d-{s}", "token": f"tok-3d-{s}"}
    d |= {k: str(uuid.uuid4()) for k in ("project", "location", "shoot")}
    async with owner.begin() as conn:
        await conn.execute(
            text('INSERT INTO "organization" (id, name, slug) VALUES (:id, :id, :id)'),
            {"id": d["org"]},
        )
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": d["org"]})
        await conn.execute(
            text("INSERT INTO tenant_settings (tenant_id, plan) VALUES (:t, 'FREE')"),
            {"t": d["org"]},
        )
        await conn.execute(
            text('INSERT INTO "user" (id, name, email) VALUES (:id, :id, :email)'),
            {"id": d["user"], "email": f"{d['user']}@ejemplo.test"},
        )
        await conn.execute(
            text(
                'INSERT INTO "member" (id, "organizationId", "userId", role) '
                "VALUES (:id, :org, :user, 'member')"
            ),
            {"id": f"m-{s}", "org": d["org"], "user": d["user"]},
        )
        await conn.execute(
            text(
                'INSERT INTO "session" (id, "expiresAt", token, "userId", "activeOrganizationId") '
                "VALUES (:id, now() + interval '1 day', :token, :user, :org)"
            ),
            {"id": f"s-{s}", "token": d["token"], "user": d["user"], "org": d["org"]},
        )
        await conn.execute(
            text(
                "INSERT INTO projects (id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'Rodaje', :slug, 'ACTIVE')"
            ),
            {"id": d["project"], "t": d["org"], "slug": f"p-{s}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations (id, tenant_id, name, lat, lon, environment) "
                "VALUES (:id, :t, 'Campo de Ávila', :lat, :lon, 'RURAL')"
            ),
            {"id": d["location"], "t": d["org"], "lat": lat, "lon": lon},
        )
        await conn.execute(
            text(
                "INSERT INTO shoots (id, tenant_id, project_id, location_id, scheduled_date, "
                "status, max_height_m) VALUES (:id, :t, :p, :l, :when, 'PLANNED', :h)"
            ),
            {
                "id": d["shoot"],
                "t": d["org"],
                "p": d["project"],
                "l": d["location"],
                "when": date.today() + timedelta(days=3),
                "h": height,
            },
        )
    return d


async def _forget(owner, d: dict[str, str], tag: str) -> None:
    async with owner.begin() as conn:
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": d["user"]})
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": d["org"]})
        await conn.execute(
            text("DELETE FROM rate_limit WHERE bucket LIKE 's' || :tag || ':%'"), {"tag": tag}
        )


@pytest_asyncio.fixture
async def field(owner, _own_caches_and_buckets):
    d = await _studio(owner, lat=POINT[0], lon=POINT[1])
    yield d
    await _forget(owner, d, _own_caches_and_buckets)


def _get(token: str, shoot: str):
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"
    with TestClient(app) as c:
        return c.get(f"/v1/shoots/{shoot}/scene", headers={"Authorization": f"Bearer {token}"})


async def _usage(owner, org: str) -> dict[str, int]:
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": org})
        rows = (
            await conn.execute(
                text(
                    "SELECT kind, count(*) FROM usage_events WHERE tenant_id = :t "
                    "AND kind IN ('terrain_elevation', 'building_tile') GROUP BY kind"
                ),
                {"t": org},
            )
        ).all()
    return {kind: n for kind, n in rows}


def _zone(body: dict, name: str) -> dict:
    return next(z for z in body["zones"]["items"] if z["name"] == name)


class TestTheScene:
    async def test_the_zones_are_clipped_converted_and_honest(self, field, doubles, owner):
        servais, elevation, _ = doubles
        response = _get(field["token"], field["shoot"])
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["available"] is True
        assert body["max_height_m"] == 90
        assert body["open_category_ceiling_m"] == 120
        assert "120 m" in body["open_category_quote"]["text"]
        assert body["display_ceiling_m"] == scene3d.DISPLAY_CEILING_M

        names = {z["name"] for z in body["zones"]["items"]}
        assert names == {"CTR PRUEBA", "ATZ PRUEBA", "RVF PRUEBA", "FL PRUEBA"}
        assert body["zones"]["available"] is True and body["zones"]["stale"] is False

        box = body["box"]
        for zone in body["zones"]["items"]:
            for ring in zone["rings"]:
                assert ring[0] == ring[-1]
                for lon, lat in ring:
                    assert box["west"] - 1e-6 <= lon <= box["east"] + 1e-6
                    assert box["south"] - 1e-6 <= lat <= box["north"] + 1e-6

        ctr = _zone(body, "CTR PRUEBA")
        assert (ctr["drawn"], ctr["base_m"], ctr["top_m"], ctr["approximate"]) == (
            True,
            60.0,
            305.0,
            False,
        )
        assert ctr["over_point"] is True and ctr["lower_text"] == "60 M AGL"

        atz = _zone(body, "ATZ PRUEBA")
        # 1.372 m AMSL over the 700 m the elevation double gives the zone's anchor.
        assert atz["drawn"] and atz["approximate"] and atz["terrain_m"] == 700.0
        assert atz["top_m"] == pytest.approx(600.0)  # 672 over the terrain, capped
        assert atz["capped"] is True and atz["over_point"] is False

        rvf = _zone(body, "RVF PRUEBA")
        assert rvf["upper_m"] == pytest.approx(914.4) and rvf["upper_text"] == "3000 FT AGL"

        fl = _zone(body, "FL PRUEBA")
        assert fl["drawn"] is False and fl["reason"] == "flight_level"
        assert fl["upper_m"] is None

        # ONE elevation call: the take-off point and the ONE zone with an AMSL limit.
        assert len(elevation.requests) == 1
        latitudes = elevation.requests[0]["latitude"][0].split(",")
        assert len(latitudes) == 2 and float(latitudes[0]) == pytest.approx(POINT[0], abs=1e-5)
        assert body["terrain"] == {
            "available": True,
            "reason": None,
            "takeoff_m": 1000.0,
            "attribution": geo.TERRAIN_ATTRIBUTION,
        }
        assert servais.calls == 1

    async def test_the_buildings_come_from_the_recorded_tile(self, field, doubles, owner):
        _, _, tiles = doubles
        body = _get(field["token"], field["shoot"]).json()
        buildings = body["buildings"]
        assert buildings["available"] is True
        assert buildings["radius_m"] == scene3d.BUILDING_RADIUS_M
        assert buildings["total"] == 1
        [shed] = buildings["tallest"]
        assert shed["height_m"] == 5.0
        assert shed["distance_m"] < 200
        assert "OpenStreetMap" in buildings["attribution"]
        wanted = vector_tile.tiles_covering(
            *scene3d.scene_box(*POINT, scene3d.BUILDING_RADIUS_M), building_tiles.ZOOM
        )
        # The TileJSON once, then every tile the 300 m circle touches.
        assert len(tiles.urls) == 1 + len(wanted)
        usage = await _usage(owner, field["org"])
        assert usage == {"terrain_elevation": 1, "building_tile": 1 + len(wanted)}

    async def test_a_second_look_spends_no_second_tile(self, field, doubles, owner):
        _, _, tiles = doubles
        _get(field["token"], field["shoot"])
        spent = len(tiles.urls)
        second = _get(field["token"], field["shoot"])
        assert second.status_code == 200
        assert len(tiles.urls) == spent
        assert second.json()["buildings"]["total"] == 1


class TestEveryFailureSaysSo:
    async def test_servais_down_is_not_an_empty_sky(self, field, doubles, monkeypatch):
        monkeypatch.setattr(geo, "_zones_from_servais", FakeServais(fail=True))
        body = _get(field["token"], field["shoot"]).json()
        assert body["zones"]["available"] is False
        assert body["zones"]["reason"] == "enaire_unavailable"
        assert body["zones"]["items"] == []
        # The rest still stands.
        assert body["buildings"]["available"] is True

    async def test_without_terrain_the_AMSL_zones_are_listed_and_not_guessed(
        self, field, doubles, monkeypatch
    ):
        monkeypatch.setattr(scene, "_client", FakeElevation(fail=True).client())
        body = _get(field["token"], field["shoot"]).json()
        assert body["terrain"]["available"] is False
        assert body["terrain"]["reason"] == "unavailable"
        atz = _zone(body, "ATZ PRUEBA")
        assert atz["drawn"] is False and atz["reason"] == "needs_terrain"
        assert _zone(body, "CTR PRUEBA")["drawn"] is True

    async def test_openfreemap_down_is_not_a_field_without_buildings(
        self, field, doubles, monkeypatch
    ):
        monkeypatch.setattr(building_tiles, "_client", FakeTiles(fail=True).client())
        body = _get(field["token"], field["shoot"]).json()
        assert body["buildings"]["available"] is False
        assert body["buildings"]["reason"] == "tiles_unavailable"
        assert body["buildings"]["tallest"] == []
        assert body["zones"]["available"] is True

    async def test_a_location_without_coordinates_asks_nobody(
        self, owner, doubles, _own_caches_and_buckets
    ):
        servais, elevation, tiles = doubles
        d = await _studio(owner, lat=None, lon=None)
        try:
            body = _get(d["token"], d["shoot"]).json()
        finally:
            await _forget(owner, d, _own_caches_and_buckets)
        assert body["available"] is False and body["reason"] == "no_coordinates"
        assert (servais.calls, elevation.requests, tiles.urls) == (0, [], [])

    async def test_another_studios_shoot_is_a_404(
        self, field, owner, doubles, _own_caches_and_buckets
    ):
        other = await _studio(owner, lat=POINT[0], lon=POINT[1])
        try:
            response = _get(field["token"], other["shoot"])
        finally:
            await _forget(owner, other, _own_caches_and_buckets)
        assert response.status_code == 404


def test_the_fixture_tile_is_the_one_the_point_needs() -> None:
    """Guard on the fixture itself: if the point moved, the buildings test would
    silently read only empty tiles."""
    assert TILE_XY in vector_tile.tiles_covering(
        *scene3d.scene_box(*POINT, scene3d.BUILDING_RADIUS_M), building_tiles.ZOOM
    )
