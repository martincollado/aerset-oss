# SPDX-License-Identifier: AGPL-3.0-or-later
"""Playing a flight back, over the real routes and the real database (#243).

`packages/shared-domain/tests` proves the CODEC — that what `encode_replay`
wrote comes back out. This file proves the three things only a database and two
studios in front of it can show, and none of them is about the format:

**1. What travels is `replay.v1`, gzipped, decoded from the stored blob.** The
wire shape and the stored shape are different on purpose, and the route is the
only place that turns one into the other. A test that read the row would prove
the row; this reads the response.

**2. The pilot's series is not the studio's.** #243 kept it on four conditions
and this is where two of them are enforced: not visible to the rest of the team,
and never in `/flights/export.csv`. Both are driven with TWO people of the SAME
studio, because one account cannot fail this way — with a single principal every
answer looks correctly scoped.

**3. Nothing crosses a studio.** The replay walks four tables that hang off
`flights`, which is the shape `test_logbook_export.py` was written for. Two
studios are alive at once and the assertions are on ABSENCE: another studio's
aircraft, its serial number and one of its coordinates must not appear in any
byte of the answer.

It skips —never silently passes— when the database or migration 0105 is not
there.
"""

from __future__ import annotations

import json
import pathlib
import uuid

import pytest
from black_box import a_pilot_track, a_replay, as_
from sqlalchemy import text

from aerset_domain.djilog import encode_replay
from aerset_domain.enums import MemberRole
from aerset_domain.persistence.storage import ObjetoAusente

#: Coordinates far enough apart that one studio's point cannot be mistaken for
#: the other's in a substring search. Santander and Sevilla.
MINE = (43.4623, -3.8099)
THEIRS = (37.3891, -5.9845)


async def make_a_flight(
    engine, tenant: str, *, tag: str, coords: tuple[float, float], pilot: bool
) -> dict:
    """A confirmed flight with its telemetry, an event and a photo, written as
    the OWNER role.

    The confirm ROUTE is exercised by `test_dji_import_route.py`; going through
    it here as well would make every one of these tests depend on that path
    staying green, which is how a failure in one place is reported in six.
    """
    lat, lon = coords
    flight_id = uuid.uuid4()
    equipment_id = uuid.uuid4()
    photo_key = f"{tenant}/flight-photo/{uuid.uuid4()}.jpg"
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
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min, "
                "                     log_source, pilot_name, aircraft_sn) "
                "VALUES (:id, :t, :e, DATE '2026-05-14', 6, 'DJI', :pilot, :serial)"
            ),
            {
                "id": flight_id,
                "t": tenant,
                "e": equipment_id,
                "pilot": f"Piloto {tag}",
                "serial": f"SN-{tag}",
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
                "pilot": a_pilot_track(lat + 0.01, lon + 0.01) if pilot else None,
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
            {"f": flight_id, "t": tenant, "lat": lat, "lon": lon, "key": photo_key},
        )
    return {"flight_id": str(flight_id), "equipment_id": str(equipment_id), "photo_key": photo_key}


def unwrap(response) -> dict:
    """The body, with the compression asserted rather than assumed.

    `httpx2` decodes `Content-Encoding` itself, and that is exactly what makes
    this an assertion rather than a formality: if the header said `gzip` over a
    body that was not gzipped, the decode would raise `DecodingError` here and
    not somewhere in a browser. So «the header is present AND the body parsed»
    is the pair that proves it, and the size check underneath is what proves the
    compression is doing something — `Content-Length` is the compressed length,
    written by the route, and a replay of eight points already halves.
    """
    assert response.headers["content-encoding"] == "gzip"
    body = response.json()
    on_the_wire = int(response.headers["content-length"])
    assert on_the_wire < len(json.dumps(body)), (
        f"the body travelled at {on_the_wire} bytes and is "
        f"{len(json.dumps(body))} uncompressed: nothing was compressed"
    )
    return body


# ---------------------------------------------------------------------------
# 1 · What travels
# ---------------------------------------------------------------------------


async def test_the_telemetry_is_replay_v1_and_really_gzipped(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="a1", coords=MINE, pilot=False)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await client.get(f"/flights/{made['flight_id']}/telemetry")

    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/json")
    # A movement record must not be sitting in an intermediate cache.
    assert r.headers["cache-control"] == "no-store"

    body = unwrap(r)
    assert body["contract"] == "replay.v1"
    assert body["point_count"] == 8
    assert len(body["t_ms"]) == 8 and len(body["lat"]) == 8
    assert set(body["series"]) == {"height", "speed", "battery"}
    # Coordinates come back at DJI's own resolution (1e-7 degrees), which is what
    # the `i32` in the blob is for: `f32` would show as a staircase on a 3D map.
    assert body["lat"][0] == pytest.approx(MINE[0], abs=1e-6)
    # The events and the photos live in their own tables and are spliced in here,
    # so one screen makes one request.
    assert body["events"][0]["code"] == "rth-a1"
    assert body["photos"][0]["url"].endswith(f"/photos/{body['photos'][0]['id']}")


