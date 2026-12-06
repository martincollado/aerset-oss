# SPDX-License-Identifier: AGPL-3.0-or-later
"""A job's recording, against a real Postgres.

## Why this file exists on top of `test_recording.py`

Because that one could not have caught issue #126 and did not catch it. Its fake
session accepts any parameter, so a Python `dict` placed in a `jsonb` column
passed as good; against the real driver it is a `DataError` —«'dict' object has
no attribute 'encode'»— and the closing UPDATE was not written. Result: the only
two jobs that return a `dict` were left at `running` for ever and `detail` was
empty in all 63 rows of the table.

The property that has to be pinned is not «se llamó al UPDATE con lo que tocaba»,
it is **«la fila quedó cerrada y con su detalle»**, and only the database can
answer that. Same discipline as the isolation tests: the `assert` goes against
what was left written, not against what somebody tried to write.

## It skips, it never passes in silence

Without Postgres in front this cannot be asserted, so it skips — just like
`test_tenant_isolation.py`. A test of this kind that passes when it has looked at
nothing gives back exactly the problem it comes to prevent.

It connects as the OWNER role because that is how the worker connects: `job_runs`
has no RLS and the application role does not even hold a privilege on it
(migration 0025).
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from typing import ClassVar

import pytest
import pytest_asyncio
from aerset_worker import recording
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: Prefix of the `job_id`s this file invents. It serves two purposes: that the
#: cleanup cannot take a real run of the local database with it, and that if a
#: stray row is ever left behind you can see where it came from.
PREFIX = "_test_recording_"

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM job_runs LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible o sin migrar: {exc}")
    sessionmaker = async_sessionmaker(bind=engine, expire_on_commit=False)
    yield sessionmaker
    async with sessionmaker() as session:
        await session.execute(
            text("DELETE FROM job_runs WHERE job_id LIKE :p"), {"p": f"{PREFIX}%"}
        )
        await session.commit()
    await engine.dispose()


async def _row(factory: async_sessionmaker, job_id: str) -> dict:
    async with factory() as session:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT status, finished_at, duration_ms, error, detail "
                        "FROM job_runs WHERE job_id = :j ORDER BY id DESC LIMIT 1"
                    ),
                    {"j": job_id},
                )
            )
            .mappings()
            .first()
        )
    assert row is not None, f"no row was written for {job_id}"
    return dict(row)


class TestAJobThatReturnsADict:
    """`token_sweep` and `storage_sweep` are the two real cases. Here the job is
    the fake one and the table is the real one, which is the other way round from
    how it used to be."""

    async def test_it_closes_its_row_just_like_one_that_does_not(self, factory):
        job_id = f"{PREFIX}dict"

        async def job():
            return {"revoked": 3, "purged": 0}

        await recording.recorded(factory, job_id, job)()

        row = await _row(factory, job_id)
        assert row["status"] == "ok"
        assert row["finished_at"] is not None
        assert row["error"] is None
        assert row["duration_ms"] is not None

    async def test_the_detail_is_stored_and_queryable(self, factory):
        """As `jsonb`, not as text: a sweep's count has to be aggregatable, which
        is the reason the column is `jsonb` (migration 0025)."""
        job_id = f"{PREFIX}detalle"

        async def job():
            return {"revoked": 3, "purged": 2}

        await recording.recorded(factory, job_id, job)()

        assert (await _row(factory, job_id))["detail"] == {"revoked": 3, "purged": 2}
        async with factory() as session:
            revoked = (
                await session.execute(
                    text("SELECT (detail->>'revoked')::int FROM job_runs WHERE job_id = :j"),
                    {"j": job_id},
                )
            ).scalar_one()
        assert revoked == 3

    async def test_a_detail_with_a_date_does_not_cost_the_row(self, factory):
        """`json.dumps` knows nothing about `datetime` and a job has no reason to
        know that. Closing the row weighs more than the detail's format."""
        from datetime import UTC, datetime

        job_id = f"{PREFIX}fecha"

        async def job():
            return {"ultimo": datetime.now(UTC)}

        await recording.recorded(factory, job_id, job)()

        row = await _row(factory, job_id)
        assert row["status"] == "ok"
        assert row["finished_at"] is not None


