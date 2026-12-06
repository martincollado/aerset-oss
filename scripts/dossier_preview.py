# SPDX-License-Identifier: AGPL-3.0-or-later
"""Escribe a disco un MANUAL DE VUELO de cada caso, con datos de ejemplo.

    uv run python scripts/dossier_preview.py             # -> .dossier-preview/
    uv run python scripts/dossier_preview.py /tmp/pdfs   # -> donde le digas

## Por qué existe esto

Porque un documento generado hay que MIRARLO. Este repositorio ya tiene la
cicatriz: sanear el texto contra latin-1 convirtió todos los guiones largos de la
portada en interrogantes, no lanzó ninguna excepción, y el endpoint siguió
devolviendo 200 durante semanas. «El test pasa» no dice nada sobre lo que hay
escrito en la hoja.

Y sobre todo porque los casos que rompen un dossier son los VACÍOS —un rodaje sin
piloto, sin aeronaves, sin un solo documento utilizable— y son justo los que no
están sembrados en la base de datos local. Aquí se fabrican en tres líneas.

Esto no manda nada, no toca la base de datos, no baja ningún fichero del almacén
y no necesita credenciales: los anexos se simulan con PDF vacíos generados al
vuelo, porque lo que se revisa son NUESTRAS páginas.

## Lo que esto NO prueba

Que los originales se anexen bien: eso necesita el almacén de verdad y se
comprueba descargando el dossier del rodaje sembrado desde la aplicación.

## Añadir un caso

Una entrada más en `CASOS`. Si un caso no aparece aquí, no se revisa nunca.
"""

from __future__ import annotations

import io
import sys
from datetime import date, datetime
from pathlib import Path

from aerset_api.dossier import Annex, Context, CrewOnShoot, ZoneOnPaper, compose
from aerset_domain.dossier import AvailableDocument, ShootPilot, build_plan
from aerset_domain.enums import Environment, PermitRequestStatus
from aerset_domain.mobile_coverage import ConnectivityNeed
from aerset_domain.on_record import RecordedProcedure, what_is_on_record
from aerset_domain.permits.engine import Rule, ShootContext, evaluate
from aerset_domain.regime import cited_regime

RODAJE = date(2026, 9, 15)
GENERADO = datetime(2026, 9, 10, 8, 42)

# Un catálogo de mentira, con la forma del de verdad: lo que se revisa es la
# maqueta, no el motor. Los plazos son inventados y por eso este fichero no los
# afirma en ninguna parte visible del PDF.
CATALOGO = [
    Rule(
        "URBAN_CLASS_MARKING",
        "Dron sin marcado de clase en entorno urbano",
        "AESA",
        None,
        {"environment": ["URBAN"], "unmarked_drone_over_250g": True},
        "Aeronave con marcado de clase",
        blocking=True,
    ),
    Rule(
        "AESA_OPERATOR",
        "Registro de operador y acreditación de piloto",
        "AESA",
        None,
        {},
        "Operador registrado",
    ),
    Rule("INSURANCE_RC", "Seguro de responsabilidad civil", "—", None, {}, "Seguro vigente"),
    Rule(
        "CTR_COORDINATION",
        "Coordinación en espacio aéreo controlado (CTR)",
        "ENAIRE / proveedor ATS",
        15,
        {"in_ctr": True},
        "Coordinación CTR",
    ),
    Rule(
        "SPECIFIC_CATEGORY_DECL",
        "Categoría específica: A2 a 30 m o declaración operacional",
        "AESA",
        30,
        {},
        "Declarada",
    ),
    Rule(
        "URBAN_INTERIOR",
        "Comunicación previa al Ministerio del Interior",
        "Ministerio del Interior",
        10,
        {"environment": ["URBAN"]},
        "Comunicación presentada",
    ),
    # LA ÚNICA REGLA DE ESTE FICHERO CUYOS DATOS NO SON INVENTADOS, y tiene que
    # ser así. El manual imprime `lead_time_note` TAL CUAL en «lo que la norma no
    # exige», así que una nota fabricada sería una afirmación legal inventada
    # sobre una página que existe para ser leída — justo lo contrario de para lo
    # que sirve esta vista previa. Es la del catálogo de verdad
    # (`scripts/seed.py`, migración 0064, verificada el 12/08/2026), copiada aquí
    # porque este fichero no lee la base de datos.
    Rule(
        "NIGHT_OPS",
        "Operación nocturna",
        "AESA",
        None,
        {"is_night": True},
        "Requisitos de operación nocturna verificados",
        source_url="https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377",
        reviewed_at=date(2026, 8, 12),
        lead_time_verified=True,
        lead_time_note=(
            "Corregido el 12/08/2026: ya no lleva plazo. El RD 517/2024 no menciona el "
            "vuelo nocturno en ningún artículo y el Reglamento (UE) 2019/947 no exige "
            "comunicación previa por volar de noche. Es un requisito de equipo (luz "
            "verde intermitente) y de evaluación de riesgo según la categoría, así que "
            "no hay trámite del que contar días hacia atrás."
        ),
    ),
]


