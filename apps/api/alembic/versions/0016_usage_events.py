# SPDX-License-Identifier: AGPL-3.0-or-later
"""Usage events: the counter behind the metered AI features.

The agent and storyboard generation are billed per call and capped per month, so
something has to record each call. Documents already are that record for OCR
(one row per extraction), but a briefing leaves no trace of its own — so this
table is the ledger for the actions that would otherwise be invisible.

One row per metered action: `kind` says which (`agent_query`, `storyboard`),
`created_at` is what the monthly window counts against, `ref_id` optionally
points at the shoot or project it belonged to. It is append-only in practice;
nothing updates a usage row.

Standard tenant-table isolation — ENABLE + FORCE + the `tenant_isolation`
policy. A tenant counting another tenant's usage would be both a billing leak
and a privacy one, so RLS is not optional here.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "usage_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("kind", sa.String(40), nullable=False),
        # The shoot/project the action was about, kept for support and analytics.
        # No FK: the event outlives the thing it referred to on purpose — deleting
        # a shoot must not erase the record that a paid call was made.
        sa.Column("ref_id", UUID(as_uuid=True)),
    )
    # The monthly quota query is (tenant, kind, created_at >= month-start); this
    # index is exactly that access path.
    op.create_index("ix_usage_events_month", "usage_events", ["tenant_id", "kind", "created_at"])

    op.execute('ALTER TABLE "usage_events" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "usage_events" FORCE ROW LEVEL SECURITY')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "usage_events"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )


def downgrade() -> None:
    op.execute('ALTER TABLE IF EXISTS "usage_events" DISABLE ROW LEVEL SECURITY')
    op.drop_index("ix_usage_events_month", table_name="usage_events")
    op.drop_table("usage_events")
