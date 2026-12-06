# SPDX-License-Identifier: AGPL-3.0-or-later
"""The email of a team invitation (issue #60).

## Why the email is sent by the API and the invitation is written by Node

They are two halves and each one lives where its owner is.

**The `invitation` row is written by Better Auth and only by Better Auth**, just
like `member` (see `apps/web/src/lib/membership.ts`) and like the slug of
`organization` (see `apps/web/src/lib/slug.ts`). So creating, revoking and
accepting are acts of the Node process, and this API never writes that table: it
only reads ONE row, the one it is named, to know whom to write to.

**The email, on the other hand, cannot be sent from Node without duplicating the
product.** The seven templates live in `aerset_domain.mail_template`, with
their palette DERIVED from `global.css` (`brand.py`), their mandatory plain-text
part and their contract in `test_mail_builders.py`. A seventh written in
TypeScript would be a second layout that drifts from the other six at the first
touch-up — the same reason `mail_template.py` exists. So Node creates the
invitation and asks here for the email.

## The answer says which backend it went out through, and that is not telemetry

`MAIL_BACKEND` is `console` locally **and in stg on purpose** (there are no SES
credentials there, and there are not going to be). The console backend returns
`True`: if this route only answered «enviado», the staging studio would show
«correo enviado» in front of an email nobody has sent. So the backend's name
travels and the screen tells the truth — and it also returns the invitation's
URL, which is what allows passing it along by hand when there is no email.

**A failed send does not invalidate the invitation**, which is already written:
the row is the source of truth and the link can be copied off the screen. It is
the same asymmetry as the header of `mail.py`, here with a better way out than in
the other six emails — the recipient is standing in front of whoever invites.

## What language it goes out in: the OWNER'S DECISION of 2026-08-21

**The language of WHOEVER INVITES**, and it is the only mail in the product whose
language is not the recipient's. The reason is mechanical and not a preference:
whoever receives a team invitation **has no account**, so there is no
`user."preferredLanguage"` row (migration 0096) to read — the measurement
appendix I5 wrote down when it re-classified this page. `_language_of_whoever
_invites` is where that is answered, and it answers the row's inviter first and
the caller second, which only differs on a RESEND.

**What this does NOT settle is the SCREEN**, `/invitacion/<id>`, and that is
written here so nobody assumes it followed: what the ruling covers is the mail.
See that page for the measurement of whether the link can carry a language at
all.

## Who can (issue #186 audit)

**Administration.** It is the Python half of inviting somebody, and whoever
invites already has to be an administrator for the plugin to let them create the
row: a mail route more open than the one that writes the invitation would let any
member forward a studio's access link to a mailbox.

"""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape

import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text

from aerset_api.auth import RequireAdmin
from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.refusals import InvitationConflict
from aerset_domain.enums import MemberRole
from aerset_domain.errors import NotFoundError
from aerset_domain.language import DEFAULT_LOCALE, Locale, mail_locale, resolve
from aerset_domain.mail import Message, build_mailer
from aerset_domain.mail_template import button, data_rows, note, paragraph, shell
from aerset_domain.messages import mail_messages, refusal

log = structlog.get_logger()

router = APIRouter(prefix="/tenant/invitations", tags=["tenant"])


def role_label_for(role: str, locale: Locale = DEFAULT_LOCALE) -> str:
    """What this role is called facing whoever receives the invitation.

    The invitee does not know —nor need to— that `admin` is a string in a column,
    and «admin» on its own does not say what they are going to be able to do.

    It used to be `ROLE_IN_SPANISH`, a dict whose name said what was wrong with it
    the day a mail had to go out in a second language (issue #226). The mapping
    from the column's string to a name a person recognises is the same in every
    language; only the name is copy, so only the name lives in the catalogue.

    An unknown role falls back to `member`, which is the least privileged of the
    three: a row with a value this table does not know must not be introduced to
    its holder as the owner of the studio.
    """
    t = mail_messages(locale).team_invite
    return {
        MemberRole.OWNER: t.role_owner,
        MemberRole.ADMIN: t.role_admin,
        MemberRole.MEMBER: t.role_member,
    }.get(role, t.role_member)


class InvitationMailOut(BaseModel):
    """What the screen needs in order not to lie.

    `sent` is what the mailer answered and `backend` is WHO answered: with
    `console` a `True` means «se ha escrito en el log», not «ha salido». The two
    together are the only way the studio can say what really happened in each
    environment.
    """

    #: Where the link leads. Always returned, whether or not the email went out.
    url: str
    to: str
    sent: bool
    backend: str


def _invitation_url(invitation_id: str) -> str:
    """The invitation's public address.

    On the STUDIO's host (`STUDIO_URL`, `app.` once the studio has its own):
    the screen reads the session to know who accepts and ends in a signup, so it
    is served where the session cookie lives. Without `STUDIO_URL` it falls back
    to `PUBLIC_SITE_URL`, like the waiting-list links, whose default is a
    laptop's — and there the web moves it to the studio host with a 301, so an
    invitation mailed before the split keeps arriving.
    """
    settings = get_settings()
    base = settings.studio_url or settings.public_site_url
    return f"{base.rstrip('/')}/invitacion/{invitation_id}"


