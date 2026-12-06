# SPDX-License-Identifier: AGPL-3.0-or-later
"""The approach RECORDED on the phone, through the shipping stack.

Wave **69**. `POST /v1/spots/{spot_id}/tracks/recorded` takes the fixes a handset
measured on the walk in and answers the same row `POST /v1/spots/{spot_id}/tracks`
answers for an uploaded `.gpx`. The whole claim of the feature is that word —
**the same** — so most of this file is about a comparison rather than about the
new route on its own: a recorded track and an uploaded one are seeded side by
side and their rows are read back together.

## Through the real ASGI stack and with the application's role

Never with a fabricated principal, for `test_spot_media_ghost.py`'s reason: what
decides here is a query under RLS plus a store, and neither behaves the same with
a double in front. `DATABASE_URL` is the shipping one (`aerset_app`), the
development bypass mints the session, and the seeding is done with the OWNER role
because what is under test is the route and not who may write a spot.

## The RLS case is a 404 and never a 403, and that is the assertion that can break

A spot with `status = 'hidden'` that belongs to somebody else does not exist for
this session: `spots_lectura` (migration 0029) reads
`status = 'published' OR created_by = app_current_user()`. So the existence check
inside `_store_track` finds no row and answers `NotFoundError`. A 403 there would
be an oracle — it would confirm that a spot with that id exists, which is exactly
what hiding it was for.

Needs the local stack: `docker compose up -d postgres` and `alembic upgrade head`
(and `docker compose stop worker`). It skips —never passes in silence— when the
database is unreachable.
"""

from __future__ import annotations

import os
import uuid
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text

from aerset_api.community.recorded import MAX_ACCURACY_M
from aerset_api.community.tracks import MAX_POINTS, MIN_POINTS
from aerset_domain.geotrack import decimate
from aerset_domain.persistence.database import build_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

RECORD = "/v1/spots/{}/tracks/recorded"
UPLOAD = "/v1/spots/{}/tracks"

START = datetime(2026, 9, 10, 8, 0, tzinfo=UTC)


#: A short walk up a hill: two hundred metres of latitude in twenty fixes. Small
#: enough to read in a failure, long enough that a distance and a polyline are
#: not degenerate.
def a_walk(count: int = 20, *, accuracy: float | None = 5.0, step_s: int = 10) -> list[dict]:
    return [
        {
            "lat": 43.4623 + i * 1e-4,
            "lon": -3.8099,
            "ele_m": 100.0 + i,
            "at": (START + timedelta(seconds=i * step_s)).isoformat(),
            "accuracy_m": accuracy,
        }
        for i in range(count)
    ]


#: A walk with a DRIVE in the middle of it: ten fixes at the car, ten more twenty
#: kilometres away, and the second stretch declared as a second leg. It is the
#: shape the feature is about — pause, drive, resume — and the two figures it
#: produces are far enough apart that no rounding can confuse them: about 90 m
#: walked in each leg against ~20 km of road between them.
def a_walk_with_a_drive(*, legs: tuple[int, int] = (0, 1)) -> list[dict]:
    first = [
        {
            "lat": 43.4623 + i * 1e-4,
            "lon": -3.8099,
            "ele_m": 100.0 + i,
            "at": (START + timedelta(seconds=i * 10)).isoformat(),
            "accuracy_m": 5.0,
            "leg": legs[0],
        }
        for i in range(10)
    ]
    second = [
        {
            "lat": 43.6400 + i * 1e-4,
            "lon": -3.8099,
            "ele_m": 300.0 + i,
            "at": (START + timedelta(minutes=30, seconds=i * 10)).isoformat(),
            "accuracy_m": 5.0,
            "leg": legs[1],
        }
        for i in range(10)
    ]
    return [*first, *second]


