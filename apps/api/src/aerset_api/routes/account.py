# SPDX-License-Identifier: AGPL-3.0-or-later
"""Leaving for good: the one operation in the product that cannot be undone.

## WHAT gets deleted is said by the function that deletes

Since migration **0069** (issue #158), `app_delete_account()` returns the Stripe
subscriptions and the file keys of everything it takes with it. This route used
to ask for them itself, and that query entered through `tenant_settings`, which
carries `FORCE ROW LEVEL SECURITY`: it ran in the request's session, with the
context set to the **active** organization, so it **saw a single organization**
while the function deleted them all. Anybody with two solo organizations was
left with **a subscription still charging** an organization with no rows, with
no account to log in and cancel it with, and their files orphaned in the bucket.
The request answered 200.

The rule that generalizes, and it is in `CLAUDE.md`: **a query that reads a
`FORCE` table expecting to see several tenants sees one, and does not fail.** A
single source of what gets deleted, and it being the one that deletes, is what
closes it: there are no two sets that can disagree.

## The order matters more than the code

Every step is where it is so that, if it fails, what is left is the least bad:

  1. **Delete in the database**, through `app_delete_account()`, which also
     returns what it takes. **The transaction is NOT committed here.**
  2. **Cancel in Stripe** every subscription returned. A failure here does a
     `ROLLBACK`: nothing has been deleted and the person tries again.
  3. **Commit.**
  4. **Delete the files from the bucket**, last and with the failure logged.

Stripe used to be cancelled first, and the reason was a good one: the other way
round, a failure to cancel would leave a subscription charging somebody who no
longer exists in the product. That reason still stands, so what is done **is
not inverting the order, it is putting everything into one transaction and
committing at the end** — a Stripe failure undoes the deletion exactly as
before. And it gains a property the previous order did not have: the
`sole_owner_with_members` brake trips **before** the first call to Stripe, so
the subscription of an organization that is then not deleted can no longer be
cancelled.

**The two outcomes left open, written down because they are real:**

- **If the `COMMIT` fails after having cancelled**, the account is still alive
  and without a subscription. It is logged as `delete_account_commit_failed`,
  its own event because it looks like nothing else.
- **With two subscriptions, if the first cancels and the second fails**, the
  `ROLLBACK` gives every row back and the first stays cancelled. Two calls to a
  third party share a transaction with nothing, so this has no fix inside this
  route: what IS chosen is which side to fall on, and a live organization the
  webhook drops to FREE is recoverable —they subscribe again— while a live
  charge with no account to log in with is not.

Both are the recoverable side on purpose.

The price of this is a transaction held open for as long as the call to Stripe
lasts, and that is why the client carries an explicit timeout
(`STRIPE_TIMEOUT_S` in `aerset_cloud.provider`: since ADR-065 the call goes through the
edition's `BillingProvider`, and with none registered a subscription on record refuses the deletion). The locked rows are those of ONE-member organizations
being deleted: there is nobody else who could be touching them.

Step 4 goes after step 3 on purpose, and the alternative was discarded
deliberately. Deleting files first, a failure in the deletion would leave
somebody with a live account and their licences and insurance lost: data loss in
an account that is still in use. This way, the worst case is an orphaned file in
a bucket no row points at any more — invisible to everybody, logged at `ERROR`,
and recoverable with a cleanup pass. Bad, but bounded.

## What is NOT deleted, and it is intentional

The spots, their photos, their tracks and the reports are `ON DELETE SET NULL`
since 0029: the map keeps what that person contributed. Withdrawing from a
product is not the same as withdrawing what you gave a community, and whoever
leaves cannot take down the places others already use to fly either.

## Who can (issue #186 audit)

**Any member, and it is not an oversight.** What is deleted here is the CALLER's
account, not the studio: `app_delete_account()` only takes the organizations
where that person was alone, and it refuses with `sole_owner_with_members` when
they are the sole owner of one with more people in it. For a `member` this is
«me voy de este estudio», which is the only way out they have today — there is
no «salirme» screen, and it is written down as pending in #184. Requiring an
administrator here would be locking somebody into a product they want to leave,
behind a button only somebody else can press.

"""

