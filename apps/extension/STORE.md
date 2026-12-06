# Ficha para la Chrome Web Store

> **v1.6.0 (2026-09-30): la extensión habla con el estudio en su host nuevo,
> `app.aerset.com`.** Con el cambio de marca `lowlevel.studio` contesta con una
> 301 a `aerset.com`, y aunque los rodajes se seguían leyendo (la web no
> redirige una petición con `Authorization: Bearer`), **volver a conectar estaba
> roto**: la página que entrega el token acababa en un origen que el manifiesto
> no admitía. **HAY UN PERMISO NUEVO QUE JUSTIFICAR**: `host_permissions` pasa
> de `https://lowlevel.studio/*` a `https://app.aerset.com/*` (el viejo sale: el
> código ya no hace ninguna petición a ese dominio). Al actualizar, Chrome
> desactiva la extensión hasta que la persona acepta el aviso «Leer y cambiar
> tus datos en app.aerset.com». `externally_connectable` pasa a ser solo
> `https://app.aerset.com/*` (sin aviso). Nombre, descripciones y política de
> privacidad pasan a Aerset (`https://aerset.com/extension/privacidad`).
>
> **v1.4.0 (2026-08-07): la lista de rodajes deja de ser una foto del momento en
> que se abrió el formulario.** Se pedía **una sola vez**, al inyectar el panel,
> así que un rodaje creado en el studio no existía para un formulario ya abierto
> y la única salida era recargar la página del MIR entera —una página cuya
> sesión viene de un certificado digital, así que recargarla no es gratis—.
> Ahora se vuelve a leer al volver a la pestaña y hay un botón **↻**; la elección
> hecha sobrevive a la recarga. Además el botón **«Rellenar formulario» va
> encima del listado** (el listado lo empujaba fuera de la vista) y el panel se
> **estira en vertical**, con la altura recordada. **Ningún permiso nuevo**: todo
> esto es `storage` y lo que ya se pedía.
>
> **v1.2.0 (2026-08-06): la URL de LOWLEVEL (hoy Aerset) ya no es editable.** El campo del
> panel solo aparece en una copia cargada descomprimida
> (`chrome.management.getSelf().installType === 'development'`); en la versión
> de la tienda no se pinta y, más importante, un valor guardado en
> `chrome.storage.sync` se **ignora**. **No hay permiso nuevo que justificar**:
> `getSelf()` está exento de `management`. Además el panel del formulario ya se
> actualiza solo al conectar, sin recargar la página.
>
> **v1.1.0 (2026-08-06): se retiró el permiso `identity`.** La extensión ya no
> abre una ventana de autorización: `chrome.identity.launchWebAuthFlow` no
> comparte la sesión del navegador y obligaba a repetir el login de Google
> dentro de ella, lo que acababa en «The user did not approve access». Ahora
> abre LOWLEVEL en una pestaña normal y la propia página le entrega el token
> por `externally_connectable`. **Si el formulario de la tienda todavía
> justifica `identity`, hay que borrar esa justificación**: Google pregunta por
> los permisos que el manifiesto PIDE, y ese ya no está.

Todo lo que pide el formulario de publicación, ya redactado. Copiar y pegar.

El paquete se construye con:

```bash
cd apps/extension && zip -X ../../../aerset-extension-<version>.zip \
  manifest.json background.js content.js icons/*
```

Esos ficheros y **los iconos**, que el manifiesto declara: sin ellos la tienda
rechaza el paquete. `README.md`, `FIELD-MAP.md`, `store/` y este documento son
del repositorio: en el paquete publicado serían superficie extra que un revisor
tiene que leer y que no aporta nada al usuario.

> El texto de aquí decía «solo esos tres ficheros» y el zip de la 1.1.0 ya
> llevaba los iconos: seguir la instrucción al pie de la letra habría publicado
> una extensión sin ellos. La ruta también estaba mal (`../../`, que es la raíz
> del repositorio) y los zips publicados viven un nivel más arriba.

---

## Nombre

```
Aerset — Comunicación MIR
```

Tiene que coincidir con `name` del manifiesto.

## Descripción breve (máx. 132 caracteres)

```
Rellena el formulario de comunicación de operaciones de drones del Ministerio del Interior con los datos de tus rodajes.
```

## Descripción completa

