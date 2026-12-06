# SPDX-License-Identifier: AGPL-3.0-or-later
"""The DJI import, measured against the real database (#242, #243).

Three things are pinned here and each one is a different kind of failure:

1. **The `FORCE` trap, from both sides.** The four tables of 0105 are `FORCE`
   and this worker connects as the owner, so a read without the switch answers
   ZERO rows and no error. The probe is a CLONE of each definer taken from
   `pg_get_functiondef()` — never a body transcribed here — owned by an ORDINARY
   role, because the local owner is a superuser and would pass with the bug in
   front of it (the lesson of 0021, 0048 and 0039).
2. **The queue, driven end to end with a FAKE `dji-log`.** A shell script that
   writes the JSON the real CLI would write, so the job's own decisions —claim,
   parse, hold, delete the upload, close the row— are exercised without asking
   DJI for anything. What that cannot prove is written down at the bottom.
3. **The classification of the CLI's four ways of failing**, which is textual and
   therefore the thing most likely to go stale.

**No real record is committed to this repository.** The owner's thirty-five are
real flights of a real person; `test_the_owners_real_records` reads them from
his desktop and skips —never passes silently— when the folder, the binary or the
credential are not there.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import stat
import uuid
from pathlib import Path

import pytest
from aerset_worker.dji import (
    binary_is_available,
    is_a_dji_outage,
    is_an_unsupported_format,
    read_format_version,
    run_dji_log,
)
from aerset_worker.jobs import dji_import
from sqlalchemy import text

from aerset_domain.djilog import decode_replay
from tests.conftest import private_queue_factory

#: Where the owner keeps his thirty-five records. NOT in the repository and not
#: copied into it: they are real flights with real positions.
REAL_LOGS = Path.home() / "Desktop" / "dji-logs"

PROBE_PASSWORD = "probe"

#: The two PLATFORM tables this file drives, and the reason it needs a schema of its
#: own for them. `flight_import_jobs` is selected from by `status` and `rate_limit` by
#: `bucket`, so neither can be made private by a `WHERE`: whoever else is attached to
#: this database is looking at the same rows, and the local `worker` container really
#: is looking (see the module header).
QUEUE_TABLES = ("flight_import_jobs", "rate_limit")

#: Every `SECURITY DEFINER` door this file's tests cross, copied into the schema so
#: the statements under test are the REAL ones. A door added to this feature and not
#: to this tuple would leave the bench calling `public`'s copy against its own table —
#: `conftest.py::a_private_schema` refuses that out loud rather than silently.
DOORS = (
    "app_platform_claim_flight_import",
    "app_platform_finish_flight_import",
    "app_platform_dedupe_flight_import",
    "app_platform_purge_flight_imports",
    "app_confirm_flight_import",
)


@pytest.fixture
async def factory():
    """The queue in a schema of its own, and the studios removed by id on the way out.

    Until 2026-09-12 an autouse fixture ran

        DELETE FROM flight_import_jobs WHERE status = 'queued'
        DELETE FROM rate_limit         WHERE bucket LIKE 'dji:keychain%'

    with `app.platform` on. The first is the statement that answered **404 «No
    encontramos la importación»** in `test_dji_import_route.py` on 2026-09-12 and made
    the root `conftest.py` exist; measured again that day against a canary, it took the
    queued row of a studio it had never heard of **and `dev-tenant`'s own**, and the
    second took the platform's DJI brake with it.

    Its reasoning was right and is now paid for properly: `import_dji_logs` reads the
    WHOLE queue, so a stranger's row is VISIBLE to it even when nobody deletes
    anything, and no `WHERE` can fix that. The only thing that can is a queue that is
    nobody else's — 77d's shape, from `test_history_export.py`, now shared. The schema
    is built per TEST, so «no other test's rows in the queue» is true by construction
    and there is nothing left to clean before or after.

    `rate_limit` travels with it because the brake is PLATFORM-wide (`dji:keychain`,
    one bucket for everybody): a bench sharing it with the container would be counting
    the container's requests as its own. It needs no function copied —
    `app_rate_hit_window` names `rate_limit` UNQUALIFIED and sets no `search_path`, so
    the deployed function writes into whichever copy the CALLER's `search_path`
    resolves, which here is this schema's.
    """
    async with private_queue_factory(
        prefix="dji",
        tables=QUEUE_TABLES,
        # `rate_limit` carries no RLS (0036) and travels anyway, so it has to be
        # DECLARED — otherwise the copy of a queue whose policies were just removed
        # would be built in silence.
        unprotected=("rate_limit",),
        doors=DOORS,
        reason="Postgres no está disponible",
    ) as owned:
        yield owned


async def _a_tenant(factory) -> str:
    """A studio of its own, REMEMBERED so the teardown can name it.

    2.664 `dji-…` studios had piled up in the local database by 2026-09-12 because
    nothing ever removed them.
    """
    tenant = factory.studio(f"dji-{uuid.uuid4().hex[:10]}")
    async with factory() as session:
        await session.execute(
            text("INSERT INTO organization (id, name, slug) VALUES (:t, :t, :t)"),
            {"t": tenant},
        )
        await session.commit()
    return tenant


async def _a_job(
    factory,
    tenant: str,
    *,
    key: str,
    sha: str | None = None,
    user_id: str | None = None,
) -> str:
    """A queued job, written as the owner with the platform switch on.

    `sha` and `user_id` are optional because most of this file does not care:
    `sha` is what the dedupe of 0106 reads (`None` means «no digest», which that
    definer treats as never a duplicate — a job with no hash is not a candidate for
    anything), and `user_id` is what the bell reads to decide a language.
    """
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        job_id = (
            await session.execute(
                text("""
                    INSERT INTO flight_import_jobs
                        (tenant_id, user_id, object_key, original_filename, consented_at,
                         log_sha256)
                    VALUES (:t, :u, :k, 'DJIFlightRecord.txt', now(), :sha)
                    RETURNING id
                """),
                {"t": tenant, "u": user_id, "k": key, "sha": sha},
            )
        ).scalar_one()
        await session.commit()
    return str(job_id)


async def _job_row(factory, job_id: str):
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        return (
            (
                await session.execute(
                    text("SELECT * FROM flight_import_jobs WHERE id = :i"), {"i": job_id}
                )
            )
            .mappings()
            .one()
        )


# ---------------------------------------------------------------------------
# 1 · The `FORCE` trap, with a probe that has to answer NOTHING
# ---------------------------------------------------------------------------


def _in_my_schema(definition: str, schema: str) -> str:
    """A clone of a deployed definer, pointed at THIS test's queue.

    The clones below exist to answer NOTHING with the platform switch removed, and
    a clone that kept reading `public.flight_import_jobs` would answer nothing for
    the wrong reason: this file's rows are not there. So the same substitution the
    fixture makes for the real doors is made here — and the clone is created INSIDE
    the private schema, so it is dropped with it and cannot outlive the test.
    """
    return definition.replace(f"public.{QUEUE_TABLES[0]}", f'"{schema}".{QUEUE_TABLES[0]}')


@pytest.fixture
async def ordinary_owner(factory):
    """A `NOSUPERUSER NOBYPASSRLS` role that OWNS a clone of the claim definer.

    Two clones, and the second is the point: one taken as deployed, and one with
    `set_config('app.platform','on')` removed. The second HAS to come back empty
    — a probe that cannot go red proves nothing, which is what months of green
    tests over migrations 0021 and 0048 already cost this repository.
    """
    mark = uuid.uuid4().hex[:8]
    role = f"dji_probe_{mark}"
    async with factory() as session:
        owner = (await session.execute(text("SELECT current_user"))).scalar_one()
        await session.execute(
            text(
                f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await session.execute(text(f'GRANT "{owner}" TO "{role}"'))

        definition = (
            await session.execute(
                text(
                    "SELECT pg_get_functiondef(p.oid) FROM pg_proc p "
                    "JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'public' AND p.proname = 'app_platform_claim_flight_import'"
                )
            )
        ).scalar_one()

        with_switch = _in_my_schema(
            definition.replace(
                "FUNCTION public.app_platform_claim_flight_import(",
                f'FUNCTION "{factory.schema}".clon_{mark}_con(',
                1,
            ),
            factory.schema,
        )
        # The clone WITHOUT the switch. The body is not retyped: the deployed one
        # is edited, so what is measured is the real function minus one line.
        without = with_switch.replace(f"clon_{mark}_con(", f"clon_{mark}_sin(", 1).replace(
            "PERFORM set_config('app.platform', 'on', true);", "", 1
        )
        await session.execute(text(with_switch))
        await session.execute(text(without))
        await session.execute(
            text(f'ALTER FUNCTION "{factory.schema}".clon_{mark}_con() OWNER TO "{role}"')
        )
        await session.execute(
            text(f'ALTER FUNCTION "{factory.schema}".clon_{mark}_sin() OWNER TO "{role}"')
        )
        await session.commit()

    yield mark

    async with factory() as session:
        # The clones go FIRST even though the schema takes them anyway: fixture
        # teardown runs in reverse, so `factory` has not dropped it yet and a role that
        # still owns a function cannot be dropped — measured as
        # `DependentObjectsStillExistError` the first time this file ran against a
        # private schema.
        await session.execute(text(f'DROP FUNCTION IF EXISTS "{factory.schema}".clon_{mark}_con()'))
        await session.execute(text(f'DROP FUNCTION IF EXISTS "{factory.schema}".clon_{mark}_sin()'))
        await session.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        await session.commit()


@pytest.fixture
async def ordinary_owner_of_the_dedupe(factory):
    """The same probe for 0106's dedupe definer, and its answer is DIFFERENT.

    The claim's clone comes back with zero ROWS and no error, which is the trap
    this whole file is built around. The dedupe's clone cannot: its lookup joins
    the job to itself, so with the switch off it finds nothing to compare, reports
    `matched = false` and — this is the half worth measuring — its `UPDATE` writes
    nothing either. So a dedupe with no switch does not lie about a duplicate, it
    just stops recognising any, which means **every record would be read twice for
    ever, in silence, with DJI paid twice**.

    Same discipline as the claim's: two clones taken from `pg_get_functiondef()`
    and never a body retyped here, owned by a `NOSUPERUSER NOBYPASSRLS` role,
    because the local owner is a superuser and would pass with the bug in front of
    it (0021, 0039, 0048).
    """
    mark = uuid.uuid4().hex[:8]
    role = f"dedupe_probe_{mark}"
    async with factory() as session:
        owner = (await session.execute(text("SELECT current_user"))).scalar_one()
        await session.execute(
            text(
                f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{PROBE_PASSWORD}' "
                "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE INHERIT"
            )
        )
        await session.execute(text(f'GRANT "{owner}" TO "{role}"'))
        definition = (
            await session.execute(
                text(
                    "SELECT pg_get_functiondef(p.oid) FROM pg_proc p "
                    "JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'public' "
                    "AND p.proname = 'app_platform_dedupe_flight_import'"
                )
            )
        ).scalar_one()
        with_switch = _in_my_schema(
            definition.replace(
                "FUNCTION public.app_platform_dedupe_flight_import(",
                f'FUNCTION "{factory.schema}".dedupe_{mark}_con(',
                1,
            ),
            factory.schema,
        )
        without = with_switch.replace(f"dedupe_{mark}_con(", f"dedupe_{mark}_sin(", 1).replace(
            "PERFORM set_config('app.platform', 'on', true);", "", 1
        )
        await session.execute(text(with_switch))
        await session.execute(text(without))
        await session.execute(
            text(f'ALTER FUNCTION "{factory.schema}".dedupe_{mark}_con(uuid) OWNER TO "{role}"')
        )
        await session.execute(
            text(f'ALTER FUNCTION "{factory.schema}".dedupe_{mark}_sin(uuid) OWNER TO "{role}"')
        )
        await session.commit()

    yield mark

    async with factory() as session:
        await session.execute(
            text(f'DROP FUNCTION IF EXISTS "{factory.schema}".dedupe_{mark}_con(uuid)')
        )
        await session.execute(
            text(f'DROP FUNCTION IF EXISTS "{factory.schema}".dedupe_{mark}_sin(uuid)')
        )
        await session.execute(text(f'DROP ROLE IF EXISTS "{role}"'))
        await session.commit()


async def test_without_the_switch_the_dedupe_recognises_NOTHING(
    factory, ordinary_owner_of_the_dedupe, a_local_store, tmp_path, monkeypatch
):
    """The fifteenth bite of the `FORCE` trap, and here it costs MONEY.

    Two jobs of one tenant with the same digest, the first already `done`. The
    deployed definer recognises the second; the clone with one line removed does
    not — and the job it should have closed is left exactly as it was, so it would
    go on to be read again and DJI would be paid a second time for a record we
    already have.
    """
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    monkeypatch.setenv("DJI_API_KEY", "fine")
    get_settings.cache_clear()

    mark = ordinary_owner_of_the_dedupe
    tenant = await _a_tenant(factory)
    await _a_job(factory, tenant, key=await _seed_upload(a_local_store, tenant), sha=SEED_SHA256)
    await dji_import.import_dji_logs(factory)
    second = await _a_job(
        factory, tenant, key=await _seed_upload(a_local_store, tenant), sha=SEED_SHA256
    )

    async with factory() as session:
        blind = (
            await session.execute(text(f"SELECT matched FROM dedupe_{mark}_sin(:j)"), {"j": second})
        ).scalar_one()
        await session.commit()
    assert blind is False, (
        "the clone WITHOUT the switch recognised the duplicate: this probe has "
        "stopped measuring the FORCE trap and proves nothing about the real one"
    )
    # And it wrote nothing, which is what makes the failure silent AND expensive.
    assert (await _job_row(factory, second))["status"] == "queued"

    async with factory() as session:
        seeing = (
            await session.execute(text(f"SELECT matched FROM dedupe_{mark}_con(:j)"), {"j": second})
        ).scalar_one()
        await session.commit()
    assert seeing is True
    assert (await _job_row(factory, second))["status"] == "duplicate"


async def test_without_the_switch_the_queue_looks_empty(factory, ordinary_owner):
    """The failure this job is built around: no error, no row, green for ever."""
    tenant = await _a_tenant(factory)
    await _a_job(factory, tenant, key=f"{tenant}/flight-log/x.txt")

    async with factory() as session:
        without = (
            await session.execute(text(f"SELECT count(*) FROM clon_{ordinary_owner}_sin()"))
        ).scalar_one()
        with_switch = (
            await session.execute(text(f"SELECT count(*) FROM clon_{ordinary_owner}_con()"))
        ).scalar_one()
        await session.commit()

    assert without == 0, (
        "the clone without the switch found a row, so this probe cannot go red and "
        "proves nothing about the deployed function"
    )
    assert with_switch == 1


async def test_claiming_marks_it_running_and_nobody_claims_it_twice(factory):
    """**It drains rather than assuming an empty queue**, and that is not a
    detail: this database is shared with the other lanes of the wave and with
    whatever a previous run left behind, so a test that expects its own row
    FIRST passes on a clean laptop and fails on a used one — which is the least
    useful moment for a test to fail."""
    tenant = await _a_tenant(factory)
    job_id = await _a_job(factory, tenant, key=f"{tenant}/flight-log/y.txt")

    claimed = []
    for _ in range(50):
        row = await dji_import._claim(factory)
        if row is None:
            break
        claimed.append(row)
        if str(row["id"]) == job_id:
            break

    ours = [row for row in claimed if str(row["id"]) == job_id]
    assert len(ours) == 1, "the row this test seeded was never claimed"
    assert ours[0]["status"] == "running"

    # A second pass must not take the same record: that would be two subprocesses
    # and two keychain requests for one flight.
    for _ in range(50):
        row = await dji_import._claim(factory)
        if row is None:
            break
        assert str(row["id"]) != job_id, "the same record was claimed twice"


# ---------------------------------------------------------------------------
# 2 · The queue, driven with a fake `dji-log`
# ---------------------------------------------------------------------------


def _frames(count: int = 40) -> dict:
    """The shape `dji-log` writes, small enough to keep the fixture readable."""
    frames = []
    for index in range(count):
        seconds = index / 10
        frames.append(
            {
                "custom": {"dateTime": f"2026-05-31T15:48:{13 + seconds:06.3f}Z"},
                "osd": {
                    "flyTime": seconds,
                    "latitude": 43.4623 + index * 1e-5,
                    "longitude": -3.8099,
                    "height": float(index),
                    "altitude": float(index) + 12.0,
                    "xSpeed": 3.0,
                    "ySpeed": 0.0,
                    "zSpeed": 0.0,
                    "pitch": 0.0,
                    "roll": 0.0,
                    "yaw": 0.0,
                    "flycState": "Hover",
                    "goHomeStatus": "Standby",
                    "gpsNum": 12,
                },
                "gimbal": {"pitch": -30.0, "roll": 0.0, "yaw": 0.0},
                "camera": {"isPhoto": index == 5, "isVideo": False},
                "rc": {
                    "uplinkSignal": 90,
                    "downlinkSignal": 90,
                    "aileron": 1024,
                    "elevator": 1024,
                    "throttle": 1024,
                    "rudder": 1024,
                },
                "battery": {
                    "chargeLevel": 90,
                    "voltage": 7.9,
                    "cellNum": 2,
                    "cellVoltages": [3.95, 3.94],
                    "temperature": 24.0,
                },
                "home": {"latitude": 43.4623, "longitude": -3.8099, "altitude": 12.0},
                "recover": {
                    "appVersion": "1.13.7",
                    "aircraftName": "Mini 3 Pro",
                    "aircraftSn": "1ZNBJ7T00A00XX",
                    "cameraSn": "3P4KJ2M0012345",
                    "rcSn": "5AMBK3900ABCDE",
                    "batterySn": "0X8ZK6600FGHIJ",
                },
                "app": {"tip": "", "warn": ""},
            }
        )
    return {
        "version": 14,
        "details": {
            "photoNum": 1,
            "videoTime": 0,
            "aircraftName": "Mini 3 Pro",
            "latitude": 43.4623,
            "longitude": -3.8099,
            "momentPicLatitude": [43.4623, 0.0, 0.0, 0.0],
            "momentPicLongitude": [-3.8099, 0.0, 0.0, 0.0],
        },
        "frames": frames,
    }


def _fake_cli(tmp_path: Path, *, fail_with: str = "") -> Path:
    """A `dji-log` that writes what the real one writes and asks nobody anything.

    It has to honour `--output`, `--raw` and `--images`, because those three flags
    are the whole of the contract this product depends on. A double that ignored
    them would prove that the job runs, not that it reads what the CLI produces.
    """
    frames = json.dumps(_frames())
    raw = json.dumps(
        {
            "version": 14,
            "details": {},
            "records": [
                {"type": "Firmware", "content": {"senderType": "MC", "version": "01.00.0600"}},
                *[{"type": "OSD", "content": {}} for _ in range(40)],
            ],
        }
    )
    script = tmp_path / "dji-log"
    if fail_with:
        script.write_text(f'#!/bin/sh\necho "{fail_with}" >&2\nexit 101\n')
    else:
        frames_file = tmp_path / "frames-fixture.json"
        raw_file = tmp_path / "raw-fixture.json"
        frames_file.write_text(frames)
        raw_file.write_text(raw)
        script.write_text(
            "#!/bin/sh\n"
            "out=''\nraw=0\nimages=''\n"
            "while [ $# -gt 0 ]; do\n"
            '  case "$1" in\n'
            '    --output) out="$2"; shift 2;;\n'
            '    --images) images="$2"; shift 2;;\n'
            "    --raw) raw=1; shift;;\n"
            "    --api-key) shift 2;;\n"
            "    *) shift;;\n"
            "  esac\n"
            "done\n"
            f'if [ "$raw" = "1" ]; then cp "{raw_file}" "$out"; '
            f'else cp "{frames_file}" "$out"; fi\n'
            'if [ -n "$images" ]; then\n'
            '  printf "\\377\\330\\377\\340jpeg" > "$(printf "%s" "$images" | sed "s/%d/1/")"\n'
            "fi\n"
        )
    script.chmod(script.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return script


@pytest.fixture
def a_local_store(tmp_path, monkeypatch):
    """The documents store, on disk. The job downloads the `.txt` from it and
    puts the photos back into it, so a double would hide the half that matters:
    the upload being DELETED whatever happens."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("STORAGE_LOCAL_DIR", str(tmp_path / "store"))
    get_settings.cache_clear()
    yield tmp_path / "store"
    get_settings.cache_clear()