import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from aerset_api.ai_route import revoke_orphan_keys
from aerset_api.auth import CurrentPrincipal
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.live_mode import has_live_mode
from aerset_api.refusals import AccountConflict, InvalidPreferences
from aerset_domain.enums import MemberRole
from aerset_domain.extensions import get_extensions
from aerset_domain.language import DEFAULT_LOCALE, Locale, resolve
from aerset_domain.media import is_media_key
from aerset_domain.messages import refusal
from aerset_domain.persistence.storage import get_storage

router = APIRouter(tags=["account"])
log = structlog.get_logger()


class DeletionPreview(BaseModel):
    """What is going to happen, so it can be said BEFORE it happens.

    A confirmation that only says «esto es irreversible» informs nobody of
    anything. What makes somebody decide is the detail: that a subscription
    being paid for gets cancelled, how many files go, and that the spots stay.
    """

    #: Organizations deleted along with the person (those where they are alone).
    organizations: int
    #: Documents that go with them.
    documents: int
    #: Spots they uploaded that SURVIVE, now with no author.
    spots_kept: int
    #: There is a live subscription that will have to be cancelled.
    has_subscription: bool
    #: They are the sole owner of an organization with more people in it: they
    #: cannot leave without transferring it first.
    blocked_by: str | None


async def _preview(session: DbSession, user_id: str) -> DeletionPreview:
    """The same numbers as the deletion, counted where the deletion counts them.

    This query used to live here and carried the #158 bug twice. The documents
    and the subscription entered through `tenant_settings` and `documents`,
    which carry `FORCE`, under the context of the ACTIVE organization: with two
    organizations it could tell somebody «no hay ninguna suscripción» in front
    of one that was being charged, and undercount the files that go. And `spots`
    is read through `spots_lectura` (`published OR created_by =
    app_current_user()`), which in this route has no user in the context, so an
    unpublished spot of their own was not counted even though it survives all
    the same.

    `app_account_deletion_plan()` (0069) counts it as the owner and with the
    platform switch turned on, which is the only thing that sees the truth.
    """
    row = (
        (
            await session.execute(
                text("SELECT * FROM app_account_deletion_plan(:u)"),
                {"u": user_id},
            )
        )
        .mappings()
        .one()
    )
    return DeletionPreview(
        organizations=row["organizaciones"],
        documents=row["documentos"],
        spots_kept=row["spots_conservados"],
        has_subscription=row["con_suscripcion"],
        blocked_by=row["bloqueada_por"],
    )


