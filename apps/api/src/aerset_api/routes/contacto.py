# SPDX-License-Identifier: AGPL-3.0-or-later
"""The public contact page, server side.

Issue #216. Three sessionless routes —the policy, writing and validating— plus
the summary mail, built here because here is where it fires.

The policy (the retention periods, the consent text, what an address is) lives in
`aerset_domain.contacto`; the table's frontier, in migration 0085. This module
is the glue and should carry no rule of its own.

REMAINDER OF #222, with its reason: the MODULE NAME stays. Its twin is
`packages/shared-domain/src/aerset_domain/contacto.py` —where all the constants
above come from— and that tree is not this pass's: moving one without the other
is the half-rename this issue exists so as not to repeat. `CLAUDE.md` goes with
it, since it cites the module by its path, and so do the four places that import
it (`main.py`, `scripts/mail_preview.py`, `test_mail_builders.py` and the textual
cross-check in `test_rate_limits.py`). The public route `/public/contacto` never
moves: it is an address, i.e. COPY.

## The answer is ALWAYS the same, and that is half the design

`POST /v1/public/contacto` answers the same thing whether the message was stored
or the address was inside its cooldown window. Anything else turns the form into
an oracle: you type an address, you look at the answer, and you now know whether
that person wrote to us a while ago.

The real verdict (`nueva`, `en_espera`) IS logged, which is where to look if
something does not add up, and it decides whether a mail goes out. **What is NOT
logged is the address or the message** — see the Logs section of `CLAUDE.md`:
bodies and email addresses stay out of the automatic context, and here the body
is literally what somebody wrote to us in private.

What IS a 422 out loud is whatever cannot be read: an address with no address
shape, an empty name, an empty message. That is not an oracle — it speaks about
the SHAPE of what has just been typed, not about anybody's state.

## How being an amplifier is avoided, in three layers and none to spare

1. **Validation in the mailbox.** Nothing reaches the panel until somebody
   presses the button in THAT mailbox. Until then the row is good for nothing but
   expiring, and nobody reads the message.
2. **One mail every `REENVIO_MINUTOS` per address**, and the database enforces it
   **inside the very statement that writes** (`app_contact_submit`, an
   `INSERT ... WHERE NOT EXISTS`). Without that, pasting a third party's address
   and pressing a thousand times sends them a thousand mails of OURS that they
   never asked for.
3. **A global daily cap on messages**, which CUTS. With a botnet, point 2 is
   walked around by changing address. The per-IP cap —which lives in the web, the
   only side that sees the client's IP (ADR-007)— cuts off the cheap case, and
   its NUMBER is served from here (`Policy.limite_ip_hora`) so there are not two
   copies.

**The global cap CUTS instead of degrading**, like the waiting list's and unlike
`/api/geocode`'s: what is on the other side is not a feature that gets lost, it
is mail leaving with our domain on it towards people who did not ask for it.
Losing the form for a day is fixed with `info@`, which still exists; a reputation
blocklist is not.

## Who can (issue #186 audit)

Nobody: none of these carries a principal, and that absence is the function.
Whoever writes to us has no account — the credential is the token that reaches
their mailbox, and `aerset_app` does not even have `SELECT` on
`contact_message`.
"""

from __future__ import annotations

import hashlib
import secrets
from html import escape

import structlog
from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import text

from aerset_api.config import get_settings
from aerset_api.deps import DbSession
from aerset_api.ratelimit import hit_limit, note_excess
from aerset_api.recaptcha import CONTACT_ACTION, is_person
from aerset_domain.contacto import (
    CONSERVACION_CONTESTADOS_DIAS,
    CONSERVACION_SIN_VALIDAR_DIAS,
    CONSERVACION_VALIDADOS_SIN_CONTESTAR_DIAS,
    MENSAJE_MAX,
    NOMBRE_MAX,
    REENVIO_MINUTOS,
    VALIDACION_HORAS,
    InvalidEmail,
    normalizar,
)
from aerset_domain.errors import Coded, DomainError
from aerset_domain.language import DEFAULT_LOCALE, Locale, mail_locale, route_locale
from aerset_domain.mail import Message, build_mailer
from aerset_domain.mail_template import button, note, paragraph, shell
from aerset_domain.messages import mail_messages, refusal, served_consent
from aerset_domain.public_links import CONTACT_VALIDATE, localized_path
from aerset_domain.rate_limits import CONTACT_GLOBAL, CONTACT_PER_IP

