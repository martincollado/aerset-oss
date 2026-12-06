# SPDX-License-Identifier: AGPL-3.0-or-later
"""The watchdog: it looks at what the worker did and mails if something is wrong.

## Why it exists, with the cases that paid for it

`job_runs` (migration 0025) has been recording every run ever since, and the
back office's panel paints it whole from `metrics.py::_operations`. What was
missing was not the DATUM: it was somebody finding out without opening a screen.

- **The orphan sweep failed six times running in production** and it was found
  by reading a column, not by an alert (issue #128). Six rows with
  `status = 'error'`, one per night, waiting for it to occur to somebody to
  look.
- And before that, four days of `margin_report` and `storage_sweep` with the row
  in `running` for ever because the closing write could not be made (issue
  #126). The panel showed «en ejecución» and that reads as «it is working».

Both are the same failure: **a correct datum nobody is going to look for**. This
job is the half that pushes.

## What it does NOT watch, and it matters to know

**It cannot say the worker is dead**, because it runs INSIDE the worker. A
downed process does not send its own obituary; that is answered by
`worker_heartbeat` from outside, and from outside only the back office's panel
and Kubernetes' rules (`infra/monitoring/`) look. Writing a heartbeat check
here would be theatre: it would always come out green.

Nor does it watch the HTTP requests. The API's 500s live in the log, not in this
database, and bringing them here would mean the product querying a log store that
is borrowed infrastructure, in another cluster and with another
credential. That half is watched where the data already is; see
`infra/monitoring/README.md`, which writes the whole frontier.

## The thresholds, and why each one is that one

An alert that fires all the time stops being looked at, and this repository
already has the example: the sweep said `error` daily over a missing dependency.
So every number down here has to be able to defend itself.

- **Two failures running**, not one. One is a night with the network bad or a
  provider's 503; the second is already a pattern. With this, the six nights of
  issue #128 would have warned on the second.
- **26 hours with no `ok`** for a daily job. The bare 24 turn any delay —a
  deployment at the cron's hour, a `mistrigger`— into a false alert. It is the
  only one that catches the worst case of all: the job that stopped being
  scheduled, which writes no row at all and therefore does not show up in the
  failure count.
- **Two hours in `running`.** The panel uses one hour (`metrics.py`), and here
  it is doubled on purpose: that is a figure on a screen somebody is looking at,
  and this mails. The corpus ingestion is the longest thing this worker does and
  it goes past the hour.

## The state lives in the PREVIOUS run, and not in a new table

Not to send the same mail every hour, one has to remember what has been warned
about already. That could be a `platform_alerts` table, and it is not: this job
goes through `recorded()`, so its `detail` is a `jsonb` column that is already
written on every turn and already kept. Storing the list of open alerts there is
free, is read with a three-line `SELECT` and —what really matters— leaves in
`job_runs` the history of WHAT the watchdog saw at each moment, next to that of
the jobs it watches.

What is lost: if the detail's `UPDATE` fails, `recording.py` retries without it
and the state goes. The consequence is **one repeated mail**, never one lost,
which is the correct side to fail on.

**An alert that resolves sends no mail.** `platform_alert_resolved` is recorded
and it keeps quiet. An «it is fixed now» nobody answered is the kind of message
that teaches people to filter the sender; the current state can always be looked
at on the panel.

**And it repeats at 24 hours if it is still open**, because the opposite risk
also exists: a three-week-old mail in a full inbox is indistinguishable from one
that was never sent.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.mail import Message, build_mailer
from aerset_domain.mail_template import bullet_list, button, callout, note, paragraph, shell
from aerset_worker.recording import close_interrupted
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

#: Consecutive failures past which it stops being bad luck. See the thresholds
#: section of the docstring.
CONSECUTIVE_FAILURES = 2

#: With no `ok` in this time, a daily job has been quiet for too long. With
#: margin over the 24 so a deployment at the cron's hour does not warn.
DEFAULT_SILENCE_HOURS = 26

#: The same idea for a job that runs once a week: seven days plus the two hours
#: of slack, so a deployment at the cron's hour on Monday does not warn.
WEEKLY_SILENCE_HOURS = 7 * 24 + 2

#: Exceptions to the horizon above, per job. **A job that is not daily and is
#: not here generates a false alert every day**, which is exactly what this file
#: exists to prevent: if you add a weekly one, add it here.
SILENCE_HOURS: dict[str, int] = {
    # This one, which runs every hour.
    "watchdog": 3,
    # The DJI import, which runs every five minutes (#242). One hour is twelve
    # missed turns — enough that a restart or a slow pass says nothing, and
    # short enough that an import queue silently stuck is not discovered a day
    # later by the person who uploaded a record and got no answer. Leaving it on
    # the daily default would have been the second of those.
    "dji_import": 1,
    # The WEEKLY jobs (Mondays, `day_of_week="mon"` in `main.py`). A week
    # plus the same two-hour slack the daily default carries: 7 x 24 + 2. This is
    # the exact false alert the docstring above warns about, and it fired in pro
    # on 2026-09-15 — both had finished fine on Monday 2026-09-14 and the watchdog
    # measured them against the daily horizon. `test_watchdog.py` now crosses
    # this table with the `day_of_week` triggers of `main.py`, in both directions.
    "training_currency": WEEKLY_SILENCE_HOURS,
    "spot_suggestions": WEEKLY_SILENCE_HOURS,
    # ENAIRE's directories, Mondays at 08:05 (2026-10-19). Weekly like the two above.
    "enaire_services_watch": WEEKLY_SILENCE_HOURS,
}

#: A run longer than this without closing is not working: it is dead.
STUCK_HOURS = 2

#: How often an alert that is still open repeats.
REMINDER_HOURS = 24

#: Margin between «started before this process» and the clock. `started_at` is written by
#: the DATABASE's `now()` and `PROCESS_STARTED_AT` by the pod's. Measured in pro on
#: 2026-10-19 they differ by 3-6 ms (a `started_at` against the `job_started` log line of
#: the same run, round trip included), so 30 s is generous on purpose: a run is only called
#: a previous process's when it began clearly earlier than the one that is looking.
PROCESS_SKEW = timedelta(seconds=30)


@dataclass(frozen=True)
class Alert:
    """One concrete alert. `key` is what identifies it between runs.

    `what_to_look_at` is not decoration: an alert that only says something is
    happening forces the context to be rebuilt from scratch, and that is exactly
    the time this job exists to save. It carries the exact query or screen.
    """

    key: str
    severity: str
    title: str
    body: str
    what_to_look_at: str
    #: Whether the channel repeats this alert while it stays open. The watchdog's own
    #: do (every 24 h); a one-off EVENT, like a new ENAIRE service, does not — and the
    #: footer of the mail has to say which, because «se repite cada 24 h» under a notice
    #: that will never come again teaches the reader to wait for it.
    repeats: bool = True


def _silence_hours(job_id: str) -> int:
    return SILENCE_HOURS.get(job_id, DEFAULT_SILENCE_HOURS)


def _log_search(job_id: str) -> str:
    """The query that leads from the alert to that job's log lines.

    It is literal on purpose, so it can be pasted. `job_id` is the field that
    ties `job_context()` to everything the job writes, including the SQLAlchemy
    and httpx2 lines that come out from its depths.
    """
    return f'{{namespace="aerset"}} job_id:="{job_id}" | sort by (_time desc)'


# --- The three checks -------------------------------------------------------


async def _failing(session: Any) -> list[Alert]:
    """Jobs whose latest runs were all errors.

    The last `CONSECUTIVE_FAILURES` of EACH job are looked at with a window, and not
    «how many errors were there this week»: a job that failed twice on Monday
    and has been fine ever since is not a fault, and counting it that way would
    denounce it for six days.
    """
    rows = (
        (
            await session.execute(
                text(
                    "SELECT job_id, "
                    "       count(*) FILTER (WHERE status = 'error') AS fallos, "
                    "       count(*) AS vistas, "
                    "       min(error) FILTER (WHERE error IS NOT NULL) AS ejemplo, "
                    "       max(started_at) AS ultima "
                    "FROM ("
                    "  SELECT job_id, status, error, started_at, "
                    "         row_number() OVER (PARTITION BY job_id "
                    "                            ORDER BY started_at DESC) AS n "
                    "  FROM job_runs WHERE finished_at IS NOT NULL"
                    ") AS ult "
                    "WHERE n <= :cuantas GROUP BY job_id"
                ),
                {"cuantas": CONSECUTIVE_FAILURES},
            )
        )
        .mappings()
        .all()
    )
    alerts = []
    for row in rows:
        # `vistas < cuantas` is a job that has not run enough times yet. No
        # alert: there is no pattern to assert yet.
        if row["vistas"] < CONSECUTIVE_FAILURES or row["fallos"] < CONSECUTIVE_FAILURES:
            continue
        job_id = row["job_id"]
        alerts.append(
            Alert(
                key=f"job_failing:{job_id}",
                severity="CRITICAL",
                title=f"«{job_id}» falla desde hace {CONSECUTIVE_FAILURES} ejecuciones",
                body=f"Última: {row['ultima']:%d/%m/%Y %H:%M} UTC. {row['ejemplo'] or ''}".strip(),
                what_to_look_at=_log_search(job_id),
            )
        )
    return alerts


async def _silent(session: Any, now: datetime) -> list[Alert]:
    """Scheduled jobs with no recent successful run.

    The list of what IS EXPECTED comes out of `worker_heartbeat.jobs`, which the
    heartbeat takes from the scheduler itself. It is the only thing that tells
    «there was no work to do» from «the job stopped being scheduled»: both write
    zero rows and zero errors.
    """
    beat = (
        await session.execute(text("SELECT jobs, started_at FROM worker_heartbeat WHERE id = 1"))
    ).first()
    if beat is None:
        # With no heartbeat there is no list of what is expected, so nothing can
        # be asserted to be missing. A dead worker is denounced by Kubernetes,
        # not by this.
        return []

    runs = (
        (
            await session.execute(
                text(
                    "SELECT job_id, max(started_at) FILTER (WHERE status = 'ok') AS ultimo_ok "
                    "FROM job_runs GROUP BY job_id"
                )
            )
        )
        .mappings()
        .all()
    )
    last_ok = {row["job_id"]: row["ultimo_ok"] for row in runs}
    ever_ran = {row["job_id"] for row in runs}

    alerts = []
    for job_id in sorted(beat[0] or []):
        horizon = _silence_hours(job_id)
        last = last_ok.get(job_id)
        if last is not None and now - last < timedelta(hours=horizon):
            continue
        if (
            job_id not in ever_ran
            and beat[1] is not None
            and now - beat[1] < timedelta(hours=horizon)
        ):
            # A job with not ONE row in `job_runs` — not even a failure — under
            # a worker younger than the horizon is not broken: it is freshly
            # REGISTERED, and its first cron time may simply not have arrived
            # yet. Without this, every deploy that ships a new job wakes the
            # owner with a CRITICAL «never ran» before the job ever had a turn
            # (measured in pro, 2026-08-25: `job_alert_sweep` deployed at 08:01
            # UTC, four hours past its 03:45 fire time — CRITICAL that evening,
            # self-resolving the next morning). The trade-off is written down:
            # a job that never fires across restarts younger than the horizon
            # stays silent here — a crash-looping worker is the platform side's
            # to denounce (`started_at` moves on every restart on purpose), and
            # a job that fails rather than not-firing has rows and alerts
            # through `_failing` as always.
            continue
        when = f"{last:%d/%m/%Y %H:%M} UTC" if last else "nunca"
        alerts.append(
            Alert(
                key=f"job_silent:{job_id}",
                severity="CRITICAL" if last is None else "WARN",
                title=f"«{job_id}» lleva más de {horizon} h sin terminar bien",
                body=f"Última ejecución correcta: {when}.",
                what_to_look_at=_log_search(job_id),
            )
        )
    return alerts


async def _stuck(session: Any, now: datetime) -> list[Alert]:
    """Runs that started and never wrote their ending.

    `finished_at IS NULL` with some age is the trace of a process that died
    mid-task — or of issue #126's failure, where the job finished fine and the
    closing write could not be made. Both read the same from outside and both
    have to be looked at.

    What reaches here is what is NOT a dead process's: `watch` closes those first
    (`close_dead_runs`), so an interrupted run no longer comes back every 24 h.
    """
    rows = (
        (
            await session.execute(
                text(
                    "SELECT id, job_id, started_at FROM job_runs "
                    "WHERE finished_at IS NULL AND started_at < :corte "
                    "ORDER BY started_at"
                ),
                {"corte": now - timedelta(hours=STUCK_HOURS)},
            )
        )
        .mappings()
        .all()
    )
    return [
        Alert(
            key=f"job_stuck:{row['id']}",
            severity="WARN",
            title=f"«{row['job_id']}» lleva sin cerrar desde {row['started_at']:%d/%m %H:%M} UTC",
            body="La fila de `job_runs` sigue en «running». O el proceso murió a "
            "mitad, o el cierre no se pudo escribir (issue #126).",
            # By `run_id` and not by job: it is the concrete run, and that
            # number IS the row, so the log and the table join with no guessing.
            what_to_look_at=f'{{namespace="aerset"}} run_id:={row["id"]}',
        )
        for row in rows
    ]


async def close_dead_runs(
    factory: async_sessionmaker,
    now: datetime,
    process_started_at: datetime,
    *,
    job_ids: Collection[str] | None = None,
) -> list[tuple[int, str]]:
    """Close the stuck runs that belong to a process that is no longer there.

    The backstop of the start-up sweep (`main.py`), for the case it cannot see: a rollout
    that overlaps (a drain or an eviction starts the new pod while the old one is still
    terminating, which is the exception to the singleton that `Recreate` does not give
    away) and an old process killed after the new one had already swept. A run that is
    open for `STUCK_HOURS` AND began before THIS process did cannot be this process's: it
    is a dead one's, and reminding about it every 24 h for ever is noise (issue #488).
    One that began after this process started and is still open is the other case —
    a job of ours that hangs — and keeps alerting, because that one IS a fault.
    """
    cutoff = min(process_started_at - PROCESS_SKEW, now - timedelta(hours=STUCK_HOURS))
    return await close_interrupted(factory, job_ids=job_ids, started_before=cutoff)


# --- The mail ---------------------------------------------------------------


def build_platform_alert_email(
    *, to: str, alerts: list[Alert], environment: str, panel_url: str = ""
) -> Message:
    """The platform alert, for US and not for a customer.

    It goes through the same branded template as the other four mails even
    though it is internal, and not to save a file: the shared contract of
    `test_mail_builders.py` —plain-text part, subject naming the product, none
    of the dead palette— holds here just the same, and a template outside that
    contract is a template with no contract.

    The subject carries the environment up front because stg and pro send to the
    same inbox, and a mail that does not say where it comes from gets looked at
    twice or not at all.
    """
    worst = "CRITICAL" if any(a.severity == "CRITICAL" for a in alerts) else "WARN"
    how_many = "1 aviso" if len(alerts) == 1 else f"{len(alerts)} avisos"
    subject = f"Aerset [{environment}] · {how_many} de plataforma"

    lines = [f"Aerset [{environment}] — {how_many} de plataforma.", ""]
    for a in alerts:
        lines += [f"[{a.severity}] {a.title}", f"  {a.body}", f"  Mirar: {a.what_to_look_at}", ""]
    once = all(not a.repeats for a in alerts)
    if once:
        lines += [
            "Esto lo manda un trabajo del worker al detectar una novedad. Se manda una",
            "sola vez por novedad: no se repite ni avisa cuando deja de serlo.",
        ]
    else:
        lines += [
            "Esto lo manda el vigilante del worker una vez por hora. Un aviso se",
            "repite cada 24 h mientras siga abierto y se calla solo cuando deja de",
            "estarlo.",
        ]
    body = "\n".join(lines)

    blocks = [
        paragraph(
            f"El vigilante ha encontrado <strong>{how_many}</strong> "
            f"en <strong>{environment}</strong>."
        )
    ]
    for a in alerts:
        blocks.append(callout(severity=a.severity, title=a.severity, text=a.title))
        # `paragraph` takes HTML as it is and this comes out of the `error`
        # column, which carries an exception's message — text from outside.
        blocks.append(paragraph(escape(a.body)))
        blocks.append(bullet_list([f"Mirar: {a.what_to_look_at}"]))
    if panel_url:
        blocks.append(button(href=f"{panel_url.rstrip('/')}/operacion", label="Abrir Operación"))
    blocks.append(
        note(
            "Recibes esto porque eres quien opera Aerset. Este aviso se manda una "
            "sola vez por novedad: no se repite, para que un correo de aquí "
            "siempre signifique algo."
            if once
            else "Recibes esto porque eres quien opera Aerset. Un aviso se repite "
            "cada 24&nbsp;h mientras siga abierto; cuando se resuelve no se manda "
            "nada, para que un correo de aquí siempre signifique algo."
        )
    )

    html = shell(
        preheader=alerts[0].title,
        kicker=f"{worst} · {environment}",
        title=how_many.capitalize() + " de plataforma",
        content="\n".join(blocks),
    )
    return Message(to=to, subject=subject, body=body, html=html)


# --- The job ----------------------------------------------------------------


def _previous_state(detail: dict[str, Any] | None) -> dict[str, str]:
    """`{key: notificado_en_iso}` from the previous turn.

    Any shape that is not recognised reads as «there was nothing», which makes
    one mail too many go out and never one too few.
    """
    if not isinstance(detail, dict):
        return {}
    open_alerts = detail.get("abiertas")
    if not isinstance(open_alerts, dict):
        return {}
    return {k: v for k, v in open_alerts.items() if isinstance(k, str) and isinstance(v, str)}


async def watch(
    factory: async_sessionmaker, process_started_at: datetime | None = None
) -> dict[str, Any]:
    now = datetime.now(tz=UTC)
    settings = get_settings()

    closed: list[tuple[int, str]] = []
    if process_started_at is not None:
        # BEFORE the checks, so a row of a dead process never becomes an alert. A failure
        # to write is not the watchdog's: the checks below still run (and would alert).
        try:
            closed = await close_dead_runs(factory, now, process_started_at)
        except Exception as exc:
            log.warning("watchdog_close_dead_failed", error=str(exc)[:300])

    async with factory() as session:
        previous = _previous_state(
            (
                await session.execute(
                    text(
                        "SELECT detail FROM job_runs WHERE job_id = 'watchdog' "
                        "AND status = 'ok' ORDER BY started_at DESC LIMIT 1"
                    )
                )
            ).scalar_one_or_none()
        )
        alerts = [
            *await _failing(session),
            *await _silent(session, now),
            *await _stuck(session, now),
        ]

    for key in previous.keys() - {a.key for a in alerts}:
        log.info("platform_alert_resolved", alert=key)

    to_send = [a for a in alerts if _due_to_notify(previous.get(a.key), now)]
    open_alerts = {
        a.key: (now.isoformat() if a in to_send else previous.get(a.key, now.isoformat()))
        for a in alerts
    }

    for a in alerts:
        # Every alert leaves its line even if the mail does not go out: it is
        # what lets one reconstruct afterwards when something started, and what
        # keeps this job useful if the mail falls over.
        log.warning(
            "platform_alert",
            alert=a.key,
            severity=a.severity,
            title=a.title,
            is_new=a in to_send,
        )

    sent = await _notify(to_send, settings, environment=settings.environment)
    log.info("watchdog_done", open_alerts=len(alerts), notified=len(to_send), mail_sent=sent)
    return {
        "abiertas": open_alerts,
        "avisadas": [a.key for a in to_send],
        "mail_sent": sent,
        "cerradas": [run_id for run_id, _job in closed],
    }


def _due_to_notify(notified_at: str | None, now: datetime) -> bool:
    if notified_at is None:
        return True
    try:
        when = datetime.fromisoformat(notified_at)
    except ValueError:
        # An unreadable value is treated as «not warned». One mail too many.
        return True
    return now - when >= timedelta(hours=REMINDER_HOURS)


async def _notify(alerts: list[Alert], settings: Any, *, environment: str) -> bool:
    """Send the mail. Returns whether it went out.

    **It never raises.** A failure here cannot bring the watchdog down: the
    `job_runs` row and the `platform_alert` lines are already written, and
    losing the whole job over the secondary channel would invert `mail.py`'s
    rule.
    """
    if not alerts:
        return False
    recipient = settings.owner_email.strip()
    if not recipient:
        log.warning("watchdog_no_recipient", hint="OWNER_EMAIL vacío", alerts=len(alerts))
        return False
    try:
        mailer = build_mailer(
            settings.mail_backend,
            region=settings.mail_region,
            sender=settings.mail_sender,
            configuration_set=settings.mail_configuration_set,
        )
        message = build_platform_alert_email(
            to=recipient,
            alerts=alerts,
            environment=environment,
            panel_url=settings.backoffice_url.strip(),
        )
        return await mailer.send(message)
    except Exception as exc:  # pragma: no cover — the network, not the logic
        log.error("watchdog_mail_failed", error=str(exc)[:300])
        return False