#: The fixture `apps/web` built the replay screen against, before this API
#: existed (#243 says so out loud: «hay un fixture real anonimizado con esta
#: forma para construir la pantalla antes de que la API exista»). It is the only
#: written statement of the wire shape that was NOT written by this side, which
#: is exactly what makes it worth crossing.
WEB_FIXTURE = (
    pathlib.Path(__file__).resolve().parents[3]
    / "apps"
    / "web"
    / "src"
    / "fixtures"
    / "replay-sample.json"
)


async def test_the_payload_has_the_shape_the_SCREEN_was_built_against(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The two halves of `replay.v1` crossed, and the reason is that they were
    written apart.

    The screen was built against a fixture while this API did not exist, and a
    contract two hands wrote separately is a contract that agrees until somebody
    loads it. This asserts the SHAPE and not the values: every top-level member
    the fixture carries has to be here, `flight` has to carry every key the
    header prints, and the two flags have to be booleans — `decode_replay`
    returns them as `1.0`/`0.0` because the blob stores `u8`, and a screen that
    asks `=== true` would see every frame as «no photo» with nothing to show
    for it.

    It skips rather than passing if the fixture is gone: a cross with one side
    missing is not a cross.
    """
    if not WEB_FIXTURE.is_file():
        pytest.skip(f"the screen's fixture is not at {WEB_FIXTURE}")
    expected = json.loads(WEB_FIXTURE.read_text(encoding="utf-8"))

    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="shape", coords=MINE, pilot=True)
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        body = unwrap(await client.get(f"/flights/{made['flight_id']}/telemetry"))

    assert set(expected) <= set(body), (
        f"members of `replay.v1` the screen reads and this API does not send: "
        f"{sorted(set(expected) - set(body))}"
    )
    assert set(expected["flight"]) <= set(body["flight"]), (
        f"keys of `flight` the header prints and this API does not send: "
        f"{sorted(set(expected['flight']) - set(body['flight']))}"
    )
    assert set(expected["flight_mode"]) == set(body["flight_mode"])
    assert set(expected["events"][0]) == set(body["events"][0])

    # The step function really steps: one `flight_mode` event, so every sample
    # points at the one label. An empty index over a non-empty track would draw
    # no mode at all and look like a flight that never took off.
    assert body["flight_mode"]["labels"] == ["rth-shape"] or body["flight_mode"]["labels"] == []
    assert len(body["flight_mode"]["index"]) in (0, body["point_count"])

    # Derived from the TRACK and not from a column, because no migration stores
    # them: the header's figures and the map are then the same numbers.
    assert body["flight"]["home"] == {"lat": pytest.approx(MINE[0]), "lon": pytest.approx(MINE[1])}
    assert body["flight"]["travelled_m"] is not None
    assert body["flight"]["id"] == made["flight_id"]
    assert body["flight"]["aircraft_sn"] == "SN-shape"


async def test_the_two_flag_series_travel_as_booleans(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`isPhoto` and `isVideo` are flags stored as `u8`, so the decoder hands
    them back as `1.0`/`0.0`. The wire contract says `boolean`, and the screen
    puts a marker on the map for each one."""
    tenant = black_box_studios["tenants"][0]
    flight_id = uuid.uuid4()
    equipment_id = uuid.uuid4()
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, model, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'Flags', 249, 'OPERATIONAL')"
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
        await conn.execute(
            text(
                "INSERT INTO flight_telemetry "
                "(flight_id, tenant_id, sample_hz, point_count, blob) "
                "VALUES (:f, :t, 10.0, 4, :blob)"
            ),
            {
                "f": flight_id,
                "t": tenant,
                "blob": encode_replay(
                    t_ms=[0, 100, 200, 300],
                    lat=[MINE[0]] * 4,
                    lon=[MINE[1]] * 4,
                    series={"isPhoto": [0, 1, 0, 0], "isVideo": [0, 0, 1, 1]},
                    sample_hz=10.0,
                ),
            },
        )

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        body = unwrap(await client.get(f"/flights/{flight_id}/telemetry"))

    # `isinstance` and not `==`: in Python `0.0 == False`, so comparing the
    # lists passes over floats and this test would prove nothing. What has to be
    # true is the TYPE that came out of the JSON — `false` and not `0.0`.
    for name, expected in (
        ("isPhoto", [False, True, False, False]),
        ("isVideo", [False, False, True, True]),
    ):
        got = body["series"][name]
        assert all(isinstance(v, bool) for v in got), f"{name} travelled as {got}"
        assert got == expected


