# SPDX-License-Identifier: AGPL-3.0-or-later
"""Equipo propio: de dónde salen el peso y la clase que lee el motor de permisos.

## El problema

Quien tiene un dron viejo, un montaje propio o una marca que no cubrimos no podía
darlo de alta como es debido, y sin darlo de alta no puede volarlo dentro de la
plataforma: ni libro de vuelo, ni mantenimiento, ni salir en un rodaje. El
catálogo, que existe para ayudar, acababa siendo una puerta cerrada.

Esto NO es la cola de propuestas (`catalog_proposals`, migración 0044). Aquella
sirve para que un modelo acabe en el catálogo **cuando lo aprobemos**; esta es
para poder usarlo **ya**, hoy, sin esperar a nadie.

## Y lo que cuesta

`weight_g` y `eas_class` no son ficha técnica: los lee el motor de permisos. El
peso decide si hace falta la comunicación a Interior; la ausencia de marcado de
clase por encima de 250 g es un IMPEDIMENTO en ciudad, no un trámite. Hasta hoy
esos dos números venían del catálogo, que revisamos nosotros contra la hoja del
fabricante. Si los pone el usuario, el motor tiene que seguir funcionando —y
sigue— pero un veredicto apoyado en un peso que escribió su dueño no vale lo
mismo que uno apoyado en el catálogo, y quien lo lee tiene derecho a saber cuál
de los dos está mirando.

De ahí las tres columnas:

- `equipment.catalog_model_id` — qué modelo del catálogo es esta unidad. Sobrevive
  a que su dueño corrija el peso: saber cuál es el modelo sigue sirviendo.
- `equipment.specs_source` — pregunta distinta: si el peso y la clase SIGUEN
  siendo los del catálogo. Se deriva en el servidor
  (`aerset_domain.catalog.resolve_specs_source`) y nunca se acepta del cliente,
  porque es una afirmación sobre nuestro propio trabajo de verificación.
- `permit_requests.unverified_inputs` — qué datos sin verificar sostienen ESTE
  trámite. Congelado en la fila, igual que el veredicto GIS de un spot: el
  trámite se mira días después de la evaluación que lo generó, y una advertencia
  recalculada al leer cambiaría por debajo de quien está actuando sobre ella.

## Por qué `UNKNOWN` y no `USER` para lo que ya había

Las filas anteriores a esta migración no dicen de dónde salieron sus números.
Muchas se rellenaron con el selector del catálogo, otras a mano, y no hay manera
de distinguirlas. Lo que sí se puede comprobar es si HOY coinciden exactamente
con una fila del catálogo, y eso es lo que hace el backfill: coincidencia exacta
de marca, modelo, peso y clase → `CATALOG`, porque es verificable ahora mismo.
Todo lo demás se queda en `UNKNOWN`, que se enseña como «sin registrar».

Ascender lo demás a `USER` sería inventarse un dato («lo puso el usuario») que no
consta, y a `CATALOG` sería peor todavía. Misma regla que el veredicto GIS: una
respuesta parcial aterriza en «desconocido» y nunca en «libre».

## La trampa del GRANT: comprobada, y no aplica aquí

Una columna nueva NO hereda un permiso por columna (0029 → 0037 → 0053). Pero
`equipment` y `permit_requests` no tienen lista de columnas: tienen el GRANT de
tabla completo que puso la 0026. Medido en la base local antes de escribir esto:

    select table_name, privilege_type from information_schema.table_privileges
     where grantee='aerset_app' and table_name in ('equipment','permit_requests');
    → equipment: SELECT/INSERT/UPDATE/DELETE · permit_requests: SELECT/INSERT/UPDATE/DELETE
    y cero filas en column_privileges fuera de esas.

Un GRANT de tabla sí alcanza a las columnas futuras, así que aquí no hace falta
ninguna línea de permisos. Como esa comprobación es de hoy y la migración se
ejecuta también mañana y en otra base, se deja ASERTADA abajo en vez de anotada:
si algún día alguien cambia esas tablas a permisos por columna, esto se entera al
migrar y no al guardar un formulario.

`equipment_models` sigue siendo SELECT para el rol de la aplicación. La clave
foránea no necesita más: la comprobación de integridad la hace Postgres con los
privilegios del dueño de la tabla, no con los de quien inserta.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0055"
# Encadenada a la 0054 (soporte), que otra rama añadió en paralelo. Aquí no hay
# solapamiento de tablas: aquella crea `support_tickets`, esta toca `equipment` y
# `permit_requests`. Si al integrar cambia el orden, basta con reapuntar esto.
down_revision = "0054"
branch_labels = None
depends_on = None

#: Un aparato sin marcado de clase se guarda como `LEGACY` en el inventario y
#: como NULL en el catálogo, y son el mismo hecho. Sin normalizar, cualquier
#: modelo legacy del catálogo saldría marcado como dato del usuario. Espejo en
#: SQL de `aerset_domain.catalog.normalize_eas_class`.
_CLASE = "upper(coalesce(nullif(btrim({col}), ''), 'LEGACY'))"


def upgrade() -> None:
    op.add_column(
        "equipment",
        sa.Column(
            "catalog_model_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("equipment_models.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    # Arranca en UNKNOWN para TODA fila existente: el valor honesto para algo que
    # no se sabe. Las nuevas las escribe la API con el valor derivado.
    op.add_column(
        "equipment",
        sa.Column(
            "specs_source",
            sa.String(10),
            nullable=False,
            server_default=sa.text("'UNKNOWN'"),
        ),
    )
    op.create_check_constraint(
        "ck_equipment_specs_source",
        "equipment",
        "specs_source in ('CATALOG', 'USER', 'UNKNOWN')",
    )

    # 1. El enlace al modelo, por marca y modelo. Se pone aunque el peso no
    #    cuadre: sigue siendo esa aeronave, con el peso corregido por su dueño.
    op.execute("""
        UPDATE equipment e
           SET catalog_model_id = m.id
          FROM equipment_models m
         WHERE lower(btrim(e.brand)) = lower(btrim(m.brand))
           AND lower(btrim(e.model)) = lower(btrim(m.model))
           AND e.catalog_model_id IS NULL
    """)

    # 2. Y solo donde los DOS números que lee el motor siguen siendo los del
    #    catálogo, la procedencia. Es lo único verificable hoy sobre filas
    #    escritas antes de que esto existiera.
    op.execute(f"""
        UPDATE equipment e
           SET specs_source = 'CATALOG'
          FROM equipment_models m
         WHERE e.catalog_model_id = m.id
           AND e.weight_g IS NOT DISTINCT FROM m.weight_g
           AND {_CLASE.format(col="e.eas_class")} = {_CLASE.format(col="m.eas_class")}
    """)

    op.add_column(
        "permit_requests",
        sa.Column(
            "unverified_inputs",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )

    # La trampa del GRANT, aserción y no comentario. Ver la cabecera.
    op.execute("""
        DO $$
        BEGIN
            IF to_regrole('aerset_app') IS NULL THEN
                RETURN;  -- base sin el rol de aplicación (algún entorno de prueba)
            END IF;
            IF NOT has_column_privilege('aerset_app', 'equipment', 'specs_source', 'UPDATE')
               OR NOT has_column_privilege(
                       'aerset_app', 'equipment', 'catalog_model_id', 'UPDATE')
               OR NOT has_column_privilege(
                       'aerset_app', 'permit_requests', 'unverified_inputs', 'UPDATE')
            THEN
                RAISE EXCEPTION
                    'aerset_app no puede escribir las columnas nuevas: estas tablas han '
                    'pasado a permisos por columna y hace falta un GRANT explicito';
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.drop_column("permit_requests", "unverified_inputs")
    op.drop_constraint("ck_equipment_specs_source", "equipment", type_="check")
    op.drop_column("equipment", "specs_source")
    op.drop_column("equipment", "catalog_model_id")