router = APIRouter(prefix="/public/contacto", tags=["contacto"])
log = structlog.get_logger()


class TooManyMessages(Coded, DomainError):
    """The form is closed for today. See the header: it cuts, it does not degrade.

    **429 and not 402**: there is nothing to buy, there is waiting to do. And the
    message names the way out that still exists, because a cap communicated as an
    outage reads as a broken product.
    """

    status_code = 429
    title = "Too many messages"


class ContactNotVerified(Coded, DomainError):
    """reCAPTCHA did not vouch for this message. See `recaptcha.py`."""

    status_code = 403
    title = "Could not verify"


class InvalidData(Coded, DomainError):
    """What cannot be read is said out loud, naming the field.

    The opposite of the submission verdict: this speaks about what somebody has
    just typed, not about the state of any address, so it tells nothing about
    anybody.
    """

    status_code = 422
    title = "Invalid message"


class MessageIn(BaseModel):
    name: str = Field(max_length=NOMBRE_MAX)
    email: str = Field(max_length=254)
    message: str = Field(max_length=MENSAJE_MAX)
    #: Which screen it came from. Answers where the people who write to us arrive
    #: from.
    source: str = Field(default="", max_length=60)
    #: **The language of the PAGE, never of the browser** (issue #226, F5).
    #:
    #: The form at `/en/…` knows what it is painting and says so; `Accept-Language`
    #: says what the browser was configured with years ago, possibly in another
    #: country, and would send the summary in a language different from the one
    #: the person is looking at. There is no session here to ask, so this field is
    #: the only honest source.
    #:
    #: A plain `str` and NOT a `Literal`, deliberately: a value we do not serve has
    #: to fold to Spanish (`route_locale`), never 422. Refusing a message because
    #: of a query parameter nobody typed would lose the message over the label on
    #: the envelope.
    locale: str = Field(default=DEFAULT_LOCALE, max_length=16)
    #: What the browser got from reCAPTCHA on pressing the button.
    recaptcha_token: str = Field(default="", max_length=8192)


class TokenIn(BaseModel):
    token: str = Field(max_length=200)


class State(BaseModel):
    """What the web paints. `estado` belongs to migration 0085's vocabulary.

    WIRE SEAM (issue #222): the class NAME travels to English; the `estado` KEY
    does not. `/contacto` and `/contacto/validar` read it as
    `{ estado: string }`, and a payload key is copy for a screen: it only moves
    when the screen moves, and here that screen is marketing and is not in this
    wave. Its vocabulary (`nueva`, `en_espera`, `ok`, `caducado`, `invalido`) is
    migration 0085's, i.e. DATA.
    """

    estado: str


