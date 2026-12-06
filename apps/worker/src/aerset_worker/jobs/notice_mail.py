# SPDX-License-Identifier: AGPL-3.0-or-later
"""Send the bells the studio already rings, once, by mail (issue #262).

Every five minutes it takes the notices that are **unread and not yet mailed**,
groups them BY PERSON, and sends each of them one message. It is the second
channel and never the channel: the bell is written by somebody else, is already
in the database by the time this job looks, and stays there whatever SES does.

## What travels: how many and of what, never what the notice says

Nothing of a row's `title` or `body` reaches an inbox. The three reasons are in
`messages.shapes.NoticeKindMessages`, and the one that decides is the third:
an occurrence report may carry neither its title nor its narrative (article
16(2), migration 0109), so making that the ORDINARY rule instead of a special
case is what stops the eighth kind leaking by being forgotten. The mail says
«there is one suggested spot waiting for you» and hands over a link; what it is
about is one click away, behind the session that identifies the reader.

## Grouped by PERSON and not by notice, and not by bell either

`document_expiry` and `job_alert_sweep` both send one mail per run per person
rather than one per subject, for the reason they both write down: five identical
messages teach somebody to filter the sender. This one goes one step further,
because a person can be on two bells at once — their own (`user_notifications`)
and their studio's (`notifications`, where they are owner or admin) — and two
mails about the same bell icon would be the same mistake with two tables behind
it. So the lines are collected per recipient and sent together.

## THE MARK, and why the order is send → mark → commit and not the reverse

`user_notifications.mailed_at` (migration 0117) is the whole of the idempotency:
NULL means «this bell has not left by mail». The unique `(user_id, dedupe_key)`
of 0099 already stops a second ROW for one subject; this stops a second MESSAGE
for one row.

The three orders were weighed and the middle one is wrong in a way that is worth
writing down. **Mark, commit, then send** never repeats and can lose a message
outright — and worse, it leaves a column claiming a mail that was never handed
off, which is a lie in the one place this job asks to be believed. **Send, then
mark and commit at the end of the whole run** repeats everything on a crash.
What is done is **per person: send, and only if SES accepted it, mark and commit
right there**. A failed send leaves the rows NULL and the next pass tries again;
a crash between the hand-off and the commit repeats ONE person's mail, once.
That is at-least-once with a window of one message, and it is the side to fail
on: a duplicate is read and deleted, a permit notice that never arrived is not.

## The horizon, and the backlog that would have gone out on the first run

`mailed_at` is NULL on every row written before 0117, so «unread and unmailed»
on the day this ships is **months of bells**. `NOTICE_MAIL_HORIZON_DAYS` is what
stops that: a notice older than a week is never mailed and its column stays NULL
for ever. It is not marked instead — writing a timestamp for a message nobody
sent would be the same lie as above — it simply falls outside the query. The
horizon also bounds what a repeated run can cost, which is the second reason to
keep it once the backlog is gone.

## RLS, and here it bites on a READ of a table with NO platform door

`user_notifications` is `FORCE` and its ONLY read policy is the author's
(`user_id = app_current_user()`); 0099 refused it a platform reader on purpose
and that refusal stands — «no haberla es una fuga menos». So this job cannot
scan the table: it walks the PEOPLE, setting `app.user_id` for each, exactly as
`document_expiry` walks the tenants setting `app.tenant_id`. As the owner under
`FORCE` that policy then matches, and the same context is what lets the `UPDATE`
of `mailed_at` through (`user_notifications_marcar`, 0099).

**It is invisible on a laptop**: the local owner is a superuser and ignores RLS
entirely, so a bare `SELECT` works here and returns zero rows in staging and in
production, with no error. `test_notice_mail.py` measures it from both sides
with the ordinary-owner probe.

The cost is one indexed query per person with the mail switch on — the index of
0099 is `(user_id, read_at)`, which is exactly this question. At the size this
product has today that is nothing, and the ceiling is written down rather than
discovered: the day there are thousands of accounts, what has to change is this
walk, and the change is a platform reader in a migration, not a bigger number.

## The STUDIO half turns on with its column, and 0117 added it

`notifications` (0013) had no `mailed_at`, so for the length of wave 67b its bells
could be sent and could not be recorded as sent — the one thing a mail job may not
do. The half was written gated on the column existing, reporting
`studio_blocked` at ERROR meanwhile, and the consolidation of the same day put
the column in the 0117 (`_STUDIO_COLUMN_DDL` is what it had to contain). The
gate stays: a cluster that has not run the 0117 yet still sends the personal
half and says why the studio half waits, instead of failing.

That table needs no platform door either: its `tenant_isolation` policy is `FOR
ALL`, so with `app.tenant_id` set the owner can already read and write it — the
same cable `document_expiry` has used since 0013.

## Four kinds are excluded and it is not an oversight

`DOCUMENT_EXPIRY`, `TRIAL_ENDING`, `PAYMENT_FAILED` and `JOB_ALERT` write their
own mail, with copy about what they are about. `aerset_domain.notices` holds
that list and `test_notice_mail.py` fails when a twelfth kind belongs to neither
set — an undecided kind is a kind that silently gets no mail, or two.
"""

