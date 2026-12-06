# SPDX-License-Identifier: AGPL-3.0-or-later
"""Los tres datos que faltan para que la ficha de un modelo sea una ficha.

El catálogo ya tiene lo que necesita el MOTOR de permisos —peso, clase EASA,
límites operativos— porque nació para eso: rellenar el formulario de equipo y
que el veredicto meteorológico hable de ese aparato concreto.

Lo que se pide ahora es enseñárselo al usuario, y para eso hacen falta datos que
al motor le dan igual y a una persona no:

  year_released    El año. Es lo primero que se mira para saber si un modelo
                   está vigente o es de hace cinco generaciones.
  flight_time_min  Autonomía máxima en minutos, la cifra del fabricante.
  image_path       La foto. Ruta del objeto en NUESTRO bucket, no una URL: ver
                   abajo.

## Por qué `image_path` y no `image_url`

Enlazar a la web del fabricante sale gratis hoy y se rompe solo: cambian las
rutas y el catálogo queda lleno de imágenes rotas sin que nadie se entere. En un
producto de pago además es discutible servir sus imágenes desde su ancho de
banda. Se guarda la RUTA del objeto en nuestro bucket y la URL se construye al
servir, que es lo mismo que ya se hace con los documentos.

NULL = todavía no tiene foto, y la interfaz lo dice en vez de enseñar un hueco.

## Nada de esto es obligatorio

Todas nullables a propósito. El catálogo tiene 39 modelos hoy y ninguno trae
estos datos; obligarlos convertiría esta migración en una que no puede aplicarse
sin inventarse cifras, y este repo ya decidió que un dato que no está no se
rellena a ojo — lleva `source_url` y `reviewed_at` justamente por eso.
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("equipment_models", sa.Column("year_released", sa.SmallInteger(), nullable=True))
    op.add_column(
        "equipment_models", sa.Column("flight_time_min", sa.SmallInteger(), nullable=True)
    )
    op.add_column("equipment_models", sa.Column("image_path", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("equipment_models", "image_path")
    op.drop_column("equipment_models", "flight_time_min")
    op.drop_column("equipment_models", "year_released")
