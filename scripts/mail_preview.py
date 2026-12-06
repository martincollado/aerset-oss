# SPDX-License-Identifier: AGPL-3.0-or-later
"""Escribe a disco el HTML de todos los correos, con datos de ejemplo.

    uv run python scripts/mail_preview.py            # -> .mail-preview/
    uv run python scripts/mail_preview.py /tmp/mails # -> donde le digas

## Por qué existe esto

Solo producción envía de verdad: `MAIL_BACKEND` es `console` en local y **también
en stg** (`infra/kustomize/overlays/stg/kustomization.yaml`), y el backend de
consola vuelca `body[:400]` — el texto plano, nunca el HTML. Así que hasta ahora
no había ningún sitio donde mirar cómo queda un correo antes de que lo reciba un
cliente: o lo mandabas desde producción, o no lo veías.

Esto lo resuelve por el lado barato. No manda nada, no toca la base de datos y no
necesita credenciales.

## Lo que esto NO prueba

Que se vea bien en un cliente de correo. Gmail, Outlook y Apple Mail reescriben,
recortan y invierten el HTML cada uno a su manera, y un navegador no hace nada de
eso. Esto sirve para maquetar y para revisar la copia; la verificación de verdad
es mandarlo a buzones de prueba en claro y en oscuro.

Para ver el modo oscuro en el navegador basta con cambiar el tema del sistema: la
plantilla lleva su `@media (prefers-color-scheme: dark)` y el navegador sí la
respeta. Se abre además un `index.html` con todos los correos enlazados.

## Los correos del back office

Ya no están aquí: sus tres constructores (invitación, respuesta de soporte y
respuesta de contacto) viven en `martincollado/backoffice`, que los previsualiza.

## Añadir un correo nuevo

Una entrada más en `CASOS`. Si el correo no aparece aquí, no se revisa.
"""

from __future__ import annotations

import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from aerset_cloud.routes.billing import (
    build_payment_failed_email,
    build_trial_ending_email,
    payment_failed_copy,
    trial_end_copy,
)
from aerset_cloud.stripe_money import Charge, charge_for
from aerset_worker.jobs.document_expiry import ExpiryNotice, build_document_expiry_email
from aerset_worker.jobs.job_alert_sweep import AlertMatch, build_job_alert_email
from aerset_worker.jobs.notice_mail import build_notice_email
from aerset_worker.jobs.watchdog import Alert, build_platform_alert_email

from aerset_api.routes.contacto import build_contact_summary_email
from aerset_api.routes.invitations import build_team_invite_email
from aerset_api.routes.waitlist import build_waitlist_confirm_email
from aerset_domain.language import DEFAULT_LOCALE, Locale
from aerset_domain.mail import Message

HOY = date(2026, 8, 11)
ESTUDIO = "https://aerset.com"
#: El panel de operación, a donde apunta el botón del aviso de plataforma.
PANEL = "https://backoffice.operator.example.com"


def _caducidad(*, dias: int, titulo: str, choque: date | None) -> ExpiryNotice:
    vence = HOY + timedelta(days=dias)
    if choque:
        cuerpo = (
            f"Caduca el {vence:%d/%m/%Y} y no cubre el rodaje del {choque:%d/%m/%Y}. "
            "Renuévalo antes o el rodaje se queda sin cobertura."
        )
        severidad = "CRITICAL"
    elif dias < 0:
        cuerpo = f"Caducó el {vence:%d/%m/%Y}."
        severidad = "CRITICAL"
    else:
        cuerpo = f"Caduca el {vence:%d/%m/%Y}, en {dias} días."
        severidad = "WARN"
    return ExpiryNotice(
        tenant_id="org_demo",
        title=titulo,
        body=cuerpo,
        expires_on=vence,
        days_left=dias,
        severity=severidad,
        clash=choque,
    )


