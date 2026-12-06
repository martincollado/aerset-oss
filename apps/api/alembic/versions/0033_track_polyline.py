# SPDX-License-Identifier: AGPL-3.0-or-later
"""La ruta ya lista para dibujar, calculada una vez al subirla.

Sin esto, pintar el track en la ficha obligaba a bajarse el GPX del bucket y
parsearlo en cada visita para acabar dibujando siempre exactamente lo mismo.

Se guarda simplificada (Ramer-Douglas-Peucker con la tolerancia buscada hasta
cumplir un tope de vértices) y en el formato de polilínea codificada de Google,
que es lo que come `path=enc:` de la API de mapas estáticos. Así la ficha lo
pinta sin JavaScript y **sin una carga de mapa adicional** — la imagen estática
ya se pedía, solo lleva un parámetro más. Con los mapas siendo el 88% del coste
variable, esa diferencia no es cosmética.

El fichero original se conserva intacto: esto es una representación para
dibujar, no un sustituto. Quien se descarga el GPX se lleva sus puntos todos.
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable: las filas anteriores a esta migración no la tienen, y la ficha
    # tiene que saber distinguir «no hay ruta que pintar» de una cadena vacía.
    op.add_column("spot_tracks", sa.Column("polyline", sa.Text()))


def downgrade() -> None:
    op.drop_column("spot_tracks", "polyline")
