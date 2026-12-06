# SPDX-License-Identifier: AGPL-3.0-or-later
"""Regulatory corpus: documents and their embedded chunks.

Platform reference data, like `permit_rules` and `protected_areas`: one shared
corpus of AESA/MITECO/UAS material maintained by Aerset, not per-tenant. So no
`tenant_id` and no RLS — the application role gets SELECT (the agent runs
similarity queries), and the ingesting worker writes as the owner.

The embedding dimension is fixed to 1024, which is bge-m3 — the self-hosted
multilingual model chosen for Spanish legal text. Fixing the dimension is a
real commitment: changing the embedding model means re-embedding the whole
corpus, because vectors from a different model are not comparable. That is
inherent to any vector store, not a limitation of this schema.

The agent's *generation* uses Gemini; only the vectors are self-hosted. This
migration is about storage and retrieval, which are model-agnostic beyond the
dimension.

Revision ID: 0003
Revises: 0002
Create Date: 2026-07-22
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

EMBEDDING_DIM = 1024  # bge-m3


def upgrade() -> None:
    op.create_table(
        "corpus_documents",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # AESA, MITECO, ENAIRE, EASA... — where the material comes from.
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("url", sa.Text),
        # A1_A3, STS_01, STS_02, A2, GUIDE, RD... — used to filter retrieval and
        # to cite precisely ("según la STS-01, apartado …").
        sa.Column("doc_type", sa.String(40)),
        sa.Column("published_date", sa.Date),
        # Attribution and freshness, shown with every answer the agent gives.
        sa.Column("vintage", sa.String(20)),
        # Skip re-ingesting a document whose bytes have not changed.
        sa.Column("checksum", sa.String(64)),
        sa.Column("lang", sa.String(5), server_default="es"),
        sa.Column("attributes", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("source", "url"),
    )
    op.create_index("idx_corpus_documents_source", "corpus_documents", ["source"])

    op.create_table(
        "corpus_chunks",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "document_id",
            UUID(as_uuid=True),
            sa.ForeignKey("corpus_documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Position within the document, so retrieved fragments can be shown in
        # reading order and neighbouring chunks fetched for context.
        sa.Column("ordinal", sa.Integer, nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("token_count", sa.Integer),
        sa.Column("embedding", Vector(EMBEDDING_DIM)),
        # Section heading, page, article number — whatever the extractor found,
        # used to make a citation precise.
        sa.Column("metadata", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("document_id", "ordinal"),
    )
    op.create_index("idx_corpus_chunks_document", "corpus_chunks", ["document_id"])

    # HNSW with cosine distance: bge-m3 vectors are compared by cosine, and HNSW
    # is the right index for a corpus that is read far more than it is written.
    # `vector_cosine_ops` must match the operator the query uses (`<=>`).
    op.execute(
        "CREATE INDEX idx_corpus_chunks_embedding ON corpus_chunks "
        "USING hnsw (embedding vector_cosine_ops)"
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT SELECT ON corpus_documents, corpus_chunks TO aerset_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.drop_table("corpus_chunks")
    op.drop_table("corpus_documents")