#: The sha256 of what `_seed_upload` writes. Every seeded record is the same
#: bytes, so this is the digest of all of them — which is what makes the dedupe
#: tests use a REAL hash instead of a made-up one: a job whose stored digest does
#: not match the file logs `dji_import_sha256_distinto`, and a test that produces
#: a warning on its happy path is a test that teaches people to ignore it.
SEED_SHA256 = hashlib.sha256(
    bytes([0x64, 0, 0, 0, 0, 0, 0, 0, 0x0C, 0, 14, 0]) + b"\x00" * 4096
).hexdigest()


async def _seed_upload(store_dir: Path, tenant: str) -> str:
    """A DJI record in the bucket: a v14 prefix and padding.

    Its BODY is not a real record — the fake CLI never parses it — but its
    PREFIX is, because `read_format_version` reads it for real and a version
    that is not 14 would take a different branch.
    """
    key = f"{tenant}/flight-log/{uuid.uuid4()}.txt"
    path = store_dir / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes([0x64, 0, 0, 0, 0, 0, 0, 0, 0x0C, 0, 14, 0]) + b"\x00" * 4096)
    return key


async def test_it_proposes_and_creates_no_flight(factory, a_local_store, tmp_path, monkeypatch):
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    monkeypatch.setenv("DJI_API_KEY", "not-a-real-key")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    key = await _seed_upload(a_local_store, tenant)
    job_id = await _a_job(factory, tenant, key=key)

    before = await _count_flights(factory, tenant)
    result = await dji_import.import_dji_logs(factory)
    assert result["hechos"] == 1, result

    row = await _job_row(factory, job_id)
    assert row["status"] == "done"
    assert row["error_code"] is None
    assert row["proposal"]["source"] == "DJI"
    assert row["proposal"]["aircraft_sn"] == "1ZNBJ7T00A00XX"
    # The raw half arrived, so the two things only it carries are there.
    assert row["proposal"]["firmware"] == "01.00.0600"
    assert row["telemetry"] and decode_replay(row["telemetry"])["point_count"] == 40

    # **It proposes; it does not create** — ADR-026's first consequence.
    assert await _count_flights(factory, tenant) == before

    # And the upload is gone from the bucket, with the column saying so.
    assert not (a_local_store / key).exists()
    assert row["object_key"] is None

    # The photo went up and its metadata came back with a key that is NOT the
    # ephemeral class: a thumbnail is kept, the record is not.
    assert len(row["photos"]) == 1
    assert "/flight-photo/" in row["photos"][0]["storage_key"]
    assert (a_local_store / row["photos"][0]["storage_key"]).exists()


