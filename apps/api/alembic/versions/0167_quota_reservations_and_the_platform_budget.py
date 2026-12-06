# SPDX-License-Identifier: AGPL-3.0-or-later
"""A quota is RESERVED before the money is spent, and the platform has a budget (#543).

Until this migration every monthly cap of the product was read with a `SELECT
count(*)` and written with an `INSERT` AFTER the paid call: N requests in parallel
all read «9 of 10» and all went through. This adds the reservation, and it adds it
as its own table and not as a state on `usage_events`, which stays append-only
(its model says so and the backoffice's cost reports sum it).

## `quota_reservations`

One row per spend that is IN FLIGHT: `pending` while the paid call runs, `settled`
when the `usage_events` row that replaces it has been written (in the same
transaction), `refunded` when the call provably did not spend. A `pending` row
counts against the cap until it expires, so a pod that dies mid-call does not give
the quota back for free forever and does not keep it forever either.

`payer` says who pays the call (`platform` or `byok`). F2 (#612) lets a studio bring
its own key: a BYOK call still takes a reservation (it is what bounds the two
simultaneous turns) but it never counts against the platform's budget.

## The three functions

`app_reserve_quota` counts and inserts under ONE `pg_advisory_xact_lock` per
(tenant, quota). An advisory lock and not `FOR NO KEY UPDATE` on `tenant_settings`:
that row is created lazily in the request's own uncommitted transaction, so a
reservation made from its own session would find nothing to lock, or wait for an
`INSERT` that is waiting for it. The lock is held for the few statements of the
function, never across the model call.

`app_settle_quota` / `app_refund_quota` flip the state. Both are idempotent: the
second call finds no `pending` row and returns `false`.

## The platform's budget

`platform_budget` is ONE row: a switch and a daily ceiling in nano-euros, of what
the PLATFORM pays (studio assistant, public routes, MCP). It is a row and not an
environment variable so that the owner can close the tap without a release.
`app_platform_spend_today()` sums the day's `usage_events` across tenants behind
`app.platform` (the pattern of 0052: under FORCE RLS a plain `SUM` answers zero
rows with no error) and adds the estimate of the reservations still in flight, so
a burst of parallel turns cannot overshoot the day by the size of the burst.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0167"
down_revision = "0166"
branch_labels = None
depends_on = None

_APP_ROLE = "aerset_app"

_RESERVE = """
CREATE FUNCTION app_reserve_quota(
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
BEGIN
    -- One queue per (tenant, quota). Transaction-scoped: it goes with the COMMIT.
    PERFORM pg_advisory_xact_lock(hashtextextended(p_tenant || '|' || p_quota, 0));

    SELECT coalesce(sum((p_weights ->> u.kind)::integer), 0)::integer INTO v_used
    FROM usage_events u
    WHERE u.tenant_id = p_tenant
      AND u.created_at >= p_since
      AND p_weights ? u.kind;

    SELECT coalesce(sum(r.units), 0)::integer, count(*)::integer INTO v_pending, v_open
    FROM quota_reservations r
    WHERE r.tenant_id = p_tenant
      AND r.quota = p_quota
      AND r.state = 'pending'
      AND r.expires_at > now();

    IF p_max_concurrent IS NOT NULL AND v_open >= p_max_concurrent THEN
        RETURN QUERY SELECT NULL::uuid, 'concurrency'::text, v_used + v_pending;
        RETURN;
    END IF;
    IF p_cap IS NOT NULL AND v_used + v_pending >= p_cap THEN
        RETURN QUERY SELECT NULL::uuid, 'cap'::text, v_used + v_pending;
        RETURN;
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

_SETTLE = """
CREATE FUNCTION app_settle_quota(p_id uuid) RETURNS boolean
LANGUAGE sql
SET search_path = public
AS $$
    WITH done AS (
        UPDATE quota_reservations SET state = 'settled', settled_at = now()
        WHERE id = p_id AND state = 'pending'
        RETURNING 1
    ) SELECT EXISTS (SELECT 1 FROM done)
$$
"""

_REFUND = """
CREATE FUNCTION app_refund_quota(p_id uuid) RETURNS boolean
LANGUAGE sql
SET search_path = public
AS $$
    WITH done AS (
        UPDATE quota_reservations SET state = 'refunded', settled_at = now()
        WHERE id = p_id AND state = 'pending'
        RETURNING 1
    ) SELECT EXISTS (SELECT 1 FROM done)
$$
"""

_BUDGET_STATE = """
CREATE FUNCTION app_budget_state() RETURNS TABLE (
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
    v_flight bigint;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    SELECT coalesce(sum(u.cost_nanoeuros), 0)::bigint INTO v_spent
    FROM public.usage_events u WHERE u.created_at >= v_day;
    SELECT coalesce(sum(r.est_cost_nanoeuros), 0)::bigint INTO v_flight
    FROM public.quota_reservations r
    WHERE r.state = 'pending' AND r.expires_at > now() AND r.payer = 'platform';
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN QUERY
        SELECT b.enabled, b.daily_budget_nanoeuros, v_spent + v_flight
        FROM public.platform_budget b WHERE b.singleton;
END
$$
"""

# The reservation table is read by the platform too (the budget counts what is in
# flight), so it follows 0052's rule: a second, platform-only SELECT policy.
_POLICY = """
CREATE POLICY tenant_isolation ON quota_reservations
USING (tenant_id = app_current_tenant())
WITH CHECK (tenant_id = app_current_tenant())
"""
_PLATFORM_POLICY = """
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY platform_read ON public.quota_reservations FOR SELECT TO %I '
        'USING (public.app_platform_read())',
        current_user
    );
END
$do$
"""


def upgrade() -> None:
    op.create_table(
        "quota_reservations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("uuidv7()"),
        ),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Text()),
        sa.Column("quota", sa.String(40), nullable=False),
        sa.Column("units", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("payer", sa.String(10), nullable=False, server_default="platform"),
        sa.Column("state", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("est_cost_nanoeuros", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("units > 0", name="ck_quota_reservations_units"),
        sa.CheckConstraint("payer IN ('platform', 'byok')", name="ck_quota_reservations_payer"),
        sa.CheckConstraint(
            "state IN ('pending', 'settled', 'refunded')", name="ck_quota_reservations_state"
        ),
    )
    op.create_index(
        "ix_quota_reservations_open", "quota_reservations", ["tenant_id", "quota", "state"]
    )
    op.execute("ALTER TABLE quota_reservations ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE quota_reservations FORCE ROW LEVEL SECURITY")
    op.execute(_POLICY)
    op.execute(_PLATFORM_POLICY)
    op.execute(f"REVOKE ALL ON quota_reservations FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON quota_reservations TO {_APP_ROLE}")
    op.execute(f"GRANT UPDATE (state, settled_at) ON quota_reservations TO {_APP_ROLE}")

    op.create_table(
        "platform_budget",
        sa.Column("singleton", sa.Boolean(), primary_key=True, server_default=sa.true()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        # 25 EUR a day. A ceiling, not a forecast: stg and pro spend cents today.
        sa.Column(
            "daily_budget_nanoeuros",
            sa.BigInteger(),
            nullable=False,
            server_default="25000000000",
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("singleton", name="ck_platform_budget_singleton"),
        sa.CheckConstraint("daily_budget_nanoeuros >= 0", name="ck_platform_budget_positive"),
    )
    op.execute("INSERT INTO platform_budget (singleton) VALUES (true)")
    # Platform data, not tenant data: no RLS (like `rate_limit`), and the app role
    # can NOT touch it directly — only read it through the function below. The
    # owner changes it from the back office or `psql`.
    op.execute(f"REVOKE ALL ON platform_budget FROM {_APP_ROLE}")

    # The reservation that pays for a clip's reading rides on its row, so the worker
    # can settle it (or re-check it) when it gets there. Column-level INSERT grant:
    # 0156 grants this table's INSERT by column.
    op.add_column("preflight_videos", sa.Column("reservation_id", postgresql.UUID(as_uuid=True)))
    op.execute(f"GRANT INSERT (reservation_id) ON preflight_videos TO {_APP_ROLE}")

    for ddl in (_RESERVE, _SETTLE, _REFUND, _BUDGET_STATE):
        op.execute(ddl)
    for sig in (
        "app_reserve_quota(text, text, jsonb, integer, integer, timestamptz, integer, text, "
        "text, bigint, integer)",
        "app_settle_quota(uuid)",
        "app_refund_quota(uuid)",
        "app_budget_state()",
    ):
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {sig} TO {_APP_ROLE}")


def downgrade() -> None:
    op.drop_column("preflight_videos", "reservation_id")
    op.execute("DROP FUNCTION IF EXISTS app_budget_state()")
    op.execute("DROP FUNCTION IF EXISTS app_refund_quota(uuid)")
    op.execute("DROP FUNCTION IF EXISTS app_settle_quota(uuid)")
    op.execute(
        "DROP FUNCTION IF EXISTS app_reserve_quota(text, text, jsonb, integer, integer, "
        "timestamptz, integer, text, text, bigint, integer)"
    )
    op.drop_table("platform_budget")
    op.drop_table("quota_reservations")
