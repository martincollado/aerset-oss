# SPDX-License-Identifier: AGPL-3.0-or-later
"""The outbox side of the studio's signed webhooks (#294): turn a change into deliveries.

`emit` runs in the SAME transaction as the change, under the tenant's context (a request, or a
worker job that set `app.tenant_id`). It writes one `webhook_deliveries` row per enabled endpoint
subscribed to the event; the worker (`apps/worker/.../webhook_delivery.py`) sends them. If the
transaction rolls back the event never existed; if it commits the event is durable even when the
receiver is down.

Three rules:

- **It can never break the change that caused it.** The insert runs in a savepoint and any failure
  is logged (`webhook_emit_failed`, no payload, no secret) and swallowed.
- **The edition is asked here, not in the worker.** The worker image carries neither the edition
  nor `aerset_api`. If the `api_rest` capability is closed, the studio's endpoints are disabled
  with reason `capability` and nothing is enqueued; deliveries already queued are still sent (the
  limit: documented in ADR-067).
- **The payload is an allow-list**, like the REST DTOs: ids and the fields a receiver needs to
  react, never notes, tracks or storage keys. A receiver that wants more reads `/v1/studio/...`
  with its own key.
"""

import uuid
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.extensions import get_extensions
from aerset_domain.extensions.protocols import API_REST
from aerset_domain.persistence.models import Flight, Shoot
from aerset_domain.webhook_outbox import endpoint_ids, enqueue

log = structlog.get_logger(__name__)


def shoot_data(shoot: Shoot, change: str) -> dict[str, Any]:
    return {
        "change": change,
        "shoot": {
            "id": str(shoot.id),
            "project_id": str(shoot.project_id),
            "location_id": str(shoot.location_id),
            "scheduled_date": shoot.scheduled_date.isoformat(),
            "status": str(shoot.status),
            "is_night": shoot.is_night,
            "max_height_m": shoot.max_height_m,
            "operation_type": str(shoot.operation_type) if shoot.operation_type else None,
        },
    }


def flight_data(flight: Flight) -> dict[str, Any]:
    return {
        "flight": {
            "id": str(flight.id),
            "equipment_id": str(flight.equipment_id),
            "shoot_id": str(flight.shoot_id) if flight.shoot_id else None,
            "flown_on": flight.flown_on.isoformat(),
            "duration_min": flight.duration_min,
        }
    }


async def emit(
    session: AsyncSession,
    tenant_id: str,
    event_type: str,
    data: dict[str, Any],
    *,
    event_id: uuid.UUID | None = None,
) -> int:
    """Enqueue `event_type` for every enabled endpoint that subscribes to it. Returns how many."""
    try:
        async with session.begin_nested():
            ids = await endpoint_ids(session, tenant_id, event_type)
            if not ids:
                return 0
            answer = await get_extensions().entitlements.capability(session, tenant_id, API_REST)
            if not answer.allowed:
                await session.execute(
                    text(
                        "UPDATE webhook_endpoints SET enabled = false, disabled_at = now(), "
                        "disabled_reason = 'capability' WHERE tenant_id = :t AND id = ANY(:ids)"
                    ),
                    {"t": tenant_id, "ids": ids},
                )
                log.warning("webhook_endpoints_disabled", reason="capability", count=len(ids))
                return 0
            return await enqueue(
                session, tenant_id, ids, event_type, data, event_id or uuid.uuid4()
            )
    except Exception:
        log.warning("webhook_emit_failed", event_type=event_type, exc_info=True)
        return 0
