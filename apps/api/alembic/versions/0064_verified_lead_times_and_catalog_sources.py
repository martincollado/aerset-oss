# SPDX-License-Identifier: AGPL-3.0-or-later
"""Los plazos VERIFY del catálogo normativo, contrastados uno a uno contra el BOE,
y las fuentes inservibles del catálogo de equipos (issues #35 y #134).

Dos mitades con la misma disciplina: **una afirmación sin fuente comprobada es una
promesa, no un dato**, que es literalmente lo que vende este producto.

═══════════════════════════════════════════════════════════════════════════════
PRIMERA MITAD — LOS SEIS PLAZOS (issue #35)
═══════════════════════════════════════════════════════════════════════════════

El reparto medido antes de tocar nada: **10 reglas globales** (`tenant_id IS NULL`),
de las cuales **6 llevan `lead_time_days`** y **5 estaban marcadas VERIFY**. Las
otras 4 no tienen plazo a propósito (registro, seguro, DRI y el impedimento del
marcado de clase: son condiciones que se comprueban, no trámites que se presentan).

Todo se contrastó contra el **texto consolidado del RD 517/2024 en el BOE**
(254.216 caracteres, descargado el 2026-08-12) y contra el Reglamento de Ejecución
(UE) 2019/947 en la copia del DOUE que publica el propio BOE. Ningún plazo se ha
decidido leyendo una página con un modelo de lenguaje: lo que hay debajo de cada
uno es una **búsqueda literal** sobre el texto oficial y la cita que devolvió.

  URBAN_INTERIOR ......... 5 → 5 días    VERIFICADO
      Artículo 40, literal: «deberán comunicarlo previamente al Ministerio del
      Interior con una antelación mínima de cinco días naturales respecto a la
      fecha prevista para el inicio de la operación». Ya estaba bien y ya citaba
      el BOE; lo único que cambia es que ahora consta que se comprobó.

  CTR_COORDINATION ....... 15 → 30 días  CORREGIDO
  AERODROME_PROXIMITY .... 15 → 30 días  CORREGIDO
      **Los 15 días no están en ninguna norma.** El artículo 43 no fija plazo de
      antelación al operador: fija el plazo MÁXIMO DE RESPUESTA del gestor de
      aeródromo o del proveedor ATS, y lo fija en **un mes**, dos veces —el
      apartado 3 para entregar la información de planificación, el apartado 8
      para acordar la coordinación—. Y el apartado 9 remata: «La solicitud de
      coordinación se entenderá en todo caso denegada tácitamente cuando […]
      haya transcurrido el plazo de un mes». Con el apartado 1 delante («la
      operación no podrá realizarse en ningún caso salvo que se cuente con
      coordinación o respuesta afirmativa expresa»), pedirla 15 días antes es
      pedirla dentro del plazo en el que la ley permite no contestar todavía.
      30 días es ese «un mes» escrito en días, y es un SUELO, no un techo: el
      procedimiento admite varias vueltas (apartados 5, 6 y 7) y cada una vuelve
      a abrir el mes.
      El 15 que había venía de la práctica publicada de ENAIRE para OTRAS
      actividades —la AIC 01/26 pide 15 días naturales para globos cautivos y
      para UAS que necesiten reserva de espacio aéreo en zonas del Ministerio de
      Defensa—, que no es este supuesto. La propia página de ENAIRE remite a
      «la antelación indicada» por cada zona, es decir, no publica una cifra
      única, y por eso la fuente pasa a ser la norma y no el portal.

  NIGHT_OPS .............. 5 → NULL      CORREGIDO
      **El RD 517/2024 no menciona el vuelo nocturno ni una sola vez** — cero
      coincidencias de «nocturn» en los 254.216 caracteres del consolidado — y
      el Reglamento (UE) 2019/947 no establece para él ninguna comunicación
      previa. Volar de noche en categoría abierta es un requisito de EQUIPO (la
      luz verde intermitente) más la evaluación de riesgo que ya corresponda a
      la categoría; no hay nada que presentar, así que no puede haber plazo. Un
      plazo inventado sobre un trámite que no existe es peor que ninguno: mueve
      la fecha límite de un rodaje por una obligación imaginaria.
      `NULL` aquí significa lo mismo que en DRI_REMOTE_ID — checklist sin fecha.

  SPECIFIC_CATEGORY_DECL . 30 → 30 días  SIGUE SIN VERIFICAR
      Y la razón es que la norma NO PUBLICA la cifra, no que no la hayamos
      buscado. El artículo 12, apartado 5 del Reglamento (UE) 2019/947 dice que
      la autoridad «facilitará al operador de UAS una confirmación **sin demora
      indebida** de que ha recibido la declaración y de que está completa, de
      modo que el operador pueda iniciar la operación»: el disparador es la
      confirmación, no el calendario. La guía oficial de AESA para presentarla
      (G-DUAS-OPR-DO01_v2, 7 páginas, leída entera) tampoco da ningún número de
      días. Así que 30 se queda como colchón de planificación DECLARADO COMO TAL.

  PROTECTED_AREA_AUTH .... 30 → 30 días  SIGUE SIN VERIFICAR
      Misma clase de respuesta y por el mismo motivo estructural: el plazo no es
      estatal. El artículo 37 remite las restricciones medioambientales al
      artículo 19 del RD 1180/2018, y el artículo 61.4 se limita a prever que
      MITECO «podrá acordar con los gestores de los espacios protegidos
      mecanismos que permitan a los operadores de UAS formular las solicitudes
      de autorización […] a través de un punto de acceso único». Quien concede
      es el órgano gestor, casi siempre autonómico, y cada uno tiene el suyo.
      No hay una fuente que verificar porque no hay un plazo único que exista.

Resultado: **4 de 6 verificados contra la norma (3 de ellos corregidos), 2 que no
se pueden verificar y ahora dicen por qué.**

## Las dos columnas nuevas, y por qué hacían falta

La tabla tenía `source_url` y `reviewed_at`, que responden «en qué se basa» y
«cuándo se miró». No tenía dónde responder **«¿se comprobó, y si no, por qué
no?»**, así que un plazo curado y un plazo verificado se leían igual en la
pantalla. Eso es exactamente el fallo que la issue describe.

  lead_time_verified  BOOLEAN NOT NULL DEFAULT false
      Falso por defecto **a propósito**: una regla nueva —incluida la que se
      invente un tenant— nace sin verificar, y verificar es un acto que alguien
      tiene que hacer. Lo contrario (nacer verificada) es cómo una promesa se
      convierte en un dato sin que nadie lo decida.

  lead_time_note      TEXT
      En español, porque sale en la pantalla del operador. En las verificadas
      dice qué artículo lo dice; en las que no, dice qué se buscó y qué se
      encontró en su lugar. «No lo sé» escrito es información; el hueco no.

Una regla SIN plazo (`lead_time_days IS NULL`) no necesita ninguna de las dos y
se queda con `false` y sin nota: no hay nada que verificar.

═══════════════════════════════════════════════════════════════════════════════
SEGUNDA MITAD — LAS FUENTES DEL CATÁLOGO DE EQUIPOS (issue #134)
═══════════════════════════════════════════════════════════════════════════════

La regla que manda es la de la migración 0057 y la de CLAUDE.md: **una fila solo
puede llevar lo que diga SU PROPIA `source_url`**, porque hay una sola columna de
fuente por fila. De ahí que cambiar una fuente no sea cosmético: rebasa la fila
entera, y una fuente nueva que diga menos que la vieja es un retroceso aunque
conteste 200.

## Lo medido en PRODUCCIÓN el 2026-08-12, pidiendo las 48 URL distintas una a una

    filas ......................................... 69
    URL distintas ................................. 48
    portada del fabricante (ruta vacía) ....... 11 filas / 2 URL
    ficha retirada (200 + meta refresh) ....... 10 filas / 9 URL   ← eran «8»
    403 al pedirla (PDF de Autel) .............. 3 filas / 3 URL
    aeronaves con datos incompletos ............ 2 tiempos + 1 velocidad

Los tamaños de las retiradas: **204, 205, 216, 573, 576, 590, 604, 675 y 719
bytes**, todas con `http-equiv="refresh"`. Cualquier automatismo que mirara
únicamente el código de estado se las habría tragado como buenas.

**Y dos correcciones al recuento con el que se entró:**

1. **Son NUEVE URL retiradas, no ocho** (diez filas: `mavic-3` la comparten el
   Mavic 3 y el Mavic 3 Cine).
2. **El prefijo `/es/` NO es la marca de la muerte.** De las once URL `/es/…`
   del catálogo, **dos siguen vivas y sirven la ficha entera**:
   `/es/mavic-2/specs` (156 KB, redirige a `…/info#specs`) y `/es/mini-2-se/specs`
   (136 KB). Se quedan como están. Descartarlas por el patrón habría tirado dos
   fuentes buenas.

## LA CORRECCIÓN QUE MÁS IMPORTA: `store.dji.com` NO sirve para esto

Se entró a este trabajo con que `store.dji.com` publica la ficha de los productos
retirados que `dji.com` ya no tiene, medido por la issue #153, «y eso te ahorra la
mitad del trabajo». **Es cierto para FOTOS y falso para DATOS**, y la diferencia
se ve en una cifra: `store.dji.com/product/dji-avata` contesta 200 con 289.993
bytes de HTML que se quedan en **711 caracteres de texto** — es una tienda que se
pinta en el navegador. Cero apariciones de «Peso», cero de «Tiempo». Lo único que
lleva en el `<head>` es el `og:image`, que es justo lo que la #153 necesitaba y
por eso aquella medición era correcta para lo suyo.

Poner esas URL como `source_url` habría cambiado una página muerta por una página
muda: la fila habría pasado de citar algo roto a citar algo que no dice nada, con
mejor pinta y el mismo respaldo. Es la misma trampa que el `og:image` con el
logotipo de DJI, un piso más arriba.

**La página que sí sirve es la de SOPORTE, que es adonde la propia ficha retirada
redirige**: `dji.com/es/support/product/<slug>` publica la hoja de
especificaciones completa del fabricante — 47.207 caracteres para el Avata,
41.518 para el Mini 3 Pro— con «Peso de despegue», «Tiempo máx. de vuelo»,
«Resistencia máx. al viento» y «Velocidad máx.». CLAUDE.md ya decía que el
`og:image` de esa página es el logotipo de DJI, y sigue siendo verdad: **la ruta
de la foto y la ruta del dato son dos páginas distintas del mismo producto
retirado, y ninguna sustituye a la otra.**

## Los tres huecos medidos: dos se cierran, uno NO y la fuente es la que lo prueba

  Parrot Anafi Ai — LOS DOS SE CIERRAN
      La ficha apuntaba a `parrot.com` a secas. La página real no estaba donde
      uno la buscaría: `/en/drones/anafi-ai/technical-specifications` contesta
      **404 con 75 KB de cuerpo** (la trampa de siempre: comprueba el estado, no
      el tamaño). La buena sale del `sitemap.xml` de Parrot y es
      `/en/drones/anafi-ai/technical-documentation/technical-specifications`,
      que respalda **la fila entera** y de una sola vez:
        «Weight: 898 g» ................................ = weight_g 898
        «Maximum flight time: 32 min» .................. → flight_time_min 32
        «Maximum horizontal speed: 16 m/s» ............. → max_speed_ms 16
        «Maximum wind resistance: 14 m/s during flight
         & 12 m/s during take-off and landing» ......... = max_wind_ms 12,0
        «Operating temperatures: -10°C to 40°C» ........ = temp_min/max
        «IP53 certified» ............................... = ip_rating IP53
      El 12,0 que ya había es la fase de despegue, que es la conservadora: la
      misma política que el comentario de `AIRCRAFT_LIMITS` ya declaraba. Y hay
      dos páginas de Parrot que se contradicen — `flight-performances` dice
      «Maximum speed 17 m/s forward» —, así que se toma la que cita la fila y se
      queda en 16.

  DJI Avata — NO SE CIERRA, Y ESO ES EL HALLAZGO
      Con la fuente arreglada y legible (47.207 caracteres), la hoja del propio
      fabricante publica **«Tiempo máx. de vuelo estacionario Aprox. 18 min»** y
      NADA MÁS: no hay autonomía en vuelo en toda la página. Y `flight_time_min`
      en esta tabla es autonomía, no vuelo estacionario. Escribir 18 sería poner
      un número debajo de una etiqueta que dice otra cosa — la trampa que
      CLAUDE.md ya tenía anotada, «`Tiempo máx. de vuelo` es prefijo literal de
      `Tiempo máx. de vuelo estacionario`», encontrada aquí en su versión más
      difícil: no es que un extractor flojo confunda las dos, es que **solo
      existe la que no vale**. Se queda `NULL` y queda escrito por qué.

## La corrección que nadie iba buscando: el peso del Osmo Pocket 4

Leer la fuente de cada ficha, que era el trabajo, sacó un error que ninguna
medición de huecos podía enseñar porque el campo **no estaba vacío, estaba mal**:

    DJI Osmo Pocket 4 ....... 116 g  →  191 g

116 g es el peso del **Osmo Pocket original**, que está dos filas más arriba con
ese mismo número. Su propia ficha —«Osmo Pocket 4 - Especificaciones - DJI
España», `Especificaciones General … Peso 190,5 g»— dice 190,5. Va redondeado a
gramo entero como el resto de la tabla y con la cifra exacta del fabricante en
`notes`, igual que hizo la 0057. Un hueco se ve contando `NULL`; un dato copiado
de la fila de al lado solo se ve abriendo la página.

## Los tres de Autel NO se tocan, y esa es la decisión

Sus PDF contestan **403 con 919 bytes**, y no es cosa de nuestro `User-Agent`:
también con el de curl por defecto. Es un bloqueo del CDN. La tentación era
moverlos a `shop.autelrobotics.com`, que contesta 200 — y se miró antes de
decidir, que es la única forma de saberlo:

  · publica el peso del Nano+ (249 g) y del Lite+ (835 g), que cuadran;
  · **no publica el del EVO II Pro V3**: su única página es la del pack;
  · no publica autonomía, ni velocidad máxima, ni temperaturas, ni índice IP;
  · y **la resistencia al viento la da en una FAQ y CONTRADICE la fila**: «level
    5 (8.5~10.5 m/s)» para el Nano contra los 7,9 que llevamos, «Class 7
    (14~16.5 m/s)» para el Lite contra 10,7, «Level 8» para el EVO II contra 10,7.

Cambiar la fuente ahí habría dejado la mayor parte de la fila sin respaldo y
habría puesto la cita al lado de un número de seguridad en vuelo que la propia
cita desmiente. El manual del fabricante es el documento CORRECTO; lo que pasa
es que no nos lo dejan leer. Eso se reporta, no se maquilla, y es la misma
postura que CLAUDE.md ya fijó con el 403 de `www.autelrobotics.com`.

## Qué NO hace esta migración

- **No toca `weight_g` ni `eas_class` de ninguna aeronave.** Deciden un veredicto
  legal. La única corrección de peso es la de una CÁMARA, que el motor no lee.
- **No toca `year_released`**: las 69 siguen a `NULL` y por el mismo motivo que
  escribió la 0057 — ninguna hoja de especificaciones publica el año, está en las
  notas de prensa, que son otra fuente y no caben en una sola columna.
- **No arregla las 18 filas que en LOCAL siguen apuntando a la portada** y en
  producción ya están bien. Producción baja de 11 a **0**; local baja de 39 a 18.
  Esas 18 no se tocan porque no se han comprobado una a una, y escribirlas sin
  mirarlas sería hacer aquí exactamente lo que esta migración existe para impedir.
  `seed.py` queda alineado con lo que sí se verificó.

Se cruza por `(brand, model)`, que es la clave natural (la 0124 y el índice único
lo dicen): los `id` son distintos en cada entorno.
"""

