# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's connection to its Lightwake space (issue #616, F5b): Ajustes → Integraciones.

## Who can (issue #186 audit)

**Administration, every route.** The key is a credential of the whole studio at another
product, and with it every member's button creates projects in that space. A member does
not learn that a connection exists (the button just works, or falls back to the form).

## What leaves

Never the key. The page says whether there is a connection, its last four characters,
the name of the Lightwake space (as Lightwake said it), its status and when it was last
checked. The body is NOT validated by Pydantic, for the reason `routes/ai_keys.py`
writes down: FastAPI's 422 echoes the rejected `input`.
"""

from __future__ import annotations

from datetime import datetime

import structlog
from fastapi import APIRouter
from pydantic import BaseModel, SecretStr

from aerset_api import ai_keys, lightwake_link
from aerset_api.auth import RequireAdmin
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.refusals import LightwakeKeyRefused, LightwakeLinkUnavailable
from aerset_domain import byok
from aerset_domain.errors import NotFoundError
from aerset_domain.messages import refusal

router = APIRouter(prefix="/lightwake/connection", tags=["lightwake-connection"])
log = structlog.get_logger()


class ConnectionOut(BaseModel):
    #: This environment has a Lightwake at all (`LIGHTWAKE_URL`); without it the card is hidden.
    enabled: bool
    #: This instance can seal a key (`BYOK_KEK`).
    configured: bool
    connected: bool
    masked: str | None = None
    workspace: str | None = None
    status: str | None = None
    checked_at: datetime | None = None
    quota_used: int | None = None
    quota_monthly: int | None = None


class ConnectionIn(BaseModel):
    key: SecretStr


def _configured() -> bool:
    try:
        ai_keys.wrapper_for(get_settings())
    except byok.NotConfigured:
        return False
    return True


def _out(row, whoami: lightwake_link.Whoami | None = None) -> ConnectionOut:
    return ConnectionOut(
        enabled=lightwake_link.api_base(get_settings()) is not None,
        configured=_configured(),
        connected=row is not None,
        masked=f"…{row.last4}" if row is not None else None,
        workspace=(row.workspace_name or None) if row is not None else None,
        status=row.status if row is not None else None,
        checked_at=row.checked_at if row is not None else None,
        quota_used=whoami.used if whoami else None,
        quota_monthly=whoami.monthly if whoami else None,
    )


def _base_or_404() -> str:
    base = lightwake_link.api_base(get_settings())
    if base is None:
        raise NotFoundError("LightwakeConnection", "disabled")
    return base


@router.get("", response_model=ConnectionOut)
async def get_connection(session: DbSession, principal: RequireAdmin) -> ConnectionOut:
    return _out(await lightwake_link.get(session, principal.tenant_id))


@router.put("", response_model=ConnectionOut)
async def put_connection(
    body: ConnectionIn, session: DbSession, principal: RequireAdmin
) -> ConnectionOut:
    """Test the key against Lightwake, seal it, store it. Replacing is the same call."""
    base = _base_or_404()
    plaintext = body.key.get_secret_value().strip()
    if not lightwake_link.looks_like_key(plaintext):
        raise LightwakeKeyRefused(
            refusal("lightwake_link.malformed", principal.locale), code="lightwake_link.malformed"
        )
    try:
        wrapper = ai_keys.wrapper_for(get_settings())
    except byok.NotConfigured:
        raise LightwakeLinkUnavailable(
            refusal("lightwake_link.unavailable", principal.locale),
            code="lightwake_link.unavailable",
        ) from None
    try:
        seen = await lightwake_link.whoami(base, plaintext)
    except lightwake_link.LinkRejected:
        log.info("lightwake_key_rejected", tenant_id=principal.tenant_id)
        raise LightwakeKeyRefused(
            refusal("lightwake_link.rejected", principal.locale), code="lightwake_link.rejected"
        ) from None
    except lightwake_link.LinkError:
        # Lightwake did not answer: nothing to save. Not a verdict on the key.
        raise LightwakeLinkUnavailable(
            refusal("lightwake_link.silent", principal.locale),
            code="lightwake_link.silent",
        ) from None
    row = await lightwake_link.store(
        session,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        plaintext=plaintext,
        workspace=seen.workspace,
        status=lightwake_link.STATUS_VALID,
        wrapper=wrapper,
    )
    log.info("lightwake_connected", tenant_id=principal.tenant_id)
    return _out(row, seen)


@router.post("/test", response_model=ConnectionOut)
async def test_connection(session: DbSession, principal: RequireAdmin) -> ConnectionOut:
    """Ask Lightwake who the saved key opens. A dead key is marked; a silent Lightwake is not."""
    base = _base_or_404()
    row = await lightwake_link.get(session, principal.tenant_id)
    if row is None:
        raise NotFoundError("LightwakeConnection", "none")
    key = lightwake_link.open_key(row, ai_keys.wrapper_for(get_settings()))
    if key is None:
        await lightwake_link.mark(session, row, valid=False)
        return _out(row)
    try:
        seen = await lightwake_link.whoami(base, key)
    except lightwake_link.LinkRejected:
        await lightwake_link.mark(session, row, valid=False)
        return _out(row)
    except lightwake_link.LinkError:
        return _out(row)
    row.workspace_name = seen.workspace
    await lightwake_link.mark(session, row, valid=True)
    return _out(row, seen)


@router.delete("", status_code=204)
async def delete_connection(session: DbSession, principal: RequireAdmin) -> None:
    """Removing deletes the key from here. Removing one that is not there is not an error."""
    await lightwake_link.remove(session, principal.tenant_id)
    log.info("lightwake_disconnected", tenant_id=principal.tenant_id)
