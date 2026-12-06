# SPDX-License-Identifier: AGPL-3.0-or-later
"""The panel keeps the platform assistant's transcript. Owner's decision, 2026-09-17.

«La guarda el panel en Postgres» — so this agent, like the studio's, keeps nothing
between turns and any replica answers any turn. The split is ADR-057's, one floor
up: the process that runs the loop is not the process that owns the record.

## Which class of data this is, because it is a new one

`CLAUDE.md` names four frontiers: the tenant, the AUTHOR, reference data, and
whoever holds a token. **This is none of them.** A platform conversation has no
`tenant_id` by definition — its content crosses every tenant — and its author is an
address on an allowlist that deliberately lives OUTSIDE the database
(`backoffice/auth.py`: «a role in the database would be editable by anyone who ever
gets a write primitive against `member` or `user`»).

So the frontier is the one the back office already has: **the only role that can
read these tables is the owner, and `aerset_app` is explicitly denied.** That
denial is not automatic and this is the trap it avoids — the `ALTER DEFAULT
PRIVILEGES` of migration 0026 gives `aerset_app` full DML on every table the
owner creates afterwards, so a new table is born reachable from the pod that faces
the internet unless somebody revokes it. Read back below.

## No RLS, and that is a decision rather than an omission

The only reader is the owner role, so a policy would have nothing to separate —
and `FORCE` binds the owner, which is the trap this repository has recorded more
than a dozen times: the panel would read **zero rows with no error**. What replaces
it is the absence of any privilege for anybody else, which fails LOUDLY
(`permission denied`) instead of silently. Registered in
`test_reference_data_is_read_only.py::NOT_REFERENCE_WITH_REASON`.

Revision ID: 0133
Revises: 0132
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0133"
down_revision = "0132"
branch_labels = None
depends_on = None

_TABLES = ("agent_admin_sessions", "agent_admin_messages", "agent_admin_proposals")
_APP_ROLE = "aerset_app"


def upgrade() -> None:
    conn = op.get_bind()

    op.execute(
        """
        CREATE TABLE agent_admin_sessions (
            id            uuid PRIMARY KEY DEFAULT uuidv7(),
            admin_email   text NOT NULL,
            title         text NOT NULL DEFAULT '',
            created_at    timestamptz NOT NULL DEFAULT now(),
            updated_at    timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    # Ordered by «what I used last», which is what a list of conversations is for.
    op.execute(
        "CREATE INDEX ix_agent_admin_sessions_admin "
        "ON agent_admin_sessions (admin_email, updated_at DESC)"
    )

    op.execute(
        """
        CREATE TABLE agent_admin_messages (
            id          uuid PRIMARY KEY DEFAULT uuidv7(),
            session_id  uuid NOT NULL REFERENCES agent_admin_sessions(id) ON DELETE CASCADE,
            role        text NOT NULL CHECK (role IN ('admin', 'assistant')),
            content     text NOT NULL,
            created_at  timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    # `id` in the sort key and not just `created_at`: `now()` is the TRANSACTION
    # timestamp, so the question and the answer written together TIE to the
    # microsecond — and a tie has no order. That is the bug that fed the studio
    # assistant «answer, then question» and made it answer twice. `uuidv7()` is
    # generated per ROW, so it orders by real insertion.
    op.execute(
        "CREATE INDEX ix_agent_admin_messages_session "
        "ON agent_admin_messages (session_id, created_at, id)"
    )

    op.execute(
        """
        CREATE TABLE agent_admin_proposals (
            id           uuid PRIMARY KEY DEFAULT uuidv7(),
            session_id   uuid NOT NULL REFERENCES agent_admin_sessions(id) ON DELETE CASCADE,
            message_id   uuid REFERENCES agent_admin_messages(id) ON DELETE SET NULL,
            action       text NOT NULL,
            arguments    jsonb NOT NULL DEFAULT '{}'::jsonb,
            draft        text NOT NULL DEFAULT '',
            created_at   timestamptz NOT NULL DEFAULT now(),
            -- Who pressed it and when. NULL means «still waiting», which is the
            -- ordinary state: a proposal is not an action.
            executed_at  timestamptz,
            executed_by  text
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_agent_admin_proposals_session "
        "ON agent_admin_proposals (session_id, created_at, id)"
    )

    # --- the denial that does not happen by itself ---------------------------
    for table in _TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM {_APP_ROLE}")

    # --- read back, because a REVOKE that removes nothing is not an error -----
    leftover = conn.execute(
        sa.text(
            "SELECT table_name, string_agg(DISTINCT privilege_type, ',' ORDER BY privilege_type) "
            "FROM information_schema.table_privileges "
            "WHERE grantee = :r AND table_name = ANY(:t) GROUP BY table_name"
        ),
        {"r": _APP_ROLE, "t": list(_TABLES)},
    ).all()
    if leftover:
        raise RuntimeError(
            f"0133: {_APP_ROLE} conserva privilegios sobre la transcripcion de plataforma: {leftover}"
        )
    print(f"0133: tres tablas creadas; {_APP_ROLE} no tiene NINGUN privilegio sobre ellas.")


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
