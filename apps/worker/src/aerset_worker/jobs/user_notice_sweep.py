# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retention on a PERSON's bell: the row goes when no screen can reach it any more.

§7 bis.4 of `docs/decisiones/borrado-dossier.md`, and it is the one item of that
section that has nothing to do with the store: a bell of `user_notifications` whose
`dedupe_key` is `job:<id>` has **no foreign key to the posting** —the bell is a
person's and the posting is a studio's— so it survives the posting and **nothing
retired it**. Measured locally on 2026-09-12: 1.549 bells with an `href` to a 404
against 2 honest ones. «Un plazo que nada ejecuta es una promesa» (#155, #216); this
is what executes it.

The two periods live in `aerset_domain.notices` with the measurements that chose
them, and they travel from there as PARAMETERS — the discipline of `contact_sweep`,
`history_export_sweep` and `job_board_sweep`: a period baked into SQL stops being
changeable, and then changing it in the domain changes nothing and nobody notices.

## TWO periods, because a read bell and an unread one are not the same row

`USER_NOTICE_READ_KEPT_DAYS` (90) and `USER_NOTICE_UNREAD_KEPT_DAYS` (365). The
asymmetry is the decision and it runs against the intuition: an UNREAD bell is work
still owed to a person, so deleting it drops the badge without anybody having acted,
and it gets the LONGER period. The argument for each number is at its constant.

## IT WALKS THE PEOPLE, and it is not allowed to do anything else

`user_notifications` is `FORCE` and its only read policy is the author's
(`user_id = app_current_user()`); 0099 refused it a platform reader on purpose —«no
haberla es una fuga menos»— and that refusal stands. So this job cannot scan the
table, cannot `GROUP BY user_id` to find who has rows, and cannot ask how many there
are in total. It walks `"user"` setting `app.user_id` for each person, exactly as
`notice_mail` does to read them and as `document_expiry` walks the tenants.

It walks **every** account and not `notice_recipients`': that helper answers «who
wants the MAIL», a preference, and retention is not a preference — a person who
turned the mail off still has bells, and skipping them would be the quietest
possible way to keep a table growing.

**The ceiling is written down rather than discovered**: one counting query and at
most one `DELETE` per account, once a day. Measured on 2026-09-13 in this tree: 24
accounts and 14 bells. The day there are thousands of accounts, what has to change is
this walk — and the change is a platform door in a migration, which 0099 argued
against, not a bigger number here.

## The `DELETE` needed a POLICY, and that is migration 0128

`history_export_sweep` got away with no migration because its table's
`tenant_isolation` is `FOR ALL, TO public`. This table's three policies each name
their command (`FOR SELECT`, `FOR UPDATE`, `FOR INSERT`) and **there was no `FOR
DELETE` at all**, so as the owner under `FORCE` a `DELETE` took **0 rows and raised
nothing** — measured with the ordinary-owner probe on 2026-09-13, `SELECT` seeing the
person's 12 rows in the same session. 0128 adds `user_notifications_purgar`, `FOR
DELETE USING (user_id = app_current_user())`: the same predicate the read uses, so
the two are bound by the same setting, and the widest thing this pass can delete is
ONE person's bells whatever its `WHERE` says.

## A zero cannot mean two things

`rate_limit_sweep`'s lesson (#206) and `contact_sweep`'s shape, and on this table it
is not theory: without 0128 the `DELETE` above is exactly the silent zero. So three
numbers are counted, the due count uses **the same condition** the `DELETE` uses
(`_VENCIDAS`, written once), and «there were due ones and I took none» goes out at
ERROR as `user_notice_sweep_sin_efecto`.

`total` is what the walk could SEE — the sum of what each person's own policy showed —
and not a `count(*)` of the table, which this job is structurally unable to ask. Said
out loud because the two numbers would differ the day an account is deleted with its
bells still in place: they go with it (`ON DELETE CASCADE`, 0099), so they cannot be
walked to and this pass would never have counted them.

## It runs at 05:50, behind all the other sweeps

Last of the six that delete, and behind `job_alert_sweep` (05:45) on purpose: that
pass WRITES into this table, so reporting after it means the three numbers describe
the table as the morning left it. Nothing due can be written by it — a bell minutes
old is ninety days from its period — so the order is about the report and not about
correctness.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_domain.notices import (
    USER_NOTICE_READ_KEPT_DAYS,
    USER_NOTICE_UNREAD_KEPT_DAYS,
)

log = structlog.get_logger()

#: «This bell can no longer be kept», written ONCE and used by the count AND by the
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

#: What one person's pass reads. Under `app.user_id` set to that person, which is what
#: makes `user_notifications_propios` (0099) match for the owner role under `FORCE`.
#: `user_id` is in the `WHERE` as well as in the setting: the code filters and the RLS
#: is the backstop, never the excuse — and on a laptop the owner is a superuser that
#: ignores RLS entirely, which is exactly how `notice_mail._STUDIO_NOTICES` came to
#: return every tenant's rows on every turn of its loop.
_COUNT = f"""
SELECT count(*) AS suyas, count(*) FILTER (WHERE {_VENCIDAS}) AS vencidas
FROM user_notifications
WHERE user_id = :u
"""

#: And the delete, through `user_notifications_purgar` (0128).
_DELETE = f"""
WITH ido AS (
    DELETE FROM user_notifications
    WHERE user_id = :u AND ({_VENCIDAS})
    RETURNING 1
)
SELECT count(*) FROM ido
"""


async def _set_user(session: AsyncSession, user_id: str) -> None:
    await session.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id})


async def sweep_user_notices(factory: async_sessionmaker) -> dict[str, int]:
    """Retire the bells no screen can reach any more, person by person.

    Returns the figures that explain the pass, which is what `recorded()` writes into
    `job_runs.detail`. **A PERSON's pass never raises**: it is logged and the walk goes
    on, because one unreadable account must not leave the rest of the table unswept —
    `notice_mail`'s rule on the same walk.

    What DOES go up is the read of `"user"` itself, and that is the right side to fail
    on: with no list of people there is nothing to sweep and nothing to report, so
    `recorded()` closing the row in `error` is the honest answer rather than a green pass
    over a walk that never happened.
    """
    plazos = {
        "leidos": USER_NOTICE_READ_KEPT_DAYS,
        "sin_leer": USER_NOTICE_UNREAD_KEPT_DAYS,
    }
    total = 0
    due = 0
    deleted = 0
    people = 0
    touched = 0

    async with factory() as session:
        # Every account, and not the mail list: retention is not a preference. See the
        # module header.
        accounts = [
            row[0]
            for row in (await session.execute(text('SELECT id FROM "user" ORDER BY id'))).all()
        ]
        for user_id in accounts:
            try:
                await _set_user(session, user_id)
                # ONE transaction per person for the two statements, so that person's
                # two numbers describe the same state of their own rows: counted and
                # deleted apart, a bell written in between produces a report that does
                # not add up with itself. The commit is per person as well, which is
                # what keeps a failure halfway through the walk from undoing the
                # people already swept.
                counted = (await session.execute(text(_COUNT), {**plazos, "u": user_id})).one()
                removed = 0
                if int(counted.vencidas):
                    removed = int(
                        (
                            await session.execute(text(_DELETE), {**plazos, "u": user_id})
                        ).scalar_one()
                    )
                await session.commit()
            except Exception as exc:
                await session.rollback()
                # Not `exception`: a person's pass failing is one row of the walk, and
                # a traceback per account would bury the line that matters.
                log.error("user_notice_sweep_person_failed", user=user_id, error=str(exc)[:200])
                continue
            if int(counted.suyas):
                people += 1
            total += int(counted.suyas)
            due += int(counted.vencidas)
            deleted += removed
            if removed:
                touched += 1

        # Left as it was found. The transaction ends here so a `set_config` with
        # `is_local` would go anyway, but a session returned to the pool carrying a
        # person is the shape of the next bug in whoever borrows it — `notice_mail`
        # pays for that one every five minutes.
        await session.execute(text("SELECT set_config('app.user_id', '', true)"))
        await session.commit()

    result = {
        # What the walk could SEE, never a `count(*)` of the table: this job is
        # structurally unable to ask that (see the header).
        "total": total,
        "vencidas": due,
        "borradas": deleted,
        "cuentas": len(accounts),
        "personas": people,
        "personas_purgadas": touched,
    }

    if result["vencidas"] and not result["borradas"]:
        log.error(
            "user_notice_sweep_sin_efecto",
            note="había campanas fuera de plazo y el barrido no se llevó ninguna; "
            "¿está la política user_notifications_purgar (migración 0128)?",
            **result,
            **plazos,
        )
    else:
        # No `user_id`, no title and no `href` in the line: a bell is a person's own
        # data and the log store has retention. What needs to be known is how many and
        # under which periods.
        log.info("user_notice_sweep", **result, **plazos)

    return result
