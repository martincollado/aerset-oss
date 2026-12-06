# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a PDF can be asserted about without opening it, and what cannot.

A dossier is reviewed by LOOKING AT IT —that is what `scripts/dossier_preview.py`
is for— and this repository carries the scar of believing otherwise: sanitising
the text against latin-1 turned every em dash into a question mark without
raising anything and with the endpoint answering 200. No test here replaces that
review.

What a test does pin is what breaks in silence:

- that a BARE shoot —no operator, no pilot, no aircraft and not a single paper—
  generates the PDF instead of blowing up in the car park,
- that the gaps come out as gaps and not filled in with something made up,
- that the index's page number really points at the annexe,
- and that the sticky `Tc` does not come back, which widened every paragraph by
  20% without giving any error.
"""

from __future__ import annotations

import io
import re
from datetime import date, datetime

from pypdf import PdfReader

from aerset_api.dossier import (
    GREY,
    INK,
    NAME,
    RED,
    Annex,
    Context,
    ZoneOnPaper,
    compose,
)
from aerset_domain.brand import CLARO, a_rgb
from aerset_domain.dossier import AvailableDocument, build_plan
from aerset_domain.enums import Environment, PermitRequestStatus
from aerset_domain.on_record import RecordedProcedure, what_is_on_record
from aerset_domain.permits.engine import Rule, ShootContext, evaluate
from aerset_domain.regime import CITATIONS, cited_regime

SHOOT = date(2026, 9, 15)
GENERADO = datetime(2026, 9, 10, 8, 42)

OPERATOR = Rule("AESA_OPERATOR", "Registro de operador", "AESA", None, {}, "Operador registrado")
SEGURO = Rule("INSURANCE_RC", "Seguro de RC", "—", None, {}, "Seguro vigente")
BLOQUEANTE = Rule(
    "URBAN_CLASS_MARKING",
    "Dron sin marcado de clase",
    "AESA",
    None,
    {"environment": ["URBAN"], "unmarked_drone_over_250g": True},
    "Aeronave apta",
    blocking=True,
)
CATALOG = [BLOQUEANTE, OPERATOR, SEGURO]


def plan_de(engine_ctx: ShootContext, documents=()):
    return build_plan(evaluate(engine_ctx, CATALOG, SHOOT), documents, SHOOT)


def context(**kw) -> Context:
    base = {
        "generated_at": GENERADO,
        "shoot_date": SHOOT,
        "project": "Santander desde el aire",
        "location": "La Magdalena",
        "environment": "Rural",
    }
    return Context(**{**base, **kw})


def _fake_pdf(pages: int) -> bytes:
    from reportlab.pdfgen import canvas as rl_canvas

    buffer = io.BytesIO()
    c = rl_canvas.Canvas(buffer, pagesize=(595.27, 841.89))
    for _ in range(pages):
        c.showPage()
    c.save()
    return buffer.getvalue()


def text(pdf: bytes, page: int) -> str:
    return PdfReader(io.BytesIO(pdf)).pages[page].extract_text()


def plano(pdf_text: str) -> str:
    """A long sentence is split over several lines when laid out, so searching
    for it as written fails on a line break. Here the whitespace is flattened."""
    return re.sub(r"\s+", " ", pdf_text)


# --- the empty cases, which are the ones that break ---------------------------


def test_a_bare_shoot_generates_the_pdf_instead_of_blowing_up():
    """No operator, no pilot, no aircraft and no document at all.

    It is the shoot somebody has just created, and it is exactly when «descargar
    dossier» gets pressed to see what is missing. A 500 here is worse than an
    ugly PDF.
    """
    pdf = compose(context(), plan_de(ShootContext(environment=Environment.RURAL)), [])
    assert PdfReader(io.BytesIO(pdf)).get_num_pages() >= 2
    assert "Santander desde el aire" in text(pdf, 0)


def test_the_gaps_come_out_as_gaps_and_not_filled_in():
    """With no operator data the cover prints «—», it neither makes them up nor
    drops the row: the operator's name not being on record IS information."""
    pdf = compose(context(), plan_de(ShootContext(environment=Environment.RURAL)), [])
    cubierta = text(pdf, 0)
    assert "EMITIDO POR" in cubierta.upper()
    assert "—" in cubierta


