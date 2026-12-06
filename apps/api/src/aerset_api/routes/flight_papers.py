# SPDX-License-Identifier: AGPL-3.0-or-later
"""What was ON RECORD on the day of the flight — never what is on record today.

Issue **#244**, phase 3 of the black box (#247). `GET /v1/flights/{id}/papers`
answers one question and it is a question about the PAST: *the day this flight
was flown, what did the papers filed in Aerset say about themselves?* The
flight manual (`dossier.py`) already asks it about a shoot that has not happened
yet; this asks it about a flight that already happened, which is the harder half
because everything moves afterwards — a licence is renewed, a policy lapses, an
aircraft is sold, a crew file is renamed.

## The date, which is the whole feature

Every judgement here is made against `flights.flown_on` and against nothing else.
`dossier.assess()` is the arithmetic and it is reused rather than repeated: it
already answers valid / no-expiry-on-record / expired **as of a date**, and its
docstring gives the reason this route exists — «an insurance that is good today
does not cover a shoot next month» read backwards.

**A document with no expiry date on record is `unknown`, never `false`.** That is
the sentence #244's checklist puts first and it is the one a screen gets wrong for
free: a `bool` field defaulting to `false` turns «nobody typed the date» into «the
paper had expired», which is an accusation about somebody's own paperwork that
this product has no basis for. So the tri-state travels as `valid_on_flight_date:
true | false | null` — with `null` meaning *not established* — and every one of
the three carries `note`, the sentence that says why, with its date in it.

## The pilot is matched BY NAME, and the matching is deliberately timid

`flights.pilot_name` is free text — the module header of `routes/logbook.py`
argues why, and it is a good argument: a flight is signed by whoever typed it and
a `crew_members` row that gets renamed must not rewrite history. So there is no
foreign key to follow and the only bridge is the name.

`_folded()` is that bridge: NFKD, diacritics dropped, whitespace collapsed,
casefolded. «Lucía  Ortega» matches «LUCIA ORTEGA» and neither matches
«L. Ortega». It is not fuzzy and it must not become fuzzy: this decides whose
licence gets printed next to a flight, and a Levenshtein distance that pairs
«Ana Ruiz» with «Ana Ruz» is an attribution nobody asked for.

**Two matches attribute NOTHING**, and that is the failing-closed half. It is a
real state — two crew files for the same person, a father and a son, a duplicate
somebody has not merged — and the two honest answers are «pick one» and «say
there are two». Picking one would print a stranger's qualification under a
flight; the block therefore comes back `available: false` with both candidates
named, so whoever reads it can fix the cause rather than argue with the effect.

The checklist's «por SN del mando cuando se aprenda» is the exit from all of
this and it is not open yet: `flights.rc_sn` is on the row (0105) but nothing
maps a controller to a person, so there is nothing to join. Named here so the
next phase does not rediscover it.

## The serial numbers are TWO facts and the discrepancy is the interesting one

`equipment.serial` is what somebody typed into the inventory; `flights.aircraft_sn`
is what the aircraft wrote into its own record (0105, and `models.py` says out
loud that crossing them «is a feature, not a default»). When they differ, this is
the surface that says so: it is either another airframe or an inventory row nobody
updated, and both matter to whoever is answering for the flight. What it does not
do is decide which of the two is right.

## What this route does NOT do

- **It does not rule on legality.** Not one sentence here says a flight was
  permitted, that a pilot was entitled or that the paperwork was complete —
  #223, and the shapes of saying it are swept in two languages by
  `test_no_promises.py`. What it says is «según los documentos que constan…».
- **It does not compute the airspace context.** Zone, NOTAM, protected areas,
  weather and Kp are 57a's `flight_context` and are served by its own route; the
  flight SHEET reads that row (see `sheet_extras`) and this one does not touch it.
- **It serves no bytes.** The documents are named with their ids so a screen can
  link to `GET /v1/documents/{id}/file`, which is the route that checks the
  session before a byte moves (`routes/documents.py`, and `storage.py`'s rule
  about signed URLs that outlive their check).

## Who can (issue #186 audit)

**Any member**, exactly like the logbook and the replay these rows hang off: the
flight is the studio's and its papers are the studio's. No plan gate — the flight
log and the paperwork that lets somebody fly are free on every plan
(`entitlements.py`'s header), and this reads rows that are already there: no
model, no third party, no bucket, nothing to invoice per call.

Every statement carries `tenant_id` in its `WHERE` beside the id although RLS
already forbids the crossing. It is the house rule, and it matters here for the
reason `test_logbook_export.py` gives: this walks many rows of six tables that
hang off each other — `flights`, `equipment`, `documents`, `crew_members`,
`shoots`, `projects`, `clients` — which is exactly the shape where the frontier
goes down **without raising anything**, answering somebody else's papers under
somebody else's flight. There is no `SECURITY DEFINER` on this path and there
must not be one: nothing here needs to cross a studio.
"""

from __future__ import annotations

import unicodedata
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

import structlog
from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import selectinload

from aerset_api.auth import CurrentPrincipal
from aerset_api.deps import DbSession
from aerset_api.documents.available import all_available, as_available, named_aircraft
from aerset_api.flight_sheet import (
    SHEET_LOCALE,
    SheetContext,
    SheetEvent,
    SheetPaperLine,
    SheetPapers,
    SheetProfile,
)
from aerset_api.routes._helpers import get_tenant_owned_or_404, operator_display_name
from aerset_api.services import build_context, resolve_rules
from aerset_domain.djilog import decode_replay
from aerset_domain.dossier import (
    DocumentState,
    ShootPilot,
    assess,
    build_plan,
)
from aerset_domain.enums import CrewRole
from aerset_domain.flight_context import clean_stored_zone_names
from aerset_domain.language import Locale
from aerset_domain.messages import context_reason, papers_sentence
from aerset_domain.permits.engine import evaluate
from aerset_domain.persistence.models import (
    Client,
    CrewMember,
    Document,
    Equipment,
    Flight,
    Project,
    Shoot,
    ShootCrew,
    TenantSettings,
)

log = structlog.get_logger(__name__)

router = APIRouter(tags=["flight-papers"])

#: The stamp on the answer is local time, the same zone `routes/logbook.py`
#: declares for the sheet and for the same reason written there: this is read in
#: Spain, and a UTC stamp makes whoever reads it do arithmetic. It is DECLARED
#: again rather than imported, because that module imports this one — the sheet
#: route is where the two meet — and a shared constant would mean a third module
#: for one zone.
MADRID = ZoneInfo("Europe/Madrid")

#: How many events the sheet prints before it says how many are left.
#:
#: **Measured on the composed PDF, not guessed.** `Sheet.columns_table` spends
#: 23,4 pt on a one-line row (11,4 pt of leading plus 6 pt of padding above and
#: below) and a page of this document has 711,9 pt of run between the letterhead
#: and the footer, so 28 one-line rows fill a fresh page. Real events do not all
#: take one line: the modes and the returns are short, but DJI's own warnings are
#: whole sentences and wrap to two. At 21 the table still fits on its page with a
#: third of its rows wrapped, and what is over the cap is COUNTED out loud.
#:
#: It is also the measurement behind NOT translating the DJI vocabulary in Python
#: (the 39 flight modes, 36 actions and 8 return phases the web's
#: `lib/replay/dji.ts` carries): a sheet shows at most 21 lines and a real flight
#: names a handful of distinct codes among them, so 166 strings in two languages
#: to word them would be a second copy of a table that already has a test
#: crossing it — and the copy on paper would be the one nobody updates. What the
#: sheet prints is the row's own `message`, which the parser already wrote as
#: «Modo de vuelo: GPSAtti»: the generic sentence plus the code, which is what
#: `dji.ts` itself argues is the honest answer for a code nobody transcribed.
EVENTS_ON_THE_SHEET = 21

