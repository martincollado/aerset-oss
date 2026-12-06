# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retention on a STUDIO's bell: the row goes when no screen can reach it AND nothing
re-writes it.

§7 quinquies of `docs/decisiones/borrado-dossier.md`, and it closes the last open item
of §7 quater.4 — «`notifications`, la campana del ESTUDIO, sigue sin retención, y la
ausencia está medida». That entry said two things and both turned out to hold: this
table needs **no migration**, and what was missing was **the decision**.

## No migration, and it was probed and not assumed

`notifications`'s only policy is `tenant_isolation` and it is `FOR ALL, TO public`
(0013) — `polcmd = '*'`, `polroles = {-}`, read back from `pg_policy` on 2026-09-14 —
which is `history_export_jobs`'s shape and not `user_notifications`'s. So `DELETE` was
covered from the first day for whoever can name the tenant, and 0128's problem —three
policies each naming their command and no `FOR DELETE` among them— does not exist here.

Probed the way 7 quater.3 had to learn to probe it: **connected as an ordinary role**
(`aerset_app`, `NOSUPERUSER NOBYPASSRLS`, not a member of the owner) rather than with
a `SET ROLE` from a superuser owner, which on a laptop proves nothing.

| what was tried, as `aerset_app` | what happened |
|---|---|
| `SELECT count(*)` with NO `app.tenant_id` | **0 rows**, fails closed |
| the same with the tenant set | 31 rows |
| `DELETE … WHERE kind = 'HISTORY_EXPORT'` with it set | **18 rows** (rolled back) |

## The two periods are the person's bell's, and they are a SECOND pair

`STUDIO_NOTICE_READ_KEPT_DAYS` (90) and `STUDIO_NOTICE_UNREAD_KEPT_DAYS` (365) live in
`aerset_domain.notices` with the measurement that chose them, and they travel from
there as PARAMETERS — `contact_sweep`'s, `history_export_sweep`'s and
`user_notice_sweep`'s discipline: a period baked into SQL stops being changeable.

The numbers are equal to the person's because the measurement came out equal — no
studio screen filters by date either, and the mail and push horizons that bound the
other two channels (7 days, 6 hours) are the SAME two jobs reading this same table.
They are separate constants because the two bells are separate frontiers with separate
owners, and arguing one must not move the other in silence.

## What is new here, and it is the whole of this job: a bell can be RE-MINTED

The person's bell is dominated by `job:<id>`, a posting that is over. This one is not.
Three of its eight classes are written by a scheduled job out of a CONDITION it
re-checks every night, with a `dedupe_key` carrying no date — so deleting the row does
not end anything, it just lets the next pass write it again.

**Measured on 2026-09-14 against the local database**, on the oldest row in the tree
(`doc:425fd180…:0`, an EARO expired 257 days ago, its notice written 2026-08-11):

| | |
|---|---|
| the row, seeded read and aged 100 days | due under the ninety-day rule |
| the sweep takes it | **1 row** |
| `check_document_expiry` runs, as it does every night | the row is **back**: same `dedupe_key`, `created_at` today, **`read_at` NULL** |
| mails the run would have sent | **1** («EARO Santander 2025», CRITICAL) |

So the pass would have retired nothing, restarted the row's ninety days, undone a
dismissal the operator made on purpose, and sent a second copy of a mail — and it would
have done all four again every ninety days for as long as the document stays expired.
A retention deadline that notifies is a re-notification rule nobody argued.

**So the sweep skips those classes, and the two sets are written down**:
`STUDIO_RETIRED_KINDS` and `STUDIO_STANDING_KINDS`, crossed against the catalogue by
`test_notice_sweep.py` in both directions so a ninth class is a red test and never a
guess. The argument for each class is at the constants.

The alternative was considered and it is worse: a tombstone table so a producer could
tell «deleted on purpose» from «never written» would be a migration, a second source of
truth for every `dedupe_key` in the product, and a row to retire in its own right — all
to buy the deletion of a row that describes something still true.

## It walks the STUDIOS, and it walks ALL of them

There is no platform reader for this table —the only `SECURITY DEFINER` that names it
is `app_platform_notify_user`, which writes the PERSON's— so under `FORCE` there is no
cross-tenant scan to do: it walks `organization` setting `app.tenant_id`, exactly as
`document_expiry` and `notice_mail` do to read it.

