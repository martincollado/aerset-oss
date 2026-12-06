# SPDX-License-Identifier: AGPL-3.0-or-later
"""What goes into the field dossier and what does not. It pins the semantics — do not loosen it.

What these tests defend is a single sentence: a dossier with the insurance
expired is worse than carrying nothing.
"""

from datetime import date

from aerset_domain.dossier import (
    DOCUMENTS_BY_RULE,
    SLOT_LABEL,
    AvailableDocument,
    DocumentState,
    Proof,
    assess,
    build_plan,
)
from aerset_domain.enums import Environment
from aerset_domain.permits.engine import Rule, ShootContext, evaluate

SHOOT = date(2026, 9, 15)

OPERATOR = Rule("AESA_OPERATOR", "Registro de operador", "AESA", None, {}, "Operador registrado")
SEGURO = Rule("INSURANCE_RC", "Seguro de RC", "—", None, {}, "Seguro vigente")
CTR = Rule(
    "CTR_COORDINATION", "Coordinación CTR", "ENAIRE", 15, {"in_ctr": True}, "Coordinación CTR"
)
NOCTURNO = Rule("NIGHT_OPS", "Operación nocturna", "AESA", 5, {"is_night": True}, "Nocturno OK")
BLOQUEANTE = Rule(
    "URBAN_CLASS_MARKING",
    "Dron sin marcado de clase",
    "AESA",
    None,
    {"environment": ["URBAN"], "unmarked_drone_over_250g": True},
    "Aeronave apta",
    blocking=True,
)
OWN = Rule("REGLA_DEL_TENANT", "Permiso del ayuntamiento", "Ayuntamiento", 10, {}, "Permiso")

CATALOG = [BLOQUEANTE, OPERATOR, SEGURO, CTR, NOCTURNO]


def doc(**kw) -> AvailableDocument:
    base = {
        "id": kw.pop("id", "d1"),
        "category": kw.pop("category", "PILOT"),
        "kind": kw.pop("kind", "INSURANCE"),
        "title": kw.pop("title", "Póliza"),
        "filename": kw.pop("filename", "poliza.pdf"),
        "content_type": kw.pop("content_type", "application/pdf"),
        "storage_key": kw.pop("storage_key", "t/documentos/x.pdf"),
        "expires_on": kw.pop("expires_on", date(2027, 1, 1)),
    }
    return AvailableDocument(**base, **kw)


def ranuras_vacias(plan) -> set:
    """The slots of the proofs that were left uncovered, flattened.

    A proof can have several slots and one is enough to cover it, so what can be
    asserted is «esta prueba se quedó vacía»; this flattens it so the assertions
    can go on being written in the table's vocabulary.
    """
    return {ranura for _, missing_one in plan.gaps for ranura in missing_one.proof.slots}


def requirements(ctx: ShootContext, rules=None):
    return evaluate(ctx, rules if rules is not None else CATALOG, SHOOT)


def ctx(**kw) -> ShootContext:
    return ShootContext(environment=kw.pop("environment", Environment.RURAL), **kw)


# --- expiry ------------------------------------------------------------------


def test_valid_when_it_expires_after_the_shoot():
    v = assess(doc(expires_on=date(2026, 9, 16)), SHOOT)
    assert v.state is DocumentState.VALID
    assert v.enters


def test_expiring_before_the_shoot_is_expired_even_if_it_is_valid_today():
    """The cut-off is the SHOOT'S DATE, not today. An insurance that is valid
    this week and expires next does NOT cover a flight next month."""
    v = assess(doc(expires_on=date(2026, 9, 14)), SHOOT)
    assert v.state is DocumentState.EXPIRED
    assert not v.enters
    assert "2026-09-14" in v.note


def test_expiring_on_the_same_day_goes_in_but_says_so():
    v = assess(doc(expires_on=SHOOT), SHOOT)
    assert v.state is DocumentState.VALID
    assert "mismo día" in v.note


def test_with_no_date_it_is_not_presumed_valid():
    v = assess(doc(expires_on=None), SHOOT)
    assert v.state is DocumentState.UNVERIFIED
    assert v.enters  # it is the operator's real paper: without it there is nothing to show
    assert "no consta verificado" in v.note


