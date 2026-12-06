# SPDX-License-Identifier: AGPL-3.0-or-later
"""How long an extension credential lives.

The extension carries a bearer token because the session cookie is
`SameSite=Lax` and never travels to `drones.ses.mir.es`. That token **did not
expire**: the table only has `revoked_at`, so one granted on a laptop that
changed owner stayed valid for ever as long as nobody remembered to go in and
revoke it.

## It expires through LACK OF USE, not through age

A token used every week bothers nobody, and renewing it by the calendar only
forces a reconnection for no reason. The worrying one is the one that has not
shown up in six months: either the equipment is gone, or the person is.

That is why the window is measured against `last_used_at` —and against
`created_at` while it has never been used, which is the case of somebody who
authorises and never gets round to using it—.

## It is checked at validation, not only in the sweep

The API applies the rule in the validation query itself, so a token past its
window stops working ON THE SPOT. The worker's sweep exists for something else:
leaving it marked as revoked so it shows in the list instead of looking alive.
With only a sweep, between one pass and the next there would be a window in
which an expired token still got in.
"""

import hashlib
import secrets

#: Days without use after which a credential stops being valid.
#:
#: Ninety: it covers seasonal filers with room to spare —there are operators who
#: file four times a year— and still closes the door on the equipment that went
#: missing in March. A shorter value would be felt as «this thing throws me out»
#: and would lead people to reconnect out of habit, which is exactly what makes
#: them stop reading what they authorise.
EXTENSION_TOKEN_IDLE_DAYS = 90

#: How long an ALREADY REVOKED credential is kept before the row is deleted.
#:
#: Seven days, and it is a deliberate reversal (2026-08-07). The sweep was born
#: deleting nothing, reasoning that «the history of which credentials existed is
#: exactly what you want to look at when something goes wrong». With the screen
#: in front of you that does not hold: what piles up is a list of dead things
#: that can neither be used nor reactivated, and that only make it harder to see
#: the one that is alive.
#:
#: Seven days and not zero because the useful window of that list is short and
#: concrete: «I revoked something by mistake» or «somebody revoked this, when?».
#: A week later nobody has asked that question.
#:
#: What is lost, said out loud: after the deletion nothing in the database is
#: left to say that credential existed. The revocation events DO stay in the
#: worker's log, which is where to look if it is ever needed.
EXTENSION_TOKEN_PURGE_DAYS = 7