def test_with_no_aircraft_assigned_it_says_so_instead_of_keeping_quiet():
    pdf = compose(context(), plan_de(ShootContext(environment=Environment.RURAL)), [])
    everything = "".join(text(pdf, i) for i in range(PdfReader(io.BytesIO(pdf)).get_num_pages()))
    # The notice's label goes in caps, like every meta label in the system.
    assert "SIN AERONAVE ASIGNADA" in everything
    assert "no puede decir con qué aparato se vuela" in plano(everything)


# --- the cover -----------------------------------------------------------------


def test_the_cover_carries_the_brand_the_project_the_date_and_who_issues_it():
    """What the product owner asked for, in a single assertion: at a glance,
    what this is, of which flight, of which day and who it comes from."""
    pdf = compose(
        context(operator="LOWLEVEL STUDIO SL", pilot="Lucía Ortega"),
        plan_de(ShootContext(environment=Environment.RURAL)),
        [],
    )
    cubierta = text(pdf, 0)
    assert "LOWLEVEL" in cubierta
    assert "Santander desde el aire" in cubierta
    assert SHOOT.isoformat() in cubierta
    assert "LOWLEVEL STUDIO SL" in cubierta
    # And the disclaimer goes on the cover, not hidden at the end.
    assert "NO es un documento oficial" in cubierta


def test_the_blocker_goes_ahead_of_all_the_paperwork():
    """A requirement that is not met is not paperwork that is missing. If the
    operator takes the PDF away without looking at it, they have lost the day."""
    plan = plan_de(
        ShootContext(environment=Environment.URBAN, unmarked_drone_over_250g=True),
    )
    pdf = compose(context(environment="Urbano"), plan, [])
    assert "requisitos que esta operación no cumple" in text(pdf, 0).lower()
    # And we do NOT rule on legality: the same sheet says we give no legal
    # advice, so the cover cannot carry the word. See `_estado`.
    assert "no es legal" not in text(pdf, 0).lower()
    body = text(pdf, 1)
    assert body.index("01") < body.index("OPERADOR")
    assert "HAY QUE REPLANTEAR LA OPERACIÓN" in body
    assert body.index("Dron sin marcado de clase") < body.index("OPERADOR")


# --- identity on every sheet ---------------------------------------------------


def test_every_sheet_of_ours_says_where_it_came_from_and_counts_the_whole_document():
    """A loose sheet lying on a table still identifies itself.

    And the footer's total counts the annexes, not just our pages: if it said
    «1/2» on a seven-page document, the index's «pág. 6» would make no sense.
    """
    doc = AvailableDocument(
        id="seg",
        category="PILOT",
        kind="INSURANCE",
        title="Póliza RC",
        filename="poliza.pdf",
        content_type="application/pdf",
        storage_key="t/x.pdf",
        expires_on=date(2027, 1, 1),
    )
    plan = plan_de(ShootContext(environment=Environment.RURAL), [doc])
    assessed = next(a for a in plan.attached if a.document.id == "seg")
    pdf = compose(context(), plan, [Annex(assessed, _fake_pdf(3), 3)])

    lector = PdfReader(io.BytesIO(pdf))
    total = lector.get_num_pages()
    nuestras = total - 3
    for i in range(nuestras):
        page = lector.pages[i].extract_text()
        assert "Aerset" in page
        assert f"{i + 1}/{total}" in page.replace(" ", "")


