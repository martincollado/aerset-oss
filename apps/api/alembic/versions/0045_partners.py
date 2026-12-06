# SPDX-License-Identifier: AGPL-3.0-or-later
"""Colaboradores: quién trabaja con nosotros, en qué dirección y qué se liquida.

Un solo sistema con dos direcciones, no dos que se solapan. `outbound` es alguien
que nos trae suscriptores y cobra un porcentaje; `inbound` es un colaborador cuya
oferta enseñamos y que nos paga por conversión. Cambia el signo y la base; la
atribución, el devengo y la liquidación son idénticos. Ver
`aerset_domain/partners.py`.

## Un colaborador ES una organización, y eso ahorra un sistema entero

`organization` ya tiene miembros, roles y RLS. Un colaborador no necesita otra
identidad: necesita una organización marcada como tal. Así una academia con dos
personas funciona el primer día sin inventar nada, y toda la maquinaria de sesión
y pertenencia que ya está probada sigue valiendo.

`kind` por defecto `tenant` para que las filas que ya existen sigan significando
lo mismo. **Una organización `partner` no es un cliente**: no consume cuotas del
estudio y no puede contar como ingreso — si entrara en el cálculo del margen,
contaminaría el MRR y el ARPU con gente que no paga suscripción. El índice
parcial de abajo existe para que esa consulta sea fácil de escribir bien.

## El dinero no lo escribe la aplicación

Misma disciplina que los planes (`app_apply_subscription`) y que las propuestas
de catálogo (0044): el rol de la aplicación **no tiene UPDATE ni DELETE** sobre
las tablas de acuerdos ni de liquidación. Devengar y marcar pagado pasan por
`app_settle_commission()`, que es SECURITY DEFINER. Un fallo en cualquier
endpoint no puede así inventarse una comisión ni darla por pagada.

**Y hace falta un REVOKE explícito.** La 0026 dejó un `ALTER DEFAULT PRIVILEGES`
que concede los cuatro DML a toda tabla nueva, así que enumerar lo que se quiere
en un GRANT no resta nada. Sin el REVOKE, el párrafo de arriba sería un
comentario describiendo algo que no pasa. Ya mordió en la 0044.

## La atribución es idempotente por (acuerdo, referencia externa)

Una conversión se devenga UNA vez. La referencia externa es la factura de Stripe
en `outbound` y el identificador de la venta del colaborador en `inbound`. El
índice único es quien lo garantiza, no el código que llama.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── La organización aprende que puede no ser un cliente ─────────────────
    op.add_column(
        "organization",
        sa.Column("kind", sa.String(16), nullable=False, server_default="tenant"),
    )
    op.execute("""
        ALTER TABLE organization
          ADD CONSTRAINT ck_organization_kind CHECK (kind IN ('tenant', 'partner'))
    """)
    # Parcial: los colaboradores serán decenas frente a miles de tenants, y toda
    # consulta de negocio necesita excluirlos del recuento de clientes.
    op.execute(
        "CREATE INDEX ix_organization_partners ON organization (kind) WHERE kind = 'partner'"
    )

    # ── El acuerdo: la dirección y el precio ────────────────────────────────
    op.create_table(
        "partner_agreements",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "organization_id",
            sa.Text(),
            sa.ForeignKey("organization.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("direction", sa.String(16), nullable=False),
        # El código público que viaja en un enlace. Único entre TODOS los
        # acuerdos: es lo que decide a quién se le atribuye una conversión, y dos
        # acuerdos con el mismo código serían dinero mal repartido.
        sa.Column("code", sa.Text(), nullable=False),
        # El porcentaje del acuerdo. Cada liquidación guarda ADEMÁS el suyo:
        # bajarlo aquí mañana no puede reescribir lo ya devengado.
        sa.Column("rate", sa.Numeric(5, 4), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        # Dónde puede aparecer su oferta. Solo tiene sentido en `inbound`, y la
        # lista blanca vive en el dominio (`SPONSORED_SURFACES`) — aquí se guarda
        # lo elegido, no lo permitido.
        sa.Column("surfaces", sa.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        # Lo que hace falta para pagarle o facturarle: nombre fiscal, NIF,
        # dirección, IBAN. Va en JSONB porque cambia por país y por si es empresa
        # o particular, y porque una comisión a un particular en España lleva
        # retención de IRPF — datos que hay que tener ANTES de deber dinero, no
        # después, cuando toca perseguir a alguien que ya cobró.
        sa.Column("billing", JSONB(), nullable=False, server_default="{}"),
        sa.Column("notes", sa.Text()),
        sa.Column("starts_at", sa.DateTime(timezone=True)),
        sa.Column("ends_at", sa.DateTime(timezone=True)),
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
        sa.CheckConstraint("direction IN ('inbound', 'outbound')", name="ck_agreements_direction"),
        sa.CheckConstraint(
            "status IN ('pending', 'active', 'paused', 'ended')", name="ck_agreements_status"
        ),
        sa.CheckConstraint("rate > 0 AND rate <= 1", name="ck_agreements_rate"),
    )
    op.execute("CREATE UNIQUE INDEX ux_partner_agreements_code ON partner_agreements (upper(code))")
    op.create_index("ix_partner_agreements_org", "partner_agreements", ["organization_id"])

    # ── La atribución: a quién le toca esta alta ────────────────────────────
    op.create_table(
        "partner_attributions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "agreement_id",
            UUID(as_uuid=True),
            sa.ForeignKey("partner_agreements.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # SET NULL y no CASCADE: si la persona se borra, la atribución sigue
        # explicando una comisión que ya se pagó. Borrar la fila dejaría un
        # importe sin justificación en la contabilidad.
        sa.Column("user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        sa.Column("tenant_id", sa.Text(), sa.ForeignKey("organization.id", ondelete="SET NULL")),
        sa.Column("landed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    # Una persona se atribuye UNA vez y para siempre, al primer acuerdo que la
    # trajo. Sin esto, un segundo enlace de otro colaborador reescribiría a quién
    # se le debe el cliente — y el último en tocar se llevaría el mérito ajeno.
    op.execute("""
        CREATE UNIQUE INDEX ux_partner_attributions_usuario
            ON partner_attributions (user_id) WHERE user_id IS NOT NULL
    """)
    op.create_index("ix_partner_attributions_acuerdo", "partner_attributions", ["agreement_id"])

    # ── La liquidación: lo devengado, con su estado ─────────────────────────
    op.create_table(
        "partner_settlements",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "agreement_id",
            UUID(as_uuid=True),
            sa.ForeignKey("partner_agreements.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        # RESTRICT arriba a propósito: no se borra un acuerdo del que cuelga
        # dinero. Primero se liquida, y solo entonces.
        sa.Column(
            "attribution_id",
            UUID(as_uuid=True),
            sa.ForeignKey("partner_attributions.id", ondelete="SET NULL"),
        ),
        #: La factura de Stripe (`outbound`) o el identificador de la venta del
        #: colaborador (`inbound`). Es la clave de idempotencia.
        sa.Column("external_ref", sa.Text(), nullable=False),
        sa.Column("base_cents", sa.Integer(), nullable=False),
        # El porcentaje CON EL QUE NACIÓ, no el del acuerdo hoy.
        sa.Column("rate", sa.Numeric(5, 4), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="eur"),
        sa.Column("status", sa.String(16), nullable=False, server_default="accrued"),
        # Por qué se retrocedió, si se retrocedió. Una devolución o una disputa
        # deshacen el cobro, así que deshacen lo devengado.
        sa.Column("reversed_reason", sa.Text()),
        sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.Column("payout_ref", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('accrued', 'approved', 'paid', 'reversed', 'rejected')",
            name="ck_settlements_status",
        ),
        sa.CheckConstraint("base_cents >= 0 AND amount_cents >= 0", name="ck_settlements_importes"),
    )
    op.execute("""
        CREATE UNIQUE INDEX ux_partner_settlements_una_por_referencia
            ON partner_settlements (agreement_id, external_ref)
    """)
    op.create_index("ix_partner_settlements_cola", "partner_settlements", ["status", "created_at"])

    # ── Permisos: la aplicación LEE y ATRIBUYE; no liquida ──────────────────
    #
    # Atribuir es lo único que ocurre en caliente, cuando alguien se registra por
    # un enlace. Todo lo demás —devengar, aprobar, marcar pagado— lo mueve el
    # panel con el rol dueño a través de la función de abajo.
    for tabla in ("partner_agreements", "partner_settlements"):
        op.execute(f"REVOKE INSERT, UPDATE, DELETE ON {tabla} FROM aerset_app")
        op.execute(f"GRANT SELECT ON {tabla} TO aerset_app")
    op.execute("REVOKE UPDATE, DELETE ON partner_attributions FROM aerset_app")
    op.execute("GRANT SELECT, INSERT ON partner_attributions TO aerset_app")

    # ── La única puerta al dinero ──────────────────────────────────────────
    op.execute("""
        CREATE FUNCTION app_settle_commission(
            p_agreement_id uuid,
            p_external_ref text,
            p_base_cents integer,
            p_rate numeric,
            p_amount_cents integer,
            p_attribution_id uuid DEFAULT NULL,
            p_currency text DEFAULT 'eur'
        ) RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_insertadas integer;
        BEGIN
            -- El importe se recalcula aquí y NO se confía el que llega: quien
            -- llama vive en un proceso que atiende peticiones de internet, y
            -- esta función corre con permisos de dueño. Si no cuadran, se
            -- rechaza en vez de pagar lo que diga el parámetro.
            IF p_amount_cents <> round(p_base_cents * p_rate) THEN
                RAISE EXCEPTION 'importe incoherente: % no es % %% de %',
                    p_amount_cents, p_rate, p_base_cents;
            END IF;

            INSERT INTO partner_settlements
                (agreement_id, attribution_id, external_ref, base_cents, rate,
                 amount_cents, currency)
            VALUES
                (p_agreement_id, p_attribution_id, p_external_ref, p_base_cents, p_rate,
                 p_amount_cents, p_currency)
            ON CONFLICT DO NOTHING;

            GET DIAGNOSTICS v_insertadas = ROW_COUNT;
            RETURN v_insertadas;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION app_settle_commission FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_settle_commission TO aerset_app")


def downgrade() -> None:
    op.execute(
        "DROP FUNCTION IF EXISTS app_settle_commission(uuid, text, integer, numeric, integer, uuid, text)"
    )
    op.execute("DROP TABLE IF EXISTS partner_settlements CASCADE")
    op.execute("DROP TABLE IF EXISTS partner_attributions CASCADE")
    op.execute("DROP TABLE IF EXISTS partner_agreements CASCADE")
    op.execute("DROP INDEX IF EXISTS ix_organization_partners")
    op.execute("ALTER TABLE organization DROP CONSTRAINT IF EXISTS ck_organization_kind")
    op.drop_column("organization", "kind")