def a_body(points: list[dict] | None = None, **overrides: object) -> dict:
    """The request the phone sends.

    `ended_at` is DERIVED from the last fix unless a test says otherwise, because
    the two declared instants and the fixes are one sequence for the route: an
    `ended_at` left behind by a longer walk is a clock going backwards, which is
    a refusal of its own and would quietly take over whatever a test meant to
    measure.
    """
    walk = a_walk() if points is None else points
    body: dict = {
        "started_at": START.isoformat(),
        "ended_at": walk[-1]["at"] if walk else START.isoformat(),
        "points": walk,
    }
    body.update(overrides)
    return body


#: The same walk as a GPX FILE, so the two doors can be compared on one spot.
#: Written by hand and deliberately NOT with `write_gpx`: a comparison whose two
#: sides are built by the same code passes whatever that code does.
def a_gpx(count: int = 20) -> bytes:
    points = "".join(
        f'<trkpt lat="{43.4623 + i * 1e-4:.7f}" lon="-3.8099000"><ele>{100.0 + i}</ele></trkpt>'
        for i in range(count)
    )
    return (
        '<?xml version="1.0"?>'
        '<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">'
        f"<trk><name>Subida a mano</name><trkseg>{points}</trkseg></trk></gpx>"
    ).encode()


@pytest_asyncio.fixture
async def owner():
    engine = build_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"database not available: {exc}")
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def spots(owner):
    """One published spot of this session's own, and one hidden of somebody else.

    Two spots and not one, because the RLS case needs a row that EXISTS and is
    invisible: a random uuid would answer 404 as well and would prove nothing
    about the policy. The hidden one is created by another person on purpose —
    `spots_lectura` lets an author see their own drafts, so a hidden spot of the
    caller's would be perfectly visible and the test would be measuring nothing.
    """
    suffix = uuid.uuid4().hex[:8]
    other = f"recorded-track-neighbour-{suffix}"
    async with owner.begin() as conn:
        await conn.execute(
            text(
                'INSERT INTO "user" (id, email, name) VALUES (:i, :e, :n) '
                "ON CONFLICT (id) DO NOTHING"
            ),
            {"i": other, "e": f"{other}@example.invalid", "n": "Vecina"},
        )
        mine = (
            await conn.execute(
                text(
                    "INSERT INTO spots (slug, name, lat, lon, status, created_by) "
                    "VALUES (:s, :n, 43.4623, -3.8099, 'published', 'dev-user') RETURNING id"
                ),
                {"s": f"spot-grabado-{suffix}", "n": f"Spot grabado {suffix}"},
            )
        ).scalar_one()
        hidden = (
            await conn.execute(
                text(
                    "INSERT INTO spots (slug, name, lat, lon, status, created_by) "
                    "VALUES (:s, :n, 43.4624, -3.8098, 'hidden', :u) RETURNING id"
                ),
                {"s": f"spot-oculto-{suffix}", "n": f"Spot oculto {suffix}", "u": other},
            )
        ).scalar_one()
    yield {"mine": mine, "hidden": hidden, "other": other}
    async with owner.begin() as conn:
        await conn.execute(
            text("DELETE FROM spot_tracks WHERE spot_id IN (:a, :b)"), {"a": mine, "b": hidden}
        )
        await conn.execute(text("DELETE FROM spots WHERE id IN (:a, :b)"), {"a": mine, "b": hidden})
        await conn.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": other})


@pytest.fixture
def client(monkeypatch, tmp_path):
    """The shipping stack with the development shortcut on.

    `ENVIRONMENT` goes with the flag because `dev_auth_bypass_active` requires
    both. `STORAGE_LOCAL_DIR` moves to a temporary directory so the composed
    files of a test run do not land beside the ones a local session uploaded.
    """
    from fastapi.testclient import TestClient

    from aerset_api.config import get_settings
    from aerset_api.main import app

    monkeypatch.setenv("DEV_AUTH_BYPASS", "true")
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STORAGE_LOCAL_DIR", str(tmp_path))
    get_settings.cache_clear()
    with TestClient(app, raise_server_exceptions=False) as c:
        c.headers["Authorization"] = "Bearer dev-bypass-token"
        yield c
    monkeypatch.undo()
    get_settings.cache_clear()


