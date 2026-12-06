# SPDX-License-Identifier: AGPL-3.0-or-later
"""Send the studios' signed webhooks, with retries (#294, ADR-067).

Every minute the worker CLAIMS the deliveries that are due (`app_platform_webhook_claim`: a
`SECURITY DEFINER` function over the platform policy, with a lease so a worker that dies mid-send
gives them back by itself) and sends each one. Each send and its result are written under that
delivery's own tenant context, like every per-tenant job here: `webhook_*` are `FORCE` tables and
the owner role the worker connects as sees zero rows without it.

## What is sent

`POST <url>` with the stored envelope, serialized compactly and key-sorted
(`webhooks.serialize`), signed with the endpoint's secret:

    X-Aerset-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>." + body)>
    X-Aerset-Event: <type>        X-Aerset-Delivery: <event id, the receiver's idempotency key>

A retry is signed again with a new `t`; the body and the event id do not change.

## The SSRF guard runs on EVERY attempt

`webhooks.resolve_public` resolves the host, requires ALL its addresses to be public, and the
request is then made to the ADDRESS (`https://<ip>:<port>/…`) with `Host` and the TLS server name
set to the original host (`sni_hostname`, which httpcore also verifies the certificate against).
There is no second resolution for a rebinding answer to win. Redirects are never followed (a 3xx is
a failed attempt), the environment's proxies are ignored, and the response body is never read.

## Retry, failure and disabling

A 2xx is success. Anything else (a status, a timeout, a refused address) is a failed attempt: the
next try is scheduled by `webhooks.RETRY_DELAYS_S` (30 s, 2 min, 10 min, 1 h, 6 h, 24 h), and after
`MAX_ATTEMPTS` the delivery is `failed` for good. Each failed attempt also counts on the endpoint;
at `MAX_CONSECUTIVE_FAILURES` the endpoint disables itself (`consecutive_failures`) and its queued
deliveries are closed as `failed` (`endpoint_disabled`) instead of being sent. A success resets the
counter. What is stored of a failure is a short code (`http_500`, `timeout`, `unsafe:...`); never the
receiver's body and never the secret, and neither is logged.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.webhooks import (
    CONNECT_TIMEOUT_S,
    DELIVERY_HEADER,
    EVENT_HEADER,
    MAX_CONSECUTIVE_FAILURES,
    SIGNATURE_HEADER,
    TOTAL_TIMEOUT_S,
    Resolver,
    UnsafeUrl,
    resolve_public,
    retry_delay_s,
    serialize,
    sign,
)

log = structlog.get_logger(__name__)

BATCH = 50
#: How long a claimed delivery is ours. At least a WHOLE batch of the slowest sends
#: (`BATCH * TOTAL_TIMEOUT_S`, the sends are sequential) plus a margin, so a live worker never has
#: its claim stolen; short enough that a dead one is retried within minutes.
LEASE_S = 600
#: Delivery log retention: the rows are the log the owner reads, and that is a month of it.
RETENTION_DAYS = 30
USER_AGENT = "Aerset-Webhooks/1"


def _timeout() -> httpx2.Timeout:
    return httpx2.Timeout(TOTAL_TIMEOUT_S, connect=CONNECT_TIMEOUT_S)


async def attempt(
    *,
    url: str,
    secret: str,
    event_type: str,
    event_id: str,
    body: bytes,
    resolver: Resolver | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
) -> tuple[bool, int | None, str | None]:
    """One send. Returns `(ok, http status or None, short error or None)`. Never raises."""
    try:
        host, port, addresses = await resolve_public(url, resolver)
    except UnsafeUrl as exc:
        return False, None, f"unsafe:{exc.reason}"

    parts = httpx2.URL(url)
    ip = addresses[0]
    netloc = f"[{ip}]" if ":" in ip else ip
    target = f"https://{netloc}:{port}{parts.raw_path.decode()}"
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "Host": host if port == 443 else f"{host}:{port}",
        SIGNATURE_HEADER: sign(secret, body),
        EVENT_HEADER: event_type,
        DELIVERY_HEADER: event_id,
    }
    try:
        # The client's timeouts are per PHASE: a receiver that trickles its headers would keep one
        # send (and, the loop being sequential, every tenant's queue) going. This is the TOTAL.
        async with (
            asyncio.timeout(TOTAL_TIMEOUT_S),
            httpx2.AsyncClient(
                transport=transport,
                timeout=_timeout(),
                follow_redirects=False,
                trust_env=False,
            ) as client,
            client.stream(
                "POST",
                target,
                content=body,
                headers=headers,
                extensions={"sni_hostname": host},
            ) as response,
        ):
            status = response.status_code
    except httpx2.TimeoutException, TimeoutError:
        return False, None, "timeout"
    except httpx2.HTTPError as exc:
        return False, None, f"connect_error:{type(exc).__name__}"[:60]
    if 200 <= status < 300:
        return True, status, None
    return False, status, f"http_{status}"


async def _set_tenant(session: AsyncSession, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def _record(
    factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: str,
    delivery_id: uuid.UUID,
    endpoint_id: uuid.UUID,
    attempts_made: int,
    ok: bool,
    status: int | None,
    error: str | None,
    now: datetime,
) -> str:
    """Write the outcome of one attempt. Returns the delivery's resulting status."""
    delay = None if ok else retry_delay_s(attempts_made)
    final = "succeeded" if ok else ("pending" if delay is not None else "failed")
    async with factory() as session:
        await _set_tenant(session, tenant_id)
        await session.execute(
            text(
                "UPDATE webhook_deliveries SET attempts = :n, status = :st, last_attempt_at = :now, "
                "last_status_code = :code, last_error = :err, "
                "next_attempt_at = :next, completed_at = :done "
                "WHERE id = :id AND tenant_id = :t"
            ),
            {
                "n": attempts_made,
                "st": final,
                "now": now,
                "code": status,
                "err": error,
                "next": now + timedelta(seconds=delay) if delay is not None else now,
                "done": now if final != "pending" else None,
                "id": delivery_id,
                "t": tenant_id,
            },
        )
        if ok:
            await session.execute(
                text(
                    "UPDATE webhook_endpoints SET consecutive_failures = 0, last_success_at = :now "
                    "WHERE id = :e AND tenant_id = :t"
                ),
                {"now": now, "e": endpoint_id, "t": tenant_id},
            )
        else:
            await session.execute(
                text(
                    "UPDATE webhook_endpoints SET consecutive_failures = consecutive_failures + 1, "
                    "last_failure_at = :now, "
                    "enabled = CASE WHEN consecutive_failures + 1 >= :max THEN false ELSE enabled END, "
                    "disabled_at = CASE WHEN enabled AND consecutive_failures + 1 >= :max "
                    "THEN :now ELSE disabled_at END, "
                    "disabled_reason = CASE WHEN enabled AND consecutive_failures + 1 >= :max "
                    "THEN 'consecutive_failures' ELSE disabled_reason END "
                    "WHERE id = :e AND tenant_id = :t"
                ),
                {"now": now, "max": MAX_CONSECUTIVE_FAILURES, "e": endpoint_id, "t": tenant_id},
            )
        await session.commit()
    return final


