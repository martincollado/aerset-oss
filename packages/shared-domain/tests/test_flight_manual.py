# SPDX-License-Identifier: AGPL-3.0-or-later
"""The flight manual: the curated citations, the regime and what is on record. Issue #235.

Three different things are pinned here, and none of them replaces LOOKING at the
PDF —that is `scripts/dossier_preview.py`—:

1. **The contract of a citation.** Source, verification date and literal text, per
   block. A test cannot check that a transcription is faithful (a person does that
   with EUR-Lex in front of them, and it is written in the header of `regime.py`),
   but it can stop a citation getting in with no source, with no date or empty —
   which is how a drafted legal claim slips through.
2. **That an UNCONFIRMED class does not assert a class regime** (#232 reaching the
   paper). It is the property that decides what gets printed, and it is checked by
   DIFFERENCE: the same aircraft with the label confirmed and unconfirmed has to
   come out different. If one day they come out the same, this block stopped doing
   anything.
3. **That «lo que consta» speaks about OUR record and about nothing else.** Every
   sentence starts with «consta» or «no consta», and no reference is made up.
"""

from __future__ import annotations

import re
from datetime import date

import pytest

from aerset_domain.dossier import AvailableDocument, ShootPilot, build_plan
from aerset_domain.enums import Environment, PermitRequestStatus
from aerset_domain.on_record import (
    GROUP_CREW,
    GROUP_OPERATOR,
    GROUP_PROCEDURES,
    RecordedProcedure,
    what_is_on_record,
)
from aerset_domain.permits.engine import Rule, ShootContext, evaluate
from aerset_domain.regime import (
    ART_4_1_B,
    ART_5_1,
    ART_20,
    CITATIONS,
    OPEN_020_1,
    OPEN_020_2,
    OPEN_030_1,
    OPEN_040_1,
    OPEN_040_2,
    cited_regime,
)

SHOOT = date(2026, 9, 15)


# ---------------------------------------------------------------------------
# 1 · The contract of a curated citation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("citation", CITATIONS, ids=lambda c: c.reference)
def test_every_citation_carries_its_source_its_date_and_a_literal_quote(citation) -> None:
    """The three fields per BLOCK, which is what the issue asks for in those words.

    A block with no source is a claim of ours; with no date, a claim with no
    expiry; with no text, a reference to something nobody has read.
    """
    assert citation.source_url.startswith("https://"), "a source with no URL cannot be checked"
    assert isinstance(citation.reviewed_at, date)
    assert citation.text.strip(), "an empty quote cites nothing"
    assert citation.reference.strip()
    assert citation.vintage.strip(), (
        "without the specific consolidation, the reference identifies no text"
    )


@pytest.mark.parametrize("citation", CITATIONS, ids=lambda c: c.reference)
def test_a_quote_is_transcribed_whole_and_never_summarised(citation) -> None:
    """The cheap signals that somebody summarised instead of transcribing.

    They do not prove fidelity —that cannot be automated— but they close the two
    easy ways of degrading a quote: trimming it with an ellipsis and leaving it as
    a shred too short to say anything.
    """
    assert len(citation.text) >= 60, "a two-word quote does not hold up a regime"
    assert "…" not in citation.text and "..." not in citation.text, (
        "a trimmed quote leaves out precisely the condition somebody needs"
    )
    # And the scars of having transcribed from the wrong place. The PDF of the
    # local corpus comes out of the extractor with soft hyphens and double spaces
    # inside the words —«distan cia», «pr evea»—, so these three signals are
    # exactly what shows up when somebody copies from there instead of from the
    # official document. It is not cosmetic: #235 already found that that PDF is
    # an old consolidation and gives an expired date for article 20.
    assert "­" not in citation.text, "soft hyphen: this comes from the PDF, not from the source"
    assert "  " not in citation.text, "double space: a scar left by the PDF extractor"
    assert "\n" not in citation.text and "\t" not in citation.text


