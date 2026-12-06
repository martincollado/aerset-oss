# SPDX-License-Identifier: AGPL-3.0-or-later
"""El marcado de clase es de la UNIDAD, no del modelo (issue #232).

## Lo que estaba guardado

`equipment_models.eas_class` dice qué certificación de clase existe para la
producción ACTUAL de un modelo. El alta desde el catálogo lo copiaba tal cual a
la unidad y `resolve_specs_source` lo daba por `CATALOG`, o sea por verificado
por nosotros. Un DJI Mini 3 Pro comprado antes de la certificación NO lleva la
etiqueta, y sin etiqueta física no es un C0: es un aparato en régimen
transitorio, que es otro régimen. El par acaba en el motor de permisos, así que
lo que se apoyaba en una etiqueta que quizá no existe era un veredicto de
papeleo.

Medido en la base local el 2026-08-16, antes de tocar nada: **4 aparatos, 2 con
`specs_source = CATALOG` y una clase real (un C0 y un C2)** — o sea la mitad del
inventario afirmando una etiqueta que nadie ha mirado. En el catálogo, 18 de 69
filas llevan clase.

## Qué hace esta migración

1. `equipment.class_label_confirmed_at` — cuándo su dueño confirmó que ESTA
   unidad lleva la etiqueta física. Empieza en NULL para todo el mundo, como
   `permit_rules.lead_time_verified` empieza en `false`: confirmar es un acto que
   alguien realiza.
2. Las filas heredadas dejan de anunciarse como verificadas: `CATALOG` →
   `UNKNOWN` allí donde hay una clase real sin confirmar.
3. Dos `CHECK`, los dos VALIDADOS, que impiden volver a escribir el par.

### Por qué `UNKNOWN` y no `USER`, y por qué la CLASE no se toca

La regla de la 0066 se respeta al pie de la letra: **lo archivado no se
reclasifica solo**. `eas_class` no se toca ni una fila — un C0 sigue diciendo C0
y a su dueño se le PREGUNTA desde la ficha. Lo que sí se corrige es una
afirmación NUESTRA sobre nuestro propio trabajo, que es la única que nos toca
corregir: `specs_source` decía «esto lo verificamos nosotros» de algo que no
podíamos verificar. Dejarlo puesto sería seguir imprimiendo la mentira hasta que
alguien conteste.

Y el valor es `UNKNOWN` por el argumento literal de la 0055: no consta quién
afirmó que esa unidad lleva la etiqueta. `USER` diría que lo puso su dueño, que
es justo lo que no ocurrió — lo puso el desplegable. `UNKNOWN` además es el peor
rango de `SPEC_SOURCE_RANK`, así que `worst_spec_source` hace que el rodaje avise
mientras la pregunta siga sin contestar: falla hacia avisar de más.

El marcador de «hay que volver a preguntar» no es este valor, que se confunde con
las filas anteriores a la 0055. Es **una clase real con la confirmación a NULL**,
que es exacto y además alcanza a las filas viejas, que necesitan la pregunta
igual.

## LA TRAMPA DEL `FORCE`, y aquí muerde un UPDATE DE ARREGLO

`equipment` es `FORCE ROW LEVEL SECURITY` (0026) y esta migración corre como el
dueño. `tenant_isolation` es `tenant_id = app_current_tenant()`, que sin contexto
es NULL: **el `UPDATE` no casaría con ninguna fila, no daría ningún error y el
despliegue saldría en verde** con las filas heredadas intactas. Invisible en
local, donde el dueño es superusuario.

Hay una `equipment_platform_select` (0052) detrás del interruptor `app.platform`,
pero es **solo de `SELECT`**: apoyarse en ella dejaría el conteo bien y la
escritura a cero, que es el peor reparto posible. Y aunque existiera una de
`UPDATE`, apoyarse en una política significa que el día que desaparezca el
arreglo Y la comprobación que lo verifica quedarían los dos capados a la vez, o
sea pasando por vacuidad. Se levanta `FORCE`, como la 0076, la 0086 y la 0088:
`relforcerowsecurity` se lee del catálogo y no puede mentir así.

El cinturón no es un conteo: son los `CHECK` **VALIDADOS**. `VALIDATE` es DDL, no
pasa por la RLS y ve las filas que el `SELECT` pudo esconder, así que un arreglo
que no arregló nada revienta el despliegue en vez de terminar bien. Es el mismo
cinturón que el `NOT NULL` de la 0076 y el de la 0089. `NOT_VALIDATED_WITH_REASON`
sigue VACÍA.

**No se falla por un cero.** En stg y en producción puede haber cero filas
heredadas y eso es la verdad; lo que no puede quedar es un RESTO. Los tres
números se imprimen para que el registro del despliegue los lleve escritos allí
donde corra.

## Lo que NO se añade: `eas_class_since`

Se comprobó contra tres fuentes reales el 2026-08-16 en vez de decidirlo de
memoria. Ninguna publica la fecha; y la tercera dice algo más fuerte que un
hueco. El detalle está en `EquipmentModel.eas_class`.
"""