def document(**kw) -> AvailableDocument:
    base = {
        "id": kw.pop("id"),
        "category": kw.pop("category", "PILOT"),
        "kind": kw.pop("kind", "INSURANCE"),
        "title": kw.pop("title", "Póliza"),
        "filename": kw.pop("filename", "poliza.pdf"),
        "content_type": "application/pdf",
        "storage_key": "t/documentos/x.pdf",
        "expires_on": kw.pop("expires_on", date(2027, 1, 1)),
    }
    return AvailableDocument(**base, **kw)


DOCUMENTOS = [
    document(
        id="reg",
        kind="OPERATOR_REGISTRATION",
        title="Registro de operador UAS",
        filename="AESAPIPAUAS0000N4A5E0RI7DB28DA_DPI.pdf",
        expires_on=date(2029, 7, 8),
    ),
    document(
        id="tit",
        kind="QUALIFICATION",
        title="Certificado A1/A3 + A2",
        filename="titulacion.pdf",
        expires_on=None,
    ),
    document(id="seg", title="Póliza RC 2026", expires_on=date(2027, 3, 31)),
    document(
        id="seg-viejo",
        title="Póliza RC 2025",
        filename="poliza-2025.pdf",
        expires_on=date(2026, 3, 31),
    ),
    document(
        id="earo",
        category="FLIGHT_PERMIT",
        kind="EARO",
        title="Autorización EARO Santander",
        filename="earo.pdf",
        expires_on=date(2026, 12, 31),
        confirmed=False,
    ),
]


def contexto(**kw) -> Context:
    base = dict(
        generated_at=GENERADO,
        shoot_date=RODAJE,
        project="Santander desde el aire",
        location="Península de La Magdalena",
        environment="Urbano",
        lat=43.46963,
        lon=-3.76573,
        start_time="10:00",
        end_time="18:00",
        max_height_m=60,
        in_ctr=True,
        ctr_floor_m=40,
        operator="Aerset STUDIO SL",
        operator_document="NIF B12345678",
        operator_registration="ESP.OP.12345678",
        pilot="Lucía Ortega Sanz",
        aircraft=(
            ("DJI Mini 3 Pro", "3YZBK5C00A1B2C", "ESP-UAS-0012", 249, "C0", "Catálogo Aerset"),
            ("DJI Avata 2", None, None, 410, None, "Del operador"),
        ),
        unverified_specs="el peso de DJI Avata 2",
        # El régimen sale de la aeronave MÁS PESADA del rodaje, igual que en la
        # ruta: aquí el DJI Avata 2 de 410 g, que consta sin marcado de clase, o
        # sea régimen transitorio. Los casos 10-12 mueven ese par para ver las
        # tres respuestas que este bloque puede dar.
        regime=cited_regime(410, None, marking_confirmed=False),
    )
    base.update(kw)
    return Context(**base)