@pytest.mark.parametrize("citation", CITATIONS, ids=lambda c: c.reference)
def test_a_quote_survives_the_PDF_encoding(citation) -> None:
    """WinAnsi, which is the only thing the PDF base fonts know how to write.

    This house's scar: sanitising against latin-1 turned every em dash into a
    question mark without raising anything. Here the text is a third party's and
    cannot be rewritten so that it fits, so what has to be known is whether it
    fits.
    """
    for field in (citation.reference, citation.text, citation.source_url, citation.provenance):
        field.encode("cp1252")


def test_the_reference_names_the_regulation_and_the_article() -> None:
    """The reference is there to LOOK IT UP, so it has to say where."""
    for citation in CITATIONS:
        assert "2019/947" in citation.reference
        assert re.search(r"art[íi]culo \d|UAS\.OPEN\.\d{3}", citation.reference), citation.reference


def test_the_article_22_transitional_is_NOT_among_the_citations() -> None:
    """The closed window is not printed, and it is a written decision.

    Its own text closes it on 31/12/2023. Citing it in 2026 would be noise with
    the look of a rule in front of somebody deciding whether to take off. It is
    pinned so that putting it back forces deleting this test, which is the
    conversation.
    """
    assert not any("artículo 22" in c.reference for c in CITATIONS)


# ---------------------------------------------------------------------------
# 2 · The regime, and the label that is not on record as confirmed
# ---------------------------------------------------------------------------


def test_with_no_weight_there_is_no_regime_to_name() -> None:
    assert cited_regime(None, "C0", marking_confirmed=True) is None


@pytest.mark.parametrize(
    ("weight", "marking", "subcategories", "citations"),
    [
        (249, "C0", ("A1",), (OPEN_020_2,)),
        (890, "C1", ("A1",), (OPEN_020_1,)),
        (1800, "C2", ("A2", "A3"), (OPEN_030_1, OPEN_040_1, OPEN_040_2)),
        (3900, "C3", ("A3",), (OPEN_040_1, OPEN_040_2)),
    ],
)
def test_a_CONFIRMED_class_label_names_its_own_subcategory(
    weight, marking, subcategories, citations
):
    """With the label confirmed the manual does assert a class regime.

    And article 20 does NOT appear: that is the regime of a non-conforming
    aircraft, and citing it here would suggest that this one is.
    """
    regime = cited_regime(weight, marking, marking_confirmed=True)
    assert regime is not None
    assert regime.subcategories == subcategories
    assert regime.rests_on_the_class
    assert regime.citations == citations
    assert ART_20 not in regime.citations


def test_an_UNCONFIRMED_class_label_does_not_assert_a_class_regime() -> None:
    """#232's central property reaching the paper, measured by DIFFERENCE.

    `equipment.eas_class` may carry a C2 inherited from the catalogue, which
    describes the MODEL's current production and not this unit. With no
    confirmation the manual falls to the transitional regime, cites article 20 and
    names the action that closes it.

    Confirmed is compared against unconfirmed instead of asserting a value: the
    day the two answers coincide, this block will have stopped doing anything and
    nobody would notice looking at just one.
    """
    confirmed = cited_regime(1800, "C2", marking_confirmed=True)
    unconfirmed = cited_regime(1800, "C2", marking_confirmed=False)
    assert confirmed is not None and unconfirmed is not None

    assert confirmed.subcategories == ("A2", "A3")
    assert unconfirmed.subcategories == ("A3",), "with no confirmed label there is no A2"
    assert unconfirmed.subcategories != confirmed.subcategories
    assert not unconfirmed.rests_on_the_class
    assert ART_20 in unconfirmed.citations and ART_20 not in confirmed.citations
    # The marking is still SAID —it is in the inventory row— and what changes is
    # what gets asserted with it.
    assert unconfirmed.class_marking == "C2"
    assert "confirmado" in unconfirmed.note


