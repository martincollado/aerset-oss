# SPDX-License-Identifier: AGPL-3.0-or-later
"""The whole logbook as one ZIP, and what it costs (issue #248).

`packages/shared-domain/tests/test_flight_export.py` proves the formats. This
file proves the three things that belong to the ARCHIVE rather than to a file
inside it, and none of them needs the queue table that has not shipped yet:

**1. The archive is composed the way it is promised.** The book at the root, one
GPX and one GeoJSON per flight that has telemetry, a README that says how many of
each. A flight typed by hand carries no track and that is COUNTED, because
«twelve files for fifty flights» reads as a broken export until the README says
thirty-eight of them were never flown with a black box.

**2. The two halves of the book agree.** `flight_export.LOGBOOK_COLUMNS` is a
copy of `routes/logbook.py::EXPORT_COLUMNS`, which exists because this process
cannot import that module, and it is crossed in BOTH directions — a column added
to the logbook and not to this list would make the archive quietly stop being the
whole book. And the SQL the worker runs is crossed against the same tuple, so the
projection and the header cannot part company either.

**3. The two clocks agree.** The API and the worker each turn a Spanish wall
clock into UTC, written twice because the worker cannot import the API, and they
are crossed on a date INSIDE summer time — the only place they could disagree by
an hour without either looking wrong on its own.

**And the measurement.** Fifty synthetic flights at the real resolution, through
the real writers and a real `zipfile`, so «what does a studio's archive cost» has
a number instead of an adjective. It is a benchmark and not an assertion about
speed: what it asserts is only that the archive is smaller than the JSON it came
from, which is the property, and the figures are printed for the record.
"""

from __future__ import annotations

import ast
import io
import json
import re
import time
import zipfile
from datetime import UTC, date, datetime
from datetime import time as clock
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from aerset_worker.jobs import history_export as job

from aerset_domain import flight_export as fx
from aerset_domain.djilog import HISTORY_EXPORT_CHANNEL, decode_replay, encode_replay
from tests.conftest import private_queue_factory

ROOT = Path(__file__).resolve().parents[3]
LAT, LON = 43.4623, -3.8099

#: The size of the record every measurement in the black box has been quoted
#: against since #243: the owner's 4.323-point flight. Using anything else here
#: would make these numbers incomparable with the ones already written down.
POINTS = 4323

#: How many flights a studio's archive is measured with. Fifty is the errand's
#: number and it is a realistic year for a working studio — the owner's own five
#: records span three years, and a production company flying weekly lands here.
FLIGHTS = 50


