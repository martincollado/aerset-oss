# SPDX-License-Identifier: AGPL-3.0-or-later
"""Authentication, tenant resolution and the RLS context.

Flow for every studio request:
  1. Read the Better Auth session token (Authorization: Bearer <token>).
  2. Resolve user + active organization by SQL on the auth tables (no RLS there).
  3. `set_config('app.tenant_id', <org id>, true)` on the transaction, which is
     what PostgreSQL Row-Level Security keys off. From that point on, a query
     that forgets its WHERE clause returns nothing instead of another tenant's
     rows.

The API's database role is NOSUPERUSER/NOBYPASSRLS on purpose: a superuser
connection would make every policy inert.

The extension's `aex_` token takes the same shape with one difference that is
the whole of migration 0060: `extension_tokens` DOES have RLS, so step 2 cannot
read the table. It goes through `app_use_extension_token()`, which is the only
thing in the system allowed to answer "whose is this hash?" without a context.

## A REFUSED credential leaves a line, and a flood of them stops being free

Both halves arrived on 2026-09-10 with carriles A1 and A2 of
`docs/decisiones/acceso-movil-dossier.md`, and A1 comes first because without it
A2's number cannot ever be measured.

**A1 — one `WARNING` per refused bearer** (`_refuse_bearer`). Until then a
credential could be refused thousands of times a minute and leave nothing behind:
the per-request line carries neither the header nor the caller's IP on purpose
(`observability.py`), so there was no way to tell an attacker from noise, and no
way to count anything. The line carries **eight hex characters of the sha256 of
the presented token** and never the token — nor the whole hash, which IS the
stored column. The refusal the CLIENT gets does not change: it still does not
tell invalid, revoked, expired and «its owner is no longer in that studio` apart.
The LOG may distinguish, and today it distinguishes less than one would like —
see `_resolve_extension_token` for exactly why those four are one class and what
splitting them would cost.

**A2 — a cap on refused attempts** (`_gate_the_platform_budget`,
`_count_a_refused_bearer`). Two buckets, both from the registry:
`FAILED_BEARER_PER_HASH` and `FAILED_BEARER_GLOBAL`. They count FAILURES and only
failures — a credential that resolves never writes to `rate_limit` on this path
and never spends a place in anybody's `API_PER_USER` — and the ordering is the
whole design:

- the **increment** goes AFTER the failed lookup, which is «el tope va DESPUÉS
  del 404»: the limiter is itself a write, and charging the branch that succeeds
  would be adding the work the cap exists to remove;
- the **gate** goes BEFORE the lookup, because here the branch being protected is
  NOT free: every attempt is one `app_use_extension_token`, i.e. an `UPDATE …
  WHERE token_hash = …`. Once the platform bucket is spent, further attempts cost
  nothing at all.

`apps/api/tests/test_bearer_refusals.py` holds that order from both ends.
"""

import math
import secrets
import time
from dataclasses import dataclass
from typing import Annotated, NoReturn

import structlog
from fastapi import Depends, Request, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_api.config import get_settings
from aerset_api.deps import get_session
from aerset_api.ratelimit import RateExceeded, hit_limit, note_excess
from aerset_api.refusals import RateCapped
from aerset_domain import turn_token
from aerset_domain.api_keys import CAPABILITY_OF_SCOPE, looks_like_api_key
from aerset_domain.enums import MemberRole
from aerset_domain.errors import AuthenticationError, ForbiddenError, NoTenantError
from aerset_domain.extensions import get_extensions
from aerset_domain.language import DEFAULT_LOCALE, Locale, resolve
from aerset_domain.messages import refusal
from aerset_domain.observability import bind_principal
from aerset_domain.rate_limits import (
    API_KEY_BRIEFING_PER_MINUTE,
    API_PER_USER,
    FAILED_BEARER_GLOBAL,
    FAILED_BEARER_PER_HASH,
    STUDIO_API_PER_MINUTE,
    Limit,
)
from aerset_domain.tokens import (
    ACCESS_TOKEN_PREFIX,
    ALL_DEVICE_PREFIXES,
    ATTEST_CHALLENGE_PREFIX,
    DEVICE_BEARER_PREFIXES,
    EXTENSION_TOKEN_IDLE_DAYS,
    LEGACY_TOKEN_PREFIX,
    LINK_CODE_PREFIX,
    REFRESH_TOKEN_PREFIX,
    hash_token,
    new_legacy_token,
)

log = structlog.get_logger(__name__)

# Extension tokens carry a prefix so we know which table to look in without
# spending a query on the wrong one first.
#
# **Since carril B there are FOUR prefixes and this door answers TWO of them**
# (`DEVICE_BEARER_PREFIXES`): the legacy `aex_`, which the browser extension
# still mints and every phone linked before wave 75 still holds, and the short
# `aea_` access token the exchange hands out. `aer_` and `aec_` are presented to
# exactly one route each and are refused HERE by shape — a refresh token offered
# as a bearer is not a credential that happens not to match, it is a string this
# door does not answer to.
#
# The name stays `EXTENSION_TOKEN_PREFIX` because `routes/extension.py` and its
# tests speak it; it is `LEGACY_TOKEN_PREFIX` in the domain, which is what a
# reader should reach for when the question is «which of the four».
EXTENSION_TOKEN_PREFIX = LEGACY_TOKEN_PREFIX

DEV_BYPASS_TOKEN = "dev-bypass-token"
DEV_USER_ID = "dev-user"
DEV_TENANT_ID = "dev-tenant"

ROLE_RANK = {MemberRole.MEMBER: 1, MemberRole.ADMIN: 2, MemberRole.OWNER: 3}


@dataclass(frozen=True)
class Principal:
    user_id: str
    email: str
    tenant_id: str
    role: MemberRole
    #: What language to answer this person in. Issue **#226**, appendix F5.
    #:
    #: **It is the PERSON's and not the organisation's**, which is why it comes
    #: from `user."preferredLanguage"` (migration 0096) and not from
    #: `tenant_settings`: two admins of one studio can want two languages, and
    #: somebody who belongs to two studios (#185) does not change language by
    #: changing studio. Same argument `recipients.py` already carries for mail.
    #:
    #: **The default is what fails closed.** Every construction site below is
    #: explicit, so the default is not a place a decision is hiding; it is there
    #: so that a new one — or one of the sixty-odd test doubles — lands on
    #: Spanish rather than on nothing. A message in the wrong language is
    #: recoverable; half a message in each is not.
    locale: Locale = DEFAULT_LOCALE

    #: WHICH device credential is calling, when one is. Issue **#263**, the push
    #: half: a phone registers its Expo token against the `extension_tokens` row
    #: it holds, so revoking that row takes the registration with it and the
    #: worker never rings a handset whose access was taken away this morning.
    #:
    #: **`None` is the ordinary case and not a failure**: a browser session has no
    #: device credential, and neither has the development bypass. The routes that
    #: need it refuse with a sentence saying so rather than inventing one —
    #: binding a push registration to a cookie would produce a row nothing can
    #: ever revoke.
    #:
    #: It is the id and never the token: the plaintext exists in exactly one
    #: response (`routes/extension.py`) and this is a cached object.
    extension_token_id: str | None = None

    def has_at_least(self, role: MemberRole) -> bool:
        return ROLE_RANK.get(self.role, 0) >= ROLE_RANK[role]