@router.post("/{invitation_id}/mail", response_model=InvitationMailOut)
async def mail_invitation(
    invitation_id: str, session: DbSession, principal: RequireAdmin
) -> InvitationMailOut:
    """Sends (or tries to send) the email of an invitation of this studio.

    It is idempotent as far as the table goes: it writes nothing. Calling it
    again is what the «reenviar» button does, and that is why there is no «ya se
    mandó» mark — a mark like that would also have to be true when the email got
    lost in a filter, and there is no way of knowing.

    **An invitation of another studio answers 404 and not 403**, with the same
    criterion as the 409 of the custom domain (issue #156): that an identifier
    exists is a third party's information, and telling «no existe» apart from «no
    es tuya» turns this route into an oracle for enumerating other people's
    invitations.
    """
    row = (
        await session.execute(
            text(
                'SELECT i.email, i.role, i.status, i."expiresAt", o.name, u.email, '
                'u."preferredLanguage" '
                "FROM invitation i "
                'JOIN "organization" o ON o.id = i."organizationId" '
                'LEFT JOIN "user" u ON u.id = i."inviterId" '
                'WHERE i.id = :id AND i."organizationId" = :tenant'
            ),
            {"id": invitation_id, "tenant": principal.tenant_id},
        )
    ).first()
    if row is None:
        raise NotFoundError("Invitación", invitation_id)

    email, role, status, expires_at, studio, inviter_email, inviter_language = row
    if status != "pending":
        raise InvitationConflict(
            refusal("invitation.not_pending", principal.locale),
            code="invitation.not_pending",
        )
    if expires_at is not None and expires_at <= datetime.now(tz=UTC):
        raise InvitationConflict(
            refusal("invitation.expired", principal.locale), code="invitation.expired"
        )

    settings = get_settings()
    mailer = build_mailer(
        settings.mail_backend,
        region=settings.mail_region,
        sender=settings.mail_sender,
        configuration_set=settings.mail_configuration_set,
    )
    url = _invitation_url(invitation_id)
    try:
        message = build_team_invite_email(
            to=email,
            studio=studio,
            role=role or MemberRole.MEMBER,
            accept_url=url,
            inviter_email=inviter_email or "",
            expires=_when(expires_at),
            locale=_language_of_whoever_invites(inviter_language, principal.locale),
        )
    except Exception as exc:  # pragma: no cover — the builder cannot raise
        # Assembling it wrong cannot take down the screen that has just created
        # the invitation: the row is already written and the link can already be
        # copied.
        log.error("team_invite_mail_render_failed", error=str(exc)[:200])
        return InvitationMailOut(url=url, to=email, sent=False, backend=mailer.name)

    sent = await mailer.send(message)
    log.info("team_invite_mailed", sent=sent, backend=mailer.name, role=role)
    return InvitationMailOut(url=url, to=email, sent=sent, backend=mailer.name)


def _language_of_whoever_invites(inviter_language: str | None, caller: Locale) -> Locale:
    """The language this invitation is written in. **The OWNER'S DECISION of
    2026-08-21, and the one place in the product where it has to be answered.**

    ## Why this question exists at all, and why it has no other answer

    Every other mail this product sends is written in the language of the person
    who RECEIVES it — `tenant_recipients` returns a `Recipient(email, locale)`
    and each of the nine builders is called once per address, so two admins of
    one studio get two languages (issue #226, appendix A6). That mechanism
    cannot work here and never will: **whoever receives a team invitation has no
    account**, so there is no row of migration 0096 to read. Appendix I5
    measured that and named it — the reason this page stayed Spanish stopped
    being «the mails are Spanish» and became «this mail has no reader with a
    language».

    The owner ruled: **it goes out in the language of WHOEVER INVITES.** Of the
    two candidates that ruling admits — the person, or the studio — the person
    is the one the product can actually read: `tenant_settings` has no language
    column and a studio is not a thing that reads.

    ## Whoever invites is the row's INVITER, and only then the caller

    `u."preferredLanguage"` comes off the `LEFT JOIN` the query was already
    doing for the `Reply-To` address, so this costs no round trip. Reading the
    inviter's own column rather than the caller's matters exactly once and it is
    a real case: **resending**. The screen's «reenviar» button calls this route
    again and any admin of the studio may press it (#186), so on a resend the
    caller and the inviter can be two people. The mail says «reply to <inviter>»
    in its `Reply-To` and in its own body, so writing it in a language that
    person does not read would introduce them in words they cannot answer in.
    On the first send the two are the same person and this distinction costs
    nothing.

    The caller is the fallback and not the source, for the two cases where the
    join brings back nothing: an invitation whose `inviterId` is null, and one
    whose inviter has since deleted their account (`app_delete_account`, 0039).
    Falling back to whoever is standing in front of the screen is better than
    falling back to the default, because they are at least a person who chose a
    language — and `resolve` folds anything we do not serve to Spanish anyway,
    saying so at ERROR.
    """
    if inviter_language is None:
        return caller
    return resolve(inviter_language, where="team_invitation_inviter")