#: Un trámite del MIR presentado, con su referencia tecleada a mano — que es lo
#: único que hay, porque la extensión no devuelve ningún acuse.
MIR_PRESENTADO = RecordedProcedure(
    rule_code="URBAN_INTERIOR",
    title="Comunicación previa al Ministerio del Interior",
    status=PermitRequestStatus.SUBMITTED,
    filed_on=date(2026, 9, 5),
    reference="EXP-2026-004512-MIR",
)

#: Y el mismo trámite anotado y sin presentar, que es el estado por defecto de la
#: fila que crea el motor. Los dos casos tienen que verse.
MIR_SIN_PRESENTAR = RecordedProcedure(
    rule_code="URBAN_INTERIOR",
    title="Comunicación previa al Ministerio del Interior",
    status=PermitRequestStatus.PENDING,
)


def con_constancia(ctx: Context, plan, *, tramites=(), pilots=()) -> Context:
    """Rellena «lo que consta presentado» sobre un contexto ya construido.

    Aparte y no dentro de `contexto()` porque necesita el PLAN, que cada caso
    calcula a su manera. `Contexto` es mutable a propósito para esto.
    """
    ctx.on_record = what_is_on_record(
        plan,
        procedures=tramites,
        operator_registration=ctx.operator_registration,
        other_operator="PRODUCTORA CANTÁBRICA SL" if ctx.foreign_operator else None,
        pilots=pilots,
        default_pilot=ctx.pilot,
    )
    return ctx


def _pdf_falso(pages: int) -> bytes:
    """Un PDF en blanco del número de páginas que haga falta.

    Basta para que el índice tenga a dónde apuntar y para que la paginación del
    pie cuente el documento entero, que es lo que se está revisando.
    """
    from reportlab.pdfgen import canvas as rl_canvas

    buffer = io.BytesIO()
    c = rl_canvas.Canvas(buffer, pagesize=(595.27, 841.89))
    for i in range(pages):
        c.setFont("Helvetica", 22)
        c.drawCentredString(297, 500, f"[ ORIGINAL DEL OPERADOR — hoja {i + 1} ]")
        c.showPage()
    c.save()
    return buffer.getvalue()


def anexos_de(plan, *, rotos: set[str] = frozenset()) -> list[Annex]:
    salida = []
    for assessed in plan.attached:
        if assessed.document.id in rotos:
            salida.append(Annex(assessed, None, 0, "el fichero no se ha podido leer del almacén"))
        else:
            salida.append(Annex(assessed, _pdf_falso(2), 2))
    return salida


def caso_completo():
    ctx_motor = ShootContext(environment=Environment.RURAL)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS[:3], RODAJE)
    ctx = contexto(environment="Rural", in_ctr=False, ctr_floor_m=None)
    return con_constancia(ctx, plan), plan, anexos_de(plan)


def caso_sin_carencias():
    """The green cover, which had never been generated and therefore never read.

    Every other case ends in the red or the ink verdict, so the one branch that
    says the paperwork is covered was the only label nobody could look at — and
    it was the one that said «Todo en regla» until issue #223. A case that is
    not here is never reviewed, which is what this file's header says.
    """
    ctx_motor = ShootContext(environment=Environment.RURAL)
    documentos = [
        *DOCUMENTOS[:3],
        document(
            id="a2",
            kind="PILOT_COMPETENCE_A2",
            title="Competencia A2",
            filename="a2.pdf",
            expires_on=date(2028, 5, 1),
        ),
    ]
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), documentos, RODAJE)
    ctx = contexto(environment="Rural", in_ctr=False, ctr_floor_m=None)
    return con_constancia(ctx, plan), plan, anexos_de(plan)


