# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tell the owner, ONCE, when ENAIRE publishes a service we do not know (2026-10-19).

Weekly, Mondays. It lists two ArcGIS directories — `ENP` (the natural spaces, and the
TEST service for the future environmental zones) and `NSF_SRV` (where the UAS layer we
read lives) — and compares them with the set written in the code
(`aerset_domain/enaire_services.py`). A new service, and above all one called
«medioambient…» without «prueba», means the environmental UAS zones of art. 37 of RD
517/2024 may have been published: the rule `PROTECTED_AREA_AUTH` and the copy about
natural spaces are due a reread. The reasoning, the measurements and what is NOT a
novelty are in the pure module's docstring.

## One mail per new name, and the state is the previous run's `detail`

The channel is the watchdog's (`Alert`, `_notify`, `build_platform_alert_email`) and the
state is kept the way the watchdog keeps it — in the `detail` of the previous run, no
table —, with one difference written on purpose: the watchdog repeats an open alert after
24 hours and this does NOT. A new service is an event, not a condition that stays open;
once it has been mailed it belongs to `avisados` for good.

**A name enters `avisados` only when the mail actually went out.** If `_notify` answers
`False` (no recipient configured, SES down) the name stays out and the next Monday tries
again — a lost mail is the failure here, a repeated one is not. And `avisados` is carried
forward by EVERY pass, including the ones that read nothing, so a bad week cannot make
the next one tell the owner about last month's news again.

## A network failure is not news; a listing that cannot be READ is a fault

Each directory is asked on its own and the two kinds of failure are told apart, because
they mean different things:

- **A transient failure** — a timeout, a refused connection, a 5xx, a 408/425/429 — is a
  line in the log and an entry in the detail (`no_leidos`); the pass closes `ok` with
  whatever the other directory said. ENAIRE having a bad hour is not our problem and has
  its own place on `/estado`.
- **A listing that cannot be READ** — a `404`/`410`/`3xx` (a permanent URL change: we do
  not follow redirects), a body that is not the JSON ArcGIS publishes, ArcGIS's `200`
  with an `error` object, no `services` list, or a list with NO services — makes the run
  close in `error` (`UnreadableDirectories`, which carries the same detail). Otherwise
  the job would answer `ok` for ever while looking at nothing: a BLIND alarm, the worst
  kind, because «no news» and «cannot see» read the same. The watchdog's rule is two
  failures in a row, and a weekly job gets there in two weeks: one odd answer is a
  line, a second Monday is a warning.

Either way it never mails «everything new» or «everything gone». The mail for what the
OTHER directory did show goes out before the run closes `error`, and `avisados` is read
from the last run that finished — `ok` OR `error` — so a name mailed in a run that then
closed red is not mailed again the next Monday.

No credential, a plain GET with `httpx2` and a User-Agent that names the product, like
every other job in this directory. Two requests a week.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain import enaire_services as es
from aerset_worker.jobs.watchdog import Alert, _notify
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

JOB_ID = "enaire_services_watch"

#: Who is asking, and where to write. The product's public address, never a person's.
USER_AGENT = "Aerset-enaire-watch/1.0 (+https://aerset.com; info@aerset.com)"

TIMEOUT = httpx2.Timeout(30.0, connect=10.0)

#: How many characters of a failure reach the detail.
ERROR_CHARS = 200


async def _previous_told(factory: async_sessionmaker) -> frozenset[es.ServiceKey]:
    """The names already mailed, from the last run that finished and carries them.

    Any shape that is not recognised reads as «nothing told yet», which can repeat a
    mail and never lose one.
    """
    async with factory() as session:
        detail = (
            await session.execute(
                text(
                    "SELECT detail FROM job_runs WHERE job_id = :job "
                    "AND status IN ('ok', 'error') AND detail->'avisados' IS NOT NULL "
                    "ORDER BY started_at DESC LIMIT 1"
                ),
                {"job": JOB_ID},
            )
        ).scalar_one_or_none()
    told = detail.get("avisados") if isinstance(detail, dict) else None
    if not isinstance(told, list):
        return frozenset()
    keys = (es.ServiceKey.from_token(t) for t in told if isinstance(t, str))
    return frozenset(k for k in keys if k is not None)