def _when(expires_at: datetime | None) -> str:
    """The expiry, in the form that reads well in an email. Empty if there is none.

    `dd/mm/aaaa` on its own would fall short: these invitations last 48 hours by
    default (Better Auth's `invitationExpiresIn`), so the day without the time
    says «mañana» about something that dies at midday.
    """
    if expires_at is None:
        return ""
    return f"{expires_at.astimezone(UTC):%d/%m/%Y %H:%M} UTC"


def build_team_invite_email(
    *,
    to: str,
    studio: str,
    role: str,
    accept_url: str,
    inviter_email: str = "",
    expires: str = "",
    locale: Locale = DEFAULT_LOCALE,
) -> Message:
    """The SEVENTH email: somebody invites another person to THEIR studio.

    ## It is not the beta one, and confusing them is the bug to avoid

    `aerset_backoffice.invites.build_invite_email` is sent by US and says «hay
    sitio en la beta». This one is sent by a client and says «trabaja conmigo».
    Whoever receives it has never heard of us: the first thing they have to read
    is the name of the studio inviting them and who is sending it, not our brand.
    Hence the studio being in the subject and in the headline.

    ## `Reply-To` is whoever invites, and the sentence travels with the header

    The sender is `no-reply@`, so with no address for whoever invites a reply is
    lost. The two things travel together or neither travels — the same rule as
    `build_invite_email` and as the support reply, and here it matters more: the
    doubt of whoever receives this («¿esto qué es?») is resolved by asking the
    person who knows them, not us.

    ## It says a Google account is needed, because there is no password

    It is the same thing already learned with the beta email: whoever looks for a
    signup form does not find it and gives up.

    None of this raises on a missing datum: with no expiry and no inviter the
    email is assembled all the same, with one row less and without the reply
    sentence.
    """
    written_in = mail_locale(locale)
    copy = mail_messages(written_in)
    t = copy.team_invite

    studio_name = studio.strip() or t.studio_fallback
    role_label = role_label_for(role, written_in)
    reply_to = inviter_email.strip() or None

    # Trimmed so the inbox does not cut the subject in half: what has to survive
    # is the studio's name, which is what makes the email recognisable. Same
    # discipline as the support subject.
    short_name = studio_name if len(studio_name) <= 48 else f"{studio_name[:47]}…"
    subject = t.subject.format(studio=short_name)

    # The plain text goes without accents, like the other six: it is what a text
    # client and a spam filter read, and there is nothing to gain here by risking
    # the encoding. The HTML does carry them.
    signature_line = t.plain_inviter_line.format(inviter=reply_to) if reply_to else ""
    expiry_line = t.plain_expiry_line.format(expires=expires) if expires else ""
    closing = t.plain_closing_reply if reply_to else t.plain_closing_no_reply

    body = t.plain_body.format(
        studio=studio_name,
        role=role_label,
        to=to,
        accept=accept_url,
        expiry=expiry_line,
        inviter=signature_line,
        closing=closing,
        signature=copy.shell.plain_signature_ascii,
    )

    # `escape` on everything that comes from outside —the studio's name is
    # written by a client and so is the inviter's address—, and **only where it is
    # needed**: `paragraph` and `note` receive HTML as it is, so there it is
    # escaped here; `data_rows` and `shell` escape on their own, so there it goes
    # raw or an `&amp;` would come out on somebody's screen.
    studio_html = escape(studio_name)
    rows: list[tuple[object, object]] = [(t.row_studio, studio_name), (t.row_role, role_label)]
    if expires:
        rows.append((t.row_expires, expires))
    if reply_to:
        rows.append((t.row_inviter, reply_to))

    contenido = "".join(
        [
            paragraph(t.html_intro.format(studio=studio_html)),
            data_rows(rows),
            button(href=accept_url, label=t.button),
            paragraph(t.html_google.format(to=escape(to))),
            note(t.note_reply if reply_to else t.note_no_reply),
        ]
    )

    html = shell(
        preheader=t.preheader.format(studio=studio_name),
        # `01` and not `07`: the numeral belongs to the SECTION inside the
        # email (`DESIGN.md`), not to a template identifier — the beta
        # invitation, the waiting list and support all three carry `01`, because
        # all three have a single block. It is the same screen as the `step` of
        # `/invitacion`. And the numeral does not travel to a translator.
        kicker=f"01 · {t.kicker}",
        title=t.title.format(studio=studio_name),
        content=contenido,
        locale=written_in,
    )
    return Message(to=to, subject=subject, body=body, html=html, reply_to=reply_to)
