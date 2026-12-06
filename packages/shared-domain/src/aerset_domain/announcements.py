# SPDX-License-Identifier: AGPL-3.0-or-later
"""La difusión de la plataforma: un anuncio que se escribe una vez y llega a todos.

El panel escribe UN anuncio y de él salen N campanas de `user_notifications`
(0099), una por persona. **La entrega no se construye**: `notice_mail` y
`notice_push` ya recorren TODA clase que esté en `notices.MAILED_KINDS`, así que
añadir una clase hace que el anuncio viaje por los dos canales sin tocar ni una
línea de esos dos trabajos.

## Por qué una CAMPANA y no un correo masivo propio

Tres motivos, y el primero es el que decide:

1. **Las dos bajas se respetan por construcción.** `"user".notices_by_email`
   (0117) y `notices_by_push` (0118) las honran los barridos; un difusor propio
   tendría que acordarse de las dos, y olvidarse una es escribirle a quien pidió
   que no. Medido el 2026-09-22: la única cuenta de stg tiene el correo APAGADO,
   así que ese caso no es hipotético ni en el entorno donde se ensaya.
2. **Queda DENTRO del producto** para quien no lee el correo, que es la mitad que
   un difusor no da: la campana se ve en `/studio/notificaciones` y en el móvil.
3. Un segundo camino de entrega es un segundo camino que mantener en hora.

**LO QUE CUESTA, dicho en voz alta: el correo de `notice_mail` es un PUNTERO.**
Dice QUÉ CLASE hay y CUÁNTAS, nunca el `title` ni el `body` de la fila — la regla
de `messages.shapes.NoticeKindMessages`, con sus tres patas, y la tercera es que
**hace ordinario el caso sensible** (un parte de suceso no puede llevar ni su
título ni su narrativa, artículo 16(2), migración 0109). Así que el TEXTO del
anuncio vive en la app y el correo dice «tienes un aviso de la plataforma».

Meter el texto en el correo NO es un ajuste de esta clase: es sacarla de
`MAILED_KINDS`, darle su `build_announcement_email` y meterla en
`OWN_MAIL_KINDS`, que es el camino que ya siguen las cuatro que escriben su
propio correo. Es una decisión con su copia en dos idiomas, no una excepción.

## El PÚBLICO es un vocabulario cerrado, y `SELF` no es una comodidad

Una difusión es irreversible en cuanto los barridos corren (`notice_mail` cada
cinco minutos), así que lo que hace usable el botón es poder ENSAYARLO:
`SELF` manda el anuncio solo a quien lo firma, con exactamente el mismo camino
—misma definidora, misma clase, mismos barridos— así que lo que se lee en el
buzón es lo que leerán los demás. Sin eso, la primera vez que alguien pulsa
«Enviar» es también la primera vez que ve el resultado.

`ALL` es toda cuenta y no «toda cuenta con estudio»: cada alta estrena su propia
organización (`databaseHooks.user.create.after`), así que en producción las dos
coinciden —medido el 2026-09-22: 3 cuentas, 3 con estudio— y la diferencia solo
aparecería para quien está a mitad de aceptar una invitación, que es una persona
con cuenta a la que un aviso de mantenimiento le concierne igual.
"""

from __future__ import annotations

# Las tres severidades de la campana, tomadas de `mail_template` en vez de acuñar
# una cuarta copia: es el mismo vocabulario y lo que lo lee al final es el mismo
# recuadro de ese módulo.
from aerset_domain.mail_template import SEVERITIES

#: La clase de campana. La barre `test_notice_kinds_are_named.py` de aquí —su
#: patrón es `KIND = "…"` sobre `packages/shared-domain/src`— así que este nombre
#: y el de los dos mapas de pantalla se cruzan solos.
NOTICE_KIND = "ANNOUNCEMENT"

#: El público, con el motivo de cada valor. **Cerrado**, espejado por el `CHECK`
#: de la 0136 y cruzado por `test_announcements.py`: un valor nuevo se escribe en
#: los dos sitios o no entra.
AUDIENCES: dict[str, str] = {
    "SELF": "solo quien lo firma — el ensayo, ver la cabecera",
    "ALL": "toda cuenta del producto",
}

#: Los anchos son los de las COLUMNAS de `user_notifications` (0099), no números
#: elegidos aquí: una cadena más larga viaja hasta PostgreSQL y vuelve como
#: `StringDataRightTruncationError`, o sea un 500 en la pantalla que existe para
#: escribir el anuncio. La lección de `test_portfolio_limits.py`.
TITLE_MAX = 200
HREF_MAX = 300
#: `body` es `text` en la base y no tiene ancho; el tope es de PRODUCTO — un
#: anuncio que no cabe en una campana es un artículo del blog con un enlace.
BODY_MAX = 2000


def dedupe_key(announcement_id: str) -> str:
    """La clave de idempotencia de las campanas de UN anuncio.

    El índice `uq_user_notifications_dedupe` es `(user_id, dedupe_key)`, así que
    esto es lo que impide que un mismo anuncio se apile sobre una persona. Con un
    uuid recién acuñado por envío **nadie lo tiene**, que es justo por lo que el
    abanico puede ser una sola sentencia sin `ON CONFLICT` — ver la 0136.
    """
    return f"announcement:{announcement_id}"


class InvalidAnnouncement(ValueError):
    """Un anuncio que no se puede escribir, nombrando el campo.

    Local al panel y sin clave de catálogo a propósito: el back office queda
    fuera de #226 (no se traduce), la misma frontera que `contact.InvalidReply`.
    """


def clean(
    *, title: str, body: str, href: str, severity: str, audience: str
) -> tuple[str, str, str | None, str, str]:
    """Lo que se va a escribir, o `InvalidAnnouncement` nombrando el campo.

    Se comprueba AQUÍ y no solo en el formulario porque un formulario es una
    cortesía y no una frontera — la regla que este repositorio escribe para el
    marcado de clase, para el tope de fotos del catálogo y para la beta.
    """
    title = title.strip()
    body = body.strip()
    href = href.strip()
    if not title:
        raise InvalidAnnouncement("El título no puede estar vacío.")
    if len(title) > TITLE_MAX:
        raise InvalidAnnouncement(f"El título no puede pasar de {TITLE_MAX} caracteres.")
    if not body:
        raise InvalidAnnouncement("El cuerpo no puede estar vacío.")
    if len(body) > BODY_MAX:
        raise InvalidAnnouncement(f"El cuerpo no puede pasar de {BODY_MAX} caracteres.")
    if len(href) > HREF_MAX:
        raise InvalidAnnouncement(f"El enlace no puede pasar de {HREF_MAX} caracteres.")
    if href and not href.startswith("/"):
        # **Una ruta del estudio y jamás una URL entera.** Lo que abre ese enlace
        # es la campana, dentro de la sesión de quien la lee; un `https://` ahí
        # convierte un aviso nuestro en el vehículo de un enlace a cualquier
        # sitio, que es la forma de `Markdown.tsx` con el `javascript:` un piso
        # más abajo.
        raise InvalidAnnouncement(
            "El enlace tiene que ser una ruta del estudio, empezando por «/»."
        )
    if severity not in SEVERITIES:
        raise InvalidAnnouncement(f"Severidad desconocida: {severity!r}.")
    if audience not in AUDIENCES:
        raise InvalidAnnouncement(f"Público desconocido: {audience!r}.")
    return title, body, href or None, severity, audience
