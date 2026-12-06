# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/shoots/{id}/traffic` against a real PostgreSQL, with a RECORDED adsb.lol answer (#296).

adsb.lol is substituted at ONE name, `air_traffic._client`, by a transport that
serves `fixtures/adsblol/madrid_cell.json` — the real body adsb.lol gave on
2026-09-23 for the cell of Cuatro Vientos, identifiers replaced (see
`scripts/record_adsblol_fixture.py`). What runs for real: the route, the principal
resolved from a session row, the RLS context, the three buckets in `rate_limit`,
the usage row in `usage_events` and the cache.

What is asserted is what the map receives and what adsb.lol is spared:

- **the stripped fields**: no registration, callsign, ICAO address or squawk
  reaches the answer, by key or by value;
- **the cache**: a second look, and a second STUDIO in the same cell, cost adsb.lol
  nothing and leave no second usage row;
- **the brakes DEGRADE**: past the studio's bucket, the platform's, or after an
  upstream 429, the answer is the last known one with `stale` and its age — or,
  with nothing recent, `available: false`, never an empty sky;
- **a 429 upstream stops this process asking** for the cooldown;
- **nothing is stored**: the usage row carries no reference, and no log line
  carries a position.

Each test owns its buckets: the `Limit`s are replaced on the door modules by
copies with a prefix of the test's own, so a platform bucket spent here is never
the one the next test (or the product) reads.

