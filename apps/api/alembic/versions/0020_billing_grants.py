# SPDX-License-Identifier: AGPL-3.0-or-later
"""Let the application role call `app_apply_subscription()`.

The function and the REVOKE that makes it the only path both landed with the
plan columns, back when Stripe was not wired. **The EXECUTE grant never did.**
Nothing failed, because nothing called it — the first webhook would have been
the first caller, and it would have died on "permission denied for function".

This is the whole point of the design, so it is worth restating: the app role
holds no UPDATE on `plan`, `subscription_status`, `stripe_customer_id`,
`stripe_subscription_id` or `current_period_end`. A bug in a settings endpoint
therefore cannot self-upgrade a tenant to EXPERT — the grant here opens exactly
one door, a SECURITY DEFINER function whose entire body is that update.

`REVOKE ... FROM PUBLIC` first, because a function is executable by PUBLIC by
default in PostgreSQL. Without it, "grant to the app role" would be theatre: the
role already had it through PUBLIC, and so would every other role in the
cluster.
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

_SIGNATURE = "app_apply_subscription(text, text, text, text, text, timestamptz)"


def upgrade() -> None:
    op.execute(f"REVOKE ALL ON FUNCTION {_SIGNATURE} FROM PUBLIC")
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT EXECUTE ON FUNCTION {_SIGNATURE} TO aerset_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                REVOKE EXECUTE ON FUNCTION {_SIGNATURE} FROM aerset_app;
            END IF;
        END
        $$;
        """
    )
