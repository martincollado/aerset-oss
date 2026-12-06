# SPDX-License-Identifier: AGPL-3.0-or-later
"""Conversations with the assistant.

TENANT DATA, with the same treatment as every other tenant table: `tenant_id`,
ENABLE **and** FORCE row level security, policy on `app_current_tenant()`. A
transcript is among the most sensitive things here — it contains what an
operator asked about their own shoots, their licences and their gaps — so it
gets the strongest isolation the codebase has, not a weaker one because it is
"just chat".

`tool_calls` keeps what the assistant actually consulted. That is not telemetry:
this product answers compliance questions, and an answer nobody can audit is one
nobody should act on. Being able to reopen a three-month-old reply and see which
tools ran with which arguments is what makes the assistant reviewable rather
than merely persuasive.

`used_shared_only` records whether a turn touched tenant data at all. It makes
"did the assistant read my private data to answer this?" a query rather than an
archaeology exercise — and it is the field that would expose a regression in the
tool boundary from the database side, without re-reading any code.

Retention is deliberately NOT enforced here. Deleting a transcript is a product
decision with a legal shape, and a migration that quietly dropped rows after N
days would be making it silently.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_sessions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text,
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Derived from the first question rather than asked for: nobody titles a
        # conversation before having it.
        sa.Column("title", sa.String(200), nullable=False, server_default="Consulta"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_agent_sessions_tenant", "agent_sessions", ["tenant_id", "updated_at"])

    op.create_table(
        "agent_messages",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text,
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            UUID(as_uuid=True),
            sa.ForeignKey("agent_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # `user` or `model`, matching what the generation SDK expects, so a
        # transcript can be replayed into a new turn without translation.
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        # JSON, not JSONB: this is written once and read whole, never queried
        # into. JSONB would pay a parse cost on write for nothing.
        sa.Column("tool_calls", sa.Text),
        sa.Column("used_shared_only", sa.Boolean),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("idx_agent_messages_session", "agent_messages", ["session_id", "created_at"])

    for table in ("agent_sessions", "agent_messages"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        # FORCE so the table owner is subject to the policy too. Without it the
        # isolation holds only for as long as nothing runs as the owner.
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_isolation ON {table} "
            "USING (tenant_id = app_current_tenant()) "
            "WITH CHECK (tenant_id = app_current_tenant())"
        )
        op.execute(
            f"""
            DO $$
            BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                    GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO aerset_app;
                END IF;
            END
            $$;
            """
        )


def downgrade() -> None:
    op.drop_table("agent_messages")
    op.drop_table("agent_sessions")