def a_flight(index: int, *, points: int = POINTS) -> fx.FlightExport:
    """One flight through the real encoder and the real decoder.

    Not a hand-built payload: what the worker feeds the writers is
    `decode_replay(blob)`, and a stand-in would let a change of format pass this
    file while breaking every archive the product composes.
    """
    blob = encode_replay(
        t_ms=[i * 100 for i in range(points)],
        lat=[LAT + i * 1e-6 for i in range(points)],
        lon=[LON - i * 1e-6 for i in range(points)],
        series={
            "height": [float(i % 120) for i in range(points)],
            "speed": [(i % 40) / 2 for i in range(points)],
            "battery": [float(100 - (i * 100) // points) for i in range(points)],
            "satellites": [12.0] * points,
            "isPhoto": [1.0 if i % 900 == 0 else 0.0 for i in range(points)],
            "cellVoltage1": [4.1] * points,
            "cellVoltage2": [4.09] * points,
        },
        sample_hz=10.0,
    )
    return fx.FlightExport(
        flight=fx.ExportFlight(
            id=f"{index:08x}-1111-2222-3333-444444444444",
            flown_on=date(2026, 5, 14),
            started_at=datetime(2026, 5, 14, 8, 0, tzinfo=UTC),
            display_name=f"Vuelo {index}",
            aircraft_name="Mini 3 Pro",
            place="Somo",
            ground_elevation_m=12.0,
        ),
        telemetry=fx.Telemetry(decode_replay(blob)),
        events=[
            fx.ExportEvent(
                t_ms=300, kind="rth", severity="warning", code="RthBattery", message="Vuelta"
            )
        ],
        photos=[fx.ExportPhoto(id=f"{index:08x}-aaaa-bbbb-cccc-dddddddddddd", t_ms=90000)],
    )


def build(exports, *, flights: int, tracks: int) -> bytes:
    """The archive, exactly as `jobs/history_export.py` composes it."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=job.ZIP_LEVEL) as archive:
        with archive.open(fx.ZIP_LOGBOOK, "w") as member:
            member.write(fx.logbook_header().encode())
            for index in range(flights):
                member.write(
                    fx.logbook_row(
                        {"flight_id": f"{index:08x}", "flown_on": date(2026, 5, 14)}
                    ).encode()
                )
        for name, pieces in fx.zip_entries(exports):
            with archive.open(name, "w") as member:
                for piece in pieces:
                    member.write(piece.encode())
        archive.writestr(
            fx.ZIP_README,
            fx.zip_readme(flights=flights, with_telemetry=tracks, taken_at=datetime.now(UTC)),
        )
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# 1 · The shape of the archive
# ---------------------------------------------------------------------------


def test_the_archive_holds_the_book_a_readme_and_two_files_per_track() -> None:
    data = build([a_flight(i, points=20) for i in range(3)], flights=5, tracks=3)
    names = zipfile.ZipFile(io.BytesIO(data)).namelist()
    assert fx.ZIP_LOGBOOK in names
    assert fx.ZIP_README in names
    tracks = [n for n in names if n.startswith(f"{fx.ZIP_TRACKS}/")]
    assert len(tracks) == 3 * len(fx.ZIP_FORMATS)
    assert sum(1 for n in tracks if n.endswith(".gpx")) == 3
    assert sum(1 for n in tracks if n.endswith(".geojson")) == 3


def test_the_readme_explains_the_flights_that_have_no_track() -> None:
    """«Twelve files for fifty flights» reads as a broken export until the file
    says why. An explained gap is not a gap — `flightlog.py`'s rule."""
    data = build([a_flight(i, points=20) for i in range(3)], flights=50, tracks=3)
    readme = zipfile.ZipFile(io.BytesIO(data)).read(fx.ZIP_README).decode()
    assert "3 de tus 50 vuelos" in readme
    assert "piloto" in readme.lower(), "the archive does not say the pilot series is out"


def test_no_file_in_the_archive_carries_the_pilot_series() -> None:
    """On the BYTES of every member, which is the only way to assert an absence
    from a container: a list of names proves nothing about what is inside them."""
    data = build([a_flight(i, points=20) for i in range(2)], flights=2, tracks=2)
    archive = zipfile.ZipFile(io.BytesIO(data))
    for name in archive.namelist():
        body = archive.read(name).decode().lower()
        assert "rcgps" not in body
        assert "appgps" not in body
        assert "pilot_blob" not in body


def test_the_book_inside_the_archive_is_the_whole_book() -> None:
    data = build([], flights=2, tracks=0)
    book = zipfile.ZipFile(io.BytesIO(data)).read(fx.ZIP_LOGBOOK).decode("utf-8-sig")
    header = book.splitlines()[0]
    assert header == ",".join(fx.LOGBOOK_COLUMNS)
    assert len(book.splitlines()) == 3


# ---------------------------------------------------------------------------
# 2 · The two copies that cannot be imported, crossed
# ---------------------------------------------------------------------------


def _export_columns() -> tuple[str, ...]:
    """`routes/logbook.py::EXPORT_COLUMNS`, read as SOURCE and not imported.

    Importing `aerset_api` from a worker test would be the coupling
    `persistence/storage.py`'s header says this repository forbids — and it would
    also not prove anything, because the worker cannot do it either. So the tuple
    is read with `ast`, which is what the copy has to be crossed against.
    """
    source = (ROOT / "apps/api/src/aerset_api/routes/logbook.py").read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Assign)
            and any(getattr(t, "id", "") == "EXPORT_COLUMNS" for t in node.targets)
            and isinstance(node.value, ast.Tuple)
        ):
            return tuple(e.value for e in node.value.elts if isinstance(e, ast.Constant))
    raise AssertionError("EXPORT_COLUMNS is no longer a literal tuple in routes/logbook.py")


