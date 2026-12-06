# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wrap a scheduled job so its execution leaves a row behind.

See migration 0025 for why the JSONL on the worker's volume is not enough.

## Two rules, both about not making things worse

**Recording never breaks the job.** If the write fails, the job still runs and
the failure is logged. A monitoring table that can take down the thing it
monitors is a liability, and the jobs here send expiry notices to operators —
losing one because a metrics INSERT hit a full disk would be an absurd trade.

**The row is written when the job STARTS.** A job that never finishes is the
interesting case, and a process that dies cannot write its own epitaph. Starting
the row means a crash leaves `finished_at IS NULL`, which is visible; writing
only at the end would leave nothing at all, which is not.

The recorder opens its own session rather than borrowing the job's, because the
job's session may be rolled back by whatever went wrong — and the recording of a
failure must survive the failure.

## A job that goes RED may still have numbers, and until wave 82 they were lost

Measured on 2026-09-13 in the local ledger: **every one of the fifteen `error` rows
of `job_runs` carries `detail` NULL**, `corpus_health`'s thirteen among them. The
reason was here: the exception path passed `None` as the detail, so a job that
counted something and then closed red threw the count away on exactly the days the
count matters.

That is fatal for a report whose whole purpose is a SERIES (§7.1 of
`docs/decisiones/borrado-dossier.md` asks for both at once: «cuenta, cierra en
`error` si hay algo que mirar»), so the exception is now allowed to CARRY its
detail: if what was raised has a `detail` attribute holding a `dict`, that dict is
written with the failed row.

**Duck-typed and guarded by `isinstance`, on purpose.** No new base class, so a job
opts in by raising something that brings its numbers and every existing job keeps
behaving exactly as before; and the type check is what keeps `HTTPException`, whose
`detail` is a string, out of a `jsonb` column.

## And the close is ALWAYS written, even when the detail cannot be

This is issue #126's lesson, and it cost four days of a lying dashboard.
`detail` is `jsonb`, and asyncpg cannot convert a Python `dict`: it asks for a
string. Since the closing UPDATE carried the dictionary as it was, the only TWO
jobs that return a `dict` failed to close their row — the job ran through in
full and its row stayed `running` for ever. Worse than an error: an eternal
`running` is indistinguishable from a job that has not run for days, which is
exactly what this table exists to tell apart. And `detail` was empty in all 63
rows, i.e. each sweep's count was computed and thrown away.

Hence `_finish`'s two precautions: the detail is serialised in Python (with
`default=str`, so a date inside the dictionary does not cost the row) and, if
the UPDATE fails anyway, **it is retried with no detail**. The status is the
datum people look at; the detail is the one that goes with it. If one of the two
has to be lost, it is the second.

## A run that is CUT SHORT is closed too (issue #488)

