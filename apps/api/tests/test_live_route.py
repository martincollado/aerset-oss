# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando» through the real ASGI stack, the app role and a real Postgres (#341).

The alert engine is pinned without a network or a clock in
`packages/shared-domain/tests/test_live_alerts.py`. What is measured HERE is the
wiring a pure test cannot see:

- **the switch is the door**: without the `user_features` row every live route is a
  403 `live.not_enabled`, `/v1/me.live_mode` says `false`, and the traffic answer
  carries no alerts; with it, all of them open — read under the person's own
  `app.user_id`, so another person's switch opens nothing;
- **every input comes through its EXISTING door** — the fakes stand in for
  `geo.weather`, `geo.airspace` and NOAA's cache and record what they were asked, so
  the shoot's id and ceiling are proven to reach them;
- **polling costs no second call**: two polls ask each door ONCE (`live_cache`);
- **a provider gone dark is a block that says so and a 200**, and a weather 429 is
  `rate_limited`, never a 429 for the live view;
- **the alerts are composed in the reader's language**, and `private, no-store`;
- **the session**: one open per shoot (409), events inside its window (422
  outside), a checklist mark writes the line's state, ending proposes and writes no
  flight, and ANOTHER studio sees none of it — through the route and through RLS.
"""

from __future__ import annotations

import uuid
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerset_api import air_traffic as adsb_door
from aerset_api import geomagnetic as kp_source
from aerset_api import glider_traffic as ogn_door
from aerset_api import live_cache
from aerset_api.ratelimit import RateExceeded
from aerset_api.routes import geo
from aerset_domain import air_traffic

pytestmark = pytest.mark.asyncio

HERE = (43.4623, -3.8099)
MADRID = ZoneInfo("Europe/Madrid")


@pytest.fixture(autouse=True)
def _empty_memos():
    live_cache.clear()
    yield
    live_cache.clear()


@pytest_asyncio.fixture
async def a_shoot(black_box_admin_engine, black_box_studios):
    """A shoot TODAY at 60 m with a drone of 10,7 m/s, two house checklist lines."""
    tenant = black_box_studios["tenants"][0]
    other = black_box_studios["tenants"][1]
    user, stranger, third = black_box_studios["users"]
    today = datetime.now(MADRID).date()
    ids = {k: str(uuid.uuid4()) for k in ("project", "location", "shoot", "drone")}
    items = {"pre": str(uuid.uuid4()), "post": str(uuid.uuid4()), "own": str(uuid.uuid4())}
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO projects(id, tenant_id, title, slug, status) "
                "VALUES (:id, :t, 'Rodando', :slug, 'ACTIVE')"
            ),
            {"id": ids["project"], "t": tenant, "slug": f"live-{uuid.uuid4().hex[:8]}"},
        )
        await conn.execute(
            text(
                "INSERT INTO locations(id, tenant_id, name, environment, lat, lon) "
                "VALUES (:id, :t, 'La Magdalena', 'RURAL', :lat, :lon)"
            ),
            {"id": ids["location"], "t": tenant, "lat": HERE[0], "lon": HERE[1]},
        )
        await conn.execute(
            text(
                "INSERT INTO shoots(id, tenant_id, project_id, location_id, scheduled_date, "
                "status, max_height_m) VALUES (:id, :t, :p, :l, :d, 'PLANNED', 60)"
            ),
            {
                "id": ids["shoot"],
                "t": tenant,
                "p": ids["project"],
                "l": ids["location"],
                "d": today,
            },
        )
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, status, "
                "max_wind_ms) VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Mini 4 Pro', "
                "'OPERATIONAL', 10.7)"
            ),
            {"id": ids["drone"], "t": tenant},
        )
        await conn.execute(
            text("INSERT INTO shoot_equipment (shoot_id, equipment_id) VALUES (:s, :e)"),
            {"s": ids["shoot"], "e": ids["drone"]},
        )
        for key, item_id, item_key in (
            ("pre", items["pre"], "preflight.setup.props"),
            ("post", items["post"], "postflight.field.power-down"),
            ("own", items["own"], "own.0"),
        ):
            await conn.execute(
                text(
                    "INSERT INTO checklist_items (id, tenant_id, shoot_id, label, section, "
                    "state, sort, origin, backing, item_key) VALUES (:id, :t, :s, :label, "
                    "'Sección', 'TODO', 1000, 'OPERATIONAL', 'OPERATIONAL', :key)"
                ),
                {"id": item_id, "t": tenant, "s": ids["shoot"], "label": key, "key": item_key},
            )
    yield {
        "tenant": tenant,
        "other": other,
        "user": user,
        "stranger": stranger,
        "third": third,
        "items": items,
        **ids,
    }
    async with black_box_admin_engine.begin() as conn:
        # The shoot takes its sessions and events (CASCADE, 0150) and its checklist.
        await conn.execute(text("DELETE FROM shoots WHERE id = :s"), {"s": ids["shoot"]})
        await conn.execute(text("DELETE FROM equipment WHERE id = :e"), {"e": ids["drone"]})
        await conn.execute(text("DELETE FROM locations WHERE id = :l"), {"l": ids["location"]})
        await conn.execute(text("DELETE FROM projects WHERE id = :p"), {"p": ids["project"]})


async def _switch_on(engine, user: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO user_features (user_id, feature, enabled_by) "
                "VALUES (:u, 'live_mode', 'tests@example.test')"
            ),
            {"u": user},
        )


@pytest_asyncio.fixture
async def switched_on(black_box_admin_engine, a_shoot):
    await _switch_on(black_box_admin_engine, a_shoot["user"])
    yield a_shoot
    # The account's row goes with the account (CASCADE); black_box_studios removes it.


@pytest_asyncio.fixture
async def an_airfield(black_box_admin_engine):
    """Santander, with three frequencies, under an identifier of this file's own."""
    ident = f"LIVE{uuid.uuid4().hex[:6].upper()}"
    airfield = str(uuid.uuid4())
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO aerodromes (id, source_id, icao, name, kind, lat, lon, source) "
                "VALUES (:id, :sid, NULL, 'Seve Ballesteros-Santander', 'AD', 43.4271, "
                "-3.82, 'ourairports')"
            ),
            {"id": airfield, "sid": ident},
        )
        for n, (kind, value) in enumerate((("GND", "121.7"), ("TWR", "118.1"), ("APP", "118.375"))):
            await conn.execute(
                text(
                    "INSERT INTO aerodrome_frequencies (aerodrome_id, source_id, kind, "
                    "description, frequency, notation, source, dataset_vintage) VALUES "
                    "(:a, :sid, :kind, :description, :value, 'MHZ', 'ourairports', '2026-09-30')"
                ),
                {
                    "a": airfield,
                    "sid": f"{ident}-{n}",
                    "kind": kind,
                    "description": kind,
                    "value": value,
                },
            )
    yield airfield
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(text("DELETE FROM aerodromes WHERE id = :a"), {"a": airfield})


