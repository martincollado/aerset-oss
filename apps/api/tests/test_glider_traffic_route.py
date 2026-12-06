# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Open Glider Network behind `GET /v1/shoots/{id}/traffic` (#304), against a real PostgreSQL.

The OGN gateway and its Devices Database are substituted at ONE name,
`glider_traffic._client`, by a transport that serves the RECORDED answers of
`fixtures/ogn/` (the gateway around Fuentemilanos and Algodonales on 2026-09-23,
and the DDB's answer about their devices, identifiers replaced — see
`scripts/record_ogn_fixture.py`); adsb.lol is substituted at `air_traffic._client`
as in `test_air_traffic_route.py`. What runs for real: the route, the principal
from a session row, the RLS context, the buckets, the usage rows, both caches and
the privacy memory. What is asserted:

- **what OGN adds reaches the map**, labelled `ogn`, and nothing that identifies a
  device, a pilot or a receiver does;
- **the privacy choices**: a device whose owner set «do not track me» in the DDB is
  not drawn; when the DDB cannot be read, what carries an id is NOT drawn and the
  source says `privacy_unverified`; a checked choice is not asked for again;
- **the SafeSky relays are dropped**;
- **each source fails on its own**: OGN down leaves adsb.lol drawn and the other
  way round, both down is `all_sources_unavailable`, and each has its own buckets;
- **the merge**: an aircraft both networks hear is drawn once, a glider is not;
- **nothing is kept**: usage rows without reference, no position or id in the logs.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import replace

import pytest
import pytest_asyncio
import structlog
from sqlalchemy import text
from traffic_harness import (
    ADMIN_URL,
    OGN_FIXTURES,
    FakeAdsbLol,
    FakeOgn,
    age_cache,
    forget,
    forget_caches,
    get,
    ogn_fixture,
    own_everything,
    source,
    studio,
    usage,
)

from aerset_api import air_traffic as adsb_door
from aerset_api import glider_traffic as door
from aerset_domain import air_traffic, glider_traffic
from aerset_domain.persistence.database import build_engine

pytestmark = pytest.mark.usefixtures("requires_database")

FUENTEMILANOS = (40.8886, -4.2375)
ALGODONALES = (36.8967, -5.4051)
CUATRO_VIENTOS = (40.3708, -3.7851)
#: The recorded glider inside Fuentemilanos' 15 km, and its (synthetic) FLARM id.
GLIDER_DEVICE = "0FF001"

EMPTY_ADSB = json.dumps({"ac": [], "msg": "No error", "now": 0, "total": 0}).encode()


@pytest.fixture(autouse=True)
def _own(monkeypatch):
    tag = own_everything(monkeypatch)
    yield tag
    forget_caches()


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def fuentemilanos(owner, _own):
    d = await studio(owner, lat=FUENTEMILANOS[0], lon=FUENTEMILANOS[1])
    yield d
    await forget(owner, d, _own)


@pytest_asyncio.fixture
async def algodonales(owner, _own):
    d = await studio(owner, lat=ALGODONALES[0], lon=ALGODONALES[1])
    yield d
    await forget(owner, d, _own)


@pytest_asyncio.fixture
async def cuatro_vientos(owner, _own):
    d = await studio(owner, lat=CUATRO_VIENTOS[0], lon=CUATRO_VIENTOS[1])
    yield d
    await forget(owner, d, _own)


def _wire(monkeypatch, *, adsb: FakeAdsbLol | None = None, ogn: FakeOgn | None = None):
    adsb = adsb or FakeAdsbLol(body=EMPTY_ADSB)
    ogn = ogn or FakeOgn()
    monkeypatch.setattr(adsb_door, "_client", adsb.client())
    monkeypatch.setattr(door, "_client", ogn.client())
    return adsb, ogn


def _ddb_with(tracked: dict[str, str]) -> bytes:
    """The recorded DDB answer with some owners' «tracked» flag set to what is given."""
    ddb = json.loads((OGN_FIXTURES / "ddb.json").read_text(encoding="utf-8"))
    for row in ddb["devices"]:
        if row["device_id"] in tracked:
            row["tracked"] = tracked[row["device_id"]]
    return json.dumps(ddb).encode()


