# SPDX-License-Identifier: AGPL-3.0-or-later
"""Make `app_apply_subscription()` work where the owner is not a superuser.

**This would have shipped broken, and silently.** The function is SECURITY
DEFINER, so it runs as its owner. `tenant_settings` carries FORCE ROW LEVEL
SECURITY, which subjects the table owner to the policy too, and the policy is
`tenant_id = app_current_tenant()`. A webhook has no tenant context —
`app_current_tenant()` returns NULL — so the UPDATE matches nothing.

It passes locally only because the development owner role happens to be a
superuser (`rolsuper`/`rolbypassrls` are both true on the role the Postgres image
creates), and superusers ignore RLS entirely. Production uses CNPG managed
roles, where the owner is an ordinary role. There the function would have updated
zero rows, returned success, and the webhook would have answered Stripe 200
while nobody's plan ever changed. Exactly the shape of the bug this project
already ate once, when the API ran as the superuser and every RLS policy was
inert with no error anywhere.

Two changes:

1. **The function sets the tenant context for its own UPDATE and puts it back.**
   `set_config(..., true)` is transaction-local, and the previous value is
   restored before returning so a caller that already had a context is not left
   pointing at somebody else's tenant. That is what makes the function correct
   regardless of who owns it or whether that role bypasses RLS.

2. **It returns the number of rows it changed.** A billing write that matches
   nothing has to be loud: the webhook logs an error and the operator finds out
   from the logs rather than from a customer who paid and got nothing. Changing
   the return type means DROP and CREATE, so the grant from 0020 is re-applied
   here.
"""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

_ARGS = "text, text, text, text, text, timestamptz"

_BODY = """
CREATE FUNCTION app_apply_subscription(
    p_tenant text,
    p_plan text,
    p_status text,
    p_customer text DEFAULT NULL,
    p_subscription text DEFAULT NULL,
    p_period_end timestamptz DEFAULT NULL
) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
-- An empty search_path stops a caller from shadowing `tenant_settings` with a
-- table of their own; every name below is schema-qualified.
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.tenant_id', true);
    changed integer;
BEGIN
    -- Local to the transaction, so it cannot leak into a later request on a
    -- pooled connection.
    PERFORM set_config('app.tenant_id', p_tenant, true);

    UPDATE public.tenant_settings SET
        plan = p_plan,
        subscription_status = p_status,
        stripe_customer_id = coalesce(p_customer, stripe_customer_id),
        stripe_subscription_id = coalesce(p_subscription, stripe_subscription_id),
        current_period_end = coalesce(p_period_end, current_period_end),
        updated_at = now()
    WHERE tenant_id = p_tenant;

    GET DIAGNOSTICS changed = ROW_COUNT;

    -- Put the caller's context back. '' reads as unset: `app_current_tenant()`
    -- is `nullif(current_setting(...), '')`, so restoring an absent context to
    -- the empty string still fails closed.
    PERFORM set_config('app.tenant_id', coalesce(prev, ''), true);
    RETURN changed;
END
$$
"""

_OLD_BODY = """
CREATE FUNCTION app_apply_subscription(
    p_tenant text,
    p_plan text,
    p_status text,
    p_customer text DEFAULT NULL,
    p_subscription text DEFAULT NULL,
    p_period_end timestamptz DEFAULT NULL
) RETURNS void
LANGUAGE sql
SECURITY DEFINER
AS $$
    UPDATE tenant_settings SET
        plan = p_plan,
        subscription_status = p_status,
        stripe_customer_id = coalesce(p_customer, stripe_customer_id),
        stripe_subscription_id = coalesce(p_subscription, stripe_subscription_id),
        current_period_end = coalesce(p_period_end, current_period_end),
        updated_at = now()
    WHERE tenant_id = p_tenant
$$
"""

# asyncpg prepares every statement, and a prepared statement holds exactly one
# command — so these go one per `op.execute` rather than as a single script.
_REVOKE = f"REVOKE ALL ON FUNCTION app_apply_subscription({_ARGS}) FROM PUBLIC"
_GRANT = f"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
        GRANT EXECUTE ON FUNCTION app_apply_subscription({_ARGS}) TO aerset_app;
    END IF;
END
$$
"""


def _replace(body: str) -> None:
    op.execute(f"DROP FUNCTION IF EXISTS app_apply_subscription({_ARGS})")
    op.execute(body)
    op.execute(_REVOKE)
    op.execute(_GRANT)


def upgrade() -> None:
    _replace(_BODY)


def downgrade() -> None:
    _replace(_OLD_BODY)
