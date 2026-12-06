# SPDX-License-Identifier: AGPL-3.0-or-later
"""Qué enseña un colaborador, dónde, y cuánta gente lo ve.

Una colocación es una oferta concreta —«Curso A2, 149 €»— con una superficie
donde puede aparecer y un periodo de vigencia. Cuelga de un acuerdo `inbound`,
que es el que dice quién paga y cuánto.

## La superficie se guarda, pero NO manda

La lista blanca vive en el dominio (`SPONSORED_SURFACES`) y la comprueba quien
escribe. Aquí solo se guarda lo elegido. La distinción importa: el día que
alguien retire una superficie de la lista, las filas viejas siguen existiendo y
lo que las deja de pintar es el dominio, no un `UPDATE` masivo que a lo mejor no
se ejecuta.

Y el `CHECK` de abajo nombra las prohibidas explícitamente. Es redundante con la
validación del dominio, y esa redundancia es el objetivo: si algún día una
escritura se salta el dominio —una carga masiva, un arreglo a mano en una
madrugada— la base sigue negándose a poner publicidad junto al veredicto de
permisos.

## Las métricas van agregadas por día, no evento a evento

Una impresión por fila serían millones de filas para contestar «cuántos lo
vieron este mes», que es la única pregunta que se hace. Un `UPSERT` sobre
(colocación, día) da la misma respuesta con cuatro órdenes de magnitud menos, y
lo que se pierde —la hora exacta de cada impresión— no lo mira nadie.

Se cuenta desde el SERVIDOR, al renderizar. Un contador en el navegador mediría
mejor lo que de verdad se ve, y lo pagaríamos con un endpoint público que
cualquiera puede llamar en bucle para inflar las cifras de un competidor.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "partner_placements",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "agreement_id",
            UUID(as_uuid=True),
            sa.ForeignKey("partner_agreements.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("surface", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text()),
        sa.Column("cta", sa.Text(), nullable=False, server_default="Ver más"),
        sa.Column("url", sa.Text(), nullable=False),
        # Vigencia. `NULL` en `ends_at` es «hasta que se pause», que es lo normal
        # en un acuerdo abierto; una fecha es un patrocinio de campaña.
        sa.Column("starts_at", sa.DateTime(timezone=True)),
        sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        # Para desempatar cuando varias compiten por el mismo sitio. Menor sale
        # antes; el orden NO se subasta ni depende de lo que pague nadie, porque
        # eso convertiría la sección en un mercado y a nosotros en parte
        # interesada de lo que recomendamos.
        sa.Column("sort", sa.Integer(), nullable=False, server_default="100"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'active', 'paused', 'ended')", name="ck_placements_status"
        ),
        # La red de seguridad de la que habla la cabecera. Redundante a
        # propósito: el dominio ya lo valida, y esto sigue en pie cuando alguien
        # escribe sin pasar por él.
        sa.CheckConstraint(
            "surface NOT IN ('permisos', 'checklist', 'rodaje')",
            name="ck_placements_superficie_neutra",
        ),
    )
    op.create_index(
        "ix_partner_placements_superficie",
        "partner_placements",
        ["surface", "status", "sort"],
    )
    op.create_index("ix_partner_placements_acuerdo", "partner_placements", ["agreement_id"])

    # ── Lo que se ve y lo que se pulsa, por día ────────────────────────────
    op.create_table(
        "placement_stats",
        sa.Column(
            "placement_id",
            UUID(as_uuid=True),
            sa.ForeignKey("partner_placements.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("impressions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("clicks", sa.Integer(), nullable=False, server_default="0"),
    )

    # ── Permisos ───────────────────────────────────────────────────────────
    #
    # La aplicación LEE colocaciones —tiene que pintarlas— y SUMA métricas. No
    # crea ni edita: eso es el panel, con el rol dueño. Y otra vez hace falta el
    # REVOKE, que la 0026 concede los cuatro DML a toda tabla nueva.
    op.execute("REVOKE INSERT, UPDATE, DELETE ON partner_placements FROM aerset_app")
    op.execute("GRANT SELECT ON partner_placements TO aerset_app")
    op.execute("REVOKE DELETE ON placement_stats FROM aerset_app")
    op.execute("GRANT SELECT, INSERT, UPDATE ON placement_stats TO aerset_app")

    # Un colaborador ve las suyas; el resto del mundo, ninguna. La política de
    # SELECT para pintar NO puede ser esa —quien mira la sección de formación no
    # es el colaborador— así que las colocaciones que se sirven al público salen
    # por una función, igual que la resolución de un código.
    op.execute("ALTER TABLE partner_placements ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY partner_placements_propias ON partner_placements
            FOR SELECT USING (
                agreement_id IN (
                    SELECT id FROM partner_agreements
                     WHERE organization_id = app_current_tenant()
                )
            )
    """)

    op.execute("""
        CREATE FUNCTION app_placements_for_surface(p_surface text)
        RETURNS TABLE (
            placement_id uuid,
            title text,
            body text,
            cta text,
            url text,
            partner_name text
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public
        AS $$
            SELECT p.id, p.title, p.body, p.cta, p.url, o.name
              FROM partner_placements p
              JOIN partner_agreements a ON a.id = p.agreement_id
              JOIN organization o ON o.id = a.organization_id
             WHERE p.surface = p_surface
               AND p.status = 'active'
               -- El acuerdo manda sobre la colocación: pausar el acuerdo apaga
               -- todo lo suyo sin tener que tocar cada pieza.
               AND a.status = 'active'
               AND (p.starts_at IS NULL OR p.starts_at <= now())
               AND (p.ends_at IS NULL OR p.ends_at > now())
             ORDER BY p.sort, p.created_at
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION app_placements_for_surface FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_placements_for_surface TO aerset_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_placements_for_surface(text)")
    op.execute("DROP TABLE IF EXISTS placement_stats CASCADE")
    op.execute("DROP TABLE IF EXISTS partner_placements CASCADE")
