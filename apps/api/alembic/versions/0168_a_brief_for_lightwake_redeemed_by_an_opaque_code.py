# SPDX-License-Identifier: AGPL-3.0-or-later
"""A brief for Lightwake, redeemed by an opaque code: `lightwake_handoffs` (issue #615).

Revision ID: 0168
Revises: 0167

«Pensar ideas en Lightwake» (F5a, the owner's decision D10): from a shoot or a
project the studio opens a NEW project in Lightwake with the place, the date, the
drone and the briefing's restrictions already filled in.

## Why a row and a code, and not a payload in the URL

A payload in the address leaves the place, the coordinates and the date in the
browser history, in every access log on the way and in the `Referer` of whatever
that page loads next. A signed payload would also need a secret shared by both
products, which is a new secret in two clusters. So the URL carries only a code,
256 bits from `secrets`, and Lightwake's SERVER redeems it against this API.

Only the SHA-256 of the code is stored (the share link's rule, 0109): a copy of the
database must not turn into a list of working links. The brief is frozen when the
button is pressed, built on the server from an allow-list of columns — the client,
the crew, the operator and the free notes are never in it.

## RLS: ENABLE and deliberately NOT FORCE (the `api_keys` decision)

«Whose is THIS code?» runs before there is a tenant context, so it goes through
`app_lightwake_handoff_by_code(hash)`, a `SECURITY DEFINER` function that applies
the window itself and answers only the brief. With FORCE the owner would see zero
rows and the function would answer «nothing» to every live code, with no error.
Written in `NO_FORCE_WITH_REASON` of `test_tenant_isolation.py`.

## Who reads this table (the rule «al encender RLS, ¿quién más lee?»)

- `aerset_app` (the API): INSERT when the button is pressed, SELECT of its own
  rows under the policy, DELETE of its own expired rows (opportunistic sweep).
- `app_lightwake_handoff_by_code()`: the definer, as owner, across tenants by design.
- Account and studio deletion: `ON DELETE CASCADE` on `organization` and `user`.
- `aerset_agent`: nothing (its tables are a written list, 0129).
- The worker and the back office: nothing.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0168"
down_revision = "0167"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "lightwake_handoffs"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_APP_NEEDS = {"SELECT", "INSERT", "DELETE"}
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

_BY_CODE = """
CREATE FUNCTION app_lightwake_handoff_by_code(p_hash text)
RETURNS TABLE (brief jsonb)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
    SELECT h.brief
      FROM public.lightwake_handoffs h
     WHERE h.code_hash = p_hash
       AND h.expires_at > now()
$$
"""

_POLICY = """
CREATE POLICY lightwake_handoffs_isolation ON lightwake_handoffs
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
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("brief", postgresql.JSONB(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("code_hash", name="uq_lightwake_handoffs_code_hash"),
    )
    op.create_index("ix_lightwake_handoffs_tenant_id", _TABLE, ["tenant_id"])

    op.execute(_BY_CODE)
    # EXECUTE goes to PUBLIC by default; a definer over the brief of a studio open to
    # PUBLIC is worse than no RLS at all (0060).
    op.execute("REVOKE ALL ON FUNCTION app_lightwake_handoff_by_code(text) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION app_lightwake_handoff_by_code(text) TO {_APP_ROLE}")

    op.execute(f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(_POLICY)

    op.execute(f"REVOKE ALL ON {_TABLE} FROM {_APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, DELETE ON {_TABLE} TO {_APP_ROLE}")
    held = _held(conn, _APP_ROLE)
    if held != _APP_NEEDS:
        raise RuntimeError(
            f"0168: {_APP_ROLE} holds {sorted(held)} on {_TABLE}, expected {sorted(_APP_NEEDS)}."
        )

    agent_held: set[str] = set()
    if _role_exists(conn, _AGENT_ROLE):
        op.execute(f"REVOKE ALL ON {_TABLE} FROM {_AGENT_ROLE}")
        agent_held = _held(conn, _AGENT_ROLE)
        if agent_held:
            raise RuntimeError(
                f"0168: {_AGENT_ROLE} can {sorted(agent_held)} on {_TABLE}; the agent's "
                "tables are a written list (0129) and this is not on it."
            )

    print(
        f"0168: {_TABLE} created (ENABLE, not FORCE; tenant policy); "
        f"{_APP_ROLE} can {sorted(held)}; {_AGENT_ROLE} can {sorted(agent_held) or 'nothing'}."
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_lightwake_handoff_by_code(text)")
    op.drop_table(_TABLE)
