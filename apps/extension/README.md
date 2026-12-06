# Aerset — extensión de comunicación al MIR

Rellena el formulario de comunicación de operaciones de drones del **Ministerio
del Interior** (`drones.ses.mir.es`) con los datos de tus rodajes de Aerset.

Lee los datos **de la plataforma con tu propia sesión** — nada de copiar/pegar.
Es el equivalente a lo que hacen extensiones como FlyForm, pero con tus datos y
sin depender de código de terceros: lee los campos del formulario oficial
(público) y los rellena. Tú revisas y firmas con tu certificado.

## Cómo funciona

1. Inicia sesión en Aerset en el navegador (una pestaña cualquiera).
2. Abre el formulario del MIR e identifícate con tu certificado digital.
3. En el panel de Aerset (arriba a la derecha) elige el **rodaje** en el
   listado y pulsa **"Rellenar formulario"**. La extensión lee ese rodaje de
   Aerset y rellena operador, piloto y UAS.
4. Revisa lo rellenado, completa lo que la web pide a mano (mapa/zona de vuelo,
   horas, CC.AA.) y **firma y presenta**.

## El panel

- **El botón de rellenar va arriba**, encima del listado. Debajo no se veía: el
  listado crece con el número de rodajes y lo empujaba fuera de la vista.
- **El panel se estira en vertical** por la esquina de abajo a la derecha, y lo
  que crece es el listado. La altura se recuerda, igual que la posición.
- **El listado se recarga solo** al volver a la pestaña del formulario, y a mano
  con **↻**. Ver «Los rodajes se releen», más abajo.

La extensión obtiene los datos de `GET /studio/api/mir/shoots` y
`GET /studio/api/mir/payload?shoot=…`, autenticados con el **token** que se
describe en «Autenticación», más abajo. **No usa la cookie de sesión** y no
puede: el service worker no envía credenciales.

## Cargar la extensión (sin publicar)

1. Chrome → `chrome://extensions` → activa **Modo de desarrollador**.
2. **Cargar descomprimida** → selecciona esta carpeta `apps/extension`.
3. Por defecto habla con `https://app.aerset.com`, el host del estudio. Para
   apuntar a un Aerset local o a stg (`https://app.aerset.app`) hacen falta
   **dos** cosas, y con una sola falla en silencio:
   - añadir `"http://localhost:3000/*"` (o `"https://app.aerset.app/*"`) a
     `host_permissions` y a `externally_connectable` en el manifiesto — sin lo
     primero el `fetch` del service worker se bloquea, y sin lo segundo la
     página no puede entregarle el token;
   - cambiar la URL en el desplegable **«URL de Aerset (depuración)»** del
     panel.

   Ese permiso **no va en la versión publicada**: una extensión en la tienda que
   pide acceso a localhost o a stg es una extensión que tiene que explicar por
   qué, y no hay ninguna razón que dar a quien la instala — en la versión de la
   tienda la URL guardada se ignora (ver «Modo depuración»), así que ese permiso
   no lo usaría ninguna línea de código.

   **Y la página de stg entrega el token a otra extensión.** El id al que
   `/studio/mir` manda el token sale de `EXTENSION_URL` (el de la tienda,
   `hkhcapcdidheajcpibecdnpfhcghgbll`, en los tres entornos), y una copia
   descomprimida tiene otro id. Para conectar una copia de depuración contra stg
   o local hay que apuntar `EXTENSION_URL` de ese entorno al id de la copia.

## Modo depuración

El desplegable de la URL **solo existe en una copia cargada descomprimida**. En
la versión de la Chrome Web Store el campo no se pinta y la URL está fijada a
`https://app.aerset.com`: un valor guardado en `chrome.storage` se ignora, no
solo se oculta.

Quién decide no es una preferencia ni una casilla, sino el navegador:
`chrome.management.getSelf().installType` vale `development` únicamente cuando
la extensión se cargó desde una carpeta con el modo de desarrollador puesto, y
`normal` en cualquier instalación de la tienda. Nadie puede encenderlo desde la
interfaz. Se descartó la alternativa —una constante `DEBUG` que reescribiera un
script de empaquetado— porque falla **abierta**: basta con empaquetar a mano una
vez, que es como se ha empaquetado siempre esto, para publicar la extensión con
la URL editable sin que nada avise.

