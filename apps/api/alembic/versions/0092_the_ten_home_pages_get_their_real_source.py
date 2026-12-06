# SPDX-License-Identifier: AGPL-3.0-or-later
"""Las diez filas que citaban la portada de DJI pasan a citar su ficha REAL.

Secuela directa de la 0091, que dejó esas diez escritas y sin tocar en
`test_catalog_sources.CLASS_LEANING_ON_A_HOME_PAGE` —«una lista que solo puede
encoger»— porque nularlas era una decisión de producto y no un arreglo de datos.
La decisión del dueño es la tercera salida, la que aquella migración no podía
tomar sola: **RE-FUENTEAR**. Cada fila pasa a citar la página que de verdad
publica sus números, y la clase se queda si esa página la publica.

`eas_class` sigue significando lo que dice la 0090 —«la certificación que existe
para la producción ACTUAL de este modelo, **según su `source_url`**»— y `NULL`
sigue significando «esa página no publica ninguna». Lo que cambia aquí no es el
significado: es que nueve de estas diez filas por fin tienen una página detrás.

## LAS DIEZ, LEÍDAS UNA A UNA EL 2026-08-19

Cada página se descargó, se convirtió a texto y se leyó. Ninguna se dio por buena
por su forma, por su tamaño ni por su código de estado — que es justo lo que la
trampa de abajo castiga.

  NUEVE CONSERVAN SU CLASE, porque su página la publica bajo la etiqueta
  `Class`, con el mismo vocabulario que la 0091 usó de control sobre
  `mavic-3-classic` («Class C1 (EU)») y `mini-3-pro` («Class C0 (EU)»):

    DJI · Neo ........... C0  ·  /global/neo/specs .......... «Class C0 (EU)»
    DJI · Flip .......... C0  ·  /global/flip/specs ......... «Class C0 (EU)»
    DJI · Mini 2 SE ..... C0  ·  /global/mini-2-se/specs .... «Class C0 (EU)»
    DJI · Mini 3 ........ C0  ·  /global/mini-3/specs ....... «Class C0 (EU)»
    DJI · Mini 4 Pro .... C0  ·  /global/mini-4-pro/specs ... «Class C0 (EU)»
    DJI · Air 3S ........ C1  ·  /global/air-3s/specs ....... «Class C1 (EU)»
    DJI · Mavic 3 Pro ... C2  ·  /global/mavic-3-pro/specs .. «Class C2 (EU)»
    DJI · Avata 2 ....... C1  ·  /global/avata-2/specs ...... «Class C1 (EU)»
    DJI · Air 3 ......... C1  ·  /es/support/product/air-3 .. «Class C1 (EU)»

  El `Air 3` es el único de los nueve que va por la ruta de RETIRADO, y se
  decidió midiendo y no suponiendo: `/global/air-3/specs` contesta **200 con 245
  bytes y un `meta refresh`**, o sea la firma exacta de la ficha retirada que
  documenta `seed.dji_support`, mientras los otros ocho contestan 200 con 96-108
  KB de ficha entera. La página de soporte publica los mismos 720 g y la misma
  clase, más una frase que lo dice con todas las letras: «DJI Air 3 is C1
  certified by the European Union Aviation Safety Agency (EASA)».

  UNA SE NULA, y es la fila que no tiene página:

    DJI · Mini 4K ....... C0 → NULL  ·  sigue citando la portada

      `/global/mini-4k/specs` contesta **404** (con 311.201 bytes de cuerpo, que
      es por lo que aquí se mira el código y jamás el tamaño — la lección que la
      0064 aprendió con el ANAFI Ai). Y su página de soporte **no existe**: ver
      la trampa nueva de abajo. O sea que DJI no publica hoy ninguna ficha del
      Mini 4K, y una fila no puede llevar una clase que ninguna página suya dice.
      Se queda exactamente como las dos Autel de la 0091: clase a `NULL`, fuente
      en la portada y declarada como deuda en `PENDING_A_SOURCE`.

      **No se le inventa una fuente.** `store.dji.com/product/dji-mini-4k` existe
      —lo usa `scripts/fuentes_catalogo.tsv` para la FOTO— y está descartado por
      lo que ya midió la #134: es un escaparate pintado en el navegador, 289.993
      bytes de HTML que se reducen a 711 caracteres de texto, cero apariciones de
      «Peso». Cambiar una página muerta por una muda es empeorar disimulando.

## LA TRAMPA NUEVA, MEDIDA HOY: `/es/support/product/<slug>` ES UN CAJÓN DE SASTRE

Este fichero ya documenta tres trampas de dji.com (el idioma por geografía, el
prefijo «Tiempo máx. de vuelo» y la etiqueta con varias cifras). Ésta es la
cuarta y es peor, porque premia exactamente al que comprueba:

    /es/support/product/mini-4k .................. 200 · 1.014.993 bytes
    /es/support/product/esto-no-existe-jamas-12345 200 · 1.014.993 bytes
    /es/support/product/zzzzz .................... 200 · 1.014.993 bytes
    /es/support/product/air-3 .................... 200 ·   528.730 bytes
    /es/support/product/mavic-3 .................. 200 ·   576.771 bytes

Un slug inexistente contesta **200 con un megabyte de HTML**, byte a byte el
mismo para cualquier basura, y ese megabyte es el armazón de soporte (menú,
selector de país, pie) sin **una sola** aparición de «Takeoff Weight» ni de
«Class». Así que la señal de la 0064 —«una ficha retirada contesta 200 con
204-719 bytes y un `meta refresh`»— identifica la ficha MUERTA y no dice nada de
la INEXISTENTE: aquí lo que hay es una página enorme, viva y vacía. Cualquier
comprobación que mire «¿contestó?» o «¿es grande?» da por bueno el Mini 4K, y una
que mire el `meta refresh` también, porque las fichas de soporte buenas también lo
llevan (el `air-3` lo lleva y publica los 720 g igual). **Lo único que separa las
dos es leer la página y buscar el dato.**

## LOS PESOS: DOS FILAS NO LOS TIENEN RESPALDADOS, Y NO SE TOCAN

El encargo era corregir un peso solo si la página es inequívoca. Siete de los
nueve coinciden al gramo con lo guardado —135, 246, 248, 720, 724, 958 y 377— y
los otros dos no coinciden con nada porque **su página no publica ninguna cifra**:

    DJI · Flip ......... guardado 195 g · la página dice «< 249 g»
    DJI · Mini 4 Pro ... guardado 249 g · la página dice «< 249 g»

`< 249 g` es el encuadre regulatorio, no una medida: en la ficha del Flip hay
**cero apariciones de «195»**. Así que las dos filas llevan un peso que su propia
página no dice, que es la regla de la #134 incumplida — y aun así no se tocan,
por dos motivos que apuntan al mismo sitio. Uno, no hay a qué corregirlas: una
desigualdad no es un número, y escribir 248 «porque es menos de 249» sería
inventarse un dato con aspecto de medida. Dos, `weight_g` es `NOT NULL`, así que
aquí no existe la salida que sí tiene `eas_class` — vaciar la columna no es una
opción y por eso este caso se ANOTA en vez de resolverse por la puerta de atrás
de una migración cuyo encargo era la clase. Queda escrito en
`test_catalog_sources.WEIGHT_ITS_PAGE_DOES_NOT_PUBLISH`, otra lista que solo
puede encoger.

## LA TRAMPA DEL `FORCE`, y aquí SOLO en la mitad que no se ve

El catálogo (`equipment_models`) es dato de referencia: `relrowsecurity = f`,
comprobado contra el catálogo del sistema en vez de suponerse — si algún día esa
tabla ganara RLS, todos los `UPDATE` de aquí se llevarían cero filas en silencio.

La otra mitad SÍ la tiene, y la abre la ÚNICA fila que cambia de clase. Nular la
clase del Mini 4K deja obsoleta una afirmación guardada en `equipment`: una unidad
con `specs_source = 'CATALOG'` que afirma una clase que su fila del catálogo ya no
publica. `resolve_specs_source` compara las dos clases normalizadas y devolvería
`USER`, así que lo guardado dejaría de derivarse de lo que hay. Y `equipment` es
`FORCE`, y esta migración corre como el dueño: sin contexto, el `UPDATE` de
arreglo no casa con ninguna fila, no da error y el despliegue sale en verde. Se
levanta `FORCE` como la 0076, la 0086, la 0088, la 0090 y la 0091, y se COMPRUEBA
que se levantó leyendo `relforcerowsecurity`.

**La condición del arreglo es la GENERAL y no la lista de modelos**, copiada de la
0091 palabra por palabra: es la negación exacta de la línea de
`resolve_specs_source` que compara las dos clases, y una fila con esa forma es una
afirmación falsa venga de donde venga. Escribirla contra `Mini 4K` dejaría fuera
lo que ya estuviera mal por otro camino.

**La dirección contraria NO se toca, y es deliberado**, igual que en la 0091: las
nueve filas que CONSERVAN su clase no mueven nada en `equipment` —su clase no
cambia—, y una unidad guardada como `USER` que hoy pase a derivar `CATALOG` lo
hará en su próxima edición. Esta migración corrige afirmaciones que no podemos
sostener; no mejora las que ya fallan hacia el lado seguro.

**No se falla por un cero.** En local los números salen 9 re-fuenteadas / 1 nulada
/ 0 unidades apuntando a ella / 0 restos; en stg y en producción pueden ser otros
—el catálogo de un portátil no es el de producción, que es lo que midió la 0064—.
Lo que no puede quedar es un resto, y los números se imprimen para que el registro
del despliegue los lleve escritos allí donde corra.
"""