async def _count_flights(factory, tenant: str) -> int:
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        return (
            await session.execute(
                text("SELECT count(*) FROM flights WHERE tenant_id = :t"), {"t": tenant}
            )
        ).scalar_one()


async def test_dji_not_answering_is_a_KEY_and_never_a_traceback(
    factory, a_local_store, tmp_path, monkeypatch
):
    """The one that decides the design: DJI may revoke the key at any time."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv(
        "DJI_LOG_BINARY",
        str(_fake_cli(tmp_path, fail_with="Unable to fetch keychain: Invalid Api Key")),
    )
    monkeypatch.setenv("DJI_API_KEY", "revoked")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    key = await _seed_upload(a_local_store, tenant)
    job_id = await _a_job(factory, tenant, key=key)

    result = await dji_import.import_dji_logs(factory)
    assert result["fallidos"] == 1

    row = await _job_row(factory, job_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "dji.unavailable"
    assert row["proposal"] is None
    # The upload is deleted even when nothing could be read: ADR-026 does not
    # have an exception for the unhappy path.
    assert not (a_local_store / key).exists()


async def test_a_format_we_cannot_read_is_told_apart_from_an_outage(
    factory, a_local_store, tmp_path, monkeypatch
):
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path, fail_with="Unable to parse file")))
    monkeypatch.setenv("DJI_API_KEY", "fine")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    job_id = await _a_job(factory, tenant, key=await _seed_upload(a_local_store, tenant))

    await dji_import.import_dji_logs(factory)
    row = await _job_row(factory, job_id)
    assert row["error_code"] == "dji.unsupported_version"


# ---------------------------------------------------------------------------
# 2bis · OUR storage is not DJI's problem (wave 56, from the stg job of 09-08)
# ---------------------------------------------------------------------------
#
# A real job in staging reached `failed` with `dji.unreadable_output` because this
# worker had no read permission on the bucket the API parks the `.txt` in — a 403
# from GCS. The degradation worked and the KEY lied twice: it says we decrypted
# something, about a file nothing had downloaded, and it puts DJI's name on a
# permission of ours. These two tests are the pair that tells the conditions
# apart, which is the whole of the fix.


async def test_a_bucket_that_refuses_is_OURS_and_not_DJI(
    factory, a_local_store, tmp_path, monkeypatch
):
    """A download that RAISES answers `dji.storage_unavailable`.

    The store is real and the object is real; what is doubled is the one method
    that reads bytes, because that is the shape a 403 arrives in — a store that
    opens fine and then refuses. Doubling `get_storage` instead would have proved
    something about a missing bucket, which is a different condition with the same
    key and would not have caught the staging bug: there the store opened.
    """
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    monkeypatch.setenv("DJI_API_KEY", "fine")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    key = await _seed_upload(a_local_store, tenant)
    job_id = await _a_job(factory, tenant, key=key)

    real = dji_import.get_storage

    def refusing(*args, **kwargs):
        store = real(*args, **kwargs)

        async def forbidden(_key):
            raise PermissionError("403 GET https://storage.googleapis.com/…")

        store.get = forbidden
        return store

    monkeypatch.setattr(dji_import, "get_storage", refusing)

    hits_before = await _keychain_hits(factory)
    result = await dji_import.import_dji_logs(factory)
    assert result["fallidos"] == 1, result

    row = await _job_row(factory, job_id)
    assert row["status"] == "failed"
    assert row["error_code"] == "dji.storage_unavailable", (
        "a 403 on our own bucket is being reported as «we decrypted your record "
        "and could not read it», which is the staging bug of 2026-09-08"
    )
    # **And it did not spend DJI's minute.** The slot is booked when the CLI is
    # about to run, so a download that failed never reached the counter — the other
    # half of the same lie: a bucket having a bad minute must not throttle the
    # imports that would have worked.
    assert await _keychain_hits(factory) == hits_before, (
        "a failed download consumed a keychain slot: the brake is being booked "
        "before the bytes are in hand"
    )


async def test_output_we_cannot_read_is_STILL_dji_unreadable_output(
    factory, a_local_store, tmp_path, monkeypatch
):
    """The other side of the pair, so the new key cannot swallow the old one.

    The CLI ran, DJI answered, and what came back does not parse. That is neither
    the bucket's nor the file's: it is ours, one door further along, and it keeps
    the key it always had.
    """
    from aerset_worker.settings import get_settings

    cli = tmp_path / "dji-log"
    cli.write_text(
        "#!/bin/sh\n"
        "out=''\n"
        'while [ $# -gt 0 ]; do case "$1" in --output) out="$2"; shift 2;; '
        "*) shift;; esac; done\n"
        'printf "not json at all" > "$out"\n'
    )
    cli.chmod(cli.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("DJI_LOG_BINARY", str(cli))
    monkeypatch.setenv("DJI_API_KEY", "fine")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    job_id = await _a_job(factory, tenant, key=await _seed_upload(a_local_store, tenant))

    hits_before = await _keychain_hits(factory)
    await dji_import.import_dji_logs(factory)

    row = await _job_row(factory, job_id)
    assert row["error_code"] == "dji.unreadable_output"
    # This one DID reach DJI, so it does spend the two slots. The pair of numbers
    # is what makes the two conditions distinguishable from the outside.
    assert await _keychain_hits(factory) == hits_before + 2


async def test_a_ghost_in_the_bucket_is_ours_too(factory, a_local_store, tmp_path, monkeypatch):
    """A row promising a file the bucket does not have. Same key, and the sentence
    is the only true and useful thing left to say: the record on the pilot's card
    is untouched, so upload it again."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    job_id = await _a_job(factory, tenant, key=f"{tenant}/flight-log/never-written.txt")

    await dji_import.import_dji_logs(factory)
    row = await _job_row(factory, job_id)
    assert row["error_code"] == "dji.storage_unavailable"


