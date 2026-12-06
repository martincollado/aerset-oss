# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tell a pilot about a shoot that matches their alert (issue #231, F3).

Runs daily. It crosses the active `job_alerts` against the postings that are
`published` and, for each match, writes an in-app notice on that PERSON's bell —
and, if they asked for mail too, sends one grouped email. It is the last third
of the community job board: F1 (0093) built the board, 0099 built the person's
bell and the one door the platform writes it through, 0101 built the alerts.

## Why a daily sweep and not an event on publishing (dossier §6.2)

Two reasons that point the same way. Grouping: a person with three new matching
postings gets ONE mail, not three — the rule `document_expiry` already lives by.
And latency: a synchronous send inside the publish route makes a slow SES read
as «publishing is slow», on the one action of this board that is a plan
capability somebody is paying for.

## The three traps this shares with `document_expiry`, and one of its own

1. **RLS, and it bites on a READ here.** `job_alerts` and `job_postings` are
   `FORCE` and this worker connects as the OWNER, so a bare `FROM job_alerts`
   returns ZERO with no error — the quietest possible failure for an alert
   system. Both reads go through the platform functions
   (`app_platform_job_alerts()`, `app_platform_job_postings()`), which turn
   0052's switch on. Measured from both sides in `test_job_alert_sweep.py`.

2. **Noise / idempotency.** The dedupe key is `job:<posting_id>` and the unique
   index `(user_id, dedupe_key)` of 0099 makes it one notice per (person,
   posting) EVER. So the sweep can scan every currently-published posting each
   day: the second time it sees a match, `app_platform_notify_user` returns 0
   (the index already had it) and **no second mail goes out**. Mail is sent only
   for the matches that returned 1 — a daily job that re-mailed the same offer
   teaches people to filter the sender. On the day somebody activates their
   alert this notifies them of the open offers that already match, which is the
   right first contact, not a backlog.

3. **The mail cannot bring the job down.** The bell notice is the source of
   truth and is already written by the time a mail is built; a failed send is
   logged and changes nothing else. Nothing in the mail path raises.

4. **Its own: the bell is ONE person's, so the recipient is `user_recipient`,
   not `tenant_recipients`.** The alert is the person's and reaches them whether
   or not they have an active studio — that is the whole reason 0099 exists — so
   the mail goes to their own account address, in their own language, never to a
   studio's owner and admins.

5. **An advert of your OWN studio never reaches your bell.** Not because it is
   noise —though it is— but because `/studio/bolsa/{id}` already tells a member
   of the offering studio «este anuncio es tuyo» and offers no way to apply: a
   notice leading to a screen that refuses the only action it invited is a bug
   people report as one. The exclusion is by MEMBERSHIP of the offering tenant
   (`member`, which carries no RLS), which is the same test the offer page makes,
   so the bell and the screen answer alike. It lives in
   `job_match.MATCH_PREDICATE_SQL` beside the rest of the cross rather than here,
   because the screens have to be able to say the same thing.

## IT RESPECTS `JOB_BOARD_UI`, and that is one decision with the screens

The board's screens are behind a runtime flag (issue #231, F2): F1 and F2 reach
staging whole and stay DARK in production until the gestoría answers the two
questions of the dossier's §7.1. This sweep reads the SAME `JOB_BOARD_UI` key
out of the same ConfigMap both pods mount, and with it off it does nothing.

**Half of it — the screens dark and this alive — is a dead end, and one that
leaves the product.** The bell's `href` is `/studio/bolsa/{id}`
(`job_board.job_alert_href`), which under a dark flag answers 404, so a pilot
would be told an offer exists and be unable to open it. And the mail is worse
than the bell: it goes OUT, to somebody's inbox, with a button to a board that
is not being served, and a mail already sent cannot be withdrawn. There is a
third reason and it is the one that decides: what this job does — telling
pilots that a studio is looking for one — **is showing the advert**, that is,
the very act the legal question is about. Gating the screens and mailing the
offers anyway would be answering that question with a technicality.

**Measured on the local database on 2026-08-25, before wiring any of it**: 0
rows in `job_alerts` and 0 in `job_postings`, in every environment this session
could reach. So today the sweep matches nothing whatever the flag says, and this
gate is inert — which is exactly the state in which this repository writes a
guard down rather than the state in which it argues one is unnecessary.