def caso_declaracion_sts():
    """La declaración operacional presentada, y lo que NO acredita (issue #232).

    Es el único caso en el que se imprime un `caveat`, así que sin esta entrada
    esa línea no la lee nadie — que es literalmente la regla de la cabecera de
    este fichero, y la misma por la que la portada verde de #223 pasó meses sin
    generarse. Urbano y 900 g para que `SPECIFIC_CATEGORY_DECL` dispare, con la
    declaración archivada para que el requisito salga CUBIERTO: el aviso tiene
    que verse justo ahí, en gris y debajo del papel que sí entra, y no entre las
    carencias.
    """
    ctx_motor = ShootContext(environment=Environment.URBAN, max_drone_weight_g=900)
    documentos = [
        *DOCUMENTOS[:3],
        document(
            id="sts",
            category="FLIGHT_PERMIT",
            kind="STS_ES_01",
            title="Declaración operacional STS-ES-01",
            filename="sts-es-01.pdf",
            expires_on=date(2028, 3, 1),
        ),
    ]
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), documentos, RODAJE)
    return con_constancia(contexto(), plan, tramites=[MIR_PRESENTADO]), plan, anexos_de(plan)


def caso_con_carencias():
    ctx_motor = ShootContext(environment=Environment.URBAN, in_ctr=True)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS, RODAJE)
    ctx = con_constancia(contexto(), plan, tramites=[MIR_SIN_PRESENTAR])
    return ctx, plan, anexos_de(plan, rotos={"tit"})


def caso_bloqueado():
    ctx_motor = ShootContext(environment=Environment.URBAN, unmarked_drone_over_250g=True)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS, RODAJE)
    return con_constancia(contexto(), plan), plan, anexos_de(plan)


def caso_vacio():
    """El rodaje pelado: sin piloto, sin operador, sin aeronaves y sin un solo
    papel. Es el caso que tiene que salir HONESTO —huecos a la vista— y sobre
    todo el que no puede reventar."""
    ctx_motor = ShootContext(environment=Environment.RURAL)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), [], RODAJE)
    ctx = contexto(
        project="Rodaje sin datos",
        location="Sin localización registrada",
        environment="Rural",
        lat=None,
        lon=None,
        start_time=None,
        end_time=None,
        max_height_m=None,
        in_ctr=False,
        ctr_floor_m=None,
        operator=None,
        operator_document=None,
        operator_registration=None,
        pilot=None,
        aircraft=(),
        unverified_specs=None,
        # Sin aeronaves no hay régimen que nombrar, y el manual imprime el
        # hueco. Es el caso que la ruta produce con `_regimen_del_rodaje`
        # devolviendo `None`.
        regime=None,
    )
    return con_constancia(ctx, plan), plan, []


def caso_titulo_largo():
    """Un nombre de proyecto que no cabe: comprueba que el titular parte, que el
    pie recorta y que el descargo de la cubierta no se sube encima."""
    ctx_motor = ShootContext(environment=Environment.RURAL, is_night=True)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS[:3], RODAJE)
    ctx = contexto(
        project=(
            "Documental sobre la transformación del frente marítimo de la bahía "
            "de Santander y su puerto pesquero"
        ),
        environment="Costero",
        is_night=True,
        in_ctr=False,
        ctr_floor_m=None,
    )
    return con_constancia(ctx, plan), plan, anexos_de(plan)


# --- La tripulación (issue #114) ----------------------------------------------

ANA = ShootPilot(id="p-ana", name="Ana Ruiz Solana")
BRUNO = ShootPilot(id="p-bruno", name="Bruno Sáez Ortiz")

TRIPULACION = (
    CrewOnShoot(
        role_label="Piloto",
        name="Ana Ruiz Solana",
        is_pilot=True,
        document="DNI 12345678Z",
        signs=True,
        competence="A2-ES-0099231",
    ),
    CrewOnShoot(
        role_label="Piloto",
        name="Bruno Sáez Ortiz",
        is_pilot=True,
        document="DNI 87654321X",
        competence="A1A3-ES-0044120",
    ),
    CrewOnShoot(
        role_label="Observador",
        name="Clara Iglesias Peña",
        is_pilot=False,
        document="NIE X1234567L",
    ),
)

