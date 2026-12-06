# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retention on the community job board (issue #231, F1).

Five deadlines, all of them in `aerset_domain.job_board` with the reason each
is that number; here they are only executed. **A deadline nothing executes is a
promise, not a policy** — the rule #155 wrote down and #216 paid for again, and
the reason this job ships in the SAME wave as the tables rather than after them.

**The deadlines travel as PARAMETERS.** Baked into the body of
`app_platform_job_board_purge`, changing them in the domain would stop changing
anything and nobody would notice, because the migration is already applied. Same
discipline as the waitlist sweep and as the extension token's idle window.

## Why it goes through a function and not a `DELETE`

The four tables are `FORCE` and this worker connects as the OWNER, so a direct
`DELETE` would touch **zero rows and raise no error**: the job would report every
night that there was nothing to remove while the table grows with pins, access
notes and two people's contact details. It is the trap `CLAUDE.md` documents
eleven times over, and here the symptom would be among the quietest of them — a
published retention promise that is not kept.

## The five, and what each one is

| Rule | What it does |
|---|---|
| draft untouched | deletes the posting |
| published past its day | moves it to `expired` — a STATE, not a deletion |
| finished long ago | deletes the posting, and its applications and events by cascade |
| withdrawn application | deletes the application |
| **the reveal of an accepted one** | **empties the `jsonb` and keeps the event** |

The last one is the owner's decision 4 and the one that shapes the table: keeping
the row and dropping the payload is what preserves the ability to count
acceptances without preserving what was revealed.

Expiring carries no parameter of its own on purpose: `expires_on` is written when
the posting is PUBLISHED (`job_board.expiry_for`), so the sixty days are spent
before the row is ever swept and what is left here is a date comparison.

## A zero cannot mean two things

«I removed 0 because nothing was due» and «I removed 0 because the `DELETE` sees
no rows» look the same in a log — the lesson of `rate_limit_sweep` (#206) applied
where it costs more. So three numbers are counted in the SAME transaction, the
due count uses the same conditions the purge uses, and «there was something due
and I took nothing» goes out at ERROR.
"""

from __future__ import annotations

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from aerset_domain.job_board import (
    DRAFT_KEPT_DAYS,
    FINISHED_KEPT_DAYS,
    REVEAL_KEPT_DAYS,
    WITHDRAWN_KEPT_DAYS,
)

log = structlog.get_logger()

#: What is due, written ONCE and used to COUNT. What DELETES lives in
#: `app_platform_job_board_purge` (migration 0093) and is the same condition;
#: having both is what lets the job say «there were N due and I took M» — without
#: the count, a purge that sees nothing closes green.
#:
#: The reads go through the platform functions and never through the tables: they
#: are `FORCE` and this process is the owner, so a bare `FROM job_postings` would
#: return zero and the sweep would clear itself.
_DUE = """
SELECT
    (SELECT count(*) FROM app_platform_job_postings()
      WHERE status = 'draft'
        AND updated_at < now() - make_interval(days => :draft_days)) AS drafts,
    (SELECT count(*) FROM app_platform_job_postings()
      WHERE status = 'published' AND expires_on < current_date) AS expiring,
    (SELECT count(*) FROM app_platform_job_postings()
      WHERE status IN ('closed', 'filled', 'expired')
        AND coalesce(closed_at, updated_at)
            < now() - make_interval(days => :finished_days)) AS finished,
    (SELECT count(*) FROM app_platform_job_applications() a
      WHERE EXISTS (
        SELECT 1 FROM app_platform_job_application_events() e
         WHERE e.application_id = a.id AND e.kind = 'withdrawn'
           AND e.created_at < now() - make_interval(days => :withdrawn_days)
      )) AS withdrawn,
    (SELECT count(*) FROM app_platform_job_application_events()
      WHERE kind = 'accepted' AND revealed <> '{}'::jsonb
        AND created_at < now() - make_interval(days => :reveal_days)) AS reveals
"""


async def sweep_job_board(factory: async_sessionmaker) -> dict[str, int]:
    """Apply the five deadlines. Returns the numbers that explain them."""
    deadlines = {
        "draft_days": DRAFT_KEPT_DAYS,
        "finished_days": FINISHED_KEPT_DAYS,
        "withdrawn_days": WITHDRAWN_KEPT_DAYS,
        "reveal_days": REVEAL_KEPT_DAYS,
    }
    async with factory() as session:
        # One transaction, so the numbers before and after describe the same
        # state of the tables: counting apart lets a posting be published in
        # between and produces a report that does not add up with itself.
        due = (await session.execute(text(_DUE), deadlines)).one()
        done = (
            await session.execute(
                text(
                    "SELECT * FROM app_platform_job_board_purge("
                    ":draft_days, :finished_days, :withdrawn_days, :reveal_days)"
                ),
                deadlines,
            )
        ).one()
        await session.commit()

    result = {
        "drafts_due": int(due.drafts),
        "drafts_deleted": int(done.drafts_deleted),
        "expiring_due": int(due.expiring),
        "postings_expired": int(done.postings_expired),
        "finished_due": int(due.finished),
        "finished_deleted": int(done.finished_deleted),
        "withdrawn_due": int(due.withdrawn),
        "withdrawn_deleted": int(done.withdrawn_deleted),
        "reveals_due": int(due.reveals),
        "reveals_purged": int(done.reveals_purged),
    }

    # Rule by rule and NOT on the total: a purge that expires four postings and
    # empties no reveal would hide the second failure behind the first number.
    #
    # The counts can be compared one to one because the purge runs the narrow
    # rules FIRST — see the order written into 0093. With the cascading rule
    # first, an application on a year-old closed posting would be counted as due
    # and then removed by somebody else's rule, and this line would cry wolf
    # about a purge that did the right thing.
    silent = [
        rule
        for rule, done_key in (
            ("reveals_due", "reveals_purged"),
            ("withdrawn_due", "withdrawn_deleted"),
            ("drafts_due", "drafts_deleted"),
            ("expiring_due", "postings_expired"),
            ("finished_due", "finished_deleted"),
        )
        if result[rule] and not result[done_key]
    ]
    if silent:
        log.error(
            "job_board_sweep_sin_efecto",
            note="había filas fuera de plazo y la purga no se llevó ninguna",
            rules=silent,
            **result,
            **deadlines,
        )
    else:
        log.info("job_board_sweep", **result)
    return result
