# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which papers go into a shoot's field dossier, and above all which do NOT.

Pure and with no clock, just like the permit engine: in come the list of
requirements that particular flight has, the documents the operator has uploaded
and the SHOOT DATE; out comes a plan. No I/O here — downloading the files and
composing the PDF is the application's work, and this way it can be tested with a
`date` and three dataclasses.

## What goes in is decided by the engine, not by a fixed list

The dossier is NOT «todos los documentos del operador». It is what THIS flight
requires, and that is already answered by `permits.engine.evaluate()`. A flight
in a free zone and one right next to an aerodrome do not need the same stack of
paper, and putting everything in «por si acaso» produces a PDF nobody leafs
through in front of an officer.

What this module adds is the bridge that was missing: from a rule code to the
document slot that backs it (`DOCUMENTS_BY_RULE`). A rule with no slot —an active
DRI, night-flight requirements— is not an oversight: they are conditions of the
operation that are not evidenced with a paper, and they appear on the cover page
as a requirement with no document instead of disappearing.

## Expiry, which is the part that has to be done right

A dossier with the insurance expired is WORSE than carrying nothing: you vouch
for a paper that is not valid and you show it yourself. Hence:

- Expires **before** the shoot date ⇒ EXPIRED. It does not go in, and the cover
  page says which one and what day it expired.
- We do not know the expiry ⇒ UNVERIFIED. **It DOES go in** —it is the operator's
  real paper and without it there is nothing to show— but the cover page does not
  presume it valid: it says so.
- Expires on the shoot day itself ⇒ valid, and it is flagged. It is the case you
  have to see before leaving home, not on the way back.

A date suggested by the OCR and **unconfirmed** is treated just as strictly as a
confirmed one. It is deliberate and it fails towards the safe side: if the
automatic reading says it expired, leaving it out and saying where the date comes
from costs one check; taking it as good costs showing a dead paper.

## A document tied to another aircraft does not count

A paper can be tied to machines in two ways, and the rule reads both as ONE set:

- `documents.equipment_id` (0012), a single tie that no route has ever written.
  It is still read, for backward compatibility: a row somebody wrote by hand
  would otherwise start counting for every aircraft in silence, and reading it
  costs one field.