**What is NOT gated, on purpose: `job_board_sweep`, the retention purge.** A
deadline that nothing executes is a promise and not a policy (#155, #216), and
that is true whether or not anybody can see the screens. Retention deletes; the
flag hides. Tying the two would mean personal data kept alive by a UI switch.

## The frontier of #223 is in the copy, and the copy is in the catalogue

An alert announces an OFFER —«un estudio busca piloto»— and never a verdict about
a flight. Everything that travels is exactly what was published: the region, the
date and the link, and not a field more (dossier §6.2). The sentences live in
`messages.JobAlertMessages`, so `test_no_promises.py` reads them and
`test_message_catalogue.py` pins that the Spanish stored on the bell is byte for
byte what this composes.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.job_board import job_alert_dedupe_key, job_alert_href
from aerset_domain.job_match import MATCH_PREDICATE_SQL
from aerset_domain.language import DEFAULT_LOCALE, Locale, mail_locale
from aerset_domain.mail import Message, build_mailer
from aerset_domain.mail_template import (
    bullet_list,
    button,
    data_rows,
    note,
    paragraph,
    shell,
)
from aerset_domain.messages import mail_messages
from aerset_domain.recipients import user_recipient
from aerset_worker.settings import get_settings

log = structlog.get_logger(__name__)

#: Where the mail's button points, if there is one. Read from the environment
#: and, if it is not there, the mail goes out with no button — a button leading
#: to `localhost` from production is worse than none. Same rule as
#: `document_expiry.STUDIO_URL`, and the same variable.
STUDIO_URL = os.environ.get("STUDIO_URL", "").strip()


@dataclass(frozen=True)
class AlertMatch:
    """A posting a person's alert matched, with what the notice and mail need."""

    user_id: str
    email_channel: bool
    posting_id: str
    region: str
    flight_date: date


#: The cross, in ONE statement, entirely inside the platform readers.
#:
#: **The predicate is NOT written here**: it is `job_match.MATCH_PREDICATE_SQL`,
#: the same condition `job_match.match_offer` implements in Python for the
#: screens. Two copies exist on purpose —doing the nightly cross in Python means
#: loading every alert and every advert into a worker, and answering a screen in
#: SQL means a round trip per advert to learn a reason— and what stops them
#: parting is `test_the_sql_and_the_pure_reader_agree`, which runs both over the
#: same rows of a real database and requires the same verdict, advert by advert.
#:
#: What is written here is only what belongs to the SWEEP: `a.active` (the
#: person's opt-in) and the ORDER, which groups a person's matches so one mail
#: carries all of them.
_MATCHES = f"""
SELECT a.user_id, a.email_channel, p.id AS posting_id, p.region, p.flight_date
FROM app_platform_job_alerts() a
JOIN app_platform_job_postings() p
  ON {MATCH_PREDICATE_SQL}
WHERE a.active
ORDER BY a.user_id, p.flight_date, p.id
"""


def fmt_date(value: object) -> str:
    """Date in day/month/year, and it never raises: this is a nightly job."""
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    return str(value) if value is not None else "—"


def job_alert_notice(*, region: str, flight_date: object, locale: Locale = DEFAULT_LOCALE) -> str:
    """The one sentence that is BOTH a bell row and a mail line, in one language.

    Composed here from the facts —region, date— exactly as `expiry_sentence`
    composes the expiry one, so the bell stores it at the default locale (the
    studio is served in Spanish) and the mail rebuilds it in the reader's. It
    announces an OFFER and never a verdict (#223). It cannot raise.
    """
    return mail_messages(locale).job_alert.notice_body.format(
        region=region, date=fmt_date(flight_date)
    )


def job_alert_title(*, region: str, locale: Locale = DEFAULT_LOCALE) -> str:
    """The bell notice's title, «Nuevo rodaje en <región>». Cannot raise."""
    return mail_messages(locale).job_alert.notice_title.format(region=region)


def build_job_alert_email(
    *,
    to: str,
    matches: list[AlertMatch],
    studio_url: str = "",
    locale: Locale = DEFAULT_LOCALE,
) -> Message:
    """One person's alert mail, with ALL of this run's fresh matches.

    Grouped like `document_expiry`: one mail listing every new posting that
    matched, never one per posting. The plain-text part is written as a message —
    it is what a text client, a screen reader and the spam filter read. Nothing
    here may raise, and it carries NO `List-Unsubscribe`: an alert is turned off
    in the account screen, a product preference and not a mailing list
    (dossier §6.2).
    """
    written_in = mail_locale(locale)
    copy = mail_messages(written_in)
    t = copy.job_alert
    plural = len(matches) > 1
    link = f"{studio_url.rstrip('/')}/studio/bolsa" if studio_url else ""

    def said(m: AlertMatch) -> str:
        return job_alert_notice(region=m.region, flight_date=m.flight_date, locale=written_in)

    # --- Plain text ----------------------------------------------------------
    lines = [t.plain_line.format(body=said(m)) for m in matches]
    apertura = t.plain_opening_many.format(count=len(matches)) if plural else t.plain_opening_one
    cierre = t.plain_closing_link.format(link=link) if link else t.plain_closing_no_link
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
    blocks: list[str] = []
    if plural:
        blocks.append(paragraph(t.html_paragraph_many.format(count=len(matches))))
        blocks.append(bullet_list([t.html_bullet.format(body=said(m)) for m in matches]))
    else:
        m = matches[0]
        blocks.append(paragraph(t.html_paragraph_one))
        blocks.append(data_rows([(t.row_region, m.region), (t.row_date, fmt_date(m.flight_date))]))
    if link:
        blocks.append(button(href=link, label=t.button))
    else:
        blocks.append(paragraph(t.plain_closing_no_link.strip()))
    blocks.append(note(t.note))

    subject = (
        t.subject_one.format(region=matches[0].region)
        if not plural
        else t.subject_many.format(count=len(matches))
    )
    html = shell(
        preheader=subject.removeprefix("Aerset · "),
        kicker=f"05 · {t.kicker}",
        title=t.title_many if plural else t.title_one,
        content="".join(blocks),
        locale=written_in,
    )
    return Message(to=to, subject=subject, body=body, html=html)


async def check_job_alerts(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    """Cross active alerts against the board; notify each match exactly once.

    Returns the counts that explain the run, the way the other sweeps do — plus
    `off` when `JOB_BOARD_UI` is off in this environment and nothing was even
    looked at. It still runs and still closes its `job_runs` row `ok`: a job that
    stopped being scheduled would go 26 hours without an `ok` and wake the
    watchdog for a decision somebody took on purpose.
    """
    # The flag, read at RUN time and not at import: `get_settings` is cached per
    # process, so a pod restarted by Reloader on a ConfigMap change picks the new
    # value up — which is the whole point of the key being runtime.
    if not get_settings().job_board_ui:
        # A zero cannot mean two things, so this does not return the same shape
        # as an empty run: `off` is what tells the reader of `job_runs` that
        # nothing was looked at, as against nothing having matched. INFO and not
        # WARNING — a dark board is a decision, not an incident.
        log.info("job_alerts_off", reason="JOB_BOARD_UI is off in this environment")
        return {"matched": 0, "written": 0, "mailed": 0, "off": 1}

    written = 0
    matched = 0
    # user_id -> the fresh matches to mail (only when the alert wants mail)
    to_mail: dict[str, list[AlertMatch]] = {}

    async with session_factory() as session:
        rows = (await session.execute(text(_MATCHES))).mappings().all()
        for r in rows:
            matched += 1
            m = AlertMatch(
                user_id=r["user_id"],
                email_channel=r["email_channel"],
                posting_id=str(r["posting_id"]),
                region=r["region"],
                flight_date=r["flight_date"],
            )
            # The bell row is stored at the DEFAULT locale — the studio panel is
            # Spanish — and the mail rebuilds the same sentence in the reader's.
            title = job_alert_title(region=m.region)
            body = job_alert_notice(region=m.region, flight_date=m.flight_date)
            n = (
                await session.execute(
                    text(
                        "SELECT app_platform_notify_user("
                        ":u, 'JOB_ALERT', 'INFO', :title, :body, :href, :key)"
                    ),
                    {
                        "u": m.user_id,
                        "title": title,
                        "body": body,
                        "href": job_alert_href(m.posting_id),
                        "key": job_alert_dedupe_key(m.posting_id),
                    },
                )
            ).scalar_one()
            if n == 1:
                written += 1
                # Only a genuinely new notice earns a mail, and only if the
                # person asked for the mail channel at all.
                if m.email_channel:
                    to_mail.setdefault(m.user_id, []).append(m)
        await session.commit()

        # After the commit, never before: a mail promising something the database
        # then failed to record is worse than no mail.
        sent = await _mail(session, to_mail)

    # Logged per run so an empty result is visible: silence from an alert job is
    # indistinguishable from an outage otherwise.
    log.info("job_alerts_checked", matched=matched, written=written, mailed=sent)
    return {"matched": matched, "written": written, "mailed": sent}


async def _mail(session: AsyncSession, to_mail: dict[str, list[AlertMatch]]) -> int:
    """Email the people whose alert asked for it, one grouped mail each.

    Nothing here may raise: the bell notice is already written, and the mail is
    the second channel. The recipient is the PERSON (`user_recipient`), in their
    own language — never a studio's owners.
    """
    if not to_mail:
        return 0
    settings = get_settings()
    mailer = build_mailer(
        settings.mail_backend,
        region=settings.mail_region,
        sender=settings.mail_sender,
        configuration_set=settings.mail_configuration_set,
    )
    sent = 0
    for user_id, matches in to_mail.items():
        try:
            recipient = await user_recipient(session, user_id)
        except Exception as exc:
            log.error("recipient_lookup_failed", user=user_id, error=str(exc)[:200])
            continue
        # No address is a real answer, not an error: the bell still filled.
        if recipient is None:
            continue
        try:
            message = build_job_alert_email(
                to=recipient.email,
                matches=matches,
                studio_url=STUDIO_URL,
                locale=recipient.locale,
            )
        except Exception as exc:
            log.error("mail_render_failed", user=user_id, error=str(exc)[:200])
            continue
        if await mailer.send(message):
            sent += 1
    log.info("job_alerts_mailed", people=len(to_mail), sent=sent, backend=mailer.name)
    return sent
