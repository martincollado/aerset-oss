# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the platform COSTS every month, per tenant and in total.

**This report measures cost, not revenue, and that is a decision, not a
shortcoming** (issue #143). Until 2026-08-11 it published both things: the
measured cost and a «revenue» that came out of the price catalogue in
`entitlements.py` multiplied by the state of the local `subscription_status`
column. That is, the LIST PRICE times what a table of ours believed. Measured in
production that day: the only paying customer is an
EXPERT with a perpetual 100% courtesy, Stripe charges them **0 €** and this
report printed «Ingresos 99,00 €» and «RESULTADO 56,51 €» — daily, in the log
and on 8002's panel, with no `livemode`, no warning and nothing saying the
number came out of a catalogue.

## Why the gap and not the number

**The authority over money is Stripe** — the whole rule is in the header of
`apps/backoffice-api/src/aerset_backoffice/billing.py`. This process does not
talk to Stripe: it has neither the package installed nor the credential, and
that is not an oversight a `pip install` fixes. The three ways out were
considered:

1. **Put `stripe` in the worker.** One more dependency and one more key in a
   service that touches no money today, to duplicate a calculation the back
   office already does right (`backoffice/tenants.py` joins on
   `stripe_subscription_id` and takes the NET with the discount applied). Two
   implementations of the same euro are two places to get it wrong; that already
   makes four.
2. **Have the panel expose it and the worker consume it.** A single source, yes,
   but it ties a scheduler to the back office's availability in order to print
   one log line, and a network failure would become an absent revenue that has
   to be told apart from a zero revenue.
3. **Do not publish revenue.** The worker measures consumption; that is what it
   knows. A number that cannot be supported is worse than a gap, because the gap
   is visible.

Number 3 was chosen. The revenue already exists, correctly calculated and with
its `livemode`, in the back office's business panel (`/negocio` and `/tenants`),
and this report sends you there instead of inventing it. If it is ever needed
here, it comes in by way 1 or way 2 — never out of the price catalogue, which is
what the plan costs and not what anybody is charged.

**And the name of that catalogue does not appear in this file nor in the prose,
deliberately.** The detector that stops there being a fourth time
(`test_money_authority.py`) looks for its literal across the whole tree, and it
does not know —nor should it— how to tell a comment from a calculation. A list
that accuses falsely is a list somebody ends up silencing.

**The file is still called `margin.py` and the job `margin_report` on
purpose**: `job_runs` carries months of history under that identifier, and the
panel would show a new job with no past next to another that stopped existing.
What was renamed is what gets PUBLISHED, which is where the lie was.

## Why this lives in the worker and not in the API

It reads across tenants, and `CLAUDE.md` is explicit: no `tenant_id` exemptions
«just for an admin screen»; support tooling goes through the owner role and out
of band. The API runs as `aerset_app` under RLS precisely so that a
cross-tenant read is impossible there. The worker already connects as the owner
and its panel is already behind a password: it is exactly that tooling.

## What it deliberately does NOT do

**It never reaches the tenant.** An operator is not shown what it costs: it is
our cost, not their invoice.

## The honest gaps

`INFRASTRUCTURE_EUR_MONTH` is 40 €/month and is **proportional, not fixed** —
borrowed infrastructure billed as part of consumption, so it grows with the
tenants instead of being split between them.

The map loads are counted and are worth zero, and **since 2026-08-13 they are
worth zero by TARIFF** (issue #212): the maps are served by MapLibre +
OpenFreeMap + PNOA and none of them charges per load. Until that day they were
worth zero up to the 10.000/month Google gave away, and since that tier was per
ACCOUNT it could not be charged to any tenant — the excess was reported at
platform level, which was the only place where the question had an answer. Now
no excess is possible and the volume is still reported the same way: counting is
not billing.

And the one that hurts most: **the free plan's cost can no longer be calculated
here.** See `NO_REVENUE_REASON` and `PlatformCost.free_tier_cost_eur`.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from textwrap import wrap

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.costs import (
    INFRASTRUCTURE_EUR_MONTH,
    NANO,
    format_eur,
)

#: **There is no free tier left to exhaust** (issue #212, 2026-08-13). This was
#: 10.000, Google Maps' monthly gift per ACCOUNT; the maps are now served by
#: MapLibre + OpenFreeMap + PNOA and none of them charges per load. The name is
#: kept worth `None` so the report's line can say «sin tarifa» instead of
#: printing «de 10.000 gratis», which would be a promise from a provider that no
#: longer serves us anything. See `aerset_domain.costs.TARIFAS_RETIRADAS`.
MAPS_FREE_PER_MONTH: int | None = None

#: Why this report has no revenue and nothing derived from it. It travels in the
#: log and in the report's text, so the gap has an address: whoever reads it
#: knows where the number IS instead of deducing that it does not exist.
NO_REVENUE_REASON = (
    "el worker no consulta Stripe, que es la autoridad sobre el dinero; "
    "el ingreso está en el panel de negocio del back office"
)


@dataclass(frozen=True)
class TenantCost:
    """What a tenant CONSUMED this month. Not one figure of money charged.

    There is no `revenue_eur` and no `payment_fee_eur`, and it is not an
    oversight: Stripe's fee is a percentage of the amount charged, so computing
    it from the local rate card would be the same mistake one layer below — it
    used to come out at 2,43 € of fee on a charge of 0 €.
    """

    tenant_id: str
    name: str
    #: The plan OUR table says. It is shown because it is what the product
    #: applies the caps against, and for that very reason it is called «local»:
    #: it does not say how much this tenant pays nor whether it pays anything at
    #: all. An EXPERT with a 100% courtesy shows up as EXPERT and is charged
    #: zero.
    local_plan: str
    #: Cost actually measured this month, in nanoeuros. Only what was recorded,
    #: never an estimate: a tenant who used nothing comes out at zero and not
    #: with a model it has not consumed.
    variable_nanoeuros: int
    agent_calls: int
    ocr_calls: int
    map_loads: int

    @property
    def variable_eur(self) -> float:
        return self.variable_nanoeuros / NANO


@dataclass(frozen=True)
class PlatformCost:
    month: str
    tenants: list[TenantCost]
    #: Map loads of ALL tenants. It was the only level where «is the next one
    #: billed?» had an answer, because Google's free tier went per account; since
    #: #212 none of them is billed and the aggregate is kept because the
    #: platform's VOLUME is still what does the sizing.
    total_map_loads: int
    infrastructure_eur: float

    @property
    def variable_nanoeuros(self) -> int:
        """The sum in integers. It is summed in nanoeuros and divided ONCE, at
        the end: it is the same reason `costs.py` does not use cents."""
        return sum(t.variable_nanoeuros for t in self.tenants)

    @property
    def variable_eur(self) -> float:
        """What all the tenants together consumed."""
        return self.variable_nanoeuros / NANO

    @property
    def maps_overage_eur(self) -> float:
        """**Zero since 2026-08-13, and zero by TARIFF, not by volume.**

        It was `max(0, cargas - 10.000) x 0,0064 €`: the excess over Google
        Maps' free tier, which was counted at platform level because the tier is
        per ACCOUNT. With the migration to MapLibre + OpenFreeMap + PNOA (issue
        #212) there is no provider that bills a load, so no excess is possible —
        not even with a million loads.

        It stays as a property, worth 0,0, instead of disappearing from the
        report: the «Exceso de mapas» line has been printed for months and
        removing it just like that would make one think the spend stopped being
        looked at. A zero with its explanation beside it says the opposite. See
        `aerset_domain.costs.TARIFAS_RETIRADAS`.
        """
        return 0.0

    @property
    def total_cost_eur(self) -> float:
        """Everything the month costs: consumption + map excess + infrastructure.

        It is a COST, and that is why it comes out positive. It is not a result:
        for that the revenue would be needed, and it is not here.

        The maps term stays written even though today it is always zero: it is
        what makes the sum read the same way as the table above.
        """
        return self.variable_eur + self.maps_overage_eur + self.infrastructure_eur

    @property
    def free_tier_cost_eur(self) -> None:
        """**It cannot be calculated here, and it returns `None` instead of a zero.**

        It was «what the ones who do not pay cost» — the number that decides how
        much can be given away. To add it up one has to know who pays, and only
        Stripe knows that: the local column said the courtesy customer was
        «paying», so this figure was worth 0,0000 € **precisely because of the
        gift that exists**. The zero was the most reassuring possible answer to
        the question this number exists to make uncomfortable.

        `None` and not an exception because the rest of the report is still
        valid, and `None` and not zero because «I do not know» and «nothing» are
        not the same thing — the same reading as `image_missing: null` or as
        `margin_pct` over a revenue of zero.

        The real number, with the discount applied and marked if it is test
        money, is in the back office's `TenantEconomics.free_tier_cost_eur`.
        """
        return None

    @property
    def tenant_count(self) -> int:
        """How many tenants there are. How many PAY is not answered here: doing
        it by the local column is exactly what counted the courtesy customer
        among the paying ones."""
        return len(self.tenants)


async def platform_cost(factory: async_sessionmaker) -> PlatformCost:
    """This month's cost, per tenant and for the platform."""
    now = datetime.now(tz=UTC)
    month_start = datetime(now.year, now.month, 1, tzinfo=UTC)

    async with factory() as session:
        rows = (
            (
                await session.execute(
                    text(
                        # Through `app_platform_*` and not through the tables.
                        # Connecting as the owner is NOT enough:
                        # `tenant_settings` and `usage_events` carry FORCE RLS,
                        # which applies to the owner too, so with no tenant
                        # context this query returned ZERO ROWS with no error —
                        # a perfectly formatted margin of the month with 0 € of
                        # revenue. Migration 0052.
                        #
                        # `subscription_status` is NO longer read: it was the
                        # local half of the invented revenue (issue #143). It
                        # was taken out of the query and not only out of the
                        # formula, so that using it again is a visible change in
                        # the SQL.
                        """
                        SELECT s.tenant_id, o.name, s.plan,
                               coalesce(SUM(u.cost), 0)::bigint AS cost,
                               coalesce(
                                   SUM(u.calls) FILTER (WHERE u.kind = 'agent_query'), 0
                               )::bigint AS agent,
                               coalesce(
                                   SUM(u.calls) FILTER (WHERE u.kind = 'document_ocr'), 0
                               )::bigint AS ocr,
                               coalesce(
                                   SUM(u.calls) FILTER (WHERE u.kind = 'map_load'), 0
                               )::bigint AS maps
                        FROM app_platform_tenant_settings() s
                        JOIN organization o ON o.id = s.tenant_id
                        -- LEFT so a tenant who used nothing still appears: a
                        -- paying customer with no usage is the most profitable
                        -- row on the page and the easiest one to lose.
                        LEFT JOIN app_platform_usage(:since) u ON u.tenant_id = s.tenant_id
                        GROUP BY s.tenant_id, o.name, s.plan
                        ORDER BY o.name
                        """
                    ),
                    {"since": month_start},
                )
            )
            .mappings()
            .all()
        )

    tenants: list[TenantCost] = []
    for row in rows:
        # The plan is copied exactly as it comes out of the table. It is not
        # validated against `Plan` because here it is no longer used to look up
        # a rate: it is a label that gets shown, and a value the enum does not
        # know is precisely what has to be visible in the report.
        tenants.append(
            TenantCost(
                tenant_id=row["tenant_id"],
                name=row["name"],
                local_plan=row["plan"],
                variable_nanoeuros=int(row["cost"] or 0),
                agent_calls=row["agent"],
                ocr_calls=row["ocr"],
                map_loads=row["maps"],
            )
        )

    return PlatformCost(
        month=now.strftime("%Y-%m"),
        tenants=tenants,
        total_map_loads=sum(t.map_loads for t in tenants),
        infrastructure_eur=INFRASTRUCTURE_EUR_MONTH,
    )


def render_text(cost: PlatformCost) -> str:
    """The report in plain text, for a log line or a terminal.

    Plain text because it works where an operator really looks when something
    goes wrong — `docker compose logs`, the panel's viewer, a terminal over SSH
    —, and none of those paints a chart.

    **The header says what the report measures before showing a single number.**
    It is not courtesy: the previous version printed «Ingresos 99,00 €» with
    nothing saying where that euro came from, and whoever read it had no way of
    knowing it was not what Stripe charges.
    """

    def eur(amount: float) -> str:
        """One single format in the whole report, `costs.py`'s: decimal comma and
        four decimals below the cent, because «0,00 €» is precisely the failure
        that module exists to prevent."""
        return format_eur(round(amount * NANO))

    tenants = "1 tenant" if cost.tenant_count == 1 else f"{cost.tenant_count} tenants"
    lines = [
        f"COSTE {cost.month}",
        "",
        # The warning goes at the TOP and not in a footer. A report is read from
        # the top down and gets cut off at the bottom (on the panel, in a
        # `head`, in a screenshot).
        "  Este informe mide COSTE, no ingreso:",
        *(f"  {line}" for line in wrap(NO_REVENUE_REASON + ".", width=72)),
        "",
        f"{'Tenant':22} {'Plan local':10} {'Consumo':>10} {'Asist.':>7} {'OCR':>5} {'Mapas':>7}",
    ]
    for t in cost.tenants:
        lines.append(
            f"{t.name[:22]:22} {t.local_plan:10} {format_eur(t.variable_nanoeuros):>10} "
            f"{t.agent_calls:>7} {t.ocr_calls:>5} {t.map_loads:>7}"
        )
    lines += [
        "",
        f"  Consumo medido          {format_eur(cost.variable_nanoeuros):>10}  ({tenants})",
        f"  Cargas de mapa          {cost.total_map_loads:>9}  (sin tarifa desde 2026-08-13)",
        f"  Exceso de mapas         {eur(cost.maps_overage_eur):>10}"
        "  (OpenFreeMap + PNOA no cobran por carga)",
        # «proporcional» and not «provisional»: the figure is real, but it grows
        # with the tenants instead of being split between them.
        f"  Infraestructura         {eur(cost.infrastructure_eur):>10}"
        "  (proporcional, crece con los tenants)",
        f"  COSTE TOTAL             {eur(cost.total_cost_eur):>10}",
        "",
        # The gap, written down. A zero here is the most reassuring possible
        # answer to the question this number exists to make uncomfortable, and it
        # was exactly what came out: the courtesy customer counted as «pagando».
        "  Coste del plan gratis      no calculable aquí: hace falta saber quién paga",
        "                             de verdad, y eso solo lo sabe Stripe (issue #143)",
        "  Ingreso, margen y resultado: panel de negocio del back office (/negocio),",
        "                             que lee Stripe y marca si el dinero es real",
    ]
    return "\n".join(lines)
