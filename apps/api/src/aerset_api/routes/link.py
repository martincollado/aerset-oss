# SPDX-License-Identifier: AGPL-3.0-or-later
"""The device credential's whole life: minted as a CODE, exchanged, rotated, revoked.

Carril **B** of `docs/decisiones/acceso-movil-dossier.md` (issue #261), on top of
migration 0120. Until this wave one opaque `aex_` did everything — it was the QR,
it was the bearer, and it only ever died by revocation or by ninety days of
silence — and §2.2 of that dossier measured what no amount of care could close:
`app_use_extension_token` writes ONE `last_used_at`, so a credential copied off a
phone and used from somewhere else looks exactly like one busy phone. **Nothing
could see a copy.**

The routes here are the shape §3.4 recommended: keep the QR grant, steal
OAuth's *ideas* rather than its apparatus. **Six since carril C1** — the sixth is
the nonce a phone asks Apple to attest against. **Carril C2 added no seventh**, and
that absence is the decision: the rotation signs itself with the token it is
already presenting, so there is no nonce route and no extra round trip on the hot
path of every handset. `refresh`'s docstring carries the arithmetic. **Wave 78
added no seventh route either** — what it added is a seventh DOOR,
`app_peek_extension_token_family` (migration 0124), which is what lets the rotation
be checked before it happens.

| Route | Who calls it | What it is |
|---|---|---|
| `POST /v1/link/code` | the studio, in a browser | mints a one-time code with a TEN MINUTE life. **The row it writes carries no access token at all** |
| `POST /v1/link/challenge` | a phone with NO credential | a one-time nonce bound to that code, for App Attest (carril C1) |
| `POST /v1/link/exchange` | a phone with NO credential | the code, once, for an `(access, refresh)` pair — **with the proof attached where the environment asks for one** |
| `POST /v1/auth/refresh` | a phone with a pair | rotation, and **a refresh that comes back after being spent revokes the whole family** — signed by the attested key since carril C2, and the signature is verified BEFORE anything rotates since wave 78 |
| `POST /v1/auth/revoke` | a phone with either | RFC 7009's shape: hand over what you hold, be told nothing |
| `POST /v1/auth/upgrade` | a phone with a LEGACY `aex_` | rule (b) of B5: exchange it ONCE for a pair, in place — **except the App Review demo (0148), which mints a NEW family per redemption and is never spent** |

## Three of them answer with NO credential at all, and that is what they are for

`extension_tokens` has RLS since 0060, so a plain query from the application role
with no tenant context returns **zero rows and no error** — this repository's most
expensive shape of bug. Exchange, refresh and revoke therefore go through the
`SECURITY DEFINER` functions migration 0120 created, each one `SET search_path =
''` and `GRANT`ed to the application role and to nobody else. They are the door;
this module is the cable.

**`POST /v1/auth/upgrade` deliberately has no definer**, and that asymmetry is the
point: it runs behind `current_principal`, i.e. `set_config('app.tenant_id', …)`
has already happened, so the tenant policy of 0060 is exactly the boundary that
should apply to it. Ordinary `UPDATE` through the ORM, ordinary RLS.

## What a refusal says, and what it does NOT say

One sentence for every way a code or a refresh can fail —invalid, revoked,
expired, its owner removed from the studio, a refresh already spent— because
§1.2 is not negotiable: whoever tries credentials at random must not learn which
ones ever existed, and somebody who has just been removed from a studio must not
hear it from their phone. **The LOG is told the difference** (`link_refused`,
`refresh_refused`, with the reason class 0120's definers compute and eight
characters of the presented hash), which is the same split `auth.py::_refuse_bearer`
makes and the same reason: the operator is allowed to know, the caller is not.

## The caps, and the two pairs that are new

Exchange and challenge are the only routes in this file with buckets of their own
— `LINK_EXCHANGE_*` and `LINK_CHALLENGE_*`, all four **SIN MEDIR** and all four
saying so in the registry — because they are the only ones presenting a secret
that is not a bearer. **Two pairs and not one shared pair**: a healthy link hits
each route once, so sharing would make the normal act spend two places out of ten
and let a flood of challenges eat the allowance of the redemption behind it. Refresh and revoke count against the buckets carril A2 already
built (`FAILED_BEARER_*`): what they present IS a credential, a refusal there is
the same event `auth.py` counts, and a second pair of buckets for it would be two
places to read «how much is being guessed against this API».

## Who can (issue #186 audit)

- **`POST /v1/link/code`: any member**, exactly as `routes/extension.py` argues
  for minting the credential it replaces — the row carries a `user_id` and the
  phone gets *that person's* role, so closing it to administration would produce
  one credential handed round a studio, which is worse.
- **The other five: nobody, and that absence is the feature.** A phone that has
  to link has no credential yet, and a phone whose access has expired cannot
  present one. What stands in for an identity is the CODE and the definers that
  take its hash — and, since carril C1, the device's own attestation. `POST /v1/auth/upgrade` is the exception that proves it: it is the
  only one that needs the credential it is replacing.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import NoReturn

import structlog
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from aerset_api.auth import (
    CurrentPrincipal,
    _fingerprint,
    count_a_refused_credential,
    gate_the_device_door,
    hash_token,
    new_access_token,
    new_attest_challenge,
    new_link_code,
    new_refresh_token,
    set_tenant_context,
)
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.ratelimit import Mark, RateExceeded, hit_limit, note_excess
from aerset_api.refusals import DeviceAttestationRefused
from aerset_domain.app_attest import (
    AttestationRefused,
    counter_floor_of,
    verify_assertion,
    verify_attestation,
)
from aerset_domain.errors import AuthenticationError, Coded, ConflictError
from aerset_domain.language import DEFAULT_LOCALE, Locale, route_locale
from aerset_domain.messages import refusal
from aerset_domain.persistence.models import ExtensionToken
from aerset_domain.rate_limits import (
    LINK_CHALLENGE_GLOBAL,
    LINK_CHALLENGE_PER_CODE,
    LINK_EXCHANGE_GLOBAL,
    LINK_EXCHANGE_PER_CODE,
    REVIEW_DEMO_UPGRADES_PER_HOUR,
    Limit,
)
from aerset_domain.tokens import (
    ACCESS_TOKEN_TTL_S,
    ATTEST_CHALLENGE_TTL_S,
    EXTENSION_TOKEN_IDLE_DAYS,
    LINK_CODE_PREFIX,
    LINK_CODE_TTL_S,
    REFRESH_TOKEN_PREFIX,
    REVIEW_DEMO_LIVE_FAMILIES,
)

router = APIRouter(tags=["link"])
log = structlog.get_logger(__name__)

#: The partial unique index migration **0124** puts over `attestation->>'key_id'`.
#: Matched TEXTUALLY against the driver's message, which is how `routes/clients.py`
#: and `routes/crew.py` already turn an index's own refusal into a sentence its
#: reader can read — and the name is written here rather than imported because a
#: migration is not a module this package may depend on.
ATTEST_KEY_INDEX = "uq_extension_tokens_attest_key_id"


class InvalidDeviceLink(Coded, AuthenticationError):
    """A code or a refresh that does not open. **401, and it says nothing else.**

    `AuthenticationError` and not a 400, because what it refuses IS a credential
    and the phone's own middleware reads 401 as «this device has to link again» —
    which is the only action that helps in every one of the five cases.
    """


class DeviceLinkConflict(Coded, ConflictError):
    """A phone asking to upgrade a credential that is already a rotating pair.

    **409 and emphatically not 401**: the credential presented is GOOD, and a 401
    would make the app wipe a working phone over a request it should not have
    made. See `upgrade_legacy`.
    """


class LinkCodeOut(BaseModel):
    """What the studio's screen prints. The plaintext exists in this one answer.

    `token_id` is the row's id and it travels so the studio can revoke a code
    nobody ever scanned; the PHONE no longer needs it, which is the wart §3.1
    named — `POST /v1/auth/revoke` takes the secret the phone holds and never a
    row id.
    """

    id: uuid.UUID
    code: str
    expires_at: datetime
    expires_in: int


class DeviceCredentialOut(BaseModel):
    """The pair, and the only response in the product that carries two secrets.

    `expires_in` rather than an absolute instant on purpose: the phone's clock is
    not ours to trust, and every consumer of this — `src/auth/renew.ts` — turns it
    into a local deadline the moment it arrives. An absolute `expires_at` would
    make a handset with a skewed clock refresh either far too early or never.

    `token_id` is what `PushGate` re-registers against (migration 0118) and what
    the studio's list shows. **It does not change across a rotation**, which is
    exactly why 0120 rotates in place and leaves a tombstone instead of inserting
    a new head.
    """

    token_id: uuid.UUID
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "Bearer"


class ChallengeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(max_length=200)
    locale: str = Field(default=DEFAULT_LOCALE, max_length=16)


class ChallengeOut(BaseModel):
    """The nonce the phone asks Apple to attest against. Carril C1.

    `required` is a property of the ENVIRONMENT and not of the code, and it is
    published on purpose: a build that cannot attest —the simulator, a web
    build, an Android handset while Play Integrity is out of C1— has to be able
    to say on screen whether that is a state or a dead end, and the only other
    way to find out is to attempt the exchange and be refused. Publishing it
    teaches an attacker nothing they would not learn by trying once.
    """

    challenge: str
    expires_in: int
    required: bool


class ExchangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(max_length=200)
    #: The language of the PHONE, for the one sentence this route can answer with.
    #: Same field and same reasoning as the public forms': a plain `str` folded by
    #: `route_locale`, because a locale we do not serve must cost a Spanish
    #: sentence and never somebody's link.
    locale: str = Field(default=DEFAULT_LOCALE, max_length=16)
    #: Apple's attestation object and the key id it is about, both base64 (carril
    #: C1). Optional on the wire and refused at the door where the environment
    #: requires one: a field that a simulator cannot fill must not be a 422 that
    #: says «malformed request» about a phone that is behaving correctly.
    #:
    #: **There is no `client_data_hash` and there must never be one.** Expo's
    #: module computes it as `SHA256(utf8(challenge))`, so the server derives the
    #: very same value from the challenge IT issued. Accepting it from the phone
    #: would be taking the verifier's own expected value from the thing being
    #: verified, and the nonce check would stop being a check.
    #:
    #: The ceiling is generous because the object is a certificate chain plus
    #: Apple's receipt — a few kilobytes before base64 — and because the cost of
    #: guessing low is a refusal that looks like a bug on a real device.
    key_id: str | None = Field(default=None, max_length=200)
    attestation: str | None = Field(default=None, max_length=32768)


class RefreshIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(max_length=200)
    locale: str = Field(default=DEFAULT_LOCALE, max_length=16)
    #: Apple's ASSERTION over the refresh token being spent, base64 (carril C2).
    #: Optional on the wire and the rule it meets is `_assertion_refusal`'s, not
    #: this field's: a phone whose family carries no attestation must be able to
    #: rotate with nothing here, because every phone linked before the first
    #: native build is in exactly that state and none of them is doing anything
    #: wrong.
    #:
    #: **There is no `key_id` beside it and there must not be.** The key is the
    #: one the ATTESTATION established, stored on the row by C1; a key id arriving
    #: in the request would be the caller naming which key should be believed —
    #: the same mistake as a `client_data_hash` on the wire, one level along.
    #:
    #: **And there is no `client_data` either.** What is signed is the refresh
    #: token in `refresh_token` above, so the server derives the hash from a value
    #: it minted itself one rotation ago and that the caller has just presented.
    #:
    #: The ceiling is 8 KiB where the attestation's is 32: an assertion is a CBOR
    #: map with a ~70-byte ECDSA signature and 37 bytes of `authenticatorData` and
    #: NO certificate chain — under 200 characters of base64 in practice. The slack
    #: is for the `extensions` dictionary Apple's steps 7-8 describe, which this
    #: verifier does not read and a future iOS may start sending.
    assertion: str | None = Field(default=None, max_length=8192)


class RevokeIn(BaseModel):
    """RFC 7009's body, with its optional hint.

    The hint is **read and ignored**, and that is the RFC's own advice rather than
    laziness: `app_revoke_extension_family` matches the hash against both columns
    in one statement, so a client that guesses the hint wrong still revokes what
    it holds. Accepting the field without acting on it keeps a standard client
    working; refusing it would make this endpoint a shape of our own wearing the
    RFC's name.
    """

    model_config = ConfigDict(extra="forbid")

    token: str = Field(max_length=200)
    token_type_hint: str | None = Field(default=None, max_length=40)


class Revoked(BaseModel):
    """RFC 7009 answers 200 with an empty body. This is that emptiness, typed.

    It carries NOTHING about what was found: telling «that token did not exist»
    from «revoked» is the oracle §1.2 spends the whole door not opening.
    """


def _for_any_app_id(app_ids, verify):
    """Run `verify(app_id)` for each accepted App ID until one is the device's.

    Two bundle ids are live during the rename (#317). Only the refusal that says
    «this belongs to another application» moves on to the next id; any other
    refusal (a bad chain, a wrong nonce, a counter going back) is final, because
    trying the next id could not change it and would only hide the real reason.
    """
    last = None
    for app_id in app_ids:
        try:
            return verify(app_id)
        except AttestationRefused as refused:
            if refused.reason != "app":
                raise
            last = refused
    raise last if last is not None else AttestationRefused("app", "no App ID is configured")


def _pair(row_id: uuid.UUID, access: str, refresh_token: str) -> DeviceCredentialOut:
    return DeviceCredentialOut(
        token_id=row_id,
        access_token=access,
        refresh_token=refresh_token,
        expires_in=ACCESS_TOKEN_TTL_S,
    )


@router.post("/link/code", response_model=LinkCodeOut, status_code=201)
async def mint_link_code(
    session: DbSession, principal: CurrentPrincipal, name: str = "App del móvil"
) -> LinkCodeOut:
    """A one-time code for a phone, good for ten minutes.

    **The row this writes is not a credential.** `token_hash` is `NULL` — which is
    what migration 0120 made possible and what its own probe asserts — so the
    string printed under the QR cannot be presented as a bearer, and a photograph
    of the settings screen is worth nothing ten minutes later. That is §2.5, and
    before this wave the QR *was* the token: a picture of it worked for as long as
    the credential did, and scanning it twice linked two phones with nobody the
    wiser.

    It is minted per person and per act, exactly like `POST /v1/extension-tokens`,
    and it is revoked the same way and in the same list — `replaced_by IS NULL`
    keeps a family showing as one credential and not as four hundred.
    """
    code = new_link_code()
    row = ExtensionToken(
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        # Said out loud because it is the unusual half: a row with no access
        # token is a row nothing can authenticate with, which is the whole point.
        token_hash=None,
        name=name,
        link_code_hash=hash_token(code),
        link_code_expires_at=datetime.now(tz=UTC) + timedelta(seconds=LINK_CODE_TTL_S),
    )
    session.add(row)
    await session.flush()
    return LinkCodeOut(
        id=row.id,
        code=code,
        expires_at=row.link_code_expires_at,
        expires_in=LINK_CODE_TTL_S,
    )


def _app_attest_is_required() -> bool:
    """Whether THIS environment refuses a credential to a device that will not prove itself."""
    return get_settings().app_attest_required


async def _gate_the_link_buckets(
    session: DbSession, fingerprint: str, per_code: Limit, platform: Limit
) -> None:
    """The two caps of a link route, in the order carril B2 wrote and for its reason.

    **The gate comes FIRST here, which is the opposite of the house rule.** «El
    tope va DESPUÉS del 404» holds wherever the branch being protected is free,
    and neither of these is: both routes run a definer that WRITES on an indexed
    hash, so counting afterwards would notice a flood and go on paying for it.

    The session's ENGINE and not its transaction: `hit_limit` opens its own and
    commits it, which is what makes a counter survive the rollback a refusal is
    about to cause.
    """
    marks = [await hit_limit(session, per_code, fingerprint), await hit_limit(session, platform)]
    exceeded = next((mark for mark in reversed(marks) if mark.exceeded), None)
    if exceeded is not None:
        note_excess(exceeded)
        raise _too_many(exceeded)


def _refuse_a_code_of_the_wrong_shape(code: str, locale: Locale, fingerprint: str) -> None:
    """A link code that does not start with `aec_` is refused BEFORE any lookup.

    Lookups here go by `hash_token`, which is blind to the spelling, so a code
    minted before the rename (`llc_…`, retired on 2026-11-02) would otherwise still
    redeem. The wire says the same sentence as every other refusal (§1.2).
    """
    if code.startswith(LINK_CODE_PREFIX):
        return
    log.warning("link_code_refused", reason="shape", fingerprint=fingerprint)
    raise InvalidDeviceLink(
        refusal("device_link.code_refused", locale), code="device_link.code_refused"
    )


@router.post("/link/challenge", response_model=ChallengeOut)
async def challenge(body: ChallengeIn, session: DbSession) -> ChallengeOut:
    """A nonce for this link code, so the phone can ask Apple to attest against it.

    Carril **C1** of `docs/decisiones/acceso-movil-dossier.md`. It is the move
    that makes the whole thing possible and it is the one the app makes FIRST:
    Apple signs a chain over a key in the Secure Enclave **and over a nonce we
    issued**, so without a challenge of ours there is nothing that ties an
    attestation to this act rather than to some other one, captured elsewhere.

    ## What it can and cannot say

    It refuses exactly the four ways the exchange does —invalid, revoked,
    expired, its owner removed from the studio— and with **the same sentence**,
    `device_link.code_refused`, because §1.2 does not stop applying because the
    route is new: whoever tries codes at random must not learn which ones ever
    existed. The reason class goes to the LOG, like everywhere else in this file.

    ## No credential, therefore a definer

    `extension_tokens` has RLS since 0060, so a plain `UPDATE` from here matches
    nothing and says nothing. `app_issue_link_challenge` (migration 0122) is the
    door.

    ## The nonce is a plain column and this route is the only place it is minted

    Stored in plaintext, which is the one place this table does not hash — the
    server has to compute `SHA256(challenge)` to check what Apple signed, so a
    hash would make the check impossible rather than safer. It opens nothing on
    its own. See `aerset_domain/tokens.py::ATTEST_CHALLENGE_PREFIX`.
    """
    locale = route_locale(body.locale)
    fingerprint = _fingerprint(body.code)
    await _gate_the_link_buckets(
        session, fingerprint, LINK_CHALLENGE_PER_CODE, LINK_CHALLENGE_GLOBAL
    )
    _refuse_a_code_of_the_wrong_shape(body.code, locale, fingerprint)

    nonce = new_attest_challenge()
    refused = (
        await session.execute(
            text("SELECT refusal FROM app_issue_link_challenge(:code, :challenge, :ttl)"),
            {"code": hash_token(body.code), "challenge": nonce, "ttl": ATTEST_CHALLENGE_TTL_S},
        )
    ).scalar_one()
    if refused is not None:
        log.warning("link_challenge_refused", reason=refused, fingerprint=fingerprint)
        raise InvalidDeviceLink(
            refusal("device_link.code_refused", locale), code="device_link.code_refused"
        )
    return ChallengeOut(
        challenge=nonce,
        expires_in=ATTEST_CHALLENGE_TTL_S,
        required=_app_attest_is_required(),
    )


async def _attest_or_refuse(
    body: ExchangeIn, session: DbSession, locale: Locale, fingerprint: str
) -> None:
    """Verify what the phone presented, and WRITE the receipt. Carril C1.

    Called from inside `exchange`, **before** the redemption, so a credential can
    never be minted un-attested: the mint does not happen until the bytes have
    verified. A refusal raises, `deps.get_session` rolls the transaction back,
    the nonce comes back and the code is left unspent — the safe direction,
    because what a rollback un-does here is a grant that never happened. (It is
    the opposite of carril B3's trap, where a rollback un-did a **revocation**.)

    ## Three states and only one of them is an error

    - **An attestation arrives** → it is verified, and the seven checks are
      `aerset_domain/app_attest.py`'s.
    - **None arrives and this environment does not require one** → nothing
      happens at all. A laptop, a simulator, a web build and —while Play
      Integrity is out of C1— every Android handset live here, and none of them
      is doing anything wrong.
    - **None arrives and this environment requires one** → `device_attest.required`,
      whose sentence names the way out, which is a different BUILD and not a
      different QR.

    ## A fourth state since wave 78, and it is the only one with its own key

    - **An attestation arrives, verifies, and its key is ALREADY BOUND to another
      credential** → `device_attest.key_bound`. Apple's own recommendation («make
      sure that the public key doesn't already have an association with another
      user») enforced by the partial unique index of migration 0124. It is detected
      by the WRITE and not by a prior `SELECT`, and an honest device cannot reach it
      — a link always mints a fresh Secure Enclave key — so what lands there is a
      copied attestation object being replayed against a second link code.

    ## The refusal is one sentence and the reason class is for the log

    Which of Apple's checks failed —an untrusted chain, a nonce for somebody
    else's challenge, a development build in production— is exactly the kind of
    taxonomy §1.2 spends this whole file not handing to a caller. `app_attest`
    keeps it on `AttestationRefused.reason` for that reason, and it lands in one
    `WARNING` beside the code's fingerprint.
    """
    if body.attestation is None or body.key_id is None:
        if not _app_attest_is_required():
            return
        log.warning("link_attestation_missing", fingerprint=fingerprint)
        raise DeviceAttestationRefused(
            refusal("device_attest.required", locale), code="device_attest.required"
        )

    settings = get_settings()
    try:
        # `validate=True`, so a body that is not base64 is a refusal and not a
        # silently truncated blob: `b64decode` drops unknown characters by
        # default, which would hand the verifier a corrupted object and report
        # it as a broken chain.
        attestation_bytes = base64.b64decode(body.attestation, validate=True)
        key_id_bytes = base64.b64decode(body.key_id, validate=True)
    except binascii.Error, ValueError:
        log.warning("link_attestation_refused", reason="encoding", fingerprint=fingerprint)
        raise DeviceAttestationRefused(
            refusal("device_attest.refused", locale), code="device_attest.refused"
        ) from None

    spent = (
        await session.execute(
            text("SELECT challenge, refusal FROM app_spend_link_challenge(:code)"),
            {"code": hash_token(body.code)},
        )
    ).one()
    if spent.refusal is not None:
        # A code that does not open comes back as the SAME sentence the exchange
        # itself answers with, because that is what a guesser reaches; only
        # `no-challenge` is about the attestation, and telling it apart on the
        # wire would say «your code is live» to somebody who has not proved
        # anything about their device.
        log.warning("link_attestation_refused", reason=spent.refusal, fingerprint=fingerprint)
        if spent.refusal == "no-challenge":
            raise DeviceAttestationRefused(
                refusal("device_attest.refused", locale), code="device_attest.refused"
            )
        raise InvalidDeviceLink(
            refusal("device_link.code_refused", locale), code="device_link.code_refused"
        )

    try:
        attested = _for_any_app_id(
            settings.app_attest_app_ids,
            lambda app_id: verify_attestation(
                attestation=attestation_bytes,
                key_id=key_id_bytes,
                challenge=spent.challenge,
                app_id=app_id,
                allow_development=settings.app_attest_allows_development_builds,
            ),
        )
    except AttestationRefused as refused:
        log.warning("link_attestation_refused", reason=refused.reason, fingerprint=fingerprint)
        raise DeviceAttestationRefused(
            refusal("device_attest.refused", locale), code="device_attest.refused"
        ) from None

    try:
        recorded = (
            await session.execute(
                text("SELECT app_record_attestation(:code, CAST(:doc AS jsonb))"),
                {"code": hash_token(body.code), "doc": json.dumps(attested.as_document())},
            )
        ).scalar_one()
    except IntegrityError as clash:
        # **One attested key, one credential** — Apple's «make sure that the public
        # key doesn't already have an association with another user», enforced by
        # the partial unique index of 0124 and detected HERE rather than by a
        # `SELECT` in front: two link codes can be attesting with one copied object
        # in the same instant, and only the index is atomic about that.
        #
        # **A duplicate can only be a COPIED attestation object.**
        # `@expo/app-integrity`'s `generateKeyAsync` mints a fresh key per link
        # (Apple attests a key exactly once), so a phone that re-links — after a
        # reinstall, a restore, `clearCredential` — presents a key id that has never
        # existed. An honest device therefore never reaches this branch.
        #
        # An `IntegrityError` that is NOT that index is re-raised: dressing an
        # unknown clash up as «that key is bound» would be inventing a diagnosis,
        # which is `_raise_the_clash`'s rule one module along.
        if ATTEST_KEY_INDEX not in str(getattr(clash, "orig", clash)):
            raise
        log.warning("link_attestation_refused", reason="key-already-bound", fingerprint=fingerprint)
        raise DeviceAttestationRefused(
            refusal("device_attest.key_bound", locale), code="device_attest.key_bound"
        ) from None
    if recorded != 1:
        # Like `app_apply_subscription`, the count is read so a write that hit
        # nothing is a line rather than a 200. By now the code has been looked at
        # twice in this same transaction, so the only way this happens is a bug
        # in this function — and a credential minted with no receipt is exactly
        # what the ordering above exists to make impossible.
        log.error("link_attestation_not_recorded", rows=recorded, fingerprint=fingerprint)
        raise DeviceAttestationRefused(
            refusal("device_attest.refused", locale), code="device_attest.refused"
        )
    log.info(
        "device_attested",
        platform=str(attested.platform),
        environment=str(attested.environment),
        fingerprint=fingerprint,
    )


@router.post("/link/exchange", response_model=DeviceCredentialOut)
async def exchange(body: ExchangeIn, session: DbSession) -> DeviceCredentialOut:
    """The code, once, for a pair. **No credential, by construction.**

    ## The caps come FIRST here, and that is the opposite of the house rule

    «El tope va DESPUÉS del 404» holds wherever the branch being protected is
    free. It is not free here: a redemption is a definer that mints two secrets
    and writes a row, so counting afterwards would notice a flood and go on
    paying for it — the same asymmetry carril A2 wrote for the bearer door, and
    the reason both buckets say `corta` in the registry.

    **Every attempt is counted and not only the failures**, which is the other way
    round from the bearer buckets and is right: a code is redeemed exactly ONCE in
    its life, because redemption clears it. A second attempt on the same code is
    either a retry of a lost answer or somebody holding a photograph of the QR.
    There is no legitimate volume here to protect.
    """
    locale = route_locale(body.locale)
    fingerprint = _fingerprint(body.code)

    await _gate_the_link_buckets(session, fingerprint, LINK_EXCHANGE_PER_CODE, LINK_EXCHANGE_GLOBAL)
    _refuse_a_code_of_the_wrong_shape(body.code, locale, fingerprint)

    # Carril C1, and its POSITION is the property: before the redemption, so the
    # mint does not happen until the device has proved itself. It is a no-op
    # where attestation is not required, which is every laptop and every
    # simulator — see `_attest_or_refuse`.
    await _attest_or_refuse(body, session, locale, fingerprint)

    access, refresh_token = new_access_token(), new_refresh_token()
    row = (
        await session.execute(
            text("SELECT id, refusal FROM app_redeem_link_code(:code, :access, :refresh, :ttl)"),
            {
                "code": hash_token(body.code),
                "access": hash_token(access),
                "refresh": hash_token(refresh_token),
                "ttl": ACCESS_TOKEN_TTL_S,
            },
        )
    ).one()
    if row.refusal is not None:
        # The four reasons, apart in the LOG and identical on the wire. Eight
        # characters of the hash and never the code: the full sha256 IS the
        # stored column (`extension_tokens.link_code_hash`), so a line carrying it
        # could be matched against a leaked table.
        log.warning("link_exchange_refused", reason=row.refusal, fingerprint=fingerprint)
        raise InvalidDeviceLink(
            refusal("device_link.code_refused", locale), code="device_link.code_refused"
        )
    return _pair(row.id, access, refresh_token)


async def _assertion_refusal(
    body: RefreshIn,
    session: DbSession,
    *,
    token_id: uuid.UUID,
    tenant_id: str,
    document: object,
) -> str | None:
    """Does the attested key sign this rotation? Carril **C2**, and the reason class.

    Returns `None` when the rotation may PROCEED and a REASON when it may not. The
    caller revokes the family on a reason and never softens one — see `refresh`,
    which is also where the revocation is committed.

    ## THE ORDER IS C1's AGAIN SINCE WAVE 78, AND THE DOOR IS WHAT BOUGHT IT BACK

    C2 could not have it: the only way to learn which row a refresh token belongs
    to was to ask a definer, and that definer **rotates**. So the rotation went
    first and the check second, inside one transaction, with atomicity standing in
    for the ordering — and the improvement was written down for this wave.
    `app_peek_extension_token_family` (migration **0124**) is that door: it
    identifies the live head and writes NOTHING — `LANGUAGE sql STABLE`, so the
    catalogue itself says it cannot — and the row it names is the row the rotation
    will rotate, because `refresh_hash` is UNIQUE across the whole table.

    So «a rotation never happens without a verified signature» is **structural
    again**, exactly as «a credential is never minted un-attested» is at the link.
    What the peek does NOT do is classify: the five reasons stay
    `app_rotate_extension_token`'s, and this function is never the thing that says
    a credential is good.

    ## The tenant still comes from a definer's own answer

    `extension_tokens` has RLS since 0060, so a plain `SELECT` from this route
    matches zero rows and says nothing — this repository's most expensive shape of
    bug. `document` therefore arrives from the peek and is never read here, and the
    `set_config` below is for the ONE write this function makes: the counter, on the
    row, under RLS. Same move `auth.py` makes at the bearer door, one function
    along.

    ## Three states, and they are C1's three with the same switch

    - **The family carries no attestation** → nothing happens. Every phone linked
      before the first native build is here, and so is the browser extension and
      every legacy `aex_`. It is the ordinary case and it is not a fault.
    - **It carries one and an assertion arrives** → it is verified, whatever
      `APP_ATTEST_REQUIRED` says. **A bad assertion is never an honest state**, so
      the flag does not get to excuse one; what the flag decides is whether a
      MISSING one is excused.
    - **It carries one and no assertion arrives** → `APP_ATTEST_REQUIRED` decides,
      and where it is on this is a REPLAY SIGNAL and not a legacy phone. The
      argument is in `refresh`.
    """
    if not isinstance(document, dict):
        # Carril B, untouched. A family with no attestation rotates exactly as it
        # did yesterday, which is what makes this deployable at all.
        return None

    if body.assertion is None:
        return None if not _app_attest_is_required() else "assertion-missing"

    settings = get_settings()
    stored_key = document.get("public_key_der")
    if not isinstance(stored_key, str) or not stored_key:
        # A document with no key in it. It cannot come from `Attested.as_document`,
        # so it is a row somebody edited or a shape from a future verifier — and the
        # safe reading of «this family is attested and we cannot check it» is the
        # same as the reading of a failed check. It is a class APART from
        # `assertion-encoding` because the two accuse different people — this one is
        # OUR row, that one is the caller's body — and the log line is the only place
        # that distinction survives, since the wire says the same sentence to both.
        return "assertion-no-key"
    try:
        # `validate=True` for `_attest_or_refuse`'s reason: `b64decode` drops
        # unknown characters by default, and a silently truncated blob would reach
        # the verifier and come back reported as a bad signature — a refusal for the
        # wrong reason, which is how a check stops meaning anything.
        assertion_bytes = base64.b64decode(body.assertion, validate=True)
    except binascii.Error, ValueError:
        return "assertion-encoding"
    try:
        public_key_der = base64.b64decode(stored_key, validate=True)
    except binascii.Error, ValueError:
        return "assertion-no-key"

    try:
        asserted = _for_any_app_id(
            settings.app_attest_app_ids,
            lambda app_id: verify_assertion(
                assertion=assertion_bytes,
                # **The refresh token IS the client data**, and the paragraph in
                # `refresh` is why there is no second nonce beside it.
                client_data=body.refresh_token,
                public_key_der=public_key_der,
                app_id=app_id,
                counter_floor=counter_floor_of(document),
            ),
        )
    except AttestationRefused as refused:
        # The taxonomy stays on this side of the cable, prefixed so a dashboard can
        # tell C2's classes from the five `app_rotate_extension_token` computes.
        return f"assertion-{refused.reason}"

    # The counter, on the row, under RLS. **The tenant comes from the peek's own
    # answer** — a door that has already matched this refresh hash — and
    # `set_config(..., true)` is transaction-local, so it dies with the commit the
    # caller is about to make; that is why the line cannot be lifted out of this
    # function into the module.
    #
    # **The floor advances for every assertion this function VERIFIES, before the
    # rotation is attempted and whatever the rotation then answers.** That is the
    # safe direction and it is deliberate: the counter is a fact about the
    # SIGNATURE, not about the rotation, and a verified assertion whose rotation was
    # refused for an unrelated reason (`expired`, `no-longer-member`) must not be
    # replayable later — which is what leaving the floor where it was would allow,
    # exactly once. Apple's counter is the device's own, so it is always at least
    # this high.
    #
    # `jsonb_set(…, create_missing => true)` writes a SIBLING of the attestation and
    # never over it: `attestation.counter`
    # is the MINT's counter, zero by Apple's check 6, and a fact worth keeping.
    # `RETURNING 1` and not `.rowcount`, which `test_attribute_access.py` is right to
    # refuse: `rowcount` is not on `Result` in the typeshed for an async execute, and
    # a read that pyright cannot justify on the ONE branch that decides whether a
    # replay floor was recorded is not the place to keep known noise.
    await set_tenant_context(session, tenant_id)
    written = (
        await session.execute(
            text(
                "UPDATE extension_tokens "
                "   SET attestation = jsonb_set("
                "           attestation, '{assertion}', CAST(:doc AS jsonb), true), "
                "       updated_at = now() "
                " WHERE id = CAST(:id AS uuid) "
                "RETURNING 1"
            ),
            {"doc": json.dumps(asserted.as_document()), "id": str(token_id)},
        )
    ).scalar_one_or_none()
    if written != 1:
        # Cannot happen: the row was rotated in this very transaction and the tenant
        # context is the one the definer named. It refuses anyway, and refusing is
        # the safe direction — a pair handed out with no recorded counter is a pair
        # whose next rotation has no replay floor, which is the one thing this
        # function exists to provide.
        log.error("refresh_assertion_not_recorded", rows=written, token_id=str(token_id))
        return "assertion-not-recorded"
    return None


async def _refuse_the_refresh(
    request: Request, body: RefreshIn, locale: Locale, *, reason: str
) -> NoReturn:
    """One sentence, one log line, one bucket — and the SESSION IS ALREADY COMMITTED.

    **It RAISES instead of returning the exception**, which is `_raise_the_clash`'s
    shape in `routes/clients.py` and the one issue #226 needs: `test_error_codes.py`
    discovers a refusal by walking `raise` statements, so an exception built here and
    thrown by the caller would be a keyed refusal no sweep can see.

    **Every caller commits before it gets here, and that is carril B3's line.**
    `deps.get_session` rolls this transaction back when the route raises — which is
    what this function does — so a revocation or a counter advance that was not
    durable by now would be undone by the very 401 that reports it. Measured on the
    first run of `test_device_credential_rotation.py`: the replacement answered 200
    after the reuse. A `COMMIT` there is safe in a way it would not be on an
    authenticated route — `set_tenant_context` is a `SET LOCAL` and a commit in the
    middle would erase the RLS context — and this route has none of its own, because
    it answers with no credential at all.

    `reused` is the line worth waking up for and it is why the log carries the
    reason: it is the ONE event in this product that says a credential has been
    copied. The others are ordinary deaths — and since C2 there is a second family
    that says it too, every `assertion-…` class, which is the same event seen from
    the other side: a refresh token on a device that cannot sign for it. **The WIRE
    says none of it** (§1.2): one sentence for every branch.
    """
    log.warning("refresh_refused", reason=reason, fingerprint=_fingerprint(body.refresh_token))
    # Counted where carril A2 counts a refused bearer, and it may raise a 429 of its
    # own — which is correct: whoever is hammering refresh tokens is whoever that cap
    # exists for.
    await count_a_refused_credential(request, body.refresh_token)
    raise InvalidDeviceLink(
        refusal("device_link.refresh_refused", locale), code="device_link.refresh_refused"
    )


@router.post("/auth/refresh", response_model=DeviceCredentialOut)
async def refresh(body: RefreshIn, request: Request, session: DbSession) -> DeviceCredentialOut:
    """Rotation, **and the reuse branch is the whole point of carril B**.

    A refresh that matches the live head rotates in place: the row keeps its id
    for ever (0118's push registration, the studio's list and the phone's own
    memory all point at it), the spent secret is left behind as a revoked
    tombstone, and a new pair goes back.

    A refresh that matches a TOMBSTONE has already been spent, which means two
    holders of one credential and one of them is not the phone. The answer is to
    revoke **the whole family, the live head included** — the copy and the
    original both stop working — because we cannot tell which is which, and any
    other answer keeps the copy alive.

    **`expires_at` is deliberately not consulted**: it is the access token's
    clock, and refreshing after it has run out is precisely what a refresh token
    is for. The idle window applies to the family through the head's
    `last_used_at`, which every use and every rotation bumps.

    ## Carril C2 · the attested key signs the rotation, and there is NO second nonce

    Since 2026-09-12 a family that attested at link time has to SIGN its rotations:
    `body.assertion` is `DCAppAttestService.generateAssertion` over the refresh
    token being spent, verified against the public key C1 stored on the row with a
    counter that has to advance. `_assertion_refusal` is the check; this is the
    decision that shaped it.

    ## THE ORDER, since wave 78: PEEK → VERIFY → ROTATE → COMMIT

    C2 shipped it the other way round and wrote down why — the only way to learn
    which row a refresh token belongs to was to ask a definer, and that definer
    rotates — so it bought the property back with atomicity and named the
    improvement for this wave. Migration **0124** is it:
    `app_peek_extension_token_family` identifies the live head and writes nothing,
    so **a rotation is never performed without a verified signature**, structurally,
    exactly the way the link never mints un-attested.

    It costs no extra round trip, measured: an attested family ran rotate,
    `set_config`, a `SELECT` under RLS and the counter `UPDATE`, and now runs peek,
    `set_config`, the counter `UPDATE` and rotate — four either way; an UNATTESTED
    family, i.e. every phone in the field, runs two instead of three, because the
    peek's answer already says there is nothing to check. What it buys on the
    refused path is one indexed write that no longer happens at all.

    **The one observable difference, said out loud**: a family that is attested and
    ALSO expired-by-idle or whose owner left the studio now reports its
    `assertion-…` class and dies, where before it reported `expired` or
    `no-longer-member` and merely aged. The wire is identical in both — one
    sentence, a 401 — and only a caller with a bad or missing signature can reach
    it, because our own app always signs (`src/auth/renew.ts` answers `network` and
    sends nothing rather than volunteering). A phone whose membership is restored
    keeps working exactly as it did.

    **THE CLIENT DATA IS THE REFRESH TOKEN AND NOTHING ELSE, and the encargo's
    `SHA256(refresh_token ‖ server_nonce)` is one term too long.** A nonce has one
    job — be unpredictable to whoever is signing, and be fresh. The refresh token
    already is both, by construction and not by luck:

    - it is 32 bytes of `secrets.token_urlsafe` from the server's CSPRNG
      (`auth.py::new_refresh_token`);
    - the SERVER minted it, one rotation earlier, and the phone could not know it
      until the server handed it over;
    - it is SINGLE-USE — presenting it twice is carril B3's `reused` branch, which
      revokes the family — so a signature over it can be worth something exactly
      once.

    A second nonce would arrive in the same response, over the same channel, to the
    same holder as the refresh token itself, so anybody who could predict one could
    predict the other. **It adds no unpredictability and no freshness, and it costs
    one of two things:**

    - **a challenge endpoint** — and the arithmetic is why it was refused. An access
      token lives five minutes (`ACCESS_TOKEN_TTL_S`), so a phone in use rotates
      about **12 times an hour, ~48 over a four-hour working day**. A nonce route
      would make that ~96 requests and 48 extra indexed writes per phone per day, on
      the hot path of every handset in the field, and would add a second way for a
      rotation to fail (a reachable refresh and an unreachable challenge) to a flow
      whose whole job is not to log anybody out. The link pays that round trip once
      per phone per lifetime and it is worth it there; here it would be paid every
      five minutes for ever.
    - **or a stored nonce**, returned by the previous refresh — which is the same
      value as the refresh token, written to a second place so it can disagree with
      the first.

    So the substitution is the measurement: **the nonce this carril needs was
    already in the phone's hand**, and the extra round trip is not cheap, it is
    unnecessary. What it does depend on is that the phone signs the token it is
    spending and not some other one — and it does, because the hash the server
    derives comes from the `refresh_token` field of THIS request.

    **A MISSING ASSERTION ON AN ATTESTED FAMILY IS A REPLAY SIGNAL AND NOT A LEGACY
    PHONE**, which is the rule this route needed and here is its whole argument.
    «Attested» is a fact about the ROW: it is there because a real device proved
    itself with a key from its Secure Enclave, and Apple's assertions are local to
    the handset and unlimited («There's no restriction on the number of assertions
    that you can make with a key», *Establishing your app's integrity*, read
    2026-09-12). So our own app never sends a rotation without one —
    `src/auth/renew.ts` answers `network` and sends NOTHING rather than volunteering
    for this — and the three ways a handset genuinely loses the ability to sign are
    Apple's own list: «app reinstallation, device migration, or restoration of a
    device from a backup», whose prescribed cure is a NEW KEY, i.e. for us a new
    link. **Those are also the three ways a credential ends up on a device that is
    not the one it was minted for.** A rotation with no signature on an attested
    family is therefore either a copy or a phone that has to re-link, and the answer
    to both is the same: revoke the family and answer 401.

    **401 and `device_link.refresh_refused`, and not C1's 403.** The sentence sends
    the pilot to link again, and linking again is the fix in every branch — including
    the one where the device really cannot attest any more, because THAT refusal
    happens at the link with `device_attest.required`, which names the right way out.
    A 403 here would tell a phone «your credential is fine, your device is not» about
    a credential this route has just revoked, which is false.

    **What `APP_ATTEST_REQUIRED` decides here is ONLY the missing case.** An
    assertion that arrives and does not verify is refused wherever it happens: a bad
    signature is never an honest state, and a flag that excused one would be a flag
    that turns a security check off in the environment where the check is cheapest
    to exercise. That asymmetry also means the counters start advancing BEFORE the
    switch is flipped, so the day it flips there is a floor on every family that has
    ever signed.
    """
    locale = route_locale(body.locale)
    # The same gate the bearer door sits behind, for the same reason and out of
    # the same budget: what is presented here is a credential, and a flood of
    # refresh tokens costs exactly what a flood of bearers costs.
    gate_the_device_door()

    # Refused by SHAPE before any lookup: the lookups below go by `hash_token`,
    # blind to the spelling, so a refresh token minted before the rename
    # (`llr_…`, retired on 2026-11-02) would otherwise still rotate. Committed
    # nothing yet, so there is nothing to persist before the 401.
    if not body.refresh_token.startswith(REFRESH_TOKEN_PREFIX):
        await _refuse_the_refresh(request, body, locale, reason="shape")

    # **Carril C2, wave 78: the family is IDENTIFIED by a door that writes nothing,
    # so the signature is checked before anything rotates.** `app_peek_extension_token_family`
    # (migration 0124) is `LANGUAGE sql STABLE` — the catalogue says it cannot write
    # — touches no `last_used_at`, and answers NOTHING for a revoked family or for a
    # tombstone: a spent refresh token is the replay showing itself and its branch
    # belongs to `app_rotate_extension_token`, the only thing in this product that
    # says `reused` and revokes the family for it. Nothing it returns reaches the
    # wire, and the cap in front of this route is still carril A2's.
    peeked = (
        await session.execute(
            text("SELECT id, tenant_id, attestation FROM app_peek_extension_token_family(:hash)"),
            {"hash": hash_token(body.refresh_token)},
        )
    ).one_or_none()

    # A peek that matched nothing is NOT a verdict: an unknown, revoked or already
    # spent refresh token goes straight to the door below, which is the only one
    # that classifies. Skipping the assertion check here therefore refuses nothing
    # and excuses nothing.
    verdict = (
        None
        if peeked is None
        else await _assertion_refusal(
            body,
            session,
            token_id=peeked.id,
            tenant_id=peeked.tenant_id,
            document=peeked.attestation,
        )
    )
    if verdict is not None:
        # **The family dies, the live head included**, which is carril B3's answer to
        # a reused refresh and it is the same answer for the same reason: two holders
        # of one credential and no way to tell which is the phone. The hash is the
        # refresh that was PRESENTED — nothing has rotated, so that is what the
        # definer finds the head by (it matches `token_hash` or `refresh_hash`), and
        # from the head it sweeps every tombstone hanging off it.
        await session.execute(
            text("SELECT app_revoke_extension_family(:hash)"),
            {"hash": hash_token(body.refresh_token)},
        )
        # **COMMITTED BEFORE THE REFUSAL, AND THAT LINE IS THE CARRIL** (B3). It has
        # to be on THIS branch too, and the first cut of wave 78 left it off: with
        # the commit only after the rotation, the refusal path raised with its
        # revocation and its counter advance still open, `deps.get_session` rolled
        # them back, and the copied credential went on working — the exact trap B3
        # documents, reintroduced by moving the check earlier. Caught by the eight
        # tests of `test_device_assertion.py` that assert about the ROWS and not
        # about a status code.
        await session.commit()
        await _refuse_the_refresh(request, body, locale, reason=verdict)

    access, rotated = new_access_token(), new_refresh_token()
    row = (
        await session.execute(
            text(
                # `tenant_id` is still asked for and is still what `auth.py` takes
                # from `app_use_extension_token` at the bearer door. Since 0124 the
                # peek above is what the assertion check reads, so this column is
                # here for the caller that needs a tenant after a rotation and for
                # nothing else.
                "SELECT id, tenant_id, refusal FROM app_rotate_extension_token("
                "    :old, :access, :new, :ttl, :idle)"
            ),
            {
                "old": hash_token(body.refresh_token),
                "access": hash_token(access),
                "new": hash_token(rotated),
                "ttl": ACCESS_TOKEN_TTL_S,
                "idle": EXTENSION_TOKEN_IDLE_DAYS,
            },
        )
    ).one()
    # **COMMITTED BEFORE THE REFUSAL, AND THAT LINE IS THE CARRIL** — see
    # `_refuse_the_refresh`, which is the only place that raises from here and the
    # only place that has to be reached with the writes already durable. The
    # `reused` branch of the definer above revokes a family; `deps.get_session`
    # rolls back when a route raises, so without the commit the 401 would undo the
    # very revocation it is reporting.
    await session.commit()
    if row.refusal is not None:
        await _refuse_the_refresh(request, body, locale, reason=row.refusal)
    return _pair(row.id, access, rotated)


@router.post("/auth/revoke", response_model=Revoked)
async def revoke(body: RevokeIn, request: Request, session: DbSession) -> Revoked:
    """RFC 7009. Hand over what you hold; be told nothing.

    **200 whatever happens**, which is the RFC and is also the right refusal:
    telling «that token does not exist» apart from «revoked» is an oracle. The
    count of revoked rows is read for exactly one thing — deciding whether this
    was a credential that matched nothing, which is what gets charged to the
    failed-bearer buckets — and never to word the answer.

    It takes an access token OR a refresh token because the RFC does and because
    the phone may hold either at the moment somebody presses «desenlazar». What it
    never takes is a row id: that was the wart §3.1 named, and the reason the id
    used to have to travel inside the QR.
    """
    revoked = (
        await session.execute(
            text("SELECT app_revoke_extension_family(:hash)"), {"hash": hash_token(body.token)}
        )
    ).scalar_one()
    # Same reason as `refresh` above, one branch further along: `count_a_refused_credential`
    # can raise a 429, and a rollback there would undo the revocation of a
    # credential somebody has just asked us to kill.
    await session.commit()
    if revoked == 0:
        log.warning("revoke_matched_nothing", fingerprint=_fingerprint(body.token))
        await count_a_refused_credential(request, body.token)
    return Revoked()


@router.post("/auth/upgrade", response_model=DeviceCredentialOut)
async def upgrade_legacy(session: DbSession, principal: CurrentPrincipal) -> DeviceCredentialOut:
    """Rule (b) of B5: a LEGACY `aex_` exchanged ONCE, in place, for a pair.

    The phone linked before wave 75 — the owner's, and every one in the field —
    holds a credential with `refresh_hash IS NULL`, and rule (a) says it keeps
    working exactly as it did: no absolute expiry, ninety days of idle. This is
    rule (b): the first correct call the app makes with one, it trades it for the
    short pair and rewrites its keychain.

    **No definer, and that is deliberate.** This runs behind `current_principal`,
    so `set_config('app.tenant_id', …)` has already happened and 0060's policy is
    exactly the boundary that should apply. What the definers exist for is the
    absence of a tenant context; there is one here.

    **The row is the one the caller is holding**, named by `principal.extension_token_id`
    and never by an id in the body: a row id taken from the request would be this
    route offering to re-key somebody else's credential.

    A row that already rotates answers **409 and not 401**. A 401 here would be
    the app wiping a perfectly good phone because it asked a question it should
    not have asked — which is the failure mode §2.13 spends its whole paragraph
    on.
    """
    # **ONE condition and therefore ONE `raise`**, which is `test_error_codes.py`'s
    # rule and is also the truth: «there is no device credential behind this
    # request» covers a browser session, the development bypass, and a row that
    # RLS does not show us because it was revoked between the door and here. From
    # where the caller stands those are the same fact and the same way out.
    row = (
        await session.get(ExtensionToken, uuid.UUID(principal.extension_token_id))
        if principal.extension_token_id is not None
        else None
    )
    if row is None:
        raise DeviceLinkConflict(
            refusal("device_link.not_a_device", principal.locale),
            code="device_link.not_a_device",
        )
    # **The App Review demo (0148) is redeemed WITHOUT being spent**, and it is
    # asked before anything else because the in-place rewrite below is exactly
    # what must never happen to it — `ck_extension_tokens_review_demo_is_legacy`
    # would refuse that `UPDATE` anyway, and this branch is what makes the refusal
    # a path nobody walks.
    if row.review_demo:
        return await _redeem_the_review_demo(session, principal, row)
    if row.refresh_hash is not None:
        raise DeviceLinkConflict(
            refusal("device_link.already_paired", principal.locale),
            code="device_link.already_paired",
        )

    access, refresh_token = new_access_token(), new_refresh_token()
    row.token_hash = hash_token(access)
    row.refresh_hash = hash_token(refresh_token)
    row.expires_at = datetime.now(tz=UTC) + timedelta(seconds=ACCESS_TOKEN_TTL_S)
    # The family is the row itself, which is what every rotation from here on
    # will `coalesce` to anyway. Writing it now means the head is a head from the
    # first moment and not from the first rotation.
    row.family_id = row.id
    row.last_used_at = datetime.now(tz=UTC)
    await session.flush()
    log.info("device_credential_upgraded", token_id=str(row.id))
    return _pair(row.id, access, refresh_token)


async def _redeem_the_review_demo(
    session: DbSession, principal: CurrentPrincipal, demo: ExtensionToken
) -> DeviceCredentialOut:
    """A NEW family out of the App Review demo, and the demo left as it was (0148).

    The link in App Review's notes is an `aex_` because the review notes cannot
    carry a ten-minute QR code. `upgrade_legacy` rewrites a legacy row in place,
    so before this the first reviewer's phone spent the link for every reviewer
    after them. A demo row is therefore never rewritten: each redemption INSERTS a
    head of its own — its own pair, `family_id = id`, `born_from` pointing at the
    demo — and the demo's `aex_` keeps answering for the next reviewer.

    **Same boundary as the in-place upgrade, and no new door.** This runs behind
    `current_principal` with the demo's tenant already set, so the INSERT goes
    through 0060's policy like `POST /v1/link/code`'s does; the family copies the
    demo's tenant, person and name from the row RLS just showed us, never from the
    request. App Attest is not asked here and was never asked on `upgrade`: the
    families are unattested exactly like the pair any legacy `aex_` upgrades to
    today, so `refresh` treats them as it treats every phone linked before the
    first native build.

    **The two caps, and why neither costs a reviewer anything.** A demo that can be
    redeemed forever is a credential factory the day its link leaks, so the rate
    is capped per demo (`REVIEW_DEMO_UPGRADES_PER_HOUR`, gate FIRST because the
    branch writes) and the total of live families too
    (`REVIEW_DEMO_LIVE_FAMILIES`). Both refusals are non-401 on purpose: the app
    reads a failed upgrade as «keep the legacy credential» (rule (a) of B5), so a
    reviewer over either cap is still inside the studio with the demo `aex_`.

    **The row lock is what makes the ceiling a ceiling.** Two reviewers redeeming
    in the same instant would both count forty-nine and both insert; `FOR UPDATE`
    on the demo serialises redemptions of THIS demo and of nothing else.
    """
    mark = await hit_limit(session, REVIEW_DEMO_UPGRADES_PER_HOUR, str(demo.id))
    if mark.exceeded:
        note_excess(mark)
        raise _too_many(mark)

    await session.execute(
        select(ExtensionToken.id).where(ExtensionToken.id == demo.id).with_for_update()
    )
    live = (
        await session.execute(
            select(func.count())
            .select_from(ExtensionToken)
            .where(ExtensionToken.born_from == demo.id, ExtensionToken.revoked_at.is_(None))
        )
    ).scalar_one()
    if live >= REVIEW_DEMO_LIVE_FAMILIES:
        log.warning("review_demo_full", demo_id=str(demo.id), live=live)
        raise DeviceLinkConflict(
            refusal("device_link.demo_full", principal.locale), code="device_link.demo_full"
        )

    access, refresh_token = new_access_token(), new_refresh_token()
    now = datetime.now(tz=UTC)
    family = uuid.uuid4()
    session.add(
        ExtensionToken(
            id=family,
            tenant_id=demo.tenant_id,
            user_id=demo.user_id,
            name=demo.name,
            token_hash=hash_token(access),
            refresh_hash=hash_token(refresh_token),
            expires_at=now + timedelta(seconds=ACCESS_TOKEN_TTL_S),
            # A head from the first moment, like the in-place upgrade writes it.
            family_id=family,
            last_used_at=now,
            born_from=demo.id,
        )
    )
    await session.flush()
    log.info("review_demo_redeemed", demo_id=str(demo.id), token_id=str(family), live=live + 1)
    return _pair(family, access, refresh_token)


def _too_many(mark: Mark) -> RateExceeded:
    """The 429 of the exchange buckets, worded like carril A2's and for its reason.

    **One sentence for both buckets**, so a 429 cannot be read as «your code is
    the bad one»: the per-code cap is only reached by hammering one code, the
    platform one can catch somebody linking their first phone during a flood, and
    telling those apart is exactly the leak §1.2 closes. It also says what it is
    NOT — this repository's fifth lesson about a cap communicated as a fault
    reading as a broken product.

    **It is a literal and not a catalogue entry**, which is the one place in this
    module where the copy does not come from `refusal()`, and the reason is the
    same as `auth.py::_TOO_MANY_REFUSALS`'s: a 429 is not a `Coded` refusal, it
    carries no key, and a sentence in the catalogue that no `raise` site names is
    dead copy the catalogue's own guard would (rightly) go red on. The language
    the phone asked for is honoured for everything this route REFUSES; a cap is
    not a refusal of the code.
    """
    return RateExceeded(
        "Se están canjeando muchos enlaces seguidos contra esta API. No es un fallo "
        f"del tuyo ni un tope de tu plan: espera {mark.reset_seconds} s y vuelve a "
        "intentarlo.",
        retry_after=mark.reset_seconds,
        limit=mark.limit.limit,
    )
