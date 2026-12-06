# SPDX-License-Identifier: AGPL-3.0-or-later
"""Warn before a certificate expires — and especially before it expires on a job.

Runs daily. For each tenant it looks for documents expiring inside the horizon
and writes an in-app notification, so the warning is waiting on the panel rather
than depending on somebody opening the documents page.

TWO THINGS THAT ARE EASY TO GET WRONG HERE:

1. RLS. `documents` is FORCE ROW LEVEL SECURITY, so even the owner role this
   worker connects as sees ZERO rows unless the tenant context is set. A job
   that forgets it does not crash — it quietly reports nothing to do, which is
   the worst possible failure for a warning system. Hence the explicit
   set_config per tenant, and the count logged per tenant so an empty run is
   visible rather than silent.

   **And the context is not enough on a laptop**, which is where this job is run
   by hand: a SUPERUSER bypasses row-level security whatever `FORCE` says, so the
   two `SELECT`s used to answer the whole table once per tenant and the job wrote
   every studio's certificate onto every other studio's panel — 19 copies of one
   `dev-tenant` document, measured on 2026-09-12. Both now carry an explicit
   `tenant_id = :tenant`, the same belt the black-box doors of 0113 needed for the
   same reason. It is a belt over the policy, never a replacement for it.

2. Noise. A daily job that inserts a row per run buries the real warning within
   a week. Notifications are keyed by (document, stage), so a re-run updates
   nothing: the operator sees one row per certificate per stage, not thirty.

The message is what makes it worth reading: an expiry on its own is abstract,
"no cubre el rodaje del 14 de agosto" is a decision.

Email goes out for the stages that need acting on, and **only for notifications
this run actually created**. The insert is `ON CONFLICT DO NOTHING`, so a run
that changes nothing must send nothing — otherwise a daily job mails the same
warning every morning until the certificate is renewed, and the operator learns
to filter the sender. The in-app notice remains the source of truth; a failed
send is logged and changes nothing else.
"""

import os
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.language import DEFAULT_LOCALE, Locale, mail_locale
from aerset_domain.mail import Message, build_mailer
from aerset_domain.mail_template import (
    bullet_list,
    button,
    callout,
    data_rows,
    note,
    paragraph,
    shell,
)
from aerset_domain.messages import mail_messages
from aerset_domain.recipients import tenant_recipients
from aerset_domain.webhook_outbox import endpoint_ids, enqueue
from aerset_domain.webhooks import EVENT_EXPIRATION_UPCOMING
from aerset_worker.settings import get_settings
from aerset_worker.tenants import studios_to_walk

log = structlog.get_logger(__name__)

#: Where the mail's button points, if there is one.
#:
#: The worker has no public URL in its configuration yet —adding one touches
#: `.env.example` and both overlays, which are outside this issue— so it is read
#: from the environment and, **if it is not there, the mail goes out with no
#: button**. That is deliberate: a button leading to `localhost` from production
#: is worse than no button, and the mail still says on which screen it is fixed.
STUDIO_URL = os.environ.get("STUDIO_URL", "").strip()

# Escalating stages rather than one shout the day before. The stage is part of
# the dedupe key, so each threshold notifies exactly once.
STAGES = [(30, "INFO"), (7, "WARN"), (1, "WARN"), (0, "CRITICAL")]
HORIZON_DAYS = 30


@dataclass(frozen=True)
class ExpiryNotice:
    """A freshly created notice, with what the mail needs in order to be written.

    The anonymous tuple that used to be here only carried `(tenant, título,
    cuerpo)`, and with that the subject could say no more than the document's
    title. The date and the severity travel now because the mail needs them, not
    the database.
    """

    tenant_id: str
    title: str
    body: str
    expires_on: date
    days_left: int
    severity: str
    #: First already-booked shoot this document will NOT cover, if there is one.
    #: It is what turns an abstract expiry into a decision.
    clash: date | None


async def _hook_endpoints(session: AsyncSession, tenant_id: str) -> list[uuid.UUID]:
    """A webhook failure never costs the studio its in-app warning."""
    try:
        async with session.begin_nested():
            return await endpoint_ids(session, tenant_id, EVENT_EXPIRATION_UPCOMING)
    except Exception:
        log.warning("webhook_lookup_failed", exc_info=True)
        return []


