# SPDX-License-Identifier: AGPL-3.0-or-later
"""The paperwork depends on WHO flies (issue #114). Pins the semantics.

The sentence these tests defend is a single one: **one of the two pilots holding
the A2 does not qualify the other.** It is the distinction 0066 drew —A1/A3
against A2— applied one floor higher up, where it really bites: the engine
decides what is needed, the dossier decides whether it is there, and until today
the dossier only knew how to answer «somebody holds a qualification».

Pure, with no database and no clock, just like `test_dossier.py`.
"""

from datetime import date

from aerset_domain.dossier import (
    PERSONAL_SLOTS,
    AvailableDocument,
    GapReason,
    ShootPilot,
    build_plan,
)
from aerset_domain.enums import Environment
from aerset_domain.permits.engine import Rule, ShootContext, evaluate

SHOOT = date(2026, 9, 15)

OPERATOR = Rule("AESA_OPERATOR", "Registro de operador", "AESA", None, {}, "Operador registrado")
ESPECIFICA = Rule(
    "SPECIFIC_CATEGORY_DECL",
    "Categoría específica: A2 a 30 m o declaración operacional",
    "AESA",
    30,
    {},
    "Declarada",
)

ANA = ShootPilot(id="p-ana", name="Ana Ruiz")
BRUNO = ShootPilot(id="p-bruno", name="Bruno Sáez")


def doc(**kw) -> AvailableDocument:
    base = {
        "id": kw.pop("id"),
        "category": kw.pop("category", "PILOT"),
        "kind": kw.pop("kind", "PILOT_COMPETENCE_A2"),
        "title": kw.pop("title", "Competencia A2"),
        "filename": kw.pop("filename", "a2.pdf"),
        "content_type": "application/pdf",
        "storage_key": "t/documentos/x.pdf",
        "expires_on": kw.pop("expires_on", date(2029, 1, 1)),
    }
    return AvailableDocument(**base, **kw)


def plan_de(documents, *, pilots=(), rules=(OPERATOR,), foreign_operator=None):
    return build_plan(
        evaluate(ShootContext(environment=Environment.RURAL), list(rules), SHOOT),
        documents,
        SHOOT,
        pilots=pilots,
        foreign_operator=foreign_operator,
    )


# --- the vocabulary -------------------------------------------------------------


def test_the_personal_is_what_AESA_issues_to_a_person():
    """The criterion of `PERSONAL_SLOTS`, written as an assertion.

    What is NOT in it matters as much as what is: the operator registration
    belongs to the entity, and the insurance, the manual and the declarations
    cover the operation. Putting one of those in there would demand a policy per
    head, which is an invented gap.
    """
    assert ("PILOT", "PILOT_COMPETENCE_A2") in PERSONAL_SLOTS
    assert ("PILOT", "PILOT_TRAINING_A1_A3") in PERSONAL_SLOTS
    assert ("PILOT", "QUALIFICATION") in PERSONAL_SLOTS
    assert ("PILOT", "RADIO_OPERATOR") in PERSONAL_SLOTS
    assert ("PILOT", "OPERATOR_REGISTRATION") not in PERSONAL_SLOTS
    assert ("PILOT", "INSURANCE") not in PERSONAL_SLOTS
    assert ("FLIGHT_PERMIT", "STS_ES_01") not in PERSONAL_SLOTS


# --- with no crew: NOTHING changes ----------------------------------------------


def test_with_no_crew_a_qualification_with_no_owner_still_counts():
    """The solo operator, which is nearly everybody, does not notice this issue.

    It is the property that makes this deployable: with no crew assigned the
    pilot is the one from `tenant_settings` and a paper with no person is theirs,
    exactly as before 0068.
    """
    plan = plan_de(
        [
            doc(id="reg", kind="OPERATOR_REGISTRATION", title="Registro"),
            doc(id="a2"),
        ]
    )
    assert plan.requirements[0].cubierto
    assert plan.gaps == ()
    assert plan.personal_unassigned == ()


# --- with two pilots: each one their own ----------------------------------------


def test_one_pilots_A2_does_not_qualify_the_other_and_the_gap_NAMES_THEM():
    """The issue's whole sentence, in one test.

    Ana holds her A2 competence; Bruno flies the same shoot and holds none.
    Before this the dossier took the qualification as covered and there was no way
    to see the gap. Now there is a gap, and it says whose it is — a «something is
    missing» with two pilots in front tells nobody what to do.
    """
    plan = plan_de(
        [
            doc(id="reg", kind="OPERATOR_REGISTRATION", title="Registro"),
            doc(id="a2-ana", crew_member_id="p-ana"),
        ],
        pilots=(ANA, BRUNO),
    )
    faltas = [c for _, c in plan.gaps]
    assert [c.reason for c in faltas] == [GapReason.PERSON_WITHOUT_PAPER]
    assert faltas[0].pilot == BRUNO
    assert "Bruno Sáez" in faltas[0].text
    # And Ana's paper does go behind: the gap is Bruno's, not the dossier's.
    assert [a.document.id for a in plan.attached] == ["reg", "a2-ana"]


