# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's own AI provider keys (BYOK), from Ajustes → IA (issue #612, D5-D6).

## Who can (issue #186 audit)

**Administration, the three routes.** A key spends the studio's account at the
provider and is a credential for the whole studio: the #186 criterion for
administration. A member does not even learn that a key exists.

## What leaves

Never the key. The list says which providers have one, its last four characters, its
status and when it was last checked. A saved key is sealed (`aerset_domain.byok`) and
the plaintext exists in this process for the length of one request.

## The body is NOT validated by Pydantic, on purpose

FastAPI's default 422 echoes the rejected `input`. A `min_length` on the key field
would therefore print a too-short key back, into the response and into whatever
logs or traces carry it. The field is a bare `Any` (a non-string would be a 422 that echoes it) and the shape check is ours
(`looks_like_a_key`), which answers with a sentence that never quotes the value.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select

from aerset_api import ai_keys
from aerset_api.auth import RequireAdmin
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.refusals import AiKeyRefused, AiKeyUnavailable
from aerset_domain import byok
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import AiProviderKey

router = APIRouter(prefix="/ai/keys", tags=["ai-keys"])
log = structlog.get_logger()

ProviderName = Literal["gemini", "openai"]
_LABEL = {byok.PROVIDER_GEMINI: "Gemini", byok.PROVIDER_OPENAI: "OpenAI"}


class AiKeyOut(BaseModel):
    provider: str
    has_key: bool
    masked: str | None = None
    status: str | None = None
    checked_at: datetime | None = None
    models: list[str]


class AiKeysPage(BaseModel):
    items: list[AiKeyOut]
    configured: bool


class AiKeyIn(BaseModel):
    # `Any`, not `SecretStr`: a body whose `key` is not a string would be refused by
    # pydantic BEFORE the route runs, and FastAPI's 422 echoes the rejected input —
    # which is a credential the caller just pasted. The route checks the type itself.
    key: Any


def _out(provider: str, row: AiProviderKey | None) -> AiKeyOut:
    return AiKeyOut(
        provider=provider,
        has_key=row is not None,
        masked=f"…{row.last4}" if row is not None else None,
        status=row.status if row is not None else None,
        checked_at=row.checked_at if row is not None else None,
        models=list(byok.banked_models(provider)),
    )


def _configured() -> bool:
    try:
        ai_keys.wrapper_for(get_settings())
    except byok.NotConfigured:
        return False
    return True


@router.get("", response_model=AiKeysPage)
async def list_ai_keys(session: DbSession, principal: RequireAdmin) -> AiKeysPage:
    rows = (
        await session.execute(
            select(AiProviderKey).where(AiProviderKey.tenant_id == principal.tenant_id)
        )
    ).scalars()
    by_provider = {r.provider: r for r in rows}
    return AiKeysPage(
        items=[_out(p, by_provider.get(p)) for p in byok.PROVIDERS],
        configured=_configured(),
    )


@router.put("/{provider}", response_model=AiKeyOut)
async def put_ai_key(
    provider: ProviderName, body: AiKeyIn, session: DbSession, principal: RequireAdmin
) -> AiKeyOut:
    """Validate with one free call to the provider, seal, store. Replacing is the same call."""
    label = _LABEL[provider]
    raw = body.key if isinstance(body.key, str) else ""
    plaintext = byok.ProviderKey(raw.strip())
    if not byok.looks_like_a_key(provider, plaintext):
        raise AiKeyRefused(
            refusal("ai_key.malformed", principal.locale, provider=label), code="ai_key.malformed"
        )
    try:
        wrapper = ai_keys.wrapper_for(get_settings())
    except byok.NotConfigured:
        raise AiKeyUnavailable(
            refusal("ai_key.unavailable", principal.locale), code="ai_key.unavailable"
        ) from None
    verdict = await byok.validate(provider, plaintext)
    if verdict == byok.STATUS_INVALID:
        log.info("ai_key_rejected", provider=provider, tenant_id=principal.tenant_id)
        raise AiKeyRefused(
            refusal("ai_key.rejected", principal.locale, provider=label), code="ai_key.rejected"
        )
    row = await ai_keys.store(
        session,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        provider=provider,
        plaintext=plaintext,
        status=verdict,
        wrapper=wrapper,
    )
    log.info("ai_key_saved", provider=provider, tenant_id=principal.tenant_id, status=verdict)
    return _out(provider, row)


@router.delete("/{provider}", status_code=204)
async def delete_ai_key(
    provider: ProviderName, session: DbSession, principal: RequireAdmin
) -> None:
    """Removing a key deletes it. Removing one that is not there is not an error."""
    await ai_keys.remove(session, tenant_id=principal.tenant_id, provider=provider)
    log.info("ai_key_removed", provider=provider, tenant_id=principal.tenant_id)
