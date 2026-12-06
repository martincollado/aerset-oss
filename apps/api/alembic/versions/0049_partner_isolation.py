# SPDX-License-Identifier: AGPL-3.0-or-later
"""Un colaborador ve lo suyo y nada más, con la misma RLS que todo lo demás.

Hasta ahora daba igual: nadie de fuera entraba a estas tablas. Con la UI de
`/colaboracion` sí entran, y entonces «el rol de la aplicación puede leer
cualquier acuerdo» deja de ser una nota y pasa a ser que una academia ve el
código y el porcentaje de la academia rival.

## Se apoya en el contexto que YA existe

`app.tenant_id` es el id de la organización activa de quien pide, y para un
colaborador esa organización ES la suya. Así que la política es la de siempre
—`organization_id = app_current_tenant()`— y no hace falta un mecanismo nuevo.
Reusar el que lleva meses probado vale más que inventar uno para este caso.

`ENABLE` y no `FORCE`: el back office entra con el rol dueño y tiene que verlo
todo, que es su trabajo. Mismo patrón que `permit_rules` y `partner_attributions`.

## Y una puerta para el código, porque si no la atribución se rompe

Resolver un `?ref=` es leer el acuerdo de OTRO — el de quien te trajo — con el
contexto de quien se acaba de registrar. La política lo bloquearía, y otra vez
en silencio: cero filas, ninguna atribución, ningún error.

Ya pasó exactamente eso hace una hora con `partner_attributions` (0048). Esta
migración añade la puerta ANTES de que muerda, en vez de después:
`app_agreement_by_code()` contesta UNA pregunta y no abre la tabla.
"""

from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE partner_agreements ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY partner_agreements_propios ON partner_agreements
            FOR SELECT USING (organization_id = app_current_tenant())
    """)

    op.execute("ALTER TABLE partner_settlements ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY partner_settlements_propias ON partner_settlements
            FOR SELECT USING (
                agreement_id IN (
                    SELECT id FROM partner_agreements
                     WHERE organization_id = app_current_tenant()
                )
            )
    """)

    # La puerta para atribuir. Devuelve lo justo para decidir —quién es, de quién
    # y si está vivo— y NUNCA `billing`, que es lo que la 0046 acaba de cerrar.
    op.execute("""
        CREATE FUNCTION app_agreement_by_code(p_code text)
        RETURNS TABLE (agreement_id uuid, organization_id text, status text)
        LANGUAGE sql
        STABLE
        SECURITY DEFINER
        SET search_path = public
        AS $$
            SELECT a.id, a.organization_id, a.status
              FROM partner_agreements a
             WHERE upper(a.code) = upper(p_code)
             LIMIT 1
        $$
    """)
    op.execute("REVOKE ALL ON FUNCTION app_agreement_by_code FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_agreement_by_code TO aerset_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_agreement_by_code(text)")
    op.execute("DROP POLICY IF EXISTS partner_settlements_propias ON partner_settlements")
    op.execute("ALTER TABLE partner_settlements DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS partner_agreements_propios ON partner_agreements")
    op.execute("ALTER TABLE partner_agreements DISABLE ROW LEVEL SECURITY")
