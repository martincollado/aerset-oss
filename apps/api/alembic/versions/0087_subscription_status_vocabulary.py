# SPDX-License-Identifier: AGPL-3.0-or-later
"""`tenant_settings.subscription_status` gets the CHECK its sibling has had since 0015.

Review **#167**, finding M9. Two asymmetries, and each one is half the bug:

- **`plan` has a `CHECK` and this column does not.** 0015 added
  `tenant_settings_plan_valid` for a reason it wrote down: `limits_for` does
  `PLAN_LIMITS[Plan(value)]`, which raises on an unknown plan and surfaces as a
  500 with no hint of the cause, so *the database is the right place to refuse a
  value the code cannot read*. That argument applies word for word here, and
  nobody made it — `app_apply_subscription()`, the `SECURITY DEFINER` function
  that exists precisely so that writing a plan is safe, takes `p_status text` and
  validates nothing.
- **The blast radius is bigger than the plan's.** `routes/tenant.py` builds
  `SubscriptionStatus(settings.subscription_status)` with no fallback, and
  `GET /v1/tenant` is called by EVERY screen of the studio. Reproduced in local
  by writing `'active'` (lower case) through the function: **500**, twice, with
  `ValueError: 'active' is not a valid SubscriptionStatus`. One bad string in
  this column leaves a tenant with no product at all.

What kept it inert is worth writing down, because it is also why this is not a
one-line fix somewhere else: the webhook uses `STATUS_MAP.get(…, "NONE")`, so a
status Stripe invents lands on `NONE` instead of poisoning the column. The
exposure is a write BY HAND — a courtesy, a fix in the database, a script — which
is exactly the class of write a `CHECK` exists to catch.

## `NOT VALID` first, validated second, and only if the rows allow it

`ADD CONSTRAINT` validated takes an `ACCESS EXCLUSIVE` while it counts and, worse,
**fails the whole migration if one row disagrees** — and the migration Job is an
ArgoCD PreSync hook, so that jams the entire deployment over a row nobody has
counted. `NOT VALID` binds every future write and cannot fail; `VALIDATE
CONSTRAINT` afterwards takes only a `SHARE UPDATE EXCLUSIVE` (it does not block
reads or ordinary writes) and is skipped when a row would refuse it.

**The counting is done first and the three numbers are PRINTED**, because the
deployment record is where somebody will look. Leaving it unvalidated is a
decision that has to be visible: `test_validated_constraints.py` (#174) walks
`pg_constraint` and fails on any unvalidated constraint whose reason is not
written down, so a skipped validation goes red on the next run instead of sitting
there as an assertion about the data that nobody has checked.

## THE `FORCE` TRAP, tenth time in this repository, and here it only bites the COUNT

`tenant_settings` is `FORCE ROW LEVEL SECURITY` and this migration runs as the
OWNER, which `FORCE` binds too: `SELECT count(*) FROM tenant_settings` with no
context is **0 with no error** — measured in production by 0052, 1 in stg and 2 in
pro against the 0 it answered. So a count taken naively would report "no rows at
all" and this migration would happily validate a constraint it never checked.

The door is the one 0052 built: `app.platform` on, the policy scoped `TO` the
owner, and off again. Not lifting `FORCE` (0076, 0086) because nothing here
UPDATES a row — only the DDL touches the table, and DDL does not go through RLS.
Invisible on a laptop, where the owner is a superuser.

Revision ID: 0087
Revises: 0086
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0087"
down_revision = "0086"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_CHECK = "tenant_settings_subscription_status_valid"

#: A LITERAL copy of `aerset_domain.enums.SubscriptionStatus`, written out here
#: because a migration does not import from the domain: what was applied six
#: months ago cannot change because somebody edits a file today. Same discipline
#: as 0015 with the four plans and 0084 with its `_VOCABULARIO`.
_STATUSES = ("NONE", "TRIALING", "ACTIVE", "PAST_DUE", "CANCELED")

_CONDITION = "subscription_status IN (" + ", ".join(f"'{s}'" for s in _STATUSES) + ")"


def upgrade() -> None:
    conn = op.get_bind()

    # The switch of 0052. Without it the counts below are the ones RLS allows,
    # which as the owner with no context is zero — and a zero here would read as
    # "nothing to check" on the exact table where there is always something.
    conn.execute(sa.text("SELECT set_config('app.platform', 'on', true)"))
    total = conn.execute(sa.text("SELECT count(*) FROM tenant_settings")).scalar_one()
    outside = conn.execute(
        sa.text(f"SELECT count(*) FROM tenant_settings WHERE NOT ({_CONDITION})")
    ).scalar_one()
    distinct = conn.execute(
        sa.text("SELECT count(DISTINCT subscription_status) FROM tenant_settings")
    ).scalar_one()
    conn.execute(sa.text("SELECT set_config('app.platform', '', true)"))

    op.execute(
        f"ALTER TABLE tenant_settings ADD CONSTRAINT {_CHECK} CHECK ({_CONDITION}) NOT VALID"
    )

    if outside == 0:
        op.execute(f"ALTER TABLE tenant_settings VALIDATE CONSTRAINT {_CHECK}")
        state = "validated"
    else:
        # Deliberately NOT a failure. The constraint already binds every write
        # from here on, which is the half that closes; validating would abort the
        # migration Job and with it the deployment, over rows that have to be
        # looked at one by one — the same criterion 0066 wrote for
        # `ck_documents_kind`. What makes this visible instead of forgotten is
        # `test_validated_constraints.py`, which goes red on an unvalidated
        # constraint with no written reason.
        state = "left NOT VALID"

    print(
        f"0087: subscription_status — {total} rows, {distinct} distinct values, "
        f"{outside} outside the vocabulary; constraint {state}."
    )


def downgrade() -> None:
    op.execute(f"ALTER TABLE tenant_settings DROP CONSTRAINT IF EXISTS {_CHECK}")
