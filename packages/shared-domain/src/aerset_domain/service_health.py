# SPDX-License-Identifier: AGPL-3.0-or-later
"""How we check that a service we depend on is answering — and how we read the answer.

The owner's request (2026-10-01): «un panel de status que compruebe cada x tiempo
la conexión a esas APIs o servicios, por si hay caídas o degradación». WHAT we
depend on is the catalog (`services_catalog.py`); this module is the HOW: the kinds
of probe, the pure functions that turn an answer into `ok` / `degraded` / `down`,
and the hysteresis that decides when a reading is worth a mail. The I/O lives in
the worker (`apps/worker/.../jobs/service_health.py`); nothing here opens a socket.

## The rule every probe obeys: the CHEAPEST call, never one that costs money

A probe runs every five minutes, from one process, forever. So:

- **A paid service is read from its PUBLIC status page** (`STATUSPAGE`: the
  `/api/v2/status.json` that Atlassian Statuspage and incident.io both serve;
  `GCP_INCIDENTS`; `APPLE_DEVELOPER`) — never by spending a token, a character or a
  geocode to see whether it answers.
- **A free public service is touched with its smallest request** (`HTTP`): a `HEAD`,
  a metadata document (`?f=json` of an ArcGIS service), a `/ok`, a style JSON. No
  query that does work on the other side.
- **A provider whose terms limit how often we may ask is not probed at all**: its
  health is READ from the worker job that already talks to it (`WORKER_JOB`).
  CelesTrak puts in its firewall an IP that keeps asking, so the probe of CelesTrak
  is the last runs of `gnss_elements`, never a request of its own.
- **No probe carries a credential.** `assert_safe_url` refuses a URL with a key or a
  token in it, and the worker sends no `Authorization`. «Reachable without a key»
  (a 401/403/404 from the service's own host) is what an unauthenticated probe can
  honestly assert, and the panel says that is what it asserts.

## What each status means, written once

- `ok` — the probe got the answer that means «working», in time.
- `degraded` — it answered, but slow (over `slow_ms`), or its status page reports a
  minor incident or maintenance, or a worker job that talks to it failed once.
- `down` — no answer (timeout, connection refused, TLS), a 5xx, an answer that is
  not what «working» looks like (an ArcGIS 200 with an `error` body), or a status
  page reporting a FULL outage (`critical` / `major_outage`).

**A status page is the vendor's own word, and it lags.** That is why the panel
says which kind of probe produced each light (`verdict_source`: «según su página
de estado»), and why ONLY our OWN measurements (`HTTP`, `WORKER_JOB`) can ever
open a mail: whatever a status page says — degraded, down, unreadable — is shown
and never mailed (`mails()`). Measured in pro on 2026-10-08: Cloudflare's GLOBAL
page said «Partial System Outage» (indicator `major`) for four days straight —
some point of presence somewhere is always rerouted — and mailed the owner every
day. A global indicator is not a statement about the part of the product we use,
so Statuspage `major` ("Partial System Outage") is `degraded`; and a provider
we use through a few components (Cloudflare) is judged by THOSE components
(`read_statuspage_components`), not by the page's headline.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

import httpx2


class HealthStatus(StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    DOWN = "down"


#: Worst first. `worst()` and the panel's ordering read this one tuple.
SEVERITY_ORDER: tuple[HealthStatus, ...] = (
    HealthStatus.DOWN,
    HealthStatus.DEGRADED,
    HealthStatus.OK,
)


class ProbeKind(StrEnum):
    STATUSPAGE = "statuspage"
    HTTP = "http"
    GCP_INCIDENTS = "gcp_incidents"
    APPLE_DEVELOPER = "apple_developer"
    WORKER_JOB = "worker_job"


class VerdictSource(StrEnum):
    """Whose word a light is."""

    #: The vendor's own status page / incident feed: shown, never mailed.
    PROVIDER = "provider"
    #: Our own measurement against the real endpoint, or our own worker job.
    OWN = "own"


#: The kinds that read what the PROVIDER says about itself.
PROVIDER_KINDS: frozenset[ProbeKind] = frozenset(
    {ProbeKind.STATUSPAGE, ProbeKind.GCP_INCIDENTS, ProbeKind.APPLE_DEVELOPER}
)


def verdict_source(kind: ProbeKind | str) -> VerdictSource:
    """Whose word a reading is, from the kind stored in `service_checks.probe`.

    A string that is not a probe kind (the job writes `none` for a service without a
    probe) is not a provider's word.
    """
    try:
        return VerdictSource.PROVIDER if ProbeKind(kind) in PROVIDER_KINDS else VerdictSource.OWN
    except ValueError:
        return VerdictSource.OWN


def mails(kind: ProbeKind | str) -> bool:
    """Whether a sustained bad reading of this kind of probe may open a mail.

    Only our own measurements. A status page that says `down`, one that times out
    and one that changed shape are all the VENDOR's page, not a measurement of the
    endpoint we call — shown on `/estado`, never mailed.
    """
    return verdict_source(kind) is VerdictSource.OWN


#: How the panel names each kind of probe, so a light always says whose word it is.
PROBE_KIND_LABELS: dict[ProbeKind, str] = {
    ProbeKind.STATUSPAGE: "página de estado del proveedor",
    ProbeKind.HTTP: "llamada propia sin credencial",
    ProbeKind.GCP_INCIDENTS: "incidencias públicas de Google Cloud",
    ProbeKind.APPLE_DEVELOPER: "estado público de Apple Developer",
    ProbeKind.WORKER_JOB: "trabajo del worker que ya lo llama",
}

#: The default cadence. `SERVICE_HEALTH_INTERVAL_S` in the worker overrides it for
#: every probe whose own `interval_s` is not longer.
DEFAULT_INTERVAL_S = 300
#: Rows older than this are deleted by the job: the panel reads 24 h and 7 d.
RETENTION_DAYS = 8
#: Consecutive non-ok readings before the watchdog mails. Three at five minutes is
#: a quarter of an hour: one bad minute of somebody else's network does not wake
#: anybody, a sustained outage does. `SERVICE_HEALTH_ALERT_AFTER` overrides it.
DEFAULT_ALERT_AFTER = 3
#: A probe that takes longer than this is `degraded` even if it answered well.
DEFAULT_SLOW_MS = 3000
#: Hard ceiling of a probe. Over it, `down`.
TIMEOUT_S = 10.0
#: Longest `detail` the table accepts (`ck_service_checks_detail`, migration 0153).
DETAIL_MAX = 300

#: Seconds waited before each retry of a probe whose connection was reset, so four
#: attempts in all over ten seconds (issue #488). Measured in pro on 2026-10-19 from the
#: api pod: the Catastro (`ovc.catastro.meh.es`) resets between one in ten and one in
#: three of the connections that come out of the cluster's NAT address — TLS completes, the request is
#: sent, the answer is a TCP reset — with 0 of 40 from the owner's laptop, and the resets
#: come in bursts of a second or two (see `aerset_api/cadastre.py`, which asks the same
#: way). A reading that was one burst is not an outage; an outage fails all four.
RETRY_PAUSES_S: tuple[float, ...] = (1.0, 3.0, 6.0)


def is_transient(exc: BaseException) -> bool:
    """Whether a failed GET/HEAD is worth asking again: a connection that broke.

    A transport error that is not a timeout (`ReadError`, `ConnectError`,
    `RemoteProtocolError`…). **Timeouts are not retried**: they already cost the whole
    ceiling (`TIMEOUT_S`), a second wait would double the time of a pass for a service
    that is simply slow or gone, and a reset — the failure measured — answers at once.
    An HTTP status is not retried either: a 5xx is an answer.
    """
    return isinstance(exc, httpx2.TransportError) and not isinstance(exc, httpx2.TimeoutException)


#: Who we are, in every probe's `User-Agent`: a provider that wants to complain has
#: an address, and it is the company's, never a person's.
USER_AGENT = "Aerset-health/1.0 (+https://aerset.com; info@aerset.com)"


@dataclass(frozen=True)
class Probe:
    """One way of asking «are you there?». Pure data: the worker does the asking."""

    kind: ProbeKind
    #: The URL asked. Empty only for `WORKER_JOB`.
    url: str = ""
    method: str = "GET"
    #: Status codes that mean «answering». Empty = anything below 500, which is the
    #: honest reading of an unauthenticated call to an authenticated API: a 401
    #: from the right host is the host answering.
    expect_status: tuple[int, ...] = ()
    #: Text the body must contain (e.g. Sanity's `PONG`). Empty = not checked.
    expect_text: str = ""
    #: ArcGIS answers a missing service with HTTP 200 and `{"error": …}`
    #: (`docs/DEPENDENCIAS-EXTERNAS.md`, the ENAIRE section): the body is read.
    arcgis: bool = False
    #: `GCP_INCIDENTS` / `APPLE_DEVELOPER`: which products of the page are ours.
    #: `STATUSPAGE`: with names, the URL is `/api/v2/components.json` and ONLY those
    #: components are judged (`read_statuspage_components`); without, the headline.
    products: tuple[str, ...] = ()
    #: `WORKER_JOB`: the `job_runs.job_id` whose last runs ARE this health.
    job_id: str = ""
    #: `WORKER_JOB`: hours without an `ok` before the job reads as `down`.
    job_horizon_h: int = 26
    #: Minimum seconds between two checks of this probe.
    interval_s: int = DEFAULT_INTERVAL_S
    slow_ms: int = DEFAULT_SLOW_MS

    def __post_init__(self) -> None:
        if self.kind is ProbeKind.WORKER_JOB:
            if not self.job_id:
                raise ValueError("a WORKER_JOB probe needs the job it reads")
        else:
            assert_safe_url(self.url)
        if self.kind is ProbeKind.STATUSPAGE and bool(self.products) != self.url.endswith(
            "/components.json"
        ):
            raise ValueError(
                "a STATUSPAGE probe with components reads components.json, and only it"
            )
        if self.method not in ("GET", "HEAD"):
            raise ValueError(f"a probe only reads: {self.method} is not GET or HEAD")


@dataclass(frozen=True)
class ProbeResult:
    status: HealthStatus
    latency_ms: int | None = None
    http_status: int | None = None
    detail: str | None = None

    def __post_init__(self) -> None:
        if self.detail is not None and len(self.detail) > DETAIL_MAX:
            object.__setattr__(self, "detail", self.detail[: DETAIL_MAX - 1] + "…")


_SECRET_IN_URL = re.compile(r"(?i)([?&](api_?key|key|token|access_token|secret|sig)=)|(//[^/]*@)")


def assert_safe_url(url: str) -> None:
    """A probe URL is public and carries nothing: https, no credential, no userinfo."""
    if not url.startswith("https://"):
        raise ValueError(f"a probe goes over https: {url!r}")
    if _SECRET_IN_URL.search(url):
        raise ValueError(f"a probe URL must not carry a credential: {url!r}")


def worst(statuses: Iterable[HealthStatus]) -> HealthStatus:
    seen = set(statuses)
    for s in SEVERITY_ORDER:
        if s in seen:
            return s
    return HealthStatus.OK


# --- reading an answer ------------------------------------------------------


def _clip(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= DETAIL_MAX else text[: DETAIL_MAX - 1] + "…"


def unreadable(
    why: str, latency_ms: int | None = None, http_status: int | None = None
) -> ProbeResult:
    """A PROVIDER's status page we could not read (timeout, 5xx, not JSON, another shape).

    `degraded`, never `down`: it says nothing about the endpoint we call, only that
    the vendor's page did not answer us. It is shown with that sentence and never
    mailed (`mails()`).
    """
    return ProbeResult(
        HealthStatus.DEGRADED, latency_ms, http_status, _clip(f"no se pudo leer su estado: {why}")
    )


def read_http(probe: Probe, status_code: int, body: str, latency_ms: int) -> ProbeResult:
    """A plain call to the service's own host."""
    ok_code = status_code in probe.expect_status if probe.expect_status else status_code < 500
    if not ok_code:
        return ProbeResult(HealthStatus.DOWN, latency_ms, status_code, f"HTTP {status_code}")
    if probe.expect_text and probe.expect_text not in body:
        return ProbeResult(
            HealthStatus.DOWN,
            latency_ms,
            status_code,
            f"HTTP {status_code} sin «{probe.expect_text}» en la respuesta",
        )
    if probe.arcgis:
        try:
            payload = json.loads(body)
        except ValueError:
            return ProbeResult(
                HealthStatus.DOWN, latency_ms, status_code, "ArcGIS no devolvió JSON"
            )
        if isinstance(payload, dict) and "error" in payload:
            err = payload["error"] if isinstance(payload["error"], dict) else {}
            return ProbeResult(
                HealthStatus.DOWN,
                latency_ms,
                status_code,
                _clip(
                    f"ArcGIS contesta 200 con error: {err.get('message') or err.get('code') or 'sin mensaje'}"
                ),
            )
    if latency_ms > probe.slow_ms:
        return ProbeResult(
            HealthStatus.DEGRADED, latency_ms, status_code, f"lento: {latency_ms} ms"
        )
    return ProbeResult(HealthStatus.OK, latency_ms, status_code, None)