DOCUMENTOS_TRIPULACION = [
    document(
        id="reg",
        kind="OPERATOR_REGISTRATION",
        title="Registro de operador UAS",
        filename="AESAPIPAUAS0000N4A5E0RI7DB28DA_DPI.pdf",
        expires_on=date(2029, 7, 8),
    ),
    document(id="seg", title="Póliza RC 2026", expires_on=date(2027, 3, 31)),
    document(
        id="a2-ana",
        kind="PILOT_COMPETENCE_A2",
        title="Competencia A2 — Ana Ruiz",
        filename="a2-ana.pdf",
        expires_on=date(2029, 5, 1),
        crew_member_id="p-ana",
    ),
    document(
        id="a13-suelto",
        kind="PILOT_TRAINING_A1_A3",
        title="Formación A1/A3 (sin asignar)",
        filename="a1a3.pdf",
        expires_on=None,
    ),
]


def caso_tripulacion():
    """Dos pilotos y un observador, y el hueco que solo se ve por persona.

    Ana tiene su A2; Bruno vuela el mismo día y no tiene ninguna titulación a su
    nombre, así que la carencia LO NOMBRA. Y hay una formación A1/A3 archivada
    sin persona: en vigor, y sin acreditar a ninguno de los dos.
    """
    ctx_motor = ShootContext(environment=Environment.RURAL)
    plan = build_plan(
        evaluate(ctx_motor, CATALOGO, RODAJE),
        DOCUMENTOS_TRIPULACION,
        RODAJE,
        pilots=(ANA, BRUNO),
    )
    ctx = contexto(
        environment="Rural",
        in_ctr=False,
        ctr_floor_m=None,
        crew=TRIPULACION,
    )
    return con_constancia(ctx, plan, pilots=(ANA, BRUNO)), plan, anexos_de(plan)


def caso_operador_ajeno():
    """Se vuela bajo el número de otro operador.

    Cambia quién responde ante la autoridad, así que el registro archivado —el
    del titular de la cuenta— no ampara este vuelo y no se anexa. La hoja dice
    las dos cosas: bajo quién se vuela y quién es el titular de la cuenta.
    """
    ctx_motor = ShootContext(environment=Environment.RURAL)
    plan = build_plan(
        evaluate(ctx_motor, CATALOGO, RODAJE),
        DOCUMENTOS_TRIPULACION,
        RODAJE,
        pilots=(ANA,),
        foreign_operator="PRODUCTORA CANTÁBRICA SL",
    )
    ctx = contexto(
        environment="Rural",
        in_ctr=False,
        ctr_floor_m=None,
        operator="PRODUCTORA CANTÁBRICA SL",
        operator_document="NIF B39000111",
        operator_registration="ESP.OP.7788990",
        foreign_operator=True,
        account_holder="Aerset STUDIO SL",
        crew=TRIPULACION[:1],
    )
    return con_constancia(ctx, plan, pilots=(ANA,)), plan, anexos_de(plan)


# --- El régimen citado (issue #235) -------------------------------------------
#
# Las TRES respuestas que puede dar el bloque nuevo, cada una en su caso, porque
# un caso que no está aquí no lo revisa nadie. La diferencia entre la primera y
# la tercera es una sola columna de la base —`class_label_confirmed_at`— y cambia
# el régimen entero que se imprime: es exactamente lo que hay que poder ver de un
# vistazo antes de darlo por bueno.


def caso_regimen_c0_confirmado():
    """C0 con la etiqueta CONFIRMADA sobre el aparato, y el MIR presentado.

    Es el caso en el que el manual sí afirma un régimen de clase: hay una
    etiqueta y alguien ha dicho que está pegada. Urbano para que dispare la
    comunicación al Ministerio, con su trámite anotado y su referencia, para ver
    las dos mitades de la frase de la issue en la misma hoja.
    """
    ctx_motor = ShootContext(environment=Environment.URBAN, max_drone_weight_g=249)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS[:3], RODAJE)
    ctx = contexto(
        aircraft=(
            ("DJI Mini 4 Pro", "3YZBK5C00A1B2C", "ESP-UAS-0012", 249, "C0", "Catálogo Aerset"),
        ),
        unverified_specs=None,
        regime=cited_regime(249, "C0", marking_confirmed=True),
    )
    return con_constancia(ctx, plan, tramites=[MIR_PRESENTADO]), plan, anexos_de(plan)