from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass, field

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.language import DEFAULT_LOCALE, Locale, mail_locale
from aerset_domain.mail import Message, build_mailer
from aerset_domain.mail_template import bullet_list, button, note, paragraph, shell
from aerset_domain.messages import mail_messages
from aerset_domain.messages.shapes import NoticeMailMessages
from aerset_domain.notices import (
    MAILED_KINDS,
    NOTICE_UNSUBSCRIBE,
    kind_messages,
    sign_notice_unsubscribe,
)
from aerset_domain.public_links import localized_path
from aerset_domain.recipients import Recipient, notice_recipients, tenant_recipients
from aerset_worker.settings import Settings, get_settings
from aerset_worker.tenants import studios_to_walk

log = structlog.get_logger(__name__)

#: How often the sweep runs, in seconds. **Five minutes**, and the number is
#: about what a bell IS rather than about load: an import that finished or an
#: archive that is ready is something somebody is waiting for, and an hour of
#: delay would make the mail useless for exactly the two classes the issue names
#: first. Shorter buys nothing — nothing in this product writes bells faster
#: than a person reads them — and it would cost one query per person per pass.
NOTICE_MAIL_INTERVAL_S = 300

#: How old a bell may be and still leave by mail. Seven days: see the module
#: header. It is deliberately measured against `created_at` and not against the
#: last successful run, so a worker that was down for a week does not empty a
#: month of backlog into somebody's inbox when it comes back.
NOTICE_MAIL_HORIZON_DAYS = 7

#: Where the mail's buttons point. Read from the environment and, if it is not
#: there, the mail goes out with no button — the rule `document_expiry` and
#: `job_alert_sweep` already live by, and the same variable.
STUDIO_URL = os.environ.get("STUDIO_URL", "").strip()

#: Where the unsubscribe link lands. **The PUBLIC site and not the studio**: the
#: whole point of that link is that it works without a session, so it cannot be
#: composed against an address the middleware puts behind one.
PUBLIC_SITE_URL = os.environ.get("PUBLIC_SITE_URL", "").strip()

#: What a migration has to add before the studio half can run. Written here, in
#: the code that is blocked on it, rather than in a comment somewhere else: this
#: is the shape 65a left `ATTACHMENTS_SCHEMA` in for 0116 to copy.
_STUDIO_COLUMN_DDL = (
    "ALTER TABLE notifications ADD COLUMN mailed_at timestamptz; "
    "REVOKE UPDATE ON notifications FROM aerset_app; "
    "GRANT UPDATE (read_at) ON notifications TO aerset_app"
)

#: The kinds this sweep mails, as a SQL list. Composed from the domain so the
#: query and the copy cannot name different sets.
_KIND_LIST = ", ".join(f"'{kind}'" for kind in MAILED_KINDS)