#: Statuspage / incident.io `status.indicator` → our reading. The indicator's own
#: descriptions are `minor` = «Minor Service Outage», `major` = «Partial System
#: Outage», `critical` = «Major System Outage»: only the last one is a full outage.
#: `major` was `down` until 2026-10-08, and Cloudflare's global page sat on it for
#: four days (some PoP is always rerouted) and mailed the owner each morning.
_INDICATORS: dict[str, HealthStatus] = {
    "none": HealthStatus.OK,
    "minor": HealthStatus.DEGRADED,
    "maintenance": HealthStatus.DEGRADED,
    "major": HealthStatus.DEGRADED,
    "critical": HealthStatus.DOWN,
}


def read_statuspage(
    payload: Any, latency_ms: int | None = None, http_status: int | None = None
) -> ProbeResult:
    """`/api/v2/status.json`: `{"status": {"indicator": …, "description": …}}`.

    An indicator we do not know is `degraded` with its word, never `ok`: a
    vocabulary that changed is something to look at, not a green light.
    """
    status = payload.get("status") if isinstance(payload, Mapping) else None
    if not isinstance(status, Mapping) or not isinstance(status.get("indicator"), str):
        return unreadable("no tiene la forma esperada", latency_ms, http_status)
    indicator = status["indicator"]
    reading = _INDICATORS.get(indicator, HealthStatus.DEGRADED)
    description = status.get("description") or indicator
    return ProbeResult(
        reading,
        latency_ms,
        http_status,
        None if reading is HealthStatus.OK else _clip(str(description)),
    )


