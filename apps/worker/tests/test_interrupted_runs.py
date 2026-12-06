# SPDX-License-Identifier: AGPL-3.0-or-later
"""The two PRODUCTION paths that close the runs a dead process left open (issue #488).

`test_recording_db.py` and `test_watchdog.py` pin the pieces with job ids of their own.
What they cannot pin is the call the worker really makes: `close_interrupted(factory)`
with NO list of jobs (at start-up, before the scheduler runs) and `watch(...,
process_started_at=…)` over the whole ledger. Both close every matching row of the
table, which is exactly why they run in a `job_runs` of this file's own — a schema
that `private_queue_factory` builds from `public`'s definition and drops on the way out
— and never in the shared one.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from aerset_worker import recording
from aerset_worker.jobs import watchdog
from sqlalchemy import text

from tests.conftest import private_queue_factory


@pytest_asyncio.fixture
async def ledger():
    async with private_queue_factory(
        prefix="runs",
        tables=("job_runs",),
        # The worker's ledger: no tenant, no RLS (migration 0025). Declared, not assumed.
        unprotected=("job_runs",),
        doors=(),
        probes=("SELECT 1 FROM job_runs LIMIT 0",),
        reason="Postgres sin la migración 0025",
    ) as owned:
        yield owned


async def _open(ledger, job_id: str, *, hours_ago: float) -> int:
    async with ledger() as session:
        run_id = (
            await session.execute(
                text(
                    "INSERT INTO job_runs (job_id, started_at, status) "
                    "VALUES (:j, :t, 'running') RETURNING id"
                ),
                {"j": job_id, "t": datetime.now(tz=UTC) - timedelta(hours=hours_ago)},
            )
        ).scalar_one()
        await session.commit()
    return run_id


async def _status(ledger, run_id: int) -> tuple[str, Any]:
    async with ledger() as session:
        row = (
            await session.execute(
                text("SELECT status, finished_at FROM job_runs WHERE id = :i"), {"i": run_id}
            )
        ).one()
    return row[0], row[1]


async def test_the_startup_sweep_closes_every_open_run_without_a_list_of_jobs(ledger):
    """What `main.py` calls. Four queue jobs registered AFTER the scheduler starts are in
    that table too, which is why production passes no list."""
    ids = [
        await _open(ledger, job, hours_ago=h)
        for job, h in (("catalog_models", 270), ("dji_import", 270), ("service_health", 0.02))
    ]
    async with ledger() as session:
        await session.execute(
            text(
                "INSERT INTO job_runs (job_id, started_at, finished_at, status) "
                "VALUES ('watchdog', now() - interval '3 hours', now(), 'ok')"
            )
        )
        await session.commit()

    closed = await recording.close_interrupted(ledger)

    assert sorted(c[0] for c in closed) == sorted(ids)
    for run_id in ids:
        status, finished = await _status(ledger, run_id)
        assert status == recording.INTERRUPTED_STATUS and finished is not None
    async with ledger() as session:
        assert (
            await session.execute(text("SELECT status FROM job_runs WHERE job_id = 'watchdog'"))
        ).scalar_one() == "ok", "a run that closed by itself is not touched"


class _Settings:
    owner_email = ""
    backoffice_url = ""
    mail_backend = "console"
    mail_region = ""
    mail_sender = ""
    mail_configuration_set = ""
    environment = "test"


@pytest.fixture
def no_mail(monkeypatch):
    async def fake_notify(alerts, settings, *, environment):
        return False

    monkeypatch.setattr(watchdog, "_notify", fake_notify)
    monkeypatch.setattr(watchdog, "get_settings", lambda: _Settings())


async def test_the_watchdog_closes_a_dead_processs_run_instead_of_reminding_about_it(
    ledger, no_mail
):
    dead = await _open(ledger, "catalog_models", hours_ago=30)
    process_started = datetime.now(tz=UTC) - timedelta(minutes=5)

    result = await watchdog.watch(ledger, process_started_at=process_started)

    assert result["cerradas"] == [dead]
    assert f"job_stuck:{dead}" not in result["abiertas"]
    assert (await _status(ledger, dead))[0] == recording.INTERRUPTED_STATUS


async def test_the_watchdog_keeps_alerting_on_a_hung_run_of_its_own_process(ledger, no_mail):
    """Started AFTER this process did and open for 5 h: a job of ours that hangs."""
    hung = await _open(ledger, "history_export", hours_ago=5)
    process_started = datetime.now(tz=UTC) - timedelta(hours=8)

    result = await watchdog.watch(ledger, process_started_at=process_started)

    assert result["cerradas"] == []
    assert f"job_stuck:{hung}" in result["abiertas"]
    assert (await _status(ledger, hung))[0] == "running"


async def test_without_a_process_start_the_watchdog_only_looks(ledger, no_mail):
    """The default, and what every existing test of the three checks relies on."""
    run_id = await _open(ledger, "catalog_models", hours_ago=30)

    result = await watchdog.watch(ledger)

    assert f"job_stuck:{run_id}" in result["abiertas"]
    assert (await _status(ledger, run_id))[0] == "running"
