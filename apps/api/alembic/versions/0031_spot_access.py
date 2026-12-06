# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cómo se llega al spot: modo, tiempo a pie y dificultad de acceso.

La ficha decía qué hay en el aire y nada de lo que hay en el suelo. Y el suelo
es la mitad de la decisión: un mirador precioso al que hay que subir cuarenta
minutos con la mochila no es el mismo plan que uno donde aparcas al lado, y
descubrirlo al llegar es exactamente lo que la comunidad existe para evitarte.

## Por qué la dificultad va de 1 a 5 y CON su explicación

Un número suelto no significa nada: el «3» de quien sube montañas todas las
semanas no es el «3» de quien va con un trípode y una mochila de doce kilos.
La escala está calibrada para lo que de verdad se hace aquí —cargar equipo
hasta un punto de despegue— y cada nivel se enseña con su frase al lado, en el
formulario y en la ficha. Sin la frase esto sería un número que cada persona
rellena con su propio criterio, y entonces no compara nada.

Vive en `aerset_domain.spots` junto al resto de vocabularios, por el mismo
motivo que ellos: la web la pinta, la API la valida, y una sola lista es lo que
impide que digan cosas distintas.

## `access_minutes` es el tiempo A PIE, no el total

Nadie puede saber cuánto tardas en coche desde tu casa. Lo que sí sabe quien ha
estado es cuánto se anda desde donde se aparca, que es el dato que cambia si
llevas o no llevas el equipo.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Cómo se llega. Array y no un solo valor: a un sitio se puede llegar en
    # coche Y andando el último tramo, y obligar a elegir uno perdería justo el
    # matiz que importa.
    op.add_column(
        "spots",
        sa.Column(
            "access_modes",
            ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
    )
    # Minutos andando desde donde se aparca. NULL = no lo dijo, que NO es lo
    # mismo que cero: cero significa "se aparca en el propio punto".
    op.add_column("spots", sa.Column("access_minutes", sa.Integer()))
    # 1..5, con la escala explicada en aerset_domain.spots.ACCESS_DIFFICULTY.
    # NULL = sin declarar.
    op.add_column("spots", sa.Column("access_difficulty", sa.Integer()))
    op.add_column("spots", sa.Column("access_notes", sa.Text()))

    op.create_check_constraint(
        "ck_spots_access_difficulty",
        "spots",
        "access_difficulty IS NULL OR access_difficulty BETWEEN 1 AND 5",
    )
    op.create_check_constraint(
        "ck_spots_access_minutes",
        "spots",
        "access_minutes IS NULL OR access_minutes BETWEEN 0 AND 600",
    )

    # Filtrar por «se aparca al lado» es una de las búsquedas evidentes en
    # cuanto haya spots suficientes.
    op.execute("CREATE INDEX ix_spots_access_modes ON spots USING GIN (access_modes)")


def downgrade() -> None:
    op.drop_index("ix_spots_access_modes", table_name="spots")
    op.drop_constraint("ck_spots_access_minutes", "spots")
    op.drop_constraint("ck_spots_access_difficulty", "spots")
    op.drop_column("spots", "access_notes")
    op.drop_column("spots", "access_difficulty")
    op.drop_column("spots", "access_minutes")
    op.drop_column("spots", "access_modes")
