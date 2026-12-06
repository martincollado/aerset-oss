# SPDX-License-Identifier: AGPL-3.0-or-later
"""How many maps the platform loads per month. **It no longer watches a budget.**

Until 2026-08-13 this watched Google Maps' free tier: 10.000 loads a month **per
account**, and at ~800 loads per active tenant that cliff arrived around the
thirteenth customer, while the platform grew and nobody was looking at a billing
console. With the migration to MapLibre + OpenFreeMap + PNOA (issue #212) there
is no paying provider, so there is no cliff, no free tier to exhaust and no cost
to project. The retired tariff, with its reason, is in
`aerset_domain.costs.TARIFAS_RETIRADAS`.

## Why the job stays, and why it warns about NOTHING

It stays because the VOLUME is still a datum that is needed, and for the same
reason issue #191 started counting the calls to Open-Meteo before they cost a
cent: **OpenFreeMap is funded by donations and the PNOA is a public service**,
i.e. both are free by a third party's courtesy and not by contract. The day one
of them asks for self-hosting —the exit already written in `costs.py`'s
`osm_tile_load` entry— or the day a tariff appears, the decision is taken with
this series in front of it. A datum that is not started today does not exist
retroactively.

**And it does not warn because there is no measured threshold to warn about.**
Neither provider publishes a limit, so any number would be invented, and a
warning that goes off on a threshold nobody measured is the one that teaches
people to filter the sender. It is exactly the criterion this repository already
applied to the p95 of `/v1/geo/airspace`: first you look, the number comes after.
If a limit ever exists, it comes in here with its source and its date, like any
other figure.

**The id is still `map_budget`** even though there is no budget any more: it is
the key `job_runs` has months of history under, the same argument by which
`margin_report` keeps its name after ceasing to compute a margin.
"""

from datetime import UTC, datetime

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

log = structlog.get_logger(__name__)


async def check_map_budget(factory: async_sessionmaker) -> None:
    now = datetime.now(tz=UTC)
    month_start = datetime(now.year, now.month, 1, tzinfo=UTC)

    async with factory() as session:
        # Platform-wide, across every tenant: what matters is the volume this
        # product puts on a service that does not bill it, and that is nobody's
        # tenant question. It reads a COUNT, never anybody's data.
        #
        # Through `app_platform_usage()` and not through the table:
        # `usage_events` carries FORCE RLS, which binds the owner role the
        # worker connects as too. With no tenant context this counter came out
        # ALWAYS at zero, i.e. the free-tier watcher had been saying everything
        # was fine since day one. Migration 0052.
        used = int(
            (
                await session.execute(
                    text(
                        "SELECT coalesce(sum(calls), 0) FROM app_platform_usage(:since) "
                        "WHERE kind = 'map_load'"
                    ),
                    {"since": month_start},
                )
            ).scalar_one()
        )

    # Projected to the end of the month rather than only counting what has gone
    # so far: 6.000 loads on the 29th and 6.000 on the 8th are two different
    # months, and a bare number does not tell them apart. Kept from the version
    # that did watch a cliff, because the property belongs to the counter and
    # not to the threshold that was put in front of it.
    elapsed = max((now - month_start).total_seconds(), 1)
    days_in_month = 30.44 * 86400
    projected = int(used / elapsed * days_in_month)

    # Always at INFO and with no warning branch: the silence of a counter is
    # indistinguishable from a counter that stopped running.
    log.info(
        "map_budget_ok",
        used=used,
        projected=projected,
        # Said IN THE LINE, not only in the module header: whoever reads this
        # log in six months looking for the cost of the maps has to find here
        # why there is none.
        tariff="none: MapLibre + OpenFreeMap + PNOA desde 2026-08-13 (#212)",
    )