async def _keychain_hits(factory) -> int:
    """What the brake has counted this minute. `rate_limit` carries no RLS (0036),
    so this needs no switch and no definer."""
    async with factory() as session:
        return (
            await session.execute(
                # The column is `count` and NOT `hits`: `hits` is what
                # `app_rate_hit_window` RETURNS, and reading the table by the
                # function's output name is an `UndefinedColumnError` — which is
                # loud, and is how this line got written correctly.
                text(
                    "SELECT coalesce(sum(count), 0) FROM rate_limit "
                    "WHERE bucket LIKE 'dji:keychain%'"
                )
            )
        ).scalar_one()


# ---------------------------------------------------------------------------
# 2ter · A record read twice is not paid for twice (migration 0106)
# ---------------------------------------------------------------------------


async def test_the_same_record_twice_never_reaches_DJI_again(
    factory, a_local_store, tmp_path, monkeypatch
):
    """The whole point of `log_sha256`, which had been stored and read by nobody.

    The second job ends `duplicate` — NOT a second `done` reusing the first
    result — and the two numbers that prove it cost nothing are the keychain
    counter and the CLI's own invocation count.
    """
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    monkeypatch.setenv("DJI_API_KEY", "fine")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    digest = SEED_SHA256
    first = await _a_job(factory, tenant, key=await _seed_upload(a_local_store, tenant), sha=digest)
    await dji_import.import_dji_logs(factory)
    assert (await _job_row(factory, first))["status"] == "done"

    hits_before = await _keychain_hits(factory)
    second_key = await _seed_upload(a_local_store, tenant)
    second = await _a_job(factory, tenant, key=second_key, sha=digest)
    result = await dji_import.import_dji_logs(factory)

    assert result["duplicados"] == 1, result
    # Neither `done` nor `failed`: a duplicate is its own answer, because folding
    # it into either would make one of the two numbers in `job_runs.detail` lie
    # about how much work DJI did for us.
    assert result["hechos"] == 0 and result["fallidos"] == 0, result

    row = await _job_row(factory, second)
    assert row["status"] == "duplicate"
    assert row["duplicate_of"] == uuid.UUID(first)
    # It points at the PROPOSAL and not at a flight, because the first job was
    # never confirmed — the `CHECK` of 0106 requires one of the two.
    assert row["flight_id"] is None
    # And it holds no second copy of anybody's position.
    assert row["proposal"] is None and row["telemetry"] is None
    # DJI was asked NOTHING, which is the whole point.
    assert await _keychain_hits(factory) == hits_before, (
        "the duplicate spent keychain slots: the dedupe is running after the brake"
    )
    # The `.txt` is deleted all the same: ADR-026 has no exception for this path.
    assert not (a_local_store / second_key).exists()