def test_with_each_pilots_own_qualification_nothing_is_missing():
    plan = plan_de(
        [
            doc(id="reg", kind="OPERATOR_REGISTRATION", title="Registro"),
            doc(id="a2-ana", crew_member_id="p-ana"),
            doc(id="a13-bruno", kind="PILOT_TRAINING_A1_A3", crew_member_id="p-bruno"),
        ],
        pilots=(ANA, BRUNO),
    )
    assert plan.gaps == ()
    assert plan.completo


def test_a_qualification_with_no_person_stops_accrediting_and_it_IS_SAID():
    """It fails closed, and with the action in front.

    The alternative —taking as good for anybody a paper that is not on record in
    anybody's name— is how an A1/A3 would end up covering an operation only an A2
    covers. So it is not attached, it covers nobody, and it comes out named in its
    own section with what has to be done.
    """
    plan = plan_de(
        [
            doc(id="reg", kind="OPERATOR_REGISTRATION", title="Registro"),
            doc(id="a2-suelto", title="Competencia A2 (sin asignar)"),
        ],
        pilots=(ANA,),
    )
    assert [d.document.id for d in plan.personal_unassigned] == ["a2-suelto"]
    assert "a2-suelto" not in [a.document.id for a in plan.attached]
    assert [c.pilot for _, c in plan.gaps] == [ANA]


def test_an_expired_qualification_of_that_person_does_not_accredit_them():
    """Expiry and person are two filters and both are applied. An A2 of Ana's that
    expired yesterday leaves Ana unaccredited, not «half accredited»."""
    plan = plan_de(
        [
            doc(id="reg", kind="OPERATOR_REGISTRATION", title="Registro"),
            doc(id="a2-ana", crew_member_id="p-ana", expires_on=date(2026, 9, 1)),
        ],
        pilots=(ANA,),
    )
    assert [c.reason for _, c in plan.gaps] == [GapReason.PERSON_WITHOUT_PAPER]
    assert [d.document.id for d in plan.expired] == ["a2-ana"]


# --- observers are not asked for papers -----------------------------------------


def test_an_observer_produces_no_gap_because_nothing_is_asked_of_them():
    """`build_plan` only receives PILOTS, and that is why this test is written
    about the call: demanding a qualification from an observer would invent a gap
    per person recorded, which is the fastest way for nobody to record them."""
    plan = plan_de(
        [
            doc(id="reg", kind="OPERATOR_REGISTRATION", title="Registro"),
            doc(id="a2-ana", crew_member_id="p-ana"),
        ],
        pilots=(ANA,),
    )
    assert plan.gaps == ()


# --- the operational declaration covers everybody -------------------------------


def test_an_operational_declaration_covers_the_flight_whoever_pilots_it():
    """The asymmetry that justifies marking the personal by SLOT and not by proof:
    within the same proof, the A2 accredits a person and the STS-ES-01 accredits
    the operation. With the declaration filed nobody's A2 is missing."""
    plan = plan_de(
        [doc(id="sts", category="FLIGHT_PERMIT", kind="STS_ES_01", title="STS-ES-01")],
        pilots=(ANA, BRUNO),
        rules=(ESPECIFICA,),
    )
    assert plan.gaps == ()
    assert [a.document.id for a in plan.attached] == ["sts"]


def test_with_no_declaration_both_A2s_are_needed():
    plan = plan_de(
        [doc(id="a2-ana", crew_member_id="p-ana")],
        pilots=(ANA, BRUNO),
        rules=(ESPECIFICA,),
    )
    assert [c.pilot for _, c in plan.gaps] == [BRUNO]


# --- the operator that is not you ------------------------------------------------


def test_the_account_holders_registration_does_NOT_cover_a_flight_under_another_operator():
    """What the dossier cannot assert.

    With an external operator, the registration backing the flight is THEIRS, and
    it is not in LOWLEVEL. Attaching the account holder's would be showing a
    correct paper that does not cover this flight — the same family of error as
    showing an expired insurance, and that is why it is neither attached nor
    counted.
    """
    plan = plan_de(
        [doc(id="reg", kind="OPERATOR_REGISTRATION", title="Registro del titular")],
        pilots=(ANA,),
        foreign_operator="PRODUCTORA CANTÁBRICA SL",
    )
    faltas = {c.reason for _, c in plan.gaps}
    assert GapReason.FOREIGN_OPERATOR in faltas
    assert "reg" not in [a.document.id for a in plan.attached]
    text = next(c.text for _, c in plan.gaps if c.reason is GapReason.FOREIGN_OPERATOR)
    assert "PRODUCTORA CANTÁBRICA SL" in text


def test_an_external_operator_does_not_touch_the_other_proofs():
    """It only invalidates the REGISTRATION slot. Ana's qualification is still
    Ana's whoever she flies under: a qualification belongs to the person, not to
    the operator.
    """
    plan = plan_de(
        [doc(id="a2-ana", crew_member_id="p-ana")],
        pilots=(ANA,),
        foreign_operator="PRODUCTORA CANTÁBRICA SL",
    )
    assert [a.document.id for a in plan.attached] == ["a2-ana"]
    assert [c.reason for _, c in plan.gaps] == [GapReason.FOREIGN_OPERATOR]