#: The person's own bells. Runs with `app.user_id` set to that person, which is
#: what makes the author policy of 0099 match for the owner role under `FORCE`.
_PERSON_NOTICES = f"""
SELECT id, kind
FROM user_notifications
WHERE user_id = :user_id
  AND read_at IS NULL
  AND mailed_at IS NULL
  AND kind IN ({_KIND_LIST})
  AND created_at >= now() - make_interval(days => :horizon)
ORDER BY created_at
"""

#: The studio's bells. Runs with `app.tenant_id` set, the cable of 0013.
#:
#: **`tenant_id` is in the `WHERE` as well, and that is not belt-and-braces: it
#: is the house rule, and this file learned it the hard way.** The code filters
#: and the RLS is the backstop, never the excuse — and here the excuse would have
#: been expensive in the direction nobody looks: the LOCAL owner is a superuser
#: and ignores RLS entirely, so without this line the query returned EVERY
#: tenant's rows on every turn of the loop, one studio's bells landing in another
#: studio's owner's mail. It is the mirror of the trap this repository has
#: written down thirteen times — there the owner sees nothing, here it sees
#: everything — and it was caught by a test asserting a COUNT and not a shape.
_STUDIO_NOTICES = f"""
SELECT id, kind
FROM notifications
WHERE tenant_id = :tenant
  AND read_at IS NULL
  AND mailed_at IS NULL
  AND kind IN ({_KIND_LIST})
  AND created_at >= now() - make_interval(days => :horizon)
ORDER BY created_at
"""


@dataclass
class Batch:
    """Everything one person is about to be told, and what to mark afterwards."""

    recipient: Recipient
    #: kind -> how many of that class are new for this person.
    counts: Counter[str] = field(default_factory=Counter)
    #: Rows of `user_notifications` this person's mail covers.
    own: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(self.counts.values())


def notice_lines(counts: Counter[str], *, locale: Locale = DEFAULT_LOCALE) -> list[str]:
    """One sentence per class, singular or plural, in the reader's language.

    Ordered as `MAILED_KINDS` is ordered and not by count: the order of a list
    somebody reads every week should not move with the week. A class with no
    copy is skipped rather than printed raw — the failure `test_notice_kinds_are_named`
    exists to stop on the screen, applied to the one surface that leaves the
    product. It cannot raise.
    """
    copy = mail_messages(locale)
    lines: list[str] = []
    for kind in MAILED_KINDS:
        how_many = counts.get(kind, 0)
        if how_many <= 0:
            continue
        words = kind_messages(kind, copy)
        if words is None:  # pragma: no cover - MAILED_KINDS and the catalogue are crossed
            continue
        lines.append(words.one if how_many == 1 else words.many.format(count=how_many))
    return lines


