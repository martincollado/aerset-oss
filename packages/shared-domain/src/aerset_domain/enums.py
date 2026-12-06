# SPDX-License-Identifier: AGPL-3.0-or-later
from enum import StrEnum


class Plan(StrEnum):
    # The ladder, low to high. STUDIO was renamed to EXPERT and BASIC inserted
    # between FREE and PRO; migration 0015 rewrites the persisted value and pins
    # the set with a CHECK constraint. entitlements.PLAN_INFO['order'] carries the
    # ladder position for the UI — do not infer order from this declaration.
    FREE = "FREE"
    BASIC = "BASIC"
    PRO = "PRO"
    EXPERT = "EXPERT"


class MemberRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class SubscriptionStatus(StrEnum):
    NONE = "NONE"
    TRIALING = "TRIALING"
    ACTIVE = "ACTIVE"
    PAST_DUE = "PAST_DUE"
    CANCELED = "CANCELED"


class ProjectStatus(StrEnum):
    IDEA = "IDEA"
    PREPRO = "PREPRO"
    SHOOT = "SHOOT"
    POST = "POST"
    DELIVERED = "DELIVERED"
    PUBLISHED = "PUBLISHED"


class Environment(StrEnum):
    URBAN = "URBAN"
    RURAL = "RURAL"
    COASTAL = "COASTAL"
    INDUSTRIAL = "INDUSTRIAL"
    PROTECTED_NATURAL = "PROTECTED_NATURAL"


class EquipmentCategory(StrEnum):
    DRONE_FPV = "DRONE_FPV"
    DRONE_STAB = "DRONE_STAB"
    # Radio controller. It carries its own serial number, which paperwork asks for.
    REMOTE = "REMOTE"
    CAMERA = "CAMERA"
    LENS = "LENS"
    GIMBAL = "GIMBAL"
    BATTERY = "BATTERY"
    FILTER = "FILTER"
    ACCESSORY = "ACCESSORY"


DRONE_CATEGORIES = {EquipmentCategory.DRONE_FPV, EquipmentCategory.DRONE_STAB}


class EquipmentStatus(StrEnum):
    OPERATIONAL = "OPERATIONAL"
    MAINTENANCE = "MAINTENANCE"
    RETIRED = "RETIRED"


class SpecSource(StrEnum):
    """Where an aircraft's weight and class marking came from.

    This is not metadata: those two numbers feed the permit engine, so a verdict
    resting on them is only worth what the numbers are worth. A weight we
    verified against the manufacturer's sheet and a weight somebody typed are
    different evidence, and whoever reads the verdict is entitled to know which
    one they are looking at.

    The values are ordered worst-last by `SPEC_SOURCE_RANK`: when several
    aircraft feed one fact, the least verified one governs. Same shape as the
    GIS verdict, which lands on `desconocido` rather than guessing.
    """

    #: Copied from `equipment_models`, a row the platform reviewed, and still
    #: equal to it. Editing the weight or the class drops this to USER.
    CATALOG = "CATALOG"
    #: The operator typed it. Usable for everything; simply not ours to vouch for.
    USER = "USER"
    #: Recorded before provenance was tracked (migration 0055) and not derivable.
    #: Never silently promoted to CATALOG — an unverifiable claim is not a
    #: verified one.
    UNKNOWN = "UNKNOWN"


#: Worst wins. Used when several aircraft contribute to the same engine input.
SPEC_SOURCE_RANK: dict[SpecSource, int] = {
    SpecSource.CATALOG: 0,
    SpecSource.USER: 1,
    SpecSource.UNKNOWN: 2,
}


def worst_spec_source(sources: list[SpecSource]) -> SpecSource | None:
    """The least verified source of the lot; None when there is nothing to rank."""
    if not sources:
        return None
    return max(sources, key=lambda s: SPEC_SOURCE_RANK[s])


class ShootStatus(StrEnum):
    PLANNED = "PLANNED"
    PERMITS_PENDING = "PERMITS_PENDING"
    READY = "READY"
    DONE = "DONE"
    CANCELLED = "CANCELLED"


class OperationType(StrEnum):
    """How the pilot keeps the aircraft in sight — a field the MIR asks for."""

    VLOS = "VLOS"  # visual line of sight
    EVLOS = "EVLOS"  # extended VLOS (with observers)
    BVLOS = "BVLOS"  # beyond VLOS


