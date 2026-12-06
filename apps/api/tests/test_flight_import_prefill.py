# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the record already knows, and where the form stops asking for it.

Issue **#254**, wave 60. The owner read a real record on stg and the form still
asked for the date, the two clock times and the place — four things the file had
just measured or implies. Only the duration arrived filled in, and the reason was
a seam rather than an oversight: the CSV proposal derives `flown_on` and the two
times, and the DJI proposal is the WORKER's `asdict(summary)`, which carries
`started_at`/`ended_at` and none of the three. Two shapes, one screen, and the
screen read the shape that did not have them.

Four questions this file answers and nothing else does:

**1. Does the derivation run at all, and on the shape the worker really writes?**
The proposal is a `jsonb` column with ISO strings in it, so this is driven through
`GET /v1/flights/import/{job}` over the real ASGI stack with the real `aerset_app`
role, against a job closed the way the worker closes one — through
`app_platform_finish_flight_import`. A double for the row would prove the function
agrees with the fixture and nothing about the column.

**2. Is the clock moved only where that can be defended?** A record stamps UTC
and «15:48» for a flight somebody remembers at 17:48 is a form corrected in two
places before it can be saved. So the times move to the zone of the TAKE-OFF
POINT — the only zone the file gives any evidence for — and outside Spain's two
zones nothing moves and `times_zone` stays empty, which is the state the screen
already warns about.

**3. Does the place come from OUR data first?** A studio's own Location is a name
somebody chose and beats a name a service composed. The reverse geocode is the
fallback, it is the only thing in this import that touches the network, and it is
driven here through a doubled transport — a suite that reached IGN would be a
suite that fails when somebody else's service is down. The `network` marker keeps
the one probe that does go out excluded by default.

**4. Does a `.txt` with nothing attached to it get read?** It used to be the
opposite question — whether the rewritten consent refusal still said what DJI's
agreement obliges. ADR-026's amendment 3 retired that consent on 2026-09-09, so
there is no refusal left to word: what is checked is that the same request now
answers 202, and that the key is gone from the catalogue in every language.

It skips —never silently passes— when the database or migration 0105 is not
there. The fixtures are `black_box.py`'s, through `conftest.py`.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, time

import httpx2
import pytest
from black_box import PROPOSAL, a_drone, as_, finish_the_job, upload
from sqlalchemy import text

from aerset_api.routes import logbook
from aerset_api.routes.logbook import (
    PLACE_RADIUS_M,
    Prefill,
    _place_from_cartociudad,
    build_prefill,
    complete_the_dji_proposal,
    local_zone_of,
    reverse_geocode,
    take_off_point,
)
from aerset_domain.geotrack import encode_polyline
from aerset_domain.language import LOCALES
from aerset_domain.messages import REFUSALS

#: Santander's town hall, which is where the local sample records take off from.
#: A real point and not a round pair: the whole of this file is about answers
#: that depend on WHERE, so a coordinate at (0, 0) would exercise nothing.
SANTANDER = (43.4623, -3.8099)

#: A track that starts with the samples taken before the GPS locked. Those are
#: not a position — taken as good they put the take-off point in the Gulf of
#: Guinea — and this is what proves the derivation skips them.
UNLOCKED_THEN_SANTANDER = encode_polyline([(0.0, 0.0), (0.0, 0.0), SANTANDER])


@pytest.fixture(autouse=True)
def _forget_the_geocoder_cache():
    """The reverse geocode remembers points, and a cache shared between tests is
    a test passing on the answer another one left behind."""
    logbook._GEOCODE_CACHE.clear()
    yield
    logbook._GEOCODE_CACHE.clear()


