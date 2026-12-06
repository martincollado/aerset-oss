# SPDX-License-Identifier: AGPL-3.0-or-later
"""When a studio nobody is inside may be retired, and what the refusal is called.

The owner's decision of **2026-09-12**, verbatim: «Me parece bien la propuesta de
purga, implementa». What was proposed, and is therefore what is ratified, is
§7 bis.3 of `docs/decisiones/borrado-dossier.md`: **thirty days with no member and
no data at all**, always a per-row button with its own confirmation, never a sweep.

## The honest definition of «thirty days with no member»

It is **not** «thirty days since the last person left», and that is a measurement
and not a preference: `member` rows are **deleted and not tombstoned** (five
columns, `id`, `organizationId`, `userId`, `role`, `createdAt`, checked against
`information_schema.columns` on 2026-09-12) and no audit table in this schema
records a removal. So the moment a studio became nobody's is **not recoverable
from the database**, and the only thing that can be measured is:

    created at least `EMPTY_STUDIO_MIN_AGE_DAYS` days ago, and no member NOW.

That is strictly weaker than the sentence the rule is written in, and it is weaker
in the SAFE direction: a studio that had somebody until yesterday and was created
a year ago passes the age test it should have failed. **Two things make that
harmless rather than a hole.** The first is structural: the three product doors
are shut in both directions — `requireRemainingAdministration` refuses to remove
the last owner-or-admin, `requireYouCanLeave` refuses to let the only member
leave, and `app_delete_account` takes the organization WITH the person when she is
alone in it — so a studio that had somebody cannot become memberless through the
product at all (migration 0126 §1). The second is the data half: the rule also
demands `has_data = false` and zero stored objects, and a studio somebody used
until yesterday has something in it.

The day a `member_removed_at` tombstone exists, `empty_since` is the ONE place
that changes.

## Why the number is here and passed in as a parameter

Same reason as `EXTENSION_TOKEN_IDLE_DAYS`: the rule is applied by the definer of
migration 0127 and quoted by the panel's refusal sentence, and a number cooked
into the SQL body stops being changeable — changing it would mean a migration
instead of an edit, which is how a retention period becomes a promise nobody can
keep. `app_platform_empty_studio_eligibility(p_min_age_days)` therefore takes it,
refuses a NULL rather than treating it as «no limit», and this module is where it
comes from.
"""

from __future__ import annotations

__all__ = [
    "EMPTY_STUDIO_MIN_AGE_DAYS",
    "PURGE_REFUSALS",
    "REASON_HAS_DATA",
    "REASON_HAS_MEMBERS",
    "REASON_HAS_OBJECTS",
    "REASON_HAS_SUBSCRIPTION",
    "REASON_TOO_YOUNG",
    "SQL_REFUSAL_TO_REASON",
]

#: Days since creation, with no member now, before a studio may be purged.
#:
#: **Thirty**, decided by the owner on 2026-09-12 on the proposal of §7 bis.3. The
#: argument is that in production this number should be **zero**: a studio with no
#: `member` cannot be created by any screen of this product, so a row there is a
#: FINDING — a half-finished Better Auth registration, a migration done by hand, a
#: failure of ours — and thirty days is ample time for a person to look at it
#: before anything touches it. Shorter turns a finding into a cleanup that covers
#: it up; longer buys nothing, because there is nobody to wait for.
#:
#: It is a floor on the AGE and never a deadline: nothing runs when it expires.
#: What the thirty days unlock is a button.
EMPTY_STUDIO_MIN_AGE_DAYS = 30

#: The studio is younger than `EMPTY_STUDIO_MIN_AGE_DAYS`. The only refusal that
#: resolves itself with time, which is why it is reported LAST: a row that is also
#: holding data would otherwise read as «come back in twelve days» about a studio
#: that will never be purgeable.
REASON_TOO_YOUNG = "too_young"

#: Something would be lost: a project, a shoot, a piece of equipment, a flight, a
#: document or a pending invitation. **«Nobody can get in» and «there is nothing
#: to lose» are two different statements and the first does not imply the second**
#: — `isolation-probe` has no members and holds a project on purpose.
REASON_HAS_DATA = "has_data"

#: Rows are clean and the bucket is not. Separate from `REASON_HAS_DATA` because
#: the remedy is different: an object with no row behind it is what the storage
#: sweep denounces, and it is looked at by somebody, not deleted from here.
REASON_HAS_OBJECTS = "has_objects"

#: Stripe is still charging it. **An alarm and not debris**, which is why it is
#: reported FIRST: cancelling money is not a maintenance screen's job, and a studio
#: nobody is inside that somebody is paying for is the single most interesting row
#: this list can produce.
REASON_HAS_SUBSCRIPTION = "has_subscription"

#: Somebody is inside. It cannot come out of the listing —that door lists only
#: studios with no member— so it only ever reaches a caller that asked about a
#: studio by id: the route's server-side re-check, and the definer's own guard.
REASON_HAS_MEMBERS = "has_members"

#: Every reason, in the order they are decided. The order IS the rule: the first
#: one that applies is the one reported, so a studio that is young AND holds data
#: says «it holds data» — the fact that does not change on its own.
PURGE_REFUSALS = (
    REASON_HAS_SUBSCRIPTION,
    REASON_HAS_DATA,
    REASON_HAS_OBJECTS,
    REASON_TOO_YOUNG,
)

#: The two refusals `app_platform_purge_empty_studio` raises (migration 0126),
#: mapped to the reason keys above.
#:
#: **They are re-checked and not relied upon, and they are not redundant either.**
#: The route checks eligibility through the door before calling the purge, because
#: a form is a courtesy and not a frontier; the function refuses anyway, because a
#: guard in the caller is a guard the second caller does not have. This mapping is
#: what turns the second refusal into the same 409 the first one gives instead of
#: the 500 an unhandled `RAISE` produces.
SQL_REFUSAL_TO_REASON = {
    "studio_is_not_empty": REASON_HAS_MEMBERS,
    "studio_still_has_a_subscription": REASON_HAS_SUBSCRIPTION,
}