def build_notice_email(
    *,
    to: str,
    counts: Counter[str],
    studio_url: str = "",
    unsubscribe_url: str = "",
    locale: Locale = DEFAULT_LOCALE,
) -> Message:
    """One person's mail, with every class that is new for them this run.

    Nothing here may raise: the bells are already written by the time this is
    reached, and a template that blew up would cost the second channel for
    everybody in the same pass.

    **It carries no `List-Unsubscribe` header**, and that is the same line
    `test_mail_builders.py` draws for the other nine: that header is for mail to
    somebody who is not a customer and did not ask for anything. This goes to a
    person with an account, about things they can already see inside the product,
    and its unsubscribe is a link in the body plus a switch in their account.
    """
    written_in = mail_locale(locale)
    copy = mail_messages(written_in)
    t = copy.notice_mail
    total = sum(counts.values())
    plural = total > 1
    link = f"{studio_url.rstrip('/')}/studio/notificaciones" if studio_url else ""
    lines = notice_lines(counts, locale=written_in)

    # --- Plain text ----------------------------------------------------------
    opening = t.plain_opening_many.format(count=total) if plural else t.plain_opening_one
    closing = t.plain_closing_link.format(link=link) if link else t.plain_closing_no_link
    goodbye = (
        t.plain_unsubscribe.format(link=unsubscribe_url)
        if unsubscribe_url
        else t.plain_unsubscribe_no_link
    )
    body = (
        f"{opening}\n\n"
        + "\n".join(t.plain_line.format(body=line) for line in lines)
        + "\n\n"
        + closing
        + "\n"
        + t.plain_panel_note
        + goodbye
        + copy.shell.plain_signature
    )

    # --- HTML ----------------------------------------------------------------
    blocks: list[str] = [
        paragraph(t.html_paragraph_many.format(count=total) if plural else t.html_paragraph_one),
        bullet_list([t.html_bullet.format(body=line) for line in lines]),
    ]
    if link:
        blocks.append(button(href=link, label=t.button))
    small_print = (
        t.unsubscribe_note.format(link=unsubscribe_url)
        if unsubscribe_url
        else t.unsubscribe_note_no_link
    )
    blocks.append(note(f"{t.note} {small_print}"))

    subject = _subject(counts, t)
    html = shell(
        preheader=subject.removeprefix("Aerset · "),
        kicker=f"10 · {t.kicker}",
        title=t.title_many if plural else t.title_one,
        content="".join(blocks),
        locale=written_in,
    )
    return Message(to=to, subject=subject, body=body, html=html)


def _subject(counts: Counter[str], t: NoticeMailMessages) -> str:
    """The subject line: that class's own sentence, or how many there are.

    ONE notice of ONE class earns its own subject — «Un archivo del libro de
    vuelo está listo» says what happened, and that is what makes a subject worth
    opening. Anything else has no honest single sentence, so the count is the
    subject: two classes cannot be summarised without inventing a relation
    between them, and «un archivo está listo» over three of them is a lie the
    reader only finds out about after opening.
    """
    total = sum(counts.values())
    field_name = MAILED_KINDS.get(next(iter(counts))) if len(counts) == 1 else None
    if total != 1 or field_name is None:
        return t.subject_many.format(count=total)
    return getattr(t.kinds, field_name).subject


def unsubscribe_link(user_id: str, *, secret: str, locale: Locale = DEFAULT_LOCALE) -> str:
    """The signed address that turns this person's notice mail off, or `''`.

    Empty whenever it cannot be composed — no secret, no public address — and
    the mail then names the account screen instead. A button that leads nowhere
    is worse than no button (`document_expiry.STUDIO_URL`, same rule).
    """
    token = sign_notice_unsubscribe(user_id, secret=secret)
    if not token or not PUBLIC_SITE_URL:
        return ""
    path = localized_path(mail_locale(locale), NOTICE_UNSUBSCRIBE)
    return f"{PUBLIC_SITE_URL.rstrip('/')}{path}?t={token}"


async def _set_user(session: AsyncSession, user_id: str) -> None:
    await session.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id})