# ---------------------------------------------------------------------------
# What OGN adds
# ---------------------------------------------------------------------------


class TestWhatOgnAdds:
    async def test_the_glider_of_fuentemilanos_reaches_the_map_as_ogn(
        self, fuentemilanos, owner, monkeypatch
    ):
        _, ogn = _wire(monkeypatch, ogn=FakeOgn(gateway=ogn_fixture("fuentemilanos")))
        response = get(fuentemilanos["token"], fuentemilanos["shoot"])
        assert response.status_code == 200, response.text
        body = response.json()
        assert (body["available"], body["stale"], body["reason"]) == (True, False, None)
        [glider] = body["aircraft"]
        assert (glider["source"], glider["category"], glider["altitude_kind"]) == (
            "ogn",
            "B1",
            "geometric",
        )
        assert glider["type_code"] is None and glider["distance_km"] <= 15
        mine = source(body, "ogn")
        assert (mine["available"], mine["reason"], mine["stale"]) == (True, None, False)
        assert mine["attribution"] == glider_traffic.ATTRIBUTION
        assert mine["licence_url"] == glider_traffic.LICENCE_URL
        assert [s["source"] for s in body["sources"]] == ["adsb", "ogn"]
        # The CELL's box was asked, and the DDB about the two devices it named.
        assert ogn.gateway_urls == [glider_traffic.live_url(air_traffic.cell_of(*FUENTEMILANOS))]
        assert ogn.ddb_urls == [glider_traffic.ddb_url(["0FF001", "0FF002"])]
        # One row per call that LEFT, with no reference and no price.
        assert [
            (r.ref_id, r.cost_nanoeuros)
            for r in await usage(owner, fuentemilanos["org"], "ogn_lookup")
        ] == [(None, None)]
        assert len(await usage(owner, fuentemilanos["org"], "ogn_devices_lookup")) == 1

    async def test_no_ogn_identifier_reaches_the_map_by_key_or_by_value(
        self, algodonales, monkeypatch
    ):
        body_xml = ogn_fixture("algodonales")
        _wire(monkeypatch, ogn=FakeOgn(gateway=body_xml))
        response = get(algodonales["token"], algodonales["shoot"])
        aircraft = response.json()["aircraft"]
        assert aircraft and {a["source"] for a in aircraft} == {"ogn"}
        for a in aircraft:
            assert not {"cn", "registration", "device_id", "receiver", "hash"} & set(a)
        # Every string the answer carries, keys included. An identifier is looked
        # for as a WHOLE value and inside each aircraft's strings, never as a
        # substring of the whole body: a fixture id like `T18` sits inside every
        # timestamp written between 18:00 and 18:59 UTC (`…T18:28:44Z`), which
        # made this test red one hour a day (measured 2026-09-23).
        leaves: list[str] = []

        def walk(node: object) -> None:
            if isinstance(node, dict):
                for k, v in node.items():
                    leaves.append(k)
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
            elif isinstance(node, str):
                leaves.append(node)

        walk(response.json())
        aircraft_strings = [v for a in aircraft for v in a.values() if isinstance(v, str)]
        for raw in re.findall(r'<m a="([^"]*)"', body_xml):
            f = raw.split(",")
            for value in (f[2], f[3], f[11], f[13]) + ((f[12],) if f[12] != "0" else ()):
                assert value not in leaves, value
                assert not any(value in s for s in aircraft_strings), value

    async def test_the_paragliders_of_algodonales_are_hang_gliders_or_paragliders(
        self, algodonales, monkeypatch
    ):
        _wire(monkeypatch, ogn=FakeOgn(gateway=ogn_fixture("algodonales")))
        body = get(algodonales["token"], algodonales["shoot"]).json()
        assert {a["category"] for a in body["aircraft"]} == {"B4"}
        # Nothing older than five minutes, and no static object.
        assert all(a["age_s"] <= glider_traffic.MAX_POSITION_AGE_S + 2 for a in body["aircraft"])
        assert len(body["aircraft"]) == 17

    async def test_a_safesky_relay_is_not_drawn(self, fuentemilanos, monkeypatch):
        relay = (
            "<markers>"
            '<m a="40.90,-4.20,_1,00000001,1500,14:00:00,5,90,40,0.0,7,SafeSky,0,f0000001"/>'
            '<m a="40.91,-4.21,_2,00000002,1500,14:00:00,5,90,40,0.0,7,RX01,0,f0000002"/>'
            "</markers>"
        )
        _, ogn = _wire(monkeypatch, ogn=FakeOgn(gateway=relay))
        body = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert len(body["aircraft"]) == 1
        assert ogn.ddb_urls == []


