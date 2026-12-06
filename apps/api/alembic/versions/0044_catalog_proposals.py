# SPDX-License-Identifier: AGPL-3.0-or-later
"""Que la comunidad proponga modelos, y que cobre cuando los validamos.

El catálogo lo mantenemos nosotros y por eso siempre va por detrás: sale un dron
y hasta que alguien lo siembra, quien lo tiene no puede darlo de alta con sus
datos. La gente que vuela ese aparato tiene la ficha en la mano — lo que falta
no es información, es un sitio donde ponerla.

## La cola existe por una razón concreta, y no es la calidad

`weight_g` y `eas_class` deciden qué está permitido hacer con una aeronave. El
motor de permisos las lee y da un veredicto que alguien usa para volar. Una fila
escrita directamente por un desconocido sería una entrada de datos anónima al
sistema que dice qué es legal — y no en teoría: bastaría poner 240 g en un dron
de 900 para que el motor conteste que se puede volar sobre gente.

Por eso esto es una tabla APARTE de `equipment_models` y no un `status` dentro
de ella. Un estado se olvida en un `WHERE` una vez y el dato sin revisar entra
en el motor sin que nadie lo note; dos tablas no se confunden por descuido.
Aprobar COPIA la fila, y ese momento es una decisión de una persona.

## Se paga al aprobar, nunca al enviar

Pagar por enviar convierte el formulario en una máquina de fabricar puntos con
basura, y encima nos deja la revisión a nosotros. Se cobra cuando el modelo
entra de verdad en el catálogo y le sirve a todo el mundo, que es cuando el
trabajo ha valido para algo.

El libro mayor es idempotente por `(usuario, hito, referencia)` y la referencia
que había era `spot_id`, con su clave foránea a `spots`. Una propuesta no cabe
ahí, así que lleva su propia columna con su propia clave foránea en vez de un
`ref_id` polimórfico sin integridad: esto es moneda, y una referencia que puede
apuntar a nada no es una referencia.

## Quien la envió la ve; nadie más

Misma frontera que lo comunitario: sin `tenant_id`, con `app_current_user()`. Y
NO se abre a los demás mientras está pendiente — enseñar specs sin verificar
sería exactamente el riesgo que la cola existe para evitar, solo que con otra
pantalla. Cuando se aprueba, el dato llega a todo el mundo por el catálogo, que
es lo que se quería.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "catalog_proposals",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # SET NULL y no CASCADE: una ficha aprobada la sigue usando todo el
        # mundo, y borrarse una cuenta no puede llevarse por delante datos de
        # referencia que ya están en el catálogo. Igual que los spots (0029).
        sa.Column(
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("brand", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("category", sa.String(16), nullable=False),
        # Obligatorio incluso en una cámara: es el dato que más se consulta y el
        # único que no se puede deducir de nada más.
        sa.Column("weight_g", sa.Integer(), nullable=False),
        sa.Column("eas_class", sa.Text()),
        sa.Column("has_camera", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("max_speed_ms", sa.Integer()),
        sa.Column("flight_time_min", sa.Integer()),
        sa.Column("year_released", sa.Integer()),
        # Dónde lo ha leído. No es burocracia: es lo que permite comprobar el
        # peso en un minuto en vez de buscarlo desde cero, y sin eso revisar
        # cuesta más que sembrar a mano y la cola se abandona.
        sa.Column("source_url", sa.Text()),
        sa.Column("notes", sa.Text()),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        # Por qué se rechazó, dicho a quien la envió. Un rechazo mudo enseña a no
        # volver a proponer.
        sa.Column("review_note", sa.Text()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        # En qué fila del catálogo se convirtió. Cierra el círculo: desde la
        # propuesta se llega al modelo, y el pago se ancla a la propuesta.
        sa.Column(
            "model_id",
            UUID(as_uuid=True),
            sa.ForeignKey("equipment_models.id", ondelete="SET NULL"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("weight_g > 0 AND weight_g < 200000", name="ck_catalog_proposals_peso"),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'duplicate')",
            name="ck_catalog_proposals_estado",
        ),
    )

    op.create_index("ix_catalog_proposals_cola", "catalog_proposals", ["status", "created_at"])
    op.create_index("ix_catalog_proposals_autor", "catalog_proposals", ["user_id"])

    # Dos personas pueden proponer el mismo modelo —eso es señal de que hace
    # falta— pero la misma no dos veces mientras la suya sigue en la cola. Sin
    # esto, un doble clic mete dos filas idénticas a revisar.
    op.execute("""
        CREATE UNIQUE INDEX ux_catalog_proposals_pendiente
            ON catalog_proposals (user_id, lower(brand), lower(model))
         WHERE status = 'pending'
    """)

    op.execute("ALTER TABLE catalog_proposals ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE catalog_proposals FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY catalog_proposals_propias ON catalog_proposals
            FOR SELECT USING (user_id = app_current_user())
    """)
    op.execute("""
        CREATE POLICY catalog_proposals_crear ON catalog_proposals
            FOR INSERT WITH CHECK (user_id = app_current_user())
    """)
    # Ni UPDATE ni DELETE para la aplicación, y es lo importante de esta
    # migración: el estado lo mueve el panel con el rol dueño. Si el rol de la
    # aplicación pudiera escribir `status`, un fallo en cualquier endpoint
    # aprobaría su propia propuesta — y aprobar es lo que mete la fila en el
    # catálogo que lee el motor de permisos.
    #
    # **Y HACE FALTA UN REVOKE EXPLÍCITO.** La 0026 dejó puesto un
    # `ALTER DEFAULT PRIVILEGES ... GRANT SELECT, INSERT, UPDATE, DELETE ON
    # TABLES`, así que esta tabla nace con los cuatro concedidos (`arwd` en
    # `\ddp`). Un `GRANT SELECT, INSERT` no resta nada: enumerar lo que se quiere
    # no quita lo que ya se tiene, y sin estas dos líneas el párrafo de arriba
    # sería un comentario describiendo algo que no pasa.
    op.execute("REVOKE UPDATE, DELETE ON catalog_proposals FROM aerset_app")
    op.execute("GRANT SELECT, INSERT ON catalog_proposals TO aerset_app")

    # --- El libro mayor aprende una segunda referencia --------------------------
    op.add_column(
        "point_events",
        sa.Column(
            "proposal_id",
            UUID(as_uuid=True),
            sa.ForeignKey("catalog_proposals.id", ondelete="SET NULL"),
        ),
    )
    op.execute("""
        CREATE UNIQUE INDEX ux_point_events_hito_por_propuesta
            ON point_events (user_id, kind, proposal_id)
         WHERE proposal_id IS NOT NULL
    """)

    # `CREATE OR REPLACE` con una firma distinta crearía una SOBRECARGA, y las
    # llamadas de cinco argumentos que ya existen quedarían ambiguas. Se tira la
    # función y se rehace con el parámetro nuevo al final, que es opcional: las
    # llamadas actuales siguen valiendo tal cual.
    op.execute("DROP FUNCTION IF EXISTS app_award_points(text, text, integer, integer, uuid, text)")
    op.execute("""
        CREATE FUNCTION app_award_points(
            p_user_id text,
            p_kind text,
            p_points integer,
            p_credits integer DEFAULT 0,
            p_spot_id uuid DEFAULT NULL,
            p_note text DEFAULT NULL,
            p_proposal_id uuid DEFAULT NULL
        ) RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_insertadas integer;
        BEGIN
            INSERT INTO point_events (user_id, kind, points, credits, spot_id, note, proposal_id)
            VALUES (p_user_id, p_kind, p_points, p_credits, p_spot_id, p_note, p_proposal_id)
            ON CONFLICT DO NOTHING;

            GET DIAGNOSTICS v_insertadas = ROW_COUNT;
            IF v_insertadas = 0 THEN
                RETURN 0;
            END IF;

            INSERT INTO community_profile (user_id, points_total, credits_balance)
            VALUES (p_user_id, p_points, p_credits)
            ON CONFLICT (user_id) DO UPDATE SET
                points_total = community_profile.points_total + EXCLUDED.points_total,
                credits_balance = community_profile.credits_balance + EXCLUDED.credits_balance,
                updated_at = now();

            RETURN v_insertadas;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION app_award_points FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_award_points TO aerset_app")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ux_point_events_hito_por_propuesta")
    op.drop_column("point_events", "proposal_id")
    op.execute("DROP TABLE IF EXISTS catalog_proposals CASCADE")
    op.execute(
        "DROP FUNCTION IF EXISTS app_award_points(text, text, integer, integer, uuid, text, uuid)"
    )
    op.execute("""
        CREATE FUNCTION app_award_points(
            p_user_id text, p_kind text, p_points integer, p_credits integer DEFAULT 0,
            p_spot_id uuid DEFAULT NULL, p_note text DEFAULT NULL
        ) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = public
        AS $$
        DECLARE v_insertadas integer;
        BEGIN
            INSERT INTO point_events (user_id, kind, points, credits, spot_id, note)
            VALUES (p_user_id, p_kind, p_points, p_credits, p_spot_id, p_note)
            ON CONFLICT DO NOTHING;
            GET DIAGNOSTICS v_insertadas = ROW_COUNT;
            IF v_insertadas = 0 THEN RETURN 0; END IF;
            INSERT INTO community_profile (user_id, points_total, credits_balance)
            VALUES (p_user_id, p_points, p_credits)
            ON CONFLICT (user_id) DO UPDATE SET
                points_total = community_profile.points_total + EXCLUDED.points_total,
                credits_balance = community_profile.credits_balance + EXCLUDED.credits_balance,
                updated_at = now();
            RETURN v_insertadas;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION app_award_points FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_award_points TO aerset_app")