class Me(BaseModel):
    """Who is calling, according to the credential they bring.

    It exists because the web needs to know when the credential is NOT a session
    cookie of its own. The browser extension arrives with an `aex_` token, and
    without this the web can neither apply the closed beta —which goes by e-mail
    address— nor fill in the pilot's e-mail when the operator has not set one.

    The alternative was for the web to resolve the token against the database on
    its own, and it was discarded: it would have duplicated in TypeScript the
    hash and the expiry-by-disuse rule, which live in `aerset_domain.tokens`
    and in `_resolve_extension_token`. Two implementations of a credential
    policy diverge, and the one that diverged towards being open would raise no
    error.

    It exposes nothing the caller does not already know: it is their own
    identity. And it doubles as a validity check for whoever cannot resolve the
    token, because an invalid, revoked or expired token never gets this far —
    `CurrentPrincipal` answers 401 first.

    ## What wave 70 added, and why it cost a query

    `name`, `preferred_language` and `notices_by_email`. The phone's account
    screen was painting a grey placeholder where a person's name goes, because
    the only identity this route served was an e-mail address, and it could not
    offer the two switches at all because it could not read them.

    **The three come from ONE `SELECT` and the route stopped being query-free**,
    which is the cost and it is written down rather than hidden: `Principal` is
    cached for `session_cache_ttl` and these three are not on it. Two of them
    could not be —they are exactly the values a person changes and then expects
    to see— and putting them on the cached object would have meant serving a
    stale name for five minutes to the screen that just renamed it. The read is
    one lookup by primary key on a table this request has already touched.
    """

    user_id: str
    email: str
    tenant_id: str
    role: MemberRole
    #: The person's own name, as Better Auth stored it at sign-up. `NOT NULL` in
    #: the schema, so this is a `str` and never an empty option.
    name: str
    #: What language to answer this person in, ALREADY RESOLVED.
    #:
    #: **The column is nullable and this field is not**, and that asymmetry is
    #: deliberate: `NULL` there means «nobody has ever been asked», which is a
    #: fact worth keeping in the row — filling every account with `'es'` would
    #: record a choice nobody made — and it is a fact no screen can act on.
    #: `/studio/cuenta` has resolved it to the default since it existed
    #: (`account-language.ts::accountLocale`), so serving the raw value here
    #: would hand the phone a third state the web does not have, and a fallback
    #: rule for it to re-implement.
    preferred_language: Locale
    #: Whether anybody ever CHOSE that language, or it is only the default.
    #:
    #: **This is the `NULL` of 0096 published as a boolean, and wave 81 is what
    #: made it a fact a screen can act on.** The field above is deliberately
    #: resolved and stays resolved; what changed is that there is now a client
    #: with a SECOND answer available when nobody has chosen — the phone's own
    #: device language, which the web has never had. So the argument the field
    #: above makes («a fact no screen can act on») stopped being true, and the
    #: honest fix is to publish the fact rather than to make the resolved value
    #: nullable and have every reader re-implement the fallback.
    #:
    #: `false` means «nobody has ever been asked», which is what an account
    #: created with an `Accept-Language` we do not serve looks like. A client
    #: that ignores this field keeps working exactly as it did: it reads the
    #: resolved value, which is what it read before.
    language_chosen: bool
    #: Whether the bell's mail copy is on. `NOT NULL DEFAULT true` (0117), so
    #: this is «everybody minus whoever turned it off».
    notices_by_email: bool
    #: Whether «Rodando» — the live view of a shoot (#341) — is switched on for this
    #: ACCOUNT, from the panel (`user_features`, migration 0149). The web offers the
    #: live view only when it is `true`; the live routes answer 403
    #: `live.not_enabled` otherwise, so this is a courtesy and not the door.
    #: Defaulted, so a client that has never heard of it reads the same bytes.
    live_mode: bool = False


class MePreferences(BaseModel):
    """The BODY of `PATCH /v1/me/preferences`.

    Both fields are optional so one can be changed without restating the other —
    the two switches live in different rows of the same screen and a body that
    demanded both would make flipping the mail copy also restate the language,
    which is a client sending a value it did not mean to decide.
    **A body with neither is a 422 and not a no-op**: it can only be a client
    that meant something, and answering 200 to it would say we did it.
    """

    #: Validated against `LOCALES` by the type itself. `Locale` is a `Literal`,
    #: so a third value is a 422 from the edge rather than the `CHECK` violation
    #: of 0096 arriving as a 500 — the same reasoning `devices.py` writes for its
    #: `Platform`, and the reason there is no hand-rolled vocabulary check here.
    preferred_language: Locale | None = None
    notices_by_email: bool | None = None


class MePreferencesOut(BaseModel):
    """The ANSWER, and it is a SECOND model rather than the body reused.

    Reusing the body was the first shape and it publishes a lie of omission: its
    two fields are optional because a REQUEST may leave one out, and the answer
    always carries both. A client would have been made to null-check two fields
    that can never be null — the same unusable optionality this file refuses
    elsewhere, on the response of the route whose whole job is to say what the
    row now holds.

    The two here are exactly `Me`'s, so a screen can repaint itself from this
    without asking again.

    **`language_chosen` travels here too, and that is not symmetry for its own
    sake**: the phone repaints its whole screen from this answer, so a shape that
    carried the resolved language and not whether it was chosen would leave a
    client holding a stale `false` right after somebody chose — and the one thing
    that boolean governs is whether the app follows the account at all.
    """

    preferred_language: Locale
    language_chosen: bool
    notices_by_email: bool