# ---------------------------------------------------------------------------
# The privacy choices
# ---------------------------------------------------------------------------


class TestThePrivacyChoices:
    async def test_a_device_whose_owner_said_do_not_track_me_is_not_drawn(
        self, fuentemilanos, monkeypatch
    ):
        _wire(
            monkeypatch,
            ogn=FakeOgn(gateway=ogn_fixture("fuentemilanos"), ddb=_ddb_with({GLIDER_DEVICE: "N"})),
        )
        body = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert body["aircraft"] == []
        # The choice WAS read and is followed: not a «could not check».
        assert (source(body, "ogn")["available"], source(body, "ogn")["reason"]) == (True, None)

    async def test_when_the_ddb_cannot_be_read_what_carries_an_id_is_NOT_drawn(
        self, fuentemilanos, monkeypatch
    ):
        _, ogn = _wire(
            monkeypatch, ogn=FakeOgn(gateway=ogn_fixture("fuentemilanos"), ddb_fail=True)
        )
        body = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert body["aircraft"] == []
        assert (source(body, "ogn")["available"], source(body, "ogn")["reason"]) == (
            True,
            "privacy_unverified",
        )
        # A cache hit says it too.
        again = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert source(again, "ogn")["reason"] == "privacy_unverified"
        # Past the TTL the gateway is asked again, and the failed DDB is NOT, for a minute.
        age_cache(door.CACHE, air_traffic.REFRESH_SECONDS + 1)
        get(fuentemilanos["token"], fuentemilanos["shoot"])
        assert (len(ogn.gateway_urls), len(ogn.ddb_urls)) == (2, 1)
        # After the cooldown it is asked, and the glider comes back.
        door.PRIVACY.cooldown_until = time.monotonic() - 1
        ogn.ddb_fail = False
        age_cache(door.CACHE, air_traffic.REFRESH_SECONDS + 1)
        body = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert len(body["aircraft"]) == 1 and source(body, "ogn")["reason"] is None

    async def test_an_anonymous_device_is_drawn_even_when_the_ddb_is_down(
        self, algodonales, monkeypatch
    ):
        _wire(monkeypatch, ogn=FakeOgn(gateway=ogn_fixture("algodonales"), ddb_status=503))
        body = get(algodonales["token"], algodonales["shoot"]).json()
        assert source(body, "ogn")["reason"] == "privacy_unverified"
        # The gateway anonymised them itself (id 0): nothing to check, nothing to hide.
        assert len(body["aircraft"]) == 13

    async def test_a_checked_choice_is_not_asked_for_again(self, fuentemilanos, monkeypatch):
        _, ogn = _wire(monkeypatch, ogn=FakeOgn(gateway=ogn_fixture("fuentemilanos")))
        get(fuentemilanos["token"], fuentemilanos["shoot"])
        age_cache(door.CACHE, air_traffic.REFRESH_SECONDS + 1)
        get(fuentemilanos["token"], fuentemilanos["shoot"])
        assert (len(ogn.gateway_urls), len(ogn.ddb_urls)) == (2, 1)

    async def test_a_remembered_choice_expires_with_ogns_own_propagation_time(
        self, fuentemilanos, monkeypatch
    ):
        """OGN applies a DDB change in «up to 15 min»; remembering it longer would make
        this layer slower than the network to honour a «do not track me»."""
        assert door.PRIVACY_TTL_S <= 15 * 60
        _, ogn = _wire(monkeypatch, ogn=FakeOgn(gateway=ogn_fixture("fuentemilanos")))
        get(fuentemilanos["token"], fuentemilanos["shoot"])
        for device, (choice, stored) in list(door.PRIVACY._choices.items()):
            door.PRIVACY._choices[device] = (choice, stored - door.PRIVACY_TTL_S - 1)
        ogn.ddb = _ddb_with({GLIDER_DEVICE: "N"})
        age_cache(door.CACHE, air_traffic.REFRESH_SECONDS + 1)
        body = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert len(ogn.ddb_urls) == 2 and body["aircraft"] == []


