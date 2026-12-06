# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read each provider's OWN usage figure and keep it as a snapshot (hourly).

ElevenLabs today (`aerset_domain/provider_usage.py` says why the worker and not
the panel, and which permission the key needs). One GET per pass, never a call
that spends credits, and a row ALWAYS: `not_configured` when there is no key,
`no_access` when the provider refuses it, `error` when it does not answer — so the
panel can tell «sin conectar» from «sin respuesta» from «cero».

**The pass closes `ok` even when the provider refused**: a refused key is DATA the
panel shows with its fix; only a failure to write the row is a failure of the job.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain import provider_usage as pu
from aerset_domain.service_health import USER_AGENT
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

TIMEOUT = httpx2.Timeout(15.0, connect=5.0)


async def read_elevenlabs(
    client: httpx2.AsyncClient, key: str
) -> tuple[pu.SnapshotStatus, str | None, list[dict[str, Any]]]:
    if not key:
        return pu.SnapshotStatus.NOT_CONFIGURED, "sin ELEVENLABS_API_KEY en el worker", []
    try:
        # The key in the HEADER, never in the URL: a URL lands in logs.
        response = await client.get(pu.ELEVENLABS_SUBSCRIPTION_URL, headers={"xi-api-key": key})
    except Exception as exc:  # the network: the reading is «no answer»
        return pu.SnapshotStatus.ERROR, f"sin respuesta ({type(exc).__name__})", []
    if response.status_code in (401, 403):
        return (
            pu.SnapshotStatus.NO_ACCESS,
            f"ElevenLabs rechazó la clave ({response.status_code}): necesita el permiso «{pu.ELEVENLABS_READ_PERMISSION}».",
            [],
        )
    if response.status_code != 200:
        return pu.SnapshotStatus.ERROR, f"HTTP {response.status_code}", []
    try:
        return pu.SnapshotStatus.OK, None, pu.read_elevenlabs_subscription(response.json())
    except ValueError:
        return pu.SnapshotStatus.ERROR, "la respuesta no es JSON", []


async def snapshot_provider_usage(
    factory: async_sessionmaker, client: httpx2.AsyncClient | None = None
) -> dict[str, Any]:
    settings = get_settings()
    now = datetime.now(tz=UTC)
    own = client is None
    if client is None:
        client = httpx2.AsyncClient(
            timeout=TIMEOUT, follow_redirects=False, headers={"user-agent": USER_AGENT}
        )
    try:
        status, detail, figures = await read_elevenlabs(client, settings.elevenlabs_api_key)
    finally:
        if own:
            await client.aclose()
    if status is not pu.SnapshotStatus.OK:
        log.warning(
            "provider_usage_unread", provider="elevenlabs", status=status.value, detail=detail
        )
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO provider_usage_snapshots (provider, fetched_at, status, detail, figures) "
                "VALUES (:p, :at, :st, :d, CAST(:f AS jsonb))"
            ),
            {
                "p": "elevenlabs",
                "at": now,
                "st": status.value,
                "d": detail,
                "f": json.dumps(figures),
            },
        )
        purged = (
            await session.execute(
                text("DELETE FROM provider_usage_snapshots WHERE fetched_at < :cut"),
                {"cut": now - timedelta(days=pu.SNAPSHOT_RETENTION_DAYS)},
            )
        ).rowcount
        await session.commit()
    return {"elevenlabs": status.value, "purged": purged}
