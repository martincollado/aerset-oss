# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cost accounting, to the nano-euro.

The goal is being profitable from day one, which means knowing the margin on one
user before the invoice arrives. Every test here pins a way that stops being
true silently — a cost that reads as zero, a token class that goes unbilled, a
price change that rewrites history.
"""

from aerset_domain.costs import (
    DEFAULT_MODEL,
    DEFAULT_OCR_MODEL,
    FALLBACK_PRICE,
    MODEL_PRICES,
    NANO,
    TokenUsage,
    cost_nanoeuros,
    format_eur,
    price_for,
    usage_from_gemini,
)


class TestTheUnitIsNotCents:
    """The decision the whole module rests on."""

    def test_one_real_answer_is_not_zero(self):
        """Measured call: 9 input, 1 visible output, 184 reasoning. About
        0.0004 € — which in cents is 0, and a thousand of them is still 0."""
        cost = cost_nanoeuros("gemini-3.5-flash-lite", TokenUsage(9, 1, 184))
        assert cost > 0
        assert int(cost / NANO * 100) == 0, "in cents this rounds away entirely"

    def test_a_tiny_prompt_still_registers(self):
        # Single-digit nano-euros: micro-euros would round this to zero too.
        assert cost_nanoeuros("gemini-3.5-flash-lite", TokenUsage(input_tokens=1)) > 0

    def test_costs_are_integers(self):
        # Money in floats drifts. Everything stored is an int.
        assert isinstance(cost_nanoeuros("gemini-2.5-pro", TokenUsage(100, 100, 100)), int)

    def test_rounding_is_up_never_down(self):
        """Across thousands of sub-cent calls, rounding to nearest systematically
        understates the bill. One nano-euro of pessimism per call is free."""
        tiny = TokenUsage(input_tokens=1)
        assert cost_nanoeuros("gemini-2.5-flash-lite", tiny) >= 1


class TestReasoningTokensAreBilled:
    """The trap that would have made every number wrong.

    Gemini reports the visible answer and the reasoning separately and bills both
    as output. On the measured call the answer was 1 token and the reasoning 184.
    """

    def test_reasoning_counts_as_output(self):
        assert TokenUsage(output_tokens=1, reasoning_tokens=184).billed_output == 185

    def test_ignoring_reasoning_undercounts_massively(self):
        honest = cost_nanoeuros("gemini-3.5-flash-lite", TokenUsage(9, 1, 184))
        naive = cost_nanoeuros("gemini-3.5-flash-lite", TokenUsage(9, 1, 0))
        # Not a rounding difference — two orders of magnitude.
        assert naive * 50 < honest

    def test_it_is_read_from_the_sdks_own_field(self):
        class FakeMetadata:
            prompt_token_count = 9
            candidates_token_count = 1
            thoughts_token_count = 184
            cached_content_token_count = None

        usage = usage_from_gemini(FakeMetadata())
        assert usage.reasoning_tokens == 184
        assert usage.billed_output == 185

    def test_missing_fields_read_as_zero_not_an_exception(self):
        """This runs right after money has been spent. An undercount shows up in
        the totals; an exception loses the answer as well."""
        assert usage_from_gemini(None).total == 0
        assert usage_from_gemini(object()).total == 0


class TestUnknownModelsOverstate:
    def test_an_unknown_model_is_priced_as_the_dearest(self):
        """Never zero. A cost of zero is indistinguishable from a free feature
        and would hide exactly the runaway this exists to catch."""
        assert price_for("some-model-shipped-next-week") is FALLBACK_PRICE
        unknown = cost_nanoeuros("some-model-shipped-next-week", TokenUsage(1000, 1000))
        cheapest = cost_nanoeuros("gemini-2.5-flash-lite", TokenUsage(1000, 1000))
        assert unknown > cheapest

    def test_the_fallback_is_at_least_the_dearest_gemini_text_model(self):
        """«Priced as the dearest known» has to stay TRUE as rows arrive.

        It was 1.25/10 while the 3.x Flash rows already billed 1.50 of input, so an
        unknown name was priced BELOW a known one without anything noticing. Input
        and output are checked separately: a fallback can be dearest on one axis and
        cheap on the other.
        """
        text = {
            name: price
            for name, price in MODEL_PRICES.items()
            if name.startswith("gemini-")
            and "embedding" not in name
            and not name.endswith("-image")
        }
        assert text
        assert FALLBACK_PRICE.input_per_million_usd >= max(
            p.input_per_million_usd for p in text.values()
        )
        assert FALLBACK_PRICE.output_per_million_usd >= max(
            p.output_per_million_usd for p in text.values()
        )

    def test_known_models_are_priced_from_the_table(self):
        for name in MODEL_PRICES:
            assert price_for(name) is MODEL_PRICES[name]


class TestFormatting:
    def test_a_sub_cent_cost_never_renders_as_zero(self):
        """`0,00 €` on a real cost is the bug this module was written against."""
        rendered = format_eur(cost_nanoeuros("gemini-3.5-flash-lite", TokenUsage(9, 1, 184)))
        assert rendered != "0,00 €"
        assert rendered.startswith("0,0")

    def test_normal_amounts_use_two_decimals(self):
        assert format_eur(12 * NANO + NANO // 2) == "12,50 €"

    def test_it_uses_a_spanish_decimal_comma(self):
        assert "," in format_eur(NANO)
        assert "." not in format_eur(NANO)


class TestWhereTheMoneyActuallyGoes:
    """The finding that justifies modelling anything beyond tokens.

    Attention goes to the AI bill because that is the number everyone talks
    about. On this product it was a rounding error, and the map load on the
    busiest screen was what set the margin — **until 2026-08-13**, when that
    line vanished entirely (issue #212). What is left on top is the OCR.
    """

    def test_the_assistant_is_now_the_biggest_line_and_the_maps_are_gone(self):
        """**This file's headline has fallen over THREE times, and each time for
        a different reason. That is why it is asserted with numbers instead of
        being told as a story.**

        1. On 2026-08-11 it said «mapas 88%, OCR 6%» and nothing about the maps
           had changed: `ocr` was priced in `cost_breakdown` with `DEFAULT_MODEL`
           instead of with `DEFAULT_OCR_MODEL`, that is, at a quarter of its
           price. Measured properly, the same profile was **mapas 72%, OCR 24%,
           asistente 3%** (the OCR went from 22% to 24% on 2026-08-12 as its
           prompt grew, #82).
        2. On 2026-08-13 the maps stopped having a paying provider —MapLibre +
           OpenFreeMap + PNOA, issue #212— and the `"mapas"` key left the
           breakdown. **The conclusion is inverted**: the biggest line becomes
           the OCR, which is the only one of the big three this product DOES cap
           per plan.

        3. On 2026-09-18 the assistant's model moved from the Lite to
           `gemini-3.6-flash` for every plan (the six-model bench,
           `docs/decisiones/benchmark-modelos-2026-09-18.md`): eleven times the
           price per turn, and a turn that REASONS. On this same PRO profile the
           split is now **asistente 69 %, OCR 29 %, almacenamiento 2 %** — the
           assistant is the biggest line by a factor of 2,4 over the OCR, and it
           is capped per plan too (EXPERT at 1.000 since that day).

        The key is not worth zero: **it is not there**. A zero adds up without
        anybody noticing; an absent key breaks whoever tries to add it.
        """
        from aerset_domain.costs import UsageProfile, cost_breakdown

        pro = UsageProfile(agent_queries=100, ocr_documents=200, map_loads=800, storage_gb=5)
        parts = cost_breakdown(pro)
        assert "mapas" not in parts
        assert max(parts, key=parts.get) == "asistente"
        # And it is not noise: more than twice the OCR, which is the next one.
        assert parts["asistente"] > parts["ocr"] * 2

    def test_the_card_fee_beats_the_ai_on_the_cheapest_plan(self):
        """Leaving Stripe out would misstate Basic by more than everything else
        in the model combined. Still true — 2,6x, not 5x, since the OCR line was
        corrected."""
        from aerset_domain.costs import NANO, UsageProfile, cost_breakdown, payment_fee_eur

        # 6 € since the 2026-08-13 repricing (issue #63), not 15.
        basic = UsageProfile(agent_queries=0, ocr_documents=20, map_loads=200, storage_gb=1)
        parts = cost_breakdown(basic)
        ai = (parts["asistente"] + parts["ocr"]) / NANO
        assert payment_fee_eur(6.0) > ai * 2

    def test_a_plan_that_cannot_pay_for_itself_says_so(self):
        """Infinity, not a large number: a plan whose usage costs more than it
        charges never breaks even, and rendering that as "9999 clientes" would
        read like a hard target instead of a broken price."""
        from aerset_domain.costs import UsageProfile, break_even_tenants

        # Map loads no longer ruin anybody (issue #212): what sinks this profile
        # is the hundred thousand queries, and on purpose — a profile that
        # depended on a withdrawn tariff would prove the infinity by accident.
        ruinous = UsageProfile(agent_queries=100_000)
        assert break_even_tenants(6.0, ruinous) == float("inf")

    def test_infrastructure_is_declared_proportional(self):
        """It starts on borrowed infrastructure billed as a share of consumption,
        so it GROWS with tenants instead of being amortised across them.

        That inverts the usual SaaS assumption — a fixed block gets cheaper per
        customer, this does not — and `break_even_tenants` holds it constant, so
        the flag is what tells a reader the answer only holds at today's scale."""
        from aerset_domain.costs import (
            INFRASTRUCTURE_IS_PROPORTIONAL,
            INFRASTRUCTURE_NOTE,
        )

        assert INFRASTRUCTURE_IS_PROPORTIONAL is True
        assert "PROPORCIONAL" in INFRASTRUCTURE_NOTE


class TestTheMapsFreeTier:
    """**There is no free tier any more, because there is no tariff** (issue #212).

    Google gave 10.000 loads a month per ACCOUNT, and this whole class existed
    because of how delicate that nuance was: modelling the maps as billed from
    the first load overstated the initial cost by an order of magnitude and
    pointed at optimising the wrong thing; attributing the tier to one tenant
    flattered the first customer and hid that the twentieth pays for every load.

    Since 2026-08-13 the maps are served by MapLibre + OpenFreeMap + PNOA, which
    do not charge per load. The class stays —with what used to be asserted
    written above— because what has to be prevented is the tariff coming back
    through the back door: it would again be the product's largest variable
    cost, with no cap on any plan.
    """

    def test_the_tariff_is_withdrawn_and_carries_its_reason(self):
        from aerset_domain.costs import METERED_PRICES, TARIFAS_RETIRADAS

        assert "maps_load" not in METERED_PRICES
        assert "#212" in TARIFAS_RETIRADAS["maps_load"]
        # The reason says which tariff it was: without that, in a year nobody
        # can read «mapas 72%» and know when it stopped being true.
        assert "0,0064" in TARIFAS_RETIRADAS["maps_load"]

    def test_the_loads_are_counted_and_cost_nothing(self):
        """The volume is still data; what disappeared is the price.

        A hundred thousand loads and zero euros: that is what separates «it is
        not priced» from «it is not measured», and those two have been confused
        before in this repository.
        """
        from aerset_domain.costs import UsageProfile, cost_breakdown, variable_cost_nanoeuros

        perfil = UsageProfile(map_loads=100_000)
        assert perfil.map_loads == 100_000
        assert "mapas" not in cost_breakdown(perfil)
        assert variable_cost_nanoeuros(perfil) == 0

    def test_the_gap_in_the_row_still_has_a_written_reason(self):
        """`map_load` was in `NO_COST_ON_THE_ROW` before and still is — but for
        a different reason, and that difference matters: before, the zero was an
        impossible apportionment (a per-account tier) and now it is a real
        tariff. An expected `NULL` is not the same as a gap, and `/analitica`
        paints them differently."""
        from aerset_domain.costs import no_cost_reason

        reason = no_cost_reason("map_load")
        assert reason and "#212" in reason


class TestStripeHasTwoFeesNotOne:
    """Verified against Stripe's own page. The Billing fee was missing entirely
    until then, and it understated the charge by up to 40%."""

    def test_billing_volume_is_charged_on_top_of_the_card(self):
        from aerset_domain.costs import STRIPE_BILLING_PERCENT, payment_fee_eur

        assert STRIPE_BILLING_PERCENT == 0.007
        card_only = 39.0 * 0.015 + 0.25
        assert payment_fee_eur(39.0) > card_only

    def test_a_premium_card_costs_more(self):
        """Business and rewards cards are premium, and a B2B product sees them."""
        from aerset_domain.costs import payment_fee_eur

        assert payment_fee_eur(39.0, premium_card=True) > payment_fee_eur(39.0)

    def test_the_fee_no_longer_beats_the_ai_on_a_pro_that_fills_its_ocr_quota(self):
        """**This claim fell over on 2026-08-11 and deserves to stay written.**

        «La comisión de Stripe es mayor que la IA en todos los planes» was true
        only because the OCR was priced with the assistant's model. With its real
        model, an Estudio that uses up its 200 readings spends 1,89 € of AI
        against 0,89 € of fee over the 29 € of the repricing (#63): **the AI is
        the bigger of the two lines**.

        It stayed true on Piloto (20 readings, 6 €) **until 2026-09-18**, when
        the assistant moved to `gemini-3.6-flash` on every plan: fifty turns at
        0,040 € are 2,03 € of AI against 0,38 € of card fee. The sentence «la
        comisión es mayor que la IA» is now false on EVERY paid plan, and the two
        are still asserted separately so the next model change says WHICH plan
        turned.
        """
        from aerset_domain.costs import NANO, UsageProfile, cost_breakdown, payment_fee_eur

        pro = UsageProfile(agent_queries=100, ocr_documents=200)
        assert sum(cost_breakdown(pro).values()) / NANO > payment_fee_eur(29.0)

        basic = UsageProfile(agent_queries=50, ocr_documents=20)
        assert sum(cost_breakdown(basic).values()) / NANO > payment_fee_eur(6.0)

    def test_ocr_is_priced_with_the_ocr_model_and_not_the_assistants(self):
        """The concrete failure: `cost_breakdown` shared a single `model` for
        both calls, so the OCR came out at 0,30/2,50 $/M when its own is
        1,50/7,50. Four times less, on the line that sizes every plan's OCR
        quota."""
        from aerset_domain.costs import UsageProfile, cost_breakdown

        # Since 2026-09-18 the two defaults COINCIDE (`gemini-3.6-flash` serves
        # both), so «priced with its own model» can no longer be shown by
        # comparing the defaults. What is shown instead is the mechanism: the
        # OCR line follows `ocr_model` and nothing else, so handing it the Lite
        # prices it at a quarter — the exact shape of the 2026-08-11 bug.
        perfil = UsageProfile(ocr_documents=200)
        caro = cost_breakdown(perfil)["ocr"]
        barato = cost_breakdown(perfil, ocr_model="gemini-3.5-flash-lite")["ocr"]
        assert caro > barato * 3


class TestUnverifiedPricesAreDeclared:
    """A price nobody could check must say so. The GCS figure is the smallest
    line in the model, which is exactly why it is the one that would stay
    unchecked forever if it were not named."""

    def test_an_unverified_price_names_something_real(self):
        """The list was empty and filled up again in the 2026-08-11 review:
        three prices nobody can check against an invoice today. What is asserted
        is not that it is empty —that turned the list into a box to tick— but
        that every name inside EXISTS, so a price cannot be silenced by putting
        in a made-up identifier."""
        from aerset_domain.costs import METERED_PRICES, MODEL_PRICES, PRICES_UNVERIFIED

        conocidos = set(METERED_PRICES) | set(MODEL_PRICES)
        assert set(PRICES_UNVERIFIED) <= conocidos, "an unverified price that does not exist"

    def test_storage_is_priced_in_euros_from_a_dollar_source(self):
        """Two errors came out of verifying this one: it was being treated as
        euros when Google quotes dollars, and the unit is a GiB, not a GB.

        And a third on 2026-10-02 (ADR-060): it was Belgium's $0.020 while the
        clients' buckets are in MADRID ($0.023, SKU 5596-85FF-7F53, read from the
        billing catalogue that day) — 15% short. It is VERIFIED now, so it is no
        longer in `PRICES_UNVERIFIED`."""
        from aerset_domain.costs import METERED_PRICES, PRICES_UNVERIFIED, USD_TO_EUR

        storage = METERED_PRICES["storage_gb_month"]
        assert abs(storage.eur_per_unit - 0.023 * USD_TO_EUR) < 1e-9
        assert "GiB" in storage.unit
        assert "5596-85FF-7F53" in storage.source
        assert "storage_gb_month" not in PRICES_UNVERIFIED

    def test_the_egress_that_bounds_the_media_library_is_priced(self):
        """What a download of an original costs (ADR-060): $0.12 per GiB, SKU
        22EB-AAE8-FBCD — the reason the library carries a download cap."""
        from aerset_domain.costs import METERED_PRICES, USD_TO_EUR

        egress = METERED_PRICES["storage_egress_gib"]
        assert abs(egress.eur_per_unit - 0.12 * USD_TO_EUR) < 1e-9
        assert "22EB-AAE8-FBCD" in egress.source


class TestMapLoadCounting:
    """Counted, never capped.

    No plan restricts maps and none should: the map is how an operator sees
    whether their point falls inside a UAS zone, so metering it would be
    metering the safety feature. The count used to exist to see Google's
    10.000/month cliff coming; **since 2026-08-13 there is no cliff** (issue
    #212) and it is still counted because OpenFreeMap and the PNOA are free out
    of courtesy and not by contract — the same argument with which #191 started
    counting Open-Meteo before it cost a cent.
    """

    def test_map_load_is_not_a_gated_capability(self):
        from aerset_domain.entitlements import PLAN_LIMITS
        from aerset_domain.enums import Plan

        # No plan — not even FREE — has a map allowance to run out of.
        for plan in Plan:
            limits = PLAN_LIMITS[plan]
            assert not any("map" in field for field in vars(limits))

    def test_no_free_tier_threshold_is_left(self):
        """**Three symbols died with the tariff, and they are checked not to return.**

        `MAP_LOADS_FREE_PER_MONTH`, `MAP_LOADS_WARN_AT` and
        `platform_map_loads_this_month` lived in `aerset_api.tenancy` to watch
        Google's free tier. Withdrawing them measured two things worth not
        losing: **none of them had a single caller in the API** —the real watch
        is in the worker— and the query read `usage_events` without turning
        `app.platform` on, so under that table's `FORCE` RLS it would have
        answered zero rows and no error since migration 0052.

        Writing a threshold here again with no tariff behind it would be making
        a number up: neither of today's two providers publishes a limit.
        """
        import aerset_api.tenancy as tenancy

        for dead_one in (
            "MAP_LOADS_FREE_PER_MONTH",
            "MAP_LOADS_WARN_AT",
            "platform_map_loads_this_month",
        ):
            assert not hasattr(tenancy, dead_one), (
                f"«{dead_one}» is back: if there is a map fee again, redo the margin "
                "of the four plans before setting the threshold"
            )
        # What DOES stay: the `kind`. The load is counted, it is the price that
        # is gone.
        assert tenancy.MAP_LOAD == "map_load"


class TestEveryPaidPathRecordsWhatItSpent:
    """Three paths call a priced model: the chat, the briefing and OCR. A path
    that spends without recording is a hole in the margin nobody can see, and it
    is invisible precisely because everything still works."""

    def test_ocr_carries_its_usage_back_to_the_caller(self):
        from aerset_api.documents.extract import Extraction

        # The default is empty, and empty means UNKNOWN, not free: a SKIPPED or
        # FAILED extraction has no metadata and must not be priced at zero.
        assert Extraction(status="SKIPPED").usage.total == 0
        assert Extraction(status="SKIPPED").model == ""

    def test_the_stub_generator_declares_zero_rather_than_nothing(self):
        """The stub calls no model, so it really is free — said explicitly so a
        caller does not have to guess whether the attribute is missing."""
        from aerset_api.agent.generation import StubGenerator

        assert StubGenerator().last_usage.total == 0

    def test_ocr_and_agent_are_separate_kinds(self):
        """They are priced together but read apart: OCR is the larger share once
        maps are inside their free tier, and one bucket would hide that."""
        from aerset_api.tenancy import AGENT_QUERY, DOCUMENT_OCR

        assert AGENT_QUERY != DOCUMENT_OCR


class TestProductionNeverRunsOnAnAlias:
    """The failure this class exists for cost 26x and produced no error.

    `gemini-flash-latest` resolved to 2.5 Flash when the price table was written
    and to 3.6 Flash by 2026-08-01: 5x the input price, 3x the output price,
    arriving with no deploy, no exception and no log line. Every margin figure in
    between was wrong and every dashboard looked healthy.

    A pin can also break — a retired model 404s, which `gemini-2.5-flash` now
    does — but that failure is loud and gets fixed the same afternoon.
    """

    def test_the_shipped_defaults_are_pinned(self):
        for name in (DEFAULT_MODEL, DEFAULT_OCR_MODEL):
            assert not name.endswith("-latest"), f"{name} is a moving target, not a version"

    def test_the_defaults_have_a_real_price(self):
        # Falling through to FALLBACK_PRICE would still compute a number, just a
        # made-up one — the exact shape of wrongness this module prevents.
        for name in (DEFAULT_MODEL, DEFAULT_OCR_MODEL):
            assert price_for(name) is not FALLBACK_PRICE, f"{name} is not in MODEL_PRICES"

    def test_ocr_does_not_inherit_the_assistant_model(self):
        """Separate on purpose: a misread expiry date replaces "I don't know"
        with a confident lie, and the renewal warning fires on the wrong day.

        Since 2026-09-18 the two VALUES coincide, so what is asserted is the
        DECLARATION: `DEFAULT_OCR_MODEL` is its own literal in `costs.py` and
        never `= DEFAULT_MODEL` — the same textual check
        `test_money_authority.py` made that morning."""
        import inspect

        from aerset_domain import costs

        source = inspect.getsource(costs)
        assert "DEFAULT_OCR_MODEL = DEFAULT_MODEL" not in source
        assert 'DEFAULT_OCR_MODEL = "' in source
        assert DEFAULT_OCR_MODEL and DEFAULT_MODEL

    def test_aliases_are_priced_at_what_they_resolve_to(self):
        """They stay in the table so a stray one is priced honestly. Pricing an
        alias at last year's rate is how the 26x stayed invisible."""
        for alias, pinned in (
            ("gemini-flash-latest", "gemini-3.6-flash"),
            ("gemini-flash-lite-latest", "gemini-3.5-flash-lite"),
        ):
            a, p = price_for(alias), price_for(pinned)
            # The rates, not the whole record: the alias entry also carries a
            # note telling you not to use it, which the pinned one has no reason
            # to repeat.
            assert (a.input_per_million_usd, a.output_per_million_usd) == (
                p.input_per_million_usd,
                p.output_per_million_usd,
            ), f"{alias} resolves to {pinned} but is priced differently"


class TestAResponseNamesItsSnapshot:
    """Measured 2026-09-19 (#272): OpenAI answers `gpt-5.4-mini-2026-03-17` to a
    request for `gpt-5.4-mini`. Priced by that name, a row would land on the
    dearest Gemini tariff with no error anywhere."""

    def test_the_snapshot_is_priced_as_its_base(self):
        from aerset_domain.costs import dated_snapshot_base

        assert dated_snapshot_base("gpt-5.4-mini-2026-03-17") == "gpt-5.4-mini"
        assert price_for("gpt-5.4-mini-2026-03-17") == MODEL_PRICES["gpt-5.4-mini"]
        assert price_for("gpt-5.4-mini-2026-03-17") != FALLBACK_PRICE

    def test_the_fold_is_narrow(self):
        """One trailing date, and only onto a priced base: an unknown name is
        still priced at the fallback, which is the direction that protects a
        margin — and a priced name is never touched."""
        from aerset_domain.costs import dated_snapshot_base

        assert price_for("gpt-desconocido-2026-03-17") == FALLBACK_PRICE
        assert dated_snapshot_base("gpt-5.4-mini") == "gpt-5.4-mini"
        for model in MODEL_PRICES:
            assert dated_snapshot_base(model) == model


def test_a_vertex_turn_costs_what_the_invoice_says() -> None:
    """The #610 turn: 0,0194 € on Vertex's invoice (EU regional, euros one for
    one with the list, cached input at 10 %). The table must land within a cent
    of a hundredth of that, and never below it."""
    from aerset_domain.costs import TokenUsage, cost_nanoeuros

    usage = TokenUsage(
        input_tokens=15_524, output_tokens=46, reasoning_tokens=135, cached_tokens=3_817
    )
    billed = (11_707 * 1.4847 + 3_817 * 0.1484 + 181 * 7.419) / 1e6
    got = cost_nanoeuros("gemini-3.8-flash", usage) / 1e9
    assert billed <= got <= billed * 1.02


def test_cached_tokens_never_exceed_the_input() -> None:
    from aerset_domain.costs import TokenUsage, cost_nanoeuros

    odd = TokenUsage(input_tokens=10, cached_tokens=50)
    assert cost_nanoeuros("gemini-3.8-flash", odd) > 0
