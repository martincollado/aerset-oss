# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cerrar dos huecos que dejó la 0045, antes de que haya un solo dato dentro.

Los dos se ven al preguntarse qué puede LEER el rol de la aplicación, que es la
pregunta que la 0045 no se hizo porque estaba mirando quién puede ESCRIBIR.

## 1. `partner_attributions` no tenía RLS

Sin política, el rol de la aplicación ve todas las atribuciones: quién refirió a
quién, en toda la plataforma. No es catastrófico —no hay dinero ahí— pero es
exactamente el tipo de fuga entre clientes que este producto dice no tener, y
arreglarlo con la tabla vacía cuesta esta migración.

`ENABLE` y **no** `FORCE`, igual que `permit_rules`: la tabla es del rol dueño,
así que el back office la sigue leyendo entera —que es su trabajo— mientras la
aplicación queda limitada a lo suyo.

## 2. La aplicación podía leer el IBAN de cada colaborador

`partner_agreements.billing` guarda nombre fiscal, NIF e IBAN. La 0045 dio
`SELECT` sobre la tabla entera, así que cualquier consulta del estudio podía
sacarlos. La aplicación solo necesita resolver un código para atribuir: qué
acuerdo es, si está activo y de quién es.

**Un GRANT por columnas no sirve si existe el de tabla.** Enumerar columnas no
resta las demás; hay que REVOCAR el `SELECT` de tabla primero y conceder después
solo las que hacen falta. Es la misma trampa que ya mordió con `UPDATE` en la
0029, donde un `REVOKE UPDATE (columna)` no hizo nada porque había UPDATE de
tabla y la aplicación se subía los créditos a 999999.
"""

from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None

#: Lo único que la aplicación necesita para atribuir una conversión. `billing` no
#: está, y esa ausencia es el objetivo de media migración.
COLUMNAS_VISIBLES = (
    "id",
    "organization_id",
    "direction",
    "code",
    "rate",
    "status",
    "surfaces",
    "starts_at",
    "ends_at",
    "created_at",
)


def upgrade() -> None:
    op.execute("ALTER TABLE partner_attributions ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY partner_attributions_propias ON partner_attributions
            FOR SELECT USING (user_id = app_current_user())
    """)
    op.execute("""
        CREATE POLICY partner_attributions_crear ON partner_attributions
            FOR INSERT WITH CHECK (user_id = app_current_user())
    """)

    op.execute("REVOKE SELECT ON partner_agreements FROM aerset_app")
    op.execute(f"GRANT SELECT ({', '.join(COLUMNAS_VISIBLES)}) ON partner_agreements TO aerset_app")


def downgrade() -> None:
    op.execute("GRANT SELECT ON partner_agreements TO aerset_app")
    op.execute("DROP POLICY IF EXISTS partner_attributions_crear ON partner_attributions")
    op.execute("DROP POLICY IF EXISTS partner_attributions_propias ON partner_attributions")
    op.execute("ALTER TABLE partner_attributions DISABLE ROW LEVEL SECURITY")