class TestAJobThatGoesREDWithNumbers:
    """Wave 82: a report that closes in `error` keeps the SERIES.

    The measurement that motivated this: on 2026-09-13 **all fifteen `error` rows
    of the local `job_runs` carried `detail` NULL**, `corpus_health`'s thirteen
    among them, because the exception path passed no detail. For
    `storage_sweep`'s garbage report that is fatal — §7.1 of the deletion dossier
    asks for the count AND the red light in the same pass, and the count is the
    half nobody could get any other way.
    """

    async def test_the_detail_the_exception_carries_is_written(self, factory):
        job_id = f"{PREFIX}rojo_con_detalle"

        class Hallazgo(RuntimeError):
            detail: ClassVar[dict] = {"huerfanos": 4, "fantasmas": 2}

        async def job():
            raise Hallazgo("hay algo que mirar")

        with pytest.raises(Hallazgo):
            await recording.recorded(factory, job_id, job)()

        row = await _row(factory, job_id)
        assert row["status"] == "error", "the red light is the point, and it must stay"
        assert row["detail"] == {"huerfanos": 4, "fantasmas": 2}
        assert "hay algo que mirar" in row["error"]

    async def test_it_is_queryable_as_a_series_like_any_other_run(self, factory):
        """The whole purpose: `detail->>'huerfanos'` over N runs, red ones included.

        A series with holes exactly on the interesting days is not a series.
        """
        job_id = f"{PREFIX}serie"

        async def green():
            return {"huerfanos": 1}

        class Hallazgo(RuntimeError):
            detail: ClassVar[dict] = {"huerfanos": 3}

        async def red():
            raise Hallazgo("sube")

        await recording.recorded(factory, job_id, green)()
        with pytest.raises(Hallazgo):
            await recording.recorded(factory, job_id, red)()

        async with factory() as session:
            series = (
                (
                    await session.execute(
                        text(
                            "SELECT (detail->>'huerfanos')::int FROM job_runs "
                            "WHERE job_id = :j ORDER BY id"
                        ),
                        {"j": job_id},
                    )
                )
                .scalars()
                .all()
            )
        assert series == [1, 3], "both passes have to be in the series, not only the green one"

    async def test_a_detail_that_is_not_a_dict_is_not_written(self, factory):
        """`HTTPException.detail` is a STRING, and `jsonb` would take it.

        A status message parked where a report's counts go is a column that stops
        being aggregatable with nothing going red, so the check is by TYPE.
        """
        job_id = f"{PREFIX}detalle_de_texto"

        class Refusal(RuntimeError):
            detail = "not found"

        async def job():
            raise Refusal("nope")

        with pytest.raises(Refusal):
            await recording.recorded(factory, job_id, job)()

        row = await _row(factory, job_id)
        assert row["status"] == "error"
        assert row["detail"] is None


class TestWhatDoesNotChange:
    async def test_a_job_with_no_detail_still_closes(self, factory):
        job_id = f"{PREFIX}none"

        async def job():
            return None

        await recording.recorded(factory, job_id, job)()

        row = await _row(factory, job_id)
        assert row["status"] == "ok"
        assert row["detail"] is None

    async def test_a_failure_is_left_as_error_with_its_message(self, factory):
        job_id = f"{PREFIX}error"

        async def job():
            raise ValueError("nope")

        with pytest.raises(ValueError):
            await recording.recorded(factory, job_id, job)()

        row = await _row(factory, job_id)
        assert row["status"] == "error"
        assert "ValueError: nope" in row["error"]
        assert row["finished_at"] is not None
        # And with NO detail: an ordinary exception carries none, so wave 82's
        # change is opt-in and every job that raised before still closes exactly
        # as it did.
        assert row["detail"] is None


async def _open_row(factory: async_sessionmaker, job_id: str, *, hours_ago: float = 0.0) -> int:
    async with factory() as session:
        row = await session.execute(
            text(
                "INSERT INTO job_runs (job_id, started_at, status) "
                "VALUES (:j, :t, 'running') RETURNING id"
            ),
            {"j": job_id, "t": datetime.now(tz=UTC) - timedelta(hours=hours_ago)},
        )
        run_id = row.scalar_one()
        await session.commit()
        return run_id


async def _status_of(factory: async_sessionmaker, run_id: int) -> dict:
    async with factory() as session:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT status, finished_at, duration_ms, error FROM job_runs WHERE id = :i"
                    ),
                    {"i": run_id},
                )
            )
            .mappings()
            .one()
        )
    return dict(row)


