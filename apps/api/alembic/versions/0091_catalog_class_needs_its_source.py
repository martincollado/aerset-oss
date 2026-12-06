# SPDX-License-Identifier: AGPL-3.0-or-later
"""Una fila del catálogo solo puede llevar la clase que su PROPIA fuente publica.

Secuela de la #232, con la regla de la #134 aplicada a la columna que la 0090
acaba de redefinir. `equipment_models.eas_class` significa «la certificación de
clase que existe para la producción ACTUAL de este modelo, **según su
`source_url`**», y `NULL` significa «esa página no publica ninguna». Cuatro filas
llevaban una clase que su fuente no dice en ninguna parte, así que decían algo
que este repositorio no puede sostener.

No es una errata de catálogo: `eas_class` es una de las dos columnas que lee el
motor de permisos, y desde la 0090 además decide si el alta desde el catálogo
PREGUNTA por la etiqueta física. Una clase sin respaldo es una pregunta hecha
sobre una certificación que quizá no exista, y una respuesta afirmativa a esa
pregunta es un `C1` escrito en un dossier.

## Las cuatro filas, medidas UNA A UNA el 2026-08-17

Cada fuente se descargó y se leyó; ninguna se dio por buena por su forma.

  DJI · Mavic 3 ......... C1 → NULL
  DJI · Mavic 3 Cine .... C1 → NULL
      Las dos citan `dji.com/es/support/product/mavic-3`, que es la MISMA página
      (una ficha retirada, del tipo que la 0064 puso: 200, redirige a
      `/global/support/product/mavic-3`, 571.785 bytes de HTML → 31.945
      caracteres de texto). En ese texto hay **cero apariciones de «Class», cero
      de «Clase» y cero de C0, C1 o C2**. La página publica la hoja entera del
      fabricante —los dos pesos, «Mavic 3: 895 g / Mavic 3 Cine: 899 g», uno al
      lado del otro— y no publica clase.

      La sonda no es de fiar sola, así que se corrió el mismo día, con el mismo
      código y contra el mismo host sobre dos controles: `mavic-3-classic`
      devuelve «Class C1 (EU)» y `mini-3-pro` devuelve «Class C0 (EU)». O sea que
      encuentra la clase cuando la hay, y en el Mavic 3 no la hay.

      Y hay una explicación que va más allá del hueco, la misma que la 0090 usó
      para negarse a añadir `eas_class_since`: el C1 del Mavic 3 llegó como un
      **kit de etiqueta que su dueño pide, por unidad y gratis**, desde el
      2022-12-09. Un aparato marcado con ese kit lo está porque alguien pegó la
      etiqueta, no porque el modelo salga certificado de fábrica. Así que aquí
      `NULL` no es «todavía no lo sabemos»: es la respuesta correcta sobre la
      producción del modelo.

  Autel · EVO Nano+ ..... C0 → NULL
  Autel · EVO Lite+ ..... C1 → NULL
      Las dos citan `https://www.autelrobotics.com`, que es la PORTADA pelada del
      fabricante: ruta vacía, o sea la definición literal de `fuente_util` y de
      `test_catalog_sources._es_portada`. Las dos están desde el primer día en
      `PENDING_A_SOURCE` como filas que se apoyan en nada. Medido el mismo
      día: **403 con 919 bytes**, la misma respuesta del CDN de Autel que la
      #134 registró para sus PDF, así que ni siquiera se puede leer. Una portada
      que contestara 200 tampoco publicaría la clase de nada.

## Qué NO hace esta migración, y por qué cada cosa

**No toca `weight_g` ni `source_url` de esas cuatro filas.** En el Mavic 3 y el
Cine la fuente respalda los dos pesos, así que el resto de la fila sigue en pie;
en las dos Autel la fuente no respalda nada, y eso ya está declarado como deuda
en `PENDING_A_SOURCE`. Cambiar una fuente sin haberla abierto es exactamente
lo que ese fichero existe para impedir, y la de Autel no se puede abrir (la #134
midió además que `shop.autelrobotics.com` publica menos y CONTRADICE las cifras
de viento de estas filas).

**No toca `equipment.eas_class` de ninguna unidad.** Es la regla de la 0066 y de
la 0090 al pie de la letra: lo archivado no se reclasifica solo. Quien tenga un
Mavic 3 con el kit puesto sigue teniendo un C1 escrito a mano y confirmado; lo
que se corrige es lo que decimos NOSOTROS.

**Y no toca las otras diez filas que llevan clase citando una portada.** Medido
el 2026-08-17 sobre el catálogo local: `Air 3`, `Air 3S`, `Avata 2`, `Flip`,
`Mavic 3 Pro`, `Mini 2 SE`, `Mini 3`, `Mini 4K`, `Mini 4 Pro` y `Neo` llevan una
clase y citan `https://www.dji.com`, o sea el mismo hueco que las dos Autel de
arriba. **Nulárselas es una decisión de producto y no un arreglo de datos**: son
justo los drones que vuela la gente, y dejarlas sin clase manda su alta a LEGACY
sin preguntar, que por encima de 250 g cambia el veredicto de una operación. Se
deja escrito, contado y fijado como deuda en
`test_catalog_sources.CLASS_LEANING_ON_A_HOME_PAGE` —una lista que solo puede
encoger— en vez de resolverse por la puerta de atrás de una migración cuyo
encargo eran cuatro filas. Leer esta migración como «las otras diez están bien»
es leerla al revés.

## LA TRAMPA DEL `FORCE`, otra vez, y aquí NO en la mitad que se ve

El catálogo (`equipment_models`) es dato de referencia: `relrowsecurity = f`,
comprobado en el catálogo del sistema. Ahí no hay guardia que levantar y la
condición se comprueba en vez de suponerse — si algún día esa tabla ganara RLS,
este `UPDATE` se llevaría cero filas en silencio.

La otra mitad SÍ la tiene. Nular la clase del catálogo deja obsoleta una
afirmación guardada en `equipment`: una unidad con `specs_source = 'CATALOG'`
que afirma una clase que su fila del catálogo ya no publica. `resolve_specs_source`
compara las dos clases normalizadas y devolvería `USER`, así que lo guardado
dejaría de derivarse de lo que hay. Y `equipment` es `FORCE`, y esta migración
corre como el dueño: sin contexto, el `UPDATE` de arreglo no casa con ninguna
fila, no da error y el despliegue sale en verde. Se levanta `FORCE` como la 0076,
la 0086, la 0088 y la 0090, y se COMPRUEBA que se levantó leyendo
`relforcerowsecurity`.

**El `CHECK` de la 0090 no puede saltar por esto y se midió antes de escribir
nada.** `ck_equipment_catalog_class_is_confirmed` mira tres columnas de
`equipment` (`specs_source`, `eas_class`, `class_label_confirmed_at`) y no nombra
`equipment_models`, así que un `UPDATE` sobre el catálogo no puede violarlo por
ningún camino. Lo que queda obsoleto no es la restricción: es la derivación. Por
eso el cinturón de aquí no es un `CHECK` validado sino un RESTO — como la 0088 —,
y por eso el arreglo se escribe con la condición GENERAL (la negación exacta de
`resolve_specs_source`) y no con la lista de los cuatro modelos: una fila con esa
forma es una afirmación falsa venga de donde venga.

**La dirección contraria NO se toca, y es deliberado.** Una unidad guardada como
`USER` porque decía `LEGACY` contra un catálogo que decía `C1` pasa a derivar
`CATALOG` en su próxima edición, ahora que las dos dicen lo mismo. No se
adelanta aquí: esta migración corrige afirmaciones que no podemos sostener, no
mejora las que ya fallan hacia el lado seguro.

**No se falla por un cero.** En local los tres números salen 4 / 0 / 0 (cuatro
filas de catálogo nuladas, cero unidades apuntando a ellas, cero restos); en stg
y en producción pueden ser otros. Lo que no puede quedar es un resto, y los
números se imprimen para que el registro del despliegue los lleve escritos allí
donde corra.
"""