def _ign(answer: dict | None, *, status: int = 200) -> httpx2.AsyncClient:
    """IGN, doubled. `answer=None` is the empty body the service really returns
    when it is asked too fast, measured 2026-09-09 — not an invented failure mode.

    A CLIENT and not a transport, because that is what the function under test
    takes: handing it a transport would test that the double is shaped like the
    thing rather than that the code calls it.
    """

    def handle(request: httpx2.Request) -> httpx2.Response:
        assert request.url.host == "www.cartociudad.es", request.url
        if answer is None:
            return httpx2.Response(status)
        return httpx2.Response(status, json=answer)

    return httpx2.AsyncClient(transport=httpx2.MockTransport(handle))


# ---------------------------------------------------------------------------
# 1 · The take-off point, and the zone it decides
# ---------------------------------------------------------------------------


def test_the_take_off_point_is_the_first_LOCATED_vertex() -> None:
    """The same derivation `_aplica_log` writes onto `flights.home_lat`.

    It has to be the same one or the place proposed for the form and the place
    the replay draws the house on describe different flights.
    """
    point = take_off_point(UNLOCKED_THEN_SANTANDER)
    assert point is not None
    assert round(point[0], 4) == SANTANDER[0]
    assert round(point[1], 4) == SANTANDER[1]


def test_a_track_with_no_position_has_no_take_off_point() -> None:
    assert take_off_point(encode_polyline([(0.0, 0.0), (0.0, 0.0)])) is None
    assert take_off_point(None) is None
    assert take_off_point("") is None


@pytest.mark.parametrize(
    ("point", "zone"),
    [
        (SANTANDER, "Europe/Madrid"),
        ((40.4168, -3.7038), "Europe/Madrid"),  # Madrid
        ((39.5696, 2.6502), "Europe/Madrid"),  # Palma, the Balearics
        ((28.4636, -16.2518), "Atlantic/Canary"),  # Santa Cruz de Tenerife
        ((48.8566, 2.3522), None),  # Paris: another zone, and we do not guess
        # Lisbon sits inside the peninsular box and runs an hour behind Madrid;
        # until #279 it was converted to Madrid time without a word.
        ((38.7223, -9.1393), None),
        ((-33.4489, -70.6693), None),  # Santiago de Chile
        (None, None),
    ],
)
def test_the_zone_is_the_take_off_points_or_nothing(point, zone) -> None:
    """`None` is the honest answer everywhere else, and it is NOT a fallback to
    UTC: it means the times stay as the file wrote them and the screen keeps
    warning about it. A longitude divided by fifteen is an hour nobody measured.
    """
    assert local_zone_of(point) == zone


# ---------------------------------------------------------------------------
# 2 · The clock
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_summer_flight_comes_out_in_local_time() -> None:
    prefill = await build_prefill(
        _no_locations(),
        "t",
        started=datetime(2026, 5, 31, 15, 48, 13, tzinfo=UTC),
        ended=datetime(2026, 5, 31, 16, 6, 0, tzinfo=UTC),
        polyline=None,
        client=_ign(None),
    )
    # No polyline, so no point, so no zone: nothing moves.
    assert prefill.times_zone is None
    assert prefill.start_time == time(15, 48)


@pytest.mark.asyncio
async def test_the_zone_of_the_take_off_point_moves_the_clock() -> None:
    prefill = await build_prefill(
        _no_locations(),
        "t",
        started=datetime(2026, 5, 31, 15, 48, 13, tzinfo=UTC),
        ended=datetime(2026, 5, 31, 16, 6, 0, tzinfo=UTC),
        polyline=encode_polyline([SANTANDER]),
        client=_ign(None),
    )
    assert prefill.times_zone == "Europe/Madrid"
    assert prefill.flown_on == date(2026, 5, 31)
    assert prefill.start_time == time(17, 48)
    assert prefill.end_time == time(18, 6)


@pytest.mark.asyncio
async def test_winter_is_an_hour_less_than_summer_over_the_same_point() -> None:
    """The offset is not a constant, and a conversion written as `+2` would be
    right for half the year and silently wrong for the other half."""
    prefill = await build_prefill(
        _no_locations(),
        "t",
        started=datetime(2026, 1, 15, 15, 48, 13, tzinfo=UTC),
        ended=None,
        polyline=encode_polyline([SANTANDER]),
        client=_ign(None),
    )
    assert prefill.start_time == time(16, 48)


