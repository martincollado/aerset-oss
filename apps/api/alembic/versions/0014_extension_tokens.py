# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tokens for the browser extension, so it stops depending on a session cookie.

The extension talks to Aerset from drones.ses.mir.es, which is cross-site. The
Better Auth session cookie is SameSite=Lax and simply will not travel there, so
in production the extension would get a 401. Relaxing that cookie to
SameSite=None would fix the extension by weakening every other request on the
platform — a bad trade for a convenience feature.

A bearer token the user grants once is the standard answer: it is scoped to that
extension, revocable on its own, and changes nothing about how the web app
authenticates.

ONLY THE HASH IS STORED. A leaked database must not yield working credentials,
and the plaintext is shown exactly once, at creation.

NO ROW-LEVEL SECURITY HERE, and that is deliberate rather than an oversight.
The lookup that validates a token is what ESTABLISHES the tenant context, so a
policy keyed on `app_current_tenant()` would evaluate before there is a tenant
and return zero rows — every token would read as invalid. This is exactly why
Better Auth's own `session`, `user` and `member` tables sit outside RLS too.
Isolation for the management endpoints is enforced by an explicit
`WHERE tenant_id = :principal` in the queries, as it is for those tables.

SUPERSEDED BY MIGRATION 0060 (2026-08-11, issue #151). The reasoning above is
correct and unchanged; the conclusion drawn from it was not. Leaving the table
outside RLS made this the ONE tenant-keyed table where a forgotten
`WHERE tenant_id` returned everybody's rows instead of zero — the inverse of
what the rest of the product guarantees — and nothing said so. 0060 keeps the
validation lookup out of the policy by moving it into a SECURITY DEFINER
function (`app_use_extension_token`) instead of by leaving the door off the
table, and the management endpoints are now backstopped like everything else.
The comparison with Better Auth's tables does not carry: those have no
`tenant_id` column, and in this repository that word means "RLS boundary".

Revision ID: 0014
Revises: 0013
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "extension_tokens",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        # SHA-256 of the token. Never the token itself.
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False, server_default="Extensión"),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("extension_tokens")