async def _preferences(session: DbSession, user_id: str) -> tuple[Locale, bool, bool]:
    """The two switches, resolved, plus whether the language was ever CHOSEN.

    Three values out of one row: `NULL` in `"preferredLanguage"` resolves to the
    default AND is the answer to «has anybody been asked», and those are two
    different questions about the same column. Answering only the first is what
    made the phone unable to fall back to the handset's language.
    """
    row = (
        await session.execute(
            text('SELECT "preferredLanguage", notices_by_email FROM "user" WHERE id = :u'),
            {"u": user_id},
        )
    ).first()
    if row is None:  # pragma: no cover - the principal exists, so the row does
        return DEFAULT_LOCALE, False, True
    return resolve(row[0], where="me"), row[0] is not None, bool(row[1])


@router.get("/me", response_model=Me)
async def me(session: DbSession, principal: CurrentPrincipal) -> Me:
    row = (
        await session.execute(
            text('SELECT name, "preferredLanguage", notices_by_email FROM "user" WHERE id = :u'),
            {"u": principal.user_id},
        )
    ).first()
    # The principal was resolved by joining this very table, so the row is there.
    # `""` and the two defaults are what a double gets, never a live request.
    name = row[0] if row is not None else ""
    return Me(
        user_id=principal.user_id,
        email=principal.email,
        tenant_id=principal.tenant_id,
        role=principal.role,
        name=name,
        preferred_language=resolve(row[1], where="me") if row is not None else DEFAULT_LOCALE,
        language_chosen=row is not None and row[1] is not None,
        notices_by_email=bool(row[2]) if row is not None else True,
        live_mode=await has_live_mode(session, principal.user_id),
    )


@router.patch("/me/preferences", response_model=MePreferencesOut)
async def write_preferences(
    body: MePreferences, session: DbSession, principal: CurrentPrincipal
) -> MePreferencesOut:
    """The person's language and their mail copy, written from wherever they are.

    ## The writer decision, and why it is a SECOND writer rather than the only one

    `"user"` is Better Auth's table and the house rule is that Node is its only
    writer, because two writers of one column is how they come to disagree
    (`CLAUDE.md`, «El segundo idioma…»). The invariant that rule protects is
    **one writer per column**, and the honest thing to say about this route is
    that it does not reach it — nothing can, and that was measured before
    choosing:

    - **The sign-up seed cannot move here.** `preferredLanguage` is filled from
      `Accept-Language` in `databaseHooks.user.create.after`, at an instant when
      the account has no organisation yet. `Principal` requires a `tenant_id`
      resolved from `member`, so there is no credential this API could accept and
      no principal it could build. Not «awkward»: impossible.
    - **The unsubscribe link cannot move here either.** `/avisos/baja` flips
      `notices_by_email` OFF with **no session at all**, from an HMAC in a mail
      that is live for thirty days and already in people's inboxes.

    So the choice was never «one writer or two»: it was **which two**. Routing
    `/studio/cuenta` through this route would have left the sign-up seed and the
    unsubscribe writing from Node anyway — the same count of two — while putting
    a network hop in front of a settings screen that works today and adding a
    second way for it to fail. The phone, meanwhile, has no other door at all:
    it speaks to this API and to nothing else, which is the argument
    `routes/devices.py` already made for `notices_by_push`.

    **What keeps the two writers from drifting is not care, it is three guards
    that already existed**: the `CHECK` of 0096 refuses a value outside the
    vocabulary from either side; `test_account_language_web.py` crosses the three
    copies of that vocabulary and holds the list of who may write; and `resolve`
    (Python) and `resolveLocale` (TypeScript) fail closed to Spanish in exactly
    the same direction. The one thing a guard could not cover is below.

    ## `updatedAt` is stamped, and that is not tidiness

    Both Node writers stamp it (`rememberLocale`, `setNoticesByEmail`) with the
    reason written there: this is a row Better Auth also writes, and leaving its
    timestamp behind the data is how something downstream decides nothing
    changed. A second writer that skipped it would produce exactly the silent
    divergence the one-writer rule exists to prevent — the same column ending up
    with two different meanings for «last touched».

    Not gated on a device credential, unlike the push routes: this is about a
    person and not about a handset.
    """
    if body.preferred_language is None and body.notices_by_email is None:
        raise InvalidPreferences(
            refusal("preferences.nothing_to_change", principal.locale),
            code="preferences.nothing_to_change",
        )

    # ONE LITERAL STATEMENT, and that is not a style choice.
    #
    # The obvious shape is a list of assignments joined at run time, so a field
    # left out is not named at all. It was written that way first and it is
    # WRONG here for a mechanical reason: the guard that enforces «one writer per
    # column» is TEXTUAL (`test_account_language_web.py::WRITE_SHAPES`, an
    # `UPDATE "user" SET … "preferredLanguage"` over the source), and a column
    # name assembled into a fragment is invisible to it. This route would have
    # been a second writer the sweep could not see — which is worse than a second
    # writer, because the NEXT one would be invisible too and nothing would go
    # red. Measured: with the joined form the exemption list reported this file as
    # «no longer writing anything».
    #
    # `COALESCE` therefore writes the untouched column back with its own value.
    # It is a no-op on the data —the row ends up saying exactly what it said— and
    # the price is that `updatedAt` moves for a column nobody asked to change.
    # That is the right side to be on: the timestamp says «this row was touched»,
    # which is true, and it is the field both Node writers stamp anyway.
    await session.execute(
        text(
            'UPDATE "user" SET '
            '"preferredLanguage" = COALESCE(:lang, "preferredLanguage"), '
            "notices_by_email = COALESCE(:mail, notices_by_email), "
            '"updatedAt" = now() '
            "WHERE id = :u"
        ),
        {
            "lang": body.preferred_language,
            "mail": body.notices_by_email,
            "u": principal.user_id,
        },
    )
    await session.flush()
    language, chosen, by_email = await _preferences(session, principal.user_id)
    # Read back rather than echoing the body: with one field sent, the other has
    # to come from the row, and answering the whole shape is what lets a client
    # paint the screen from the response instead of from what it hoped it sent.
    return MePreferencesOut(
        preferred_language=language, language_chosen=chosen, notices_by_email=by_email
    )


