# SPDX-License-Identifier: AGPL-3.0-or-later
"""The fleet panel over the real route, the real database and no network (#245).

`GET /v1/flights/stats` adds up a whole logbook in SQL. What only a database and
two studios can show is what this file is for, and it is five things:

**1. Nothing crosses a studio.** Two studios are alive at once, both with flights,
and every assertion about the other one is an **ABSENCE** in the raw bytes of the
answer — its aircraft, its serial, its pilot, its coordinate — never a count that
happens to come out right. That is the shape `test_logbook_export.py` was written
for, and the reason is that RLS does not raise: it drops rows, so a test that
compared numbers could pass while leaking a name.

**2. A partial figure says it is partial.** The speed is a hole by construction and
the travelled distance is a sum over the flights that have a computed context. Both
are asserted WITH their denominator, because the bug this feature can ship is not a
wrong number: it is a right number read as a different one.

**3. Zero is not a value.** A flight with no duration written on it must be in no
duration band, a flight with no start time in no hour, and a fix at (0, 0) must
never become a cell on the map. Those are three separate ways of inventing data
and each one has its own test.

**4. The name bridge is `flight_papers`'s and stays timid.** Two spellings of one
pilot are one row; two crew records with one name attribute nothing. The second is
the failing-closed half and it is the one worth a test.

**5. The window is reported, never corrected in silence.** A request wider than the
ceiling comes back clamped and says so; an inverted one comes back empty and says
so; neither is a 500.

It SKIPS —never silently passes— when the database or migration 0107 is not there.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, time, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from black_box import as_
from sqlalchemy import text

from aerset_api.routes import flight_stats as route
from aerset_domain.enums import MemberRole
from aerset_domain.messages import FLIGHT_STATS

#: Migration 0107. Its absence is a SKIP with the migration named, never a pass: a
#: suite that goes green because the schema is not there is the failure mode
#: `CLAUDE.md` records for every test that talks to PostgreSQL.
CONTEXT_TABLE = "flight_context"

#: Santander and Sevilla. Far enough apart that no grid cell can hold both, which
#: is what makes «the other studio's coordinate is not in this answer» a real
#: assertion rather than a rounding accident.
MINE = (43.4623, -3.8099)
THEIRS = (37.3891, -5.9845)


@pytest_asyncio.fixture
async def stats_schema(black_box_admin_engine):
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = :t"
                ),
                {"t": CONTEXT_TABLE},
            )
        ).scalar_one()
    if not present:
        pytest.skip("migration 0107 is not applied: run `alembic upgrade head`")
    return black_box_admin_engine


# ---------------------------------------------------------------------------
# Seeding, as the OWNER role
# ---------------------------------------------------------------------------


async def an_aircraft(engine, tenant: str, *, tag: str) -> uuid.UUID:
    equipment_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment "
                "(id, tenant_id, category, brand, model, serial, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', :model, :serial, 249, 'OPERATIONAL')"
            ),
            {"id": equipment_id, "t": tenant, "model": f"Mini 3 Pro {tag}", "serial": f"AC-{tag}"},
        )
    return equipment_id


async def a_battery(engine, tenant: str, *, tag: str, serial: str) -> uuid.UUID:
    equipment_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, brand, model, serial, status) "
                "VALUES (:id, :t, 'BATTERY', 'DJI', :model, :serial, 'OPERATIONAL')"
            ),
            {"id": equipment_id, "t": tenant, "model": f"Intelligent {tag}", "serial": serial},
        )
    return equipment_id


async def a_place(engine, tenant: str, *, tag: str, coords: tuple[float, float]) -> uuid.UUID:
    location_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO locations (id, tenant_id, name, lat, lon, environment) "
                "VALUES (:id, :t, :name, :lat, :lon, 'RURAL')"
            ),
            {
                "id": location_id,
                "t": tenant,
                "name": f"Campa {tag}",
                "lat": coords[0],
                "lon": coords[1],
            },
        )
    return location_id


async def a_crew_member(
    engine, tenant: str, *, first: str, surname: str | None = None
) -> uuid.UUID:
    member_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO crew_members (id, tenant_id, first_name, first_surname) "
                "VALUES (:id, :t, :first, :surname)"
            ),
            {"id": member_id, "t": tenant, "first": first, "surname": surname},
        )
    return member_id


async def a_flight(
    engine,
    tenant: str,
    equipment_id: uuid.UUID,
    *,
    flown_on: date,
    duration_min: int = 10,
    start_time: time | None = None,
    pilot_name: str | None = None,
    battery_sn: str | None = None,
    log_source: str | None = None,
    max_altitude_m: int | None = None,
    max_distance_m: int | None = None,
    photo_count: int | None = None,
    video_seconds: int | None = None,
    display_name: str | None = None,
    location_id: uuid.UUID | None = None,
    track: tuple[float, float] | None = None,
    travelled_m: int | None = None,
) -> uuid.UUID:
    """One flight, written as the owner role, with an optional stored context.

    The confirm ROUTE is exercised by `test_dji_import_route.py`; going through it
    here would make every test in this file depend on that path staying green, which
    is how one failure gets reported in six places.
    """
    flight_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, location_id, flown_on, "
                "  start_time, duration_min, pilot_name, battery_sn, log_source, "
                "  max_altitude_m, max_distance_m, photo_count, video_seconds, display_name) "
                "VALUES (:id, :t, :e, :loc, :d, :st, :dur, :pilot, :bat, :src, "
                "        :alt, :dist, :ph, :vid, :name)"
            ),
            {
                "id": flight_id,
                "t": tenant,
                "e": equipment_id,
                "loc": location_id,
                "d": flown_on,
                "st": start_time,
                "dur": duration_min,
                "pilot": pilot_name,
                "bat": battery_sn,
                "src": log_source,
                "alt": max_altitude_m,
                "dist": max_distance_m,
                "ph": photo_count,
                "vid": video_seconds,
                "name": display_name,
            },
        )
        if track is not None or travelled_m is not None:
            sections: dict = {}
            if travelled_m is not None:
                sections["track"] = {"available": True, "length_m": travelled_m}
            if track is not None:
                sections["terrain"] = {
                    "available": True,
                    "samples": [
                        {
                            "index": 0,
                            "t_ms": 0,
                            "lat": track[0],
                            "lon": track[1],
                            "ground_m": 10,
                            "height_m": 5,
                            "amsl_m": 15,
                        }
                    ],
                }
            await conn.execute(
                text(
                    "INSERT INTO flight_context (flight_id, tenant_id, version, payload) "
                    "VALUES (:f, :t, 1, CAST(:p AS jsonb))"
                ),
                {
                    "f": flight_id,
                    "t": tenant,
                    "p": __import__("json").dumps(
                        {"contract": "flight_context.v1", "sections": sections}
                    ),
                },
            )
    return flight_id


async def panel(engine, tenant: str, user: str, *, locale: str = "es", **params):
    async with as_(engine, tenant, user, role=MemberRole.OWNER, locale=locale) as client:
        return await client.get("/flights/stats", params=params)


# ---------------------------------------------------------------------------
# 1 · The frontier
# ---------------------------------------------------------------------------


async def test_no_figure_of_the_other_studio_reaches_this_one(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """Two studios with flights, and the other one is ABSENT rather than excluded.

    Asserted over the raw text of the response and not over the parsed figures: RLS
    drops rows instead of raising, so a leak arrives as a name in a list — an
    aircraft called «Mini 3 Pro theirs», a serial, a pilot, a coordinate in Sevilla —
    and never as an exception. A test that only compared counts could pass while the
    panel painted somebody else's fleet.
    """
    mine, theirs = black_box_studios["tenants"]
    user = black_box_studios["users"][0]
    today = date.today()

    my_aircraft = await an_aircraft(stats_schema, mine, tag="mine")
    my_place = await a_place(stats_schema, mine, tag="mine", coords=MINE)
    await a_flight(
        stats_schema,
        mine,
        my_aircraft,
        flown_on=today,
        duration_min=11,
        pilot_name="Piloto Mio",
        battery_sn="BAT-MINE",
        location_id=my_place,
    )

    their_aircraft = await an_aircraft(stats_schema, theirs, tag="theirs")
    their_place = await a_place(stats_schema, theirs, tag="theirs", coords=THEIRS)
    for _ in range(4):
        await a_flight(
            stats_schema,
            theirs,
            their_aircraft,
            flown_on=today,
            duration_min=99,
            pilot_name="Piloto Ajeno",
            battery_sn="BAT-THEIRS",
            location_id=their_place,
            max_altitude_m=500,
            max_distance_m=5000,
            log_source="DJI",
        )

    response = await panel(black_box_engine, mine, user)
    assert response.status_code == 200, response.text
    raw = response.text
    for leak in ("theirs", "AC-theirs", "BAT-THEIRS", "Piloto Ajeno", "37.3", "-5.9"):
        assert leak not in raw, leak

    body = response.json()
    assert body["totals"]["flights"] == 1
    assert body["totals"]["minutes"] == 11
    # The other studio's maxima are NOT ours, and ours do not exist: the one flight
    # was typed by a person, so it has no height and no distance at all.
    assert body["maxima"]["altitude_m"] is None
    assert body["maxima"]["distance_from_home_m"] is None
    assert [a["name"] for a in body["by_aircraft"]] == ["DJI Mini 3 Pro mine"]
    assert [b["battery_sn"] for b in body["by_battery"]] == ["BAT-MINE"]
    assert [p["pilot_name"] for p in body["by_pilot"]] == ["Piloto Mio"]


async def test_the_leak_probe_bites(stats_schema, black_box_studios, black_box_engine) -> None:
    """The same six strings, asked for as the OTHER studio, and now they are THERE.

    Without this the test above is worth nothing: «Piloto Ajeno» is not in the answer
    of a studio that never had a pilot by that name either, so an absence assertion
    can pass because the panel is broken, because the seeding did not run, or because
    the string was never reachable. Pointing the same probe at the studio that DOES
    own those rows is what separates «isolated» from «empty». Same discipline as
    `test_message_catalogue.py::test_the_import_detector_bites`.
    """
    mine, theirs = black_box_studios["tenants"]
    user = black_box_studios["users"][0]
    today = date.today()

    their_aircraft = await an_aircraft(stats_schema, theirs, tag="theirs")
    their_place = await a_place(stats_schema, theirs, tag="theirs", coords=THEIRS)
    await a_flight(
        stats_schema,
        theirs,
        their_aircraft,
        flown_on=today,
        duration_min=99,
        pilot_name="Piloto Ajeno",
        battery_sn="BAT-THEIRS",
        location_id=their_place,
        max_altitude_m=500,
        max_distance_m=5000,
        log_source="DJI",
    )

    raw = (await panel(black_box_engine, theirs, user)).text
    for reachable in ("theirs", "AC-theirs", "BAT-THEIRS", "Piloto Ajeno", "37.3", "-5.9"):
        assert reachable in raw, reachable
    # And the studio the probe was pointed away from has nothing.
    assert (await panel(black_box_engine, mine, user)).json()["totals"]["flights"] == 0


# ---------------------------------------------------------------------------
# 2 · The figures, and how partial each one is
# ---------------------------------------------------------------------------


async def test_the_totals_the_maxima_and_the_averages_come_with_their_denominator(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """Three imported flights and two typed ones, and every figure says what it covers.

    The point of the numbers below is the LAST four assertions: the maxima describe
    the three flights that carry a height, the mean duration describes the four that
    carry one, and `coverage` is what makes both of those readable instead of a claim
    about five flights.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    today = date.today()
    aircraft = await an_aircraft(stats_schema, mine, tag="t1")

    for index, (alt, dist, minutes, photos, videos) in enumerate(
        [(30, 120, 6, 2, 30), (118, 1204, 21, 4, 60), (55, 800, 12, 0, 0)]
    ):
        await a_flight(
            stats_schema,
            mine,
            aircraft,
            flown_on=today - timedelta(days=index),
            duration_min=minutes,
            log_source="DJI",
            max_altitude_m=alt,
            max_distance_m=dist,
            photo_count=photos,
            video_seconds=videos,
            travelled_m=1000 * (index + 1),
        )
    # One typed flight with a duration, and one nobody wrote a duration on.
    await a_flight(stats_schema, mine, aircraft, flown_on=today, duration_min=9)
    await a_flight(stats_schema, mine, aircraft, flown_on=today, duration_min=0)

    body = (await panel(black_box_engine, mine, user)).json()

    assert body["contract"] == "flight_stats.v1"
    assert body["totals"] == {
        "flights": 5,
        "minutes": 48,
        "photos": 6,
        "video_seconds": 90,
        "imported": 3,
        "typed": 2,
        "travelled_m": 6000,
    }
    assert body["maxima"] == {
        "altitude_m": 118,
        "distance_from_home_m": 1204,
        "speed_kmh": None,
        "duration_min": 21,
    }
    # 120 + 1204 + 800 over THREE flights, and 6 + 21 + 12 + 9 over FOUR.
    assert body["averages"]["distance_from_home_m"] == pytest.approx(708.0, abs=0.05)
    assert body["averages"]["duration_min"] == pytest.approx(12.0, abs=0.05)
    assert body["averages"]["speed_kmh"] is None
    assert body["coverage"]["of_flights"] == 5
    assert body["coverage"]["altitude_m"] == 3
    assert body["coverage"]["distance_from_home_m"] == 3
    assert body["coverage"]["travelled_m"] == 3
    assert body["coverage"]["duration_min"] == 4