# token -> (principal, expiry). Validation is a 2-table join; caching it keeps
# PG out of the hot path without holding stale sessions for long.
#
# **The locale is cached WITH the principal, and that is a decision with a
# number** (issue #226): somebody who changes their language in `/studio/cuenta`
# keeps getting 402s in the old one for up to `session_cache_ttl` — 300 s —
# because this entry is what answers until it expires. Accepted rather than
# overlooked: the alternative is either invalidating this cache from the Node
# process that writes the column (a second system reaching into this one's
# memory, per replica) or dropping the cache and putting the two-table join back
# on the hot path of every studio request. It is the same window that #184
# already wrote down for a membership that has just been revoked, and it fails
# the same benign way — the previous language, never no language.
_cache: dict[str, tuple[Principal, float]] = {}


def _cache_get(token: str) -> Principal | None:
    """The cached principal for a session token, or `None`.

    **A `aex_` never comes out of here, whatever is in the dictionary** (carril
    A6 of the access dossier, §2.11). The property «el token de dispositivo no se
    cachea» is what gives this product immediate revocation — better than the
    fifteen-minute access token a migration to OAuth would buy — and until
    2026-09-10 it rested entirely on the WRITER: only the Better Auth branch of
    `current_principal` writes to `_cache`, and that branch cannot be reached by
    a `aex_` because the one above it matches the prefix first.

    That is true and it is the wrong place for it to be true. This read happens
    BEFORE the branch that discriminates by prefix, so an `elif` reordered, a
    second writer added, or a well-meant «warm the cache» would serve a device
    credential out of memory and revocation would silently start taking up to
    `session_cache_ttl` — five minutes in which a stolen phone still works. The
    failure would produce no error anywhere, which is the class this repository
    hunts. Now the reader refuses too, so the property survives whoever writes.

    **Carril B widened it from one prefix to all four**, and the widening is what
    keeps §2.11's promise after the token was split in two. Splitting a
    credential normally COSTS immediate revocation — an access token valid for
    five minutes is valid for five minutes after somebody revokes the row — and
    the standard answer is a denylist consulted before any cache. Here there is
    no cache to consult it before: `aea_` resolves against the row on every
    request exactly as `aex_` did, so revoking kills access AND refresh on the
    NEXT request and the five minutes bound only a secret that was COPIED. That
    property is worth precisely as much as this refusal.
    """
    if token.startswith(ALL_DEVICE_PREFIXES):
        return None
    hit = _cache.get(token)
    if hit is None:
        return None
    principal, expires = hit
    if expires < time.monotonic():
        _cache.pop(token, None)
        return None
    return principal


def _cache_put(token: str, principal: Principal, ttl_s: int) -> None:
    """Remembers a SESSION principal. The other half of `_cache_get`'s rule.

    The reader is what the dossier asked to fix and the writer is what already
    held the property; both are written down so that neither is the only one. A
    device credential handed to this function is dropped on the floor rather than
    raising: this is a cache, and the correct behaviour for a cache asked to
    store something it must not store is to store nothing.
    """
    if token.startswith(ALL_DEVICE_PREFIXES):
        return
    _cache[token] = (principal, time.monotonic() + ttl_s)


async def set_tenant_context(session: AsyncSession, tenant_id: str) -> None:
    """Bind this transaction to a tenant for Row-Level Security.

    set_config(..., is_local => true) is the parameterizable form of SET LOCAL;
    it resets when the transaction ends.
    """
    await session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": tenant_id},
    )


def new_extension_token() -> str:
    # The domain mints it, so the operator's script and the back office mint the
    # same shape (`tokens.new_legacy_token`, prefix `EXTENSION_TOKEN_PREFIX`).
    return new_legacy_token()


def new_access_token() -> str:
    """The short-lived bearer the phone presents. Carril B2/B3."""
    return ACCESS_TOKEN_PREFIX + secrets.token_urlsafe(32)


def new_refresh_token() -> str:
    """The rotating secret. Presented to `POST /v1/auth/refresh` and nowhere else."""
    return REFRESH_TOKEN_PREFIX + secrets.token_urlsafe(32)


def new_link_code() -> str:
    """The one-time code the QR carries since carril B2.

    Same 32 bytes of the system CSPRNG as everything else here, and that is the
    point: it is a ten-minute secret, not a short human-typed code. §2.10 measured
    that guessing 256 bits is not a threat but an impossibility, and a code that
    somebody could shoulder-surf off a screen would have thrown that away to save
    the pilot nothing — the phone reads it from a QR or from a pasted link.
    """
    return LINK_CODE_PREFIX + secrets.token_urlsafe(32)


def new_attest_challenge() -> str:
    """The nonce a phone asks Apple to attest against. Carril C1.

    Thirty-two bytes of the same CSPRNG as everything else here, and the prefix
    for the reason the other four have one: a string with a shape cannot be
    mistaken for another kind of secret in a log line or in a bug report.

    **It is not stored hashed and it is not a credential.** It opens nothing on
    its own; what makes it worth minting from a CSPRNG is unpredictability, not
    secrecy — a challenge somebody could guess ahead of time is a challenge an
    attestation could be prepared for. See `aerset_domain/tokens.py`.
    """
    return ATTEST_CHALLENGE_PREFIX + secrets.token_urlsafe(32)


def _fingerprint(token: str) -> str:
    """Eight hex characters of the presented token's hash. Never a key.

    It is what the refusal line carries and what the failed-attempt bucket is
    named after, and it may be neither the token nor the whole hash. Not the
    token, for the obvious reason. Not the whole hash either: the full sha256 IS
    `extension_tokens.token_hash`, so anybody holding a log line could match it
    against a leaked table — the same argument, and the same eight characters,
    that `routes/flight_share.py::_fingerprint` already writes for the 404 of a
    shared replay.

    Eight hex characters are enough to say «these forty refusals are the same
    string» — which is the whole question one asks reading this line — and
    useless for anything else.
    """
    return hash_token(token)[:8]