class Policy(BaseModel):
    """The small print and the caps, served instead of copied.

    Two things travel here for the same reason and both are the same rule of this
    repository —the value that RULES travels with the screen that uses it—:

    - **The consent sentence**, which is stored with every row. Written by hand
      in the `.astro` they would be two truths: somebody changes one and the
      database starts recording that people consented to something they never
      read.
    - **The per-IP cap**, which the web applies and this registry decides
      (`rate_limits.CONTACT_PER_IP`). It is what avoids one more mirror — see the
      header of `rate_limits.py`, where `MIRRORS` may only shrink.

    Publishing the cap gives nothing away: anyone works it out by trying. What it
    buys is that there are not two numbers.

    WIRE SEAM (issue #222): the nine keys stay in Spanish.
    `pages/contacto/index.astro` declares them one by one in its own inline type,
    paints six of them in the small print and APPLIES the last two; that screen is
    marketing and does not move here.
    """

    consentimiento: str
    proposito: str
    #: **The language this answer is written in.** Same field, same reasoning and
    #: same load-bearing role as `waitlist.Policy.locale` — see it for why a
    #: locale that goes out unhonoured is the invisible failure and why the page
    #: refuses to paint a form rather than borrow a sentence.
    locale: str
    nombre_max: int
    mensaje_max: int
    #: How long the validation link is good for, so it can be said without being
    #: written down.
    validacion_horas: int
    conservacion_sin_validar_dias: int
    conservacion_validados_sin_contestar_dias: int
    conservacion_contestados_dias: int
    #: What the web applies per IP. See above.
    limite_ip_hora: int
    ventana_ip_s: int
    #: The public key the browser asks reCAPTCHA with. Empty on a laptop.
    recaptcha_site_key: str


@router.get("", response_model=Policy)
async def policy(locale: str = DEFAULT_LOCALE) -> Policy:
    """What has to be shown and applied beside the form. No session and no database.

    The consent sentence and its bounded purpose come from the catalogue rather
    than from the module constants, for the reason `waitlist.policy` writes out:
    they are what the row freezes, so served and stored come from one call. For
    the default locale they are the same strings byte for byte.
    """
    served, consent = served_consent(route_locale(locale))
    return Policy(
        consentimiento=consent.contact_form,
        proposito=consent.contact_form_purpose,
        locale=served,
        nombre_max=NOMBRE_MAX,
        mensaje_max=MENSAJE_MAX,
        validacion_horas=VALIDACION_HORAS,
        conservacion_sin_validar_dias=CONSERVACION_SIN_VALIDAR_DIAS,
        conservacion_validados_sin_contestar_dias=CONSERVACION_VALIDADOS_SIN_CONTESTAR_DIAS,
        conservacion_contestados_dias=CONSERVACION_CONTESTADOS_DIAS,
        limite_ip_hora=CONTACT_PER_IP.limit,
        ventana_ip_s=CONTACT_PER_IP.window_s,
        recaptcha_site_key=get_settings().recaptcha_site_key,
    )


def _hash(token: str) -> str:
    """The token is stored hashed, like the waiting list's and the extension's.

    A leaked copy of the database cannot turn into «valido yo todos los mensajes
    pendientes», which is what opens the panel's door.

    **And this is what stops the panel from showing the validation link**: the
    plain text exists exactly once, in the mail that goes out. See the panel
    chapter in `CLAUDE.md` — the issue took for granted that it could be shown,
    and it cannot.
    """
    return hashlib.sha256(token.encode()).hexdigest()


def _new_token() -> str:
    """32 bytes from `secrets`, url-safe base64: 256 bits.

    Guessing it is not a possibility that has to be bounded with an attempt cap;
    it is what makes the attempt cap unnecessary.
    """
    return secrets.token_urlsafe(32)