#: How many points of the height profile are drawn. A 4.323-sample flight has ~14
#: samples per point of the 300 pt frame, so drawing them all writes 4.323
#: `lineTo` into the page to paint a line 300 pt wide. 240 is one point per 1,25
#: pt of frame, which is finer than the 1,1 pt line that draws it.
PROFILE_POINTS = 240


# ---------------------------------------------------------------------------
# 1 · What a block answers, before anybody words it
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Reason:
    """A sentence that is not worded yet: a catalogue key and its holes.

    **The blocks carry keys and not sentences, and that is what lets one wording
    serve two readers.** The route words them in the language of whoever asks
    (`principal.locale`) and the flight sheet words the same keys at its own
    locale, because the sheet is one document in one language and half a document
    in each is the failure `messages/__init__.py` names for the mails. Composing
    the sentence in here would have frozen it into the language of whoever
    happened to press the button.
    """

    key: str
    params: dict[str, object] = field(default_factory=dict)
    #: A second key glued to the end of the first sentence, for the ONE fragment
    #: that is not a sentence of its own: «(fecha leída por OCR, sin confirmar)».
    #: It is a fragment in the catalogue as well, exactly like
    #: `JobBoardMessages.provenance_*`, so a language that words provenance
    #: differently is not forced to interpolate it in the middle of ours.
    suffix: str | None = None

    def say(self, locale: Locale) -> str:
        said = papers_sentence(self.key, locale, **self.params)
        if self.suffix is None:
            return said
        return said + papers_sentence(self.suffix, locale)


@dataclass(frozen=True)
class PaperOnTheDate:
    """One row of `documents`, judged against the day of the flight."""

    id: uuid.UUID
    category: str
    kind: str
    title: str
    holder: str | None
    issuer: str | None
    doc_number: str | None
    expires_on: date | None
    #: `False` = the expiry date was read by OCR and nobody has confirmed it. It
    #: is judged just as strictly as a confirmed one — `dossier.py`'s decision,
    #: which fails towards the safe side — and it is SAID, which is the other
    #: half of it.
    confirmed: bool
    crew_member_id: uuid.UUID | None
    equipment_id: uuid.UUID | None
    state: DocumentState
    note: Reason

    @property
    def valid_on_flight_date(self) -> bool | None:
        """`True` / `False` / `None`, and `None` is «not established».

        The tri-state of #244's checklist, derived from the state rather than
        stored beside it: one fact, one place. `UNVERIFIED` is `None` and never
        `False` — see the module header.
        """
        if self.state is DocumentState.VALID:
            return True
        if self.state is DocumentState.EXPIRED:
            return False
        return None


@dataclass(frozen=True)
class Block:
    """Anything this route answers: is there something to say, and why."""

    available: bool
    reason: Reason


@dataclass(frozen=True)
class PilotPapers:
    block: Block
    #: The name as the flight row carries it, verbatim. It is what was typed and
    #: it is printed whether or not it matched anything.
    name_on_the_flight: str | None
    crew_member_id: uuid.UUID | None = None
    crew_member_name: str | None = None
    #: Only when the name matched more than one file. Named so the cause can be
    #: fixed; see the module header for why nothing is attributed then.
    candidates: tuple[tuple[uuid.UUID, str], ...] = ()
    papers: tuple[PaperOnTheDate, ...] = ()
    #: The competence certificate typed on the matched file. Printed as a
    #: reference and it decides nothing — `dossier.ShootPilot` takes the same
    #: care, and for the same reason: what evidences a person is the document
    #: filed in their name, not a number on a card.
    competency_cert: str | None = None
    insurance_valid_until: date | None = None
    insurance_note: Reason | None = None


@dataclass(frozen=True)
class OperatorPapers:
    block: Block
    name: str | None
    #: `False` = the shoot flies under a THIRD PARTY's registration, so the
    #: registration on file is not the one that covered this flight. Same
    #: sentence `dossier.GapReason.FOREIGN_OPERATOR` prints, one date later.
    is_the_account_holder: bool
    foreign_operator_id: uuid.UUID | None
    registration_number: str | None
    insurance_valid_until: date | None
    insurance_note: Reason | None
    papers: tuple[PaperOnTheDate, ...] = ()


@dataclass(frozen=True)
class AircraftPapers:
    block: Block
    equipment_id: uuid.UUID
    name: str | None
    serial: str | None
    registration: str | None
    #: What the aircraft wrote into its own record. `None` for a hand-typed row
    #: or a CSV import, which is the normal state of most of this table.
    serial_in_the_record: str | None
    #: `None` = one of the two is not on record, so there is nothing to compare.
    #: **Not `False`**: «no lo sabemos» and «no coinciden» are different facts.
    serial_matches: bool | None
    discrepancy: Reason | None
    papers: tuple[PaperOnTheDate, ...] = ()


@dataclass(frozen=True)
class ShootLinks:
    block: Block
    shoot_id: uuid.UUID | None = None
    scheduled_date: date | None = None
    project_id: uuid.UUID | None = None
    project_title: str | None = None
    client_id: uuid.UUID | None = None
    client_name: str | None = None
    #: The frames of the shoot's project. It is a COUNT and an id, never the
    #: sketches: those weigh a hundred times the list and have their own route.
    storyboard: StoryboardLink | None = None


@dataclass(frozen=True)
class StoryboardLink:
    block: Block
    project_id: uuid.UUID | None = None
    frames: int = 0
    frames_for_this_shoot: int = 0


@dataclass(frozen=True)
class RequirementPapers:
    code: str
    title: str
    authority: str
    #: What the catalogue says backs it, by name. Empty = the rule is not
    #: evidenced with a paper, which `dossier.py` says out loud is a real state
    #: and not an oversight.
    proofs: tuple[str, ...]
    papers: tuple[PaperOnTheDate, ...]
    #: What was NOT on record for this flight's date, in the plan's own words.
    gaps: tuple[str, ...]


@dataclass(frozen=True)
class PermitPapers:
    block: Block
    requirements: tuple[RequirementPapers, ...] = ()


@dataclass(frozen=True)
class FlightPapers:
    """Everything the route answers and everything the sheet prints."""

    flight_id: uuid.UUID
    flown_on: date
    generated_at: datetime
    as_of: Reason
    pilot: PilotPapers
    operator: OperatorPapers
    aircraft: AircraftPapers
    shoot: ShootLinks
    permits: PermitPapers


# ---------------------------------------------------------------------------
# 2 · The name bridge, and the date arithmetic
# ---------------------------------------------------------------------------


def _folded(name: str | None) -> str:
    """«Lucía  Ortega» → `lucia ortega`.

    Diacritics dropped and whitespace collapsed, so the same person typed with
    and without accents is the same person; casefolded rather than lowered,
    because `str.lower()` does not fold every case the way a comparison needs.

    It is NOT fuzzy and must not become fuzzy — see the module header. It also
    does not touch the ORDER of the words: «Ortega Lucía» is a different string
    and stays one, because in Spanish surnames the order is data and guessing at
    it would attribute a licence by rearranging somebody's name.
    """
    if not name:
        return ""
    stripped = unicodedata.normalize("NFKD", name)
    without_marks = "".join(c for c in stripped if not unicodedata.combining(c))
    return " ".join(without_marks.split()).casefold()


def _as_of(document: Document, flown_on: date) -> PaperOnTheDate:
    """One document, judged against the day of the flight.

    The STATE comes from `dossier.assess`, which is the one place in this
    repository that compares an expiry against a date; the SENTENCE is composed
    here because `assess`'s own note says «el mismo día del rodaje» and most of
    the rows this route reads hang off no shoot at all. The three branches are on
    the state and never on the dates, so there is still exactly one comparison.
    """
    # No named aircraft: `assess` judges the DATE and never the tie.
    valued = assess(as_available(document, {}), flown_on)
    return PaperOnTheDate(
        id=document.id,
        category=document.category,
        kind=document.kind,
        title=document.title,
        holder=document.holder,
        issuer=document.issuer,
        doc_number=document.doc_number,
        expires_on=document.expires_on,
        confirmed=document.confirmed,
        crew_member_id=document.crew_member_id,
        equipment_id=document.equipment_id,
        state=valued.state,
        note=_note_for(valued.state, document.expires_on, confirmed=document.confirmed),
    )