def alert_for(root: str, key: es.ServiceKey) -> Alert:
    """The watchdog `Alert` for one new service."""
    where = es.service_url(root, key)
    if es.is_definitive_environmental(key):
        severity = "CRITICAL"
        title = f"ENAIRE ha publicado «{key.name}» ({key.type}): puede ser la capa medioambiental definitiva"
        body = (
            "Es el nombre que se esperaba: «medioambient…» sin «prueba». Si lo es, son las "
            "zonas geográficas de UAS medioambientales del artículo 37 del RD 517/2024 y toca "
            "releer la regla PROTECTED_AREA_AUTH (hoy una consulta al gestor, migración 0163), "
            "la copia sobre espacios naturales y si se integran. Comprueba primero qué contiene."
        )
    else:
        severity = "WARN"
        title = f"ENAIRE ha publicado un servicio nuevo: «{key.name}» ({key.type})"
        body = (
            "No está en la lista que lleva el código (aerset_domain/enaire_services.py). Puede "
            "ser otra versión de las zonas UAS, una capa nueva de espacios naturales o algo que no "
            "nos toca: míralo y, si es lo último, añádelo a KNOWN para que no vuelva a avisar."
        )
    return Alert(
        key=f"enaire_service_new:{key.token}",
        severity=severity,
        title=title,
        body=body,
        what_to_look_at=where,
        # A new service is an event: told once, never repeated (see the module header).
        repeats=False,
    )


class UnreadableDirectories(RuntimeError):
    """At least one directory could not be READ: the run closes in `error`.

    It carries the run's detail (`recording._finish` writes a `dict` found in `.detail`),
    so the red row keeps the names that were mailed and the reason per directory.
    """

    def __init__(self, roots: list[str], detail: dict[str, Any]) -> None:
        self.detail = detail
        super().__init__(
            "ENAIRE's directory listing cannot be read (" + ", ".join(roots) + "): "
            "the alarm would be blind. See the run's `no_leidos`."
        )


#: Answers that say «try again later», not «this address no longer answers».
TRANSIENT_STATUSES = frozenset({408, 425, 429})


def _is_transient(exc: Exception) -> bool:
    """A network or server hiccup: logged, never a fault of ours."""
    if isinstance(exc, httpx2.HTTPStatusError):
        status = exc.response.status_code
        return status >= 500 or status in TRANSIENT_STATUSES
    return isinstance(exc, httpx2.TransportError)


async def _fetch_listing(client: httpx2.AsyncClient, root: str) -> list[es.ServiceKey]:
    response = await client.get(es.listing_url(root))
    response.raise_for_status()
    try:
        payload: Any = response.json()
    except ValueError as exc:
        raise es.UnreadableListing("the body is not JSON") from exc
    return es.parse_listing(root, payload)


async def watch_enaire_services(
    factory: async_sessionmaker,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """List both directories, mail what is new once, and say what happened."""
    now = now or datetime.now(tz=UTC)
    settings = get_settings()
    told = await _previous_told(factory)

    listed: dict[str, int] = {}
    unreadable: dict[str, str] = {}
    blind: list[str] = []
    novelties: list[tuple[str, es.ServiceKey]] = []
    gone: list[str] = []

    async with httpx2.AsyncClient(
        transport=transport,
        timeout=TIMEOUT,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for root in es.ROOTS:
            try:
                found = await _fetch_listing(client, root)
            except Exception as exc:  # the network, ENAIRE, any of it: never the pass
                reason = f"{type(exc).__name__}: {str(exc)[:ERROR_CHARS]}"
                unreadable[root] = reason
                if not _is_transient(exc):
                    blind.append(root)
                log.warning(
                    "enaire_services_unreadable",
                    root=root,
                    reason=reason,
                    transient=root not in blind,
                )
                continue
            listed[root] = len(found)
            novelties += [(root, k) for k in es.new_services(found, already_told=told)]
            gone += [k.token for k in es.disappeared(found, root=root)]

    alerts = [alert_for(root, key) for root, key in novelties]
    for alert in alerts:
        log.warning("enaire_service_new", alert=alert.key, severity=alert.severity)
    for token in gone:
        log.warning("enaire_service_gone", service=token)

    sent = await _notify(alerts, settings, environment=settings.environment)
    mailed = {key for _, key in novelties} if sent else set()

    avisados = sorted(k.token for k in told | mailed)
    log.info(
        "enaire_services_done",
        listed=listed,
        new=len(novelties),
        mailed=len(mailed),
        unreadable=sorted(unreadable),
    )
    detail = {
        "listados": listed,
        "nuevos": [k.token for _, k in novelties],
        "avisados": avisados,
        "mail_sent": sent,
        "no_leidos": unreadable,
        "desaparecidos": sorted(gone),
        "conocidos_a": es.KNOWN_AS_OF.isoformat(),
        "at": now.isoformat(),
    }
    if blind:
        # AFTER the mail for what the other directory showed has gone out and been
        # counted in `avisados`: the red row keeps it.
        log.error("enaire_services_blind", roots=blind)
        raise UnreadableDirectories(blind, detail)
    return detail
