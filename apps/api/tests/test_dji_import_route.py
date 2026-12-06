# SPDX-License-Identifier: AGPL-3.0-or-later
"""Uploading a DJI record, and turning a finished import into a flight.

Issues **#242** and **#243**, the API's half. Three questions this file answers
and nothing else does:

**1. Which file is this?** The route has to tell a DJI `.txt` from a Litchi CSV
before it can decide anything, and it has to do it on the bytes rather than on
the name. That half needs no database and is measured against the owner's real
records — thirty-five of them, `~/Desktop/dji-logs/`, 2022-10 to 2026-05 — which
are deliberately **not copied into the repository**: a flight log says where
somebody was, second by second. When they are not there that one probe skips
rather than passing in silence, and the synthesised header — built out of what
those thirty-five measure — runs either way, so the recognition itself is never
untested.

**2. Does an upload with nothing attached to it get in?** It used to be the
opposite question — the DJI agreement obliges us to obtain a consent, so this
file asserted that a `.txt` without one wrote nothing and stored nothing. The
owner retired that consent on 2026-09-09 (ADR-026's amendment 3): you upload and
we read, and the notice lives in `/legal/privacidad`. So the tests that pinned
the refusal are gone and what is pinned in their place is the property the
retirement has to hold — a request carrying nothing but the file answers **202**
and writes a row whose `consented_at` is NULL, because migration 0111 made that
column nullable and nothing writes it any more.

**3. Does confirming stay inside one studio?** Confirming copies a telemetry
blob, a list of events and a list of photos from a job into three tables that
hang off `flights`. It is the same query shape `test_logbook_export.py` exists
for, one step more dangerous: here the rows are WRITTEN. So both studios are
alive at once and the assertion is on what must not appear.

The fixtures are in `black_box.py` and reach here through `conftest.py`. It
skips —never silently passes— when the database or migration 0105 is not there.
"""

from __future__ import annotations

import hashlib
import pathlib
import uuid

import pytest
from black_box import (
    ADMIN_URL,
    PROPOSAL,
    a_dji_header,
    a_drone,
    a_replay,
    as_,
    fail_the_job,
    finish_the_job,
    upload,
    upload_a_batch,
)
from sqlalchemy import text

from aerset_api.routes.logbook import looks_like_a_dji_record

#: The owner's own records. Read, never copied — see the module header.
REAL_LOGS = pathlib.Path.home() / "Desktop" / "dji-logs"

#: The CSV samples the parser is tested with. They are the other half of the
#: recognition: what must NOT be taken for a DJI record.
CSV_SAMPLES = (
    pathlib.Path(__file__).resolve().parents[3]
    / "packages"
    / "shared-domain"
    / "tests"
    / "muestras_vuelo"
)


# ---------------------------------------------------------------------------
# 1 · Which file is this
# ---------------------------------------------------------------------------


def test_the_synthesised_header_is_recognised() -> None:
    """The probe that keeps the rest of this section from passing vacuously."""
    assert looks_like_a_dji_record(a_dji_header())


def test_every_real_record_of_the_owner_is_recognised() -> None:
    """The measurement itself, run against the files rather than quoted.

    Only the first kilobyte of each is read: the recognition looks at twelve
    bytes, and pulling in megabytes to check twelve of them would be a test that
    slows down for nothing.
    """
    if not REAL_LOGS.is_dir():
        pytest.skip(f"the owner's real records are not at {REAL_LOGS}")
    logs = sorted(REAL_LOGS.glob("*.txt"))
    if not logs:
        pytest.skip(f"no records in {REAL_LOGS}")
    unrecognised = [p.name for p in logs if not looks_like_a_dji_record(p.read_bytes()[:1024])]
    assert not unrecognised, f"these real DJI records were not recognised: {unrecognised}"


def test_no_csv_is_taken_for_a_dji_record() -> None:
    """The direction that costs a lie. A Litchi CSV read as a DJI record would be
    answered «we need your permission to ask DJI for a key», about a file DJI has
    never seen — and the pilot has no way to tell that is our mistake."""
    samples = sorted(CSV_SAMPLES.glob("*.csv"))
    assert samples, f"no CSV samples in {CSV_SAMPLES}: this test would pass on nothing"
    for sample in samples:
        assert not looks_like_a_dji_record(sample.read_bytes()), sample.name


@pytest.mark.parametrize(
    ("data", "why"),
    [
        (b"", "empty"),
        (b"\x00" * 8, "shorter than the prefix"),
        (b"\x00" * 8 + b"\xb4\x01\x02\x02" + b"x" * 100, "a version nothing uses"),
        (
            (10**9).to_bytes(8, "little") + b"\xb4\x01\x0e\x02" + b"x" * 100,
            "an offset past the end of the file",
        ),
        ((0).to_bytes(8, "little") + b"\xb4\x01\x0e\x02" + b"x" * 100, "an offset of zero"),
    ],
)
def test_a_header_that_does_not_hold_up_is_not_a_dji_record(data: bytes, why: str) -> None:
    """Each of these falls through to the CSV reader, which is the right place for
    it: with no header to trust there is nothing to say about the format, and
    «this is not a CSV» is truthful where «your DJI record is corrupt» is a
    guess."""
    assert not looks_like_a_dji_record(data), why


