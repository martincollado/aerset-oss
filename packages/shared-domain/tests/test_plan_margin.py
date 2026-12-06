# SPDX-License-Identifier: AGPL-3.0-or-later
"""The money rules asked about the models a PANEL chooses, not only the code's.

`test_money_authority.py` asserts the rules over `PLAN_MODELS`. This file asserts
that the same functions —the ones `/modelos` calls before saving— price each
model with ITS turn, compare against the limits the owner ACCEPTED (#496), and
flag what goes past them.
"""

import pytest

from aerset_domain.costs import (
    CHAT_MEDIDO_ENTRADA,
    DEFAULT_MODEL,
    MEASURED_CHAT_TURN_INPUT_TOKENS,
    MEASURED_CHAT_TURN_OUTPUT_TOKENS,
    MEASURED_CHAT_TURNS,
    NANO,
    TokenUsage,
    cost_nanoeuros,
)
from aerset_domain.entitlements import PLAN_LIMITS, PLAN_MODELS, PLAN_PRICING
from aerset_domain.enums import Plan
from aerset_domain.model_eligibility import eligible_models
from aerset_domain.plan_margin import (
    ACCEPTED_LOSS_AT_THE_CEILING_EUR,
    FREE_PLAN_ACCEPTED_COST_EUR,
    PRICED_SURFACES,
    RULE_BREAK_EVEN_HEADROOM,
    RULE_FREE_CEILING,
    RULE_PAID_MARGIN,
    break_even_queries,
    chat_turn_for,
    cost_of_one_query,
    money_breaches,
    worsened,
    worst_case,
)

#: The dearest assistant the dropdown offers today, and no turn measured with it.
TERRA = {"asistente": "gpt-5.6-terra"}


def _rules(plan: Plan, models=None) -> dict[str, float]:
    return {b.rule: b.excess for b in money_breaches(plan, models)}


@pytest.mark.parametrize("plan", list(Plan))
def test_the_codes_models_keep_every_rule(plan):
    """The starting state: what `entitlements.py` carries breaks nothing.

    Since #496 that state LOSES money on BASIC and EXPERT at the full ceiling — and
    it is not flagged, because the owner accepted exactly that. If this goes red,
    `test_money_authority.py` is red too: they read the same functions.
    """
    assert money_breaches(plan) == ()
    assert money_breaches(plan, PLAN_MODELS[plan]) == ()


def test_the_paid_plans_make_money_at_their_ceiling():
    """2026-12-04, the 9 / 39 / 129 ladder (#439 D1/D2-A): no plan loses at its
    ceiling any more, so nothing is left in the accepted-loss list. The figures are
    pinned (margin at the full ceiling, premium card) so a change of price, model or
    cap says which one moved."""
    assert DEFAULT_MODEL == "gemini-3.8-flash"
    assert ACCEPTED_LOSS_AT_THE_CEILING_EUR == {}
    assert round(worst_case(Plan.FREE).variable_eur, 2) == 0.90
    assert round(worst_case(Plan.BASIC).margin_eur, 2) == 1.61
    assert round(worst_case(Plan.PRO).margin_eur, 2) == 16.21
    assert round(worst_case(Plan.EXPERT).margin_eur, 2) == 42.11
    assert round(break_even_queries(Plan.EXPERT)) == 1205
    assert worst_case(Plan.FREE).variable_eur < FREE_PLAN_ACCEPTED_COST_EUR


def test_the_served_models_turn_is_the_measured_sample():
    """The default's entry is the sample in `costs.py`, not a second copy of it."""
    turn = MEASURED_CHAT_TURNS[DEFAULT_MODEL]
    assert (turn.input_tokens, turn.output_tokens) == (
        MEASURED_CHAT_TURN_INPUT_TOKENS,
        MEASURED_CHAT_TURN_OUTPUT_TOKENS,
    )
    assert len(CHAT_MEDIDO_ENTRADA) >= 30
    assert chat_turn_for(DEFAULT_MODEL).measured


def test_36_keeps_its_own_lighter_turn():
    """THE hole, the other way round now: same rate as 3.8, so with 3.8's tokens
    3.6 would cost exactly what 3.8 costs. Its own 191 turns of 2026-09-18."""
    turn = MEASURED_CHAT_TURNS["gemini-3.6-flash"]
    assert (turn.input_tokens, turn.output_tokens) == (20_919, 1_693)
    generation = cost_nanoeuros(
        "gemini-3.6-flash", TokenUsage(input_tokens=20_919, output_tokens=1_693)
    )
    assert round(generation / NANO, 4) == 0.0405
    assert cost_of_one_query("gemini-3.8-flash") > 2 * generation


