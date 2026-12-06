# SPDX-License-Identifier: AGPL-3.0-or-later
"""Log daily what the platform costs this month.

Neither a chart nor an endpoint: one log line. It comes out where an operator
already looks when something goes wrong —`docker compose logs`, the worker
dashboard's viewer, the log stream— and it does not need a page to be open for
the number to exist.

Daily and not once a month because a cost you only see on the 1st is a cost you
learn about too late to do anything about. What is interesting is a free tenant
that starts costing real money, or the map loads accelerating towards the free
tier, and both are visible days before they matter.

**No revenue is published here any more** (issue #143). What came out as
`revenue_eur`, `contribution_eur` and `profit_eur` was the local rate card times
the state of a column of ours: 99 € a day from a customer Stripe charges 0 € to,
with no `livemode` and no warning. The whole why is in `margin.py`'s header. The
rule that remains: **if the number does not come from Stripe, it is not called
«revenue»**.

The file and the job id are still `margin_report` on purpose: `job_runs` has
months of history under that name and the dashboard would show a new job with no
past beside one that stopped existing.
"""

import structlog
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_worker.margin import NO_REVENUE_REASON, platform_cost, render_text

log = structlog.get_logger(__name__)


async def report_cost(factory: async_sessionmaker) -> None:
    cost = await platform_cost(factory)
    log.info(
        "coste_plataforma",
        month=cost.month,
        variable_eur=round(cost.variable_eur, 4),
        maps_overage_eur=round(cost.maps_overage_eur, 2),
        total_cost_eur=round(cost.total_cost_eur, 2),
        tenants=cost.tenant_count,
        map_loads=cost.total_map_loads,
        # `None`, not absent and not zero. Absent reads as «an old worker that
        # did not emit it yet»; zero reads as «the free plan costs nothing»,
        # which is literally what it said while it was wrong. `None` with its
        # reason beside it is the only thing that reads as a gap.
        free_tier_cost_eur=cost.free_tier_cost_eur,
        sin_ingreso=NO_REVENUE_REASON,
        # Said in every line: infrastructure grows with the tenants instead of
        # being split among them, so the total cost is a snapshot of today's
        # scale. A number in a log outlives the comment that qualified it.
        infrastructure="proporcional",
    )
    # The whole table at debug level: useful when the summary looks odd, noise
    # when it does not.
    log.debug("coste_plataforma_detalle", table=render_text(cost))
