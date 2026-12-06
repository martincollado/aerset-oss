# SPDX-License-Identifier: AGPL-3.0-or-later
"""The community job board: the whole policy, in one place (issue #231, F1).

A studio publishes that a concrete shoot needs a pilot; pilots registered on the
platform apply; if the offerer picks somebody, the two sides get each other's
contact details and the shoot's exact detail. The design is
`docs/decisiones/bolsa-empleo-dossier.md` and the five owner decisions are the
comments of the issue. This module is the PURE half: vocabularies, the state
machine, the retention deadlines and the copy. The frontier is migration 0093
and the routes are `aerset_api/routes/job_board.py`.

## Publication by COPY, and the snapshot is born without the pin

`job_postings` is not a view over `shoots`: it is a row of its own with the
handful of operational facts a pilot needs to decide whether to show up, copied
explicitly at publication time. Everything else — the client, the crew, the
engine's verdict — never leaves the studio through this door. Two of those
absences are owner decisions and they are the reason the snapshot is safe by
CONSTRUCTION rather than by a filter somebody has to remember:

- **No coordinates and no place name.** The zone is the autonomous community and
  nothing narrower (decision 1). There is no column to hide when serving, so no
  route can leak one.
- **No exact schedule.** The posting carries the WORKLOAD as a summary
  (`work_hours`, «trabajo de X horas»); the start and end times travel only in
  the reveal, to the chosen candidate (decision 2). This departs from §1.2 of the
  dossier, which listed `start_time`/`end_time` as publishable, and the owner's
  decision is what moved them: a date plus an exact window plus a province is
  most of the pin back again.

## The engine's verdict is never published, and that is rule #223

`permit_requests` says what paperwork this flight needs — publishing it in front
of a third party is asserting the legality of somebody else's flight. What the
posting carries instead are the offerer's REQUIREMENTS (`required_slots`), taken
from the dossier's own slot vocabulary so that the posting and the candidate's
projection speak the same language and can be crossed without translating. The
printed verb is always «pide», never «necesita» and never «exige la norma».

## The declared hours are DECLARED, and they say so in their own value

There is no per-person flight time in this product and there cannot be one today:
`flights` has no column pointing at a person (dossier §2.2, measured). So the
candidate declares a BAND, it is labelled as declared, and the detail of the
logbook — flights, dates, tracks — never travels. `DECLARED_HOURS_LABEL` is
served next to the number and not in a footnote, which is the difference between
a claim this product can host and a measurement it would be inventing.

## The state is DERIVED from an append-only event log

`job_application_events` is the only writer of what happened to an application,
and the reason is mechanical rather than aesthetic: RLS is per ROW and column
privileges are per ROLE, and there is a single application role, so
«this column, this side» cannot be expressed. Granting `UPDATE (withdrawn_at,
decision)` would let the offerer withdraw somebody else's application and the
candidate mark themselves as accepted. With an event log, the `kind` and the
frontier travel PAIRED inside the same `WITH CHECK`. See migration 0093.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta
from enum import StrEnum

from aerset_domain.dossier import (
    OPERATOR_SLOT,
    PERSONAL_SLOTS,
    SLOT_LABEL,
    STS_SLOTS,
    DocumentSlot,
)
from aerset_domain.enums import Environment, OperationType
from aerset_domain.errors import Coded, ValidationFailed
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.messages import job_board_messages, quota_messages, refusal


class InvalidJobBoard(Coded, ValidationFailed):
    """A refusal of the board's own vocabulary — the `job_board` family.

    Issue **#226**, appendix F5, and the bite `test_error_codes.py` had written
    down as `STILL_UNKEYED_WITH_REASON` since 2026-08-25: eleven raise sites
    whose only identifier was a Spanish sentence, ten of them here and one in
    `aerset_api/routes/job_board.py`.

    **One family and not two**, although the sites split between publishing a
    posting and configuring a job alert: the frontier is the same thing — the
    board's vocabulary of zones, operation types, requestable papers and declared
    hours — and it is the same vocabulary on both sides on purpose (see section
    10). Two prefixes would say a region means one thing in a posting and another
    in an alert, when the whole reason the alert reuses `REGIONS` is that it does
    not.

    The reasons still separate the two sides where the SENTENCE separates them:
    `unknown_region` explains what a posting publishes, `unknown_alert_region`
    explains what an alert filters by, and they are two conditions with two keys.
    """


# ---------------------------------------------------------------------------
# 1 · The zone: autonomous communities, and only those
# ---------------------------------------------------------------------------

#: The nineteen autonomous communities, in the INE long form.
#:
#: **This is a COPY of `SPAIN_REGIONS` (`apps/web/src/lib/forms.ts`) and not a
#: second vocabulary**, and the copy is unavoidable in this direction: that file
#: is TypeScript, `shared-domain` may not import from `apps/*`, and a migration
#: may not import from the domain either. So the same nineteen strings are
#: written in three places — there, here, and in the `CHECK` of 0093 — and what
#: stops them parting is `test_job_zone_vocabulary.py`, which reads all three and
#: crosses them value by value and in order. It is exactly the discipline of
#: `test_document_categories.py`, and it was chosen over the alternatives for the
#: reason that file states: a vocabulary the screen and the database disagree
#: about produces rows nobody can see, with no error anywhere.
#:
#: **Why the community and not the province** (owner decision, 2026-08-17): the
#: 53 provinces are not in this repository — migration 0053 says so in as many
#: words — so choosing them meant writing a list nobody has checked, while these
#: nineteen already back the MIR form and are already crossed against a
#: government dropdown. The dossier recommended provinces; the owner chose the
#: existing vocabulary, and the price is written down in §1.3: Andalucía is
#: 87.000 km², so the zone tells somebody which region rather than whether the
#: drive is worth it.
REGIONS: tuple[str, ...] = (
    "Andalucía",
    "Aragón",
    "Asturias, Principado de",
    "Balears, Illes",
    "Canarias",
    "Cantabria",
    "Castilla y León",
    "Castilla - La Mancha",
    "Cataluña",
    "Comunitat Valenciana",
    "Extremadura",
    "Galicia",
    "Madrid, Comunidad de",
    "Murcia, Región de",
    "Navarra, Comunidad Foral de",
    "País Vasco",
    "Rioja, La",
    "Ceuta",
    "Melilla",
)

#: `job_postings.region` is `varchar(100)`. A longer value travels all the way to
#: PostgreSQL and comes back as a 500 (`StringDataRightTruncationError`), which
#: is the trap of `test_portfolio_limits.py`. Pinned by the vocabulary test.
REGION_COLUMN_WIDTH = 100


# ---------------------------------------------------------------------------
# 2 · Who flies under whose registration
# ---------------------------------------------------------------------------


class OperatedBy(StrEnum):
    """Under whose UAS operator registration this flight goes.

    `PLATFORM` exists in the vocabulary and is NOT offerable, which is issue
    #157's lesson applied the other way round: retiring the screen is not
    retiring the door. So the value is in the database `CHECK` — putting only two
    there would cost a migration over a `CHECK`ed column of a `FORCE`d table the
    day it is switched on, for no value today — the form never offers it
    (`OFFERABLE_OPERATED_BY`), and the SERVER refuses it on its own with a 422
    that says why.
    """

    #: The offering studio flies under its own registration. The normal case.
    PRODUCTION_COMPANY = "PRODUCTORA"
    #: The pilot brings their own operator registration and flies under it.
    PILOT = "PILOTO"
    #: Aerset as the operator. Not offerable — see `check_operated_by` and the
    #: catalogue entry `job_board.platform_is_not_an_operator`.
    PLATFORM = "PLATFORM"


#: The two a form may offer. The dropdown is built from THIS, never from the enum.
OFFERABLE_OPERATED_BY: tuple[OperatedBy, ...] = (
    OperatedBy.PRODUCTION_COMPANY,
    OperatedBy.PILOT,
)


def check_operated_by(value: str, locale: Locale = DEFAULT_LOCALE) -> OperatedBy:
    """The server's own door, independent of any form.

    `job_board.platform_is_not_an_operator` is the sentence that was the constant
    `PLATFORM_IS_NOT_AN_OPERATOR` until #236 keyed this family, and it is part of
    the decision rather than decoration: whoever reads it went looking for it. It
    states a fact about US and never a rule of the norm, which is why it survives
    `test_no_promises.py` in both languages.
    """
    try:
        chosen = OperatedBy(value)
    except ValueError:
        raise InvalidJobBoard(
            refusal("job_board.unknown_operated_by", locale, value=value),
            code="job_board.unknown_operated_by",
        ) from None
    if chosen not in OFFERABLE_OPERATED_BY:
        raise InvalidJobBoard(
            refusal("job_board.platform_is_not_an_operator", locale),
            code="job_board.platform_is_not_an_operator",
        )
    return chosen


#: The two operational vocabularies the posting COPIES from the shoot, reused
#: rather than redefined: they are the same fact about the same flight, and a
#: second list of «what kind of surroundings» would be a board that filters by
#: words the studio never wrote.
PUBLISHABLE_OPERATION_TYPES: tuple[str, ...] = tuple(t.value for t in OperationType)
PUBLISHABLE_ENVIRONMENTS: tuple[str, ...] = tuple(e.value for e in Environment)


def check_operation_type(value: str | None, locale: Locale = DEFAULT_LOCALE) -> str | None:
    """`None` is a legitimate answer: a posting need not say how it is flown."""
    if value is None:
        return None
    if value not in PUBLISHABLE_OPERATION_TYPES:
        raise InvalidJobBoard(
            refusal("job_board.unknown_operation_type", locale, value=value),
            code="job_board.unknown_operation_type",
        )
    return value


def check_environment(value: str | None, locale: Locale = DEFAULT_LOCALE) -> str | None:
    """The kind of surroundings, which is a CATEGORY and not a place (dossier §1.2)."""
    if value is None:
        return None
    if value not in PUBLISHABLE_ENVIRONMENTS:
        raise InvalidJobBoard(
            refusal("job_board.unknown_environment", locale, value=value),
            code="job_board.unknown_environment",
        )
    return value


def check_region(value: str, locale: Locale = DEFAULT_LOCALE) -> str:
    """The zone, and the only geography this board publishes."""
    if value not in REGIONS:
        raise InvalidJobBoard(
            refusal("job_board.unknown_region", locale, value=value),
            code="job_board.unknown_region",
        )
    return value


# ---------------------------------------------------------------------------
# 3 · What a posting may ASK FOR
# ---------------------------------------------------------------------------

#: The requestable document slots, DERIVED from the dossier's vocabulary.
#:
#: Derived and not written out, because the posting and the candidate's
#: projection have to be crossable without translating: what a posting asks for
#: is the same `(category, kind)` pair that `DOCUMENTS_BY_RULE` uses to turn a
#: rule the engine fired into a paper. The four groups, and why each is in:
#:
#: - `PERSONAL_SLOTS` — the papers that accredit a PERSON and travel with
#:   them (A1/A3, A2, radio operator, the unspecified qualification).
#: - The insurance, which is the proof of `INSURANCE_RC` and the second thing
#:   anybody asks a freelance for.
#: - `OPERATOR_SLOT`, which is what makes `operated_by = PILOTO` possible
#:   at all: a pilot who is to fly under their own number needs their own
#:   registration.
#: - `STS_SLOTS`, the operational declarations, because a specific-category
#:   shoot is exactly the one that asks for them.
#:
#: What is NOT here is deliberate: the operations manual and the safety study are
#: the OPERATOR's paperwork, not a hired pilot's, and `OTHER`/`UNCLASSIFIED` are
#: not askable — asking for «un documento sin clasificar» is not a requirement.
REQUESTABLE_SLOTS: frozenset[DocumentSlot] = frozenset(
    PERSONAL_SLOTS | {("PILOT", "INSURANCE"), OPERATOR_SLOT} | STS_SLOTS
)

#: A slot travels as one string, because it lives in a `text[]` column and in a
#: JSON body. The separator is a colon and never a dash: `PILOT_TRAINING_A1_A3`
#: already carries underscores and dashes read as part of a name.
SLOT_SEPARATOR = ":"


def slot_key(slot: DocumentSlot) -> str:
    """`("PILOT", "INSURANCE")` → `"PILOT:INSURANCE"`."""
    return SLOT_SEPARATOR.join(slot)


def parse_slot(key: str, locale: Locale = DEFAULT_LOCALE) -> DocumentSlot:
    """The inverse, refusing anything that is not a requestable slot.

    Refusing here rather than at the `CHECK` is the courtesy half: the database
    would answer an `IntegrityError`, i.e. a 500 with constraint vocabulary in
    it, on a form field somebody just filled in.
    """
    category, _, kind = key.partition(SLOT_SEPARATOR)
    slot = (category, kind)
    if slot not in REQUESTABLE_SLOTS:
        raise InvalidJobBoard(
            refusal("job_board.unknown_required_slot", locale, value=key),
            code="job_board.unknown_required_slot",
        )
    return slot


def slot_label(key: str, locale: Locale = DEFAULT_LOCALE) -> str:
    """The name of a slot, taken from the dossier's own table.

    One vocabulary, one set of labels: a second table of names is how the studio
    and the board end up calling the same paper two things.

    **The DEFAULT locale answers out of `dossier.SLOT_LABEL` and not out of the
    catalogue**, and that direction is deliberate: the dossier's table is the
    original and `messages.JobBoardMessages.slots` is a copy of it that
    `test_job_board_messages.py` crosses byte for byte. Reading the copy for
    Spanish would make the cross compare the catalogue with itself.

    Any other language comes out of the catalogue, which is the only place a
    second language exists at all. It falls back to the Spanish name rather than
    to a blank: `PostingOut.required_labels` is served in the default language on
    purpose — no screen prints it — and a hole there would be a hole in a list
    somebody may still be reading.
    """
    spanish = SLOT_LABEL.get(parse_slot(key, locale), key)
    if locale == DEFAULT_LOCALE:
        return spanish
    return job_board_messages(locale).slots.get(key, spanish)


#: The sentence a posting's requirements are printed with. The verb is the
#: offerer's and the subject is the offerer: rule #223 means this product never
#: says the norm demands anything of anybody.
REQUIREMENTS_PREFIX = "Este estudio pide"


# ---------------------------------------------------------------------------
# 4 · The declared flight hours
# ---------------------------------------------------------------------------


class DeclaredHours(StrEnum):
    """A band, never a number, and never the logbook (owner decision 2).

    Bands and not a free integer for two reasons that point the same way. The
    honest one: this is unverifiable either way, and a band says so by its shape
    — «más de 500» is a claim, «517» looks like a measurement and is not one. The
    structural one: the exact figure would be a second, finer identifier of a
    person on a public board, next to a region and a date.

    **The detail of the logbook never travels**: not the flights, not the dates,
    not the tracks. What a posting sees is this value and the label beside it.
    """

    UNDER_50 = "MENOS_50"
    FROM_50 = "DE_50_A_200"
    FROM_200 = "DE_200_A_500"
    OVER_500 = "MAS_500"


#: What each band reads as. The label of the value, not a judgement of it.
DECLARED_HOURS_TEXT: dict[DeclaredHours, str] = {
    DeclaredHours.UNDER_50: "menos de 50 horas",
    DeclaredHours.FROM_50: "entre 50 y 200 horas",
    DeclaredHours.FROM_200: "entre 200 y 500 horas",
    DeclaredHours.OVER_500: "más de 500 horas",
}

#: **Beside the number, never in a footnote.** This product knows how to tell a
#: claim from a measurement — it does it with `equipment.specs_source` and with
#: `flights.log_source` — and the whole of decision 2 is that the distinction is
#: readable at a glance.
DECLARED_HOURS_LABEL = "declaradas por quien se postula, no verificadas por Aerset"


def declared_hours_text(band: str | None, locale: Locale = DEFAULT_LOCALE) -> str | None:
    """The full sentence, or `None` when nothing was declared.

    `None` is «no lo ha dicho» and it is served as a gap with its reason, never
    as a zero: a zero here would read as «no tiene horas», which is a claim
    nobody made.
    """
    if band is None:
        return None
    try:
        chosen = DeclaredHours(band)
    except ValueError:
        raise InvalidJobBoard(
            refusal("job_board.unknown_declared_hours", locale, value=band),
            code="job_board.unknown_declared_hours",
        ) from None
    return f"{DECLARED_HOURS_TEXT[chosen]} ({DECLARED_HOURS_LABEL})"


# ---------------------------------------------------------------------------
# 5 · The posting's life cycle
# ---------------------------------------------------------------------------


class PostingStatus(StrEnum):
    """`draft → published → closed | filled | expired`.

    - `draft` is the initial state because copying a shoot into a posting is a
      screen with decisions (what is published, what is asked for), not a button.
    - `filled` is written by the system on accepting, never by the offerer. It is
      the only thing that separates it from `closed`, and the distinction is what
      makes «cuántos anuncios encuentran piloto» answerable.
    - `expired` is written by the WORKER and not derived when serving. A state
      that only exists while somebody looks at it is a state the aggregate
      queries never see.
    """

    DRAFT = "draft"
    PUBLISHED = "published"
    CLOSED = "closed"
    FILLED = "filled"
    EXPIRED = "expired"


#: The states a posting is over in. Used by the retention sweep and by the board.
FINISHED_STATUSES: frozenset[PostingStatus] = frozenset(
    {PostingStatus.CLOSED, PostingStatus.FILLED, PostingStatus.EXPIRED}
)

#: A published posting is NOT edited: it is closed and published again.
#:
#: It is the other half of «publication by copy». If the snapshot can be edited
#: afterwards, whoever applied did so against something that no longer exists,
#: and the application they sent stops meaning anything. Said on the publishing
#: screen, and enforced by the route.
#:
#: **DERIVED since the i18n audit of 2026-10-31 (#521)**, like `CANNOT_PUBLISH_YET`
#: below: the sentence lives in the refusal catalogue in both languages
#: (`job_board.published_is_frozen`), because the route refuses with it in the
#: reader's language, and this name stays as the DEFAULT-language text that
#: `test_job_board.py` pins its properties on. Written out here again it would be
#: the second copy.
NO_EDITING_ONCE_PUBLISHED = refusal("job_board.published_is_frozen", DEFAULT_LOCALE)

#: How long a posting stays up when nobody says otherwise.
#:
#: Sixty days, capped at the shoot's own date — whichever comes first. A posting
#: for a shoot that already happened is noise, and a board is worth what its
#: density of LIVE postings is worth.
PUBLICATION_WINDOW_DAYS = 60


def expiry_for(flight_date: date, published_on: date, requested: date | None = None) -> date:
    """The expiry a posting is published with. Always a real date in the column.

    Computed at publication rather than compared when serving, which is what lets
    the worker's sweep be a date comparison and lets `expires_on` be a fact a
    screen can print. `requested` may only bring it FORWARD: an offerer can say
    «this closes on Friday», never «this one stays up for a year».
    """
    ceiling = min(flight_date, published_on + timedelta(days=PUBLICATION_WINDOW_DAYS))
    if requested is None:
        return ceiling
    return min(requested, ceiling)


# ---------------------------------------------------------------------------
# 6 · The application's life cycle
# ---------------------------------------------------------------------------


class EventKind(StrEnum):
    """What can happen to an application. Append-only, one row per fact.

    The frontier travels PAIRED with the value in the policy of 0093: `seen` and
    `rejected` are the offerer's, `withdrawn` is the candidate's, and `accepted`
    is written by nobody directly — only by `app_job_application_accept`, because
    accepting is the one act that crosses the frontier.
    """

    SEEN = "seen"
    WITHDRAWN = "withdrawn"
    REJECTED = "rejected"
    ACCEPTED = "accepted"


#: What the offerer may write with an ordinary `INSERT`. Mirrored in the policy.
OFFERER_EVENTS: frozenset[EventKind] = frozenset({EventKind.SEEN, EventKind.REJECTED})
#: And the candidate's, which is exactly one.
CANDIDATE_EVENTS: frozenset[EventKind] = frozenset({EventKind.WITHDRAWN})


class ApplicationState(StrEnum):
    """The DERIVED state. There is no status column and there must not be one."""

    SENT = "sent"
    SEEN = "seen"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


#: Highest wins. Written once, here, and painted by both screens.
#:
#: `withdrawn` beats `accepted` on purpose: a pilot who can no longer go has to
#: be able to say so, and the state has to show it. What withdrawing does NOT
#: undo is a reveal that already happened — what somebody has read cannot be
#: taken back — and that is said ON ACCEPTING, which is when it is useful, not on
#: withdrawing. Same lesson as sharing an assistant conversation (#197).
STATE_PRECEDENCE: tuple[tuple[EventKind, ApplicationState], ...] = (
    (EventKind.WITHDRAWN, ApplicationState.WITHDRAWN),
    (EventKind.ACCEPTED, ApplicationState.ACCEPTED),
    (EventKind.REJECTED, ApplicationState.REJECTED),
    (EventKind.SEEN, ApplicationState.SEEN),
)

#: What each state reads as, for both sides of the board.
STATE_TEXT: dict[ApplicationState, str] = {
    ApplicationState.SENT: "enviada",
    ApplicationState.SEEN: "vista",
    ApplicationState.ACCEPTED: "aceptada",
    ApplicationState.REJECTED: "rechazada",
    ApplicationState.WITHDRAWN: "retirada",
}


def state_of(kinds: Iterable[str]) -> ApplicationState:
    """Fold an application's events into its state. Order of arrival is irrelevant."""
    present = {str(k) for k in kinds}
    for kind, state in STATE_PRECEDENCE:
        if kind.value in present:
            return state
    return ApplicationState.SENT