async def _emit_upcoming(
    session: AsyncSession,
    tenant_id: str,
    hooks: list[uuid.UUID],
    doc_id: uuid.UUID,
    title: str,
    expires_on: date,
    days_left: int,
    threshold: int,
) -> None:
    """`expiration.upcoming`, once per document per stage.

    The event id is DERIVED from the document and the stage, and `(endpoint_id, event_id)` is
    unique: a re-run of this job (or the next day's) writes nothing a second time, exactly like
    the notification's `dedupe_key`.
    """
    event_id = uuid.uuid5(uuid.NAMESPACE_URL, f"aerset:expiration:{doc_id}:{threshold}")
    data = {
        "document": {
            "id": str(doc_id),
            "title": title,
            "expires_on": expires_on.isoformat(),
            "days_left": days_left,
            "stage_days": threshold,
        }
    }
    try:
        async with session.begin_nested():
            await enqueue(session, tenant_id, hooks, EVENT_EXPIRATION_UPCOMING, data, event_id)
    except Exception:
        log.warning("webhook_emit_failed", event_type=EVENT_EXPIRATION_UPCOMING, exc_info=True)


def fmt_date(value: object) -> str:
    """Date in Spanish, and it never raises.

    A missing or odd datum has to give an ugly mail, not an exception inside the
    job: the in-app notice is already written and the mail is the second channel.
    """
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value) if value is not None else "—"


def expiry_sentence(
    *,
    expires_on: object,
    days_left: int,
    clash: date | None,
    locale: Locale = DEFAULT_LOCALE,
) -> str:
    """What is happening to this document, in one sentence, in one language.

    **This is the only sentence in the product that is both a mail and a database
    row**, and that is why it is a function and not a literal. The job writes it
    into `notifications` at the default locale —the studio's panel is served in
    Spanish— and `build_document_expiry_email` writes it again, from the same
    facts, in the language of whoever is being written to (issue #226).

    Before the catalogue existed the mail simply carried `ExpiryNotice.body`, i.e.
    the Spanish string already stored in the database. An English mail around that
    string would have been a mail in two languages, and nothing would have said
    so — the notice's sentence is the one that carries the date and the clash,
    which is the half worth reading.

    Two texts, one wording: `test_message_catalogue.py` pins that the Spanish this
    produces is byte for byte what the job stores.

    It cannot raise. `fmt_date` answers «—» for a missing date, and the caller is
    a nightly job with nobody to catch anything.
    """
    t = mail_messages(locale).expiry
    if clash:
        return t.notice_clash.format(expires=fmt_date(expires_on), clash=fmt_date(clash))
    if days_left < 0:
        return t.notice_expired.format(expires=fmt_date(expires_on))
    shape = t.notice_soon_one if days_left == 1 else t.notice_soon_many
    return shape.format(expires=fmt_date(expires_on), days=days_left)


def _stage_for(days_left: int) -> tuple[int, str] | None:
    """The tightest stage this document has already crossed."""
    for threshold, severity in sorted(STAGES):
        if days_left <= threshold:
            return threshold, severity
    return None


