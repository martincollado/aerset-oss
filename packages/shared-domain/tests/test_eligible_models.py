# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which model can be chosen from the panel, and which one it falls back to (issue #99).

This is the half of the issue that shows on no screen: taking the model out of
the ConfigMap takes it out of GitOps, so **the border of what is eligible
becomes code with a test behind it** instead of a pull-request review.

Three things that have already cost money or a broken screen and that cannot come
back here:

  - **An alias.** `gemini-flash-latest` rolled from 2.5 Flash to 3.6 Flash on
    2026-08-01: 5x the input and 3x the output, with no deploy, no error and not
    a line of log. Offering it in a dropdown would be replanting that mine with
    a click — and now without even the deploy in between.
  - **A model with no known price.** `price_for` would price it at the fallback
    (the dearest known one), so `/analitica` would still give a figure per
    action and it would be false. A panel that shows a number that is not the
    number is worse than one that does not show it.
  - **A model the provider no longer SERVES.** The whole 2.5 family answers 404
    on `generateContent` while `models.get` still answers 200 — so #99's own
    check at save time cannot see it, and the dropdown was offering three closed
    doors. `RETIRED_MODELS` is that list, and this file pins BOTH halves at once:
    they are out of `eligible_models` AND still in `MODEL_PRICES`, because an old
    `usage_events` row has to keep being priced honestly. Touching one half
    without the other is what the two tests below exist to catch.
"""

from __future__ import annotations

import pytest

from aerset_domain.costs import (
    DEFAULT_IMAGE_MODEL,
    DEFAULT_MODEL,
    DEFAULT_OCR_MODEL,
    MODEL_PRICES,
    PRICES_UNVERIFIED,
    VOICE_PRICES,
)
from aerset_domain.entitlements import PLAN_MODELS, RESERVE_MODELS, model_for, reserve_for
from aerset_domain.enums import Plan
from aerset_domain.model_eligibility import (
    BENCH_ONLY_MODELS,
    PROVIDER_ELEVENLABS,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
    REASON_ALIAS,
    REASON_NOT_ELIGIBLE,
    RETIRED_MODELS,
    SURFACES,
    SURFACES_A_PROVIDER_CAN_SERVE,
    VOICE_SURFACES,
    eligible_models,
    is_alias,
    is_eligible,
    provider_of,
    resolve_choice,
)

#: The aliases the price table has TODAY. Written by hand on purpose: if a new
#: one comes in tomorrow and the test below detects it by its suffix, this list
#: falls short and `test_the_price_table_still_has_the_usual_aliases` fails —
#: which is the signal that somebody has touched the price table.
TODAYS_ALIASES = ("gemini-flash-latest", "gemini-flash-lite-latest")


def test_the_price_table_still_has_the_usual_aliases():
    """The aliases are still PRICED, which is different from being choosable.

    They are in `MODEL_PRICES` so that a stray one is charged honestly. If they
    disappeared from there, an old value in an environment variable would start
    being priced at the fallback and the margin would again be the wrong number.
    """
    for alias in TODAYS_ALIASES:
        assert alias in MODEL_PRICES
        assert is_alias(alias)


@pytest.mark.parametrize("surface", sorted(SURFACES))
def test_no_alias_can_be_chosen(surface):
    """The issue's hard requirement, in both ways of asking it."""
    offered = eligible_models(surface)
    assert offered, f"{surface} was left with no model at all to offer"
    for alias in TODAYS_ALIASES:
        assert alias not in offered
        assert not is_eligible(surface, alias)
    # And the signal is the SUFFIX, not the list: an alias invented tomorrow
    # does not get in either, even if nobody updates `ALIAS_DE_HOY`.
    assert not any(m.endswith("-latest") for m in offered)


@pytest.mark.parametrize("surface", sorted(SURFACES))
def test_a_model_with_no_known_price_cannot_be_chosen(surface):
    """With no tariff there is no cost per action, and without that `/analitica`
    lies."""
    assert not is_eligible(surface, "gemini-4-que-no-existe")
    assert not is_eligible(surface, "")
    # Everything that IS offered has its price in the table — the voice surfaces'
    # in `VOICE_PRICES`, priced per character (#341, wave D).
    table = VOICE_PRICES if surface in VOICE_SURFACES else MODEL_PRICES
    assert all(m in table for m in eligible_models(surface))