@router.post("", response_model=State)
async def submit(body: MessageIn, session: DbSession) -> State:
    """Store the message and send its author the summary with the validate button.

    The answer is the same whatever happens — see the module header.
    """
    # The language of the ROUTE, resolved ONCE and before anything can be
    # refused (issue #226). It used to be read only where the consent is frozen,
    # which left the four refusals below in Spanish underneath an English page —
    # a form that answers in a language its reader did not ask for, with nothing
    # going red. `route_locale` folds what it does not serve in silence, which is
    # correct here: this field comes out of a public body.
    locale = route_locale(body.locale)
    name = body.name.strip()
    message = body.message.strip()
    if not name:
        raise InvalidData(
            refusal("contact_form.name_required", locale), code="contact_form.name_required"
        )
    if not message:
        raise InvalidData(
            refusal("contact_form.message_required", locale),
            code="contact_form.message_required",
        )
    try:
        email = normalizar(body.email)
    except InvalidEmail as exc:
        raise InvalidData(
            refusal("contact_form.not_an_address", locale), code="contact_form.not_an_address"
        ) from exc
    if not await is_person(session, body.recaptcha_token, CONTACT_ACTION):
        raise ContactNotVerified(
            refusal("contact_form.not_verified", locale), code="contact_form.not_verified"
        )

    # The sentence was SHOWN in that same language, and it is the one the row
    # freezes. Same call the policy endpoint makes.
    served, consent = served_consent(locale)

    mark = await hit_limit(session, CONTACT_GLOBAL)
    if mark.exceeded:
        note_excess(mark)
        raise TooManyMessages(
            refusal("contact_form.daily_cap", locale), code="contact_form.daily_cap"
        )

    validate_token = _new_token()
    verdict = (
        await session.execute(
            text(
                "SELECT app_contact_submit(:n, :e, :m, :t, :ttl, :resend, :src, :consent, :locale)"
            ),
            {
                "n": name,
                "e": email,
                "m": message,
                "t": _hash(validate_token),
                "ttl": VALIDACION_HORAS,
                "resend": REENVIO_MINUTOS,
                "src": body.source.strip()[:60],
                # The TEXT, not a version. See `aerset_domain/contacto.py`.
                # **The one that was SERVED**, never the module constant — with
                # two signed languages those are two different strings.
                "consent": consent.contact_form,
                # The language of the page that was SERVED, remembered with the row
                # (migration 0165): the panel's reply is written in it.
                "locale": served,
            },
        )
    ).scalar_one()

    # `commit` BEFORE the mail, and by hand: `get_session` only commits at the
    # end, so a failure building the message would take the row down with it and
    # the link we have just sent would stop existing. It is the same asymmetry as
    # everywhere else in this repository — the row rules, the mail notifies.
    await session.commit()

    if verdict == "nueva":
        await _send_summary(
            email,
            name=name,
            message=message,
            token=validate_token,
            locale=served,
        )

    # Neither the address nor the message on the line. The real verdict goes to
    # the log and NOT to the response; the source does, because it is the only
    # part that belongs to nobody.
    log.info("contacto_recibido", verdict=verdict, source=body.source.strip()[:60] or None)
    return State(estado="recibido")


@router.post("/validar", response_model=State)
async def validate(body: TokenIn, session: DbSession) -> State:
    """Validate. Idempotent: pressing twice says «ya estaba», not «no vale».

    It is a `POST` because a `GET` that validated would leave the validation in
    the hands of the mailbox's link scanner, and a validation a robot can give
    does not prove the one thing this exists to prove. The page that calls it
    shows a button.
    """
    state = (
        await session.execute(
            text("SELECT app_contact_validate(:t)"), {"t": _hash(body.token.strip())}
        )
    ).scalar_one()
    log.info("contacto_validacion", state=state)
    return State(estado=state)


# --- The mail ----------------------------------------------------------------


def _link(token: str, *, locale: Locale = DEFAULT_LOCALE) -> str:
    """The button's address, in the language the form was read in.

    `PUBLIC_SITE_URL` already exists in the shared ConfigMap and the web reads it
    too. Its default value is a laptop's, and that is why the real mail only goes
    out from an environment where that key is set.

    **The prefix comes from `aerset_domain.public_links` and is not composed**:
    this page does have an English twin, and the registry is what says so — see
    the waiting list's `_links`, where the two addresses answer differently.
    """
    path = localized_path(locale, CONTACT_VALIDATE)
    return f"{get_settings().public_site_url.rstrip('/')}{path}?t={token}"