#: Statuspage `components[].status` → our reading. `major_outage` is the only full
#: outage; a partial one, degraded performance and maintenance are `degraded`.
_COMPONENT_STATUSES: dict[str, HealthStatus] = {
    "operational": HealthStatus.OK,
    "degraded_performance": HealthStatus.DEGRADED,
    "partial_outage": HealthStatus.DEGRADED,
    "under_maintenance": HealthStatus.DEGRADED,
    "major_outage": HealthStatus.DOWN,
}


def read_statuspage_components(
    payload: Any,
    names: Sequence[str],
    latency_ms: int | None = None,
    http_status: int | None = None,
) -> ProbeResult:
    """`/api/v2/components.json`: judge ONLY the components named `names`.

    For a provider whose headline is about a product far bigger than the part we
    use (Cloudflare: 300+ points of presence, dozens of products). The match is by
    the component's name EXACTLY as the vendor publishes it, skipping group
    headers (`group: true`, e.g. «Europe»), and a name that is not there is
    `degraded` and SAID — a renamed component is something to look at, not a
    green light. An unknown status word is `degraded` with the word.
    """
    components = payload.get("components") if isinstance(payload, Mapping) else None
    if not isinstance(components, list):
        return unreadable("components.json no tiene la forma esperada", latency_ms, http_status)
    found: dict[str, list[str]] = {}
    for component in components:
        if not isinstance(component, Mapping) or component.get("group"):
            continue
        name = component.get("name")
        if isinstance(name, str) and name in names:
            found.setdefault(name, []).append(str(component.get("status")))
    hits: list[tuple[HealthStatus, str]] = []
    for name in names:
        if name not in found:
            hits.append((HealthStatus.DEGRADED, f"no aparece el componente «{name}»"))
            continue
        for word in found[name]:
            reading = _COMPONENT_STATUSES.get(word, HealthStatus.DEGRADED)
            if reading is not HealthStatus.OK:
                known = word in _COMPONENT_STATUSES
                hits.append((reading, f"{name}: {word}" if known else f"{name}: estado «{word}»"))
    if not hits:
        return ProbeResult(HealthStatus.OK, latency_ms, http_status, None)
    return ProbeResult(
        worst(h[0] for h in hits), latency_ms, http_status, _clip("; ".join(h[1] for h in hits))
    )


