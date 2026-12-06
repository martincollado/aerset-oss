# SPDX-License-Identifier: AGPL-3.0-or-later
"""AI gateway upkeep (aerset#610): revoke the keys of deleted studios, reconcile the spend.

Two jobs, both no-ops unless `AI_BACKEND=litellm`:

- `prune_ai_keys` (hourly): deleting an account removes the organization at once and revokes
  its key best-effort; whatever the proxy refused then is retried here. Organizations are read
  with the OWNER session on purpose (`organization` has no RLS); `ai_gateway_keys` is not FORCE.
- `reconcile_ai_spend` (daily): the proxy's spend of yesterday (UTC), per organization alias,
  against what `usage_events` recorded. The two are written by different parties (the proxy
  from its price table, the ledger from the cost header or from tokens), so this is the check
  that they agree. Drift past `AI_RECONCILE_TOLERANCE_USD` is logged at ERROR with the studio
  and both figures; nothing is corrected automatically: money is decided by a person.

`usage_events` is FORCE: the ledger is read through `app_platform_usage_detail` (migration
0074), the door for cross-tenant totals, never through the table (zero rows with no error).

The proxy is read with the READ key (`LITELLM_READ_KEY`): the issuer key can mint and delete,
and a job that only reads must not hold it. Failures are statuses, never response bodies.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.ai_gateway import (
    BACKEND_LITELLM,
    OrgReconciliation,
    reconcile,
    spend_by_tenant,
)
from aerset_domain.costs import NANO, USD_TO_EUR
from aerset_worker.gateway import gateway_keys
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

TIMEOUT = httpx2.Timeout(30.0, connect=5.0)
PAGE_SIZE = 500
#: Hard stop so a misbehaving proxy cannot keep the job paging forever.
MAX_PAGES = 200


async def prune_ai_keys(factory: async_sessionmaker) -> dict[str, int]:
    keys = gateway_keys(factory)
    if keys is None:
        return {"removed": 0}
    async with factory() as session:
        removed = await keys.prune(session)
    log.info("ai_keys_pruned", removed=removed)
    return {"removed": removed}


async def _fetch_spend_rows(day: date, *, transport=None) -> list[dict]:
    settings = get_settings()
    url = settings.litellm_admin_url.rstrip("/") + "/spend/logs/v2"
    headers = {"Authorization": f"Bearer {settings.litellm_read_key}"}
    start, end = day, day + timedelta(days=1)
    rows: list[dict] = []
    async with httpx2.AsyncClient(timeout=TIMEOUT, transport=transport) as client:
        page = 1
        while page <= MAX_PAGES:
            response = await client.get(
                url,
                headers=headers,
                params={
                    "start_date": start.isoformat(),
                    "end_date": end.isoformat(),
                    "page": page,
                    "page_size": PAGE_SIZE,
                },
            )
            if response.status_code != 200:
                raise RuntimeError(f"spend logs answered {response.status_code}")
            body = response.json()
            rows.extend(body.get("data") or [])
            if page >= int(body.get("total_pages") or 1):
                break
            page += 1
    # The window is half-open in UTC; keep only rows that started inside it.
    inside = []
    for row in rows:
        started = str(row.get("startTime") or "")
        if started[:10] == start.isoformat():
            inside.append(row)
    return inside


async def _ledger_usd(factory: async_sessionmaker, day: date) -> dict[str, Decimal]:
    since = datetime(day.year, day.month, day.day, tzinfo=UTC)
    async with factory() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT tenant_id, sum(known_cost)::bigint "
                    "FROM app_platform_usage_detail(:since, :until) GROUP BY tenant_id"
                ),
                {"since": since, "until": since + timedelta(days=1)},
            )
        ).all()
    rate = Decimal(str(USD_TO_EUR))
    return {t: Decimal(int(n)) / Decimal(NANO) / rate for t, n in rows if n}


async def reconcile_ai_spend(
    factory: async_sessionmaker, *, day: date | None = None, transport=None
) -> dict[str, int | float]:
    settings = get_settings()
    if settings.ai_backend != BACKEND_LITELLM or not settings.litellm_read_key:
        return {"studios": 0, "drifted": 0}
    day = day or (datetime.now(tz=UTC) - timedelta(days=1)).date()
    rows = await _fetch_spend_rows(day, transport=transport)
    gateway = spend_by_tenant(rows, settings.litellm_key_alias_prefix)
    ledger = await _ledger_usd(factory, day)
    # Only studios the proxy knows OR that have ledger rows from the gateway period matter;
    # a ledger-only studio is a call that bypassed the proxy (or a tenant on the direct path).
    tolerance = Decimal(str(settings.ai_reconcile_tolerance_usd))
    result = reconcile(gateway, ledger)
    drifted: list[OrgReconciliation] = [r for r in result if r.outside(tolerance)]
    for r in drifted:
        log.error(
            "ai_spend_drift",
            tenant_id=r.tenant_id,
            day=day.isoformat(),
            gateway_usd=str(r.gateway_usd.quantize(Decimal("0.000001"))),
            ledger_usd=str(r.ledger_usd.quantize(Decimal("0.000001"))),
            drift_usd=str(r.drift_usd.quantize(Decimal("0.000001"))),
        )
    log.info(
        "ai_spend_reconciled",
        day=day.isoformat(),
        studios=len(result),
        drifted=len(drifted),
        gateway_usd=str(sum(gateway.values(), Decimal(0)).quantize(Decimal("0.000001"))),
        ledger_usd=str(sum(ledger.values(), Decimal(0)).quantize(Decimal("0.000001"))),
    )
    return {"studios": len(result), "drifted": len(drifted)}
