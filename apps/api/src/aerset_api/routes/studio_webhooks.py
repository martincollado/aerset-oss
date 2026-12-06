# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signed webhook endpoints of a studio, managed with a key (#294, ADR-067).

Scope `webhooks:manage` (and the `api_rest` capability, asked on every request). Mounted under
`/v1/studio/webhooks`. The deliveries themselves are sent by the worker; here an endpoint is
created, listed, changed, rotated, tested and deleted, and its delivery log is read.

## The URL guard

`aerset_domain.webhooks.resolve_public` runs when an endpoint is created or its URL changes: https
only, no credentials, and EVERY address the name resolves to must be public (loopback, private,
link-local with the cloud metadata endpoints, shared, multicast, reserved and the IPv6 forms that
smuggle an IPv4 address). That is a courtesy to the caller (a clear 422 instead of a delivery that
fails later); the guard that protects us runs again in the worker on EVERY attempt, pins the
connection to the address it resolved there, and never follows redirects.

## The secret

`whsec_…`, generated here, returned in the creation response and by `rotate-secret` and NEVER
again (the API role cannot even `SELECT` the column). It is the HMAC key of
`X-Aerset-Signature` (`aerset_domain.webhooks.sign`). It is not logged.

## Disabling

After `MAX_CONSECUTIVE_FAILURES` failed attempts in a row the worker disables the endpoint
(`disabled_reason = consecutive_failures`). Enabling it again (`PATCH {"enabled": true}`) resets the
counter. A closed `api_rest` capability disables them lazily with reason `capability`.

## Who can (issue #186 audit)

**Only a key with the `webhooks:manage` scope**, through `auth.api_key_principal` (capability
`api_rest`, per-key pace). No `CurrentPrincipal`: a studio session does not open these, the key
is the credential and an administrator chose its scopes when minting it. Managing endpoints is
administration (it decides where the studio's data is sent), which is why the scope is separate
from the read ones and why no read key can reach it.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update

from aerset_api.auth import ApiKeyPrincipal, api_key_principal
from aerset_api.deps import DbSession
from aerset_api.refusals import WebhookConflict, WebhookInvalid
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_api.routes.studio_api import Cursor, Limit, Page, decode_cursor, encode_cursor
from aerset_domain.api_keys import SCOPE_WEBHOOKS_MANAGE
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import WebhookDelivery, WebhookEndpoint
from aerset_domain.rate_limits import STUDIO_API_PER_MINUTE
from aerset_domain.webhooks import (
    EVENT_TEST,
    MAX_DESCRIPTION,
    MAX_ENDPOINTS,
    MAX_URL_LENGTH,
    SUBSCRIBABLE_EVENTS,
    UnsafeUrl,
    build_envelope,
    new_secret,
    resolve_public,
)

router = APIRouter(prefix="/studio/webhooks", tags=["studio-webhooks"])

ManageKey = Annotated[
    ApiKeyPrincipal,
    Depends(api_key_principal(SCOPE_WEBHOOKS_MANAGE, pace=STUDIO_API_PER_MINUTE)),
]


class EndpointIn(BaseModel):
    url: str = Field(max_length=MAX_URL_LENGTH)
    events: list[str] = Field(default_factory=lambda: list(SUBSCRIBABLE_EVENTS))
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)


class EndpointPatch(BaseModel):
    url: str | None = Field(default=None, max_length=MAX_URL_LENGTH)
    events: list[str] | None = None
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)
    enabled: bool | None = None


class EndpointOut(BaseModel):
    id: uuid.UUID
    url: str
    description: str | None = None
    events: list[str]
    enabled: bool
    disabled_at: datetime | None = None
    disabled_reason: str | None = None
    consecutive_failures: int
    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    created_at: datetime


class EndpointCreated(EndpointOut):
    """The only responses that carry the secret: creation and rotation."""

    secret: str


class DeliveryOut(BaseModel):
    id: uuid.UUID
    event_id: uuid.UUID
    event_type: str
    status: str
    attempts: int
    next_attempt_at: datetime
    last_attempt_at: datetime | None = None
    last_status_code: int | None = None
    last_error: str | None = None
    completed_at: datetime | None = None
    created_at: datetime


def _out(e: WebhookEndpoint) -> EndpointOut:
    return EndpointOut(
        id=e.id,
        url=e.url,
        description=e.description,
        events=list(e.events),
        enabled=e.enabled,
        disabled_at=e.disabled_at,
        disabled_reason=e.disabled_reason,
        consecutive_failures=e.consecutive_failures,
        last_success_at=e.last_success_at,
        last_failure_at=e.last_failure_at,
        created_at=e.created_at,
    )