async def test_the_speed_is_a_declared_hole_and_never_a_zero(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """Speed is `null` with a note, in an answer that has flights in it.

    A zero would be a measurement and a missing key would be a bug; a `null` beside
    `coverage.speed_kmh == 0` and the sentence that says no column stores it is the
    only one of the three a screen can paint honestly. See the module header of the
    route for why the column does not exist.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    aircraft = await an_aircraft(stats_schema, mine, tag="s1")
    await a_flight(stats_schema, mine, aircraft, flown_on=date.today(), log_source="DJI")

    body = (await panel(black_box_engine, mine, user)).json()
    assert body["maxima"]["speed_kmh"] is None
    assert body["averages"]["speed_kmh"] is None
    assert body["coverage"]["speed_kmh"] == 0
    keys = {note["key"] for note in body["notes"]}
    assert route.NOTE_SPEED in keys
    assert route.NOTE_TRAVELLED in keys


async def test_a_flight_outside_the_window_is_not_added_up(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """The window is inclusive on both ends and nothing outside it counts."""
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    aircraft = await an_aircraft(stats_schema, mine, tag="w1")
    inside = date(2026, 5, 14)
    for when, minutes in (
        (inside - timedelta(days=1), 100),
        (inside, 7),
        (inside + timedelta(days=1), 200),
    ):
        await a_flight(stats_schema, mine, aircraft, flown_on=when, duration_min=minutes)

    body = (
        await panel(
            black_box_engine, mine, user, **{"from": inside.isoformat(), "to": inside.isoformat()}
        )
    ).json()
    assert body["range"] == {
        "from": "2026-05-14",
        "to": "2026-05-14",
        "days": 1,
        "clamped": False,
        "empty": False,
    }
    assert body["totals"]["flights"] == 1
    assert body["totals"]["minutes"] == 7


# ---------------------------------------------------------------------------
# 3 · Zero is not a value
# ---------------------------------------------------------------------------


async def test_a_flight_with_no_duration_is_in_no_band_and_shows_up_as_missing_coverage(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """`duration_min = 0` is «nobody wrote it», not «a very short flight».

    The column's server default is 0, so filing it under «under 5 minutes» would
    invent flights out of rows nobody finished filling in. The four bands are always
    present and always add up to `coverage.duration_min`.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    today = date.today()
    aircraft = await an_aircraft(stats_schema, mine, tag="b1")
    for minutes in (0, 0, 4, 5, 9, 10, 20, 21, 90):
        await a_flight(stats_schema, mine, aircraft, flown_on=today, duration_min=minutes)

    body = (await panel(black_box_engine, mine, user)).json()
    bands = {row["band"]: row["flights"] for row in body["by_duration"]}
    assert bands == {"UNDER_5": 1, "FROM_5_TO_10": 2, "FROM_10_TO_20": 2, "OVER_20": 2}
    assert sum(bands.values()) == body["coverage"]["duration_min"] == 7
    assert body["coverage"]["of_flights"] == 9
    assert route.NOTE_DURATION in {note["key"] for note in body["notes"]}


async def test_the_hour_is_the_one_written_on_the_flight_and_all_twenty_four_are_there(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """`start_time` is a `time` with no zone: the local hour the pilot wrote down.

    All twenty-four buckets travel even when empty, so no screen has to fill gaps —
    and a flight with no start time is in none of them, visible as the gap between
    `coverage.hour_of_day` and `coverage.of_flights`.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    today = date.today()
    aircraft = await an_aircraft(stats_schema, mine, tag="h1")
    await a_flight(stats_schema, mine, aircraft, flown_on=today, start_time=time(6, 40))
    await a_flight(stats_schema, mine, aircraft, flown_on=today, start_time=time(6, 5))
    await a_flight(stats_schema, mine, aircraft, flown_on=today, start_time=time(21, 15))
    await a_flight(stats_schema, mine, aircraft, flown_on=today, start_time=None)

    body = (await panel(black_box_engine, mine, user)).json()
    assert [row["hour"] for row in body["by_hour"]] == list(range(24))
    hours = {row["hour"]: row["flights"] for row in body["by_hour"]}
    assert hours[6] == 2
    assert hours[21] == 1
    assert sum(hours.values()) == body["coverage"]["hour_of_day"] == 3
    assert body["coverage"]["of_flights"] == 4


async def test_null_island_never_becomes_a_cell(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """A fix at exactly (0, 0) is the samples before the GPS locked, not a place.

    Both parsers already drop them for the track and the distance, for the reason
    `flightlog.py` writes down: taking them as good turns a 300 m flight into a
    5.000 km one. Here it would put a cell in the Gulf of Guinea with a count on it,
    which is the same failure arriving by a different door.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    today = date.today()
    aircraft = await an_aircraft(stats_schema, mine, tag="n1")
    await a_flight(stats_schema, mine, aircraft, flown_on=today, track=(0.0, 0.0))
    await a_flight(stats_schema, mine, aircraft, flown_on=today, track=MINE)

    body = (await panel(black_box_engine, mine, user)).json()
    assert len(body["home_cells"]) == 1
    cell = body["home_cells"][0]
    assert cell["lat"] == pytest.approx(MINE[0], abs=1e-4)
    assert cell["flights"] == 1


# ---------------------------------------------------------------------------
# 4 · The two sources of a take-off point, and the ~1 km grid
# ---------------------------------------------------------------------------


async def test_the_take_off_point_is_the_track_when_there_is_one_and_the_place_when_there_is_not(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """Two qualities of evidence in one map, counted apart inside each cell.

    Three flights from the same field: two with a computed context (so the first
    sample of the track is on record) and one with only the `locations` row it points
    at. They fall in ONE cell — the grid is a kilometre — and the cell says two came
    from a track and one from a place, because a cell that mixed them without saying
    so would be one claim about both.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    today = date.today()
    aircraft = await an_aircraft(stats_schema, mine, tag="g1")
    place = await a_place(stats_schema, mine, tag="g1", coords=MINE)
    await a_flight(stats_schema, mine, aircraft, flown_on=today, track=MINE, location_id=place)
    await a_flight(
        stats_schema,
        mine,
        aircraft,
        flown_on=today,
        track=(MINE[0] + 0.0005, MINE[1] + 0.0005),
        location_id=place,
    )
    await a_flight(stats_schema, mine, aircraft, flown_on=today, location_id=place)
    # And one from a field 50 km away, which must be a cell of its own.
    far = await a_place(stats_schema, mine, tag="g2", coords=(43.9, -3.8))
    await a_flight(stats_schema, mine, aircraft, flown_on=today, location_id=far)

    body = (await panel(black_box_engine, mine, user)).json()
    assert len(body["home_cells"]) == 2
    busiest = body["home_cells"][0]
    assert busiest["flights"] == 3
    assert busiest["from_track"] == 2
    assert busiest["from_place"] == 1
    assert body["coverage"]["home_point"] == 4
    assert route.NOTE_HOME in {note["key"] for note in body["notes"]}


# ---------------------------------------------------------------------------
# 5 · Aircraft, batteries and the timid inventory match
# ---------------------------------------------------------------------------


async def test_each_aircraft_carries_its_flights_its_minutes_and_its_last_date(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    today = date.today()
    one = await an_aircraft(stats_schema, mine, tag="a1")
    two = await an_aircraft(stats_schema, mine, tag="a2")
    await a_flight(stats_schema, mine, one, flown_on=today - timedelta(days=3), duration_min=30)
    await a_flight(stats_schema, mine, one, flown_on=today - timedelta(days=1), duration_min=20)
    await a_flight(stats_schema, mine, two, flown_on=today, duration_min=5)

    body = (await panel(black_box_engine, mine, user)).json()
    rows = {row["name"]: row for row in body["by_aircraft"]}
    assert rows["DJI Mini 3 Pro a1"]["flights"] == 2
    assert rows["DJI Mini 3 Pro a1"]["minutes"] == 50
    assert rows["DJI Mini 3 Pro a1"]["last_flown_on"] == (today - timedelta(days=1)).isoformat()
    assert rows["DJI Mini 3 Pro a2"]["minutes"] == 5
    # Busiest first, and the aircraft is named the way the inventory names it.
    assert body["by_aircraft"][0]["name"] == "DJI Mini 3 Pro a1"
    assert body["aircraft_omitted"] == 0


async def test_a_battery_serial_is_counted_whether_or_not_the_inventory_knows_it(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """Grouped by the serial the record left; named only when one row matches it.

    The pack nobody registered still flew, and its wear is still worth seeing. The
    match is `flight_papers`'s fold, so «bat-known» and «BAT-KNOWN» are the same pack.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    today = date.today()
    aircraft = await an_aircraft(stats_schema, mine, tag="k1")
    known = await a_battery(stats_schema, mine, tag="k1", serial="BAT-KNOWN")
    await a_flight(
        stats_schema, mine, aircraft, flown_on=today, duration_min=10, battery_sn="bat-known"
    )
    await a_flight(
        stats_schema, mine, aircraft, flown_on=today, duration_min=4, battery_sn="BAT-STRANGER"
    )
    # A flight with no serial at all is in no battery row, and that is normal: a
    # hand-typed flight does not know which pack was in it.
    await a_flight(stats_schema, mine, aircraft, flown_on=today, duration_min=99)

    body = (await panel(black_box_engine, mine, user)).json()
    rows = {row["battery_sn"]: row for row in body["by_battery"]}
    assert set(rows) == {"bat-known", "BAT-STRANGER"}
    assert rows["bat-known"]["equipment_id"] == str(known)
    assert rows["bat-known"]["name"] == "DJI Intelligent k1"
    assert rows["BAT-STRANGER"]["equipment_id"] is None
    assert rows["BAT-STRANGER"]["name"] is None
    assert route.NOTE_BATTERY in {note["key"] for note in body["notes"]}


async def test_two_inventory_rows_with_one_serial_name_neither(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """Two matches match nothing, which is `flight_papers`'s rule about pilots.

    A duplicate nobody merged is a real state, and putting a pack's hours on whichever
    row came back first writes wear into the wrong maintenance book. The GROUP still
    exists — the flights happened — it just has no row to point at.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    aircraft = await an_aircraft(stats_schema, mine, tag="d1")
    await a_battery(stats_schema, mine, tag="d1", serial="BAT-TWICE")
    await a_battery(stats_schema, mine, tag="d2", serial="bat-twice")
    await a_flight(stats_schema, mine, aircraft, flown_on=date.today(), battery_sn="BAT-TWICE")

    body = (await panel(black_box_engine, mine, user)).json()
    assert len(body["by_battery"]) == 1
    assert body["by_battery"][0]["equipment_id"] is None
    assert body["by_battery"][0]["name"] is None


# ---------------------------------------------------------------------------
# 6 · The activity map and the top lists
# ---------------------------------------------------------------------------


async def test_the_activity_map_has_a_row_per_day_flown_and_a_row_per_month(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """Both breakdowns come out of ONE pass, and the month is the sum of its days.

    Only days with a flight are listed: 365 rows of zeroes to draw a heat map is a
    payload the browser can produce from the ones that are there.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    aircraft = await an_aircraft(stats_schema, mine, tag="m1")
    await a_flight(stats_schema, mine, aircraft, flown_on=date(2026, 5, 14), duration_min=6)
    await a_flight(stats_schema, mine, aircraft, flown_on=date(2026, 5, 14), duration_min=4)
    await a_flight(stats_schema, mine, aircraft, flown_on=date(2026, 5, 20), duration_min=8)
    await a_flight(stats_schema, mine, aircraft, flown_on=date(2026, 6, 1), duration_min=3)

    body = (
        await panel(black_box_engine, mine, user, **{"from": "2026-05-01", "to": "2026-06-30"})
    ).json()
    assert body["activity"]["by_day"] == [
        {"date": "2026-05-14", "flights": 2, "minutes": 10},
        {"date": "2026-05-20", "flights": 1, "minutes": 8},
        {"date": "2026-06-01", "flights": 1, "minutes": 3},
    ]
    assert body["activity"]["by_month"] == [
        {"month": "2026-05-01", "flights": 3, "minutes": 18},
        {"month": "2026-06-01", "flights": 1, "minutes": 3},
    ]


async def test_the_top_three_are_the_longest_and_the_farthest_and_an_unnamed_flight_is_its_date(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """Two lists of three, and `name` falls back to the ISO date.

    The date is DATA and carries no locale, which is why the fallback is safe: the
    browser formats it like every other figure of this panel (#178). A flight of zero
    minutes is in neither list, for the reason the band test spells out.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    today = date.today()
    aircraft = await an_aircraft(stats_schema, mine, tag="t3")
    await a_flight(
        stats_schema,
        mine,
        aircraft,
        flown_on=today,
        duration_min=41,
        max_distance_m=100,
        display_name="El largo",
        log_source="DJI",
    )
    for index, (minutes, distance) in enumerate([(30, 2000), (20, 1500), (10, 900), (0, 9999)]):
        await a_flight(
            stats_schema,
            mine,
            aircraft,
            flown_on=today - timedelta(days=index + 1),
            duration_min=minutes,
            max_distance_m=distance,
            log_source="DJI",
        )

    body = (await panel(black_box_engine, mine, user)).json()
    assert [row["duration_min"] for row in body["top_longest"]] == [41, 30, 20]
    assert body["top_longest"][0]["name"] == "El largo"
    assert body["top_longest"][1]["name"] == (today - timedelta(days=1)).isoformat()
    # The zero-minute flight is the farthest of all and it is still in that list: the
    # duration is what it has no value for, not the distance.
    assert [row["distance_from_home_m"] for row in body["top_farthest"]] == [9999, 2000, 1500]
    assert all(uuid.UUID(row["id"]) for row in body["top_longest"])


# ---------------------------------------------------------------------------
# 7 · The pilots, for Formación
# ---------------------------------------------------------------------------


async def test_two_spellings_of_one_pilot_are_one_row_matched_by_the_folded_name(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """SQL groups by the raw name; the fold merges and the crew record is attached.

    «Lucía  Ortega» and «LUCIA ORTEGA» are one person and one row, and the row
    points at the crew record whose folded name is the same. The fold is
    `flight_papers._folded` itself, imported rather than rewritten: two folds would
    disagree the day one of them learned something.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    today = date.today()
    aircraft = await an_aircraft(stats_schema, mine, tag="p1")
    member = await a_crew_member(stats_schema, mine, first="Lucía", surname="Ortega")
    await a_flight(
        stats_schema,
        mine,
        aircraft,
        flown_on=today,
        duration_min=12,
        pilot_name="Lucía  Ortega",
    )
    await a_flight(
        stats_schema,
        mine,
        aircraft,
        flown_on=today - timedelta(days=40),
        duration_min=30,
        pilot_name="LUCIA ORTEGA",
    )
    await a_flight(
        stats_schema,
        mine,
        aircraft,
        flown_on=today - timedelta(days=200),
        duration_min=8,
        pilot_name="L. Ortega",
    )

    body = (await panel(black_box_engine, mine, user)).json()
    rows = {row["pilot_name"]: row for row in body["by_pilot"]}
    # «L. Ortega» is a DIFFERENT string and stays one: the fold is not fuzzy.
    assert set(rows) == {"LUCIA ORTEGA", "L. Ortega"}
    lucia = rows["LUCIA ORTEGA"]
    assert lucia["crew_member_id"] == str(member)
    assert lucia["minutes_30"] == 12
    assert lucia["minutes_90"] == 42
    assert lucia["minutes_365"] == 42
    assert rows["L. Ortega"]["crew_member_id"] is None
    assert rows["L. Ortega"]["minutes_365"] == 8
    assert route.NOTE_PILOT in {note["key"] for note in body["notes"]}


async def test_two_crew_records_with_one_name_attribute_nothing(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """The failing-closed half of the name bridge, and the reason is attribution.

    Two crew files for one name is a real state — a father and a son, a duplicate
    nobody merged — and picking one would put somebody else's hours under their
    licence. The minutes are still counted; only the pointer is withheld.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    aircraft = await an_aircraft(stats_schema, mine, tag="p2")
    await a_crew_member(stats_schema, mine, first="Ana", surname="Ruiz")
    await a_crew_member(stats_schema, mine, first="ANA", surname="RUIZ")
    await a_flight(
        stats_schema, mine, aircraft, flown_on=date.today(), duration_min=15, pilot_name="Ana Ruiz"
    )

    body = (await panel(black_box_engine, mine, user)).json()
    assert len(body["by_pilot"]) == 1
    assert body["by_pilot"][0]["crew_member_id"] is None
    assert body["by_pilot"][0]["minutes_30"] == 15


async def test_the_pilot_windows_are_fixed_and_not_the_requested_range(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """30 / 90 / 365 days ending at `range.to`, whatever window was asked for.

    The question Formación asks is «how much has this person flown lately», and it
    would stop meaning that if a panel asking for one month got «minutes in the last
    365 days» computed over thirty of them.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    end = date(2026, 6, 30)
    aircraft = await an_aircraft(stats_schema, mine, tag="p3")
    for days_ago, minutes in ((0, 10), (60, 20), (200, 40), (400, 80)):
        await a_flight(
            stats_schema,
            mine,
            aircraft,
            flown_on=end - timedelta(days=days_ago),
            duration_min=minutes,
            pilot_name="Solo Uno",
        )

    body = (
        await panel(black_box_engine, mine, user, **{"from": "2026-06-01", "to": end.isoformat()})
    ).json()
    # The window that was ADDED UP is June, so the totals see one flight...
    assert body["totals"]["flights"] == 1
    # ...and the pilot's three windows still reach back a year, but never further.
    pilot = body["by_pilot"][0]
    assert (pilot["minutes_30"], pilot["minutes_90"], pilot["minutes_365"]) == (10, 30, 70)
    assert (pilot["flights_30"], pilot["flights_90"], pilot["flights_365"]) == (1, 2, 3)


# ---------------------------------------------------------------------------
# 8 · The window, reported and never corrected in silence
# ---------------------------------------------------------------------------


async def test_the_window_defaults_to_a_year_ending_today(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    body = (await panel(black_box_engine, mine, user)).json()
    assert body["range"]["days"] == route.DEFAULT_RANGE_DAYS
    assert body["range"]["clamped"] is False
    assert body["range"]["empty"] is False
    span = date.fromisoformat(body["range"]["to"]) - date.fromisoformat(body["range"]["from"])
    assert span.days == route.DEFAULT_RANGE_DAYS - 1


async def test_a_window_wider_than_the_ceiling_comes_back_trimmed_and_says_so(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """The ceiling is explicit and the answer reports it, `NO_CEILING_ACCEPTED`-style.

    The recent end is kept and `from` is moved: «the most recent N days» is what a
    panel is for, and dropping the recent half of a long request would be the
    surprising half to drop.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    body = (
        await panel(black_box_engine, mine, user, **{"from": "1990-01-01", "to": "2026-06-30"})
    ).json()
    assert body["range"]["to"] == "2026-06-30"
    assert body["range"]["days"] == route.MAX_RANGE_DAYS
    assert body["range"]["clamped"] is True
    assert route.NOTE_CLAMPED in {note["key"] for note in body["notes"]}


async def test_an_inverted_window_is_empty_and_never_a_five_hundred(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """Two valid dates the wrong way round enclose no day, and the answer says that.

    Nothing is malformed, so there is nothing to refuse; swapping them would be
    guessing which of the two the caller meant. What comes back has the SAME shape as
    a full answer — every list present and empty, every figure present and zero or
    `null` — because a screen that has to branch on a missing key will crash on the
    one it forgot.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    aircraft = await an_aircraft(stats_schema, mine, tag="e1")
    await a_flight(stats_schema, mine, aircraft, flown_on=date.today(), duration_min=10)

    response = await panel(
        black_box_engine, mine, user, **{"from": "2026-06-30", "to": "2026-01-01"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["range"]["empty"] is True
    assert body["range"]["days"] == 0
    assert body["totals"]["flights"] == 0
    assert body["totals"]["travelled_m"] is None
    assert body["activity"] == {"by_day": [], "by_month": []}
    assert [row["band"] for row in body["by_duration"]] == list(route.DURATION_BANDS)
    assert [row["hour"] for row in body["by_hour"]] == list(range(24))
    assert body["by_aircraft"] == [] and body["by_pilot"] == [] and body["home_cells"] == []
    assert route.NOTE_EMPTY in {note["key"] for note in body["notes"]}


# ---------------------------------------------------------------------------
# 9 · The catalogue, and the ceiling on the statements
# ---------------------------------------------------------------------------


def test_every_note_this_route_can_emit_has_a_sentence_in_every_language() -> None:
    """The keys the module names, crossed against both catalogues.

    A key with no sentence answers WITH the key, which is a panel with
    `flight_stats.speed.not_stored` printed on it. It is red here first.
    """
    source = Path(route.__file__).read_text(encoding="utf-8")
    declared = set(re.findall(r'^NOTE_[A-Z_]+ = "([a-z_.]+)"$', source, flags=re.MULTILINE))
    assert declared, "no note keys found: the sweep stopped looking"
    for locale, catalogue in FLIGHT_STATS.items():
        assert declared <= set(catalogue.notes), (locale, declared - set(catalogue.notes))
    # And the other direction: a sentence nobody can emit is dead copy.
    for locale, catalogue in FLIGHT_STATS.items():
        assert set(catalogue.notes) <= declared, (locale, set(catalogue.notes) - declared)


async def test_the_notes_are_worded_in_the_language_of_whoever_asked(
    stats_schema, black_box_studios, black_box_engine
) -> None:
    """The same studio, two locales, two sets of sentences and the SAME keys.

    Nothing about this panel is stored, so there is no row that could freeze a
    language — and that is exactly why it is worth pinning: the mistake available here
    is composing the sentence once and reusing it for the next reader.
    """
    mine = black_box_studios["tenants"][0]
    user = black_box_studios["users"][0]
    spanish = (await panel(black_box_engine, mine, user, locale="es")).json()["notes"]
    english = (await panel(black_box_engine, mine, user, locale="en")).json()["notes"]

    assert [note["key"] for note in spanish] == [note["key"] for note in english]
    assert spanish != english
    speed_es = next(n["note"] for n in spanish if n["key"] == route.NOTE_SPEED)
    speed_en = next(n["note"] for n in english if n["key"] == route.NOTE_SPEED)
    assert speed_es == FLIGHT_STATS["es"].notes[route.NOTE_SPEED]
    assert speed_en == FLIGHT_STATS["en"].notes[route.NOTE_SPEED]
    # An unknown locale falls back to Spanish rather than raising inside a 200.
    fallback = (await panel(black_box_engine, mine, user, locale="de")).json()["notes"]
    assert [note["note"] for note in fallback] == [note["note"] for note in spanish]


def test_the_panel_is_one_query_per_thing_it_reports() -> None:
    """A CEILING on round trips, and it may only shrink.

    The whole argument of this route is that the arithmetic happens in SQL, and the
    way that argument dies is one statement at a time: somebody needs a figure, adds
    a ninth query, and the panel is a loop again. Eight raw statements plus the two
    small ORM reads is what was measured at 13,3 ms; a ninth has to move this number
    ON PURPOSE, with a fresh measurement in the module header beside it.
    """
    source = Path(route.__file__).read_text(encoding="utf-8")
    statements = re.findall(r"^_[A-Z_]+ = text\(", source, flags=re.MULTILINE)
    assert len(statements) == 8, statements
    # And no route in this module may hand a whole table to Python.
    assert "select(Flight)" not in source