@pytest.mark.parametrize("surface", sorted(SURFACES))
def test_an_unverified_price_cannot_either(surface):
    """`PRICES_UNVERIFIED` is the list of what this repo cannot assert.

    The live case is `gemini-2.5-flash-image`: Google bills it PER IMAGE and
    this table only knows how to express per token, so choosing it would price
    every storyboard frame in the wrong unit — and it would come out looking
    similar, which is what makes it dangerous.
    """
    assert "gemini-2.5-flash-image" in PRICES_UNVERIFIED
    for unverified in PRICES_UNVERIFIED:
        assert not is_eligible(surface, unverified)


# --- A model the provider no longer serves (2026-08-17) -----------------------


def test_the_price_table_still_prices_the_retired_models():
    """Retired is not the same as untariffed, and this is the half people delete.

    A `usage_events` row from July was served by one of these and has to keep
    being priced honestly; dropping them from `MODEL_PRICES` would send that spend
    to the fallback — the dearest known model — and `/analitica` would report a
    number that is not the number. The tariff stays; what goes is the offer.
    """
    assert RETIRED_MODELS, "the list emptied itself: did somebody delete a measurement?"
    for retired in RETIRED_MODELS:
        assert retired in MODEL_PRICES, (
            f"{retired} left the price table. It is retired, not free: an old "
            "usage_events row served by it would now be priced at the fallback."
        )
        # And each entry carries WHEN and WHY, like every measured constant here.
        assert "2026-" in RETIRED_MODELS[retired]


@pytest.mark.parametrize("surface", sorted(SURFACES))
def test_a_retired_model_cannot_be_chosen(surface):
    """Offering a closed door is `DESIGN.md`'s rule inside out.

    Measured 2026-08-17 against the real provider: `generateContent` answers 404
    NOT_FOUND on all three of the 2.5 family («no longer available to new users»)
    and 200 on the five controls of the same pass. `models.get` answers 200 for
    every one of them, which is why #99's check at save time cannot see this and
    why the border has to be written down here.
    """
    offered = eligible_models(surface)
    for retired in RETIRED_MODELS:
        assert retired not in offered
        assert not is_eligible(surface, retired)


def test_a_stored_retired_model_is_discarded_and_the_reason_is_stated():
    """The READING half, which is what covers a row already written in the panel.

    `model_choices` in this environment holds a row that chose
    `gemini-2.5-flash-lite` on 2026-08-14 — it got in because the save-time check
    asks `models.get`, which said yes. With the model retired here, the request
    path falls back to the code's model and logs `modelo_elegido_descartado` at
    ERROR instead of answering 404 at the user.
    """
    for retired in RETIRED_MODELS:
        assert resolve_choice("asistente", retired, DEFAULT_MODEL) == (
            DEFAULT_MODEL,
            REASON_NOT_ELIGIBLE,
        )


def test_no_plan_ships_pointing_at_a_retired_model():
    """The reserve is the CODE, so the code cannot be pointing at a closed door.

    `test_each_plans_model_is_ELIGIBLE` catches this too, but only by transitivity
    and with a message about eligibility. Retiring a model somebody shipped as a
    default deserves to fail saying so.
    """
    for plan in Plan:
        for surface in SURFACES:
            assert model_for(plan, surface) not in RETIRED_MODELS


# --- Priced ONLY for the bench (2026-09-18) -----------------------------------