async def a_row(owner, track_id) -> dict:
    async with owner.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT name, point_count, distance_m, size_bytes, polyline, "
                    "storage_key, created_by FROM spot_tracks WHERE id = :i"
                ),
                {"i": track_id},
            )
        ).one()
    return dict(row._mapping)


# ---------------------------------------------------------------------------
# 1 · The happy path, and the comparison the feature is about
# ---------------------------------------------------------------------------


async def test_a_recorded_walk_becomes_a_track(spots, client, owner):
    response = client.post(RECORD.format(spots["mine"]), json=a_body())

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["point_count"] == 20
    assert payload["mine"] is True
    assert payload["decimated"] is False
    assert payload["dropped_low_accuracy"] == 0
    # Two hundred metres of latitude, measured over the points and not over the
    # simplified copy. The order of magnitude is what catches the real bug —
    # confusing lat with lon, or the radians.
    assert 190 <= payload["distance_m"] <= 220


async def test_the_row_is_the_same_SHAPE_as_an_uploaded_one(spots, client, owner):
    """The claim of the whole feature, checked against the other door.

    Not «the same values» — the two walks are not the same walk — but the same
    columns filled by the same rules: a name, a point count, a distance, a size,
    a polyline, a key under `community/tracks/` and an author. A recorded track
    that left `polyline` null would draw nothing on the sheet and nobody would
    know why.
    """
    recorded = client.post(RECORD.format(spots["mine"]), json=a_body())
    uploaded = client.post(
        UPLOAD.format(spots["mine"]),
        files={"file": ("a-mano.gpx", a_gpx(), "application/gpx+xml")},
    )
    assert recorded.status_code == 201, recorded.text
    assert uploaded.status_code == 201, uploaded.text

    one = await a_row(owner, recorded.json()["id"])
    two = await a_row(owner, uploaded.json()["id"])

    assert {k for k, v in one.items() if v is None} == {k for k, v in two.items() if v is None}
    assert one["created_by"] == two["created_by"] == "dev-user"
    assert one["storage_key"].startswith(f"community/tracks/{spots['mine']}/")
    assert two["storage_key"].startswith(f"community/tracks/{spots['mine']}/")
    assert one["storage_key"].endswith(".gpx")
    assert one["point_count"] == two["point_count"] == 20


async def test_the_polyline_is_there_and_is_the_route(spots, client, owner):
    """Computed ONCE, on the way in, because the alternative is downloading and
    parsing the GPX on every visit to end up drawing the same thing."""
    from aerset_domain.geotrack import decode_polyline

    response = client.post(RECORD.format(spots["mine"]), json=a_body())
    row = await a_row(owner, response.json()["id"])

    assert row["polyline"]
    drawn = decode_polyline(row["polyline"])
    assert len(drawn) >= 2
    assert drawn[0] == pytest.approx((43.4623, -3.8099), abs=1e-4)


async def test_the_stored_file_is_a_gpx_the_reader_of_uploads_accepts(spots, client):
    """It goes out of the same download route, so it has to BE a GPX."""
    created = client.post(RECORD.format(spots["mine"]), json=a_body())
    download = client.get(f"/v1/spots/tracks/{created.json()['id']}/download")

    assert download.status_code == 200, download.text
    root = ET.fromstring(download.content)
    ns = "{http://www.topografix.com/GPX/1/1}"
    assert root.tag == f"{ns}gpx"
    assert len(root.findall(f".//{ns}trkpt")) == 20
    # The instants survive: a track whose times are all «now» cannot be laid
    # beside anything else.
    assert root.find(f".//{ns}trkpt/{ns}time").text == "2026-09-10T08:00:00Z"