async def _close_without_sending(
    factory: async_sessionmaker[AsyncSession], tenant_id: str, delivery_id: uuid.UUID, why: str
) -> None:
    async with factory() as session:
        await _set_tenant(session, tenant_id)
        await session.execute(
            text(
                "UPDATE webhook_deliveries SET status = 'failed', completed_at = now(), "
                "last_error = :why WHERE id = :id AND tenant_id = :t AND status = 'pending'"
            ),
            {"why": why, "id": delivery_id, "t": tenant_id},
        )
        await session.commit()


async def deliver_webhooks(
    factory: async_sessionmaker[AsyncSession],
    *,
    resolver: Resolver | None = None,
    transport: httpx2.AsyncBaseTransport | None = None,
    now: datetime | None = None,
    limit: int = BATCH,
) -> dict[str, int]:
    """Claim what is due and send it. The counts are logged so a silent run is visible."""
    async with factory() as session:
        claimed = (
            await session.execute(
                text("SELECT delivery_id, tenant_id FROM app_platform_webhook_claim(:n, :lease)"),
                {"n": limit, "lease": LEASE_S},
            )
        ).all()
        await session.commit()

    sent = ok_count = failed = closed = 0
    for delivery_id, tenant_id in claimed:
        async with factory() as session:
            await _set_tenant(session, tenant_id)
            row = (
                await session.execute(
                    text(
                        "SELECT d.endpoint_id, d.event_id, d.event_type, d.payload, d.attempts, "
                        "e.url, e.secret, e.enabled "
                        "FROM webhook_deliveries d JOIN webhook_endpoints e "
                        "ON e.id = d.endpoint_id AND e.tenant_id = d.tenant_id "
                        "WHERE d.id = :id AND d.tenant_id = :t"
                    ),
                    {"id": delivery_id, "t": tenant_id},
                )
            ).first()
        if row is None:
            closed += 1
            await _close_without_sending(factory, tenant_id, delivery_id, "endpoint_gone")
            continue
        if not row.enabled:
            closed += 1
            await _close_without_sending(factory, tenant_id, delivery_id, "endpoint_disabled")
            continue

        body = serialize(row.payload)
        started = time.monotonic()
        ok, status, error = await attempt(
            url=row.url,
            secret=row.secret,
            event_type=row.event_type,
            event_id=str(row.event_id),
            body=body,
            resolver=resolver,
            transport=transport,
        )
        sent += 1
        result = await _record(
            factory,
            tenant_id=tenant_id,
            delivery_id=delivery_id,
            endpoint_id=row.endpoint_id,
            attempts_made=row.attempts + 1,
            ok=ok,
            status=status,
            error=error,
            now=now or datetime.now(UTC),
        )
        ok_count += int(ok)
        failed += int(result == "failed")
        # No url, no secret and no payload in the log: the delivery id and the outcome.
        log.info(
            "webhook_attempt",
            delivery_id=str(delivery_id),
            tenant_id=tenant_id,
            event_type=row.event_type,
            ok=ok,
            status=status,
            error=error,
            attempt=row.attempts + 1,
            result=result,
            ms=round((time.monotonic() - started) * 1000),
        )

    summary = {"claimed": len(claimed), "sent": sent, "succeeded": ok_count, "failed": failed}
    summary["closed_without_sending"] = closed
    if claimed:
        log.info("webhook_delivery_run", **summary)
    return summary


async def prune_webhook_deliveries(
    factory: async_sessionmaker[AsyncSession], *, days: int = RETENTION_DAYS
) -> dict[str, Any]:
    """Delete the finished deliveries older than the retention period."""
    async with factory() as session:
        deleted = (
            await session.execute(text("SELECT app_platform_webhook_prune(:d)"), {"d": days})
        ).scalar()
        await session.commit()
    log.info("webhook_deliveries_pruned", deleted=int(deleted or 0), days=days)
    return {"deleted": int(deleted or 0)}
