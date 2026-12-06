# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/flights/{id}/scene` against a real PostgreSQL, with every third party substituted (#303).

The analysis screen's 3D view reads the zones and the take-off terrain of the
square a RECORDED flight flew in. The doubles are the shoot scene's, at the same
names (`test_scene_route.py`): servAIS at `geo._zones_from_servais` —so the
route goes through the public map's cache and its two ENAIRE brakes, with
prefixes of their own— and Open-Meteo's elevation at `scene._client`. What runs
for real: the route, the principal from a session row, the RLS context, the
blob written by the real encoder and decoded by the real decoder.

What is asserted:

- **the square follows the TRACK**: take-off at the first sample that HAS a
  position (the `(0, 0)` before the GPS locked is skipped), half-side = the
  furthest the track got + the margin, never under the floor, capped and SAID
  beyond the ceiling;
- **one elevation call**, the take-off point first — the same reading as the
  shoot's, because it is the same function;
- **a record with no position asks nobody** and says why;
- **404** for a flight with no telemetry and for another studio's flight;
- **`no-store`**: the take-off point of a movement record is where somebody was.
"""

from __future__ import annotations

import math
import os
import uuid
from dataclasses import replace

import pytest
import pytest_asyncio
from sqlalchemy import text
from test_scene_route import POINT, FakeElevation, FakeServais

from aerset_api import zone_cache
from aerset_api.routes import geo, scene
from aerset_domain import scene3d
from aerset_domain.djilog import encode_replay
from aerset_domain.persistence.database import build_engine
from aerset_domain.rate_limits import ZONES_ENAIRE_PER_HOUR, ZONES_ENAIRE_PER_MINUTE

pytestmark = pytest.mark.usefixtures("requires_database")

ADMIN_URL = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
LAT, LON = POINT
#: Metres per degree of latitude, for walking a track north.
M_PER_DEG = math.radians(1) * 6_371_008.8


@pytest.fixture(autouse=True)
def _own_caches_and_buckets(monkeypatch):
    zone_cache.ZONES.clear()
    tag = uuid.uuid4().hex[:8]
    monkeypatch.setattr(
        geo, "ZONES_ENAIRE_PER_MINUTE", replace(ZONES_ENAIRE_PER_MINUTE, prefix=f"f{tag}:min")
    )
    monkeypatch.setattr(
        geo, "ZONES_ENAIRE_PER_HOUR", replace(ZONES_ENAIRE_PER_HOUR, prefix=f"f{tag}:hour")
    )
    yield tag
    zone_cache.ZONES.clear()


@pytest.fixture
def doubles(monkeypatch):
    servais, elevation = FakeServais(), FakeElevation()
    monkeypatch.setattr(geo, "_zones_from_servais", servais)
    monkeypatch.setattr(scene, "_client", elevation.client())
    return servais, elevation


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    yield engine
    await engine.dispose()


def _track_north(metres: float, *, before_lock: int = 3) -> tuple[list, list, list]:
    """A record that sits at (0, 0) until the GPS locks, takes off at `POINT` and
    flies `metres` due north and back."""
    reach = metres / M_PER_DEG
    lats = [0.0] * before_lock + [LAT, LAT + reach / 2, LAT + reach, LAT + reach / 2, LAT]
    lons = [0.0] * before_lock + [LON] * 5
    t_ms = [i * 100 for i in range(len(lats))]
    return t_ms, lats, lons


async def _studio_with_a_flight(owner, *, track: tuple[list, list, list] | None) -> dict:
    s = uuid.uuid4().hex[:10]
    d: dict[str, str] = {"org": f"org-f3d-{s}", "user": f"u-f3d-{s}", "token": f"tok-f3d-{s}"}
    d |= {k: str(uuid.uuid4()) for k in ("equipment", "flight")}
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
                "INSERT INTO equipment "
                "(id, tenant_id, category, brand, model, serial, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Mini 3 Pro', :serial, 249, 'OPERATIONAL')"
            ),
            {"id": d["equipment"], "t": d["org"], "serial": f"SN-{s}"},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                "log_source) VALUES (:id, :t, :e, DATE '2026-05-14', 6, 'DJI')"
            ),
            {"id": d["flight"], "t": d["org"], "e": d["equipment"]},
        )
        if track is not None:
            t_ms, lats, lons = track
            await conn.execute(
                text(
                    "INSERT INTO flight_telemetry "
                    "(flight_id, tenant_id, sample_hz, point_count, blob) "
                    "VALUES (:f, :t, 10.0, :n, :blob)"
                ),
                {
                    "f": d["flight"],
                    "t": d["org"],
                    "n": len(t_ms),
                    "blob": encode_replay(
                        t_ms=t_ms,
                        lat=lats,
                        lon=lons,
                        series={"height": [0.0] * len(t_ms)},
                        sample_hz=10.0,
                    ),
                },
            )
    return d


async def _forget(owner, d: dict[str, str], tag: str) -> None:
    async with owner.begin() as conn:
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": d["user"]})
        await conn.execute(text('DELETE FROM "organization" WHERE id = :o'), {"o": d["org"]})
        await conn.execute(
            text("DELETE FROM rate_limit WHERE bucket LIKE 'f' || :tag || ':%'"), {"tag": tag}
        )


def _get(token: str, flight: str):
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"
    with TestClient(app) as c:
        return c.get(f"/v1/flights/{flight}/scene", headers={"Authorization": f"Bearer {token}"})


@pytest_asyncio.fixture
async def flight(owner, _own_caches_and_buckets):
    d = await _studio_with_a_flight(owner, track=_track_north(600))
    yield d
    await _forget(owner, d, _own_caches_and_buckets)


class TestTheFlightScene:
    async def test_the_square_follows_the_track_and_the_zones_are_the_shoots(self, flight, doubles):
        servais, elevation = doubles
        response = _get(flight["token"], flight["flight"])
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["available"] is True and body["reason"] is None
        # The take-off is the first LOCATED sample, not the (0, 0) before the lock.
        assert body["lat"] == pytest.approx(LAT, abs=1e-6)
        assert body["lon"] == pytest.approx(LON, abs=1e-6)
        assert body["track_extent_m"] == pytest.approx(600, abs=1)
        # 600 m of track + the margin = 1.000 m, which is also the floor.
        assert body["half_side_m"] == pytest.approx(600 + scene3d.FLIGHT_SCENE_MARGIN_M, abs=1)
        assert body["capped"] is False
        assert body["open_category_ceiling_m"] == 120
        assert "120 m" in body["open_category_quote"]["text"]

        # The shoot's own zones, clipped to THIS square — the same function.
        names = {z["name"] for z in body["zones"]["items"]}
        assert {"CTR PRUEBA", "ATZ PRUEBA", "RVF PRUEBA", "FL PRUEBA"} <= names
        assert "LEJOS" not in names
        box = body["box"]
        for zone in body["zones"]["items"]:
            for ring in zone["rings"]:
                for lon, lat in ring:
                    assert box["west"] - 1e-6 <= lon <= box["east"] + 1e-6
                    assert box["south"] - 1e-6 <= lat <= box["north"] + 1e-6
        # ONE elevation call, the take-off point first.
        assert len(elevation.requests) == 1
        first = float(elevation.requests[0]["latitude"][0].split(",")[0])
        assert first == pytest.approx(LAT, abs=1e-5)
        assert body["terrain"]["takeoff_m"] == 1000.0
        assert servais.calls == 1

    async def test_a_long_track_widens_the_square_and_a_huge_one_is_capped_out_loud(
        self, owner, doubles, _own_caches_and_buckets
    ):
        wide = await _studio_with_a_flight(owner, track=_track_north(2_000))
        huge = await _studio_with_a_flight(owner, track=_track_north(9_000))
        try:
            w = _get(wide["token"], wide["flight"]).json()
            h = _get(huge["token"], huge["flight"]).json()
        finally:
            await _forget(owner, wide, _own_caches_and_buckets)
            await _forget(owner, huge, _own_caches_and_buckets)
        assert w["half_side_m"] == pytest.approx(2_000 + scene3d.FLIGHT_SCENE_MARGIN_M, abs=1)
        assert w["capped"] is False
        assert h["half_side_m"] == scene3d.FLIGHT_SCENE_MAX_HALF_SIDE_M
        assert h["capped"] is True


class TestEveryFailureSaysSo:
    async def test_a_record_with_no_position_asks_nobody(
        self, owner, doubles, _own_caches_and_buckets
    ):
        servais, elevation = doubles
        blind = ([0, 100, 200], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0])
        d = await _studio_with_a_flight(owner, track=blind)
        try:
            body = _get(d["token"], d["flight"]).json()
        finally:
            await _forget(owner, d, _own_caches_and_buckets)
        assert body["available"] is False and body["reason"] == "no_track"
        assert body["box"] is None and body["zones"]["items"] == []
        assert (servais.calls, elevation.requests) == (0, [])

    async def test_servais_down_is_not_an_empty_sky(self, flight, doubles, monkeypatch):
        monkeypatch.setattr(geo, "_zones_from_servais", FakeServais(fail=True))
        body = _get(flight["token"], flight["flight"]).json()
        assert body["zones"]["available"] is False
        assert body["zones"]["reason"] == "enaire_unavailable"
        assert body["zones"]["items"] == []
        # The terrain still stands.
        assert body["terrain"]["available"] is True

    async def test_a_flight_without_telemetry_is_a_404(
        self, owner, doubles, _own_caches_and_buckets
    ):
        servais, _ = doubles
        d = await _studio_with_a_flight(owner, track=None)
        try:
            response = _get(d["token"], d["flight"])
        finally:
            await _forget(owner, d, _own_caches_and_buckets)
        assert response.status_code == 404
        assert servais.calls == 0

    async def test_another_studios_flight_is_a_404(
        self, flight, owner, doubles, _own_caches_and_buckets
    ):
        other = await _studio_with_a_flight(owner, track=_track_north(300))
        try:
            response = _get(flight["token"], other["flight"])
        finally:
            await _forget(owner, other, _own_caches_and_buckets)
        assert response.status_code == 404