#: What migration 0120's definer may answer in its `refusal` column, mapped to
#: the reason class the log line carries. **This is carril A1's debt being paid**:
#: until 0120 the four were one word, `device-credential`, because the four cases
#: came out of one statement and there was no column left over to read the reason
#: off (see `_resolve_extension_token` for the three ways of splitting them that
#: were all worse than not having them).
#:
#: The mapping exists rather than using the definer's word straight so that the
#: SQL vocabulary and the dashboard vocabulary can move independently, and so an
#: unknown word — a definer from the future, a downgrade half-applied — lands on
#: `device-invalid` instead of on a reason class nobody has ever grouped by.
DEVICE_REFUSAL_REASONS = {
    "invalid": "device-invalid",
    "revoked": "device-revoked",
    "expired": "device-expired",
    "no-longer-member": "device-no-longer-member",
    "reused": "device-reused",
}

#: The vocabulary of `bearer_refused`, closed on purpose so a dashboard can group
#: by it.
#:
#: **`device-credential` is RETIRED and is not in this tuple**, which is the
#: honest way to retire a log vocabulary: a dashboard grouping by it goes to zero
#: and somebody asks, which is better than it quietly meaning «one of five» for
#: ever. `device-reused` is the one that did not exist before 0120 at all — it is
#: a refresh token coming back after it was spent, i.e. the copy showing itself,
#: and it is the whole reason carril B exists.
REFUSAL_REASONS = (
    "missing-bearer",
    "session",
    # A third party's key presented to a studio route (#585), and the ways its
    # own door refuses one. Closed list, like the rest.
    "api-key-at-studio-door",
    "api-key-invalid",
    "api-key-revoked",
    "api-key-no-longer-member",
    "api-key-scope",
    *sorted(set(DEVICE_REFUSAL_REASONS.values())),
)


def _refuse_bearer(reason: str, token: str, message: str) -> AuthenticationError:
    """Writes the line and builds the refusal. Carrying eight characters, never the token.

    **The line and the answer say different amounts on purpose.** What goes back
    to the client is `message`, which does not distinguish one refusal from
    another (dossier §1.2: whoever tries credentials at random must not learn
    which ones ever existed, and somebody who has just been removed from a studio
    does not hear it from their extension). What goes to the log is the reason
    class plus the fingerprint, because the operator IS allowed to know, and
    without it there is no way to tell an attacker from noise — which was the
    hole §2.10 measured.

    `request_id`, `method` and `path` ride along without being named here:
    `RequestLogMiddleware` binds them to the context of this request, so every
    line written inside it carries them. `tenant_id`/`user_id` do not, and cannot:
    a refused credential has no principal, which is exactly what makes it hard to
    count and why the cap below is keyed on a hash.

    The field names avoid every substring `observability.SENSITIVE_KEY_PARTS`
    redacts — a field called `token_prefix` would come out as `<censurado>` and
    the line would be there saying nothing, which is worse than not writing it.

    It RETURNS the exception rather than raising it, so the raise stays visible at
    the call site and a reader of `current_principal` can still see where the
    door closes.
    """
    log.warning("bearer_refused", reason=reason, fingerprint=_fingerprint(token))
    return AuthenticationError(message)


#: Until when THIS process refuses to resolve a device credential at all, in
#: `time.monotonic()` seconds. Zero means «not now».
#:
#: **It is a memo of what the semaphore last said, not a second counter.** The
#: count lives where every other count lives —the `rate_limit` table, through
#: `app_rate_hit_window`— and so does the window: `mark.reset_seconds` is what
#: sets this, so the memo cannot outlive the window that produced it and the two
#: cannot drift. What it buys is the only thing a database read could not: a gate
#: BEFORE the lookup that costs nothing, which is the point of capping a path
#: whose per-attempt cost is an `UPDATE`.
#:
#: **Per replica, and that is fine here.** Each process learns on its own first
#: refusal past the cap; the bucket they all count into is shared, so the cap
#: itself is platform-wide even though the memo is not. The alternative —asking
#: the database whether the budget is spent— would be a read per attempt, i.e.
#: paying for the thing being avoided.
_bearer_flood_until: float = 0.0

#: The sentence for a 429 on this path. **One sentence for both buckets**, so a
#: 429 cannot be read as «your credential is the bad one»: the per-hash cap is
#: only reached after a refusal, the platform one can catch a perfectly good
#: phone during a flood, and telling those apart is exactly the leak §1.2 closes.
#: It also says what it is NOT, which is this repository's fourth lesson about a
#: cap communicated as a fault reading as a broken product.
_TOO_MANY_REFUSALS = (
    "Se están rechazando muchas credenciales seguidas contra esta API. No es un fallo "
    "de la tuya ni un tope de tu plan: espera {seconds} s y vuelve a intentarlo."
)


def _gate_the_platform_budget() -> None:
    """Refuses BEFORE the lookup while the platform's failure budget is spent.

    This is the one cap in the product that is consulted ahead of the work it
    protects, and the asymmetry is deliberate. «El tope va DESPUÉS del 404»
    because the limiter is a write and the branch it would guard is free; here
    the branch is not free — every attempt is one `app_use_extension_token`,
    which is an `UPDATE … WHERE token_hash = …`. A cap that only counted after
    the lookup would record a flood and keep paying for it.

    **What it costs when it fires is a global cut and it is written in the
    registry**: for at most one minute a phone with a good credential is refused
    too, because telling it from a guess requires the lookup being refused. It
    only ever covers the `aex_` branch, so the studio's own sessions are not
    touched; and a 429 does not unlink a phone (`SessionProvider` erases on 401
    and 403 and on nothing else), so what a caught pilot loses is a minute, not
    the checklist.
    """
    left = _bearer_flood_until - time.monotonic()
    if left <= 0:
        return
    seconds = max(1, math.ceil(left))
    raise RateExceeded(
        _TOO_MANY_REFUSALS.format(seconds=seconds),
        retry_after=seconds,
        limit=FAILED_BEARER_GLOBAL.limit,
    )