def test_an_unconfirmed_ocr_date_is_just_as_strict():
    """It fails towards the safe side and leaves a record of where the date comes from."""
    v = assess(doc(expires_on=date(2026, 1, 1), confirmed=False), SHOOT)
    assert v.state is DocumentState.EXPIRED
    assert "OCR" in v.note


# --- what the engine decides -------------------------------------------------


def test_the_dossier_of_a_free_flight_is_not_that_of_one_in_ctr():
    libre = build_plan(requirements(ctx()), [], SHOOT)
    en_ctr = build_plan(requirements(ctx(in_ctr=True)), [], SHOOT)

    free_codes = {r.code for r in libre.requirements}
    ctr_codes = {r.code for r in en_ctr.requirements}
    assert "CTR_COORDINATION" not in free_codes
    assert "CTR_COORDINATION" in ctr_codes
    # And it therefore asks for a paper the other one does not ask for.
    assert ("FLIGHT_PERMIT", "EARO") in ranuras_vacias(en_ctr)
    assert ("FLIGHT_PERMIT", "EARO") not in ranuras_vacias(libre)


def test_only_documents_for_that_flights_requirements_go_in():
    """An uploaded EARO is not attached to a flight that is not in a CTR."""
    earo = doc(id="earo", category="FLIGHT_PERMIT", kind="EARO", title="EARO Santander")
    plan = build_plan(requirements(ctx()), [earo], SHOOT)
    assert [a.document.id for a in plan.attached] == []

    plan_ctr = build_plan(requirements(ctx(in_ctr=True)), [earo], SHOOT)
    assert [a.document.id for a in plan_ctr.attached] == ["earo"]


def test_a_requirement_with_no_paper_produces_no_gap():
    """Night flight is a condition of the operation, not a certificate."""
    plan = build_plan(requirements(ctx(is_night=True)), [], SHOOT)
    nocturno = next(r for r in plan.requirements if r.code == "NIGHT_OPS")
    assert nocturno.proofs == ()
    assert nocturno.gaps == ()
    assert all(req.code != "NIGHT_OPS" for req, _ in plan.gaps)


def test_an_unknown_rule_is_declared_instead_of_disappearing():
    plan = build_plan(requirements(ctx(), rules=[OWN]), [], SHOOT)
    req = plan.requirements[0]
    assert req.code == "REGLA_DEL_TENANT"
    assert not req.conocido
    assert req.proofs == ()


def test_a_blocker_comes_out_separately_and_is_not_paperwork():
    plan = build_plan(
        requirements(ctx(environment=Environment.URBAN, unmarked_drone_over_250g=True)),
        [],
        SHOOT,
    )
    assert [r.code for r in plan.blockers] == ["URBAN_CLASS_MARKING"]
    assert not plan.completo


# --- the plan ----------------------------------------------------------------


def test_the_expired_one_does_not_go_in_and_the_gap_is_declared():
    caducado = doc(id="viejo", expires_on=date(2026, 3, 1), title="Póliza 2025")
    plan = build_plan(requirements(ctx()), [caducado], SHOOT)

    assert [a.document.id for a in plan.attached] == []
    assert [a.document.id for a in plan.expired] == ["viejo"]
    assert ("PILOT", "INSURANCE") in ranuras_vacias(plan)
    assert not plan.completo


def test_a_valid_insurance_covers_the_expired_one_in_the_same_slot():
    """Having last year's policy uploaded cannot turn into a gap: the gap is
    having NONE that can be used."""
    plan = build_plan(
        requirements(ctx()),
        [
            doc(id="viejo", expires_on=date(2026, 3, 1)),
            doc(id="nuevo", expires_on=date(2027, 3, 1)),
        ],
        SHOOT,
    )
    assert [a.document.id for a in plan.attached] == ["nuevo"]
    assert [a.document.id for a in plan.expired] == ["viejo"]
    assert ("PILOT", "INSURANCE") not in ranuras_vacias(plan)


def test_a_document_from_another_aircraft_does_not_go_in():
    atado = doc(id="otro", equipment_id="dron-b")
    plan = build_plan(requirements(ctx()), [atado], SHOOT, equipment_ids=["dron-a"])
    assert plan.attached == ()

    plan_ok = build_plan(requirements(ctx()), [atado], SHOOT, equipment_ids=["dron-b"])
    assert [a.document.id for a in plan_ok.attached] == ["otro"]


# --- the aircraft a policy NAMES (issue #302, `document_equipment` 0142) ------


