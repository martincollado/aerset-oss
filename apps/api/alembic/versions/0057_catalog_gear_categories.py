# SPDX-License-Identifier: AGPL-3.0-or-later
"""Las seis categorías del catálogo que existían vacías: mandos, ópticas,
gimbals, baterías, filtros y accesorios (issue #79).

## El recuento, que es lo primero que pedía la issue

Medido en local antes de esta migración, `SELECT category, count(*)`:

    DRONE_STAB  26      REMOTE      0
    CAMERA      10      LENS        0
    DRONE_FPV    3      GIMBAL      0
    ─────────────       BATTERY     0
    total       39      FILTER      0
                        ACCESSORY   0

Las nueve categorías de `EquipmentCategory` llevan en `enums.py` desde el
principio y las seis de la derecha nunca han tenido una sola ficha. Una
categoría sin filas es exactamente lo mismo que no tenerla: quien abre el
desplegable del formulario de equipo ve un hueco, y acaba escribiendo el
material a mano en un campo de texto.

## Qué se guarda y qué NO, que es la parte que importa

El peso y el marcado de clase de este catálogo alimentan el motor de permisos.
De ahí la regla que gobierna cada fila de abajo:

**Todo dato de una fila sale de la página que hay en su `source_url`, y nada
más.** El esquema tiene UN `source_url` por fila, así que mezclar procedencias
—el peso de la ficha del fabricante y el año de una nota de prensa— dejaría la
mitad de la fila sin respaldo y con pinta de tenerlo. Lo que la ficha citada no
dice se queda a `NULL`, que es una respuesta y no un hueco.

Por eso quedan a `NULL` a propósito, en las 30 filas:

  year_released    Ninguna ficha de especificaciones publica el año. Se sabría
                   por la nota de prensa, que es OTRA fuente.
  flight_time_min  En esta tabla significa la autonomía de una AERONAVE, y aquí
                   no hay ninguna. La cifra que sí existe para una batería es la
                   del dron al que alimenta, y va en `notes` con su dron delante
                   para que nadie la lea como el tiempo de la batería a secas.
  max_speed_ms,    Límites operativos de vuelo (migración 0017). Un mando o una
  max_wind_ms,     mochila no vuelan. El rango de temperatura de CARGA de una
  temp_*, ip_*     batería existe y está publicado, pero meterlo en una columna
                   que significa «temperatura de operación de la aeronave» es
                   poner un número debajo de una etiqueta que dice otra cosa.
  eas_class        `NULL` porque el marcado de clase es de los drones y solo de
                   ellos — `catalog.clean_proposal` ya lo rechaza en cualquier
                   otra categoría. Ojo: aquí `NULL` significa «esto no lleva
                   marcado», no «no lo sabemos», y es la misma convención que el
                   resto del catálogo (`normalize_eas_class`, migración 0055).

Y por eso NO están aquí varios modelos que sí quería meter: las ópticas DL 18,
24, 35 y 50 mm (DJI no publica su peso en ninguna página suya; lo publican las
tiendas, que no son el fabricante), la mochila PGYTECH OneMo 2 (su web responde
403), la Manfrotto Pro Light 3N1-36 y el gimbal Zhiyun Crane 4 (ninguna de las
dos publica peso en la ficha del fabricante). `weight_g` es NOT NULL, así que
para estos no cabía la salida honrada de dejar el hueco: o el dato o la fila.

Los pesos van en gramos ENTEROS y varias fichas los publican con decimal. Donde
ha habido redondeo, `notes` lleva la cifra exacta del fabricante, para que quien
la compruebe encuentre lo mismo que hay escrito y no una diferencia de un gramo
que parezca un error.

## Las mochilas y las maletas van a ACCESSORY

La issue pedía decidirlo con la prueba del propio catálogo: `REMOTE` tiene
categoría propia porque «tiene número de serie propio, que los papeles piden».
De una mochila no se puede escribir esa frase — no tiene número de serie, no
aparece en ningún trámite, no lleva firmware ni ciclos de carga y el motor de
permisos no la mira. Lo único que la distingue de un accesorio es que es grande.
Así que van a `ACCESSORY`, y una categoría nueva costaría un valor de enum, una
columna de 20 caracteres, la lista de `forms.ts` y las pantallas que la pintan,
a cambio de un filtro.

## Por migración y no en `seed.py`

`seed.py` sigue siendo la fuente de los 39 modelos anteriores, pero corre a mano
y solo crea lo que falta. Sembrar aquí es lo que hace `0011` con las plantillas
de checklist, y por el mismo motivo: que un entorno recién migrado tenga el
catálogo completo sin que nadie se acuerde de lanzar un script.

`ON CONFLICT (brand, model) DO NOTHING` cierra las dos direcciones: reaplicar no
duplica, y si alguien ya había dado de alta una de estas fichas desde el back
office, manda la suya — la misma regla que `seed_equipment_models`, que desde
que el catálogo se edita a mano no pisa lo que existe.

## Los permisos: comprobado, no supuesto

Esta migración **no añade columnas**, así que la trampa del GRANT por columna
(0029 → 0037 → 0053) no aplica. Comprobado antes de escribirla, porque «no
aplica» hay que medirlo:

    SELECT grantee, privilege_type FROM information_schema.table_privileges
    WHERE table_name = 'equipment_models';
    → aerset_app | SELECT   (de TABLA, no por columna)

`equipment_models` es dato de referencia como `protected_areas`: sin RLS
(`relrowsecurity = f`) y con SELECT de tabla para la aplicación, que además es
todo lo que necesita — el catálogo lo mantiene el rol dueño, que es quien corre
esta migración.
"""