def caso_regimen_legacy():
    """Sin marcado de clase: el régimen es el transitorio del artículo 20.

    900 g y nocturno, así que además se ve la sección de «lo que la norma no
    exige» con la nota verificada del catálogo debajo — las dos secciones nuevas
    que hablan de la norma, juntas.
    """
    ctx_motor = ShootContext(environment=Environment.RURAL, max_drone_weight_g=900, is_night=True)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS[:3], RODAJE)
    ctx = contexto(
        environment="Rural",
        in_ctr=False,
        ctr_floor_m=None,
        is_night=True,
        aircraft=(("Dron antiguo sin marcar", "SN-0001", None, 900, "LEGACY", "Del operador"),),
        unverified_specs="el peso de Dron antiguo sin marcar",
        regime=cited_regime(900, "LEGACY", marking_confirmed=False),
    )
    return con_constancia(ctx, plan), plan, anexos_de(plan)


def caso_regimen_sin_confirmar():
    """UN C2 anotado y SIN confirmar, que es el caso de la #232 llegando al papel.

    La fila del inventario dice C2 —heredado del catálogo, que describe la
    producción actual de ese modelo y no esta unidad— y nadie ha confirmado la
    etiqueta. El manual NO afirma A2: cae al transitorio, lo dice y nombra la
    acción que lo cierra. Con el MIR anotado y sin presentar, para ver el hueco
    del bloque de constancia al lado.
    """
    ctx_motor = ShootContext(environment=Environment.URBAN, max_drone_weight_g=1800)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS[:3], RODAJE)
    ctx = contexto(
        aircraft=(("DJI Mavic 3 Classic", "3ZNBK5C00A9Q1", None, 1800, "C2", "Del operador"),),
        unverified_specs=None,
        regime=cited_regime(1800, "C2", marking_confirmed=False),
    )
    return con_constancia(ctx, plan, tramites=[MIR_SIN_PRESENTAR]), plan, anexos_de(plan)


def caso_zonas_atravesadas():
    """El rodaje que HEREDA las áreas de su localización (oleada 65c).

    Dos zonas con coberturas distintas del ÁREA de operación —una que la roza y
    otra que la cubre casi entera— para ver que el porcentaje y la palabra dicen
    cosas distintas y que la banda no es adorno: un 3 % y un 91 % con la misma
    frase debajo serían la misma línea leída dos veces.
    """
    ctx_motor = ShootContext(environment=Environment.RURAL, max_drone_weight_g=900)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS[:3], RODAJE)
    ctx = contexto(
        environment="Rural",
        crossed_zones=(
            ZoneOnPaper(
                name="CTR SANTANDER",
                coverage=0.9137,
                band="whole",
                limits="0 m AGL - 60 m AGL",
            ),
            ZoneOnPaper(name="ES-Z-0042 Marismas", coverage=0.0312, band="edge", limits=None),
        ),
    )
    return con_constancia(ctx, plan), plan, anexos_de(plan)


def caso_zonas_sin_areas():
    """La localización no tiene áreas dibujadas, que es el estado ORDINARIO.

    Toda localización anterior a #260 se sigue valorando por su punto, y el papel
    lo dice en vez de dejar un hueco — un hueco ahí se lee como lo único que este
    producto no dice nunca, que es que el vuelo está despejado.
    """
    ctx_motor = ShootContext(environment=Environment.RURAL, max_drone_weight_g=900)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS[:3], RODAJE)
    return con_constancia(contexto(environment="Rural"), plan), plan, anexos_de(plan)


def caso_zonas_sin_respuesta():
    """No se pudo cruzar: ENAIRE oscuro el día de generar el manual.

    Es la tercera frase y no la segunda: «no hemos podido preguntar» y «no hay
    áreas que cruzar» son dos cosas distintas, y el papel las separa porque quien
    lo lee decide distinto con cada una.
    """
    ctx_motor = ShootContext(environment=Environment.RURAL, max_drone_weight_g=900)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS[:3], RODAJE)
    ctx = contexto(environment="Rural", zones_available=False)
    return con_constancia(ctx, plan), plan, anexos_de(plan)