def test_the_bench_only_models_are_priced_and_the_price_is_verified():
    """The half that makes a bench report honest: a euro beside every row.

    In `MODEL_PRICES` and NOT in `PRICES_UNVERIFIED`, with the date the vendor's
    page was read — the same discipline as every Gemini row. A bench-only model
    priced at the fallback would rank the OpenAI models by the dearest Gemini.
    """
    assert set(BENCH_ONLY_MODELS) == {
        # The image family since #274 (2026-09-19): priced for `eval_sketch.py`,
        # and their `gpt-image-` prefix would otherwise seat them in the storyboard
        # dropdown of a product whose generator speaks google-genai only. The
        # three TEXT rows left this set with #272 the same day: they serve the
        # assistant now (`test_openai_serves_the_assistant_and_nothing_else`).
        "gpt-image-2",
        "gpt-image-2.5-flare",
        "gpt-image-2.5-sunburst",
        "gpt-image-1.5",
        "gpt-image-1-mini",
    }
    for model in BENCH_ONLY_MODELS:
        assert model in MODEL_PRICES, f"{model} is bench-only and has no price"
        assert model not in PRICES_UNVERIFIED
        assert "2026-09-19" in MODEL_PRICES[model].note


@pytest.mark.parametrize("surface", sorted(SURFACES))
def test_a_bench_only_model_cannot_be_chosen_anywhere(surface):
    """The other half: no surface can serve them, so no dropdown offers them.

    The storyboard is the only surface of their family and it has no provider
    seam (`imagegen.draw` speaks google-genai only), so
    `SURFACES_A_PROVIDER_CAN_SERVE` keeps them out of it and their family keeps
    them out of the other two. A row already stored by hand is discarded on the
    read path, like any other ineligible model.
    """
    offered = eligible_models(surface)
    for model in BENCH_ONLY_MODELS:
        assert model not in offered
        assert not is_eligible(surface, model)
        assert resolve_choice(surface, model, DEFAULT_MODEL) == (
            DEFAULT_MODEL,
            REASON_NOT_ELIGIBLE,
        )


def test_bench_only_is_EXACTLY_the_priced_openai_models_no_surface_can_serve():
    """The set is written by hand and cross-checked against the rule that keeps
    them out, so a row that gains a surface one day has to leave the set in the
    same commit — and a priced OpenAI model that no surface serves cannot be
    forgotten off the sketch bench's list either."""
    from aerset_domain import model_eligibility as eligibility

    derived = {
        model
        for model in MODEL_PRICES
        if provider_of(model) == PROVIDER_OPENAI
        and eligibility._is_priceable(model)
        and not any(is_eligible(surface, model) for surface in SURFACES)
    }
    assert set(BENCH_ONLY_MODELS) == derived
    for model in BENCH_ONLY_MODELS:
        # Every OTHER filter lets them through: what keeps them out is the
        # provider table, and nothing upstream by accident.
        assert eligibility._is_priceable(model)
        assert not is_alias(model)
        assert not eligibility._is_retired(model)
        assert not eligibility._is_embeddings_model(model)
        assert eligibility._is_image_model(model)
        assert "storyboard" not in SURFACES_A_PROVIDER_CAN_SERVE[PROVIDER_OPENAI]


# --- Two providers, one border per SURFACE (#272, 2026-09-19) ------------------

OPENAI_TEXT_MODELS = ("gpt-5.6-terra", "gpt-5.6-luna", "gpt-5.4-mini")


def test_the_provider_is_read_from_the_prefix_and_nothing_else():
    """A third vendor is a third prefix and a third row, never a guess."""
    for model in MODEL_PRICES:
        expected = PROVIDER_OPENAI if model.startswith("gpt-") else PROVIDER_GEMINI
        assert provider_of(model) == expected
    assert provider_of("gpt-inventado-9") == PROVIDER_OPENAI
    assert provider_of("gemini-inventado-9") == PROVIDER_GEMINI
    # The third vendor, with its own prefix (#341, wave D): ElevenLabs' `eleven_…`.
    for model in VOICE_PRICES:
        assert provider_of(model) == PROVIDER_ELEVENLABS
    assert set(SURFACES_A_PROVIDER_CAN_SERVE) == {
        PROVIDER_GEMINI,
        PROVIDER_OPENAI,
        PROVIDER_ELEVENLABS,
    }


