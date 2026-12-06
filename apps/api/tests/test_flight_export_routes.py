# SPDX-License-Identifier: AGPL-3.0-or-later
"""One flight out of the black box, over the real routes and two studios (#248).

`packages/shared-domain/tests/test_flight_export.py` proves the FORMATS — that a
GPX parses, that the coordinate order is right, that the elevation says which
datum it is. This file proves the four things only a database with two studios in
front of it can show, and none of them is about a format:

**1. The route reads the blob and not a file.** ADR-026 threw the `.txt` away, so
what a download contains has to come out of `flight_telemetry`, and a test that
composed its own `FlightExport` would prove the writer and not the door.

**2. The pilot's series is in no file, for ANYBODY.** #243 kept it out of the
logbook CSV and `test_replay_routes.py` asserts that on the bytes. Here the same
assertion is made about the four new files and about the OWNER — who CAN see the
series on the replay screen — because that is the difference between reading a
series behind a session and writing it into a file that gets sent to a client.

**3. The terrain elevation comes off the stored crossing and nothing else.** A
flight #244 has crossed exports AMSL and says so; the same flight without that
row exports height over the take-off point and says THAT. Driven both ways,
because a note that never changes is a note nobody can trust.

**4. Nothing crosses a studio.** Two studios are alive at once and the assertions
are on ABSENCE: the other studio's coordinate must not appear in any byte.

It skips —never silently passes— when the database or migration 0105 is missing.
"""

from __future__ import annotations

import json
import uuid
import xml.etree.ElementTree as ET
from datetime import time

import pytest
import pytest_asyncio
from black_box import a_pilot_track, a_replay, as_
from sqlalchemy import text

from aerset_domain import flight_export as fx
from aerset_domain.enums import MemberRole
from aerset_domain.messages import refusal

#: Santander and Sevilla, far enough apart that one studio's point cannot be
#: mistaken for the other's in a substring search over a file.
MINE = (43.4623, -3.8099)
THEIRS = (37.3891, -5.9845)

#: What `black_box.a_replay` writes for the second sample's height, in metres.
#: The elevation assertions are built on it rather than on a literal repeated
#: three times.
SECOND_HEIGHT_M = 1.0


async def make_a_flight(
    engine,
    tenant: str,
    *,
    tag: str,
    coords: tuple[float, float] = MINE,
    pilot: bool = False,
    start_time: time | None = time(10, 0),
    ground_m: float | None = None,
) -> str:
    """A flight with its black box, written as the OWNER role.

    Deliberately NOT through the import routes: going through them would make
    every test here depend on that path staying green, which is how one failure
    gets reported in six places. `test_replay_routes.py` makes the same call.
    """
    lat, lon = coords
    flight_id = uuid.uuid4()
    equipment_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment "
                "(id, tenant_id, category, brand, model, serial, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', :model, :serial, 249, 'OPERATIONAL')"
            ),
            {"id": equipment_id, "t": tenant, "model": f"Mini 3 Pro {tag}", "serial": f"SN-{tag}"},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, start_time, "
                "                     duration_min, log_source, pilot_name, aircraft_name, "
                "                     aircraft_sn, place, display_name) "
                "VALUES (:id, :t, :e, DATE '2026-05-14', :start, 6, 'DJI', "
                "        :pilot, :name, :serial, :place, :display)"
            ),
            {
                "id": flight_id,
                "t": tenant,
                "e": equipment_id,
                "start": start_time,
                "pilot": f"Piloto {tag}",
                "name": "Mini 3 Pro",
                "serial": f"SN-{tag}",
                "place": f"Playa {tag}",
                "display": f"Vuelo {tag}",
            },
        )
        await conn.execute(
            text(
                "INSERT INTO flight_telemetry "
                "(flight_id, tenant_id, sample_hz, point_count, blob, pilot_blob) "
                "VALUES (:f, :t, 10.0, 8, :blob, :pilot)"
            ),
            {
                "f": flight_id,
                "t": tenant,
                "blob": a_replay(lat, lon),
                # The pilot's own positions a tenth of a degree away, so a leak is
                # a coordinate a substring search can find and not a rounding.
                "pilot": a_pilot_track(lat + 0.1, lon + 0.1) if pilot else None,
            },
        )
        await conn.execute(
            text(
                "INSERT INTO flight_events (flight_id, tenant_id, t_ms, kind, severity, code, "
                "                           message) "
                "VALUES (:f, :t, 300, 'rth', 'warning', :code, :message)"
            ),
            {"f": flight_id, "t": tenant, "code": f"rth-{tag}", "message": f"Vuelta a casa {tag}"},
        )
        await conn.execute(
            text(
                "INSERT INTO flight_photos (flight_id, tenant_id, slot, t_ms, lat, lon, "
                "                           storage_key, size_bytes) "
                "VALUES (:f, :t, 1, 400, :lat, :lon, :key, 41234)"
            ),
            {
                "f": flight_id,
                "t": tenant,
                "lat": lat,
                "lon": lon,
                "key": f"{tenant}/flight-photo/{uuid.uuid4()}.jpg",
            },
        )
        if ground_m is not None:
            await conn.execute(
                text(
                    "INSERT INTO flight_context (flight_id, tenant_id, version, payload) "
                    "VALUES (:f, :t, 1, CAST(:p AS jsonb))"
                ),
                {
                    "f": flight_id,
                    "t": tenant,
                    "p": json.dumps(
                        {
                            "contract": "flight_context.v1",
                            "sections": {
                                "terrain": {
                                    "available": True,
                                    "reason_key": None,
                                    "elevation_m": ground_m,
                                }
                            },
                        }
                    ),
                },
            )
    return str(flight_id)