# ---------------------------------------------------------------------------
# 2 · The upload asks for nothing (ADR-026, amendment 3)
# ---------------------------------------------------------------------------


async def test_an_upload_with_no_consent_field_is_a_202_and_consented_at_is_null(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """This REPLACES the two tests that pinned `dji.consent_required`.

    They asserted that a `.txt` uploaded without `consent=true` wrote nothing and
    stored nothing, and that the refusal came out in the reader's language. The
    owner's decision of 2026-09-09 (ADR-026's amendment 3) is that no consent is
    asked for at all — «importas y lees, punto» — with the alternative of one
    acceptance per studio put to him and turned down. So the refusal has no raise
    site, no catalogue entry and nothing to assert about, and what takes its place
    is the property the retirement owes: a request that carries nothing but the
    file gets in.

    The assertion is not the 202; it is `consented_at IS NULL` after it. The 202
    would also come out of a route that still stamped `now()` there, and that
    stamp would be this product recording a consent nobody gave.
    """
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await upload(client, a_dji_header())

    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued"

    async with black_box_admin_engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text("SELECT tenant_id, consented_at FROM flight_import_jobs WHERE id = :id"),
                    {"id": body["job_id"]},
                )
            )
            .mappings()
            .one()
        )
    assert row["tenant_id"] == tenant
    assert row["consented_at"] is None, (
        "the route stamped a consent nobody was asked for; migration 0111 made "
        "that column nullable precisely so it could stay empty"
    )


async def test_a_queued_record_is_a_202_with_the_row_the_worker_reads(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await upload(client, a_dji_header())

    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued"

    async with black_box_admin_engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text(
                        "SELECT tenant_id, user_id, status, object_key, original_filename, "
                        "       log_sha256, consented_at "
                        "FROM flight_import_jobs WHERE id = :id"
                    ),
                    {"id": body["job_id"]},
                )
            )
            .mappings()
            .one()
        )
    assert row["tenant_id"] == tenant
    # The PERSON who uploaded it, not the studio: an import belongs to whoever
    # made it, and the replay's own visibility rule leans on that.
    assert row["user_id"] == black_box_studios["users"][0]
    # Nothing writes this any more (ADR-026's amendment 3). The row that used to
    # carry the evidence of a consent carries an empty column instead.
    assert row["consented_at"] is None
    assert row["status"] == "queued"
    assert row["original_filename"] == "DJIFlightRecord.txt"
    # A digest and not the file: what lets two imports of one flight be
    # recognised as one without keeping a copy of anything.
    assert len(row["log_sha256"]) == 64
    # Under the EPHEMERAL segment, which is what makes the nightly sweep delete
    # the record instead of denouncing it for ever.
    assert row["object_key"].split("/")[1] == "flight-log"


async def test_a_csv_is_untouched_and_still_answers_200(
    black_box_studios, black_box_engine
) -> None:
    """The half that must not move. The DJI branch is decided on the bytes, so a
    Litchi CSV never reaches it — and it answers with the same proposal, in the
    same body."""
    data = (CSV_SAMPLES / "litchi_vuelo.csv").read_bytes()
    async with as_(
        black_box_engine, black_box_studios["tenants"][0], black_box_studios["users"][0]
    ) as client:
        r = await client.post("/flights/import", files={"file": ("litchi_vuelo.csv", data)})
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "LITCHI"


# ---------------------------------------------------------------------------
# 3 · The state of a job
# ---------------------------------------------------------------------------