def _note_for(state: DocumentState, expires_on: date | None, *, confirmed: bool) -> Reason:
    """The sentence beside a paper, keyed and not composed."""
    # The provenance rides on the two sentences that HAVE a date and not on the
    # third: «no consta la fecha (leída por OCR)» would be saying where a date we
    # do not have came from.
    read_by_ocr = None if confirmed else "flight_papers.document.unconfirmed"
    if state is DocumentState.EXPIRED:
        return Reason(
            "flight_papers.document.expired",
            {"date": expires_on.isoformat() if expires_on else ""},
            suffix=read_by_ocr,
        )
    if state is DocumentState.VALID:
        return Reason(
            "flight_papers.document.valid",
            {"date": expires_on.isoformat() if expires_on else ""},
            suffix=read_by_ocr,
        )
    return Reason("flight_papers.document.unverified")


def _insurance_note(valid_until: date | None, flown_on: date) -> Reason:
    """The one date `tenant_settings.pil_insurance_valid_until` and
    `crew_members.insurance_valid_until` carry, judged the same way a document is.

    They are NOT documents — nothing is filed, somebody typed a date on a form —
    and that is why they get their own three sentences instead of borrowing the
    document ones: «no consta la fecha» about a typed field and about an uploaded
    PDF are different admissions, and the second one has a file behind it.
    """
    if valid_until is None:
        return Reason("flight_papers.insurance.unknown")
    if valid_until < flown_on:
        return Reason("flight_papers.insurance.expired", {"date": valid_until.isoformat()})
    return Reason("flight_papers.insurance.valid", {"date": valid_until.isoformat()})


# ---------------------------------------------------------------------------
# 3 · Reading it out of the database
# ---------------------------------------------------------------------------


async def _documents(session: DbSession, tenant_id: str) -> list[Document]:
    return list(
        (await session.execute(select(Document).where(Document.tenant_id == tenant_id)))
        .scalars()
        .all()
    )


async def _crew(session: DbSession, tenant_id: str) -> list[CrewMember]:
    return list(
        (await session.execute(select(CrewMember).where(CrewMember.tenant_id == tenant_id)))
        .scalars()
        .all()
    )


def _pilot_block(
    flight: Flight,
    crew: list[CrewMember],
    documents: list[Document],
) -> PilotPapers:
    """Who the flight says flew it, and what was filed in that name that day."""
    typed = flight.pilot_name
    if not _folded(typed):
        return PilotPapers(
            block=Block(False, Reason("flight_papers.pilot.not_named")),
            name_on_the_flight=typed,
        )

    wanted = _folded(typed)
    matches = [member for member in crew if _folded(member.display_name) == wanted]

    if not matches:
        return PilotPapers(
            block=Block(False, Reason("flight_papers.pilot.no_match", {"name": typed})),
            name_on_the_flight=typed,
        )
    if len(matches) > 1:
        return PilotPapers(
            block=Block(
                False,
                Reason(
                    "flight_papers.pilot.ambiguous",
                    {"name": typed, "count": len(matches)},
                ),
            ),
            name_on_the_flight=typed,
            candidates=tuple((m.id, m.display_name) for m in matches),
        )

    person = matches[0]
    theirs = tuple(_as_of(d, flight.flown_on) for d in documents if d.crew_member_id == person.id)
    key = "flight_papers.pilot.matched" if theirs else "flight_papers.pilot.matched_without_papers"
    return PilotPapers(
        # `available` is about the MATCH and not about the papers: a person with
        # nothing filed is an answer, and the honest one. Turning it false would
        # make a screen hide the very sentence that says what is missing.
        block=Block(True, Reason(key, {"name": person.display_name})),
        name_on_the_flight=typed,
        crew_member_id=person.id,
        crew_member_name=person.display_name,
        papers=theirs,
        competency_cert=person.competency_cert,
        insurance_valid_until=person.insurance_valid_until,
        insurance_note=_insurance_note(person.insurance_valid_until, flight.flown_on),
    )


def _operator_block(
    flight: Flight,
    settings: TenantSettings | None,
    shoot: Shoot | None,
    documents: list[Document],
) -> OperatorPapers:
    """Under whose registration the flight went, and what backs it.

    A flight has no operator column: what says otherwise is the SHOOT
    (`shoots.operator_id`, ADR-030), and with no shoot the answer is the account
    holder — which is `tenant_settings.op_*`, the usual and almost everybody's.
    """
    registrations = tuple(
        _as_of(d, flight.flown_on)
        for d in documents
        # The operator's own papers are the ones tied to nobody and to no
        # aircraft: a registration filed under a person is that person's copy.
        if (d.category, d.kind) == ("PILOT", "OPERATOR_REGISTRATION") and d.crew_member_id is None
    )
    foreign = shoot.operator if shoot is not None else None
    if foreign is not None:
        return OperatorPapers(
            block=Block(
                True,
                Reason("flight_papers.operator.foreign", {"name": foreign.legal_name}),
            ),
            name=foreign.legal_name,
            is_the_account_holder=False,
            foreign_operator_id=foreign.id,
            registration_number=foreign.registration_number,
            # Theirs, and we do not have it. Not a `False`: what is on record is
            # somebody else's, so there is no date of ours to judge.
            insurance_valid_until=None,
            insurance_note=None,
            # And neither is the registration on file attached: showing the
            # account holder's under a flight that did not go under it is the
            # same error `dossier.py` refuses to make one date earlier.
            papers=(),
        )

    holder = operator_display_name(settings)
    valid_until = settings.pil_insurance_valid_until if settings else None
    key = "flight_papers.operator.account_holder" if holder else "flight_papers.operator.unknown"
    return OperatorPapers(
        block=Block(holder is not None, Reason(key, {"name": holder} if holder else {})),
        name=holder,
        is_the_account_holder=True,
        foreign_operator_id=None,
        registration_number=settings.op_registration_number if settings else None,
        insurance_valid_until=valid_until,
        insurance_note=_insurance_note(valid_until, flight.flown_on),
        papers=registrations,
    )


def _aircraft_block(
    flight: Flight,
    aircraft: Equipment | None,
    documents: list[Document],
    named: Mapping[uuid.UUID, tuple[str, ...]],
) -> AircraftPapers:
    """The machine, and the ONE discrepancy that matters."""
    if aircraft is None:
        return AircraftPapers(
            block=Block(False, Reason("flight_papers.aircraft.missing")),
            equipment_id=flight.equipment_id,
            name=None,
            serial=None,
            registration=None,
            serial_in_the_record=flight.aircraft_sn,
            serial_matches=None,
            discrepancy=None,
        )

    name = f"{aircraft.brand or ''} {aircraft.model}".strip()
    from_the_record = flight.aircraft_sn
    inventory = aircraft.serial
    matches: bool | None = None
    discrepancy: Reason | None = None
    if from_the_record and inventory:
        # Folded the same way a name is: a serial typed with spaces or in the
        # other case is the same serial, and this is a comparison and not a key.
        matches = _folded(from_the_record) == _folded(inventory)
        if not matches:
            discrepancy = Reason(
                "flight_papers.aircraft.serial_differs",
                {"log": from_the_record, "inventory": inventory},
            )
    return AircraftPapers(
        block=Block(True, Reason("flight_papers.aircraft.matched", {"name": name})),
        equipment_id=aircraft.id,
        name=name or None,
        serial=inventory,
        registration=aircraft.registration,
        serial_in_the_record=from_the_record,
        serial_matches=matches,
        discrepancy=discrepancy,
        # The machine's papers are the ones tied to it by either tie: the legacy
        # single `equipment_id` and, since #302, a policy that NAMES it
        # (`document_equipment`, read as it is today — see `documents/available.py`).
        papers=tuple(
            _as_of(d, flight.flown_on)
            for d in documents
            if d.equipment_id == aircraft.id or str(aircraft.id) in named.get(d.id, ())
        ),
    )


