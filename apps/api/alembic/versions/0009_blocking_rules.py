# SPDX-License-Identifier: AGPL-3.0-or-later
"""Class marking on tenant equipment, and blocking rules.

Two additions that let the engine say "this cannot be flown here", not just
"file this paperwork". A drone with no EASA class marking that weighs 250 g or
more cannot legally operate in an urban environment in the open category, and
until now the platform happily produced a permit checklist for exactly that.

- equipment.eas_class: the marking the aircraft actually carries. The reference
  catalogue already knows it; tenant equipment did not. 'LEGACY' means the
  aircraft explicitly has no marking; NULL means nobody recorded it yet, which
  is not the same thing and must not be treated as legacy.
- permit_rules.blocking: a rule that is an impediment rather than a procedure.

Revision ID: 0009
Revises: 0008
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("equipment", sa.Column("eas_class", sa.String(10), nullable=True))
    op.add_column(
        "permit_rules",
        sa.Column("blocking", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("permit_rules", "blocking")
    op.drop_column("equipment", "eas_class")