Since #304 the route asks the Open Glider Network too. Here it is substituted by
an EMPTY gateway answer, so every assertion below is about adsb.lol and its
aircraft; what OGN adds, and how the two merge and fail apart, is
`test_glider_traffic_route.py`. The studio, the fakes and the client live in
`traffic_harness.py`, shared by both.
"""

from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
import structlog
from sqlalchemy import text
from traffic_harness import (
    ADMIN_URL,
    FakeAdsbLol,
    FakeOgn,
    age_cache,
    forget,
    forget_caches,
    get,
    own_everything,
    source,
    studio,
    usage,
)
from traffic_harness import ADSB_FIXTURE as FIXTURE

from aerset_api import air_traffic as door
from aerset_api import glider_traffic as ogn_door
from aerset_domain import air_traffic
from aerset_domain.persistence.database import build_engine

pytestmark = pytest.mark.usefixtures("requires_database")

CUATRO_VIENTOS = (40.3708, -3.7851)
#: In the same 0,1° cell as Cuatro Vientos, ~9 km away: another studio's shoot.
GETAFE = (40.3201, -3.7002)


@pytest.fixture(autouse=True)
def _own_cache_and_buckets(monkeypatch):
    """Clean caches, buckets nobody else reads, and an OGN that hears nothing."""
    tag = own_everything(monkeypatch)
    monkeypatch.setattr(ogn_door, "_client", FakeOgn().client())
    yield tag
    forget_caches()


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    yield engine
    await engine.dispose()


async def _studio(owner, *, lat, lon):
    return await studio(owner, lat=lat, lon=lon)


async def _forget(owner, d, tag):
    await forget(owner, d, tag)


@pytest_asyncio.fixture
async def cuatro_vientos(owner, _own_cache_and_buckets):
    d = await _studio(owner, lat=CUATRO_VIENTOS[0], lon=CUATRO_VIENTOS[1])
    yield d
    await _forget(owner, d, _own_cache_and_buckets)


def _get(token: str, shoot: str):
    return get(token, shoot)


async def _usage(owner, org: str) -> list:
    return await usage(owner, org, "air_traffic_lookup")


def _age_the_cache(seconds: float) -> None:
    """Move every cached adsb.lol entry `seconds` into the past, as a clock would."""
    age_cache(door.CACHE, seconds)


def _adsb(body: dict) -> dict:
    return source(body, "adsb")


# ---------------------------------------------------------------------------
# What the map receives
# ---------------------------------------------------------------------------


class TestTheAnswer:
    async def test_three_aircraft_near_cuatro_vientos_nearest_first(
        self, cuatro_vientos, monkeypatch
    ):
        fake = FakeAdsbLol()
        monkeypatch.setattr(door, "_client", fake.client())
        response = _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["available"] is True and body["stale"] is False and body["reason"] is None
        mine = _adsb(body)
        assert (mine["available"], mine["stale"], mine["reason"]) == (True, False, None)
        assert body["experimental"] is True
        assert (body["radius_km"], body["ceiling_ft"], body["refresh_s"]) == (15, 10_000, 10)
        assert {a["source"] for a in body["aircraft"]} == {"adsb"}
        assert [(a["category"], a["type_code"]) for a in body["aircraft"]] == [
            ("A1", "P28A"),
            ("A7", None),
            ("A7", None),
        ]
        distances = [a["distance_km"] for a in body["aircraft"]]
        assert distances == sorted(distances) and distances[-1] <= 15
        assert all(a["altitude_kind"] == "pressure" for a in body["aircraft"])
        assert mine["attribution"] == "© adsb.lol contributors, ODbL"
        assert mine["licence_url"] == air_traffic.LICENCE_URL
        # The CELL was asked, not the point: the URL the product sends.
        assert fake.urls == [air_traffic.point_url(air_traffic.cell_of(*CUATRO_VIENTOS))]

    async def test_no_identifier_reaches_the_map_by_key_or_by_value(
        self, cuatro_vientos, monkeypatch
    ):
        monkeypatch.setattr(door, "_client", FakeAdsbLol().client())
        response = _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        for aircraft in response.json()["aircraft"]:
            assert not {"r", "flight", "hex", "squawk", "emergency"} & set(aircraft)
        recorded = json.loads(FIXTURE.read_text())["ac"]
        for item in recorded:
            for key in ("r", "flight", "hex"):
                if item.get(key):
                    assert str(item[key]).strip() not in response.text

    async def test_an_empty_sky_upstream_is_an_empty_LIST_and_nothing_more(
        self, cuatro_vientos, monkeypatch
    ):
        """The sentence is the screen's job (`lib/traffic.ts`); the API says what it got."""
        empty = json.dumps(
            {"ac": [], "msg": "No error", "now": 0, "total": 0, "ctime": 0, "ptime": 0}
        )
        monkeypatch.setattr(door, "_client", FakeAdsbLol(body=empty.encode()).client())
        body = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert body["available"] is True and body["aircraft"] == []

    async def test_a_location_with_no_coordinates_asks_nobody(
        self, owner, monkeypatch, _own_cache_and_buckets
    ):
        d = await _studio(owner, lat=None, lon=None)
        try:
            fake = FakeAdsbLol()
            monkeypatch.setattr(door, "_client", fake.client())
            body = _get(d["token"], d["shoot"]).json()
            assert (body["available"], body["reason"]) == (False, "no_coordinates")
            assert fake.urls == []
            # Both licences travel even when nobody was asked.
            assert [s["source"] for s in body["sources"]] == ["adsb", "ogn"]
        finally:
            await _forget(owner, d, _own_cache_and_buckets)

    async def test_another_studios_shoot_is_a_404(
        self, cuatro_vientos, owner, monkeypatch, _own_cache_and_buckets
    ):
        other = await _studio(owner, lat=GETAFE[0], lon=GETAFE[1])
        try:
            fake = FakeAdsbLol()
            monkeypatch.setattr(door, "_client", fake.client())
            response = _get(cuatro_vientos["token"], other["shoot"])
            assert response.status_code == 404
            assert fake.urls == []
        finally:
            await _forget(owner, other, _own_cache_and_buckets)


