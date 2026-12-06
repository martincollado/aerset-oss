# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a plan costs in its worst case, and the money rules it must keep.

Until 2026-10-20 this arithmetic lived inside `tests/test_money_authority.py`
(the worst case, the cost of one query, the media library's worst case and the
EXPERT break-even written inline in a test; `_peor_caso` survives there as a
view of `worst_case`), and the test only ever asked it about the
models the CODE carries (`entitlements.PLAN_MODELS`). Since issue #99 the model
is chosen per plan from `/modelos` WITHOUT deploying, so the test was checking a
configuration production no longer had to be running. On 2026-10-17 the owner
pointed the assistant of the four plans at `gemini-3.8-flash`; with the bench of
2026-10-20 that worst case is FREE at 0,92 €/month (the rule then said < 0,50),
BASIC losing 0,92 € and EXPERT losing 30 € (break-even at 968 queries with a
ceiling of 1.000) — and nothing noticed, because nothing asked.

The owner then made that the code's default ON PURPOSE (#496, 2026-10-20: «la 1,
3.8 en todos y los cupos de antes … el riesgo reputacional en este sector lo es
todo») and accepted those losses in writing, each with a ceiling:
`ACCEPTED_LOSS_AT_THE_CEILING_EUR` and `FREE_PLAN_ACCEPTED_COST_EUR` below. The
rules compare against THOSE limits, not against zero, so the panel does not flag
the state the owner chose — and does flag anything past it.

So the arithmetic moved here, ONCE, and has two readers: the test, with the
code's models, and the panel, with the models in force plus the one somebody is
about to choose. A copy in the panel would be the second definition that drifts.

## What it does NOT decide

It does not change a ceiling or a price — that is the owner's, in
`entitlements.py` — and it does not refuse a model. It says the number; whether a
plan may run at a loss for a while is a business decision the panel asks for out
loud (`aerset_backoffice.model_choices`).

## What it still does not see, written so nobody looks for it

- The founders' coupon: the price that multiplies is `PLAN_PRICING`, the LIST
  price. Stripe is the authority over money (`test_money_authority.py` §1); this
  is sizing, not revenue.
- The pre-flight video reading (`preflight_video`): it spends the ASSISTANT's
  quota, so its model is not part of the worst case. Choosing a dearer video
  model in the panel moves no number here.
- OCR and sketch tokens were measured with ONE model each; another model of the
  same surface is priced at its own rate with those tokens. Only the assistant
  has a measured turn per model (`costs.MEASURED_CHAT_TURNS`), because that is
  where models of the same rate differ by multiples.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from aerset_domain.costs import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_IMAGE_MODEL,
    DEFAULT_MODEL,
    DEFAULT_OCR_MODEL,
    MEASURED_CHAT_TURNS,
    MEASURED_QUERY_EMBEDDING_TOKENS,
    MEASURED_SKETCH_TOKENS,
    METERED_PRICES,
    NANO,
    OCR_BILLED_OUTPUT_TOKENS,
    OCR_FIXED_INPUT_TOKENS,
    OCR_TOKENS_PER_PDF_PAGE,
    MeasuredChatTurn,
    TokenUsage,
    cost_nanoeuros,
    payment_fee_eur,
    voice_minute_nanoeuros,
)
from aerset_domain.entitlements import PLAN_LIMITS, PLAN_MODELS, PLAN_PRICING
from aerset_domain.enums import Plan

#: The input of the sketch prompt, from the production row of 2026-08-11 that
#: `MEASURED_SKETCH_TOKENS` also comes from (1.475 tokens, 40.742.292 nanoeuros).
SKETCH_INPUT_TOKENS = 117

#: Pages of one document read, at their worst: `extract_document` sends the first
#: two (`OCR_MAX_PAGES`), and the vendor bills pages.
OCR_PAGES_AT_WORST = 2

#: **FREE is marketing budget and has a written ceiling**: what a free tenant can
#: cost a month exhausting everything it is given. It was 0,50 € with 3.6 (the
#: pricing study, `docs/decisiones/pricing-margen-2026-10.md` §4.1); on 2026-10-20
#: the owner kept the ten queries with 3.8 and accepted the measured 0,92 € as
#: marketing budget («que sea fiable la plataforma»). Measured plus a few cents, so
#: a dearer turn still trips it.
FREE_PLAN_ACCEPTED_COST_EUR = 0.95