async def _count_a_refused_bearer(request: Request, token: str) -> None:
    """Counts one refusal in both buckets, AFTER the lookup has already said no.

    Raises `RateExceeded` instead of letting the 401 through when either bucket
    is past its cap. Both hits go through `hit_limit`, which opens **its own
    session and commits it**: this runs inside a request whose transaction
    `deps.get_session` is about to roll back — that is what an exception does
    here — so a counter written on that session would be undone along with the
    refusal that caused it, and the cap would never come into existence. It is
    the trap the header of `ratelimit.py` documents, and this path is the one
    where it would bite hardest, because here EVERY counted request is an
    exception.

    If there is no factory to reach the semaphore with, nothing is counted and
    the original refusal stands. A traffic light fails towards letting through in
    all of its ways of failing, and on this path «letting through» still means a
    401.
    """
    global _bearer_flood_until

    factory = getattr(getattr(request, "app", None), "state", None)
    factory = getattr(factory, "session_factory", None)
    if factory is None:  # pragma: no cover — only a harness with no lifespan
        return

    per_hash = await hit_limit(factory, FAILED_BEARER_PER_HASH, _fingerprint(token))
    platform = await hit_limit(factory, FAILED_BEARER_GLOBAL)
    if platform.exceeded:
        # The memo, so the NEXT attempt does not reach the database at all. Its
        # expiry is the semaphore's own countdown and never a number of ours.
        _bearer_flood_until = time.monotonic() + platform.reset_seconds
    if not (per_hash.exceeded or platform.exceeded):
        return
    mark = platform if platform.exceeded else per_hash
    note_excess(mark)
    raise RateExceeded(
        _TOO_MANY_REFUSALS.format(seconds=mark.reset_seconds),
        retry_after=mark.reset_seconds,
        limit=mark.limit.limit,
    )


def gate_the_device_door() -> None:
    """Carril A2's gate, for the routes of `routes/link.py` that are not a bearer door.

    A refresh token presented to `POST /v1/auth/refresh` IS a device credential,
    and a flood of them costs exactly what a flood of bearers costs — one indexed
    write per attempt. So it comes out of the SAME platform budget rather than a
    second pair of buckets: «how much is being guessed against this API» has to
    be one number, or the dashboard shows two halves of one event.

    It is a public alias and not a second implementation, so the order of the
    three lines that carril A2 is made of stays readable in one place.
    """
    _gate_the_platform_budget()


async def count_a_refused_credential(request: Request, token: str) -> None:
    """One refusal, in both of carril A2's buckets. May raise `RateExceeded`.

    The public door onto `_count_a_refused_bearer` for `routes/link.py`. Same
    reasoning as `gate_the_device_door` above, and the same ordering rule: it is
    called AFTER the lookup has already said no, never before — the limiter is a
    write, and charging the branch that succeeds puts the work the cap exists to
    remove onto the path of every working phone.
    """
    await _count_a_refused_bearer(request, token)


async def _resolve_device_credential(
    request: Request, session: AsyncSession, token: str
) -> Principal:
    """The `aex_` door, with the gate in front and the counter behind.

    Three lines, and their order is the whole of carril A2. Anything that moves
    the count above the lookup starts charging working phones for working;
    anything that moves the gate below it goes on paying for a flood it has
    already noticed.
    """
    _gate_the_platform_budget()
    try:
        return await _resolve_extension_token(session, token)
    except AuthenticationError:
        await _count_a_refused_bearer(request, token)
        raise


