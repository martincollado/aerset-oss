# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read the DJI records somebody uploaded, and PROPOSE the flights (#242, #243).

The API writes a row in `flight_import_jobs` with the `.txt` in the bucket; this
takes them, decrypts them through `dji-log`, and leaves the proposal on the row
for the pilot to confirm. **It creates no flight**: ADR-026's first consequence —
«it proposes; it does not create» — is untouched, and the row is still written by
a person through the form that already exists.

## Why it is a JOB and not part of the upload

`open-dronelog` takes 6,4 s per flight, and `dji-log` asks DJI for a keychain
before it can read a byte (0,88 s of network measured, and DJI's quota is
documented nowhere). That does not fit inside a request, and putting it there
would mean a third party's bad minute showing up as «the upload failed».

## THE DOORBELL: `NOTIFY`/`LISTEN`, and why not an endpoint on the worker

**Until 2026-09-09 the only thing that started an import was a sweep every five
minutes**, so a pilot who dropped a file waited up to five minutes for the
reading to BEGIN. Nothing was broken and the product was unusable: the whole
feature is somebody standing at a screen after a flight.

Two ways to wake this process were weighed and both were written down before
either was built:

1. **`pg_notify` from the API after the `INSERT`, `LISTEN` here.**
2. **An internal HTTP endpoint on the worker that the API calls.**

**(1), and there are four reasons, one of which is decisive on its own.**

- **It is TRANSACTIONAL, and the endpoint is not.** `NOTIFY` inside the request's
  transaction is delivered if and only if that transaction commits. An HTTP call
  after the `INSERT` is the classic dual write: it can fire before the commit
  (waking a worker that finds nothing and goes back to sleep for a minute) or
  after a rollback (waking it for a row that will never exist). There is no
  ordering an HTTP client can take that fixes both.
- **It couples no processes.** The API already has a connection to this database
  and so does this worker; the doorbell rides on both. The endpoint would need
  the worker's address in the API's configuration, a port opened on a deployment
  that today serves only its ops dashboard on `:8002`, and either a credential to
  check or an unauthenticated write surface inside the cluster — for a call whose
  entire payload is «look at the queue».
- **A worker that is down changes nothing.** A `NOTIFY` with nobody listening is
  discarded by Postgres and the sweep picks the row up. An HTTP call to a pod
  that is restarting is an exception in the middle of an upload, which then has
  to be swallowed — and a call whose failure must be ignored is a call whose
  success proves nothing.
- **`NOTIFY` needs no `GRANT`.** It crosses no permission, which matters on a
  table where the application role deliberately has `INSERT` on six columns and
  nothing else.

What (1) costs, said out loud: **the doorbell is LOSSY by design**. A notification
sent while this process is restarting, or while its listening connection is
dropping, is gone — so the periodic sweep does not disappear, it becomes the
safety net and drops to `QUEUE_SWEEP_S` (60 s, `aerset_domain.djilog`). The
worst case stops being five minutes and becomes one, and the ordinary case is
milliseconds.

**The payload is EMPTY on purpose.** A `NOTIFY` payload is readable by anything
that can `LISTEN` on the channel, and what this one would carry — a job id, a
tenant — is not needed: the listener does not process the row it was told about,
it claims from the queue. A doorbell says «somebody is at the door», not who.

**Measured on 2026-09-09** (this laptop, Postgres 18 on 5433, the real job and
the real listener, a stand-in `dji-log` because the real CLI is not installed
here — see the last section for what that does and does not cover). Three runs of
ten uploads each:

| | |
|---|---|
| upload → `running`, with the doorbell | **0,012-0,015 s** p50 (worst 0,095 s) |
| upload → `running`, with the sweep alone | 0-60 s, mean 30 s (**was 0-300 s**) |
| `running` → `done`, one 4.323-point record | **0,13-0,20 s** median |
| of which parse + encode `replay.v1` | 86 ms wall, **84 ms CPU** — 42% |
| eleven files, one wake-up, first `running` | **0,34 s** |
| eleven files, one wake-up, all eleven `done` | **1,58 s** |

The worst doorbell sample of each run is the FIRST one, and that is the listener
coming up rather than the doorbell: it lands at 0,056-0,095 s and every sample
after it at 0,009-0,024 s.

