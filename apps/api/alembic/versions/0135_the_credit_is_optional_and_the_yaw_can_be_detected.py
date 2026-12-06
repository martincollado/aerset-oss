# SPDX-License-Identifier: AGPL-3.0-or-later
"""The 3D credit is optional and the yaw can be detected (issue #273, amended).

Two amendments to 0134, both from the owner looking at the first upload:

- **The credit is OPTIONAL.** «Si yo modelo en Blender un dron no tengo por qué
  atribuir a nadie.» 0134 required author, licence and source URL for any row
  with a model; that was the licence obligation written one step too wide. What
  the licence demands is that an ATTRIBUTION licence names its author, so the
  CHECK becomes exactly that: `model_licence LIKE 'CC BY%'` implies
  `model_author IS NOT NULL`. Own work carries no credit and no CHECK minds.

- **The yaw is CHOSEN or DETECTED.** `model_yaw_deg` becomes nullable — NULL
  means nobody chose, and 0 keeps meaning «a person chose 0» — and
  `model_yaw_auto_deg` is what the worker measures on the file. The API serves
  the chosen one, else the detected one, else 0.

No backfill, and it is a decision: the rows already uploaded carry `0` from
the form's default, which is indistinguishable from a choice, and turning
them NULL would hand them to a detection the worker never ran on them (it
runs at optimisation). They stay chosen at 0; the owner corrects from the
panel if the nose is wrong.

Reference data, no RLS: the app role's privilege is read back as in 0134.

Revision ID: 0135
Revises: 0134
"""

from __future__ import annotations

from alembic import op

revision = "0135"
down_revision = "0134"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE equipment_models
            DROP CONSTRAINT ck_equipment_models_model_has_source_and_credit,
            DROP CONSTRAINT ck_equipment_models_model_yaw,
            ALTER COLUMN model_yaw_deg DROP NOT NULL,
            ALTER COLUMN model_yaw_deg DROP DEFAULT,
            ADD COLUMN model_yaw_auto_deg smallint,
            -- A status is still a promise that the source exists.
            ADD CONSTRAINT ck_equipment_models_model_has_source
                CHECK (model_status IS NULL OR model_source_path IS NOT NULL),
            -- The licence obligation, and nothing wider: an attribution licence
            -- names its author. Own work has neither and passes.
            ADD CONSTRAINT ck_equipment_models_model_credit_names_the_author
                CHECK (
                    model_licence IS NULL
                    OR upper(model_licence) NOT LIKE 'CC BY%'
                    OR model_author IS NOT NULL
                ),
            ADD CONSTRAINT ck_equipment_models_model_yaw
                CHECK (model_yaw_deg IS NULL OR model_yaw_deg IN (0, 90, 180, 270)),
            ADD CONSTRAINT ck_equipment_models_model_yaw_auto
                CHECK (model_yaw_auto_deg IS NULL OR model_yaw_auto_deg IN (0, 90, 180, 270))
        """
    )
    conn = op.get_bind()
    can_write = conn.exec_driver_sql(
        "SELECT has_table_privilege('aerset_app', 'equipment_models', 'UPDATE')"
    ).scalar()
    if can_write:
        raise RuntimeError(
            "aerset_app can UPDATE equipment_models: reference data must be read-only"
        )


def downgrade() -> None:
    # A row that 0135 allowed and 0134 would not — a model without its credit —
    # cannot be given a credit by a migration, so the old CHECK is put back
    # NOT VALID over what exists. `NOT_VALIDATED_WITH_REASON` of #174 would have
    # to carry it; a downgrade is not a state this catalogue is meant to live in.
    op.execute(
        """
        ALTER TABLE equipment_models
            DROP CONSTRAINT ck_equipment_models_model_yaw_auto,
            DROP CONSTRAINT ck_equipment_models_model_yaw,
            DROP CONSTRAINT ck_equipment_models_model_credit_names_the_author,
            DROP CONSTRAINT ck_equipment_models_model_has_source,
            DROP COLUMN model_yaw_auto_deg
        """
    )
    op.execute("UPDATE equipment_models SET model_yaw_deg = 0 WHERE model_yaw_deg IS NULL")
    op.execute(
        """
        ALTER TABLE equipment_models
            ALTER COLUMN model_yaw_deg SET DEFAULT 0,
            ALTER COLUMN model_yaw_deg SET NOT NULL,
            ADD CONSTRAINT ck_equipment_models_model_yaw
                CHECK (model_yaw_deg IN (0, 90, 180, 270)),
            ADD CONSTRAINT ck_equipment_models_model_has_source_and_credit
                CHECK (
                    model_status IS NULL
                    OR (
                        model_source_path IS NOT NULL
                        AND model_author IS NOT NULL
                        AND model_licence IS NOT NULL
                        AND model_source_url IS NOT NULL
                    )
                ) NOT VALID
        """
    )