async def check_document_expiry(session_factory: async_sessionmaker[AsyncSession]) -> None:
    today = date.today()
    created = 0

    async with session_factory() as session:
        # Only the studios somebody is INSIDE. A studio with no member has no
        # reader for anything this job writes, and the measurement that made this a
        # `WHERE` —7.658 of 8.535 local studios— is in `aerset_worker.tenants`
        # together with the reason it is correct rather than an optimisation.
        walk = await studios_to_walk(session)
        tenants = walk.studios

        fresh: list[ExpiryNotice] = []
        for tenant_id in tenants:
            # Without this the queries below return nothing and the job would
            # report "all clear" for every tenant on the platform.
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id}
            )

            # `AND tenant_id = :tenant` is a BELT over the policy, not a second
            # implementation of it, and it is the shape the black-box doors of 0113
            # already had to take for the same reason: a superuser bypasses row-level
            # security no matter what `FORCE` says, so on a laptop these two queries
            # used to answer the WHOLE table once per tenant — and the job then wrote
            # every studio's certificate onto every other studio's panel, with no
            # error anywhere. In the cluster the role is `NOSUPERUSER NOBYPASSRLS`
            # and the policy alone is enough; the filter costs an index lookup and
            # makes the local database tell the truth.
            rows = (
                await session.execute(
                    text(
                        """
                        SELECT id, title, expires_on
                        FROM documents
                        WHERE tenant_id = :tenant
                          AND expires_on IS NOT NULL
                          AND expires_on <= :horizon
                        ORDER BY expires_on
                        """
                    ),
                    {"tenant": tenant_id, "horizon": today + timedelta(days=HORIZON_DAYS)},
                )
            ).all()

            shoots = (
                (
                    await session.execute(
                        text(
                            "SELECT scheduled_date FROM shoots "
                            "WHERE tenant_id = :tenant AND scheduled_date >= :today "
                            "ORDER BY scheduled_date"
                        ),
                        {"tenant": tenant_id, "today": today},
                    )
                )
                .scalars()
                .all()
            )

            # The signed webhooks (#294): the studio's endpoints that subscribe to
            # `expiration.upcoming`, looked up once per studio. The edition is not asked
            # here (the worker image has none); see `aerset_domain.webhook_outbox`.
            hooks = await _hook_endpoints(session, tenant_id) if rows else []

            for doc_id, title, expires_on in rows:
                days_left = (expires_on - today).days
                stage = _stage_for(days_left)
                if stage is None:
                    continue
                threshold, severity = stage

                # The first booked shoot this document will not cover.
                clash = next((s for s in shoots if s > expires_on), None)
                # Dates in Spanish and not in ISO: this text is read as it is on
                # the panel and now inside the mail too, and `2026-08-15` in the
                # middle of a sentence is a datum, not a date. The text is not
                # part of the dedupe key, so changing it does not duplicate a
                # single notice.
                #
                # **The wording lives in the catalogue since #226**, and this call
                # is deliberately at the DEFAULT locale: what goes into the row is
                # what the studio's panel paints, and the panel is Spanish. The
                # mail writes the same sentence again in the reader's language,
                # from these same facts — see `expiry_sentence`.
                body = expiry_sentence(expires_on=expires_on, days_left=days_left, clash=clash)
                if clash:
                    severity = "CRITICAL"

                # RETURNING tells us whether this run created the row or hit the
                # conflict. Only a genuinely new notification earns an email.
                inserted = await session.execute(
                    text(
                        """
                        INSERT INTO notifications
                            (tenant_id, kind, severity, title, body, href, dedupe_key)
                        VALUES
                            (:tenant, 'DOCUMENT_EXPIRY', :severity, :title, :body,
                             '/studio/documentos', :key)
                        ON CONFLICT (tenant_id, dedupe_key) DO NOTHING
                        RETURNING id
                        """
                    ),
                    {
                        "tenant": tenant_id,
                        "severity": severity,
                        "title": title,
                        "body": body,
                        # Stage is part of the key: one notification per
                        # threshold crossed, not one per run.
                        "key": f"doc:{doc_id}:{threshold}",
                    },
                )
                created += 1
                is_new = inserted.first() is not None
                if hooks:
                    await _emit_upcoming(
                        session, tenant_id, hooks, doc_id, title, expires_on, days_left, threshold
                    )
                if is_new and severity in ("WARN", "CRITICAL"):
                    # INFO is 30 days out: worth a line on the panel, not worth
                    # an email. Mail is reserved for what needs doing now.
                    fresh.append(
                        ExpiryNotice(
                            tenant_id=tenant_id,
                            title=title,
                            body=body,
                            expires_on=expires_on,
                            days_left=days_left,
                            severity=severity,
                            clash=clash,
                        )
                    )

        await session.commit()

        # After the commit, never before: an email promising something the
        # database then failed to record is worse than no email.
        await _mail(session, fresh)

    # Logged per run so an empty result is visible: silence from a warning job
    # is indistinguishable from an outage otherwise.
    # `skipped_without_members`: see `aerset_worker.tenants`. A number equal to
    # every studio on the platform, with `tenants` at zero, is what a `FORCE` on
    # `member` would look like — and it is the only way that failure shows.
    log.info(
        "document_expiry_checked",
        tenants=len(tenants),
        skipped_without_members=walk.skipped_without_members,
        notifications=created,
    )


