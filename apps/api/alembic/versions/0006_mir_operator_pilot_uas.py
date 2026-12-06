# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operator + default pilot (tenant_settings) and UAS technical fields (equipment).

Everything the Ministerio del Interior communication form needs that Aerset did
not yet model. Operator identity and a default pilot are one-per-tenant, so they
live on tenant_settings (already 1:1 with the tenant). The UAS technical fields
are per drone, so they extend equipment. Both tables are tenant-scoped and stay
under RLS; these are just new nullable columns.

Revision ID: 0006
Revises: 0005
Create Date: 2026-07-23
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# (name, type) — operator + default-pilot fields on tenant_settings.
_SETTINGS_COLS = [
    ("op_doc_type", sa.String(8)),
    ("op_doc_number", sa.String(30)),
    ("op_legal_name", sa.String(200)),
    ("op_first_surname", sa.String(100)),
    ("op_second_surname", sa.String(100)),
    ("op_address", sa.String(255)),
    ("op_province", sa.String(100)),
    ("op_city", sa.String(100)),
    ("op_postal_code", sa.String(10)),
    ("op_phone", sa.String(30)),
    ("op_registration_number", sa.String(60)),
    ("pil_doc_type", sa.String(8)),
    ("pil_doc_number", sa.String(30)),
    ("pil_first_name", sa.String(100)),
    ("pil_first_surname", sa.String(100)),
    ("pil_second_surname", sa.String(100)),
    ("pil_phone", sa.String(30)),
    ("pil_email", sa.String(255)),
    ("pil_competency_cert", sa.String(120)),
    ("pil_training_accreditation", sa.String(120)),
    ("pil_insurance_policy", sa.String(120)),
    ("pil_insurer", sa.String(120)),
    ("pil_insurance_valid_until", sa.Date()),
]

# UAS technical fields the MIR form requires, per drone.
_EQUIPMENT_COLS = [
    ("registration", sa.String(60)),  # matrícula
    ("autonomy_min", sa.Integer()),
    ("autopilot", sa.String(60)),
    ("radio_band", sa.String(60)),
    ("color", sa.String(60)),
    ("lights", sa.String(60)),
    ("payload", sa.String(120)),
    ("vhf", sa.String(60)),
    ("transponder_s", sa.String(60)),
    ("emergency_equipment", sa.String(120)),
    ("forward_vision", sa.String(120)),
]


def upgrade() -> None:
    for name, type_ in _SETTINGS_COLS:
        op.add_column("tenant_settings", sa.Column(name, type_, nullable=True))
    for name, type_ in _EQUIPMENT_COLS:
        op.add_column("equipment", sa.Column(name, type_, nullable=True))

    # tenant_settings has COLUMN-LEVEL grants (plan/Stripe columns are revoked
    # from the app role on purpose), so the app role can only update the columns
    # explicitly granted. Grant UPDATE on the new operator/pilot columns, or the
    # settings endpoint gets "permission denied for table tenant_settings".
    settings_cols = ", ".join(name for name, _ in _SETTINGS_COLS)
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aerset_app') THEN
                GRANT UPDATE ({settings_cols}) ON tenant_settings TO aerset_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    for name, _ in _EQUIPMENT_COLS:
        op.drop_column("equipment", name)
    for name, _ in _SETTINGS_COLS:
        op.drop_column("tenant_settings", name)
