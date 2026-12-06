# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is ON RECORD as filed for this flight, with its date and its reference.

Issue #235. Pure and clockless, like `dossier.py`: in come the manual's plan, the
shoot's procedure rows and the operator's data; out come FACTS, one per line,
ready to print.

## This module's frontier is a sentence, and it is what makes it useful

**This does not say what is filed: it says what is on record in Aerset.** The
difference is not a nuance of style. The reference of a filing is typed by a
person in `/studio/rodajes/…/operaciones`, the status is marked by that same
person, and the extension that fills in the Ministry's form **returns no
acknowledgement and no reference** — checked against `apps/extension`, which does
not make a single write back. So a row that says «presentada» is the operator's
claim about their own filing, not a receipt from the administration.

Saying it out loud is what separates this section from a promise: in front of an
agent, «consta marcada como presentada el 5, referencia X» can be sustained; «la
comunicación está presentada» is not something this product can sustain.

## Why it is a section and not one more table

Because it answers half the question the manual exists to answer. The other half
—what the norm says— lives in `regimen.py`. Together they are the issue's
sentence: «esto es lo que dice la norma que te aplica, y esto es lo que consta
presentado».

## What is left out, with its reason

The DOCUMENTS already travel attached behind with their index, so they are not
repeated here one by one: what goes in is the fact a paper does not state on its
own —that the insurance has an expiry and which one, that the operator
registration has a number and which one, that this pilot has a qualification on
record in their name—. Repeating the index in another section is how a manual
turns into a bundle nobody leafs through.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from aerset_domain.dossier import (
    PERSONAL_SLOTS,
    DossierPlan,
    ShootPilot,
)
from aerset_domain.enums import PermitRequestStatus

#: The third-party liability insurance slot. It is the only document whose
#: EXPIRY is the fact —the rest are read off the index of annexes.
INSURANCE_SLOT = ("PILOT", "INSURANCE")

#: The warning that heads the block. It is not small print: it is what stops
#: «consta presentada» being read as «la administración lo tiene».
CAVEAT = (
    "Lo que sigue es lo anotado en Aerset por el propio operador, no un acuse de la "
    "administración: el estado y la referencia de cada trámite se teclean a mano. Contrasta cada "
    "línea con tu justificante antes de apoyarte en ella."
)


@dataclass(frozen=True)
class RecordedProcedure:
    """A row of `permit_requests` flattened, like `AvailableDocument`.

    A flat copy so this module stays pure and its tests need no database.
    """

    rule_code: str
    title: str
    status: PermitRequestStatus
    filed_on: date | None = None
    reference: str | None = None


#: The block's three groups, in the order they are read: first what belongs to
#: THIS flight, then who the operator is and what they are covered with, and last
#: who flies. They are labels and not an enumeration with logic behind them: they
#: exist because without them «Seguro de responsabilidad civil» appeared TWICE in
#: a row —once as a procedure and once as an archived paper— and read as a
#: contradiction. Seen by opening the PDF, not by running the code.
GROUP_PROCEDURES = "Trámites de este vuelo"
GROUP_OPERATOR = "Operador y cobertura"
GROUP_CREW = "Quién vuela"


@dataclass(frozen=True)
class RecordedFact:
    """One line of the block: about what, what is on record, with what reference."""

    #: Which label it groups under. The manual paints the label when it changes.
    group: str
    subject: str
    #: The sentence that gets printed. It always starts with «consta» or with «no
    #: consta»: the subject of this block is OUR record, never the world.
    on_record: str
    reference: str | None = None
    #: For the colour. `False` is painted grey —it is a gap, not an error—
    #: because an unrecorded procedure is not the same as an unmet requirement:
    #: the shortcomings section already says that, and painting it red here would
    #: count it twice.
    present: bool = False