@pytest.mark.asyncio
async def test_the_conversion_can_move_the_DATE() -> None:
    """23:30 UTC on the 31st is 01:30 on the 1st in Madrid. A prefill that moved
    the hour and kept the UTC date would file the flight on the wrong day, in the
    column a logbook is read by."""
    prefill = await build_prefill(
        _no_locations(),
        "t",
        started=datetime(2026, 5, 31, 23, 30, tzinfo=UTC),
        ended=None,
        polyline=encode_polyline([SANTANDER]),
        client=_ign(None),
    )
    assert prefill.flown_on == date(2026, 6, 1)
    assert prefill.start_time == time(1, 30)


@pytest.mark.asyncio
async def test_outside_spain_nothing_is_converted_and_the_screen_still_warns() -> None:
    prefill = await build_prefill(
        _no_locations(),
        "t",
        started=datetime(2026, 5, 31, 15, 48, tzinfo=UTC),
        ended=None,
        polyline=encode_polyline([(48.8566, 2.3522)]),
        client=_ign(None),
    )
    assert prefill.times_zone is None
    assert prefill.start_time == time(15, 48)


# ---------------------------------------------------------------------------
# 3 · The place
# ---------------------------------------------------------------------------


def test_the_municipality_carries_its_province() -> None:
    assert (
        _place_from_cartociudad({"muni": "Santander", "province": "Cantabria"})
        == "Santander (Cantabria)"
    )


def test_a_municipality_that_is_its_own_province_is_not_repeated() -> None:
    assert _place_from_cartociudad({"muni": "Madrid", "province": "Madrid"}) == "Madrid"


def test_poblacion_is_the_FALLBACK_and_never_the_first_choice() -> None:
    """`poblacion` is the settlement of the nearest portal, which for a point
    between two villages is whichever one the road was numbered from. `muni` is a
    boundary, so it wins whenever it is there."""
    assert _place_from_cartociudad({"muni": "Camargo", "poblacion": "Muriedas"}) == "Camargo"
    assert _place_from_cartociudad({"poblacion": "Muriedas"}) == "Muriedas"


def test_an_answer_with_no_municipality_is_no_place() -> None:
    assert _place_from_cartociudad({}) is None
    assert _place_from_cartociudad({"province": "Cantabria"}) is None


@pytest.mark.asyncio
async def test_the_reverse_geocode_reads_the_municipality() -> None:
    place = await reverse_geocode(
        SANTANDER,
        client=_ign({"muni": "Santander", "province": "Cantabria"}),
    )
    assert place == "Santander (Cantabria)"


@pytest.mark.asyncio
async def test_a_204_is_no_place_and_never_an_error() -> None:
    """Measured against the real service on 2026-09-09: asked too fast it answers
    204 with an empty body. An import must not fail because a courtesy did."""
    assert await reverse_geocode(SANTANDER, client=_ign(None, status=204)) is None


@pytest.mark.asyncio
async def test_a_network_that_is_not_there_is_no_place_and_never_an_error() -> None:
    def explode(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no route to host", request=request)

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(explode))
    assert await reverse_geocode(SANTANDER, client=client) is None


@pytest.mark.asyncio
async def test_the_same_point_is_asked_about_ONCE() -> None:
    """A reload of `?job=<id>` re-reads the same job, and the take-off point of a
    flight that already happened cannot have moved."""
    calls: list[httpx2.Request] = []

    def count(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(200, json={"muni": "Santander", "province": "Cantabria"})

    client = httpx2.AsyncClient(transport=httpx2.MockTransport(count))
    assert await reverse_geocode(SANTANDER, client=client) == "Santander (Cantabria)"
    assert await reverse_geocode(SANTANDER, client=client) == "Santander (Cantabria)"
    assert len(calls) == 1


@pytest.mark.network
@pytest.mark.asyncio
async def test_the_REAL_service_answers_a_municipality() -> None:
    """The probe that keeps the doubles above from being a story about a shape we
    invented. Excluded by default (`-m "not network"`); it says why it skipped
    rather than passing when IGN is unreachable.
    """
    try:
        place = await reverse_geocode(SANTANDER)
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"CartoCiudad unreachable: {exc}")
    if place is None:
        pytest.skip("CartoCiudad answered nothing for this point")
    assert "Santander" in place