def _suscripcion(
    cents: int,
    *,
    interval: str = "month",
    tax: str = "exclusive",
    cupon: str | None = None,
) -> dict:
    """Una suscripción de Stripe con la forma que devuelve la API de verdad.

    Con su `unit_amount`, su `recurring`, su `tax_behavior` y —lo que importa—
    el descuento POR REFERENCIA (`source.coupon`), que es donde ya se falló una
    vez al suponer que el cupón venía dentro.
    """
    suscripcion: dict = {
        "id": "sub_preview",
        "items": {
            "data": [
                {
                    "quantity": 1,
                    "price": {
                        "unit_amount": cents,
                        "currency": "eur",
                        "recurring": {"interval": interval, "interval_count": 1},
                        "tax_behavior": tax,
                    },
                }
            ]
        },
    }
    if cupon:
        suscripcion["discounts"] = [{"source": {"type": "coupon", "coupon": cupon}}]
    return suscripcion


#: Los cupones de los ejemplos. `forever` es dinero que no se cobrará nunca —el
#: caso real de producción—; `repeating` es un precio futuro que hay que anunciar.
CUPONES = {
    "CORTESIA": {"id": "CORTESIA", "percent_off": 100, "duration": "forever"},
    "LANZAMIENTO": {"id": "LANZAMIENTO", "percent_off": 50, "duration": "repeating"},
}


def _prueba(
    *,
    plan_name: str,
    when: str | None,
    has_card: bool,
    charge: Charge | None,
    locale: Locale = DEFAULT_LOCALE,
) -> Message:
    """El correo de fin de prueba tal y como sale del código, no transcrito.

    La copia la escribe `trial_end_copy`, igual que en el webhook. Antes
    estaba copiada a mano aquí, así que la vista previa podía enseñar un texto
    que el producto ya no mandaba — y este es justo el correo cuyo texto acaba de
    cambiar (issue #144).

    **Y el idioma entra por los DOS sitios** (issue #226): por `trial_end_copy`,
    que escribe el titular y el cuerpo, y por el constructor, que escribe el
    marco. Pasárselo solo a uno da un correo con la mitad de cada, que es
    exactamente lo que esta vista previa tiene que dejar ver.
    """
    copy = trial_end_copy(
        plan_name=plan_name, when=when, has_card=has_card, charge=charge, locale=locale
    )
    return build_trial_ending_email(
        to="operadora@example.com",
        locale=locale,
        plan_name=plan_name,
        severity=copy.severity,
        title=copy.title,
        body=copy.body,
        when=when,
        after=copy.after,
        has_card=has_card,
        manage_url=f"{ESTUDIO}/studio/ajustes",
    )


def _impago(*, plan_name: str, charge: Charge | None, locale: Locale = DEFAULT_LOCALE) -> Message:
    """El aviso de recibo devuelto, generado y no transcrito (issue #168, H3).

    Misma disciplina que `_prueba`: la copia la escribe `payment_failed_copy`, que es
    la misma función que redacta la notificación in-app del webhook. Con el texto
    copiado a mano aquí, la vista previa podría enseñar un correo que el producto
    ya no manda, justo el día que ese texto cambia.
    """
    copy = payment_failed_copy(plan_name=plan_name, charge=charge, locale=locale)
    return build_payment_failed_email(
        to="operadora@example.com",
        locale=locale,
        plan_name=plan_name,
        title=copy.title,
        body=copy.body,
        amount=copy.after,
        manage_url=f"{ESTUDIO}/studio/ajustes",
    )