def read_gcp_incidents(
    payload: Any,
    products: Sequence[str],
    latency_ms: int | None = None,
    http_status: int | None = None,
) -> ProbeResult:
    """`status.cloud.google.com/incidents.json`: OPEN incidents (no `end`) on our products.

    `high` severity is `down`; anything else open on one of ours is `degraded`.
    """
    if not isinstance(payload, list):
        return unreadable("incidents.json no es una lista", latency_ms, http_status)
    wanted = {p.casefold() for p in products}
    hits: list[tuple[HealthStatus, str]] = []
    for incident in payload:
        if not isinstance(incident, Mapping) or incident.get("end"):
            continue
        names = {str(incident.get("service_name", "")).casefold()}
        for product in incident.get("affected_products") or []:
            if isinstance(product, Mapping):
                names.add(str(product.get("title", "")).casefold())
        if not names & wanted:
            continue
        reading = HealthStatus.DOWN if incident.get("severity") == "high" else HealthStatus.DEGRADED
        hits.append(
            (
                reading,
                str(incident.get("external_desc") or incident.get("service_name") or "incidencia"),
            )
        )
    if not hits:
        return ProbeResult(HealthStatus.OK, latency_ms, http_status, None)
    reading = worst(h[0] for h in hits)
    return ProbeResult(reading, latency_ms, http_status, _clip("; ".join(h[1] for h in hits)))