def _as_date(d: date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def _procedure_text(t: RecordedProcedure) -> tuple[str, bool]:
    """What is on record about a procedure, and whether that counts as recorded."""
    when = _as_date(t.filed_on)
    match t.status:
        case PermitRequestStatus.SUBMITTED:
            if when:
                return f"consta marcada como presentada el {when}", True
            # Filed with no date is a real state: the row is marked by hand and
            # `submitted_at` is only written when the status moves to SUBMITTED
            # through the route. The gap is stated instead of inventing a date.
            return "consta marcada como presentada, sin fecha registrada", True
        case PermitRequestStatus.APPROVED:
            suffix = f", presentada el {when}" if when else ""
            return f"consta marcada como aprobada{suffix}", True
        case PermitRequestStatus.REJECTED:
            return "consta marcada como rechazada", True
        case PermitRequestStatus.NOT_REQUIRED:
            return "consta marcada como no aplicable a este vuelo", True
        case _:
            # PENDING is the row the engine creates when it evaluates the shoot,
            # so it exists for EVERY applicable rule —the permanent ones too,
            # like the insurance—. «No consta presentada» there would read as a
            # breach; what is on record is that the row is there and nobody has
            # marked it.
            return "consta anotado, sin marcar como presentado", False


def what_is_on_record(
    plan: DossierPlan,
    *,
    procedures: Iterable[RecordedProcedure] = (),
    operator_registration: str | None = None,
    other_operator: str | None = None,
    pilots: Sequence[ShootPilot] = (),
    default_pilot: str | None = None,
) -> tuple[RecordedFact, ...]:
    """The paperwork facts of THIS flight, in the order they are read.

    The order is the one an agent asks in: first this flight's procedures, then
    the operator's identity, then the insurance, and last who flies with what
    accreditation.
    """
    by_code = {t.rule_code: t for t in procedures}
    facts: list[RecordedFact] = []

    # --- 1 · the procedures the engine computed for this flight ----------------
    for req in plan.requirements:
        if req.blocking:
            # A blocker is not a procedure anybody files: there is no row to look
            # at, and saying «no consta presentado» would invite filing it.
            continue
        recorded = by_code.get(req.code)
        if recorded is None:
            facts.append(
                RecordedFact(
                    group=GROUP_PROCEDURES,
                    subject=req.title,
                    on_record="no consta ningún trámite anotado en Aerset para este vuelo",
                )
            )
            continue
        text, present = _procedure_text(recorded)
        facts.append(
            RecordedFact(
                group=GROUP_PROCEDURES,
                subject=req.title,
                on_record=text,
                reference=recorded.reference or None,
                present=present,
            )
        )

    # --- 2 · the operator registration ----------------------------------------
    # With somebody else's operator the number that covers the flight is THEIRS,
    # and we do not have it: the shortcomings section already says so, and the
    # fact is repeated here so the registration line is not read as this flight's.
    if other_operator:
        facts.append(
            RecordedFact(
                group=GROUP_OPERATOR,
                subject="Registro de operador UAS",
                on_record=(
                    f"este vuelo va bajo el operador {other_operator}; su registro no consta "
                    "en Aerset"
                ),
            )
        )
    elif operator_registration:
        facts.append(
            RecordedFact(
                group=GROUP_OPERATOR,
                subject="Registro de operador UAS",
                on_record="consta anotado en la ficha del operador",
                reference=operator_registration,
                present=True,
            )
        )
    else:
        facts.append(
            RecordedFact(
                group=GROUP_OPERATOR,
                subject="Registro de operador UAS",
                on_record="no consta ningún número anotado en la ficha del operador",
            )
        )

    # --- 3 · the insurance, the only paper whose EXPIRY is the fact ------------
    policies = [
        v for v in plan.attached if (v.document.category, v.document.kind) == INSURANCE_SLOT
    ]
    if policies:
        for assessed in policies:
            facts.append(
                RecordedFact(
                    group=GROUP_OPERATOR,
                    subject="Seguro de responsabilidad civil",
                    on_record=f"consta archivado «{assessed.document.title}», {assessed.note}",
                    reference=assessed.document.doc_number,
                    present=True,
                )
            )
    else:
        expired = any(
            (v.document.category, v.document.kind) == INSURANCE_SLOT for v in plan.expired
        )
        facts.append(
            RecordedFact(
                group=GROUP_OPERATOR,
                subject="Seguro de responsabilidad civil",
                on_record=(
                    "consta archivado uno caducado a la fecha del rodaje; no se ha anexado"
                    if expired
                    else "no consta ningún seguro vigente archivado en Aerset"
                ),
            )
        )

    # --- 4 · who flies and what is on record in their name (issue #114) --------
    facts.extend(_qualifications(plan, pilots, default_pilot))
    return tuple(facts)


def _qualifications(
    plan: DossierPlan,
    pilots: Sequence[ShootPilot],
    default_pilot: str | None,
) -> list[RecordedFact]:
    """Accreditation PER PERSON, which is half the value of #114.

    With no crew assigned, what the product knows is stated —the operator's
    default pilot— without pretending there is a crew nobody declared. It is the
    same asymmetry as the manual's crew section.
    """
    if not pilots:
        return [
            RecordedFact(
                group=GROUP_CREW,
                subject="Piloto",
                on_record=(
                    f"consta {default_pilot} como piloto por defecto del operador; este "
                    "rodaje no tiene reparto asignado"
                    if default_pilot
                    else "no consta ningún piloto: ni reparto asignado a este rodaje ni piloto "
                    "por defecto en la ficha del operador"
                ),
                present=bool(default_pilot),
            )
        ]

    out: list[RecordedFact] = []
    for pilot in pilots:
        theirs = [
            v
            for v in plan.attached
            if (v.document.category, v.document.kind) in PERSONAL_SLOTS
            and v.document.crew_member_id is not None
            and str(v.document.crew_member_id) == pilot.id
        ]
        if theirs:
            titles = " · ".join(v.document.title for v in theirs)
            line = f"consta a su nombre: {titles}"
        else:
            line = "no consta ninguna titulación archivada a su nombre en Aerset"
        out.append(
            RecordedFact(
                group=GROUP_CREW,
                subject=f"Piloto · {pilot.name}",
                on_record=line,
                reference=pilot.competency_cert,
                present=bool(theirs),
            )
        )
    return out
