# SPDX-License-Identifier: AGPL-3.0-or-later
"""One LiteLLM virtual key per organization: `ai_gateway_keys` (issue #610).

Revision ID: 0169
Revises: 0168

**Chain note.** #543 (`quota_reservations_and_the_platform_budget`) also wants the next number
and has not merged. Whichever lands second renumbers and repoints its `down_revision`:
`test_migrations_single_head.py` says so. This one is a new table and depends on nothing there.

With `AI_BACKEND=litellm` every model call of a studio goes through the team's LiteLLM proxy
with THAT studio's key (`aerset_domain.ai_gateway`). The token is stored SEALED
(AES-256-GCM, the tenant bound as associated data), minted on first use.

## RLS: ENABLE and deliberately NOT FORCE

Same decision as `extension_tokens` and `api_keys`, and the same reason: the reader that must
cross tenants is the owner. The worker's reconciliation and the prune of keys whose
organization was deleted run as the owner, and with FORCE they would see zero rows with no
error. The API (`aerset_app`) is bound by the ordinary tenant policy. Written in
`NO_FORCE_WITH_REASON` of `test_tenant_isolation.py`.

## No foreign key to `organization`, on purpose

`ON DELETE CASCADE` would delete the row in the same transaction that deletes the studio,
and the key would live on at the proxy with nobody left to revoke it. The row outlives the
organization until `GatewayKeys.prune` has deleted the alias at LiteLLM; THEN the row goes.

## Who reads this table (the rule «al encender RLS, ¿quién más lee?»)

- `aerset_app` (the API): SELECT/INSERT/DELETE under the tenant policy (first use mints;
  an undecryptable row is replaced).
- The owner (worker): reconciliation and prune, across tenants by design.
- `aerset_agent`: nothing. The agent never holds the secret that opens a token; the API
  hands it the one key of the turn in a header.
- The back office: nothing today.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0169"
down_revision = "0168"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "ai_gateway_keys"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"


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
        sa.Column("tenant_id", sa.Text(), primary_key=True),
        sa.Column("key_alias", sa.Text(), nullable=False),
        sa.Column("token_ciphertext", sa.Text(), nullable=False),
        sa.Column("max_budget_usd", sa.Numeric(12, 4), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("key_alias", name="uq_ai_gateway_keys_alias"),
    )
    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY ai_gateway_keys_isolation ON {_TABLE} "
        "USING (tenant_id = app_current_tenant()) WITH CHECK (tenant_id = app_current_tenant())"
    )
    op.execute(f"REVOKE ALL ON {_TABLE} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {_TABLE} TO {_APP_ROLE}")
    if _role_exists(conn, _AGENT_ROLE):
        op.execute(f"REVOKE ALL ON {_TABLE} FROM {_AGENT_ROLE}")
    print(f"0169: {_TABLE} created (ENABLE, not FORCE; no FK); {_APP_ROLE} SELECT/INSERT/DELETE.")


def downgrade() -> None:
    op.drop_table(_TABLE)