def _hours(stop_now=("GUSTS",)) -> list[geo.ForecastHour]:
    here = datetime.now(MADRID).replace(minute=0, second=0, microsecond=0)
    out = []
    for offset in range(-1, 3):
        at = here + timedelta(hours=offset)
        out.append(
            geo.ForecastHour(
                time=at.strftime("%Y-%m-%dT%H:%M"),
                date=at.date().isoformat(),
                hour=at.strftime("%H:%M"),
                wind_ms=8.0,
                gusts_ms=13.4 if offset == 0 else 6.0,
                wind_aloft_ms=9.0,
                worst="STOP" if offset == 0 else "OK",
                factors=["GUSTS"] if offset == 0 else [],
                stop_factors=list(stop_now) if offset == 0 else [],
            )
        )
    return out


def _weather(*, raise_429: bool = False, available: bool = True):
    calls: list[dict] = []

    async def fake(**kwargs):
        calls.append(kwargs)
        if raise_429:
            raise RateExceeded("espera", retry_after=12, limit=300)
        return geo.WeatherForecast(
            available=available,
            lat=kwargs["lat"],
            lon=kwargs["lon"],
            days=[],
            hours=_hours() if available else [],
            elevation_m=15.0,
            aloft=geo.AloftLevelOut(asked_m=60, height_m=80, below_ceiling=False),
        )

    return fake, calls