def test_the_books_two_headers_are_the_same_book() -> None:
    """Both directions. A column added to the logbook and not here would make the
    archive quietly stop being the whole book; one added here and not there would
    be a column of blanks nobody can explain."""
    assert _export_columns() == fx.LOGBOOK_COLUMNS, (
        "`flight_export.LOGBOOK_COLUMNS` is a copy of `routes/logbook.py::"
        "EXPORT_COLUMNS` — the worker cannot import that module — and it has "
        "drifted. Add the column in both, or the archive stops being the book."
    )


def test_the_workers_projection_names_every_column_of_the_header() -> None:
    """The SQL and the header are the third and fourth copies of one list. A
    projection missing a label writes a column of blanks into somebody's book,
    which is a gap with no explanation anywhere."""
    labels = set(re.findall(r"\bAS\s+([a-z_]+)", job._LOGBOOK)) | set(
        re.findall(r"\bf\.([a-z_]+)", job._LOGBOOK)
    )
    missing = [c for c in fx.LOGBOOK_COLUMNS if c not in labels]
    assert not missing, f"the worker's book query does not produce: {missing}"


def test_the_two_clocks_agree_inside_summer_time() -> None:
    """The API and the worker each turn `flights.start_time` into UTC and neither
    can import the other. May is inside summer time, which is the only window
    where a naive conversion is wrong by an hour and looks right on its own."""
    from aerset_api.routes.flight_export import started_at as api_side

    class Row:
        flown_on = date(2026, 5, 14)
        start_time = clock(10, 0)

    theirs = api_side(Row())
    ours = job._started_at(Row.flown_on, Row.start_time)
    assert theirs == ours == datetime(2026, 5, 14, 8, 0, tzinfo=UTC)
    assert ZoneInfo("Europe/Madrid") == job.MADRID


# ---------------------------------------------------------------------------
# 3 · What it costs, with fifty flights
# ---------------------------------------------------------------------------


def test_fifty_flights_of_telemetry_fit_in_an_archive_worth_downloading() -> None:
    """The measurement the errand asked for, printed for the record.

    **What is ASSERTED is a property and not a speed**: the archive is smaller
    than the raw text that went into it, which is what deflate is there for, and
    every flight really made it in. A timing assertion on a laptop is a test that
    fails on somebody else's machine and teaches nothing — the numbers are printed
    so they can be quoted, and the argument they support is written in the report.
    """
    exports = [a_flight(i) for i in range(FLIGHTS)]

    began = time.monotonic()
    raw = sum(
        len("".join(pieces).encode()) for _, pieces in fx.zip_entries(a_flight(i) for i in [0])
    )
    per_flight_ms = (time.monotonic() - began) * 1000

    began = time.monotonic()
    data = build(exports, flights=FLIGHTS, tracks=FLIGHTS)
    total_ms = (time.monotonic() - began) * 1000

    archive = zipfile.ZipFile(io.BytesIO(data))
    members = archive.namelist()
    uncompressed = sum(info.file_size for info in archive.infolist())

    print(
        f"\n50 flights x {POINTS} points"
        f"\n  raw text per flight (gpx+geojson) : {raw / 1024:,.0f} KiB"
        f"\n  archive on disk                   : {len(data) / 1024 / 1024:,.2f} MiB"
        f"\n  archive uncompressed              : {uncompressed / 1024 / 1024:,.2f} MiB"
        f"\n  deflate ratio                     : {uncompressed / len(data):,.1f}:1"
        f"\n  compose one flight                : {per_flight_ms:,.0f} ms"
        f"\n  compose the whole archive         : {total_ms:,.0f} ms"
        f"\n  members                           : {len(members)}"
    )

    assert len(members) == FLIGHTS * len(fx.ZIP_FORMATS) + 2
    assert len(data) < uncompressed, "nothing was compressed"
    # Every flight really is in there, and its track is not empty.
    one = archive.read(members[1]).decode()
    assert one.count("<trkpt") == POINTS