class TestARunThatIsCancelled:
    """Issue #488: a rollout cancelled four jobs mid-pass and their rows stayed `running`
    for eleven days, because `asyncio.CancelledError` is not an `Exception`."""

    async def test_a_cancelled_run_is_closed_as_interrupted_and_still_cancels(self, factory):
        job_id = f"{PREFIX}cancelado"
        started = asyncio.Event()

        async def job():
            started.set()
            await asyncio.sleep(3600)

        wrapped = recording.recorded(factory, job_id, job)

        async def run():
            return await wrapped()

        task = asyncio.create_task(run())
        await asyncio.wait_for(started.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        row = await _row(factory, job_id)
        assert row["status"] == recording.INTERRUPTED_STATUS
        assert row["finished_at"] is not None, "the row must not stay open: that is the bug"
        assert row["error"] == recording.INTERRUPTED_ERROR
        assert row["duration_ms"] is not None

    async def test_a_cancel_that_lands_in_the_closing_write_still_closes_the_row_with_the_truth(
        self, factory, monkeypatch
    ):
        """THE case measured in pro (2026-10-08, traceback in the log): the jobs had
        finished and the shutdown's cancel arrived inside the closing UPDATE, at the
        connection pool's ping. The status is known there, so the retry writes `ok` and
        the detail — not «interrumpido»."""
        job_id = f"{PREFIX}cancelado_al_cerrar"
        real = recording._write_finish
        calls = {"n": 0}

        async def cancelled_once(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise asyncio.CancelledError
            return await real(*args, **kwargs)

        monkeypatch.setattr(recording, "_write_finish", cancelled_once)

        async def job():
            return {"hechas": 4}

        with pytest.raises(asyncio.CancelledError):
            await recording.recorded(factory, job_id, job)()

        row = await _row(factory, job_id)
        assert row["status"] == "ok", "the job finished: the row must not say otherwise"
        assert row["finished_at"] is not None
        assert row["detail"] == {"hechas": 4}
        assert row["error"] is None

    async def test_an_interrupted_run_is_not_a_failure_of_the_job(self, factory):
        """Not `error`: the watchdog counts `error` towards «falla desde hace 2 ejecuciones»
        and the service panel reads it as a provider that fails."""
        assert recording.INTERRUPTED_STATUS not in ("ok", "error")


class TestTheSweepOfTheRunsAPreviousProcessLeft:
    async def test_it_closes_only_the_jobs_it_is_told_to(self, factory):
        mine = await _open_row(factory, f"{PREFIX}barrido_mio", hours_ago=30)
        not_mine = await _open_row(factory, f"{PREFIX}barrido_ajeno", hours_ago=30)

        closed = await recording.close_interrupted(factory, job_ids=[f"{PREFIX}barrido_mio"])

        assert closed == [(mine, f"{PREFIX}barrido_mio")]
        row = await _status_of(factory, mine)
        assert row["status"] == recording.INTERRUPTED_STATUS
        assert row["error"] == recording.INTERRUPTED_ERROR
        assert row["finished_at"] is not None
        assert row["duration_ms"] is None, "when the process died is the one thing not known"
        assert (await _status_of(factory, not_mine))["status"] == "running"

    async def test_it_leaves_closed_runs_alone(self, factory):
        job_id = f"{PREFIX}barrido_cerrado"
        await recording.recorded(factory, job_id, _noop)()
        before = await _row(factory, job_id)

        assert await recording.close_interrupted(factory, job_ids=[job_id]) == []
        assert await _row(factory, job_id) == before

    async def test_an_empty_list_of_jobs_touches_nothing(self, factory):
        run_id = await _open_row(factory, f"{PREFIX}barrido_vacio", hours_ago=30)
        assert await recording.close_interrupted(factory, job_ids=[]) == []
        assert (await _status_of(factory, run_id))["status"] == "running"

    async def test_started_before_spares_a_run_of_this_very_process(self, factory):
        """The property the whole thing hangs on: a long job running in THIS process is
        never closed from under it."""
        job_id = f"{PREFIX}barrido_vivo"
        old = await _open_row(factory, job_id, hours_ago=5)
        alive = await _open_row(factory, job_id, hours_ago=0)
        process_started = datetime.now(tz=UTC) - timedelta(hours=1)

        closed = await recording.close_interrupted(
            factory, job_ids=[job_id], started_before=process_started
        )

        assert [c[0] for c in closed] == [old]
        assert (await _status_of(factory, alive))["status"] == "running"

    async def test_the_real_finish_of_a_run_that_was_alive_wins(self, factory):
        """A rollout that overlaps: the sweep closes a run the old process was still
        finishing, and the old process's own close lands afterwards. The truth replaces
        the provisional sentence."""
        job_id = f"{PREFIX}barrido_gana_el_real"
        run_id = await _open_row(factory, job_id, hours_ago=1)
        await recording.close_interrupted(factory, job_ids=[job_id])

        await recording._finish(factory, run_id, "ok", 1234, None, {"hechas": 3})

        row = await _status_of(factory, run_id)
        assert row["status"] == "ok"
        assert row["error"] is None
        assert row["duration_ms"] == 1234


async def _noop():
    return None
