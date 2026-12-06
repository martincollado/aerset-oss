# SPDX-License-Identifier: AGPL-3.0-or-later
"""`app_reserve_quota` counts what was spent and what is in flight in ONE statement (#543).

0167 read the two figures with two statements, `used` from `usage_events` and `pending`
from `quota_reservations`. In READ COMMITTED each statement takes its own snapshot, and a
request settles in ITS transaction: the `usage_events` row and the flip
`pending -> settled` become visible together, at that request's COMMIT. When that COMMIT
landed BETWEEN the two statements, the first one (already past) did not see the usage row
and the second no longer saw the pending reservation: the unit was counted by NEITHER and
one request too many went through (measured on Places: 4 of 3 left, about 1 run in 6 with
ten parallel requests).

The platform's daily budget had the SAME shape one level up: `check_platform_budget`
read "spent today" and the reservation was taken afterwards, so N parallel calls all
passed the check and all reserved. The budget is now decided INSIDE `app_reserve_quota`,
for platform-paid reservations, under one global advisory lock (always taken AFTER the
per-tenant one: one order, no deadlock) together with the INSERT, and `app_budget_state`
reads spent and in-flight in one statement too. `check_platform_budget` stays as the
cheap cached pre-check for doors that never reserve.

One statement, one snapshot: either the whole of that request is visible (used, not
pending) or none of it is (pending, not used). Same signature, so `CREATE OR REPLACE`
keeps the ACL of 0167.
"""

from alembic import op

revision = "0170"
down_revision = "0169"
branch_labels = None
depends_on = None

_BODY = """
CREATE OR REPLACE FUNCTION app_reserve_quota(
    p_tenant text,
    p_quota text,
    p_weights jsonb,
    p_units integer,
    p_cap integer,
    p_since timestamptz,
    p_ttl_s integer,
    p_payer text,
    p_user text,
    p_est_nanoeuros bigint,
    p_max_concurrent integer
) RETURNS TABLE (id uuid, outcome text, used integer)
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
    v_used integer;
    v_pending integer;
    v_open integer;
    v_id uuid;
    v_enabled boolean;
    v_budget bigint;
    v_spent bigint;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(p_tenant || '|' || p_quota, 0));

    -- ONE statement = ONE snapshot (see the migration header).
    SELECT
        (SELECT coalesce(sum((p_weights ->> u.kind)::integer), 0)::integer
           FROM usage_events u
          WHERE u.tenant_id = p_tenant AND u.created_at >= p_since AND p_weights ? u.kind),
        (SELECT coalesce(sum(r.units), 0)::integer
           FROM quota_reservations r
          WHERE r.tenant_id = p_tenant AND r.quota = p_quota
            AND r.state = 'pending' AND r.expires_at > now()),
        (SELECT count(*)::integer
           FROM quota_reservations r
          WHERE r.tenant_id = p_tenant AND r.quota = p_quota
            AND r.state = 'pending' AND r.expires_at > now())
    INTO v_used, v_pending, v_open;

    IF p_max_concurrent IS NOT NULL AND v_open >= p_max_concurrent THEN
        RETURN QUERY SELECT NULL::uuid, 'concurrency'::text, v_used + v_pending;
        RETURN;
    END IF;
    IF p_cap IS NOT NULL AND v_used + v_pending >= p_cap THEN
        RETURN QUERY SELECT NULL::uuid, 'cap'::text, v_used + v_pending;
        RETURN;
    END IF;

    IF p_payer = 'platform' THEN
        PERFORM pg_advisory_xact_lock(hashtextextended('platform-budget', 0));
        SELECT b.enabled, b.daily_budget_nanoeuros, b.spent_nanoeuros
          INTO v_enabled, v_budget, v_spent FROM app_budget_state() b;
        IF FOUND THEN
            IF NOT v_enabled THEN
                RETURN QUERY SELECT NULL::uuid, 'budget_off'::text, v_used + v_pending;
                RETURN;
            END IF;
            IF v_spent >= v_budget THEN
                RETURN QUERY SELECT NULL::uuid, 'budget_spent'::text, v_used + v_pending;
                RETURN;
            END IF;
        END IF;
    END IF;

    INSERT INTO quota_reservations
        (tenant_id, user_id, quota, units, payer, est_cost_nanoeuros, expires_at)
    VALUES
        (p_tenant, p_user, p_quota, p_units, p_payer, p_est_nanoeuros,
         now() + make_interval(secs => p_ttl_s))
    RETURNING quota_reservations.id INTO v_id;
    RETURN QUERY SELECT v_id, 'ok'::text, v_used + v_pending;
END
$$
"""


_BUDGET_STATE = """
CREATE OR REPLACE FUNCTION app_budget_state() RETURNS TABLE (
    enabled boolean, daily_budget_nanoeuros bigint, spent_nanoeuros bigint
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    v_day timestamptz := date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
    v_spent bigint;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    -- ONE statement: spent and in-flight from the same snapshot.
    SELECT (SELECT coalesce(sum(u.cost_nanoeuros), 0) FROM public.usage_events u
             WHERE u.created_at >= v_day)
         + (SELECT coalesce(sum(r.est_cost_nanoeuros), 0) FROM public.quota_reservations r
             WHERE r.state = 'pending' AND r.expires_at > now() AND r.payer = 'platform')
      INTO v_spent;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN QUERY
        SELECT b.enabled, b.daily_budget_nanoeuros, v_spent::bigint
        FROM public.platform_budget b WHERE b.singleton;
END
$$
"""


def upgrade() -> None:
    op.execute(_BUDGET_STATE)
    op.execute(_BODY)


def downgrade() -> None:
    # Back to 0167's two-statement body would reintroduce the race: keep this one.
    pass