def test_no_marking_at_all_is_the_transitional_regime_and_says_which_action_closes_it() -> None:
    """`LEGACY` and `None` are the same fact written twice (see `catalog.py`)."""
    for marking in (None, "LEGACY", "legacy"):
        regime = cited_regime(900, marking, marking_confirmed=False)
        assert regime is not None
        assert regime.subcategories == ("A3",)
        assert regime.citations[0] is ART_20, (
            "the transitional rule comes first: it places the aircraft"
        )
        assert not regime.rests_on_the_class
        assert "documentación del fabricante" in regime.note


def test_a_sub_250_g_without_marking_lands_in_A1_through_article_20() -> None:
    """The case that looks like an exception and is the rule read whole.

    Article 20, point (a), puts a non-conforming aircraft under 250 g into A1; and
    point 5, letter (b), of UAS.OPEN.020 refers back to that article, so the
    condition that applies to it is point 2 of that section. The two citations
    together, or neither of them stands on its own.
    """
    regime = cited_regime(199, None, marking_confirmed=False)
    assert regime is not None
    assert regime.subcategories == ("A1",)
    assert regime.citations == (ART_20, OPEN_020_2)


def test_above_25_kg_the_open_category_does_not_reach_and_the_norm_says_where_to_go() -> None:
    regime = cited_regime(26_000, "C3", marking_confirmed=True)
    assert regime is not None
    assert regime.subcategories == ()
    assert regime.citations == (ART_4_1_B, ART_5_1)


def test_every_regime_the_product_can_print_comes_with_at_least_one_citation() -> None:
    """A regime block with no citation would be the block from before #235.

    The whole grid of what an `equipment` row can hold is walked, because the
    combination that is missing is exactly the one that comes out unbacked.
    """
    for weight in (120, 249, 500, 900, 1800, 3900, 24_000, 26_000):
        for marking in (None, "LEGACY", "C0", "C1", "C2", "C3", "C4"):
            for confirmed in (True, False):
                regime = cited_regime(weight, marking, marking_confirmed=confirmed)
                assert regime is not None
                assert regime.citations, (weight, marking, confirmed)
                assert regime.note.strip()


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 3 · What is on record as filed
# ---------------------------------------------------------------------------

OPERATOR = Rule("AESA_OPERATOR", "Registro de operador", "AESA", None, {}, "Operador registrado")
INSURANCE = Rule("INSURANCE_RC", "Seguro de RC", "—", None, {}, "Seguro vigente")
MIR = Rule(
    "URBAN_INTERIOR",
    "Comunicación previa al Ministerio del Interior",
    "Ministerio del Interior",
    5,
    {"environment": ["URBAN"]},
    "Comunicación presentada",
)
BLOCKER = Rule(
    "URBAN_CLASS_MARKING",
    "Dron sin marcado de clase",
    "AESA",
    None,
    {"environment": ["URBAN"], "unmarked_drone_over_250g": True},
    "Aeronave apta",
    blocking=True,
)
CATALOGUE = [BLOCKER, OPERATOR, INSURANCE, MIR]

MIR_TITLE = "Comunicación previa al Ministerio del Interior"


def _doc(**kw) -> AvailableDocument:
    base = {
        "id": kw.pop("id"),
        "category": kw.pop("category", "PILOT"),
        "kind": kw.pop("kind", "INSURANCE"),
        "title": kw.pop("title", "Póliza RC"),
        "filename": "x.pdf",
        "content_type": "application/pdf",
        "storage_key": "t/x.pdf",
        "expires_on": kw.pop("expires_on", date(2027, 3, 31)),
    }
    return AvailableDocument(**base, **kw)


def _plan(documents=(), *, urban=True, pilots=()):
    ctx = ShootContext(
        environment=Environment.URBAN if urban else Environment.RURAL,
        unmarked_drone_over_250g=urban,
    )
    return build_plan(evaluate(ctx, CATALOGUE, SHOOT), documents, SHOOT, pilots=pilots)


def _fact(facts, subject):
    return next(f for f in facts if f.subject == subject)


