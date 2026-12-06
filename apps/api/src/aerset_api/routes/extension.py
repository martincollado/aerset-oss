# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tokens the browser extension uses instead of the session cookie.

The cookie is SameSite=Lax and will not travel to drones.ses.mir.es, so the
extension needs its own credential. Relaxing the cookie instead would weaken
every request on the platform to make one feature convenient.

The plaintext token exists in exactly one response — the one that creates it.
Afterwards only its hash is stored, so listing tokens can show when each was
last used but can never show the token again.

The `.where(tenant_id == principal)` below used to be the WHOLE of the isolation
on this table: it had no RLS, so forgetting it here returned every tenant's
credentials rather than none. Migration 0060 put the usual policy behind it, so
these three routes are now backstopped like every other tenant table and the
filter is what it is everywhere else — explicit, and not load-bearing on its own.

## Who can (issue #186 audit)

The repository's criterion asks for an administrator for whatever changes **what
the studio IS or what it pays** —money, plan, members, public address, account
deletion, credentials and tokens— and leaves the day's work to any member. This
is the one family where the verdict is not the list's, and the reason has to be
written down before it looks to somebody like an oversight:

- **Minting a token is a PERSONAL act, not the studio's.** The row carries a
  `user_id` and `_resolve_extension_token` hands whoever presents it **their own
  role**, so a `member` with a token can do nothing they could not already do
  with their browser. Closing it to administration would take away not one
  permission: what it would produce is the administrator minting one and handing
  it round, i.e. **a credential shared between pilots**, which is worse security
  than one per person and on top of that erases whose each `last_used_at` is. And
  it would leave the pilots —the very people it was built for— without the
  extension, i.e. without the MIR form being filled in, which is the day's work.
- **Revoking IS shared out, and that is the half that changed with #60.** Anyone
  can revoke their own, because the urgent case is «my laptop is gone» and asking
  for an administrator there is asking for the access to stay alive a few hours
  longer. Revoking SOMEBODY ELSE'S is an act of administration —you take a tool
  away from a colleague— and since a tenant can hold two people that stopped
  being a distinction without a difference. See `revoke_token`.
- **And what really closed issue #184's door is neither of the two**: a token
  outlived its owner's removal. That was fixed in
  `auth.py::_resolve_extension_token` by changing a `LEFT JOIN` into a `JOIN`,
  and no role gate would have touched it.
"""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from aerset_api.auth import CurrentPrincipal, hash_token, new_extension_token
from aerset_api.deps import DbSession
from aerset_api.refusals import CredentialForbidden
from aerset_api.routes._helpers import get_tenant_owned_or_404
from aerset_domain.enums import MemberRole
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import ExtensionToken
from aerset_domain.tokens import EXTENSION_TOKEN_IDLE_DAYS

router = APIRouter(prefix="/extension-tokens", tags=["extension"])


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None
    #: The App Review demo link (migration 0148): redeemed without being spent,
    #: one new family per phone. Revoking it revokes every family in `born_from`.
    review_demo: bool = False
    #: On a family a demo gave birth to, that demo's id — so the list can say
    #: where the credential came from and that revoking the demo takes it along.
    born_from: uuid.UUID | None = None


class TokensPage(BaseModel):
    """The list and the RULE that governs it, together.

    `idle_days` travels here so the screen does not have to repeat the number:
    the policy lives in `aerset_domain.tokens` and changing it there changes
    what is shown. Written by hand in the web, the day the window is adjusted the
    interface would go on promising ninety days.
    """

    items: list[TokenOut]
    idle_days: int


class TokenCreated(TokenOut):
    """The only response that ever carries the plaintext."""

    token: str


@router.get("", response_model=TokensPage)
async def list_tokens(session: DbSession, principal: CurrentPrincipal) -> TokensPage:
    # **`replaced_by IS NULL` is «this row is current»** (migration 0120). Every
    # rotation of a phone's credential leaves a TOMBSTONE — a sibling row holding
    # the spent refresh, revoked from birth — so without this filter a handset
    # that has refreshed four hundred times would show up as four hundred
    # credentials in this list, and the one that can actually be revoked would be
    # impossible to pick out. A row PENDING a link code is deliberately still
    # shown: it is a grant in flight, it has a name and a date, and somebody has
    # to be able to revoke a code nobody ever scanned.
    rows = await session.execute(
        select(ExtensionToken)
        .where(
            ExtensionToken.tenant_id == principal.tenant_id,
            ExtensionToken.replaced_by.is_(None),
        )
        .order_by(ExtensionToken.created_at.desc())
    )
    return TokensPage(
        items=[TokenOut.model_validate(r) for r in rows.scalars()],
        idle_days=EXTENSION_TOKEN_IDLE_DAYS,
    )


@router.post("", response_model=TokenCreated, status_code=201)
async def create_token(
    session: DbSession, principal: CurrentPrincipal, name: str = "Extensión"
) -> TokenCreated:
    plaintext = new_extension_token()
    row = ExtensionToken(
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        token_hash=hash_token(plaintext),
        name=name,
    )
    session.add(row)
    await session.flush()
    return TokenCreated(
        id=row.id,
        name=row.name,
        created_at=row.created_at,
        last_used_at=None,
        revoked_at=None,
        token=plaintext,
    )


@router.delete("/{token_id}", status_code=204)
async def revoke_token(
    token_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> None:
    """Revoked, not deleted: the row is the audit trail of what was granted.

    **Your own always; somebody else's, administration only** (issue #186).
    While a tenant held a single person, «my token» and «a token of this studio»
    were the same set and this distinction granted nothing; with two, a `member`
    could leave any colleague without their extension.

    **403 and not 404**, the other way round from another studio's invitation:
    there, telling «it does not exist» from «it is not yours» would be an oracle
    for enumerating other people's invitations, and here there is nothing to
    enumerate — whoever asks has already seen that token in
    `GET /v1/extension-tokens`, which is their own studio's list. A 404 would
    tell them their token has vanished, which is a lie.
    """
    row = await get_tenant_owned_or_404(session, ExtensionToken, principal.tenant_id, token_id)
    # **The App Review demo is revoked from the STUDIO, never from a device**
    # (migration 0148). Every reviewer's phone that redeemed it holds a family of
    # its own and unlinks that one through `POST /v1/auth/revoke`; the only device
    # that can reach this line holding the demo is a phone whose upgrade was
    # refused by a cap, and its «Desenlazar» would otherwise take the link away
    # from every reviewer still to come — and, by the cascade, every phone already
    # inside. The browser session (no `extension_token_id`) and the operator's
    # script are the two places that decide a review is over.
    if row.review_demo and principal.extension_token_id is not None:
        raise CredentialForbidden(
            refusal("credential.review_demo_link", principal.locale),
            code="credential.review_demo_link",
        )
    if row.user_id != principal.user_id and not principal.has_at_least(MemberRole.ADMIN):
        raise CredentialForbidden(
            refusal("credential.not_yours", principal.locale), code="credential.not_yours"
        )
    # On a demo, the trigger of 0148 revokes every family born from it in this
    # same statement, under this same tenant policy.
    row.revoked_at = datetime.now(tz=UTC)
    await session.flush()