async def download(client, flight_id: str, fmt: str):
    return await client.get(f"/flights/{flight_id}/export.{fmt}")


# ---------------------------------------------------------------------------
# 1 · The four doors answer, out of the blob
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", fx.FORMATS)
async def test_every_format_comes_back_out_of_the_stored_blob(
    black_box_engine, black_box_admin_engine, black_box_studios, fmt: str
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(black_box_admin_engine, tenant, tag=f"f{fmt}")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        response = await download(client, flight, fmt)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(fx.MEDIA_TYPE[fmt].split(";")[0])
    assert "attachment" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"
    # The blob's own coordinate, which nothing but a decode could produce.
    assert "43.4623000" in response.text


async def test_an_unknown_extension_is_a_422_with_a_key_and_not_a_404(
    black_box_engine, black_box_admin_engine, black_box_studios
) -> None:
    """A 404 would say «that flight is not there», which is false: the address is
    right and the format is not.

    The assertion is on the SENTENCE and not on a `code` field, because the wire
    does not carry one: `main.py::domain_error_handler` composes `type/title/
    status/detail/instance` and the key stays on the exception, for the log and
    for `refusal()` to pick the words with. That is worth knowing before a screen
    is built against it — the client branches on the status and reads `detail`.
    """
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(black_box_admin_engine, tenant, tag="badfmt")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        response = await download(client, flight, "shp")
    assert response.status_code == 422
    assert response.json()["detail"] == refusal(
        "flight_export.unknown_format", "es", formats=", ".join(fx.FORMATS)
    )


async def test_a_flight_with_no_black_box_is_a_404_and_not_an_empty_file(
    black_box_engine, black_box_admin_engine, black_box_studios
) -> None:
    """A hand-typed flight has no telemetry, which is the normal state of most of
    that table. An empty GPX would be a download that looks like a broken export."""
    tenant = black_box_studios["tenants"][0]
    equipment_id = uuid.uuid4()
    flight_id = uuid.uuid4()
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment "
                "(id, tenant_id, category, brand, model, serial, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Mini', 'SN-BARE', 249, 'OPERATIONAL')"
            ),
            {"id": equipment_id, "t": tenant},
        )
        await conn.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min) "
                "VALUES (:id, :t, :e, DATE '2026-05-14', 6)"
            ),
            {"id": flight_id, "t": tenant, "e": equipment_id},
        )
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        assert (await download(client, str(flight_id), "gpx")).status_code == 404


