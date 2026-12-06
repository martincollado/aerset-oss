# SPDX-License-Identifier: AGPL-3.0-or-later
"""In-app notifications, so an expiry finds the operator instead of waiting.

The documents page already shows what expires, but only if you open it. This
table is what a scheduled job writes to, so the warning is waiting on the panel
the next time the operator logs in — and later, so an email sender has something
to read.

`dedupe_key` is the important column. A daily job that inserts a row per run
turns into noise within a week, and noise is how a real warning gets ignored.
One row per (tenant, subject, stage) means the job is idempotent: re-running it
updates nothing and creates nothing.

Revision ID: 0013
Revises: 0012
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notifications",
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
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False, server_default="INFO"),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("body", sa.Text()),
        # Deep link into the studio, so the notification is actionable.
        sa.Column("href", sa.String(300)),
        # One row per subject and stage: re-running the job must not pile up.
        sa.Column("dedupe_key", sa.String(200), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_notifications_dedupe"),
    )
    op.create_index("ix_notifications_unread", "notifications", ["tenant_id", "read_at"])

    op.execute('ALTER TABLE "notifications" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "notifications" FORCE ROW LEVEL SECURITY')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "notifications"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )


def downgrade() -> None:
    op.drop_index("ix_notifications_unread", table_name="notifications")
    op.drop_table("notifications")
