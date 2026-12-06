# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operation details (shoots) and CC.AA. (locations) for the MIR communication.

The Ministerio del Interior communication asks for the flight time window, the
maximum height and the type of operation (VLOS/EVLOS/BVLOS) — all per operation,
so they extend shoots. It also asks for the affected autonomous community, which
is a property of the place, so it extends locations. All new nullable columns on
tenant-scoped tables already under RLS; the app role's DML comes from the default
privileges granted at bootstrap, so no explicit GRANT is needed (unlike the
column-restricted tenant_settings).

Revision ID: 0007
Revises: 0006
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_SHOOT_COLS = [
    ("start_time", sa.Time()),
    ("end_time", sa.Time()),
    ("max_height_m", sa.Integer()),
    ("operation_type", sa.String(10)),
]


def upgrade() -> None:
    for name, type_ in _SHOOT_COLS:
        op.add_column("shoots", sa.Column(name, type_, nullable=True))
    op.add_column("locations", sa.Column("region", sa.String(100), nullable=True))


def downgrade() -> None:
    op.drop_column("locations", "region")
    for name, _ in _SHOOT_COLS:
        op.drop_column("shoots", name)