def read_apple_developer(
    text: str,
    services: Sequence[str],
    latency_ms: int | None = None,
    http_status: int | None = None,
) -> ProbeResult:
    """Apple's developer status: JSONP (`jsonCallback({...});`) with `services[].events`.

    An event that is not resolved on one of OUR services counts; `Outage` is `down`.
    """
    start, end = text.find("{"), text.rfind("}")
    try:
        payload = json.loads(text[start : end + 1]) if start >= 0 and end > start else None
    except ValueError:
        payload = None
    if not isinstance(payload, Mapping) or not isinstance(payload.get("services"), list):
        return unreadable("el estado de Apple no tiene la forma esperada", latency_ms, http_status)
    wanted = {s.casefold() for s in services}
    hits: list[tuple[HealthStatus, str]] = []
    for service in payload["services"]:
        if (
            not isinstance(service, Mapping)
            or str(service.get("serviceName", "")).casefold() not in wanted
        ):
            continue
        for event in service.get("events") or []:
            if (
                not isinstance(event, Mapping)
                or str(event.get("eventStatus", "")).lower() == "resolved"
            ):
                continue
            reading = (
                HealthStatus.DOWN
                if str(event.get("statusType", "")).lower() == "outage"
                else HealthStatus.DEGRADED
            )
            hits.append(
                (
                    reading,
                    f"{service.get('serviceName')}: {event.get('statusType') or 'incidencia'}",
                )
            )
    if not hits:
        return ProbeResult(HealthStatus.OK, latency_ms, http_status, None)
    return ProbeResult(
        worst(h[0] for h in hits), latency_ms, http_status, _clip("; ".join(h[1] for h in hits))
    )