def test_the_index_points_at_the_annexes_real_page():
    """The index is written in two passes precisely for this. A number that
    points at the wrong place is an index nobody looks at again."""
    doc = AvailableDocument(
        id="seg",
        category="PILOT",
        kind="INSURANCE",
        title="Póliza RC",
        filename="poliza.pdf",
        content_type="application/pdf",
        storage_key="t/x.pdf",
        expires_on=date(2027, 1, 1),
    )
    plan = plan_de(ShootContext(environment=Environment.RURAL), [doc])
    assessed = next(a for a in plan.attached if a.document.id == "seg")
    pdf = compose(context(), plan, [Annex(assessed, _fake_pdf(2), 2)])

    lector = PdfReader(io.BytesIO(pdf))
    total = lector.get_num_pages()
    body = "".join(lector.pages[i].extract_text() for i in range(total - 2))
    citada = int(re.search(r"P[ÁA]G\.\s*(\d+)", body.split("Póliza RC")[1]).group(1))
    # The annexe is the last 2 sheets, so it starts here.
    assert citada == total - 1


# --- the tracking trap ---------------------------------------------------------


def test_no_text_block_inherits_the_tracking_of_the_previous_one():
    """`Tc` is PDF text state and it SURVIVES the `ET`.

    A meta label with `0.85 Tc` left everything drawn afterwards spaced out,
    which came out ~20% wider than measured and ate the right margin. There is
    no error and no warning: the line-break calculation is correct and the PDF
    paints something else. That is why every block writes its own `Tc`, also
    when it is zero.
    """
    pdf = compose(
        context(operator="LOWLEVEL STUDIO SL"),
        plan_de(ShootContext(environment=Environment.RURAL)),
        [],
    )
    lector = PdfReader(io.BytesIO(pdf))
    for number, page in enumerate(lector.pages):
        flujo = page.get_contents().get_data().decode("latin-1")
        for block in re.findall(r"BT(.*?)ET", flujo, re.S):
            if "Tj" not in block:
                continue
            assert " Tc" in block, f"page {number + 1}: a Tj without its own Tc"


# --- the colour is the brand's -------------------------------------------------


def test_the_colour_comes_from_the_tokens_and_not_from_a_hand_written_number():
    """If this drifts, the PDF goes dressed in a brand that no longer exists —
    which is literally what happened to the mail for months."""
    assert a_rgb(CLARO["foreground"]) == INK
    assert a_rgb(CLARO["muted-foreground"]) == GREY
    assert a_rgb(CLARO["destructive"]) == RED
    # The muted red of the previous version was no token at all.
    assert RED != (0.62, 0.11, 0.11)


def test_no_typeface_is_embedded():
    """The base fonts weigh ZERO bytes, and that is the reason for not using the
    brand typeface (see `dossier.py`'s header). If one is ever embedded, let it
    be a decision with its measurement in view, not an oversight."""
    pdf = compose(context(), plan_de(ShootContext(environment=Environment.RURAL)), [])
    for page in PdfReader(io.BytesIO(pdf)).pages:
        for source in (page.get("/Resources") or {}).get("/Font", {}).values():
            descriptor = source.get_object().get("/FontDescriptor")
            assert descriptor is None, "there is an embedded typeface with no justification"


# --- the cover verdict --------------------------------------------------------


def _full_paperwork() -> list[AvailableDocument]:
    """The three papers that cover a rural shoot against this test catalogue."""
    return [
        AvailableDocument(
            id="reg",
            category="PILOT",
            kind="OPERATOR_REGISTRATION",
            title="Registro de operador UAS",
            filename="reg.pdf",
            content_type="application/pdf",
            storage_key="t/documentos/reg.pdf",
            expires_on=date(2029, 7, 8),
        ),
        AvailableDocument(
            id="tit",
            category="PILOT",
            kind="QUALIFICATION",
            title="Certificado A1/A3 + A2",
            filename="tit.pdf",
            content_type="application/pdf",
            storage_key="t/documentos/tit.pdf",
            expires_on=date(2028, 5, 1),
        ),
        AvailableDocument(
            id="seg",
            category="PILOT",
            kind="INSURANCE",
            title="Póliza RC",
            filename="seg.pdf",
            content_type="application/pdf",
            storage_key="t/documentos/seg.pdf",
            expires_on=date(2027, 3, 31),
        ),
    ]


