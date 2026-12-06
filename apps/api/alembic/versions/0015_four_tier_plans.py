# SPDX-License-Identifier: AGPL-3.0-or-later
"""Four-tier plans: rename STUDIO to EXPERT, insert BASIC, pin the set.

The ladder went from three plans (FREE / PRO / STUDIO) to four
(FREE / BASIC / PRO / EXPERT). Two changes to the persisted state:

1. **STUDIO becomes EXPERT.** The name changed, the top-of-ladder tenants did
   not, so their stored value is rewritten in place. FREE and PRO keep their
   values, and BASIC is new — no existing row holds it.

2. **A CHECK constraint pins the four valid values.** There was none before, so
   nothing stopped an arbitrary string reaching `tenant_settings.plan` — and
   `entitlements.limits_for` does `PLAN_LIMITS[Plan(value)]`, which raises on an
   unknown plan and surfaces as a 500 with no hint of the cause. The database is
   the right place to refuse a plan that the code cannot price.

`plan` stays a plain VARCHAR (not a Postgres ENUM) so a future plan is a
one-line CHECK change, not an `ALTER TYPE` that locks the table. The write path
is still only `app_apply_subscription()`; this migration does not touch that
function or the column grants.
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_CHECK = "tenant_settings_plan_valid"


def upgrade() -> None:
    # Rewrite the renamed value before the constraint is added, or the constraint
    # would reject the very rows this migration is meant to carry forward.
    op.execute("UPDATE tenant_settings SET plan = 'EXPERT' WHERE plan = 'STUDIO'")
    op.execute(
        f"""
        ALTER TABLE tenant_settings
        ADD CONSTRAINT {_CHECK}
        CHECK (plan IN ('FREE', 'BASIC', 'PRO', 'EXPERT'))
        """
    )


def downgrade() -> None:
    op.execute(f"ALTER TABLE tenant_settings DROP CONSTRAINT IF EXISTS {_CHECK}")
    # Fold BASIC back into FREE and EXPERT back into STUDIO — the closest the
    # three-tier world can represent. PRO and FREE are unchanged.
    op.execute("UPDATE tenant_settings SET plan = 'STUDIO' WHERE plan = 'EXPERT'")
    op.execute("UPDATE tenant_settings SET plan = 'FREE' WHERE plan = 'BASIC'")