from datetime import date

import sqlalchemy as sa
from alembic import op

revision = "0091"
down_revision = "0090"
branch_labels = None
depends_on = None

#: El día que se descargaron y se leyeron las cuatro fuentes. Va a `reviewed_at`
#: porque esa columna dice cuándo una persona contrastó la fila con su página, y
#: eso es exactamente lo que ha pasado hoy con estas cuatro.
REVIEWED = date(2026, 8, 17)

#: `(marca, modelo, la clase que llevaba)`. La clase se nombra para poder
#: CONDICIONAR el `UPDATE` a ella: si alguien la corrigió a mano por el panel,
#: manda quien editó y esta migración no le pisa la decisión — el criterio de la
#: 0064 con el peso del Osmo Pocket 4.
_WITHOUT_A_SOURCE: tuple[tuple[str, str, str], ...] = (
    ("DJI", "Mavic 3", "C1"),
    ("DJI", "Mavic 3 Cine", "C1"),
    ("Autel", "EVO Nano+", "C0"),
    ("Autel", "EVO Lite+", "C1"),
)


#: Espejo en SQL de `aerset_domain.catalog.normalize_eas_class`, copiado de la
#: 0090, que a su vez lo copió de la 0055. Una migración no puede importar del
#: dominio, así que la condición vive varias veces y todas tienen que decir lo
#: mismo: `test_class_label_is_the_units.py` cruza las dos formas.
def _marked(column: str) -> str:
    return f"upper(coalesce(nullif(btrim({column}), ''), 'LEGACY')) <> 'LEGACY'"


#: Una unidad que se anuncia verificada por nosotros afirmando una clase que su
#: fila del catálogo ya no publica. Es la negación exacta de la línea de
#: `resolve_specs_source` que compara las dos clases normalizadas.
_STALE_UNITS = f"""
    specs_source = 'CATALOG'
    AND catalog_model_id IS NOT NULL
    AND ({_marked("e.eas_class")})
    AND EXISTS (
        SELECT 1 FROM equipment_models m
         WHERE m.id = e.catalog_model_id
           AND NOT ({_marked("m.eas_class")})
    )
"""