@router.get("/account/deletion-preview", response_model=DeletionPreview)
async def deletion_preview(session: DbSession, principal: CurrentPrincipal) -> DeletionPreview:
    """What it will take down, so it can be shown before asking."""
    return await _preview(session, principal.user_id)


@router.delete("/account", status_code=204)
async def delete_account(session: DbSession, principal: CurrentPrincipal) -> None:
    previa = await _preview(session, principal.user_id)

    # The brake is inside the function too, which is where it really rules. It
    # is checked beforehand here only so it can be explained in words instead of
    # translating a PostgreSQL error.
    if previa.blocked_by:
        # The SAME refusal as the one `app_delete_account()` raises three
        # paragraphs down, so it comes out of the same catalogue entry — see
        # `SHARED_ON_PURPOSE`. One brake told twice: here in words, there for
        # real. A second key would claim there are two conditions.
        raise AccountConflict(
            refusal("account.sole_owner_with_members", principal.locale),
            code="account.sole_owner_with_members",
        )

    await run_account_deletion(session, principal.user_id, locale=principal.locale)


async def run_account_deletion(session: DbSession, user_id: str, *, locale: Locale) -> None:
    """The four steps of the deletion, in order, for whoever has to delete.

    It was extracted from the route above with issue **#228**, when the SECOND
    path that deletes an account appeared: the data-deletion callback Meta
    requires (`routes/meta.py`). The alternative —repeating the Stripe and
    bucket dance here— is the one this file already rejected once in writing:
    «una sola fuente de qué se borra, y que sea la que borra». Two copies of an
    irreversible deletion diverge, and the one that diverges will do it on the
    path nobody looks at.

    What did NOT move here is the `blocked_by` brake translated into words: that
    is how whoever presses is dealt with, and whoever presses is different on
    each path. The real brake is still inside `app_delete_account()`, and its
    `sole_owner_with_members` is translated the same way for both.

    **`locale` is keyword-only and has NO default** (issue #226), and that is
    what makes the second path say out loud what it knows: the route has a
    `principal` and passes it, and Meta's data-deletion callback has no person
    on the other end and passes `DEFAULT_LOCALE` in as many words. A default
    here would have made those two look like the same case.
    """
    # ── 1. The database, in one piece and WITHOUT committing ────────────────
    #
    # It returns what it takes: the subscriptions to cancel and the file keys to
    # delete from the bucket. Asking for that from HERE, with a query of our
    # own, is what saw a single organization (#158).
    try:
        result = (
            (await session.execute(text("SELECT * FROM app_delete_account(:u)"), {"u": user_id}))
            .mappings()
            .one()
        )
    except DBAPIError as e:
        await session.rollback()
        if "sole_owner_with_members" in str(e):
            raise AccountConflict(
                refusal("account.sole_owner_with_members", locale),
                code="account.sole_owner_with_members",
            ) from None
        raise

    subscriptions = list(result["suscripciones"] or [])
    file_keys = list(result["claves_de_fichero"] or [])

    # ── 2. The billing provider, with the deletion done and still undoable ──
    #
    # The edition decides who bills (`BillingProvider`: Stripe in Cloud, nobody in
    # Community). A subscription on record with nobody able to cancel it is refused,
    # never skipped: deleting here would leave a live charge behind.
    if subscriptions:
        billing = get_extensions().billing
        outcome = await billing.cancel_subscriptions(subscriptions) if billing else None
        if outcome is None or outcome.unavailable:
            await session.rollback()
            raise AccountConflict(
                refusal("account.subscription_cannot_be_cancelled", locale),
                code="account.subscription_cannot_be_cancelled",
            )
        if outcome.failed:
            await session.rollback()
            raise AccountConflict(
                refusal("account.subscription_cancel_failed", locale),
                code="account.subscription_cancel_failed",
            )

    # ── 3. And now, commit ──────────────────────────────────────────────────
    #
    # The only thing left on the other side of this `commit` is the outcome
    # written in the header: if it fails with the subscriptions already
    # cancelled, the account is still alive and not being charged. It is the
    # recoverable side, and it is logged apart so it can be searched by name.
    try:
        await session.commit()
    except Exception:
        await session.rollback()
        log.exception(
            "delete_account_commit_failed",
            subscriptions_cancelled=len(subscriptions),
        )
        raise

    # The studios' AI keys (aerset#610): best-effort, never raises; the worker retries.
    await revoke_orphan_keys()

    # ── 4. And the files, with the failure in plain sight ───────────────────
    settings = get_settings()
    store = get_storage(
        settings.storage_backend,
        local_dir=settings.storage_local_dir,
        gcs_bucket=settings.gcs_bucket,
    )
    # The studio's MEDIA (ADR-060) comes back in the same list and lives in ANOTHER
    # bucket: each key goes to the store it lives in, by its second segment.
    media_store = (
        get_storage(
            settings.storage_backend,
            local_dir=settings.media_local_dir,
            gcs_bucket=settings.media_bucket or None,
        )
        if any(is_media_key(k) for k in file_keys)
        else None
    )
    huerfanos = 0
    for file_key in file_keys:
        try:
            if media_store is not None and is_media_key(file_key):
                await media_store.delete(file_key)
                continue
            await store.delete(file_key)
        except Exception:
            huerfanos += 1
            # At ERROR level and with the key: it is personal data left behind
            # in the bucket when somebody asked for nothing to be left. It has
            # to hurt to read and it has to be cleanable by hand.
            log.exception("delete_account_orphan_blob", storage_key=file_key)

    log.info(
        "account_deleted",
        organizations=result["orgs_borradas"],
        spots_recomputed=result["spots_recalculados"],
        blobs=len(file_keys),
        orphan_blobs=huerfanos,
        subscriptions_cancelled=len(subscriptions),
    )