class TestTheCache:
    async def test_a_second_look_is_memory_and_leaves_one_row(
        self, cuatro_vientos, owner, monkeypatch
    ):
        fake = FakeAdsbLol()
        monkeypatch.setattr(door, "_client", fake.client())
        first = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        second = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert [a["distance_km"] for a in first["aircraft"]] == [
            a["distance_km"] for a in second["aircraft"]
        ]
        assert len(fake.urls) == 1
        rows = await _usage(owner, cuatro_vientos["org"])
        # One row, with no reference and no price: nothing about the aircraft is kept.
        assert [(r.ref_id, r.cost_nanoeuros) for r in rows] == [(None, None)]

    async def test_a_second_STUDIO_in_the_same_cell_costs_adsb_lol_nothing(
        self, cuatro_vientos, owner, monkeypatch, _own_cache_and_buckets
    ):
        assert air_traffic.cell_of(*GETAFE) == air_traffic.cell_of(*CUATRO_VIENTOS)
        other = await _studio(owner, lat=GETAFE[0], lon=GETAFE[1])
        try:
            fake = FakeAdsbLol()
            monkeypatch.setattr(door, "_client", fake.client())
            mine = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
            theirs = _get(other["token"], other["shoot"]).json()
            assert len(fake.urls) == 1
            # The same superset, filtered for each point: the distances differ.
            assert mine["aircraft"][0]["distance_km"] != theirs["aircraft"][0]["distance_km"]
            assert await _usage(owner, other["org"]) == []
        finally:
            await _forget(owner, other, _own_cache_and_buckets)

    async def test_past_the_ttl_it_asks_again(self, cuatro_vientos, monkeypatch):
        fake = FakeAdsbLol()
        monkeypatch.setattr(door, "_client", fake.client())
        _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        _age_the_cache(door.TTL_SECONDS + 1)
        body = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert len(fake.urls) == 2
        assert body["stale"] is False


class TestTheBrakesDegrade:
    async def test_past_the_studios_bucket_the_last_answer_is_served_with_its_age(
        self, cuatro_vientos, monkeypatch
    ):
        monkeypatch.setattr(door, "TRAFFIC_PER_TENANT", replace(door.TRAFFIC_PER_TENANT, limit=1))
        fake = FakeAdsbLol()
        monkeypatch.setattr(door, "_client", fake.client())
        _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        _age_the_cache(door.TTL_SECONDS + 30)
        response = _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        body = response.json()
        assert len(fake.urls) == 1
        mine = _adsb(body)
        assert (mine["available"], mine["stale"], mine["reason"]) == (True, True, "rate_limited")
        assert body["stale"] is True
        assert len(body["aircraft"]) == 3
        assert mine["age_s"] >= door.TTL_SECONDS + 30
        assert int(response.headers["retry-after"]) > 0

    async def test_past_the_platforms_bucket_with_nothing_held_it_is_unavailable_never_empty(
        self, cuatro_vientos, monkeypatch
    ):
        monkeypatch.setattr(door, "ADSB_LOL_PER_MINUTE", replace(door.ADSB_LOL_PER_MINUTE, limit=0))
        fake = FakeAdsbLol()
        monkeypatch.setattr(door, "_client", fake.client())
        response = _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        body = response.json()
        mine = _adsb(body)
        assert (mine["available"], mine["reason"], body["aircraft"]) == (False, "rate_limited", [])
        assert fake.urls == []
        assert mine["retry_after_s"] and int(response.headers["retry-after"]) > 0

    async def test_the_studios_bucket_is_checked_before_the_platforms_is_spent(
        self, cuatro_vientos, owner, monkeypatch
    ):
        monkeypatch.setattr(door, "TRAFFIC_PER_TENANT", replace(door.TRAFFIC_PER_TENANT, limit=0))
        monkeypatch.setattr(door, "_client", FakeAdsbLol().client())
        _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        async with owner.begin() as conn:
            spent = (
                await conn.execute(
                    text("SELECT count(*) FROM rate_limit WHERE bucket = :b"),
                    {"b": door.ADSB_LOL_PER_MINUTE.prefix},
                )
            ).scalar_one()
        assert spent == 0

    async def test_a_stale_answer_older_than_the_window_is_not_served(
        self, cuatro_vientos, monkeypatch
    ):
        monkeypatch.setattr(door, "TRAFFIC_PER_TENANT", replace(door.TRAFFIC_PER_TENANT, limit=1))
        monkeypatch.setattr(door, "_client", FakeAdsbLol().client())
        _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        _age_the_cache(door.TTL_SECONDS + door.STALE_SECONDS + 1)
        body = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert (_adsb(body)["available"], _adsb(body)["reason"]) == (False, "rate_limited")


