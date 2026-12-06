# SPDX-License-Identifier: AGPL-3.0-or-later
"""Throw away the rate limiter's windows that no longer decide anything (issue #206).

`rate_limit` (migration 0036, widened by 0080) is one row per BUCKET, not per
request: `geocode:ip:203.0.113.9`, `api:user:<id>`, `meteo:hora:<tenant>`. That
bounds the rate of growth but puts no ceiling on it — every new IP of the
geocoder, every new user and every new tenant leave a row **for ever**, and
nobody sweeps them. Today it is nearly inert (see «What was measured»); a year
of public traffic with one bucket per IP is not.

And an expired row decides nothing: `app_rate_hit`/`app_rate_hit_window` check
`window_start` and, if the window has passed, **reset** the counter to 1 in the
same statement. So deleting a row whose window expired is exactly equivalent to
it not existing: the next request creates it again with the same
`INSERT ... ON CONFLICT`, with the same result. There is no state to lose.

## The number is not written by hand: it comes out of the register

The cutoff is derived from `aerset_domain.rate_limits.LIMITS` — the longest
window in force today — plus a margin. Writing «7 días» flat out here would be a
second copy of a table that already exists, and one of those that drift apart
with no error at all: somebody stretches a window to thirty days in
`rate_limits.py`, this sweep keeps deleting at seven, and the cap stops biting
without anything failing. Derived, that change moves the cutoff on its own.

**The margin is ADDITIVE and not a multiplier.** With today's longest window
(one day) the two give the same thing, and with a window of thirty days a
multiplier of seven would give a cutoff of seven months. The margin exists for
two concrete reasons, neither of them «just in case»: the database's clock and
the process's do not have to agree, and a window that is STRETCHED in the code
leaves behind rows written under the old constant. Six days on top of one day
are a week, which is besides the only unit anybody looks at this with.

## What was measured, on 2026-08-13, BEFORE writing the `DELETE`

And it has to be read because **issue #206 was wrong in both of its premises**,
both of them checked against the local database and against the migrations:

  - **`rate_limit` does NOT carry RLS.** `relrowsecurity = f`,
    `relforcerowsecurity = f`, zero rows in `pg_policies`. 0036 says so in its
    header («no lleva `tenant_id` ni RLS») and `apps/api/.../ratelimit.py`
    repeats it. So here **there is no platform switch to turn on** and this
    sweep cannot fall into the `FORCE` trap this repository has documented eight
    times over — not because it was dodged, but because it is not there. It is
    written down precisely so that the next one along does not add a decorative
    `app_platform_read()` believing it is needed.
  - **`aerset_app` DID have `DELETE`**, even though 0036 only granted
    `SELECT, INSERT, UPDATE`: it came from 0026's `ALTER DEFAULT PRIVILEGES`,
    which ran BEFORE this table existed. That is, «the application role cannot
    delete» was an intention written in a header, not a property of the
    database. **No route uses it** (checked: the only consumers of this table in
    the whole tree are the two functions and this sweep), so the `REVOKE` was
    cheap — but it is a migration and somebody's decision, not a side effect of
    this file.
    **Done on 2026-08-21, migration 0098**, and it does not touch this job: the
    worker connects as the OWNER, which keeps its `DELETE`, and 0098 checks that
    on the way out precisely so a revoke written one word too wide cannot leave
    this sweep taking nothing away with its run closing green.

Volume: **63 rows in local** (the oldest from the day before) and **0 in
production** — the geocoder's rate limiter has never fired. That is, today this
sweep takes zero, and that is the truth and not a fault. Hence the next section.

## A zero cannot mean two things

«I deleted 0 because there was nothing expired» and «I deleted 0 because the
`DELETE` cannot see the rows» look too much alike in a log, and the second is
exactly how a sweep goes months doing nothing with the job closing green. So
**three** numbers are counted and not one, in the same transaction: how many
rows there are, how many are expired and how many it took away. If there were
expired ones and it took zero, that is a failure and it goes out at ERROR — not
a silent zero.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.rate_limits import LIMITS

log = structlog.get_logger()

#: The longest live window in the product, derived from the register. Today it is
#: 86.400 seconds (one day): the geocoder's global cap and the waiting list's.
#: Changing it in `rate_limits.py` moves the cutoff here without touching this.
LONGEST_WINDOW_S: int = max(cutoff.window_s for cutoff in LIMITS.values())

#: What is waited on top of the longest window. See the header: it covers the
#: drift between the database's clock and the process's, and the rows written
#: under a window that was later stretched in the code.
MARGIN_S: int = 6 * 86_400

#: A row with a `window_start` older than this cannot decide anything: the next
#: call would reset it anyway. Today, seven days.
CUTOFF_S: int = LONGEST_WINDOW_S + MARGIN_S


async def sweep_rate_limit(factory: async_sessionmaker) -> dict[str, int]:
    """Delete the expired windows and return the three figures that explain them.

    All in ONE transaction so that the three numbers describe the same state of
    the table: counting them in two transactions lets any request create a row in
    between and produces a report that does not add up with itself.
    """
    async with factory() as session:
        # The cutoff travels as a parameter and not interpolated: it is an
        # integer derived from code, but the habit of putting numbers into the
        # SQL by hand is the one that ends up putting in one that is not.
        before = (
            await session.execute(
                text(
                    "SELECT count(*) AS total, "
                    "count(*) FILTER ("
                    "  WHERE window_start < now() - make_interval(secs => :corte)"
                    ") AS caducadas "
                    "FROM rate_limit"
                ),
                {"corte": CUTOFF_S},
            )
        ).one()

        deleted = (
            await session.execute(
                text(
                    "DELETE FROM rate_limit "
                    "WHERE window_start < now() - make_interval(secs => :corte)"
                ),
                {"corte": CUTOFF_S},
            )
        ).rowcount
        await session.commit()

    result = {
        "total": int(before.total),
        "caducadas": int(before.caducadas),
        "borradas": int(deleted),
    }

    if result["caducadas"] and not result["borradas"]:
        # The only failure shape that matters here: expired rows in front and a
        # `DELETE` that takes zero. Today it cannot happen —this table has no
        # RLS— and that is why it is checked: the day somebody puts a policy on
        # it, this is what says so instead of leaving it green.
        log.error(
            "rate_limit_sweep_sin_efecto",
            note="había ventanas caducadas y el DELETE no se llevó ninguna",
            **result,
            corte_s=CUTOFF_S,
        )
    else:
        log.info(
            "rate_limit_sweep_done",
            **result,
            corte_s=CUTOFF_S,
            ventana_mas_larga_s=LONGEST_WINDOW_S,
        )

    return result
