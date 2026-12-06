# SPDX-License-Identifier: AGPL-3.0-or-later
"""Is every service we depend on answering? One pass every five minutes.

The half of `/estado` that measures. The catalog says WHAT we depend on and HOW
each one is asked (`aerset_domain/services_catalog.py`, `service_health.py`);
this job asks, writes one `service_checks` row per probe (migration 0153) and
deletes what is older than the panel reads. A SUSTAINED bad reading becomes a mail
through the WATCHDOG's channel — its `Alert`, its mail builder, its open/remind/close
state machine — in `alert_sustained` below. Only OUR measurements can: a vendor's
status page (statuspage, GCP, Apple) is shown on `/estado` and never mailed.

## Why the worker and not the API

One process, one cadence, one egress. A probe inside the API would run once per
replica and per environment and would put a third party's slowness on the pod
that answers pilots. The worker is a singleton (replicas: 1) and already the
process that talks to providers on a schedule (CelesTrak, OurAirports).

## What it costs, which is the point

Nothing billed, by construction: every probe is a public status page, a `HEAD` or
a metadata document, and none carries a credential (`service_health.Probe`
refuses one). Measured from a laptop on 2026-10-01 and 2026-10-08: the heaviest
probes are Google Cloud's `incidents.json` (~170 KB) and Cloudflare's
`components.json` (~176 KB, read instead of its global indicator), which is why
they ask every 15 minutes and not every 5; the rest are under 26 KB, most under 1 KB.

## A probe never takes the pass down

Each probe is its own `try`. A provider that hangs costs its own timeout
(`TIMEOUT_S`) and nothing else; probes run concurrently (`CONCURRENCY`), so one
slow host does not delay the rest. The pass closes `ok` even if half the world
is down — the outage is the DATA, not a failure of the job — and only a failure
to WRITE closes it `error`, which is what the watchdog already reads.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain import service_health as sh
from aerset_domain.services_catalog import Service
from aerset_domain.services_inventory import SERVICES
from aerset_worker.jobs.watchdog import Alert, _due_to_notify, _notify, _previous_state
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

#: How many probes in flight at once. Enough that ~40 probes finish well inside a
#: pass; few enough that the worker does not open a burst of sockets at once.
CONCURRENCY = 8
TIMEOUT = httpx2.Timeout(sh.TIMEOUT_S, connect=5.0)
#: A probe is due when its last check is older than its interval minus this, so a
#: pass that fires a few seconds early does not skip a five-minute probe.
DUE_SLACK_S = 30
#: How many runs of a job a `WORKER_JOB` probe reads.
JOB_RUNS_READ = 5
#: An alert that closed less than this ago and opens AGAIN is a flap, and the re-open
#: sends no mail (issue #488): a service that keeps going down and up is already known.
#: Six hours is a working morning: long enough that a front that resets a third of the
#: connections all day mails once, short enough that an outage the next day is news.
FLAP_WINDOW = timedelta(hours=6)
#: …but a re-opened alert that STAYS open this long is not a flap: it mails as new. This
#: is what keeps the quiet from hiding a real outage. **The clock starts when the alert
#: OPENS, not when the outage does**, and opening already costs `SERVICE_HEALTH_ALERT_AFTER`
#: bad readings (three at the Catastro's 15 minutes: up to 45 min after it went down), so
#: the total is that plus this: 45 min + 1 h = under the two hours the owner asked for. At
#: two hours here an outage that began within six hours of a flap would have mailed at
#: 2 h 45 and a two-hour one never (`test_an_outage_at_the_real_cadence_…`).
FLAP_ESCALATE = timedelta(hours=1)


def due_services(
    last_checked: dict[str, datetime], now: datetime, interval_s: int
) -> list[Service]:
    """The services whose probe is due. `interval_s` is the floor for every probe."""
    due = []
    for service in SERVICES:
        if service.probe is None:
            continue
        every = max(service.probe.interval_s, interval_s)
        last = last_checked.get(service.id)
        if last is None or now - last >= timedelta(seconds=every - DUE_SLACK_S):
            due.append(service)
    return due


def _failure(probe: sh.Probe, exc: BaseException) -> sh.ProbeResult:
    """No answer. From OUR endpoint that is `down`; from a vendor's status page it is
    only that the page did not answer us (`degraded`, shown, never mailed)."""
    result = sh.read_failure(exc)
    if sh.mails(probe.kind):
        return result
    return sh.unreadable(result.detail or type(exc).__name__)


async def _request(
    client: httpx2.AsyncClient, probe: sh.Probe, pauses: Sequence[float]
) -> tuple[httpx2.Response, int]:
    """The probe's GET/HEAD, asked again after each pause if the connection BROKE.

    Only for a call of our own (`sh.mails`): a vendor's status page that resets us says
    nothing about the vendor, and the reading is `degraded` and never mailed anyway.
    Retries are for idempotent reads — a probe only ever reads (`Probe.__post_init__`) —
    and only for what `sh.is_transient` calls transient. The reading that is stored is
    the LAST attempt's: an outage fails all of them, a flap of the Catastro's front
    (issue #488) does not. Returns the response and the latency of THAT attempt: the
    pauses are not the service being slow.
    """
    retries = list(pauses) if sh.mails(probe.kind) else []
    while True:
        started = time.monotonic()
        try:
            response = await client.request(probe.method, probe.url)
            return response, int((time.monotonic() - started) * 1000)
        except Exception as exc:  # the network, any of it
            if not retries or not sh.is_transient(exc):
                raise
            pause = retries.pop(0)
            log.info(
                "service_probe_retry",
                host=httpx2.URL(probe.url).host,
                error=type(exc).__name__,
                pause_s=pause,
            )
            await asyncio.sleep(pause)


async def _probe_http(client: httpx2.AsyncClient, probe: sh.Probe) -> sh.ProbeResult:
    try:
        response, latency = await _request(client, probe, sh.RETRY_PAUSES_S)
    except Exception as exc:  # the network, any of it
        return _failure(probe, exc)
    body = "" if probe.method == "HEAD" else response.text
    if probe.kind is sh.ProbeKind.HTTP:
        return sh.read_http(probe, response.status_code, body, latency)
    if response.status_code >= 400:
        # The VENDOR'S page answering badly is not the vendor's service answering badly.
        return sh.unreadable(f"HTTP {response.status_code}", latency, response.status_code)
    if probe.kind is sh.ProbeKind.APPLE_DEVELOPER:
        result = sh.read_apple_developer(body, probe.products, latency, response.status_code)
    else:
        try:
            payload: Any = json.loads(body)
        except ValueError:
            return sh.unreadable("la respuesta no es JSON", latency, response.status_code)
        if probe.kind is sh.ProbeKind.STATUSPAGE and probe.products:
            result = sh.read_statuspage_components(
                payload, probe.products, latency, response.status_code
            )
        elif probe.kind is sh.ProbeKind.STATUSPAGE:
            result = sh.read_statuspage(payload, latency, response.status_code)
        else:
            result = sh.read_gcp_incidents(payload, probe.products, latency, response.status_code)
    if result.status is sh.HealthStatus.OK and latency > probe.slow_ms:
        return sh.ProbeResult(
            sh.HealthStatus.DEGRADED, latency, response.status_code, f"lento: {latency} ms"
        )
    return result


async def _probe_job(session: Any, probe: sh.Probe, now: datetime) -> sh.ProbeResult:
    rows = (
        await session.execute(
            text(
                "SELECT status, started_at, error FROM job_runs WHERE job_id = :job "
                "ORDER BY started_at DESC LIMIT :n"
            ),
            {"job": probe.job_id, "n": JOB_RUNS_READ},
        )
    ).all()
    runs = [sh.JobRun(status=r[0], started_at=r[1], error=r[2]) for r in rows]
    return sh.read_worker_job(runs, now, probe.job_horizon_h)


async def check_services(
    factory: async_sessionmaker, client: httpx2.AsyncClient | None = None
) -> dict[str, Any]:
    settings = get_settings()
    now = datetime.now(tz=UTC)
    async with factory() as session:
        last = {
            row[0]: row[1]
            for row in (
                await session.execute(
                    text(
                        "SELECT service_id, max(checked_at) FROM service_checks GROUP BY service_id"
                    )
                )
            ).all()
        }
    due = due_services(last, now, settings.service_health_interval_s)

    own_client = client is None
    if client is None:
        client = httpx2.AsyncClient(
            timeout=TIMEOUT, follow_redirects=False, headers={"user-agent": sh.USER_AGENT}
        )
    gate = asyncio.Semaphore(CONCURRENCY)

    async def one(service: Service) -> tuple[Service, sh.ProbeResult]:
        probe = service.probe
        assert probe is not None
        async with gate:
            try:
                if probe.kind is sh.ProbeKind.WORKER_JOB:
                    async with factory() as session:
                        return service, await _probe_job(session, probe, now)
                return service, await _probe_http(client, probe)
            except Exception as exc:  # never the pass: the reading
                log.warning(
                    "service_probe_crashed", service_id=service.id, error=type(exc).__name__
                )
                return service, _failure(probe, exc)

    try:
        results = await asyncio.gather(*(one(s) for s in due))
    finally:
        if own_client:
            await client.aclose()

    counts = {s.value: 0 for s in sh.HealthStatus}
    async with factory() as session:
        for service, result in results:
            counts[result.status.value] += 1
            await session.execute(
                text(
                    "INSERT INTO service_checks "
                    "(service_id, checked_at, status, latency_ms, http_status, probe, detail) "
                    "VALUES (:s, :at, :st, :lat, :code, :probe, :detail)"
                ),
                {
                    "s": service.id,
                    "at": now,
                    "st": result.status.value,
                    "lat": result.latency_ms,
                    "code": result.http_status,
                    "probe": service.probe.kind.value if service.probe else "none",
                    "detail": result.detail,
                },
            )
            if result.status is not sh.HealthStatus.OK:
                # A line per bad reading, so the log carries the series too. No URL
                # and no body: the detail is already the short, safe sentence.
                log.warning(
                    "service_unhealthy",
                    service_id=service.id,
                    status=result.status.value,
                    http_status=result.http_status,
                    latency_ms=result.latency_ms,
                    detail=result.detail,
                )
        purged = (
            await session.execute(
                text("DELETE FROM service_checks WHERE checked_at < :cut"),
                {"cut": now - timedelta(days=sh.RETENTION_DAYS)},
            )
        ).rowcount
        await session.commit()

    alerts = await alert_sustained(factory, now, settings)
    log.info("service_health_done", checked=len(results), purged=purged, **counts)
    return {"checked": len(results), "purged": purged, **counts, **alerts}


# --- the half that pushes ---------------------------------------------------


def alert_for(service: Service, reading: sh.Sustained) -> Alert | None:
    """The watchdog's `Alert` for a sustained bad reading, or `None` if it is not one.

    Without noise, which is the owner's condition: only services whose catalog
    entry says `alert`, only after `n` consecutive bad readings (`sh.sustained`),
    and ONLY from OUR measurement (`sh.mails`: a plain call to the service, or the
    worker job that already talks to it). What a vendor's status page says about
    itself — minor, partial, major, unreadable — is shown on the panel and never
    mailed, whatever the severity of the word: measured in pro on 2026-10-08,
    Cloudflare's global «Partial System Outage» was read as `down` for 864 checks
    in a row and mailed the owner four mornings running. The gate is on the KIND of
    probe, not on the status, so old `down` rows written by a status page under the
    previous rule cannot open an alert either.
    """
    if not service.alert or service.probe is None or not sh.mails(service.probe.kind):
        return None
    severity = "CRITICAL" if reading.status is sh.HealthStatus.DOWN else "WARN"
    word = "caído" if reading.status is sh.HealthStatus.DOWN else "degradado"
    return Alert(
        key=f"service_{reading.status.value}:{service.id}",
        severity=severity,
        title=f"{service.name}: {word} en las últimas {reading.readings} comprobaciones",
        body=(
            f"Desde {reading.since:%d/%m %H:%M} UTC. {reading.detail or ''} "
            f"Si cae: {service.degradation}"
        ).strip(),
        what_to_look_at=(
            f"/estado del panel · {service.status_page or 'sin página de estado oficial'} · "
            f'{{namespace="aerset"}} service_id:="{service.id}" | sort by (_time desc)'
        ),
    )


def _iso_map(detail: Any, field: str) -> dict[str, str]:
    """`{key: iso_time}` out of one field of the previous pass's detail; anything else is `{}`."""
    if not isinstance(detail, dict):
        return {}
    value = detail.get(field)
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if isinstance(k, str) and isinstance(v, str)}