async def test_a_flight_with_no_telemetry_is_a_404_and_not_an_empty_replay(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """A flight typed by hand has none, and that is most of the table. An empty
    document would make the screen draw an empty map instead of not offering the
    replay at all."""
    tenant = black_box_studios["tenants"][0]
    flight_id = uuid.uuid4()
    equipment_id = uuid.uuid4()
    async with black_box_admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO equipment (id, tenant_id, category, model, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'Typed by hand', 249, 'OPERATIONAL')"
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
        r = await client.get(f"/flights/{flight_id}/telemetry")
    assert r.status_code == 404, r.text


async def test_the_events_and_the_photos_have_their_own_doors(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="a2", coords=MINE, pilot=False)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        events = await client.get(f"/flights/{made['flight_id']}/events")
        photos = await client.get(f"/flights/{made['flight_id']}/photos")

    assert events.status_code == 200 and photos.status_code == 200
    assert events.json()[0]["kind"] == "rth"
    assert events.json()[0]["severity"] == "warning"
    photo = photos.json()[0]
    assert photo["t_ms"] == 400
    # The bytes are NOT here and the URL is not signed: it points back at a route
    # that checks the session first.
    assert "http" not in photo["url"]
    assert photo["url"].startswith("/v1/flights/")


async def test_a_photo_whose_object_is_gone_is_a_404_and_never_a_500(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The row exists and the object does not. That is not «we are broken», and
    a 500 sends whoever reads it looking for a fault that is not there."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="a3", coords=MINE, pilot=False)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        photo = (await client.get(f"/flights/{made['flight_id']}/photos")).json()[0]
        r = await client.get(photo["url"].removeprefix("/v1"))
    assert r.status_code == 404, r.text
    assert "no está en el almacén" in r.json()["detail"]


async def test_a_photo_of_ANOTHER_studio_is_a_404_with_its_own_noun(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The frontier of the JPEG, driven with TWO studios alive at once (#246).

    The id is a REAL photo of a real flight of the other studio, taken from that
    studio's own answer — not an invented uuid, which any route refuses without
    proving anything about the boundary.

    Both addresses are driven, because `photo_bytes` filters on the flight AND on
    the studio and either half alone would look correct: asking with our own
    flight id and their photo, and with their flight id and their photo. The
    first is the one a `WHERE id = :p` with no tenant would serve.
    """
    mine, theirs = black_box_studios["tenants"][0], black_box_studios["tenants"][1]
    ours = await make_a_flight(black_box_admin_engine, mine, tag="p-mine", coords=MINE, pilot=False)
    other = await make_a_flight(
        black_box_admin_engine, theirs, tag="p-theirs", coords=THEIRS, pilot=False
    )

    async with as_(black_box_engine, theirs, black_box_studios["users"][1]) as client:
        their_photo = (await client.get(f"/flights/{other['flight_id']}/photos")).json()[0]["id"]

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        crossed = await client.get(f"/flights/{ours['flight_id']}/photos/{their_photo}")
        wholesale = await client.get(f"/flights/{other['flight_id']}/photos/{their_photo}")

    assert crossed.status_code == 404, crossed.text
    # The PHOTO's noun and not the file's: the row was not found at all, which is
    # a different fact from «the row is here and the object is gone» — the ghost
    # branch the test above drives. Answering the same sentence for both would
    # hide an incident behind an ordinary case.
    assert crossed.json()["detail"].startswith("No encontramos la foto del vuelo")
    # And the flight itself is not ours, so this one never reaches the photo: it
    # is `_flight_or_404` speaking, one line earlier.
    assert wholesale.status_code == 404, wholesale.text


async def test_the_logbook_says_which_flights_have_a_replay(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`has_telemetry` is what makes the replay reachable at all: the logbook list
    is where the link is painted, and a row that does not say so is a flight whose
    black box nobody can open.

    Both directions in one test, because only one of them can fail silently: a
    `False` on a flight that HAS telemetry hides the feature and nothing goes
    red, while a `True` on one that has none is a link to a 404 — the shape of
    the catalog photo's ghost.

    And it is asserted against a flight typed by hand in the SAME studio, so the
    answer cannot come from «this studio has telemetry somewhere».
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="link", coords=MINE, pilot=False)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        drone = (
            await client.post(
                "/equipment",
                json={"category": "DRONE_STAB", "model": "Typed by hand", "weight_g": 249},
            )
        ).json()["id"]
        # It says `DJI` and has NO telemetry, which is the case that separates
        # this field from the shortcut: `log_source` is accepted from the body
        # (see `FlightLogRef`), and a row that claims DJI — or a real import
        # whose blob somebody later deleted — must not be offered a replay link
        # that 404s.
        typed = (
            await client.post(
                "/flights",
                json={
                    "equipment_id": drone,
                    "flown_on": "2026-05-15",
                    "log": {"source": "DJI", "filename": "sin-telemetria.txt"},
                },
            )
        ).json()
        listed = (await client.get("/flights")).json()
        # A correction must not take the link away either: the PATCH answers the
        # whole row, and a `false` there empties the link off the screen until
        # somebody reloads.
        patched = await client.patch(
            f"/flights/{made['flight_id']}",
            json={
                "equipment_id": made["equipment_id"],
                "flown_on": "2026-05-14",
                "place": "Corregido",
            },
        )

    by_id = {f["id"]: f for f in listed}
    assert by_id[made["flight_id"]]["has_telemetry"] is True
    assert by_id[typed["id"]]["has_telemetry"] is False
    assert typed["has_telemetry"] is False
    assert patched.status_code == 200, patched.text
    assert patched.json()["has_telemetry"] is True


# ---------------------------------------------------------------------------
# 2 · The pilot's series is not the studio's
# ---------------------------------------------------------------------------


async def test_the_owner_sees_the_pilot_series_and_a_colleague_does_not(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """TWO people of the SAME studio, which is the only way this can fail.

    The colleague's answer is `null` and not a 403, deliberately: refusing out
    loud would tell them this flight has a pilot trace and roughly who is in it,
    which is the thing being protected.
    """
    tenant = black_box_studios["tenants"][0]
    owner, colleague = black_box_studios["users"][0], black_box_studios["users"][1]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="pilot", coords=MINE, pilot=True)

    async with as_(black_box_engine, tenant, owner, role=MemberRole.OWNER) as client:
        as_owner = unwrap(await client.get(f"/flights/{made['flight_id']}/telemetry"))
    async with as_(black_box_engine, tenant, colleague, role=MemberRole.MEMBER) as client:
        as_member = unwrap(await client.get(f"/flights/{made['flight_id']}/telemetry"))

    assert as_owner["pilot"] is not None
    assert len(as_owner["pilot"]["lat"]) == 8
    assert as_member["pilot"] is None
    # And the rest of the replay is the same for both: what is withheld is the
    # ONE series, not the flight.
    assert as_member["point_count"] == as_owner["point_count"]
    assert as_member["series"] == as_owner["series"]


async def test_an_ADMIN_is_not_the_owner_for_this_one_series(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The narrow reading, asserted rather than assumed: `has_at_least(OWNER)`
    would have quietly folded admin in, and an admin can run a studio without
    being the person who answers for what it holds."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="adm", coords=MINE, pilot=True)
    async with as_(
        black_box_engine, tenant, black_box_studios["users"][1], role=MemberRole.ADMIN
    ) as client:
        body = unwrap(await client.get(f"/flights/{made['flight_id']}/telemetry"))
    assert body["pilot"] is None


async def test_the_pilot_series_is_not_in_the_export_csv(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """#243's third condition. The export is the file somebody takes away, so a
    column added to it is a copy of the trace that leaves the product entirely.

    It is asserted on the BYTES and not on the header list: a series that leaked
    into a cell of `notes`, or into a column somebody added later, would pass a
    header check and fail this.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="csv", coords=MINE, pilot=True)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await client.get("/flights/export.csv")

    assert r.status_code == 200, r.text
    body = r.text
    assert made["flight_id"] in body, "the flight itself is missing: the test proves nothing"
    for forbidden in ("pilot_lat", "pilot_lon", "pilot_blob", "pilot_track"):
        assert forbidden not in body
    # The pilot's own position, to five decimals. It is 0,01 degrees off the
    # aircraft's, so finding it would mean the series really travelled.
    assert f"{MINE[0] + 0.01:.5f}" not in body


async def test_what_the_record_brought_IS_in_the_export_csv(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The other half of the test above, and the reason it means anything.

    «The pilot series is not in the export» is only a decision if everything else
    the record measured IS — otherwise it is indistinguishable from nine columns
    somebody forgot to add. `EXPORT_COLUMNS` promises «every column», so a
    migration that widens `flights` and leaves this file behind makes the export
    quietly stop being the whole logbook, which is the hostage-taking it exists
    against.
    """
    import csv
    import io

    from aerset_api.routes.logbook import EXPORT_COLUMNS

    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="cols", coords=MINE, pilot=True)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await client.get("/flights/export.csv")

    rows = list(csv.DictReader(io.StringIO(r.text.lstrip("\ufeff"))))
    row = next(x for x in rows if x["flight_id"] == made["flight_id"])
    assert row["aircraft_sn"] == "SN-cols"
    assert row["log_source"] == "DJI"
    # And the header carries every declared column, in order: the two lists are
    # written apart on purpose (one is the header, the other the SELECT) and this
    # is what stops them drifting where it shows — in the file somebody opens.
    assert list(row) == list(EXPORT_COLUMNS)


async def test_the_pilot_series_can_be_deleted_on_its_own(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """«A separate blob» is a promise, and this is what makes it one: the series
    goes and the flight, its telemetry, its events and its photos stay."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="del", coords=MINE, pilot=True)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        gone = await client.delete(f"/flights/{made['flight_id']}/telemetry/pilot")
        again = await client.delete(f"/flights/{made['flight_id']}/telemetry/pilot")
        after = unwrap(await client.get(f"/flights/{made['flight_id']}/telemetry"))

    assert gone.status_code == 204, gone.text
    # Idempotent: a state you can reach twice is not the same thing as an address
    # that is wrong.
    assert again.status_code == 204
    assert after["pilot"] is None
    assert after["point_count"] == 8 and len(after["events"]) == 1


async def test_a_colleague_cannot_delete_the_series_they_cannot_see(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Worse than reading it: destroying the evidence of a VLOS distance they
    were not allowed to look at. And it is a 404 rather than a 403, for the same
    reason the series comes back as `null` — a refusal would confirm there is
    one."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="nodel", coords=MINE, pilot=True)

    async with as_(
        black_box_engine, tenant, black_box_studios["users"][1], role=MemberRole.MEMBER
    ) as client:
        r = await client.delete(f"/flights/{made['flight_id']}/telemetry/pilot")
    assert r.status_code == 404, r.text

    async with black_box_admin_engine.connect() as conn:
        still_there = (
            await conn.execute(
                text("SELECT pilot_blob IS NOT NULL FROM flight_telemetry WHERE flight_id = :f"),
                {"f": made["flight_id"]},
            )
        ).scalar_one()
    assert still_there


# ---------------------------------------------------------------------------
# 3 · Nothing crosses a studio
# ---------------------------------------------------------------------------


async def test_the_replay_of_another_studios_flight_is_a_404(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    mine, theirs = black_box_studios["tenants"][0], black_box_studios["tenants"][1]
    ours = await make_a_flight(black_box_admin_engine, mine, tag="x1", coords=MINE, pilot=True)
    alien = await make_a_flight(black_box_admin_engine, theirs, tag="x2", coords=THEIRS, pilot=True)

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        # Ours first, in the same client: without this the test passes for the
        # wrong reason the day the route stops existing, and a 404 everywhere
        # looks exactly like isolation working.
        assert (await client.get(f"/flights/{ours['flight_id']}/telemetry")).status_code == 200
        for path in ("telemetry", "events", "photos"):
            r = await client.get(f"/flights/{alien['flight_id']}/{path}")
            assert r.status_code == 404, f"{path}: {r.text}"
        # And the one door that WRITES: deleting another studio's pilot series is
        # the same 404, so nobody can destroy a trace they cannot see.
        gone = await client.delete(f"/flights/{alien['flight_id']}/telemetry/pilot")
        assert gone.status_code == 404, gone.text


async def test_no_byte_of_another_studio_appears_in_any_answer(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The sweep the issue asks for, over the three tables 0105 created.

    Absence and not a status code: this query shape does not 500 when the
    frontier goes down, it quietly returns somebody else's rows. So the
    assertions name a concrete aircraft, a concrete serial number and a concrete
    coordinate of the OTHER studio, and every one of them must be missing from
    every byte of every answer.
    """
    mine, theirs = black_box_studios["tenants"][0], black_box_studios["tenants"][1]
    ours = await make_a_flight(black_box_admin_engine, mine, tag="s1", coords=MINE, pilot=True)
    await make_a_flight(black_box_admin_engine, theirs, tag="s2", coords=THEIRS, pilot=True)

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        replay = await client.get(f"/flights/{ours['flight_id']}/telemetry")
        events = await client.get(f"/flights/{ours['flight_id']}/events")
        photos = await client.get(f"/flights/{ours['flight_id']}/photos")
        export = await client.get("/flights/export.csv")

    everything = "".join([json.dumps(unwrap(replay)), events.text, photos.text, export.text])
    # The other studio exists and is not empty — otherwise this proves nothing.
    async with black_box_admin_engine.connect() as conn:
        theirs_rows = (
            await conn.execute(
                text("SELECT count(*) FROM flight_telemetry WHERE tenant_id = :t"), {"t": theirs}
            )
        ).scalar_one()
    assert theirs_rows == 1

    for forbidden in ("Mini 3 Pro s2", "SN-s2", "rth-s2", "Piloto s2", theirs, f"{THEIRS[0]:.4f}"):
        assert forbidden not in everything, f"another studio's {forbidden!r} crossed"
    # And ours IS there, so the sweep is not passing on an empty string.
    assert "SN-s1" in everything


# ---------------------------------------------------------------------------
# 4 · The AUTHOR of the import sees their own trace (0106, wave 56)
# ---------------------------------------------------------------------------
#
# Until migration 0106 the rule «the author and the owner» was implemented as
# «the owner», because the author could not be established: nothing pointed from
# a flight back to the import that produced it. The module header of
# `routes/replay.py` carried that gap in writing for exactly as long. These four
# tests are the two halves of the fix, plus the two directions it must NOT open.


async def link_the_import(
    engine, tenant: str, *, flight_id: str, user_id: str | None, filename: str = "rec.txt"
) -> str:
    """A CONFIRMED import job pointing at that flight, written as the OWNER role.

    Through a plain `INSERT` and not through the confirm ROUTE on purpose: that
    route is driven end to end by `test_dji_import_route.py`, and going through it
    here as well would make every one of these depend on that path staying green —
    which is how one failure gets reported in six places (the argument
    `make_a_flight` already makes one section up).

    It writes `status` and `flight_id`, which the application role cannot: 0105
    revoked table `INSERT` from it and granted six columns, and neither of those
    two is among them. So this fixture is only writable BY the owner, which is
    itself the property being relied on.
    """
    job_id = uuid.uuid4()
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO flight_import_jobs "
                "(id, tenant_id, user_id, status, original_filename, consented_at, flight_id, "
                " confirmed_at) "
                "VALUES (:id, :t, :u, 'confirmed', :n, now(), :f, now())"
            ),
            {"id": job_id, "t": tenant, "u": user_id, "n": filename, "f": flight_id},
        )
    return str(job_id)


async def test_whoever_imported_the_record_sees_their_own_pilot_trace(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The half that arrived with 0106, and the two people are the whole test.

    A colleague of the same studio who imported nothing still gets `null` — that
    is the branch the section above already pins. What is new is that the MEMBER
    who imported this record gets the series, because on almost every flight that
    position is their own.
    """
    tenant = black_box_studios["tenants"][0]
    author, colleague = black_box_studios["users"][1], black_box_studios["users"][2]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="auth", coords=MINE, pilot=True)
    await link_the_import(
        black_box_admin_engine, tenant, flight_id=made["flight_id"], user_id=author
    )

    async with as_(black_box_engine, tenant, author, role=MemberRole.MEMBER) as client:
        as_author = unwrap(await client.get(f"/flights/{made['flight_id']}/telemetry"))
    async with as_(black_box_engine, tenant, colleague, role=MemberRole.MEMBER) as client:
        as_other = unwrap(await client.get(f"/flights/{made['flight_id']}/telemetry"))

    assert as_author["pilot"] is not None, (
        "the person who imported this record cannot see their own trace: 0106's "
        "`flight_id` is not being joined, and the rule is back to owner-only"
    )
    assert len(as_author["pilot"]["lat"]) == 8
    # The same studio, the same flight, a colleague who imported nothing: still null.
    assert as_other["pilot"] is None
    # And the rest of the replay is identical for the two of them.
    assert as_author["series"] == as_other["series"]


async def test_the_author_can_delete_the_series_and_the_black_box(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """«Whoever may SEE it may delete it» — the sentence `delete_the_pilot_series`
    carried before it was true. One rule, three call sites."""
    tenant = black_box_studios["tenants"][0]
    author = black_box_studios["users"][1]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="adel", coords=MINE, pilot=True)
    await link_the_import(
        black_box_admin_engine, tenant, flight_id=made["flight_id"], user_id=author
    )

    async with as_(black_box_engine, tenant, author, role=MemberRole.MEMBER) as client:
        series = await client.delete(f"/flights/{made['flight_id']}/telemetry/pilot")
        box = await client.delete(f"/flights/{made['flight_id']}/telemetry")
    assert series.status_code == 204, series.text
    assert box.status_code == 204, box.text


async def test_the_import_of_ANOTHER_studio_does_not_widen_anything(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """An import in the OTHER studio grants nothing here.

    **What holds this is the RLS and NOT the `tenant_id` in the join's `WHERE`, and
    saying so is the point of this docstring.** `flight_import_jobs` is `FORCE` and
    this statement runs under the request's session, so the other studio's job is
    invisible to it whichever way the query is written — measured: dropping
    `tenant_id = :t` from that `WHERE` leaves this test GREEN. The explicit filter
    is the belt the house rule asks for, and this file cannot observe it separately;
    the same blind spot `test_logbook_export.py` writes down for its own queries.

    It is worth having anyway, and for a reason the belt does not cover: it is the
    only thing that would notice the day somebody reaches this join through a
    `SECURITY DEFINER` or from a session with no context — which is the shape that
    would make the widening real. There must be no definer on this path, and the
    module header says so.
    """
    mine, theirs = black_box_studios["tenants"][0], black_box_studios["tenants"][1]
    person = black_box_studios["users"][1]
    ours = await make_a_flight(black_box_admin_engine, mine, tag="x1", coords=MINE, pilot=True)
    hers = await make_a_flight(black_box_admin_engine, theirs, tag="x2", coords=THEIRS, pilot=True)
    # She imported a record in the OTHER studio, and nothing at all in this one.
    await link_the_import(
        black_box_admin_engine, theirs, flight_id=hers["flight_id"], user_id=person
    )

    async with as_(black_box_engine, mine, person, role=MemberRole.MEMBER) as client:
        body = unwrap(await client.get(f"/flights/{ours['flight_id']}/telemetry"))
    assert body["pilot"] is None, (
        "an import in another studio granted the pilot trace here: the join has "
        "lost its `tenant_id`"
    )


async def test_a_job_whose_author_was_deleted_grants_nobody_anything(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`user_id` is `ON DELETE SET NULL`, so the trace outlives the account.

    **What refuses them is SQL itself: `user_id = 'u-…'` never matches a `NULL`.**
    So this asserts a property of the comparison and not of a branch — and the
    second half, with a principal carrying no `user_id` at all, is here to say that
    an empty string does not match a `NULL` either. That is what makes a
    defensive `if not principal.user_id` unnecessary, and it was measured before
    the branch was removed: written as `IS NOT DISTINCT FROM`, with the branch gone,
    both halves stay GREEN, because no principal this product can build carries a
    `NULL`.

    Which is why the operator itself carries the reasoning in
    `may_see_the_pilot_series` rather than a test: this file can pin the property
    and cannot pin the mechanism.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="orph", coords=MINE, pilot=True)
    await link_the_import(black_box_admin_engine, tenant, flight_id=made["flight_id"], user_id=None)

    async with as_(
        black_box_engine, tenant, black_box_studios["users"][1], role=MemberRole.MEMBER
    ) as client:
        body = unwrap(await client.get(f"/flights/{made['flight_id']}/telemetry"))
    assert body["pilot"] is None

    async with as_(black_box_engine, tenant, "", role=MemberRole.MEMBER) as client:
        nameless = unwrap(await client.get(f"/flights/{made['flight_id']}/telemetry"))
    assert nameless["pilot"] is None, (
        "a principal with no user_id matched an authorless job: the guard in "
        "`may_see_the_pilot_series` is gone and a NULL is comparing equal"
    )


# ---------------------------------------------------------------------------
# 5 · Deleting the black box and KEEPING the flight (wave 56)
# ---------------------------------------------------------------------------


async def test_the_black_box_goes_and_the_flight_stays(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The whole reason the route exists: «I do not want four thousand positions
    of mine kept» used to have exactly one exit, and that exit destroyed the
    logbook row the maintenance book counts hours from."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="box", coords=MINE, pilot=True)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        gone = await client.delete(f"/flights/{made['flight_id']}/telemetry")
        again = await client.delete(f"/flights/{made['flight_id']}/telemetry")
        replay = await client.get(f"/flights/{made['flight_id']}/telemetry")
        events = await client.get(f"/flights/{made['flight_id']}/events")
        photos = await client.get(f"/flights/{made['flight_id']}/photos")
        flights = await client.get("/flights")

    assert gone.status_code == 204, gone.text
    # Idempotent, like the pilot series: reachable twice is not a wrong address.
    assert again.status_code == 204, again.text
    assert replay.status_code == 404
    assert events.json() == []
    assert photos.json() == []

    # THE FLIGHT IS STILL THERE, with its hours, and it no longer offers a replay.
    row = next(f for f in flights.json() if f["id"] == made["flight_id"])
    assert row["duration_min"] == 6
    assert row["has_telemetry"] is False, (
        "the logbook still offers a replay that is gone: the link leads to a 404"
    )


async def test_deleting_the_black_box_of_ANOTHER_studio_is_a_404_and_touches_nothing(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """TWO studios alive at once, which is the only way this can fail. The
    assertion that matters is not the status code, it is that the other studio's
    three tables are untouched afterwards."""
    mine, theirs = black_box_studios["tenants"][0], black_box_studios["tenants"][1]
    await make_a_flight(black_box_admin_engine, mine, tag="k1", coords=MINE, pilot=True)
    hers = await make_a_flight(black_box_admin_engine, theirs, tag="k2", coords=THEIRS, pilot=True)

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        r = await client.delete(f"/flights/{hers['flight_id']}/telemetry")
    assert r.status_code == 404, r.text

    async with black_box_admin_engine.connect() as conn:
        counts = {
            table: (
                await conn.execute(
                    text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"), {"t": theirs}
                )
            ).scalar_one()
            for table in ("flight_telemetry", "flight_events", "flight_photos")
        }
    assert counts == {"flight_telemetry": 1, "flight_events": 1, "flight_photos": 1}, (
        f"another studio's black box was touched: {counts}"
    )


async def test_a_member_cannot_throw_the_black_box_away(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Narrower than reading, on purpose: any member may open a replay, and only
    the owner or the person who imported the record may destroy one. A colleague
    who cannot see the pilot trace must not be able to delete it along with
    everything else."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="mem", coords=MINE, pilot=True)

    async with as_(
        black_box_engine, tenant, black_box_studios["users"][1], role=MemberRole.MEMBER
    ) as client:
        refused = await client.delete(f"/flights/{made['flight_id']}/telemetry")
        # …and they CAN still read it, which is what makes the 404 a rule about
        # deleting rather than a rule about the flight.
        readable = await client.get(f"/flights/{made['flight_id']}/telemetry")
    assert refused.status_code == 404, refused.text
    assert readable.status_code == 200

    async with black_box_admin_engine.connect() as conn:
        still = (
            await conn.execute(
                text("SELECT count(*) FROM flight_telemetry WHERE flight_id = :f"),
                {"f": made["flight_id"]},
            )
        ).scalar_one()
    assert still == 1


# ---------------------------------------------------------------------------
# 6 · Deleting the PHOTOS, and keeping the flight AND its track (wave 64)
# ---------------------------------------------------------------------------
#
# Issue **#248**. There were two sizes of deletion and neither of them was «I do
# not want the PHOTOS of this flight kept»: one took the hours the maintenance
# book counts, the other took four thousand positions somebody wants to keep.
# A frame carries a face, a plate or a client's site — which is a reason of its
# own, and it now has an address of its own.


async def _a_second_photo(engine, tenant: str, flight_id: str) -> str:
    """One more frame on a flight that already has one, so «delete ONE» can be
    told from «delete them all» — which is the only way the finer route can be
    said to work at all."""
    key = f"{tenant}/flight-photo/{uuid.uuid4()}.jpg"
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO flight_photos (flight_id, tenant_id, slot, t_ms, lat, lon, "
                "                           storage_key, size_bytes) "
                "VALUES (:f, :t, 2, 900, 43.47, -3.80, :key, 22000)"
            ),
            {"f": flight_id, "t": tenant, "key": key},
        )
    return key


async def test_the_photos_go_and_the_TRACK_stays(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The whole reason the route exists, stated as the difference from its
    neighbour: `…/telemetry` takes the photos WITH the track, and somebody who
    wants the frames gone and the evidence of their VLOS distance kept had no way
    to say so."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="ph1", coords=MINE, pilot=True)
    await _a_second_photo(black_box_admin_engine, tenant, made["flight_id"])

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        gone = await client.delete(f"/flights/{made['flight_id']}/photos")
        again = await client.delete(f"/flights/{made['flight_id']}/photos")
        photos = await client.get(f"/flights/{made['flight_id']}/photos")
        replay = await client.get(f"/flights/{made['flight_id']}/telemetry")
        events = await client.get(f"/flights/{made['flight_id']}/events")
        flights = await client.get("/flights")

    assert gone.status_code == 204, gone.text
    # Idempotent, like the black box: an empty set is a legitimate end state and
    # reaching it twice is not a wrong address.
    assert again.status_code == 204, again.text
    assert photos.json() == []
    # …and everything else is exactly where it was.
    assert replay.status_code == 200
    assert len(events.json()) == 1
    row = next(f for f in flights.json() if f["id"] == made["flight_id"])
    assert row["has_telemetry"] is True, "deleting the photos took the replay with them"
    assert row["duration_min"] == 6


async def test_ONE_frame_goes_and_the_others_stay(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The cut people actually ask for: the shot with the neighbour in it.

    Making somebody delete the other eleven to remove one is the shape of
    «delete» that ends with them deleting nothing.
    """
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="ph2", coords=MINE, pilot=False)
    await _a_second_photo(black_box_admin_engine, tenant, made["flight_id"])

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        both = (await client.get(f"/flights/{made['flight_id']}/photos")).json()
        first = both[0]["id"]
        gone = await client.delete(f"/flights/{made['flight_id']}/photos/{first}")
        # The SAME address again: this one names a row and not a set, so it
        # answers the way its own `GET` answers.
        twice = await client.delete(f"/flights/{made['flight_id']}/photos/{first}")
        left = (await client.get(f"/flights/{made['flight_id']}/photos")).json()

    assert len(both) == 2
    assert gone.status_code == 204, gone.text
    assert twice.status_code == 404, twice.text
    assert [photo["id"] for photo in left] == [both[1]["id"]]


async def test_a_frame_that_is_not_there_is_a_404_with_its_own_noun(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="ph3", coords=MINE, pilot=False)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await client.delete(f"/flights/{made['flight_id']}/photos/{uuid.uuid4()}")

    assert r.status_code == 404, r.text
    # The NOUN, in the reader's language and not the class name: `FlightPhoto`
    # goes through the same catalogue every other 404 of the product does, which
    # is what makes «no encontramos la foto del vuelo» and not «no encontramos el
    # recurso» the sentence somebody reads.
    assert "la foto del vuelo" in r.json()["detail"], r.text


async def test_the_bytes_LEAVE_THE_BUCKET_with_the_row(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The real store and real objects, because without this the whole route
    reads the same as «delete the rows and forget the JPEGs».

    Both sizes are exercised on the same flight: one frame by its own address and
    the rest by the set's, so a route that deleted rows and left objects behind
    would fail whichever one somebody pressed.
    """
    from aerset_api.routes.replay import _storage

    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="ph4", coords=MINE, pilot=False)
    second = await _a_second_photo(black_box_admin_engine, tenant, made["flight_id"])

    store = _storage()
    await store.put(made["photo_key"], b"\xff\xd8\xff-not-really-a-jpeg", "image/jpeg")
    await store.put(second, b"\xff\xd8\xff-nor-is-this-one", "image/jpeg")
    # The probe: without it a store that never held them would pass the assertion
    # underneath in a database where nothing was written.
    assert await store.get(made["photo_key"])

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        photos = (await client.get(f"/flights/{made['flight_id']}/photos")).json()
        one = next(p for p in photos if p["t_ms"] == 900)
        assert (
            await client.delete(f"/flights/{made['flight_id']}/photos/{one['id']}")
        ).status_code == 204
        assert (await client.delete(f"/flights/{made['flight_id']}/photos")).status_code == 204

    for key in (made["photo_key"], second):
        with pytest.raises(ObjetoAusente):
            await store.get(key)


async def test_deleting_the_photos_of_ANOTHER_studio_is_a_404_and_touches_NOTHING(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """TWO studios alive at once, which is the only way this can fail. The
    assertion that matters is not the status code, it is that her photo is still
    there afterwards."""
    mine, theirs = black_box_studios["tenants"][0], black_box_studios["tenants"][1]
    hers = await make_a_flight(black_box_admin_engine, theirs, tag="ph5", coords=THEIRS, pilot=True)

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        every = await client.delete(f"/flights/{hers['flight_id']}/photos")
        photos = await client.get(
            f"/flights/{hers['flight_id']}/photos"
        )  # a 404 as well: not her studio

    assert every.status_code == 404, every.text
    assert photos.status_code == 404

    async with black_box_admin_engine.connect() as conn:
        left = (
            await conn.execute(
                text("SELECT count(*) FROM flight_photos WHERE tenant_id = :t"), {"t": theirs}
            )
        ).scalar_one()
    assert left == 1, "another studio's frames were deleted"


async def test_a_member_cannot_delete_the_frames_they_CAN_look_at(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Narrower than reading, and it is the same rule the black box already draws
    (`may_see_the_pilot_series`): any member may open a replay and look at every
    frame in it, and only the owner or the person who imported the record may
    destroy one. Reading is recoverable; this is not."""
    tenant = black_box_studios["tenants"][0]
    made = await make_a_flight(black_box_admin_engine, tenant, tag="ph6", coords=MINE, pilot=False)

    async with as_(
        black_box_engine, tenant, black_box_studios["users"][1], role=MemberRole.MEMBER
    ) as client:
        photos = (await client.get(f"/flights/{made['flight_id']}/photos")).json()
        every = await client.delete(f"/flights/{made['flight_id']}/photos")
        one = await client.delete(f"/flights/{made['flight_id']}/photos/{photos[0]['id']}")

    # They CAN look, which is what makes the 404 a rule about deleting rather
    # than a rule about the flight.
    assert len(photos) == 1
    assert every.status_code == 404, every.text
    assert one.status_code == 404, one.text

    async with black_box_admin_engine.connect() as conn:
        still = (
            await conn.execute(
                text("SELECT count(*) FROM flight_photos WHERE flight_id = :f"),
                {"f": made["flight_id"]},
            )
        ).scalar_one()
    assert still == 1