def _plazo(days_left: int, locale: Locale = DEFAULT_LOCALE) -> str:
    """How much is left, said the way a person would say it."""
    t = mail_messages(locale).expiry
    if days_left < 0:
        days = -days_left
        shape = t.term_overdue_one if days == 1 else t.term_overdue_many
        return shape.format(days=days)
    if days_left == 0:
        return t.term_today
    shape = t.term_left_one if days_left == 1 else t.term_left_many
    return shape.format(days=days_left)


def _subject(notices: list[ExpiryNotice], locale: Locale = DEFAULT_LOCALE) -> str:
    """The subject, which has to say which product and which document it is about.

    It used to be `subject=title`, and `title` is the document's title: what
    arrived in the inbox was «Seguro RC» on its own, saying neither where it came
    from nor what was happening to it. A subject like that gets archived without
    being opened — and with HTML inside it shows more, not less, because the mail
    weighs and looks like advertising.

    **The document's title is NOT translated and never can be**: it is what its
    owner called it when they uploaded it.
    """
    t = mail_messages(locale).expiry
    if len(notices) > 1:
        return t.subject_many.format(count=len(notices))
    n = notices[0]
    verb = t.subject_verb_expired if n.days_left < 0 else t.subject_verb_expires
    return t.subject_one.format(verb=verb, title=n.title, date=fmt_date(n.expires_on))


def build_document_expiry_email(
    *,
    to: str,
    notices: list[ExpiryNotice],
    studio_url: str = "",
    locale: Locale = DEFAULT_LOCALE,
) -> Message:
    """A tenant's expiry mail, with ALL of this run's notices.

    ## One per tenant, not one per document

    A mail used to go out per notice and per recipient: an operator who uploads
    five certificates on the same day gets five mails identical but for the
    title, and what they learn from that is to filter the sender. Grouped, the
    mail says how many there are and lists them.

    ## The plain text is written as a message, not as a summary of the HTML

    It is what a text client, a screen reader and the spam filter read, and an
    HTML-only mail scores worse with all three.

    Nothing here may raise: the data comes from the database and a missing date
    has to give an ugly mail, never an exception inside `_mail`.

    ## The notice's own sentence is REBUILT and not carried across (issue #226)

    Every `n.body` in this function used to come straight from the database row,
    which is Spanish by construction. `expiry_sentence` composes it again from the
    facts the notice already carries, so an English reader gets an English mail
    all the way down instead of an English frame around a Spanish sentence. **The
    document's TITLE is not touched**: it is what its owner typed.
    """
    written_in = mail_locale(locale)
    copy = mail_messages(written_in)
    t = copy.expiry

    critical = [n for n in notices if n.severity == "CRITICAL"]
    severity = "CRITICAL" if critical else "WARN"
    plural = len(notices) > 1
    link = f"{studio_url.rstrip('/')}/studio/documentos" if studio_url else ""

    def said(n: ExpiryNotice) -> str:
        return expiry_sentence(
            expires_on=n.expires_on, days_left=n.days_left, clash=n.clash, locale=written_in
        )

    # --- Plain text ----------------------------------------------------------
    # The notice's sentence already says the date and, if there is one, the shoot
    # left uncovered: it is the SAME wording the operator sees on the panel, and
    # saying it here in other words would be two wordings of one notice.
    lines = [t.plain_line.format(title=n.title, body=said(n)) for n in notices]
    apertura = t.plain_opening_many.format(count=len(notices)) if plural else t.plain_opening_one
    verbo = t.renew_many if plural else t.renew_one
    cierre = (
        t.plain_closing_link.format(verb=verbo, link=link)
        if link
        else t.plain_closing_no_link.format(verb=verbo)
    )
    body = (
        f"{apertura}\n\n"
        + "\n".join(lines)
        + "\n\n"
        + cierre
        + "\n"
        + t.plain_panel_note
        + copy.shell.plain_signature
    )

    # --- HTML ----------------------------------------------------------------
    # Every datum appears ONCE. The callout and the list said the same thing in
    # the first version, and a mail that repeats itself reads as filler.
    blocks: list[str] = []
    choques = [n for n in notices if n.clash]
    if plural:
        if critical:
            blocks.append(
                callout(
                    severity="CRITICAL",
                    title=t.callout_uncovered_title if choques else t.callout_overdue_title,
                    text=(
                        (
                            t.callout_uncovered_one
                            if len(choques) == 1
                            else t.callout_uncovered_many.format(count=len(choques))
                        )
                        if choques
                        else t.callout_some_expired
                    ),
                )
            )
        blocks.append(paragraph(t.html_paragraph_many.format(count=len(notices))))
        blocks.append(
            bullet_list([t.html_bullet.format(title=n.title, body=said(n)) for n in notices])
        )
    else:
        # With a single document the dates go in the rows and the sentence above
        # says what to do. The clash with an already-booked shoot is the only
        # thing that turns an abstract expiry into a decision, and that is why it
        # is highlighted; the rest does not need a red sign.
        n = notices[0]
        if n.clash:
            blocks.append(
                callout(
                    severity="CRITICAL",
                    title=t.callout_single_clash_title,
                    text=t.callout_single_clash_text.format(date=fmt_date(n.clash)),
                )
            )
        elif n.days_left < 0:
            blocks.append(
                callout(
                    severity="CRITICAL",
                    title=t.callout_single_expired_title,
                    text=t.callout_single_expired_text,
                )
            )
        else:
            blocks.append(paragraph(t.html_paragraph_one))
        blocks.append(
            data_rows(
                [
                    (t.row_document, n.title),
                    (t.row_expires_on, fmt_date(n.expires_on)),
                    (t.row_term, _plazo(n.days_left, written_in)),
                ]
            )
        )
    if link:
        blocks.append(button(href=link, label=t.button))
    else:
        # The same sentence as the plain text's closing, without its newline: one
        # wording, two shapes.
        blocks.append(paragraph(t.plain_closing_no_link.format(verb=verbo).strip()))
    blocks.append(note(t.note))

    subject = _subject(notices, written_in)
    html = shell(
        preheader=subject.removeprefix("Aerset · "),
        kicker=f"02 · {t.kicker} · {severity.lower()}",
        title=t.title_many if plural else t.title_one,
        content="".join(blocks),
        locale=written_in,
    )
    return Message(to=to, subject=subject, body=body, html=html)