def idle_cutoff_sql(
    column_last_used: str = "last_used_at", column_created: str = "created_at"
) -> str:
    """The piece of `WHERE` that leaves the expired ones out.

    It returns SQL and not a SQLAlchemy object because the two places that use
    it —the API's validation and the worker's sweep— write `text()` by hand, and
    sharing the STRING is what guarantees both understand the same thing by
    «expired». Duplicating the condition is how they start to disagree.
    """
    return (
        f"COALESCE({column_last_used}, {column_created}) "
        f"> now() - INTERVAL '{EXTENSION_TOKEN_IDLE_DAYS} days'"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Carril B: the credential stops being eternal (issue #261, wave 75)
#
# Until this, ONE opaque string did everything: it was the QR, it was the bearer,
# and it only ever died by revocation or by ninety days of silence. Carril B of
# `docs/decisiones/acceso-movil-dossier.md` splits it into three secrets with
# three lifetimes, and every number below is here rather than in a route for the
# reason `EXTENSION_TOKEN_IDLE_DAYS` is: the two places that apply a window —the
# API and the definer of migration 0120— have to mean the same thing by it.
#
# **The prefix is how the door routes a bearer without spending a query on the
# wrong table**, exactly as `aex_` already did. Four prefixes and not one, so
# that presenting the WRONG kind of secret in the wrong place is a refusal by
# shape and never an accident: a link code offered as a bearer is not a token
# that happens not to match, it is a string this door does not answer to.
# ─────────────────────────────────────────────────────────────────────────────

#: The legacy device credential, and the extension's. It stays as a KIND.
#:
#: A row with `refresh_hash IS NULL` behaves EXACTLY as it did before carril B —
#: no absolute expiry, ninety days of idle— which is rule (a) of B5: the owner's
#: phone, and every browser extension in the field, keeps working across this
#: change without anybody touching anything.
#:
#: The spelling is `aex_` since the internal name became `aerset` (2026-10-02).
#: The previous spelling stopped being accepted on 2026-11-02 (owner's decision).
LEGACY_TOKEN_PREFIX = "aex_"


def hash_token(token: str) -> str:
    """Tokens are stored hashed. A leaked database must not yield credentials.

    ONE definition for every writer of `extension_tokens.token_hash`: the API's
    door (`aerset_api.auth`, which re-exports this), the operator's script and
    the back office minting an App Review link (`review_demo.py`). Two copies of
    a hash are two credentials that stop opening the day one of them changes.

    The hash is of the WHOLE string, prefix included: a token is stored as the
    hash of exactly what is presented, so the prefix is part of the secret.
    """
    return hashlib.sha256(token.encode()).hexdigest()


def new_legacy_token() -> str:
    """A fresh `aex_` credential (the extension's)."""
    return LEGACY_TOKEN_PREFIX + secrets.token_urlsafe(32)


#: The short-lived access token. What the phone presents on every request.
ACCESS_TOKEN_PREFIX = "aea_"

#: The refresh token. It is presented to exactly ONE route and never as a bearer.
REFRESH_TOKEN_PREFIX = "aer_"

#: The one-time code the QR and the link carry since B2. It is NOT a credential:
#: presenting it as a bearer is refused by shape, and the row it names holds no
#: access token at all until it is redeemed.
LINK_CODE_PREFIX = "aec_"


def new_review_link_token() -> str:
    """The App Review demo credential: a legacy-kind (`aex_`) device bearer."""
    return LEGACY_TOKEN_PREFIX + secrets.token_urlsafe(32)


#: Every prefix `auth.py` routes to the device-credential door. Order matters to
#: nobody; membership does: anything not in here is a Better Auth session token.
DEVICE_BEARER_PREFIXES = (LEGACY_TOKEN_PREFIX, ACCESS_TOKEN_PREFIX)

#: All four kinds, for the ONE thing that has to know about all of them: the
#: session cache's refusal to hold any of them (carril A6, dossier §2.11).
ALL_DEVICE_PREFIXES = (
    LEGACY_TOKEN_PREFIX,
    ACCESS_TOKEN_PREFIX,
    REFRESH_TOKEN_PREFIX,
    LINK_CODE_PREFIX,
)
# `ATTEST_CHALLENGE_PREFIX` is deliberately NOT in that tuple: it is not a
# credential and it is never presented as a bearer, so putting it there would
# make the session cache's refusal look like it is defending against something
# that cannot happen — and would blur the one thing the tuple asserts, which is
# «these four are secrets that could open a door». See the bottom of this file.

#: How long an access token is valid, in seconds. **Five minutes, which is the
#: CEILING the dossier wrote and not a number chosen here** (§4, B3: «un `access`
#: MUY corto (≤5 min)»).
#:
#: **What it does NOT have to buy is revocation**, and that is the one place this
#: product is better off than the OAuth migration it declined. §2.11 measured the
#: trade: splitting a token in two normally costs immediate revocation, because
#: an access token valid for fifteen minutes is valid for fifteen minutes after
#: somebody revokes it — so the standard answer is a denylist consulted before
#: any cache. **Here there is no cache to consult it before.** The `aex_` was
#: never cached (`auth.py::_cache_get` refuses it from both ends since A6) and
#: neither is `aea_`: every request resolves against the row, so revoking the row
#: kills access AND refresh on the NEXT request, exactly as before. The five
#: minutes are therefore not the revocation mechanism; they are the bound on a
#: secret that was COPIED, which is the one thing revocation cannot see.
#:
#: Five and not fifteen because the cost of shortening it is one extra round trip
#: per five minutes of use on a path that is already a single indexed `UPDATE`,
#: and the benefit is the window in which a stolen access token works at all.
ACCESS_TOKEN_TTL_S = 300

#: How long the one-time link code lives, in seconds. **Ten minutes** — §4, B2.
#:
#: This is the number that makes a PHOTO of the QR expire, which is the whole of
#: §2.5: before carril B the QR *was* the token, so a picture of the settings
#: screen went on working for as long as the credential did, and scanning it
#: twice linked two phones with nobody the wiser.
#:
#: Ten minutes is what the act takes: open `/studio/ajustes` on the computer,
#: pick up the phone, open the app, point the camera. It is generous for that and
#: useless for anything else. It is NOT measured — there is no counter of how
#: long people take to link a phone, and inventing one would be worse than saying
#: so — and it fails in the recoverable direction: a code that has expired is one
#: button press away from another one.
LINK_CODE_TTL_S = 600


# ─────────────────────────────────────────────────────────────────────────────
# Carril C1: the device attests before it is handed a credential (issue #261)
#
# `docs/decisiones/acceso-movil-dossier.md` §4, C1. Carriles A and B made the
# credential short, rotating and revocable; none of that answers «is the thing
# asking for a credential our app, on a real device?». App Attest does, and it
# needs one thing from this module: a NONCE with a life of its own.
# ─────────────────────────────────────────────────────────────────────────────

#: The attestation challenge. **It is NOT a credential and it is not a secret in
#: the sense the other four are**: on its own it opens nothing, and the only
#: thing anybody can do with it is ask Apple to attest a key against it — which
#: is exactly what we want the phone to do. That is why it is the one value of
#: this family stored in PLAINTEXT (`extension_tokens.attest_challenge`): the
#: server has to recompute `SHA256(challenge)` to check the nonce, so a hash
#: would make the check impossible rather than safer.
#:
#: It carries a prefix anyway, for the reason the other four do: a string with a
#: shape is a string that cannot be mistaken for another kind of secret in a log
#: line, in a bug report or in somebody's clipboard.
ATTEST_CHALLENGE_PREFIX = "aeq_"

#: How long a challenge lives, in seconds. **Five minutes.**
#:
#: It is bounded by the ACT and not by the code it hangs off: between issuing the
#: challenge and presenting the attestation the phone makes one round trip to
#: Apple, which `@expo/app-integrity` measures in hundreds of milliseconds. Five
#: minutes is three orders of magnitude of slack over that and still far shorter
#: than the ten minutes the link code itself lives — so the nonce cannot outlive
#: the redemption it belongs to, which is the property that matters: a challenge
#: that survived its code would be a nonce somebody could come back to.
#:
#: **It is NOT measured** — nobody has ever attested against this product — and
#: it fails in the recoverable direction: an expired challenge is one more call
#: to `POST /v1/link/challenge`, which the app makes on its own.
ATTEST_CHALLENGE_TTL_S = 300

#: How many LIVE families one App Review demo link may have borne at once
#: (migration 0148). The other half of `REVIEW_DEMO_UPGRADES_PER_HOUR`: that one
#: bounds the RATE a leaked demo link can mint credentials at, this one the TOTAL,
#: so a link that leaks and is hammered slowly for weeks still stops at a number
#: somebody can read in the studio's list and revoke in one click.
#:
#: «Live» is `revoked_at IS NULL` on a head born from the demo. A family that is
#: unlinked from its phone (`POST /v1/auth/revoke`), revoked from the studio or
#: swept for idleness frees its place.
#:
#: **SIN MEDIR el 2026-09-30.** A review round is a handful of devices and a demo
#: link lives for one or two rounds before it is revoked, so fifty is an order of
#: magnitude over the honest use. Reaching it answers 409 and costs a reviewer
#: nothing: the app keeps the demo `aex_` as its credential (rule (a) of B5).
REVIEW_DEMO_LIVE_FAMILIES = 50
