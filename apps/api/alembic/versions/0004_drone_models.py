# SPDX-License-Identifier: AGPL-3.0-or-later
"""Drone model reference catalog.

`drone_models` is platform reference data, like `permit_rules` and
`protected_areas`: one shared copy the platform maintains, no `tenant_id`, no
RLS policy — the app role gets SELECT only. It maps a drone model to its
manufacturer weight and EASA class so the equipment form can autofill the weight
the permit engine keys on. The rows are seeded by scripts/seed.py (owner role),
from manufacturer specs, each with source_url + reviewed_at.

Revision ID: 0004
Revises: 0003
Create Date: 2026-07-23
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drone_models",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("brand", sa.String(100), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("weight_g", sa.Integer, nullable=False),
        sa.Column("eas_class", sa.String(8), nullable=True),
        sa.Column("max_speed_ms", sa.Integer, nullable=True),
        sa.Column("has_camera", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("notes", sa.Text, nullable=True),
        sa.Column("source_url", sa.Text, nullable=True),
        sa.Column("reviewed_at", sa.Date, nullable=True),
        sa.Column("sort", sa.Integer, nullable=False, server_default=sa.text("100")),
        sa.UniqueConstraint("brand", "model", name="uq_drone_models_brand_model"),
    )

    # Read-only for the application role. The catalog is maintained by the owner
    # (seed.py), the same shape as protected_areas.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT SELECT ON drone_models TO aerset_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.drop_table("drone_models")