from datetime import date

import sqlalchemy as sa
from alembic import op

revision = "0064"
# 0063 la escribe otro agente de esta misma oleada. Si al aplicar esto no existe
# todavía, Alembic falla en seco por revisión ausente, que es el fallo correcto.
down_revision = "0063"
branch_labels = None
depends_on = None


BOE_RD_517 = "https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377"
AESA_GUIA_DECLARACION = (
    "https://www.seguridadaerea.gob.es/sites/default/files/"
    "G-DUAS-OPR-DO01_v2_Guia.presentacion.declaracion.pdf"
)

#: (code, lead_time_days, source_url, verified, note)
#:
#: `None` en el plazo = sin fecha límite, checklist a secas.
LEAD_TIMES: list[tuple[str, int | None, str, bool, str | None]] = [
    (
        "URBAN_INTERIOR",
        5,
        BOE_RD_517,
        True,
        "Verificado el 12/08/2026 contra el artículo 40 del RD 517/2024: "
        "«antelación mínima de cinco días naturales respecto a la fecha prevista "
        "para el inicio de la operación». Es el mínimo legal, no una recomendación.",
    ),
    (
        "CTR_COORDINATION",
        30,
        BOE_RD_517,
        True,
        "Corregido el 12/08/2026 de 15 a 30 días. El artículo 43 del RD 517/2024 no "
        "fija antelación al operador: da al proveedor ATS un «plazo máximo de un mes» "
        "para coordinar (apartado 8) y da la solicitud por denegada tácitamente si "
        "pasa ese mes (apartado 9). Sin respuesta afirmativa expresa no se puede "
        "volar (apartado 1). 30 días es ese mes, y es un mínimo: cada ronda de "
        "cambios vuelve a abrirlo.",
    ),
    (
        "AERODROME_PROXIMITY",
        30,
        BOE_RD_517,
        True,
        "Corregido el 12/08/2026 de 15 a 30 días, por el mismo artículo 43 del "
        "RD 517/2024 que rige la coordinación en CTR: la zona del entorno del "
        "aeródromo es la del artículo 41 y su procedimiento es el mismo, con un mes "
        "de plazo máximo de respuesta y denegación tácita al cumplirse.",
    ),
    (
        "NIGHT_OPS",
        None,
        BOE_RD_517,
        True,
        "Corregido el 12/08/2026: ya no lleva plazo. El RD 517/2024 no menciona el "
        "vuelo nocturno en ningún artículo y el Reglamento (UE) 2019/947 no exige "
        "comunicación previa por volar de noche. Es un requisito de equipo (luz "
        "verde intermitente) y de evaluación de riesgo según la categoría, así que "
        "no hay trámite del que contar días hacia atrás.",
    ),
    (
        "SPECIFIC_CATEGORY_DECL",
        30,
        AESA_GUIA_DECLARACION,
        False,
        "SIN VERIFICAR: no hay plazo publicado que verificar. El artículo 12.5 del "
        "Reglamento (UE) 2019/947 dice que AESA confirma la recepción «sin demora "
        "indebida» y que la operación puede empezar con esa confirmación, y la guía "
        "oficial de presentación de AESA no da ninguna cifra de días. Los 30 días "
        "son un colchón de planificación nuestro, no un plazo legal.",
    ),
    (
        "PROTECTED_AREA_AUTH",
        30,
        BOE_RD_517,
        False,
        "SIN VERIFICAR, y no hay una única cifra que verificar: la autorización la "
        "concede el órgano gestor del espacio, normalmente autonómico, y cada uno "
        "tiene su plazo. El RD 517/2024 remite las restricciones medioambientales al "
        "RD 1180/2018 (artículo 37) y solo prevé un posible punto de acceso único "
        "(artículo 61.4). Los 30 días son un colchón nuestro: consulta al órgano "
        "gestor concreto.",
    ),
]


