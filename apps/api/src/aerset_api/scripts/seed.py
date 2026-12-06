# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seed the platform: global permit-rule catalog (+ a dev tenant when bypassing auth).

Runs as the database OWNER role (ADMIN_DATABASE_URL). permit_rules has RLS
enabled but not forced, so the owner maintains the global catalog while the
application role can only ever touch its own tenant's rules.

Idempotent: existing rules are updated in place by code, so a regulation change
is a re-run, not a manual edit.

LEAD TIMES ARE CURATED DEFAULTS UNTIL SOMEBODY CHECKS THEM, NOT LEGAL ADVICE.
Each rule carries source_url and reviewed_at so a tenant can see what it is based
on and how fresh it is, plus `lead_time_verified` / `lead_time_note` (migration
0064) so it can also see whether the NUMBER was checked against that source or is
still our planning cushion. Four of the six were checked against the BOE on
2026-08-12 and three of those four were wrong; the two that remain unverified say
what was looked for and what turned up instead. Do not flip a rule to verified
without a literal quote from its own source_url.
"""

import asyncio
from datetime import date

import structlog
from sqlalchemy import select, text

from aerset_api.auth import DEV_TENANT_ID, DEV_USER_ID
from aerset_api.config import get_settings
from aerset_domain.enums import EquipmentCategory
from aerset_domain.persistence.database import build_engine, build_session_factory
from aerset_domain.persistence.models import EquipmentModel, PermitRule

log = structlog.get_logger()

REVIEWED = date(2026, 8, 12)
ENAIRE = "https://drones.enaire.es/"
AESA = "https://www.seguridadaerea.gob.es/es/ambitos/drones-uas"
# RD 517/2024, consolidated. The legal basis for the Interior communication (5
# natural days, art. 40) AND for the coordination procedure (art. 43), which is
# where the CTR and aerodrome lead times come from since issue #35. It is the
# only source in this file a deadline may be quoted from, because it is the only
# one that states one.
BOE_RD_517 = "https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377"
#: Ley 42/2007, del Patrimonio Natural y de la Biodiversidad, texto consolidado. The
#: source of `PROTECTED_AREA_AUTH` since 2026-10-19: what always rules there is its
#: article 54.5, and RD 517/2024 only refers environmental zones out (art. 37).
BOE_LEY_42_2007 = "https://www.boe.es/buscar/act.php?id=BOE-A-2007-21490"
# AESA's own guide to filing the operational declaration. Cited precisely because
# it publishes NO lead time: the trigger is AESA's confirmation of receipt, not a
# date. Reg. (EU) 2019/947 art. 12(5) — "sin demora indebida".
AESA_GUIA_DECLARACION = (
    "https://www.seguridadaerea.gob.es/sites/default/files/"
    "G-DUAS-OPR-DO01_v2_Guia.presentacion.declaracion.pdf"
)

GLOBAL_RULES: list[dict] = [
    {
        "code": "AESA_OPERATOR",
        "title": "Registro de operador y acreditación de piloto",
        "title_i18n": {"en": "Operator registration and pilot accreditation"},
        "authority": "AESA",
        "description_md": (
            "Registro de operador UAS y formación/acreditación de piloto acorde a la "
            "categoría de la operación (A1/A3, A2, STS). Requisito permanente, no por "
            "rodaje. **Verifica la vigencia antes de cada trabajo.**"
        ),
        "lead_time_days": None,
        "conditions": {},
        "checklist_label": "Registro de operador y acreditación de piloto vigentes",
        "source_url": AESA,
        "sort": 10,
    },
    {
        # Until wave 92 (2026-09-17) this rule had `conditions: {}` and said
        # «obligatorio para operación comercial»: it fired on every flight of
        # every aircraft, a 249 g C0 in A1 included, and the owner's own screenshot
        # is where it showed. The BOE does not say that. Art. 8 of RD 517/2024 puts
        # the obligation on A2, the specific and the certified categories (and on
        # any aircraft of 20 kg or more, under Reg. (CE) 785/2004), and exempts
        # «el resto de las operaciones con UAS con una MTOM inferior a 20
        # kilogramos». The condition is the engine's `subcategory` key, derived by
        # the caller from weight, class marking and environment; an unknown
        # aircraft fails closed and the rule fires, saying so.
        "code": "INSURANCE_RC",
        "title": "Seguro de responsabilidad civil (A2, específica o certificada)",
        "title_i18n": {"en": "Third-party liability insurance (A2, specific or certified)"},
        "authority": "AESA",
        "description_md": (
            "El artículo 8 del RD 517/2024 («Obligaciones de seguro mínimo») exige "
            "seguro de responsabilidad civil en tres casos, y solo en tres:\n\n"
            "> 2. Para la ejecución de operaciones de UAS con aeronaves no tripuladas "
            "con una MTOM inferior a 20 kilogramos: a) En la categoría «abierta», "
            "dentro de subcategoría A2; b) En la categoría «específica», en cualquier "
            "modalidad; o c) En la categoría «certificada»; los operadores de UAS "
            "deberán disponer de una póliza de seguro o de cualquier otra garantía "
            "financiera […]. El resto de las operaciones con UAS con una MTOM inferior "
            "a 20 kilogramos, quedan excepcionadas del cumplimiento de las obligaciones "
            "de aseguramiento previstas en la Ley 48/1960, de 21 de julio.\n\n"
            "Y en el apartado 1, para las aeronaves de **20 kg o más**, el seguro del "
            "Reglamento (CE) n.º 785/2004.\n\n"
            "Por eso esta regla NO aplica a una aeronave de menos de 250 g ni a una C1 "
            "que vuele en A1: el artículo las exceptúa expresamente. Aplica cuando la "
            "operación cae en **A2** (una C2 cerca de personas), en **categoría "
            "específica** (una aeronave sin marcado o C3/C4 en entorno urbano, o "
            "cualquier vuelo con declaración operacional o autorización) o en la "
            "**certificada**. Si no consta el peso ni la clase de la aeronave, el motor "
            "la exige por precaución y lo dice. Comprueba cobertura, importe asegurado "
            "(RD 37/2001) y vigencia. **Esto no es asesoramiento legal.**"
        ),
        "lead_time_days": None,
        "conditions": {"subcategory": ["A2", "SPECIFIC", "CERTIFIED"]},
        "checklist_label": "Seguro RC vigente y con cobertura para la operación",
        "source_url": BOE_RD_517,
        "reviewed_at": date(2026, 9, 17),
        # Verified as an ABSENCE, the 0064 shape: art. 8 imposes HAVING the
        # policy and names nobody to file it with, so there is no lead time.
        "lead_time_verified": True,
        "lead_time_note": (
            "Verificado el 17/09/2026 contra el artículo 8 del RD 517/2024: la "
            "obligación es DISPONER de la póliza o garantía; no hay trámite que "
            "presentar ante nadie, así que no hay plazo de preaviso. Lo que sí "
            "fija el artículo es a QUIÉN alcanza: A2, específica, certificada y "
            "toda aeronave de 20 kg o más."
        ),
        "sort": 20,
    },
    {
        "code": "URBAN_INTERIOR",
        "title": "Comunicación previa de vuelo en entorno urbano",
        "title_i18n": {"en": "Prior communication of a flight in an urban environment"},
        "authority": "Ministerio del Interior",
        "description_md": (
            "El RD 517/2024 obliga a los operadores **sujetos a la obligación de "
            "registrarse** que vuelen en entornos urbanos o sobre concentraciones "
            "de personas a comunicarlo al Ministerio del Interior con una "
            "**antelación mínima de cinco días naturales**.\n\n"
            "El disparador NO es el peso: registrarse es obligatorio desde 250 g "
            "**o** con cualquier sensor capaz de captar datos personales, así que "
            "un dron con cámara de menos de 250 g también obliga. Por eso esta "
            "regla no filtra por peso.\n\n"
            "Cinco días es el **mínimo legal**; planifica con más margen. Ojo: el "
            "segundo supuesto, *sobre concentraciones de personas*, no se deduce "
            "de la localización — valóralo tú."
        ),
        "lead_time_days": 5,
        "conditions": {"environment": ["URBAN"]},
        "checklist_label": "Comunicación de vuelo urbano enviada a Interior",
        "source_url": BOE_RD_517,
        "lead_time_verified": True,
        "lead_time_note": (
            "Verificado el 12/08/2026 contra el artículo 40 del RD 517/2024: "
            "«antelación mínima de cinco días naturales respecto a la fecha "
            "prevista para el inicio de la operación». Es el mínimo legal, no "
            "una recomendación."
        ),
        "sort": 30,
    },
    {
        # Not a procedure and not an impediment: a condition of the aircraft that
        # is verified before flying, so it carries no deadline. Surfaced by the
        # regulatory smoke test — the corpus knew about DRI, the engine did not.
        "code": "DRI_REMOTE_ID",
        "title": "Identificación a distancia directa (DRI) activa",
        "title_i18n": {"en": "Direct remote identification (DRI) active"},
        "authority": "AESA",
        "description_md": (
            "Volar en entorno urbano con aeronave de 250 g o más exige **identificación "
            "a distancia directa** operativa: el UAS emite en tiempo real el número de "
            "registro del operador, la posición del dron y la del piloto.\n\n"
            "El fallo habitual no es el hardware sino el dato: la mayoría de los drones "
            "recientes ya lo llevan integrado, pero **si no has cargado tu número de "
            "operador en la aplicación del fabricante, el DRI no cumple**. Compruébalo "
            "antes de cada trabajo, no el día del rodaje.\n\n"
            "En aeronaves antiguas sin DRI integrado se resuelve con un módulo externo. "
            "**VERIFICA el requisito aplicable a tu modelo y categoría.**"
        ),
        "lead_time_days": None,
        "conditions": {"environment": ["URBAN"], "min_weight_g": 250},
        "checklist_label": "DRI activo y con el número de operador cargado",
        "source_url": AESA,
        "sort": 33,
    },
    {
        # The engine decided the paperwork around the flight but never which EASA
        # category the flight itself falls into — so an operator could file the
        # Interior communication and fly, unaware the operation may not fit the
        # 'open' category at all. This rule forces that determination.
        "code": "SPECIFIC_CATEGORY_DECL",
        "title": "Determinar la categoría: abierta (A2) o declaración STS",
        "title_i18n": {"en": "Determine the category: open (A2) or STS declaration"},
        "authority": "AESA",
        "description_md": (
            "Entorno urbano con aeronave de 250 g o más. En categoría **abierta** esto "
            "solo es viable en **A2**, manteniendo **30 m** con personas no participantes "
            "(5 m con el modo de baja velocidad activo) y **sin sobrevolar en ningún caso "
            "aglomeraciones de personas**. Si no puedes garantizar esas distancias, la "
            "operación cae en **categoría específica** y necesita una **declaración "
            "operacional**, típicamente bajo el escenario **STS-01** (VLOS sobre zona "
            "terrestre controlada en entorno poblado, aeronave de clase C5).\n\n"
            "**Los 30 días son un colchón de planificación NUESTRO, no un plazo legal, "
            "y esto se comprobó el 12/08/2026.** Ni el Reglamento (UE) 2019/947 ni la "
            "guía oficial de AESA para presentar la declaración publican ningún número "
            "de días: el artículo 12.5 dice que AESA confirma la recepción «sin demora "
            "indebida» y que la operación puede empezar con esa confirmación. Es decir, "
            "lo que abre la puerta es el acuse, no el calendario. **Verifica la clase de "
            "aeronave y el procedimiento vigentes; esto no es asesoramiento legal.**"
        ),
        "lead_time_days": 30,
        "conditions": {"environment": ["URBAN"], "min_weight_g": 250},
        "checklist_label": "Categoría determinada: A2 con 30 m, o declaración STS presentada",
        "source_url": AESA_GUIA_DECLARACION,
        "lead_time_verified": False,
        "lead_time_note": (
            "SIN VERIFICAR: no hay plazo publicado que verificar. El artículo 12.5 del "
            "Reglamento (UE) 2019/947 dice que AESA confirma la recepción «sin demora "
            "indebida» y que la operación puede empezar con esa confirmación, y la guía "
            "oficial de presentación de AESA no da ninguna cifra de días. Los 30 días "
            "son un colchón de planificación nuestro, no un plazo legal."
        ),
        "sort": 35,
    },
    {
        # Not paperwork: an impediment. A drone with no class marking at 250 g or
        # more cannot operate in an urban environment in the open category, and
        # the platform used to hand it a permit checklist as if it could.
        "code": "URBAN_CLASS_MARKING",
        "title": "Dron sin marcado de clase: no puede volar en ciudad",
        "title_i18n": {"en": "Drone without a class marking: not allowed to fly in a city"},
        "authority": "AESA",
        "blocking": True,
        "description_md": (
            "El dron asignado consta **sin marcado de clase** (legacy) y pesa 250 g "
            "o más. En categoría abierta queda en la subcategoría **A3**, que exige "
            "**150 m de distancia a zonas residenciales, comerciales, industriales o "
            "recreativas**, así que **no puede volarse en entorno urbano**.\n\n"
            "Salidas posibles: usar un dron con marcado **C0/C1/C2** (o legacy de "
            "menos de 250 g), llevar la operación a **categoría específica** con la "
            "declaración correspondiente, o cambiar la localización a un entorno no "
            "urbano.\n\n"
            "Solo salta cuando el marcado consta **explícitamente** como legacy; si "
            "no lo has anotado en el equipo, no se bloquea nada."
        ),
        "lead_time_days": None,
        "conditions": {"environment": ["URBAN"], "unmarked_drone_over_250g": True},
        "checklist_label": "Aeronave apta para volar en entorno urbano",
        "source_url": AESA,
        "sort": 5,
    },
    {
        "code": "CTR_COORDINATION",
        "title": "Coordinación en espacio aéreo controlado (CTR)",
        "title_i18n": {"en": "Coordination in controlled airspace (CTR)"},
        "authority": "ENAIRE / proveedor ATS",
        "description_md": (
            "Operación dentro de CTR: coordinación previa con ENAIRE o el proveedor de "
            "servicios de tránsito aéreo correspondiente.\n\n"
            "**Sin respuesta afirmativa expresa no se puede volar** (artículo 43.1 del "
            "RD 517/2024), y el proveedor tiene **un mes** para contestar: si pasa sin "
            "acuerdo, la solicitud se entiende **denegada tácitamente** (artículo 43.9). "
            "De ahí los 30 días, que son un **mínimo**: si te piden cambios o más "
            "información, el mes vuelve a empezar. Cuanto antes, mejor.\n\n"
            "El plazo concreto de cada zona lo indica ENAIRE Drones junto al contacto "
            "con quien coordinar; este es el suelo que fija la norma, no el de tu zona.\n\n"
            "**Hasta 60 m de altura, en VLOS y fuera de las zonas de aeródromo o helipuerto "
            "del artículo 41, la norma exime de coordinar.** El artículo 42.2.a) del RD "
            "517/2024 admite en espacio aéreo controlado y FIZ las operaciones «con UAS "
            "dentro del alcance visual del piloto («VLOS» por sus siglas en inglés de "
            "«Visual Line Of Sight»), a una altura máxima de 60 metros y fuera de las zonas "
            "geográficas de UAS generales por razón de la seguridad operacional en el "
            "entorno de los aeródromos o helipuertos, civiles o militares, establecidas en "
            "el artículo 41», y el 42.3 las declara «exentas de la presentación de un plan "
            "de vuelo (FPL) y de la previa autorización del control de tránsito aéreo». Por "
            "eso, mientras la zona se publique desde 60 m AGL (como el CTR de "
            "Santander), una altura planificada de 60 m no activa esta regla y una de 61 m "
            "sí. "
            "**Aerset no sabe si tu vuelo es VLOS**: un vuelo fuera del alcance visual "
            "(BVLOS) dentro del CTR necesita coordinación aunque vaya por debajo de 60 m."
        ),
        "lead_time_days": 30,
        "conditions": {"in_ctr": True},
        "checklist_label": "Coordinación CTR confirmada",
        "source_url": BOE_RD_517,
        "lead_time_verified": True,
        "lead_time_note": (
            "Corregido el 12/08/2026 de 15 a 30 días. El artículo 43 del RD 517/2024 no "
            "fija antelación al operador: da al proveedor ATS un «plazo máximo de un "
            "mes» para coordinar (apartado 8) y da la solicitud por denegada tácitamente "
            "si pasa ese mes (apartado 9). Sin respuesta afirmativa expresa no se puede "
            "volar (apartado 1). 30 días es ese mes, y es un mínimo: cada ronda de "
            "cambios vuelve a abrirlo."
        ),
        # Reviewed on its own day (2026-10-19): the 60 m / VLOS exemption of art. 42.2.a
        # and 42.3 went into the description, not into the lead time.
        "reviewed_at": date(2026, 10, 19),
        "sort": 40,
    },
    {
        "code": "AERODROME_PROXIMITY",
        "title": "Operación en proximidad de aeródromo o helipuerto",
        "title_i18n": {"en": "Operation near an aerodrome or heliport"},
        "authority": "ENAIRE",
        "description_md": (
            "Zona de influencia de aeródromo o helipuerto: consulta la zona geográfica "
            "UAS en el mapa de ENAIRE Drones y coordina si la zona lo exige.\n\n"
            "El procedimiento es el mismo artículo 43 del RD 517/2024 que rige el CTR — "
            "la zona del entorno del aeródromo es la del artículo 41 —, así que rige el "
            "mismo **mes** de plazo máximo de respuesta y la misma **denegación tácita** "
            "al cumplirse. Los 30 días son el suelo, no el objetivo."
        ),
        "lead_time_days": 30,
        "conditions": {"near_aerodrome": True},
        "checklist_label": "Proximidad de aeródromo verificada y coordinada",
        "source_url": BOE_RD_517,
        "lead_time_verified": True,
        "lead_time_note": (
            "Corregido el 12/08/2026 de 15 a 30 días, por el mismo artículo 43 del "
            "RD 517/2024 que rige la coordinación en CTR: la zona del entorno del "
            "aeródromo es la del artículo 41 y su procedimiento es el mismo, con un mes "
            "de plazo máximo de respuesta y denegación tácita al cumplirse."
        ),
        "sort": 50,
    },
    {
        "code": "PROTECTED_AREA_AUTH",
        "title": "Consulta al gestor del espacio natural protegido",
        "title_i18n": {"en": "Consultation with the manager of the protected natural area"},
        "authority": "Órgano gestor del espacio natural",
        "description_md": (
            "ENAIRE publica los espacios naturales protegidos y las ZEPA como **zona "
            "informativa («Datos NO AIP»)** que, según su propio texto, «no implica la "
            "restricción o autorización para el sobrevuelo conforme a la normativa "
            "aeronáutica»: en esa publicación no consta restricción ni autorización "
            "aeronáutica.\n\n"
            "Lo que sí rige siempre es el artículo 54.5 de la Ley 42/2007 del Patrimonio "
            "Natural y de la Biodiversidad: «Queda prohibido dar muerte, dañar, molestar "
            "o inquietar intencionadamente a los animales silvestres, sea cual fuere el "
            "método empleado o la fase de su ciclo biológico.»\n\n"
            "Cada espacio puede tener además su propia norma (plan rector de uso y "
            "gestión, PRUG, decreto autonómico) que limite el vuelo de drones o exija "
            "autorización, y eso lo dice el órgano gestor del espacio concreto, no "
            "ENAIRE. El artículo 37 del RD 517/2024 prevé zonas geográficas de UAS "
            "restringidas para la protección medioambiental (artículo 19 del RD "
            "1180/2018); en nuestras fuentes (ENAIRE servAIS) no constan todavía "
            "publicadas.\n\n"
            "**Consulta al órgano gestor antes de volar; esto no es asesoramiento "
            "legal.**"
        ),
        "lead_time_days": 30,
        "conditions": {"in_protected_area": True},
        "checklist_label": "Consultado el gestor del espacio",
        "source_url": BOE_LEY_42_2007,
        "lead_time_verified": False,
        "lead_time_note": (
            "SIN VERIFICAR, y no hay una cifra que verificar: ninguna norma fija un "
            "plazo para consultar al gestor de un espacio natural. ENAIRE publica estos "
            "espacios como zona informativa (Datos NO AIP) sin restricción ni "
            "autorización aeronáutica, y el artículo 54.5 de la Ley 42/2007 no prevé "
            "trámite alguno. Si el gestor responde que su plan rector o su decreto "
            "autonómico exige autorización, ese trámite y su plazo son del espacio "
            "concreto. Los 30 días son un colchón nuestro para consultar con tiempo "
            "de pedirla, no un plazo legal."
        ),
        # Reviewed on its own day (2026-10-19): rewritten from an authorisation to a
        # consultation, the owner's option A (migration 0163).
        "reviewed_at": date(2026, 10, 19),
        "sort": 60,
    },
    {
        "code": "NIGHT_OPS",
        "title": "Operación nocturna",
        "title_i18n": {"en": "Night operation"},
        "authority": "AESA",
        "description_md": (
            "Vuelo nocturno: luz verde intermitente visible, evaluación de riesgo acorde "
            "a la categoría y condiciones operacionales específicas.\n\n"
            "**Esta regla ya no lleva plazo, y el cambio es del 12/08/2026.** Antes decía "
            "5 días y no salían de ninguna norma: el RD 517/2024 no menciona el vuelo "
            "nocturno en ningún artículo, y el Reglamento (UE) 2019/947 no exige "
            "comunicación previa por volar de noche. Volar de noche es un requisito de "
            "**equipo** —la luz verde intermitente— más la evaluación de riesgo que ya "
            "corresponda a tu categoría; no hay nada que presentar, así que no hay fecha "
            "límite de la que tirar hacia atrás. Sigue siendo una comprobación previa al "
            "vuelo, no un trámite."
        ),
        "lead_time_days": None,
        "conditions": {"is_night": True},
        "checklist_label": "Requisitos de operación nocturna verificados",
        "source_url": BOE_RD_517,
        "lead_time_verified": True,
        "lead_time_note": (
            "Corregido el 12/08/2026: ya no lleva plazo. El RD 517/2024 no menciona el "
            "vuelo nocturno en ningún artículo y el Reglamento (UE) 2019/947 no exige "
            "comunicación previa por volar de noche. Es un requisito de equipo (luz "
            "verde intermitente) y de evaluación de riesgo según la categoría, así que "
            "no hay trámite del que contar días hacia atrás."
        ),
        "sort": 70,
    },
]


# --- Equipment model catalog -------------------------------------------------
# Curated from MANUFACTURER specs (weights in grams; for drones, EASA class
# where the maker has an official C-marking, else None = legacy, which the engine
# still resolves from weight). Cameras/gimbals carry no EASA class. Facts, not a
# copy of any third-party compilation. VERIFY against the manufacturer sheet.
#
# A ROW MAY ONLY CARRY WHAT ITS OWN `source_url` PAGE SAYS. There is one source
# column per row, so a bare homepage is not a source: it answers 200 with plenty
# of text and backs nothing. Twenty-one rows were re-sourced one by one on
# 2026-08-12 (migration 0064) and their constants are below, each naming the page
# that states the numbers on its line. What is left pointing at a bare homepage
# here is what has NOT been checked — the marker is deliberate, not leftover.
# A SECOND pass, 2026-08-19 (migration 0092), read the ten DJI rows that were
# still on the bare home page while CARRYING A CLASS — the debt migration 0091
# wrote down instead of resolving. Nine of them publish their class and now cite
# the page that does; the tenth, `Mini 4K`, has no page at all and lost its class.
# `reviewed_at` for those ten is set by 0092 and is NOT this constant, which would
# claim all 69 rows had been re-read today.
EQUIPMENT_MODELS_REVIEWED = date(2026, 8, 12)
FPV = EquipmentCategory.DRONE_FPV.value
STAB = EquipmentCategory.DRONE_STAB.value
CAM = EquipmentCategory.CAMERA.value
# Bare homepages: NOT a source, only a placeholder for a row nobody has re-read.
DJI = "https://www.dji.com"
AUTEL = "https://www.autelrobotics.com"
PARROT = "https://www.parrot.com"
HOVER = "https://hoverair.com"
# The one page that backs the whole ANAFI Ai row: weight, endurance, horizontal
# speed, wind resistance (both phases), temperature range and IP rating. Found in
# Parrot's `sitemap.xml`, because the address anyone would guess —
# `/en/drones/anafi-ai/technical-specifications` — answers **404 with a 75 KB
# body**, which is why the status code is checked and never the size.
PARROT_ANAFI_AI = (
    "https://www.parrot.com/en/drones/anafi-ai/technical-documentation/technical-specifications"
)


def dji_specs(slug: str) -> str:
    """A live DJI product spec sheet."""
    return f"https://www.dji.com/global/{slug}/specs"


def dji_support(slug: str) -> str:
    """A RETIRED DJI product's spec sheet.

    `dji.com/<lang>/<slug>/specs` answers 200 with 204-719 bytes and a `meta
    refresh` once a product is withdrawn, and this is where it points. The page
    carries the full manufacturer sheet (measured: 47.207 characters for the
    Avata) with `Peso de despegue`, `Tiempo máx. de vuelo` and the rest.

    NOT `store.dji.com`. That host is the right answer for the PHOTO (issue #153:
    its `og:image` is the 1280x1280 render) and the wrong one for the DATA: it is
    a client-rendered storefront, so `store.dji.com/product/dji-avata` is 289.993
    bytes of HTML that reduce to **711 characters of text**, with zero occurrences
    of `Peso` and zero of `Tiempo`. The photo route and the spec route are two
    different pages of the same retired product and neither substitutes for the
    other.

    AND A 200 HERE PROVES NOTHING, measured 2026-08-19 (migration 0092): this
    route is a catch-all. A slug that does not exist answers **200 with 1.014.993
    bytes**, byte for byte the same for `mini-4k`, for `zzzzz` and for
    `esto-no-existe-jamas-12345`, and that megabyte is the support shell — menu,
    country picker, footer — with ZERO occurrences of `Takeoff Weight` and zero of
    `Class`. So the 0064 signature («a withdrawn sheet answers 200 with 204-719
    bytes and a `meta refresh`») identifies the DEAD page and says nothing about
    the NON-EXISTENT one, which is big, live and empty. Real support sheets carry
    a `meta refresh` too (`air-3` does, and publishes its 720 g anyway), so that
    is not the tell either. The only thing that separates them is reading the page
    and looking for the figure.
    """
    return f"https://www.dji.com/es/support/product/{slug}"


# (brand, model, category, weight_g, eas_class, has_camera, source_url, sort)
EQUIPMENT_MODELS: list[tuple] = [
    # DJI — sub-250 g (subcategory A1, C0 class marking)
    ("DJI", "Neo", STAB, 135, "C0", True, dji_specs("neo"), 10),
    # `< 249 g` is ALL its page publishes: zero occurrences of «195» on it. The
    # weight is therefore not backed by its own source, and it stays anyway —
    # `weight_g` is NOT NULL, so there is no NULL to fall back to, and an
    # inequality is not a figure to correct it to. Declared in
    # `test_catalog_sources.WEIGHT_ITS_PAGE_DOES_NOT_PUBLISH`. Same for Mini 4 Pro.
    ("DJI", "Flip", STAB, 195, "C0", True, dji_specs("flip"), 11),
    ("DJI", "Mini 2 SE", STAB, 246, "C0", True, dji_specs("mini-2-se"), 12),
    ("DJI", "Mini 3", STAB, 248, "C0", True, dji_specs("mini-3"), 13),
    ("DJI", "Mini 3 Pro", STAB, 249, "C0", True, dji_support("mini-3-pro"), 14),
    # The one row of the ten that HAS NO PAGE, so it keeps the home page and lost
    # its class in migration 0092: `/global/mini-4k/specs` answers 404, and the
    # support route answers 200 with a megabyte of navigation for ANY slug —
    # `zzzzz` included, byte for byte — so a 200 there proves nothing. Not moved
    # to `store.dji.com`: that host is the PHOTO route and publishes no data.
    ("DJI", "Mini 4K", STAB, 246, None, True, DJI, 15),
    ("DJI", "Mini 4 Pro", STAB, 249, "C0", True, dji_specs("mini-4-pro"), 16),
    # DJI — C1 class (< 900 g)
    ("DJI", "Air 2S", STAB, 595, "C1", True, dji_support("air-2s"), 20),
    # RETIRED: `/global/air-3/specs` answers 200 with 245 bytes and a `meta
    # refresh`, and the support page carries the whole sheet — 720 g, «Class C1
    # (EU)», and «DJI Air 3 is C1 certified by … (EASA)» spelled out.
    ("DJI", "Air 3", STAB, 720, "C1", True, dji_support("air-3"), 21),
    ("DJI", "Air 3S", STAB, 724, "C1", True, dji_specs("air-3s"), 22),
    # Mavic 3 and Mavic 3 Cine share ONE support page and it publishes NO class:
    # measured 2026-08-17, 31.945 characters of text with zero occurrences of
    # `Class`, `Clase`, C0, C1 or C2 — while the same probe, the same day, on the
    # same host, reads «Class C1 (EU)» off `mavic-3-classic` two rows down and
    # «Class C0 (EU)» off `mini-3-pro`. Both weights ARE on that page («Mavic 3:
    # 895 g / Mavic 3 Cine: 899 g»), so the rest of the row stands. They carried
    # C1 until migration 0091 cleared it: that C1 is a LABEL KIT the owner
    # requests per unit (from 2022-12-09), which is a fact about an airframe and
    # never about the model. See `EquipmentModel.eas_class` and ADR-050.
    # DJI — C2 class. The current flagship, and it was MISSING: migration 0140
    # created it on 2026-09-22 off its own live spec sheet (1063 g, «Clase C2
    # (UE)»). It opens the Mavic group, which is why the nine rows below moved
    # one place down.
    ("DJI", "Mavic 4 Pro", STAB, 1063, "C2", True, dji_specs("mavic-4-pro"), 23),
    ("DJI", "Mavic 3", STAB, 895, None, True, dji_support("mavic-3"), 24),
    ("DJI", "Mavic 3 Classic", STAB, 895, "C1", True, dji_support("mavic-3-classic"), 25),
    ("DJI", "Mavic 3 Cine", STAB, 899, None, True, dji_support("mavic-3"), 26),
    # DJI — C2 class / legacy (≥ 900 g)
    ("DJI", "Mavic 3 Pro", STAB, 958, "C2", True, dji_specs("mavic-3-pro"), 27),
    ("DJI", "Mavic 2 Pro", STAB, 907, None, True, DJI, 28),
    ("DJI", "Mavic 2 Zoom", STAB, 905, None, True, DJI, 29),
    ("DJI", "Mavic Air 2", STAB, 570, None, True, dji_support("mavic-air-2"), 30),
    ("DJI", "Phantom 4 Pro V2.0", STAB, 1375, None, True, dji_support("phantom-4-pro-v2"), 31),
    ("DJI", "Inspire 2", STAB, 3440, None, True, dji_support("inspire-2"), 32),
    # DJI — FPV
    ("DJI", "Avata", FPV, 410, "C1", True, dji_support("avata"), 40),
    ("DJI", "Avata 2", FPV, 377, "C1", True, dji_specs("avata-2"), 41),
    ("DJI", "FPV", FPV, 795, None, True, dji_support("dji-fpv"), 42),
    # Autel. In production these three cite the maker's own PDF manuals, which
    # answer 403 with 919 bytes — to our User-Agent AND to curl's default, so it
    # is the CDN and not us. They are NOT moved to `shop.autelrobotics.com`
    # (which does answer 200): that store publishes no endurance, no max speed,
    # no temperatures, no IP rating, nothing at all for the EVO II Pro V3 — and
    # its FAQ CONTRADICTS the wind figures these rows carry (level 5 / class 7 /
    # level 8 against 7,9 / 10,7 / 10,7 m/s). A readable page that says less and
    # disagrees is not an upgrade over an unreadable one that says it all. The
    # right document, unreadable by us: reported, not papered over.
    # And these two carried a CLASS while citing that home page, which migration
    # 0091 cleared: a bare home page publishes no specification of anything, and
    # this one cannot even be read (403 with 919 bytes, measured again
    # 2026-08-17). A class is one of the two columns the permit engine keys on,
    # so it may only say what its own source says.
    ("Autel", "EVO Nano+", STAB, 249, None, True, AUTEL, 50),
    ("Autel", "EVO Lite+", STAB, 835, None, True, AUTEL, 51),
    ("Autel", "EVO II Pro V3", STAB, 1191, None, True, AUTEL, 52),
    # Parrot
    ("Parrot", "Anafi", STAB, 320, None, True, PARROT, 60),
    ("Parrot", "Anafi Ai", STAB, 898, None, True, PARROT_ANAFI_AI, 61),
    # HoverAir (sub-250 g)
    ("HoverAir", "X1", STAB, 125, None, True, HOVER, 70),
    ("HoverAir", "X1 Pro", STAB, 192, None, True, HOVER, 71),
    # --- Cameras (no EASA class) ---------------------------------------------
    # DJI Osmo Action (action cameras, e.g. for FPV builds). Weights = camera body.
    ("DJI", "Osmo Action", CAM, 124, None, True, dji_support("osmo-action"), 100),
    ("DJI", "Osmo Action 2", CAM, 56, None, True, dji_support("dji-action-2"), 101),
    ("DJI", "Osmo Action 3", CAM, 145, None, True, dji_specs("osmo-action-3"), 102),
    ("DJI", "Osmo Action 4", CAM, 145, None, True, dji_specs("osmo-action-4"), 103),
    ("DJI", "Osmo Action 5 Pro", CAM, 146, None, True, dji_specs("osmo-action-5-pro"), 104),
    ("DJI", "Osmo Action 6", CAM, 149, None, True, dji_specs("osmo-action-6"), 105),
    # DJI Osmo Pocket (integrated gimbal cameras).
    ("DJI", "Osmo Pocket", CAM, 116, None, True, dji_specs("osmo-pocket"), 110),
    ("DJI", "Pocket 2", CAM, 117, None, True, dji_specs("pocket-2"), 111),
    ("DJI", "Osmo Pocket 3", CAM, 179, None, True, dji_specs("osmo-pocket-3"), 112),
    # 190,5 g on DJI's own sheet, rounded to whole grams like the rest of the
    # table. It read 116 g until 2026-08-12 — the Osmo Pocket's weight, four rows
    # up, copied across. A NULL count could never have found this one: the field
    # was not empty, it was wrong, and only opening the page says so.
    ("DJI", "Osmo Pocket 4", CAM, 191, None, True, dji_specs("osmo-pocket-4"), 113),
]


# --- Manufacturer operating limits -------------------------------------------
# (brand, model) -> (max_wind_ms, temp_min_c, temp_max_c, ip_rating)
#
# WIND RESISTANCE, not maximum flight speed: makers publish both and they are
# different numbers. Taken from the manufacturer's own specification page, and
# where one publishes a RANGE or two phases the CONSERVATIVE figure is the one
# recorded — the lower bound of a Beaufort band, take-off rather than cruise.
#
# Some makers do not publish m/s at all (DJI FPV gives Beaufort only; Parrot and
# HoverAir give km/h or mph), so those values are OUR conversion and the comment
# says so. Where two of a maker's own pages disagreed, the lower figure won: an
# 835 g airframe claimed to beat a Mavic 3 on a shop table is not evidence to
# feed a flight-safety tool.
#
# `ip_rating` is None for 27 of 29 because only Autel and Parrot publish one.
# None means NOT PUBLISHED — for a camera drone, treat it as no rain protection.
AIRCRAFT_LIMITS: dict[tuple[str, str], tuple[float, int, int, str | None]] = {
    ("Autel", "EVO II Pro V3"): (
        10.7,
        -10,
        40,
        "IP43",
    ),  # Page states it in m/s, in two phases: 'Maximum Wind Speed Resistanc
    ("Autel", "EVO Lite+"): (
        10.7,
        0,
        40,
        None,
    ),  # MANUFACTURER SOURCES IN CONFLICT. autelrobotics.com (spec sheet of p
    ("Autel", "EVO Nano+"): (
        7.9,
        0,
        40,
        None,
    ),  # MANUFACTURER SOURCES IN CONFLICT. autelrobotics.com (EVO spec she
    ("DJI", "Air 2S"): (
        10.7,
        0,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento: 10.7 m/s'. Figure in m/s
    ("DJI", "Air 3"): (
        12.0,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento: 12 m/s'. Figure in m/s d
    ("DJI", "Air 3S"): (
        12.0,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento: 12 m/s'. Figure in m/s d
    ("DJI", "Avata"): (
        10.7,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento: 10.7 m/s (nivel 5)'. The
    ("DJI", "Avata 2"): (
        10.7,
        -10,
        40,
        None,
    ),  # Page states '10.7 m/s (nivel 5)'. The page publishes BOTH: m/s an
    ("DJI", "FPV"): (
        10.8,
        -10,
        40,
        None,
    ),  # WARNING - BEAUFORT ONLY. The page states literally 'Resistenc
    ("DJI", "Flip"): (
        10.7,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máxima al viento: 10.7 m/s (nivel 5)'.
    ("DJI", "Inspire 2"): (
        10.0,
        -20,
        40,
        None,
    ),  # Page states '10 m/s'. Figure published directly in m/s, with no e
    ("DJI", "Mavic 2 Pro"): (
        8.1,
        -10,
        40,
        None,
    ),  # WARNING - PUBLISHED ONLY IN km/h. The page states 'Resistencia a
    ("DJI", "Mavic 2 Zoom"): (
        8.1,
        -10,
        40,
        None,
    ),  # WARNING - PUBLISHED ONLY IN km/h. The page states 'Resistencia a
    # Its sheet publishes no IP rating at all — that NULL is the answer.
    ("DJI", "Mavic 4 Pro"): (12.0, -10, 40, None),
    ("DJI", "Mavic 3"): (
        12.0,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento 12 m/s'. Figure in m/s di
    ("DJI", "Mavic 3 Cine"): (
        12.0,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento 12 m/s'. Figure in m/s di
    ("DJI", "Mavic 3 Classic"): (
        12.0,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento: 12 m/s'. Figure in m/s d
    ("DJI", "Mavic 3 Pro"): (
        12.0,
        -10,
        40,
        None,
    ),  # Page states '12 m/s'. Figure published directly in m/s, with no e
    ("DJI", "Mavic Air 2"): (
        8.5,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento: 8.5-10.5 m/s (nivel 5)'
    ("DJI", "Mini 2 SE"): (
        10.7,
        0,
        40,
        None,
    ),  # Page states 'Resistencia máxima al viento: 10.7 m/s (nivel 5)'.
    ("DJI", "Mini 3"): (
        10.7,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento: 10.7 m/s (nivel 5)'. Pu
    ("DJI", "Mini 3 Pro"): (
        10.7,
        -10,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento: 10.7 m/s (nivel 5)'. Pu
    ("DJI", "Mini 4 Pro"): (
        10.7,
        -10,
        40,
        None,
    ),  # Page states '10.7 m/s'. Figure published directly in m/s, with no
    ("DJI", "Mini 4K"): (
        10.7,
        0,
        40,
        None,
    ),  # Page states '10.7 m/s (nivel 5)'. Publishes BOTH: m/s and Beaufort le
    ("DJI", "Neo"): (
        8.0,
        -10,
        40,
        None,
    ),  # Page states '8 m/s (nivel 4)'. Publishes BOTH: m/s and Beaufort lev
    ("DJI", "Phantom 4 Pro V2.0"): (
        10.0,
        0,
        40,
        None,
    ),  # Page states 'Resistencia máx. al viento: 10 m/s'. Figure in m/s d
    ("HoverAir", "X1"): (
        7.9,
        0,
        40,
        None,
    ),  # WARNING - PUBLISHED IN mph + BEAUFORT, NOT IN m/s. The page state
    ("HoverAir", "X1 Pro"): (
        10.7,
        -10,
        45,
        None,
    ),  # Page states 'Max Wind Speed Resistance: 10.7 m/s (24 mph) (Level
    ("Parrot", "Anafi"): (
        13.9,
        -10,
        40,
        None,
    ),  # WARNING - PUBLISHED ONLY IN km/h. The page states 'Max wind resi
    ("Parrot", "Anafi Ai"): (
        12.0,
        -10,
        40,
        "IP53",
    ),  # Page states two phases: 'Maximum wind resistance: 14 m/s - 31.3 m
}


# The RELEASE YEAR, and the page of the maker that states it (migration 0137).
#
# This is the one field of the catalogue whose source is NOT the row's
# `source_url`, and the reason is measured rather than assumed: a specification
# sheet publishes weights, endurance, speeds and IP ratings and does NOT publish
# when the thing went on sale. Issue #134 measured it over every readable source
# —`NO_PUBLICADO` 25 times out of 25— and it was measured again on 2026-09-22 in
# a REAL browser, because by then `dji.com` had become client-rendered and a
# script sees 576 bytes: the rendered spec page carries no release date either.
#
# So the year comes off the maker's own ANNOUNCEMENT, and that page is recorded
# in `year_source_url`. `ck_equipment_models_year_needs_a_source` refuses a year
# without one.
#
# ## Why only 30 of the 70, and why that is the answer and not a gap
#
# Owner's decision, 2026-09-22: ONLY the manufacturer counts as a source. DJI's
# announcement archive was walked end to end that day (13 pages,
# `/es/media-center/announcements/page/N`) and it reaches back to 2018 — which
# covers 30 of our rows and no more. The other 40 have no dated page from their
# maker that we could find: DJI never archived one for the Mavic 2 family, the
# Phantom 4 Pro V2.0, the Inspire 2, the remotes, the batteries or the ND
# filters, and Autel, Parrot, HoverAir, Lowepro and Peli publish no dated
# announcement at all. Those rows keep a NULL year, which is the honest state:
# the panel counts them under «sin año» so the number can come down when a page
# turns up, instead of being filled from somewhere nobody agreed to.
#
# Each entry was checked against the announcement itself, not guessed from the
# slug: the four whose slug does not name the product —the Mavic 3 Pro's «primer
# dron con cámara con tres objetivos», the Air 3's «duplica tu capacidad», the
# Mini 4 Pro's «libera la creatividad» and the Action 2's— were opened and read.
# Two announcements cover two products each and both were confirmed to name both:
# the Mavic 3's also announces the Mavic 3 Cine, and the Osmo Mobile 7 series'
# also announces the 7P.
#
# **`DJI Osmo Action 2` is OUR name and not DJI's.** Its announcement calls the
# product «DJI Action 2», with no «Osmo», and the page was read to confirm it.
# The year is that product's; the row's name is a separate thing to correct.
#
# ## The second pass (0139, the same day): 26 more, and «no dated page» was half wrong
#
# The thirteen pages above are the SPANISH media centre, 149 announcements; DJI's
# sitemap lists 1.431 English newsroom entries, and among them are the launches
# the paragraph above says were never archived — Mavic 2 Pro/Zoom (2018-08-23),
# Phantom 4 Pro V2.0 (2018-05-08), Mavic Air 2 (2020-04-28), Inspire 2
# (2016-11-18). They open at the United States media centre ONLY with DJI's own
# `region=US; lang=en` cookie; from Spain the same URL 404s. Accessories have no
# announcement of their own but are NAMED in the launch of the aircraft they
# ship with (Goggles 3 and RC Motion 3 in the Avata 2's title, RC 2 / RC-N2 in
# the Air 3's, RC Pro in the Mavic 3's, RS 4 / RS 4 Pro in DJI PRO's April 2024
# launch, the DL PZ 17-28 in the Ronin 4D Flex's…). And three of the other makers
# DO publish dated pages: Autel's news, Parrot's newsroom, HoverAir's blog.
#
# What stays NULL, with its reason, is in 0139's header: Mini 2 SE and Mini 4K
# (no announcement anywhere), four batteries and two filter sets no page names
# —two of them because the ROW's name is the problem—, the Parrot Anafi (page
# withdrawn), and Lowepro and Peli (no dated news at all). Fourteen rows.
ANNOUNCEMENTS = "https://www.dji.com/es/media-center/announcements/"
# The second pass (migration 0139, 2026-09-22) reached three more makers and
# DJI's United States media centre. The US one opens ONLY with DJI's own
# `region=US; lang=en` cookie: from Spain the same URL bounces to `/es/` and
# 404s. Autel's ids carry their trailing slash because the site 301s without it.
ANNOUNCEMENTS_US = "https://www.dji.com/media-center/announcements/"
AUTEL_NEWS = "https://www.autelrobotics.com/news/"
PARROT_NEWSROOM = "https://www.parrot.com/en/newsroom/"
HOVERAIR_NEWS = "https://hoverair.com/blogs/news/"

RELEASE_YEARS: dict[tuple[str, str], tuple[int, str]] = {
    ("DJI", "Osmo Pocket 4"): (2026, ANNOUNCEMENTS + "dji-release-osmo-pocket-4"),
    ("DJI", "Osmo Action 6"): (2025, ANNOUNCEMENTS + "dji-release-osmo-action-6"),
    ("DJI", "Mini 5 Pro"): (2025, ANNOUNCEMENTS + "dji-release-mini-5-pro"),
    ("DJI", "RS 4 Mini"): (2025, ANNOUNCEMENTS + "dji-release-rs-4-mini"),
    ("DJI", "Osmo Mobile 7"): (2025, ANNOUNCEMENTS + "osmo-mobile-7-series"),
    ("DJI", "Osmo Mobile 7P"): (2025, ANNOUNCEMENTS + "osmo-mobile-7-series"),
    ("DJI", "Flip"): (2025, ANNOUNCEMENTS + "dji-release-flip"),
    ("DJI", "Goggles N3"): (2024, ANNOUNCEMENTS + "dji-release-goggles-n3-es"),
    ("DJI", "Air 3S"): (2024, ANNOUNCEMENTS + "dji-release-air-3s-es"),
    ("DJI", "Osmo Action 5 Pro"): (2024, ANNOUNCEMENTS + "dji-osmo-action-5-pro-es"),
    ("DJI", "Neo"): (2024, ANNOUNCEMENTS + "dji-neo-es"),
    ("DJI", "Avata 2"): (2024, ANNOUNCEMENTS + "dji-launch-avata-2-es"),
    ("DJI", "Osmo Pocket 3"): (
        2023,
        ANNOUNCEMENTS + "dji-osmo-pocket-3-para-momentos-que-te-mueven",
    ),
    ("DJI", "Mini 4 Pro"): (
        2023,
        ANNOUNCEMENTS + "libera-la-creatividad-con-dji-mini-4-pro-la-solucion-aerea-todo-en-uno",
    ),
    ("DJI", "Osmo Action 4"): (
        2023,
        ANNOUNCEMENTS
        + "dji-presenta-osmo-action-4-para-capturar-aventuras-con-una-nitidez-asombrosa",
    ),
    ("DJI", "Air 3"): (
        2023,
        ANNOUNCEMENTS
        + "duplica-tu-capacidad-de-capturar-imagenes-aereas-con-el-nuevo-dron-air-3-de-dji",
    ),
    ("DJI", "Mavic 3 Pro"): (
        2023,
        ANNOUNCEMENTS
        + "dji-reinventa-la-narracion-aerea-con-el-primer-dron-con-camara-con-tres-objetivos-del-mundo",
    ),
    ("DJI", "Mini 3"): (2022, ANNOUNCEMENTS + "dji-mini-3-es-el-dron-de-menos-de-249g-para-todos"),
    ("DJI", "Mavic 3 Classic"): (
        2022,
        ANNOUNCEMENTS
        + "dji-hace-el-mejor-dron-con-camara-del-mundo-mas-accesible-con-mavic-3-classic",
    ),
    ("DJI", "Osmo Action 3"): (2022, ANNOUNCEMENTS + "dji-lanza-osmo-action-3"),
    ("DJI", "Avata"): (
        2022,
        ANNOUNCEMENTS
        + "dji-presenta-djiavata-el-dron-para-la-experiencia-de-vuelo-inmersivo-definitiva",
    ),
    ("DJI", "Mini 3 Pro"): (2022, ANNOUNCEMENTS + "dji-mini-3-pro-es"),
    ("DJI", "Mavic 3"): (2021, ANNOUNCEMENTS + "dji-mavic-3-release-es"),
    ("DJI", "Mavic 3 Cine"): (2021, ANNOUNCEMENTS + "dji-mavic-3-release-es"),
    ("DJI", "Osmo Action 2"): (2021, ANNOUNCEMENTS + "captura-la-accion-con-la-dji-action-2"),
    ("DJI", "Air 2S"): (
        2021,
        ANNOUNCEMENTS
        + "el-dji-air-2s-combina-una-calidad-de-imagen-alucinante-con-un-rendimiento-de-vuelo-inigualable",
    ),
    ("DJI", "FPV"): (
        2021,
        ANNOUNCEMENTS + "dji-reinventa-la-experiencia-de-volar-con-drones-con-el-dji-fpv",
    ),
    ("DJI", "Pocket 2"): (
        2020,
        ANNOUNCEMENTS
        + "capture-con-facilidad-los-momentos-mas-importantes-de-su-vida-con-la-camara-4k-estabilizada-mas-pequena-de-dji-dji-pocket-2",
    ),
    ("DJI", "Osmo Action"): (2019, ANNOUNCEMENTS + "lanzamiento-DJI-Osmo-Action"),
    ("DJI", "Osmo Pocket"): (2018, ANNOUNCEMENTS + "Lanzamiento-Osmo-Pocket"),
    # -- 0139: the accessory is NAMED in the launch of the aircraft it ships with
    ("DJI", "Goggles 3"): (2024, ANNOUNCEMENTS + "dji-launch-avata-2-es"),
    ("DJI", "RC Motion 3"): (2024, ANNOUNCEMENTS + "dji-launch-avata-2-es"),
    ("DJI", "RC 2"): (
        2023,
        ANNOUNCEMENTS
        + "duplica-tu-capacidad-de-capturar-imagenes-aereas-con-el-nuevo-dron-air-3-de-dji",
    ),
    ("DJI", "RC-N2"): (
        2023,
        ANNOUNCEMENTS
        + "duplica-tu-capacidad-de-capturar-imagenes-aereas-con-el-nuevo-dron-air-3-de-dji",
    ),
    ("DJI", "RC-N3"): (2024, ANNOUNCEMENTS + "dji-neo-es"),
    ("DJI", "RC Pro"): (2021, ANNOUNCEMENTS + "dji-mavic-3-release-es"),
    ("DJI", "RS 4"): (2024, ANNOUNCEMENTS + "dji-pro-launches-next-generation-tools-es"),
    ("DJI", "RS 4 Pro"): (2024, ANNOUNCEMENTS + "dji-pro-launches-next-generation-tools-es"),
    ("DJI", "DL PZ 17-28mm T3.0 ASPH"): (
        2023,
        ANNOUNCEMENTS + "dji-ofrece-libertad-para-grabar-con-ronin-4d-flex",
    ),
    ("DJI", "Osmo Pocket 3 Wide-Angle Lens"): (
        2023,
        ANNOUNCEMENTS + "dji-osmo-pocket-3-para-momentos-que-te-mueven",
    ),
    ("DJI", "Batería de Vuelo Inteligente Mini 4 Pro"): (
        2023,
        ANNOUNCEMENTS + "libera-la-creatividad-con-dji-mini-4-pro-la-solucion-aerea-todo-en-uno",
    ),
    ("DJI", "Juego de filtros ND Mini 4 Pro (ND16/64/256)"): (
        2023,
        ANNOUNCEMENTS + "libera-la-creatividad-con-dji-mini-4-pro-la-solucion-aerea-todo-en-uno",
    ),
    ("DJI", "Batería de Vuelo Inteligente Flip"): (2025, ANNOUNCEMENTS + "dji-release-flip"),
    # named only as the contents of a pack (0139's header says why they are kept apart)
    ("DJI", "Batería de Vuelo Inteligente Avata 2"): (
        2024,
        ANNOUNCEMENTS + "dji-launch-avata-2-es",
    ),
    ("DJI", "Juego de filtros ND Air 3S (ND8/32/128)"): (
        2024,
        ANNOUNCEMENTS + "dji-release-air-3s-es",
    ),
    # -- 0139: DJI's United States media centre
    ("DJI", "Mavic 2 Pro"): (
        2018,
        ANNOUNCEMENTS_US + "dji-introduces-mavic-2-pro-and-mavic-2-zoom",
    ),
    ("DJI", "Mavic 2 Zoom"): (
        2018,
        ANNOUNCEMENTS_US + "dji-introduces-mavic-2-pro-and-mavic-2-zoom",
    ),
    ("DJI", "Phantom 4 Pro V2.0"): (
        2018,
        ANNOUNCEMENTS_US + "dji-introduces-v2-edition-of-the-phantom-4-pro",
    ),
    ("DJI", "Mavic Air 2"): (
        2020,
        ANNOUNCEMENTS_US + "get-ready-to-up-your-creative-game-with-the-new-dji-mavic-air-2",
    ),
    ("DJI", "Inspire 2"): (
        2016,
        ANNOUNCEMENTS_US + "dji-flex-inspire-2-muscle-at-official-la-product-launch",
    ),
    # -- 0140: la ficha nueva, con el anuncio del fabricante
    ("DJI", "Mavic 4 Pro"): (2025, ANNOUNCEMENTS + "dji-release-mavic-4-pro"),
    # -- 0139: three more makers
    ("Autel", "EVO Lite+"): (2021, AUTEL_NEWS + "732/"),
    ("Autel", "EVO Nano+"): (2021, AUTEL_NEWS + "732/"),
    ("Autel", "EVO II Pro V3"): (2022, AUTEL_NEWS + "1063/"),
    ("Parrot", "Anafi Ai"): (2021, PARROT_NEWSROOM + "parrot-anafi-ai"),
    ("HoverAir", "X1"): (2023, HOVERAIR_NEWS + "fun-filled-flight-unveiled-at-ces-2024"),
    ("HoverAir", "X1 Pro"): (
        2024,
        HOVERAIR_NEWS + "hoverair-launches-worlds-first-8k-flying-action-camera",
    ),
}


async def seed_equipment_models(session) -> tuple[int, int]:
    """Insert the models that are missing. It does NOT touch the ones already there.

    Returns (created, kept). The second is not noise: if a deployment says it
    kept 39 and created 0, the catalog lives in the database and not in this
    file — which is exactly what you need to know before editing here expecting
    it to be worth anything."""
    existing = {
        (m.brand, m.model): m for m in (await session.execute(select(EquipmentModel))).scalars()
    }
    created = kept = 0
    for (
        brand,
        model,
        category,
        weight_g,
        eas_class,
        has_camera,
        source_url,
        sort,
    ) in EQUIPMENT_MODELS:
        row = existing.get((brand, model))
        # A model with no published figures keeps NULLs, and the engine falls
        # back to its generic thresholds saying so.
        wind, tmin, tmax, ip = AIRCRAFT_LIMITS.get((brand, model), (None, None, None, None))
        # The pair travels together or not at all: a year with no page behind it
        # is refused by  (0137), and a
        # seed that wrote one would fail the deployment rather than the review.
        year, year_source = RELEASE_YEARS.get((brand, model), (None, None))
        fields = dict(
            category=category,
            weight_g=weight_g,
            eas_class=eas_class,
            has_camera=has_camera,
            source_url=source_url,
            sort=sort,
            reviewed_at=EQUIPMENT_MODELS_REVIEWED,
            max_wind_ms=wind,
            temp_min_c=tmin,
            temp_max_c=tmax,
            ip_rating=ip,
            year_released=year,
            year_source_url=year_source,
        )
        if row is None:
            session.add(EquipmentModel(brand=brand, model=model, **fields))
            created += 1
        else:
            kept += 1
        # What already exists is NOT updated, and that is deliberate ever since
        # the catalog became editable from the back office.
        #
        # This used to `setattr` EVERY field of every existing row. It was right
        # while the code was the only source: the seed runs on every deployment,
        # so the catalog stayed up to date. But the moment somebody corrects a
        # weight by hand —or uploads a photo, or fills in the endurance— the
        # next deployment wiped it without saying a word. A value that vanishes
        # on its own, hours later and with no error in any log, is about the
        # most expensive thing there is to diagnose.
        #
        # So whoever edits wins. The seed still does what matters: making a NEW
        # model show up in every environment without touching the database by
        # hand. Correcting an existing one is done in the back office now;
        # changing it here is not enough, and that is the part to remember.
    return created, kept


async def seed_global_rules(session) -> tuple[int, int]:
    existing = {
        rule.code: rule
        for rule in (
            await session.execute(select(PermitRule).where(PermitRule.tenant_id.is_(None)))
        ).scalars()
    }
    created = updated = 0
    for spec in GLOBAL_RULES:
        rule = existing.get(spec["code"])
        # A rule reviewed on its own day carries `reviewed_at` in its spec (wave
        # 92's `INSURANCE_RC`); the rest are dated the day the catalogue was read.
        fields = {"reviewed_at": REVIEWED, **spec}
        if rule is None:
            session.add(PermitRule(tenant_id=None, country="ES", **fields))
            created += 1
        else:
            for key, value in fields.items():
                setattr(rule, key, value)
            updated += 1
    return created, updated


#: A custom domain for the dev tenant, so the PAID path — a tenant served on its
#: own domain — can be exercised on a laptop at all (issue #154). Browsers resolve
#: every `*.localhost` name to the loopback address with no `/etc/hosts` entry,
#: and `classifyHost` reads it as a custom domain because `hosts.ts` lists only
#: the bare `localhost` as the platform. So `http://agencia.localhost:3000` serves
#: the dev tenant's portfolio through `app_tenant_by_domain()`.
#:
#: This existed nowhere before: with no row carrying a `custom_domain` anywhere —
#: local, stg or production — the whole resolution path was unreachable, which is
#: why it could sit broken since migration 0001 without anybody noticing.
#:
#: **It STAYS after the offer was withdrawn on 2026-08-12 (issue #157), and that
#: is a decision.** What was withdrawn is the offer — the pricing row, the
#: settings form and `PUT /v1/tenant/domain` — never the resolution, which the
#: free tenant subdomain shares almost whole. With no seeded row this path goes
#: back to being unreachable on a laptop, i.e. exactly the state in which it sat
#: broken from 0001 to 0063, and it is the path reactivation starts from.
DEV_CUSTOM_DOMAIN = "agencia.localhost"


async def seed_dev_tenant(session, owner_email: str) -> None:
    """Local-dev only: the user+organization that DEV_AUTH_BYPASS pretends to be."""
    await session.execute(
        text(
            'INSERT INTO "user" (id, name, email, "emailVerified") '
            "VALUES (:id, :name, :email, true) ON CONFLICT (id) DO NOTHING"
        ),
        {"id": DEV_USER_ID, "name": "Lucia Ortega", "email": owner_email},
    )
    await session.execute(
        text(
            'INSERT INTO "organization" (id, name, slug) '
            "VALUES (:id, :name, :slug) ON CONFLICT (id) DO NOTHING"
        ),
        {"id": DEV_TENANT_ID, "name": "Aerset", "slug": "aerset"},
    )
    await session.execute(
        text(
            'INSERT INTO "member" (id, "organizationId", "userId", role) '
            "VALUES (:id, :org, :user, 'owner') ON CONFLICT (id) DO NOTHING"
        ),
        {"id": "dev-member", "org": DEV_TENANT_ID, "user": DEV_USER_ID},
    )
    # «Rodando» (#341) switched on for the bypass account, so the live view can be
    # built and driven on a laptop without the panel. Local only, like the rest of
    # this function; in stg and pro the switch is pressed from `/experimentos`.
    await session.execute(
        text(
            "INSERT INTO user_features (user_id, feature, enabled_by) "
            "VALUES (:id, 'live_mode', 'seed') ON CONFLICT (user_id, feature) DO NOTHING"
        ),
        {"id": DEV_USER_ID},
    )
    await session.execute(
        text(
            "INSERT INTO tenant_settings "
            "(tenant_id, plan, public_enabled, headline, custom_domain) "
            "VALUES (:id, 'EXPERT', true, :headline, :domain) "
            # DO UPDATE and not DO NOTHING, but only where the column is empty:
            # a database seeded before this fills the hole, and one where somebody
            # typed their own domain to try something out is left alone.
            "ON CONFLICT (tenant_id) DO UPDATE SET custom_domain = EXCLUDED.custom_domain "
            "WHERE tenant_settings.custom_domain IS NULL"
        ),
        {
            "id": DEV_TENANT_ID,
            "headline": "Producción audiovisual aérea. FPV, dron estabilizado y cámara.",
            "domain": DEV_CUSTOM_DOMAIN,
        },
    )


async def main() -> None:
    settings = get_settings()
    engine = build_engine(settings.admin_database_url)
    factory = build_session_factory(engine)

    async with factory() as session:
        created, updated = await seed_global_rules(session)
        gear_created, gear_kept = await seed_equipment_models(session)
        if settings.dev_auth_bypass:
            await seed_dev_tenant(session, settings.owner_email)
        await session.commit()
        log.info(
            "seed_done",
            global_rules_created=created,
            global_rules_updated=updated,
            equipment_models_created=gear_created,
            equipment_models_kept=gear_kept,
            dev_tenant=settings.dev_auth_bypass,
        )

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