def test_the_cover_signs_no_conformity_even_in_the_GOOD_case():
    """Issue #223: «Todo en regla» was the one branch that did sign.

    A dossier leaves the building — it is handed to a client and shown to an
    inspector — and the same sheet says Aerset «no certifica, valida ni emite
    ninguno de ellos». The negative branches were careful about this from the
    start; the positive ones were not. What the cover may state is what was
    compared and against what.
    """
    clean = plan_de(ShootContext(environment=Environment.RURAL), _full_paperwork())
    assert not clean.gaps and not clean.blockers, "the case has to come out clean"
    cover = text(compose(context(environment="Rural"), clean, []), 0).lower()
    assert "cada requisito calculado tiene su documento" in cover
    for signature in ("todo en regla", "documentación completa", "es legal", "cumples"):
        assert signature not in cover, f"the cover signs conformity with «{signature}»"


def test_the_cover_verdict_fits_its_box():
    """`_draw` draws ONE line and never wraps: what does not fit leaves the box.

    Seen by opening the PDF of the green case, which until #223 was generated by
    no preview at all and had therefore never been looked at: the new detail ran
    off the right edge of the coloured panel, with no error anywhere. The check
    is arithmetic because the failure is arithmetic.
    """
    from reportlab.pdfbase.pdfmetrics import stringWidth

    from aerset_api.dossier import TEXT, TEXT_BOLD, USABLE_WIDTH, _verdict

    available = USABLE_WIDTH - 32  # the 16 pt inset on each side of the panel
    clean = plan_de(ShootContext(environment=Environment.RURAL), _full_paperwork())
    missing = plan_de(ShootContext(environment=Environment.RURAL))
    blocked = plan_de(ShootContext(environment=Environment.URBAN, unmarked_drone_over_250g=True))
    broken = Annex(clean.requirements[0].attached[0], None, 0, "no se ha podido leer")
    for label, detail, _ in (
        _verdict(clean, []),  # the green branch
        _verdict(clean, [broken]),  # the ink branch
        _verdict(missing, []),
        _verdict(blocked, []),
    ):
        assert stringWidth(label, TEXT_BOLD, 11.5) <= available, label
        assert stringWidth(detail, TEXT, 8.6) <= available, detail


# --- the name (issue #235) -----------------------------------------------------


def _all_text(pdf: bytes) -> str:
    """All the document's text, flattened. The new sections fall wherever they
    fall depending on how much room what is above takes up, so looking for them
    by page number would pin the layout instead of the content."""
    reader = PdfReader(io.BytesIO(pdf))
    return plano("".join(page.extract_text() for page in reader.pages))


def test_the_document_calls_itself_the_flight_manual_everywhere_a_person_reads_it() -> None:
    """Cover, footer and PDF title, the three of them from the SAME constant.

    It is what #235 renames. The identifiers are untouched —the module, the
    route, `DOCUMENTS_BY_RULE`— and that is watched by
    `test_flight_manual_naming.py`; here the opposite is checked: that what a
    person reads did change, on the three surfaces at once.
    """
    pdf = compose(context(), plan_de(ShootContext(environment=Environment.RURAL)), [])
    reader = PdfReader(io.BytesIO(pdf))
    assert reader.metadata.title.startswith(NAME)
    assert NAME.upper() in text(pdf, 0).upper(), "the cover page does not go by its own name"
    for i in range(reader.get_num_pages()):
        assert NAME.upper() in plano(text(pdf, i)).upper(), f"the footer of page {i + 1}"


def test_the_cover_says_it_is_NOT_the_operators_operations_manual() -> None:
    """The line that makes the new name habitable.

    «Manual de vuelo» lives alongside the Manual de Operaciones, which is an
    official document of the operator's and one AESA demands. Without this
    sentence the name would be impersonation by carelessness: an agent who asks
    for the former and gets this one has to be able to discard it on the cover,
    not on page seven.
    """
    pdf = compose(context(), plan_de(ShootContext(environment=Environment.RURAL)), [])
    cubierta = plano(text(pdf, 0))
    assert "no es el Manual de Operaciones del operador" in cubierta
    # And it does NOT replace #223's disclaimer: they answer two different
    # questions.
    assert "NO es un documento oficial" in cubierta


