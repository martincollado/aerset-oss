# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vertical floor of the aeronautical UAS zones, per location.

A UAS geographical zone is a volume, not a footprint: ENAIRE publishes CTR
Santander as 60-305 m AGL and the Seve Ballesteros aerodrome zone as 45-900 m
AGL, so a flight capped below those floors is not inside them and does not need
the coordination. Modelling the zone as a flat boolean over-restricts, which
ADR-012 called out. The floors differ per place, so they are location data.

NULL means unknown and keeps the zone applicable — the lookup fails closed.

Revision ID: 0008
Revises: 0007
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

_COLS = ["ctr_floor_m", "aerodrome_floor_m"]


def upgrade() -> None:
    for name in _COLS:
        op.add_column("locations", sa.Column(name, sa.Integer(), nullable=True))


def downgrade() -> None:
    for name in _COLS:
        op.drop_column("locations", name)