async def _check_url(url: str, locale: Any) -> None:
    try:
        await resolve_public(url)
    except UnsafeUrl as exc:
        # Literal codes: the error-code guard reads them from the source.
        if exc.reason == "webhook.url_not_https":
            raise WebhookInvalid(
                refusal("webhook.url_not_https", locale), code="webhook.url_not_https"
            ) from None
        if exc.reason == "webhook.url_private":
            raise WebhookInvalid(
                refusal("webhook.url_private", locale), code="webhook.url_private"
            ) from None
        if exc.reason == "webhook.url_unresolvable":
            raise WebhookInvalid(
                refusal("webhook.url_unresolvable", locale), code="webhook.url_unresolvable"
            ) from None
        raise WebhookInvalid(
            refusal("webhook.url_invalid", locale), code="webhook.url_invalid"
        ) from None


def _check_events(events: list[str], locale: Any) -> list[str]:
    chosen = sorted(set(events))
    if not chosen or any(e not in SUBSCRIBABLE_EVENTS for e in chosen):
        raise WebhookInvalid(
            refusal("webhook.events_invalid", locale), code="webhook.events_invalid"
        )
    return chosen


@router.post("", response_model=EndpointCreated, status_code=201)
async def create_endpoint(
    body: EndpointIn, session: DbSession, principal: ManageKey
) -> EndpointCreated:
    events = _check_events(body.events, principal.locale)
    held = await session.scalar(
        select(func.count())
        .select_from(WebhookEndpoint)
        .where(WebhookEndpoint.tenant_id == principal.tenant_id)
    )
    if (held or 0) >= MAX_ENDPOINTS:
        raise WebhookConflict(
            refusal("webhook.too_many", principal.locale, count=MAX_ENDPOINTS),
            code="webhook.too_many",
        )
    await _check_url(body.url, principal.locale)
    secret = new_secret()
    row = WebhookEndpoint(
        id=uuid.uuid4(),
        tenant_id=principal.tenant_id,
        created_by_key=uuid.UUID(principal.api_key_id),
        url=body.url,
        description=(body.description or "").strip() or None,
        secret=secret,
        events=events,
        enabled=True,
        consecutive_failures=0,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return EndpointCreated(**_out(row).model_dump(), secret=secret)


@router.get("", response_model=list[EndpointOut])
async def list_endpoints(session: DbSession, principal: ManageKey) -> list[EndpointOut]:
    rows = await session.execute(
        select(WebhookEndpoint)
        .where(WebhookEndpoint.tenant_id == principal.tenant_id)
        .order_by(WebhookEndpoint.created_at, WebhookEndpoint.id)
    )
    return [_out(e) for e in rows.scalars()]


@router.get("/{endpoint_id}", response_model=EndpointOut)
async def get_endpoint(
    endpoint_id: uuid.UUID, session: DbSession, principal: ManageKey
) -> EndpointOut:
    return _out(
        await get_tenant_owned_or_404(session, WebhookEndpoint, principal.tenant_id, endpoint_id)
    )


@router.patch("/{endpoint_id}", response_model=EndpointOut)
async def update_endpoint(
    endpoint_id: uuid.UUID, body: EndpointPatch, session: DbSession, principal: ManageKey
) -> EndpointOut:
    row = await get_tenant_owned_or_404(session, WebhookEndpoint, principal.tenant_id, endpoint_id)
    values: dict[str, Any] = {}
    if body.url is not None and body.url != row.url:
        await _check_url(body.url, principal.locale)
        values["url"] = body.url
    if body.events is not None:
        values["events"] = _check_events(body.events, principal.locale)
    if body.description is not None:
        values["description"] = body.description.strip() or None
    if body.enabled is True and not row.enabled:
        # Re-enabling is a fresh start: the counter would otherwise disable it on the next miss.
        values.update(enabled=True, disabled_at=None, disabled_reason=None, consecutive_failures=0)
    elif body.enabled is False and row.enabled:
        values.update(enabled=False, disabled_at=datetime.now(UTC), disabled_reason="manual")
    if values:
        await session.execute(
            update(WebhookEndpoint)
            .where(
                WebhookEndpoint.id == endpoint_id,
                WebhookEndpoint.tenant_id == principal.tenant_id,
            )
            .values(**values, updated_at=func.now())
        )
        await session.refresh(row)
    return _out(row)


@router.delete("/{endpoint_id}", status_code=204)
async def delete_endpoint(endpoint_id: uuid.UUID, session: DbSession, principal: ManageKey) -> None:
    row = await get_tenant_owned_or_404(session, WebhookEndpoint, principal.tenant_id, endpoint_id)
    await session.delete(row)
    await session.flush()


@router.post("/{endpoint_id}/rotate-secret", response_model=EndpointCreated)
async def rotate_secret(
    endpoint_id: uuid.UUID, session: DbSession, principal: ManageKey
) -> EndpointCreated:
    """A new secret, shown once. The old one stops verifying at once: the worker reads the
    secret at send time, so deliveries still queued are signed with the new one."""
    row = await get_tenant_owned_or_404(session, WebhookEndpoint, principal.tenant_id, endpoint_id)
    secret = new_secret()
    await session.execute(
        update(WebhookEndpoint)
        .where(WebhookEndpoint.id == endpoint_id, WebhookEndpoint.tenant_id == principal.tenant_id)
        .values(secret=secret, updated_at=func.now())
    )
    await session.refresh(row)
    return EndpointCreated(**_out(row).model_dump(), secret=secret)


class TestQueued(BaseModel):
    delivery_event_id: uuid.UUID
    queued: bool


@router.post("/{endpoint_id}/test", response_model=TestQueued, status_code=202)
async def send_test_event(
    endpoint_id: uuid.UUID, session: DbSession, principal: ManageKey
) -> TestQueued:
    """Queues a `webhook.test` event for THIS endpoint (even if it does not subscribe to it).

    It goes through the same worker, signature and guard as a real event; read the result in
    `GET .../deliveries`. A disabled endpoint is a 409: enable it first.
    """
    row = await get_tenant_owned_or_404(session, WebhookEndpoint, principal.tenant_id, endpoint_id)
    if not row.enabled:
        raise WebhookConflict(
            refusal("webhook.disabled", principal.locale), code="webhook.disabled"
        )
    event_id = uuid.uuid4()
    envelope = build_envelope(
        str(event_id),
        EVENT_TEST,
        {"message": "Test event from Aerset.", "endpoint_id": str(row.id)},
    )
    await session.execute(
        text(
            "INSERT INTO webhook_deliveries (tenant_id, endpoint_id, event_id, event_type, payload) "
            "VALUES (:t, :ep, :eid, :type, CAST(:payload AS jsonb))"
        ),
        {
            "t": principal.tenant_id,
            "ep": endpoint_id,
            "eid": event_id,
            "type": EVENT_TEST,
            "payload": json.dumps(envelope),
        },
    )
    return TestQueued(delivery_event_id=event_id, queued=True)


@router.get("/{endpoint_id}/deliveries", response_model=Page[DeliveryOut])
async def list_deliveries(
    endpoint_id: uuid.UUID,
    session: DbSession,
    principal: ManageKey,
    limit: Limit = 50,
    cursor: Cursor = None,
    status: Annotated[str | None, Query(pattern="^(pending|succeeded|failed)$")] = None,
) -> Page[DeliveryOut]:
    """The delivery log, newest first: status, attempts, last HTTP status and a short error.
    Never the payload and never the receiver's response body."""
    await get_tenant_owned_or_404(session, WebhookEndpoint, principal.tenant_id, endpoint_id)
    stmt = select(WebhookDelivery).where(
        WebhookDelivery.tenant_id == principal.tenant_id,
        WebhookDelivery.endpoint_id == endpoint_id,
    )
    if status is not None:
        stmt = stmt.where(WebhookDelivery.status == status)
    if cursor:
        at, row_id = decode_cursor(cursor, principal.locale, datetime.fromisoformat)
        stmt = stmt.where(
            (WebhookDelivery.created_at < at)
            | ((WebhookDelivery.created_at == at) & (WebhookDelivery.id < row_id))
        )
    rows = list(
        (
            await session.execute(
                stmt.order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id.desc()).limit(
                    limit + 1
                )
            )
        ).scalars()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    items = [
        DeliveryOut(
            id=d.id,
            event_id=d.event_id,
            event_type=d.event_type,
            status=d.status,
            attempts=d.attempts,
            next_attempt_at=d.next_attempt_at,
            last_attempt_at=d.last_attempt_at,
            last_status_code=d.last_status_code,
            last_error=d.last_error,
            completed_at=d.completed_at,
            created_at=d.created_at,
        )
        for d in rows
    ]
    nxt = encode_cursor(rows[-1].created_at.isoformat(), rows[-1].id) if more and rows else None
    return Page[DeliveryOut](items=items, next_cursor=nxt)