async def _set_tenant(session: AsyncSession, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def studio_column_exists(session: AsyncSession) -> bool:
    """Whether `notifications.mailed_at` is there yet. See the module header."""
    return bool(
        (
            await session.execute(
                text(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'notifications' "
                    "AND column_name = 'mailed_at'"
                )
            )
        ).first()
    )


async def mail_notices(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    """Group the fresh bells by person, send one mail each, mark what left.

    Returns the counts that explain the run, the way the other sweeps do. A run
    with nothing new sends nothing and says so — silence from a mail job is
    indistinguishable from an outage otherwise.
    """
    settings = get_settings()
    batches: dict[str, Batch] = {}
    # tenant -> the rows of `notifications` whose mail this run composed.
    studio_rows: dict[str, list[str]] = {}
    studio_ready = False
    #: -1 and not 0: this pass is the only one of the six whose studio half can be
    #: skipped entirely (no recipients at all, or `notifications.mailed_at` not
    #: deployed yet), and a 0 there would be indistinguishable from «every studio
    #: has somebody inside». A run that never asked says so.
    skipped = -1

    async with session_factory() as session:
        wanted = await notice_recipients(session)
        if wanted:
            await _collect_own(session, wanted, batches)
        studio_ready = await studio_column_exists(session)
        if studio_ready and wanted:
            skipped = await _collect_studio(session, wanted, batches, studio_rows)
        else:
            _say_the_studio_half_is_dark(studio_ready)

        sent = await _mail(session, batches, settings)
        if studio_ready and sent:
            await _mark_studio(session, studio_rows)

    log.info(
        "notice_mail_swept",
        people=len(batches),
        notices=sum(b.total for b in batches.values()),
        mailed=sent,
        skipped_without_members=skipped,
    )
    return {
        "people": len(batches),
        "notices": sum(b.total for b in batches.values()),
        "mailed": sent,
        # Of the six per-tenant passes this is the one that runs every five minutes,
        # so this is where the saving is largest and where a `member` gaining `FORCE`
        # would show first. `-1` means the studio half did not run at all.
        "skipped_without_members": skipped,
        "studio_blocked": 0 if studio_ready else 1,
    }


def _say_the_studio_half_is_dark(studio_ready: bool) -> None:
    """One ERROR line per run while the column is missing, and none after.

    ERROR and not WARNING: half of what issue #262 asks for is not being sent,
    and the only way anybody finds out is by reading this. It stops on its own
    the day the column exists, so it cannot become noise nobody reads.
    """
    if studio_ready:
        return
    log.error(
        "notice_mail_studio_half_blocked",
        reason="notifications.mailed_at does not exist; studio bells cannot be marked as sent",
        ddl=_STUDIO_COLUMN_DDL,
    )


async def _collect_own(
    session: AsyncSession, wanted: dict[str, Recipient], batches: dict[str, Batch]
) -> None:
    """One indexed query per person, under that person's own RLS context."""
    for user_id, recipient in wanted.items():
        try:
            await _set_user(session, user_id)
            rows = (
                (
                    await session.execute(
                        text(_PERSON_NOTICES),
                        {"user_id": user_id, "horizon": NOTICE_MAIL_HORIZON_DAYS},
                    )
                )
                .mappings()
                .all()
            )
        except Exception as exc:
            log.error("notice_mail_person_read_failed", user=user_id, error=str(exc)[:200])
            continue
        if not rows:
            continue
        batch = batches.setdefault(user_id, Batch(recipient=recipient))
        for row in rows:
            batch.counts[row["kind"]] += 1
            batch.own.append(str(row["id"]))


async def _collect_studio(
    session: AsyncSession,
    wanted: dict[str, Recipient],
    batches: dict[str, Batch],
    studio_rows: dict[str, list[str]],
) -> int:
    """The studio's bells, to the people who get a studio's operational mail.

    `tenant_recipients` is the house's answer to «who» — the owner and the
    admins, with the reasoning in its own header — narrowed here by the personal
    switch, because a preference about a personal inbox is not the studio's to
    make.

    Returns how many studios it did NOT open because nobody is inside them, which
    `mail_notices` puts in the run's `detail`. See `aerset_worker.tenants`.
    """
    # Only the studios somebody is inside, and here the saving is the largest of the
    # six: this pass runs every five minutes. See `aerset_worker.tenants`.
    walk = await studios_to_walk(session)
    for tenant_id in walk.studios:
        try:
            await _set_tenant(session, tenant_id)
            rows = (
                (
                    await session.execute(
                        text(_STUDIO_NOTICES),
                        {"tenant": tenant_id, "horizon": NOTICE_MAIL_HORIZON_DAYS},
                    )
                )
                .mappings()
                .all()
            )
        except Exception as exc:
            log.error("notice_mail_studio_read_failed", tenant=tenant_id, error=str(exc)[:200])
            continue
        if not rows:
            continue
        try:
            people = await tenant_recipients(session, tenant_id)
        except Exception as exc:
            log.error("notice_mail_recipients_failed", tenant=tenant_id, error=str(exc)[:200])
            continue
        by_email = {recipient.email: user_id for user_id, recipient in wanted.items()}
        reached = 0
        # The pair is unpacked and BOTH halves are used: the address says who,
        # the language says how. `tenant_recipients` reads the same column
        # `notice_recipients` did, so the two agree by construction — and taking
        # the one that travelled with this address is what keeps that true if
        # they ever stop agreeing.
        for address, locale in people:
            user_id = by_email.get(address)
            if user_id is None:
                # In the studio and not on the mail list: the bell is still on
                # their panel, which is the channel that never fails.
                continue
            reached += 1
            batch = batches.setdefault(
                user_id, Batch(recipient=Recipient(email=address, locale=locale))
            )
            for row in rows:
                batch.counts[row["kind"]] += 1
        if reached:
            studio_rows[tenant_id] = [str(row["id"]) for row in rows]
    return walk.skipped_without_members


async def _mail(session: AsyncSession, batches: dict[str, Batch], settings: Settings) -> int:
    """One mail per person: send, and mark only what SES accepted.

    Nothing here may raise. The mark is committed right after the hand-off, per
    person, which is what makes «never retry a send SES accepted» true in the
    ordinary path — see the module header for the window that is left open and
    why it is the right one.
    """
    if not batches:
        return 0
    mailer = build_mailer(
        settings.mail_backend,
        region=settings.mail_region,
        sender=settings.mail_sender,
        configuration_set=settings.mail_configuration_set,
    )
    secret = settings.notice_link_secret
    sent = 0
    for user_id, batch in batches.items():
        try:
            message = build_notice_email(
                to=batch.recipient.email,
                counts=batch.counts,
                studio_url=STUDIO_URL,
                unsubscribe_url=unsubscribe_link(
                    user_id, secret=secret, locale=batch.recipient.locale
                ),
                locale=batch.recipient.locale,
            )
        except Exception as exc:
            log.error("notice_mail_render_failed", user=user_id, error=str(exc)[:200])
            continue
        if not await mailer.send(message):
            continue
        sent += 1
        try:
            await _mark_own(session, user_id, batch.own)
            await session.commit()
        except Exception as exc:
            await session.rollback()
            log.error("notice_mail_mark_failed", user=user_id, error=str(exc)[:200])
    log.info("notice_mail_sent", people=len(batches), sent=sent, backend=mailer.name)
    return sent


async def _mark_own(session: AsyncSession, user_id: str, ids: list[str]) -> None:
    """Stamp `mailed_at` on this person's rows, under their own context.

    The `UPDATE` policy of 0099 is the author's too, so the context has to be
    set again here: the collection pass moved on to other people, and a `SET
    LOCAL` is per transaction and not per statement.
    """
    if not ids:
        return
    await _set_user(session, user_id)
    await session.execute(
        text(
            "UPDATE user_notifications SET mailed_at = now() "
            "WHERE user_id = :u AND id = ANY(CAST(:ids AS uuid[])) AND mailed_at IS NULL"
        ),
        {"u": user_id, "ids": ids},
    )


async def _mark_studio(session: AsyncSession, studio_rows: dict[str, list[str]]) -> None:
    """Stamp the studio's rows once their mail has gone to at least one person.

    Per tenant and not per recipient: a studio's bell is the studio's, so a
    second admin whose send failed does not get it again later — the bell is
    still on their panel, which is the channel that never fails.
    """
    for tenant_id, ids in studio_rows.items():
        if not ids:
            continue
        try:
            await _set_tenant(session, tenant_id)
            await session.execute(
                text(
                    "UPDATE notifications SET mailed_at = now() "
                    "WHERE tenant_id = :t AND id = ANY(CAST(:ids AS uuid[])) "
                    "AND mailed_at IS NULL"
                ),
                {"t": tenant_id, "ids": ids},
            )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            log.error("notice_mail_studio_mark_failed", tenant=tenant_id, error=str(exc)[:200])