async def test_a_duplicate_of_a_CONFIRMED_import_points_at_the_flight(
    factory, a_local_store, tmp_path, monkeypatch
):
    """The branch that makes the state actionable: the earlier job became a flight,
    so the screen can offer the logbook entry instead of a dead end.

    The confirm is done with `app_confirm_flight_import` — the definer, the only
    door the application role has — rather than with an `UPDATE`, because that is
    what writes `flight_id` in production and a hand-written update would prove
    something about a path nothing takes.
    """
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    monkeypatch.setenv("DJI_API_KEY", "fine")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    digest = SEED_SHA256
    first = await _a_job(factory, tenant, key=await _seed_upload(a_local_store, tenant), sha=digest)
    await dji_import.import_dji_logs(factory)

    flight_id = await _a_flight(factory, tenant)
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        moved = (
            await session.execute(
                text("SELECT app_confirm_flight_import(:j, :f)"), {"j": first, "f": flight_id}
            )
        ).scalar_one()
        await session.commit()
    assert moved == 1

    second = await _a_job(
        factory, tenant, key=await _seed_upload(a_local_store, tenant), sha=digest
    )
    await dji_import.import_dji_logs(factory)

    row = await _job_row(factory, second)
    assert row["status"] == "duplicate"
    assert row["flight_id"] == uuid.UUID(flight_id), (
        "a repeat of a record that already became a flight does not name it: the "
        "pilot is told «already uploaded» with nothing to open"
    )