#: (brand, model, source_url) — fuente comprobada el 12/08/2026, con su código de
#: estado y su contenido mirados, no solo su disponibilidad.
CATALOG_SOURCES: list[tuple[str, str, str]] = [
    # Diez cámaras que citaban `https://www.dji.com` a secas.
    ("DJI", "Osmo Action", "https://www.dji.com/es/support/product/osmo-action"),
    ("DJI", "Osmo Action 2", "https://www.dji.com/es/support/product/dji-action-2"),
    ("DJI", "Osmo Action 3", "https://www.dji.com/global/osmo-action-3/specs"),
    ("DJI", "Osmo Action 4", "https://www.dji.com/global/osmo-action-4/specs"),
    ("DJI", "Osmo Action 5 Pro", "https://www.dji.com/global/osmo-action-5-pro/specs"),
    ("DJI", "Osmo Action 6", "https://www.dji.com/global/osmo-action-6/specs"),
    ("DJI", "Osmo Pocket", "https://www.dji.com/global/osmo-pocket/specs"),
    ("DJI", "Pocket 2", "https://www.dji.com/global/pocket-2/specs"),
    ("DJI", "Osmo Pocket 3", "https://www.dji.com/global/osmo-pocket-3/specs"),
    ("DJI", "Osmo Pocket 4", "https://www.dji.com/global/osmo-pocket-4/specs"),
    # La aeronave que citaba `https://www.parrot.com` a secas.
    (
        "Parrot",
        "Anafi Ai",
        "https://www.parrot.com/en/drones/anafi-ai/technical-documentation/technical-specifications",
    ),
    # Diez fichas retiradas (200 + meta refresh) → la página de soporte, que es
    # adonde la propia ficha redirige y donde está la hoja completa.
    ("DJI", "Air 2S", "https://www.dji.com/es/support/product/air-2s"),
    ("DJI", "Avata", "https://www.dji.com/es/support/product/avata"),
    ("DJI", "FPV", "https://www.dji.com/es/support/product/dji-fpv"),
    ("DJI", "Inspire 2", "https://www.dji.com/es/support/product/inspire-2"),
    # La misma página publica el Mavic 3 (895 g) y el Mavic 3 Cine (899 g), con
    # los dos pesos escritos uno al lado del otro.
    ("DJI", "Mavic 3", "https://www.dji.com/es/support/product/mavic-3"),
    ("DJI", "Mavic 3 Cine", "https://www.dji.com/es/support/product/mavic-3"),
    ("DJI", "Mavic 3 Classic", "https://www.dji.com/es/support/product/mavic-3-classic"),
    ("DJI", "Mavic Air 2", "https://www.dji.com/es/support/product/mavic-air-2"),
    ("DJI", "Mini 3 Pro", "https://www.dji.com/es/support/product/mini-3-pro"),
    ("DJI", "Phantom 4 Pro V2.0", "https://www.dji.com/es/support/product/phantom-4-pro-v2"),
]