async def test_the_events_and_the_photos_reach_the_file(
    black_box_engine, black_box_admin_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(black_box_admin_engine, tenant, tag="marks")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        gpx = (await download(client, flight, "gpx")).text
        geojson = json.loads((await download(client, flight, "geojson")).text)
    assert "rth-marks" in gpx
    kinds = {f["properties"].get("kind") for f in geojson["features"]}
    assert kinds == {"track", "event", "photo"}


# ---------------------------------------------------------------------------
# 2 · The one series that is in no file, for anybody
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", fx.FORMATS)
async def test_the_OWNER_who_can_see_the_pilot_series_still_does_not_get_it(
    black_box_engine, black_box_admin_engine, black_box_studios, fmt: str
) -> None:
    """The whole point of asserting this against the OWNER: they see that series
    on the replay screen. A file is not a screen — it gets sent to a client — so
    the guard is structural (`flight_export.Telemetry`) and not a role check.

    On the BYTES and not on a list of fields, which is `test_replay_routes.py`'s
    discipline for the logbook CSV: a series smuggled into a description would
    pass a structural check.
    """
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(black_box_admin_engine, tenant, tag=f"p{fmt}", pilot=True)
    async with as_(
        black_box_engine, tenant, black_box_studios["users"][0], role=MemberRole.OWNER
    ) as client:
        body = (await download(client, flight, fmt)).text
    # The pilot's track is at MINE + 0,1 degrees. Its integer-and-first-decimal
    # part cannot appear anywhere in a file of the aircraft's own positions.
    assert "43.5623" not in body
    assert "-3.7099" not in body
    assert "pilot" not in body.lower()


# ---------------------------------------------------------------------------
# 3 · The elevation, and which datum it says it is
# ---------------------------------------------------------------------------


async def test_a_crossed_flight_exports_AMSL_and_says_so(
    black_box_engine, black_box_admin_engine, black_box_studios
) -> None:
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(black_box_admin_engine, tenant, tag="amsl", ground_m=120.0)
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        gpx = (await download(client, flight, "gpx")).text
    assert fx.ELEVATION_IS_AMSL in gpx
    root = ET.fromstring(gpx)
    ns = "{http://www.topografix.com/GPX/1/1}"
    elevations = [float(e.text) for e in root.findall(f".//{ns}trkpt/{ns}ele")]
    assert elevations[1] == pytest.approx(120.0 + SECOND_HEIGHT_M)


async def test_an_uncrossed_flight_exports_over_the_take_off_and_SAYS_it(
    black_box_engine, black_box_admin_engine, black_box_studios
) -> None:
    """A note that never changes is a note nobody can trust, so both branches are
    driven. This is also what stops the export reaching Open-Meteo: no crossing,
    no elevation, and the file is still correct."""
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(black_box_admin_engine, tenant, tag="agl")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        gpx = (await download(client, flight, "gpx")).text
    assert fx.ELEVATION_IS_AGL in gpx
    root = ET.fromstring(gpx)
    ns = "{http://www.topografix.com/GPX/1/1}"
    elevations = [float(e.text) for e in root.findall(f".//{ns}trkpt/{ns}ele")]
    assert elevations[1] == pytest.approx(SECOND_HEIGHT_M)


async def test_a_terrain_section_that_could_NOT_be_consulted_is_not_read_as_zero(
    black_box_engine, black_box_admin_engine, black_box_studios
) -> None:
    """#244's envelope puts `available: false` and a `reason_key` on a section it
    could not consult. Reading `elevation_m` without looking at `available` would
    be right today and wrong the first time a stale figure is stored beside it."""
    tenant = black_box_studios["tenants"][0]
    flight = await make_a_flight(black_box_admin_engine, tenant, tag="noterr")
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO flight_context (flight_id, tenant_id, version, payload) "
                "VALUES (CAST(:f AS uuid), :t, 1, CAST(:p AS jsonb))"
            ),
            {
                "f": flight,
                "t": tenant,
                "p": json.dumps(
                    {
                        "contract": "flight_context.v1",
                        "sections": {
                            "terrain": {
                                "available": False,
                                "reason_key": "flight_context.terrain.unreachable",
                                "elevation_m": 999.0,
                            }
                        },
                    }
                ),
            },
        )
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        gpx = (await download(client, flight, "gpx")).text
    assert fx.ELEVATION_IS_AGL in gpx
    # The stale figure must not reach any elevation. Not a substring check on the
    # whole file: waypoint names carry a random id, and one ending in «999» once
    # turned this test red in CI with the export behaving correctly.
    root = ET.fromstring(gpx)
    ns = "{http://www.topografix.com/GPX/1/1}"
    elevations = [float(e.text) for e in root.findall(f".//{ns}trkpt/{ns}ele")]
    assert elevations[1] == pytest.approx(SECOND_HEIGHT_M)
    assert all(e < 999.0 for e in elevations)