async def _resolve_extension_token(session: AsyncSession, token: str) -> Principal:
    # **Refused by SHAPE first, and it costs nothing.** A `aer_` or a `aec_`
    # offered as a bearer is not a credential that happens not to match: it is a
    # secret for another door. Letting it through would spend one
    # `app_use_extension_token` — an `UPDATE … WHERE token_hash = …` — to learn
    # what its first four characters already said.
    if not token.startswith(DEVICE_BEARER_PREFIXES):
        raise _refuse_bearer(
            "device-invalid", token, "Token de extensión inválido, revocado o caducado"
        )

    # `app_use_extension_token()` and NOT the table, since migration 0060.
    # `extension_tokens` does have RLS now, so a direct query here would return
    # zero: this runs BEFORE there is a tenant context, and it is precisely what
    # establishes it. The function is `SECURITY DEFINER`, applies the idle
    # expiry and stamps `last_used_at` in the same statement, and returns only
    # the row for THAT hash — there is no way to enumerate with it.
    #
    # The window travels as a parameter so that `EXTENSION_TOKEN_IDLE_DAYS` stays
    # the only place the number lives; were it inside the function, changing it
    # here would stop changing who gets in.
    #
    # The rest of the JOIN is left outside on purpose: `user` and `member` are
    # Better Auth's, carry no RLS and are not needed inside a definer.
    #
    # **`member` comes in through a JOIN and not a LEFT JOIN since issue #184,
    # and that one-word change is a door being closed.** With the LEFT JOIN,
    # somebody who had been removed from the studio kept a working extension
    # credential: the `member` row disappeared, `role` arrived NULL and the
    # `MemberRole.MEMBER` below —put there for an unreadable role— readmitted
    # them as a fully fledged member. So the removal closed the browser session
    # and did NOT close the credential that lives on that person's own machine,
    # which is exactly the one you take with you when you leave.
    #
    # It fails closed and with no list to maintain: the credential is valid while
    # its owner is still a member of THAT studio, whether they are removed from
    # the screen, from the plugin's route or by deleting the row by hand.
    #
    # **The language rides on the JOIN that was already there** (issue #226).
    # Appendix F5 of the i18n dossier assumed this credential «has no user with a
    # preference»; measured, that is not so — `"user"` is joined two lines up to
    # get the address, so the column costs no query and no second door. And it is
    # the right answer rather than a convenience: the token belongs to a PERSON,
    # not to a machine, so a 402 that reaches their extension is a sentence
    # written to somebody who has already said which language they read.
    # **One statement, one execution of the definer, and two possible shapes.**
    #
    # `t` is `MATERIALIZED` and that word is load-bearing: the function has a
    # SIDE EFFECT (it stamps `last_used_at`), it is referenced three times below,
    # and an inlined CTE would be free to run it once per reference. Materialised
    # it runs exactly once, which is what «validar y marcar en una sola sentencia»
    # has meant since 0060.
    #
    # `allowed` carries the `JOIN "member"` **unchanged since #184**, and it is
    # still the door: it is what produces the role, and if it ever disagreed with
    # the definer's own membership `EXISTS` it is the one that wins, because it
    # fails closed. The second branch is what carries the REASON when the first
    # produced nothing — the column 0120 added — and it is written as a UNION
    # rather than a `LEFT JOIN` on purpose: a left join here is the exact one-word
    # change #184 closed, and a nullable `role` reaching the coercion below is how
    # somebody removed from a studio got readmitted as a full member.
    row = (
        await session.execute(
            text(
                "WITH t AS MATERIALIZED ("
                "    SELECT * FROM app_use_extension_token(:h, :idle_days)"
                "), allowed AS ("
                '    SELECT t.id, t.user_id, u.email, u."preferredLanguage" AS language, '
                "           t.tenant_id, m.role "
                "      FROM t "
                '      JOIN "user" u ON u.id = t.user_id '
                '      JOIN "member" m '
                '        ON m."userId" = t.user_id AND m."organizationId" = t.tenant_id '
                "     WHERE t.refusal IS NULL"
                ") "
                "SELECT a.id, a.user_id, a.email, a.language, a.tenant_id, a.role, "
                "       NULL::text AS refusal "
                "  FROM allowed a "
                "UNION ALL "
                "SELECT NULL::uuid, NULL::text, NULL::text, NULL::text, NULL::text, "
                "       NULL::text, "
                "       CASE WHEN NOT EXISTS (SELECT 1 FROM t) THEN 'invalid' "
                "            ELSE COALESCE((SELECT t.refusal FROM t), 'no-longer-member') "
                "       END "
                " WHERE NOT EXISTS (SELECT 1 FROM allowed)"
            ),
            {"h": hash_token(token), "idle_days": EXTENSION_TOKEN_IDLE_DAYS},
        )
    ).first()
    if row is None or row.refusal is not None:
        # **What the CLIENT is told does not change and must not** (dossier §1.2):
        # one sentence for all of them, so whoever tries credentials at random
        # does not learn which ones ever existed and somebody who has just been
        # removed from a studio does not hear it from their extension.
        #
        # **What the LOG is told is the debt carril A1 wrote down and 0120 paid.**
        # The amendment of 2026-09-10 named the three ways of splitting the four
        # reasons outside a migration and why each was worse than not having
        # them: a second query against `extension_tokens` answers ZERO and no
        # error (RLS, no tenant context yet); calling the definer again with a
        # wide `p_idle_days` would RESURRECT an expired credential by stamping
        # `last_used_at` on it, to write a log line; and a `LEFT JOIN "member"` is
        # issue #184's door. None of the three is used: the reason is computed
        # inside the definer, off the columns already in hand, in the same
        # snapshot the `UPDATE` did not touch.
        #
        # A `row` of `None` cannot happen — the UNION's second branch always
        # yields one row when the first yields none — and is read as `invalid`
        # rather than raising, because a door is not the place to assert an
        # invariant about a query plan.
        said = row.refusal if row is not None else "invalid"
        raise _refuse_bearer(
            DEVICE_REFUSAL_REASONS.get(said, "device-invalid"),
            token,
            "Token de extensión inválido, revocado o caducado",
        )
    token_id, user_id, email, language, tenant_id, role, _ = row
    return Principal(
        user_id=user_id,
        email=email,
        tenant_id=tenant_id,
        role=MemberRole(role) if role in set(MemberRole) else MemberRole.MEMBER,
        locale=resolve(language, where="extension_token"),
        # **`id` rides on the row the function already returned** (issue #263).
        # Migration 0118 widened `app_use_extension_token`'s returned table rather
        # than adding a second query, for the reason the language above already
        # gives: this door is on the hot path of every request the phone makes.
        # It is stringified because `Principal` is cached and hashable-ish, and
        # because every reader hands it straight back to PostgreSQL as a cast.
        extension_token_id=str(token_id),
    )


async def _resolve_from_db(session: AsyncSession, token: str) -> Principal:
    # `u."preferredLanguage"` since issue #226: the same query that already
    # crosses the session with its user brings back what language to write to
    # that person in, so the cable costs no round trip. It is READ here and
    # written nowhere — the one writer is Node (`lib/account-language.ts`), the
    # same rule #185 wrote for the active-studio memory, and
    # `packages/shared-domain/tests/test_account_language_web.py` is what holds
    # it. `resolve` folds anything we do not serve back to Spanish and says so at
    # ERROR, which is migration 0096's shape: a `CHECK` cannot un-write a row, so
    # a locale retired tomorrow leaves rows behind and this is what stands
    # between one of them and a screen with no copy underneath it.
    row = (
        await session.execute(
            text(
                'SELECT s."userId", u.email, u."preferredLanguage" AS language, '
                '       s."activeOrganizationId" '
                'FROM "session" s JOIN "user" u ON u.id = s."userId" '
                'WHERE s.token = :token AND s."expiresAt" > now()'
            ),
            {"token": token},
        )
    ).first()
    if row is None:
        # The web's own credential, refused. It gets a line for the same reason
        # the device one does —a bearer that does not resolve is the only thing
        # this door can be probed with— and it is a DIFFERENT reason class,
        # because the two are not the same event: this one is a cookie that ran
        # out, that one is a credential that lives on somebody's machine.
        #
        # It carries no cap of its own, and that absence is a decision: the cost
        # here is a `SELECT`, not the `UPDATE` the device path pays, and a global
        # cut on this branch would be a cut on the studio for everybody — the off
        # switch this repository refuses to hand over.
        raise _refuse_bearer("session", token, "Invalid or expired session")

    user_id, email, language, active_org = row

    membership = (
        await session.execute(
            text(
                'SELECT "organizationId", role FROM "member" '
                'WHERE "userId" = :user_id '
                # `CAST(:org AS text)` and NOT `:org::text`. SQLAlchemy's `text()`
                # refuses to bind a name that is followed by a colon — that is how
                # it avoids mangling PostgreSQL casts — so `:org::text` is left in
                # the SQL verbatim and Postgres rejects it with "syntax error at
                # or near :". The cast itself is needed: asyncpg cannot infer the
                # type of a parameter that only ever appears next to NULL.
                #
                # This never fired locally: `_resolve_from_db` only runs with
                # DEV_AUTH_BYPASS off, so the first real Google sign-in was also
                # the first time this line executed.
                '  AND (CAST(:org AS text) IS NULL OR "organizationId" = :org) '
                'ORDER BY "createdAt" '
                "LIMIT 1"
            ),
            {"user_id": user_id, "org": active_org},
        )
    ).first()
    if membership is None:
        raise NoTenantError(
            "The account has no organization yet. Create one before using the studio."
        )

    tenant_id, role = membership
    return Principal(
        user_id=user_id,
        email=email,
        tenant_id=tenant_id,
        role=MemberRole(role) if role in set(MemberRole) else MemberRole.MEMBER,
        locale=resolve(language, where="session"),
    )