#: The states in which an application is over and nothing more can be written.
DECIDED_STATES: frozenset[ApplicationState] = frozenset(
    {ApplicationState.ACCEPTED, ApplicationState.REJECTED, ApplicationState.WITHDRAWN}
)


# ---------------------------------------------------------------------------
# 7 · The candidate's projection: opt-in, and a snapshot per application
# ---------------------------------------------------------------------------


class Provenance(StrEnum):
    """Where the expiry date of an archived paper comes from.

    It is projected, never REQUIRED. Demanding `confirmed = true` would demand an
    act this product has never asked anybody for — nothing in the studio forces
    confirming a document, and the typical candidate is on Gratis, where there is
    no automatic reading at all. So the distinction is shown and the door stays
    open (dossier §2.3).
    """

    CONFIRMED = "confirmada_por_su_titular"
    READ = "leida_automaticamente"
    TYPED = "tecleada"


#: Where a provenance's words live, by KEY. The words themselves are the
#: interface's and are in `messages.JobBoardMessages` — this is the mapping
#: between the domain's enum and the catalogue's field, written once so the
#: sentence below does not carry three `if`s.
_PROVENANCE_FIELD: dict[Provenance, str] = {
    Provenance.CONFIRMED: "provenance_confirmed",
    Provenance.READ: "provenance_read",
    Provenance.TYPED: "provenance_typed",
}