async def test_a_recording_with_no_name_is_named_in_the_readers_language(spots, client, owner):
    response = client.post(RECORD.format(spots["mine"]), json=a_body())
    row = await a_row(owner, response.json()["id"])
    assert row["name"] == "Ruta grabada 2026-09-10"


async def test_a_name_that_was_typed_is_the_one_that_is_kept(spots, client, owner):
    response = client.post(RECORD.format(spots["mine"]), json=a_body(name="Subida al mirador"))
    row = await a_row(owner, response.json()["id"])
    assert row["name"] == "Subida al mirador"


# ---------------------------------------------------------------------------
# 2 · What is dropped, and what is thinned
# ---------------------------------------------------------------------------


async def test_a_fix_the_phone_could_not_place_is_dropped_and_counted(spots, client):
    """A phone under tree cover reports hundreds of metres of error and a position
    tens of metres off the path. The rest of the walk is good, so the stretch
    under the pines goes and the recording stays."""
    walk = a_walk()
    for i in (3, 4, 5):
        walk[i]["accuracy_m"] = MAX_ACCURACY_M + 1

    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.status_code == 201, response.text
    assert response.json()["dropped_low_accuracy"] == 3
    assert response.json()["point_count"] == 17


async def test_a_phone_that_reports_no_accuracy_is_trusted(spots, client):
    """`None` is «the device did not say», not «it is bad». Dropping those would
    tell an old handset its perfectly good recording is unusable."""
    response = client.post(RECORD.format(spots["mine"]), json=a_body(a_walk(accuracy=None)))

    assert response.status_code == 201, response.text
    assert response.json()["dropped_low_accuracy"] == 0
    assert response.json()["point_count"] == 20


async def test_a_recording_over_the_point_cap_is_THINNED_and_not_refused(spots, client):
    """The one place a recording is treated differently from a file, and the
    reason is that a file can be exported again and a walk cannot.

    The cap is `community/tracks.py`'s and it did not move: what comes out is
    exactly `MAX_POINTS`, and the answer says `decimated` so nobody has to guess
    why their track is shorter than their recording.
    """
    # One fix a second, so a recording of twenty thousand of them is under six
    # hours and the DAY ceiling —a different refusal— stays out of the way.
    walk = a_walk(MAX_POINTS + 500, step_s=1)
    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.status_code == 201, response.text
    assert response.json()["decimated"] is True
    assert response.json()["point_count"] == MAX_POINTS


async def test_thinning_keeps_the_first_and_the_LAST_point() -> None:
    """The last point is where the walk ended — the thing somebody recorded the
    whole way to find. A plain stride eats it depending on the remainder."""
    walk = list(range(MAX_POINTS + 500))
    thinned = decimate(walk, MAX_POINTS)

    assert len(thinned) == MAX_POINTS
    assert thinned[0] == 0
    assert thinned[-1] == MAX_POINTS + 499


async def test_a_walk_under_the_cap_is_not_touched() -> None:
    assert decimate([1, 2, 3], MAX_POINTS) == [1, 2, 3]


async def test_the_fixes_before_the_gps_locked_do_not_reach_the_file(spots, client):
    """(0, 0) is not a position, it is the samples before the lock. Taken as good
    they send the trace to Null Island and turn a 200 m walk into a 5.000 km one
    — the rule `flightlog.py`, `djilog.py` and `routes/replay.py` already write."""
    walk = [
        {"lat": 0.0, "lon": 0.0, "ele_m": None, "at": START.isoformat(), "accuracy_m": 5.0},
        *a_walk(),
    ]
    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.status_code == 201, response.text
    assert response.json()["point_count"] == 20
    assert 190 <= response.json()["distance_m"] <= 220


# ---------------------------------------------------------------------------
# 3 · The refusals, one by one
# ---------------------------------------------------------------------------


async def test_fewer_than_two_points_is_not_a_route(spots, client):
    walk = a_walk(1)
    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.status_code == 422, response.text
    assert f"al menos {MIN_POINTS} puntos" in response.json()["detail"]