# ---------------------------------------------------------------------------
# 4 · The studio's own Location wins over the geocoder
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_saved_location_within_the_radius_is_the_place(
    black_box_engine, black_box_studios
) -> None:
    """A name somebody chose beats a name a service composed, so the query runs
    first and the geocoder is only asked when nothing is near."""
    tenant, *_ = black_box_studios["tenants"]
    user = black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user) as client:
        r = await client.post(
            "/locations",
            json={"name": "Faro de Cabo Mayor", "lat": SANTANDER[0], "lon": SANTANDER[1]},
        )
        assert r.status_code == 201, r.text

    prefill = await _prefill_as(
        black_box_engine,
        tenant,
        polyline=encode_polyline([SANTANDER]),
        answer={"muni": "Santander", "province": "Cantabria"},
    )
    assert prefill.place == "Faro de Cabo Mayor"
    assert prefill.place_source == "location"


@pytest.mark.asyncio
async def test_a_location_BEYOND_the_radius_does_not_name_the_flight(
    black_box_engine, black_box_studios
) -> None:
    """The radius is what a Location IS: a point somebody saved to describe where
    they shoot. Too loose and it starts naming the next village."""
    tenant, *_ = black_box_studios["tenants"]
    user = black_box_studios["users"][0]
    # Roughly 2 km north — comfortably outside PLACE_RADIUS_M and close enough
    # that a comparison written in degrees rather than metres would pass.
    async with as_(black_box_engine, tenant, user) as client:
        r = await client.post(
            "/locations",
            json={"name": "Otro sitio", "lat": SANTANDER[0] + 0.018, "lon": SANTANDER[1]},
        )
        assert r.status_code == 201, r.text

    assert PLACE_RADIUS_M == 500
    prefill = await _prefill_as(
        black_box_engine,
        tenant,
        polyline=encode_polyline([SANTANDER]),
        answer={"muni": "Santander", "province": "Cantabria"},
    )
    assert prefill.place == "Santander (Cantabria)"
    assert prefill.place_source == "cartociudad"


@pytest.mark.asyncio
async def test_another_studios_location_is_not_offered(black_box_engine, black_box_studios) -> None:
    """Ordinary tenant data, so this is the frontier and not a nicety: naming
    somebody's flight after another studio's saved point publishes that point."""
    mine, theirs = black_box_studios["tenants"]
    user = black_box_studios["users"][0]
    async with as_(black_box_engine, theirs, user) as client:
        r = await client.post(
            "/locations",
            json={"name": "Su sitio", "lat": SANTANDER[0], "lon": SANTANDER[1]},
        )
        assert r.status_code == 201, r.text

    prefill = await _prefill_as(
        black_box_engine,
        mine,
        polyline=encode_polyline([SANTANDER]),
        answer={"muni": "Santander", "province": "Cantabria"},
    )
    assert prefill.place != "Su sitio"
    assert prefill.place_source == "cartociudad"