Que la URL se ignore y no solo se esconda importa: `aersetBase` vive en
`chrome.storage.sync`, que Chrome replica por la cuenta de Google a todos los
equipos de la persona. Un valor de desarrollo escrito en un portátil llegaría a
una instalación de tienda en otro.

`chrome.management.getSelf()` **no necesita el permiso `management`** (es uno de
los dos métodos exentos), así que esto no añade nada a la revisión de la ficha.

## Datos y mapeo

Rellena por **id exacto** de los campos JSF (`formCampos:pestanas:*`) — ver
[FIELD-MAP.md](FIELD-MAP.md). Los datos salen de:
- **Ajustes → Datos para el Ministerio del Interior**: operador + piloto.
- **Equipo → Datos técnicos para el MIR**: los campos UAS del dron asignado.
- **Rodaje → Datos de la operación**: tipo, hora inicio/fin y altura máxima.
- **Localización → Comunidad autónoma**: la CC.AA. afectada.

"Lugar de protección/recuperación" se rellena con las **coordenadas** (lat, lon)
de la localización, que es lo que pide el MIR.

Solo queda a mano en la web del MIR el **mapa de la zona de vuelo**. La CC.AA. se
selecciona en la lista de forma **best-effort** (confírmala). La identidad del
operador la fija el **certificado digital**, no la extensión.

## Autenticación

La extensión **no usa la cookie de sesión**: es `SameSite=Lax` y no viaja a una
petición cross-site desde `drones.ses.mir.es`, así que funcionaría en local y
daría 401 en producción. Relajarla a `SameSite=None` arreglaría la extensión
debilitando todas las demás peticiones de la plataforma.

En su lugar usa un **token propio**, que concedes una vez:

1. Pulsa **"Conectar con Aerset"** en el panel.
2. Se abre Aerset (`app.aerset.com`), ya con tu sesión, y autorizas.
3. La página se lo entrega a la extensión con `chrome.runtime.sendMessage` y se
   guarda en `chrome.storage.local`.

Sin copiar ni pegar. Quién puede entregarlo lo limita `externally_connectable`
en el manifiesto —solo `https://app.aerset.com`— y el service worker vuelve a
comprobar el origen antes de guardar nada.

**Quién acepta ese token, y dónde.** Solo dos rutas de la web:
`/studio/api/mir/shoots` y `/studio/api/mir/payload` (lista exacta en
`EXTENSION_PATHS`, en `apps/web/src/middleware.ts`). La web no lo resuelve: se
lo pasa tal cual a la API, que es quien conoce el hash y la caducidad, y le
pregunta por `GET /v1/me` de quién es —lo necesita para aplicar la beta cerrada,
que va por dirección de correo—. Con el mismo token contra cualquier otra ruta
de `/studio` la respuesta es 403: la credencial vive en el equipo de quien la
concede y no tiene por qué abrir el producto entero.

Esto **estuvo roto hasta la v1.2**: ninguna ruta de la web miraba la cabecera
`Authorization`, así que en producción la petición acababa en una redirección al
login y el panel no cargaba ni un rodaje. En local no se veía porque
`DEV_AUTH_BYPASS` inventa una sesión para cualquier petición.

**El panel se entera solo.** Se pinta desde `chrome.storage` y escucha
`chrome.storage.onChanged`, así que no importa cuánto tardes en autorizar, si lo
haces desde el menú del studio en vez de desde el botón, ni cuántas pestañas del
formulario tengas abiertas: todas pasan a «conectado» sin recargar. Antes el
estado se leía una sola vez al abrir el formulario y había que recargar la
página para verlo.

Se revoca desde el studio y deja de funcionar en la siguiente petición: los
tokens de extensión no se cachean a propósito.

## El host del estudio (v1.6.0)

Hasta la v1.5.2 la extensión hablaba con `https://lowlevel.studio`. Con el
cambio de marca ese dominio contesta con una 301 a `aerset.com`, y eso rompió
**conectar** pero no **leer**:

- **Leer seguía funcionando** porque la web no redirige ninguna petición que
  lleve `Authorization: Bearer` (`carriesBearer` en `apps/web/src/lib/hosts.ts`):
  una 301 entre orígenes llega sin la cabecera y la extensión leería «sin
  sesión».