def test_a_model_past_the_ceiling_is_flagged_with_the_numbers():
    """terra costs more than the free plan's accepted cost; the paid plans still
    make money with it (their headroom rule is covered below)."""
    assert set(_rules(Plan.FREE, TERRA)) == {RULE_FREE_CEILING}
    assert money_breaches(Plan.BASIC, TERRA) == ()
    assert money_breaches(Plan.PRO, TERRA) == ()


def test_a_paid_plan_that_loses_at_its_ceiling_is_flagged(monkeypatch):
    """`paid_margin` has to fire somewhere. At 129 € no override stack loses, so the
    price is lowered inside the test: the rule, not today's price, is under test."""
    monkeypatch.setitem(PLAN_PRICING, Plan.EXPERT, {"month": 5000, "year": 50000})
    breaches = [b for b in money_breaches(Plan.EXPERT) if b.rule == RULE_PAID_MARGIN]
    assert breaches and breaches[0].worst.margin_eur < 0 and breaches[0].excess > 0


def test_expert_headroom_over_its_ceiling_is_two_times():
    """129 € with 600 queries (owner's choice, 2026-12-04, after #610): the break-even
    (~1.205) is 2,01x the cap. The turn is priced as Vertex bills it, euros one for one
    with the list (0,092 €); at the old x0,92 it was 0,085 € and 650 looked like 2,01x.
    With 750 it was 1,75x: the pricing study had priced a turn at 0,0405 € (3.6)."""
    assert Plan.EXPERT not in ACCEPTED_LOSS_AT_THE_CEILING_EUR
    ceiling = PLAN_LIMITS[Plan.EXPERT].agent_queries_per_month
    assert ceiling is not None
    assert break_even_queries(Plan.EXPERT) > 2 * ceiling
    assert RULE_BREAK_EVEN_HEADROOM not in _rules(Plan.EXPERT)


def test_an_unmeasured_model_is_priced_with_the_heaviest_measured_turn():
    """Never with a lighter turn than anything measured, and it says it was not measured."""
    turn = chat_turn_for("gemini-3.7-flash")
    assert not turn.measured
    assert "gemini-3.7-flash" not in MEASURED_CHAT_TURNS
    # Same rate as 3.8, so the heaviest shape at that rate IS 3.8's turn.
    assert turn.turn == MEASURED_CHAT_TURNS["gemini-3.8-flash"]
    # A Lite model at the heaviest shape is still cheap, and keeps every rule.
    assert money_breaches(Plan.EXPERT, {"asistente": "gemini-3.5-flash-lite"}) == ()


@pytest.mark.parametrize(
    ("surface", "model"),
    [(surface, model) for surface in PRICED_SURFACES for model in eligible_models(surface)],
)
def test_every_model_the_dropdown_offers_can_be_priced(surface, model):
    """The panel computes this inside the GET of `/modelos`; a price lookup that
    raised for one option would take the whole screen down."""
    for plan in Plan:
        money_breaches(plan, {surface: model})


def test_the_other_surfaces_move_the_number_too():
    """The worst case reads the plan's OCR, sketch and voice models, not constants."""
    basic = worst_case(Plan.BASIC).variable_eur
    dearer_voice = worst_case(
        Plan.BASIC, {"voice_alerts": "eleven_v4", "voice_answers": "eleven_v4"}
    ).variable_eur
    assert dearer_voice > basic  # BASIC carries Flash on both; v4 costs more a minute
    base = worst_case(Plan.EXPERT).variable_eur
    cheaper_ocr = worst_case(Plan.EXPERT, {"ocr": "gemini-3.1-flash-lite"}).variable_eur
    assert cheaper_ocr < base
    # And a dearer image model moves the same number.
    assert worst_case(Plan.EXPERT, {"storyboard": "gemini-3-pro-image"}).variable_eur > base


def test_worsened_tells_a_new_loss_from_a_fix(monkeypatch):
    """Moving a plan back to a cheaper model is not «worse», so it asks nothing.
    EXPERT is priced at 50 € inside the test: at 129 € no model stack loses, and the
    rule being tested is the comparison, not today's price."""
    monkeypatch.setitem(PLAN_PRICING, Plan.EXPERT, {"month": 5000, "year": 50000})
    losing = money_breaches(Plan.EXPERT, TERRA)
    cheaper = money_breaches(Plan.EXPERT, {"asistente": "gemini-3.5-flash"})
    assert cheaper and worsened(cheaper, losing)
    assert not worsened(losing, cheaper)
    assert not worsened(losing, losing)
