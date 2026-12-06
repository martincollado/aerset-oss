# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one SQL that turns an event into deliveries, shared by the API and the worker (#294).

`endpoint_ids` and `enqueue` take a session that already carries the tenant context
(`app.tenant_id`); they never open a transaction of their own. Capability checks are the CALLER's:
the API asks the edition (`aerset_api.webhook_events.emit`); the worker image carries no edition
and enqueues for the endpoints that exist (they were created while the capability was open and the
API disables them lazily when it closes; ADR-067 names that limit).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.webhooks import build_envelope


async def endpoint_ids(session: AsyncSession, tenant_id: str, event_type: str) -> list[uuid.UUID]:
    """The tenant's enabled endpoints subscribed to `event_type`."""
    rows = await session.execute(
        text(
            "SELECT id FROM webhook_endpoints WHERE tenant_id = :t AND enabled AND :e = ANY(events)"
        ),
        {"t": tenant_id, "e": event_type},
    )
    return [row[0] for row in rows]


async def enqueue(
    session: AsyncSession,
    tenant_id: str,
    ids: list[uuid.UUID],
    event_type: str,
    data: dict[str, Any],
    event_id: uuid.UUID,
) -> int:
    """One pending delivery per endpoint. `(endpoint_id, event_id)` is unique, so enqueueing the
    same `event_id` twice (a job that runs again) writes nothing the second time."""
    if not ids:
        return 0
    body = build_envelope(str(event_id), event_type, data)
    result = await session.execute(
        text(
            "INSERT INTO webhook_deliveries (tenant_id, endpoint_id, event_id, event_type, "
            "payload) SELECT :t, e, :eid, :type, CAST(:payload AS jsonb) "
            "FROM unnest(CAST(:ids AS uuid[])) AS e "
            "ON CONFLICT (endpoint_id, event_id) DO NOTHING"
        ),
        {
            "t": tenant_id,
            "eid": event_id,
            "type": event_type,
            "payload": json.dumps(body, default=str),
            "ids": ids,
        },
    )
    return int(getattr(result, "rowcount", 0) or 0)