async def test_the_time_is_real_and_a_flight_with_no_hour_invents_none(
    black_box_engine, black_box_admin_engine, black_box_studios
) -> None:
    """`flights.start_time` is a Spanish wall clock and GPX means Zulu. 10:00
    Madrid in May is 08:00 UTC — an hour and a half out is what a naive
    conversion looks like, and it is invisible unless the date is inside summer
    time, which 2026-05-14 is."""
    tenant = black_box_studios["tenants"][0]
    timed = await make_a_flight(black_box_admin_engine, tenant, tag="clock", start_time=time(10, 0))
    untimed = await make_a_flight(black_box_admin_engine, tenant, tag="noclock", start_time=None)
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        with_hour = (await download(client, timed, "gpx")).text
        without = (await download(client, untimed, "gpx")).text
    assert "<time>2026-05-14T08:00:00Z</time>" in with_hour
    assert "<time>" not in without
    assert "1970" not in without


# ---------------------------------------------------------------------------
# 4 · Nothing crosses a studio
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", fx.FORMATS)
async def test_a_studio_cannot_export_another_studios_flight(
    black_box_engine, black_box_admin_engine, black_box_studios, fmt: str
) -> None:
    mine, theirs = black_box_studios["tenants"]
    ours = await make_a_flight(black_box_admin_engine, mine, tag=f"m{fmt}", coords=MINE)
    await make_a_flight(black_box_admin_engine, theirs, tag=f"t{fmt}", coords=THEIRS)
    async with as_(black_box_engine, theirs, black_box_studios["users"][1]) as client:
        assert (await download(client, ours, fmt)).status_code == 404
    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        body = (await download(client, ours, fmt)).text
    assert "37.3891" not in body, "the other studio's coordinate is in this file"
    assert "SN-t" not in body


# ---------------------------------------------------------------------------
# 5 · The whole history, as a job
# ---------------------------------------------------------------------------
#
# **These SKIP with the migration named rather than passing.** `history_export_jobs`
# is not created by any migration in the tree today — 0109 is the share's, and this
# wave writes none — so the schema these three routes were written against is in
# `routes/flight_export.py::HISTORY_EXPORT_SCHEMA` and in the wave's report. A suite
# that went green because a table is not there is the failure mode `CLAUDE.md`
# records for every test that talks to PostgreSQL, and `black_box.py` already
# applies this exact discipline to migration 0105.


@pytest_asyncio.fixture
async def history_schema(black_box_admin_engine):
    async with black_box_admin_engine.connect() as conn:
        present = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = 'history_export_jobs'"
                )
            )
        ).scalar_one()
    if not present:
        pytest.skip(
            "`history_export_jobs` does not exist: apply migration 0110, which is "
            "what shipped the queue `routes/flight_export.py` was written against"
        )
    yield black_box_admin_engine


async def test_asking_for_the_history_answers_202_and_queues_one(
    history_schema, black_box_engine, black_box_studios
) -> None:
    """202 and not 200: the archive does not exist yet, and the status code says
    so rather than a field a client has to read."""
    tenant = black_box_studios["tenants"][0]
    await make_a_flight(history_schema, tenant, tag="hist")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        asked = await client.post("/flights/history-export")
        assert asked.status_code == 202, asked.text
        body = asked.json()
        assert body["status"] == "queued"
        assert body["download_url"] is None, "nothing to download until it is built"

        # One at a time per studio: two archives of one book are two passes over
        # the same telemetry, and the second would be composed while the first is
        # still being written.
        again = await client.post("/flights/history-export")
        assert again.status_code == 422
        assert again.json()["detail"] == refusal("flight_export.already_running", "es")

        status = await client.get(f"/flights/history-export/{body['id']}")
        assert status.status_code == 200
        assert status.json()["status"] == "queued"

        # And the bytes are refused with a sentence that says what to do, not a 404.
        download = await client.get(f"/flights/history-export/{body['id']}/archive.zip")
        assert download.status_code == 422
        assert download.json()["detail"] == refusal("flight_export.not_finished", "es")


async def test_an_empty_logbook_is_refused_and_not_an_empty_zip(
    history_schema, black_box_engine, black_box_studios
) -> None:
    """A download containing a header row and a README teaches somebody the
    feature is broken. «Tus datos son tuyos» has no tier, and it has a floor."""
    tenant = black_box_studios["tenants"][1]
    async with as_(black_box_engine, tenant, black_box_studios["users"][1]) as client:
        response = await client.post("/flights/history-export")
    assert response.status_code == 422
    assert response.json()["detail"] == refusal("flight_export.nothing_to_export", "es")