async def test_a_failed_job_is_a_200_that_says_so_in_the_readers_language(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`dji.unavailable` is DJI revoking a key, which their own agreement says
    they may do at any time. It is not a broken request and it is not a broken
    server, so it is neither a 4xx nor a 500: it is the job's state, with the key
    and the sentence, and the sentence moves with whoever is reading."""
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        job = (await upload(client, a_dji_header())).json()["job_id"]
    await fail_the_job(black_box_admin_engine, job, "dji.unavailable")

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        spanish = await client.get(f"/flights/import/{job}")
    async with as_(black_box_engine, tenant, black_box_studios["users"][0], locale="en") as client:
        english = await client.get(f"/flights/import/{job}")

    assert spanish.status_code == 200 and english.status_code == 200
    assert spanish.json()["status"] == "failed"
    assert spanish.json()["error_code"] == "dji.unavailable"
    assert spanish.json()["error_message"] != english.json()["error_message"]
    # Never the bare key on screen: that is what a MISSING catalogue entry looks
    # like, and this one is worded in both languages.
    assert "dji.unavailable" not in spanish.json()["error_message"]


async def test_a_job_of_another_studio_is_a_404(black_box_studios, black_box_engine) -> None:
    """Not a 403: for whoever is asking, it does not exist."""
    async with as_(
        black_box_engine, black_box_studios["tenants"][1], black_box_studios["users"][2]
    ) as theirs:
        job = (await upload(theirs, a_dji_header())).json()["job_id"]

    async with as_(
        black_box_engine, black_box_studios["tenants"][0], black_box_studios["users"][0]
    ) as mine:
        # Mine first, in the same client: without this the test passes for the
        # wrong reason the day the route stops existing.
        own = (await upload(mine, a_dji_header())).json()["job_id"]
        assert (await mine.get(f"/flights/import/{own}")).status_code == 200
        r = await mine.get(f"/flights/import/{job}")
    assert r.status_code == 404, r.text


# ---------------------------------------------------------------------------
# 4 · Confirming
# ---------------------------------------------------------------------------


async def test_confirming_before_the_worker_has_finished_is_refused(
    black_box_studios, black_box_engine
) -> None:
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        job = (await upload(client, a_dji_header())).json()["job_id"]
        drone = await a_drone(client, "wait")
        r = await client.post(
            f"/flights/import/{job}/confirm",
            json={"equipment_id": drone, "flown_on": "2026-05-14"},
        )
    assert r.status_code == 422, r.text
    assert "todavía se está leyendo" in r.json()["detail"]


async def test_confirming_a_failed_import_is_refused_with_its_own_sentence(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """A different sentence from the one above, and that is the point rather than
    politeness: «wait» and «it failed, upload it again» are two different
    instructions, and one sentence covering both sends somebody to wait for
    something that is never coming."""
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        job = (await upload(client, a_dji_header())).json()["job_id"]
        drone = await a_drone(client, "failed")
    await fail_the_job(black_box_admin_engine, job, "dji.unavailable")

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await client.post(
            f"/flights/import/{job}/confirm",
            json={"equipment_id": drone, "flown_on": "2026-05-14"},
        )
    assert r.status_code == 422, r.text
    assert "falló" in r.json()["detail"]


async def test_confirming_writes_the_flight_the_telemetry_the_events_and_the_photos(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The whole write, in one go, because it is one unit of work.

    What is asserted is not «201»: it is that the four tables agree afterwards. A
    confirm that created the flight and lost the telemetry would answer 201 and
    leave a replay that draws nothing, with nothing red anywhere.
    """
    tenant = black_box_studios["tenants"][0]
    blob = a_replay()
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        job = (await upload(client, a_dji_header())).json()["job_id"]
        drone = await a_drone(client, "ok")
    await finish_the_job(
        black_box_admin_engine,
        job,
        proposal=PROPOSAL,
        telemetry=blob,
        events=[
            {"t_ms": 0, "kind": "flight_mode", "severity": "info", "code": "Hover", "message": "m"},
            {"t_ms": 900, "kind": "rth", "severity": "warning", "code": "rth", "message": "n"},
        ],
        photos=[
            {
                "slot": 1,
                "t_ms": 400,
                "lat": 43.462,
                "lon": -3.809,
                "storage_key": f"{tenant}/flight-photo/{uuid.uuid4()}.jpg",
                "size_bytes": 41234,
            }
        ],
    )

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await client.post(
            f"/flights/import/{job}/confirm",
            json={
                "equipment_id": drone,
                "flown_on": "2026-05-14",
                "start_time": "18:42",
                "end_time": "18:48",
                "pilot_name": "Lucía Ortega",
            },
        )
    assert r.status_code == 201, r.text
    flight = r.json()

    # The provenance came off the JOB and not off the body — the body never
    # carried a `log` block at all.
    assert flight["log_source"] == "DJI"
    assert flight["log_filename"] == "DJIFlightRecord.txt"
    assert flight["track_polyline"] == PROPOSAL["polyline"]
    assert flight["max_distance_m"] == 297

    async with black_box_admin_engine.connect() as conn:
        serials = (
            (
                await conn.execute(
                    text(
                        "SELECT aircraft_name, aircraft_sn, battery_sn, camera_sn, rc_sn, "
                        "       app_version, firmware, photo_count, video_seconds "
                        "FROM flights WHERE id = :id"
                    ),
                    {"id": flight["id"]},
                )
            )
            .mappings()
            .one()
        )
        telemetry = (
            (
                await conn.execute(
                    text(
                        "SELECT tenant_id, point_count, sample_hz, blob "
                        "FROM flight_telemetry WHERE flight_id = :id"
                    ),
                    {"id": flight["id"]},
                )
            )
            .mappings()
            .one()
        )
        events = (
            await conn.execute(
                text("SELECT count(*) FROM flight_events WHERE flight_id = :id"),
                {"id": flight["id"]},
            )
        ).scalar_one()
        photos = (
            await conn.execute(
                text("SELECT count(*) FROM flight_photos WHERE flight_id = :id"),
                {"id": flight["id"]},
            )
        ).scalar_one()
        job_row = (
            (
                await conn.execute(
                    text(
                        "SELECT status, proposal, events, photos, telemetry, pilot_telemetry "
                        "FROM flight_import_jobs WHERE id = :id"
                    ),
                    {"id": job},
                )
            )
            .mappings()
            .one()
        )

    assert serials["aircraft_sn"] == "SN-REAL-1"
    assert serials["aircraft_name"] == "Mini 3 Pro"
    assert serials["video_seconds"] == 92
    assert telemetry["tenant_id"] == tenant
    assert telemetry["point_count"] == 8
    assert bytes(telemetry["blob"]) == blob, "the blob was re-encoded on the way through"
    assert events == 2
    assert photos == 1

    # The job is closed AND emptied. Leaving the payload behind would keep a
    # second copy of somebody's second-by-second track under a row nothing reads
    # again — which is what «a series you can delete on its own» rules out.
    assert job_row["status"] == "confirmed"
    for column in ("proposal", "events", "photos", "telemetry", "pilot_telemetry"):
        assert job_row[column] is None, f"the job kept its {column}"


async def test_confirming_twice_does_not_write_a_second_flight(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The one that costs money rather than tidiness: two flights out of one
    record double that aircraft's accumulated hours, which moves the date its
    next service falls due."""
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        job = (await upload(client, a_dji_header())).json()["job_id"]
        drone = await a_drone(client, "twice")
    await finish_the_job(
        black_box_admin_engine, job, proposal=PROPOSAL, telemetry=a_replay(), events=[], photos=[]
    )

    body = {"equipment_id": drone, "flown_on": "2026-05-14"}
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        first = await client.post(f"/flights/import/{job}/confirm", json=body)
        second = await client.post(f"/flights/import/{job}/confirm", json=body)

    assert first.status_code == 201, first.text
    assert second.status_code == 422, second.text
    assert "Ya creaste el vuelo" in second.json()["detail"]

    async with black_box_admin_engine.connect() as conn:
        flights = (
            await conn.execute(
                text("SELECT count(*) FROM flights WHERE tenant_id = :t AND log_source = 'DJI'"),
                {"t": tenant},
            )
        ).scalar_one()
    assert flights == 1


async def test_confirming_ANOTHER_studios_job_is_a_404_and_writes_nothing(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The assertion this whole file is for. The job is real, its id is valid,
    its proposal is ready, and the only thing between the two studios is the
    frontier — which here decides three INSERTs and not one read."""
    theirs, mine = black_box_studios["tenants"][1], black_box_studios["tenants"][0]
    async with as_(black_box_engine, theirs, black_box_studios["users"][2]) as client:
        job = (await upload(client, a_dji_header())).json()["job_id"]
    await finish_the_job(
        black_box_admin_engine, job, proposal=PROPOSAL, telemetry=a_replay(), events=[], photos=[]
    )

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        drone = await a_drone(client, "cross")
        r = await client.post(
            f"/flights/import/{job}/confirm",
            json={"equipment_id": drone, "flown_on": "2026-05-14"},
        )
    assert r.status_code == 404, r.text

    async with black_box_admin_engine.connect() as conn:
        leaked = (
            await conn.execute(
                text("SELECT count(*) FROM flight_telemetry WHERE tenant_id = :t"), {"t": mine}
            )
        ).scalar_one()
        theirs_status = (
            await conn.execute(
                text("SELECT status FROM flight_import_jobs WHERE id = :id"), {"id": job}
            )
        ).scalar_one()
    assert leaked == 0, "another studio's record produced telemetry in this one"
    assert theirs_status == "done", "their job was closed by somebody who could not see it"


# ---------------------------------------------------------------------------
# 5 · The DOORBELL: the API rings and the worker wakes (wave 56)
# ---------------------------------------------------------------------------
#
# Until 2026-09-09 the only thing that started an import was a sweep every five
# minutes, so a pilot waited up to five minutes for their reading to BEGIN. The
# API's half of the fix is one statement, and the property that matters about it
# is WHEN it is delivered rather than that it is sent.


async def test_the_upload_rings_the_doorbell_and_only_on_COMMIT(
    black_box_studios, black_box_engine
) -> None:
    """A real `LISTEN` on a connection of its own, and the transaction is the test.

    `pg_notify` inside the request's transaction is delivered if and only if that
    transaction commits, which is the reason it was chosen over an HTTP call to the
    worker: an HTTP call after the INSERT can fire before the commit or after a
    rollback, and no ordering a client can take fixes both. So this listens, uploads
    a record, and asserts the notification arrives — with the row already visible,
    which is what «if and only if it commits» buys.
    """
    import asyncio

    import asyncpg

    from aerset_domain.djilog import NOTIFY_CHANNEL

    rung = asyncio.Event()
    payloads: list[str] = []
    listener = await asyncpg.connect(ADMIN_URL.replace("postgresql+asyncpg://", "postgresql://", 1))
    try:
        await listener.add_listener(
            NOTIFY_CHANNEL, lambda _c, _p, _ch, payload: (payloads.append(payload), rung.set())
        )
        tenant = black_box_studios["tenants"][0]
        async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
            r = await upload(client, a_dji_header())
        assert r.status_code == 202, r.text

        await asyncio.wait_for(rung.wait(), timeout=10)
    finally:
        await listener.close()

    # **The payload is EMPTY on purpose**: anything that can LISTEN on a channel
    # reads its payload, and the job id and the tenant are not needed — the worker
    # does not process the row it was told about, it claims from the queue.
    assert payloads == [""], (
        f"the doorbell carried {payloads!r}: a payload here is data about a "
        "tenant readable by anything that listens, and the listener does not use it"
    )


async def test_a_CSV_does_not_ring_the_doorbell(black_box_studios, black_box_engine) -> None:
    """Nothing is queued for a CSV — it is read inside the request — so waking the
    worker would be a pass over an empty queue for every Litchi export in the
    product. The absence is the assertion."""
    import asyncio

    import asyncpg

    from aerset_domain.djilog import NOTIFY_CHANNEL

    rung = asyncio.Event()
    listener = await asyncpg.connect(ADMIN_URL.replace("postgresql+asyncpg://", "postgresql://", 1))
    try:
        await listener.add_listener(NOTIFY_CHANNEL, lambda *_: rung.set())
        data = (CSV_SAMPLES / "litchi_vuelo.csv").read_bytes()
        async with as_(
            black_box_engine, black_box_studios["tenants"][0], black_box_studios["users"][0]
        ) as client:
            r = await client.post("/flights/import", files={"file": ("litchi_vuelo.csv", data)})
        assert r.status_code == 200, r.text
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(rung.wait(), timeout=1.0)
    finally:
        await listener.close()


# ---------------------------------------------------------------------------
# 6 · SEVERAL files in one request (wave 56)
# ---------------------------------------------------------------------------


async def test_a_batch_queues_one_job_per_DJI_record_and_reads_every_CSV(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """Eleven files off a card in one request, mixed formats, one verdict each.

    The two halves are deliberately mixed in one batch, because the single route's
    two exits are two STATUS CODES and a status code cannot be per file — which is
    the whole reason this address exists rather than a repeated field on the other
    one.
    """
    tenant = black_box_studios["tenants"][0]
    csv = (CSV_SAMPLES / "litchi_vuelo.csv").read_bytes()
    files = [(f"DJIFlightRecord_{i}.txt", a_dji_header()) for i in range(10)]
    files.append(("litchi_vuelo.csv", csv))

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await upload_a_batch(client, files)

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["queued"] == 10 and body["proposals"] == 1 and body["refused"] == 0, body
    # The order of `results` is the order of the request: a screen lines its
    # verdicts up against the files somebody dropped, and that is a contract.
    assert [item["filename"] for item in body["results"]] == [name for name, _ in files]
    assert [item["kind"] for item in body["results"]] == ["queued"] * 10 + ["proposal"]
    assert body["results"][-1]["proposal"]["source"] == "LITCHI"

    jobs = [item["job"]["job_id"] for item in body["results"][:10]]
    assert len(set(jobs)) == 10, "two files came back with the same job id"
    async with black_box_admin_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM flight_import_jobs "
                    "WHERE tenant_id = :t AND status = 'queued'"
                ),
                {"t": tenant},
            )
        ).scalar_one()
    assert rows == 10