def test_a_flight_the_size_of_the_owners_record_is_read_back_whole() -> None:
    """The archive is not only smaller, it is CORRECT: a GeoJSON of 4.323 points
    parses and carries every one of them. A compression test that never opened a
    member would pass over a truncated file."""
    data = build([a_flight(0)], flights=1, tracks=1)
    archive = zipfile.ZipFile(io.BytesIO(data))
    name = next(n for n in archive.namelist() if n.endswith(".geojson"))
    document = json.loads(archive.read(name))
    assert len(document["features"][0]["geometry"]["coordinates"]) == POINTS


# ---------------------------------------------------------------------------
# 4 · The queue that has not shipped
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_missing_queue_table_is_said_once_and_raises_nothing() -> None:
    """`history_export_jobs` arrives with its own migration and this job is
    registered before it. Without the guard the pass raises every sixty seconds,
    `recorded()` writes a failed row each time and the watchdog mails about a
    feature nobody has shipped — an alarm that cries wolf on schedule is an alarm
    somebody silences.
    """

    class Boom:
        def __call__(self):
            raise RuntimeError("no database here")

    result = await job.export_histories(Boom())
    assert result == {"hechos": 0, "fallidos": 0, "sin_tabla": 1}


# ---------------------------------------------------------------------------
# The DOORBELL (issue #259)
# ---------------------------------------------------------------------------
#
# Until 2026-09-09 nothing woke this queue: the sweep every sixty seconds WAS the
# mechanism, and in staging a PDF composed in 83 ms took 66 s to arrive. These two
# drive the REAL listener against the real database, and what they assert is not a
# latency —this bench cannot promise a number on somebody else's machine— but that
# a pass ran with NOTHING SCHEDULED, which is the property.
#
# ## WHY THIS QUEUE IS A SCHEMA OF ITS OWN, AND THE CHANNEL A NAME OF ITS OWN
#
# Because a queue and a doorbell are both GLOBAL to the database, and until
# 2026-09-12 this bench shared both with whoever else was attached to the local
# Postgres. Measured, twenty runs with the local `worker` container up: **9 red out
# of 20 (45%)**, always `assert 'failed' == 'done'`; the same twenty with
# `docker compose stop worker`: **20 green**. And the 9 reds are not a
# coincidence in the logs — `docker compose logs worker` carries exactly 9
# `history_export_failed` lines in that window, each naming this file's own
# `bell-…` tenant and failing on the CONTAINER's store:
#
#     PermissionError: [Errno 13] Permission denied:
#         '/tmp/aerset-documents/bell-045db3c1a3'
#
# i.e. the ring woke TWO listeners, the container claimed the row first through the
# same platform definer, its store could not write, and `_finish` closed the test's
# row as `failed`. Nothing was wrong with the LISTEN registration, with the sweep,
# or with the fixture's store — the row simply belonged to whoever claimed it first,
# and a retry here would only have hidden that.
#
# So the fix is ownership and not patience, the shape `test_corpus_purge.py` uses
# for the same reason (a purge that is bounded by its manifest and by nothing else
# once took the whole local corpus with it):
#
#   * **the QUEUE lives in a schema of its own**, built from `public`'s own
#     definition — `LIKE … INCLUDING ALL`, its RLS replayed out of `pg_policy`, and
#     both `SECURITY DEFINER` doors copied out of `pg_get_functiondef` with one
#     schema substituted — so the rows this file writes are invisible to every other
#     consumer of `public`, and the statements under test are still the REAL ones.
#     **That builder moved to `conftest.py::a_private_schema` on 2026-09-12** and is
#     shared with `test_dji_import.py`, because two copies of it are two definitions
#     that drift — the argument this fixture already made for reading the catalogue
#     instead of writing the table down;
#   * **the doorbell rings on a channel of its own**, so no stranger's ring can wake
#     this listener (which would claim the row `test_without_the_ring…` is watching)
#     and this file's ring wakes no stranger.
#
# What stays in `public` is the LOGBOOK — `organization`, `equipment`, `flights` —
# because that is what the job reads through `search_path` and what an archive is
# made of; those rows are removed on the way out, which the first version never did:
# 157 studios and 156 dead queue rows had piled up in the local database by the time
# this was written. That removal is `conftest.py::forget` now, by id, and it is the
# same one the four per-tenant suites use.