class CrewRole(StrEnum):
    """What a person does ON THIS SHOOT (migration 0068, issue #114).

    The role lives on the assignment and not on the record, and that is the
    decision: the same person pilots on Tuesday and observes on Thursday, so an
    `es_piloto` on the record would be a claim about somebody that is only true
    per operation.

    Two values and no more, and the missing one is deliberate: there is no
    `OPERADOR` here because an operator is not a person of the crew —it is the
    entity under whose number the flight happens— and it lives in
    `flight_operators`.
    """

    #: Whoever is at the controls. It is the role whose PAPERWORK depends on who
    #: it is: the A1/A3 versus A2 distinction of 0066 accredits a specific
    #: person, not the operation (see `dossier.PERSONAL_SLOTS`).
    PILOT = "PILOT"
    #: Observer. In EVLOS it is not a checkbox: it is a person with a name and a
    #: document, and the Ministry's form asks for them one by one.
    OBSERVER = "OBSERVER"


class RepairedBy(StrEnum):
    """Who did a repair (migration 0072, issue #113).

    Three values because they are three different things to store, not three
    labels: one stores nothing, another stores a reference to a record and the
    third stores text. The migration's `CHECK` enforces both implications in
    both directions, so a `CREW` with no person and an `OPERATOR` with a person
    are states the database does not accept.
    """

    #: The operator themselves. Neither a record nor a workshop: the case of
    #: almost everything that gets fixed on site.
    OPERATOR = "OPERATOR"
    #: A person of the crew (`crew_members`, 0068). It is LINKED and the name is
    #: not copied: a copy turns «Juan» and «Juan García» into two people and,
    #: worse, survives the deletion of the record — and erasing somebody has to
    #: take with it whatever says who they are.
    CREW = "CREW"
    #: An outside workshop. It is not a person, so here free text is the right
    #: answer and not a shortcoming.
    WORKSHOP = "WORKSHOP"


class PermitRequestStatus(StrEnum):
    PENDING = "PENDING"
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    NOT_REQUIRED = "NOT_REQUIRED"


class ChecklistSection(StrEnum):
    PERMITS = "PERMITS"
    GEAR = "GEAR"
    PREFLIGHT = "PREFLIGHT"


class ChecklistState(StrEnum):
    TODO = "TODO"
    DONE = "DONE"
    N_A = "N_A"


class VideoProvider(StrEnum):
    YOUTUBE = "YOUTUBE"
    VIMEO = "VIMEO"


class DocumentCategory(StrEnum):
    """What the sector actually files, in two folders."""

    PILOT = "PILOT"  # the pilot's documents
    FLIGHT_PERMIT = "FLIGHT_PERMIT"  # flight permits