async def test_one_bad_file_does_not_sink_the_good_ones(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The property the whole route exists for.

    Nine records that were fine are already queued and will not be re-uploaded, so
    DJI is not asked twice for them. A single refusal for the batch would have made
    the pilot drop all ten again.
    """
    tenant = black_box_studios["tenants"][0]
    files = [(f"good_{i}.txt", a_dji_header()) for i in range(9)]
    # A file that is neither a DJI record nor a CSV we recognise: it falls through
    # to the parser, which refuses it with its own sentence.
    files.insert(4, ("nonsense.csv", b"esto no es ningun registro de vuelo\n"))

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await upload_a_batch(client, files)

    body = r.json()
    assert r.status_code == 200, r.text
    assert body["queued"] == 9 and body["refused"] == 1, body
    bad = body["results"][4]
    assert bad["filename"] == "nonsense.csv"
    assert bad["kind"] == "refused"
    assert bad["job"] is None and bad["proposal"] is None
    # It carries a key a screen can branch on, and a sentence that says what is
    # wrong with THAT file — the parser's, already in the reader's language.
    assert bad["error_code"] == "flight_log.unreadable"
    assert bad["error_message"]

    async with black_box_admin_engine.connect() as conn:
        queued = (
            await conn.execute(
                text("SELECT count(*) FROM flight_import_jobs WHERE tenant_id = :t"), {"t": tenant}
            )
        ).scalar_one()
    assert queued == 9, "the good records were not queued: one bad file sank the batch"


async def test_a_batch_of_records_queues_them_all_with_no_consent_field(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """This REPLACES `test_a_batch_with_no_consent_stores_and_queues_NOTHING`.

    That test pinned the mirror image of the single route's refusal: three DJI
    records with no `consent` came back as three refused items with
    `dji.consent_required` and nothing written. ADR-026's amendment 3 retired the
    consent on 2026-09-09, so the batch now queues all three — and each row comes
    out with `consented_at` empty, which is the half the counts alone would not
    catch.
    """
    tenant = black_box_studios["tenants"][0]
    files = [(f"r{i}.txt", a_dji_header()) for i in range(3)]

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await upload_a_batch(client, files)

    body = r.json()
    assert body["queued"] == 3 and body["refused"] == 0, body

    async with black_box_admin_engine.connect() as conn:
        rows = (
            (
                await conn.execute(
                    text("SELECT consented_at FROM flight_import_jobs WHERE tenant_id = :t"),
                    {"t": tenant},
                )
            )
            .scalars()
            .all()
        )
    assert len(rows) == 3
    assert all(stamp is None for stamp in rows), "the batch stamped a consent nobody gave"


async def test_too_many_files_is_refused_before_a_byte_is_read(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """`MAX_FILES_PER_REQUEST` is a frontier and not a quota — nothing counted,
    nothing accumulated, the same on all four plans — and it is checked before the
    reading so one request cannot park four hundred megabytes while nothing has
    looked at the first file."""
    from aerset_api.routes.logbook import MAX_FILES_PER_REQUEST

    tenant = black_box_studios["tenants"][0]
    files = [(f"r{i}.txt", a_dji_header()) for i in range(MAX_FILES_PER_REQUEST + 1)]

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await upload_a_batch(client, files)

    assert r.status_code == 422, r.text
    assert str(MAX_FILES_PER_REQUEST) in r.json()["detail"]
    async with black_box_admin_engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT count(*) FROM flight_import_jobs WHERE tenant_id = :t"), {"t": tenant}
            )
        ).scalar_one()
    assert rows == 0


async def test_the_single_route_still_answers_exactly_as_it_did(
    black_box_studios, black_box_engine
) -> None:
    """The half that must not move. The batch is a route of its own precisely so
    this one keeps its two exits and its two status codes."""
    tenant = black_box_studios["tenants"][0]
    csv = (CSV_SAMPLES / "litchi_vuelo.csv").read_bytes()
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        dji = await upload(client, a_dji_header())
        litchi = await client.post("/flights/import", files={"file": ("litchi_vuelo.csv", csv)})
    assert dji.status_code == 202 and dji.json()["status"] == "queued"
    assert litchi.status_code == 200 and litchi.json()["source"] == "LITCHI"


# ---------------------------------------------------------------------------
# 7 · The import says which flight it became (migration 0106)
# ---------------------------------------------------------------------------


async def test_confirming_writes_the_flight_onto_the_JOB(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The column that closes `routes/replay.py`'s gap, and the assertion is on the
    ROW rather than on the body: the application role cannot write `flight_id` at
    all (0105 grants it six columns and that is not one), so if it is there it was
    `app_confirm_flight_import` that put it there."""
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        job = (await upload(client, a_dji_header())).json()["job_id"]
        await finish_the_job(
            black_box_admin_engine,
            job,
            proposal=PROPOSAL,
            telemetry=a_replay(),
            events=[],
            photos=[],
        )
        drone = await a_drone(client, "link")
        created = await client.post(
            f"/flights/import/{job}/confirm",
            json={"equipment_id": drone, "flown_on": "2026-05-14"},
        )
        status = await client.get(f"/flights/import/{job}")

    assert created.status_code == 201, created.text
    flight_id = created.json()["id"]

    async with black_box_admin_engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text("SELECT status, flight_id FROM flight_import_jobs WHERE id = :id"),
                    {"id": job},
                )
            )
            .mappings()
            .one()
        )
    assert row["status"] == "confirmed"
    assert str(row["flight_id"]) == flight_id, (
        "the job does not name the flight it produced: `routes/replay.py` has "
        "nothing to join and the author of an import cannot see their own trace"
    )
    # And it is published, so a screen can offer the logbook entry.
    assert status.json()["flight_id"] == flight_id


