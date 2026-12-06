# SPDX-License-Identifier: AGPL-3.0-or-later
"""Generalise the drone catalog to an equipment catalog.

The reference catalog now holds cameras and gimbals too (DJI Osmo Action /
Pocket, etc.), not only drones, so the equipment form can autofill weight for
any gear. Same table, renamed; `eas_class` stays but is NULL for anything that
is not a drone. The app-role SELECT grant follows the table rename.

Revision ID: 0005
Revises: 0004
Create Date: 2026-07-23
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.rename_table("drone_models", "equipment_models")
    op.execute(
        "ALTER TABLE equipment_models "
        "RENAME CONSTRAINT uq_drone_models_brand_model TO uq_equipment_models_brand_model"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE equipment_models "
        "RENAME CONSTRAINT uq_equipment_models_brand_model TO uq_drone_models_brand_model"
    )
    op.rename_table("equipment_models", "drone_models")