def test_openai_serves_the_assistant_and_nothing_else():
    """The owner's decision («usar los 2 y lo mejor de cada uno») made mechanical.

    The assistant has a seam (`apps/agent/provider.py`); the OCR and the
    storyboard call google-genai directly. So the three text rows are choosable
    for the assistant — priced, verified, not an alias, not retired — and for no
    other surface, where choosing one would answer nothing at all.
    """
    assert SURFACES_A_PROVIDER_CAN_SERVE[PROVIDER_OPENAI] == frozenset({"asistente"})
    assert SURFACES_A_PROVIDER_CAN_SERVE[PROVIDER_GEMINI] == frozenset(SURFACES) - VOICE_SURFACES
    for model in OPENAI_TEXT_MODELS:
        assert is_eligible("asistente", model)
        assert resolve_choice("asistente", model, DEFAULT_MODEL) == (model, None)
        for surface in ("ocr", "storyboard"):
            assert not is_eligible(surface, model)
            assert resolve_choice(surface, model, DEFAULT_MODEL) == (
                DEFAULT_MODEL,
                REASON_NOT_ELIGIBLE,
            )


def test_the_provider_table_is_the_ONLY_thing_keeping_openai_off_the_ocr():
    """The probe: every other filter of `eligible_models` lets the text rows
    through on the OCR. Widening the table to `{"asistente", "ocr"}` would seat
    them in the OCR dropdown of a path that speaks google-genai only — so the
    day the OCR gains a seam, the line to change is that one and this test is
    what says so."""
    from aerset_domain import model_eligibility as eligibility

    for model in OPENAI_TEXT_MODELS:
        assert eligibility._is_priceable(model)
        assert not is_alias(model)
        assert not eligibility._is_retired(model)
        assert not eligibility._is_embeddings_model(model)
        assert not eligibility._is_image_model(model)
        assert "ocr" not in SURFACES_A_PROVIDER_CAN_SERVE[provider_of(model)]


def test_each_surface_offers_what_belongs_to_its_FAMILY():
    """An image model in the assistant is not a pricing error: it is a 400.

    The classification is derived from the name so that a new model appears only
    where it belongs, and the deduction is a provider convention and not a
    contract — so today's exact list is pinned here. If Google changes how it
    names them, what breaks is this test and not a screen.
    """
    assert eligible_models("asistente") == (
        # Gemini 4 added 2026-11-15 by the owner's decision (eligible in
        # `/modelos`, served by no plan by default). Carbon and Argon are paid
        # tier only and cost 4/20 from December; all three reason.
        "gemini-4-carbon",
        "gemini-4-argon",
        "gemini-4-hydrogen",
        # 3.8 Flash added 2026-09-18, for the model benchmark the owner asked for
        # («no podemos tener un modelo malo aunque sea en la cuota básica»). It
        # was ALREADY being served by the provider and was invisible to the
        # product, because this table is what makes a model elegible and nothing
        # had priced it. Same permanent 1.50/7.50 as its two siblings, and the
        # same warning: it REASONS, so thinking bills as output and whoever
        # points a plan at it re-measures CHAT_MEDIDO_SALIDA.
        "gemini-3.8-flash",
        # 3.7 Flash added 2026-08-14 (launch day): permanent 1.50/7.50 with the
        # promo noted in MODEL_PRICES. It REASONS, and thinking bills as output —
        # whoever points a plan's assistant at it re-measures CHAT_MEDIDO_SALIDA
        # (the 156-token average is from a Lite that does not reason).
        "gemini-3.7-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
        # The whole 2.5 family came OUT on 2026-08-17: `gemini-2.5-flash`,
        # `gemini-2.5-flash-lite` and `gemini-2.5-pro` answer 404 NOT_FOUND on
        # `generateContent` («no longer available to new users»). They are still
        # PRICED — see `test_the_price_table_still_prices_the_retired_models` —
        # and they are no longer offered. See `RETIRED_MODELS`.
        #
        # OpenAI's three text models since #272 (2026-09-19), after the Gemini
        # rows because the dropdown reads like the price table. Measured over
        # three passes each (`openai-3pasadas.md`): terra matches 3.6-flash where
        # flying-or-not is decided, mini does not on its own.
        "gpt-5.6-terra",
        "gpt-5.6-luna",
        "gpt-5.4-mini",
    )
    # The OCR offers what the assistant offers MINUS the other provider: both
    # read and write text, but the OCR has no provider seam
    # (`SURFACES_A_PROVIDER_CAN_SERVE`). What they do NOT share either is which
    # one they ship with — see `DEFAULT_OCR_MODEL`.
    assert eligible_models("ocr") == tuple(
        m for m in eligible_models("asistente") if provider_of(m) == PROVIDER_GEMINI
    )
    assert eligible_models("storyboard") == (
        "gemini-3.1-flash-lite-image",
        "gemini-3.1-flash-image",
        "gemini-3-pro-image",
    )
    # And no embedding on any of them: changing what the embedding is done with
    # forces re-embedding the whole corpus (the dimension is nailed down in
    # migration 0003), so it is not a switch and offering it would promise
    # something that cannot be delivered.
    for surface in SURFACES:
        assert not any("embedding" in m for m in eligible_models(surface))


