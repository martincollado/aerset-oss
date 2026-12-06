# SPDX-License-Identifier: AGPL-3.0-or-later
"""The watchdog, against a real Postgres.

## Why against the database and not with a fake session

Because what has to be pinned here is what three queries return —one of them with
`row_number() OVER (PARTITION BY …)`— and a fake session answers whatever it is
told. Same lesson as `test_recording_db.py`: if the `assert` is about what was in
a column, it goes against the engine.

It skips when there is no database, it never passes in silence.

## What is checked, and why exactly that

The three checks share the same failure shape: **reporting too much**. A watchdog
that alerts on a lone failure, or on a job that has not yet run twice, or on a run
that has been open for ten minutes, is a watchdog that ends up being filtered out
— and then the real alert does not get read either. That is why every case has its
negative partner: it is asserted that it fires AND that it does NOT fire.

And one that is not about SQL: that the mail is not sent twice for the same thing.
It is the half that decides whether this is of any use by the second week.
"""

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from aerset_worker.jobs import watchdog
from aerset_worker.jobs.watchdog import (
    Alert,
    _due_to_notify,
    _failing,
    _previous_state,
    _silent,
    _stuck,
    build_platform_alert_email,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

#: Same criterion as `test_recording_db.py`: the invented `job_id`s carry a prefix
#: so the cleanup cannot take a real run of the local database with it.
PREFIX = "_test_watchdog_"

# No `pytestmark = pytest.mark.asyncio` on purpose: `asyncio_mode = "auto"` is
# already set in the root `pyproject.toml`, and half the tests here are
# synchronous — marking them all filled them with pytest warnings.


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


async def seed(factory, job_id: str, *, states: list[str], hours_ago: float = 1.0) -> None:
    """Closed runs, from the oldest to the most recent."""
    async with factory() as session:
        for i, state in enumerate(states):
            when = datetime.now(tz=UTC) - timedelta(hours=hours_ago + len(states) - i)
            await session.execute(
                text(
                    "INSERT INTO job_runs (job_id, started_at, finished_at, status, error) "
                    "VALUES (:j, :t, :t, :s, :e)"
                ),
                {
                    "j": job_id,
                    "t": when,
                    "s": state,
                    "e": "RuntimeError: se rompió" if state == "error" else None,
                },
            )
        await session.commit()


async def open_run(factory, job_id: str, *, hours_ago: float) -> int:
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


def keys(alerts: list[Alert]) -> set[str]:
    return {a.key for a in alerts}


# --- It fails twice in a row -------------------------------------------------


async def test_two_failures_in_a_row_alert(factory):
    """Issue #128's case: six nights of errors nobody saw."""
    job = f"{PREFIX}roto"
    await seed(factory, job, states=["ok", "error", "error"])

    async with factory() as session:
        alerts = await _failing(session)

    assert f"job_failing:{job}" in keys(alerts)
    alert = next(a for a in alerts if a.key == f"job_failing:{job}")
    # The exception's message travels in the mail: without it you have to go and
    # look up in the database what happened, which is the step this job exists to
    # remove.
    assert "se rompió" in alert.body
    assert job in alert.what_to_look_at


async def test_a_lone_failure_does_not_alert(factory):
    """One night with a bad network is not a breakdown. This is the case that
    decides whether the mail is still being read a month from now."""
    job = f"{PREFIX}intermitente"
    await seed(factory, job, states=["error", "ok"])

    async with factory() as session:
        assert f"job_failing:{job}" not in keys(await _failing(session))


async def test_a_job_that_got_fixed_stops_alerting(factory):
    """Counting «errores de los últimos siete días» would report it for six more
    days after it was fixed. The LAST runs are what is looked at, not the week."""
    job = f"{PREFIX}arreglado"
    await seed(factory, job, states=["error", "error", "ok", "ok"])

    async with factory() as session:
        assert f"job_failing:{job}" not in keys(await _failing(session))


async def test_a_single_run_is_not_a_pattern_yet(factory):
    job = f"{PREFIX}estreno"
    await seed(factory, job, states=["error"])

    async with factory() as session:
        assert f"job_failing:{job}" not in keys(await _failing(session))


# --- Silent ------------------------------------------------------------------


async def test_a_scheduled_job_with_no_recent_ok_alerts(factory):
    """The worst case of them all: the job that stopped being scheduled writes NO
    row at all, so the failure count does not see it. What is expected comes out
    of `worker_heartbeat.jobs`, which the heartbeat takes from the scheduler
    itself."""
    job = f"{PREFIX}callado"
    await seed(factory, job, states=["ok"], hours_ago=48)
    now = datetime.now(tz=UTC)

    async with factory() as session:
        alerts = await _silent(_with_jobs(session, [job]), now)

    assert f"job_silent:{job}" in keys(alerts)


async def test_a_job_that_ran_last_night_does_not_alert(factory):
    job = f"{PREFIX}puntual"
    await seed(factory, job, states=["ok"], hours_ago=3)
    now = datetime.now(tz=UTC)

    async with factory() as session:
        alerts = await _silent(_with_jobs(session, [job]), now)

    assert f"job_silent:{job}" not in keys(alerts)


async def test_a_job_that_has_never_run_is_the_most_serious(factory):
    """«Nunca» and «hace dos días» are not the same event: the first is usually a
    deployment that never got to start, and that is why it goes up to CRITICAL."""
    now = datetime.now(tz=UTC)
    job = f"{PREFIX}inedito"

    async with factory() as session:
        alerts = await _silent(_with_jobs(session, [job]), now)

    alert = next(a for a in alerts if a.key == f"job_silent:{job}")
    assert alert.severity == "CRITICAL"
    assert "nunca" in alert.body


async def test_a_freshly_registered_job_gets_its_first_cron_turn(factory):
    """Measured in pro on 2026-08-25: `job_alert_sweep` reached the cluster at
    08:01 UTC, four hours past its 03:45 fire time, and the watchdog mailed a
    CRITICAL «never ran» that evening for a job whose first turn was simply the
    next morning. A job with not one row in `job_runs` under a worker younger
    than the horizon is freshly REGISTERED, not broken."""
    now = datetime.now(tz=UTC)
    job = f"{PREFIX}recien_llegado"

    async with factory() as session:
        alerts = await _silent(_with_jobs(session, [job], worker_age_hours=5), now)

    assert f"job_silent:{job}" not in keys(alerts)


async def test_the_grace_is_for_the_unfired_and_not_for_the_failing(factory):
    """The probe that keeps the grace honest: a job that HAS rows — even pure
    failures — is firing and breaking, which is exactly what must keep
    alerting however young the worker is. Only the zero-rows case is grace."""
    now = datetime.now(tz=UTC)
    job = f"{PREFIX}roto_y_joven"
    await seed(factory, job, states=["error", "error"], hours_ago=30)

    async with factory() as session:
        alerts = await _silent(_with_jobs(session, [job], worker_age_hours=5), now)

    assert f"job_silent:{job}" in keys(alerts)


# --- Stuck -------------------------------------------------------------------


async def test_an_unclosed_run_alerts_with_its_row_number(factory):
    """Issue #126's trail, and also that of a process that died halfway. The alert
    carries `run_id`, which IS the row: the log and the table join up without
    guessing the minute."""
    run_id = await open_run(factory, f"{PREFIX}colgado", hours_ago=5)
    now = datetime.now(tz=UTC)

    async with factory() as session:
        alerts = await _stuck(session, now)

    alert = next(a for a in alerts if a.key == f"job_stuck:{run_id}")
    assert f"run_id:={run_id}" in alert.what_to_look_at


async def test_a_long_but_live_run_does_not_alert(factory):
    """The corpus ingestion takes more than an hour. Calling that «atascado»
    teaches people to ignore the word."""
    run_id = await open_run(factory, f"{PREFIX}trabajando", hours_ago=0.5)
    now = datetime.now(tz=UTC)

    async with factory() as session:
        assert f"job_stuck:{run_id}" not in keys(await _stuck(session, now))


# --- The runs of a process that is gone (issue #488) --------------------------


async def test_a_stuck_run_of_a_dead_process_is_closed_and_no_longer_alerts(factory):
    """Pro, 2026-10-19: four rows `running` since 2026-10-08, a reminder every 24 h."""
    job = f"{PREFIX}proceso_muerto"
    run_id = await open_run(factory, job, hours_ago=30)
    now = datetime.now(tz=UTC)

    closed = await watchdog.close_dead_runs(factory, now, now, job_ids=[job])

    assert [c[0] for c in closed] == [run_id]
    async with factory() as session:
        assert f"job_stuck:{run_id}" not in keys(await _stuck(session, now))
        status = (
            await session.execute(text("SELECT status FROM job_runs WHERE id = :i"), {"i": run_id})
        ).scalar_one()
    assert status == "unknown"


async def test_a_hung_run_of_this_process_keeps_alerting(factory):
    """It began AFTER the process did and is still open: that one is a fault of ours,
    and closing it would hide exactly what the alert is for."""
    job = f"{PREFIX}proceso_vivo_colgado"
    run_id = await open_run(factory, job, hours_ago=5)
    now = datetime.now(tz=UTC)
    process_started = now - timedelta(hours=8)

    assert await watchdog.close_dead_runs(factory, now, process_started, job_ids=[job]) == []
    async with factory() as session:
        assert f"job_stuck:{run_id}" in keys(await _stuck(session, now))


async def test_a_young_run_of_a_previous_process_waits_for_the_stuck_threshold(factory):
    """Older than the process but only ten minutes old: it may be an overlapping old pod
    still finishing it. The start-up sweep and the real close get their chance first."""
    job = f"{PREFIX}proceso_viejo_joven"
    run_id = await open_run(factory, job, hours_ago=0.2)
    now = datetime.now(tz=UTC)

    assert await watchdog.close_dead_runs(factory, now, now, job_ids=[job]) == []
    async with factory() as session:
        status = (
            await session.execute(text("SELECT status FROM job_runs WHERE id = :i"), {"i": run_id})
        ).scalar_one()
    assert status == "running"


def _with_jobs(session, jobs: list[str], *, worker_age_hours: float = 48.0):
    """The session, with `worker_heartbeat` answering whatever list it is asked for.

    `worker_heartbeat` is a single row with `CHECK (id = 1)`, so a second one
    cannot be seeded for a test without treading on the one belonging to the
    worker running on the machine. The session is wrapped and THAT query is
    intercepted, and only that one — the rest still goes to Postgres, which is
    where what is being checked lives.

    `worker_age_hours` defaults to OLDER than every horizon on purpose: the
    freshly-registered grace must be opted into by the tests that measure it,
    never handed silently to the ones that assert an alert fires.
    """
    started_at = datetime.now(tz=UTC) - timedelta(hours=worker_age_hours)

    class _Wrapped:
        async def execute(self, clause, params=None):
            if "worker_heartbeat" in str(clause):
                return _Beat(jobs, started_at)
            return await session.execute(clause, params or {})

    return _Wrapped()


class _Beat:
    def __init__(self, jobs: list[str], started_at: datetime) -> None:
        self._jobs = jobs
        self._started_at = started_at

    def first(self):
        return (self._jobs, self._started_at)


# --- The noise, which is the other half -------------------------------------


def test_the_same_alert_is_not_repeated_an_hour_later():
    now = datetime.now(tz=UTC)
    assert _due_to_notify(None, now) is True
    assert _due_to_notify((now - timedelta(hours=1)).isoformat(), now) is False


def test_an_alert_that_is_still_open_is_reminded_the_next_day():
    """The opposite risk: a three-week-old mail in a full inbox is
    indistinguishable from one that was never sent."""
    now = datetime.now(tz=UTC)
    assert _due_to_notify((now - timedelta(hours=25)).isoformat(), now) is True


def test_an_unreadable_state_sends_one_mail_too_many_and_never_one_too_few():
    """`recording.py` retries the close WITHOUT the detail if the detail fails, so
    this state can be lost. Losing it has to cost a repeated mail, never an alert
    that does not go out."""
    now = datetime.now(tz=UTC)
    assert _due_to_notify("no es una fecha", now) is True
    assert _previous_state(None) == {}
    assert _previous_state({"otra_cosa": 1}) == {}
    assert _previous_state({"abiertas": {"job_failing:x": "2026-08-11T00:00:00+00:00"}}) == {
        "job_failing:x": "2026-08-11T00:00:00+00:00"
    }


# --- The mail ----------------------------------------------------------------


def test_the_subject_says_which_environment_it_comes_from():
    """stg and pro send to the same mailbox. A mail that does not say where it
    comes from gets looked at twice or not at all."""
    msg = build_platform_alert_email(
        to="a@b.test", alerts=[_alert()], environment="pro", panel_url=""
    )
    assert "[pro]" in msg.subject
    assert "Aerset" in msg.subject


def test_the_footer_of_a_repeating_alert_says_it_repeats_and_a_one_off_says_it_does_not():
    """The watchdog's alerts repeat every 24 h while open; a new ENAIRE service is an
    event, told once. The footer says which, in the text part and in the HTML."""
    repeating = build_platform_alert_email(
        to="a@b.test", alerts=[_alert()], environment="pro", panel_url=""
    )
    once = build_platform_alert_email(
        to="a@b.test",
        alerts=[replace(_alert(), repeats=False)],
        environment="pro",
        panel_url="",
    )
    for message, says_repeat in ((repeating, True), (once, False)):
        for part in (message.body, message.html or ""):
            flat = " ".join(part.replace("&nbsp;", " ").split())
            assert ("repite cada 24 h" in flat) is says_repeat, flat[-400:]
    assert "sola vez por novedad" in once.body and "sola vez por novedad" in (once.html or "")
    assert "una vez por hora" in repeating.body and "una vez por hora" not in once.body


def test_the_mail_carries_what_to_look_at_and_not_only_what_happened():
    msg = build_platform_alert_email(
        to="a@b.test", alerts=[_alert()], environment="pro", panel_url=""
    )
    assert 'job_id:="storage_sweep"' in msg.body
    assert msg.html and "job_id" in msg.html


def test_with_no_panel_url_there_is_no_button_to_anywhere():
    """Same criterion as the expiry mail: a button to `localhost` from production
    is worse than having no button."""
    without_url = build_platform_alert_email(
        to="a@b.test", alerts=[_alert()], environment="pro", panel_url=""
    )
    assert without_url.html and "Abrir Operación" not in without_url.html
    with_url = build_platform_alert_email(
        to="a@b.test",
        alerts=[_alert()],
        environment="pro",
        panel_url="https://backoffice.operator.example.com/",
    )
    assert with_url.html and "https://backoffice.operator.example.com/operacion" in with_url.html


def test_the_exceptions_message_is_escaped():
    """`body` comes out of the `error` column, that is to say from an exception's
    `str()`."""
    msg = build_platform_alert_email(
        to="a@b.test",
        alerts=[_alert(body="<script>alert(1)</script>")],
        environment="pro",
        panel_url="",
    )
    assert msg.html and "<script>" not in msg.html


async def test_with_no_recipient_it_does_not_blow_up_and_says_so():
    """An empty `OWNER_EMAIL` leaves the watchdog mute, so it has to be written
    down. What it can NOT do is raise: the `job_runs` row and the `platform_alert`
    lines are already in place, and losing the whole job over the secondary
    channel would invert `mail.py`'s rule."""

    class _Settings:
        owner_email = ""
        backoffice_url = ""
        mail_backend = "console"
        mail_region = ""
        mail_sender = ""
        mail_configuration_set = ""

    assert await watchdog._notify([_alert()], _Settings(), environment="pro") is False


def _alert(**changes) -> Alert:
    base: dict[str, Any] = {
        "key": "job_failing:storage_sweep",
        "severity": "CRITICAL",
        "title": "«storage_sweep» falla desde hace 2 ejecuciones",
        "body": "RuntimeError: se rompió",
        "what_to_look_at": '{namespace="aerset"} job_id:="storage_sweep" | sort by (_time desc)',
    }
    return Alert(**{**base, **changes})