import sqlalchemy as sa
from alembic import op

revision = "0057"
down_revision = "0056"
branch_labels = None
depends_on = None


# Fecha en la que se consultaron TODAS las fichas de abajo, una por una.
REVIEWED_AT = "2026-08-11"

DJI = "DJI"

# (marca, modelo, categoría, peso_g, notas, source_url, sort)
#
# `has_camera` va a false en todas: ninguna de estas piezas lleva cámara. La
# columna tiene `DEFAULT true` porque el catálogo nació siendo de drones, así que
# hay que decirlo explícitamente en cada INSERT.
FILAS: list[tuple[str, str, str, int, str | None, str, int]] = [
    # ── Mandos ────────────────────────────────────────────────────────────────
    (DJI, "RC 2", "REMOTE", 420, None, "https://www.dji.com/global/rc-2/specs", 200),
    (DJI, "RC Pro", "REMOTE", 680, None, "https://www.dji.com/global/rc-pro/specs", 201),
    (
        DJI,
        "RC-N2",
        "REMOTE",
        375,
        "El peso lo publica DJI dentro de la ficha del Air 3, no en una ficha propia.",
        "https://www.dji.com/global/air-3/specs",
        202,
    ),
    (
        DJI,
        "RC-N3",
        "REMOTE",
        320,
        "El peso lo publica DJI dentro de la ficha del Neo; la página del RC-N3 no trae "
        "especificaciones.",
        "https://www.dji.com/global/neo/specs",
        203,
    ),
    (
        DJI,
        "RC Motion 3",
        "REMOTE",
        118,
        "Mando de movimiento para vuelo FPV (Avata 2).",
        "https://www.dji.com/global/rc-motion-3/specs",
        204,
    ),
    # ── Ópticas ───────────────────────────────────────────────────────────────
    (
        DJI,
        "DL PZ 17-28mm T3.0 ASPH",
        "LENS",
        520,
        "Peso con el parasol incluido, como lo publica la ficha. Montura DL (Ronin 4D, Inspire 3).",
        "https://store.dji.com/product/dji-dl-17-28mm-lens",
        300,
    ),
    (
        DJI,
        "Osmo Pocket 3 Wide-Angle Lens",
        "LENS",
        4,
        "DJI publica 3,82 g; la columna es de gramos enteros.",
        "https://store.dji.com/product/osmo-pocket-3-wide-angle-lens",
        301,
    ),
    # ── Gimbals ───────────────────────────────────────────────────────────────
    (
        DJI,
        "RS 4",
        "GIMBAL",
        1066,
        "Peso del estabilizador solo.",
        "https://www.dji.com/global/rs-4/specs",
        400,
    ),
    (
        DJI,
        "RS 4 Pro",
        "GIMBAL",
        1242,
        "Peso del estabilizador solo.",
        "https://www.dji.com/global/rs-4-pro/specs",
        401,
    ),
    (
        DJI,
        "RS 4 Mini",
        "GIMBAL",
        890,
        "Peso del estabilizador con las placas de liberación rápida y sin el trípode, "
        "como lo publica la ficha.",
        "https://www.dji.com/global/rs-4-mini/specs",
        402,
    ),
    (
        DJI,
        "Osmo Mobile 7",
        "GIMBAL",
        300,
        "Estabilizador + trípode integrado + base magnética para teléfono.",
        "https://www.dji.com/global/osmo-mobile-7-series/specs",
        403,
    ),
    (
        DJI,
        "Osmo Mobile 7P",
        "GIMBAL",
        368,
        "Estabilizador + trípode integrado + base magnética + módulo multifuncional.",
        "https://www.dji.com/global/osmo-mobile-7-series/specs",
        404,
    ),
    # ── Baterías ──────────────────────────────────────────────────────────────
    #
    # El modelo lleva el nombre del dron porque es lo que la distingue: una
    # batería de vuelo no es intercambiable entre aparatos, y «Batería de vuelo
    # inteligente» a secas repetido siete veces no serviría para elegir en un
    # desplegable. La autonomía que publica cada ficha es la del DRON con esa
    # batería, así que va en la nota y no en `flight_time_min`.
    (
        DJI,
        "Batería de Vuelo Inteligente Neo",
        "BATTERY",
        45,
        "1435 mAh · 7,3 V · 10,5 Wh. Para DJI Neo; la ficha da 18 min de vuelo con ella.",
        "https://www.dji.com/global/neo/specs",
        500,
    ),
    (
        DJI,
        "Batería de Vuelo Inteligente Mini 4 Pro",
        "BATTERY",
        78,
        "2590 mAh · 7,32 V. DJI publica 77,9 g. Para DJI Mini 4 Pro; la ficha da 34 min "
        "de vuelo con ella. La variante Plus no se vende en Europa y por eso no está aquí.",
        "https://www.dji.com/global/mini-4-pro/specs",
        501,
    ),
    (
        DJI,
        "Batería de Vuelo Inteligente Flip",
        "BATTERY",
        84,
        "3110 mAh · 7,16 V · 22,3 Wh. DJI publica 83,5 g. Para DJI Flip; la ficha da "
        "31 min de vuelo con ella.",
        "https://store.dji.com/product/dji-flip-intelligent-flight-battery",
        502,
    ),
    (
        DJI,
        "Batería de Vuelo Inteligente Avata 2",
        "BATTERY",
        145,
        "2150 mAh · 14,76 V. Para DJI Avata 2; la ficha da 21 min de vuelo con ella.",
        "https://www.dji.com/global/avata-2/specs",
        503,
    ),
    (
        DJI,
        "Batería de Vuelo Inteligente Air 3S",
        "BATTERY",
        247,
        "4276 mAh · 14,6 V · 62,5 Wh. Para DJI Air 3S; la ficha da 45 min de vuelo con ella.",
        "https://www.dji.com/global/air-3s/specs",
        504,
    ),
    (
        DJI,
        "Batería de Vuelo Inteligente Air 3",
        "BATTERY",
        267,
        "4241 mAh · 14,76 V. Para DJI Air 3.",
        "https://www.dji.com/global/air-3/specs",
        505,
    ),
    (
        DJI,
        "Batería de Vuelo Inteligente Mavic 3 Pro",
        "BATTERY",
        336,
        "5000 mAh · 15,4 V · 77 Wh, Li-ion 4S. DJI publica 335,5 g. Para DJI Mavic 3 Pro; "
        "la ficha da 43 min de vuelo con ella.",
        "https://www.dji.com/global/mavic-3-pro/specs",
        506,
    ),
    # ── Filtros ───────────────────────────────────────────────────────────────
    #
    # Se venden en juego y no por unidad, así que la ficha es el juego. DJI
    # publica el peso de UN filtro; el de la fila es esa cifra por el número de
    # filtros que trae la caja, y la nota lleva las dos para que se pueda
    # rehacer la cuenta. Ningún veredicto depende de estos gramos: el motor solo
    # mira las filas DRONE_*.
    (
        DJI,
        "Juego de filtros ND Mini 4 Pro (ND16/64/256)",
        "FILTER",
        2,
        "DJI publica 0,75 g por filtro y la caja trae 3 (ND16, ND64, ND256): 2,25 g el juego.",
        "https://store.dji.com/product/dji-mini-4-pro-nd-filters-set-16-256",
        600,
    ),
    (
        DJI,
        "Juego de filtros ND Air 3S (ND8/32/128)",
        "FILTER",
        9,
        "DJI publica 2,84 g por filtro y la caja trae 3 (ND8, ND32, ND128): 8,52 g el juego.",
        "https://store.dji.com/product/dji-air-3s-nd-filters-set",
        601,
    ),
    (
        DJI,
        "Juego de filtros ND Mavic 3 Classic (ND8/16/32/64)",
        "FILTER",
        11,
        "DJI publica 2,7 g por filtro y la caja trae 4 (ND8, ND16, ND32, ND64): 10,8 g el juego.",
        "https://store.dji.com/product/dji-mavic-3-classic-nd-filters-set-8-64",
        602,
    ),
    (
        DJI,
        "Juego de filtros ND Mavic 3 Pro (ND8/16/32/64)",
        "FILTER",
        20,
        "DJI publica 5,1 g por filtro y la caja trae 4 (ND8, ND16, ND32, ND64): 20,4 g el juego.",
        "https://store.dji.com/product/dji-mavic-3-pro-nd-filters-set",
        603,
    ),
    # ── Accesorios (incluidas mochilas y maletas, ver cabecera) ───────────────
    (
        DJI,
        "Goggles 3",
        "ACCESSORY",
        470,
        "Peso con la batería incluida, como lo publica la ficha.",
        "https://www.dji.com/global/goggles-3/specs",
        700,
    ),
    (
        DJI,
        "Goggles N3",
        "ACCESSORY",
        536,
        "536 g con batería y cinta de sujeción; 349 g sin ellas. Se guarda la cifra "
        "completa, que es la que se transporta.",
        "https://www.dji.com/global/goggles-n3/specs",
        701,
    ),
    (
        "Lowepro",
        "DroneGuard CS 400",
        "ACCESSORY",
        2200,
        "Maleta semirrígida. 2,2 kg vacía.",
        "https://www.lowepro.com/global/droneguard-cs-400-lp36916-pww/",
        702,
    ),
    (
        "Lowepro",
        "DroneGuard Pro 450",
        "ACCESSORY",
        2780,
        "Mochila. 2,78 kg vacía.",
        "https://www.lowepro.com/global/droneguard-pro-450-lp37135-pww/",
        703,
    ),
    (
        "Lowepro",
        "DroneGuard BP 450 AW",
        "ACCESSORY",
        2810,
        "Mochila. 2,81 kg vacía.",
        "https://www.lowepro.com/global/droneguard-bp-450-aw-lp36990-pww/",
        704,
    ),
    (
        "Peli",
        "1535 Air",
        "ACCESSORY",
        3940,
        "Maleta rígida de cabina. 3,94 kg vacía y 4,53 kg con espuma; se guarda la "
        "vacía porque el relleno es opcional. Ojo: alguna tienda publica 4,65 kg — "
        "esta cifra es la de peli.com.",
        "https://www.peli.com/eu/en/product/cases/carry-on-case/air/1535/",
        705,
    ),
    (
        "Peli",
        "1510 Protector",
        "ACCESSORY",
        5440,
        "Maleta rígida de cabina. 5,44 kg vacía y 6,17 kg con espuma; se guarda la vacía. "
        "No confundir con la 1510 Air, que es otro producto y pesa menos.",
        "https://www.peli.com/eu/en/product/cases/carry-on-case/protector/1510/",
        706,
    ),
]