async def _mail(session: AsyncSession, fresh: list[ExpiryNotice]) -> None:
    """Email the notices this run created. Nothing here may raise.

    The recipients are the tenant's owner and admins — their account addresses,
    not `tenant_settings.contact_email`, which is the public portfolio contact
    and is frequently an agency inbox. A licence expiry belongs with someone who
    can renew it.
    """
    if not fresh:
        return
    settings = get_settings()
    mailer = build_mailer(
        settings.mail_backend,
        region=settings.mail_region,
        sender=settings.mail_sender,
        configuration_set=settings.mail_configuration_set,
    )
    # Grouped by tenant: one mail with everything that expired in this run, not
    # one per certificate. See `build_document_expiry_email`.
    by_tenant: dict[str, list[ExpiryNotice]] = {}
    for notice in fresh:
        by_tenant.setdefault(notice.tenant_id, []).append(notice)

    sent = 0
    for tenant_id, notices in by_tenant.items():
        try:
            addresses = await tenant_recipients(session, tenant_id)
        except Exception as exc:
            log.error("recipients_lookup_failed", tenant=tenant_id, error=str(exc)[:200])
            continue
        # Each address in ITS language (#226): the preference is the person's
        # and not the studio's, so it cannot be resolved once per tenant.
        for address, locale in addresses:
            # Building the message cannot bring the job down either: the data
            # comes from the database and there is nobody here to catch an
            # exception.
            try:
                message = build_document_expiry_email(
                    to=address, notices=notices, studio_url=STUDIO_URL, locale=locale
                )
            except Exception as exc:
                log.error("mail_render_failed", tenant=tenant_id, error=str(exc)[:200])
                break
            if await mailer.send(message):
                sent += 1
    log.info("document_expiry_mailed", notices=len(fresh), sent=sent, backend=mailer.name)