def provenance_of(confirmed: bool, ocr_status: str | None) -> Provenance:
    """Confirmed beats read, read beats typed. Never a verdict, only a source."""
    if confirmed:
        return Provenance.CONFIRMED
    if (ocr_status or "").upper() == "DONE":
        return Provenance.READ
    return Provenance.TYPED


def credential_sentence(
    slot: str,
    expires_on: date | None,
    provenance: Provenance | None,
    locale: Locale = DEFAULT_LOCALE,
) -> str:
    """What is printed beside an archived paper. Describes a file, never judges it.

    «tiene archivado un documento en la ranura Competencia A2 que declara caducar
    el 30/04/2027, fecha confirmada por su titular». Never «cumple», never «está
    en regla», never «acreditado»: that is a verdict about a third party and
    `test_no_promises.py` catches it if it is ever written — in BOTH languages
    since the frontier phase of #226, because the eleven Spanish constructions
    could never match «is qualified».

    **The reader is not always the person this describes.** The candidate sees it
    once, on the applying screen; the OFFERER reads it on every application they
    weigh up, and they are a different person with their own account language. So
    the `locale` is the READER's and it is threaded from `Principal.locale` at
    the edge (`routes/job_board.py`), which is the F5 cable of #226 arriving
    here.

    **The default is what fails closed**, exactly as `Principal.locale`'s is: the
    call sites in production are explicit, and the default exists so that a new
    one — or a test double — lands on Spanish rather than on nothing. It is also
    what the FREEZE writes with, deliberately: see the module note above
    `slot_label`.

    `{date}` is `dd/mm/aaaa` in both languages — the convention of Spain, the UK
    and Ireland, and the same call the mails already made.
    """
    copy = job_board_messages(locale)
    # One door to a slot's name, so the sentence and the tag beside it cannot
    # end up reading out of two tables.
    label = slot_label(slot, locale)
    if provenance is None:
        return copy.credential_absent.format(slot=label)
    words = getattr(copy, _PROVENANCE_FIELD[provenance])
    if expires_on is None:
        return copy.credential_no_expiry.format(slot=label, provenance=words)
    return copy.credential_with_expiry.format(
        slot=label, date=expires_on.strftime("%d/%m/%Y"), provenance=words
    )


