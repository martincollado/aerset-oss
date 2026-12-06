# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which studios a per-tenant job walks, decided ONCE.

Six jobs of this worker used to open with the same statement —
`SELECT id FROM "organization"` — and walk every row of it. This is that statement,
plus the one `WHERE` the deletion dossier's §7 asked for, in a single place.

## The measurement this exists for

`docs/decisiones/borrado-dossier.md` §7, measured on 2026-09-12 against the local
database: **8.535 organizations and 7.658 of them with no member at all** — the seven
test suites' studios, which until wave 79 nobody removed. The dossier's sentence is
the whole argument: «nothing in the product counts that, and the jobs that walk every
tenant pay that pile every night». One test of `test_battery_health_sweep.py` took
**71 s** against it.

**And the dossier undercounted the walkers.** It named four (battery health, fleet,
currency, suggestions). Read off the tree on 2026-09-12 there are **six**:
`document_expiry` (06:30 daily), `battery_health` (06:40 daily), `fleet_alerts`
(06:50 daily), `training_currency` (Mondays 07:45), `spot_suggestions` (Mondays
07:55) and — the one nobody had counted — **`notice_mail`, which walks them every
FIVE MINUTES** (`_collect_studio`), i.e. 288 passes a day rather than one.

## Why skipping an empty studio is correct and not an optimisation

Every one of the six ends in a NOTICE, and a notice needs a reader:

* `document_expiry`, `battery_health`, `fleet_alerts` and `spot_suggestions` write
  `notifications` for the studio, and the studio's bell is read by its members
  (`tenant_recipients`, and `spot_suggestions` reads its fallback recipient off
  `member` with `role = 'owner'`, so on a studio with no member it already produced
  nothing at all).
* `notice_mail` mails what is already on those bells, to `tenant_recipients`.
* `training_currency` writes two bells, and the second one is the only one that can
  reach somebody who is not a member: a finding whose `crew_members` row points at an
  account. **It is still right to skip**, and the reason is structural rather than
  hopeful: a crew record can only be written from inside the studio, and the product
  has no door that empties a studio which ever had a member — the last owner cannot be
  removed (`requireRemainingAdministration`), the only member cannot leave
  (`requireYouCanLeave`), and `app_delete_account` takes the organization WITH the
  person when she is alone in it. A studio with no member is therefore a studio that
  never had one.

So the work skipped is work whose result nobody could ever read. That is the
difference between this and a cache: nothing is deferred, because nothing was due.

## What does NOT use this, and why

* **`storage_sweep` is not per tenant.** It lists the BUCKET and crosses it against
  `app_platform_stored_objects()`; its unit is an object and not a studio, and an
  orphan belongs to nobody by definition. A studio filter there would be a filter on
  the wrong axis.
* **`margin_report`** aggregates `usage_events` in one query; it never loops.
* **`job_alert_sweep` and `job_board_sweep`** walk postings and alerts, not tenants.
* **`token_sweep`, `waitlist_sweep`, `contact_sweep`, `rate_limit_sweep`** are one
  statement each over a platform table.

## The trap, and the reason this is a `JOIN` and not a second query

`member` is Better Auth's table and carries **no** row-level security
(`relrowsecurity = f`, asserted by migration 0126's second probe). If it ever gains
`FORCE`, this `EXISTS` returns false for every studio and the six jobs would go
silent — every studio «empty», no error, nothing red. That is why 0126 reads the flag
back and refuses to apply, and why the count of what was skipped is REPORTED by every
caller: a `skipped_without_members` equal to the whole platform is the only shape that
failure has.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

#: Every studio, oldest first, and the one predicate. `member` has no RLS, so this is
#: an honest plain query and needs no platform door — unlike the counts the back
#: office's `app_platform_empty_studios()` puts beside these rows, which read FORCE
#: tables and therefore do.
_STUDIOS_WITH_PEOPLE = """
SELECT o.id
  FROM "organization" o
 WHERE EXISTS (SELECT 1 FROM member m WHERE m."organizationId" = o.id)
 ORDER BY o."createdAt"
"""

#: The same query without the predicate, so a caller can report how many it skipped
#: without a second definition of «every studio».
_ALL_STUDIOS = 'SELECT count(*) FROM "organization"'


@dataclass(frozen=True)
class Walk:
    """The studios to walk, and how many were left out.

    Both halves travel together because every caller reports the second one — in
    `job_runs.detail` where the job returns one, in its log line where it does not.
    A count of skipped studios is the only place the platform's debris becomes
    visible from inside the product, and it is also the only detector of the failure
    named in the module header.

    **No `__iter__` and no `__len__` on purpose.** Making this walk like a list would
    let a caller iterate it and never see the second half, which is the one thing it
    exists to carry.
    """

    studios: list[str]
    skipped_without_members: int


async def studios_to_walk(session: AsyncSession) -> Walk:
    """The studios a per-tenant job has to visit, and the count it skipped.

    Read the module header before adding a caller: whether an empty studio may be
    skipped depends on who reads what the job writes, and for these six the answer is
    «nobody», which is not a general property of every job.
    """
    studios = list((await session.execute(text(_STUDIOS_WITH_PEOPLE))).scalars().all())
    total = int((await session.execute(text(_ALL_STUDIOS))).scalar_one() or 0)
    return Walk(studios=studios, skipped_without_members=max(total - len(studios), 0))
