# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Van Westendorp survey: the arithmetic, and the copy against the screen.

Issue #176. Two halves, one file:

1. **The crossing is plain arithmetic and it is pinned by hand.** The expected
   points below were computed on paper over a five-answer dataset, because a
   test that only asserts "the function ran" would bless any formula. The
   small-N refusal is pinned too — it is a product decision, not a numeric
   accident.

2. **The screen must ask the questions the study defined, verbatim.** The
   confirmation page's form hardcodes the copy (an Astro template cannot
   import Python), so this test reads `WaitlistSurveyForm.astro` and crosses
   every question and every option VALUE against
   `aerset_domain/waitlist_survey.py` — the option values also have to match
   the CHECK constraints of migration 0073, so a drift here is not cosmetic:
   it is a select offering a value the base refuses, i.e. a 422 for choosing
   an option we painted. Same discipline as `test_plan_limits_web.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aerset_domain.waitlist_survey import (
    DESCRIPCION_PRODUCTO,
    MIN_ANSWERS_TO_CROSS,
    PREGUNTAS_PRECIO,
    PREGUNTAS_SEGMENTO,
    SEGMENTO_FACTURA,
    Respuesta,
    cruce,
    es_incoherente,
)

#: `packages/shared-domain/tests/` → repo root.
ROOT = Path(__file__).resolve().parents[3]
FORM = ROOT / "apps" / "web" / "src" / "components" / "WaitlistSurveyForm.astro"


# --- The coherence mark --------------------------------------------------------


def test_a_bargain_dearer_than_the_too_expensive_is_incoherent():
    """The issue's own example: bargain above the 'too expensive'."""
    assert es_incoherente(5, 50, 20, 30) is True


def test_the_whole_order_is_what_gets_checked():
    """Any inversion of the cheap→expensive order flags, not just the example."""
    assert es_incoherente(15, 10, 20, 30) is True  # too cheap above bargain
    assert es_incoherente(5, 10, 35, 30) is True  # expensive above too expensive
    assert es_incoherente(5, 10, 20, 30) is False


def test_ties_are_coherent():
    """'At 15 it is a bargain and at 15 it is expensive' is narrow, not broken."""
    assert es_incoherente(15, 15, 15, 15) is False


# --- The crossing, computed on paper -------------------------------------------

#: Five coherent answers. The expected points below were walked by hand over
#: the cumulative step curves with linear interpolation between grid prices.
MUESTRA = [
    Respuesta(too_cheap=5, bargain=10, expensive=20, too_expensive=30),
    Respuesta(too_cheap=6, bargain=12, expensive=22, too_expensive=35),
    Respuesta(too_cheap=4, bargain=9, expensive=18, too_expensive=28),
    Respuesta(too_cheap=7, bargain=14, expensive=25, too_expensive=40),
    Respuesta(too_cheap=5, bargain=11, expensive=21, too_expensive=32),
]


def test_the_crossing_over_the_hand_computed_sample():
    r = cruce(MUESTRA)
    assert r.n == 5
    assert r.pmc == pytest.approx(9.0)
    assert r.opp == pytest.approx(9.0)
    assert r.idp == pytest.approx(16.0)
    assert r.pme == pytest.approx(25.0)


def test_the_acceptable_range_orders_as_promised():
    """PMC <= IDP <= PME on this data — the panel prints them as a range."""
    r = cruce(MUESTRA)
    assert r.pmc is not None and r.idp is not None and r.pme is not None
    assert r.pmc <= r.idp <= r.pme


def test_with_few_answers_there_are_no_points_and_the_n_is_real():
    """The product decision: below MIN_ANSWERS_TO_CROSS the points are None.

    A percentile over three answers is one person's number wearing a
    statistic's name; the panel shows the N and says the crossing needs more.
    """
    r = cruce(MUESTRA[: MIN_ANSWERS_TO_CROSS - 1])
    assert r.n == MIN_ANSWERS_TO_CROSS - 1
    assert (r.pmc, r.opp, r.idp, r.pme) == (None, None, None, None)


def test_with_zero_answers_neither_are_there():
    r = cruce([])
    assert r.n == 0
    assert (r.pmc, r.opp, r.idp, r.pme) == (None, None, None, None)


# --- The screen asks the study's questions, verbatim ----------------------------


def _source() -> str:
    assert FORM.exists(), (
        "The survey form moved. Update FORM here — this cross-check is "
        "what keeps the screen asking the study's questions."
    )
    return FORM.read_text(encoding="utf-8")


def test_the_four_price_questions_are_on_the_screen_verbatim():
    source = _source()
    for field, question in PREGUNTAS_PRECIO.items():
        assert question in source, f"The question for {field} is missing: «{question}»"
        assert f"'{field}'" in source, f"The field {field} is missing from the form"


def test_the_three_segment_ones_and_their_values_are_on_the_screen():
    """The VALUES matter most: they must match the CHECKs of migration 0073."""
    source = _source()
    for field, (question, options) in PREGUNTAS_SEGMENTO.items():
        assert question in source, f"The question for {field} is missing: «{question}»"
        assert f"'{field}'" in source
        for value in options:
            assert f"'{value}'" in source, f"Option {value!r} of {field} is missing"


def test_the_product_description_is_the_same_sentence():
    """Everyone prices what the same sentence describes, or the answers drift."""
    assert DESCRIPCION_PRODUCTO in _source()


def test_the_invoicing_segment_is_a_subset_of_the_vocabulary():
    """The panel's split can only name values the select can produce."""
    _, options = PREGUNTAS_SEGMENTO["bills_with_drone"]
    assert set(options) >= SEGMENTO_FACTURA