#: **The losses the OWNER accepted, in writing, at a plan's full ceiling.**
#:
#: 2026-10-20 (#496): the assistant moved to `gemini-3.8-flash` on every plan (it
#: scored 92/105 on the bench against 3.6's 84/105, and 16/18 on the
#: protected-space questions against 8/18) and it costs 0,085 € a turn at the
#: permanent price against 0,040 €. With the caps unchanged, a customer who
#: exhausts EVERY cap at once costs more than the plan charges. The owner chose
#: that over lowering the caps, with the numbers in front of him: «la 1, 3.8 en
#: todos y los cupos de antes» — «estoy dispuesto a perder algo de dinero al
#: principio pero que sea fiable la plataforma … el riesgo reputacional en este
#: sector lo es todo».
#:
#: Each figure is the measured worst case plus a few cents, so a dearer turn still
#: breaks the rule: the loss is accepted UP TO this number, not open-ended. Until
#: 2026-12-31 the 3.8 promotion halves the generation and neither plan actually
#: loses; the figures are at the permanent price on purpose, like every sizing
#: number in `costs.py`. An entry that stops being a loss protects nothing and has
#: to go (`test_money_authority.test_an_accepted_loss_is_still_a_loss`). A plan
#: named here is also excused from `BREAK_EVEN_HEADROOM`: the bounded loss is what
#: replaced the 2x headroom for it.
ACCEPTED_LOSS_AT_THE_CEILING_EUR: dict[Plan, float] = {}

#: The worst case is charged with a PREMIUM card (2,8%): business and rewards
#: cards are premium and a B2B product sees plenty of them.
WORST_CASE_PREMIUM_CARD = True

#: **How far above its query ceiling a plan's break-even has to sit** (issue #118).
#: EXPERT only, because it is the plan whose assistant ceiling is a commercial cap
#: (1.000 since 2026-09-18, 750 since 2026-12-04, #439 D2-A) and not a token quota: below 2x, a customer who merely
#: uses what was sold costs more than the plan charges. BASIC and PRO are kept
#: honest by the paid-margin rule instead; asking them for 2x would flag the code's
#: own configuration today, which is a pricing decision, not this module's. Since
#: 2026-10-20 it only applies while the plan is NOT in
#: `ACCEPTED_LOSS_AT_THE_CEILING_EUR`.
BREAK_EVEN_HEADROOM: dict[Plan, float] = {Plan.EXPERT: 2.0}

#: The surfaces whose model the worst case prices. `preflight_video` is not one:
#: see the module header.
PRICED_SURFACES = ("asistente", "ocr", "storyboard", "voice_alerts", "voice_answers")

GIB = 2**30


@dataclass(frozen=True)
class ChatTurn:
    """The turn a model is priced with, and whether it was measured WITH that model."""

    model: str
    turn: MeasuredChatTurn
    #: `False` = this model has no turn of its own and is priced with the heaviest
    #: measured one at its own rate. Never the served model's tokens: 3.8 and 3.6
    #: have the same rate, so that would make 3.8 cost what 3.6 costs.
    measured: bool


def chat_turn_for(model: str) -> ChatTurn:
    """The tokens of one assistant turn with `model`.

    Unmeasured falls back to the DEAREST measured shape at the model's own rate:
    for sizing a plan, counting high is the safe direction (the same decision as
    `costs.FALLBACK_PRICE`). A Lite model comes out cheap anyway; a model that
    reasons more than everything measured would still be undercounted, which is
    why the panel says «sin medición propia» next to the figure.
    """
    own = MEASURED_CHAT_TURNS.get(model)
    if own is not None:
        return ChatTurn(model=model, turn=own, measured=True)
    heaviest = max(
        MEASURED_CHAT_TURNS.values(),
        key=lambda t: cost_nanoeuros(
            model, TokenUsage(input_tokens=t.input_tokens, output_tokens=t.output_tokens)
        ),
    )
    return ChatTurn(model=model, turn=heaviest, measured=False)


def cost_of_one_query(model: str = DEFAULT_MODEL) -> int:
    """What ONE assistant query costs, in nanoeuros. **Both parts.**

    The generation with `model` and the question's embedding with ITS model —
    two calls to `cost_nanoeuros`, never one with the tokens summed, which is the
    mistake already made with the OCR (issue #145).
    """
    turn = chat_turn_for(model).turn
    return cost_nanoeuros(
        model,
        TokenUsage(input_tokens=turn.input_tokens, output_tokens=turn.output_tokens),
    ) + cost_nanoeuros(
        DEFAULT_EMBEDDING_MODEL, TokenUsage(input_tokens=MEASURED_QUERY_EMBEDDING_TOKENS)
    )