async def test_the_same_record_in_ANOTHER_studio_is_not_a_duplicate(
    factory, a_local_store, tmp_path, monkeypatch
):
    """Two studios can fly the same aircraft and hold the same file — a shared
    drone, a pilot who works for both — and one studio's reading is not the
    other's proposal. The dedupe is keyed on the PAIR and this is what says so."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    monkeypatch.setenv("DJI_API_KEY", "fine")
    get_settings.cache_clear()

    digest = SEED_SHA256
    mine, theirs = await _a_tenant(factory), await _a_tenant(factory)
    await _a_job(factory, mine, key=await _seed_upload(a_local_store, mine), sha=digest)
    hers = await _a_job(factory, theirs, key=await _seed_upload(a_local_store, theirs), sha=digest)

    result = await dji_import.import_dji_logs(factory)
    assert result["hechos"] == 2, result
    assert result["duplicados"] == 0
    assert (await _job_row(factory, hers))["status"] == "done"


async def _a_flight(factory, tenant: str) -> str:
    """A flight of that studio, so a confirm has somewhere to point."""
    equipment_id, flight_id = uuid.uuid4(), uuid.uuid4()
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        await session.execute(
            text(
                "INSERT INTO equipment "
                "(id, tenant_id, category, brand, model, serial, weight_g, status) "
                "VALUES (:id, :t, 'DRONE_STAB', 'DJI', 'Mini 3 Pro', :serial, 249, 'OPERATIONAL')"
            ),
            {"id": equipment_id, "t": tenant, "serial": f"SN-{uuid.uuid4().hex[:6]}"},
        )
        await session.execute(
            text(
                "INSERT INTO flights (id, tenant_id, equipment_id, flown_on, duration_min) "
                "VALUES (:id, :t, :e, DATE '2026-05-14', 6)"
            ),
            {"id": flight_id, "t": tenant, "e": equipment_id},
        )
        await session.commit()
    return str(flight_id)


# ---------------------------------------------------------------------------
# 2quater · The DOORBELL, and the bell the pilot reads
# ---------------------------------------------------------------------------


async def test_a_NOTIFY_wakes_the_listener_and_the_record_is_read(
    factory, a_local_store, tmp_path, monkeypatch
):
    """The end of «una locura de UX»: an import that starts when the file lands.

    It drives the REAL listener against the real database, and the `NOTIFY` is sent
    the way the API sends it — `pg_notify` inside the transaction that writes the
    row, so it is delivered if and only if the INSERT commits.

    What is asserted is not a latency: this bench cannot promise a number on
    somebody else's machine. It is that the pass ran WITHOUT anything scheduled,
    which is the property, and it is asserted with a timeout that is two orders of
    magnitude above the 0,012-0,015 s measured on 2026-09-09.
    """
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    monkeypatch.setenv("DJI_API_KEY", "fine")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    key = await _seed_upload(a_local_store, tenant)

    ready = asyncio.Event()
    listener = asyncio.create_task(
        dji_import.listen_for_imports(factory, dji_import.import_dji_logs, ready=ready)
    )
    try:
        await asyncio.wait_for(ready.wait(), timeout=10)
        # The listener's own first pass, which is deliberate (a row written while
        # the worker was restarting has its notification already discarded) and
        # would otherwise be mistaken for the doorbell.
        await asyncio.sleep(0.3)

        job_id = await _ring_the_doorbell(factory, tenant, key)
        for _ in range(300):
            row = await _job_row(factory, job_id)
            if row["status"] == "done":
                break
            await asyncio.sleep(0.02)
        assert row["status"] == "done", (
            f"the doorbell did not start the reading (job left {row['status']!r}): "
            "nothing is scheduled in this test, so the sweep cannot have saved it"
        )
    finally:
        listener.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await listener


async def _ring_the_doorbell(factory, tenant: str, key: str) -> str:
    """Write the row and ring, in ONE transaction, the way the API does.

    The `pg_notify` goes before the commit on purpose: that is the property the
    whole mechanism rests on, and a notification sent after the commit would be
    testing something the product does not do.
    """
    from aerset_domain.djilog import NOTIFY_CHANNEL

    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        job_id = (
            await session.execute(
                text(
                    "INSERT INTO flight_import_jobs "
                    "(tenant_id, object_key, original_filename, consented_at) "
                    "VALUES (:t, :k, 'DJIFlightRecord.txt', now()) RETURNING id"
                ),
                {"t": tenant, "k": key},
            )
        ).scalar_one()
        await session.execute(text("SELECT pg_notify(:c, '')"), {"c": NOTIFY_CHANNEL})
        await session.commit()
    return str(job_id)


async def test_the_pilot_gets_a_bell_in_THEIR_language(
    factory, a_local_store, tmp_path, monkeypatch
):
    """The one notice in the product written in a PERSON's language and not at the
    default locale, because `flight_import_jobs.user_id` says who uploaded.

    Two people, two languages, one studio — which is the only way this can fail:
    with one account the person's language and the default are the same line.
    """
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    monkeypatch.setenv("DJI_API_KEY", "fine")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    english = await _a_person(factory, language="en")
    spanish = await _a_person(factory, language="es")
    for person in (english, spanish):
        await _a_job(factory, tenant, key=await _seed_upload(a_local_store, tenant), user_id=person)

    await dji_import.import_dji_logs(factory)

    bells = await _bells(factory, tenant)
    assert len(bells) == 2, bells
    titles = {b["title"] for b in bells}
    assert titles == {"Flight record read", "Registro de vuelo leído"}, titles
    for bell in bells:
        assert bell["kind"] == "FLIGHT_IMPORT"
        assert bell["severity"] == "INFO"
        assert "DJIFlightRecord.txt" in bell["body"]
        assert bell["href"].startswith("/studio/vuelos/importar?job=")


async def test_a_failure_rings_the_bell_with_the_REFUSAL_as_its_body(
    factory, a_local_store, tmp_path, monkeypatch
):
    """The body of a failed import is the refusal itself, which is why
    `FlightImportMessages` has a title for it and no body: a second wording would
    be a paraphrase of the sentence the screen already shows, and the one on the
    bell would be the one nobody updates."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv(
        "DJI_LOG_BINARY",
        str(_fake_cli(tmp_path, fail_with="Unable to fetch keychain: Invalid Api Key")),
    )
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    await _a_job(
        factory,
        tenant,
        key=await _seed_upload(a_local_store, tenant),
        user_id=await _a_person(factory, language="en"),
    )
    await dji_import.import_dji_logs(factory)

    from aerset_domain.messages import refusal

    bell = (await _bells(factory, tenant))[0]
    assert bell["severity"] == "WARN"
    assert bell["title"] == "We could not read the flight record"
    assert bell["body"] == refusal("dji.unavailable", "en")