class DocumentKind(StrEnum):
    """Which PAPER this is — never which flights it permits.

    That distinction is the whole of issue #82 and it is not pedantry: it came
    out of the three documents production actually holds. The single
    `QUALIFICATION` value used to cover "A1/A3, A2, STS, radiofonista", and those
    do not authorise the same operations, so `dossier.DOCUMENTS_BY_RULE` —
    the bridge from a rule the engine fired to the paper that backs it — could
    only ever say "some qualification is attached".

    Two traps are written into the shape of this enum:

    - **One paper can carry several qualifications, so the paper is what gets a
      value and not the privilege.** The real AESA document in production is a
      `Certificado de conocimientos teóricos de piloto a distancia`, filed by its
      owner under the title `Certificado A1, A3, STS`: one PDF, three things
      accredited. A value per privilege would have forced that row to lie about
      itself whichever value it took. `PILOT_TRAINING_A1_A3` and
      `PILOT_COMPETENCE_A2` are two different documents AESA issues; the paper
      that covers both at once keeps `QUALIFICATION`, which now means *this
      accredits pilot training and we have not established which*.
    - **`OTHER` is load-bearing and must not be the drain.** It is a real slot in
      `DOCUMENTS_BY_RULE` (`PROTECTED_AREA_AUTH`, because each region issues
      its own authorisation and there is no national type to name), so anything
      that landed there for lack of a better value made a protected-area
      authorisation look attached. `UNCLASSIFIED` is where "we do not know" goes,
      and it backs no rule at all.

    The three unspecific values below are the answer to a question nobody can
    answer from the row: they are kept, never migrated away from, and listed in
    `UNSPECIFIC_DOCUMENT_KINDS`.
    """

    # --- PILOT folder -------------------------------------------------------
    #: UAS operator registration (AESA). Backs `AESA_OPERATOR`.
    OPERATOR_REGISTRATION = "OPERATOR_REGISTRATION"
    #: A1/A3 training: it enables subcategories A1 and A3 of the open category.
    PILOT_TRAINING_A1_A3 = "PILOT_TRAINING_A1_A3"
    #: A2 competence. It is the paper that opens the «A2 a 30 m» exit of
    #: `SPECIFIC_CATEGORY_DECL`; an A1/A3 does not open it, and that is the
    #: difference the engine could not see.
    PILOT_COMPETENCE_A2 = "PILOT_COMPETENCE_A2"
    #: Radio operator certificate. No rule of the catalogue reads it TODAY; it
    #: has a value of its own so it stops landing in `OTHER`, which they do read.
    RADIO_OPERATOR = "RADIO_OPERATOR"
    #: A pilot qualification whose scope is not on record, or that covers several
    #: at once. The historical value, kept: see the header.
    QUALIFICATION = "QUALIFICATION"
    #: Third-party liability insurance. Backs `INSURANCE_RC`. Its company goes in
    #: `documents.issuer` and its policy number in `doc_number`.
    INSURANCE = "INSURANCE"
    #: Operations manual. No rule reads it today; a value of its own for the same
    #: reason as the radio operator certificate.
    OPERATIONS_MANUAL = "OPERATIONS_MANUAL"
    #: Aeronautical safety study. The same.
    SAFETY_STUDY = "SAFETY_STUDY"
    #: The operator's own JUST-CULTURE RULES (issue #239, decision 6, migration
    #: 0109). Article 16(11) of Regulation (EU) 376/2014 has every organisation
    #: adopt internal rules «previa consulta a los representantes de su personal»
    #: setting out how just-culture principles are guaranteed inside it, and in
    #: Spain the DGAC can require them to be revised before they come into use
    #: (Royal Decree 1088/2020, article 3). It is a paper an operator has to hold
    #: and typically does not, and this product exists to not lose that kind of
    #: paper.
    #:
    #: **It backs no rule of the engine and it must not**, which is the whole
    #: reason this value could be added at all. `permits/engine.py` reads seven
    #: FLIGHT conditions and no paperwork, and `dossier.DOCUMENTS_BY_RULE` is what
    #: bridges a fired rule to a paper — so a kind with no entry there is a filing
    #: slot and nothing more. Filing this document does not make anybody comply
    #: with article 16(11) and no screen may say it does (#223).
    #:
    #: **The operational authorisation is deliberately NOT here** (decision 6 of
    #: the same day): that one WOULD touch `DOCUMENTS_BY_RULE` and the permit
    #: engine, so it goes as its own issue if a customer ever brings one.
    JUST_CULTURE_POLICY = "JUST_CULTURE_POLICY"

    # --- FLIGHT_PERMIT folder ----------------------------------------------
    #: Operational declaration, by scenario. A declaration filed under one
    #: scenario does not cover an operation under another, so the scenario IS the
    #: kind: there is no separate «scope» field because there would be nothing to
    #: put in it that is not already here.
    STS_ES_01 = "STS_ES_01"
    STS_ES_02 = "STS_ES_02"
    STS_EU_01 = "STS_EU_01"
    STS_EU_02 = "STS_EU_02"
    #: An operational declaration whose scenario is not on record. Historical.
    STS_DECLARATION = "STS_DECLARATION"
    #: Prior notice to the Ministry of the Interior. Backs `URBAN_INTERIOR`.
    MIR_REQUEST = "MIR_REQUEST"
    #: Zone authorisation or coordination. Backs `CTR_COORDINATION` and
    #: `AERODROME_PROXIMITY`.
    EARO = "EARO"

    # --- Both folders -------------------------------------------------------
    #: Another paper, CHOSEN by a person. It still backs `PROTECTED_AREA_AUTH`
    #: in the permits folder.
    OTHER = "OTHER"
    #: It could not be established which paper this is. **It backs no rule at
    #: all**, and that is what separates it from `OTHER`: it is where an
    #: automatic reading that is not sure goes, instead of inventing a kind that
    #: would change the paperwork somebody is required to hold in order to fly.
    UNCLASSIFIED = "UNCLASSIFIED"