# --- the cited regime (issue #235) ---------------------------------------------


def _full_manual(*, marking: str | None, confirmed: bool, procedures=()) -> bytes:
    """A manual with the three new sections in place, as the route composes it."""
    plan = plan_de(ShootContext(environment=Environment.RURAL), _full_paperwork())
    ctx = context(
        environment="Rural",
        operator="LOWLEVEL STUDIO SL",
        pilot="Lucía Ortega",
        regime=cited_regime(249 if marking == "C0" else 1800, marking, marking_confirmed=confirmed),
        on_record=what_is_on_record(
            plan,
            procedures=procedures,
            operator_registration="ESP.OP.12345678",
            default_pilot="Lucía Ortega",
        ),
    )
    return compose(ctx, plan, [])


def test_the_regime_section_prints_the_article_ITSELF_with_its_source_and_date() -> None:
    """The valuable part: not a summary of the regime, the TEXT of the norm.

    A long literal fragment of UAS.OPEN.020, point 2 —the one a C0 falls under—
    is looked for, plus the source and the verification date, which is what turns
    a citation into something somebody can check in front of an agent.
    """
    everything = _all_text(_full_manual(marking="C0", confirmed=True))
    assert "RÉGIMEN DE LA CATEGORÍA ABIERTA, CITADO" in everything.upper()
    assert "Marcado C0 · etiqueta física confirmada" in everything
    assert "pero nunca la hará volar por encima de concentraciones de personas" in everything
    assert "UAS.OPEN.020, PUNTO 2" in everything.upper()
    assert "VERIFICADO EL 20/08/2026" in everything.upper()
    assert "eur-lex.europa.eu" in everything


def test_an_unconfirmed_class_label_prints_the_TRANSITIONAL_regime_and_says_so() -> None:
    """#232 reaching the paper, checked where it really matters.

    The same aircraft with the label confirmed and unconfirmed has to produce TWO
    different pages. Without this check, the block could print the class regime
    always and nobody would notice reading a single PDF.
    """

    confirmed = _all_text(_full_manual(marking="C2", confirmed=True))
    unconfirmed = _all_text(_full_manual(marking="C2", confirmed=False))
    assert "Marcado C2 · etiqueta física confirmada" in confirmed
    assert "Marcado C2 · etiqueta sin confirmar" in unconfirmed
    # Article 20 is the regime of a non-conforming aircraft: it shows up ONLY in
    # the one that cannot state its class.
    assert "ARTÍCULO 20" in unconfirmed.upper()
    assert "ARTÍCULO 20" not in confirmed.upper()
    assert "el manual no afirma un régimen de clase" in unconfirmed


def test_what_is_ON_RECORD_prints_its_date_and_its_reference_and_says_who_wrote_it() -> None:
    pdf = _full_manual(
        marking="C0",
        confirmed=True,
        procedures=[
            RecordedProcedure(
                rule_code="AESA_OPERATOR",
                title="Registro de operador",
                status=PermitRequestStatus.SUBMITTED,
                filed_on=date(2026, 9, 5),
                reference="EXP-2026-004512",
            )
        ],
    )
    everything = _all_text(pdf)
    assert "LO QUE CONSTA PRESENTADO" in everything.upper()
    assert "consta marcada como presentada el 05/09/2026" in everything
    assert "referencia: EXP-2026-004512" in everything
    # And the warning goes ON TOP, because without it a line of this section
    # reads as an acknowledgement from the administration.
    assert "no un acuse de la administración" in everything


