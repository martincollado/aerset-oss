# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's REST API and signed webhooks: scopes, expiry, `webhook_endpoints`, `webhook_deliveries` (#294).

Revision ID: 0174
Revises: 0173

F4 of the open core (#614): the studio's public REST API (`/v1/studio/...`), its signed
webhooks and the authenticated studio MCP (#295). **This migration is provisional in its NUMBER**:
two other branches also add one, and whoever merges renumbers it (the file name, `revision` and
`down_revision` are the only things that change).

## `api_keys`: wider scopes and an optional expiry, no new table

The key of #585 (`aek_`, hashed, shown once, revoked by sealing) already is «a studio's key for a
third party»; what it lacked was more than one scope and a date. So:

- `scopes` may now also hold `read:shoots`, `read:flights`, `read:fleet`, `read:expirations`,
  `webhooks:manage` and `mcp:studio` (the CHECK is the list, as `aerset_domain.api_keys.SCOPES`
  is in Python: a scope is a word in both places in the same PR). At least one scope.
- `expires_at`, nullable: «no expiry» stays possible. `app_use_api_key` refuses an expired key
  with a new reason (`expired`) and the SAME return shape, so `auth._resolve_api_key` keeps
  reading it and the caller still gets the one 401 of every refusal.
- `api_keys` stays `ENABLE` and not `FORCE`, the decision (and the reasoning) of 0166.

## `webhook_endpoints` and `webhook_deliveries`: FORCE, with a tenant policy

Both are ordinary tenant tables: `ENABLE` + `FORCE` and one `tenant_id = app_current_tenant()`
policy for reading and writing. Nothing needs to read them BEFORE there is a tenant context —
except the worker's «which deliveries are due, anywhere», and that is the one door that follows
0052/0167: a platform-only policy for the OWNER (`app_platform_read()`) that only the two
`SECURITY DEFINER` functions below switch on. On a laptop the owner is a superuser and ignores
RLS, so test the role of the cluster (`NOSUPERUSER NOBYPASSRLS`).

- **The secret is the endpoint's HMAC key, so it cannot be hashed; it is stored as is** and kept
  by the grants: `aerset_app` has NO `SELECT` on `webhook_endpoints.secret` (column grants), so a
  route that selects it by mistake fails instead of leaking it. It is written at creation and on
  rotation, shown once, never logged. The worker reads it as the owner, under the tenant context.
- **Deliveries are an outbox**: the API enqueues one row per subscribed endpoint in the SAME
  transaction as the change (`shoot.updated`, `flight.logged`), the worker claims and sends them.
  `(endpoint_id, event_id)` is unique so a job that runs twice (`expiration.upcoming`) enqueues
  once.

## Who reads and writes these tables (the rule «al encender RLS, ¿quién más lee?»)

- `aerset_app` (the API): endpoints — SELECT (all columns but `secret`), INSERT, UPDATE, DELETE
  under the policy; deliveries — SELECT and INSERT under the policy (the outbox and the list).
  No UPDATE or DELETE of deliveries: sending is the worker's.
- The worker (the owner role): `app_platform_webhook_claim()` and `app_platform_webhook_prune()`
  across tenants through the platform policy; each send and its result are written under that
  delivery's own tenant context, as every per-tenant job of the worker.
- Account and studio deletion: `ON DELETE CASCADE` on `organization`, so `app_delete_account()`
  takes endpoints and deliveries with the studio.
- `aerset_agent`: nothing (its tables are a written list, 0129).
- The back office: nothing today. A panel view would be a new reader and is added HERE.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0174"
down_revision = "0173"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"

_OLD_SCOPES = ("drones:read",)
_NEW_SCOPES = (
    "drones:read",
    "read:shoots",
    "read:flights",
    "read:fleet",
    "read:expirations",
    "webhooks:manage",
    "mcp:studio",
)
_EVENTS = (
    "shoot.updated",
    "flight.logged",
    "expiration.upcoming",
    "webhook.test",
)


def _array(values: Sequence[str]) -> str:
    return "ARRAY[" + ", ".join(f"'{v}'" for v in values) + "]::text[]"


_USE_KEY = """
CREATE OR REPLACE FUNCTION app_use_api_key(p_hash text)
RETURNS TABLE (key_id uuid, tenant_id text, user_id text, scopes text[], refusal text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
#variable_conflict use_column
DECLARE
    k public.api_keys%ROWTYPE;
BEGIN
    SELECT * INTO k FROM public.api_keys ak WHERE ak.key_hash = p_hash;
    IF NOT FOUND THEN
        RETURN QUERY SELECT NULL::uuid, NULL::text, NULL::text, NULL::text[], 'invalid'::text;
        RETURN;
    END IF;
    IF k.revoked_at IS NOT NULL THEN
        RETURN QUERY SELECT k.id, NULL::text, NULL::text, NULL::text[], 'revoked'::text;
        RETURN;
    END IF;
    IF k.expires_at IS NOT NULL AND k.expires_at <= now() THEN
        RETURN QUERY SELECT k.id, NULL::text, NULL::text, NULL::text[], 'expired'::text;
        RETURN;
    END IF;
    -- A key outlives nobody: the person who minted it has to still be in the
    -- studio (the #184 lesson, a JOIN and never a LEFT JOIN).
    IF NOT EXISTS (
        SELECT 1 FROM public.member m
         WHERE m."userId" = k.user_id AND m."organizationId" = k.tenant_id
    ) THEN
        RETURN QUERY SELECT k.id, NULL::text, NULL::text, NULL::text[], 'no-longer-member'::text;
        RETURN;
    END IF;
    UPDATE public.api_keys ak SET last_used_at = now() WHERE ak.id = k.id;
    RETURN QUERY SELECT k.id, k.tenant_id, k.user_id, k.scopes, NULL::text;
END
$$
"""

_OLD_USE_KEY = _USE_KEY.replace(
    """    IF k.expires_at IS NOT NULL AND k.expires_at <= now() THEN
        RETURN QUERY SELECT k.id, NULL::text, NULL::text, NULL::text[], 'expired'::text;
        RETURN;
    END IF;
""",
    "",
)

_CLAIM = """
CREATE FUNCTION app_platform_webhook_claim(p_limit integer, p_lease_s integer)
RETURNS TABLE (delivery_id uuid, tenant_id text)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
#variable_conflict use_column
DECLARE
    prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    -- The lease: a claimed delivery is pushed into the future, so a worker that dies
    -- mid-send gives it back by itself and two workers never take the same one.
    RETURN QUERY
    WITH due AS (
        SELECT d.id FROM public.webhook_deliveries d
         WHERE d.status = 'pending' AND d.next_attempt_at <= now()
         ORDER BY d.next_attempt_at
         LIMIT p_limit
         FOR UPDATE OF d SKIP LOCKED
    ), claimed AS (
        UPDATE public.webhook_deliveries d
           SET next_attempt_at = now() + make_interval(secs => p_lease_s)
          FROM due WHERE d.id = due.id
        RETURNING d.id, d.tenant_id
    )
    SELECT c.id, c.tenant_id FROM claimed c;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

_PRUNE = """
CREATE FUNCTION app_platform_webhook_prune(p_days integer) RETURNS bigint
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
    n bigint;
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    WITH gone AS (
        DELETE FROM public.webhook_deliveries d
         WHERE d.status <> 'pending'
           AND d.completed_at < now() - make_interval(days => p_days)
        RETURNING 1
    ) SELECT count(*) INTO n FROM gone;
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
    RETURN n;
END
$$
"""

_ENDPOINT_POLICY = """
CREATE POLICY webhook_endpoints_isolation ON webhook_endpoints
USING (tenant_id = app_current_tenant())
WITH CHECK (tenant_id = app_current_tenant())
"""
_DELIVERY_POLICY = """
CREATE POLICY webhook_deliveries_isolation ON webhook_deliveries
USING (tenant_id = app_current_tenant())
WITH CHECK (tenant_id = app_current_tenant())
"""
_PLATFORM_POLICY = """
DO $do$
BEGIN
    EXECUTE format(
        'CREATE POLICY platform_claim ON public.webhook_deliveries FOR ALL TO %I '
        'USING (public.app_platform_read()) WITH CHECK (public.app_platform_read())',
        current_user
    );
END
$do$
"""


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def upgrade() -> None:
    conn = op.get_bind()

    # --- api_keys: wider scopes and an optional expiry --------------------------------
    op.add_column("api_keys", sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.drop_constraint("ck_api_keys_scopes", "api_keys", type_="check")
    op.create_check_constraint(
        "ck_api_keys_scopes",
        "api_keys",
        f"scopes <@ {_array(_NEW_SCOPES)} AND cardinality(scopes) >= 1",
    )
    op.execute(_USE_KEY)

    # --- webhook_endpoints --------------------------------------------------------------
    op.create_table(
        "webhook_endpoints",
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
        sa.Column(
            "created_by_key",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("api_keys.id", ondelete="SET NULL"),
        ),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("description", sa.String(200)),
        sa.Column("secret", sa.String(128), nullable=False),
        sa.Column("events", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("disabled_at", sa.DateTime(timezone=True)),
        sa.Column("disabled_reason", sa.String(40)),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("last_failure_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("url LIKE 'https://%'", name="ck_webhook_endpoints_https"),
        sa.CheckConstraint(
            f"events <@ {_array(_EVENTS)} AND cardinality(events) >= 1",
            name="ck_webhook_endpoints_events",
        ),
        sa.CheckConstraint(
            "disabled_reason IS NULL OR disabled_reason IN ('consecutive_failures', 'manual', 'capability')",
            name="ck_webhook_endpoints_disabled_reason",
        ),
        sa.CheckConstraint("consecutive_failures >= 0", name="ck_webhook_endpoints_failures"),
    )
    op.create_index("ix_webhook_endpoints_tenant_id", "webhook_endpoints", ["tenant_id"])

    # --- webhook_deliveries -------------------------------------------------------------
    op.create_table(
        "webhook_deliveries",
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
        sa.Column(
            "endpoint_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("webhook_endpoints.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_status_code", sa.Integer()),
        sa.Column("last_error", sa.String(200)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("endpoint_id", "event_id", name="uq_webhook_deliveries_event"),
        sa.CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed')", name="ck_webhook_deliveries_status"
        ),
        sa.CheckConstraint(
            f"event_type IN ({', '.join(repr(e) for e in _EVENTS)})",
            name="ck_webhook_deliveries_event_type",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_webhook_deliveries_attempts"),
    )
    op.create_index(
        "ix_webhook_deliveries_due",
        "webhook_deliveries",
        ["next_attempt_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_webhook_deliveries_endpoint", "webhook_deliveries", ["endpoint_id", "created_at"]
    )
    op.create_index("ix_webhook_deliveries_tenant_id", "webhook_deliveries", ["tenant_id"])

    for table, policy in (
        ("webhook_endpoints", _ENDPOINT_POLICY),
        ("webhook_deliveries", _DELIVERY_POLICY),
    ):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(policy)
    op.execute(_PLATFORM_POLICY)

    # --- grants -------------------------------------------------------------------------
    op.execute(f"REVOKE ALL ON webhook_endpoints FROM {_APP_ROLE}")
    # Every column but the secret: a bug that selects it fails instead of leaking it.
    cols = (
        "id, tenant_id, created_by_key, url, description, events, enabled, disabled_at, "
        "disabled_reason, consecutive_failures, last_success_at, last_failure_at, "
        "created_at, updated_at"
    )
    op.execute(f"GRANT SELECT ({cols}) ON webhook_endpoints TO {_APP_ROLE}")
    op.execute(f"GRANT INSERT, UPDATE, DELETE ON webhook_endpoints TO {_APP_ROLE}")
    op.execute(f"REVOKE ALL ON webhook_deliveries FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON webhook_deliveries TO {_APP_ROLE}")

    agent_held: list[str] = []
    if _role_exists(conn, _AGENT_ROLE):
        for table in ("webhook_endpoints", "webhook_deliveries"):
            op.execute(f"REVOKE ALL ON {table} FROM {_AGENT_ROLE}")
            for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                if conn.execute(
                    sa.text("SELECT has_table_privilege(:r, :t, :p)"),
                    {"r": _AGENT_ROLE, "t": f"public.{table}", "p": priv},
                ).scalar_one():
                    agent_held.append(f"{table}:{priv}")
    if agent_held:
        raise RuntimeError(
            f"0174: {_AGENT_ROLE} can still {agent_held}; its tables are a written list (0129)."
        )
    # The secret column: the app role must not hold SELECT on it at ANY level.
    leaked = conn.execute(
        sa.text("SELECT has_column_privilege(:r, 'public.webhook_endpoints', 'secret', 'SELECT')"),
        {"r": _APP_ROLE},
    ).scalar_one()
    if leaked:
        raise RuntimeError(f"0174: {_APP_ROLE} can SELECT webhook_endpoints.secret.")

    # --- the worker's door --------------------------------------------------------------
    op.execute(_CLAIM)
    op.execute(_PRUNE)
    for sig in (
        "app_platform_webhook_claim(integer, integer)",
        "app_platform_webhook_prune(integer)",
    ):
        # Granted to nobody: the worker connects as the owner (0110's shape).
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM PUBLIC")
        op.execute(f"REVOKE ALL ON FUNCTION {sig} FROM {_APP_ROLE}")

    print(
        "0174: api_keys.expires_at + scopes widened; webhook_endpoints and webhook_deliveries "
        f"created (ENABLE + FORCE, tenant policy); {_APP_ROLE} has no SELECT on the secret."
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_platform_webhook_prune(integer)")
    op.execute("DROP FUNCTION IF EXISTS app_platform_webhook_claim(integer, integer)")
    op.drop_table("webhook_deliveries")
    op.drop_table("webhook_endpoints")
    op.execute(_OLD_USE_KEY)
    op.drop_constraint("ck_api_keys_scopes", "api_keys", type_="check")
    # Keys that carry a newer scope cannot satisfy the old CHECK: they are sealed first.
    op.execute(
        "UPDATE api_keys SET revoked_at = coalesce(revoked_at, now()), "
        "scopes = ARRAY['drones:read']::text[] "
        f"WHERE NOT (scopes <@ {_array(_OLD_SCOPES)})"
    )
    op.create_check_constraint("ck_api_keys_scopes", "api_keys", f"scopes <@ {_array(_OLD_SCOPES)}")
    op.drop_column("api_keys", "expires_at")