from datetime import date

import sqlalchemy as sa
from alembic import op

revision = "0092"
down_revision = "0091"
branch_labels = None
depends_on = None

#: El día que se descargaron y se leyeron las diez páginas. Va a `reviewed_at`
#: porque esa columna dice cuándo una persona contrastó la fila con su página, y
#: eso es exactamente lo que ha pasado hoy con estas diez —las nueve que ganan
#: fuente y la que se queda sin ella, que también se ha leído.
REVIEWED = date(2026, 8, 19)

#: La portada pelada que las diez citaban. Se nombra para poder CONDICIONAR los
#: `UPDATE` a ella: si alguien ya re-fuenteó una fila a mano por el panel, manda
#: quien editó y esta migración no le pisa la decisión — el criterio de la 0064
#: con el peso del Osmo Pocket 4 y el de la 0091 con las cuatro clases.
HOME_PAGE = "https://www.dji.com"

#: `(marca, modelo, la clase que lleva, su página REAL)`. Las nueve filas cuya
#: página publica la clase: conservan lo que llevaban y ganan la fuente que lo
#: respalda. La clase se nombra además de la portada porque las dos condiciones
#: juntas son lo que distingue «nadie ha tocado esta fila» de «alguien la editó».
_RE_SOURCED: tuple[tuple[str, str, str, str], ...] = (
    ("DJI", "Neo", "C0", "https://www.dji.com/global/neo/specs"),
    ("DJI", "Flip", "C0", "https://www.dji.com/global/flip/specs"),
    ("DJI", "Mini 2 SE", "C0", "https://www.dji.com/global/mini-2-se/specs"),
    ("DJI", "Mini 3", "C0", "https://www.dji.com/global/mini-3/specs"),
    ("DJI", "Mini 4 Pro", "C0", "https://www.dji.com/global/mini-4-pro/specs"),
    ("DJI", "Air 3S", "C1", "https://www.dji.com/global/air-3s/specs"),
    ("DJI", "Mavic 3 Pro", "C2", "https://www.dji.com/global/mavic-3-pro/specs"),
    ("DJI", "Avata 2", "C1", "https://www.dji.com/global/avata-2/specs"),
    # El único RETIRADO de los diez: `/global/air-3/specs` contesta 200 con 245
    # bytes y un `meta refresh`, y esto es adonde apunta.
    ("DJI", "Air 3", "C1", "https://www.dji.com/es/support/product/air-3"),
)