# ---------------------------------------------------------------------------
# Each source fails on its own
# ---------------------------------------------------------------------------


class TestEachSourceFailsOnItsOwn:
    async def test_ogn_down_leaves_the_adsb_aircraft_and_names_the_missing_source(
        self, cuatro_vientos, monkeypatch
    ):
        _wire(monkeypatch, adsb=FakeAdsbLol(), ogn=FakeOgn(gateway_fail=True))
        body = get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert body["available"] is True and len(body["aircraft"]) == 3
        assert {a["source"] for a in body["aircraft"]} == {"adsb"}
        assert (source(body, "ogn")["available"], source(body, "ogn")["reason"]) == (
            False,
            "upstream_unavailable",
        )
        assert source(body, "adsb")["available"] is True
        assert len(door.CACHE) == 0

    async def test_adsb_down_leaves_the_ogn_aircraft(self, fuentemilanos, monkeypatch):
        _wire(
            monkeypatch,
            adsb=FakeAdsbLol(status=502),
            ogn=FakeOgn(gateway=ogn_fixture("fuentemilanos")),
        )
        body = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert body["available"] is True and len(body["aircraft"]) == 1
        assert (source(body, "adsb")["available"], source(body, "adsb")["reason"]) == (
            False,
            "upstream_unavailable",
        )

    async def test_both_down_is_never_an_empty_sky(self, fuentemilanos, monkeypatch):
        _wire(monkeypatch, adsb=FakeAdsbLol(fail=True), ogn=FakeOgn(gateway_status=500))
        body = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert (body["available"], body["reason"], body["aircraft"]) == (
            False,
            "all_sources_unavailable",
            [],
        )

    @pytest.mark.parametrize(
        "gateway", ["<html>maintenance</html>", "{}", ""], ids=["html", "json", "empty"]
    )
    async def test_an_unreadable_gateway_is_unavailable_and_not_cached(
        self, fuentemilanos, monkeypatch, gateway
    ):
        _wire(monkeypatch, ogn=FakeOgn(gateway=gateway))
        body = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert source(body, "ogn")["reason"] == "upstream_unavailable"
        assert len(door.CACHE) == 0

    async def test_past_the_ogn_bucket_the_last_ogn_answer_is_served_with_its_age(
        self, fuentemilanos, monkeypatch
    ):
        monkeypatch.setattr(
            door, "OGN_TRAFFIC_PER_TENANT", replace(door.OGN_TRAFFIC_PER_TENANT, limit=1)
        )
        _, ogn = _wire(monkeypatch, ogn=FakeOgn(gateway=ogn_fixture("fuentemilanos")))
        get(fuentemilanos["token"], fuentemilanos["shoot"])
        age_cache(door.CACHE, air_traffic.REFRESH_SECONDS + 30)
        response = get(fuentemilanos["token"], fuentemilanos["shoot"])
        body = response.json()
        mine = source(body, "ogn")
        assert (mine["available"], mine["stale"], mine["reason"]) == (True, True, "rate_limited")
        assert body["stale"] is True and len(body["aircraft"]) == 1
        assert len(ogn.gateway_urls) == 1
        assert int(response.headers["retry-after"]) > 0

    async def test_the_two_networks_do_not_share_a_bucket(self, fuentemilanos, owner, monkeypatch):
        """One look at the map asks BOTH: adsb.lol's studio bucket spent leaves OGN fresh."""
        monkeypatch.setattr(
            adsb_door, "TRAFFIC_PER_TENANT", replace(adsb_door.TRAFFIC_PER_TENANT, limit=0)
        )
        _wire(monkeypatch, ogn=FakeOgn(gateway=ogn_fixture("fuentemilanos")))
        body = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert source(body, "adsb")["reason"] == "rate_limited"
        assert (source(body, "ogn")["available"], source(body, "ogn")["reason"]) == (True, None)
        async with owner.begin() as conn:
            spent = (
                await conn.execute(
                    text("SELECT count(*) FROM rate_limit WHERE bucket = :b"),
                    {"b": door.OGN_PER_MINUTE.prefix},
                )
            ).scalar_one()
        assert spent == 1

    async def test_a_gateway_429_stops_this_process_asking_it(self, fuentemilanos, monkeypatch):
        _, ogn = _wire(monkeypatch, ogn=FakeOgn(gateway_status=429))
        first = get(fuentemilanos["token"], fuentemilanos["shoot"]).json()
        assert source(first, "ogn")["reason"] == "upstream_busy"
        get(fuentemilanos["token"], fuentemilanos["shoot"])
        assert len(ogn.gateway_urls) == 1
        # adsb.lol's cooldown is its own.
        assert adsb_door.CACHE.cooldown_until == 0.0