async def _limitar_el_ritmo(request: Request, response: Response, principal: Principal) -> None:
    """The general limit, here and not in a list of routes (issue #88).

    **It goes INSIDE `current_principal` on purpose**, which is the same place
    the RLS context is set and the log is bound. That makes «no route can be
    called without a limit» true BY CONSTRUCTION and not because somebody
    remembers to add a dependency: a new route asking for `CurrentPrincipal` is
    already limited, and one that does not ask for it is a public route, which is
    a different conversation (see `rate_limits.NO_LIMIT_WITH_REASON`).

    It counts per USER. The reason, with the measurement beside it, is in
    `rate_limits.API_PER_USER`; the summary is that a loop runs under one
    credential and a studio of fifteen people is fifteen people.

    The headers are set ALWAYS, not only when refusing: the issue asks for the
    limit to be visible before it is exhausted.
    """
    mark = await hit_limit(request.app.state.session_factory, API_PER_USER, principal.user_id)
    response.headers["X-RateLimit-Limit"] = str(API_PER_USER.limit)
    response.headers["X-RateLimit-Remaining"] = str(mark.remaining)
    if not mark.exceeded:
        return
    note_excess(mark)
    raise RateCapped(
        refusal("rate.api_per_user", principal.locale, seconds=mark.reset_seconds),
        code="rate.api_per_user",
        retry_after=mark.reset_seconds,
        limit=API_PER_USER.limit,
    )


# ---------------------------------------------------------------------------
# The STUDIO assistant's turn token (2026-09-18)
# ---------------------------------------------------------------------------
#
# The agent of `apps/agent` has no identity (ADR-057): it trusts the tenant and
# the person this API signs into the turn body. That was enough while its tools
# read tables and one PUBLIC route. The owner's decision of 2026-09-18 — the
# assistant looks at the weather, the NOTAMs, the terrain and the obstacles
# before answering «¿puedo volar?» — puts two routes of THIS API behind it that
# are tenant-scoped (`/v1/geo/weather` prices its Open-Meteo call to the tenant
# and trims the horizon by plan; `/v1/geo/airspace` counts the terrain call).
#
# The three ways were weighed once already, for the platform copilot
# (`aerset_domain.agent_admin`), and the answer is the same: a token minted PER
# TURN by the verifier, carried by the agent, opened here. What differs is the
# payload — tenant, person, role and language, so the principal it opens into is
# the one `set_tenant_context` and `bind_principal` already expect — and the
# ALLOW-LIST: the copilot may read the whole panel, this one may read exactly the
# routes its tools need. The agent already holds `SELECT` on eighteen tables;
# «any GET of the studio API» would hand it, on top, every document download.

#: The routes a studio turn token opens, by exact path. A tool that needs a third
#: one adds it HERE, with its reason, and nowhere else: the list is the frontier.
TURN_TOKEN_PATHS: frozenset[str] = frozenset({"/v1/geo/weather", "/v1/geo/airspace"})

#: The `role` bound to the log for a request opened by a turn token: distinct from
#: any person's, so a line written for the assistant can be told apart from one
#: somebody typed. `bind_principal` takes identifiers only.
TURN_TOKEN_LOG_ROLE = "studio_agent"


def mint_studio_turn(secret: str, principal: Principal, *, session_id: str) -> str:
    """Sign «this tenant, this person, this conversation, until then». Empty secret → «»."""
    return turn_token.mint(
        secret,
        {
            "t": principal.tenant_id,
            "u": principal.user_id,
            "r": principal.role.value,
            "l": principal.locale,
            "s": session_id,
        },
    )


def _open_studio_turn(request: Request, secret: str, token: str) -> Principal:
    """The gate for a turn token: signature, deadline, GET, and the allow-list."""
    opened = turn_token.read(secret, token)
    if opened is None:
        raise _refuse_bearer("turn-token-invalid", token, "Not authenticated")
    if request.method != "GET":
        log.error(
            "agent_turn_token_tried_to_write",
            method=request.method,
            path=request.url.path,
            tenant_id=str(opened.get("t", "")),
        )
        raise ForbiddenError("A turn token opens a GET and nothing else")
    if request.url.path not in TURN_TOKEN_PATHS:
        log.error(
            "agent_turn_token_off_its_routes",
            path=request.url.path,
            tenant_id=str(opened.get("t", "")),
        )
        raise ForbiddenError("A turn token does not open this route")
    try:
        role = MemberRole(str(opened.get("r", "")))
    except ValueError:
        raise _refuse_bearer("turn-token-role", token, "Not authenticated") from None
    tenant_id, user_id = str(opened.get("t", "")), str(opened.get("u", ""))
    if not tenant_id or not user_id:
        raise _refuse_bearer("turn-token-empty", token, "Not authenticated")
    return Principal(
        user_id=user_id,
        # The address is not in the token on purpose (it is personal data and the
        # routes it opens never read it); `email` is a required field, so the
        # empty string says «none was resolved», as the copilot's `Admin` does.
        email="",
        tenant_id=tenant_id,
        role=role,
        locale=resolve(opened.get("l"), where="auth.turn_token"),
    )