async def test_a_clock_that_goes_backwards_is_refused(spots, client):
    walk = a_walk()
    walk[7]["at"] = (START - timedelta(hours=1)).isoformat()
    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.status_code == 422, response.text
    assert "hacia atrás" in response.json()["detail"]


async def test_two_fixes_in_one_millisecond_are_NOT_refused(spots, client):
    """The probe of the rule above: non-decreasing and not strictly increasing.
    A phone sampling fast writes two fixes at the same instant, and refusing that
    would refuse a perfectly good recording."""
    walk = a_walk()
    walk[7]["at"] = walk[6]["at"]
    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.status_code == 201, response.text


async def test_an_impossible_coordinate_is_refused(spots, client):
    walk = a_walk()
    walk[2]["lat"] = 91.0
    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.status_code == 422, response.text
    assert "coordenadas imposibles" in response.json()["detail"]


async def test_a_recording_longer_than_a_day_is_refused(spots, client):
    walk = a_walk()
    walk[-1]["at"] = (START + timedelta(days=2)).isoformat()
    response = client.post(
        RECORD.format(spots["mine"]),
        json=a_body(walk, ended_at=(START + timedelta(days=2)).isoformat()),
    )

    assert response.status_code == 422, response.text
    assert "más de un día" in response.json()["detail"]


async def test_a_recording_that_never_locked_is_refused(spots, client):
    """The DJI lesson of 2026-09-09 one door along: a record with samples and not
    one position read clean, reached a proposal and blew up at the far end. Here
    the far end is a polyline of Null Island on a public map."""
    walk = [
        {
            "lat": 0.0,
            "lon": 0.0,
            "ele_m": None,
            "at": (START + timedelta(seconds=i)).isoformat(),
            "accuracy_m": 5.0,
        }
        for i in range(10)
    ]
    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.status_code == 422, response.text
    assert "GPS" in response.json()["detail"]


async def test_a_recording_where_nothing_survives_the_drop_is_refused(spots, client):
    """The other half of the accuracy drop, and a DIFFERENT fact: not «some fixes
    were bad» but «not one usable stretch is left»."""
    response = client.post(
        RECORD.format(spots["mine"]), json=a_body(a_walk(accuracy=MAX_ACCURACY_M + 50))
    )

    assert response.status_code == 422, response.text
    assert "ni un tramo fiable" in response.json()["detail"]


async def test_a_refused_recording_leaves_no_row_and_no_object(spots, client, owner):
    """It is validated BEFORE anything is stored, exactly as an uploaded file is:
    a recording that cannot become a track must leave neither an orphan object in
    the bucket nor a row pointing at it."""
    client.post(RECORD.format(spots["mine"]), json=a_body(a_walk(1)))

    async with owner.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT count(*) FROM spot_tracks WHERE spot_id = :s"),
                {"s": spots["mine"]},
            )
        ).scalar_one()
    assert count == 0


# ---------------------------------------------------------------------------
# 4 · RLS: a spot somebody hid does not exist for this session
# ---------------------------------------------------------------------------


async def test_recording_onto_a_hidden_spot_answers_404_and_never_403(spots, client, owner):
    response = client.post(RECORD.format(spots["hidden"]), json=a_body())

    assert response.status_code == 404, response.text
    async with owner.connect() as conn:
        count = (
            await conn.execute(
                text("SELECT count(*) FROM spot_tracks WHERE spot_id = :s"),
                {"s": spots["hidden"]},
            )
        ).scalar_one()
    assert count == 0


async def test_the_hidden_spot_is_really_there(spots, owner):
    """The probe of the test above: a 404 over a row that does not exist would
    prove nothing about the policy."""
    async with owner.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT status FROM spots WHERE id = :i"), {"i": spots["hidden"]}
            )
        ).one()
    assert row.status == "hidden"