def _insurance_gap(plan) -> bool:
    return ("PILOT", "INSURANCE") in ranuras_vacias(plan)


def test_a_policy_that_names_no_aircraft_keeps_counting_for_every_shoot():
    """Today's behaviour for the operator-wide policy, with or without aircraft."""
    wide = doc(id="flota")
    for kit in ([], ["dron-a"], ["dron-a", "dron-b"]):
        plan = build_plan(requirements(ctx()), [wide], SHOOT, equipment_ids=kit)
        assert [a.document.id for a in plan.attached] == ["flota"]
        assert plan.other_aircraft == ()


def test_a_policy_goes_in_when_ONE_of_the_aircraft_it_names_flies():
    named = doc(id="casco", named_equipment_ids=("dron-a", "dron-b"))
    plan = build_plan(requirements(ctx()), [named], SHOOT, equipment_ids=["dron-b", "dron-c"])
    assert [a.document.id for a in plan.attached] == ["casco"]
    assert not _insurance_gap(plan)
    assert plan.other_aircraft == ()


def test_a_policy_that_names_only_other_aircraft_does_not_back_this_flight():
    """The issue's rule: it is another aircraft's policy. It is left out, the
    insurance comes out as a gap, and the cover SAYS why instead of keeping quiet."""
    other = doc(id="inspire", named_equipment_ids=("dron-b",))
    plan = build_plan(requirements(ctx()), [other], SHOOT, equipment_ids=["dron-a"])
    assert plan.attached == ()
    assert _insurance_gap(plan)
    assert [a.document.id for a in plan.other_aircraft] == ["inspire"]


def test_with_no_aircraft_assigned_a_policy_that_names_aircraft_fails_CLOSED():
    """Nothing says the shoot flies the aircraft the policy names, so it does not
    back it — the same answer the legacy single tie has always given."""
    named = doc(id="casco", named_equipment_ids=("dron-a",))
    plan = build_plan(requirements(ctx()), [named], SHOOT)
    assert plan.attached == ()
    assert _insurance_gap(plan)
    assert [a.document.id for a in plan.other_aircraft] == ["casco"]


def test_the_legacy_tie_and_the_named_aircraft_are_ONE_set():
    """`documents.equipment_id` (0012) is still read: either tie on the shoot lets
    the paper in, and neither on it keeps it out."""
    both = doc(id="ambos", equipment_id="dron-a", named_equipment_ids=("dron-b",))
    assert both.tied_to == frozenset({"dron-a", "dron-b"})
    for kit in (["dron-a"], ["dron-b"]):
        plan = build_plan(requirements(ctx()), [both], SHOOT, equipment_ids=kit)
        assert [a.document.id for a in plan.attached] == ["ambos"]
    plan = build_plan(requirements(ctx()), [both], SHOOT, equipment_ids=["dron-c"])
    assert plan.attached == ()


def test_a_policy_for_another_aircraft_is_only_named_when_it_would_have_counted():
    """Noise is not advice: an expired policy says nothing either way, and one for
    a slot no requirement of this flight asks for is not mentioned."""
    expired = doc(id="vieja", expires_on=date(2026, 1, 1), named_equipment_ids=("dron-b",))
    plan = build_plan(requirements(ctx()), [expired], SHOOT, equipment_ids=["dron-a"])
    assert plan.other_aircraft == ()
    # No requirement asks for insurance: the catalogue without the rule.
    no_insurance = [r for r in CATALOG if r.code != "INSURANCE_RC"]
    named = doc(id="casco", named_equipment_ids=("dron-b",))
    plan = build_plan(requirements(ctx(), no_insurance), [named], SHOOT, equipment_ids=["dron-a"])
    assert plan.other_aircraft == ()


def test_a_policy_for_another_aircraft_does_not_hide_the_one_that_flies():
    mine = doc(id="mini", named_equipment_ids=("dron-a",))
    other = doc(id="inspire", named_equipment_ids=("dron-b",))
    plan = build_plan(requirements(ctx()), [mine, other], SHOOT, equipment_ids=["dron-a"])
    assert [a.document.id for a in plan.attached] == ["mini"]
    assert not _insurance_gap(plan)
    assert [a.document.id for a in plan.other_aircraft] == ["inspire"]