def test_a_made_up_surface_is_an_error_and_not_an_empty_list():
    """An empty list would read as «there is nothing to choose» in the panel."""
    with pytest.raises(KeyError):
        eligible_models("resumenes")


# --- The resolution: what it falls back to, and what it NEVER does ------------


def test_with_no_choice_the_code_rules():
    assert resolve_choice("asistente", None, DEFAULT_MODEL) == (DEFAULT_MODEL, None)


def test_a_valid_choice_is_respected():
    assert resolve_choice("asistente", "gemini-3.6-flash", DEFAULT_MODEL) == (
        "gemini-3.6-flash",
        None,
    )


def test_a_stored_alias_is_discarded_and_the_reason_is_stated():
    """The case that can only arrive through the back door: somebody writes the
    row by hand, or tomorrow's panel loosens the list. It falls back to the code
    and can be searched for by its reason."""
    assert resolve_choice("asistente", "gemini-flash-latest", DEFAULT_MODEL) == (
        DEFAULT_MODEL,
        REASON_ALIAS,
    )


def test_a_model_that_is_no_longer_priced_is_discarded():
    assert resolve_choice("ocr", "gemini-4-retirado", DEFAULT_OCR_MODEL) == (
        DEFAULT_OCR_MODEL,
        REASON_NOT_ELIGIBLE,
    )


def test_a_model_from_another_family_is_discarded():
    """Storing an image model for the assistant does not let it through."""
    assert resolve_choice("asistente", DEFAULT_IMAGE_MODEL, DEFAULT_MODEL) == (
        DEFAULT_MODEL,
        REASON_NOT_ELIGIBLE,
    )


def test_the_fallback_is_NEVER_the_dearest_model():
    """The rule that cannot be broken, and it is the opposite of `price_for`.

    To COUNT a cost, the safe direction is to overshoot: an unknown model is
    priced at the dearest known one. To CHOOSE one, overshooting is really
    spending more. So the fallback is always what the code ships with, whatever
    is stored.
    """
    dearest = max(MODEL_PRICES, key=lambda m: MODEL_PRICES[m].output_per_million_usd)
    for junk in ("gemini-flash-latest", "no-existe", "", None):
        model, _ = resolve_choice("asistente", junk, DEFAULT_MODEL)
        assert model == DEFAULT_MODEL
        assert model != dearest


# --- The per-plan table -------------------------------------------------------


def test_every_plan_in_the_enum_has_its_model_on_every_surface():
    """Same discipline as `PLAN_LIMITS`: a plan with no row is a `KeyError` in
    the middle of a request that has already passed the gate and the quota."""
    assert set(PLAN_MODELS) == set(Plan)
    for plan in Plan:
        assert set(PLAN_MODELS[plan]) == set(SURFACES)


@pytest.mark.parametrize("plan", list(Plan))
def test_each_plans_model_is_ELIGIBLE(plan):
    """The fallback has to work as a choice too.

    If the code shipped a model the panel does not allow choosing, the screen
    would show a current value that is not in its own dropdown — and withdrawing
    a choice would hand control back to something nobody can set again.
    """
    for surface in SURFACES:
        model = model_for(plan, surface)
        assert is_eligible(surface, model), f"{plan.name}/{surface}: {model}"


