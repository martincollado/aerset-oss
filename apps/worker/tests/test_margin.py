# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker's cost report: what it measures and, above all, what it does NOT
publish.

Every test here pins one way in which the report could flatter reality. A panel
that exaggerates is worse than none: it turns a problem that could still be
fixed into a surprise that no longer can.

**Half of this file exists because of issue #143.** The report published
«Ingresos 99,00 €» for a customer with a 100% courtesy whom Stripe charges zero,
and on the rebound gave «Coste del plan gratis 0,0000 €» precisely because of the
gift that exists. The expensive check —that no module mixes `PLAN_PRICING` with
the local statuses— lives one floor up, in
`packages/shared-domain/tests/test_money_authority.py`, which is the only place
with the whole tree in front of it. What is pinned here is what that test cannot
see: what comes out printed.
"""

from pathlib import Path

from aerset_worker.margin import (
    NO_REVENUE_REASON,
    PlatformCost,
    TenantCost,
    render_text,
)

NANO = 1_000_000_000

SOURCE = Path(__file__).resolve().parents[1] / "src/aerset_worker/margin.py"


def tenant(**kw) -> TenantCost:
    base = dict(
        tenant_id="t",
        name="Tenant",
        local_plan="PRO",
        variable_nanoeuros=0,
        agent_calls=0,
        ocr_calls=0,
        map_loads=0,
    )
    return TenantCost(**{**base, **kw})


def platform(**kw) -> PlatformCost:
    base = dict(month="2026-08", tenants=[tenant()], total_map_loads=0, infrastructure_eur=40.0)
    return PlatformCost(**{**base, **kw})


class TestTheReportDoesNotPublishRevenueItCannotVerify:
    """The authority over money is Stripe and this process does not consult it."""

    def test_no_tenant_carries_a_figure_of_money_charged(self):
        """`revenue_eur` and `payment_fee_eur` do not come back, not even «just
        to look at them».

        The fee is a percentage of the amount charged: calculating it from the
        local price is the same error one layer down — it gave 2,43 € of fee on
        a charge of 0 €.
        """
        fields = set(TenantCost.__dataclass_fields__) | {
            n for n in dir(TenantCost) if not n.startswith("_")
        }
        assert not {c for c in fields if "revenue" in c or "fee" in c or "margin" in c}

    def test_the_platform_publishes_neither_profit_nor_contribution(self):
        """Both were calculated by subtracting costs from an invented revenue."""
        exposed = {n for n in dir(PlatformCost) if not n.startswith("_")}
        assert not {n for n in exposed if n in {"revenue_eur", "profit_eur", "contribution_eur"}}

    def test_the_module_does_not_touch_the_price_catalogue(self):
        """The signal of the failure, pinned where it lives: the local price does
        not come in here.

        `test_money_authority.py` checks it over the whole tree; this falls
        earlier, in the worker's suite, which is the one whoever is touching this
        file runs.
        """
        source = SOURCE.read_text(encoding="utf-8")
        # Not even in the prose: the whole-tree detector looks for the literal
        # and does not tell a comment from a calculation, so leaving it written
        # in the header would turn it into a false accusation the day somebody
        # adds an `"ACTIVE"` to this file for any other reason.
        assert "PLAN_PRICING" not in source
        # `s.subscription_status` with the table prefix: the SQL comment names
        # the column on purpose to say it is no longer read, and a check that
        # broke on that would be one that gets deleted.
        assert "s.subscription_status" not in source, (
            "the local status is back in the query: it was the other half of the invented revenue"
        )

    def test_the_text_says_what_it_measures_before_the_first_number(self):
        """A number with no label is what it took four times to believe."""
        text = render_text(platform())
        header = text.split("Tenant")[0]
        assert "COSTE" in header and "no ingreso" in header
        # The reason is broken across several lines to fit a terminal, so it is
        # compared with the whitespace normalised: what is pinned is that it is
        # there whole, not how it ended up wrapped.
        assert NO_REVENUE_REASON in " ".join(text.split())
        # And none of the words that used to head a lie shows up.
        assert "Ingresos" not in text
        assert "RESULTADO" not in text


class TestTheFreePlanCostIsAGapAndNotAZero:
    def test_it_returns_none_and_not_zero(self):
        """Zero is the reassuring answer to the uncomfortable question, and it was
        the one being given: the courtesy customer counted as «paying»."""
        assert platform().free_tier_cost_eur is None

    def test_the_report_explains_why_it_is_missing_instead_of_omitting_it(self):
        text = render_text(platform())
        assert "Coste del plan gratis" in text
        assert "no calculable" in text
        # And it sends you to where the number IS, with Stripe behind it.
        assert "/negocio" in text

    def test_nobody_counts_tenants_as_paying(self):
        """Who really pays is not answered with the local column."""
        exposed = {n for n in dir(PlatformCost) if not n.startswith("_")}
        assert "paying_tenants" not in exposed
        assert platform(tenants=[tenant(), tenant(name="Otro")]).tenant_count == 2


class TestWhatItDoesKnowHowToMeasure:
    def test_consumption_is_the_sum_of_what_was_recorded(self):
        """Only what was measured: a tenant that used nothing comes out at zero,
        not modelled."""
        p = platform(
            tenants=[
                tenant(variable_nanoeuros=int(0.30 * NANO)),
                tenant(name="Gratis", local_plan="FREE", variable_nanoeuros=int(0.20 * NANO)),
                tenant(name="Sin uso"),
            ]
        )
        assert round(p.variable_eur, 2) == 0.50

    def test_the_local_plan_is_shown_as_is_and_not_translated_into_money(self):
        """A courtesy EXPERT is an EXPERT that pays zero: the label is
        legitimate, the price that was hung behind it was not."""
        text = render_text(platform(tenants=[tenant(local_plan="EXPERT")]))
        assert "EXPERT" in text
        assert "99" not in text


class TestMapsNoLongerCostAnything:
    """**The map overage is zero by TARIFF since 2026-08-13** (issue #212).

    The opposite used to be asserted here and it was correct: past the 10.000
    loads Google gave away PER ACCOUNT, the overage was a platform cost —of
    nobody in particular, because splitting it would have charged the same free
    tier several times over—. With MapLibre + OpenFreeMap + PNOA there is no
    provider that bills a load, so there is no possible overage **at any
    volume**, and that is what is pinned: a million loads still cost zero.
    """

    def test_no_volume_produces_an_overage(self):
        assert platform(total_map_loads=500).maps_overage_eur == 0.0
        assert platform(total_map_loads=1_000_000).maps_overage_eur == 0.0

    def test_the_total_cost_no_longer_grows_with_the_loads(self):
        p = platform(
            tenants=[tenant(), tenant(name="Otro")],
            total_map_loads=1_000_000,
        )
        assert p.total_cost_eur == p.variable_eur + p.infrastructure_eur

    def test_the_report_says_it_is_not_priced_instead_of_keeping_quiet(self):
        """The line stays printed at zero: it was the largest unattributed item,
        and removing it without a trace would make the following month read as if
        the product had slimmed down."""
        text = render_text(platform(total_map_loads=12_345))
        assert "12345" in text.replace(".", "").replace(" ", "")
        assert "sin tarifa" in text


class TestTheTotalCostHidesNothing:
    def test_infrastructure_adds_up(self):
        p = platform(infrastructure_eur=120.0)
        assert p.total_cost_eur == p.variable_eur + p.maps_overage_eur + 120.0

    def test_it_is_a_cost_and_that_is_why_it_comes_out_positive(self):
        """It is not a profit with the sign flipped: a profit would need the
        revenue, and the revenue is not in this process."""
        assert platform().total_cost_eur > 0
