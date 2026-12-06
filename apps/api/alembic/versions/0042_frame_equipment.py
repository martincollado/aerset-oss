# SPDX-License-Identifier: AGPL-3.0-or-later
"""Con qué se graba cada viñeta.

`shot_source` (0041) dice desde dónde se mira; esto dice con qué objetivo, que
es lo único del equipo que se ve en el dibujo. No es lo mismo el mismo plano con
una cámara de acción —ultra gran angular, líneas curvadas— que con una Pocket
estabilizada, ni un FPV que un dron estabilizado: el FPV vuela pegado a los
obstáculos y con una inclinación que el otro nunca tiene.

## Opcional, y detrás de `shot_source`

Sigue siendo posible guionizar sin decidir cámara: el storyboard se hace antes
de repartir la flota. Sin equipo, el prompt sencillamente no dice nada del
objetivo, que es mejor que inventarse uno.

## `SET NULL` y no `CASCADE`

Vender un dron no puede borrar los planos que se pensaban grabar con él. La
viñeta se queda sin equipo asignado, que es exactamente lo que ha pasado en la
realidad.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "storyboard_frames",
        sa.Column(
            "equipment_id",
            UUID(as_uuid=True),
            sa.ForeignKey("equipment.id", ondelete="SET NULL"),
        ),
    )
    op.create_index("ix_storyboard_frames_equipo", "storyboard_frames", ["equipment_id"])


def downgrade() -> None:
    op.drop_index("ix_storyboard_frames_equipo", "storyboard_frames")
    op.drop_column("storyboard_frames", "equipment_id")