def test_the_table_ships_unstepped_and_that_is_the_decision():
    """The four plans start with the same thing, that is, with no behaviour change.

    Issue #99 delivers the LEVER; moving it is a decision about price and
    perceived quality, and it is taken by the product owner from the panel
    —where it is recorded— or here, with a deploy. The day it gets stepped, this
    test fails and whoever deletes it is taking that decision knowingly, which
    is exactly what is wanted.
    """
    for plan in Plan:
        assert PLAN_MODELS[plan]["asistente"] == DEFAULT_MODEL
        assert PLAN_MODELS[plan]["ocr"] == DEFAULT_OCR_MODEL
        assert PLAN_MODELS[plan]["storyboard"] == DEFAULT_IMAGE_MODEL


def test_the_ocr_does_not_inherit_the_assistants_model():
    """The separation that already cost a whole breakdown (see `_ocr_nanoeuros`).

    Reading an expiry date off a scanned certificate and answering by citing the
    corpus are different jobs, and making one cheaper cannot degrade the other
    by accident. That they are different columns of this table is what prevents
    it.
    """
    # Two DECLARATIONS, not two values: since 2026-09-18 the assistant also serves
    # `gemini-3.6-flash`, so the names coincide today and that is legitimate —
    # what must never happen is one being WRITTEN as the other, which is the
    # inheritance that would let a cheaper assistant quietly degrade the OCR.
    from pathlib import Path

    import aerset_domain.costs as costs_module
    import aerset_domain.entitlements as entitlements_module

    costs_source = Path(costs_module.__file__).read_text(encoding="utf-8")
    assert 'DEFAULT_OCR_MODEL = "' in costs_source, "the OCR model must be its own literal"
    assert "DEFAULT_OCR_MODEL = DEFAULT_MODEL" not in costs_source
    table_source = Path(entitlements_module.__file__).read_text(encoding="utf-8")
    assert '"ocr": DEFAULT_OCR_MODEL' in table_source
    assert '"ocr": DEFAULT_MODEL' not in table_source, (
        "the OCR column inherits the assistant's model"
    )
    assert DEFAULT_OCR_MODEL and DEFAULT_MODEL
    for plan in Plan:
        assert PLAN_MODELS[plan]["ocr"] == DEFAULT_OCR_MODEL


# --- The cross-provider reserve (#272, form 4, 2026-09-20) ---------------------


def test_the_reserve_is_on_the_OTHER_provider_and_eligible_where_it_serves():
    """`gpt-5.6-terra` behind the assistant's Gemini default: eligible for that
    surface (priced, verified, not an alias, not retired), and never the same
    provider as the code's default — that is the whole reason for a second one."""
    assert set(RESERVE_MODELS) == set(SURFACES)
    reserve = reserve_for("asistente")
    assert reserve == "gpt-5.6-terra"
    assert is_eligible("asistente", reserve)
    assert provider_of(reserve) == PROVIDER_OPENAI
    for plan in Plan:
        assert provider_of(model_for(plan, "asistente")) == PROVIDER_GEMINI
        assert model_for(plan, "asistente") != reserve


def test_surfaces_with_no_seam_for_the_other_provider_have_no_reserve():
    for surface in ("ocr", "storyboard"):
        assert reserve_for(surface) is None
        assert surface not in SURFACES_A_PROVIDER_CAN_SERVE[PROVIDER_OPENAI]


def test_the_voice_surfaces_offer_the_voice_models_and_nothing_else():
    """A language model cannot speak and a voice model cannot answer (#341, wave D).

    The two voice surfaces offer exactly `VOICE_PRICES`; no other surface offers a
    single one of them; and the plans' defaults are eligible where they sit.
    """
    for surface in VOICE_SURFACES:
        assert set(eligible_models(surface)) == set(VOICE_PRICES)
    for surface in set(SURFACES) - VOICE_SURFACES:
        assert not set(eligible_models(surface)) & set(VOICE_PRICES), surface
    assert SURFACES_A_PROVIDER_CAN_SERVE[PROVIDER_ELEVENLABS] == VOICE_SURFACES