**Both budgets the errand set are met with room, and they still are with the real
keychain added**: the record above plus two requests at 0,88 s each (measured over
34 real imports, #242) lands at **~2 s** against a 15 s budget, and the 2 s to
`running` is beaten by two orders of magnitude.

The eleven-file line is the LOOP working: `MAX_IMPORTS_PER_RUN` is 8, so that is a
batch of eight and a batch of three inside one wake-up, and all eleven come out
`done` — the three that a pass which stopped at eight would have left to the
sweep.

## THE TRAP THIS JOB IS BUILT AROUND: `FORCE` and the owner role

The four tables of migration 0105 are `FORCE ROW LEVEL SECURITY` and this worker
connects as the OWNER. A plain `SELECT ... FROM flight_import_jobs` here returns
**zero rows with no error**, so the importer would sit green for ever, importing
nothing, with not one red line anywhere — the quietest possible failure for a
queue. Every read and every write below therefore goes through one of the FOUR
`app_platform_*` definers (0105's three plus 0106's dedupe), which turn 0052's
switch on and put it back.

The exception is the NOTIFICATION, and it is not an exception to the rule but an
application of it: `notifications` is a tenant table with no platform policy at
all, so it is written the way `document_expiry` writes it — by setting
`app.tenant_id` to the studio the job belongs to. The switch would not help there
and there is nothing for it to open.

`apps/worker/tests/test_dji_import.py` measures that from both sides, with a
clone of each definer WITHOUT the switch that has to answer nothing.

## The brake is OURS and it DEGRADES

`rate_limits.DJI_KEYCHAIN`: thirty keychain requests a minute, which is the
edge of what was actually measured rather than a round number above it. When it
is reached the pass STOPS and the queued rows stay queued — nobody is looking at
an import in that instant, so postponing it costs nothing, whereas failing it
would leave a `dji.unavailable` blaming DJI for a brake of ours. Same discipline
as `_frenar_al_proveedor` in `routes/geo.py`, opposite decision at the end
because what is on the other side is different: there a person is waiting for a
forecast, here a job is waiting for its next turn.

**The slot is booked when the CLI is about to run and not when the row is
claimed** (2026-09-09). Booking at claim time charged DJI's minute for records
that never reached DJI — a download that 403s, a duplicate recognised by its
hash — which is two lies at once: the counter stops describing what we ask DJI
for, and a bucket having a bad minute starts throttling the imports that would
have worked.

## Two records at a time, and the number comes off the POD

`djilog.MAX_PARALLEL_IMPORTS` is 2, and the number comes off the POD: the
container is limited to `cpu: 1000m`, i.e. one core.

**What this laptop CAN measure is the CPU half, and it is the half that
transfers.** `parse_dji_log` plus `encode_replay` over 4.323 points is **84 ms of
CPU** under one GIL — 42% of the whole record here. On one core that is a floor of
~12 records a second whatever runs in parallel, and no amount of concurrency moves
it.

**What it CANNOT measure is the contention, and the numbers say so out loud.**
Eight records in one pass, two runs:

| in parallel | wall (run 1 / run 2) | per record |
|---|---|---|
| 1 | 1,11 s / 0,96 s | 0,14 / 0,12 s |
| 2 | **0,90 s / 1,76 s** | 0,11 / 0,22 s |
| 3 | 0,90 s / 0,98 s | 0,11 / 0,12 s |
| 4 | 0,84 s / 0,85 s | 0,11 s |

The curve is flat from two onwards and the two runs disagree by a factor of two at
the same setting — because this machine has many cores and the stand-in CLI
decrypts nothing, so what is being timed is subprocess spawn and database round
trips instead of the work. **A table from this bench cannot justify any number**,
and saying that is the point of having measured it.

So the number is argued from the pod and from DJI, and the two agree:

- **Two hides the whole wait and costs nothing that was not already queued.** A
  real record spends 2 x 0,88 s on keychain requests plus whatever the CLI spends
  on 4 MB of AES; overlapping two of those against 84 ms of CPU each is free.
- **Three would overlap CPU with CPU** on a single core, which buys nothing, and it
  would put **six** keychain requests in flight in the same instant against a quota
  DJI documents nowhere — with our own brake at thirty a minute.

**The brake is ours and it is the POD's, not DJI's** — which is why it is a number
here and not a rate limit. The day the worker gets more than one core, or the day
the CLI is installed somewhere that can be held to one, this is the table to
re-measure.

## A record read twice is not paid for twice (0106)

`log_sha256` has been on the row since 0105 and nothing read it. Now the first
thing a claimed job does — before the download, before the CLI, before any slot
is booked — is ask `app_platform_dedupe_flight_import` whether this tenant has
already read this exact file. If it has, the job ends in `duplicate` pointing at
the flight it became or at the proposal still waiting, and DJI is asked nothing.

Why not «copy the first result and answer `done`»: two confirmable proposals for
one record are two `flights` rows, which doubles that aircraft's accumulated
minutes and therefore moves the date of its next service. The full argument is in
migration 0106's header.

## The `.txt` is DELETED, whatever happens

ADR-026: the uploaded file is not stored. The delete is in a `finally`, the row's
`object_key` goes to `NULL` in the same statement that closes the job, and
`storage_sweep` is the second floor rather than the first — `KIND_FLIGHT_LOG` is
an ephemeral class, so a log this job failed to delete is removed within a day
instead of being denounced nightly and never taken away.

## Degradation, and the rule that governs it

**The DJI import is not load-bearing** (issue #242, F0, reading DJI's own
agreement: they may revoke the key «in DJI's sole discretion at any time»). So
nothing here raises past its own row: a failure is a `status = 'failed'` with a
KEY from the catalogue — never a traceback, never a 500, never a screen that
breaks. Litchi and Airdata go on importing and the logbook goes on being typed.

**And the key has to be the TRUE one.** On 2026-09-08 a real job in staging
failed with `dji.unreadable_output` because this worker had no read permission on
the bucket the API parks the `.txt` in — a 403 from GCS. The degradation worked
and the key lied twice: it says we decrypted something (nothing had been
downloaded) and it names DJI (DJI never saw the file). `dji.storage_unavailable`
is that condition, with its own sentence, and it is OURS.

## What this cannot prove locally, written down

The real `dji-log` is **not installed on this laptop** (`which dji-log` finds
nothing), so every number above was measured with the stand-in CLI of the test
suite: a script that writes the JSON the real one writes. What that covers and
what it does not is worth splitting, because the two halves are not equally
trustworthy:

- **Covered, and those numbers are the product's**: the doorbell's latency (a
  `NOTIFY` and a claim, with no CLI in between), the pass that loops, the dedupe,
  the brake, the delete of the `.txt`, the notification, and the CPU of the parse
  and the encode — which is OUR code over the same 4.323 points.
- **NOT covered**: the decryption, i.e. the keychain round trip and whatever the
  CLI spends on 4 MB of AES. That is a third party's, and it is why #242's 0,88 s
  is quoted rather than re-measured, and why the parallelism table above is
  presented as unusable instead of as evidence.

The 35 real records on the owner's desktop are read by
`test_the_owners_real_records`, which skips rather than passing when the binary or
the credential is missing.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import tempfile
import time
from contextlib import suppress
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.djilog import (
    IMPORT_RETENTION_DAYS,
    MAX_BYTES,
    MAX_IMPORTS_PER_RUN,
    MAX_PARALLEL_IMPORTS,
    NOTIFY_CHANNEL,
    DjiParse,
    InvalidDjiLog,
    parse_dji_log,
)
from aerset_domain.language import DEFAULT_LOCALE, resolve
from aerset_domain.messages import flight_import_messages, refusal
from aerset_domain.persistence.storage import (
    KIND_FLIGHT_PHOTO,
    ObjetoAusente,
    build_key,
    get_storage,
)
from aerset_domain.rate_limits import DJI_KEYCHAIN
from aerset_worker.dji import binary_is_available, read_format_version, run_dji_log
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

#: The five doors of migrations 0105 and 0106. Written out rather than composed,
#: so a grep for the function name finds the caller.
_CLAIM = "SELECT * FROM app_platform_claim_flight_import()"
_FINISH = (
    "SELECT app_platform_finish_flight_import("
    ":id, :status, :error_code, CAST(:proposal AS jsonb), CAST(:events AS jsonb), "
    "CAST(:photos AS jsonb), :telemetry, :pilot)"
)
_PURGE = "SELECT borrados, claves FROM app_platform_purge_flight_imports(:days)"
_DEDUPE = "SELECT matched, earlier, flight FROM app_platform_dedupe_flight_import(:id)"

#: The notification's `kind`. There is no `CHECK` on that column (0099), so this
#: literal is the vocabulary — one word, and it is the one a screen filters on.
NOTICE_KIND = "FLIGHT_IMPORT"

#: Where the bell sends whoever clicks it. The job id and not the flight: at
#: `done` there is no flight yet, and at `duplicate` the screen decides between
#: the proposal and the logbook entry from what the status route publishes.
#: **This is a contract with the import screen (wave 56c)** and it is the only
#: place the worker knows a URL.
#: `?job=` and not a path segment: the importer is ONE page (56c) that resumes any
#: job named in the query — there is no `/importar/{id}` route, and a bell that
#: 404s is worse than no bell (found stitching 56a to 56c).
NOTICE_HREF = "/studio/vuelos/importar?job={job_id}"


#: The three ways one record can end, and they are three and not two on purpose.
#: A duplicate neither worked nor failed — nothing was read and nothing went wrong
#: — so folding it into either would make one of the two numbers in
#: `job_runs.detail` lie about how much work DJI actually did for us.
DONE = "done"
FAILED = "failed"
DUPLICATE = "duplicate"


@dataclass(frozen=True)
class _Outcome:
    """What one record did, and whether DJI's minute still has space.

    A small object rather than a `tuple[str, bool]` because `room` means something
    a reader cannot guess at a call site, and this file's whole subject is not
    confusing «it worked» with «carry on».

    `room` is `True` when the CLI was never reached — a duplicate, a download that
    failed — and that is the point of booking the slot inside `_run_one` rather
    than at the claim: a record that never asked DJI for anything cannot have used
    up DJI's minute.
    """

    verdict: str
    room: bool = True


async def import_dji_logs(factory: async_sessionmaker) -> dict[str, Any]:
    """Read what is queued, then sweep what nobody confirmed.

    Returns the counts so `recorded()` writes them into `job_runs.detail` and
    somebody can aggregate them later — `hechos` is the one that says the job did
    work, and a zero there with the brake on is the signal that the queue is being
    postponed rather than drained.

    **It loops while it keeps finding work**, which it did not before 2026-09-09:
    with the doorbell, a pilot who drops eleven files in one request rings once, so
    a pass that stopped at `MAX_IMPORTS_PER_RUN` would leave three of them to the
    sweep — i.e. the doorbell would work for ten files and not for eleven. The loop
    is bounded by the brake and by an empty queue, and both are checked every
    round.
    """
    settings = get_settings()
    done = failed = duplicates = braked = 0

    if not binary_is_available(settings.dji_log_binary):
        # Said ONCE and at ERROR, and the queue is left alone: failing every
        # queued row with `dji.unavailable` would blame DJI for an image of ours
        # that was built without the binary.
        log.error("dji_log_binary_missing", binary=settings.dji_log_binary)
        return {"hechos": 0, "fallidos": 0, "frenados": 0, "sin_binario": 1}

    while True:
        batch = [row for _ in range(MAX_IMPORTS_PER_RUN) if (row := await _claim(factory))]
        if not batch:
            break

        # `MAX_PARALLEL_IMPORTS` at a time and never the whole batch: the reason
        # is at the constant and it is the pod's single core. `return_exceptions`
        # is deliberately NOT used — `_run_one` is written so that nothing escapes
        # it, and swallowing here would hide the day that stops being true.
        outcomes = list(await _read_in_parallel(factory, batch))

        done += sum(1 for o in outcomes if o.verdict == DONE)
        failed += sum(1 for o in outcomes if o.verdict == FAILED)
        duplicates += sum(1 for o in outcomes if o.verdict == DUPLICATE)

        if not all(outcome.room for outcome in outcomes):
            # The brake is a STOP AFTER and never a refusal: these records were
            # already claimed, so putting them back would need a second write and
            # would leave a window where a row is neither queued nor running.
            # Overshooting by one batch is bounded and honest; the queue drains on
            # the next pass, which is now sixty seconds away and not five minutes.
            braked = 1
            break

        if len(batch) < MAX_IMPORTS_PER_RUN:
            # The queue was shorter than one pass, so there is nothing left to
            # find and another claim would be a round trip for a `NULL`.
            break

    purged = await _purge(factory, settings)

    return {
        "hechos": done,
        "fallidos": failed,
        "duplicados": duplicates,
        "frenados": braked,
        "purgados": purged,
    }


async def _read_in_parallel(factory: async_sessionmaker, batch: list[Any]) -> list[_Outcome]:
    """`MAX_PARALLEL_IMPORTS` records at a time, never the whole batch.

    The reason for the number is at that constant and it is the pod's single core.
    It is a function of its own rather than a closure inside the pass because a
    closure over a loop variable is the shape that binds late and reads the wrong
    semaphore — and here that would silently mean no limit at all, which is exactly
    the failure this brake exists to prevent.

    `return_exceptions` is deliberately NOT used: `_run_one` is written so that
    nothing escapes it, and swallowing here would hide the day that stops being
    true.
    """
    limit = asyncio.Semaphore(MAX_PARALLEL_IMPORTS)

    async def one(row: Any) -> _Outcome:
        async with limit:
            return await _run_one(factory, row)

    return list(await asyncio.gather(*(one(row) for row in batch)))


# ---------------------------------------------------------------------------
# The doorbell
# ---------------------------------------------------------------------------


def _listen_dsn(url: str) -> str:
    """The admin URL as asyncpg wants it: no `+asyncpg`, no SQLAlchemy in the way.

    Two characters of string surgery and it is worth naming why they are here
    rather than reaching into the engine's pool. A `LISTEN` holds its session for
    as long as it is listening, so a connection taken out of the pool the
    scheduled jobs share is a connection that never goes back — on a pool of four
    with an overflow of six, that is a quarter of the worker's capacity spent on a
    doorbell. This one belongs to the doorbell and nothing else, which also means
    it can be closed and reopened on its own when it drops.
    """
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def listen_for_imports(
    factory: async_sessionmaker,
    run: Any,
    *,
    ready: asyncio.Event | None = None,
) -> None:
    """`LISTEN` on the channel and run a pass when the API rings. Never returns.

    Started once by `main.py` as a background task. See the module header for why
    this is a `NOTIFY` and not an HTTP endpoint on this process.

    ## Notifications are COALESCED, and that is what makes a mass import cheap

    Eleven files in one request are eleven rows and eleven `NOTIFY`s. Running a
    pass per notification would be eleven passes over a queue the first one already
    drained. So the callback only SETS an event and this loop consumes it, clearing
    it *before* the pass rather than after: a notification that arrives while a
    pass is running sets it again and earns exactly one more pass, which is the one
    the row that arrived needs.

    ## What it does with a failure, and why it cannot be allowed to stop

    A pass that raises is logged and the loop goes round: this is the thing that
    makes the product feel instant, and a listener that dies on the first bad
    minute leaves the product silently back to its sixty-second sweep, which is
    exactly the sort of degradation nobody notices. A DROPPED CONNECTION is the
    same shape one floor down — asyncpg does not re-listen on its own — so it is
    re-established after a pause, and a pass runs on reconnect because rows may
    have arrived while nobody was listening.

    ## The first pass is not waited for

    `wake` starts SET. A worker that has just come up is exactly when a row written
    during the restart is sitting in the queue with its notification already
    discarded, and waiting sixty seconds for the sweep to find it would make a
    deploy the slowest moment to import a flight.

    `run` is handed in rather than imported so `main.py` can pass the SAME
    `recorded(...)` wrapper the scheduled sweep uses. A doorbell pass that left no
    `job_runs` row would make the dashboard show a job doing nothing all day while
    it was doing all of the work — the class of lie issue #126 cost four days to.
    """
    import asyncpg

    dsn = _listen_dsn(get_settings().admin_database_url)
    wake = asyncio.Event()
    wake.set()

    while True:
        connection = None
        try:
            connection = await asyncpg.connect(dsn)
            await connection.add_listener(NOTIFY_CHANNEL, lambda *_: wake.set())
            log.info("dji_import_listening", channel=NOTIFY_CHANNEL)
            if ready is not None:
                ready.set()
            while True:
                await wake.wait()
                wake.clear()
                try:
                    await run(factory=factory)
                except Exception:
                    # The pass, and not the listener. Everything inside a pass is
                    # already written so that one bad record cannot take the others
                    # with it; what arrives here is the pass itself, and the answer
                    # is to say so and stay at the door.
                    log.exception("dji_import_doorbell_pass_failed")
                if connection.is_closed():
                    raise ConnectionError("the listening connection is closed")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("dji_import_listener_lost", channel=NOTIFY_CHANNEL)
            # Ring it on the way back in: whatever arrived while the connection was
            # down was notified to nobody at all.
            wake.set()
            await asyncio.sleep(5)
        finally:
            if connection is not None:
                with contextlib.suppress(Exception):
                    await connection.close()


# ---------------------------------------------------------------------------
# The brake
# ---------------------------------------------------------------------------


async def _book_two_keychain_calls(factory: async_sessionmaker) -> bool:
    """Count the two requests this record is about to make, and say if there is room.

    TWO, because `run_dji_log` runs the CLI twice and each run fetches its own
    keychain (see that module's header). The window counts REQUESTS to DJI and
    not records, because requests are what DJI counts.

    **It is called from `_run_one`, with the bytes already in hand**, and that
    moved on 2026-09-09: booking at claim time charged DJI's minute for a download
    that 403'd and for a duplicate that was recognised by its hash, neither of
    which asks DJI for anything. See the module header.

    `app_rate_hit_window` is the same function `apps/api/ratelimit.py` calls, and
    `rate_limit` carries no RLS (0036), so this needs no context and no definer —
    which is also why the API's helper is not imported: `apps/*` may not import
    from `apps/*`, and the twelve lines it would save are not worth a fourth way
    of counting.

    **A database that cannot be read lets it through**, exactly as the API's
    does. A traffic light that fails closed stops the product over its own
    outage; here that would mean nothing ever gets imported because a counter
    was unavailable.
    """
    try:
        async with factory() as session:
            hits = None
            for _ in range(2):
                hits = (
                    await session.execute(
                        text("SELECT hits FROM app_rate_hit_window(:b, :v)"),
                        {"b": DJI_KEYCHAIN.prefix, "v": DJI_KEYCHAIN.window_s},
                    )
                ).scalar_one()
            await session.commit()
    except Exception as exc:  # pragma: no cover - a downed database is tested by hand
        log.error("rate_limit_inalcanzable", limit=DJI_KEYCHAIN.prefix, error=str(exc)[:200])
        return True

    if hits is not None and int(hits) > DJI_KEYCHAIN.limit:
        # Not an error and not a failure: the row stays `running` and this record
        # is read anyway (it is one record over a limit that is ours), while the
        # PASS stops. Said out loud so a queue that stops draining has its
        # explanation in the same record.
        log.info("dji_import_frenado", limit=DJI_KEYCHAIN.limit, hits=int(hits))
        return False
    return True


# ---------------------------------------------------------------------------
# The queue
# ---------------------------------------------------------------------------


async def _claim(factory: async_sessionmaker) -> Any | None:
    async with factory() as session:
        row = (await session.execute(text(_CLAIM))).mappings().first()
        await session.commit()
    return row


async def _dedupe(factory: async_sessionmaker, job_id: Any) -> Any | None:
    """Has this tenant already read this exact file? Closes the row if so (0106).

    It ASKS and CLOSES in one statement because the definer does — see 0106's
    header for why two calls would leave a window. Returns the row it wrote, or
    `None` when this record is new.

    **It never raises.** A dedupe that could not run is a record read twice, which
    costs two keychain requests and produces a correct proposal; a dedupe that
    takes the pass down is every queued record left unread. So the failure is
    logged and the import proceeds as if the file were new, which is the direction
    that cannot lose anybody's flight.
    """
    try:
        async with factory() as session:
            row = (await session.execute(text(_DEDUPE), {"id": job_id})).mappings().first()
            await session.commit()
    except Exception:
        log.exception("dji_import_dedupe_fallida", job_id=str(job_id))
        return None
    return row if row and row["matched"] else None


async def _finish(
    factory: async_sessionmaker,
    job_id: Any,
    *,
    status: str,
    error_code: str | None = None,
    parse: DjiParse | None = None,
    photo_rows: list[dict[str, Any]] | None = None,
) -> None:
    """Close the row. **It never raises**, and that is deliberate.

    If this write fails, the job is already done and the `.txt` is already gone;
    raising here would only turn a row stuck in `running` into a job that also
    reports itself broken. What it does instead is say so at ERROR, which is what
    the watchdog reads.
    """
    proposal = json.dumps(_as_json(parse), default=str) if parse else None
    events = json.dumps([asdict(event) for event in parse.events], default=str) if parse else None
    photos = json.dumps(photo_rows or [], default=str) if parse else None
    try:
        async with factory() as session:
            moved = (
                await session.execute(
                    text(_FINISH),
                    {
                        "id": job_id,
                        "status": status,
                        "error_code": error_code,
                        "proposal": proposal,
                        "events": events,
                        "photos": photos,
                        "telemetry": parse.telemetry if parse else None,
                        "pilot": parse.pilot if parse else None,
                    },
                )
            ).scalar_one()
            await session.commit()
    except Exception:
        log.exception("dji_import_no_cerrado", job_id=str(job_id), status=status)
        return
    if not moved:
        # The definer answers how many rows it moved, like `app_apply_subscription`.
        # Zero means the switch did nothing, which is the `FORCE` trap arriving
        # by the write door — silent by nature, so it is shouted here.
        log.error("dji_import_cierre_sin_efecto", job_id=str(job_id), status=status)


def _as_json(parse: DjiParse) -> dict[str, Any]:
    """The proposal the screen reads.

    It is the summary and NOT the telemetry: the blob rides in its own column.
    `unread` and the counts travel too, because an explained gap is not the same
    thing as a gap — the rule `flightlog.py` already writes down.
    """
    summary = asdict(parse.summary)
    for key in ("started_at", "ended_at"):
        moment: datetime | None = summary.get(key)
        summary[key] = moment.isoformat() if isinstance(moment, datetime) else None
    summary["unread"] = list(parse.summary.unread)
    summary["point_count"] = parse.point_count
    summary["sample_hz"] = round(parse.sample_hz, 3)
    summary["event_count"] = len(parse.events)
    summary["events_truncated"] = parse.events_truncated
    summary["photo_count_embedded"] = len(parse.photos)
    return summary


# ---------------------------------------------------------------------------
# The bell
# ---------------------------------------------------------------------------


async def _notify_the_pilot(
    factory: async_sessionmaker,
    row: Any,
    *,
    status: str,
    error_code: str | None = None,
    duplicate: Any | None = None,
) -> None:
    """One row in `notifications`, in the language of whoever uploaded the record.

    ## Why a bell at all, and why not a mail

    A reading takes seconds and the person who started it is usually watching the
    screen. What is owed is the case where they closed the tab — and a mail per
    import would be a mail about something they already saw. Same criterion as
    `document_expiry`'s, applied in the other direction: mail is for what needs
    doing now.

    ## The LANGUAGE is the person's, which departs from the two bells before it

    `document_expiry` and `job_alert_sweep` store their sentence at the default
    locale, both with the reason written down: what the row holds is what the
    studio's panel paints, and the panel is Spanish. **The difference here is a
    column.** `flight_import_jobs.user_id` says who uploaded the file, so there is
    a person with a preference (`user."preferredLanguage"`, migration 0096) and
    writing to them in Spanish because a panel is Spanish would be the exact bug
    issue #226 exists to close. A job whose author has been deleted (`SET NULL`, so
    the trace outlives the account) falls to the default, which is what `resolve`
    does with a `NULL` and is not an error.

    ## It writes as the TENANT and not through the switch

    `notifications` is a tenant table with no platform policy (0099), so the
    platform switch opens nothing there: what makes the `INSERT` land is
    `app.tenant_id`, exactly as `document_expiry` sets it. Setting it `true`
    (transaction-local) means it does not leak into the next thing this session
    does, which matters more here than in the sweep because this session is one of
    two running in parallel.

    ## It never raises, and the ORDER is the reason

    The row that matters is the job's and it is already closed by the time this
    runs. A bell that took the pass down would lose the reading over a notice
    about it — and `ON CONFLICT DO NOTHING` on the dedupe key makes a second
    attempt (a retried pass, a job somehow closed twice) leave one line and not
    two.
    """
    locale = DEFAULT_LOCALE
    tenant_id = row["tenant_id"]
    job_id = row["id"]
    filename = row["original_filename"] or "record.txt"

    try:
        async with factory() as session:
            if row["user_id"]:
                stored = (
                    await session.execute(
                        text('SELECT "preferredLanguage" FROM "user" WHERE id = :u'),
                        {"u": row["user_id"]},
                    )
                ).scalar_one_or_none()
                locale = resolve(stored, where="dji_import_notice")

            copy = flight_import_messages(locale)
            if status == "done":
                title, body, severity = copy.read_title, copy.read_body, "INFO"
            elif status == "duplicate":
                title, severity = copy.duplicate_title, "INFO"
                body = (
                    copy.duplicate_body_flight
                    if duplicate is not None and duplicate["flight"] is not None
                    else copy.duplicate_body_proposal
                )
            else:
                # The BODY of a failure is the refusal itself — the same sentence
                # the import screen shows, already keyed and already in both
                # languages. A second wording here would be a paraphrase that
                # drifts. `refusal()` answers with the key and logs at ERROR when
                # it has never seen one, so this cannot raise either.
                title, severity = copy.failed_title, "WARN"
                body = refusal(error_code or "dji.unreadable_output", locale)

            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
            )
            await session.execute(
                text(
                    """
                    INSERT INTO notifications
                        (tenant_id, kind, severity, title, body, href, dedupe_key)
                    VALUES (:tenant, :kind, :severity, :title, :body, :href, :key)
                    ON CONFLICT (tenant_id, dedupe_key) DO NOTHING
                    """
                ),
                {
                    "tenant": tenant_id,
                    "kind": NOTICE_KIND,
                    "severity": severity,
                    "title": title,
                    "body": body.format(filename=filename),
                    "href": NOTICE_HREF.format(job_id=job_id),
                    # The JOB and not the status: one line per import, so a job
                    # closed twice by a retried pass leaves one notice.
                    "key": f"dji-import:{job_id}",
                },
            )
            await session.commit()
    except Exception:
        log.exception("dji_import_aviso_no_escrito", job_id=str(job_id), status=status)


# ---------------------------------------------------------------------------
# One record
# ---------------------------------------------------------------------------


def _open_the_store(settings: Any) -> Any:
    """The bucket, or a refusal that says whose fault it is.

    **It RAISES `InvalidDjiLog` rather than returning a flag**, and that is not
    style: `test_error_codes.py` and `test_refusal_catalogue.py` walk `raise` nodes
    looking for a literal `code=`, so a key that is only ever passed to `_finish`
    as a string is a key no sweep can see — and one nobody would miss the day it
    lost its copy. Same shape and same argument as `_refuse` in `aerset_worker.dji`,
    whose docstring makes it for the CLI's three keys.

    The locale is the DEFAULT and the sentence is thrown away: what is stored is
    the KEY, and the screen composes the words in the reader's language. It is
    passed all the same because `refusal()` takes one, and because a call that
    leaned on its default would be the thing the route sweep forbids one floor up.
    """
    try:
        return get_storage(
            settings.storage_backend,
            local_dir=settings.storage_local_dir,
            gcs_bucket=settings.gcs_bucket,
        )
    except Exception:
        # OUR configuration: there is no store to reach, so nothing was downloaded,
        # nothing was decrypted and DJI was not asked anything.
        log.exception("dji_import_almacen_inalcanzable")
        raise InvalidDjiLog(
            refusal("dji.storage_unavailable", DEFAULT_LOCALE), code="dji.storage_unavailable"
        ) from None


async def _fetch_the_record(store: Any, object_key: str | None, job_id: Any) -> bytes:
    """The uploaded `.txt`, or a refusal that does not blame DJI.

    **This is the 2026-09-08 staging failure, by name.** A real job reached
    `failed` with `dji.unreadable_output` because this worker had no read
    permission on the bucket the API parks the file in — a 403 from GCS. The
    degradation worked and the key lied twice: it says we decrypted something,
    about a file nothing had downloaded, and it puts DJI's name on a permission of
    ours. `dji.storage_unavailable` is that condition and the sentence says the
    file on the pilot's card is untouched, which is the only true and useful thing
    left to say about it.

    **Four conditions and only ONE of them is the file's.** A missing object, a
    download that raised, and an empty body are all ours; a record OVER the cap is
    the file, because the API refuses anything above it, so what arrives here grew
    between the two and «we could not make sense of what we were handed» is the
    honest answer. Folding that fourth one in would put our name on somebody
    else's problem, which is this function's own mistake inverted.
    """
    try:
        data = await store.get(object_key) if object_key else b""
    except ObjetoAusente:
        # The row promises a file that is not in the bucket. It is the ghost of
        # `storage_sweep`, arriving through the door that can name it: the same
        # word, so one search finds both.
        log.error("dji_import_fichero_fantasma", job_id=str(job_id), key=object_key)
        raise InvalidDjiLog(
            refusal("dji.storage_unavailable", DEFAULT_LOCALE), code="dji.storage_unavailable"
        ) from None
    except Exception:
        log.exception("dji_import_descarga_fallida", job_id=str(job_id))
        raise InvalidDjiLog(
            refusal("dji.storage_unavailable", DEFAULT_LOCALE), code="dji.storage_unavailable"
        ) from None

    if not data:
        # The store answered, and answered empty: its problem and not the file's.
        log.error("dji_import_descarga_vacia", job_id=str(job_id), key=object_key)
        raise InvalidDjiLog(
            refusal("dji.storage_unavailable", DEFAULT_LOCALE), code="dji.storage_unavailable"
        )
    if len(data) > MAX_BYTES:
        log.error("dji_import_tamano", job_id=str(job_id), bytes=len(data))
        raise InvalidDjiLog(
            refusal("dji.unreadable_output", DEFAULT_LOCALE), code="dji.unreadable_output"
        )
    return data


async def _run_one(factory: async_sessionmaker, row: Any) -> _Outcome:
    """Dedupe, download, decrypt, read, and leave the proposal.

    **Nothing raises out of here.** The DJI import is not load-bearing: a failure
    is a row with a key on it, never an exception that takes the pass down and
    leaves the rest of the queue untouched.

    The verdict is one of `DONE`, `FAILED` and `DUPLICATE` — see those constants
    for why a duplicate is its own answer and not a flavour of either.
    """
    settings = get_settings()
    job_id = row["id"]
    object_key = row["object_key"]
    store = None
    started = time.monotonic()

    # BEFORE the store, before the bytes and before the brake: a record we have
    # already read costs nothing at all, and the whole point is that it does not
    # reach DJI. See 0106's header for why it ends `duplicate` and not `done`.
    repeat = await _dedupe(factory, job_id)
    if repeat is not None:
        log.info(
            "dji_import_duplicado",
            job_id=str(job_id),
            earlier=str(repeat["earlier"]),
            flight=str(repeat["flight"]) if repeat["flight"] else None,
        )
        # A store that cannot be opened is SUPPRESSED here and nowhere else in this
        # function: the job is already closed correctly, so the only thing left is
        # the `.txt`, and `_drop_the_upload` treats a `None` store as nothing to do.
        # Turning it into a refusal would fail a job that succeeded.
        with suppress(Exception):
            store = _open_the_store(settings)
        await _drop_the_upload(store, object_key, job_id)
        await _notify_the_pilot(factory, row, status="duplicate", duplicate=repeat)
        return _Outcome(verdict=DUPLICATE)

    ok = False
    room = True
    try:
        store = _open_the_store(settings)
        data = await _fetch_the_record(store, object_key, job_id)
    except InvalidDjiLog as refused:
        # OURS, almost always: the store, or the file that never arrived from it.
        # It is caught in a `try` of its own and not folded into the big one below
        # because there is no temporary directory and no `parse` to unwind here —
        # and because the object still has to be dropped if the store turned out to
        # be reachable at all, which `_drop_the_upload` decides from a `None`.
        #
        # `room` is left `True` and that is the point of the whole restructuring:
        # nothing here has spoken to DJI, so nothing here may spend DJI's minute.
        await _fail(factory, row, refused.code)
        await _drop_the_upload(store, object_key, job_id)
        return _Outcome(verdict=FAILED)

    digest = hashlib.sha256(data).hexdigest()
    if row["log_sha256"] and row["log_sha256"] != digest:
        log.warning("dji_import_sha256_distinto", job_id=str(job_id), esperado=row["log_sha256"])

    try:
        with tempfile.TemporaryDirectory(prefix="dji-") as tmp:
            work = Path(tmp)
            record = work / "record.txt"
            record.write_bytes(data)

            # HERE and not at the claim: the bytes are in hand, nothing has
            # refused, and the next line is the one that talks to DJI. See the
            # module header.
            room = await _book_two_keychain_calls(factory)

            output = await run_dji_log(
                record,
                api_key=settings.dji_api_key,
                # Read from the bytes already in memory: one byte of an
                # unencrypted prefix, so an unsupported format can be NAMED.
                version=read_format_version(data),
                binary=settings.dji_log_binary,
                workdir=work,
            )
            parse = parse_dji_log(
                output.frames,
                output.raw,
                output.photos,
                keep_pilot=True,
            )
            photo_rows = await _keep_the_photos(store, row["tenant_id"], parse, job_id)
            await _finish(factory, job_id, status="done", parse=parse, photo_rows=photo_rows)
            log.info(
                "dji_import_hecho",
                job_id=str(job_id),
                points=parse.point_count,
                blob_bytes=len(parse.telemetry),
                events=len(parse.events),
                photos=len(photo_rows),
                keychain_calls=output.keychain_calls,
                # The measurement the errand asked for, on every real import
                # rather than only in a test: `running` → `done`, in seconds.
                seconds=round(time.monotonic() - started, 3),
            )
            await _notify_the_pilot(factory, row, status="done")
            ok = True
    except InvalidDjiLog as refused:
        # The one exception this whole path is allowed to produce, and it always
        # carries a key of the catalogue. The SENTENCE is not stored: the screen
        # composes it in the reader's language from the key.
        log.warning("dji_import_rechazado", job_id=str(job_id), code=refused.code)
        await _fail(factory, row, refused.code)
    except Exception:
        log.exception("dji_import_fallo_inesperado", job_id=str(job_id))
        await _fail(factory, row, "dji.unreadable_output")
    finally:
        # ADR-026: the uploaded file is not stored. Whatever happened above.
        await _drop_the_upload(store, object_key, job_id)

    return _Outcome(verdict=DONE if ok else FAILED, room=room)


async def _fail(factory: async_sessionmaker, row: Any, code: str | None) -> None:
    """Close a job as `failed` and ring the bell once. One place, so they agree.

    Six sites end a record badly and every one of them owes the pilot the same two
    things — the row and the notice — so writing them apart would be six chances
    for one of them to keep only the row. `code` is `str | None` because
    `InvalidDjiLog.code` is: a keyless refusal is impossible by construction and
    the `CHECK` of 0105 would refuse the row, so it falls to the honest key rather
    than to nothing.
    """
    code = code or "dji.unreadable_output"
    await _finish(factory, row["id"], status="failed", error_code=code)
    await _notify_the_pilot(factory, row, status="failed", error_code=code)


async def _drop_the_upload(store: Any, object_key: str | None, job_id: Any) -> None:
    if not object_key or store is None:
        return
    try:
        await store.delete(object_key)
    except Exception:
        # Said and carried on: `delete` is idempotent in both backends, so what
        # arrives here is a real outage, and the object is an orphan of an
        # ephemeral class — `storage_sweep` takes it within the day.
        log.exception("dji_import_txt_no_borrado", job_id=str(job_id), key=object_key)


async def _keep_the_photos(
    store: Any, tenant_id: str, parse: DjiParse, job_id: Any
) -> list[dict[str, Any]]:
    """The JPEGs to the bucket, their metadata to the row.

    They go up BEFORE the row is closed, which is the order the catalog photo
    already follows and for the same reason: the state that must not exist is a
    row promising an object that is not there. The opposite one — an object with
    no row — costs cents and is swept.

    A photo that fails to upload is dropped from the list and said out loud: the
    flight is worth more than its thumbnails, and losing the whole import over a
    bucket having a bad second would be the wrong trade.
    """
    rows: list[dict[str, Any]] = []
    for photo in parse.photos:
        key = build_key(tenant_id, KIND_FLIGHT_PHOTO, f"photo{photo.index}.jpg")
        try:
            await store.put(key, photo.data, "image/jpeg")
        except Exception:
            log.exception("dji_import_foto_no_guardada", job_id=str(job_id), slot=photo.index)
            continue
        rows.append(
            {
                "slot": photo.index,
                "t_ms": photo.t_ms,
                "lat": photo.lat,
                "lon": photo.lon,
                "storage_key": key,
                "size_bytes": len(photo.data),
            }
        )
    return rows


# ---------------------------------------------------------------------------
# The sweep
# ---------------------------------------------------------------------------


async def _purge(factory: async_sessionmaker, settings: Any) -> int:
    """Throw away what nobody confirmed, and the objects with it.

    The period travels as a PARAMETER — baked into the function, changing it in
    `aerset_domain.djilog` would stop changing anything, which is the rule
    `contact_sweep` and `job_board_sweep` already live by.

    The keys come back BEFORE the rows are gone, because afterwards there is
    nothing left to recognise the objects by. Same order as `app_delete_account`.
    """
    days = settings.dji_import_retention_days or IMPORT_RETENTION_DAYS
    try:
        async with factory() as session:
            row = (await session.execute(text(_PURGE), {"days": days})).one()
            await session.commit()
    except Exception:
        log.exception("dji_import_purga_fallida")
        return 0

    deleted, keys = int(row.borrados), list(row.claves or [])
    if not deleted and not keys:
        return 0

    store = None
    with suppress(Exception):
        store = get_storage(
            settings.storage_backend,
            local_dir=settings.storage_local_dir,
            gcs_bucket=settings.gcs_bucket,
        )
    orphans = 0
    for key in keys:
        if store is None:
            orphans += 1
            continue
        try:
            await store.delete(key)
        except Exception:
            orphans += 1
            log.exception("dji_import_purga_huerfano", key=key)

    log.info("dji_import_purgados", filas=deleted, objetos=len(keys), huerfanos=orphans, dias=days)
    return deleted
