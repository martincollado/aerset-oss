# SPDX-License-Identifier: AGPL-3.0-or-later
"""The phone says it can be rung, and takes it back — issue #263.

The bell of this product is written in three places and read in three: the
studio's panel (`notifications`, migration 0013), the person's own list
(`user_notifications`, 0099) and, since 0117, an inbox. This is the door for the
fourth reader, which is the only one that reaches somebody who is not looking at
a screen: the lock screen of the phone that is in the field.

## What a registration IS, and why it is bound to a credential

A push token is Expo's opaque name for one INSTALL of the app. It is not a
property of a person: the same handset re-linked to a colleague's account must
stop receiving the first person's bells, and the honest way to say that in a
schema is to hang the row off the credential the app is holding
(`device_push_tokens.extension_token_id`, migration 0118). So these routes are
**only ever reachable with an `aex_` credential** — a browser session has none,
and binding a lock screen to a cookie would leave a row nothing can revoke.

`Principal.extension_token_id` is what says which one, and it arrives on the row
`app_use_extension_token` already returns (0118 widened it). `None` is the
ordinary case for the web and for the development bypass, and it is refused with
a sentence rather than guessed at.

## Registration goes through a DEFINER and the reason is measured RLS

`POST` is an upsert by token, and the row it has to overwrite may be **invisible
to the caller**: a handset linked to somebody else yesterday holds a row this
person's policy hides, and `INSERT … ON CONFLICT DO UPDATE` then fails outright
instead of reassigning it. So the write is `app_register_push_token`, a
`SECURITY DEFINER` behind 0052's switch that reads the studio and the person off
`extension_tokens` rather than taking them as arguments — which is what stops the
door being usable to plant a handset in somebody else's name. The application
role holds `SELECT` and `DELETE` on the table and no `INSERT` at all.

`NULL` back from that function means «that credential does not exist or has been
revoked», and the answer is the same 401-shaped sentence `auth.py` gives for the
three ways a credential dies: the phone cannot tell them apart and the only
action that helps in all three is to link again.

## Who can (issue #186 audit)

**Any member, all five**, and the criterion of #186 —an administrator for
whatever changes what the studio IS or what it pays— is applied here exactly as
`routes/extension.py` applies it to minting a credential, which is the family this
one hangs off.

- **Registering, reading and forgetting a handset is a PERSONAL act.** The row
  carries a `user_id` and an `extension_token_id`, and RLS narrows every one of
  the three to the caller's own phone: a `member` with the app can do nothing they
  could not already do with the bell inside it. Closing it to administration would
  not take away one permission — what it would produce is the administrator
  registering phones on other people's behalf, which is not a thing a lock screen
  allows, and the pilots (the very people the app exists for) with no notifications.
- **The preference is the person's own**, about what reaches a device in their
  pocket, so an organisation deciding it would be an organisation deciding what
  buzzes somebody's phone.

**Nothing here touches money or identity.** A push token is not a credential: it
is a name Expo gives an install, this API never returns it (only `registered`),
and its whole blast radius is «a notice appears on a lock screen». The one thing
that IS a credential — the `aex_` token these routes hang off — is minted and
revoked in `routes/extension.py`, under that file's own written decision.

## The preference is the PERSON's and this is its only writer

`"user".notices_by_push` (0118) is `NOT NULL DEFAULT true`, so this is «everybody
minus whoever turned it off» and not «whoever asked»: the bell already exists and
a push is a copy of it, the same defensible default `notices_by_email` has.

**It is written HERE and not by Node, which is a deliberate exception to a real
rule.** `"user"` is Better Auth's table and the house rule is that Node is its
only writer, because two writers of one column is how they come to disagree. The
invariant that rule protects is «one writer per column», and it is kept: there is
no web screen for this switch and there cannot usefully be one, because the only
surface that can decide whether a handset rings is the handset, and it speaks to
this API and to nothing else. The day `/studio/cuenta` grows the switch, one of
the two has to give it up.
"""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Path
from pydantic import BaseModel, Field
from sqlalchemy import text

from aerset_api.auth import CurrentPrincipal
from aerset_api.community.context import set_user_context
from aerset_api.deps import DbSession
from aerset_domain.errors import ForbiddenError

router = APIRouter(prefix="/devices", tags=["devices"])

#: The two stores this product can be installed from. Kept as a `Literal` and
#: NOT as a free string: the column carries a `CHECK` (migration 0118), so a
#: third value would be a 500 from the database instead of a 422 from the edge,
#: and the contract would promise something the schema refuses.
Platform = Literal["ios", "android"]

#: What the phone is told when it presents something that is not a device
#: credential. Spanish, in the file, exactly as `routes/extension.py` words its
#: own refusal: `ForbiddenError` is not one of the coded families
#: (`test_error_codes.py`), and this is a sentence a pilot reads once and acts on.
_NOT_A_DEVICE = (
    "Los avisos en el móvil se registran con la credencial de la app. "
    "Vuelve a enlazar el teléfono desde el estudio."
)


class PushRegistration(BaseModel):
    """What this phone's registration looks like, plus the person's own switch.

    The two travel together because the screen that reads them is one row in
    Ajustes: «Avisos en este teléfono», which is off when EITHER the handset is
    not registered or the person has said no. Two calls for one row would be two
    ways for that row to be half right.
    """

    #: Whether this credential has a handset registered right now.
    registered: bool
    platform: Platform | None = None
    app_version: str | None = None
    last_seen_at: datetime | None = None
    #: The PERSON's switch, not the device's. See the module header.
    notices_by_push: bool