def ocr_read_nanoeuros(model: str = DEFAULT_OCR_MODEL) -> int:
    """One document read at its worst: the fixed prompt plus two billed pages."""
    return cost_nanoeuros(
        model,
        TokenUsage(
            input_tokens=OCR_FIXED_INPUT_TOKENS + OCR_PAGES_AT_WORST * OCR_TOKENS_PER_PDF_PAGE,
            output_tokens=OCR_BILLED_OUTPUT_TOKENS,
        ),
    )


def sketch_nanoeuros(model: str = DEFAULT_IMAGE_MODEL) -> int:
    """One storyboard frame, priced with the measured production row."""
    return cost_nanoeuros(
        model,
        TokenUsage(input_tokens=SKETCH_INPUT_TOKENS, output_tokens=MEASURED_SKETCH_TOKENS),
    )


def storage_worst_case_eur(plan: Plan) -> float:
    """A full media capacity plus a spent download cap, a month, in euros.

    All in Standard at Madrid's list price and with no free tier — the study's
    worst case (`almacenamiento-dossier.md` §4.8, ADR-060). A byte cap is never
    `None` (`Limits` types it `int`), so these two can never be uncapped.
    """
    limits = PLAN_LIMITS[plan]
    stored = limits.media_storage_bytes / GIB * METERED_PRICES["storage_gb_month"].eur_per_unit
    served = (
        limits.media_download_bytes_per_month
        / GIB
        * METERED_PRICES["storage_egress_gib"].eur_per_unit
    )
    return stored + served


def plan_models(plan: Plan, chosen: Mapping[str, str] | None = None) -> dict[str, str]:
    """The code's models for `plan`, overridden by whatever `chosen` names."""
    models = dict(PLAN_MODELS[plan])
    if chosen:
        models.update(chosen)
    return models


@dataclass(frozen=True)
class WorstCase:
    """Somebody exhausts EVERYTHING their plan allows, with these models.

    Maps are left out: they are not limited on any plan and cost nothing since
    issue #212 (`test_what_no_plan_caps_is_exactly_what_costs_nothing`).
    """

    plan: Plan
    models: Mapping[str, str]
    #: The LIST price a month (`PLAN_PRICING`), never what Stripe charges.
    price_eur: float
    variable_eur: float
    #: What Stripe keeps from one monthly charge with a premium card.
    fee_eur: float
    #: The capabilities with no ceiling, by name. Empty on every plan since #118.
    uncapped: tuple[str, ...]
    #: One assistant query with `models["asistente"]`, embedding included.
    query_eur: float
    query: ChatTurn

    @property
    def margin_eur(self) -> float:
        return self.price_eur - self.variable_eur - self.fee_eur


def worst_case(plan: Plan, models: Mapping[str, str] | None = None) -> WorstCase:
    """The worst case of `plan` with the code's models, or with `models` over them."""
    chosen = plan_models(plan, models)
    limits = PLAN_LIMITS[plan]
    price = PLAN_PRICING[plan]["month"] / 100
    query = cost_of_one_query(chosen["asistente"])
    unit = {
        "asistente": (limits.agent_queries_per_month, query),
        "ocr": (
            limits.document_ocr_per_month if limits.document_ocr else 0,
            ocr_read_nanoeuros(chosen["ocr"]),
        ),
        "bocetos": (
            limits.storyboard_generations_per_month if limits.storyboards else 0,
            sketch_nanoeuros(chosen["storyboard"]),
        ),
        # The premium voice of «Rodando» (#341, wave D): every minute of the quota
        # synthesised by the DEAREST of the plan's two voice models — a minute
        # spent transcribing costs less (0,22 $/h), so this is the ceiling.
        "voz": (
            limits.premium_voice_minutes_per_month,
            max(
                voice_minute_nanoeuros(chosen["voice_alerts"]),
                voice_minute_nanoeuros(chosen["voice_answers"]),
            ),
        ),
    }
    uncapped = tuple(sorted(k for k, (cap, _) in unit.items() if cap is None))
    variable = sum((cap or 0) * cost for cap, cost in unit.values()) / NANO
    variable += storage_worst_case_eur(plan)
    return WorstCase(
        plan=plan,
        models=chosen,
        price_eur=price,
        variable_eur=variable,
        fee_eur=payment_fee_eur(price, premium_card=WORST_CASE_PREMIUM_CARD),
        uncapped=uncapped,
        query_eur=query / NANO,
        query=chat_turn_for(chosen["asistente"]),
    )


