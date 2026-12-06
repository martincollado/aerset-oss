# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's API keys for third parties (issue #585, scopes and expiry #294).

Created, listed and revoked from Ajustes; the briefing they open lives in
`routes/drone_briefing.py`, behind `auth.api_key_principal`. What a key is and
why it is not an extension token is in `aerset_domain.api_keys`.

The plaintext exists in exactly one response — the one that creates it.
Afterwards only its hash and its first characters are stored, so the list can
say which key is which and when each was last used, and never show one again.

## Who can (issue #186 audit)

**Administration, the three routes**, and here the verdict is the list's and not
the extension's exception. An extension token is the PERSON (it opens what the
browser opens, so a member minting one gains nothing). A key is handed to
somebody else's server and spends the STUDIO's monthly briefings: it changes
what the studio gives away and what it consumes, which is the #186 criterion
for administration. Listing is administration too, so a member does not learn
which integrations exist; revoking anyone's key is administration because the
urgent case («this key leaked») is a studio decision, and an administrator is
who acts on it.

**403 and not 404** on revoking another studio's key is not a question here:
`get_tenant_owned_or_404` answers 404 for a key of another studio, because the
policy hides it and there is nothing this caller has ever seen.
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from aerset_api.auth import RequireAdmin, hash_token, require_capability
from aerset_api.deps import DbSession
from aerset_api.refusals import ApiKeyConflict, InvalidApiKey
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_domain.api_keys import (
    CAPABILITY_OF_SCOPE,
    MAX_ACTIVE_KEYS,
    MAX_NAME,
    SCOPE_DRONES_READ,
    SCOPES,
    new_api_key,
    visible_prefix,
)
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import ApiKey

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


class ApiKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    created_at: datetime
    expires_at: datetime | None = None
    last_used_at: datetime | None
    revoked_at: datetime | None


class ApiKeysPage(BaseModel):
    """The list and the rule that governs it, together (the `TokensPage` shape)."""

    items: list[ApiKeyOut]
    max_active: int


class ApiKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NAME)
    #: Omitted = the briefing key of #585. The studio API's scopes are `read:*`,
    #: `webhooks:manage` and `mcp:studio` (`api_keys.STUDIO_API_SCOPES`); each one needs the
    #: edition's capability, asked here AND on every request the key makes.
    scopes: list[str] = Field(default_factory=lambda: [SCOPE_DRONES_READ], max_length=16)
    #: Optional expiry; past it the key stops opening (`app_use_api_key`).
    expires_at: datetime | None = None


class ApiKeyCreated(ApiKeyOut):
    """The only response that ever carries the plaintext."""

    key: str


@router.get("", response_model=ApiKeysPage)
async def list_api_keys(session: DbSession, principal: RequireAdmin) -> ApiKeysPage:
    rows = await session.execute(
        select(ApiKey)
        .where(ApiKey.tenant_id == principal.tenant_id)
        .order_by(ApiKey.created_at.desc())
    )
    return ApiKeysPage(
        items=[ApiKeyOut.model_validate(r) for r in rows.scalars()],
        max_active=MAX_ACTIVE_KEYS,
    )


@router.post("", response_model=ApiKeyCreated, status_code=201)
async def create_api_key(
    body: ApiKeyIn, session: DbSession, principal: RequireAdmin
) -> ApiKeyCreated:
    live = await session.scalar(
        select(func.count())
        .select_from(ApiKey)
        .where(ApiKey.tenant_id == principal.tenant_id, ApiKey.revoked_at.is_(None))
    )
    if (live or 0) >= MAX_ACTIVE_KEYS:
        raise ApiKeyConflict(
            refusal("api_key.too_many", principal.locale, count=MAX_ACTIVE_KEYS),
            code="api_key.too_many",
        )
    scopes = sorted(set(body.scopes))
    if not scopes:
        raise InvalidApiKey(
            refusal("api_key.scopes_empty", principal.locale), code="api_key.scopes_empty"
        )
    for scope in scopes:
        if scope not in SCOPES:
            raise InvalidApiKey(
                refusal("api_key.scope_unknown", principal.locale, scope=scope),
                code="api_key.scope_unknown",
            )
    for needed in sorted({CAPABILITY_OF_SCOPE[s] for s in scopes if s in CAPABILITY_OF_SCOPE}):
        await require_capability(session, principal.tenant_id, needed, principal.locale)
    expires_at = body.expires_at
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= datetime.now(tz=UTC):
            raise InvalidApiKey(
                refusal("api_key.expiry_past", principal.locale), code="api_key.expiry_past"
            )
    plaintext = new_api_key()
    row = ApiKey(
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        name=body.name.strip() or "Lightwake",
        key_prefix=visible_prefix(plaintext),
        key_hash=hash_token(plaintext),
        scopes=scopes,
        expires_at=expires_at,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return ApiKeyCreated(
        id=row.id,
        name=row.name,
        key_prefix=row.key_prefix,
        scopes=list(row.scopes),
        created_at=row.created_at,
        expires_at=row.expires_at,
        last_used_at=None,
        revoked_at=None,
        key=plaintext,
    )


@router.delete("/{key_id}", status_code=204)
async def revoke_api_key(key_id: uuid.UUID, session: DbSession, principal: RequireAdmin) -> None:
    """Revoked, not deleted: the row is the record of what was granted.

    It stops opening on the very next request: the door has no cache.
    Revoking twice is not an error and does not move the first date.
    """
    row = await get_tenant_owned_or_404(session, ApiKey, principal.tenant_id, key_id)
    if row.revoked_at is None:
        row.revoked_at = datetime.now(tz=UTC)
        await session.flush()