async def current_principal(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Principal:
    settings = get_settings()
    auth = request.headers.get("authorization", "")
    turn = request.headers.get("x-turn-token", "")
    if turn:
        # The studio assistant, reading for ONE turn (see `_open_studio_turn`).
        # Not cached and never counted against the bearer buckets: it is a string
        # this process signed a moment ago, and a bad one is a bug on our side,
        # not somebody hammering.
        principal = _open_studio_turn(request, settings.agent_turn_secret, turn)
        request.state.locale = principal.locale
        await set_tenant_context(session, principal.tenant_id)
        bind_principal(
            tenant_id=principal.tenant_id, user_id=principal.user_id, role=TURN_TOKEN_LOG_ROLE
        )
        await _limitar_el_ritmo(request, response, principal)
        return principal
    if not auth.startswith("Bearer "):
        # There is no credential to fingerprint, and the empty string is what
        # says so: `_fingerprint("")` is a constant, so this line groups by
        # itself in a dashboard instead of pretending to name something. It is
        # counted against no bucket either — nothing was looked up, so there is
        # nothing to charge, which is «el tope va DESPUÉS del 404» in its
        # simplest form.
        raise _refuse_bearer("missing-bearer", "", "Missing bearer token")
    token = auth.removeprefix("Bearer ").strip()

    # A third party's API key (`aek_`, #585) never opens a studio route, and that
    # holds BY SHAPE, here, before the cache and before any query: it is answered
    # only by `api_key_principal`, which only the routes that declare a scope use.
    # Without this line it would fall to `_resolve_from_db` and be refused there
    # too, but by accident — and the day that function learns a new prefix the key
    # would walk into every route of the studio.
    if looks_like_api_key(token):
        raise _refuse_bearer("api-key-at-studio-door", token, "Missing bearer token")

    # `dev_auth_bypass_active`, never `dev_auth_bypass`: the flag alone is a
    # published constant that mints an OWNER principal, and every guard it had
    # lived outside this process (the overlays and a CI check). See config.py.
    if settings.dev_auth_bypass_active and token == DEV_BYPASS_TOKEN:
        principal = Principal(
            user_id=DEV_USER_ID,
            email=settings.owner_email,
            tenant_id=DEV_TENANT_ID,
            role=MemberRole.OWNER,
            # Spelled out rather than left to the default: this session is
            # synthetic, so there is no `user` row to read a preference from —
            # exactly why `/studio/cuenta` paints its language selector disabled
            # under the bypass and says so instead of leaving a gap. Writing it
            # here is what keeps the field's default from being a place where a
            # decision hides.
            locale=DEFAULT_LOCALE,
        )
    elif cached := _cache_get(token):
        principal = cached
    elif token.startswith(ALL_DEVICE_PREFIXES):
        # Not cached: revoking a token has to take effect immediately, and the
        # extension makes few requests. The gate and the counter of carril A2 sit
        # around this call and not inside `_resolve_extension_token`, so the
        # resolver stays the one thing it was — «whose is this hash?» — and the
        # order of the three is readable in one place.
        #
        # **FOUR prefixes come in here and only TWO can resolve**, and that is
        # deliberate. `aer_` and `aec_` are refused by SHAPE inside the resolver,
        # without touching the database — but they are refused HERE, inside the
        # gate and the counter, because somebody presenting refresh tokens as
        # bearers is somebody hammering, and letting them fall through to the
        # Better Auth branch would spend a `SELECT` on `"session"` per attempt on
        # a path that has no cap of its own.
        principal = await _resolve_device_credential(request, session, token)
    else:
        principal = await _resolve_from_db(session, token)
        _cache_put(token, principal, settings.session_cache_ttl)

    # The language, left where the EDGE can find it (issue #226). Every route
    # takes it from `principal` and passes it explicitly, which is the house
    # rule; the one thing that cannot is the exception handler in `main.py`,
    # because a `NotFoundError` is raised forty-three lines deep —most of them
    # through `_helpers.get_tenant_owned_or_404`, which is handed a model and not
    # a language— and there is no argument to thread through an `except`. It is a
    # copy of a value this function has already resolved, not a second source:
    # `main._reader_locale` falls back to the default when there is no stamp,
    # which is what a public route gets and what the product answered before.
    request.state.locale = principal.locale
    await set_tenant_context(session, principal.tenant_id)
    # The same datum that just set the RLS context is bound to the log. It being
    # the same place is no accident: from here on, every line this request writes
    # says which tenant the database was looking at when it was written, which is
    # exactly the question one asks reading the log of a leak or of an «I cannot
    # see my data».
    #
    # Identifiers, never the email — see `aerset_domain.observability`.
    bind_principal(
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        role=principal.role.value,
    )
    # The rate limit goes LAST, and the two things ahead of it are the reason.
    # The RLS context, because `hit_limit` opens its own session and commits —and
    # a `COMMIT` in the middle of this function would wipe the `SET LOCAL` that
    # just fixed the tenant—. And `bind_principal`, because the line for the
    # refusal has to say whose it is: without it, `rate_limit_excedido` comes out
    # with no tenant and no user, which is exactly the log that is no use for
    # tuning anything. What it costs is resolving the identity —two queries—
    # before refusing, and that is right: with no identity there is no bucket.
    await _limitar_el_ritmo(request, response, principal)
    return principal


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]