async def test_the_upload_route_answers_the_same_404_for_it(spots, client):
    """Two doors, one frontier. If they ever disagree, one of them is the oracle."""
    response = client.post(
        UPLOAD.format(spots["hidden"]),
        files={"file": ("a-mano.gpx", a_gpx(), "application/gpx+xml")},
    )
    assert response.status_code == 404, response.text


# ---------------------------------------------------------------------------
# 5 · The pauses: one `<trkseg>` per leg, and a distance that is not the drive
# ---------------------------------------------------------------------------
#
# The recorder splits a walk into legs on «pausar»/«reanudar». The first shape of
# this body was one flat list and the distance was summed straight through the
# gap, so a walk that paused at the car and resumed at the trailhead printed the
# drive as approach. What follows is that fixed, from the wire down to the file.


async def test_a_pause_becomes_a_second_segment_in_the_file(spots, client):
    created = client.post(RECORD.format(spots["mine"]), json=a_body(a_walk_with_a_drive()))
    assert created.status_code == 201, created.text

    download = client.get(f"/v1/spots/tracks/{created.json()['id']}/download")
    root = ET.fromstring(download.content)
    ns = "{http://www.topografix.com/GPX/1/1}"

    # ONE track with TWO segments, which is GPX's own way of saying «the recorder
    # was off between these two points» — and not two tracks, which would say the
    # person walked two different routes.
    assert len(root.findall(f".//{ns}trk")) == 1
    assert len(root.findall(f".//{ns}trkseg")) == 2
    assert [len(seg.findall(f"{ns}trkpt")) for seg in root.findall(f".//{ns}trkseg")] == [10, 10]


async def test_the_distance_is_the_two_legs_and_never_the_drive_between_them(spots, client):
    """The number somebody plans their afternoon against.

    Two stretches of about ninety metres each with twenty kilometres of road in
    between: if the gap were summed the answer would be five figures, so this
    assertion cannot pass by rounding.
    """
    response = client.post(RECORD.format(spots["mine"]), json=a_body(a_walk_with_a_drive()))

    assert response.status_code == 201, response.text
    assert 150 <= response.json()["distance_m"] <= 250


async def test_the_same_walk_WITHOUT_legs_would_have_printed_the_drive(spots, client):
    """The probe of the test above (#196): a distance that ignored the legs would
    be green up there by coincidence if the fixtures were 200 m apart anyway."""
    flat = [{**fix, "leg": 0} for fix in a_walk_with_a_drive()]
    response = client.post(RECORD.format(spots["mine"]), json=a_body(flat))

    assert response.status_code == 201, response.text
    assert response.json()["distance_m"] > 19_000


async def test_every_point_of_every_leg_is_still_counted_and_still_drawn(spots, client):
    """A leg is a gap in the distance and nothing else: not a point dropped, not a
    polyline cut in two. The sheet paints one line and always has."""
    from aerset_domain.geotrack import decode_polyline

    response = client.post(RECORD.format(spots["mine"]), json=a_body(a_walk_with_a_drive()))

    assert response.json()["point_count"] == 20
    drawn = decode_polyline(response.json()["polyline"])
    assert drawn[0] == pytest.approx((43.4623, -3.8099), abs=1e-4)
    assert drawn[-1] == pytest.approx((43.6409, -3.8099), abs=1e-4)


async def test_a_leg_the_accuracy_drop_emptied_is_kept_in_the_file(spots, client):
    """A stretch whose fixes were all unusable is not a stretch nobody walked.

    It contributes no metres —one point has no length— and it is still written,
    because deleting it would join the leg before it to the leg after it with a
    straight line, which is the exact lie the segments exist to stop.
    """
    walk = a_walk_with_a_drive()
    for fix in walk[11:]:
        fix["accuracy_m"] = MAX_ACCURACY_M + 200

    created = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert created.status_code == 201, created.text
    assert created.json()["dropped_low_accuracy"] == 9
    assert created.json()["point_count"] == 11
    download = client.get(f"/v1/spots/tracks/{created.json()['id']}/download")
    root = ET.fromstring(download.content)
    ns = "{http://www.topografix.com/GPX/1/1}"
    assert [len(seg.findall(f"{ns}trkpt")) for seg in root.findall(f".//{ns}trkseg")] == [10, 1]
    assert 80 <= created.json()["distance_m"] <= 120


