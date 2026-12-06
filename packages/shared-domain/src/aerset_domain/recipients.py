# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who receives a tenant's operational email.

**The owner's account address, not `tenant_settings.contact_email`.** That field
is the PUBLIC contact on the portfolio page — the address a client writes to
about hiring a shoot. It is frequently an agency inbox, an alias, or empty, and
sending a "your licence expires in 7 days" notice there means a compliance
warning lands wherever enquiries land, or nowhere at all.

The owner is a member of the Better Auth organisation with role `owner`, and
their `user.email` is the address they signed in with and the one that reaches a
person who can act. Admins are included too: a two-person operation where only
the owner gets deadline mail has a single point of failure made of one holiday.

Members with role `member` are deliberately excluded. A pilot on the team does
not need the billing and licence mail of the business they fly for.

## And since issue #226, each address travels with ITS language

The language is the PERSON's (`user."preferredLanguage"`, migration 0096) and
not the organisation's, so it belongs here and not in `tenant_settings`: two
admins of the same studio can want to be written to in two languages, and one
mail cannot be in both. Hence a recipient is a pair and not a string, and every
caller already loops address by address — so «one mail per person, in their
language» costs nothing to build and is the only shape that can ever be right.

**Reading this column from Python is allowed; writing it is not.** The writer is
Node and only Node (`apps/web/src/lib/account-language.ts`), exactly as with the
active-studio memory of #185 — see the header of migration 0096 for why the rule
is one notch weaker here than there, and
`packages/shared-domain/tests/test_account_language_web.py` for what enforces it.

