# SPDX-License-Identifier: AGPL-3.0-or-later
"""La version servible de cada foto, aparte del original.

Sin esto, el panel del mapa servia el fichero tal cual salio del movil: 3-5 MB
por foto, cuatro fotos por spot, cada vez que alguien pulsaba un pin. Veinte
megas por mirada, y los paga la plataforma.

Ahora se guardan dos objetos por foto:

  `storage_key`   el original, intacto. No se sirve nunca.
  `display_key`   WebP de 1600 px de lado largo, sin metadatos.

## Por que se conserva el original si no se sirve

Porque reencodar pierde informacion y la decision de cuanto perder puede
cambiar: si mañana hace falta otro tamaño, otro formato o una miniatura
cuadrada, se regenera desde el original. Tirarlo seria cerrar esa puerta para
ahorrar unos centimos de almacenamiento, que es lo barato de todo esto — lo caro
es el trafico, y el trafico ya no toca el original.

## Y de paso deja de publicar donde vives

Una foto de movil lleva las coordenadas GPS dentro. Estas fotos son PUBLICAS.
La version servible se reencoda, asi que no arrastra ni un metadato; el original
se queda en un bucket privado que nadie puede pedir.

`display_key` es nullable: las filas anteriores no la tienen y la API cae al
original mientras no se regeneren.
"""

from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE spot_photos ADD COLUMN IF NOT EXISTS display_key TEXT")
    op.execute("ALTER TABLE spot_photos ADD COLUMN IF NOT EXISTS display_bytes INTEGER")


def downgrade() -> None:
    op.execute("ALTER TABLE spot_photos DROP COLUMN IF EXISTS display_bytes")
    op.execute("ALTER TABLE spot_photos DROP COLUMN IF EXISTS display_key")
