# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Rodando» is switched on PER ACCOUNT, from the panel: `user_features` (issue #341).

Revision ID: 0149
Revises: 0148

The live view of a shoot is experimental and the owner wants to open it to one
person at a time, from the back office. That is a switch per ACCOUNT — not per
studio (two pilots of one studio are two decisions) and not per plan (it is not a
capability anybody buys yet).

## A table of its own, and NOT a column of `"user"`

`"user"` is Better Auth's table and the house rule is ONE writer per column
(migrations 0082 and 0096: Node writes it, Python reads). This switch is written by
the PANEL (`apps/backoffice-api`, Python, as the owner role), so a column there
would be a second writer on Better Auth's row — the drift 0096 names. A row per
enabled feature keeps the two writers on two tables.

- **A row means «on», and switching it off DELETES it.** No soft state: «who
  switched it on and when» is the row itself (`enabled_by`, `enabled_at`), and a
  switched-off row carries nothing a screen would read. `ON DELETE CASCADE` from the
  account: a deleted person has no features.
- **`feature` is a closed vocabulary with a `CHECK`**, today one value, `live_mode`,
  written three times — `aerset_domain/user_features.py::FEATURES`, the literal
  below and the panel's screen — and crossed by `test_user_features.py`.

## Who reads it, enumerated BEFORE enabling RLS (the #151 question)

- **The API**, as `aerset_app`, to answer `/v1/me.live_mode` and to refuse the
  live routes with 403 `live.not_enabled`. It reads ONE row: its own. So RLS
  `ENABLE` with a SELECT policy `user_id = app_current_user()`, and the route binds
  `app.user_id` first (`community/context.py::set_user_context`). A forgotten
  context is zero rows, i.e. «not enabled» — the side that fails closed.
- **The panel**, as the OWNER, lists every account with its switch and writes it.
  That read crosses people BY DEFINITION, so the table is `ENABLE` and deliberately
  **NOT `FORCE`**: `FORCE` binds the owner too, and it would answer the panel zero
  rows with no error — the trap this repository has recorded thirteen times. Same
  judgement, same wording, as `extension_tokens` (0060): written in
  `test_tenant_isolation.py::NO_FORCE_WITH_REASON`.
- **The worker, the agent and the MCP**: none. The agent's role holds NOTHING,
  read back below.

## Grants, narrowed and READ BACK

0026's default privileges hand `aerset_app` the four verbs on every new table.
The app reads and never writes a switch (a person must not switch themself on), so
it holds exactly `{SELECT}`; `has_table_privilege` reads it back because a `REVOKE`
that removes nothing is not an error (0100).
"""

import sqlalchemy as sa
from alembic import op

revision = "0149"
down_revision = "0148"
branch_labels = None
depends_on = None

_TABLE = "user_features"
_APP_ROLE = "aerset_app"
_AGENT_ROLE = "aerset_agent"
_APP_NEEDS = {"SELECT"}
_ALL = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

#: THE SAME LIST as `aerset_domain/user_features.py::FEATURES`, crossed by
#: `test_user_features.py` — a migration imports from neither. A plain tuple, read
#: as a literal by that test.
_VOCABULARY = ("live_mode",)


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
    values = ", ".join(f"'{v}'" for v in _VOCABULARY)
    op.create_table(
        _TABLE,
        sa.Column(
            "user_id",
            sa.Text(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("feature", sa.Text(), nullable=False),
        sa.Column(
            "enabled_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # The panel's address of whoever pressed the switch: the trace of who opened
        # an experimental view to whom, like `studio_invite.invited_by`.
        sa.Column("enabled_by", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "feature", name="pk_user_features"),
        sa.CheckConstraint(f"feature IN ({values})", name="ck_user_features_feature"),
        sa.CheckConstraint(
            "length(enabled_by) BETWEEN 1 AND 320", name="ck_user_features_enabled_by"
        ),
    )

    op.execute(f'ALTER TABLE "{_TABLE}" ENABLE ROW LEVEL SECURITY')
    # NOT `FORCE`: see the header. The owner (the panel) reads across people.
    op.execute(
        f"""
        CREATE POLICY user_features_own ON "{_TABLE}"
        FOR SELECT
        USING (user_id = app_current_user())
        """
    )

    op.execute(f'REVOKE ALL ON "{_TABLE}" FROM {_APP_ROLE}')
    op.execute(f'GRANT SELECT ON "{_TABLE}" TO {_APP_ROLE}')
    held = _held(conn, _APP_ROLE)
    if held != _APP_NEEDS:
        raise RuntimeError(
            f"0149: {_APP_ROLE} holds {sorted(held)} on {_TABLE}, expected "
            f"{sorted(_APP_NEEDS)}. A write grant would let a person switch an "
            "experimental view on for themself."
        )

    agent_held: set[str] = set()
    if _role_exists(conn, _AGENT_ROLE):
        op.execute(f'REVOKE ALL ON "{_TABLE}" FROM {_AGENT_ROLE}')
        agent_held = _held(conn, _AGENT_ROLE)
        if agent_held:
            raise RuntimeError(
                f"0149: {_AGENT_ROLE} can {sorted(agent_held)} on {_TABLE}; the agent's "
                "tables are a written list (0129) and this is not on it."
            )

    print(
        f"0149: {_TABLE} created (ENABLE, not FORCE; SELECT policy on the author); "
        f"{_APP_ROLE} can {sorted(held)}; {_AGENT_ROLE} can {sorted(agent_held) or 'nothing'}."
    )


def downgrade() -> None:
    # The switches go with the table: whoever had «Rodando» on loses it, which is
    # what an experimental view going away means. Nothing else reads this table.
    op.drop_table(_TABLE)
