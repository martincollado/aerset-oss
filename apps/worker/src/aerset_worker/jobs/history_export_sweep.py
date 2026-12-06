# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retention on the history-export queue: the row goes when the archive is gone.

§7.2 of `docs/decisiones/borrado-dossier.md`, worded there as the whole problem:
**the object leaves at seven days and the row stays for ever** — «la única cola del
producto sin plazo, y un plazo que nada ejecuta es una promesa» (#155, #216). This
is what executes it.

The period lives in `aerset_domain.flight_export.HISTORY_EXPORT_ROW_KEPT_DAYS`
with the three measurements that chose it, and it travels from there as a
PARAMETER — the discipline of `contact_sweep`, `job_board_sweep` and the DJI
import's purge: a period baked into SQL stops being changeable, and then changing
it in the domain changes nothing and nobody notices.

## The two states it may take, and the two it may not

`done` and `failed` — `HISTORY_EXPORT_FINISHED`. A `queued` or `running` row is
work still owed to a person, and a retention sweep that took one would be deleting
a promise instead of a leftover. That is why the states are a tuple in the domain
and not a condition written twice here: the count and the `DELETE` have to name the
same rows or the number that denounces stops describing what happened.

## THE TRAP, and this time it needed NO migration

`history_export_jobs` is `FORCE ROW LEVEL SECURITY` and this worker connects as the
OWNER, so the usual trap applies in full — but the way out is not the usual one and
that was measured rather than assumed (2026-09-13, with a role shaped like the
cluster's: `NOSUPERUSER NOBYPASSRLS`, member of the owner, because on a laptop the
connection role is a superuser and `FORCE` does not apply to it):

| what was tried                                   | what happened            |
|--------------------------------------------------|--------------------------|
| `SELECT` with `app.platform = on`                | **17 rows** (0105/0113)  |
| `DELETE` with `app.platform = on`                | **0 rows, no error**     |
| `DELETE` with `app.tenant_id` set to the studio  | **17 rows**              |

The table has three policies: `platform_select` (`FOR SELECT`), `platform_update`
(`FOR UPDATE`) and `tenant_isolation` (`FOR ALL`, `TO public`). **There is no
platform policy for DELETE**, so the owner deletes nothing and is told nothing —
the silent zero `CLAUDE.md` documents a dozen times. What there IS is
`tenant_isolation`, which covers `DELETE` for anybody who can name the tenant.

So this sweep reads as the PLATFORM and deletes as the STUDIO, one statement per
studio. Three things follow, and the second is why this shape was preferred over
asking wave 82b for a definer:

1. **No migration and no new door.** What 0105 and 0113 already grant is enough,
   which is where this was asked to land if it could.
2. **A DELETE here cannot cross a tenant boundary — structurally.** The platform
   switch opens `SELECT` and `UPDATE` and nothing else, so the widest thing this
   job can possibly delete is one studio's rows, whatever its `WHERE` says. A
   definer would have handed it the whole table and asked its body to be careful.
3. **The cost is one statement per studio with due rows**, and an export is a rare
   act: one studio in the local database, none most days. The loop is over studios
   that HAVE due rows and never over the tenant list.

`tenant_id` is written into the `WHERE` as well as into the setting. RLS already
forbids the crossing; the house rule is to say it anyway, and here it also makes
the statement readable on its own.

## A zero cannot mean two things

`rate_limit_sweep`'s lesson (#206), the same one `contact_sweep` is built around:
«I deleted 0 because nothing was due» and «I deleted 0 because the `DELETE` sees no
rows» look identical in a log — and on this table the second is exactly what a
plain owner `DELETE` does. So three numbers are counted, the due count uses the
same condition the `DELETE` uses, and «there were due ones and I took none» goes
out at ERROR as `history_export_sweep_sin_efecto`.

## It runs BEHIND the object sweep

07:45, and `storage_sweep` is 07:30. Deliberate: on any given morning the archive
is swept first, so a row is only ever retired once its object has already gone that
same day. The order is not load-bearing —the period carries a day of slack for
exactly this— but it makes the invariant true by construction instead of by
arithmetic.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.flight_export import (
    HISTORY_EXPORT_FINISHED,
    HISTORY_EXPORT_ROW_KEPT_DAYS,
)

log = structlog.get_logger()

#: «This row can no longer be kept», written ONCE and used by the count AND by the
#: `DELETE`. Two copies of a period drift apart, and then the number that denounces
#: stops describing what was removed.
#:
#: `status = ANY(:estados)` and not a literal list: the states are the domain's
#: (`HISTORY_EXPORT_FINISHED`) and a tuple interpolated into SQL here would be the
#: second definition this whole file is written to avoid.
_VENCIDAS = """
    status = ANY(:estados)
AND created_at < now() - make_interval(days => :dias)
"""


async def sweep_history_exports(factory: async_sessionmaker) -> dict[str, int]:
    """Retire the finished export rows whose archive is already gone.

    Returns the three figures that explain the pass, which is what `recorded()`
    writes into `job_runs.detail`.
    """
    plazos = {
        "dias": HISTORY_EXPORT_ROW_KEPT_DAYS,
        "estados": list(HISTORY_EXPORT_FINISHED),
    }
    async with factory() as session:
        # ONE transaction, so the three numbers describe the same state of the
        # table: counted apart, an export finishing in between produces a report
        # that does not add up with itself.
        #
        # The platform switch is turned on for the READS and it is the only thing
        # it can do here: `platform_select` is `FOR SELECT` and `platform_update`
        # is `FOR UPDATE`, so no `DELETE` below can ride on it. See the header's
        # table.
        await session.execute(text("SELECT set_config('app.platform', 'on', true)"))
        due = (
            await session.execute(
                text(
                    "SELECT count(*) AS total, "
                    f"count(*) FILTER (WHERE {_VENCIDAS}) AS vencidas "
                    "FROM history_export_jobs"
                ),
                plazos,
            )
        ).one()

        # Which studios have something due. Asked BEFORE deleting because after the
        # rows are gone there is nothing left to name them by, and asked as a
        # GROUP BY rather than by walking `organization`: a studio that never asked
        # for an archive has no row here, and looping the tenant list would be a
        # statement per customer to delete nothing.
        studios = (
            (
                await session.execute(
                    text(
                        f"SELECT tenant_id, count(*) AS filas FROM history_export_jobs "
                        f"WHERE {_VENCIDAS} GROUP BY tenant_id ORDER BY tenant_id"
                    ),
                    plazos,
                )
            )
            .mappings()
            .all()
        )

        deleted = 0
        for studio in studios:
            # As the STUDIO, because `tenant_isolation` is the only policy that
            # covers `DELETE` on this table. One statement per studio, and the
            # setting is what scopes it — so the worst a wrong `WHERE` could do is
            # take too much of ONE studio's queue and never a row of somebody
            # else's.
            await session.execute(
                text("SELECT set_config('app.tenant_id', :t, true)"),
                {"t": studio["tenant_id"]},
            )
            removed = (
                await session.execute(
                    text(
                        f"WITH ido AS (DELETE FROM history_export_jobs "
                        f"WHERE tenant_id = :t AND {_VENCIDAS} RETURNING 1) "
                        "SELECT count(*) FROM ido"
                    ),
                    {**plazos, "t": studio["tenant_id"]},
                )
            ).scalar_one()
            deleted += int(removed)

        # Left as it was found. The transaction ends here so a `set_config` with
        # `is_local` would go anyway, but a session returned to the pool carrying a
        # tenant is the shape of the next bug in whoever borrows it.
        await session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        await session.execute(text("SELECT set_config('app.platform', '', true)"))
        await session.commit()

    result = {
        "total": int(due.total),
        "vencidas": int(due.vencidas),
        "borradas": deleted,
        "estudios": len(studios),
    }

    if result["vencidas"] and not result["borradas"]:
        log.error(
            "history_export_sweep_sin_efecto",
            note="había filas fuera de plazo y el barrido no se llevó ninguna",
            **result,
            dias=HISTORY_EXPORT_ROW_KEPT_DAYS,
        )
    else:
        # No `tenant_id` and no `object_key` in the line: what needs to be known is
        # how many and under which period. The studio of each removed row is in the
        # row that is gone, and naming them here would put a customer list in the
        # log store for a retention pass.
        log.info("history_export_sweep", **result, dias=HISTORY_EXPORT_ROW_KEPT_DAYS)

    return result