```
Si vuelas un dron en España y tienes que comunicar operaciones al Ministerio
del Interior, ya sabes de qué va esto: el mismo formulario, los mismos datos
del operador, el mismo dron, una y otra vez.

Esta extensión rellena ese formulario con los datos que ya tienes en Aerset.
Eliges el rodaje en un panel lateral y se completan los datos del operador, del
piloto y de la aeronave. Tú revisas, ajustas lo que haga falta y firmas con tu
certificado digital.

QUÉ RELLENA
- Operador: documento, nombre, dirección, contacto y número de registro.
- Piloto: identificación y datos de contacto.
- Aeronave: fabricante, modelo, número de serie, peso y clase.
- Operación: tipo, fecha, horas y altura máxima.
- Lugar: coordenadas de la localización del rodaje.

QUÉ NO HACE
- No firma ni presenta nada. Eso lo haces tú, con tu certificado.
- No toca el mapa de la zona de vuelo: ese lo dibujas a mano.
- No decide qué trámites necesitas. Lo orienta el motor de permisos de Aerset,
  y esta extensión solo transcribe.

QUÉ NECESITAS
Una cuenta de Aerset (aerset.com). Sin cuenta la extensión no tiene de dónde
leer y no sirve de nada.

CÓMO SE CONECTA
Pulsas «Conectar con Aerset» una vez. Se abre Aerset (app.aerset.com) en una
pestaña con tu sesión de siempre, autorizas, y la extensión recibe una
credencial propia que guarda en tu equipo. No se te pide la contraseña en
ningún momento y la extensión nunca la ve. Puedes revocar el acceso desde la
pantalla de la extensión en Aerset, y una credencial que pasa noventa días sin
usarse caduca sola. Al revocarla deja de funcionar de inmediato.

Esto no es asesoramiento legal. El operador es responsable de revisar lo
presentado y de cumplir la normativa vigente.
```

## Categoría

`Productividad` — subcategoría `Flujo de trabajo y planificación`.

## Idioma

Español (España). No hay versión en inglés: el formulario que rellena está en
español y solo existe en España.

## Justificación de cada permiso

El formulario pide esto y **una respuesta vaga alarga la revisión**. Cada una
dice qué se hace y qué se rompe sin el permiso.

| Permiso | Qué escribir |
|---|---|
| `storage` | «Guardar en el equipo la credencial concedida y las preferencias del panel (posición y tamaño). Sin esto habría que autorizar en cada carga de página.» |
| `https://app.aerset.com/*` | «Leer los rodajes del propio usuario desde su cuenta de Aerset. La extensión funciona en el dominio del Ministerio del Interior, donde la cookie de sesión de Aerset no llega, así que la petición la hace el service worker contra este dominio, autenticada con una credencial que el propio usuario concede y puede revocar. Es también la página desde la que el usuario autoriza la conexión.» |
| Script de contenido en `drones.ses.mir.es/drones-web/*` | «Es el formulario que se rellena. La extensión no se ejecuta en ningún otro sitio.» |

**Uso remoto de código: NO.** No se carga ni se ejecuta ningún script externo.
Todo el código va en el paquete.

## Prácticas de privacidad — lo que hay que declarar

| Pregunta del formulario | Respuesta |
|---|---|
| ¿Recoge información de identificación personal? | Sí — nombre, documento, dirección y contacto del operador y del piloto |
| ¿Con qué finalidad? | Rellenar el formulario oficial en el navegador del propio usuario |
| ¿Se transmite a terceros? | **No** |
| ¿Se vende? | **No** |
| ¿Se usa para publicidad o para determinar solvencia? | **No** |
| ¿Se usa con una finalidad ajena a la función declarada? | **No** |

Los datos viajan solo entre Aerset y el navegador del usuario, y se escriben
en el formulario del Ministerio. No hay servidor intermedio ni analítica.

**URL de la política de privacidad:** `https://aerset.com/extension/privacidad`

## Capturas (1280×800, hacen falta al menos una y conviene tener tres)

1. El panel de Aerset abierto sobre el formulario del MIR, con el listado de
   rodajes a la vista.
2. El formulario ya relleno, con la pestaña de Operador visible.
3. El botón «Conectar con Aerset» antes de autorizar.

**Tapar antes de subir:** documento de identidad, dirección, teléfono, correo y
número de registro de operador reales. Usar datos de un rodaje de prueba, no
uno de verdad.

## Antes de darle a enviar

- [ ] Cuenta de desarrollador creada y verificada (5 $, pago único)
- [ ] La política de privacidad responde en la URL de arriba
- [ ] El zip lleva **solo** `manifest.json`, `background.js`, `content.js` e `icons/`
- [ ] La versión del manifiesto sube respecto a lo ya publicado
- [ ] Capturas sin datos personales reales
- [ ] Probada instalando el zip descomprimido desde cero, sin nada en
      `chrome.storage` — el fallo que se escapa es que arranque apuntando a un
      sitio donde el usuario no tiene cuenta

## Después de publicarla

La ficha da una URL con el id que asigna Google. Ponerla en `EXTENSION_URL` del
overlay de `pro`: hasta entonces `/extension` explica la instalación manual, y
en cuanto exista pasa a enseñar el botón que lleva a la tienda.