def break_even_queries(plan: Plan, models: Mapping[str, str] | None = None) -> float:
    """Assistant queries a month at which `plan` stops making money (issue #118).

    Measured as it was measured when EXPERT had no cap: the plan's whole margin
    —minus the sketches, the premium fee and the media library, which are paid
    out of the same headroom— spent on queries. OCR and voice are left out, as
    they always were, so the figure stays comparable with the history written in
    `test_money_authority.py`.
    """
    chosen = plan_models(plan, models)
    limits = PLAN_LIMITS[plan]
    price = PLAN_PRICING[plan]["month"] / 100
    sketches = (
        (limits.storyboard_generations_per_month or 0) if limits.storyboards else 0
    ) * sketch_nanoeuros(chosen["storyboard"])
    margin_without_the_assistant = (
        price
        - sketches / NANO
        - payment_fee_eur(price, premium_card=WORST_CASE_PREMIUM_CARD)
        - storage_worst_case_eur(plan)
    )
    return margin_without_the_assistant / (cost_of_one_query(chosen["asistente"]) / NANO)


#: The three money rules, by the key that travels to the panel.
RULE_FREE_CEILING = "free_ceiling"
RULE_PAID_MARGIN = "paid_margin"
RULE_BREAK_EVEN_HEADROOM = "break_even_headroom"


@dataclass(frozen=True)
class MoneyBreach:
    """One rule a plan breaks with a set of models, and by how much.

    `excess` is how far past the line it is, in the rule's own unit (euros for
    the first two, queries for the third), always positive: a bigger number is a
    worse breach, which is what lets the panel tell «you made it worse» from «it
    was already like this».
    """

    rule: str
    excess: float
    worst: WorstCase
    #: The limit the owner accepted that this breach goes past: the free plan's
    #: accepted cost, or the plan's accepted loss. `None` = the line is zero.
    limit_eur: float | None = None
    #: Only for `break_even_headroom`: the break-even and the ceiling it is
    #: compared with.
    break_even: float | None = None
    ceiling: int | None = None
    headroom: float | None = None


def money_breaches(plan: Plan, models: Mapping[str, str] | None = None) -> tuple[MoneyBreach, ...]:
    """The money rules `plan` breaks with these models, empty when it keeps them all.

    The same three rules `test_money_authority.py` asserts over the code's models,
    against the limits the owner accepted:

    1. FREE costs less than `FREE_PLAN_ACCEPTED_COST_EUR` with everything spent.
    2. A paid plan makes money with every cap spent and a premium card — or, if it
       is in `ACCEPTED_LOSS_AT_THE_CEILING_EUR`, loses no more than that.
    3. Where `BREAK_EVEN_HEADROOM` names the plan and no loss is accepted for it,
       its break-even sits that many times above its assistant ceiling.
    """
    worst = worst_case(plan, models)
    found: list[MoneyBreach] = []
    accepted = ACCEPTED_LOSS_AT_THE_CEILING_EUR.get(plan)
    if plan is Plan.FREE:
        if worst.variable_eur >= FREE_PLAN_ACCEPTED_COST_EUR:
            found.append(
                MoneyBreach(
                    rule=RULE_FREE_CEILING,
                    excess=worst.variable_eur - FREE_PLAN_ACCEPTED_COST_EUR,
                    worst=worst,
                    limit_eur=FREE_PLAN_ACCEPTED_COST_EUR,
                )
            )
    elif accepted is not None:
        if worst.margin_eur < -accepted:
            found.append(
                MoneyBreach(
                    rule=RULE_PAID_MARGIN,
                    excess=-worst.margin_eur - accepted,
                    worst=worst,
                    limit_eur=accepted,
                )
            )
    elif worst.margin_eur <= 0:
        found.append(MoneyBreach(rule=RULE_PAID_MARGIN, excess=-worst.margin_eur, worst=worst))

    headroom = BREAK_EVEN_HEADROOM.get(plan)
    ceiling = PLAN_LIMITS[plan].agent_queries_per_month
    if headroom is not None and ceiling is not None and accepted is None:
        even = break_even_queries(plan, models)
        if even <= headroom * ceiling:
            found.append(
                MoneyBreach(
                    rule=RULE_BREAK_EVEN_HEADROOM,
                    excess=headroom * ceiling - even,
                    worst=worst,
                    break_even=even,
                    ceiling=ceiling,
                    headroom=headroom,
                )
            )
    return tuple(found)


def worsened(before: tuple[MoneyBreach, ...], after: tuple[MoneyBreach, ...]) -> bool:
    """Does `after` break a rule `before` did not, or break one further?

    A plan that is ALREADY losing money must still be fixable without being asked
    to confirm a loss at every step: moving its assistant back to a cheaper model
    leaves a smaller breach, and that is not worse. The small tolerance keeps a
    rounding difference from reading as a new loss.
    """
    previous = {b.rule: b.excess for b in before}
    return any(b.rule not in previous or b.excess > previous[b.rule] + 1e-9 for b in after)