def _notam_times(delta_from: timedelta, delta_to: timedelta) -> tuple[str, str]:
    now = datetime.now(UTC)
    fmt = "%d/%m/%Y %H:%M:%S"
    return (now + delta_from).strftime(fmt), (now + delta_to).strftime(fmt)


def _airspace(*, available: bool = True):
    calls: list[dict] = []
    active_from, active_to = _notam_times(-timedelta(hours=1), timedelta(days=2))
    soon_from, soon_to = _notam_times(timedelta(minutes=20), timedelta(days=2))

    async def fake(**kwargs):
        calls.append(kwargs)
        return geo.AirspaceLookup(
            available=available,
            lat=kwargs["lat"],
            lon=kwargs["lon"],
            zones=[],
            notams=[
                geo.NotamArea(
                    notam_id="E1111/26",
                    aerodrome="LEXJ",
                    valid_from=active_from,
                    valid_to=active_to,
                    daily_schedule=None,
                    text="Actividad de drones.",
                    lower_text="GND",
                    upper_text="120M AGL",
                ),
                geo.NotamArea(
                    notam_id="E2222/26",
                    aerodrome="LEXJ",
                    valid_from=soon_from,
                    valid_to=soon_to,
                    daily_schedule=None,
                    text="Ejercicio.",
                    lower_text="SFC",
                    upper_text="300FT AGL",
                ),
                # Its floor is above the shoot's 60 m ceiling: never active for it.
                geo.NotamArea(
                    notam_id="E3333/26",
                    aerodrome="LEXJ",
                    valid_from=active_from,
                    valid_to=active_to,
                    daily_schedule=None,
                    text="Alto.",
                    lower_text="150M AGL",
                    upper_text="300M AGL",
                ),
            ]
            if available
            else [],
            frequencies=[
                geo.RadioFrequency(
                    ident="LEXJ",
                    name="SANTANDER",
                    service="TWR",
                    value="118.105",
                    notation="CHANNEL",
                    airspace="CTR",
                )
            ],
        )

    return fake, calls


async def _kp_quiet():
    return kp_source.PlanetaryKp(available=True, kp=2.33, observed_at=datetime.now(UTC).isoformat())


def _doors(stack: ExitStack, *, weather, airspace) -> None:
    stack.enter_context(patch.object(geo, "weather", weather))
    stack.enter_context(patch.object(geo, "airspace", airspace))
    stack.enter_context(patch.object(kp_source, "planetary_kp", _kp_quiet))


# --- the switch ------------------------------------------------------------------------


async def test_without_the_switch_every_live_route_is_a_403(black_box_engine, a_shoot):
    shoot = a_shoot["shoot"]
    async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
        me = await http.get("/me")
        responses = [
            await http.get(f"/shoots/{shoot}/live"),
            await http.get(f"/shoots/{shoot}/live/checklist"),
            await http.post(f"/shoots/{shoot}/sessions"),
            await http.get(f"/shoots/{shoot}/sessions/active"),
        ]
    assert me.status_code == 200 and me.json()["live_mode"] is False
    for answer in responses:
        assert answer.status_code == 403, answer.text
        assert answer.json()["code"] == "live.not_enabled"
        assert "Soporte" in answer.json()["detail"]