#: The consent is the SENDING, with the content in front — the decision of the
#: contact page (#216) applied here. There is no checkbox: the applying screen
#: shows, field by field, exactly what is going to be copied, and the button is
#: underneath.
#:
#: **The sentence is stored with the row, byte for byte**, the way
#: `waitlist_signup` stores its consent text, because what has to be provable is
#: what that person said yes to THAT day — not what the constant says today.
def consent_sentence(*, studio: str, shares_credentials: bool, shares_hours: bool) -> str:
    """The exact sentence served to the applying screen and stored with the row."""
    parts = ["tu nombre y apellidos"]
    if shares_credentials:
        parts.append(
            "el ESTADO de los documentos que pide este anuncio (la ranura, si caduca "
            "y de dónde sale esa fecha), nunca los PDF ni sus números"
        )
    if shares_hours:
        parts.append(f"tu banda de horas de vuelo, {DECLARED_HOURS_LABEL}")
    listed = ", ".join(parts[:-1]) + " y " + parts[-1] if len(parts) > 1 else parts[0]
    return (
        f"Al enviar esta candidatura, {studio} verá {listed}. Se copia ahora y se "
        "queda como está: cambiar tus documentos después no cambia lo enviado. "
        "Puedes retirar la candidatura, y entonces deja de verse."
    )