async def _shoot_block(
    session: DbSession,
    tenant_id: str,
    flight: Flight,
    shoot: Shoot | None,
) -> ShootLinks:
    """The rodaje, its client and its storyboard — ids and names, so a screen links."""
    if flight.shoot_id is None:
        return ShootLinks(block=Block(False, Reason("flight_papers.shoot.none")))
    if shoot is None:
        # The FK is `SET NULL` on delete, so a row pointing at a shoot that is
        # gone should not exist — but a `shoot_id` that RLS cannot see would
        # arrive here identically, and answering «no consta» is the truth in both.
        return ShootLinks(block=Block(False, Reason("flight_papers.shoot.gone")))

    project = (
        await session.execute(
            select(Project).where(Project.id == shoot.project_id, Project.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    client = None
    if project is not None and project.client_id is not None:
        client = (
            await session.execute(
                select(Client).where(Client.id == project.client_id, Client.tenant_id == tenant_id)
            )
        ).scalar_one_or_none()

    return ShootLinks(
        block=Block(
            True,
            Reason(
                "flight_papers.shoot.linked",
                {
                    "project": project.title if project else "—",
                    "date": shoot.scheduled_date.isoformat(),
                },
            ),
        ),
        shoot_id=shoot.id,
        scheduled_date=shoot.scheduled_date,
        project_id=shoot.project_id,
        project_title=project.title if project else None,
        client_id=client.id if client else None,
        # The name travels because this is the STUDIO's own screen and its own
        # paper: `clients.show_in_portfolio` gates the PUBLIC page and nothing
        # else (ADR-028). Confusing the two would hide from an operator the name
        # of the client they invoiced.
        client_name=client.name if client else None,
        storyboard=await _storyboard(session, tenant_id, shoot),
    )


async def _storyboard(session: DbSession, tenant_id: str, shoot: Shoot) -> StoryboardLink:
    row = (
        (
            await session.execute(
                text(
                    "SELECT count(*) AS frames, "
                    "       count(*) FILTER (WHERE shoot_id = :s) AS here "
                    "FROM storyboard_frames WHERE project_id = :p AND tenant_id = :t"
                ),
                {"s": shoot.id, "p": shoot.project_id, "t": tenant_id},
            )
        )
        .mappings()
        .one()
    )
    frames, here = int(row["frames"]), int(row["here"])
    if not frames:
        return StoryboardLink(
            block=Block(False, Reason("flight_papers.storyboard.none")),
            project_id=shoot.project_id,
        )
    return StoryboardLink(
        block=Block(
            True,
            Reason("flight_papers.storyboard.present", {"frames": frames, "here": here}),
        ),
        project_id=shoot.project_id,
        frames=frames,
        frames_for_this_shoot=here,
    )


async def _permit_block(
    session: DbSession,
    tenant_id: str,
    flight: Flight,
    shoot: Shoot | None,
    documents: list[Document],
    named: Mapping[uuid.UUID, tuple[str, ...]],
) -> PermitPapers:
    """What the engine asks for, with the papers valued at the FLIGHT's date.

    **Two dates and two questions, and mixing them would be the bug.** The engine
    is run over the shoot's own date because that is what a lead time counts back
    from; `build_plan` is handed `flight.flown_on` because what is being asked is
    what the papers said the day somebody flew. Handing the shoot date to both
    would answer a different question — the one the flight manual already answers,
    which is about a flight that has not happened yet.

    It re-runs the engine rather than reading `permit_requests`, for the reason
    `routes/shoots.py` writes down: those rows are the tracking of a filing and
    may have been touched by hand. What is on record as FILED is a third question
    and it has its own block on the flight manual.
    """
    if shoot is None:
        return PermitPapers(block=Block(False, Reason("flight_papers.permits.no_shoot")))

    rules = await resolve_rules(session, tenant_id)
    requirements = evaluate(build_context(shoot), rules, shoot.scheduled_date)
    plan = build_plan(
        requirements,
        all_available(documents, named),
        flight.flown_on,
        equipment_ids=[str(e.id) for e in shoot.equipment],
        pilots=[
            ShootPilot(
                id=str(f.crew_member_id),
                name=f.member.display_name,
                competency_cert=f.member.competency_cert,
            )
            for f in shoot.crew
            if f.role == CrewRole.PILOT
        ],
        foreign_operator=shoot.operator.legal_name if shoot.operator else None,
    )

    by_id = {str(d.id): d for d in documents}
    built = tuple(
        RequirementPapers(
            code=req.code,
            title=req.title,
            authority=req.authority,
            proofs=tuple(proof.label for proof in req.proofs),
            papers=tuple(
                _as_of(by_id[valued.document.id], flight.flown_on)
                for valued in req.attached + req.discarded
                if valued.document.id in by_id
            ),
            # The plan's own sentence, which already says WHO it is missing for
            # when the proof is personal. Rewording it here would be a second
            # copy of the one line in this product that names a person's gap.
            gaps=tuple(gap.text for gap in req.gaps),
        )
        for req in plan.requirements
    )
    return PermitPapers(
        block=Block(
            True,
            Reason("flight_papers.permits.computed", {"count": len(built)}),
        ),
        requirements=built,
    )


async def _load_shoot(
    session: DbSession, tenant_id: str, shoot_id: uuid.UUID | None
) -> Shoot | None:
    """The shoot with the collections the engine and the plan read ALREADY loaded.

    `selectinload` and not the lazy default, and it is not a performance choice:
    a lazy collection touched inside async code is a `MissingGreenlet`, i.e. a
    500 on this route the first time a flight hangs off a shoot with kit on it.
    The five that are loaded are exactly the five that get read — the aircraft
    (the engine's context and the plan's filter), the crew and their people (the
    per-pilot proofs), and the foreign operator — and `permit_requests` is
    deliberately NOT among them, because what is on record as filed is a
    different question and this route does not answer it.
    """
    if shoot_id is None:
        return None
    return (
        await session.execute(
            select(Shoot)
            .options(
                selectinload(Shoot.location),
                selectinload(Shoot.equipment),
                selectinload(Shoot.operator),
                selectinload(Shoot.crew).selectinload(ShootCrew.member),
            )
            .where(Shoot.id == shoot_id, Shoot.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()


async def load_flight_papers(
    session: DbSession, tenant_id: str, flight: Flight, *, generated_at: datetime
) -> FlightPapers:
    """Everything the route answers, read once and shared with the sheet.

    It takes the `flight` row rather than an id because both callers already have
    it — the route fetched it to prove it is this studio's, and the sheet has it
    for its own figures — and a second `SELECT` for the same row would be a second
    chance for the two to disagree about which flight is being described.
    """
    documents = await _documents(session, tenant_id)
    named = await named_aircraft(session, tenant_id)
    crew = await _crew(session, tenant_id)
    shoot = await _load_shoot(session, tenant_id, flight.shoot_id)
    settings = await session.get(TenantSettings, tenant_id)
    aircraft = (
        await session.execute(
            select(Equipment).where(
                Equipment.id == flight.equipment_id, Equipment.tenant_id == tenant_id
            )
        )
    ).scalar_one_or_none()

    return FlightPapers(
        flight_id=flight.id,
        flown_on=flight.flown_on,
        generated_at=generated_at,
        as_of=Reason("flight_papers.as_of", {"date": flight.flown_on.isoformat()}),
        pilot=_pilot_block(flight, crew, documents),
        operator=_operator_block(flight, settings, shoot, documents),
        aircraft=_aircraft_block(flight, aircraft, documents, named),
        shoot=await _shoot_block(session, tenant_id, flight, shoot),
        permits=await _permit_block(session, tenant_id, flight, shoot, documents, named),
    )


# ---------------------------------------------------------------------------
# 4 · The wire
# ---------------------------------------------------------------------------


class BlockOut(BaseModel):
    """Whether there is something to say, and the sentence that says why."""

    available: bool
    reason: str


class CandidateOut(BaseModel):
    """One of the crew files a pilot's name matched, when it matched more than
    one. It travels so the screen can offer the fix — open that file — instead of
    only reporting the ambiguity."""

    id: uuid.UUID
    name: str


class PaperOut(BaseModel):
    id: uuid.UUID
    category: str
    kind: str
    title: str
    holder: str | None
    issuer: str | None
    doc_number: str | None
    expires_on: date | None
    confirmed: bool
    crew_member_id: uuid.UUID | None
    equipment_id: uuid.UUID | None
    #: `true` / `false` / `null`, and **`null` is «no consta», never «no valía»**.
    #: See the module header: a `bool` here would turn a missing date into an
    #: accusation.
    valid_on_flight_date: bool | None
    #: The sentence beside it, with its date. Always present, including for the
    #: `null` case, because that is the case a reader most needs explained.
    note: str


class PilotOut(BaseModel):
    available: bool
    reason: str
    name_on_the_flight: str | None
    crew_member_id: uuid.UUID | None
    crew_member_name: str | None
    #: Only when the name matched more than one file; empty otherwise.
    candidates: list[CandidateOut]
    competency_cert: str | None
    insurance_valid_until: date | None
    insurance_note: str | None
    papers: list[PaperOut]


class OperatorOut(BaseModel):
    available: bool
    reason: str
    name: str | None
    is_the_account_holder: bool
    foreign_operator_id: uuid.UUID | None
    registration_number: str | None
    insurance_valid_until: date | None
    insurance_note: str | None
    papers: list[PaperOut]


class AircraftOut(BaseModel):
    available: bool
    reason: str
    equipment_id: uuid.UUID
    name: str | None
    serial: str | None
    registration: str | None
    serial_in_the_record: str | None
    serial_matches: bool | None
    discrepancy: str | None
    papers: list[PaperOut]


class FlightStoryboardOut(BaseModel):
    """The storyboard of the shoot this flight hangs off.

    **`FlightStoryboardOut` and not `StoryboardOut`**, which is the obvious name
    and is already taken by `routes/storyboard.py`. Two models with one name do
    not collide in Python —they are in different modules— and they DO collide in
    the OpenAPI document, where FastAPI disambiguates them by prefixing the whole
    import path: `aerset_api__routes__flight_papers__StoryboardOut`, which is
    what a generated client would then be called. The contract is published
    (#89), so the name is chosen here rather than by a collision.
    """

    available: bool
    reason: str
    project_id: uuid.UUID | None
    frames: int
    frames_for_this_shoot: int


class ShootOut(BaseModel):
    available: bool
    reason: str
    shoot_id: uuid.UUID | None
    scheduled_date: date | None
    project_id: uuid.UUID | None
    project_title: str | None
    client_id: uuid.UUID | None
    client_name: str | None
    storyboard: FlightStoryboardOut | None


class RequirementOut(BaseModel):
    code: str
    title: str
    authority: str
    proofs: list[str]
    papers: list[PaperOut]
    gaps: list[str]


class PermitsOut(BaseModel):
    available: bool
    reason: str
    requirements: list[RequirementOut]


class FlightPapersOut(BaseModel):
    flight_id: uuid.UUID
    flown_on: date
    generated_at: datetime
    #: The sentence that says every judgement below is made against `flown_on`.
    #: It goes at the top of the body because it is the one thing a reader has to
    #: know before reading a single date.
    as_of: str
    pilot: PilotOut
    operator: OperatorOut
    aircraft: AircraftOut
    shoot: ShootOut
    permits: PermitsOut


def _paper_out(paper: PaperOnTheDate, locale: Locale) -> PaperOut:
    return PaperOut(
        id=paper.id,
        category=paper.category,
        kind=paper.kind,
        title=paper.title,
        holder=paper.holder,
        issuer=paper.issuer,
        doc_number=paper.doc_number,
        expires_on=paper.expires_on,
        confirmed=paper.confirmed,
        crew_member_id=paper.crew_member_id,
        equipment_id=paper.equipment_id,
        valid_on_flight_date=paper.valid_on_flight_date,
        note=paper.note.say(locale),
    )


def as_wire(papers: FlightPapers, locale: Locale) -> FlightPapersOut:
    """The body, worded in the language of whoever asked."""
    return FlightPapersOut(
        flight_id=papers.flight_id,
        flown_on=papers.flown_on,
        generated_at=papers.generated_at,
        as_of=papers.as_of.say(locale),
        pilot=PilotOut(
            available=papers.pilot.block.available,
            reason=papers.pilot.block.reason.say(locale),
            name_on_the_flight=papers.pilot.name_on_the_flight,
            crew_member_id=papers.pilot.crew_member_id,
            crew_member_name=papers.pilot.crew_member_name,
            candidates=[{"id": str(cid), "name": name} for cid, name in papers.pilot.candidates],
            competency_cert=papers.pilot.competency_cert,
            insurance_valid_until=papers.pilot.insurance_valid_until,
            insurance_note=(
                papers.pilot.insurance_note.say(locale) if papers.pilot.insurance_note else None
            ),
            papers=[_paper_out(p, locale) for p in papers.pilot.papers],
        ),
        operator=OperatorOut(
            available=papers.operator.block.available,
            reason=papers.operator.block.reason.say(locale),
            name=papers.operator.name,
            is_the_account_holder=papers.operator.is_the_account_holder,
            foreign_operator_id=papers.operator.foreign_operator_id,
            registration_number=papers.operator.registration_number,
            insurance_valid_until=papers.operator.insurance_valid_until,
            insurance_note=(
                papers.operator.insurance_note.say(locale)
                if papers.operator.insurance_note
                else None
            ),
            papers=[_paper_out(p, locale) for p in papers.operator.papers],
        ),
        aircraft=AircraftOut(
            available=papers.aircraft.block.available,
            reason=papers.aircraft.block.reason.say(locale),
            equipment_id=papers.aircraft.equipment_id,
            name=papers.aircraft.name,
            serial=papers.aircraft.serial,
            registration=papers.aircraft.registration,
            serial_in_the_record=papers.aircraft.serial_in_the_record,
            serial_matches=papers.aircraft.serial_matches,
            discrepancy=(
                papers.aircraft.discrepancy.say(locale) if papers.aircraft.discrepancy else None
            ),
            papers=[_paper_out(p, locale) for p in papers.aircraft.papers],
        ),
        shoot=ShootOut(
            available=papers.shoot.block.available,
            reason=papers.shoot.block.reason.say(locale),
            shoot_id=papers.shoot.shoot_id,
            scheduled_date=papers.shoot.scheduled_date,
            project_id=papers.shoot.project_id,
            project_title=papers.shoot.project_title,
            client_id=papers.shoot.client_id,
            client_name=papers.shoot.client_name,
            storyboard=(
                FlightStoryboardOut(
                    available=papers.shoot.storyboard.block.available,
                    reason=papers.shoot.storyboard.block.reason.say(locale),
                    project_id=papers.shoot.storyboard.project_id,
                    frames=papers.shoot.storyboard.frames,
                    frames_for_this_shoot=papers.shoot.storyboard.frames_for_this_shoot,
                )
                if papers.shoot.storyboard
                else None
            ),
        ),
        permits=PermitsOut(
            available=papers.permits.block.available,
            reason=papers.permits.block.reason.say(locale),
            requirements=[
                RequirementOut(
                    code=req.code,
                    title=req.title,
                    authority=req.authority,
                    proofs=list(req.proofs),
                    papers=[_paper_out(p, locale) for p in req.papers],
                    gaps=list(req.gaps),
                )
                for req in papers.permits.requirements
            ],
        ),
    )


@router.get("/flights/{flight_id}/papers", response_model=FlightPapersOut)
async def flight_papers(
    flight_id: uuid.UUID, session: DbSession, principal: CurrentPrincipal
) -> FlightPapersOut:
    """What the papers of this flight said about themselves, ON THE DAY IT FLEW.

    See the module header for the register this answers in and for the three
    places where a `null` is deliberately not a `false`.
    """
    flight = await get_tenant_owned_or_404(session, Flight, principal.tenant_id, flight_id)
    papers = await load_flight_papers(
        session, principal.tenant_id, flight, generated_at=datetime.now(tz=MADRID)
    )
    log.info(
        "flight_papers_served",
        flight=str(flight_id),
        flown_on=flight.flown_on.isoformat(),
        pilot_matched=papers.pilot.crew_member_id is not None,
        pilot_ambiguous=bool(papers.pilot.candidates),
        serial_matches=papers.aircraft.serial_matches,
        requirements=len(papers.permits.requirements),
        papers=(
            len(papers.pilot.papers) + len(papers.operator.papers) + len(papers.aircraft.papers)
        ),
    )
    return as_wire(papers, principal.locale)


# ---------------------------------------------------------------------------
# 5 · What the SHEET needs on top of the papers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SheetExtras:
    """The three v2 blocks of the sheet, already resolved. `None` = absent."""

    papers: SheetPapers
    profile: SheetProfile | None
    #: `None` = this flight has no black box at all, so the sheet opens no
    #: section; an EMPTY tuple = it has one and it left no events, which is a
    #: different fact and gets its own sentence on the page.
    events: tuple[SheetEvent, ...] | None
    context: SheetContext | None


def _decimated(values: list[tuple[float, float]], keep: int) -> list[tuple[float, float]]:
    """Every nth sample, first and last always kept.

    Every nth and not a min/max envelope, deliberately: an envelope would draw a
    profile whose peaks are real and whose SHAPE is not the flight's, and this
    drawing is read as a shape. The maxima are printed as figures right above it,
    out of the row, so nothing that matters is lost by thinning the line — and
    `_project`-style smoothing would be inventing samples the record does not
    have.
    """
    if len(values) <= keep:
        return values
    step = len(values) / keep
    picked = [values[min(len(values) - 1, int(i * step))] for i in range(keep)]
    if picked[-1] != values[-1]:
        picked.append(values[-1])
    return picked


async def _profile_and_events(
    session: DbSession, tenant_id: str, flight_id: uuid.UUID
) -> tuple[SheetProfile | None, tuple[SheetEvent, ...] | None]:
    """The height profile and the events, out of the black box.

    **Only if there IS a black box.** A hand-typed flight and a CSV import have
    neither, which is the normal state of most of this table, and the sheet says
    nothing rather than drawing an empty axis — the same call
    `_what_the_log_brought` already makes for the track.

    The blob is decoded and never recomputed, like the polyline: `decode_replay`
    is the reader of the format whose writer lives beside it, and a second
    decoder here would be the two-halves-in-two-places failure
    `routes/replay.py` names.

    **`pilot_blob` is not read and must not be.** The profile is where the
    AIRCRAFT was; where the pilot stood is a person's position, visible to the
    owner and to whoever imported the record and to nobody else (#243), and a PDF
    that anybody in the studio can download is not a surface that can hold it.
    """
    row = (
        (
            await session.execute(
                text("SELECT blob FROM flight_telemetry WHERE flight_id = :f AND tenant_id = :t"),
                {"f": flight_id, "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        # No black box: no profile, and no events SECTION either. The events are
        # written by the same import that writes the blob, so a flight with no
        # telemetry has none to look for — and asking anyway would answer «this
        # flight left no events», which is not the same sentence as «this flight
        # has no record behind it».
        return None, None

    payload = decode_replay(bytes(row["blob"]))
    times = [int(v) for v in (payload.get("t_ms") or [])]
    # `height` and never `altitude`: one is above the take-off point and the other
    # above sea level, and ADR-026's rule is that a figure reading as an
    # aeronautical altitude without being one is worse than no figure. A record
    # that carries neither draws nothing — `strict=False` is what makes the
    # shorter of the two columns decide, rather than raising over a blob whose
    # series a future encoder trimmed.
    # The series are pulled out through a NARROWED local and not off the payload
    # directly: `decode_replay` is typed `dict[str, object]` — correctly, because
    # what a blob carries is decided by its own header — and chaining `.get` on an
    # `object` is precisely the unjustifiable attribute access
    # `test_attribute_access.py` exists to catch. `isinstance` is the honest
    # narrowing: a blob without that column is a real state and answers `{}`.
    raw_series = payload.get("series")
    series: dict[str, list[float]] = raw_series if isinstance(raw_series, dict) else {}
    heights = series.get("height") or []
    pairs = [(t / 60000.0, float(h)) for t, h in zip(times, heights, strict=False) if h is not None]
    profile = (
        SheetProfile(points=tuple(_decimated(pairs, PROFILE_POINTS))) if len(pairs) >= 2 else None
    )

    rows = await session.execute(
        text(
            "SELECT t_ms, kind, severity, message FROM flight_events "
            "WHERE flight_id = :f AND tenant_id = :t ORDER BY t_ms, kind"
        ),
        {"f": flight_id, "t": tenant_id},
    )
    events = tuple(
        SheetEvent(
            t_ms=int(r["t_ms"]),
            kind=r["kind"],
            severity=r["severity"],
            # The row's own sentence, verbatim. It was written when the record was
            # read and it already carries the DJI code inside it; see
            # `EVENTS_ON_THE_SHEET` for why this sheet does not word those codes.
            message=r["message"],
        )
        for r in rows.mappings()
    )
    return profile, events


async def _context(session: DbSession, tenant_id: str, flight_id: uuid.UUID) -> SheetContext | None:
    """57a's `flight_context` row, read as DATA and never through its function.

    **The table is read and the computation is not called**, which is the seam
    agreed for this wave: the sheet must not fire a lookup of ENAIRE, NOTAM,
    MITECO, weather or Kp while somebody waits for a PDF, and a row that is not
    there is a section that says «contexto no calculado» rather than a sheet that
    fails. Same direction as everything else on this document: an absence is
    printed, never hidden and never invented.

    **The `to_regclass` guard is not defensive decoration.** Migration 0107 is
    another agent's and lands in the same wave, so until it is applied this table
    does not exist — and a failed statement inside an async session aborts the
    whole transaction, which would take the sheet down with it instead of
    dropping one section. The guard costs one catalogue lookup and disappears on
    its own the day the migration is everywhere.
    """
    present = (
        await session.execute(text("SELECT to_regclass('public.flight_context')"))
    ).scalar_one_or_none()
    if present is None:
        log.info("flight_context_table_absent", flight=str(flight_id))
        return None
    row = (
        (
            await session.execute(
                text(
                    "SELECT payload, computed_at FROM flight_context "
                    "WHERE flight_id = :f AND tenant_id = :t"
                ),
                {"f": flight_id, "t": tenant_id},
            )
        )
        .mappings()
        .first()
    )
    if row is None or not row["payload"]:
        return None
    return _context_lines(dict(row["payload"]), flight_id, computed_at=row["computed_at"])


#: The document this sheet knows how to read, transcribed from
#: `aerset_domain.flight_context.CONTEXT_CONTRACT` and NOT imported from it.
#:
#: The same discipline migration 0107 applies to itself and for the same reason:
#: what is stored in that column was written by the code of the day it ran, and a
#: reader that follows the domain's constant would silently start claiming to
#: understand a document it has never seen. A payload whose contract is not this
#: one prints «contexto no calculado» rather than half a section.
CONTEXT_CONTRACT = "flight_context.v1"

#: The sections this sheet prints, in the order it prints them, with the label
#: each one carries on the page.
#:
#: **It is a SUBSET on purpose and the two absences are decisions.** `window` and
#: `track` are in the payload and are not here: the hours of the flight are
#: already the first table of this document and the route is already its drawing,
#: so printing them again under another heading would be the same fact twice, said
#: differently the day one of the two changes.
#:
#: The labels are Spanish literals like the rest of this document's chrome — see
#: `flight_sheet.SHEET_LOCALE` — and the SENTENCES are composed below, except the
#: `reason` of each section, which is `flight_context`'s own key worded through
#: its own catalogue. What a source did not answer is said by whoever asked it.
CONTEXT_SECTIONS: tuple[tuple[str, str], ...] = (
    ("zones", "Zonas ENAIRE"),
    ("notam", "NOTAM"),
    ("protected_areas", "Espacios protegidos"),
    ("height", "Altura"),
    ("terrain", "Terreno y obstáculos"),
    ("weather", "Meteo"),
    ("kp", "Kp"),
)


def _spanish(value: float, decimals: int = 1) -> str:
    """`4.25` → `4,3`. The decimal comma, by hand and in one place.

    `packages/numbers` is the web's and `Intl` is the browser's; a PDF has
    neither, and the API image installs no locale at all (the i18n dossier's
    §2.7, and `messages.thousands` says the same thing one floor down). So the
    same call `_thousands` already made in `flight_sheet.py`, for the other half
    of a Spanish number.
    """
    return f"{value:.{decimals}f}".replace(".", ",")


def _figure(value: object, unit: str, decimals: int = 1) -> str | None:
    """A number with its unit, or `None` when the payload does not carry one.

    `None` and not «—»: what this returns is joined into a sentence, and a dash
    in the middle of one reads as a datum rather than as an absence. The absence
    is said by the sentence not naming that figure at all — the section's own
    `reason` is where «no consta» belongs, because only the module that asked
    knows why.
    """
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    return f"{_spanish(float(value), decimals)} {unit}"


def _joined(*parts: str | None) -> str:
    return " · ".join(p for p in parts if p)


def _names(rows: object, *fields: str, limit: int = 4) -> list[str]:
    """The first few names of a list of objects, whatever field carries one.

    `limit` because this is a line of a table and not a list: a flight across
    eleven zones would push the whole section onto its own page, and the count is
    printed beside it so nothing is hidden by the cut.
    """
    out: list[str] = []
    if not isinstance(rows, list):
        return out
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        for field_name in fields:
            said = str(row.get(field_name) or "").strip()
            if said:
                out.append(said)
                break
    return out


def _count(rows: object) -> int:
    return len(rows) if isinstance(rows, list) else 0


def _agreed(n: int, singular: str, plural: str) -> str:
    """«1 zona publicada» and never «1 zonas publicadas».

    The same call `paper._plural` makes one module over and for the same
    reason written there: a figure that does not agree with its noun on a paper
    somebody shows to an officer takes away exactly the seriousness this document
    is after. It is not imported from there because that one is about a count of
    requirements and this one has to carry a whole verb phrase — «cubre el
    recorrido» / «cubren el recorrido» — which no `(singular, plural)` of nouns
    can produce.
    """
    return f"{n} {singular if n == 1 else plural}"


def _zones_said(section: dict) -> str:
    total = _count(section.get("zones"))
    if not total:
        # NOT «sin zonas UAS», which is the completeness claim #223 forbids by
        # name: what can be said is what the query answered, and it is ENAIRE's
        # answer and not the state of the airspace.
        return "En lo que publica ENAIRE no consta ninguna zona sobre el recorrido."
    named = ", ".join(_names(section.get("zones"), "identifier", "name"))
    said = _agreed(total, "zona publicada cubre", "zonas publicadas cubren")
    return f"{said} el recorrido: {named}."


def _notam_said(section: dict) -> str:
    total = _count(section.get("notams"))
    if not total:
        return "En lo que publica el servicio de NOTAM no consta ninguno sobre el recorrido."
    named = ", ".join(_names(section.get("notams"), "notam_id"))
    # «NOTAM» does not take an -s in Spanish aeronautical usage and the product
    # already writes it that way on the Operaciones screen; what agrees is the
    # verb.
    said = _agreed(total, "NOTAM alcanzaba", "NOTAM alcanzaban")
    return f"{said} el recorrido: {named}."


def _protected_said(section: dict) -> str:
    total = _count(section.get("areas"))
    if not total:
        return "En la consulta a MITECO no consta ningún espacio protegido bajo el recorrido."
    areas = section.get("areas")
    named = ", ".join(_names(areas, "name"))
    managers = ", ".join(dict.fromkeys(_names(areas, "authority")))
    said = _agreed(total, "espacio protegido", "espacios protegidos")
    said = f"{said} bajo el recorrido: {named}."
    return f"{said} Gestor que consta: {managers}." if managers else said


def _height_said(section: dict) -> str:
    """The two halves of #244's «límite del punto vs. altura volada», in one line.

    The basis of the limit travels with it, because 120 m from the catalogue and
    120 m from a zone are the same number and not the same statement. The flags
    come from the record and are named one by one: they are what the AIRCRAFT
    thought at the time, which is a different witness from our own comparison.
    """
    limit = _figure(section.get("limit_m"), "m")
    basis = str(section.get("limit_basis") or "").strip()
    zone = str(section.get("limit_zone") or "").strip()
    if limit and basis == "ZONE" and zone:
        limit = f"límite del punto {limit} (de la zona {zone})"
    elif limit:
        limit = f"límite del punto {limit}"
    flown = _figure(section.get("height_max_m"), "m")
    flown = f"altura máxima volada {flown}" if flown else None

    flags = section.get("flags")
    said_flags = None
    if isinstance(flags, dict):
        raised = [
            label
            for key, label in (
                ("out_of_limit", "fuera del límite"),
                ("near_height_limit", "cerca del límite de altura"),
                ("near_distance_limit", "cerca del límite de distancia"),
            )
            if flags.get(key)
        ]
        if raised:
            said_flags = "la aeronave anotó: " + ", ".join(raised)
    return _joined(limit, flown, said_flags) or "El registro no trae altura que comparar."


def _terrain_said(section: dict) -> str:
    ground = _figure(section.get("elevation_m"), "m")
    ground = f"elevación del punto de despegue {ground}" if ground else None
    obstacles = section.get("obstacles")
    said_obstacles = None
    if isinstance(obstacles, dict) and obstacles.get("available"):
        total = obstacles.get("total")
        buffer_m = obstacles.get("buffer_m")
        if isinstance(total, int):
            around = f" en {buffer_m} m alrededor" if isinstance(buffer_m, int) else ""
            said_obstacles = (
                _agreed(total, "obstáculo que consta", "obstáculos que constan") + around
            )
    return _joined(ground, said_obstacles) or "No consta terreno bajo este recorrido."


#: The sixteen points of the compass, in the ORDER a bearing indexes them, so the
#: cardinal is a LOOKUP and never a chain of comparisons. Written here and not in
#: the domain because it is Spanish copy for a Spanish sheet: `SHEET_LOCALE` is
#: fixed, this paper is read in Spain, and the panel says the same thing in its own
#: language from its own catalogue.
_COMPASS = (
    "N",
    "NNE",
    "NE",
    "ENE",
    "E",
    "ESE",
    "SE",
    "SSE",
    "S",
    "SSO",
    "SO",
    "OSO",
    "O",
    "ONO",
    "NO",
    "NNO",
)


def _compass(bearing: object) -> str | None:
    """`283` → `«ONO (283°)»`. The direction the wind came FROM, which is the
    convention every meteorological service publishes and the opposite of the one a
    reader might assume from an arrow.

    Both halves are printed on purpose: the cardinal is what a person reads at a
    glance, and the degrees are what somebody comparing this against a METAR or
    against the flight's own heading needs. A cardinal alone would round away up to
    eleven degrees with nothing on the page saying so.
    """
    if not isinstance(bearing, int | float) or isinstance(bearing, bool):
        return None
    degrees = float(bearing) % 360
    return f"{_COMPASS[int((degrees + 11.25) % 360 // 22.5)]} ({round(degrees)}°)"


def _weather_said(section: dict) -> str:
    """The figures of that hour, and never a verdict about them.

    `flight_conditions.assess()` is deliberately not run here — see the header of
    `routes/flight_context.py`: it exists to help decide whether to go out, and over
    a flight already flown its output would be a ruling on that flight.

    **The wind aloft is labelled with its height and the height comes from the
    payload**, not from a literal here: ERA5 publishes 10 m and 100 m and no 80 m
    level, and a number that lives in two pieces of copy is a number that gets
    corrected in one of them.
    """
    wind = _figure(section.get("wind_ms"), "m/s")
    gusts = _figure(section.get("gusts_ms"), "m/s")
    heading = _compass(section.get("wind_direction_deg"))
    aloft = _figure(section.get("wind_ms_aloft"), "m/s")
    aloft_m = section.get("aloft_m")
    said_aloft = None
    if aloft and isinstance(aloft_m, int | float) and not isinstance(aloft_m, bool):
        said_aloft = f"a {round(float(aloft_m))} m {aloft}"
        if (aloft_heading := _compass(section.get("wind_direction_deg_aloft"))) is not None:
            said_aloft += f" del {aloft_heading}"
    return (
        _joined(
            f"viento {wind} del {heading}"
            if wind and heading
            else (f"viento {wind}" if wind else None),
            f"rachas {gusts}" if gusts else None,
            said_aloft,
            _figure(section.get("temperature_c"), "°C", 0),
            _figure(section.get("precipitation_mm"), "mm"),
            _figure(section.get("cloud_cover_pct"), "% de nubes", 0),
            _figure(section.get("pressure_hpa"), "hPa", 0),
        )
        or "No consta meteo de esa hora."
    )


def _kp_said(section: dict) -> str:
    value = section.get("kp")
    if not isinstance(value, int | float) or isinstance(value, bool):
        return "No consta el índice Kp de ese día."
    at = str(section.get("at") or "").strip()
    status = str(section.get("status") or "").strip()
    said = f"Kp {_spanish(float(value))}"
    if at:
        said += f" a las {at}"
    if status:
        said += f" ({status})"
    return said + "."


#: How each section's figures are said. The `reason` is NOT here: it is the
#: section's own key, worded through `flight_context`'s catalogue, and it is
#: appended to whichever of these composed it.
CONTEXT_SAID = {
    "zones": _zones_said,
    "notam": _notam_said,
    "protected_areas": _protected_said,
    "height": _height_said,
    "terrain": _terrain_said,
    "weather": _weather_said,
    "kp": _kp_said,
}


def _context_lines(
    payload: dict, flight_id: uuid.UUID, *, computed_at: datetime | None = None
) -> SheetContext | None:
    """`payload` → the lines the sheet prints, or `None` when there is nothing.

    ## What this function is, and what it deliberately is not

    It is a RENDERER of another module's document. The facts, the queries, their
    sources and their dates are `flight_context`'s; the figures are printed as
    they come and are compared with nothing; and every sentence about what a
    source did NOT answer is that module's own `reason_key`, worded through its
    own catalogue (`context_reason`). What is composed here is the arrangement of
    figures into a line of a table, which is a typographic decision and not an
    opinion about somebody's flight.

    ## Read defensively, all the way down

    The row is written by another process, on a schema one migration old, and it
    can be recomputed with a `version` this reader has never seen. So: a contract
    that is not `CONTEXT_CONTRACT` is refused whole; a section that is not an
    object is skipped; a figure of the wrong type is not printed; and nothing
    raises. A PDF that 500s because a key moved is the failure this shape exists
    to avoid, and a section quietly missing is why the skips are counted in the
    log.

    An UNAVAILABLE section still prints: its line is its reason, which is the
    honest content of «no lo pudimos consultar». A section that is available and
    carries a reason prints both — `zones` always does, and what it says is that
    those are the zones published today and not the ones of the hour of the
    flight.
    """
    contract = str(payload.get("contract") or "")
    if contract != CONTEXT_CONTRACT:
        log.info(
            "flight_context_unknown_contract", flight=str(flight_id), contract=contract or None
        )
        return None

    sections = payload.get("sections")
    if not isinstance(sections, dict):
        return None
    # Zone names frozen before they were cleaned of ENAIRE's markup.
    sections = clean_stored_zone_names(sections)

    lines: list[tuple[str, str]] = []
    skipped = 0
    for name, label in CONTEXT_SECTIONS:
        section = sections.get(name)
        if not isinstance(section, dict):
            skipped += 1
            continue
        key = section.get("reason_key")
        reason = context_reason(str(key), SHEET_LOCALE) if key else None
        if section.get("available"):
            said = CONTEXT_SAID[name](section)
            lines.append((label, f"{said} {reason}".strip() if reason else said))
        elif reason:
            lines.append((label, reason))
        else:
            skipped += 1

    # **The date comes from the COLUMN and not from the document**, which is
    # migration 0107's own division: `payload` is what was answered and
    # `computed_at` is when it was asked, and a snapshot of somebody else's data
    # with no date invites being read as the flight's own. Printed in local time
    # for the same reason the sheet's own stamp is: this paper is read in Spain.
    said_stamp = computed_at.astimezone(MADRID).strftime("%d/%m/%Y %H:%M") if computed_at else None

    if skipped or not lines:
        log.info(
            "flight_context_sections_read",
            flight=str(flight_id),
            lines=len(lines),
            skipped=skipped,
        )
    if not lines:
        return None
    return SheetContext(lines=tuple(lines), computed_at=said_stamp)


async def sheet_extras(
    session: DbSession, tenant_id: str, flight: Flight, *, generated_at: datetime
) -> SheetExtras:
    """Everything the sheet's v2 gained, in one call from `routes/logbook.py`.

    One entry point on purpose: the sheet route is one route and this is one
    change to it, so the day a fifth block is added the route does not grow a
    fifth query.
    """
    papers = await load_flight_papers(session, tenant_id, flight, generated_at=generated_at)
    profile, events = await _profile_and_events(session, tenant_id, flight.id)
    return SheetExtras(
        papers=on_the_sheet(papers),
        profile=profile,
        events=events,
        context=await _context(session, tenant_id, flight.id),
    )


def on_the_sheet(papers: FlightPapers) -> SheetPapers:
    """The papers, worded for the PDF and flattened to lines.

    The sentences are worded at `SHEET_LOCALE` and not at the reader's locale,
    and that is the document's decision rather than this function's: the sheet is
    written in Spanish end to end, and half a document in each language is the
    failure the mail catalogue names out loud. When #226 reaches the PDFs there is
    one constant to change and every sentence follows.
    """
    lines: list[SheetPaperLine] = []
    for label, block, own in (
        ("Piloto", papers.pilot.block, papers.pilot.papers),
        ("Operador", papers.operator.block, papers.operator.papers),
        ("Aeronave", papers.aircraft.block, papers.aircraft.papers),
    ):
        lines.append(
            SheetPaperLine(
                label=label,
                text=block.reason.say(SHEET_LOCALE),
                papers=tuple(
                    (p.title, p.note.say(SHEET_LOCALE), p.valid_on_flight_date) for p in own
                ),
            )
        )
    if papers.aircraft.discrepancy is not None:
        lines.append(
            SheetPaperLine(
                label="Discrepancia",
                text=papers.aircraft.discrepancy.say(SHEET_LOCALE),
                papers=(),
            )
        )
    lines.append(
        SheetPaperLine(
            label="Rodaje",
            text=papers.shoot.block.reason.say(SHEET_LOCALE),
            papers=(),
        )
    )
    lines.append(
        SheetPaperLine(
            label="Trámites",
            text=papers.permits.block.reason.say(SHEET_LOCALE),
            # Every gap of every requirement, which is the one thing on this
            # block a person acts on. The plan's own sentences, not a paraphrase
            # — and with NO title in front of them: `Gap.text` already opens with
            # the proof's own label, so printing the requirement's title too gave
            # «Trámites · Seguro de responsabilidad civil — Seguro de
            # responsabilidad civil — no consta…», which was seen by looking at
            # the rendered page and not by running a test.
            papers=tuple(
                ("", gap, False) for req in papers.permits.requirements for gap in req.gaps
            ),
        )
    )
    return SheetPapers(
        as_of=papers.as_of.say(SHEET_LOCALE),
        lines=tuple(lines),
    )