class RegisterPushToken(BaseModel):
    """The body of `POST /v1/devices/push-token`."""

    #: Expo's own string, `ExponentPushToken[...]`. Opaque here on purpose: what
    #: makes it valid is Expo's answer, and a shape checked in two places is a
    #: shape that will be checked differently in two places.
    token: str = Field(min_length=8, max_length=300)
    platform: Platform
    #: Which build registered, for a report about a phone. Optional: a version is
    #: not a credential, so a client that does not send one is still answered.
    app_version: str | None = Field(default=None, max_length=40)


class PushPreferences(BaseModel):
    """The body of `PATCH /v1/devices/preferences`, and its answer."""

    notices_by_push: bool


async def _switch(session: DbSession, user_id: str) -> bool:
    """The person's own switch. Missing account is `True`, which cannot happen —
    the principal exists — and is the same direction as the column's default."""
    row = (
        await session.execute(
            text('SELECT notices_by_push FROM "user" WHERE id = :u'), {"u": user_id}
        )
    ).first()
    return bool(row[0]) if row is not None else True


async def _registration(session: DbSession, principal: CurrentPrincipal) -> PushRegistration:
    """This credential's handset, read under the PERSON's context.

    `set_user_context` and not just the tenant the middleware sets: the policy of
    0118 wants both halves, and without `app.user_id` this reads zero rows and no
    error — the trap this repository has written down more times than any other.
    """
    await set_user_context(session, principal.user_id)
    row = (
        await session.execute(
            text(
                "SELECT platform, app_version, last_seen_at FROM device_push_tokens "
                "WHERE extension_token_id = CAST(:c AS uuid) AND user_id = :u"
            ),
            {"c": principal.extension_token_id, "u": principal.user_id},
        )
    ).first()
    switch = await _switch(session, principal.user_id)
    if row is None:
        return PushRegistration(registered=False, notices_by_push=switch)
    platform, app_version, last_seen_at = row
    return PushRegistration(
        registered=True,
        platform=platform,
        app_version=app_version,
        last_seen_at=last_seen_at,
        notices_by_push=switch,
    )


def _require_a_device(principal: CurrentPrincipal) -> str:
    if not principal.extension_token_id:
        raise ForbiddenError(_NOT_A_DEVICE)
    return principal.extension_token_id


@router.get("/push-token", response_model=PushRegistration)
async def read_push_token(session: DbSession, principal: CurrentPrincipal) -> PushRegistration:
    """Whether this phone is registered, and whether the person wants it rung.

    It never returns the token itself. There is nothing to hide from the phone
    that sent it, but a route that echoes a credential is a route somebody
    eventually logs.
    """
    _require_a_device(principal)
    return await _registration(session, principal)


@router.post("/push-token", response_model=PushRegistration)
async def register_push_token(
    body: RegisterPushToken, session: DbSession, principal: CurrentPrincipal
) -> PushRegistration:
    """Upsert by token, bound to the credential that is calling.

    **200 and not 201, because this is idempotent by design.** The app registers
    on every start and every time the OS rotates the token, so the ordinary
    outcome is «the same handset, seen again»; answering 201 to that would make a
    client believe it had created something each time.
    """
    credential = _require_a_device(principal)
    written = (
        await session.execute(
            text("SELECT app_register_push_token(CAST(:c AS uuid), :t, :p, :v)"),
            {
                "c": credential,
                "t": body.token,
                "p": body.platform,
                "v": body.app_version,
            },
        )
    ).scalar()
    if written is None:
        # The credential is gone or revoked. The same sentence as «this is not a
        # device credential», deliberately: the phone cannot act differently on
        # the two, and telling them apart would say whether a given credential
        # ever existed.
        raise ForbiddenError(_NOT_A_DEVICE)
    await session.flush()
    return await _registration(session, principal)


@router.delete("/push-token/{token}", status_code=204)
async def forget_push_token(
    token: Annotated[str, Path(min_length=8, max_length=300)],
    session: DbSession,
    principal: CurrentPrincipal,
) -> None:
    """This phone stops being rung. **204 whether or not there was a row.**

    Idempotent on purpose and with no oracle: «there was nothing to forget» and
    «that token is somebody else's» are the same answer, because the policy of
    0118 hides the second and a 404 would confirm the token exists somewhere.
    Unlinking calls this before revoking its credential; the FK cascade is the
    backstop for the row, and `notice_push` skips a revoked credential, so this
    route is the fast path and never the only one.
    """
    _require_a_device(principal)
    await set_user_context(session, principal.user_id)
    await session.execute(
        text("DELETE FROM device_push_tokens WHERE push_token = :t AND user_id = :u"),
        {"t": token, "u": principal.user_id},
    )


@router.get("/preferences", response_model=PushPreferences)
async def read_preferences(session: DbSession, principal: CurrentPrincipal) -> PushPreferences:
    """The person's push switch on its own, for a caller that has no handset yet."""
    return PushPreferences(notices_by_push=await _switch(session, principal.user_id))


@router.patch("/preferences", response_model=PushPreferences)
async def write_preferences(
    body: PushPreferences, session: DbSession, principal: CurrentPrincipal
) -> PushPreferences:
    """Turn the push copy of the bell on or off, for this PERSON.

    Not gated on a device credential, unlike the four routes above: this is a
    preference about a person and not about a handset, and somebody who has just
    lost their phone should be able to silence it from anywhere. What it does NOT
    do is delete the registration — the bell keeps existing either way, and a
    switch that also destroyed rows would make «on again» mean «link again».
    """
    await session.execute(
        text('UPDATE "user" SET notices_by_push = :v WHERE id = :u'),
        {"v": body.notices_by_push, "u": principal.user_id},
    )
    return PushPreferences(notices_by_push=body.notices_by_push)