**Every studio and not `studios_to_walk()`.** That helper exists so a job does not
WRITE into a panel nobody opens, and retention is the opposite question: a studio with
nobody inside is precisely the one whose bells will never be read, so skipping it would
be the quietest possible way to keep this table growing. Measured in this tree on
2026-09-14: 17 studios, 31 bells, 1 studio with any.

**`tenant_id` is in the `WHERE` as well as in the setting**, and that is a BELT and not
a second implementation of the policy: on a laptop the worker's role is a superuser
that bypasses RLS whatever `FORCE` says, and without the filter these statements would
answer the WHOLE table once per studio — the mistake `notice_mail._STUDIO_NOTICES`
already paid for and the reason `document_expiry` writes the same belt.

## `mailed_at` and `pushed_at` are not read and not written

Neither appears in any statement below, on purpose. They answer «was this announced»,
the two announcing jobs stop at 7 days and 6 hours, and a row this pass can reach is at
least ninety days old — so there is nothing to coordinate and reading them would only
invent a fourth rule. A deleted row takes its two columns with it and that is all that
happens to them.

## A zero cannot mean two things, so there are FOUR numbers

`rate_limit_sweep`'s lesson (#206). The due count uses **the same condition** the
`DELETE` uses (`_VENCIDAS` and `_RETIRABLE`, each written once), and «there were due
ones and I took none» goes out at ERROR as `notice_sweep_sin_efecto`.

`permanentes` is the fourth, and it exists so the exclusion is VISIBLE: without it a
studio whose every bell is a live expiry reports `total` high and `vencidas` zero, which
reads exactly like «nothing is old yet» — two states one number cannot tell apart.

## It runs at 05:55, behind the person's bell

Last of the seven that delete. Behind `user_notice_sweep` (05:50) because the two are
one decision read together, and behind `job_alert_sweep` (05:45) for the reason that
pass already wrote: it WRITES bells, so reporting after it means the numbers describe
the table as the morning left it. Nothing written this morning can be due.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.notices import (
    STUDIO_NOTICE_READ_KEPT_DAYS,
    STUDIO_NOTICE_UNREAD_KEPT_DAYS,
    STUDIO_RETIRED_KINDS,
)

log = structlog.get_logger()

#: «This bell is past its term», written ONCE and used by the count AND by the
#: `DELETE`. Two copies of a period drift apart, and then the number that denounces
#: stops describing what was removed — `contact_sweep._VENCIDAS`'s lesson.
#:
#: The two branches are exclusive by construction (`read_at` is null or it is not), so
#: the `OR` cannot double-count a row.
_VENCIDAS = """
    (read_at IS NOT NULL
         AND created_at < now() - make_interval(days => :leidos))
 OR (read_at IS NULL
         AND created_at < now() - make_interval(days => :sin_leer))
"""

#: «Retention is allowed to touch this class at all», and it is the OTHER half of the
#: condition — written once for the same reason the periods are. A class outside
#: `STUDIO_RETIRED_KINDS` is one whose producer re-mints it (see the module header),
#: and deleting it is churn with three side effects rather than retention.
#:
#: `= ANY(:retirables)` and not an `IN` built by string formatting: the set travels as
#: a parameter, so the day a ninth class is decided nothing here changes.
_RETIRABLE = "kind = ANY(:retirables)"

#: What one studio's pass reads, under `app.tenant_id` set to that studio.
#:
#: `permanentes` is counted rather than inferred: `total - vencidas` would fold «not
#: old enough» and «never retirable» into one number, which is the shape of a zero that
#: means two things.
_COUNT = f"""
SELECT count(*)                                                      AS suyas,
       count(*) FILTER (WHERE NOT ({_RETIRABLE}))                    AS permanentes,
       count(*) FILTER (WHERE ({_RETIRABLE}) AND ({_VENCIDAS}))      AS vencidas
FROM notifications
WHERE tenant_id = :t
"""

#: And the delete, through `tenant_isolation` (0013), which is `FOR ALL` and therefore
#: already covers this command.
_DELETE = f"""
WITH ido AS (
    DELETE FROM notifications
    WHERE tenant_id = :t AND ({_RETIRABLE}) AND ({_VENCIDAS})
    RETURNING 1
)
SELECT count(*) FROM ido
"""