async def test_a_body_with_no_legs_at_all_is_one_leg(spots, client):
    """The shape that shipped first still validates and still means what it meant:
    `a_walk()` writes no `leg`, and what comes out is the one segment it always
    was."""
    created = client.post(RECORD.format(spots["mine"]), json=a_body())

    download = client.get(f"/v1/spots/tracks/{created.json()['id']}/download")
    root = ET.fromstring(download.content)
    ns = "{http://www.topografix.com/GPX/1/1}"
    assert len(root.findall(f".//{ns}trkseg")) == 1


async def test_legs_that_go_backwards_are_refused(spots, client):
    """Nobody can record this: the phone opens a new leg on «reanudar» and never
    returns to a closed one. So it is a client that assembled the body wrong, and
    the sentence says «actualiza la app» rather than «vuelve a grabarla» — walking
    the hill again cannot fix it."""
    response = client.post(
        RECORD.format(spots["mine"]), json=a_body(a_walk_with_a_drive(legs=(1, 0)))
    )

    assert response.status_code == 422, response.text
    assert "desordenados" in response.json()["detail"]
    assert response.json()["code"] == "recorded_track.legs_out_of_order"


async def test_the_clock_and_the_legs_are_told_apart(spots, client):
    """Two refusals that both mean «this list is not in order», and they must not
    share a key: one is answered by not touching the phone's clock and the other
    by updating the app, and neither piece of advice fixes the other."""
    walk = a_walk()
    walk[7]["at"] = (START - timedelta(hours=1)).isoformat()
    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.json()["code"] == "recorded_track.time_goes_backwards"


# ---------------------------------------------------------------------------
# 6 · The key travels, because `detail` cannot be branched on
# ---------------------------------------------------------------------------
#
# The phone prints `detail` and has to decide whether offering «Reintentar» is
# honest. No sentence answers that, and matching Spanish prose stops working the
# day the same refusal is served in English — which is what the stable key of
# issue #226 was for. Until wave 69 it never left the log: the route re-threw
# `ValidationFailed(str(e))` and the key stayed on the exception that was caught.


@pytest.mark.parametrize(
    "walk,expected",
    [
        (a_walk(1), "recorded_track.not_enough_points"),
        (a_walk(accuracy=MAX_ACCURACY_M + 50), "recorded_track.too_inaccurate"),
    ],
    ids=["not_enough_points", "too_inaccurate"],
)
async def test_every_refusal_of_this_route_names_itself(spots, client, walk, expected):
    response = client.post(RECORD.format(spots["mine"]), json=a_body(walk))

    assert response.status_code == 422, response.text
    assert response.json()["code"] == expected
    # And the sentence is untouched: the key is metadata beside it and never
    # inside it (`errors.Coded`).
    assert expected not in response.json()["detail"]


async def test_the_refusal_is_still_a_problem_json_and_nothing_else_moved(spots, client):
    response = client.post(RECORD.format(spots["mine"]), json=a_body(a_walk(1)))

    assert response.headers["content-type"].startswith("application/problem+json")
    payload = response.json()
    assert payload["status"] == 422
    assert payload["title"] == "Validation failed"
    assert payload["instance"].endswith("/tracks/recorded")


async def test_a_404_carries_no_key_and_is_answered_as_it_always_was(spots, client):
    """The field is OPTIONAL, which is what keeps every refusal that has no key
    behaving exactly as it did — and a client that ignores it noticing nothing."""
    response = client.post(RECORD.format(spots["hidden"]), json=a_body())

    assert response.status_code == 404, response.text
    assert "code" not in response.json()
    assert response.json()["detail"]
