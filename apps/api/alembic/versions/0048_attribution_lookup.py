# SPDX-License-Identifier: AGPL-3.0-or-later
"""Una puerta para que el webhook resuelva una atribución sin abrir la tabla.

## El fallo que arregla, y cómo se habría manifestado

La 0046 puso RLS en `partner_attributions` con la política `user_id =
app_current_user()`. Correcta para el estudio, donde siempre hay alguien
identificado. **Y ciega para el webhook de Stripe**, que no tiene usuario: sin
contexto, `app_current_user()` es NULL, la política no se cumple y la consulta
devuelve cero filas.

El resultado no habría sido un error. Habría sido que **no se devenga ni una
comisión, nunca, y nada lo dice** — el webhook contesta 200, Stripe se queda
tranquilo y el colaborador reclama tres meses después. De los modos de fallo que
puede tener este sistema, ese es el más caro de detectar.

## Por qué una función y no una política más

La tentación es añadir «o cuando no hay usuario, déjalo ver todo». Eso convierte
la ausencia de contexto en un permiso, que es exactamente el patrón que hace
inútil una RLS: cualquier consulta que olvide fijar el usuario pasaría a verlo
todo, y esa consulta se escribe sola con el tiempo.

Una función `SECURITY DEFINER` expone UNA pregunta concreta —«¿de quién es este
cliente de Stripe?»— y nada más. La tabla sigue cerrada.

## Devuelve lo justo para calcular, y el cálculo NO está aquí

Sale el porcentaje del acuerdo y cuántas comisiones lleva esa atribución, y con
eso Python decide el importe con `commission_for()`. El tope de meses y el
redondeo viven en el dominio, con tests, y traerlos a SQL sería partir en dos la
regla que dice cuánto se paga.
"""

from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION app_attribution_for_customer(p_customer text)
        RETURNS TABLE (
            attribution_id uuid,
            agreement_id uuid,
            rate numeric,
            already_accrued integer
        )
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public
        AS $$
            SELECT t.id,
                   a.id,
                   a.rate,
                   (SELECT count(*)::integer FROM partner_settlements s
                     WHERE s.attribution_id = t.id AND s.status <> 'reversed')
              FROM tenant_settings ts
              JOIN partner_attributions t ON t.tenant_id = ts.tenant_id
              JOIN partner_agreements a ON a.id = t.agreement_id
             WHERE ts.stripe_customer_id = p_customer
               -- Solo `outbound`: una factura NUESTRA a un cliente solo puede
               -- generar comisión hacia quien nos trajo a ese cliente.
               AND a.direction = 'outbound'
               -- Y solo si el acuerdo está vivo. Uno pausado deja de devengar
               -- desde ya, que es para lo que sirve pausarlo.
               AND a.status = 'active'
             LIMIT 1
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION app_attribution_for_customer FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_attribution_for_customer TO aerset_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_attribution_for_customer(text)")