def _age(iso: str, now: datetime) -> timedelta | None:
    try:
        return now - datetime.fromisoformat(iso)
    except ValueError:
        return None


@dataclass(frozen=True)
class AlertPlan:
    """What one pass does with the alerts it sees, and the state to hand to the next."""

    #: To mail now.
    to_send: list[Alert]
    #: `{key: when it was last mailed}` — the watchdog's own `abiertas`.
    open: dict[str, str]
    #: `{key: when it re-opened}`: open, but a flap — no mail yet (see `FLAP_ESCALATE`).
    quiet: dict[str, str]
    #: `{key: when it closed}`, kept `FLAP_WINDOW` so a re-open can be recognised.
    closed: dict[str, str]
    #: Keys that were open last pass and are not now.
    resolved: set[str]


def plan_alerts(alerts: list[Alert], previous_detail: Any, now: datetime) -> AlertPlan:
    """Open, remind, close — and keep quiet about a flap (issue #488).

    The watchdog's rule is «mail once, remind every 24 h, say nothing when it resolves».
    For a service that comes and goes that mails at EVERY re-open: the Catastro, in pro,
    opened and mailed eight times in a week (2026-10-13 x3, 10-15, 10-16, 10-19 x3) though 79 % of
    its readings were fine (531 ok of 671). So an
    alert that opens within `FLAP_WINDOW` of having closed is recorded as `quiet` and
    mails nothing — until it has stayed open `FLAP_ESCALATE` (one hour), when it
    mails as if new.
    **An outage is never hidden by this**: it is unbroken, so the first alert mails when
    it opens (the previous one closed long ago, or never existed) and a flap that turns
    into an outage mails an hour after it opens. The cost is the other direction: the
    alert of an outage that follows a flap by less than six hours is an hour late.
    """
    open_prev = _previous_state(previous_detail)
    quiet_prev = _iso_map(previous_detail, "silenciadas")
    closed_prev = _iso_map(previous_detail, "cerradas")
    current = {a.key for a in alerts}

    resolved = (open_prev.keys() | quiet_prev.keys()) - current
    closed = {
        k: v
        for k, v in closed_prev.items()
        if k not in current and (age := _age(v, now)) is not None and age < FLAP_WINDOW
    }
    closed.update({k: now.isoformat() for k in resolved})

    to_send: list[Alert] = []
    still_open: dict[str, str] = {}
    quiet: dict[str, str] = {}
    for a in alerts:
        key = a.key
        if key in open_prev:
            if _due_to_notify(open_prev[key], now):
                to_send.append(a)
            else:
                still_open[key] = open_prev[key]
        elif key in quiet_prev:
            age = _age(quiet_prev[key], now)
            if age is None or age >= FLAP_ESCALATE:
                to_send.append(a)
            else:
                quiet[key] = quiet_prev[key]
        elif (
            key in closed_prev
            and (age := _age(closed_prev[key], now)) is not None
            and (age < FLAP_WINDOW)
        ):
            quiet[key] = now.isoformat()
        else:
            to_send.append(a)
    for a in to_send:
        still_open[a.key] = now.isoformat()
    return AlertPlan(to_send, still_open, quiet, closed, resolved)


