# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Catastro's building heights for the two 3D views, over a real PostgreSQL (#303).

`GET /v1/shoots/{id}/scene/catastro` and `GET /v1/flights/{id}/scene/catastro`
ask the building PARTS (`BU.BUILDINGPART`) of the buildings page's 100 m box and
answer each part's floors with an ESTIMATED height. The Catastro is substituted at
`cadastre._client` (the one name the module builds a client with), serving the
recorded answers of `fixtures/catastro/`: Santillana del Mar's 120 parts and
Pamplona's «No records». What runs for real: the routes, the principal, the RLS
context, the brake and the usage rows.

What is asserted is what the views need to swap OpenStreetMap out honestly:

- **heights are floors times the documented constant**, and a part with zero floors
  (a courtyard) is not drawn;
- **the box is the buildings page's** (same key, same box), and **one call** fills
  a 12 h cache the second look reads;
- **every failure is a reason**: foral/empty, down, braked — never an empty list
  that reads as «no buildings»;
- **a point the buildings page already found foral asks nobody**.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text
from test_flight_scene_route import _studio_with_a_flight, _track_north
from test_scene_route import POINT, _forget, _studio

from aerset_api import cadastre
from aerset_domain import buildings
from aerset_domain.persistence.database import build_engine

pytestmark = pytest.mark.usefixtures("requires_database")

FIXTURES = Path(__file__).parent / "fixtures" / "catastro"


class FakeCatastro:
    def __init__(self, body: str | None = "santillana_parts.xml", *, status: int = 200) -> None:
        self.body = body
        self.status = status
        self.requests: list[str] = []

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(str(request.url))
        if self.status != 200:
            return httpx2.Response(self.status, content=b"down")
        return httpx2.Response(200, content=(FIXTURES / str(self.body)).read_bytes())

    def client(self):
        transport = httpx2.MockTransport(self.handler)
        return lambda: httpx2.AsyncClient(transport=transport)


@pytest.fixture(autouse=True)
def _clean_caches():
    cadastre.CACHE.clear()
    cadastre.PARTS_CACHE.clear()
    yield
    cadastre.CACHE.clear()
    cadastre.PARTS_CACHE.clear()


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(
        os.environ.get(
            "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
        )
    )
    yield engine
    await engine.dispose()


def _get_shoot(token: str, shoot: str):
    from fastapi.testclient import TestClient

    from aerset_api import auth as auth_mod
    from aerset_api.config import get_settings
    from aerset_api.main import app

    get_settings.cache_clear()
    auth_mod._cache.clear()
    os.environ["ENVIRONMENT"] = "local"
    os.environ["DEV_AUTH_BYPASS"] = "false"
    with TestClient(app) as c:
        return c.get(
            f"/v1/shoots/{shoot}/scene/catastro", headers={"Authorization": f"Bearer {token}"}
        )


@pytest_asyncio.fixture
async def shoot(owner):
    tag = uuid.uuid4().hex[:8]
    d = await _studio(owner, lat=POINT[0], lon=POINT[1])
    yield d
    await _forget(owner, d, tag)


async def _lookups(owner, org: str) -> int:
    async with owner.begin() as conn:
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": org})
        return (
            await conn.execute(
                text(
                    "SELECT count(*) FROM usage_events WHERE tenant_id = :t "
                    "AND kind = 'cadastre_lookup'"
                ),
                {"t": org},
            )
        ).scalar_one()