#: What retiring a candidacy cannot undo, said ON ACCEPTING because that is when
#: it is useful. Lesson of #197: the warning goes where the irreversible act is.
REVEAL_IS_NOT_REVERSIBLE = (
    "Al aceptar se comparten los contactos de las dos partes y el detalle exacto del "
    "rodaje: el punto, el sitio y la franja horaria. Lo que la otra persona ya haya "
    "leído no se puede retirar."
)


# ---------------------------------------------------------------------------
# 7 bis · The advert's PUBLIC facts, frozen into the application (migration 0104)
# ---------------------------------------------------------------------------
#
# ## The gap this closes, and it is F2's own words
#
# An application is read by its AUTHOR (`job_applications_lectura`, the `OR`) but
# a posting is readable only while it is `published`, or by the studio that owns
# it. So the instant an advert is filled, closed or expires, the person who
# applied to it stops being able to read what it said: the row survives and its
# context does not, and `/studio/bolsa/candidaturas` prints «este anuncio ya no
# está publicado» over an application whose whole point was the advert.
#
# **The decision is to FREEZE, not to widen the read policy.** Widening it would
# hand whoever applied a permanent read of a live row, which is a different
# promise from the one the product made: what is owed to a candidate is what they
# SAW when they applied. It is the same argument the frozen projection already
# makes in the other direction — the offerer sees what was sent that day, not
# what the candidate's documents say today — and the two halves now match.
#
# ## Exactly what the BOARD shows, and not one field more
#
# These seven are the fields of a board card (`/studio/bolsa`, the `<li>`), which
# is the definition of «public» that does not need maintaining: anybody with a
# session already reads them about every published advert. What is NOT here is
# everything the snapshot never had (no `lat`, no `lon`, no place name, no exact
# window — owner decisions 1 and 2, and those columns do not exist) plus the two
# fields the API serves ONLY to the offering studio: `applications` and
# `source_shoot_id`, which is an internal identifier the dossier files under
# «nunca». Migration 0104 turns that «not one field more» into a `CHECK` rather
# than a rule somebody remembers.
#
# ## Retention: they live exactly as long as the row, and no new deadline
#
# The ninety-day rule that EMPTIES a `jsonb` is the REVEAL's (owner decision 4),
# and it is about contact details and a pin — the most sensitive thing this
# feature stores and the one with the shortest useful life. These are public
# board facts about a shoot that has already happened: keeping them costs the
# candidate nothing and losing them puts the row back in the callejón this exists
# to close. So they are covered by the deadlines the row already has — thirty
# days after a withdrawal, three hundred and sixty five after the posting
# finishes, and the cascade takes them with it — and `job_board_sweep` gains no
# rule. `test_job_board_sweep.py` pins that the purge does NOT empty them, so the
# absence is a decision rather than an omission.
POSTING_PUBLIC_FACTS: tuple[str, ...] = (
    "flight_date",
    "region",
    "work_hours",
    "at_night",
    "operation_type",
    "max_height_m",
    "description",
    "required_slots",
)

