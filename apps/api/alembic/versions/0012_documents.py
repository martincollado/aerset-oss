# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operator documents, with the expiry dates that actually cause trouble.

The platform already stored the certificate NUMBERS on tenant_settings (pilot
competency, insurance policy, insurer, validity). What it could not do was hold
the document itself, or warn before one expired — and an expired insurance found
on the morning of a shoot is the failure this table exists to prevent.

Categories follow what the sector actually files: pilot paperwork (operator
registration, qualifications, insurance) and flight permissions (STS operational
declarations, requests to the Ministry of the Interior, EAROs).

Bytes do NOT live here. The row holds a `storage_key`; the object lives in the
configured storage backend (local disk in development, GCS in production), so
this table stays small and swapping the backend does not touch the schema.

`expires_on` is deliberately nullable and deliberately editable: it can be typed
by the operator or suggested by OCR, and a suggestion the operator has not
confirmed is not a fact — `ocr_status` records which it is.

Revision ID: 0012
Revises: 0011
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "documents",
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
        sa.Column("category", sa.String(30), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        # Optional owner: a qualification belongs to a pilot, an airworthiness
        # record to an aircraft. Both nullable — most documents are neither.
        sa.Column(
            "equipment_id", UUID(as_uuid=True), sa.ForeignKey("equipment.id", ondelete="SET NULL")
        ),
        sa.Column("holder", sa.String(200)),
        sa.Column("doc_number", sa.String(120)),
        sa.Column("issued_on", sa.Date()),
        sa.Column("expires_on", sa.Date(), index=True),
        # Where the bytes are, in the configured backend. Never a local path in
        # production, never a URL: the backend resolves it.
        sa.Column("storage_key", sa.String(500), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120)),
        sa.Column("size_bytes", sa.Integer()),
        # PENDING / DONE / FAILED / SKIPPED. A failure must never block an
        # upload: the document is the point, the extraction is a convenience.
        sa.Column("ocr_status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("ocr_extracted", JSONB()),
        # True once a human has accepted the dates. Until then they are a
        # suggestion, and the UI has to say so.
        sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("notes", sa.Text()),
    )
    op.create_index("ix_documents_expiry", "documents", ["tenant_id", "expires_on"])

    op.execute('ALTER TABLE "documents" ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE "documents" FORCE ROW LEVEL SECURITY')
    op.execute(
        """
        CREATE POLICY tenant_isolation ON "documents"
        USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )


def downgrade() -> None:
    op.drop_index("ix_documents_expiry", table_name="documents")
    op.drop_table("documents")
