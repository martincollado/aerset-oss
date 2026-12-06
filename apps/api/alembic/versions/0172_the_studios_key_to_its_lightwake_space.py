# SPDX-License-Identifier: AGPL-3.0-or-later
"""The studio's key to its Lightwake space, sealed: `lightwake_connections` (issue #616, F5b).

Revision ID: 0172
Revises: 0171

With this key the button «Crear en Lightwake» makes the project in the studio's own
Lightwake space instead of sending the browser to a form (F5a). The key is a
credential of the studio at ANOTHER product, so it lives sealed exactly like an AI
provider key: `sealed` is the envelope of `aerset_domain.byok` (a data key per row,
wrapped by the instance key; tenant and the name `lightwake` bound as AAD).

## RLS: ENABLE and FORCE, with the ordinary tenant policy

Nobody reads this table across tenants: no definer, no sweep, no panel view.

## Who reads and writes it (the rule «al encender RLS, ¿quién más lee?»)

- `aerset_app` (the API): SELECT/INSERT/UPDATE/DELETE under the policy. The admin
  routes write; the button's route reads and opens the key for one request.
- `aerset_agent`: NOTHING (never granted; revoked below if the role exists).
- Account and studio deletion: `ON DELETE CASCADE` from `organization`; `created_by`
  is `SET NULL`, so a person leaving does not delete the studio's connection.
- Back office and worker: nothing. They never see a key, not even sealed.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "0172"
down_revision = "0171"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "lightwake_connections"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
_WANTED = {"SELECT", "INSERT", "UPDATE", "DELETE"}


def _held(conn: sa.Connection, role: str) -> set[str]:
    return {
        p
        for p in _ALL
        if conn.execute(
            sa.text("SELECT has_table_privilege(:r, :t, :p)"),
            {"r": role, "t": f"public.{_TABLE}", "p": p},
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
        sa.Column("id", sa.dialects.postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sealed", sa.LargeBinary(), nullable=False),
        sa.Column("kek_version", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("last4", sa.String(4), nullable=False),
        sa.Column("workspace_name", sa.String(120), server_default=sa.text("''"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("created_by", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", name="uq_lightwake_connections_tenant"),
        sa.CheckConstraint(
            "status IN ('valid', 'invalid', 'unchecked')", name="ck_lightwake_connections_status"
        ),
    )

    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY lightwake_connections_isolation ON {_TABLE} "
        "USING (tenant_id = app_current_tenant()) "
        "WITH CHECK (tenant_id = app_current_tenant())"
    )

    op.execute(f"REVOKE ALL ON {_TABLE} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {_TABLE} TO {_APP_ROLE}")
    held = _held(conn, _APP_ROLE)
    if held != _WANTED:
        raise RuntimeError(
            f"0172: {_APP_ROLE} holds {sorted(held)} on {_TABLE}, expected {sorted(_WANTED)}"
        )

    if _role_exists(conn, _AGENT_ROLE):
        op.execute(f"REVOKE ALL ON {_TABLE} FROM {_AGENT_ROLE}")
        agent_held = _held(conn, _AGENT_ROLE)
        if agent_held:
            raise RuntimeError(f"0172: {_AGENT_ROLE} can {sorted(agent_held)} on {_TABLE}")


def downgrade() -> None:
    op.drop_table(_TABLE)