#: The real queue, and the two doors that cross a studio. Named here because the
#: fixture copies them by NAME out of the catalogue: a door added to this feature
#: and not to this tuple would leave the bench calling `public`'s copy against its
#: own table, which is the silence the whole arrangement exists to avoid.
QUEUE = "history_export_jobs"
DOORS = ("app_platform_claim_history_export", "app_platform_finish_history_export")


@pytest.fixture
async def factory():
    """The queue in a schema of its own, built by `conftest.py::private_queue_factory`.

    The shape is 77d's and the CODE moved: `test_dji_import.py` needs the same thing
    for `flight_import_jobs`, and two copies of «rebuild the table from the catalogue,
    replay its RLS, substitute the schema into every definer» are two definitions that
    drift — which is this very arrangement's own argument for reading every piece out
    of `pg_get_functiondef` instead of writing it down. What stays here is what is
    SPECIFIC to this bench: which table, which doors, and that the doorbell gets a
    channel of its own.
    """
    async with private_queue_factory(
        prefix="bell",
        tables=(QUEUE,),
        doors=DOORS,
        channel=HISTORY_EXPORT_CHANNEL,
        probes=(f"SELECT 1 FROM {QUEUE} LIMIT 0",),
        reason=f"Postgres o la migración 0110 (`{QUEUE}`) no están disponibles",
    ) as owned:
        yield owned


