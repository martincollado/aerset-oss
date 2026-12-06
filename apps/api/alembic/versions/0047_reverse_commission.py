# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deshacer una comisión cuando el cobro que la generó se deshace.

Es la tercera regla dura del dominio y hasta ahora no tenía camino: el rol de la
aplicación no puede escribir en `partner_settlements` (0045, a propósito), así
que el webhook de Stripe —que es quien se entera de una devolución— no podía
retroceder nada.

## Automático y no «que lo mire alguien»

Una devolución llega días después, cuando la comisión ya está aprobada o pagada.
Dejarla a una revisión manual significa que la vía más rentable para un afiliado
deshonesto es traer clientes que paguen y pidan devolución: el dinero sale y
nadie cruza los dos hechos. Se retrocede sola, con el motivo escrito.

## Retroceder lo YA PAGADO también

Y no se corrige la fila: se marca `reversed` conservando `paid_at` y
`payout_ref`. Lo pagado se pagó — eso es un hecho contable— y lo que dice esta
fila es que además hay que reclamarlo. Reescribirla como si nunca se hubiera
pagado sería perder la única prueba de que salió dinero.
"""

from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION app_reverse_commission(
            p_external_ref text,
            p_reason text
        ) RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_afectadas integer;
        BEGIN
            -- Por REFERENCIA EXTERNA y no por id: quien llama es el webhook y lo
            -- que tiene en la mano es la factura de Stripe, no nuestro id. Una
            -- referencia puede tener comisión en varios acuerdos si algún día se
            -- reparte entre dos, así que se retroceden todas las que cuelguen.
            UPDATE partner_settlements
               SET status = 'reversed',
                   reversed_reason = p_reason
             WHERE external_ref = p_external_ref
               AND status <> 'reversed';

            GET DIAGNOSTICS v_afectadas = ROW_COUNT;
            RETURN v_afectadas;
        END;
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION app_reverse_commission FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_reverse_commission TO aerset_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_reverse_commission(text, text)")