#: `(marca, modelo, la clase que llevaba)`. La única fila sin página ninguna: se
#: le quita la clase y se le DEJA la portada, porque no hay a qué mover la fuente
#: y mover una fuente sin haberla abierto es lo que este trabajo existe para
#: impedir. Sigue siendo deuda declarada en `PENDING_A_SOURCE`.
_WITHOUT_A_PAGE: tuple[tuple[str, str, str], ...] = (("DJI", "Mini 4K", "C0"),)


#: Espejo en SQL de `aerset_domain.catalog.normalize_eas_class`, copiado de la
#: 0091, que lo copió de la 0090, que lo copió de la 0055. Una migración no puede
#: importar del dominio, así que la condición vive varias veces y todas tienen que
#: decir lo mismo: `test_class_label_is_the_units.py` cruza las dos formas.
def _marked(column: str) -> str:
    return f"upper(coalesce(nullif(btrim({column}), ''), 'LEGACY')) <> 'LEGACY'"


#: Una unidad que se anuncia verificada por nosotros afirmando una clase que su
#: fila del catálogo ya no publica. Es la negación exacta de la línea de
#: `resolve_specs_source` que compara las dos clases normalizadas, y es GENERAL a
#: propósito: una fila con esa forma es una afirmación falsa venga de donde venga.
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

    Si algún día la ganara, los `UPDATE` de abajo se llevarían cero filas sin dar
    ningún error — que es el fallo que este fichero documenta para la OTRA tabla.
    Mejor reventar aquí.
    """
    forced = conn.execute(
        sa.text(
            "SELECT relrowsecurity OR relforcerowsecurity FROM pg_class "
            "WHERE oid = 'public.equipment_models'::regclass"
        )
    ).scalar_one()
    if forced:
        raise RuntimeError(
            "0092: `equipment_models` now has row-level security. Every count and "
            "every UPDATE from here on would be the one RLS allows rather than the "
            "real one, silently. Aborting before touching any row."
        )


def _point_each_row_at_its_own_page(conn) -> int:
    """Las nueve que conservan la clase. Devuelve cuántas se tocaron de verdad."""
    moved = 0
    for brand, model, carried, source_url in _RE_SOURCED:
        touched = conn.execute(
            sa.text(
                "UPDATE equipment_models "
                "   SET source_url = :source_url, reviewed_at = :reviewed "
                " WHERE brand = :brand AND model = :model "
                "   AND source_url = :home AND eas_class = :carried"
            ),
            {
                "brand": brand,
                "model": model,
                "carried": carried,
                "home": HOME_PAGE,
                "source_url": source_url,
                "reviewed": REVIEWED,
            },
        ).rowcount
        if not touched:
            # Ni error ni silencio: puede ser una base ya migrada (el segundo
            # `upgrade` de un ciclo down/up) o una fila que alguien re-fuenteó o
            # reclasificó por el panel. Las tres son legítimas y las tres constan.
            print(f"0092: {brand} {model} was not a {carried} on the home page; left untouched.")
        else:
            print(f"0092: {brand} {model} — class {carried} kept, source now {source_url}")
        moved += touched
    return moved


def _clear_the_row_with_no_page(conn) -> int:
    """La única sin página. La fuente NO se mueve: no hay adónde moverla."""
    cleared = 0
    for brand, model, carried in _WITHOUT_A_PAGE:
        touched = conn.execute(
            sa.text(
                "UPDATE equipment_models "
                "   SET eas_class = NULL, reviewed_at = :reviewed "
                " WHERE brand = :brand AND model = :model AND eas_class = :carried"
            ),
            {"brand": brand, "model": model, "carried": carried, "reviewed": REVIEWED},
        ).rowcount
        if not touched:
            print(f"0092: {brand} {model} was not carrying {carried}; left untouched.")
        else:
            print(
                f"0092: {brand} {model} — class {carried} CLEARED, DJI publishes no page "
                "for it (product 404, support slug does not exist); source left on the home page."
            )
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
            "0092: could not lift FORCE ROW LEVEL SECURITY on `equipment`, so every "
            "count from here on would be the one RLS allows rather than the real "
            "one. Aborting before touching any row."
        )

    real = conn.execute(
        sa.text(f"SELECT count(*) FROM equipment e WHERE {_STALE_UNITS}")
    ).scalar_one()

    # `USER` y no `UNKNOWN`, y la diferencia importa: aquí SÍ consta quién lo
    # afirmó. Estas unidades llevan una confirmación con fecha —el `CHECK` de la
    # 0090 no admite otra cosa bajo `CATALOG`—, así que su dueño dijo que sí. Lo
    # que ya no es cierto es que el catálogo lo respalde, y eso es exactamente lo
    # que `USER` significa. Mismo criterio que la 0091.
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
        f"0092: aircraft still claiming a catalogue class the catalogue no longer "
        f"publishes — RLS showed {apparent}, there were {real}, repaired {repaired}."
    )
    if repaired != real or left:
        raise RuntimeError(
            f"0092: the repair does not add up. There were {real}, {repaired} were "
            f"repaired and {left} remain."
        )


def upgrade() -> None:
    conn = op.get_bind()
    _the_catalogue_has_no_row_level_security(conn)
    moved = _point_each_row_at_its_own_page(conn)
    cleared = _clear_the_row_with_no_page(conn)
    print(
        f"0092: catalogue rows that cited a bare home page — re-sourced {moved}, "
        f"cleared for having no page at all {cleared}."
    )
    _repair_the_units_that_leaned_on_them(conn)


def downgrade() -> None:
    """No-op, con el motivo escrito — la forma de la 0064, la 0070 y la 0091.

    Devolver estas filas a `https://www.dji.com` sería restaurar el fallo a
    propósito: cambiaría una página leída por una portada que no respalda nada, y
    volvería a escribirle al Mini 4K un `C0` que DJI no publica en ningún sitio.
    Esta migración no tiene estructura que deshacer —no crea ninguna columna,
    ningún índice y ninguna restricción—, así que bajarla y volver a subirla es
    idempotente y sale con todos los números a cero, que ahí es la verdad.
    """