async def viewer_principal(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Principal | None:
    """Who is LOOKING at a public community read, when somebody says so.

    The community's public lists (`/v1/public/spots*`) were written for nobody:
    the map anyone lands on from a search. Since 0121 that stopped being enough,
    because a block is a RESTRICTIVE policy keyed on `app.user_id`, and a route
    that binds nobody applies no block. The phone reads its «near me» list and a
    spot's panel through these routes WITH its bearer on every call
    (`apps/mobile/src/api/client.ts` sets it in a middleware, for every path), so
    the list kept showing the author somebody had just blocked, and opening the
    pin said «No encontrado» (App Review, guideline 1.2, 2026-09-30).

    **Three cases, and only the first is new behaviour for anyone:**

    - **`Authorization: Bearer …` present** → resolved EXACTLY as
      `current_principal` resolves it: the same refusals, the same line for a
      refused bearer, the same buckets. A credential that arrives and is not
      valid is a **401** and never «treat it as anonymous». Answering anonymous
      would fail OPEN on the one thing this exists for — the blocked author's
      spots reappearing the minute an access token lapses — and would hide from
      the phone the cue its middleware renews on (a 401 is «renew and ask
      again», `client.ts`). With the pre-flight renewal a 401 here is as rare as
      on any studio route.
    - **No `Authorization`, or one that is not `Bearer`** → `None`, the public
      map as it has always been. A `Basic` header in front of a staging proxy is
      not a claim about who is looking.
    - **`X-Turn-Token`** (the studio assistant) → ignored, `None`. The turn token
      opens an allow-list of two routes (`TURN_TOKEN_PATHS`), and these are not
      on it: the assistant reads the public map as the public does, as it did
      before this existed.

    A resolved viewer COSTS what any studio call costs, including one hit on
    `API_PER_USER`: a credential brings an identity, and an identity is what that
    bucket counts (see the amendment of 2026-09-30 in `NO_LIMIT_WITH_REASON`).
    What an anonymous request costs does not move.

    The caller binds `app.user_id` with `set_user_context(session,
    viewer.user_id)` and answers `private, no-store` — see
    `routes/spots.py::_answer_for`.
    """
    # The assistant first: `current_principal` would open a turn token before
    # the bearer and refuse it here (403, off its allow-list).
    if request.headers.get("x-turn-token"):
        return None
    if not request.headers.get("authorization", "").startswith("Bearer "):
        return None
    return await current_principal(request, response, session)


ViewerPrincipal = Annotated[Principal | None, Depends(viewer_principal)]


def require_role(minimum: MemberRole):
    """Dependency factory: gate a route on the caller's role in the tenant."""

    async def _guard(principal: CurrentPrincipal) -> Principal:
        if not principal.has_at_least(minimum):
            raise ForbiddenError(f"Requires role {minimum.value} or higher")
        return principal

    return _guard


RequireAdmin = Annotated[Principal, Depends(require_role(MemberRole.ADMIN))]


# ---------------------------------------------------------------------------
# A third party's read-only API key (#585)
# ---------------------------------------------------------------------------
#
# Its own door; why it is not `current_principal` with one more prefix is in
# `aerset_domain.api_keys`. Four properties hold it:
#
# - **No cache.** The studio's door caches a session for `session_cache_ttl`; a
#   revoked key that went on answering for five minutes is not revoked. One
#   indexed lookup per briefing is nothing next to its outbound calls.
# - **Carril A2 in front and behind**, the same three lines as the device door:
#   the platform budget gates BEFORE the lookup (each attempt is an `UPDATE`), a
#   refusal is counted AFTER it, per fingerprint and globally. Never the key in
#   a log: `_fingerprint` is eight characters of its hash.
# - **The scope is checked here**, so a route cannot forget it: the dependency
#   is built per scope.
# - **The principal is the key's AUTHOR with the MEMBER role**, whatever their
#   role in the studio. The routes behind a scope read; nothing that asks «is
#   this an administrator?» may ever be reachable with a key.


@dataclass(frozen=True)
class ApiKeyPrincipal(Principal):
    """A `Principal` that came in by an API key, with which key and which scopes."""

    api_key_id: str = ""
    scopes: tuple[str, ...] = ()


def _api_key_refused(reason: str, token: str) -> NoReturn:
    """One answer for every refusal: which of them it was stays in the log.

    «Revoked», «never existed» and «its minter left the studio» are the same 401
    to the caller, so the door is not an oracle for which keys once existed.
    """
    from aerset_api.refusals import ApiKeyRefused

    log.warning("bearer_refused", reason=reason, fingerprint=_fingerprint(token))
    raise ApiKeyRefused(refusal("api_key.invalid", DEFAULT_LOCALE), code="api_key.invalid")


async def _resolve_api_key(session: AsyncSession, token: str) -> ApiKeyPrincipal:
    if not looks_like_api_key(token):
        _api_key_refused("api-key-invalid", token)
    row = (
        await session.execute(
            text(
                "SELECT k.key_id, k.tenant_id, k.user_id, k.scopes, k.refusal, "
                '       u.email, u."preferredLanguage" AS language '
                "  FROM app_use_api_key(:h) k "
                '  LEFT JOIN "user" u ON u.id = k.user_id'
            ),
            {"h": hash_token(token)},
        )
    ).first()
    if row is None or row.refusal is not None:
        said = row.refusal if row is not None else "invalid"
        _api_key_refused(f"api-key-{said}", token)
    return ApiKeyPrincipal(
        user_id=row.user_id,
        email=row.email or "",
        tenant_id=row.tenant_id,
        role=MemberRole.MEMBER,
        locale=resolve(row.language, where="api_key"),
        api_key_id=str(row.key_id),
        scopes=tuple(row.scopes or ()),
    )


async def require_capability(
    session: AsyncSession, tenant_id: str, capability: str, locale: Locale
) -> None:
    """402 `api_key.capability_required` unless the edition opens `capability` for the studio.

    The ONE place that asks (minting a key and every request a key makes), so a plan that
    lapses closes the door on the next call and the refusal is worded once.
    """
    from aerset_api.refusals import ApiKeyCapabilityRequired

    answer = await get_extensions().entitlements.capability(session, tenant_id, capability)
    if not answer.allowed:
        raise ApiKeyCapabilityRequired(
            refusal("api_key.capability_required", locale),
            code="api_key.capability_required",
            upgradable=answer.upgradable,
        )


def api_key_principal(scope: str, *, pace: Limit = API_KEY_BRIEFING_PER_MINUTE):
    """The dependency of a route a third party's key may call.

    `pace` is the per-KEY bucket: the briefing's (#585) or the studio API's (#294). If the scope
    needs a capability (`api_keys.CAPABILITY_OF_SCOPE`) the edition is asked on EVERY request, so
    a plan that lapses closes the door on the next call and nothing is cached here.
    """

    async def _door(
        request: Request,
        response: Response,
        session: Annotated[AsyncSession, Depends(get_session)],
    ) -> ApiKeyPrincipal:
        from aerset_api.refusals import ApiKeyForbidden

        auth = request.headers.get("authorization", "")
        token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
        _gate_the_platform_budget()
        try:
            principal = await _resolve_api_key(session, token)
        except AuthenticationError:
            await _count_a_refused_bearer(request, token)
            raise
        if scope not in principal.scopes:
            log.warning("bearer_refused", reason="api-key-scope", fingerprint=_fingerprint(token))
            raise ApiKeyForbidden(
                refusal("api_key.scope_missing", principal.locale), code="api_key.scope_missing"
            )
        request.state.locale = principal.locale
        # The context first: the edition reads the studio's plan on THIS session, under RLS.
        await set_tenant_context(session, principal.tenant_id)
        needed = CAPABILITY_OF_SCOPE.get(scope)
        if needed is not None:
            await require_capability(session, principal.tenant_id, needed, principal.locale)
        bind_principal(tenant_id=principal.tenant_id, user_id=principal.user_id, role="api_key")

        # The pace, per KEY: each hit in its own session so the 429 survives the request's
        # rollback.
        mark = await hit_limit(request.app.state.session_factory, pace, principal.api_key_id)
        response.headers["X-RateLimit-Limit"] = str(pace.limit)
        response.headers["X-RateLimit-Remaining"] = str(mark.remaining)
        if mark.exceeded:
            note_excess(mark)
            if pace is STUDIO_API_PER_MINUTE:
                raise RateCapped(
                    refusal("rate.api_key_studio", principal.locale, seconds=mark.reset_seconds),
                    code="rate.api_key_studio",
                    retry_after=mark.reset_seconds,
                    limit=pace.limit,
                )
            raise RateCapped(
                refusal("rate.api_key_briefing", principal.locale, seconds=mark.reset_seconds),
                code="rate.api_key_briefing",
                retry_after=mark.reset_seconds,
                limit=pace.limit,
            )
        return principal

    return _door