async def alert_sustained(
    factory: async_sessionmaker, now: datetime, settings: Any
) -> dict[str, Any]:
    """Open, remind and close alerts — the watchdog's state machine, its mail.

    The state lives in THIS job's previous `detail` (`abiertas`), the watchdog's
    own trick: no new table, a repeated mail at worst and never a lost one. A
    resolved alert sends nothing (`platform_alert_resolved` is logged), and an open
    one repeats every 24 h. The mail is `build_platform_alert_email`, so a service
    that falls reads like a job that fails: same subject, same inbox.

    One thing the watchdog's alerts do not have: **a flap sends no new mail** (`plan_alerts`,
    issue #488). The Catastro fell and recovered all day in pro and mailed at every fall.
    """
    n = max(1, settings.service_health_alert_after)
    async with factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT service_id, status, checked_at, detail FROM ("
                    "  SELECT service_id, status, checked_at, detail, row_number() OVER "
                    "    (PARTITION BY service_id ORDER BY checked_at DESC, id DESC) AS k "
                    "  FROM service_checks WHERE checked_at > :since"
                    ") AS last WHERE k <= :n ORDER BY service_id, checked_at DESC"
                ),
                {"since": now - timedelta(days=1), "n": n},
            )
        ).all()
        previous_detail = (
            await session.execute(
                text(
                    "SELECT detail FROM job_runs WHERE job_id = 'service_health' "
                    "AND status = 'ok' ORDER BY started_at DESC LIMIT 1"
                )
            )
        ).scalar_one_or_none()
    readings: dict[str, list[tuple[sh.HealthStatus, datetime, str | None]]] = {}
    for service_id, status, checked_at, detail in rows:
        readings.setdefault(service_id, []).append((sh.HealthStatus(status), checked_at, detail))

    alerts: list[Alert] = []
    for service in SERVICES:
        reading = sh.sustained(readings.get(service.id, []), n)
        if reading is None:
            continue
        alert = alert_for(service, reading)
        if alert is not None:
            alerts.append(alert)

    plan = plan_alerts(alerts, previous_detail, now)
    for key in plan.resolved:
        log.info("platform_alert_resolved", alert=key)
    for key in plan.quiet:
        log.info("platform_alert_flap_quiet", alert=key)
    for a in alerts:
        log.warning(
            "platform_alert",
            alert=a.key,
            severity=a.severity,
            title=a.title,
            is_new=a in plan.to_send,
        )
    sent = await _notify(plan.to_send, settings, environment=settings.environment)
    return {
        "abiertas": plan.open,
        "silenciadas": plan.quiet,
        "cerradas": plan.closed,
        "avisadas": [a.key for a in plan.to_send],
        "mail_sent": sent,
    }
