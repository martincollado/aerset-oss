# SPDX-License-Identifier: AGPL-3.0-or-later
"""El GPX de aproximación: cómo llegar cuando el acceso no es evidente.

La 0031 dejó dicho *cuánto* cuesta llegar —modo, minutos, dificultad—. Esto
resuelve el caso en que eso no basta: el sitio existe, sabes que son cuarenta
minutos, y aun así no encuentras por dónde se entra. Un track es lo único que
responde a eso, y es de lejos la aportación más cara de hacer: hay que haber
ido, con el GPS grabando.

Por eso paga más que ningún otro hito (`track_added`, +20 puntos).

## Tabla y no columna

Un spot puede tener más de una aproximación —desde el pueblo de arriba y desde
el aparcamiento de abajo son rutas distintas— y cada una la sube quien la
caminó. Una columna obligaría a que la segunda pisara la primera.

## El fichero no vive aquí

Aquí va la clave del objeto; los bytes viven en el almacenamiento común de la
plataforma (`community/tracks/{spot_id}/…`, ver `storage.build_community_key`).
El bucket no es público: el track se sirve por la API, que comprueba antes que
el spot sea visible para quien pregunta. Una URL firmada que sobreviva a esa
comprobación es una fuga esperando su turno.

## Mismas cerraduras que el resto de lo comunitario

RLS por autor para escribir, lectura para todos, y el premio por
`app_award_points` — que es idempotente por (usuario, hito, spot), así que
volver a subir un track al mismo spot no vuelve a pagar.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "spot_tracks",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "spot_id",
            UUID(as_uuid=True),
            sa.ForeignKey("spots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        #: La clave del objeto en el almacenamiento común. Los bytes no están aquí.
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        #: Lo que se pudo leer del propio GPX al validarlo, para poder enseñar
        #: «4,2 km · 38 puntos» sin volver a descargar y parsear el fichero.
        sa.Column("point_count", sa.Integer()),
        sa.Column("distance_m", sa.Integer()),
        sa.Column("created_by", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_spot_tracks_spot", "spot_tracks", ["spot_id"])

    op.execute("ALTER TABLE spot_tracks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE spot_tracks FORCE ROW LEVEL SECURITY")
    # Se leen junto a la ficha del spot, que ya decide su propia visibilidad.
    op.execute("CREATE POLICY spot_tracks_lectura ON spot_tracks FOR SELECT USING (true)")
    op.execute(
        """
        CREATE POLICY spot_tracks_escritura ON spot_tracks FOR ALL
        USING (created_by = app_current_user())
        WITH CHECK (created_by = app_current_user())
        """
    )


def downgrade() -> None:
    op.drop_table("spot_tracks")