#: Cada caso es un correo que la plataforma manda de verdad, en la variante que
#: más fácil es romper. Los siete que existen hoy son exactamente estos:
#: invitación a la beta, caducidad de documento, fin de prueba, respuesta de
#: soporte, el aviso de plataforma —este a NOSOTROS y no a un cliente (issue
#: #93)—, la confirmación de la lista de espera (issue #155), el único que va a
#: alguien que todavía no es cliente, y la invitación de equipo (issue #60), el
#: único que no mandamos nosotros sino un cliente.
CASOS: dict[str, Message] = {
    "03-caducidad-una": build_document_expiry_email(
        to="operadora@example.com",
        notices=[_caducidad(dias=6, titulo="Seguro RC · Cobertura UAS", choque=None)],
        studio_url=ESTUDIO,
    ),
    "04-caducidad-choque-rodaje": build_document_expiry_email(
        to="operadora@example.com",
        notices=[
            _caducidad(
                dias=4,
                titulo="Seguro RC · Cobertura UAS",
                choque=HOY + timedelta(days=20),
            )
        ],
        studio_url=ESTUDIO,
    ),
    "05-caducidad-varias": build_document_expiry_email(
        to="operadora@example.com",
        notices=[
            _caducidad(dias=4, titulo="Seguro RC · Cobertura UAS", choque=HOY + timedelta(days=20)),
            _caducidad(dias=6, titulo="Certificado A2 · Piloto", choque=None),
            _caducidad(dias=-2, titulo="Registro de operador AESA", choque=None),
        ],
        studio_url=ESTUDIO,
    ),
    # Sin URL del estudio: el worker todavía no la tiene configurada, así que
    # esta es la variante que sale HOY en producción. Se revisa a propósito.
    "06-caducidad-sin-enlace": build_document_expiry_email(
        to="operadora@example.com",
        notices=[_caducidad(dias=6, titulo="Certificado A2 · Piloto", choque=None)],
    ),
    "07-prueba-con-tarjeta": _prueba(
        plan_name="Estudio",
        when="18/08/2026",
        has_card=True,
        charge=charge_for(_suscripcion(3900), {}),
    ),
    "08-prueba-sin-tarjeta": _prueba(
        plan_name="Estudio",
        when="18/08/2026",
        has_card=False,
        charge=None,
    ),
    # Sin fecha: Stripe no siempre manda `trial_end`. Un correo feo es
    # aceptable; una excepción dentro del webhook no lo es.
    "09-prueba-sin-fecha": _prueba(
        plan_name="Piloto",
        when=None,
        has_card=False,
        charge=None,
    ),
    # **El caso de producción**: un EXPERT con una cortesía perpetua del 100%.
    # Este correo le prometía 99 € al mes a quien paga cero (issue #144).
    "10-prueba-cortesia-perpetua": _prueba(
        plan_name="Productora",
        when="18/08/2026",
        has_card=True,
        charge=charge_for(_suscripcion(9900, cupon="CORTESIA"), CUPONES),
    ),
    # Un descuento que se acaba: el importe de hoy y el de después, los dos.
    # Decir solo el primero convierte el correo en la sorpresa de dentro de tres
    # meses.
    "11-prueba-descuento-temporal": _prueba(
        plan_name="Estudio",
        when="18/08/2026",
        has_card=True,
        charge=charge_for(_suscripcion(3900, cupon="LANZAMIENTO"), CUPONES),
    ),
    # Anual: el intervalo lo pone la Price. Antes esto salía como «390 € al mes».
    "12-prueba-anual": _prueba(
        plan_name="Estudio",
        when="18/08/2026",
        has_card=True,
        charge=charge_for(_suscripcion(39000, interval="year"), {}),
    ),
    # **Stripe no contesta.** El correo sale SIN cifra y manda al portal. Es la
    # variante que hay que mirar con más calma: es la que garantiza que un fallo
    # de red no se convierta en un importe inventado.
    "13-prueba-sin-importe": _prueba(
        plan_name="Estudio",
        when="18/08/2026",
        has_card=True,
        charge=None,
    ),
    # La respuesta de soporte lleva el texto DENTRO, así que la variante que hay
    # que mirar es la de varios párrafos: es donde se ve si los saltos de línea
    # que escribió quien contesta sobreviven al HTML.
    # Sin dirección de soporte: el remitente es `no-reply@`, así que la frase
    # «responde a este correo» y la cabecera `Reply-To` desaparecen JUNTAS.
    # --- El aviso de plataforma (issue #93) ---------------------------------
    # El único que no va a un cliente. Se mira aquí por lo mismo que los demás:
    # `MAIL_BACKEND` es `console` en local Y en stg, y la consola solo escribe
    # la parte de texto, así que sin esto no había dónde revisar el HTML de un
    # correo que, cuando salga de verdad, será a las tres de la mañana.
    #
    # Los datos son los de la issue #128 tal cual ocurrió: el barrido reventando
    # por una dependencia que faltaba, seis noches seguidas, sin avisar a nadie.
    "16-aviso-plataforma": build_platform_alert_email(
        to="owner@example.com",
        alerts=[
            Alert(
                key="job_failing:storage_sweep",
                severity="CRITICAL",
                title="«storage_sweep» falla desde hace 2 ejecuciones",
                body=(
                    "Última: 11/08/2026 05:30 UTC. RuntimeError: STORAGE_BACKEND=gcs "
                    "necesita google-cloud-storage instalado"
                ),
                what_to_look_at='{namespace="aerset"} job_id:="storage_sweep" | sort by (_time desc)',
            ),
            Alert(
                key="job_stuck:412",
                severity="WARN",
                title="«margin_report» lleva sin cerrar desde 11/08 05:15 UTC",
                body=(
                    "La fila de `job_runs` sigue en «running». O el proceso murió a "
                    "mitad, o el cierre no se pudo escribir (issue #126)."
                ),
                what_to_look_at='{namespace="aerset"} run_id:=412',
            ),
        ],
        environment="pro",
        panel_url=PANEL,
    ),
    # Un aviso solo, sin panel al que mandar: es como sale hoy en stg, donde
    # `BACKOFFICE_URL` no está puesta. Sin botón, y el texto sigue diciendo qué
    # mirar — que es lo que hace que el correo valga aunque no haya enlace.
    "17-aviso-plataforma-sin-panel": build_platform_alert_email(
        to="owner@example.com",
        alerts=[
            Alert(
                key="job_silent:document_expiry",
                severity="CRITICAL",
                title="«document_expiry» lleva más de 26 h sin terminar bien",
                body="Última ejecución correcta: nunca.",
                what_to_look_at='{namespace="aerset"} job_id:="document_expiry"',
            )
        ],
        environment="stg",
        panel_url="",
    ),
    # --- La lista de espera (issue #155) ------------------------------------
    # El único correo que va a alguien que NO es cliente, y por tanto el único
    # que puede estar leyendo una persona que no pidió nada: cualquiera puede
    # escribir la dirección de otro en un formulario público. Aquí se mira sobre
    # todo la letra pequeña del final, que es la que le dice a ese lector que no
    # tiene que hacer nada y le da el botón para salir.
    "18-lista-de-espera": build_waitlist_confirm_email(
        to="operadora@example.com",
        confirm_url=f"{ESTUDIO}/lista-de-espera/confirmar?t=Yk8s3nQ2wVb1pR7t",
        unsubscribe_url=f"{ESTUDIO}/lista-de-espera/baja?t=Lm4x9tZ0cKd6hJ2s",
    ),
    # --- La invitación de equipo (issue #60) --------------------------------
    # El séptimo, y el primero que NO mandamos nosotros: lo manda un cliente a
    # alguien que probablemente no nos conoce. Lo que hay que mirar aquí es el
    # orden de lectura — el nombre del estudio antes que nuestra marca — y que
    # `Reply-To` sea quien invita y no `no-reply@`.
    "19-invitacion-equipo": build_team_invite_email(
        to="segundo.piloto@example.com",
        studio="AGL Films",
        role="member",
        accept_url=f"{ESTUDIO}/invitacion/0198e0b4-1f2b-7a10-9c3d-2f4a5b6c7d8e",
        inviter_email="ana@example.com",
        expires="14/08/2026 09:30 UTC",
    ),
    # Sin quien invita y sin caducidad: es lo que sale si el inviter ya no
    # existe. El correo pierde la fila, pierde el `Reply-To` y **cambia la
    # letra pequeña**, porque «responde a este correo» sin nadie al otro lado
    # es la mentira que ya costó una tarde en el correo de la beta.
    "20-invitacion-equipo-sin-remitente": build_team_invite_email(
        to="segundo.piloto@example.com",
        studio="AGL Films",
        role="admin",
        accept_url=f"{ESTUDIO}/invitacion/0198e0b4-1f2b-7a10-9c3d-2f4a5b6c7d8e",
    ),
    # --- Contacto (issue #216) ----------------------------------------------
    # El resumen con el botón de validar. Va al REMITENTE y nunca a nosotros,
    # así que —como el de la lista de espera— lo tiene que poder leer alguien
    # que no ha escrito nada: aquí se mira sobre todo el bloque del mensaje
    # citado (que sus párrafos sobrevivan) y la letra pequeña del final, que es
    # la que le dice a ese segundo lector que no tiene que hacer NADA.
    "21-contacto-resumen": build_contact_summary_email(
        to="ana@productora.example.com",
        name="Ana García",
        message=(
            "Hola:\n\n"
            "Estamos montando el papeleo de un rodaje en Cabárceno y no consigo "
            "asociar un cliente a un rodaje que ya estaba creado. ¿Se puede?\n\n"
            "Gracias."
        ),
        validate_url=f"{ESTUDIO}/contacto/validar?t=Yk8s3nQ2wVb1pR7t",
    ),
    # La respuesta, con el texto DENTRO y la pregunta citada debajo. La cita no
    # es adorno: entre lo uno y lo otro pueden pasar días, y ese mensaje salió
    # de un formulario, no de la bandeja de enviados de nadie.
    # Sin buzón de soporte configurado: desaparecen JUNTAS la cabecera
    # `Reply-To` y la frase «responde a este correo», y el correo dice la otra
    # salida. Es la variante que hay que mirar, porque es la que hoy sale de un
    # entorno sin `SUPPORT_EMAIL`.
    # --- El recibo devuelto (issue #168, H3) --------------------------------
    # El décimo correo. Se mira sobre todo el `callout`: es el único aviso de
    # cobro que pide hacer algo, y lo que hay que comprobar es que dice también
    # lo que NO pasa — el estudio sigue funcionando, no se ha perdido nada.
    "24-impago": _impago(
        plan_name="Estudio",
        charge=charge_for(_suscripcion(2900), {}),
    ),
    # **Sin importe**, que es lo que sale cuando Stripe no contesta o cuando hay
    # un cupón que no se ha podido resolver. La fila desaparece en vez de
    # pintarse vacía y no se inventa ninguna cifra (issue #144).
    "25-impago-sin-importe": _impago(plan_name="Productora", charge=None),
    # --- Los NUEVE correos de cliente en inglés (issue #226) ----------------
    #
    # El `26` lleva aquí desde la fase del cable y ha cambiado de significado, que
    # es justo lo que tenía que pasar: entonces era el MISMO correo que el `03`
    # byte a byte —el catálogo solo tenía castellano, así que `mail_locale('en')`
    # contestaba `es`— y se enseñaba para que quien mirara los dos ficheros y los
    # encontrara idénticos viera el cable montado y la traducción todavía sin
    # escribir. Hoy ese `diff` sale lleno, y eso es lo que dice que hay un
    # catálogo. Sigue copiado del `03` argumento por argumento —la dirección
    # incluida— para que los dos sigan siendo comparables y no «parecidos».
    #
    # Y detrás van los otros ocho, uno por correo, en la variante que más fácil
    # es dejar a medias. **Lo que hay que mirar en estas nueve** no es la
    # maquetación —es la misma— sino que no quede ni una frase castellana dentro:
    # el pie del marco, la frase que el aviso de caducidad saca de la base, el
    # texto que `trial_end_copy` escribe para el panel y el «al mes, más IVA» que
    # cuelga de la cifra eran cuatro sitios donde el castellano se colaba sin que
    # nada fallara.
    "26-caducidad-idioma-en": build_document_expiry_email(
        to="operadora@example.com",
        notices=[_caducidad(dias=6, titulo="Seguro RC · Cobertura UAS", choque=None)],
        studio_url=ESTUDIO,
        locale="en",
    ),
    # Varias caducidades y un choque con un rodaje reservado: es la variante con
    # `callout`, lista y plural, o sea donde más frases hay que rehacer.
    "28-caducidad-varias-en": build_document_expiry_email(
        to="operadora@example.com",
        notices=[
            _caducidad(dias=4, titulo="Seguro RC · Cobertura UAS", choque=HOY + timedelta(days=20)),
            _caducidad(dias=6, titulo="Certificado A2 · Piloto", choque=None),
            _caducidad(dias=-2, titulo="Registro de operador AESA", choque=None),
        ],
        studio_url=ESTUDIO,
        locale="en",
    ),
    # **El caso de la cifra**: el importe no se traduce y las palabras que lo
    # rodean sí. Aquí se ve «39 € per month, plus VAT» — el euro escrito a la
    # española a propósito (ver `MoneyMessages`), la frase en inglés.
    "29-prueba-con-tarjeta-en": _prueba(
        plan_name="Estudio",
        when="18/08/2026",
        has_card=True,
        charge=charge_for(_suscripcion(3900), {}),
        locale="en",
    ),
    # Sin tarjeta: el único aviso antes de que la suscripción se cancele sola.
    "30-prueba-sin-tarjeta-en": _prueba(
        plan_name="Estudio",
        when="18/08/2026",
        has_card=False,
        charge=None,
        locale="en",
    ),
    "32-lista-de-espera-en": build_waitlist_confirm_email(
        to="operadora@example.com",
        confirm_url=f"{ESTUDIO}/lista-de-espera/confirmar?t=Yk8s3nQ2wVb1pR7t",
        unsubscribe_url=f"{ESTUDIO}/lista-de-espera/baja?t=Lm4x9tZ0cKd6hJ2s",
        locale="en",
    ),
    # El nombre del estudio no se traduce y el rótulo del papel sí.
    "33-invitacion-equipo-en": build_team_invite_email(
        to="segundo.piloto@example.com",
        studio="AGL Films",
        role="member",
        accept_url=f"{ESTUDIO}/invitacion/0198e0b4-1f2b-7a10-9c3d-2f4a5b6c7d8e",
        inviter_email="ana@example.com",
        expires="14/08/2026 09:30 UTC",
        locale="en",
    ),
    "34-contacto-resumen-en": build_contact_summary_email(
        to="ana@productora.example.com",
        name="Ana García",
        message=(
            "Hola:\n\n"
            "Estamos montando el papeleo de un rodaje en Cabárceno y no consigo "
            "asociar un cliente a un rodaje que ya estaba creado. ¿Se puede?\n\n"
            "Gracias."
        ),
        validate_url=f"{ESTUDIO}/contacto/validar?t=Yk8s3nQ2wVb1pR7t",
        locale="en",
    ),
    "36-impago-en": _impago(
        plan_name="Estudio",
        charge=charge_for(_suscripcion(2900), {}),
        locale="en",
    ),
    # La alerta de la bolsa (#231, F3): va a una PERSONA, no a un estudio. Una
    # sola coincidencia (con botón) y varias (sin enlace), para ver el plural.
    # Anuncia una OFERTA, nunca un veredicto (#223).
    "37-alerta-empleo-una": build_job_alert_email(
        to="piloto@example.com",
        matches=[
            AlertMatch(
                user_id="u1",
                email_channel=True,
                posting_id="0198e0b4-1f2b-7a10-9c3d-2f4a5b6c7d8e",
                region="Cantabria",
                flight_date=HOY + timedelta(days=18),
            )
        ],
        studio_url=ESTUDIO,
    ),
    "38-alerta-empleo-varias-en": build_job_alert_email(
        to="pilot@example.net",
        matches=[
            AlertMatch(
                user_id="u1",
                email_channel=True,
                posting_id="0198e0b4-1f2b-7a10-9c3d-2f4a5b6c7d8e",
                region="Cantabria",
                flight_date=HOY + timedelta(days=18),
            ),
            AlertMatch(
                user_id="u1",
                email_channel=True,
                posting_id="0198e0b4-1f2b-7a10-9c3d-2f4a5b6c7d99",
                region="Galicia",
                flight_date=HOY + timedelta(days=25),
            ),
        ],
        locale="en",
    ),
    # El aviso de la campana por correo (#262). Tres casos porque son tres
    # correos distintos: UNA clase con un aviso lleva el asunto de esa clase,
    # varias llevan el recuento, y sin secreto no hay enlace de baja — que es la
    # degradación escrita y el caso que nadie miraría si no estuviera aquí.
    "39-avisos-uno": build_notice_email(
        to="operadora@example.com",
        counts=Counter({"HISTORY_EXPORT": 1}),
        studio_url=ESTUDIO,
        unsubscribe_url=f"{ESTUDIO}/avisos/baja?t=v1.dTE.4102444800.firma",
    ),
    "40-avisos-varios": build_notice_email(
        to="operadora@example.com",
        counts=Counter({"FLIGHT_IMPORT": 3, "OCCURRENCE": 1, "SPOT_SUGGESTION": 2}),
        studio_url=ESTUDIO,
        unsubscribe_url=f"{ESTUDIO}/avisos/baja?t=v1.dTE.4102444800.firma",
    ),
    "41-avisos-sin-enlace-de-baja": build_notice_email(
        to="operadora@example.com",
        counts=Counter({"FLEET_ALERT": 1, "BATTERY_HEALTH": 2}),
        studio_url=ESTUDIO,
    ),
    "42-avisos-varios-en": build_notice_email(
        to="pilot@example.net",
        counts=Counter({"FLIGHT_IMPORT": 3, "OCCURRENCE": 1, "SPOT_SUGGESTION": 2}),
        studio_url=ESTUDIO,
        unsubscribe_url=f"{ESTUDIO}/en/avisos/baja?t=v1.dTE.4102444800.firma",
        locale="en",
    ),
}