async def test_someone_elses_switch_opens_nothing(
    black_box_admin_engine, black_box_engine, a_shoot
):
    await _switch_on(black_box_admin_engine, a_shoot["stranger"])
    async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
        answer = await http.get(f"/shoots/{a_shoot['shoot']}/sessions/active")
    assert answer.status_code == 403


async def test_the_app_role_reads_ONLY_its_own_switch_and_writes_none(
    black_box_admin_engine, black_box_engine, a_shoot
):
    await _switch_on(black_box_admin_engine, a_shoot["stranger"])
    async with black_box_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.user_id', :u, false)"), {"u": a_shoot["user"]}
        )
        seen = (await conn.execute(text("SELECT count(*) FROM user_features"))).scalar_one()
        assert seen == 0
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(
                text(
                    "INSERT INTO user_features (user_id, feature, enabled_by) "
                    "VALUES (:u, 'live_mode', 'me')"
                ),
                {"u": a_shoot["user"]},
            )
        await conn.rollback()


# --- the live view -----------------------------------------------------------------------


async def test_the_live_view_comes_through_the_doors_with_the_shoots_facts(
    black_box_engine, switched_on, an_airfield
):
    weather, wx_calls = _weather()
    airspace, air_calls = _airspace()
    with ExitStack() as stack:
        _doors(stack, weather=weather, airspace=airspace)
        async with as_(black_box_engine, switched_on["tenant"], switched_on["user"]) as http:
            answer = await http.get(f"/shoots/{switched_on['shoot']}/live")
            again = await http.get(f"/shoots/{switched_on['shoot']}/live")
            me = await http.get("/me")
    assert answer.status_code == 200, answer.text
    assert answer.headers["cache-control"] == "private, no-store"
    assert me.json()["live_mode"] is True
    body = answer.json()
    assert body["contract"] == "shoot_live.v1" and body["experimental"] is True

    # The doors were asked ONCE for two polls, with the shoot's own id and ceiling.
    assert again.status_code == 200
    assert len(wx_calls) == 1 and len(air_calls) == 1
    assert str(wx_calls[0]["shoot_id"]) == switched_on["shoot"]
    assert wx_calls[0]["height_m"] == 60 and wx_calls[0]["model"] is None
    assert air_calls[0]["height_m"] == 60

    wind = body["wind"]
    assert wind["available"] and wind["aircraft"] == "DJI Mini 4 Pro"
    assert wind["wind_limit_ms"] == 10.7 and wind["own_limit"] is True
    assert wind["now"]["gusts_ms"] == 13.4 and wind["aloft_height_m"] == 80

    notams = body["notams"]
    assert [n["notam_id"] for n in notams["active"]] == ["E1111/26"]
    assert notams["next"]["notam_id"] == "E2222/26" and 0 < notams["next"]["in_s"] <= 20 * 60
    assert notams["set_aside"] == 1

    assert body["light"]["available"] is True
    assert body["kp"]["kp"] == 2.33
    freqs = body["frequencies"]
    (airfield,) = [a for a in freqs["aerodromes"] if a["name"] == "Seve Ballesteros-Santander"]
    assert [f["service"] for f in airfield["frequencies"]] == ["APP", "TWR", "GND"]
    assert "verifica cada una en el AIP" in freqs["verify_note"]
    assert freqs["volmet"]["nearest"]["name"]
    assert body["enaire_frequencies"][0]["value"] == "118.105"

    keys = [a["key"] for a in body["alerts"]]
    assert keys[0] == "wind.now"
    assert "notam.active:E1111/26" in keys and "notam.soon:E2222/26" in keys
    assert not any(k.startswith("notam.active:E3333") for k in keys)
    wind_alert = body["alerts"][0]
    assert wind_alert["priority"] == 2 and wind_alert["severity"] == "warning"
    assert wind_alert["message"].startswith("Previsión de Open-Meteo para esta hora: rachas")
    # The voice composes from reason + typed facts, not from the sentence.
    assert wind_alert["reason"] == "live.wind.now"
    assert wind_alert["facts"]["factor"] == "GUSTS"
    assert wind_alert["facts"]["limit_ms"] is not None
    assert "data" not in wind_alert
    assert [p["type"] for p in body["alert_policy"]] == [
        "traffic",
        "wind",
        "notam",
        "light",
        "kp",
        "data",
    ]
    assert body["client_alerts"][0]["key"] == "data.connection_lost"
    assert {s["source"] for s in body["sources"]} == {"weather", "notam", "kp"}


