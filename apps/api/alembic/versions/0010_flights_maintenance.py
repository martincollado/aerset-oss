# SPDX-License-Identifier: AGPL-3.0-or-later
"""Flight log, maintenance log, and equipment that belongs to other equipment.

Three related additions:

- `flights`: the shoot as EXECUTED, versus the shoot as planned. `shoot_id` is
  nullable on purpose — test flights, practice and re-shoots are real flights,
  and forcing an invented shoot on them is how a flight log stops being filled.
- `maintenance_logs`: per aircraft. Accumulated hours come from the flight log
  rather than being typed, and the next service can be due by date, by hours or
  both, whichever arrives first.
- `equipment.parent_id`: the controller and the batteries belong to a drone.
  A self-reference rather than a new table, so nothing existing changes.

Both new tables are tenant data and get ENABLE + FORCE RLS with the same
tenant_isolation policy as every other domain table. Adding a tenant table
without it is the failure this project treats as catastrophic.

Revision ID: 0010
Revises: 0009
Create Date: 2026-07-24
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_NEW_TENANT_TABLES = ["flights", "maintenance_logs"]


def _tenant_columns() -> list[sa.Column]:
    return [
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
    ]


def upgrade() -> None:
    op.create_table(
        "flights",
        *_tenant_columns(),
        sa.Column(
            "equipment_id",
            UUID(as_uuid=True),
            sa.ForeignKey("equipment.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        # Optional: not every flight belongs to a planned shoot.
        sa.Column("shoot_id", UUID(as_uuid=True), sa.ForeignKey("shoots.id", ondelete="SET NULL")),
        sa.Column(
            "location_id", UUID(as_uuid=True), sa.ForeignKey("locations.id", ondelete="SET NULL")
        ),
        sa.Column("flown_on", sa.Date(), nullable=False),
        # Free text so a quick test flight does not require creating a location.
        sa.Column("place", sa.String(200)),
        sa.Column("start_time", sa.Time()),
        sa.Column("end_time", sa.Time()),
        # Derived from start/end when both are known, but overridable: operators
        # often read the real airborne time off the battery, not the clock.
        sa.Column("duration_min", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("activity", sa.String(200)),
        sa.Column("pilot_name", sa.String(200)),
        sa.Column("notes", sa.Text()),
    )
    op.create_index("ix_flights_equipment", "flights", ["tenant_id", "equipment_id", "flown_on"])

    op.create_table(
        "maintenance_logs",
        *_tenant_columns(),
        sa.Column(
            "equipment_id",
            UUID(as_uuid=True),
            sa.ForeignKey("equipment.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("performed_on", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(60)),
        # Snapshot of accumulated flight minutes at the time of the service, so
        # the record still means something after more flights are logged.
        sa.Column("total_minutes_at", sa.Integer()),
        sa.Column("tasks", sa.Text()),
        sa.Column("next_due_date", sa.Date()),
        sa.Column("next_due_minutes", sa.Integer()),
        sa.Column("performed_by", sa.String(200)),
        sa.Column("released_by", sa.String(200)),
        sa.Column("notes", sa.Text()),
    )
    op.create_index(
        "ix_maintenance_equipment",
        "maintenance_logs",
        ["tenant_id", "equipment_id", "performed_on"],
    )

    op.add_column(
        "equipment",
        sa.Column(
            "parent_id", UUID(as_uuid=True), sa.ForeignKey("equipment.id", ondelete="SET NULL")
        ),
    )

    for table in _NEW_TENANT_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON "{table}"
            USING (tenant_id = app_current_tenant())
            WITH CHECK (tenant_id = app_current_tenant())
            """
        )


def downgrade() -> None:
    op.drop_column("equipment", "parent_id")
    op.drop_index("ix_maintenance_equipment", table_name="maintenance_logs")
    op.drop_table("maintenance_logs")
    op.drop_index("ix_flights_equipment", table_name="flights")
    op.drop_table("flights")