def caso_poliza_de_otra_aeronave():
    """Una póliza que NOMBRA aeronaves, y ninguna vuela este rodaje (issue #302).

    La flota tiene dos pólizas: la de la aeronave que vuela (`dron-a`) y otra que
    nombra solo el `dron-b`, que se ha quedado en casa. La primera entra; la
    segunda no se anexa y sale en su propia sección en gris, con la acción que lo
    arregla. Sin este caso esa sección no la lee nadie antes de imprimirse.
    """
    ctx_motor = ShootContext(environment=Environment.RURAL)
    documentos = [
        *DOCUMENTOS[:2],
        document(
            id="seg-a",
            title="Póliza RC flota — Mini 3 Pro",
            expires_on=date(2027, 3, 31),
            named_equipment_ids=("dron-a",),
        ),
        document(
            id="seg-b",
            title="Póliza casco — Inspire 2",
            filename="poliza-inspire.pdf",
            expires_on=date(2027, 6, 30),
            named_equipment_ids=("dron-b",),
        ),
    ]
    plan = build_plan(
        evaluate(ctx_motor, CATALOGO, RODAJE), documentos, RODAJE, equipment_ids=["dron-a"]
    )
    ctx = contexto(environment="Rural", in_ctr=False, ctr_floor_m=None)
    return con_constancia(ctx, plan), plan, anexos_de(plan)


def case_mobile_connectivity():
    """The crew said it needs a network on site (issue #305).

    The manual reminds the pilot to check it there, with the ministry's map and
    what that map is — the operators' declared coverage, at ground level. The
    ink bar and not the red one: nothing here stops anybody flying. Without this
    case the block is never read before it is printed.
    """
    ctx_motor = ShootContext(environment=Environment.RURAL, max_drone_weight_g=900)
    plan = build_plan(evaluate(ctx_motor, CATALOGO, RODAJE), DOCUMENTOS[:3], RODAJE)
    ctx = contexto(
        environment="Rural",
        connectivity_needs=(ConnectivityNeed.NETWORK_RTK, ConnectivityNeed.LIVE_STREAM),
    )
    return con_constancia(ctx, plan), plan, anexos_de(plan)


CASOS = {
    "01-completo": caso_completo,
    "02-sin-carencias": caso_sin_carencias,
    "03-carencias": caso_con_carencias,
    "04-bloqueado": caso_bloqueado,
    "05-vacio": caso_vacio,
    "06-titulo-largo": caso_titulo_largo,
    "07-tripulacion": caso_tripulacion,
    "08-operador-ajeno": caso_operador_ajeno,
    "09-declaracion-sts": caso_declaracion_sts,
    "10-regimen-c0-confirmado": caso_regimen_c0_confirmado,
    "11-regimen-legacy": caso_regimen_legacy,
    "12-regimen-sin-confirmar": caso_regimen_sin_confirmar,
    "13-zonas-atravesadas": caso_zonas_atravesadas,
    "14-zonas-sin-areas": caso_zonas_sin_areas,
    "15-zonas-sin-respuesta": caso_zonas_sin_respuesta,
    "16-poliza-de-otra-aeronave": caso_poliza_de_otra_aeronave,
    "17-conectividad-movil": case_mobile_connectivity,
}


def main() -> None:
    destino = Path(sys.argv[1] if len(sys.argv) > 1 else ".dossier-preview")
    destino.mkdir(parents=True, exist_ok=True)
    for name, fabrica in CASOS.items():
        ctx, plan, anexos = fabrica()
        pdf = compose(ctx, plan, anexos)
        fichero = destino / f"dossier-{name}.pdf"
        fichero.write_bytes(pdf)
        print(f"{fichero}  {len(pdf):>8,} bytes")


if __name__ == "__main__":
    main()