async def test_it_speaks_the_readers_language(black_box_engine, switched_on):
    weather, _ = _weather()
    airspace, _ = _airspace()
    with ExitStack() as stack:
        _doors(stack, weather=weather, airspace=airspace)
        async with as_(
            black_box_engine, switched_on["tenant"], switched_on["user"], locale="en"
        ) as http:
            body = (await http.get(f"/shoots/{switched_on['shoot']}/live")).json()
    assert body["alerts"][0]["message"].startswith("Open-Meteo forecast for this hour: gusts")
    assert "collision-avoidance" in body["disclaimer"]


async def test_a_provider_gone_dark_is_a_block_that_says_so_and_a_200(
    black_box_engine, switched_on
):
    weather, _ = _weather(raise_429=True)
    airspace, _ = _airspace(available=False)
    with ExitStack() as stack:
        _doors(stack, weather=weather, airspace=airspace)
        async with as_(black_box_engine, switched_on["tenant"], switched_on["user"]) as http:
            answer = await http.get(f"/shoots/{switched_on['shoot']}/live")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["wind"]["available"], body["wind"]["reason"]) == (False, "rate_limited")
    assert body["notams"]["available"] is False
    keys = {a["key"] for a in body["alerts"]}
    assert {"data.unavailable:weather", "data.unavailable:notam"} <= keys


async def test_a_served_forecast_survives_a_failed_refresh_with_its_age(
    black_box_engine, switched_on, monkeypatch
):
    good, _ = _weather()
    airspace, _ = _airspace()
    with ExitStack() as stack:
        _doors(stack, weather=good, airspace=airspace)
        async with as_(black_box_engine, switched_on["tenant"], switched_on["user"]) as http:
            await http.get(f"/shoots/{switched_on['shoot']}/live")
    monkeypatch.setattr(live_cache, "WEATHER_TTL_S", 0)
    bad, _ = _weather(raise_429=True)
    with ExitStack() as stack:
        _doors(stack, weather=bad, airspace=airspace)
        async with as_(black_box_engine, switched_on["tenant"], switched_on["user"]) as http:
            body = (await http.get(f"/shoots/{switched_on['shoot']}/live")).json()
    assert body["wind"]["available"] is True and body["wind"]["stale"] is True


async def test_another_studios_shoot_is_a_404(
    black_box_admin_engine, black_box_engine, switched_on
):
    await _switch_on(black_box_admin_engine, switched_on["third"])
    async with as_(black_box_engine, switched_on["other"], switched_on["third"]) as http:
        live = await http.get(f"/shoots/{switched_on['shoot']}/live")
        start = await http.post(f"/shoots/{switched_on['shoot']}/sessions")
    assert live.status_code == 404 and start.status_code == 404


async def test_the_checklist_by_phase(black_box_engine, switched_on):
    async with as_(black_box_engine, switched_on["tenant"], switched_on["user"]) as http:
        body = (await http.get(f"/shoots/{switched_on['shoot']}/live/checklist")).json()
    phases = {p["phase"]: p for p in body["phases"]}
    assert list(phases) == ["before_takeoff", "in_flight", "after_landing", "other"]
    assert [i["item_key"] for i in phases["before_takeoff"]["items"]] == ["preflight.setup.props"]
    assert phases["in_flight"]["items"] == []
    assert [i["item_key"] for i in phases["other"]["items"]] == ["own.0"]
    assert body["total"] == 3 and "3" in body["sentence"]


# --- the session ----------------------------------------------------------------------------


