# SPDX-License-Identifier: AGPL-3.0-or-later
"""The data-deletion callback Meta requires (issue #228).

Meta will not let an app with Facebook Login be published without a **Data
Deletion Request Callback URL**: when somebody removes the app from their
Facebook settings and asks for their data to be deleted, Meta makes a `POST`
here and expects a JSON with two fields. This is that endpoint.

## The shape is Meta's and is copied from their documentation, not from memory

Checked on 2026-08-20 against
`developers.facebook.com/docs/development/create-an-app/app-dashboard/data-deletion-callback/`:

  - `POST`, with **one** form parameter: `signed_request`.
  - The value is `<firma>.<carga>`, both halves in **base64url**. The signature
    is an `HMAC-SHA256` of the payload **exactly as it travels** (the base64url
    string, not the decoded payload) with the App Secret.
  - The decoded payload is a JSON with `algorithm`, `issued_at` and `user_id`.
  - The answer has to be `{"url": ..., "confirmation_code": ...}`, with those
    exact names.
  - That `url` has to show that person **the state of their request, and the
    justification of any refusal to delete**.

## What «dato de Meta» is here, MEASURED and not assumed

Better Auth writes whatever comes from a provider in two places and only two:

  - the `account` row with `providerId = 'facebook'` — that person's identifier
    at Meta, the tokens and the `scope`;
  - and, **only if that account WAS BORN of Meta**, the `name`, the `image` and
    the `email` of `user`, which is what `createOAuthUser` copies from the
    profile at signup.

What never happens is a later link rewriting the `user`: that would be
`account.accountLinking.updateUserInfoOnLink`, which is `false` by default and
which `lib/auth.ts` does not switch on (checked in
`dist/oauth2/link-account.mjs::applyUpdateUserInfoOnLink`, 1.6.25).

From there come the two outcomes, and they differ because the data differ:

  - **Meta was the ONLY credential** → the whole account is of Meta origin, so it
    is deleted whole, through `app_delete_account()`, which is the real deletion
    that already exists and the same one `DELETE /v1/account` presses.
  - **There was another credential** (Google, Apple) → what is Meta's is the
    `account` row and nothing else. That row is deleted. **The account is NOT
    touched**, and that is not lukewarmness: that account existed before Meta, it
    has a studio inside that may belong to more people, and destroying it from a
    webhook would be deleting third parties' work over a checkbox somebody ticked
    on Facebook.

## What the endpoint can ASSERT, and what it cannot

It can assert that what was Meta's is gone, because it deletes **before**
answering: this is synchronous. It cannot assert the state of a CONCRETE request
days later, because there is no request table — and there is none on purpose:
keeping a record for every deletion request would mean keeping the Meta
identifier of whoever asked for nothing of theirs to remain. So the status page
explains what ALWAYS happens, which is exactly what happened, and the
confirmation code is DERIVED instead of stored.

## The confirmation code is derived, not invented and not stored

It is an HMAC of the Meta identifier with the App Secret, truncated. Three
properties a random one does not have: no table is needed, it is the same if Meta
retries —so a retry does not look like a second request— and whoever handles a
complaint can recompute it. And it is not guessable by a third party, because it
depends on the secret.

## Who can (issue #186 audit)

**Nobody with a session: this route carries NO principal, and it is the product's
second one published to the internet.** Its SIGNATURE authenticates it, exactly
like the Stripe webhook: without `META_CLIENT_SECRET` the endpoint answers 404
—it does not exist— and with it a request whose signature does not match is
refused before the body is looked at. A `CurrentPrincipal` here would not be
safer, it would be impossible: the caller is a Meta server and has no session of
ours.

## And since issue #237 it carries a CAP, which is a different question

The wave-50 security pass filed this endpoint as public and unlimited. It is not
exploitable —the signature is what nobody without the App Secret can produce—
and it was unlimited all the same, for a reason worth keeping: the sentence «the
only API route published to the internet is Stripe's webhook» was written before
#228 and stayed. It was not an out-of-date count, it was the PREMISE behind
«only the webhook needs a cap here», so this route inherited an absence nobody
decided. What a cap bounds is what a signed flood costs: the `account` lookup
below, once per delivery. `rate_limits.WEBHOOK_META` carries the number and what
it was chosen against; see the comment beside the call for why it sits where it
sits.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from typing import Annotated

import structlog
from fastapi import APIRouter, Form, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.ratelimit import RateExceeded, hit_limit, note_excess
from aerset_api.routes.account import run_account_deletion
from aerset_domain.language import DEFAULT_LOCALE
from aerset_domain.rate_limits import WEBHOOK_META

router = APIRouter(tags=["meta"])
log = structlog.get_logger()

#: The `providerId` Better Auth writes a Meta account with. It is `facebook`
#: and not `meta` because it is the provider's identifier in the plugin, not the
#: commercial name. See `apps/web/src/lib/providers.ts`.
PROVIDER_ID = "facebook"

#: How many characters of the HMAC travel as the confirmation code. 16 hex are
#: 64 bits: plenty for it not to repeat and short enough to fit in an email and
#: in a complaint form.
CODE_LEN = 16


class DeletionAck(BaseModel):
    """The two fields Meta expects, with THEIR names.

    It is declared instead of returning a `dict` so that the names are written
    once and a change of shape is a visible change: they are a contract with a
    third party, not an answer of ours.
    """

    url: str
    confirmation_code: str


def _b64url(value: str) -> bytes:
    """Base64url with no padding, which is how Meta sends it."""
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def signed_request_payload(signed_request: str, app_secret: str) -> dict[str, object] | None:
    """The payload of the `signed_request`, or `None` if the signature is no good.

    **The signature is checked over the payload EXACTLY AS IT TRAVELS**, not over
    the decoded JSON: base64 is not canonical —the same object admits several
    encodings— so verifying over what was decoded and re-encoding it is how a gap
    opens between what was signed and what was read.

    `compare_digest` and not `==`: comparing a MAC with the ordinary operator
    leaks through timing how many bytes match.

    `algorithm` is checked too, because it is a field of the payload and
    therefore chosen by whoever signs: accepting any value would be accepting
    that the message itself says what it is validated with.
    """
    parts = signed_request.split(".")
    if len(parts) != 2:
        return None
    signature_b64, payload_b64 = parts
    try:
        signature = _b64url(signature_b64)
        raw = _b64url(payload_b64)
    except binascii.Error, ValueError:
        return None
    expected = hmac.new(app_secret.encode(), payload_b64.encode(), hashlib.sha256).digest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError, UnicodeDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    if str(payload.get("algorithm", "")).upper() != "HMAC-SHA256":
        return None
    return payload


def confirmation_code_for(meta_user_id: str, app_secret: str) -> str:
    """The acknowledgement returned to Meta and recognised by the status page."""
    return hmac.new(
        app_secret.encode(), f"meta-deletion:{meta_user_id}".encode(), hashlib.sha256
    ).hexdigest()[:CODE_LEN]


@router.post("/meta/data-deletion", response_model=DeletionAck)
async def data_deletion(
    session: DbSession,
    signed_request: Annotated[str, Form()],
) -> DeletionAck:
    """Delete whatever is Meta's and answer with the shape Meta asks for."""
    settings = get_settings()
    secret = settings.meta_client_secret
    if not secret:
        # 404 and not 503: with no secret this endpoint does not exist. A 503
        # would say «vuelve luego» to a server that retries, and what has to be
        # fixed is the configuration, not the moment.
        raise HTTPException(status_code=404, detail="not_found")

    # The cap goes AFTER the 404 and before everything else, and the order is a
    # decision (issue #237, from the wave-50 pass). Before it, an endpoint that
    # does not exist in this environment would still spend a write on
    # `rate_limit` per request — the limiter is a statement of its own — so
    # limiting the branch that costs nothing would ADD the work it exists to
    # avoid. After it, nothing that costs anything runs unlimited: the signature
    # check and, above all, the `account` lookup below are on the far side.
    #
    # Stripe's webhook puts its cap first because its unconfigured branch is a
    # 503, i.e. a configured endpoint answering badly, not one that is absent.
    #
    # It CUTS, and that is cheap for the reason this repository already measured
    # for the refusal below: Meta retries on an error. The number and what it was
    # chosen against are in `rate_limits.WEBHOOK_META`.
    mark = await hit_limit(session, WEBHOOK_META)
    if mark.exceeded:
        note_excess(mark)
        raise RateExceeded(
            "Demasiadas llamadas seguidas en este endpoint.",
            retry_after=mark.reset_seconds,
            limit=WEBHOOK_META.limit,
        )

    payload = signed_request_payload(signed_request, secret)
    if payload is None:
        # No error body and no log of the `signed_request`: what arrives here
        # without a valid signature is anybody's traffic, and logging it whole
        # would be letting a third party write in our log.
        log.warning("meta_data_deletion_firma_invalida")
        raise HTTPException(status_code=400, detail="invalid_signed_request")

    meta_user_id = str(payload.get("user_id") or "")
    if not meta_user_id:
        log.warning("meta_data_deletion_sin_usuario")
        raise HTTPException(status_code=400, detail="invalid_signed_request")

    code = confirmation_code_for(meta_user_id, secret)
    url = f"{settings.public_site_url.rstrip('/')}/legal/borrado-de-datos-meta?code={code}"

    # `account` carries NO RLS —it is a Better Auth table, checked in the
    # catalogue on 2026-08-20: `relrowsecurity = f`— so it is queried directly and
    # not through a platform function. That absence is what has to be known when
    # reading this: there is no tenant context to set here and none is needed.
    row = (
        (
            await session.execute(
                text(
                    'SELECT a.id, a."userId" AS user_id,'
                    '       (SELECT count(*) FROM account o WHERE o."userId" = a."userId")'
                    "         AS credentials"
                    " FROM account a"
                    ' WHERE a."providerId" = :p AND a."accountId" = :aid'
                ),
                {"p": PROVIDER_ID, "aid": meta_user_id},
            )
        )
        .mappings()
        .first()
    )

    if row is None:
        # **It is not an error and it is not answered as one.** It is the most
        # normal case: somebody who tried to sign in and never got as far as
        # creating an account, or who has already deleted themselves. Meta needs
        # its acknowledgement all the same, and telling it «no lo encuentro»
        # would additionally confirm to whoever asks that that identifier is not
        # here, which is information about a person.
        log.info("meta_data_deletion_sin_cuenta", confirmation=code)
        return DeletionAck(url=url, confirmation_code=code)

    if row["credentials"] <= 1:
        # Meta was the only way in, so the whole account was born of Meta: it
        # goes whole, through the real deletion.
        try:
            # There is no reader on this path: what is on the other side is
            # Meta's server, and the refusal below is swallowed into a 200 on
            # purpose (see the header). The default locale is named rather than
            # defaulted so the absence of a person is visible in the call.
            await run_account_deletion(session, row["user_id"], locale=DEFAULT_LOCALE)
        except Exception:
            # **200 is answered all the same, and this is a decision.** Meta
            # retries on an error, and the brake most likely to fire here
            # —`sole_owner_with_members`: she is the sole owner of a studio with
            # more people in it— is NOT fixed by retrying: it is fixed by a
            # person. A 500 would turn that into an eternal retry queue and zero
            # warnings. It goes out at ERROR, which is what makes somebody see
            # it, and the status page carries the justification written down,
            # which is exactly what Meta asks for on a refusal.
            log.exception(
                "meta_data_deletion_no_pudo_borrar",
                confirmation=code,
                user=row["user_id"],
            )
            return DeletionAck(url=url, confirmation_code=code)
        log.info("meta_data_deletion_cuenta_borrada", confirmation=code)
        return DeletionAck(url=url, confirmation_code=code)

    # With another credential alive, what is Meta's is the row and nothing else.
    await session.execute(text("DELETE FROM account WHERE id = :id"), {"id": row["id"]})
    await session.commit()
    log.info(
        "meta_data_deletion_desenlazada",
        confirmation=code,
        remaining_credentials=row["credentials"] - 1,
    )
    return DeletionAck(url=url, confirmation_code=code)