import sqlalchemy as sa
from alembic import op

revision = "0090"
down_revision = "0089"
branch_labels = None
depends_on = None

#: Espejo en SQL de `aerset_domain.catalog.normalize_eas_class`, copiado de la
#: 0055 palabra por palabra. Una migración no puede importar del dominio, así que
#: la condición vive dos veces y las dos tienen que decir lo mismo:
#: `test_class_label_is_the_units.py` las cruza sobre las mismas filas.
_MARKED = "upper(coalesce(nullif(btrim(eas_class), ''), 'LEGACY')) <> 'LEGACY'"

#: La coexistencia prohibida, decidida en `resolve_specs_source`: `CATALOG`
#: afirma NUESTRA verificación, y la etiqueta física de una unidad no la puede
#: verificar el catálogo. La escribe la base y no la ruta porque las filas que la
#: 0086 tuvo que arreglar no habían entrado por ninguna ruta de este producto.
_CATALOG_NEEDS_CONFIRMATION = (
    f"specs_source <> 'CATALOG' OR NOT ({_MARKED}) OR class_label_confirmed_at IS NOT NULL"
)

#: Y la simétrica: una confirmación sobre un aparato sin marcado no confirma
#: nada. Sin ella quedaría una fecha respaldando el vacío, que es peor que la
#: ausencia porque se lee como un dato.
_CONFIRMATION_NEEDS_A_CLASS = f"class_label_confirmed_at IS NULL OR ({_MARKED})"

#: Lo que hay que arreglar: se anuncia verificado por nosotros y descansa en una
#: etiqueta que nadie ha confirmado.
_INHERITED = f"specs_source = 'CATALOG' AND ({_MARKED}) AND class_label_confirmed_at IS NULL"


