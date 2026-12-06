# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catalogue carries a 3D model and its credit (issue #273).

Eight columns on `equipment_models`, all nullable, because a model is the
exception and the catalogue's normal state is «no model»:

- `model_source_path` — the author's file, as uploaded from the panel.
- `model_path` — the derivative the worker made and the product serves.
- `model_status` — `queued` · `ready` · `failed`, NULL when there is no model.
- `model_error` — the reason when `failed`, in the worker's own words.
- `model_author`, `model_licence`, `model_source_url` — the CREDIT, which CC BY
  requires wherever the work is shown, so the panel refuses an upload without
  them and the API publishes them beside `has_model`.
- `model_yaw_deg` — the quarter turn a file may need so its nose points to +Z,
  chosen in the panel by looking at the viewer.

Two CHECKs make the state machine trustworthy from a screen: `ready` implies a
derivative, and a status implies a source and a credit. Reference data, no RLS:
the app role keeps `SELECT` and nothing else (migration 0100's rule), the panel
and the worker write as the owner. Nothing to backfill — no row has a model.

Revision ID: 0134
Revises: 0133
"""

from __future__ import annotations

from alembic import op

revision = "0134"
down_revision = "0133"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE equipment_models
            ADD COLUMN model_source_path text,
            ADD COLUMN model_path        text,
            ADD COLUMN model_status      text,
            ADD COLUMN model_error       text,
            ADD COLUMN model_author      text,
            ADD COLUMN model_licence     text,
            ADD COLUMN model_source_url  text,
            ADD COLUMN model_yaw_deg     smallint NOT NULL DEFAULT 0,
            ADD CONSTRAINT ck_equipment_models_model_status
                CHECK (model_status IS NULL OR model_status IN ('queued', 'ready', 'failed')),
            ADD CONSTRAINT ck_equipment_models_model_yaw
                CHECK (model_yaw_deg IN (0, 90, 180, 270)),
            -- `ready` is a promise that the derivative exists; a status at all
            -- is a promise that the source and the credit do. A screen reads
            -- `ready` and nothing else, so the database has to make it true.
            ADD CONSTRAINT ck_equipment_models_model_ready_has_path
                CHECK (model_status IS DISTINCT FROM 'ready' OR model_path IS NOT NULL),
            ADD CONSTRAINT ck_equipment_models_model_has_source_and_credit
                CHECK (
                    model_status IS NULL
                    OR (
                        model_source_path IS NOT NULL
                        AND model_author IS NOT NULL
                        AND model_licence IS NOT NULL
                        AND model_source_url IS NOT NULL
                    )
                )
        """
    )
    # Read back what the rule of 0100 requires: the app role must not have
    # gained a write on this table by the column being added. Columns inherit
    # the table's privileges, so this can only fail if somebody widened them.
    conn = op.get_bind()
    can_write = conn.exec_driver_sql(
        "SELECT has_table_privilege('aerset_app', 'equipment_models', 'UPDATE')"
    ).scalar()
    if can_write:
        raise RuntimeError(
            "aerset_app can UPDATE equipment_models: reference data must be read-only"
        )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE equipment_models
            DROP CONSTRAINT ck_equipment_models_model_has_source_and_credit,
            DROP CONSTRAINT ck_equipment_models_model_ready_has_path,
            DROP CONSTRAINT ck_equipment_models_model_yaw,
            DROP CONSTRAINT ck_equipment_models_model_status,
            DROP COLUMN model_yaw_deg,
            DROP COLUMN model_source_url,
            DROP COLUMN model_licence,
            DROP COLUMN model_author,
            DROP COLUMN model_error,
            DROP COLUMN model_status,
            DROP COLUMN model_path,
            DROP COLUMN model_source_path
        """
    )