async def test_a_session_from_start_to_proposal(
    black_box_admin_engine, black_box_engine, switched_on
):
    shoot = switched_on["shoot"]
    async with as_(black_box_engine, switched_on["tenant"], switched_on["user"]) as http:
        started = await http.post(f"/shoots/{shoot}/sessions")
        assert started.status_code == 201, started.text
        sid = started.json()["id"]
        assert started.json()["open"] is True and started.json()["started_by_me"] is True

        twice = await http.post(f"/shoots/{shoot}/sessions")
        assert twice.status_code == 409 and twice.json()["code"] == "shoot_session.already_open"

        alert = await http.post(
            f"/shoots/{shoot}/sessions/{sid}/events",
            json={"kind": "alert", "alert_key": "wind.now", "severity": "warning"},
        )
        assert alert.status_code == 201, alert.text
        mark = await http.post(
            f"/shoots/{shoot}/sessions/{sid}/events",
            json={
                "kind": "checklist",
                "checklist_item_id": switched_on["items"]["pre"],
                "state": "DONE",
            },
        )
        assert mark.status_code == 201, mark.text
        assert mark.json()["phase"] == "before_takeoff" and mark.json()["state"] == "DONE"

        incomplete = await http.post(
            f"/shoots/{shoot}/sessions/{sid}/events", json={"kind": "alert"}
        )
        assert incomplete.status_code == 422
        assert incomplete.json()["code"] == "shoot_session.event_incomplete"
        too_early = await http.post(
            f"/shoots/{shoot}/sessions/{sid}/events",
            json={
                "kind": "alert",
                "alert_key": "kp.storm:G1",
                "severity": "caution",
                "occurred_at": (datetime.now(UTC) - timedelta(hours=3)).isoformat(),
            },
        )
        assert too_early.status_code == 422
        assert too_early.json()["code"] == "shoot_session.event_out_of_window"

        active = (await http.get(f"/shoots/{shoot}/sessions/active")).json()
        assert active["session"]["id"] == sid and active["session"]["alerts"] == 1

        ended = await http.post(f"/shoots/{shoot}/sessions/{sid}/end")
        assert ended.status_code == 200, ended.text
        proposal = ended.json()["logbook_proposal"]
        assert proposal["flown_on"] == datetime.now(MADRID).date().isoformat()
        assert [a["name"] for a in proposal["aircraft"]] == ["DJI Mini 4 Pro"]
        assert proposal["duration_min"] is None
        assert "1 avisos registrados y 1 marcas" in proposal["notes"]
        assert "no se ha escrito ningún vuelo" in proposal["proposal"]

        again = await http.post(f"/shoots/{shoot}/sessions/{sid}/end")
        assert again.json()["code"] == "shoot_session.already_ended"
        late = await http.post(
            f"/shoots/{shoot}/sessions/{sid}/events",
            json={"kind": "alert", "alert_key": "wind.now", "severity": "warning"},
        )
        assert late.status_code == 409
        assert (await http.get(f"/shoots/{shoot}/sessions/active")).json()["session"] is None
        read = (await http.get(f"/shoots/{shoot}/sessions/{sid}")).json()
        assert [e["kind"] for e in read["events"]] == ["alert", "checklist"]

    # The mark wrote the line's state; and no flight was written.
    async with black_box_admin_engine.begin() as conn:
        state = (
            await conn.execute(
                text("SELECT state FROM checklist_items WHERE id = :i"),
                {"i": switched_on["items"]["pre"]},
            )
        ).scalar_one()
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"), {"t": switched_on["tenant"]}
        )
        flights = (
            await conn.execute(
                text("SELECT count(*) FROM flights WHERE shoot_id = :s"), {"s": shoot}
            )
        ).scalar_one()
    assert state == "DONE" and flights == 0