def test_what_the_norm_does_NOT_demand_comes_from_the_catalogue_note() -> None:
    """The section is printed from `permit_rules.lead_time_note`, not from here.

    The rule is seeded with its note and the NOTE is required to come out on the
    paper: if one day somebody duplicates that text in a constant in the code,
    this test would still pass but the catalogue would stop being the source —
    which is why what is checked is that the paper says exactly what the row says.
    """
    note = "El RD 517/2024 no menciona el vuelo nocturno en ningún artículo."
    night = Rule(
        "NIGHT_OPS",
        "Operación nocturna",
        "AESA",
        None,
        {"is_night": True},
        "Requisitos verificados",
        source_url="https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377",
        reviewed_at=date(2026, 8, 12),
        lead_time_verified=True,
        lead_time_note=note,
    )
    plan = build_plan(
        evaluate(ShootContext(environment=Environment.RURAL, is_night=True), [night], SHOOT),
        [],
        SHOOT,
    )
    everything = _all_text(compose(context(is_night=True), plan, []))
    assert "LO QUE LA NORMA NO EXIGE" in everything.upper()
    assert note in everything
    assert "REVISADO EL 12/08/2026" in everything.upper()
    assert "boe.es" in everything


def test_the_new_sections_write_their_own_Tc_too() -> None:
    """The sticky `Tc`, over the pages #235 adds.

    `test_no_text_block_inherits_the_tracking_of_the_previous_one` composes a
    manual WITHOUT regime or record, so it swept not one line of the new stuff.
    This one builds the three sections and repeats the same check: a citation
    carries a meta label with tracking right above a paragraph, which is exactly
    the neighbourhood that cost the original afternoon.
    """
    pdf = _full_manual(marking="C2", confirmed=False)
    for number, page in enumerate(PdfReader(io.BytesIO(pdf)).pages):
        flujo = page.get_contents().get_data().decode("latin-1")
        for block in re.findall(r"BT(.*?)ET", flujo, re.S):
            if "Tj" in block:
                assert " Tc" in block, f"page {number + 1}: a Tj without its own Tc"


def test_every_citation_fits_its_column_without_breaking_a_word() -> None:
    """The new section's arithmetic, which follows the cover's precedent.

    `_wrap` breaks on SPACES. Since #235 it also chops a word that does not fit,
    so it no longer runs off the margin — but that chopping splits a URL in half,
    and a split URL cannot be typed. What is required here is that no citation
    NEEDS it: neither its reference, nor its source, nor its link.
    """
    from reportlab.pdfbase.pdfmetrics import stringWidth

    from aerset_api.dossier import MONO, MONO_BOLD, TEXT, TRACKING_META, USABLE_WIDTH, Sheet

    column = USABLE_WIDTH - Sheet.CITATION_INDENT

    def measure(text: str, font: str, size: float, tracking: float = 0.0) -> float:
        return stringWidth(text, font, size) + max(len(text) - 1, 0) * tracking

    for citation in CITATIONS:
        assert measure(citation.source_url, MONO, 6.2) <= column, (
            f"the URL of {citation.reference} does not fit on one line: it would be cut in half"
        )
        for word in citation.reference.upper().split():
            assert measure(word, MONO_BOLD, 6.8, TRACKING_META) <= column, word
        for word in citation.provenance.upper().split():
            assert measure(word, MONO, 6.2, TRACKING_META) <= column, word
        for word in citation.text.split():
            assert measure(word, TEXT, 8.2) <= column, word


# --- what the shoot inherits from its location (wave 65c) --------------------


def _whole_document(pdf: bytes) -> str:
    reader = PdfReader(io.BytesIO(pdf))
    return plano(" ".join(page.extract_text() for page in reader.pages))