# A real `date`, not a string: asyncpg binds `reviewed_at` by the column type
# and answers `'str' object has no attribute 'toordinal'` for a literal.
CATALOG_REVIEWED = date(2026, 8, 12)

#: Los dos huecos que la fuente nueva SÍ cierra, literales de la página.
ANAFI_AI_FLIGHT_TIME_MIN = 32  # «Maximum flight time: 32 min»
ANAFI_AI_MAX_SPEED_MS = 16  # «Maximum horizontal speed: 16 m/s», 34 mph

#: El peso que estaba copiado del Osmo Pocket original.
POCKET_4_WEIGHT_G = 191  # «Peso 190.5 g», redondeado a gramo entero
POCKET_4_NOTE = "Peso del fabricante: 190,5 g."


def upgrade() -> None:
    op.add_column(
        "permit_rules",
        sa.Column(
            "lead_time_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column("permit_rules", sa.Column("lead_time_note", sa.Text(), nullable=True))

    conn = op.get_bind()

    # --- Los seis plazos del catálogo global -------------------------------
    # Solo las filas globales: la regla propia de un tenant es suya y su plazo
    # no lo verificamos nosotros.
    for code, days, source_url, verified, note in LEAD_TIMES:
        conn.execute(
            sa.text(
                """
                UPDATE permit_rules
                   SET lead_time_days     = :days,
                       source_url         = :source_url,
                       lead_time_verified = :verified,
                       lead_time_note     = :note,
                       reviewed_at        = :reviewed
                 WHERE tenant_id IS NULL
                   AND code = :code
                """
            ),
            {
                "code": code,
                "days": days,
                "source_url": source_url,
                "verified": verified,
                "note": note,
                "reviewed": CATALOG_REVIEWED,
            },
        )

    # --- Las fuentes del catálogo de equipos -------------------------------
    for brand, model, source_url in CATALOG_SOURCES:
        conn.execute(
            sa.text(
                """
                UPDATE equipment_models
                   SET source_url  = :source_url,
                       reviewed_at = :reviewed
                 WHERE brand = :brand
                   AND model = :model
                """
            ),
            {
                "brand": brand,
                "model": model,
                "source_url": source_url,
                "reviewed": CATALOG_REVIEWED,
            },
        )

    # Los dos huecos que la fuente nueva respalda. Se escriben solo si siguen
    # vacíos: si alguien los rellenó a mano por el panel, su dato manda.
    conn.execute(
        sa.text(
            """
            UPDATE equipment_models
               SET flight_time_min = COALESCE(flight_time_min, :flight),
                   max_speed_ms    = COALESCE(max_speed_ms, :speed)
             WHERE brand = 'Parrot'
               AND model = 'Anafi Ai'
            """
        ),
        {"flight": ANAFI_AI_FLIGHT_TIME_MIN, "speed": ANAFI_AI_MAX_SPEED_MS},
    )

    # El peso copiado de la fila de al lado. Condicionado al valor equivocado,
    # para que una corrección posterior por el panel no se deshaga aquí.
    conn.execute(
        sa.text(
            """
            UPDATE equipment_models
               SET weight_g = :weight,
                   notes    = :note
             WHERE brand = 'DJI'
               AND model = 'Osmo Pocket 4'
               AND weight_g = 116
            """
        ),
        {"weight": POCKET_4_WEIGHT_G, "note": POCKET_4_NOTE},
    )


def downgrade() -> None:
    # Los plazos y las fuentes NO se revierten: volver a poner los 15 días que
    # ninguna norma dice, o la portada de un fabricante, sería restaurar un
    # error a propósito. Lo que se va son las dos columnas, que es lo único de
    # esta migración que es estructura.
    op.drop_column("permit_rules", "lead_time_note")
    op.drop_column("permit_rules", "lead_time_verified")
