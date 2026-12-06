# SPDX-License-Identifier: AGPL-3.0-or-later
"""La dirección pública de un autor, y el interruptor que la enciende.

Hasta ahora el perfil comunitario existía solo hacia dentro: se ve en tu propia
página del studio y su nombre aparece en la línea de «lo subió» de una ficha que
ya pide cuenta. Esto añade la puerta de fuera — `/u/<handle>` — con dos
condiciones deliberadas.

## El interruptor nace APAGADO, y no es prudencia de manual

Quien escribió su firma la escribió para una línea de autoría dentro del
producto. Convertir eso, por defecto, en una página indexable con todo lo que
ha publicado es un cambio de exposición que esa persona no aceptó: aceptó
firmar, no publicarse. `public_profile` a `false` significa que la página
aparece cuando alguien la enciende y no cuando nosotros desplegamos.

## Y el `handle` es obligatorio para tener página

Podría derivarse del nombre, y sería peor por dos motivos. Uno: `display_name`
no es único ni estable, así que la URL cambiaría al cambiar de firma y cualquier
enlace compartido moriría. Dos, y es el que importa: **hoy nadie tiene firma
elegida**, así que derivar la dirección de lo que hay publicaría el nombre real
de Google de gente que no ha tocado nada — exactamente la fuga que la 0037
cerró, servida a mayor escala. Elegir dirección es un acto explícito, y solo un
acto explícito puede crear una página pública.

## Los permisos, otra vez

La 0037 dejó esta tabla con permisos POR COLUMNA para INSERT y UPDATE, así que
estas dos columnas nuevas no heredan nada: sin los GRANT de abajo existirían,
aceptarían el ALTER sin quejarse, y darían `permission denied` en el primer
usuario que intentara guardar. Es la misma trampa que la 0037 documenta y la
segunda vez que muerde, que es justo el momento en que conviene dejarla escrita
en los dos sitios.

## Unicidad insensible a mayúsculas

El índice va sobre `lower(handle)` aunque el dominio ya normalice a minúsculas.
Una comprobación en la aplicación es una carrera: dos altas simultáneas con el
mismo nombre pasan las dos validaciones y llegan las dos al INSERT. Quien
resuelve eso es el índice, y por eso la API traduce su violación a un 409 en vez
de a un 500.
"""

import sqlalchemy as sa
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("community_profile", sa.Column("handle", sa.Text()))
    op.add_column(
        "community_profile",
        sa.Column("public_profile", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    # Ver la cabecera: `lower()` y no una comparación en Python.
    op.execute(
        "CREATE UNIQUE INDEX ux_community_profile_handle ON community_profile (lower(handle))"
    )

    # Suelo duro, con los mismos números que `aerset_domain.spots`. El formato
    # se comprueba entero aquí porque un handle es una URL: lo que entre mal en
    # esta columna sale servido en una ruta.
    op.create_check_constraint(
        "ck_community_profile_handle",
        "community_profile",
        "handle IS NULL OR (char_length(handle) BETWEEN 3 AND 30 "
        "AND handle ~ '^[a-z0-9]+(-[a-z0-9]+)*$')",
    )

    op.execute("GRANT UPDATE (handle, public_profile) ON community_profile TO aerset_app")
    op.execute("GRANT INSERT (handle, public_profile) ON community_profile TO aerset_app")


def downgrade() -> None:
    op.drop_constraint("ck_community_profile_handle", "community_profile")
    op.execute("DROP INDEX IF EXISTS ux_community_profile_handle")
    op.drop_column("community_profile", "public_profile")
    op.drop_column("community_profile", "handle")