#: Keys a frozen snapshot may NEVER carry, mirrored by 0104's `CHECK`.
#:
#: Written here as well as in the migration because the two cannot import each
#: other and because this is the list a route would be tempted to grow: the
#: first four name columns `job_postings` does not have and must never gain, and
#: the last is the offerer-only identifier. The `CHECK` is what makes it true of
#: rows rather than of intentions.
POSTING_FACTS_FORBIDDEN_KEYS: tuple[str, ...] = (
    "lat",
    "lon",
    "place_name",
    "access_notes",
    "start_time",
    "end_time",
    "source_shoot_id",
)


def posting_facts(row) -> dict:
    """The advert's public facts, as they are the moment somebody applies.

    Takes a mapping of the posting row and picks `POSTING_PUBLIC_FACTS` out of
    it — never `**row`, which is how `source_shoot_id` would arrive one day
    somebody adds a column to the `SELECT`. Dates go out as ISO strings because
    the destination is `jsonb` and `jsonb` has no date type; the screen formats
    them with the reader's own conventions, exactly as it does for a live advert.
    """
    facts: dict = {}
    for key in POSTING_PUBLIC_FACTS:
        value = row.get(key)
        facts[key] = value.isoformat() if isinstance(value, date) else value
    return facts


# ---------------------------------------------------------------------------
# 8 · What the plan gate says
# ---------------------------------------------------------------------------

