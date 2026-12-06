# SPDX-License-Identifier: AGPL-3.0-or-later
"""Un rodaje no son solo planos aéreos.

La 0040 nació con un supuesto metido en el modelo sin decirlo: que todo plano se
graba desde un dron. El generador escribía «AERIAL DRONE SHOT» en todos los
prompts, así que «alguien apaga la alarma a las 6 de la mañana» salía dibujado
desde ochenta metros de altura.

Es falso desde el primer día. La misma flota que tiene un Mavic tiene una Action
y una Pocket, y hay planos desde coche, a hombro y con la cámara montada en el
casco. Lo señaló Martin mirando su propio equipo (2026-08-05).

## `shot_source` — desde dónde se graba

El campo que decide el punto de vista del dibujo. Va aparte del EQUIPO a
propósito: el storyboard se hace antes de decidir si ese plano lo graba la
Action o la Pocket, y obligar a elegir cámara para poder dibujar pondría el
carro delante de los bueyes.

Sin valor no se dice nada al modelo, en vez de suponer que vuela. Suponer es
justo lo que hacía la versión anterior.

## `drone_move` → `camera_move`

El nombre era mentira a medias: órbita, avance, retroceso, lateral y seguimiento
son movimientos de cámara de toda la vida; solo el cenital y el vocabulario los
hacían sonar a dron. Se renombra y el dominio añade los que faltaban para tierra
—paneo, tilt, travelling a hombro, zoom—.

`ALTER ... RENAME COLUMN` conserva los datos, así que las viñetas que ya existen
mantienen su movimiento. Se hace ahora, con dos filas en la base y nada
desplegado, que es el momento más barato que va a haber.

## La altura se queda

`altitude_m` sigue teniendo sentido y no se toca: lo que cambia es que solo se
usa cuando el punto de vista vuela. Esa regla vive en el dominio (`flies()`) y
no en una restricción de la base, porque es una regla de PRODUCTO —mañana un
plano desde una grúa también tendría altura— y no una verdad permanente.
"""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("storyboard_frames", "drone_move", new_column_name="camera_move")
    op.add_column("storyboard_frames", sa.Column("shot_source", sa.Text()))


def downgrade() -> None:
    op.drop_column("storyboard_frames", "shot_source")
    op.alter_column("storyboard_frames", "camera_move", new_column_name="drone_move")