#: The kinds that do NOT state which paper this is. None of them is filled in
#: automatically and no migration converts a row into something else from here:
#: if the paper had to be read again to find out, whoever holds it knows, not us.
UNSPECIFIC_DOCUMENT_KINDS = frozenset(
    {DocumentKind.QUALIFICATION, DocumentKind.STS_DECLARATION, DocumentKind.UNCLASSIFIED}
)


#: Which kinds are offered in each folder. It is the same split the form paints
#: (`apps/web/src/lib/forms.ts`), and `test_document_kinds.py` crosses the two
#: files so they cannot drift apart — same discipline as `test_brand.py`.
DOCUMENT_KINDS_BY_CATEGORY: dict[DocumentCategory, tuple[DocumentKind, ...]] = {
    DocumentCategory.PILOT: (
        DocumentKind.OPERATOR_REGISTRATION,
        DocumentKind.PILOT_TRAINING_A1_A3,
        DocumentKind.PILOT_COMPETENCE_A2,
        DocumentKind.RADIO_OPERATOR,
        DocumentKind.QUALIFICATION,
        DocumentKind.INSURANCE,
        DocumentKind.OPERATIONS_MANUAL,
        DocumentKind.SAFETY_STUDY,
        # In the PILOT folder and not in `FLIGHT_PERMIT`, although it permits
        # nothing: that folder is the one that backs the engine's rules
        # (`DOCUMENTS_BY_RULE` reads `FLIGHT_PERMIT/OTHER` for
        # `PROTECTED_AREA_AUTH`), and putting a paper that authorises nothing
        # beside the ones that do is how it ends up being read as one. It goes
        # where the operations manual and the safety study go: the operator's own
        # papers about how the operator works.
        DocumentKind.JUST_CULTURE_POLICY,
        DocumentKind.OTHER,
        DocumentKind.UNCLASSIFIED,
    ),
    DocumentCategory.FLIGHT_PERMIT: (
        DocumentKind.STS_ES_01,
        DocumentKind.STS_ES_02,
        DocumentKind.STS_EU_01,
        DocumentKind.STS_EU_02,
        DocumentKind.STS_DECLARATION,
        DocumentKind.MIR_REQUEST,
        DocumentKind.EARO,
        DocumentKind.OTHER,
        DocumentKind.UNCLASSIFIED,
    ),
}


class KindConfidence(StrEnum):
    """How much the automatic reading trusts what it proposes.

    It is a SELF-ASSESSMENT by the model, not a measurement of ours, which is
    why it is only used to decide whether the proposal writes itself or waits
    for somebody to accept it (`documents/extract.py::_proposed_kind`). It is never
    shown as though it were a probability.
    """

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class OcrStatus(StrEnum):
    PENDING = "PENDING"
    DONE = "DONE"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class ChecklistOrigin(StrEnum):
    """Where a checklist item comes from — and whether evaluate_shoot owns it.

    ENGINE rows are DERIVED from the permit engine: every evaluation deletes and
    rebuilds them, so nothing a pilot writes may live there. OPERATIONAL rows are
    the field checklists (preflight / postflight / preshoot) the operator runs and
    personalises; the evaluation must never touch them. Without this
    discriminator, re-evaluating a shoot silently destroys the pilot's work.
    """

    ENGINE = "ENGINE"
    OPERATIONAL = "OPERATIONAL"


class ChecklistKind(StrEnum):
    """The three operational checklists. Complementary to the permit checklist,
    never a replacement for it."""

    PREFLIGHT = "PREFLIGHT"
    POSTFLIGHT = "POSTFLIGHT"
    PRESHOOT = "PRESHOOT"


class ChecklistBacking(StrEnum):
    """What backs one operational checklist line (issue #229, migration 0094).

    `OPERATIONAL` is our operating criterion, or the tenant's, and says so.
    `SOURCED` is anchored on a published text and then carries `source_url` and
    `reviewed_at` — the discipline of `permit_rules`. Deliberately NOT a spectrum:
    everything that is not that promise is a criterion, said out loud.

    It is NULL on an `origin = 'ENGINE'` row, because a derived row's provenance
    already lives on the rule it came from. The three house checklists of issue
    #229 are `OPERATIONAL` end to end. The catalogue and the reasoning are in
    `aerset_domain/checklists.py`.
    """

    OPERATIONAL = "OPERATIONAL"
    SOURCED = "SOURCED"