#: The 402 of publishing (owner decision 3), in advisor voice.
#:
#: It names the work rather than the rung, it does not carry an amount — the
#: price is Stripe's — and it says out loud that APPLYING is free on all four
#: plans, which is the thesis of the community and the half somebody reading a
#: 402 would otherwise not learn.
#:
#: **DERIVED since issue #226 and no longer written here.** The sentence exists
#: in two languages now (`messages.QuotaMessages.job_posting_not_in_plan`), and
#: this name stays as what it always was — the DEFAULT-language text — so the
#: properties `test_job_board.py` pins on it (it names the two plans that open
#: the door, it says applying is free, it carries no amount) keep being pinned on
#: the string the product actually answers with. Writing it out again here would
#: be the second copy: somebody improves one, and the Spanish 402 and the English
#: 402 stop saying the same thing with nothing going red.
CANNOT_PUBLISH_YET = quota_messages(DEFAULT_LOCALE).job_posting_not_in_plan


# ---------------------------------------------------------------------------
# 9 · Retention: the deadlines, with the reason each one is that number
# ---------------------------------------------------------------------------
#
# A deadline nothing executes is a promise, not a policy (#155, #216). These five
# travel as PARAMETERS into `app_platform_job_board_purge` — baked into the
# function body, changing them here would silently stop changing anything,
# because the migration is already applied — and `job_board_sweep` runs them
# daily at 05:40.