@dataclass(frozen=True)
class JobRun:
    status: str
    started_at: datetime
    error: str | None = None


def read_worker_job(runs: Sequence[JobRun], now: datetime, horizon_h: int) -> ProbeResult:
    """A provider read through the worker job that already talks to it.

    `runs` newest first. Two errors in a row is `down` (the watchdog's own
    threshold for a job); one is `degraded`; no `ok` inside the horizon is `down`;
    a job that never ran is `degraded` with that said — it is not an outage of the
    provider, and it is not green either.
    """
    finished = [r for r in runs if r.status in ("ok", "error")]
    if not finished:
        return ProbeResult(
            HealthStatus.DEGRADED, detail="el trabajo aún no ha terminado ninguna pasada"
        )
    if len(finished) >= 2 and finished[0].status == finished[1].status == "error":
        return ProbeResult(
            HealthStatus.DOWN,
            detail=_clip(f"dos pasadas seguidas fallidas: {finished[0].error or ''}"),
        )
    last_ok = next((r for r in finished if r.status == "ok"), None)
    if last_ok is None or now - last_ok.started_at > timedelta(hours=horizon_h):
        return ProbeResult(HealthStatus.DOWN, detail=f"sin una pasada correcta en {horizon_h} h")
    if finished[0].status == "error":
        return ProbeResult(
            HealthStatus.DEGRADED,
            detail=_clip(f"la última pasada falló: {finished[0].error or ''}"),
        )
    return ProbeResult(HealthStatus.OK)


def read_failure(exc: BaseException) -> ProbeResult:
    """No answer at all. The class name, never the message: a message can carry a URL."""
    name = type(exc).__name__
    text = str(exc).lower()
    # A name that did not resolve is told apart because it is so often OURS: measured
    # from a laptop on 2026-10-01, the LAN resolver failed `dev.dji.com` three times
    # in a row while the host answered fine — a single «down» the hysteresis absorbs.
    if any(
        w in text
        for w in ("nodename", "name or service not known", "getaddrinfo", "name resolution")
    ):
        return ProbeResult(HealthStatus.DOWN, None, None, f"no se resolvió el nombre (DNS, {name})")
    if "timeout" in name.lower() or "timed out" in text:
        return ProbeResult(
            HealthStatus.DOWN, None, None, f"sin respuesta en {int(TIMEOUT_S)} s ({name})"
        )
    return ProbeResult(HealthStatus.DOWN, None, None, f"sin respuesta ({name})")


# --- hysteresis -------------------------------------------------------------


@dataclass(frozen=True)
class Sustained:
    status: HealthStatus
    since: datetime
    readings: int
    detail: str | None = field(default=None)


def sustained(
    readings: Sequence[tuple[HealthStatus, datetime, str | None]], n: int
) -> Sustained | None:
    """Whether the last `n` readings (newest first) are ALL bad.

    `down` only if all `n` are `down`; otherwise `degraded`. Fewer than `n`
    readings asserts nothing: a service checked twice has no pattern yet.
    """
    if n < 1 or len(readings) < n:
        return None
    last = readings[:n]
    if any(r[0] is HealthStatus.OK for r in last):
        return None
    status = (
        HealthStatus.DOWN if all(r[0] is HealthStatus.DOWN for r in last) else HealthStatus.DEGRADED
    )
    return Sustained(status=status, since=last[-1][1], readings=n, detail=last[0][2])