- **Conectar no**: la pestaña de `/studio/extension?conectar=1` sí sigue la 301,
  la página que entrega el token acaba en `aerset.com`, y ese origen no está en
  `externally_connectable` ni es la base contra la que el service worker comprueba
  `sender.origin`. Lo que se ve es el recuadro de «copia el código».

La v1.6.0 apunta al **host del estudio**, `https://app.aerset.com`, y no al ápex:
el estudio se muda a `app.` (`APP_HOST_SPLIT`), así que apuntar a `aerset.com`
volvería a romper conectar el día que se encienda la separación en producción.
Ese host ya sirve el estudio con la separación apagada, así que vale desde hoy.

**Permisos del manifiesto:**

- `host_permissions`: **solo** `https://app.aerset.com/*`. `https://lowlevel.studio/*`
  sale: el código de la 1.6.0 no hace ninguna petición a ese dominio (el token
  viejo vale igual contra `app.aerset.com`), y un permiso que ninguna línea usa
  es motivo de rechazo en la revisión de la tienda. **Cambiar un host cambia el
  aviso de permisos**: al actualizar, Chrome desactiva la extensión hasta que la
  persona acepta «Leer y cambiar tus datos en app.aerset.com».
- `externally_connectable`: **solo** `https://app.aerset.com/*`. `lowlevel.studio`
  sale de aquí porque ninguna página se sirve ya desde ese origen (todo es una
  301) y el service worker rechazaría su token de todas formas: dejarlo solo
  ensancharía quién puede hablarle a la extensión. Quitar una entrada de
  `externally_connectable` no genera aviso.
- `https://app.aerset.app/*` (stg) **no** está: la versión de la tienda ignora la
  base guardada, así que ninguna línea lo usaría. Una copia de depuración lo
  añade a mano (ver «Cargar la extensión»).

**Qué se migra al actualizar:** el token **no** — es la misma credencial para la
misma API (`aex_`; la API dejó de aceptar el prefijo anterior al renombrado
interno el 2026-11-02, por decisión del dueño, y quien lo tenga debe volver a
conectar la extensión) y vale igual contra `app.aerset.com`; la extensión nunca
guardó la base junto al token. Lo único que puede quedar viejo es la base que
guarda el modo depuración en `storage.sync`, `aersetBase`: `chrome.runtime.onInstalled`
la borra si vale uno de los nombres retirados (`lowlevel.studio`,
`www.lowlevel.studio`, `lowlevel.now`). Una URL de desarrollo (localhost, stg) se
respeta.

## Los rodajes se releen

Hasta la v1.3 la lista se pedía **una sola vez**, al inyectar el panel
(`loadShoots()` al final de `injectPanel`), y después solo si cambiaba la
credencial. Era una foto del momento en que se abrió el formulario: creabas un
rodaje en el studio, volvías, y no estaba. La única salida era recargar la
página del MIR entera, que es una página cuya sesión viene de un certificado
digital.

No había ninguna caché de por medio: las respuestas de `/studio/api/mir/*` van
sin `Cache-Control`, sin `ETag` y sin `Last-Modified` (comprobado contra
producción el 2026-08-07), así que un botón de recargar sobre una caché
invisible no era el problema. Simplemente nadie volvía a preguntar.

Ahora se vuelve a preguntar en tres momentos:

- **al volver a esta pestaña** (`visibilitychange` y `focus`) — el studio es otra
  pestaña, así que volver es exactamente cuando los datos pueden haber cambiado;
- **al pulsar ↻**, para el resto de casos (otra ventana, otro equipo);
- al cambiar la credencial, como antes.

Las recargas automáticas son **silenciosas**: si la respuesta es la misma no
tocan nada —ni el listado ni la línea de estado, que después de rellenar dice
«Rellenados N campos» y es la respuesta a lo último que hizo el operador—. Y
**el rodaje elegido sobrevive** a cualquier recarga mientras siga existiendo:
volver a la primera fila sin avisar movería el objetivo del botón de rellenar.

El `fetch` del service worker va con `cache: 'no-store'`. No arregla nada
medido; es para que el día que alguien ponga una cabecera de caché en un
endpoint de Astro esto no vuelva a enseñar una lista vieja sin error en ninguna
parte.

> No es asesoramiento legal. El operador es responsable de revisar y firmar.