#: A draft nobody has touched. It is a client's half-done work; three months is a
#: season, and after one a draft describes a shoot that has happened.
DRAFT_KEPT_DAYS = 90

#: A finished posting and its applications. A year, which is what this repository
#: already chose for an answered `contact_message` and for the same reason: past
#: that, the trace describes a product that changed underneath it.
FINISHED_KEPT_DAYS = 365

#: A withdrawn application. Whoever withdraws is asking to be out; what is kept is
#: just enough that the offerer does not watch a row vanish with no explanation.
WITHDRAWN_KEPT_DAYS = 30

#: **The reveal: ninety days, and then the `jsonb` is EMPTIED** (owner decision
#: 4). It is the most sensitive thing this feature stores — the pin, the access
#: notes and both sides' contact details — and the one with the shortest useful
#: life: past the shoot it is worth nothing. Emptying the payload and keeping the
#: event is what preserves the ability to count acceptances without keeping the
#: data, which is the whole point of an append-only log.
REVEAL_KEPT_DAYS = 90


# ---------------------------------------------------------------------------
# 10 · Job alerts: what a PERSON asks to be told about (issue #231, F3)
# ---------------------------------------------------------------------------
#
# The criteria are of the PERSON and the sweep crosses them against the board:
# `regions` against `job_postings.region`, `operation_types` against
# `job_postings.operation_type`. So they are the SAME two vocabularies the board
# already publishes —`REGIONS` and `PUBLISHABLE_OPERATION_TYPES`— reused rather
# than redefined: a second list of «kinds of work» would be a filter over words
# the studio never wrote. The frontier and the sweep are migration 0101 and
# `apps/worker/src/aerset_worker/jobs/job_alert_sweep.py`.


def check_alert_regions(values: list[str], locale: Locale = DEFAULT_LOCALE) -> list[str]:
    """The zones an alert narrows to, refused at the door if any is not a region.

    An EMPTY list is «all of them» and is the honest default: «I did not narrow»
    and «I picked all nineteen» are one intent, and the empty set says it without
    going stale when a community is added. Refusing here rather than at the
    `CHECK` is the courtesy half — the database would answer an `IntegrityError`,
    a 500 with constraint vocabulary in it, on a form field somebody just filled.
    """
    unknown = [v for v in values if v not in REGIONS]
    if unknown:
        raise InvalidJobBoard(
            refusal("job_board.unknown_alert_region", locale, value=unknown[0]),
            code="job_board.unknown_alert_region",
        )
    return values


def check_alert_operation_types(values: list[str], locale: Locale = DEFAULT_LOCALE) -> list[str]:
    """The operation types an alert narrows to. Empty = «all of them».

    Its sentence is the SAME one `check_operation_type` answers and its key is
    not, which is the shape #236 chose on purpose: the vocabulary is one and the
    two refusals are two conditions — a posting that cannot be published and an
    alert that cannot be saved — so a single key would make a log unable to tell
    them apart. The region pair separates in the sentence as well; this one does
    not, and inventing a difference in the copy to justify the key would be the
    tail wagging the dog.
    """
    unknown = [v for v in values if v not in PUBLISHABLE_OPERATION_TYPES]
    if unknown:
        raise InvalidJobBoard(
            refusal("job_board.unknown_alert_operation_type", locale, value=unknown[0]),
            code="job_board.unknown_alert_operation_type",
        )
    return values


def check_min_notice_days(value: int | None, locale: Locale = DEFAULT_LOCALE) -> int | None:
    """«Only postings whose shoot is at least N days out.» Null = no floor.

    Refused if negative: a negative floor would silently match nothing (a shoot
    cannot be in the past and published), which is a criterion that does nothing
    dressed as one that does something.
    """
    if value is not None and value < 0:
        raise InvalidJobBoard(
            refusal("job_board.negative_min_notice", locale),
            code="job_board.negative_min_notice",
        )
    return value


#: The href a job-alert notification points at. The board is F2's screen; the
#: posting id rides so it can deep-link to the offer once that screen exists, and
#: meanwhile it lands on the board. The dedupe key is a DIFFERENT string
#: (`job:<id>`, per 0099) so that changing where the bell links never re-notifies.
def job_alert_href(posting_id: object) -> str:
    return f"/studio/bolsa/{posting_id}"


#: The dedupe key of a job-alert notice: one per (person, posting), ever. It is
#: what makes the daily sweep idempotent — the second time it sees a match, the
#: unique index `(user_id, dedupe_key)` of 0099 rejects the insert and the door
#: returns 0, so no second mail goes out. The prefix is the one 0099's header and
#: `test_user_notifications_rls.py` already use.
def job_alert_dedupe_key(posting_id: object) -> str:
    return f"job:{posting_id}"