def _the_catalogue_has_no_row_level_security(conn) -> None:
    """`equipment_models` es dato de referencia y no lleva RLS. Comprobado, no supuesto.

    Si algún día la ganara, el `UPDATE` de abajo se llevaría cero filas sin dar
    ningún error — que es el fallo que este fichero documenta cuatro párrafos más
    arriba para la OTRA tabla. Mejor reventar aquí.
    """
    forced = conn.execute(
        sa.text(
            "SELECT relrowsecurity OR relforcerowsecurity FROM pg_class "
            "WHERE oid = 'public.equipment_models'::regclass"
        )
    ).scalar_one()
    if forced:
        raise RuntimeError(
            "0091: `equipment_models` now has row-level security. Every count and "
            "every UPDATE from here on would be the one RLS allows rather than the "
            "real one, silently. Aborting before touching any row."
        )


def _clear_the_unbacked_classes(conn) -> int:
    """Las cuatro filas del catálogo. Devuelve cuántas se tocaron de verdad."""
    cleared = 0
    for brand, model, carried in _WITHOUT_A_SOURCE:
        touched = conn.execute(
            sa.text(
                "UPDATE equipment_models "
                "   SET eas_class = NULL, reviewed_at = :reviewed "
                " WHERE brand = :brand AND model = :model AND eas_class = :carried"
            ),
            {"brand": brand, "model": model, "carried": carried, "reviewed": REVIEWED},
        ).rowcount
        if not touched:
            # Ni error ni silencio: puede ser una base ya migrada (el segundo
            # `upgrade` de un ciclo down/up) o una fila que alguien corrigió por
            # el panel. Las dos son legítimas y las dos tienen que constar.
            print(f"0091: {brand} {model} was not carrying {carried}; left untouched.")
        cleared += touched
    return cleared


def _repair_the_units_that_leaned_on_them(conn) -> None:
    """La mitad con `FORCE`, con el guardia demostrablemente levantado."""
    apparent = conn.execute(
        sa.text(f"SELECT count(*) FROM equipment e WHERE {_STALE_UNITS}")
    ).scalar_one()

    op.execute("ALTER TABLE equipment NO FORCE ROW LEVEL SECURITY")
    still_forced = conn.execute(
        sa.text("SELECT relforcerowsecurity FROM pg_class WHERE oid = 'public.equipment'::regclass")
    ).scalar_one()
    if still_forced:
        raise RuntimeError(
            "0091: could not lift FORCE ROW LEVEL SECURITY on `equipment`, so every "
            "count from here on would be the one RLS allows rather than the real "
            "one. Aborting before touching any row."
        )

    real = conn.execute(
        sa.text(f"SELECT count(*) FROM equipment e WHERE {_STALE_UNITS}")
    ).scalar_one()

    # `USER` y no `UNKNOWN`, y la diferencia importa: aquí SÍ consta quién lo
    # afirmó. La 0090 puso `UNKNOWN` en las filas cuya clase la había puesto el
    # desplegable sin que nadie mirara el aparato; éstas llevan una confirmación
    # con fecha —el `CHECK` de la 0090 no admite otra cosa bajo `CATALOG`—, así
    # que su dueño dijo que sí. Lo que ya no es cierto es que el catálogo lo
    # respalde, y eso es exactamente lo que `USER` significa.
    repaired = conn.execute(
        sa.text(f"UPDATE equipment e SET specs_source = 'USER' WHERE {_STALE_UNITS}")
    ).rowcount
    left = conn.execute(
        sa.text(f"SELECT count(*) FROM equipment e WHERE {_STALE_UNITS}")
    ).scalar_one()

    # Devolver el guardia ANTES de afirmar nada, para que una afirmación que
    # falle no pueda dejar la tabla sin `FORCE`.
    op.execute("ALTER TABLE equipment FORCE ROW LEVEL SECURITY")

    print(
        f"0091: aircraft still claiming a catalogue class the catalogue no longer "
        f"publishes — RLS showed {apparent}, there were {real}, repaired {repaired}."
    )
    if repaired != real or left:
        raise RuntimeError(
            f"0091: the repair does not add up. There were {real}, {repaired} were "
            f"repaired and {left} remain."
        )


def upgrade() -> None:
    conn = op.get_bind()
    _the_catalogue_has_no_row_level_security(conn)
    cleared = _clear_the_unbacked_classes(conn)
    print(f"0091: catalogue rows whose own source publishes no class — cleared {cleared}.")
    _repair_the_units_that_leaned_on_them(conn)


def downgrade() -> None:
    """No-op, con el motivo escrito — la forma de la 0064 y la de la 0070.

    Volver a escribir un `C1` que la página del fabricante no dice en ninguna
    parte sería restaurar el fallo a propósito, y esta migración no tiene
    estructura que deshacer: no crea ninguna columna, ningún índice y ninguna
    restricción. Bajarla y volver a subirla es idempotente y sale con los tres
    números a cero, que ahí es la verdad.
    """