def _indice(destino: Path) -> str:
    filas = "\n".join(
        f'    <li><a href="{nombre}.html">{nombre}</a> — <code>{msg.subject}</code>'
        f' · <a href="{nombre}.txt">texto plano</a></li>'
        for nombre, msg in CASOS.items()
    )
    return f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<title>Previsualización de los correos de Aerset</title>
<style>body{{font:15px/1.6 system-ui;margin:40px;max-width:60rem}}
code{{background:#f5f5f5;padding:2px 5px;border-radius:4px}}
li{{margin:.4rem 0}}</style></head>
<body>
  <h1>Correos de Aerset</h1>
  <p>Generado por <code>scripts/mail_preview.py</code>. Cambia el tema del
  sistema para ver el modo oscuro: el navegador respeta
  <code>prefers-color-scheme</code>. Gmail no, y por eso esto no sustituye a
  mandarlo a un buzón de prueba.</p>
  <ol>
{filas}
  </ol>
</body></html>
"""


def main() -> int:
    destino = Path(sys.argv[1] if len(sys.argv) > 1 else ".mail-preview")
    destino.mkdir(parents=True, exist_ok=True)
    for nombre, msg in CASOS.items():
        # El texto plano se escribe también: es la mitad del correo que nadie
        # mira nunca, y es la que leen un lector de pantalla y el filtro de spam.
        (destino / f"{nombre}.txt").write_text(
            f"Asunto: {msg.subject}\nPara: {msg.to}\n"
            f"Reply-To: {msg.reply_to or '(ninguno)'}\n\n{msg.body}",
            encoding="utf-8",
        )
        if not msg.html:
            continue
        (destino / f"{nombre}.html").write_text(msg.html, encoding="utf-8")
    (destino / "index.html").write_text(_indice(destino), encoding="utf-8")
    print(f"{len(CASOS)} correos en {destino.resolve()}")
    print(f"Abre: {(destino / 'index.html').resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