class TestTheHeights:
    async def test_the_parts_come_with_estimated_heights_and_one_call(
        self, shoot, owner, monkeypatch
    ):
        fake = FakeCatastro()
        monkeypatch.setattr(cadastre, "_client", fake.client())
        r = _get_shoot(shoot["token"], shoot["shoot"])
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["available"] is True and body["reason"] is None
        assert body["metres_per_floor"] == buildings.METRES_PER_FLOOR
        # 120 parts, 4 of them with zero floors above ground: not drawn.
        assert len(body["parts"]) == 116
        for part in body["parts"]:
            assert part["height_m"] == pytest.approx(part["floors"] * buildings.METRES_PER_FLOOR)
            lon, lat = part["polygons"][0][0][0]
            assert -4.12 < lon < -4.09 and 43.38 < lat < 43.40
        south, west, north, east = buildings.box_for(buildings.cache_key(*POINT))
        assert body["box"] == {"west": west, "south": south, "east": east, "north": north}
        assert "Catastro" in body["attribution"] and body["licence"] == "CC BY 4.0"
        assert len(fake.requests) == 1 and "BU.BUILDINGPART" in fake.requests[0]
        # The same box the buildings page asks, latitude first (the axis trap).
        assert (
            buildings.bbox_param(buildings.box_for(buildings.cache_key(*POINT)))
            in (httpx2.URL(fake.requests[0]).params["bbox"])
        )
        # A second look reads the 12 h cache.
        again = _get_shoot(shoot["token"], shoot["shoot"])
        assert again.status_code == 200 and len(fake.requests) == 1
        assert await _lookups(owner, shoot["org"]) == 1

    async def test_the_flight_view_asks_around_its_take_off(self, owner, monkeypatch):
        fake = FakeCatastro()
        monkeypatch.setattr(cadastre, "_client", fake.client())
        tag = uuid.uuid4().hex[:8]
        d = await _studio_with_a_flight(owner, track=_track_north(300))
        try:
            from fastapi.testclient import TestClient

            from aerset_api import auth as auth_mod
            from aerset_api.config import get_settings
            from aerset_api.main import app

            get_settings.cache_clear()
            auth_mod._cache.clear()
            os.environ["ENVIRONMENT"] = "local"
            with TestClient(app) as c:
                r = c.get(
                    f"/v1/flights/{d['flight']}/scene/catastro",
                    headers={"Authorization": f"Bearer {d['token']}"},
                )
        finally:
            await _forget(owner, d, tag)
        assert r.status_code == 200, r.text
        assert r.headers["cache-control"] == "no-store"
        body = r.json()
        assert body["available"] is True and len(body["parts"]) == 116
        # Centred on the take-off (`POINT`), not on the (0, 0) before the lock.
        _south, west, north, _east = buildings.box_for(buildings.cache_key(*POINT))
        assert body["box"]["west"] == west and body["box"]["north"] == north


class TestEveryFailureSaysSo:
    async def test_a_foral_or_empty_box_is_no_parts_not_no_buildings(self, shoot, monkeypatch):
        monkeypatch.setattr(cadastre, "_client", FakeCatastro("pamplona_parts.xml").client())
        body = _get_shoot(shoot["token"], shoot["shoot"]).json()
        assert body["available"] is False and body["reason"] == "no_parts"
        assert body["parts"] == []

    async def test_the_catastro_down_is_said_and_not_cached(self, shoot, monkeypatch):
        down = FakeCatastro(status=503)
        monkeypatch.setattr(cadastre, "_client", down.client())
        body = _get_shoot(shoot["token"], shoot["shoot"]).json()
        assert body["available"] is False and body["reason"] == "cadastre_unavailable"
        _get_shoot(shoot["token"], shoot["shoot"])
        assert len(down.requests) == 2

    async def test_a_spent_bucket_is_rate_limited_with_its_wait(self, shoot, monkeypatch):
        async def braked(session, tenant_id):
            raise cadastre.Braked(42)

        monkeypatch.setattr(cadastre, "_brake", braked)
        monkeypatch.setattr(cadastre, "_client", FakeCatastro().client())
        r = _get_shoot(shoot["token"], shoot["shoot"])
        assert r.json()["reason"] == "rate_limited"
        assert r.headers["retry-after"] == "42"

    async def test_a_point_the_buildings_page_found_foral_asks_nobody(self, shoot, monkeypatch):
        fake = FakeCatastro()
        monkeypatch.setattr(cadastre, "_client", fake.client())
        cadastre.CACHE.put(
            buildings.cache_key(*POINT), cadastre.Lookup((), False, datetime.now(UTC))
        )
        body = _get_shoot(shoot["token"], shoot["shoot"]).json()
        assert body["reason"] == "no_coverage" and fake.requests == []