def test_a_file_backing_two_requirements_is_attached_once():
    """`FLIGHT_PERMIT/OTHER` is a catch-all and `PILOT/*` can repeat across
    rules: the index may cite it twice, the PDF cannot carry it twice."""
    compartido = doc(id="uno", kind="OPERATOR_REGISTRATION")
    two_rules = [OPERATOR, Rule("AESA_OPERATOR_BIS", "Otra", "AESA", None, {}, "x")]
    DOCUMENTS_BY_RULE["AESA_OPERATOR_BIS"] = (
        Proof("Registro de operador", (("PILOT", "OPERATOR_REGISTRATION"),)),
    )
    try:
        plan = build_plan(requirements(ctx(), rules=two_rules), [compartido], SHOOT)
        assert [a.document.id for a in plan.attached] == ["uno"]
        assert all(r.attached for r in plan.requirements)
    finally:
        del DOCUMENTS_BY_RULE["AESA_OPERATOR_BIS"]


def test_complete_when_everything_the_engine_asks_for_is_in_force():
    plan = build_plan(
        requirements(ctx()),
        [
            doc(id="reg", kind="OPERATOR_REGISTRATION", expires_on=date(2029, 1, 1)),
            doc(id="tit", kind="QUALIFICATION", expires_on=date(2028, 1, 1)),
            doc(id="seg", kind="INSURANCE", expires_on=date(2027, 1, 1)),
        ],
        SHOOT,
    )
    assert plan.completo
    assert {a.document.id for a in plan.attached} == {"reg", "tit", "seg"}


def test_every_mapped_slot_has_a_human_label():
    """Without this the cover would say «falta PILOT/INSURANCE» in front of an officer."""
    for evidence in DOCUMENTS_BY_RULE.values():
        for evidence_item in evidence:
            assert evidence_item.label.strip()
            for ranura in evidence_item.slots:
                assert ranura in SLOT_LABEL


# --- the vocabulary of kinds (issue #82) -------------------------------------

URBANO = Rule(
    "SPECIFIC_CATEGORY_DECL",
    "Determinar la categoría",
    "AESA",
    30,
    {"environment": ["URBAN"]},
    "Categoría determinada",
)
PROTEGIDO = Rule(
    "PROTECTED_AREA_AUTH",
    "Autorización en espacio natural",
    "Órgano gestor",
    30,
    {"in_protected_area": True},
    "Autorización obtenida",
)


def test_a_proof_with_several_slots_is_covered_with_ONE():
    """The heart of #82: one declared scenario leaves no gap for the others.

    On splitting `STS_DECLARATION` into four, treating them as independent slots
    would have asked for the four declarations at once — three invented gaps for
    every perfectly declared operation.
    """
    declaracion = doc(
        id="sts", category="FLIGHT_PERMIT", kind="STS_ES_01", expires_on=date(2027, 1, 1)
    )
    plan = build_plan(
        requirements(ctx(environment=Environment.URBAN), rules=[URBANO]), [declaracion], SHOOT
    )
    req = plan.requirements[0]
    assert [a.document.id for a in req.attached] == ["sts"]
    assert req.gaps == ()
    assert req.cubierto


def test_an_A1_A3_does_not_accredit_the_A2_route():
    """What the product could not say before this issue.

    `SPECIFIC_CATEGORY_DECL` has two routes and one of them is «A2 a 30 m». With
    a single `QUALIFICATION` any qualification took it as accredited, an A1/A3
    included, which is exactly the operation an A1/A3 does NOT cover.
    """
    a1a3 = doc(id="a1a3", kind="PILOT_TRAINING_A1_A3", expires_on=date(2028, 1, 1))
    a2 = doc(id="a2", kind="PILOT_COMPETENCE_A2", expires_on=date(2028, 1, 1))

    only_a1a3 = build_plan(
        requirements(ctx(environment=Environment.URBAN), rules=[URBANO]), [a1a3], SHOOT
    )
    assert not only_a1a3.requirements[0].cubierto

    with_a2 = build_plan(
        requirements(ctx(environment=Environment.URBAN), rules=[URBANO]), [a1a3, a2], SHOOT
    )
    assert with_a2.requirements[0].cubierto