async def _send_summary(
    email: str, *, name: str, message: str, token: str, locale: Locale = DEFAULT_LOCALE
) -> None:
    """Send the mail. Never raises: the row is already written.

    A failure here leaves a message nobody will be able to validate, and which
    deletes itself after thirty days; it is fixed by writing again once the
    fifteen minutes of the cooldown have passed. A `raise` would make the API
    answer 500 to a form that did store the row.
    """
    settings = get_settings()
    mailer = build_mailer(
        settings.mail_backend,
        region=settings.mail_region,
        sender=settings.mail_sender,
        configuration_set=settings.mail_configuration_set,
    )
    try:
        msg = build_contact_summary_email(
            to=email,
            name=name,
            message=message,
            validate_url=_link(token, locale=locale),
            locale=locale,
        )
    except Exception as exc:  # pragma: no cover — the builder cannot raise
        log.error("contacto_mail_render_failed", error=str(exc)[:200])
        return
    await mailer.send(msg)


def build_contact_summary_email(
    *,
    to: str,
    name: str,
    message: str,
    validate_url: str,
    locale: Locale = DEFAULT_LOCALE,
) -> Message:
    """«Esto es lo que has escrito. ¿Lo mandamos?» — the mail that makes a message valid.

    ## It goes to the SENDER and never to us, and that is the whole issue

    A public form that sends US a mail is a spam mailbox with our domain inside,
    and on top of that it believes any address typed into it. Sending it to
    whoever wrote that address answers both questions at once: **whoever they say
    they are is whoever is sending** —only somebody who opens THAT mailbox
    presses the button— and **there is a person behind it**, because mailbox
    scanners follow links and do not press buttons.

    That is why the link does NOT validate on its own: it leads to a page with a
    button. The `GET` shows, the `POST` validates. It is the same asymmetry as the
    waiting list's confirmation, and for the same reason.

    ## It carries the SUMMARY inside, and that is a decision too

    A «tienes un mensaje pendiente de validar, pulsa aquí» forces you to trust
    what you believe you wrote. With the text in front of them, whoever receives
    this can see that the message is theirs before endorsing it — and whoever did
    NOT write it sees exactly what has been said in their name, which is the
    information they need to decide whether they care.

    ## No `List-Unsubscribe`, and no `Reply-To`

    It is single-shot transactional: there is no list to unsubscribe from because
    the only mail that can come afterwards is the reply to this very message.
    Offering an unsubscribe here would be offering to unsubscribe from the reply
    that has just been requested — the same argument by which the expiry warnings
    do not carry one (`test_mail_builders.py`).

    And no `Reply-To` because the sender is `no-reply@` and no reply is asked for
    here: what has to be done is pressing the button. Asking for a reply and not
    collecting it is worse than not asking — same rule as `build_invite_email`.
    The reply IS carried by the other mail, the one that leaves the panel,
    because there there is somewhere to answer to.
    """
    written_in = mail_locale(locale)
    copy = mail_messages(written_in)
    t = copy.contact_summary

    body = t.plain_body.format(
        to=to,
        message=message,
        validate=validate_url,
        signature=copy.shell.plain_signature_ascii,
    )

    # Everything that comes from outside is escaped: this comes out of a PUBLIC
    # form, i.e. the least trustworthy thing in the repository, and `paragraph`
    # takes HTML as-is on purpose. Line breaks become `<br>` AFTER escaping, or
    # the paragraphs that person wrote would be lost — the same trap
    # `build_support_reply_email` already has pinned.
    body_html = escape(message).replace("\n", "<br />")
    content = "".join(
        [
            paragraph(t.html_intro.format(to=escape(to))),
            paragraph(t.html_wrote.format(name=escape(name))),
            paragraph(f'<span style="color:inherit;">{body_html}</span>'),
            button(href=validate_url, label=t.button),
            paragraph(t.html_nothing_read),
            note(t.note),
        ]
    )

    return Message(
        to=to,
        subject=t.subject,
        body=body,
        html=shell(
            preheader=t.preheader,
            kicker=f"01 · {t.kicker}",
            title=t.title,
            content=content,
            locale=written_in,
        ),
    )
