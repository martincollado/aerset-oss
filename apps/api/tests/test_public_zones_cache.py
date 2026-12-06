# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public zone map stops being a free proxy against ENAIRE — carril D1 (#261).

`GET /v1/geo/public/zones` was one request to `servais.enaire.es` per call, with
no cache and no bucket. ADR-055 («El ritmo», point 1) names it as the first thing
to close before `api.lowlevel.now` resolves outside the VPN, because a published
hostname turns that route into an unlimited proxy in front of a third party whose
data this product has **no reuse authorisation for** (README ADR-012).

What is pinned here is the six properties that reading the code cannot establish,
and the order of the first three IS the design:

1. **A repeated viewport does not reach servAIS**, and neither does a viewport
   that merely falls in the same grid cell — which is the only reason the cache
   hits at all, since both callers send full-precision floats (the web out of
   MapLibre's `getBounds()`, the phone out of a GPS fix).
2. **The box sent upstream CONTAINS the one that was asked for.** Snapping outward
   is what makes the answer a superset; snapping inward would drop a polygon at
   the edge of somebody's viewport, and a zone that is not painted is the one lie
   this screen must never tell.
3. **The bucket counts OUTBOUND calls, not requests.** A cache hit spends nothing,
   and that is asserted against a counting double rather than described: move the
   traffic light in front of the cache lookup, or take the cache out, and
   `test_a_hit_spends_nothing_from_either_window` goes red.
4. **Past the cap it DEGRADES and never cuts.** A global 429 on the public map is
   the product's off switch handed over — `NO_LIMIT_WITH_REASON` has said so since
   #88 — so what comes back is the last known answer for that box, or
   `available: false`, always with `Retry-After` and always with status 200.
5. **The bounds are real.** The cache cannot be used to fill the pod: both the
   vertex budget and the entry ceiling evict, and an entry bigger than the whole
   budget is simply not kept.
6. **A dead servAIS still fails towards «no lo sé»**, never towards «no hay
   zonas», which is the property the route had before any of this and the one it
   would have been easiest to lose.

## No network, ever, and mostly no database either

servAIS is a double (`_ServAIS`), so nothing here depends on somebody else's
service being up — the numbers that justify the TTL and the caps were measured
against the real one on 2026-09-11 and live in `zone_cache.py` and in the
registry, which is where a measurement belongs.

The traffic light is a double too (`_Counter`), and that is not a shortcut: what
these tests assert about it is WHO SPENDS A PLACE IN THE BUCKET, which is a
property of the order of three lines in the route and not of PostgreSQL. The real
`app_rate_hit_window` — the counter surviving a rollback, the real countdown, the
grants — is `test_rate_limit_api.py`'s subject and is not re-tested here. One test
at the bottom does go through the real table, because «the route degrades with a
bucket that is genuinely full» is the one claim the double cannot make; it skips,
never passes in silence, when the local stack is not up.
"""

from __future__ import annotations

import os
from typing import Any, ClassVar

import httpx2
import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api import deps, zone_cache
from aerset_api.main import app
from aerset_api.routes import geo
from aerset_domain.language import DEFAULT_LOCALE
from aerset_domain.messages import refusal
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.rate_limits import ZONES_ENAIRE_PER_HOUR, ZONES_ENAIRE_PER_MINUTE

#: The REAL client, kept before anything swaps it. `geo.py` reaches httpx2 through
#: the module, so a double installed for the route is installed for this file too —
#: and the ASGI driver below is itself an `httpx2.AsyncClient`. `test_rate_limit_api.py`
#: keeps the same handle for the same reason.
_RealClient = httpx2.AsyncClient

ADMIN_URL = os.getenv(
    "ADMIN_DATABASE_URL", "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset"
)
APP_URL = os.getenv(
    "DATABASE_URL", "postgresql+asyncpg://aerset_app:aerset_app@localhost:5433/aerset"
)

#: A box the size the phone asks for (`ZONE_BOX_DEGREES` = 0,05 in
#: `apps/mobile/src/fly/point.ts`), around Santander, with the kind of decimals a
#: GPS fix really produces. Its snapped cell is `(868, 870, -77, -75)`, i.e.
#: 43,40..43,50 by -3,85..-3,75 — measured against servAIS on 2026-09-11: 5 zones,
#: 28.819 bytes, the same five the unsnapped box returns.
SANTANDER = {"north": 43.4925, "south": 43.4425, "east": -3.7649, "west": -3.8149}

#: The same piece of map as somebody else's viewport would frame it: different
#: floats, same cell. This is the pair that says whether the key was chosen well.
SANTANDER_NEARBY = {"north": 43.4931, "south": 43.4402, "east": -3.7502, "west": -3.8500}


def _ring(west: float, south: float, east: float, north: float) -> list[list[list[float]]]:
    """One rectangular ring, LON FIRST — which is what servAIS returns with
    `outSR=4326` and the order this repository has already got wrong once."""
    return [[[west, south], [east, south], [east, north], [west, north], [west, south]]]


def _zone(name: str, *, west: float, south: float, east: float, north: float) -> dict:
    return {
        "attributes": {
            "name": name,
            "type": "REQ_AUTHORIZATION",
            "lower": 0.0,
            "lowerReference": "AGL",
            "upper": 120.0,
            "upperReference": "AGL",
            "uom": "M",
            "message": " Coordinación previa ",
            # The real value measured on 2026-09-11 for every Santander zone. It is
            # what the TTL is argued from, so it is the value the double carries.
            "updateDateTime": "2026-06-08T10:30:47",
        },
        "geometry": {"rings": _ring(west, south, east, north)},
    }


#: One zone over the requested box and one clearly outside it but inside the
#: snapped cell — which is what the superset the cache holds really looks like.
INSIDE = _zone("SANTANDER/Seve Ballesteros", west=-3.80, south=43.46, east=-3.78, north=43.48)
OUTSIDE = _zone("ESQUINA NOROESTE", west=-3.849, south=43.401, east=-3.841, north=43.409)


class _Answer:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


class _ServAIS:
    """A servAIS that counts its calls and remembers the boxes it was asked for.

    It is installed over `geo.httpx2.AsyncClient` with `monkeypatch`, so it is
    undone even when a test fails — the existing airspace test does the same swap
    by hand and puts it back in a `finally`.
    """

    calls: ClassVar[list[dict]] = []
    payload: ClassVar[dict] = {"features": [INSIDE, OUTSIDE]}
    #: When set, every call raises it, which is how «servAIS is down» is said.
    explodes: ClassVar[Exception | None] = None

    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    async def __aenter__(self) -> _ServAIS:
        return self

    async def __aexit__(self, *a: Any) -> bool:
        return False

    async def get(self, url: str, params: dict | None = None) -> _Answer:
        type(self).calls.append(dict(params or {}))
        if type(self).explodes is not None:
            raise type(self).explodes
        return _Answer(type(self).payload)

    @classmethod
    def reset(cls, payload: dict | None = None) -> None:
        cls.calls = []
        cls.explodes = None
        cls.payload = payload if payload is not None else {"features": [INSIDE, OUTSIDE]}


class _Row:
    def __init__(self, hits: int, reset_seconds: int) -> None:
        self.hits = hits
        self.reset_seconds = reset_seconds


class _Result:
    def __init__(self, row: _Row) -> None:
        self._row = row

    def one(self) -> _Row:
        return self._row


class _Counter:
    """The traffic light, counting for real and in memory.

    It plays the session AND the factory, because that is the shape `hit_limit`
    accepts: anything that is not an `AsyncSession` is called to open one. What
    matters for these tests is that `counts[bucket]` only moves when the route
    really asks, which is the assertion the ordering rests on.
    """

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def start_full(self, prefix: str, limit: int) -> None:
        """Leave a bucket already at its cap, so the next hit is over it."""
        self.counts[prefix] = limit

    def __call__(self) -> _Counter:
        return self

    async def __aenter__(self) -> _Counter:
        return self

    async def __aexit__(self, *a: Any) -> bool:
        return False

    async def execute(self, statement: Any, params: dict) -> _Result:
        bucket = params["b"]
        self.counts[bucket] = self.counts.get(bucket, 0) + 1
        return _Result(_Row(self.counts[bucket], int(params["v"])))

    async def commit(self) -> None:
        return None


@pytest.fixture
def servais(monkeypatch: pytest.MonkeyPatch) -> type[_ServAIS]:
    _ServAIS.reset()
    monkeypatch.setattr(geo.httpx2, "AsyncClient", _ServAIS)
    return _ServAIS


@pytest.fixture
def counter() -> _Counter:
    return _Counter()


@pytest.fixture(autouse=True)
def empty_cache():
    """The cache is a module global, so a test that inherits one is a test that
    depends on the order the suite runs in."""
    zone_cache.ZONES.clear()
    yield
    zone_cache.ZONES.clear()


@pytest.fixture
def ask(counter: _Counter):
    """Drive the real ASGI stack, with the counting double as the session.

    `deps.get_session` is what the route asks for — it needs one only to reach the
    traffic light, which is why a cache hit never touches it.
    """

    async def _ask(**box: float | str) -> httpx2.Response:
        async def _session():
            yield counter

        app.dependency_overrides[deps.get_session] = _session
        try:
            async with _RealClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://pruebas"
            ) as client:
                query = "&".join(f"{name}={value}" for name, value in box.items())
                return await client.get(f"/v1/geo/public/zones?{query}")
        finally:
            app.dependency_overrides.clear()

    return _ask


class TestARepeatedViewportNeverReachesServAIS:
    async def test_the_second_identical_request_is_answered_from_memory(self, ask, servais) -> None:
        first = await ask(**SANTANDER)
        second = await ask(**SANTANDER)

        assert first.status_code == 200 and second.status_code == 200
        assert first.json()["zones"] == second.json()["zones"]
        assert len(servais.calls) == 1, "the same viewport asked ENAIRE twice"

    async def test_a_different_box_in_the_same_cell_is_also_a_hit(self, ask, servais) -> None:
        """**The test that says whether the KEY was chosen well.**

        Both callers send floats that never repeat: the web builds the query from
        MapLibre's `getBounds()` and the phone from a GPS fix. A cache keyed on the
        box as it arrives would be a cache with a hit rate of zero — it would pass
        the test above and buy nothing in production. What makes it hit is that the
        box is snapped to the grid first, so remove `zone_cache.snap` from the
        route and this goes red while everything else stays green.
        """
        await ask(**SANTANDER)
        answer = await ask(**SANTANDER_NEARBY)

        assert answer.status_code == 200
        assert len(servais.calls) == 1
        assert zone_cache.ZONES.hits == 1

    async def test_a_box_in_another_cell_is_a_miss(self, ask, servais) -> None:
        """The other half: the cache must not answer for a place nobody asked about."""
        await ask(**SANTANDER)
        await ask(north=40.45, south=40.40, east=-3.67, west=-3.72)

        assert len(servais.calls) == 2

    async def test_it_goes_out_again_once_the_ttl_has_passed(self, ask, servais) -> None:
        """Ten minutes, which is `TTL_SECONDS` and the same figure
        `apps/web/src/pages/api/zonas.ts` has been sending as `max-age` since
        2026-08-05. The entry is aged by hand rather than by waiting."""
        await ask(**SANTANDER)
        key = zone_cache.snap(**SANTANDER)
        entry = zone_cache.ZONES.look_up(key)
        assert entry is not None
        zone_cache.ZONES.store(
            key,
            entry.zones,
            vertices=entry.vertices,
            now=entry.stored_at - zone_cache.TTL_SECONDS - 1,
        )

        await ask(**SANTANDER)
        assert len(servais.calls) == 2

    async def test_the_box_sent_upstream_contains_the_one_asked_for(self, ask, servais) -> None:
        """Outward, never inward. A snapped box that cut a corner off the viewport
        would drop the polygon somebody is standing next to, which is the one
        failure this whole route exists to avoid."""
        await ask(**SANTANDER)

        west, south, east, north = (float(n) for n in servais.calls[0]["geometry"].split(","))
        assert west <= SANTANDER["west"] and south <= SANTANDER["south"]
        assert east >= SANTANDER["east"] and north >= SANTANDER["north"]
        assert servais.calls[0]["geometryType"] == "esriGeometryEnvelope"
        # And the projection, which is not decoration: without it servAIS answers in
        # Web Mercator and the polygon lands in the Gulf of Guinea.
        assert servais.calls[0]["outSR"] == 4326


class TestWhatComesBackIsTheCallersOwnViewport:
    async def test_a_zone_of_the_superset_outside_the_box_is_not_served(self, ask, servais) -> None:
        """The cache holds the snapped superset; the caller gets their own box.

        Without this the snapping would be visible as polygons appearing outside
        the map somebody is looking at — measured on the real service: a phone box
        over Madrid returns 13 zones and its snapped cell 20.
        """
        answer = await ask(**SANTANDER)

        names = [zone["name"] for zone in answer.json()["zones"]]
        assert names == ["SANTANDER/Seve Ballesteros"]
        # …and the one left out really is in the cache, so what is being asserted
        # is the filter and not an empty superset.
        entry = zone_cache.ZONES.look_up(zone_cache.snap(**SANTANDER))
        assert entry is not None and len(entry.zones) == 2

    async def test_the_fields_are_the_ones_the_map_paints(self, ask, servais) -> None:
        """servAIS's keys are lowercase. Reading them capitalised named every zone
        «Zona UAS» with no limits, and nothing went red — so the assembled values
        are pinned here rather than trusted."""
        zone = (await ask(**SANTANDER)).json()["zones"][0]

        assert zone["kind"] == "REQ_AUTHORIZATION"
        assert zone["lower_limit"] == "0 M AGL"
        assert zone["upper_limit"] == "120 M AGL"
        assert zone["message"] == "Coordinación previa"
        assert zone["updated_at"] == "2026-06-08T10:30:47"

    async def test_the_cap_counts_what_matched_and_not_what_was_fetched(self, ask, servais) -> None:
        """`truncated` has always meant «your box has more zones than fit».

        It is computed after the filter on purpose: cutting at `MAX_ZONES` on the
        way in, over a box bigger than the caller's, could keep 120 polygons that
        are not over their viewport and drop the one they are inside.
        """
        many = [
            _zone(f"ZONA {n}", west=-3.80, south=43.46, east=-3.78, north=43.48)
            for n in range(geo.MAX_ZONES + 3)
        ]
        servais.reset({"features": [*many, OUTSIDE]})

        body = (await ask(**SANTANDER)).json()
        assert body["truncated"] is True
        assert len(body["zones"]) == geo.MAX_ZONES

        servais.reset({"features": [INSIDE, *([OUTSIDE] * 200)]})
        zone_cache.ZONES.clear()
        body = (await ask(**SANTANDER)).json()
        assert body["truncated"] is False, "zones outside the viewport must not truncate it"
        assert len(body["zones"]) == 1


class TestTheBucketCountsCallsToENAIREAndNotRequests:
    async def test_a_miss_spends_one_place_in_each_window(self, ask, servais, counter) -> None:
        await ask(**SANTANDER)

        assert counter.counts == {
            ZONES_ENAIRE_PER_MINUTE.prefix: 1,
            ZONES_ENAIRE_PER_HOUR.prefix: 1,
        }

    async def test_a_hit_spends_nothing_from_either_window(self, ask, servais, counter) -> None:
        """**The sonda of the whole order**, and the reason the cap is affordable.

        What is being bounded is how hard this product can hammer somebody else's
        server, so what the bucket has to count is the OUTBOUND call. If the
        traffic light moved in front of the cache lookup — the obvious arrangement,
        and the wrong one — a warm map would spend the platform's allowance on work
        that never left the process, and sixty people looking at the same town
        would degrade each other for nothing. Checked by moving it: with the
        limiter first, this test is the one that falls.
        """
        await ask(**SANTANDER)
        await ask(**SANTANDER)
        await ask(**SANTANDER_NEARBY)

        assert counter.counts[ZONES_ENAIRE_PER_MINUTE.prefix] == 1
        assert counter.counts[ZONES_ENAIRE_PER_HOUR.prefix] == 1
        assert len(servais.calls) == 1

    async def test_a_refusal_for_too_wide_an_area_spends_nothing_either(
        self, ask, servais, counter
    ) -> None:
        """«El tope va DESPUÉS del 404»: capping a branch that costs nothing adds
        the work the cap exists to avoid. Here the branch is the 4xx for a viewport
        bigger than `MAX_ZONE_BBOX_DEGREES`, which never reaches ENAIRE."""
        answer = await ask(north=44.0, south=41.0, east=-3.0, west=-6.0)

        assert answer.status_code >= 400
        assert counter.counts == {}
        assert servais.calls == []


class TestPastTheCapItDegradesAndNeverCuts:
    async def test_with_nothing_cached_it_answers_available_false_and_not_429(
        self, ask, servais, counter
    ) -> None:
        """A global cut on the public map is the product's off switch handed over —
        `NO_LIMIT_WITH_REASON` has argued that since #88 — so the refusal is a
        state and not a status. `available: false` is what the map already paints
        as «no lo sé», and it is never «no hay zonas»."""
        counter.start_full(ZONES_ENAIRE_PER_MINUTE.prefix, ZONES_ENAIRE_PER_MINUTE.limit)

        answer = await ask(**SANTANDER)

        assert answer.status_code == 200
        body = answer.json()
        assert body["available"] is False
        assert body["zones"] == []
        assert servais.calls == [], "the cap has to stop the call, not follow it"
        assert answer.headers["retry-after"].isdigit()
        assert 1 <= int(answer.headers["retry-after"]) <= ZONES_ENAIRE_PER_MINUTE.window_s

    async def test_with_something_cached_it_serves_the_last_known_answer(
        self, ask, servais, counter
    ) -> None:
        """Degrading to a stale answer beats degrading to nothing, and it is honest:
        these are ENAIRE's polygons carrying ENAIRE's own date, which the response
        shows. The entry is aged past its TTL so that what is exercised is the
        stale path and not a plain hit."""
        await ask(**SANTANDER)
        key = zone_cache.snap(**SANTANDER)
        entry = zone_cache.ZONES.look_up(key)
        assert entry is not None
        zone_cache.ZONES.store(
            key,
            entry.zones,
            vertices=entry.vertices,
            now=entry.stored_at - zone_cache.TTL_SECONDS - 1,
        )
        counter.start_full(ZONES_ENAIRE_PER_HOUR.prefix, ZONES_ENAIRE_PER_HOUR.limit)
        servais.reset()

        answer = await ask(**SANTANDER)

        assert answer.status_code == 200
        body = answer.json()
        assert body["available"] is True
        assert [zone["name"] for zone in body["zones"]] == ["SANTANDER/Seve Ballesteros"]
        assert servais.calls == []
        assert answer.headers["retry-after"].isdigit()

    async def test_the_hour_window_is_looked_at_after_the_minute_one(
        self, ask, servais, counter
    ) -> None:
        """In series, `_frenar_al_proveedor`'s reason: a call already refused by the
        burst window never existed for ENAIRE and has no business spending the
        hour's allowance, which is what keeps the hour counter comparable with what
        really went out."""
        counter.start_full(ZONES_ENAIRE_PER_MINUTE.prefix, ZONES_ENAIRE_PER_MINUTE.limit)

        await ask(**SANTANDER)

        assert ZONES_ENAIRE_PER_HOUR.prefix not in counter.counts


class TestADeadServAISStillFailsTowardsNoLoSe:
    async def test_with_nothing_cached_it_is_available_false(self, ask, servais) -> None:
        servais.explodes = httpx2.ConnectError("servais down")

        body = (await ask(**SANTANDER)).json()

        assert body["available"] is False
        assert body["zones"] == []
        assert body["viewer_url"].startswith("https://drones.enaire.es")

    async def test_with_something_cached_the_last_known_answer_wins(self, ask, servais) -> None:
        await ask(**SANTANDER)
        key = zone_cache.snap(**SANTANDER)
        entry = zone_cache.ZONES.look_up(key)
        assert entry is not None
        zone_cache.ZONES.store(
            key,
            entry.zones,
            vertices=entry.vertices,
            now=entry.stored_at - zone_cache.TTL_SECONDS - 1,
        )
        servais.explodes = httpx2.ConnectError("servais down")

        body = (await ask(**SANTANDER)).json()

        assert body["available"] is True
        assert len(body["zones"]) == 1


class TestTheCacheCannotBeUsedToFillThePod:
    """The bounds, on the cache itself — no route and no HTTP.

    A cache with a TTL and no ceiling is a memory leak with a schedule: every
    distinct box is an entry, the boxes are attacker-chosen, and the pod's limit
    is 640Mi (`infra/kustomize/base/api/deployment.yaml`).
    """

    def test_the_vertex_budget_evicts_the_least_recently_used(self) -> None:
        cache = zone_cache.ZoneCache()
        half = zone_cache.VERTEX_BUDGET // 2 + 1
        cache.store((0, 1, 0, 1), ["old"], vertices=half)
        cache.store((2, 3, 2, 3), ["new"], vertices=half)

        assert cache.look_up((0, 1, 0, 1)) is None
        assert cache.look_up((2, 3, 2, 3)) is not None
        assert cache.vertices <= zone_cache.VERTEX_BUDGET

    def test_reading_an_entry_saves_it_from_the_next_eviction(self) -> None:
        """LRU and not FIFO: what is thrown away is what nobody is looking at."""
        cache = zone_cache.ZoneCache()
        third = zone_cache.VERTEX_BUDGET // 3
        cache.store((0, 1, 0, 1), ["a"], vertices=third)
        cache.store((2, 3, 2, 3), ["b"], vertices=third)
        cache.look_up((0, 1, 0, 1))
        cache.store((4, 5, 4, 5), ["c"], vertices=third + 10)

        assert cache.look_up((0, 1, 0, 1)) is not None
        assert cache.look_up((2, 3, 2, 3)) is None

    def test_the_entry_ceiling_bites_where_the_budget_cannot(self) -> None:
        """Thousands of tiny boxes never spend the vertex budget, which is why
        there are two ceilings and not one."""
        cache = zone_cache.ZoneCache()
        for n in range(zone_cache.MAX_ENTRIES + 25):
            cache.store((n, n + 1, n, n + 1), ["one"], vertices=1)

        assert len(cache) == zone_cache.MAX_ENTRIES
        assert cache.look_up((0, 1, 0, 1)) is None

    def test_an_entry_bigger_than_the_whole_budget_is_not_kept(self) -> None:
        """It would evict everything and then sit there alone. Unreachable today —
        the widest viewport measured 11.731 vertices against a budget of 200.000 —
        and it exists so that raising `MAX_ZONES` cannot turn this into a cache of
        one entry without anybody noticing."""
        cache = zone_cache.ZoneCache()
        cache.store((0, 1, 0, 1), ["huge"], vertices=zone_cache.VERTEX_BUDGET + 1)

        assert len(cache) == 0

    def test_an_entry_past_the_stale_window_is_forgotten(self) -> None:
        """The stale fallback is bounded. An entry nobody evicts must not outlive an
        AIRAC roll-over just because the box stopped being asked for."""
        cache = zone_cache.ZoneCache()
        cache.store((0, 1, 0, 1), ["old"], vertices=10, now=0.0)

        assert cache.look_up((0, 1, 0, 1), now=zone_cache.STALE_SECONDS - 1) is not None
        assert cache.look_up((0, 1, 0, 1), now=zone_cache.STALE_SECONDS + 1) is None
        assert len(cache) == 0

    def test_a_stale_entry_is_never_reported_as_fresh(self) -> None:
        cache = zone_cache.ZoneCache()
        cache.store((0, 1, 0, 1), ["old"], vertices=10, now=0.0)
        entry = cache.look_up((0, 1, 0, 1), now=zone_cache.TTL_SECONDS + 1)

        assert entry is not None
        assert entry.is_fresh(zone_cache.TTL_SECONDS + 1) is False
        # And it counts as a miss, because a stale entry is one that is about to
        # cost a call to servAIS.
        assert cache.hits == 0 and cache.misses == 1


class TestTheGridSnapsOutwardsAndNowhereElse:
    @pytest.mark.parametrize(
        "box",
        [
            SANTANDER,
            SANTANDER_NEARBY,
            {"north": 0.0, "south": 0.0, "east": 0.0, "west": 0.0},
            {"north": -40.0, "south": -40.02, "east": 179.99, "west": 179.97},
        ],
    )
    def test_the_snapped_box_contains_the_one_asked_for(self, box: dict) -> None:
        north, south, east, west = zone_cache.degrees(zone_cache.snap(**box))

        assert north >= box["north"] and south <= box["south"]
        assert east >= box["east"] and west <= box["west"]

    def test_a_box_already_on_the_grid_snaps_to_itself(self) -> None:
        north, south, east, west = zone_cache.degrees(
            zone_cache.snap(north=43.5, south=43.45, east=-3.75, west=-3.80)
        )

        assert (north, south, east, west) == (43.5, 43.45, -3.75, -3.8)

    def test_the_key_is_integers_and_carries_no_float_noise(self) -> None:
        """`-77 * 0.05` is `-3.8500000000000005`. A key that depends on the last bit
        of a float is a key that sometimes misses itself, which is the failure this
        cache is built to avoid."""
        key = zone_cache.snap(**SANTANDER)

        assert key == (868, 870, -77, -75)
        assert all(isinstance(index, int) for index in key)
        assert zone_cache.degrees(key)[3] == -3.85


# ---------------------------------------------------------------------------
# The one claim the doubles cannot make
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def factory():
    engine = build_engine(APP_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"app role not reachable: {exc}")
    yield build_session_factory(engine)
    await engine.dispose()


@pytest_asyncio.fixture
async def full_bucket(factory):
    """The real minute bucket, left at its cap and cleaned up as the OWNER.

    The application role has no `DELETE` on `rate_limit` (migration 0098) — a
    traffic light whoever counts it can reset is not a traffic light — so the
    cleanup goes through the admin URL, which is also what
    `test_rate_limit_api.py` does.
    """
    bucket = ZONES_ENAIRE_PER_MINUTE.prefix
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM rate_limit WHERE bucket = :b"), {"b": bucket})
            await conn.execute(
                text("INSERT INTO rate_limit (bucket, count, window_start) VALUES (:b, :c, now())"),
                {"b": bucket, "c": ZONES_ENAIRE_PER_MINUTE.limit},
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield bucket
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM rate_limit WHERE bucket = :b"), {"b": bucket})
    await engine.dispose()


class TestTheRefusalSpeaksTheReadersLanguageAndTheCacheDoesNot:
    """The locale asymmetry of wave 82 (lane c), and the half that had to be pinned.

    This route has exactly ONE refusal — `map_query.area_too_wide` — and it came
    back in `DEFAULT_LOCALE` **because the route carries no principal**, which is
    true and was never a reason: its sister `GET /v1/public/spots` carries no
    principal either and has taken `locale` as a query parameter since #226.

    Two properties, and the second is the one worth a test rather than a comment:
    the words follow the reader, and **the CACHE KEY does not**. The payload is
    ENAIRE's geometry and has no language in it, so a locale inside
    `zone_cache.snap` would multiply every entry of a memory-bounded cache by the
    number of languages to store byte-identical answers, i.e. it would halve the
    hit rate the order of the three steps exists to produce.
    """

    #: Wider than `MAX_ZONE_BBOX_DEGREES` on the north-south side, which is the only
    #: way to reach this route's single refusal.
    TOO_WIDE: ClassVar[dict[str, float]] = {
        "north": 44.5,
        "south": 42.5,
        "east": -3.7649,
        "west": -3.8149,
    }

    async def test_the_refusal_comes_back_in_the_locale_that_was_asked_for(self, ask) -> None:
        spanish = await ask(**self.TOO_WIDE, locale="es")
        english = await ask(**self.TOO_WIDE, locale="en")

        assert spanish.status_code == 422 and english.status_code == 422
        assert spanish.json()["code"] == "map_query.area_too_wide"
        assert english.json()["code"] == "map_query.area_too_wide"
        assert spanish.json()["detail"] != english.json()["detail"], (
            "the locale is being accepted and dropped — the shape of a parameter that "
            "looks wired and is not"
        )
        assert spanish.json()["detail"] == refusal("map_query.area_too_wide", "es")
        assert english.json()["detail"] == refusal("map_query.area_too_wide", "en")

    async def test_no_locale_at_all_answers_exactly_what_it_answered_before(self, ask) -> None:
        """Additive by the contract's rule: a client that has never heard of the
        parameter is not a client that gets a different answer."""
        bare = await ask(**self.TOO_WIDE)
        assert bare.json()["detail"] == refusal("map_query.area_too_wide", DEFAULT_LOCALE)

    async def test_an_unknown_locale_folds_to_spanish_and_does_not_refuse(self, ask) -> None:
        """`route_locale` and not `resolve`: what arrives is a query string on an
        unauthenticated address, so an unknown value may not cost anybody their
        message and may not write a line per request either."""
        for value in ("de", "zz-ZZ", "", "../../etc/passwd"):
            answer = await ask(**self.TOO_WIDE, locale=value)
            assert answer.status_code == 422, f"{value!r} became a validation error of its own"
            assert answer.json()["detail"] == refusal("map_query.area_too_wide", DEFAULT_LOCALE)

    async def test_the_locale_is_NOT_part_of_the_cache_key(self, ask, servais) -> None:
        """The property a comment cannot hold: the second reader, in another
        language, is answered from memory and ENAIRE is asked ONCE.

        Put `locale` into `zone_cache.snap` and this goes red with two calls.
        """
        first = await ask(**SANTANDER, locale="es")
        second = await ask(**SANTANDER, locale="en")

        assert first.status_code == 200 and second.status_code == 200
        assert len(servais.calls) == 1, (
            "the locale reached the cache key: two languages over the same box asked "
            "ENAIRE twice for byte-identical geometry"
        )
        assert first.json() == second.json(), "the payload is geometry and carries no language"

    async def test_a_refused_box_never_reaches_the_cache_or_the_bucket(
        self, ask, servais, counter
    ) -> None:
        """Which is why the locale can travel on this route at all: the refusal is
        raised before anything is snapped, counted or stored."""
        await ask(**self.TOO_WIDE, locale="en")

        assert servais.calls == []
        assert counter.counts == {}, "a box that was refused spent a place in the bucket"
        # Read through the public door rather than the private dict: an entry that
        # existed would be visible here, and nothing else about the cache is asserted.
        assert zone_cache.ZONES.look_up(zone_cache.snap(**self.TOO_WIDE)) is None


class TestAgainstTheRealTrafficLight:
    async def test_a_genuinely_full_bucket_degrades_the_map_without_cutting_it(
        self, factory, full_bucket, servais
    ) -> None:
        """End to end through `app_rate_hit_window`, which is the only thing here
        that the counting double cannot speak for: that the bucket this route names
        really exists in the database, really counts past its cap, and that the
        answer is a 200 with a state rather than a 429.

        **The bucket is GLOBAL**, because there is no identity to key it by — that
        is the whole point of this cap — so there is no random suffix to isolate
        this test with. The row is created and removed by `full_bucket` instead,
        and the session sweep in `conftest.py` is the second net under it.
        """
        async with factory() as session:

            async def _session():
                yield session

            app.dependency_overrides[deps.get_session] = _session
            try:
                async with _RealClient(
                    transport=httpx2.ASGITransport(app=app), base_url="http://pruebas"
                ) as client:
                    answer = await client.get(
                        "/v1/geo/public/zones?north=43.4925&south=43.4425&east=-3.7649&west=-3.8149"
                    )
            finally:
                app.dependency_overrides.clear()

        assert answer.status_code == 200, "a rate limit must not take the public map down"
        assert answer.json()["available"] is False
        assert servais.calls == [], "the cap did not stop the call to ENAIRE"
        assert 1 <= int(answer.headers["retry-after"]) <= ZONES_ENAIRE_PER_MINUTE.window_s