def _repair(conn) -> None:
    """El arreglo, con el guardia demostrablemente levantado."""
    # 1. LA MENTIRA, tomada ANTES de tocar nada: lo que habría contestado la
    #    consulta evidente. En producción es lo que la RLS deje ver; en un
    #    portátil coincide con la verdad, porque allí el dueño es superusuario.
    apparent = conn.execute(
        sa.text(f"SELECT count(*) FROM equipment WHERE {_INHERITED}")
    ).scalar_one()

    # 2. Levantar `FORCE`. ACCESS EXCLUSIVE, dentro de la transacción de Alembic.
    op.execute("ALTER TABLE equipment NO FORCE ROW LEVEL SECURITY")

    # 3. Y COMPROBARLO. Un recuento «de verdad» tomado con el guardia puesto
    #    sería otra mentira con mejor prosa.
    still_forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.equipment'::regclass")
    ).scalar_one()
    if still_forced:
        raise RuntimeError(
            "0090: could not lift FORCE ROW LEVEL SECURITY on `equipment`, so every "
            "count from here on would be the one RLS allows rather than the real "
            "one. Aborting before touching any row."
        )

    real = conn.execute(sa.text(f"SELECT count(*) FROM equipment WHERE {_INHERITED}")).scalar_one()

    # 4. Corregir la PROCEDENCIA y nada más. `eas_class` no se toca: la regla de
    #    la 0066 es que a lo archivado se le pregunta, no se le reclasifica.
    repaired = conn.execute(
        sa.text(f"UPDATE equipment SET specs_source = 'UNKNOWN' WHERE {_INHERITED}")
    ).rowcount

    left = conn.execute(sa.text(f"SELECT count(*) FROM equipment WHERE {_INHERITED}")).scalar_one()

    # 5. Devolver el guardia ANTES de afirmar nada, para que una afirmación que
    #    falle no pueda dejar la tabla sin `FORCE`.
    op.execute("ALTER TABLE equipment FORCE ROW LEVEL SECURITY")

    print(
        f"0090: class inherited from the catalogue with nobody having confirmed the "
        f"label — RLS showed {apparent}, there were {real}, repaired {repaired}."
    )

    if repaired != real or left:
        raise RuntimeError(
            f"0090: the repair does not add up. There were {real}, {repaired} were "
            f"repaired and {left} remain."
        )


def upgrade() -> None:
    conn = op.get_bind()

    # La columna primero: el arreglo la lee para no pisar una confirmación que ya
    # existiera, y hoy no existe ninguna, pero la condición tiene que ser la
    # misma que vigilará el `CHECK` — dos formas de decirlo se separan.
    op.add_column(
        "equipment",
        sa.Column("class_label_confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )

    _repair(conn)

    # Los cinturones. VALIDADOS los dos: si el `UPDATE` de arriba se hubiera
    # llevado cero filas por la trampa del `FORCE`, esto es DDL —no pasa por la
    # RLS— y revienta con «violates check constraint» en vez de dejar el
    # despliegue en verde con la afirmación falsa intacta.
    op.execute(
        "ALTER TABLE equipment ADD CONSTRAINT ck_equipment_catalog_class_is_confirmed "
        f"CHECK ({_CATALOG_NEEDS_CONFIRMATION})"
    )
    op.execute(
        "ALTER TABLE equipment ADD CONSTRAINT ck_equipment_confirmation_needs_a_class "
        f"CHECK ({_CONFIRMATION_NEEDS_A_CLASS})"
    )

    # La trampa del GRANT, aserción y no comentario — la forma que dejó escrita la
    # 0055 para estas dos mismas tablas. Una columna nueva no hereda un permiso
    # POR COLUMNA, y el síntoma no es que el campo se pierda: es un `permission
    # denied` que se lleva por delante el UPDATE entero.
    op.execute("""
        DO $$
        BEGIN
            IF to_regrole('aerset_app') IS NULL THEN
                RETURN;  -- base sin el rol de aplicacion (algun entorno de prueba)
            END IF;
            IF NOT has_column_privilege(
                    'aerset_app', 'equipment', 'class_label_confirmed_at', 'UPDATE')
            THEN
                RAISE EXCEPTION
                    'aerset_app no puede escribir class_label_confirmed_at: esta tabla '
                    'ha pasado a permisos por columna y hace falta un GRANT explicito';
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute(
        "ALTER TABLE equipment DROP CONSTRAINT IF EXISTS ck_equipment_confirmation_needs_a_class"
    )
    op.execute(
        "ALTER TABLE equipment DROP CONSTRAINT IF EXISTS ck_equipment_catalog_class_is_confirmed"
    )
    op.drop_column("equipment", "class_label_confirmed_at")
    # La procedencia NO se devuelve a `CATALOG`: era una afirmación que no
    # podíamos sostener, así que restaurarla sería restaurar el fallo. Y las
    # filas de antes de esta migración no llevan nada que diga cuáles eran.
