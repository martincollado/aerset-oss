# SPDX-License-Identifier: AGPL-3.0-or-later
"""The beta waiting list, from the public side.

Issue #155. Three routes with no session —sign up, confirm and unsubscribe— and
the confirmation e-mail, which is built here because this is where it is fired.

The policy (the deadlines, the consent text, what counts as an address) lives in
`aerset_domain.waitlist`; the table's frontier, in migration 0067. This module
is the glue and should have no rule of its own.

## The answer is ALWAYS the same, and that is half the design

`POST /v1/public/waitlist` answers the same thing whether the address was new,
already pending, already confirmed, or unsubscribed. Anything else turns the
form into an oracle: type an address, look at the answer and you know whether
that person is on Aerset's waiting list. It is nobody's datum but theirs and
there is no reason to publish it.

The real verdict (`nueva`, `reenviada`, `en_espera`, `ya_confirmada`,
`suprimida`) does go to the log, which is where to look if something does not
add up, and it decides whether an e-mail goes out or not.

## How being an amplifier is avoided, in three layers and none of them spare

1. **Double confirmation.** Nothing counts until somebody clicks in THAT
   mailbox. Until then the row is good for nothing: they cannot be invited, they
   do not show up in the list of who to give access to, and it expires on its own.
2. **One e-mail every `REENVIO_MINUTOS` per address**, and it is the database
   that enforces it, inside the same statement that writes
   (`app_waitlist_join`). Without that, pasting a third party's address and
   pressing a thousand times sends a thousand of OUR e-mails to somebody who
   asked for none.
3. **A global daily cap on signups.** With a botnet, point 2 is dodged by
   changing address: a thousand different addresses are a thousand legitimate
   e-mails as far as the previous rule is concerned. The cap cuts that off, and
   the per-IP cap —which lives in the web, the only side that sees the client's
   IP— cuts off the cheap version.

**The global cap CUTS instead of degrading, unlike `/api/geocode`'s**, and the
difference is measured: there, answering 429 to everybody handed the attacker
the off switch of the public search, which is a product. Here what is on the
other side is not a feature that gets lost: it is e-mail going out with our
domain towards people who did not ask for it. Losing the form for a day is fixed
by writing to support; a reputation blacklist is not.

## Who can (issue #186 audit)

Nobody: none of them carries a principal, and that absence is the feature.
Whoever leaves their e-mail has no account yet — the credential is the token
that reaches their mailbox, and `aerset_app` does not even have `SELECT` on
those tables.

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
from aerset_api.recaptcha import WAITLIST_ACTION, configured, is_person
from aerset_domain.errors import Coded, DomainError
from aerset_domain.language import DEFAULT_LOCALE, Locale, mail_locale, route_locale
from aerset_domain.mail import Message, build_mailer
from aerset_domain.mail_template import button, note, paragraph, shell
from aerset_domain.messages import mail_messages, refusal, served_consent
from aerset_domain.public_links import (
    WAITLIST_CONFIRM,
    WAITLIST_UNSUBSCRIBE,
    localized_path,
)
from aerset_domain.waitlist import (
    CONFIRMACION_HORAS,
    CONSERVACION_CONFIRMADOS_DIAS,
    CONSERVACION_SIN_CONFIRMAR_DIAS,
    REENVIO_MINUTOS,
    InvalidEmail,
    normalizar,
)
from aerset_domain.waitlist_survey import PREGUNTAS_PRECIO, PREGUNTAS_SEGMENTO

router = APIRouter(prefix="/public/waitlist", tags=["waitlist"])
log = structlog.get_logger()


#: Signups per day across the whole platform. Fifty, the owner's number since
#: 2026-11-04: the list is how the platform opens little by little, and it had 2
#: real signups in two months. Only addresses that passed the reCAPTCHA check
#: count, so invented tokens cannot use it up. It comes from `app_rate_hit`, the same traffic
#: light as `/api/geocode` (migration 0036): one statement that counts and
#: decides at once, in Postgres and not in memory, so the cap is real with
#: several replicas.
SIGNUPS_PER_DAY = 50
DAY_S = 86400


class TooManySignups(Coded, DomainError):
    """The form is closed for today. See the header: it cuts, it does not degrade."""

    status_code = 429
    title = "Too many signups"


class WaitlistClosed(Coded, DomainError):
    """`WAITLIST_OPEN` is off: nothing is written and no e-mail goes out."""

    status_code = 503
    title = "Waiting list closed"


class WaitlistNotVerified(Coded, DomainError):
    """reCAPTCHA did not vouch for this sign-up. See `recaptcha.py`."""

    status_code = 403
    title = "Could not verify"


class InvalidAddress(Coded, DomainError):
    status_code = 422
    title = "Invalid address"


class MissingConsent(Coded, DomainError):
    status_code = 422
    title = "Consent missing"


class SignupIn(BaseModel):
    email: str = Field(max_length=254)
    #: Which screen it came from. Stored to answer the one product question this
    #: table can answer: where asking for it works.
    source: str = Field(default="", max_length=60)
    #: The checkbox. **Born switched off, and the SERVER is what checks it**: a
    #: `required` in the HTML is not consent, it is a suggestion any `curl`
    #: ignores.
    consent: bool = False
    #: **The language of the PAGE, never of the browser** (issue #226, F5). Same
    #: field and same reasoning as the contact form's — see `contacto.MessageIn`.
    #: A plain `str` so that a value we do not serve folds to Spanish instead of
    #: costing somebody their sign-up.
    locale: str = Field(default=DEFAULT_LOCALE, max_length=16)
    #: What the browser got from reCAPTCHA on pressing the button.
    recaptcha_token: str = Field(default="", max_length=8192)


class TokenIn(BaseModel):
    token: str = Field(max_length=200)


class State(BaseModel):
    """What the web paints. `estado` is from migration 0067's vocabulary.

    WIRE SEAM (issue #222): the class NAME is internal and moves to English; the
    `estado` KEY does not move. It is copy for three screens
    —`/lista-de-espera`, `/lista-de-espera/confirmar` and `/lista-de-espera/baja`,
    which read it as `{ estado: string }`— and a payload key only moves when the
    screen moves. Its vocabulary, besides, is migration 0067's (`nueva`,
    `en_espera`, `de_baja`, `caducado`, `invalido`, `ok`), which are DATA and are
    not touched either.
    """

    estado: str


class Policy(BaseModel):
    """The small print, served instead of copied.

    The consent sentence is STORED with every row, so the one painted next to
    the checkbox has to be the same string, byte for byte. Written by hand in
    the `.astro` they would be two truths: somebody changes one and the database
    starts storing that people consented to something they never read — a
    failure that raises no error and only shows up the day the consent has to be
    proved.

    Same discipline as `TokensPage.idle_days` or as the thumbnail cap: the
    number (or the text) that RULES travels with the screen that shows it.

    WIRE SEAM (issue #222): the five keys stay in Spanish.
    `pages/lista-de-espera/index.astro` declares them one by one in its own
    inline type and paints them in the small print; that screen is marketing and
    does not move in this wave, so moving them here would be the `/modelos`
    half-rename all over again.
    """

    consentimiento: str
    proposito: str
    #: **The language this answer is written in**, and the load-bearing field of
    #: the whole cable (issue #226, appendix I3).
    #:
    #: A locale that goes out in the query and is not honoured is INVISIBLE: the
    #: endpoint answers 200 with the Spanish sentence, the English page paints it,
    #: and the row records consent to a text that person could not read — with
    #: nothing going red anywhere. So the answer says which language it is in and
    #: `lib/public-policy.ts::policyFor` refuses to paint a form when it is not
    #: the one it asked for.
    #:
    #: It is REQUIRED here and optional in the TypeScript interface on purpose:
    #: that is what let the English pages fail closed against an API that predates
    #: this field while the Spanish ones carried on unchanged.
    locale: str
    #: How long the confirmation link is good for, so it can be said without
    #: being written down.
    confirmacion_horas: int
    #: How long an unconfirmed address is kept. It is what has to go in the basic
    #: data-protection notice.
    conservacion_sin_confirmar_dias: int
    conservacion_confirmados_dias: int
    #: Whether the form is taking addresses. The web paints no form when it is not.
    open: bool
    #: The public key the browser asks reCAPTCHA with. Empty on a laptop.
    recaptcha_site_key: str


@router.get("", response_model=Policy)
async def policy(locale: str = DEFAULT_LOCALE) -> Policy:
    """What has to be shown beside the form. No session and no database.

    **The consent sentence comes from the catalogue and NOT from the module
    constant** (issue #226): it is the one thing here that has a second language,
    and it is the one thing the row freezes, so served and stored have to come
    out of one call. For the default locale the two are the same string byte for
    byte — `test_message_catalogue.py` crosses them — which is what makes this
    change invisible to the Spanish pages.

    `locale` is a query parameter and not a header: it is the PAGE speaking, not
    the browser (appendix F5), and a value that is part of the address shows up in
    a log line next to the request it belongs to. A plain `str` because
    `route_locale` folds anything we do not serve to Spanish in silence — a
    422 here would cost somebody their sign-up over a label on an envelope.
    """
    served, consent = served_consent(route_locale(locale))
    return Policy(
        consentimiento=consent.waitlist,
        proposito=consent.waitlist_purpose,
        locale=served,
        confirmacion_horas=CONFIRMACION_HORAS,
        conservacion_sin_confirmar_dias=CONSERVACION_SIN_CONFIRMAR_DIAS,
        conservacion_confirmados_dias=CONSERVACION_CONFIRMADOS_DIAS,
        open=get_settings().waitlist_open and configured(),
        recaptcha_site_key=get_settings().recaptcha_site_key,
    )


def _hash(token: str) -> str:
    """Tokens are stored hashed, like the extension's.

    A leaked copy of the database cannot turn into «confirmo yo todas las
    direcciones pendientes» nor, worse, into «doy de baja a todo el mundo».
    """
    return hashlib.sha256(token.encode()).hexdigest()


def _new_token() -> str:
    """32 bytes from `secrets`, url-safe base64: 256 bits.

    Guessing it is not a possibility that has to be bounded with an attempt
    limit; it is what makes an attempt limit unnecessary.
    """
    return secrets.token_urlsafe(32)


async def _global_cap(session: DbSession) -> bool:
    """True if signing up is still possible today.

    If the database does not answer it LETS THROUGH, just as in `/api/geocode`:
    this traffic light protects the domain's reputation, and the real door
    against the amplifier —the double confirmation and the per-address
    cooldown— is put there by the statement further down, which writes nothing
    either if the database does not answer.
    """
    try:
        hits = (
            await session.execute(
                text("SELECT app_rate_hit(:bucket, :window)"),
                {"bucket": "waitlist:global", "window": DAY_S},
            )
        ).scalar_one()
    except Exception as exc:  # pragma: no cover — a downed database is tested by hand
        log.error("waitlist_rate_limit_unreachable", error=str(exc)[:200])
        return True
    return hits <= SIGNUPS_PER_DAY


@router.post("", response_model=State)
async def sign_up(body: SignupIn, session: DbSession) -> State:
    """Signs an address up and sends it the confirmation e-mail.

    The answer is the same whatever happens — see the module header.
    """
    # The language of the ROUTE, resolved ONCE and before anything can be
    # refused (issue #226). It used to be read only where the consent is frozen,
    # so the three refusals below came out in Spanish underneath the English page
    # that has been served since 2026-08-21 — a form answering in a language its
    # reader never asked for, with nothing going red anywhere.
    locale = route_locale(body.locale)
    if not get_settings().waitlist_open:
        log.info("waitlist_cerrada", source=body.source.strip()[:60] or None)
        raise WaitlistClosed(refusal("waitlist_form.closed", locale), code="waitlist_form.closed")
    if not body.consent:
        raise MissingConsent(
            refusal("waitlist_form.consent_required", locale),
            code="waitlist_form.consent_required",
        )
    try:
        email = normalizar(body.email)
    except InvalidEmail as exc:
        raise InvalidAddress(
            refusal("waitlist_form.not_an_address", locale),
            code="waitlist_form.not_an_address",
        ) from exc

    if not await is_person(session, body.recaptcha_token, WAITLIST_ACTION):
        raise WaitlistNotVerified(
            refusal("waitlist_form.not_verified", locale), code="waitlist_form.not_verified"
        )

    if not await _global_cap(session):
        log.warning("waitlist_tope_global", limit=SIGNUPS_PER_DAY)
        raise TooManySignups(
            refusal("waitlist_form.daily_cap", locale), code="waitlist_form.daily_cap"
        )

    # The sentence was SHOWN in that same language — and it is the one the row
    # has to freeze. `served_consent` is the same call the policy endpoint makes,
    # so a language with no signed sentence stores the one it really served
    # instead of a label nobody read.
    served, consent = served_consent(locale)

    confirm_token = _new_token()
    unsubscribe_token = _new_token()
    verdict = (
        await session.execute(
            text(
                "SELECT app_waitlist_join("
                ":email, :token, :unsubscribe, :ttl, :resend, :src, :consent, :locale)"
            ),
            {
                "email": email,
                "token": _hash(confirm_token),
                "unsubscribe": _hash(unsubscribe_token),
                "ttl": CONFIRMACION_HORAS,
                "resend": REENVIO_MINUTOS,
                "src": body.source.strip()[:60],
                # The TEXT, not a version. See `aerset_domain/waitlist.py`.
                # **The one that was SERVED**, never the module constant: with two
                # signed languages those are two different strings, and storing
                # the constant would record that somebody agreed to a text the
                # page never showed them.
                "consent": consent.waitlist,
                # The language of the page that was SERVED, remembered with the row
                # (migration 0165): the confirmation, the invitation and the
                # reply the panel sends later are written in it.
                "locale": served,
            },
        )
    ).scalar_one()

    # `commit` BEFORE the e-mail, and by hand: `get_session` only commits at the
    # end, so a failure while assembling the message would take the row down
    # with it and the link we have just sent would stop existing. It is the same
    # asymmetry as in the rest of the repository — the row rules, the e-mail
    # merely tells.
    await session.commit()

    if verdict in ("nueva", "reenviada"):
        await _send_confirmation(
            email,
            confirm_token=confirm_token,
            unsubscribe_token=unsubscribe_token,
            locale=served,
        )

    # The real verdict goes to the log and NOT to the response. Nor does whether
    # the e-mail went out (`emailed`): whoever probes addresses must not learn
    # which ones are in.
    log.info("waitlist_alta", verdict=verdict, source=body.source.strip()[:60] or None)
    return State(estado="recibido")


@router.post("/confirm", response_model=State)
async def confirm(body: TokenIn, session: DbSession) -> State:
    """Confirms. Idempotent: clicking twice says «ya estaba», not «no vale»."""
    state = (
        await session.execute(
            text("SELECT app_waitlist_confirm(:t)"), {"t": _hash(body.token.strip())}
        )
    ).scalar_one()
    log.info("waitlist_confirmacion", state=state)
    return State(estado=state)


@router.post("/unsubscribe", response_model=State)
async def unsubscribe(body: TokenIn, session: DbSession) -> State:
    """Unsubscribes. Idempotent, and its token never expires."""
    state = (
        await session.execute(
            text("SELECT app_waitlist_unsubscribe(:t)"), {"t": _hash(body.token.strip())}
        )
    ).scalar_one()
    log.info("waitlist_baja", state=state)
    return State(estado=state)


# --- The Van Westendorp survey (issue #176) -----------------------------------


class UnreadableAnswer(Coded, DomainError):
    """A price that cannot be read is refused OUT LOUD, never silently nulled.

    Same rule as the repair-cost field (DESIGN.md): `num()`-style helpers that
    answer `null` to `184,50` make the screen claim it saved something it did
    not. Incoherent numbers are a different matter and are stored with a mark —
    this error is only for input nobody can parse.
    """

    status_code = 422
    title = "Invalid answer"


class SurveyIn(BaseModel):
    """Prices travel as STRINGS because people type them with a comma.

    The form uses `type="text"` + `inputmode="decimal"` (native constraints
    block the whole form, per the repo rule), so `12,50` is a normal answer and
    `Number()`-shaped parsing would eat it. The server parses both separators
    and rejects what it cannot read, naming the question.
    """

    token: str = Field(max_length=200)
    price_too_expensive: str = Field(max_length=20)
    price_expensive: str = Field(max_length=20)
    price_bargain: str = Field(max_length=20)
    price_too_cheap: str = Field(max_length=20)
    bills_with_drone: str = Field(max_length=20)
    crew_mode: str = Field(max_length=20)
    jobs_per_month: str = Field(max_length=20)


#: numeric(8,2) holds up to 999.999,99 — anything above is a typo, not a price.
_MAX_PRICE = 999_999.99


def _price(raw: str, field: str) -> float:
    """Reads `12,50`, `12.50` and `12`. Refuses everything else, out loud."""
    cleaned = raw.strip().replace("€", "").strip().replace(",", ".")
    try:
        value = float(cleaned)
    except ValueError:
        raise UnreadableAnswer(
            f"No hemos podido leer el precio de «{PREGUNTAS_PRECIO[field]}». "
            "Escríbelo en números, por ejemplo 12,50.",
            code="waitlist_survey.price_unreadable",
        ) from None
    if value < 0 or value > _MAX_PRICE:
        raise UnreadableAnswer(
            f"El precio de «{PREGUNTAS_PRECIO[field]}» tiene que estar entre 0 y un número razonable.",
            code="waitlist_survey.price_out_of_range",
        )
    return round(value, 2)


def _segment(raw: str, field: str) -> str:
    """The closed vocabulary lives in the domain; the CHECK is the backstop."""
    question, options = PREGUNTAS_SEGMENTO[field]
    value = raw.strip()
    if value not in options:
        raise UnreadableAnswer(
            f"Elige una opción para «{question}».", code="waitlist_survey.option_required"
        )
    return value


@router.post("/survey", response_model=State)
async def submit_survey(body: SurveyIn, session: DbSession) -> State:
    """One optional answer per signup, and only for whoever CONFIRMED.

    The credential is the confirmation token — the same proof-of-mailbox the
    double opt-in already established — so there is nothing to rate-limit
    beyond what the token itself bounds: one row per signup, first answer wins
    (`ON CONFLICT DO NOTHING` in `app_waitlist_survey_submit`, migration 0073).

    Incoherence does NOT block: the function stores the row with its mark. What
    does get a 422 is input that cannot be read at all — see `UnreadableAnswer`.
    """
    prices = {field: _price(getattr(body, field), field) for field in PREGUNTAS_PRECIO}
    segments = {field: _segment(getattr(body, field), field) for field in PREGUNTAS_SEGMENTO}

    state = (
        await session.execute(
            text(
                "SELECT app_waitlist_survey_submit("
                ":t, :too_expensive, :expensive, :bargain, :too_cheap, :bills, :crew, :jobs)"
            ),
            {
                "t": _hash(body.token.strip()),
                "too_expensive": prices["price_too_expensive"],
                "expensive": prices["price_expensive"],
                "bargain": prices["price_bargain"],
                "too_cheap": prices["price_too_cheap"],
                "bills": segments["bills_with_drone"],
                "crew": segments["crew_mode"],
                "jobs": segments["jobs_per_month"],
            },
        )
    ).scalar_one()
    # The verdict travels back to the page — the caller holds the token, so
    # telling them the row's state reveals nothing they could not learn by
    # clicking the confirm button. No prices in the log: it is a request body.
    log.info("waitlist_encuesta", state=state)
    return State(estado=state)


# --- The e-mail --------------------------------------------------------------


def _links(
    confirm_token: str, unsubscribe_token: str, *, locale: Locale = DEFAULT_LOCALE
) -> tuple[str, str]:
    """The two addresses in the e-mail, in the language the form was read in.

    `PUBLIC_SITE_URL` already exists in the shared ConfigMap and the web reads
    it too; it is declared in `Settings` so the API can use it without touching
    infrastructure. Its default value is a laptop's, and that is why the real
    e-mail only goes out from an environment where that key is set.

    **The prefix comes from a registry and is not composed** (issue #226,
    `aerset_domain.public_links`), and the reason has not changed even though
    the answer has. When the registry was written the two addresses did NOT both
    exist in every language: the unsubscribe page had an English twin and the
    confirmation page deliberately did not, because it paints the research
    instrument of #176 — so this function returned an English unsubscribe link
    and a Spanish confirm link to the same English reader, on purpose, since a
    prefix invented for a page nobody wrote is a 404 at the end of the one mail
    the whole double opt-in rests on.

    **The owner ruled on that page on 2026-08-21** — English page, Spanish
    instrument, labelled — so both links now come back in the reader's language.
    Not one line of this function moved for that, which is the property the
    registry was built to have: what changed is a set in
    `public_links.TRANSLATED_PATHS`, crossed by `test_public_link_paths.py`
    against the TypeScript list and against the files under `pages/en/`.
    """
    base = get_settings().public_site_url.rstrip("/")
    confirm = localized_path(locale, WAITLIST_CONFIRM)
    unsubscribe = localized_path(locale, WAITLIST_UNSUBSCRIBE)
    return (
        f"{base}{confirm}?t={confirm_token}",
        f"{base}{unsubscribe}?t={unsubscribe_token}",
    )


async def _send_confirmation(
    email: str,
    *,
    confirm_token: str,
    unsubscribe_token: str,
    locale: Locale = DEFAULT_LOCALE,
) -> None:
    """Sends the e-mail. It never raises: the row is already written.

    A failure here leaves somebody signed up and unable to confirm, which is
    fixed by filling the form in again once the fifteen minutes are up. A
    `raise` would make the API answer 500 to a form that did store the row.
    """
    settings = get_settings()
    mailer = build_mailer(
        settings.mail_backend,
        region=settings.mail_region,
        sender=settings.mail_sender,
        configuration_set=settings.mail_configuration_set,
    )
    try:
        confirm_link, unsubscribe_link = _links(confirm_token, unsubscribe_token, locale=locale)
        message = build_waitlist_confirm_email(
            to=email,
            confirm_url=confirm_link,
            unsubscribe_url=unsubscribe_link,
            locale=locale,
        )
    except Exception as exc:  # pragma: no cover — the builder cannot raise
        log.error("waitlist_mail_render_failed", error=str(exc)[:200])
        return
    await mailer.send(message)


def build_waitlist_confirm_email(
    *,
    to: str,
    confirm_url: str,
    unsubscribe_url: str,
    locale: Locale = DEFAULT_LOCALE,
) -> Message:
    """«¿Es tuya esta dirección?» — the e-mail that turns a signup into a signup.

    It says three things and nothing more: what somebody with this address asked
    for, what happens if they confirm it and what happens if it was not them.

    ## The third one is what justifies the whole e-mail

    Anybody can type somebody else's address into a public form. So this message
    has to work for two readers at once: whoever has just signed up and is
    expecting a link, and whoever has done nothing and is looking at an e-mail
    from us they never asked for. For the second one «ignóralo» is no use: what
    is of use is a button that takes them out of here for ever, and that is
    `unsubscribe_url`.

    ## Confirming is a button and unsubscribing is a link: the asymmetry is the decision

    The confirmation link does NOT confirm on its own — it leads to a page with
    a button. The antivirus scanners of many mailboxes follow every link in an
    incoming e-mail, so a `GET` that confirmed would leave the confirmation in a
    robot's hands, and a confirmation a robot can give does not prove the one
    thing this double round trip exists to prove: that there is a person in that
    mailbox who wants this.

    The unsubscribe one DOES act on the click. If a scanner presses it,
    somebody stops receiving an e-mail they may have wanted: they sign up again.
    The other way round there is no recovery. **The two failures do not cost the
    same, so the two links do not work the same way.**

    No `Reply-To`: the sender is `no-reply@` and no answer is asked for here.
    Asking for one and not collecting it would be worse than not asking — same
    rule as in `build_invite_email`.
    """
    written_in = mail_locale(locale)
    copy = mail_messages(written_in)
    t = copy.waitlist_confirm

    body = t.plain_body.format(
        to=to,
        confirm=confirm_url,
        unsubscribe=unsubscribe_url,
        signature=copy.shell.plain_signature_ascii,
    )

    # `paragraph` and `note` receive HTML as it comes because the copy carries
    # markup of its own. The address is NOT copy: it comes from a public form
    # and `EMAIL_RE` does not forbid `<`, so it is escaped here.
    to_html = escape(to)
    unsubscribe_html = escape(unsubscribe_url, quote=True)
    content = "".join(
        [
            paragraph(t.html_intro.format(to=to_html)),
            button(href=confirm_url, label=t.button),
            paragraph(t.html_nothing_kept),
            paragraph(t.html_once),
            note(t.note.format(unsubscribe=unsubscribe_html)),
        ]
    )

    html = shell(
        preheader=t.preheader,
        kicker=f"01 · {t.kicker}",
        title=t.title,
        content=content,
        locale=written_in,
    )
    subject = t.subject
    return Message(
        to=to,
        subject=subject,
        body=body,
        html=html,
        # The mail client's native button, on top of the link in the body. See
        # `Message.list_unsubscribe`: a spam complaint costs the whole domain,
        # an unsubscribe costs one row.
        list_unsubscribe=unsubscribe_url or None,
    )