def test_a_filed_procedure_prints_its_date_and_its_reference() -> None:
    facts = what_is_on_record(
        _plan(),
        procedures=[
            RecordedProcedure(
                rule_code="URBAN_INTERIOR",
                title=MIR_TITLE,
                status=PermitRequestStatus.SUBMITTED,
                filed_on=date(2026, 9, 5),
                reference="EXP-2026-004512-MIR",
            )
        ],
    )
    mir = _fact(facts, MIR_TITLE)
    assert mir.on_record == "consta marcada como presentada el 05/09/2026"
    assert mir.reference == "EXP-2026-004512-MIR"
    assert mir.present
    assert mir.group == GROUP_PROCEDURES


def test_a_procedure_with_no_reference_does_not_get_one_made_up() -> None:
    """The reference is typed by a person and may not be there. `None`, never a
    filled-in gap: in this section the reference is the only thing that can be
    checked against anything."""
    facts = what_is_on_record(
        _plan(),
        procedures=[
            RecordedProcedure(
                rule_code="URBAN_INTERIOR",
                title=MIR_TITLE,
                status=PermitRequestStatus.SUBMITTED,
                filed_on=date(2026, 9, 5),
            )
        ],
    )
    assert _fact(facts, MIR_TITLE).reference is None


def test_a_row_nobody_marked_says_so_instead_of_accusing_the_operator() -> None:
    """PENDING is the row the engine creates, and it exists for EVERY applicable rule.

    «No consta presentada» on the insurance row would read as a breach of the
    insurance, which is already counted in the gaps section.
    """
    facts = what_is_on_record(
        _plan(),
        procedures=[
            RecordedProcedure(
                rule_code="INSURANCE_RC",
                title="Seguro de RC",
                status=PermitRequestStatus.PENDING,
            )
        ],
    )
    assert _fact(facts, "Seguro de RC").on_record == "consta anotado, sin marcar como presentado"
    assert not _fact(facts, "Seguro de RC").present


def test_an_impediment_is_not_listed_as_a_procedure_to_file() -> None:
    """A blocker is not filed: saying «no consta presentado» would invite filing
    it, and what has to be done is to rethink the operation."""
    facts = what_is_on_record(_plan())
    assert not any(f.subject == "Dron sin marcado de clase" for f in facts)


def test_the_insurance_fact_is_its_EXPIRY_and_it_travels_with_its_policy_number() -> None:
    facts = what_is_on_record(_plan([_doc(id="seg", doc_number="POL-99213")]))
    policy = next(f for f in facts if f.group == GROUP_OPERATOR and "Seguro" in f.subject)
    assert "vigente hasta el 2027-03-31" in policy.on_record
    assert policy.reference == "POL-99213"


def test_an_expired_insurance_is_named_as_excluded_and_not_as_absent() -> None:
    """Both things are true and they do not say the same: one filed and expired
    can be renewed today; none filed at all is another conversation."""
    facts = what_is_on_record(_plan([_doc(id="seg", expires_on=date(2026, 3, 31))]))
    policy = next(f for f in facts if f.group == GROUP_OPERATOR and "Seguro" in f.subject)
    assert "caducado" in policy.on_record


def test_the_operator_number_of_SOMEBODY_ELSE_is_not_reported_as_ours() -> None:
    facts = what_is_on_record(
        _plan(),
        operator_registration="ESP.OP.12345678",
        other_operator="PRODUCTORA CANTÁBRICA SL",
    )
    registration = _fact(facts, "Registro de operador UAS")
    assert "PRODUCTORA CANTÁBRICA SL" in registration.on_record
    assert registration.reference != "ESP.OP.12345678"
    assert not registration.present