def test_the_crossed_zones_are_printed_with_their_coverage():
    """The zones the shoot's AREAS cross, under the location block.

    The percentage AND the word: a zone the area only grazes and one that
    swallows it are different operations, and a rounded figure alone reads as
    «nothing». Asserted over the whole document rather than a page number,
    because the block moves down as the sections above it grow.
    """
    plan = plan_de(ShootContext(environment=Environment.RURAL, max_drone_weight_g=900))
    pdf = compose(
        context(
            crossed_zones=(
                ZoneOnPaper(name="CTR SANTANDER", coverage=0.9137, band="whole", limits="0 - 60"),
                ZoneOnPaper(name="ES-Z-0042 Marismas", coverage=0.0312, band="edge"),
            )
        ),
        plan,
        [],
    )
    whole = _whole_document(pdf)
    assert "ZONAS QUE ATRAVIESA EL ÁREA" in whole
    assert "91 % del área · cubre el área" in whole
    assert "3 % del área · toca el borde" in whole
    # The percentage is of the AREA and never of the zone, and the paper says so
    # where the figures are — a note two sections away is a note nobody reads.
    assert "del ÁREA de operación y nunca de la zona" in whole


def test_a_location_with_no_areas_says_SO_and_not_nothing():
    """The ordinary state of every location older than #260.

    A blank here would read as the one thing this product never says, which is
    that the flight is clear (#223): the sheet says the location is assessed by
    its point and names what would change that.
    """
    plan = plan_de(ShootContext(environment=Environment.RURAL, max_drone_weight_g=900))
    whole = _whole_document(compose(context(), plan, []))
    assert "no tiene áreas dibujadas" in whole
    assert "ZONAS QUE ATRAVIESA EL ÁREA" not in whole


def test_a_crossing_that_could_not_be_made_is_a_THIRD_sentence():
    """«No se pudo preguntar» and «no hay áreas» are different answers.

    Whoever reads the sheet decides differently with each one, so they are two
    sentences and never one blank.
    """
    plan = plan_de(ShootContext(environment=Environment.RURAL, max_drone_weight_g=900))
    whole = _whole_document(compose(context(zones_available=False), plan, []))
    assert "No se pudo cruzar el área de operación con lo publicado" in whole
    assert "no tiene áreas dibujadas" not in whole


# --- a policy that names other aircraft (issue #302) -------------------------


def _policy(doc_id: str, title: str, named: tuple[str, ...]) -> AvailableDocument:
    return AvailableDocument(
        id=doc_id,
        category="PILOT",
        kind="INSURANCE",
        title=title,
        filename=f"{doc_id}.pdf",
        content_type="application/pdf",
        storage_key=f"t/documents/{doc_id}.pdf",
        expires_on=date(2027, 6, 30),
        named_equipment_ids=named,
    )


def test_a_policy_for_ANOTHER_aircraft_is_said_in_grey_and_not_annexed():
    """The section names the policy and hands the fix back; it does not rule on
    whether the aircraft that flies is insured (#223). And the insurance comes
    out as a gap above, because nothing on file covers what flies."""
    documents = [
        _policy("mini", "Póliza RC Mini", ("dron-a",)),
        _policy("inspire", "Póliza casco Inspire", ("dron-b",)),
    ]
    plan = build_plan(
        evaluate(ShootContext(environment=Environment.RURAL), CATALOG, SHOOT),
        documents,
        SHOOT,
        equipment_ids=["dron-b-no", "dron-c"],
    )
    whole = _whole_document(compose(context(), plan, []))
    assert "PÓLIZAS A NOMBRE DE OTRAS AERONAVES" in whole
    assert "Póliza casco Inspire — vigente hasta el 2027-06-30 OTRA AERONAVE" in whole
    assert "añádela a la póliza en Documentos" in whole
    assert "FALTA: Seguro de responsabilidad civil" in whole


def test_with_no_policy_for_another_aircraft_the_section_does_not_exist():
    plan = build_plan(
        evaluate(ShootContext(environment=Environment.RURAL), CATALOG, SHOOT),
        [_policy("mini", "Póliza RC Mini", ("dron-a",))],
        SHOOT,
        equipment_ids=["dron-a"],
    )
    whole = _whole_document(compose(context(), plan, []))
    assert "OTRAS AERONAVES" not in whole
    assert "FALTA: Seguro" not in whole