Measured in pro on 2026-10-19: `catalog_models`, `history_export`, `dji_import` and
`preflight_video` had been `running` since 2026-10-08 22:36:33, for eleven days, and the
watchdog mailed a reminder about each every 24 h. The log of that pod has the traceback
(Asyncz's «Error running task», right after `worker_stopped`): **the jobs had FINISHED**
— it points at the `await _finish(...)` of `run` — and the `asyncio.CancelledError` of the
shutdown arrived INSIDE the closing write, at the connection pool's ping. A cancelled
task raises `CancelledError`, which is a `BaseException`: no `except Exception` sees it,
the UPDATE never ran, and the row stayed open for good. Later runs of the same jobs
closed fine, so nothing else was wrong.

So the cancellation is handled in BOTH places a run can be cut: while the job runs
(closed `INTERRUPTED_STATUS`: it is not known how it would have ended) and while its
ending is being written (the status is KNOWN, so the same bounded write is retried with
the truth: `ok` with its detail). Both re-raise, because the scheduler must still see
the cancel. What this cannot cover is a process that is not asked politely: a SIGKILL
after the grace period, an OOM kill, a lost node (the stg row of 2026-10-14 has no
`worker_stopped` before its death). Those leave the row open and no code of the dead
process can close it, so `close_interrupted` — called by the next process before it
starts anything (`main.py`) and by the watchdog as a backstop (`jobs/watchdog.py`) —
does it for them.
"""

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Collection
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.observability import job_context

log = structlog.get_logger(__name__)

#: Long enough that no error message is lost in practice, short enough that a
#: pathological repr (a driver dumping a whole query, say) can't bloat the table.
MAX_ERROR_CHARS = 2000

#: Captured at import, once. Read on every beat so a restart moves the value —
#: which is what makes a crash loop distinguishable from a healthy worker.
PROCESS_STARTED_AT = datetime.now(tz=UTC)

#: How a run that was cut short is closed. NOT `error`: an interrupted run is not a fault
#: of the job, and `error` is what the watchdog counts towards «falla desde hace 2
#: ejecuciones» and what `service_health.read_worker_job` reads as a provider that
#: fails. `unknown` is the status migration 0056 made for «it ran and its end was not
#: written», and every reader already ignores it (`finished` there is `ok`/`error`
#: only) — which is exactly the weight a stopped pod deserves.
INTERRUPTED_STATUS = "unknown"

#: The sentence the row carries, and the one a reader of the panel sees.
INTERRUPTED_ERROR = "interrumpido: el worker se reinició"

#: Longest the close of a CANCELLED run may take. The pod has 60 s of grace
#: (`terminationGracePeriodSeconds`) and a database that does not answer must not eat it.
CANCEL_CLOSE_TIMEOUT_S = 5.0


async def _start(factory: async_sessionmaker, job_id: str) -> int | None:
    try:
        async with factory() as session:
            row = await session.execute(
                text(
                    "INSERT INTO job_runs (job_id, status) VALUES (:job_id, 'running') RETURNING id"
                ),
                {"job_id": job_id},
            )
            run_id = row.scalar_one()
            await session.commit()
            return run_id
    except Exception as exc:
        log.warning("job_run_record_failed", job_id=job_id, phase="start", error=str(exc))
        return None


def _detail_json(run_id: int, detail: dict[str, Any] | None) -> str | None:
    """The detail as TEXT, the only thing the driver knows how to put in `jsonb`.

    `default=str` on purpose: a job that puts a date, a `UUID` or a `Decimal` in
    its count cannot cost the whole row. And if it still cannot be serialised,
    the detail is lost and said so — never the close.
    """
    if detail is None:
        return None
    try:
        return json.dumps(detail, default=str)
    except Exception as exc:
        log.warning("job_run_detail_unserialisable", run_id=run_id, error=str(exc))
        return None


async def _write_finish(
    factory: async_sessionmaker,
    run_id: int,
    status: str,
    duration_ms: int,
    error: str | None,
    detail_json: str | None,
) -> bool:
    try:
        async with factory() as session:
            await session.execute(
                text(
                    "UPDATE job_runs SET finished_at = now(), status = :status, "
                    "duration_ms = :duration_ms, error = :error, "
                    # The explicit CAST is issue #126's fix. Without it the
                    # parameter travels untyped and asyncpg rejects it as soon
                    # as it is not a string; with it, `NULL` is still NULL.
                    "detail = CAST(:detail AS jsonb) "
                    "WHERE id = :id"
                ),
                {
                    "id": run_id,
                    "status": status,
                    "duration_ms": duration_ms,
                    "error": error[:MAX_ERROR_CHARS] if error else None,
                    "detail": detail_json,
                },
            )
            await session.commit()
            return True
    except Exception as exc:
        log.warning("job_run_record_failed", run_id=run_id, phase="finish", error=str(exc))
        return False


async def _finish(
    factory: async_sessionmaker,
    run_id: int,
    status: str,
    duration_ms: int,
    error: str | None,
    detail: dict[str, Any] | None,
) -> None:
    detail_json = _detail_json(run_id, detail)
    if await _write_finish(factory, run_id, status, duration_ms, error, detail_json):
        return
    if detail_json is None:
        return
    # A second attempt with no detail, and only for that reason: the status is
    # the datum people look at in the dashboard and the detail is what goes with
    # it. A row closed without a count is still true; a row left `running` for
    # ever is the failure this table should be denouncing.
    await _write_finish(factory, run_id, status, duration_ms, error, None)


async def _close_after_cancel(
    factory: async_sessionmaker,
    run_id: int,
    status: str,
    duration_ms: int,
    error: str | None,
    detail: dict[str, Any] | None,
) -> None:
    """Write the ending of a run whose task was just cancelled. Never raises, never waits long.

    The cancel was delivered once and the task is on its way out, so this is the one
    `await` it may still do; `wait_for` bounds it (the pod has 60 s of grace and a
    database that does not answer must not eat them) and anything that goes wrong is a log
    line: the cancellation that is travelling up the stack matters more than the row.
    """
    try:
        await asyncio.wait_for(
            _finish(factory, run_id, status, duration_ms, error, detail),
            timeout=CANCEL_CLOSE_TIMEOUT_S,
        )
    except Exception as exc:  # includes the TimeoutError of `wait_for`
        log.warning("job_run_record_failed", run_id=run_id, phase="cancel", error=str(exc))


async def _finish_surviving_cancel(
    factory: async_sessionmaker,
    run_id: int,
    status: str,
    duration_ms: int,
    error: str | None,
    detail: dict[str, Any] | None,
) -> None:
    """`_finish`, and if the shutdown cancels the task WHILE it writes, write it again.

    This is the case measured in pro (see the header): the job was done, the cancel
    landed in the connection ping of the closing UPDATE, and the row stayed `running`.
    The status is known here, so the retry writes the truth, not «interrumpido».
    """
    try:
        await _finish(factory, run_id, status, duration_ms, error, detail)
    except asyncio.CancelledError:
        log.warning("job_run_finish_cancelled", run_id=run_id, status=status)
        await _close_after_cancel(factory, run_id, status, duration_ms, error, detail)
        raise


async def close_interrupted(
    factory: async_sessionmaker,
    *,
    job_ids: Collection[str] | None = None,
    started_before: datetime | None = None,
) -> list[tuple[int, str]]:
    """Close the runs a previous process left `running`. Returns `[(id, job_id)]`.

    A row with `finished_at IS NULL` that was started by a process that is gone cannot
    ever be closed by its author, and the watchdog would remind about it every 24 h for
    ever (issue #488).

    `started_before` is how «not this process's» is told. `None` is for the caller that
    has written nothing yet: the worker at start-up, BEFORE `scheduler.start()` (a cron
    that was missed while the pod was down fires the moment it starts, so after that
    line this process has rows of its own). Otherwise only rows started before that
    instant, which the watchdog sets to this process's start minus a margin for the
    clock skew between the pod and the database (measured 3-6 ms in pro, 2026-10-19).

    `job_ids` is `None` in production on purpose: `job_runs` is the worker's alone — no
    other process writes it — and a list of ids kept here would miss the queue jobs
    that `main.py` registers after the scheduler starts. The tests pass theirs, because
    a test closes only what it can name as its own.

    **A run that was in fact alive is not lost**: if the old process was still
    finishing it (a rollout that overlaps), its own `UPDATE ... WHERE id` runs after
    this one and overwrites status, error and duration with the truth. The sentence
    written here is provisional by construction; it only stays when nobody replaces it.
    No duration is written: when the process died is the one thing that is not known.
    """
    params: dict[str, Any] = {"status": INTERRUPTED_STATUS, "error": INTERRUPTED_ERROR}
    clauses = ""
    if job_ids is not None:
        if not job_ids:
            return []
        clauses += "AND job_id = ANY(CAST(:ids AS text[])) "
        params["ids"] = sorted(job_ids)
    if started_before is not None:
        clauses += "AND started_at < :before "
        params["before"] = started_before
    async with factory() as session:
        rows = (
            await session.execute(
                text(
                    "UPDATE job_runs SET finished_at = now(), status = :status, "
                    "error = :error "
                    f"WHERE finished_at IS NULL AND status = 'running' {clauses}"
                    "RETURNING id, job_id"
                ),
                params,
            )
        ).all()
        await session.commit()
    closed = [(r[0], r[1]) for r in rows]
    for run_id, job_id in closed:
        log.warning("job_run_interrupted_closed", run_id=run_id, job_id=job_id)
    return closed


def carried_detail(exc: BaseException) -> dict[str, Any] | None:
    """The numbers an exception brought with it, or `None`.

    Kept a function of its own and not an inline `getattr` so that the ONE rule —
    a `dict` and nothing else — has one place. `HTTPException.detail` is a string
    and `jsonb` would take it, which is precisely why the check is by type and not
    by presence: a status message parked where a report's counts go is a column
    that stops being aggregatable without anything going red.
    """
    detail = getattr(exc, "detail", None)
    return detail if isinstance(detail, dict) else None


def recorded(
    factory: async_sessionmaker,
    job_id: str,
    fn: Callable[..., Awaitable[Any]],
) -> Callable[..., Awaitable[Any]]:
    """Return `fn` wrapped so each execution writes a `job_runs` row.

    The wrapper re-raises whatever the job raised. The scheduler's own error
    handling, retries and dashboard state must behave exactly as if this were
    not here — recording observes, it does not intervene.
    """

    async def run(*args: Any, **kwargs: Any) -> Any:
        run_id = await _start(factory, job_id)
        started = time.monotonic()
        # `job_id` and `run_id` bound to EVERYTHING the job writes, including
        # the lines of the modules it calls and those of SQLAlchemy or httpx2. It
        # is the worker's equivalent of the request id, and it is what was
        # missing to be able to follow a failure in here: until now the lines of
        # six different jobs mixed together with nothing to separate them.
        #
        # `run_id` IS the `job_runs` row, so the log and the table join by
        # themselves: you see the error in the dashboard and pull its trace out
        # of the log with that number, without having to guess the minute.
        with job_context(job_id, run_id):
            log.info("job_started")
            try:
                result = await fn(*args, **kwargs)
            except asyncio.CancelledError:
                # See the header: the worker is being stopped mid-run. Closed as
                # interrupted, then re-raised so the cancellation still propagates.
                duration_ms = int((time.monotonic() - started) * 1000)
                log.warning("job_cancelled", duration_ms=duration_ms)
                if run_id is not None:
                    await _close_after_cancel(
                        factory, run_id, INTERRUPTED_STATUS, duration_ms, INTERRUPTED_ERROR, None
                    )
                raise
            except Exception as exc:
                duration_ms = int((time.monotonic() - started) * 1000)
                # With the traceback, and here it is warranted: this is where it
                # gets lost today. The exception is re-raised all the same —the
                # scheduler has to see it— but first it is written down with the
                # job and the run beside it.
                log.error("job_failed", duration_ms=duration_ms, exc_info=True)
                if run_id is not None:
                    await _finish_surviving_cancel(
                        factory,
                        run_id,
                        "error",
                        duration_ms,
                        f"{type(exc).__name__}: {exc}",
                        # The detail the exception brought, when it brought one.
                        # See the header: a report that goes red keeps its series,
                        # and until wave 82 all fifteen `error` rows had none.
                        carried_detail(exc),
                    )
                raise
            duration_ms = int((time.monotonic() - started) * 1000)
            # A job that returns a dict is describing what it did; anything
            # else (including None, the common case) records no detail rather
            # than storing a stringified object nobody can query.
            detail = result if isinstance(result, dict) else None
            if run_id is not None:
                await _finish_surviving_cancel(factory, run_id, "ok", duration_ms, None, detail)
            # The count in the log as well, and this is not duplicating the
            # table: the dashboard shows status and duration, never the detail,
            # so without this line «how many tokens it revoked last night» can
            # only be answered with SQL.
            log.info("job_finished", duration_ms=duration_ms, detail=detail)
            return result

    # Keep the original name so tracebacks and the Asyncz dashboard still say
    # `check_document_expiry` rather than `run`.
    run.__name__ = getattr(fn, "__name__", job_id)
    run.__doc__ = fn.__doc__
    return run


async def heartbeat(factory: async_sessionmaker, jobs: list[str]) -> None:
    """Say the worker is alive, and say what it thinks it is scheduled to do.

    Runs on its own schedule, frequently, and is the one job deliberately NOT
    wrapped in `recorded()`: a beat every minute would be half a million rows a
    year of a job whose only content is that it happened.

    Failures are logged and swallowed. A heartbeat that can kill the process it
    reports on has inverted its own purpose.
    """
    try:
        async with factory() as session:
            await session.execute(
                text(
                    "INSERT INTO worker_heartbeat (id, beat_at, started_at, jobs) "
                    "VALUES (1, now(), :started_at, :jobs) "
                    "ON CONFLICT (id) DO UPDATE SET beat_at = now(), "
                    # started_at is carried from the INSERT that lost, not kept
                    # from the row: it is when THIS process started, so a
                    # restart must move it. That movement is how a crash loop
                    # becomes visible behind a perfectly fresh beat.
                    "started_at = EXCLUDED.started_at, jobs = EXCLUDED.jobs"
                ),
                {"started_at": PROCESS_STARTED_AT, "jobs": jobs},
            )
            await session.commit()
    except Exception as exc:
        log.warning("heartbeat_failed", error=str(exc))