def test_the_qualification_is_reported_PER_PERSON() -> None:
    """Half the value of #114 carried into this section.

    Ana having her A2 does not accredit Bruno, and one line per studio would read
    as if it did. Bruno's has to say his name and his gap.
    """
    ana = ShootPilot(id="p-ana", name="Ana Ruiz", competency_cert="A2-ES-0099231")
    bruno = ShootPilot(id="p-bruno", name="Bruno Sáez")
    plan = _plan(
        [
            _doc(
                id="a2-ana",
                kind="PILOT_COMPETENCE_A2",
                title="Competencia A2 — Ana Ruiz",
                crew_member_id="p-ana",
            )
        ],
        pilots=(ana, bruno),
    )
    facts = what_is_on_record(plan, pilots=(ana, bruno))

    hers = _fact(facts, "Piloto · Ana Ruiz")
    assert "Competencia A2 — Ana Ruiz" in hers.on_record
    assert hers.reference == "A2-ES-0099231"
    assert hers.present
    assert hers.group == GROUP_CREW

    his = _fact(facts, "Piloto · Bruno Sáez")
    assert "no consta" in his.on_record
    assert not his.present


def test_with_no_crew_assigned_it_reports_the_default_pilot_and_says_it_is_the_default() -> None:
    facts = what_is_on_record(_plan(), default_pilot="Lucía Ortega")
    pilot = _fact(facts, "Piloto")
    assert "Lucía Ortega" in pilot.on_record
    assert "reparto" in pilot.on_record


def test_every_line_speaks_about_OUR_record_and_never_about_the_world() -> None:
    """#223's voice rule made an invariant.

    Every sentence in this block starts with «consta» or «no consta», with a
    single exception that also speaks about the record: the one about somebody
    else's operator, which names who the number belongs to. Without this, a new
    line written carelessly would say «la comunicación está presentada», which is
    a claim about the world that this product cannot support.
    """
    ana = ShootPilot(id="p-ana", name="Ana Ruiz")
    plan = _plan([_doc(id="seg")], pilots=(ana,))
    for kwargs in (
        {},
        {"operator_registration": "ESP.OP.1", "pilots": (ana,)},
        {"other_operator": "OTRA SL", "pilots": (ana,)},
        {"default_pilot": "Lucía Ortega"},
    ):
        for fact in what_is_on_record(plan, **kwargs):
            assert fact.on_record.startswith(("consta", "no consta", "este vuelo va bajo")), (
                fact.on_record
            )
            assert fact.group in {GROUP_PROCEDURES, GROUP_OPERATOR, GROUP_CREW}


# ---------------------------------------------------------------------------
# 4 · What the rule does NOT demand comes from the CATALOGUE, never from a constant of ours
# ---------------------------------------------------------------------------


def test_only_a_VERIFIED_absence_reaches_the_section() -> None:
    """The three conditions at once, and none of them is redundant.

    With no lead time and unverified does not mean the rule does not demand it: it
    means nobody has looked, which is the opposite of what that section asserts.
    And with no note there is no check to show, only a flag.
    """
    night = Rule(
        "NIGHT_OPS",
        "Operación nocturna",
        "AESA",
        None,
        {},
        "Requisitos verificados",
        source_url="https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377",
        reviewed_at=date(2026, 8, 12),
        lead_time_verified=True,
        lead_time_note="El RD 517/2024 no menciona el vuelo nocturno en ningún artículo.",
    )
    unverified = Rule("OTRA", "Otra regla", "AESA", None, {}, "x")
    with_lead_time = Rule(
        "CON_PLAZO",
        "Regla con plazo verificado",
        "AESA",
        5,
        {},
        "x",
        lead_time_verified=True,
        lead_time_note="Verificado: cinco días naturales, artículo 40.",
    )
    without_note = Rule("SIN_NOTA", "Sin nota", "AESA", None, {}, "x", lead_time_verified=True)

    ctx = ShootContext(environment=Environment.RURAL)
    plan = build_plan(
        evaluate(ctx, [night, unverified, with_lead_time, without_note], SHOOT), [], SHOOT
    )
    assert [r.code for r in plan.verified_absences] == ["NIGHT_OPS"]
    absence = plan.verified_absences[0]
    assert absence.lead_time_note
    assert absence.source_url and absence.reviewed_at, (
        "an absence with no source and no date is a legal claim with nothing behind it"
    )