**A value that is not a language we serve does not travel**: `resolve` turns it
into Spanish and logs it at ERROR. A locale we retired would otherwise reach a
mail builder that has no copy for it.
"""

from typing import NamedTuple

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aerset_domain.language import Locale, resolve

#: Roles that get operational mail. Ordered as the query orders them, so the
#: owner is first when a caller wants a single address.
NOTIFIED_ROLES = ("owner", "admin")


class Recipient(NamedTuple):
    """One person to write to, and the language to write to them in.

    A `NamedTuple` so `for address, locale in recipients` keeps reading like the
    loop it replaced, and so a caller that still treats the item as a string
    fails loudly at the point of the mistake instead of putting a tuple's `repr`
    in a `To:` header.
    """

    email: str
    locale: Locale


async def tenant_recipients(session: AsyncSession, tenant_id: str) -> list[Recipient]:
    """Addresses to notify for a tenant, owner first, each with its language.

    Empty is a real answer, not an error: an organisation can exist with no
    member carrying one of these roles, and the caller has an in-app
    notification either way. Nothing here raises.

    Runs against the Better Auth tables, which carry no `tenant_id` column of
    their own — membership IS the tenancy — so this is filtered by
    `organizationId` explicitly rather than relying on a policy.
    """
    rows = (
        (
            await session.execute(
                text(
                    """
                    SELECT DISTINCT u.email, u."preferredLanguage" AS language, m.role
                    FROM member m
                    JOIN "user" u ON u.id = m."userId"
                    WHERE m."organizationId" = :tenant
                      AND m.role = ANY(:roles)
                      AND u.email IS NOT NULL AND u.email <> ''
                    ORDER BY m.role
                    """
                ),
                {"tenant": tenant_id, "roles": list(NOTIFIED_ROLES)},
            )
        )
        .mappings()
        .all()
    )
    # `ORDER BY role` puts 'admin' before 'owner' alphabetically, so the sort
    # that matters is applied here rather than left to the collation.
    ordered = sorted(rows, key=lambda r: NOTIFIED_ROLES.index(r["role"]))
    return [
        Recipient(r["email"], resolve(r["language"], where="tenant_recipients")) for r in ordered
    ]


async def user_recipient(session: AsyncSession, user_id: str) -> Recipient | None:
    """The one PERSON to write to, with the language to write to them in.

    The sibling of `tenant_recipients`, and the difference is the whole of the
    third class of data (#231, F3): a job-board alert is a PERSON's, so it goes
    to that person's own account address —not to the owner and admins of a studio
    they may not even belong to— and in that person's own language. Everything
    else is the same cable as the tenant one: it reads `"user"`, which carries no
    RLS of its own (membership is the tenancy), and the language rides on the row
    it was already reading for the address.

    `None` is a real answer and not an error: an account with no address (or one
    blanked out) gets the in-app notification either way, and the sweep that
    calls this treats a `None` as «wrote the bell, sent no mail». Nothing here
    raises — it is called from a nightly job with nobody to catch anything, the
    same contract as `tenant_recipients`.
    """
    row = (
        (
            await session.execute(
                text(
                    'SELECT u.email, u."preferredLanguage" AS language '
                    'FROM "user" u WHERE u.id = :user_id'
                ),
                {"user_id": user_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None or not row["email"]:
        return None
    return Recipient(row["email"], resolve(row["language"], where="user_recipient"))


async def notice_recipients(session: AsyncSession) -> dict[str, Recipient]:
    """Everyone who wants the bell's mail, keyed by their account id (#262).

    The third shape in this module, and the difference from its two neighbours
    is WHO asked. `tenant_recipients` answers «who does this studio's
    operational mail reach», a question about roles; `user_recipient` answers it
    for one known person. This one answers «who has said yes to a second channel
    at all», which is a question about a PREFERENCE and therefore about the
    whole `"user"` table — the sweep that calls it has no list to start from,
    because `user_notifications` is `FORCE` and cannot be scanned across people
    (migration 0099 refused it a platform reader on purpose).

    **`notices_by_email` is `NOT NULL DEFAULT true` (migration 0117)**, so this
    is «everybody minus whoever opted out» and not «whoever opted in»: the bell
    already exists and this mail is a copy of it, which is the one channel in the
    product with a defensible default. Reading it here rather than at each call
    site is what keeps the switch a single question with a single answer.

    Keyed by `id` and not by address because the caller marks rows by `user_id`
    and signs an unsubscribe token with it; an address is what a mail needs and
    an id is what the database needs, and confusing the two is how somebody's
    notices get marked as sent on somebody else's send.

    An empty dictionary is a real answer, not an error: everybody has turned it
    off, or nobody has an address. Nothing here raises — it is called from a job
    with nobody to catch anything, the same contract as its two neighbours.
    """
    rows = (
        (
            await session.execute(
                text(
                    'SELECT u.id, u.email, u."preferredLanguage" AS language '
                    'FROM "user" u '
                    "WHERE u.notices_by_email "
                    "  AND u.email IS NOT NULL AND u.email <> '' "
                    "ORDER BY u.id"
                )
            )
        )
        .mappings()
        .all()
    )
    return {
        r["id"]: Recipient(r["email"], resolve(r["language"], where="notice_recipients"))
        for r in rows
    }


async def push_locales(session: AsyncSession, user_ids: list[str]) -> dict[str, Locale]:
    """Which of these people want a PUSH, and the language to write it in (#263).

    The fourth shape in this module, and it is here rather than in the job that
    calls it for one reason: it names `"user"."preferredLanguage"`, and the list of
    Python that may name that column is written down and may only shrink
    (`test_account_language_web.py`). This module is on it, is the place the
    product already answers «who reaches, and in what language», and adding an
    eleventh file to that list to save an import would be spending the guard.

    **It takes the ids rather than scanning**, which is what makes it different
    from `notice_recipients`. The mail sweep has no starting point —
    `user_notifications` is `FORCE` and cannot be scanned across people — so it has
    to ask the whole table who wants mail. A push sweep starts from the handsets
    that are registered, so the question is only ever about a handful of people,
    and a scan to filter three would be the wrong shape at any size.

    **`notices_by_push` is `NOT NULL DEFAULT true` (migration 0118)**, so this is
    «everybody minus whoever turned it off» — the bell already exists and a push is
    a copy of it, the same defensible default the mail's switch has.

    There is no address in the answer and that is not an omission: a push has no
    address, it has a handset. What the caller needs from a person is only which
    language to compose the one line in.

    An empty dictionary is a real answer, not an error. Nothing here raises — it is
    called from a job with nobody to catch anything, the same contract as its three
    neighbours.
    """
    if not user_ids:
        return {}
    rows = (
        (
            await session.execute(
                text(
                    'SELECT u.id, u."preferredLanguage" AS language '
                    'FROM "user" u '
                    "WHERE u.notices_by_push AND u.id = ANY(:ids)"
                ),
                {"ids": user_ids},
            )
        )
        .mappings()
        .all()
    )
    return {r["id"]: resolve(r["language"], where="push_locales") for r in rows}


async def language_of_address(session: AsyncSession, email: str | None) -> Locale | None:
    """The language of the ACCOUNT that owns this address, or `None` if there is none.

    The fifth shape in this module, for the one question the back office has: a mail goes
    to an ADDRESS (a support ticket's author, an address being invited) and the panel
    needs to know which language to write it in. It is here and not in the panel for the
    reason `push_locales` gives: it names `"user"."preferredLanguage"`, and the list of
    Python that may name that column is written down and may only shrink
    (`test_account_language_web.py`).

    `None` is an answer and not an error: an address with no account (somebody invited
    before they have signed up) has no stated preference, and the caller decides what that
    means — the invitation falls back to the language of the waiting-list row, or to
    Spanish. A value we do not serve folds to Spanish through `resolve`, with its line at
    ERROR, like every other reader here. Nothing here raises.
    """
    if not email:
        return None
    row = (
        (
            await session.execute(
                text(
                    'SELECT u."preferredLanguage" AS language FROM "user" u '
                    "WHERE lower(u.email) = lower(:email) LIMIT 1"
                ),
                {"email": email.strip()},
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None or row["language"] is None:
        return None
    return resolve(row["language"], where="language_of_address")