def test_the_unclassified_backs_no_rule():
    """`UNCLASSIFIED` exists for this and that is why it cannot be `OTHER`.

    `FLIGHT_PERMIT/OTHER` backs the protected-space authorisation —each region
    issues its own and there is no state-wide kind to name—, so while the drawer
    for «no sé qué es» was that one, any paper filed there made an authorisation
    nobody had obtained appear as supplied.
    """
    unclassified = doc(
        id="x", category="FLIGHT_PERMIT", kind="UNCLASSIFIED", expires_on=date(2027, 1, 1)
    )
    plan = build_plan(
        requirements(ctx(in_protected_area=True), rules=[PROTEGIDO]), [unclassified], SHOOT
    )
    assert not plan.requirements[0].cubierto
    assert plan.attached == ()

    elegido = doc(id="y", category="FLIGHT_PERMIT", kind="OTHER", expires_on=date(2027, 1, 1))
    with_paper = build_plan(
        requirements(ctx(in_protected_area=True), rules=[PROTEGIDO]), [elegido], SHOOT
    )
    assert with_paper.requirements[0].cubierto


def test_the_registration_and_the_qualification_are_still_TWO_proofs():
    """Within a proof one slot is enough; across proofs everything is demanded.
    Without the second level, having the registration uploaded would cover having
    no qualification at all."""
    only_registration = build_plan(
        requirements(ctx(), rules=[OPERATOR]),
        [doc(id="reg", kind="OPERATOR_REGISTRATION", expires_on=date(2029, 1, 1))],
        SHOOT,
    )
    assert not only_registration.requirements[0].cubierto
    assert [c.proof.label for c in only_registration.requirements[0].gaps] == [
        "Titulación de piloto"
    ]


def test_the_paper_that_accredits_several_things_still_works():
    """The real production row: a «Certificado de conocimientos teóricos» that
    its owner titled «Certificado A1, A3, STS». `QUALIFICATION` still covers the
    qualification, which is exactly why 0066 does not reclassify."""
    plan = build_plan(
        requirements(ctx(), rules=[OPERATOR]),
        [
            doc(id="reg", kind="OPERATOR_REGISTRATION", expires_on=date(2029, 1, 1)),
            doc(id="tit", kind="QUALIFICATION", expires_on=date(2027, 9, 30)),
        ],
        SHOOT,
    )
    assert plan.requirements[0].cubierto


# --- what an attached paper does NOT prove (issue #232) ----------------------

SPECIFIC = Rule(
    "SPECIFIC_CATEGORY_DECL",
    "Categoría específica: A2 a 30 m o declaración operacional",
    "AESA",
    30,
    {},
    "Categoría determinada",
)


def _sts_doc():
    return doc(
        id="sts",
        category="FLIGHT_PERMIT",
        kind="STS_ES_01",
        title="Declaración operacional STS-ES-01",
        filename="sts.pdf",
    )


def _a2_doc():
    return doc(id="a2", kind="PILOT_COMPETENCE_A2", title="Competencia A2", filename="a2.pdf")


def _requirement(papers):
    plan = build_plan(requirements(ctx(), rules=[SPECIFIC]), papers, SHOOT)
    return next(r for r in plan.requirements if r.code == "SPECIFIC_CATEGORY_DECL")


def test_a_filed_declaration_says_what_it_does_not_prove():
    """An STS-01 is flown with a C5 aircraft and an STS-02 with a C6, and that
    marking is a physical label — the same distinction #232 wrote for the
    inventory. Nothing here contrasts it, because a filed declaration does not
    record WHICH scenario it covers, so the gap is NAMED instead of invented.
    """
    req = _requirement([_sts_doc()])
    # The requirement really is covered: this is not a gap, it is the limit of
    # what the paper demonstrates.
    assert req.cubierto
    assert not req.gaps
    assert len(req.caveats) == 1
    assert "C5" in req.caveats[0] and "C6" in req.caveats[0]


def test_the_A2_route_gets_no_word_about_scenarios():
    """The same rule is covered by two paths. Talking about a scenario's class
    marking in front of somebody who solved it with their A2 competence is a
    notice that does not apply — which is how people are taught not to read
    notices (`engine.py`)."""
    assert _requirement([_a2_doc()]).caveats == ()


def test_a_requirement_with_nothing_attached_says_nothing_either():
    """A caveat qualifies a paper. With no paper there is a gap, and the gap
    already speaks for itself."""
    req = _requirement([])
    assert req.gaps
    assert req.caveats == ()