async def _set_tenant(session: AsyncSession, tenant_id: str) -> None:
    await session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant_id})


async def sweep_notices(factory: async_sessionmaker) -> dict[str, int]:
    """Retire the studio bells that no screen reaches and no job re-writes.

    Returns the figures that explain the pass, which is what `recorded()` writes into
    `job_runs.detail`. **A STUDIO's pass never raises**: it is logged and the walk goes
    on, because one unreadable studio must not leave the rest of the table unswept —
    `notice_mail`'s and `user_notice_sweep`'s rule on the same kind of walk.

    What DOES go up is the read of `organization` itself, and that is the right side to
    fail on: with no list of studios there is nothing to sweep and nothing to report, so
    `recorded()` closing the row in `error` is the honest answer rather than a green
    pass over a walk that never happened.
    """
    plazos = {
        "leidos": STUDIO_NOTICE_READ_KEPT_DAYS,
        "sin_leer": STUDIO_NOTICE_UNREAD_KEPT_DAYS,
    }
    # Sorted so the parameter is stable between runs and a log line can be diffed.
    binds = {**plazos, "retirables": sorted(STUDIO_RETIRED_KINDS)}
    total = 0
    standing = 0
    due = 0
    deleted = 0
    with_bells = 0
    touched = 0

    async with factory() as session:
        # EVERY studio, and not `studios_to_walk()`: an empty studio's bells are the
        # ones nobody will ever read. See the module header.
        studios = [
            row[0] for row in (await session.execute(text("SELECT id FROM organization"))).all()
        ]
        for tenant_id in studios:
            try:
                await _set_tenant(session, tenant_id)
                # ONE transaction per studio for the two statements, so that studio's
                # numbers describe the same state of its own rows: counted and deleted
                # apart, a bell written in between produces a report that does not add
                # up with itself. The commit is per studio as well, which is what keeps
                # a failure halfway through the walk from undoing the ones already
                # swept.
                counted = (await session.execute(text(_COUNT), {**binds, "t": tenant_id})).one()
                removed = 0
                if int(counted.vencidas):
                    removed = int(
                        (
                            await session.execute(text(_DELETE), {**binds, "t": tenant_id})
                        ).scalar_one()
                    )
                await session.commit()
            except Exception as exc:
                await session.rollback()
                # Not `exception`: one studio's pass failing is one row of the walk, and
                # a traceback per studio would bury the line that matters.
                log.error("notice_sweep_studio_failed", tenant=tenant_id, error=str(exc)[:200])
                continue
            if int(counted.suyas):
                with_bells += 1
            total += int(counted.suyas)
            standing += int(counted.permanentes)
            due += int(counted.vencidas)
            deleted += removed
            if removed:
                touched += 1

        # Left as it was found. The transaction ends here so a `set_config` with
        # `is_local` would go anyway, but a session returned to the pool carrying a
        # studio is the shape of the next bug in whoever borrows it — `notice_mail`
        # pays for that one every five minutes.
        await session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        await session.commit()

    result = {
        # What the walk could SEE, studio by studio, and never a `count(*)` of the
        # table: there is no platform reader for it (see the header).
        "total": total,
        # Rows whose class re-mints, so retention may never touch them. Counted and not
        # inferred: see `_COUNT`.
        "permanentes": standing,
        "vencidas": due,
        "borradas": deleted,
        "estudios": len(studios),
        "con_avisos": with_bells,
        "estudios_purgados": touched,
    }

    if result["vencidas"] and not result["borradas"]:
        log.error(
            "notice_sweep_sin_efecto",
            note="había avisos de estudio fuera de plazo y el barrido no se llevó "
            "ninguno; ¿sigue la política tenant_isolation (migración 0013) siendo "
            "FOR ALL, y tiene el rol el privilegio DELETE?",
            **result,
            **plazos,
        )
    else:
        # No `tenant_id`, no title and no `href` in the line: a bell names a studio's
        # own kit and papers and the log store has retention. What needs to be known is
        # how many and under which periods.
        log.info("notice_sweep", **result, **plazos)

    return result