def upgrade() -> None:
    for brand, model, category, weight_g, notes, source_url, sort in FILAS:
        op.execute(
            sa.text(
                """
                INSERT INTO equipment_models
                    (brand, model, category, weight_g, eas_class, has_camera,
                     notes, source_url, reviewed_at, sort)
                VALUES
                    (:brand, :model, :category, :weight_g, NULL, false,
                     :notes, :source_url, CAST(:reviewed_at AS date), :sort)
                ON CONFLICT (brand, model) DO NOTHING
                """
            ).bindparams(
                brand=brand,
                model=model,
                category=category,
                weight_g=weight_g,
                notes=notes,
                source_url=source_url,
                reviewed_at=REVIEWED_AT,
                sort=sort,
            )
        )


def downgrade() -> None:
    # Se borra por (marca, modelo), que es la clave única, y NO por categoría:
    # borrar `WHERE category = 'ACCESSORY'` se llevaría por delante lo que alguien
    # haya dado de alta después desde el back office.
    #
    # Una fila que un tenant tenga elegida en su inventario no se pierde: la clave
    # ajena de `equipment.catalog_model_id` es `ON DELETE SET NULL`, así que su
    # aeronave se queda con su peso y pasa a `specs_source = USER` en la siguiente
    # escritura — que es exactamente lo que significa entonces.
    for brand, model, *_ in FILAS:
        op.execute(
            sa.text(
                "DELETE FROM equipment_models WHERE brand = :brand AND model = :model"
            ).bindparams(brand=brand, model=model)
        )