- `document_equipment` (0142, issue #281): the aircraft an INSURANCE policy
  NAMES, many to many. What the OWNER says the policy names — never a claim of
  ours that the unit is insured (#223).

A paper tied to machines goes in only if at least ONE of them is assigned to the
shoot; otherwise it is another flight's paper and it does not go in — it is not
the insurance of the aircraft that is going to be flown. A paper tied to NONE is
the operator's and keeps counting for every shoot, which is today's behaviour for
every policy that names nothing.

Unlike before issue #302, the ones left out for this reason are NOT dropped in
silence when they would have backed a requirement of this flight:
`DossierPlan.other_aircraft` lists them, so a cover that says «falta el seguro»
next to a policy the operator knows they have explains itself. The sentence it
prints hands the fix back (name the aircraft on the policy), it never rules on
whether the aircraft is insured.

## And since issue #114, a document tied to another PERSON does not either

It is the same sentence on the second axis, and it is what is needed for a shoot
with two pilots to tell the truth. There are papers that evidence an OPERATION
(the operator registration, the public liability insurance, an operational
declaration) and papers that evidence a PERSON: the A1/A3 training, the A2
competence, the radio operator. The A1/A3 against A2 distinction that split 0066
is exactly of this class — it says what *whoever holds it* may do, not what the
company may do.

Hence `PERSONAL_SLOTS`, and hence the rule that comes out of it:

  - **With no crew assigned, everything stays as it was.** The pilot is
    `tenant_settings`'s and a personal paper with no person is theirs. It is the
    solo operator, which is nearly everybody, and not one line of their dossier
    changes.
  - **With crew assigned, each pilot needs their own.** One of the two holding
    the A2 does not qualify the other, and saying it does is exactly the failure
    0066 fixed one level below. The gap **names the person**.
  - **An unassigned personal paper stops evidencing anybody** as soon as there is
    a crew, and it comes out said on the cover page with the action that fixes
    it. It fails closed: the alternative —taking it as good for anybody— is how
    an A1/A3 ends up covering an operation only an A2 covers.

## The operator that is not you

`foreign_operator` says this flight goes under ANOTHER operator's registration
number. Then the registration that backs the requirement is theirs, and we do not
have it: what is on file is the account holder's, which does not cover this
flight. It counts as a gap with its own reason instead of attaching a paper that
is not valid — showing somebody else's registration and vouching for it is the
same family of error as showing an expired insurance.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from aerset_domain.permits.engine import ApplicableRequirement

#: Document slot: `(category, kind)` exactly as the `documents` table stores them
#: and the upload form offers them (`web/src/lib/forms.ts`).
DocumentSlot = tuple[str, str]


@dataclass(frozen=True)
class Proof:
    """A proof of a requirement: **any** of its slots evidences it.

    It exists since issue #82 and it is not sugar. Before, a requirement carried
    a flat list of slots and ALL of them had to be filled, which was correct
    while there was one kind of qualification and one kind of declaration. On
    splitting them —an A2 is not an A1/A3, an STS-EU-02 declaration does not cover
    what an STS-ES-01 covers— that same list would have demanded the four papers
    at once and would have invented three gaps for every declaration filed.

    Between proofs EVERYTHING is still demanded (the operator registration *and*
    the qualification); inside one proof, one is enough. Both cases really exist
    and that is why both levels are needed.
    """

    #: What this is called in front of a person: «falta el seguro», not «falta
    #: PILOT/INSURANCE».
    label: str
    #: The slots that count. None is preferred: all there are get attached, for
    #: the same reason two policies get attached.
    slots: tuple[DocumentSlot, ...]


def _proof(label: str, *slots: DocumentSlot) -> Proof:
    return Proof(label=label, slots=slots)


#: Which document backs each rule of the catalogue. The key is the rule's `code`;
#: the value, the proofs that have to be supplied.
#:
#: **It is a map, not a filter.** Who decides which rules apply is the engine;
#: this only translates «regla» into «papel». A code that is not here —a tenant's
#: own rule, a new one from the catalogue— breaks nothing: it comes out on the
#: cover page as a requirement whose backing document we do not know, which is
#: the truth and is more useful than omitting it.
#:
#: **This is where `DocumentKind`'s vocabulary earns its keep**, and where it can
#: be seen why issue #82 was not an OCR improvement: this map is the only thing
#: that translates an engine verdict into a paper, so a type that does not exist
#: is a distinction the product cannot make.
#:
#: `OTHER` is still a catch-all on purpose in the permits folder —the regional
#: authorisations for protected natural areas have no type of their own and each
#: community issues its own— but **it has stopped being the drain**: what is not
#: known to be anything goes to `UNCLASSIFIED`, which does not appear in this
#: map. Before that, any paper filed under «Permisos de vuelo → Otros» made the
#: protected-area authorisation count as supplied.
#:
#: The same file can back two requirements; the attachments are deduplicated by
#: id, so it is attached once and the index cites it twice.
DOCUMENTS_BY_RULE: dict[str, tuple[Proof, ...]] = {
    "AESA_OPERATOR": (
        _proof("Registro de operador", ("PILOT", "OPERATOR_REGISTRATION")),
        # The three count because the three evidence pilot training, and the real
        # paper in production is precisely the one covering several at once.
        _proof(
            "Titulación de piloto",
            ("PILOT", "PILOT_TRAINING_A1_A3"),
            ("PILOT", "PILOT_COMPETENCE_A2"),
            ("PILOT", "QUALIFICATION"),
        ),
    ),
    "INSURANCE_RC": (_proof("Seguro de responsabilidad civil", ("PILOT", "INSURANCE")),),
    "URBAN_INTERIOR": (
        _proof("Comunicación al Ministerio del Interior", ("FLIGHT_PERMIT", "MIR_REQUEST")),
    ),
    # This rule has TWO ways out written in its own text —A2 at 30 m, or an
    # operational declaration— so its proofs are the two and one is enough. With
    # a single `QUALIFICATION` the first could not be checked: any qualification
    # took it as good, an A1/A3 included, which is exactly the operation that way
    # out does NOT cover.
    #
    # ## WHAT THIS PROOF DOES NOT CHECK: the marking the scenario demands (#232)
    #
    # An STS-01 is flown with a class **C5** aircraft and an STS-02 with **C6**,
    # and that marking is a physical label on the airframe — the same distinction
    # #232 has just written for the inventory. Here only the existence of the
    # declaration's PAPER is looked at, so a shoot with a declaration filed and a
    # machine recorded as unmarked comes out with this requirement backed.
    #
    # **The check is not invented**, because the product does not model the
    # declared scenario yet: the declaration is filed as a document and nothing
    # says WHICH of the five is the one covering this flight, so there is nothing
    # to contrast the class against. What is missing, enumerated so the next
    # issue has it measured and does not rediscover it:
    #
    # 1. That the declaration says its scenario. Today `STS_ES_01`/`STS_EU_02`…
    #    are filing SLOTS, and a declaration filed as `STS_DECLARATION`
    #    («escenario sin especificar») is a normal case, not an error. With no
    #    scenario there is no demandable class.
    # 2. An engine condition about the marking. `KNOWN_CONDITION_KEYS` has none:
    #    the only class key is `unmarked_drone_over_250g`, a boolean about the
    #    ABSENCE of marking above 250 g. «Lleva C5» cannot be expressed, so no
    #    rule of the catalogue demands it today — checked over the ten global
    #    rules, where C5 only appears inside the prose of this very rule.
    # 3. And the confirmation of the label, which is the only one of the three
    #    that already exists since 0090: `Equipment.class_label_confirmed_at`. An
    #    STS demanding C5 over a class inherited from the catalogue would be this
    #    same failure one floor up, and now it can no longer be.
    #
    # Meanwhile the gap is NAMED instead of being taken as covered, in an
    # adviser's voice (#223): see `SCENARIO_CLASS_CAVEAT`, which the cover
    # page prints next to this proof. Keeping quiet about it would leave somebody
    # reading «declaración presentada» as if the machine had been checked, which
    # is exactly the failure shape this issue came to close.
    "SPECIFIC_CATEGORY_DECL": (
        _proof(
            "Competencia A2 o declaración operacional",
            ("PILOT", "PILOT_COMPETENCE_A2"),
            ("FLIGHT_PERMIT", "STS_ES_01"),
            ("FLIGHT_PERMIT", "STS_ES_02"),
            ("FLIGHT_PERMIT", "STS_EU_01"),
            ("FLIGHT_PERMIT", "STS_EU_02"),
            ("FLIGHT_PERMIT", "STS_DECLARATION"),
        ),
    ),
    "CTR_COORDINATION": (
        _proof("Autorización / coordinación de zona (EARO)", ("FLIGHT_PERMIT", "EARO")),
    ),
    "AERODROME_PROXIMITY": (
        _proof("Autorización / coordinación de zona (EARO)", ("FLIGHT_PERMIT", "EARO")),
    ),
    "PROTECTED_AREA_AUTH": (
        # Since 2026-10-19 (migration 0163) the rule is a CONSULTATION to the manager, so the
        # paper that backs it is the manager's answer or, if his norm asks for one, his
        # authorisation. The SLOT keeps its label («Autorización del espacio natural u
        # otra», SLOT_LABEL) because it is the documents form's text and a paper type.
        _proof("Respuesta o autorización del gestor del espacio", ("FLIGHT_PERMIT", "OTHER")),
    ),
}

#: Human labels for each slot, to name a concrete document on the cover page.
#: Same text as the documents form.
SLOT_LABEL: dict[DocumentSlot, str] = {
    ("PILOT", "OPERATOR_REGISTRATION"): "Registro de operador",
    ("PILOT", "PILOT_TRAINING_A1_A3"): "Formación A1/A3",
    ("PILOT", "PILOT_COMPETENCE_A2"): "Competencia A2",
    ("PILOT", "RADIO_OPERATOR"): "Certificado de radiofonista",
    ("PILOT", "QUALIFICATION"): "Titulación de piloto (sin especificar)",
    ("PILOT", "INSURANCE"): "Seguro de responsabilidad civil",
    ("PILOT", "OPERATIONS_MANUAL"): "Manual de operaciones",
    ("PILOT", "SAFETY_STUDY"): "Estudio aeronáutico de seguridad",
    # Issue #239, migration 0109. The label names the PAPER and says nothing about
    # what holding it achieves: article 16(11) of 376/2014 is what demands it, and
    # a label reading «cultura justa acreditada» would be this product issuing a
    # verdict about somebody's compliance (#223).
    ("PILOT", "JUST_CULTURE_POLICY"): "Reglamento interno de cultura justa",
    ("PILOT", "OTHER"): "Otros documentos del piloto",
    ("PILOT", "UNCLASSIFIED"): "Documento sin clasificar",
    ("FLIGHT_PERMIT", "STS_ES_01"): "Declaración operacional STS-ES-01",
    ("FLIGHT_PERMIT", "STS_ES_02"): "Declaración operacional STS-ES-02",
    ("FLIGHT_PERMIT", "STS_EU_01"): "Declaración operacional STS-EU-01",
    ("FLIGHT_PERMIT", "STS_EU_02"): "Declaración operacional STS-EU-02",
    ("FLIGHT_PERMIT", "STS_DECLARATION"): "Declaración operacional (escenario sin especificar)",
    ("FLIGHT_PERMIT", "MIR_REQUEST"): "Comunicación al Ministerio del Interior",
    ("FLIGHT_PERMIT", "EARO"): "Autorización / coordinación de zona (EARO)",
    ("FLIGHT_PERMIT", "OTHER"): "Autorización del espacio natural u otra",
    ("FLIGHT_PERMIT", "UNCLASSIFIED"): "Documento sin clasificar",
}

#: The slots that evidence a PERSON and not an operation (issue #114).
#:
#: The criterion is who AESA issues it to, not who finds it convenient to have
#: it: the A1/A3 training, the A2 competence and the radio operator are titles of
#: a natural person and travel with them if they change production company.
#: `QUALIFICATION` is in because it is the same paper when its scope is not on
#: record (0066).
#:
#: **What is NOT here is as important as what is.** The operator registration is
#: the entity's; the public liability insurance, the operations manual, the
#: safety study and the operational declarations cover the operation and do not
#: change because the pilot changes. Putting one of those here would demand one
#: policy per head, which is an invented gap.
PERSONAL_SLOTS: frozenset[DocumentSlot] = frozenset(
    {
        ("PILOT", "PILOT_TRAINING_A1_A3"),
        ("PILOT", "PILOT_COMPETENCE_A2"),
        ("PILOT", "RADIO_OPERATOR"),
        ("PILOT", "QUALIFICATION"),
    }
)

#: The slot that evidences the OPERATOR, and the only one a foreign operator
#: invalidates.
OPERATOR_SLOT: DocumentSlot = ("PILOT", "OPERATOR_REGISTRATION")

#: The operational declarations, which are `SPECIFIC_CATEGORY_DECL`'s specific-
#: category way out. They are listed apart from the proof because what they fire
#: is not a gap, it is the caveat below.
STS_SLOTS: frozenset[DocumentSlot] = frozenset(
    {
        ("FLIGHT_PERMIT", "STS_ES_01"),
        ("FLIGHT_PERMIT", "STS_ES_02"),
        ("FLIGHT_PERMIT", "STS_EU_01"),
        ("FLIGHT_PERMIT", "STS_EU_02"),
        ("FLIGHT_PERMIT", "STS_DECLARATION"),
    }
)

#: What the attached paper does NOT evidence, said in an adviser's voice (#223)
#: and not kept quiet (issue #232).
#:
#: It is not a gap and that is why it does not travel as one: there is a
#: document, the requirement comes out covered and the cover page's count does
#: not move. What is named is the limit of what that document proves — which is
#: precisely what somebody stops asking themselves as soon as they read
#: «declaración presentada».
#:
#: The sentence says who demands what and ends by handing the check back to
#: whoever is going to fly; it does not rule on whether this operation is valid.
#: The detail of what it would take to be able to check it is next to
#: `SPECIFIC_CATEGORY_DECL`.
SCENARIO_CLASS_CAVEAT = (
    "Un escenario estándar se vuela con aeronave de clase marcada —C5 en STS-01, C6 en "
    "STS-02—, y ese marcado es una etiqueta física del aparato. Aerset no lo contrasta "
    "con esta declaración: la declaración se archiva sin dejar constancia de a qué "
    "escenario ampara. Comprueba que la aeronave que vuela lleva la etiqueta que exige el "
    "escenario que declaraste."
)


@dataclass(frozen=True)
class ShootPilot:
    """Exactly what this module needs of an assigned pilot.

    A flat copy, like `AvailableDocument`, so the module stays pure and the tests
    do not need a database. Observers do NOT go in: there is no requirement in
    the catalogue evidenced with a paper of theirs, and asking them for a
    qualification would be inventing a gap.
    """

    id: str
    name: str
    #: The competence certificate recorded on their file, which is what the
    #: procedure asks for per pilot. Only `constancia.py` reads it, to print it
    #: as a reference; the plan decides nothing with it, because what evidences a
    #: person is the DOCUMENT filed in their name and not a typed-in number.
    competency_cert: str | None = None


class GapReason(StrEnum):
    """Why something is missing. It changes the printed sentence, not the severity."""

    #: There is no usable document in any slot of the proof.
    NO_DOCUMENT = "NO_DOCUMENT"
    #: There is one, but not THIS person's. The proof is personal and that pilot
    #: flies.
    PERSON_WITHOUT_PAPER = "PERSON_WITHOUT_PAPER"
    #: The flight goes under another operator's registration, so the paper that
    #: backs it is theirs and is not in Aerset.
    FOREIGN_OPERATOR = "FOREIGN_OPERATOR"


@dataclass(frozen=True)
class Gap:
    """A proof that is not evidenced, and whose the hole is."""

    proof: Proof
    reason: GapReason = GapReason.NO_DOCUMENT
    #: The person it is missing for. `None` = it is the operation's, nobody's.
    pilot: ShootPilot | None = None
    #: The foreign operator being flown under, when that is the reason.
    operator: str | None = None

    @property
    def text(self) -> str:
        """The line printed in the dossier. It says WHO, which is half the value
        of having several pilots."""
        if self.reason is GapReason.PERSON_WITHOUT_PAPER and self.pilot:
            # «Sin documento vigente» and not «no consta ninguno»: the proof
            # labels are some feminine and some masculine («Titulación de
            # piloto», «Seguro de RC»), so a pronoun would agree wrongly half the
            # time. Seen by opening the PDF, not by running the test.
            return (
                f"{self.proof.label} — sin documento vigente a nombre de "
                f"{self.pilot.name}, que vuela este rodaje"
            )
        if self.reason is GapReason.FOREIGN_OPERATOR:
            who = self.operator or "otro operador"
            return (
                f"{self.proof.label} — este vuelo va bajo el operador {who}, "
                "y su documentación no está en Aerset"
            )
        # "No consta en Aerset" and not "no hay": what we know is what is
        # filed here, and whoever reads this line may well have the paper on the
        # desk without having uploaded it (issue #223).
        return f"{self.proof.label} — no consta en Aerset ningún documento vigente para este vuelo"


class DocumentState(StrEnum):
    """What can be said about a document on the shoot day."""

    VALID = "VALID"
    #: No known expiry date. It goes in, but it is not presumed valid.
    UNVERIFIED = "UNVERIFIED"
    #: Expires before the shoot. It does NOT go in.
    EXPIRED = "EXPIRED"


@dataclass(frozen=True)
class AvailableDocument:
    """What this module needs to know about a row of `documents`.

    A flat copy instead of the ORM model so the tests do not need a database and
    so the module stays pure.
    """

    id: str
    category: str
    kind: str
    title: str
    filename: str
    content_type: str | None
    storage_key: str
    expires_on: date | None
    #: `False` = the date was suggested by the OCR and nobody has confirmed it.
    confirmed: bool = True
    #: The aircraft the paper belongs to, if it is tied to one.
    equipment_id: str | None = None
    #: The person the paper belongs to, if it is tied to one (issue #114). `None`
    #: means «del operador o sin asignar», which is what everything uploaded
    #: before 0068 is worth and the right thing for a company policy.
    crew_member_id: str | None = None
    #: The number of the paper itself —the policy, the case file—, when it is on
    #: record. It travels since issue #235 because the «lo que consta
    #: presentado» block prints it as a reference; the plan does NOT look at it
    #: to decide anything, and it goes last in the list on purpose so as not to
    #: move any existing position.
    doc_number: str | None = None
    #: The aircraft an INSURANCE policy NAMES (`document_equipment`, migration
    #: 0142 — issue #302). Empty = it names none, which is the operator-wide
    #: policy and today's behaviour. The loader only fills it for `INSURANCE`
    #: papers; this module does not look at the kind, it only reads the tie.
    named_equipment_ids: tuple[str, ...] = ()

    @property
    def tied_to(self) -> frozenset[str]:
        """Every machine this paper is tied to, by either of the two ties.

        One set and one rule: the legacy single `equipment_id` (0012, written by
        nothing, read for backward compatibility) and the policy's named aircraft
        (0142). Empty = tied to none, the operator's.
        """
        tied = {str(e) for e in self.named_equipment_ids}
        if self.equipment_id is not None:
            tied.add(str(self.equipment_id))
        return frozenset(tied)


@dataclass(frozen=True)
class AssessedDocument:
    document: AvailableDocument
    state: DocumentState
    #: Short sentence ready to print on the cover page. It says why, with a date.
    note: str

    @property
    def enters(self) -> bool:
        return self.state is not DocumentState.EXPIRED


@dataclass(frozen=True)
class DossierRequirement:
    code: str
    title: str
    authority: str
    deadline: date | None
    blocking: bool
    #: Proofs that evidence it. Empty = it is not evidenced with a paper.
    proofs: tuple[Proof, ...]
    #: The ones that go in, already assessed.
    attached: tuple[AssessedDocument, ...]
    #: The ones left out for being expired.
    discarded: tuple[AssessedDocument, ...]
    #: What is left unevidenced, with its reason and —when the proof is personal—
    #: with the person it is missing for. A proof with two slots and one filled is
    #: covered; a personal proof with two pilots and a single title leaves ONE
    #: gap, the other's.
    gaps: tuple[Gap, ...]
    #: What the catalogue has VERIFIED about this rule's lead time (migration
    #: 0064), copied as it comes from `Rule`. It decides nothing here; the flight
    #: manual prints it, which is the only place in the product where a verified
    #: ABSENCE can be said with its note and its source in view.
    lead_time_days: int | None = None
    lead_time_verified: bool = False
    lead_time_note: str | None = None
    source_url: str | None = None
    reviewed_at: date | None = None

    @property
    def verified_absence(self) -> bool:
        """Is it on record as VERIFIED that this rule carries no lead time to work back from?

        The three conditions at once, and none is spare. `lead_time_verified`
        without `lead_time_days is None` is a checked lead time, which is the
        opposite; and with no note there is nothing to print, because what is
        shown is the written verification, never the flag. 0064's discipline
        carried onto paper: the check is shown, not its result on its own.
        """
        return self.lead_time_verified and self.lead_time_days is None and bool(self.lead_time_note)

    @property
    def conocido(self) -> bool:
        """Do we know which document backs this rule?"""
        return self.code in DOCUMENTS_BY_RULE

    @property
    def cubierto(self) -> bool:
        return bool(self.attached) and not self.gaps

    @property
    def caveats(self) -> tuple[str, ...]:
        """What the papers attached to this requirement do NOT evidence.

        It is computed over what was really attached and not over the rule's
        code: the same `SPECIFIC_CATEGORY_DECL` is covered by two routes, and
        talking about a scenario's marking in front of somebody who resolved it
        with their A2 competence would be a caveat that does not apply — which is
        how people are taught not to read the caveats.
        """
        if any((v.document.category, v.document.kind) in STS_SLOTS for v in self.attached):
            return (SCENARIO_CLASS_CAVEAT,)
        return ()


@dataclass(frozen=True)
class DossierPlan:
    """Everything the cover page has to tell, already decided."""

    shoot_date: date
    requirements: tuple[DossierRequirement, ...]
    #: Documents to attach, deduplicated and in the order of the requirements.
    attached: tuple[AssessedDocument, ...]
    #: Expired ones, deduplicated. They are the cover page's most important
    #: warning.
    expired: tuple[AssessedDocument, ...]
    #: Personal papers (a qualification, a radio operator) that are valid and
    #: **evidence nobody on this shoot** because nobody has them assigned. It is
    #: only filled when there is a crew: without one, an unassigned paper is the
    #: default pilot's and goes in normally.
    personal_unassigned: tuple[AssessedDocument, ...] = ()
    #: Papers that would back a requirement of this flight and were left out
    #: because the machines they are tied to —the aircraft a policy names— are
    #: not assigned to this shoot (issue #302). Only the ones that are not
    #: expired as of the shoot date: an expired one says nothing either way.
    other_aircraft: tuple[AssessedDocument, ...] = ()

    @property
    def blockers(self) -> tuple[DossierRequirement, ...]:
        """Requirements this operation does NOT meet as it is planned.

        They are not called «ilegales» in any string a user sees: we check rules,
        we do not rule on legality —see `dossier.py::_verdict` in the API, which
        is where the whole why is—.

        It is not paperwork that is missing: it is an impediment, and it goes
        first of all.
        """
        return tuple(r for r in self.requirements if r.blocking)

    @property
    def unverified(self) -> tuple[AssessedDocument, ...]:
        return tuple(a for a in self.attached if a.state is DocumentState.UNVERIFIED)

    @property
    def gaps(self) -> tuple[tuple[DossierRequirement, Gap], ...]:
        """Requirement + what it is missing, with its reason and its person."""
        return tuple((req, gap) for req in self.requirements for gap in req.gaps)

    @property
    def verified_absences(self) -> tuple[DossierRequirement, ...]:
        """This flight's requirements whose lack of a lead time is VERIFIED.

        It is what feeds the flight manual's «lo que la norma no exige», and it
        comes out of the catalogue (`permit_rules.lead_time_note`), never out of
        a constant in this repository: the datum already exists and duplicating
        it would mean two truths about a check somebody performed on a particular
        day.

        Today it is zero or one —night flight—, and that is the right answer: of
        the ten global rules only that one has the ABSENCE verified.
        """
        return tuple(r for r in self.requirements if r.verified_absence)

    @property
    def completo(self) -> bool:
        return not self.gaps and not self.expired and not self.blockers


def state_of(expires_on: date | None, reference: date) -> DocumentState:
    """The three states, with NO words attached, against any reference day.

    Extracted from `assess` in wave **70** so that a second surface could ask the
    same question without inheriting the cover page's Spanish sentence.
    `routes/crew.py` counts a person's filed papers by this and paints nothing:
    a JSON field carrying `note` would be a sentence outside the catalogue,
    written in one language on a wire that already knows the reader's.

    **The reference day is the CALLER's and that is the whole reason this is a
    parameter.** The dossier asks as of the SHOOT DATE — an insurance that is good
    today and expires next week does not cover a shoot next month, which is the
    mistake that module exists not to make. A roster has no shoot to ask about, so
    it asks as of today. Two callers, two reference days, **one rule**: had the
    roster written its own three-way comparison, the day somebody moved the
    boundary at `==` would have moved it in one place only, and the symptom would
    be a paper that the dossier lets through and the phone calls expired.

    `None` is UNVERIFIED and never VALID: a paper with no expiry on record is not
    a paper that lasts for ever, it is a paper nobody has dated.
    """
    if expires_on is None:
        return DocumentState.UNVERIFIED
    if expires_on < reference:
        return DocumentState.EXPIRED
    return DocumentState.VALID


def assess(doc: AvailableDocument, shoot_date: date) -> AssessedDocument:
    """Valid, unverified or expired AS OF THE SHOOT DATE.

    The reference is the day of the flight and not «hoy» on purpose: an insurance
    that is good today and expires next week does not cover a shoot next month,
    and that is precisely the mistake this dossier exists not to make.

    **The three-way comparison lives in `state_of` since wave 70** and this
    function is now its wording. The branches below still read the dates
    themselves, and they do it for the NOTE and not for the verdict: «caduca el
    mismo día del rodaje» is a different sentence from «vigente hasta», and both
    are the same `VALID`.
    """
    procedencia = "" if doc.confirmed else " (fecha leída por OCR, sin confirmar)"
    state = state_of(doc.expires_on, shoot_date)

    if doc.expires_on is None:
        return AssessedDocument(
            document=doc,
            state=state,
            note="sin fecha de caducidad registrada: no consta verificado",
        )
    if state is DocumentState.EXPIRED:
        return AssessedDocument(
            document=doc,
            state=state,
            note=f"caducó el {doc.expires_on.isoformat()}{procedencia}",
        )
    if doc.expires_on == shoot_date:
        return AssessedDocument(
            document=doc,
            state=state,
            note=f"caduca el mismo día del rodaje, {doc.expires_on.isoformat()}{procedencia}",
        )
    return AssessedDocument(
        document=doc,
        state=state,
        note=f"vigente hasta el {doc.expires_on.isoformat()}{procedencia}",
    )


def build_plan(
    requirements: Sequence[ApplicableRequirement],
    documents: Iterable[AvailableDocument],
    shoot_date: date,
    *,
    equipment_ids: Iterable[str] = (),
    pilots: Sequence[ShootPilot] = (),
    foreign_operator: str | None = None,
) -> DossierPlan:
    """The dossier plan for THAT shoot.

    `requirements` comes out as it is from `permits.engine.evaluate()`. It is
    neither filtered nor reordered: if the engine says it is needed, it appears.

    `pilotos` are the ones flying THIS shoot, and empty means «el piloto por
    defecto del tenant», which is the behaviour before issue #114 and almost
    everybody's. `foreign_operator` is the name of the operator under whose
    registration the flight goes when it is not the account holder.
    """
    on_shoot = {str(e) for e in equipment_ids}
    by_slot: dict[DocumentSlot, list[AvailableDocument]] = {}
    elsewhere: list[AvailableDocument] = []
    for doc in documents:
        # A paper tied to machines none of which fly this shoot belongs to
        # another flight: out. It is not dropped in silence, though — see
        # `other_aircraft` below and the module header.
        tied = doc.tied_to
        if tied and not (tied & on_shoot):
            elsewhere.append(doc)
            continue
        by_slot.setdefault((doc.category, doc.kind), []).append(doc)

    # The slots THIS flight's requirements are evidenced by: a paper tied to
    # another aircraft is only worth naming on the cover if it would have backed
    # one of them. A policy for a drone that is not flying, on a shoot whose
    # engine asks for no insurance, is noise.
    wanted = {
        slot
        for req in requirements
        for p in DOCUMENTS_BY_RULE.get(req.rule.code, ())
        for slot in p.slots
    }
    other_aircraft = tuple(
        assessed
        for assessed in (assess(d, shoot_date) for d in elsewhere)
        if assessed.enters and (assessed.document.category, assessed.document.kind) in wanted
    )

    built: list[DossierRequirement] = []
    attached: list[AssessedDocument] = []
    expired: list[AssessedDocument] = []
    unassigned: list[AssessedDocument] = []
    seen: set[str] = set()
    seen_expired: set[str] = set()
    seen_unassigned: set[str] = set()

    def _valorados(slots: Iterable[DocumentSlot]) -> list[AssessedDocument]:
        return [assess(d, shoot_date) for slot in slots for d in by_slot.get(slot, [])]

    for req in requirements:
        proofs = DOCUMENTS_BY_RULE.get(req.rule.code, ())
        propios: list[AssessedDocument] = []
        propios_descartados: list[AssessedDocument] = []
        faltas: list[Gap] = []

        for proof in proofs:
            # **ANOTHER operator's registration is neither attached nor counted.**
            # What is on file is the account holder's, and this flight does not go
            # under their number: showing it and vouching for it is the same
            # family of error as showing an expired insurance. We leave before
            # touching `propios`.
            if foreign_operator and OPERATOR_SLOT in proof.slots:
                faltas.append(
                    Gap(
                        proof=proof,
                        reason=GapReason.FOREIGN_OPERATOR,
                        operator=foreign_operator,
                    )
                )
                continue

            personales = [r for r in proof.slots if r in PERSONAL_SLOTS]
            de_operacion = [r for r in proof.slots if r not in PERSONAL_SLOTS]
            by_person = bool(personales) and bool(pilots)

            candidatos = _valorados(de_operacion) + [
                # With crew assigned, a personal paper only evidences whoever
                # holds it. The one assigned to nobody is not attached — same
                # rule as another aircraft's certificate — and comes out on the
                # cover page with the action that fixes it.
                c
                for c in _valorados(personales)
                if not by_person or c.document.crew_member_id is not None
            ]
            if by_person:
                for valorado in _valorados(personales):
                    if (
                        valorado.enters
                        and valorado.document.crew_member_id is None
                        and valorado.document.id not in seen_unassigned
                    ):
                        seen_unassigned.add(valorado.document.id)
                        unassigned.append(valorado)

            # ALL the usable ones of the proof are attached, not «el mejor». With
            # two policies uploaded we do not know which one covers this flight,
            # and leaving the good one out is the expensive failure; carrying one
            # too many is not.
            propios.extend(c for c in candidatos if c.enters)
            propios_descartados.extend(c for c in candidatos if not c.enters)

            # ONE filled OPERATION slot is enough: an STS-ES-01 declaration filed
            # covers the flight whoever pilots it, and leaves no gap for the
            # other three nobody had to file.
            if any(c.enters for c in _valorados(de_operacion)):
                continue

            # The personal side is checked PER PILOT. With no crew assigned this
            # does not run and the usual holds: any usable personal paper covers
            # the proof, because there is one pilot and it is
            # `tenant_settings`'s.
            if by_person:
                for pilot in pilots:
                    if not any(
                        c.enters
                        and c.document.crew_member_id is not None
                        and str(c.document.crew_member_id) == pilot.id
                        for c in _valorados(personales)
                    ):
                        faltas.append(
                            Gap(
                                proof=proof,
                                reason=GapReason.PERSON_WITHOUT_PAPER,
                                pilot=pilot,
                            )
                        )
                continue

            if not any(c.enters for c in candidatos):
                faltas.append(Gap(proof=proof))

        for valorado in propios:
            if valorado.document.id not in seen:
                seen.add(valorado.document.id)
                attached.append(valorado)
        for valorado in propios_descartados:
            if valorado.document.id not in seen_expired:
                seen_expired.add(valorado.document.id)
                expired.append(valorado)

        built.append(
            DossierRequirement(
                code=req.rule.code,
                title=req.rule.title,
                authority=req.rule.authority,
                deadline=req.deadline,
                blocking=req.rule.blocking,
                proofs=proofs,
                attached=tuple(propios),
                discarded=tuple(propios_descartados),
                gaps=tuple(faltas),
                lead_time_days=req.rule.lead_time_days,
                lead_time_verified=req.rule.lead_time_verified,
                lead_time_note=req.rule.lead_time_note,
                source_url=req.rule.source_url,
                reviewed_at=req.rule.reviewed_at,
            )
        )

    return DossierPlan(
        shoot_date=shoot_date,
        requirements=tuple(built),
        attached=tuple(attached),
        expired=tuple(expired),
        personal_unassigned=tuple(unassigned),
        other_aircraft=other_aircraft,
    )