async def test_another_studio_cannot_see_or_write_a_session_under_rls(
    black_box_engine, switched_on
):
    shoot = switched_on["shoot"]
    async with as_(black_box_engine, switched_on["tenant"], switched_on["user"]) as http:
        sid = (await http.post(f"/shoots/{shoot}/sessions")).json()["id"]
    async with black_box_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": switched_on["other"]}
        )
        seen = (
            await conn.execute(
                text("SELECT count(*) FROM shoot_sessions WHERE id = :s"), {"s": sid}
            )
        ).scalar_one()
        assert seen == 0
        with pytest.raises(DBAPIError, match="row-level security"):
            await conn.execute(
                text(
                    "INSERT INTO shoot_session_events (tenant_id, session_id, kind, occurred_at, "
                    "alert_key, severity) VALUES (:t, :s, 'alert', now(), 'x', 'caution')"
                ),
                {"t": switched_on["tenant"], "s": sid},
            )
        await conn.rollback()
    async with black_box_engine.connect() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, false)"), {"t": switched_on["tenant"]}
        )
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("DELETE FROM shoot_sessions WHERE id = :s"), {"s": sid})
        await conn.rollback()


# --- the traffic answer carries the traffic alert -------------------------------------------


def _sighting_north_closing() -> air_traffic.Sighting:
    """An aircraft ~3 km north of the point, at 1.500 ft, flying south."""
    return air_traffic.Sighting(
        lat=HERE[0] + 0.027,
        lon=HERE[1],
        altitude_ft=1500,
        altitude_kind="pressure",
        track_deg=180.0,
        ground_speed_kt=90.0,
        vertical_rate_fpm=None,
        type_code="C172",
        category="A1",
        seen_pos_s=1.0,
        on_ground=False,
    )


async def _lookup_one(*_args, **_kwargs):
    return adsb_door.Reading(
        sightings=(_sighting_north_closing(),), fetched_at=datetime.now(UTC), fresh=True
    )


async def _lookup_none(*_args, **_kwargs):
    return adsb_door.Reading(sightings=(), fetched_at=datetime.now(UTC), fresh=True)


async def test_the_traffic_answer_carries_the_alert_only_with_the_switch(
    black_box_admin_engine, black_box_engine, a_shoot
):
    with ExitStack() as stack:
        stack.enter_context(patch.object(adsb_door, "lookup", _lookup_one))
        stack.enter_context(patch.object(ogn_door, "lookup", _lookup_none))
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            off = (await http.get(f"/shoots/{a_shoot['shoot']}/traffic")).json()
        await _switch_on(black_box_admin_engine, a_shoot["user"])
        async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"]) as http:
            on = (await http.get(f"/shoots/{a_shoot['shoot']}/traffic")).json()
    assert len(off["aircraft"]) == 1 and off["alerts"] == []
    (alert,) = on["alerts"]
    assert alert["key"] == "traffic.approaching" and alert["priority"] == 1
    assert alert["message"] == (
        "Tráfico visible a 3 km al norte, 1.500 pies, acercándose. "
        "No todo el tráfico emite su posición."
    )


async def test_the_frequencies_route(black_box_engine, a_shoot, an_airfield):
    async with as_(black_box_engine, a_shoot["tenant"], a_shoot["user"], locale="en") as http:
        answer = await http.get("/geo/frequencies", params={"lat": HERE[0], "lon": HERE[1]})
    assert answer.status_code == 200, answer.text
    body = answer.json()
    (airfield,) = [a for a in body["aerodromes"] if a["name"] == "Seve Ballesteros-Santander"]
    assert airfield["distance_km"] < 5
    assert [(f["service"], f["value"]) for f in airfield["frequencies"]] == [
        ("APP", "118.375"),
        ("TWR", "118.1"),
        ("GND", "121.7"),
    ]
    assert body["dataset_vintage"] <= "2026-09-30"
    assert "not from the AIP" in body["verify_note"]
    assert body["aip_url"].startswith("https://aip.enaire.es/")
    assert body["volmet"]["nearest"]["icao"]