async def test_a_DUPLICATE_job_cannot_be_confirmed_and_says_which_one_it_repeats(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """A repeat holds no proposal — the dedupe definer emptied those columns rather
    than keeping a second copy of somebody's position — so there is nothing to
    confirm, and the refusal is its OWN key: an already-confirmed job sends the
    pilot to the logbook and a duplicate sends them to whichever of the two things
    the earlier job produced."""
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        first = (await upload(client, a_dji_header())).json()["job_id"]
        second = (await upload(client, a_dji_header(), name="again.txt")).json()["job_id"]
        await finish_the_job(
            black_box_admin_engine,
            first,
            proposal=PROPOSAL,
            telemetry=a_replay(),
            events=[],
            photos=[],
        )
        # What the WORKER does when it recognises a repeat, through its own definer.
        async with black_box_admin_engine.begin() as conn:
            matched = (
                await conn.execute(
                    text("SELECT matched FROM app_platform_dedupe_flight_import(:j)"),
                    {"j": second},
                )
            ).scalar_one()
        assert matched, "the two uploads of the same header were not recognised as one"

        drone = await a_drone(client, "dup")
        refused = await client.post(
            f"/flights/import/{second}/confirm",
            json={"equipment_id": drone, "flown_on": "2026-05-14"},
        )
        status = await client.get(f"/flights/import/{second}")

    assert refused.status_code == 422, refused.text
    assert status.json()["status"] == "duplicate"
    # It points at the earlier PROPOSAL, because that one was never confirmed —
    # the `CHECK` of 0106 requires one of the two, so the pilot always has
    # somewhere to go.
    assert status.json()["duplicate_of"] == first
    assert status.json()["flight_id"] is None


# ---------------------------------------------------------------------------
# 5 · THIRTY-FIVE records: one poll for all of them, and a question before
#     the upload (issue #248, wave 64)
# ---------------------------------------------------------------------------
#
# What was measured on 2026-09-09, with the owner's card of thirty-five:
#
# - the screen polled **one address per reading row per second**, so a card was
#   thirty-five requests a second — each opening a session, setting the RLS
#   context and reading a single row — for the whole of a read;
# - and it asked NOTHING before uploading, so a card dropped in twice paid for
#   thirty-five uploads and thirty-five keychain requests to be told `duplicate`.
#
# The two routes below are the API's half of both. `importQueue.test.ts` holds
# the screen's half, and neither of them is enough on its own.


async def _three_queued(client) -> list[str]:
    """Three records parked, three job ids, in the order of the request."""
    r = await upload_a_batch(client, [(f"r{i}.txt", a_dji_header()) for i in range(3)])
    assert r.status_code == 200, r.text
    return [item["job"]["job_id"] for item in r.json()["results"]]


async def test_the_grouped_poll_answers_every_job_in_ONE_request(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The measurement, made into a property: N rows is one request and not N.

    And the answer is the SAME answer — the shape, the finished proposal and the
    sentence all come out of `_finished_job_out`, which is the only place that
    composes them since this route arrived. A grouped poll that answered a
    thinner job would make the screen work until it did not.
    """
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        jobs = await _three_queued(client)
        # One of them finished, so the answer has to carry a real proposal and not
        # only a status.
        await finish_the_job(
            black_box_admin_engine,
            jobs[1],
            proposal=PROPOSAL,
            telemetry=a_replay(),
            events=[],
            photos=[],
        )
        grouped = await client.get("/flights/import", params=[("jobs", j) for j in jobs])
        alone = await client.get(f"/flights/import/{jobs[1]}")

    assert grouped.status_code == 200, grouped.text
    answered = {job["job_id"]: job for job in grouped.json()["jobs"]}
    assert set(answered) == set(jobs), "the grouped poll lost a job"
    assert answered[jobs[0]]["status"] == "queued"
    assert answered[jobs[1]]["status"] == "done"
    # Byte for byte what the single address says. This is the assertion that
    # keeps the two routes from drifting.
    assert answered[jobs[1]] == alone.json()


async def test_the_grouped_poll_does_not_answer_about_ANOTHER_studios_job(
    black_box_studios, black_box_engine
) -> None:
    """Absent, and not a 404 for the whole request.

    Two properties in one, and they pull in opposite directions: the other
    studio's job must not appear (isolation), and one id that names nothing must
    not sink the thirty-four beside it (a poll runs once a second while somebody
    watches a bar). Absence is what satisfies both — the caller knows which ids it
    asked about, so it can tell «not answered» from «not there».
    """
    mine, theirs = black_box_studios["tenants"][0], black_box_studios["tenants"][1]

    async with as_(black_box_engine, theirs, black_box_studios["users"][2]) as client:
        hers = (await upload(client, a_dji_header())).json()["job_id"]
    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        ours = (await upload(client, a_dji_header())).json()["job_id"]
        r = await client.get("/flights/import", params=[("jobs", ours), ("jobs", hers)])

    assert r.status_code == 200, r.text
    assert [job["job_id"] for job in r.json()["jobs"]] == [ours]


async def test_the_grouped_poll_refuses_more_than_it_answers(
    black_box_studios, black_box_engine
) -> None:
    """A frontier and not a quota, exactly like `MAX_FILES_PER_REQUEST`: the same
    on every plan, and the refusal NAMES the number so no screen has to keep a
    copy of it."""
    from aerset_api.routes.logbook import MAX_JOBS_PER_QUESTION

    tenant = black_box_studios["tenants"][0]
    ids = [str(uuid.uuid4()) for _ in range(MAX_JOBS_PER_QUESTION + 1)]

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await client.get("/flights/import", params=[("jobs", j) for j in ids])

    assert r.status_code == 422, r.text
    assert str(MAX_JOBS_PER_QUESTION) in r.json()["detail"]


async def test_asking_about_no_job_at_all_is_an_empty_answer_and_not_a_refusal(
    black_box_studios, black_box_engine
) -> None:
    """The last row of a card settles mid-tick and the loop asks about nothing.
    Making that a 422 would end a good import with a red line in a console."""
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await client.get("/flights/import")
    assert r.status_code == 200 and r.json() == {"jobs": []}


async def test_a_record_this_studio_already_sent_is_known_by_its_DIGEST(
    black_box_studios, black_box_engine
) -> None:
    """**The upload is saved, not repeated.** The whole point of the precheck.

    The digest is `hashlib.sha256(data).hexdigest()` on both sides — the browser
    computes it with `crypto.subtle` and the API stored it when the record
    arrived — so what is crossed here is that the two really are the same number.
    """
    tenant = black_box_studios["tenants"][0]
    data = a_dji_header()
    sha = hashlib.sha256(data).hexdigest()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        unknown = await client.post("/flights/import/known", json={"hashes": [sha]})
        job = (await upload(client, data)).json()["job_id"]
        known = await client.post("/flights/import/known", json={"hashes": [sha]})

    # Before the upload it is nobody's file.
    assert unknown.status_code == 200 and unknown.json() == {"known": []}

    assert known.status_code == 200, known.text
    item = known.json()["known"][0]
    assert item["sha256"] == sha
    assert item["job_id"] == job
    assert item["status"] == "queued"
    # A read that is under way is not a refusal: the screen JOINS it instead of
    # uploading the same bytes again, which is where most of the saving is.
    assert item["blocked"] is False
    assert item["original_filename"] == "DJIFlightRecord.txt"


async def test_a_failure_of_the_FILE_is_remembered_and_DJIs_is_not(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """The line issue #248 draws, and the API is where it is drawn.

    A record we cannot read stays unreadable, so the screen says so before the
    upload. DJI withdrawing its key is not the file's fault — issue #242's F0 made
    that a design constraint rather than an incident — so nothing is remembered
    about it and the file goes up exactly as it would have.

    Both come back with their sentence in the READER's language, composed per
    request out of the catalogue: what the row keeps is the KEY.
    """
    tenant = black_box_studios["tenants"][0]
    theirs, ours = a_dji_header(size=2048), a_dji_header(size=4096)

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        bad_file = (await upload(client, ours)).json()["job_id"]
        dji_down = (await upload(client, theirs)).json()["job_id"]
        await fail_the_job(black_box_admin_engine, bad_file, "dji.unsupported_version")
        await fail_the_job(black_box_admin_engine, dji_down, "dji.unavailable")
        r = await client.post(
            "/flights/import/known",
            json={
                "hashes": [
                    hashlib.sha256(ours).hexdigest(),
                    hashlib.sha256(theirs).hexdigest(),
                ]
            },
        )

    assert r.status_code == 200, r.text
    verdicts = {item["sha256"]: item for item in r.json()["known"]}
    unreadable = verdicts[hashlib.sha256(ours).hexdigest()]
    down = verdicts[hashlib.sha256(theirs).hexdigest()]

    assert unreadable["blocked"] is True, "a record we cannot read is not remembered as such"
    assert unreadable["error_code"] == "dji.unsupported_version"
    assert unreadable["error_message"], "the key travelled without its sentence"

    assert down["blocked"] is False, (
        "DJI being down was remembered as the file's fault: that record would be "
        "refused for ever over a third party's outage"
    )


async def test_a_record_that_became_a_flight_points_at_it(
    black_box_studios, black_box_engine, black_box_admin_engine
) -> None:
    """«Ya lo importaste» with a way in, and never a dead end.

    The link is what makes a duplicate not a failure: somebody dropping a whole
    card in has every reason to be re-importing half of it, and what they want is
    the flight.
    """
    tenant = black_box_studios["tenants"][0]
    data = a_dji_header()

    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        drone = await a_drone(client, "known")
        job = (await upload(client, data)).json()["job_id"]
        await finish_the_job(
            black_box_admin_engine,
            job,
            proposal=PROPOSAL,
            telemetry=a_replay(),
            events=[],
            photos=[],
        )
        flight = await client.post(
            f"/flights/import/{job}/confirm",
            json={"equipment_id": drone, "flown_on": "2026-05-14", "duration_min": 6},
        )
        r = await client.post(
            "/flights/import/known",
            json={"hashes": [hashlib.sha256(data).hexdigest()]},
        )

    assert flight.status_code == 201, flight.text
    item = r.json()["known"][0]
    assert item["status"] == "confirmed"
    assert item["flight_id"] == flight.json()["id"]
    # Not «blocked»: it is not a refusal, and painting it as one would tell
    # somebody their own successful import had failed.
    assert item["blocked"] is False


async def test_the_digests_of_ANOTHER_studio_are_unknown_here(
    black_box_studios, black_box_engine
) -> None:
    """The isolation this route needs is the loudest kind, because a leak would
    not be a row on a screen: it would be «yes, somebody else has this file» —
    which is what an isolation failure looks like when nobody is looking at a
    table. Two studios, one card, and the answer is empty."""
    mine, theirs = black_box_studios["tenants"][0], black_box_studios["tenants"][1]
    data = a_dji_header()
    sha = hashlib.sha256(data).hexdigest()

    async with as_(black_box_engine, mine, black_box_studios["users"][0]) as client:
        await upload(client, data)
    async with as_(black_box_engine, theirs, black_box_studios["users"][2]) as client:
        r = await client.post("/flights/import/known", json={"hashes": [sha]})

    assert r.status_code == 200, r.text
    assert r.json() == {"known": []}


async def test_something_that_is_not_a_digest_is_refused_by_the_shape(
    black_box_studios, black_box_engine
) -> None:
    """A 422 naming the field, from the model and not from a refusal this route
    would have to invent and translate: the browser controls this shape entirely,
    and what a person reads about it is nothing."""
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        r = await client.post("/flights/import/known", json={"hashes": ["not-a-digest"]})
    assert r.status_code == 422, r.text


async def test_the_two_new_addresses_shadow_nothing(black_box_studios, black_box_engine) -> None:
    """`/flights/import`, `/flights/import/known` and `/flights/import/{job_id}`
    all live under one prefix, and route shadowing is the failure this product has
    already paid twelve days for. So it is crossed rather than reasoned about: the
    single address still answers a job, and `known` is not read as a job id."""
    tenant = black_box_studios["tenants"][0]
    async with as_(black_box_engine, tenant, black_box_studios["users"][0]) as client:
        job = (await upload(client, a_dji_header())).json()["job_id"]
        single = await client.get(f"/flights/import/{job}")
        # `known` is a POST and the job address is a GET, so this is the crossing
        # that would catch a `{job_id}` widened to a string one day.
        shadowed = await client.get("/flights/import/known")

    assert single.status_code == 200 and single.json()["job_id"] == job
    # A GET on that path is not a job either: it is not a uuid, so it never
    # reaches `flight_import_status`.
    assert shadowed.status_code in (404, 405, 422), shadowed.text
