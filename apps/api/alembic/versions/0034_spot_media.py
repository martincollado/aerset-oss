# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lo que le faltaba a `spot_photos`, y el vídeo del spot.

La media es lo que decide si alguien conduce una hora: un spot sin imagen es un
par de coordenadas. Por eso va en el panel del mapa, visible sin cuenta — es el
anzuelo, no la recompensa.

## Esta migración NO crea `spot_photos`

La tabla existe desde la 0029, con `kind` (photo · panorama · enaire),
`storage_key`, `caption` y `position`. Aquí solo se añade lo que faltaba para
poder SERVIR el fichero y pintarlo sin saltos: el tipo real, el tamaño y las
dimensiones.

Esto se escribe así después de haberlo hecho mal. La primera versión de esta
migración creaba `spot_photos` desde cero, sin mirar que ya estaba. El error que
devolvía Postgres —«relation spot_photos already exists»— decía exactamente eso
desde el primer intento, y aun así se persiguió durante un buen rato por el lado
de las transacciones y de los permisos. La lección no es sutil: **cuando la base
de datos dice que algo ya existe, lo primero es buscar quién lo creó.**

## Por eso también REPARA

Local y staging se quedaron con la tabla equivocada, porque al desatascarlos se
borró la de la 0029 y se dejó la nueva en su sitio —con `sort_order` en vez de
`position` y sin `kind`—. Los pasos de abajo llevan cualquiera de las dos formas
a la misma: se añade lo que falte, se recupera `position` si no está, y se tira
`sort_order` si aparece. Un entorno que nunca vio la versión mala no nota nada.

Todo con `IF [NOT] EXISTS`: si algo vuelve a fallar a mitad, el reintento
converge en vez de estrellarse contra su propio trabajo, que es justo lo que
bloqueó un despliegue de producción entero.
"""

from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- reparar la forma, venga de donde venga -----------------------------
    # `kind` y `position` son de la 0029; solo faltan donde se sustituyo la
    # tabla por la version equivocada.
    op.execute(
        "ALTER TABLE spot_photos ADD COLUMN IF NOT EXISTS kind VARCHAR(16) NOT NULL DEFAULT 'photo'"
    )
    op.execute(
        "ALTER TABLE spot_photos ADD COLUMN IF NOT EXISTS position INTEGER NOT NULL DEFAULT 0"
    )
    # Si existe la columna que introdujo la version mala, se conserva su orden
    # antes de tirarla: en una tabla con filas, perderlo cambiaria la portada.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'spot_photos' AND column_name = 'sort_order'
            ) THEN
                UPDATE spot_photos SET position = sort_order;
                ALTER TABLE spot_photos DROP COLUMN sort_order;
            END IF;
        END $$
        """
    )

    # --- lo que de verdad anade esta migracion ------------------------------
    # Nullable a proposito: no se puede exigir un valor para filas que ya
    # existieran, y la API rellena los tres siempre que sube una foto. Al
    # servirla, un `content_type` ausente cae a octet-stream.
    op.execute("ALTER TABLE spot_photos ADD COLUMN IF NOT EXISTS content_type TEXT")
    op.execute("ALTER TABLE spot_photos ADD COLUMN IF NOT EXISTS size_bytes INTEGER")
    # Ancho y alto para reservar el hueco antes de que cargue y no dar el salto
    # de maquetacion que hace que la gente pulse lo que no queria.
    op.execute("ALTER TABLE spot_photos ADD COLUMN IF NOT EXISTS width INTEGER")
    op.execute("ALTER TABLE spot_photos ADD COLUMN IF NOT EXISTS height INTEGER")

    # El indice de la 0029, por si la tabla se recreo sin el.
    op.execute("CREATE INDEX IF NOT EXISTS ix_spot_photos_spot ON spot_photos (spot_id, position)")

    # --- el video del spot --------------------------------------------------
    # Por id y con su proveedor, NUNCA una URL entera: una URL escrita por un
    # desconocido y guardada tal cual acaba siendo un `<iframe src>` apuntando a
    # donde el quiera. El embed se construye en el cliente con las dos piezas.
    op.execute("ALTER TABLE spots ADD COLUMN IF NOT EXISTS video_provider TEXT")
    op.execute("ALTER TABLE spots ADD COLUMN IF NOT EXISTS video_id TEXT")
    op.execute("ALTER TABLE spots DROP CONSTRAINT IF EXISTS ck_spots_video_provider")
    op.execute(
        "ALTER TABLE spots ADD CONSTRAINT ck_spots_video_provider "
        "CHECK (video_provider IS NULL OR video_provider IN ('youtube', 'vimeo'))"
    )
    # Los dos o ninguno: un proveedor sin id no incrusta nada y un id sin
    # proveedor no se sabe donde pedirlo.
    op.execute("ALTER TABLE spots DROP CONSTRAINT IF EXISTS ck_spots_video_completo")
    op.execute(
        "ALTER TABLE spots ADD CONSTRAINT ck_spots_video_completo "
        "CHECK ((video_provider IS NULL) = (video_id IS NULL))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE spots DROP CONSTRAINT IF EXISTS ck_spots_video_completo")
    op.execute("ALTER TABLE spots DROP CONSTRAINT IF EXISTS ck_spots_video_provider")
    op.execute("ALTER TABLE spots DROP COLUMN IF EXISTS video_id")
    op.execute("ALTER TABLE spots DROP COLUMN IF EXISTS video_provider")
    # La tabla NO se toca: es de la 0029. Solo se quitan las columnas de aqui.
    for columna in ("content_type", "size_bytes", "width", "height"):
        op.execute(f"ALTER TABLE spot_photos DROP COLUMN IF EXISTS {columna}")