@pytest.mark.asyncio
async def test_with_no_track_there_is_no_place_and_nobody_is_asked(
    black_box_engine, black_box_studios
) -> None:
    """A CSV with no coordinates leaves the field empty, which is what it was
    before any of this existed — and IGN is not asked about a point we do not
    have."""
    tenant, *_ = black_box_studios["tenants"]
    calls: list[httpx2.Request] = []

    def count(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(200, json={"muni": "Santander"})

    async with _session_of(black_box_engine, tenant) as session:
        prefill = await build_prefill(
            session,
            tenant,
            started=None,
            ended=None,
            polyline=None,
            client=httpx2.AsyncClient(transport=httpx2.MockTransport(count)),
        )
    assert prefill.place is None
    assert prefill.place_source is None
    assert calls == []


# ---------------------------------------------------------------------------
# 5 · The whole thing, over the wire the screen really reads
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_finished_job_answers_the_shape_the_SCREEN_reads(
    black_box_engine, black_box_admin_engine, black_box_studios, monkeypatch
) -> None:
    """The end of it: what the worker stored is `asdict(summary)`, and what the
    form needs is `FlightImportOut`'s vocabulary. Driven through the route with
    the app role, because the proposal is a `jsonb` column and a double for the
    row would prove the function agrees with the fixture.
    """
    tenant, *_ = black_box_studios["tenants"]
    user = black_box_studios["users"][0]

    async def fake_geocode(point, *, client=None):
        return "Santander (Cantabria)"

    monkeypatch.setattr(logbook, "reverse_geocode", fake_geocode)

    async with as_(black_box_engine, tenant, user) as client:
        await a_drone(client, uuid.uuid4().hex[:6])
        r = await upload(client, _a_dji_file())
        assert r.status_code == 202, r.text
        job = r.json()["job_id"]

        # The worker's own shape: ISO stamps, `unread`, and NONE of the three
        # derived fields. That is the whole seam this issue closes.
        proposal = {
            **PROPOSAL,
            "started_at": "2026-05-31T15:48:13+00:00",
            "ended_at": "2026-05-31T16:06:00+00:00",
            "times_are_utc": True,
            "polyline": UNLOCKED_THEN_SANTANDER,
            "unread": ["los ciclos y la capacidad de diseño de la batería"],
        }
        proposal.pop("flown_on", None)
        await finish_the_job(
            black_box_admin_engine,
            job,
            proposal=proposal,
            telemetry=None,
            events=[],
            photos=[],
        )

        answered = (await client.get(f"/flights/import/{job}")).json()["proposal"]

    assert answered["flown_on"] == "2026-05-31"
    assert answered["start_time"] == "17:48:00"
    assert answered["end_time"] == "18:06:00"
    assert answered["times_zone"] == "Europe/Madrid"
    assert answered["place"] == "Santander (Cantabria)"
    assert answered["place_source"] == "cartociudad"
    # The wire key is `no_leido` and the domain's is `unread`, spelled apart on
    # purpose — the seam `_propose_from_a_csv` writes down.
    assert answered["no_leido"] == ["los ciclos y la capacidad de diseño de la batería"]
    assert answered["source_name"]
    # `times_are_utc` describes the FILE and is not rewritten: the two answer two
    # different questions, «what did the file carry» and «what am I reading».
    assert answered["times_are_utc"] is True


@pytest.mark.asyncio
async def test_the_aircraft_is_matched_by_its_SERIAL(
    black_box_engine, black_box_admin_engine, black_box_studios, monkeypatch
) -> None:
    """It was read by the screen and written by nobody, which is the quietest of
    the four findings: `matchedBySerial` was false for every DJI read, so the
    selector opened on the first drone and the row never said «encontrada por su
    número de serie». Only the battery had its lookup (migration 0108).
    """
    tenant, *_ = black_box_studios["tenants"]
    user = black_box_studios["users"][0]

    async def no_geocode(point, *, client=None):
        return None

    monkeypatch.setattr(logbook, "reverse_geocode", no_geocode)

    async with as_(black_box_engine, tenant, user) as client:
        drone = await a_drone(client, "PREFILL")
        r = await upload(client, _a_dji_file())
        job = r.json()["job_id"]
        await finish_the_job(
            black_box_admin_engine,
            job,
            proposal={**PROPOSAL, "aircraft_sn": "SN-PREFILL"},
            telemetry=None,
            events=[],
            photos=[],
        )
        answered = (await client.get(f"/flights/import/{job}")).json()["proposal"]
    assert answered["equipment_id"] == drone


@pytest.mark.asyncio
async def test_a_serial_this_studio_has_not_registered_matches_NOTHING(
    black_box_engine, black_box_admin_engine, black_box_studios, monkeypatch
) -> None:
    """`None` is what makes the screen offer «date de alta la aeronave» instead
    of quietly picking somebody's first drone for a record it never flew."""
    mine, theirs = black_box_studios["tenants"]
    user = black_box_studios["users"][0]

    async def no_geocode(point, *, client=None):
        return None

    monkeypatch.setattr(logbook, "reverse_geocode", no_geocode)

    # Registered in the OTHER studio: the frontier and not a nicety.
    async with as_(black_box_engine, theirs, user) as client:
        await a_drone(client, "ELSEWHERE")

    async with as_(black_box_engine, mine, user) as client:
        r = await upload(client, _a_dji_file())
        job = r.json()["job_id"]
        await finish_the_job(
            black_box_admin_engine,
            job,
            proposal={**PROPOSAL, "aircraft_sn": "SN-ELSEWHERE"},
            telemetry=None,
            events=[],
            photos=[],
        )
        answered = (await client.get(f"/flights/import/{job}")).json()["proposal"]
    assert answered["equipment_id"] is None


@pytest.mark.asyncio
async def test_an_empty_serial_matches_NOTHING(black_box_engine, black_box_studios) -> None:
    """The inventory form stores what somebody typed, so a row saved with the
    serial blank holds the empty string — and comparing it to another empty
    string would match every record that carried no serial to the first such row.
    """
    tenant, *_ = black_box_studios["tenants"]
    async with _session_of(black_box_engine, tenant) as session:
        assert await logbook.aircraft_in_inventory(session, tenant, "") is None
        assert await logbook.aircraft_in_inventory(session, tenant, "   ") is None
        assert await logbook.aircraft_in_inventory(session, tenant, None) is None


@pytest.mark.asyncio
async def test_the_stored_proposal_is_NOT_rewritten(
    black_box_engine, black_box_admin_engine, black_box_studios, monkeypatch
) -> None:
    """The proposal is what the worker MEASURED and `confirm_flight_import` reads
    `_DJI_FLIGHT_COLUMNS` out of it. Writing a zone conversion back onto it would
    put a derived value into the column a serial number is read from.
    """
    tenant, *_ = black_box_studios["tenants"]
    user = black_box_studios["users"][0]

    async def fake_geocode(point, *, client=None):
        return "Santander (Cantabria)"

    monkeypatch.setattr(logbook, "reverse_geocode", fake_geocode)

    async with as_(black_box_engine, tenant, user) as client:
        r = await upload(client, _a_dji_file())
        job = r.json()["job_id"]
        await finish_the_job(
            black_box_admin_engine,
            job,
            proposal={
                **PROPOSAL,
                "started_at": "2026-05-31T15:48:13+00:00",
                "polyline": encode_polyline([SANTANDER]),
            },
            telemetry=None,
            events=[],
            photos=[],
        )
        await client.get(f"/flights/import/{job}")

    async with black_box_admin_engine.begin() as conn:
        stored = (
            await conn.execute(
                text("SELECT proposal FROM flight_import_jobs WHERE id = :id"), {"id": job}
            )
        ).scalar_one()
    if isinstance(stored, str):
        stored = json.loads(stored)
    assert "place" not in stored
    assert "times_zone" not in stored
    assert stored["started_at"] == "2026-05-31T15:48:13+00:00"


@pytest.mark.asyncio
async def test_completing_a_proposal_returns_a_COPY(monkeypatch) -> None:
    """A copy and not the row's own dict, which is the property the route relies
    on: `confirm_flight_import` writes `_DJI_FLIGHT_COLUMNS` out of what the
    worker stored, so a function that mutated it in place would put a zone
    conversion into the column a serial number is read from."""

    async def fake_geocode(point, *, client=None):
        return "Santander (Cantabria)"

    monkeypatch.setattr(logbook, "reverse_geocode", fake_geocode)
    stored = {
        "source": "DJI",
        "started_at": "2026-05-31T15:48:13+00:00",
        "polyline": encode_polyline([SANTANDER]),
        "unread": ["la posición del piloto"],
    }
    filled = await complete_the_dji_proposal(_no_locations(), "t", stored, filename="rec.txt")
    assert filled is not stored
    assert "place" not in stored
    # `mode="json"`, so what lands in the dict is what the wire carries — an
    # ISO string and not a `date`. The route hands this straight to FastAPI.
    assert filled["flown_on"] == "2026-05-31"
    assert filled["no_leido"] == ["la posición del piloto"]
    assert filled["filename"] == "rec.txt"


def test_a_malformed_stamp_is_treated_as_absent() -> None:
    """A status route that 500s over a bad stamp hides a proposal that is
    otherwise perfectly readable."""
    assert logbook._moment("not a date") is None
    assert logbook._moment(None) is None
    assert logbook._moment("") is None
    assert logbook._moment("2026-05-31T15:48:13") == datetime(2026, 5, 31, 15, 48, 13, tzinfo=UTC)


# ---------------------------------------------------------------------------
# 6 · The refusal that is no longer raised
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_txt_with_nothing_attached_is_read_and_not_refused(
    black_box_engine, black_box_studios
) -> None:
    """This REPLACES the three tests that pinned `dji.consent_required`.

    They asserted that a `.txt` uploaded without a consent came back 422 in the
    reader's language, that the sentence still made the claim DJI's agreement
    obliges, and that it no longer ended in «Acepta antes de subirlo». The owner
    retired the consent on 2026-09-09 (ADR-026's amendment 3) — «importas y lees,
    punto» — so there is no refusal left to word. The claim did not disappear
    with it: it moved to `/legal/privacidad`, and the sweep that keeps that page
    honest is a reader, not this file.

    What is asserted here is the same request the old test made — a `.txt` and
    nothing else in the body — answering **202** instead of 422.
    """
    tenant, *_ = black_box_studios["tenants"]
    user = black_box_studios["users"][0]
    async with as_(black_box_engine, tenant, user, locale="en") as client:
        r = await upload(client, _a_dji_file())
    assert r.status_code == 202, r.text
    assert r.json()["status"] == "queued"


@pytest.mark.parametrize("locale", sorted(LOCALES))
def test_the_catalogue_no_longer_words_a_consent_refusal(locale: str) -> None:
    """A key that is retired has to be gone from the catalogue too, or the copy
    outlives the condition — which is what `test_refusal_catalogue.py`'s
    `test_the_catalogue_carries_nothing_nobody_raises` exists to forbid. This is
    the same property said from the side that used to depend on the sentence.
    """
    assert "dji.consent_required" not in REFUSALS[locale].refusals


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _a_dji_file() -> bytes:
    from black_box import a_dji_header

    return a_dji_header()


def _no_locations():
    """A session that answers «this studio has saved no location».

    The clock tests are about the clock, so the studio's own data is taken out of
    the picture rather than seeded: what they must not depend on is whether a
    Location happens to be near the point. The place half is measured against the
    real database further down, which is where it belongs.
    """

    class _Empty:
        async def execute(self, *_args, **_kwargs):
            return _Empty()

        def __iter__(self):
            return iter(())

    return _Empty()


def _session_of(engine, tenant_id: str):
    from contextlib import asynccontextmanager

    from aerset_api.auth import set_tenant_context
    from aerset_domain.persistence.database import build_session_factory

    factory = build_session_factory(engine)

    @asynccontextmanager
    async def _open():
        async with factory() as session:
            await set_tenant_context(session, tenant_id)
            yield session

    return _open()


async def _prefill_as(engine, tenant_id: str, *, polyline: str, answer: dict) -> Prefill:
    async with _session_of(engine, tenant_id) as session:
        return await build_prefill(
            session,
            tenant_id,
            started=None,
            ended=None,
            polyline=polyline,
            client=_ign(answer),
        )
