# SPDX-License-Identifier: AGPL-3.0-or-later
"""A read-only API key a studio hands to a third party: `api_keys` (issue #585).

Revision ID: 0166
Revises: 0165

Lightwake's user pastes a key of their Aerset studio and Lightwake's SERVER asks
for the drone briefing of a point and a date (Lightwake's ADR-047, the owner's
decision of 2026-11-28). The key opens ONE door: `GET /v1/drones/briefing`.

## A table of its own, and not one more state of `extension_tokens`

An `aex_`/`aea_` row is a PERSON: `_resolve_extension_token` hands whoever holds
it their own role, so it opens every route the browser opens. This key is given
to somebody else's server and must open only the routes that declare its scope.
Its own prefix (`aek_`), its own door (`auth.api_key_principal`) and its own
table keep the two from ever being mistaken for each other.

## RLS: ENABLE and deliberately NOT FORCE, the `extension_tokens` decision

«Whose is THIS hash?» runs before there is a tenant context, because answering it
is what establishes the context — so it goes through `app_use_api_key(hash)`, a
`SECURITY DEFINER` function that validates, stamps `last_used_at` and returns the
tenant. It runs as the owner, and with FORCE it would answer «invalid» to every
key with no error. «What keys does MY studio have?» is the three management
routes, under the ordinary `tenant_id = app_current_tenant()` policy. Written in
`NO_FORCE_WITH_REASON` of `test_tenant_isolation.py`, next to `extension_tokens`.

## Who reads this table (the rule «al encender RLS, ¿quién más lee?»)

- `aerset_app` (the API): the management routes, under the policy; no DELETE —
  revoking is `UPDATE revoked_at`, and the row is the record of what was granted.
- `app_use_api_key()`: the definer, as owner, across tenants by design.
- Account and studio deletion: `ON DELETE CASCADE` on `organization` and `user`,
  so `app_delete_account()` (owner) takes the keys with the rows they hang from.
- `aerset_agent`: nothing. Its tables are a written list (0129) and this is not
  on it; the default privileges of 0026 would otherwise hand it the table.
- The back office and the worker: nothing today. A sweep or a panel view is a
  new reader and has to be enumerated here when it exists.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0166"
down_revision = "0165"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "api_keys"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_APP_NEEDS = {"SELECT", "INSERT"}
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

_USE_KEY = """
CREATE FUNCTION app_use_api_key(p_hash text)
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

_POLICY = """
CREATE POLICY api_keys_isolation ON api_keys
USING (tenant_id = app_current_tenant())
WITH CHECK (tenant_id = app_current_tenant())
"""


def _held(conn: sa.Connection, role: str) -> set[str]:
    return {
        privilege
        for privilege in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:role, :tbl, :priv)"),
            {"role": role, "tbl": f"public.{_TABLE}", "priv": privilege},
        ).scalar_one()
    }


def _role_exists(conn: sa.Connection, role: str) -> bool:
    return bool(
        conn.execute(
            sa.text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role}
        ).scalar_one_or_none()
    )


def upgrade() -> None:
    conn = op.get_bind()
    op.create_table(
        _TABLE,
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("key_prefix", sa.String(16), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column(
            "scopes",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{drones:read}'::text[]"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("key_hash", name="uq_api_keys_key_hash"),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name="ck_api_keys_name"),
        # The only scope there is (`aerset_domain.api_keys.SCOPES`). A second one is
        # a second word here and there, in the same PR.
        sa.CheckConstraint("scopes <@ ARRAY['drones:read']::text[]", name="ck_api_keys_scopes"),
    )
    op.create_index("ix_api_keys_tenant_id", _TABLE, ["tenant_id"])

    op.execute(_USE_KEY)
    # PostgreSQL grants EXECUTE to PUBLIC by default; a definer over a table of
    # credentials open to PUBLIC is worse than no RLS at all (0060).
    op.execute("REVOKE ALL ON FUNCTION app_use_api_key(text) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION app_use_api_key(text) TO {_APP_ROLE}")

    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(_POLICY)

    op.execute(f"REVOKE ALL ON {_TABLE} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON {_TABLE} TO {_APP_ROLE}")
    # Revoking is the only write after birth. `updated_at` rides along because the
    # ORM stamps it on every UPDATE (`TenantMixin`).
    op.execute(f"GRANT UPDATE (revoked_at, updated_at) ON {_TABLE} TO {_APP_ROLE}")
    held = _held(conn, _APP_ROLE)
    if held != _APP_NEEDS:
        raise RuntimeError(
            f"0166: {_APP_ROLE} holds {sorted(held)} on {_TABLE} at table level, expected "
            f"{sorted(_APP_NEEDS)} (plus the column-level UPDATE on revoked_at)."
        )

    agent_held: set[str] = set()
    if _role_exists(conn, _AGENT_ROLE):
        op.execute(f"REVOKE ALL ON {_TABLE} FROM {_AGENT_ROLE}")
        agent_held = _held(conn, _AGENT_ROLE)
        if agent_held:
            raise RuntimeError(
                f"0166: {_AGENT_ROLE} can {sorted(agent_held)} on {_TABLE}; the agent's "
                "tables are a written list (0129) and this is not on it."
            )

    print(
        f"0166: {_TABLE} created (ENABLE, not FORCE; tenant policy); "
        f"{_APP_ROLE} can {sorted(held)} + UPDATE(revoked_at); "
        f"{_AGENT_ROLE} can {sorted(agent_held) or 'nothing'}."
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_use_api_key(text)")
    op.drop_table(_TABLE)