@pytest.fixture
def a_local_store(tmp_path, monkeypatch):
    """The documents store, on disk: the archive is really written and really put,
    because a double would hide the half that is worth driving — the job closing
    its own row after touching a store."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STORAGE_LOCAL_DIR", str(tmp_path / "store"))
    get_settings.cache_clear()
    yield tmp_path / "store"
    get_settings.cache_clear()


async def _a_studio_with_a_flight(factory) -> str:
    """A tenant and one flight, written as the owner with the tenant context set.

    `flights` is `FORCE ROW LEVEL SECURITY` and this connects as the OWNER, so
    without the context the INSERT is refused by the policy — the trap `CLAUDE.md`
    records, in the noisy half measured by 0085.

    The studio is REMEMBERED, not just written: these rows live in `public` —
    `equipment` and `flights` are what an archive is made of and the job reads them
    through `search_path` — so the only thing that can remove them is the fixture
    that made them (`conftest.py::forget`).
    """
    import uuid as _uuid

    from sqlalchemy import text as sql

    tenant = factory.studio(f"bell-{_uuid.uuid4().hex[:10]}")
    async with factory() as session:
        await session.execute(
            sql("INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t)"), {"t": tenant}
        )
        await session.execute(sql("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        equipment = _uuid.uuid4()
        await session.execute(
            sql(
                "INSERT INTO equipment "
                "(id, tenant_id, category, brand, model, serial, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Mini 3 Pro', :sn, 249, 'OPERATIONAL')"
            ),
            {"id": equipment, "t": tenant, "sn": f"SN-{_uuid.uuid4().hex[:6]}"},
        )
        await session.execute(
            sql(
                "INSERT INTO flights (tenant_id, equipment_id, flown_on, duration_min, pilot_name) "
                "VALUES (:t, :e, DATE '2026-05-14', 12, 'Ana')"
            ),
            {"t": tenant, "e": equipment},
        )
        await session.commit()
    return tenant


async def _ring_the_doorbell(factory, tenant: str, *, ring: bool) -> str:
    """Write the row and ring, in ONE transaction, the way the route does.

    The `pg_notify` goes BEFORE the commit on purpose: that is the property the
    whole mechanism rests on, and a notification sent after the commit would be
    testing something the product does not do.

    On `factory.channel` and not on `HISTORY_EXPORT_CHANNEL`: a `NOTIFY` is heard by
    every listener in the database, so ringing the product's channel here would wake
    the local `worker` container as well — which is how nine runs in twenty went red
    (see the section header). That the product's channel is the one the LOOP defaults
    to is crossed in `test_the_doorbells_name_is_the_products_and_not_the_benchs`.
    """
    from sqlalchemy import text as sql

    async with factory() as session:
        await session.execute(sql("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        job_id = (
            await session.execute(
                sql(
                    "INSERT INTO history_export_jobs (tenant_id, format) "
                    "VALUES (:t, 'zip') RETURNING id"
                ),
                {"t": tenant},
            )
        ).scalar_one()
        if ring:
            await session.execute(sql("SELECT pg_notify(:c, '')"), {"c": factory.channel})
        await session.commit()
    return str(job_id)


async def _status(factory, job_id: str) -> str:
    from sqlalchemy import text as sql

    async with factory() as session:
        await session.execute(sql("SELECT set_config('app.platform','on',true)"))
        return (
            await session.execute(
                sql("SELECT status FROM history_export_jobs WHERE id = :id"), {"id": job_id}
            )
        ).scalar_one()


@pytest.mark.asyncio
async def test_a_NOTIFY_wakes_the_listener_and_the_archive_is_composed(factory, a_local_store):
    """The end of the sixty seconds: an export that starts when the row lands.

    Nothing is scheduled in this test, so the sweep cannot be what saved it — that
    is the whole assertion, and it is made with a timeout three orders of magnitude
    above the 0,006-0,014 s measured on 2026-09-09 against the local worker.
    """
    import asyncio
    import contextlib

    tenant = await _a_studio_with_a_flight(factory)

    ready = asyncio.Event()
    listener = asyncio.create_task(
        job.listen_for_exports(factory, job.export_histories, ready=ready, channel=factory.channel)
    )
    try:
        await asyncio.wait_for(ready.wait(), timeout=10)
        # The listener's own first pass, which is deliberate (a row written while
        # the worker was restarting has its notification already discarded) and
        # would otherwise be mistaken for the doorbell.
        await asyncio.sleep(0.3)

        job_id = await _ring_the_doorbell(factory, tenant, ring=True)
        for _ in range(300):
            status = await _status(factory, job_id)
            if status in ("done", "failed"):
                break
            await asyncio.sleep(0.02)
        assert status == "done", (
            f"the doorbell did not compose the archive (job left {status!r}): nothing "
            "is scheduled in this test, so the sweep cannot have saved it"
        )
    finally:
        listener.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await listener


@pytest.mark.asyncio
async def test_without_the_ring_the_row_just_SITS_there(factory, a_local_store):
    """The probe that stops the one above passing for the wrong reason.

    If anything else in this process claimed the queue — a scheduler somebody
    registered, a stray pass — the test above would be green with the doorbell
    disconnected. So the same row is written WITHOUT the notification and has to
    still be `queued` a moment later: what the product does then is wait for the
    sweep, and there is no sweep here.
    """
    import asyncio
    import contextlib

    tenant = await _a_studio_with_a_flight(factory)

    ready = asyncio.Event()
    listener = asyncio.create_task(
        job.listen_for_exports(factory, job.export_histories, ready=ready, channel=factory.channel)
    )
    try:
        await asyncio.wait_for(ready.wait(), timeout=10)
        await asyncio.sleep(0.3)

        job_id = await _ring_the_doorbell(factory, tenant, ring=False)
        await asyncio.sleep(1.0)
        assert await _status(factory, job_id) == "queued", (
            "a row nobody rang for was claimed anyway: something else in this "
            "process is sweeping, and the doorbell test above proves nothing"
        )
    finally:
        listener.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await listener


def test_the_doorbells_name_is_the_products_and_not_the_benchs() -> None:
    """The one thing a bench with a private channel can no longer see by itself.

    `_ring_the_doorbell` rings `factory.channel`, so the two tests above would be
    just as green if the loop's default channel were misspelled — and a channel the
    API rings and the worker does not listen to is a doorbell nobody hears, with the
    wait as its only symptom and nothing red anywhere (`CLAUDE.md`'s
    `flight_import`/`flight_imports` bite, which this repository has already paid
    once with an ARC label). So the default is asserted to be the domain's constant,
    which is the ONLY name `main.py` can end up using.
    """
    import inspect

    default = inspect.signature(job.listen_for_exports).parameters["channel"].default
    assert default == HISTORY_EXPORT_CHANNEL == "history_export"