async def test_a_studio_cannot_read_another_studios_export(
    history_schema, black_box_engine, black_box_studios
) -> None:
    mine, theirs = black_box_studios["tenants"]
    await make_a_flight(history_schema, mine, tag="histmine")
    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        job_id = (await client.post("/flights/history-export")).json()["id"]
    async with as_(black_box_engine, theirs, black_box_studios["users"][1]) as client:
        assert (await client.get(f"/flights/history-export/{job_id}")).status_code == 404
        assert (
            await client.get(f"/flights/history-export/{job_id}/archive.zip")
        ).status_code == 404


# ---------------------------------------------------------------------------
# The DOORBELL of the history queue (issue #259)
# ---------------------------------------------------------------------------
#
# Until 2026-09-09 nothing woke the worker for this queue and the sweep every
# sixty seconds WAS the mechanism: in staging a PDF composed in 83 ms took 66 s to
# arrive. The API's half of the fix is one statement, and the property that
# matters about it is WHEN it is delivered rather than that it is sent.


async def test_asking_for_the_history_rings_the_doorbell_and_only_on_COMMIT(
    history_schema, black_box_engine, black_box_studios
) -> None:
    """A real `LISTEN` on a connection of its own, and the transaction is the test.

    `pg_notify` inside the request's transaction is delivered if and only if that
    transaction commits, which is the reason it was chosen over an HTTP call to the
    worker: a call after the INSERT can fire before the commit — waking a worker
    that claims an empty queue and sleeps for a minute — or after a rollback, and
    no ordering a client can take fixes both.

    **So the assertion is not «it rang», it is «when it rang the row was already
    there»**: the listening connection is a different session with its own
    snapshot, so finding the queued row from inside the callback's aftermath is
    what «if and only if it commits» buys, and it is exactly what an HTTP call
    could not promise.
    """
    import asyncio

    import asyncpg
    from black_box import ADMIN_URL

    from aerset_domain.djilog import HISTORY_EXPORT_CHANNEL

    tenant = black_box_studios["tenants"][0]
    await make_a_flight(history_schema, tenant, tag="bell")

    rung = asyncio.Event()
    payloads: list[str] = []
    listener = await asyncpg.connect(ADMIN_URL.replace("postgresql+asyncpg://", "postgresql://", 1))
    try:
        await listener.add_listener(
            HISTORY_EXPORT_CHANNEL,
            lambda _c, _p, _ch, payload: (payloads.append(payload), rung.set()),
        )
        async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
            asked = await client.post("/flights/history-export")
        assert asked.status_code == 202, asked.text

        await asyncio.wait_for(rung.wait(), timeout=10)

        # The row, read from the listener's own session — which never saw the
        # request's transaction and therefore can only see it because it committed.
        await listener.execute("SELECT set_config('app.platform', 'on', false)")
        status = await listener.fetchval(
            "SELECT status FROM history_export_jobs WHERE id = $1::uuid", asked.json()["id"]
        )
        assert status is not None, (
            "the doorbell rang for a row this session cannot see: the NOTIFY is "
            "outside the request's transaction, which is the dual write the "
            "mechanism exists to avoid"
        )
    finally:
        await listener.close()

    # **The payload is EMPTY on purpose**: anything that can LISTEN on a channel
    # reads its payload, and the job id and the tenant are not needed — the worker
    # does not process the row it was told about, it claims from the queue.
    assert payloads == [""], (
        f"the doorbell carried {payloads!r}: a payload here is data about a "
        "tenant readable by anything that listens, and the listener does not use it"
    )


async def test_a_REFUSED_request_rings_nothing(
    history_schema, black_box_engine, black_box_studios
) -> None:
    """An empty logbook is a 422 and writes no row, so waking the worker would be a
    pass over a queue that gained nothing — and, worse, it would be the doorbell
    ringing for something that does not exist, which is the very failure the
    transactional argument rules out. The absence is the assertion."""
    import asyncio

    import asyncpg
    from black_box import ADMIN_URL

    from aerset_domain.djilog import HISTORY_EXPORT_CHANNEL

    rung = asyncio.Event()
    listener = await asyncpg.connect(ADMIN_URL.replace("postgresql+asyncpg://", "postgresql://", 1))
    try:
        await listener.add_listener(HISTORY_EXPORT_CHANNEL, lambda *_: rung.set())
        tenant = black_box_studios["tenants"][1]
        async with as_(black_box_engine, tenant, black_box_studios["users"][1]) as client:
            refused = await client.post("/flights/history-export")
        assert refused.status_code == 422, refused.text
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(rung.wait(), timeout=1.0)
    finally:
        await listener.close()