class TestAnUpstream429StopsThisProcessAsking:
    async def test_the_429_is_unavailable_and_the_next_look_does_not_reach_adsb_lol(
        self, cuatro_vientos, owner, monkeypatch
    ):
        fake = FakeAdsbLol(status=429)
        monkeypatch.setattr(door, "_client", fake.client())
        first = _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        assert (_adsb(first.json())["available"], _adsb(first.json())["reason"]) == (
            False,
            "upstream_busy",
        )
        assert int(first.headers["retry-after"]) == door.COOLDOWN_AFTER_429_S
        second = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert _adsb(second)["reason"] == "upstream_busy"
        assert len(fake.urls) == 1
        # The call that was refused was still a call.
        assert len(await _usage(owner, cuatro_vientos["org"])) == 1

    async def test_with_an_answer_held_the_429_serves_it_stale(self, cuatro_vientos, monkeypatch):
        monkeypatch.setattr(door, "_client", FakeAdsbLol().client())
        _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        _age_the_cache(door.TTL_SECONDS + 1)
        monkeypatch.setattr(door, "_client", FakeAdsbLol(status=429).client())
        body = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        mine = _adsb(body)
        assert (mine["available"], mine["stale"], mine["reason"]) == (True, True, "upstream_busy")
        assert len(body["aircraft"]) == 3

    async def test_after_the_cooldown_it_asks_again(self, cuatro_vientos, monkeypatch):
        fake = FakeAdsbLol(status=429)
        monkeypatch.setattr(door, "_client", fake.client())
        _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        door.CACHE.cooldown_until = time.monotonic() - 1
        fake.status = 200
        body = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert _adsb(body)["available"] is True and len(fake.urls) == 2


class TestAFailureIsNeverAnEmptySky:
    @pytest.mark.parametrize(
        "fake",
        [
            FakeAdsbLol(fail=True),
            FakeAdsbLol(status=502),
            FakeAdsbLol(body=b"<html>maintenance</html>"),
            FakeAdsbLol(body=b'{"msg": "No error"}'),
        ],
        ids=["down", "502", "not-json", "no-ac"],
    )
    async def test_it_is_unavailable_and_not_cached(self, cuatro_vientos, monkeypatch, fake):
        fake.urls = []
        monkeypatch.setattr(door, "_client", fake.client())
        body = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert (_adsb(body)["available"], _adsb(body)["reason"], body["aircraft"]) == (
            False,
            "upstream_unavailable",
            [],
        )
        assert len(door.CACHE) == 0


class TestNothingIsKept:
    async def test_no_log_line_carries_a_position(self, cuatro_vientos, monkeypatch):
        monkeypatch.setattr(door, "_client", FakeAdsbLol().client())
        with structlog.testing.capture_logs() as logs:
            _get(cuatro_vientos["token"], cuatro_vientos["shoot"])
        mine = [e for e in logs if str(e.get("event", "")).startswith("air_traffic")]
        assert any(e["event"] == "air_traffic_upstream" for e in mine)
        recorded = json.loads(FIXTURE.read_text())["ac"]
        positions = {str(item["lat"]) for item in recorded} | {
            str(item["lon"]) for item in recorded
        }
        for entry in mine:
            assert not {"lat", "lon", "aircraft_list"} & set(entry)
            assert not any(p in repr(entry) for p in positions)

    async def test_the_answer_says_when_adsb_lol_answered(self, cuatro_vientos, monkeypatch):
        monkeypatch.setattr(door, "_client", FakeAdsbLol().client())
        before = datetime.now(UTC)
        body = _get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert datetime.fromisoformat(_adsb(body)["fetched_at"]) >= before - timedelta(seconds=1)
        assert _adsb(body)["age_s"] == 0