async def test_the_bell_is_written_ONCE_per_import(factory, a_local_store, tmp_path, monkeypatch):
    """`ON CONFLICT DO NOTHING` on `dji-import:{job}`, so a pass that somehow
    closed a job twice leaves one line and not two. The dedupe key is the JOB and
    not the status, deliberately: one notice per import."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", str(_fake_cli(tmp_path)))
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    person = await _a_person(factory, language="es")
    key = await _seed_upload(a_local_store, tenant)
    job_id = await _a_job(factory, tenant, key=key, user_id=person)
    await dji_import.import_dji_logs(factory)

    row = await _job_row(factory, job_id)
    # Ring it again by hand with the same row, which is what a retried pass does.
    await dji_import._notify_the_pilot(factory, row, status="done")
    assert len(await _bells(factory, tenant)) == 1


async def _a_person(factory, *, language: str) -> str:
    """An account, REMEMBERED — which it was NOT until wave 80.

    `factory.studio` was already used by `_a_tenant` and this helper was the one that
    got left out, so the `"user"` row it writes lives in `public` (the private schema
    this file owns holds the QUEUE, not Better Auth's tables) and nothing removed it:
    **555 orphan `p-…` accounts** in the local database on 2026-09-12, all with
    `@example.test` addresses. `DELETE FROM "user"` is also what removes their
    `user_notifications`, so the bell this test rings went with them.
    """
    user = factory.account(f"p-{uuid.uuid4().hex[:10]}")
    async with factory() as session:
        await session.execute(
            text(
                'INSERT INTO "user"(id, name, email, "preferredLanguage") VALUES (:u, :u, :e, :l)'
            ),
            {"u": user, "e": f"{user}@example.test", "l": language},
        )
        await session.commit()
    return user


async def _bells(factory, tenant: str) -> list:
    """The studio's bell, read as the TENANT: `notifications` has no platform
    policy at all (0099), so the switch opens nothing there — which is also why
    the job writes it by setting `app.tenant_id` instead."""
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        rows = await session.execute(
            text(
                "SELECT kind, severity, title, body, href, dedupe_key FROM notifications "
                "WHERE tenant_id = :t ORDER BY dedupe_key"
            ),
            {"t": tenant},
        )
        return [dict(r) for r in rows.mappings()]


async def test_a_proposal_nobody_confirmed_is_swept(factory, monkeypatch):
    """The price of holding DJI's work: telemetry of a flight that never was."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_IMPORT_RETENTION_DAYS", "14")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    job_id = await _a_job(factory, tenant, key=f"{tenant}/flight-log/old.txt")
    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        await session.execute(
            text(
                "UPDATE flight_import_jobs SET created_at = now() - interval '20 days' "
                "WHERE id = :i"
            ),
            {"i": job_id},
        )
        await session.commit()

    await dji_import._purge(factory, get_settings())

    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        alive = (
            await session.execute(
                text("SELECT count(*) FROM flight_import_jobs WHERE id = :i"), {"i": job_id}
            )
        ).scalar_one()
    assert alive == 0


async def test_a_fresh_proposal_is_NOT_swept(factory, monkeypatch):
    """The other direction, without which the test above passes vacuously."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_IMPORT_RETENTION_DAYS", "14")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    job_id = await _a_job(factory, tenant, key=f"{tenant}/flight-log/new.txt")
    await dji_import._purge(factory, get_settings())

    async with factory() as session:
        await session.execute(text("SELECT set_config('app.platform','on',true)"))
        alive = (
            await session.execute(
                text("SELECT count(*) FROM flight_import_jobs WHERE id = :i"), {"i": job_id}
            )
        ).scalar_one()
    assert alive == 1


async def test_no_binary_leaves_the_queue_alone(factory, monkeypatch):
    """An image built without the CLI is OUR problem, and blaming DJI for it
    would fail every queued record with a sentence that sends people to wait."""
    from aerset_worker.settings import get_settings

    monkeypatch.setenv("DJI_LOG_BINARY", "/nonexistent/dji-log")
    get_settings.cache_clear()

    tenant = await _a_tenant(factory)
    job_id = await _a_job(factory, tenant, key=f"{tenant}/flight-log/z.txt")

    result = await dji_import.import_dji_logs(factory)
    assert result["sin_binario"] == 1

    row = await _job_row(factory, job_id)
    assert row["status"] == "queued"
    assert row["error_code"] is None


# ---------------------------------------------------------------------------
# 3 · The classification, which is textual and therefore fragile
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "stderr",
    [
        "Unable to fetch keychain: Invalid Api Key",
        "Unable to fetch keychain: Request request status error: 401",
        "Unable to fetch keychain: Network connection error",
        "Unable to fetch keychain: DJI Api error: quota exceeded",
    ],
)
def test_every_way_dji_says_no_is_an_outage(stderr: str) -> None:
    assert is_a_dji_outage(stderr)
    assert not is_an_unsupported_format(stderr)


@pytest.mark.parametrize(
    "stderr", ["Unable to parse file", "Unable to parse records", "Keychain is required"]
)
def test_every_way_the_format_says_no_is_a_format(stderr: str) -> None:
    assert is_an_unsupported_format(stderr)
    assert not is_a_dji_outage(stderr)


def test_an_unrecognised_failure_is_neither() -> None:
    """Ours, and it says so. Blaming either of the other two would send somebody
    to fix something that is not broken."""
    assert not is_a_dji_outage("Unable to write data")
    assert not is_an_unsupported_format("Unable to write data")


def test_the_version_is_read_from_the_unencrypted_prefix() -> None:
    assert read_format_version(bytes([0x64, 0, 0, 0, 0, 0, 0, 0, 0x0C, 0, 14, 0])) == 14
    assert read_format_version(b"short") is None


# ---------------------------------------------------------------------------
# 4 · The owner's real records. Skipped, never silently passed.
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not REAL_LOGS.is_dir(), reason="no hay registros reales en el escritorio")
async def test_the_owners_real_records(tmp_path) -> None:
    """Decrypt three real records and measure what they produce.

    This is the only test that talks to DJI, so it needs the credential AND the
    binary AND the network. It SKIPS when any of the three is missing — a test
    that quietly passed here would be claiming a measurement nobody took.

    What it is for is the number: the blob's size for three different flights,
    which is the figure the decision to keep dense telemetry in the CNPG rests
    on (issue #243).
    """
    key = _owner_key()
    if not key:
        pytest.skip("DRONELOG_DJI_API_KEY no está en el .env de la raíz")
    if not binary_is_available(os.environ.get("DJI_LOG_BINARY", "dji-log")):
        pytest.skip("`dji-log` no está instalado en esta máquina")

    from aerset_domain.djilog import parse_dji_log

    records = sorted(REAL_LOGS.glob("*.txt"))[:3]
    assert records, "la carpeta existe y está vacía"

    for record in records:
        work = tmp_path / record.stem
        work.mkdir()
        output = await run_dji_log(
            record,
            api_key=key,
            version=read_format_version(record.read_bytes()[:12]),
            binary=os.environ.get("DJI_LOG_BINARY", "dji-log"),
            workdir=work,
        )
        parse = parse_dji_log(output.frames, output.raw, output.photos)
        print(
            f"\n{record.name}: {parse.point_count} puntos · "
            f"blob {len(parse.telemetry):,} B · "
            f"piloto {len(parse.pilot) if parse.pilot else 0:,} B · "
            f"{len(parse.events)} sucesos · {len(parse.photos)} fotos"
        )
        assert parse.point_count > 0
        # The whole reason the blob is stored in the database it already has.
        assert len(parse.telemetry) < 1_000_000


def _owner_key() -> str:
    """The credential, read from the repository's own `.env` and NEVER printed.

    It is read here rather than taken from the environment because that is where
    the owner keeps it (`DRONELOG_DJI_API_KEY`, the name the compose test bench
    uses). It is returned and used; it is not logged, not asserted on and not
    written anywhere.
    """
    env = Path(__file__).resolve().parents[3] / ".env"
    if not env.exists():
        return ""
    for line in env.read_text().splitlines():
        if line.startswith("DRONELOG_DJI_API_KEY="):
            return line.split("=", 1)[1].strip().strip("\"'")
    return ""