# ---------------------------------------------------------------------------
# The merge
# ---------------------------------------------------------------------------


class TestTheMerge:
    async def test_an_aircraft_both_hear_is_drawn_once_and_a_glider_is_added(
        self, cuatro_vientos, monkeypatch
    ):
        """OGN relaying the recorded PA-28 of the adsb.lol cell —its GNSS altitude of
        3250 ft in metres, its 95 kt in km/h, two seconds older— and a glider nearby.
        The relay is SYNTHETIC: the two recordings were not taken at the same moment."""
        relay = (
            "<markers>"
            '<m a="40.360800,-3.783950,T1,EC-Z01,991,08:44:04,2,271,176,0.0,8,RX01,0,f1"/>'
            '<m a="40.365000,-3.790000,_02,00000002,900,08:44:04,3,90,80,1.0,1,RX01,0,f2"/>'
            "</markers>"
        )
        _wire(monkeypatch, adsb=FakeAdsbLol(), ogn=FakeOgn(gateway=relay))
        body = get(cuatro_vientos["token"], cuatro_vientos["shoot"]).json()
        assert [(a["source"], a["category"]) for a in body["aircraft"]] == [
            ("ogn", "B1"),
            ("adsb", "A1"),
            ("adsb", "A7"),
            ("adsb", "A7"),
        ]
        distances = [a["distance_km"] for a in body["aircraft"]]
        assert distances == sorted(distances)


# ---------------------------------------------------------------------------
# Nothing is kept
# ---------------------------------------------------------------------------


class TestNothingIsKept:
    async def test_no_log_line_carries_a_position_or_a_device(self, fuentemilanos, monkeypatch):
        _wire(monkeypatch, ogn=FakeOgn(gateway=ogn_fixture("fuentemilanos"), ddb_fail=True))
        with structlog.testing.capture_logs() as logs:
            get(fuentemilanos["token"], fuentemilanos["shoot"])
        mine = [e for e in logs if str(e.get("event", "")).startswith("ogn_")]
        assert {"ogn_traffic_upstream", "ogn_privacy_check_failed"} <= {e["event"] for e in mine}
        for entry in mine:
            text_ = repr(entry)
            assert not {"lat", "lon", "device_id", "devices_list"} & set(entry)
            assert "40.79" not in text_ and "40.71" not in text_
            assert "0FF00" not in text_ and "RX01" not in text_
