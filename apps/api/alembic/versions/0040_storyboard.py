# SPDX-License-Identifier: AGPL-3.0-or-later
"""El storyboard: viñetas del proyecto, con su boceto opcional.

## Por qué cuelga del PROYECTO y no del rodaje

El storyboard se hace ANTES de que existan los rodajes — es la fase en la que
se decide qué se va a grabar, y de ahí sale luego cuántos días hacen falta.
Colgarlo del rodaje obligaría a programar el rodaje primero, que es justo el
orden inverso al real.

Pero cada viñeta lleva un `shoot_id` opcional, y eso es lo que concilia la
issue #45 («storyboards en proyectos») con el roadmap («ligado a vuelos»): se
guioniza sobre el proyecto y luego se reparten las viñetas entre los días de
rodaje. El día de grabación se puede pedir «enséñame solo lo de hoy».

No hay tabla `storyboards` intermedia. Un proyecto tiene UN storyboard, así que
esa tabla sería una fila por proyecto que nadie consultaría nunca y una unión
más en cada consulta.

## Los campos del boceto van en la misma fila

`sketch_storage_key`, `sketch_prompt`, `sketch_model` y `sketch_generated_at`
viven aquí y no en una tabla aparte porque una viñeta tiene como mucho un
boceto vigente: regenerar reemplaza. Guardar el prompt y el MODELO con el que
salió es lo que permite responder «¿por qué esta viñeta se parece tan poco a lo
que pedí?» meses después, y saber qué se regeneraría distinto al cambiar de
modelo.

## El orden es un entero y se reescribe entero

`position` con un índice único por proyecto. Reordenar reescribe todas las
posiciones del proyecto en una transacción, que con doce viñetas es gratis y no
tiene ninguno de los agujeros de las listas enlazadas o de las posiciones
fraccionarias: no hay estados intermedios inválidos ni precisión que se agote.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "storyboard_frames",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "tenant_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Qué día se graba. `SET NULL` y no `CASCADE`: borrar un rodaje del
        # calendario no puede borrar el plano que se pensaba grabar en él — la
        # viñeta simplemente vuelve a estar sin asignar.
        sa.Column("shoot_id", UUID(as_uuid=True), sa.ForeignKey("shoots.id", ondelete="SET NULL")),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text()),
        # Vocabularios de `aerset_domain.storyboard`. Van como texto y los
        # valida la API, igual que los de spots: una restricción CHECK aquí
        # convertiría añadir un tipo de plano en una migración.
        sa.Column("shot_type", sa.Text()),
        sa.Column("drone_move", sa.Text()),
        sa.Column("time_of_day", sa.Text()),
        sa.Column("altitude_m", sa.Integer()),
        # El boceto. Todo NULL mientras no se haya generado.
        sa.Column("sketch_storage_key", sa.Text()),
        sa.Column("sketch_prompt", sa.Text()),
        sa.Column("sketch_model", sa.Text()),
        sa.Column("sketch_generated_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("altitude_m IS NULL OR altitude_m BETWEEN 0 AND 500", name="ck_altitud"),
        sa.CheckConstraint("char_length(description) BETWEEN 1 AND 2000", name="ck_descripcion"),
    )
    op.create_index(
        "ix_storyboard_frames_proyecto", "storyboard_frames", ["project_id", "position"]
    )
    op.create_index("ix_storyboard_frames_rodaje", "storyboard_frames", ["shoot_id"])
    # Dos viñetas no pueden ocupar el mismo sitio. `DEFERRABLE` porque reordenar
    # pasa por estados intermedios donde dos filas comparten posición dentro de
    # la misma transacción; sin esto habría que numerar en negativo primero.
    op.execute(
        "ALTER TABLE storyboard_frames ADD CONSTRAINT ux_storyboard_orden "
        "UNIQUE (project_id, position) DEFERRABLE INITIALLY DEFERRED"
    )

    # Dato de tenant, con la misma política que todo lo demás.
    op.execute("ALTER TABLE storyboard_frames ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE storyboard_frames FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY storyboard_frames_tenant ON storyboard_frames
        FOR ALL USING (tenant_id = app_current_tenant())
        WITH CHECK (tenant_id = app_current_tenant())
        """
    )


def downgrade() -> None:
    op.drop_table("storyboard_frames")
