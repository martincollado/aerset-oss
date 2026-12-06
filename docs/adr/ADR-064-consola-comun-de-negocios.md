# ADR-064: El back office es la consola común de los negocios SaaS del dueño: Aerset y Lightwake

**Fecha**: 2026-11-29 · **Estado**: aceptado (en el árbol la fontanería y, desde el 2026-12-01, las
pantallas de Lightwake con sus acciones de escritura, sobre los diseños aprobados en Pen) · **Aceptado por**: Martin Collado, el dueño, el
2026-11-29 (paráfrasis; ver [`DECISIONES.md`](../decisiones/DECISIONES.md)) · **Sustituye**: —

## Contexto

`apps/backoffice-api` + `apps/backoffice-web` nacieron como el panel de Aerset: el servicio
conecta como el rol dueño de **la base de Aerset** y lee entre todos los tenants (README ADR-016),
con las funciones `app_platform_*`. El dueño lleva ahora un segundo negocio SaaS, **Lightwake**
(plataforma de rodajes, repositorio privado `martincollado/lightwake-cloud`), con su propia base,
su propia API y su propio Stripe, y no quiere una segunda consola.

La condición que no se negocia: **cada negocio tiene sus datos y su base, y la consola nunca
conecta a la base de otro negocio.** Un panel que sostiene dos credenciales de dueño de dos bases
es el sitio donde un fallo de uno lee o escribe en el otro; hoy el rol dueño de Aerset solo vive en
un proceso y eso es lo que se protege.

## Decisión

1. **Una consola, un selector de negocio.** Arriba del raíl irá un selector **Aerset | Lightwake**.
   El negocio es una dimensión de la navegación (`business`), y a diferencia de la «vista» de
   `ai-autonomos-consiliacion` (`apps/web/src/lib/nav.ts`: `VIEWS` + `resolveView`), que solo filtra
   el menú, **aquí el negocio SÍ cambia la fuente de datos** de las secciones.
2. **Cómo se resuelve** (patrón tomado de ese repositorio): manda la URL, luego una cookie de 365
   días (`console_business`), luego el valor por defecto (`aerset`). Lightwake vive bajo el prefijo
   `/lightwake/…` y **solo** él; ninguna ruta de Aerset cuelga de ahí (un test lo fija), así que la
   URL sola dice el negocio y los caminos actuales no se mueven. El selector nunca oculta ni
   redirige una página: lo que decide quién entra es la puerta (`require_admin`), en un solo sitio.
   Implementado en `apps/backoffice-web/src/components/admin/nav.ts` (`BUSINESSES`, `navFor`,
   `businessForPath`, `resolveBusiness`) con sus pruebas.
3. **Aerset sigue como hoy**: lectura directa de su base con `app_platform_*`. Todas las secciones
   actuales quedan declaradas en `aerset`.
4. **Lightwake entra como un módulo que habla HTTP**, no SQL. `apps/backoffice-api` gana
   `aerset_backoffice/lightwake_cloud.py`: un `LightwakeCloudClient` asíncrono (`httpx2`, no `httpx`:
   los dos no conviven en nuestro código) para la API de operador de `lightwake-cloud`, y los
   endpoints BFF de `/v1/lightwake/*` (lecturas por `GET`, las cinco escrituras por `POST`/`PUT`:
   ver «Escrituras» abajo), detrás de la **misma puerta** (`require_admin`) que el resto. No existe ninguna configuración, dependencia ni import de base de datos de Lightwake en
   este servicio (`test_lightwake_cloud.py` fija la ausencia).
5. **La configuración**: `LIGHTWAKE_CLOUD_URL`, `LIGHTWAKE_CLOUD_KEY_ID`, `LIGHTWAKE_CLOUD_ISSUER`
   y `LIGHTWAKE_CLOUD_AUDIENCE` en el ConfigMap del back office (no son secretos; URL y KEY_ID vacíos
   por defecto) y `LIGHTWAKE_CLOUD_SIGNING_KEY` (la **clave privada** PEM, Ed25519 o ECDSA P-256) en
   el Secret `aerset-backoffice-secrets`, referenciado con `optional: true` (patrón #228: la clave no
   existe hasta que el dueño la genera, y una referencia obligatoria dejaría el pod en
   `CreateContainerConfigError`). La clave no entra nunca en un ConfigMap, en `argv`, en un log, en
   un `repr` ni en un cuerpo de error. Sin URL, clave o id de clave, las rutas contestan un **503**
   claro (`lightwake_not_configured`), nunca un cero. (Revisado el 2026-12-01: la primera versión
   hablaba de `LIGHTWAKE_CLOUD_TOKEN`, un bearer estático, que Lightwake no puede aceptar; ver el
   contrato de abajo.)
6. **Los errores del otro negocio se traducen, no se reenvían.** Un 401/403 *de Lightwake* es que
   **la credencial de la consola** fue rechazada; reenviarlo haría que el panel dijera «tu sesión
   caducó» o «no tienes acceso» a quien no tiene ningún problema. Por eso: rechazo de la credencial
   → **502** (`lightwake_credential_rejected`); cualquier otro fallo o formato inesperado → **502**;
   tiempo agotado → **504**; falta de configuración → **503**; solo «no existe ese workspace» sigue
   siendo **404**. Todos como `application/problem+json` con `detail` como cadena (es lo que lee
   `backoffice-web/src/lib/api.ts`) y `Cache-Control: no-store`.
7. **Stripe: una cuenta por negocio** (pueden estar en la misma organización de Stripe). Lo
   compartido entre negocios **se copia como patrón**, no se extrae: la puerta de operador con lista
   de correos, el webhook como único escritor, el dedupe de eventos, los planes como datos y el
   libro de créditos. Solo se extraerá a un paquete común si llega un **tercer** negocio.

## Contrato con `lightwake-cloud` (medido el 2026-12-01, `src/lightwake_cloud/operator/`)

El 2026-11-29 se midió la API de lectura con OIDC humano (`/backoffice/workspaces`), que **un
servicio no puede usar**: pide un JWT del proveedor de identidad con un correo verificado, y un
secreto estático de Kubernetes sería un JWT que caduca. Ese mismo día Lightwake publicó la API de
máquina a máquina, que es la que usa este cliente:

- `GET /operator/v1/workspaces?limit&after&q` → `{"items": [WorkspaceRow], "next": uuid | null}`
  (`limit` 1-200, por defecto 50). El cliente pide 200 y sigue `next` con un tope de 50 páginas; si se
  pasa, 502, nunca un truncado en silencio. `GET /operator/v1/workspaces/{uuid}` → la misma fila más
  el detalle, o 404 `{"error": {"code": "no_such_workspace"}}`.
- `WorkspaceRow`: `id`, `name`, `created_at?`, `plan`, `plan_source` (`subscription`/`trial`/
  `courtesy`/`free`), `subscription_status`, `editor_seats_used`, `editor_seat_limit?` (`null` =
  ilimitado), `operator_extra_seats`, `ai_credit_balance`. El detalle añade `billing_interval?`,
  `extra_seat_units`, `has_stripe_customer`, `local_plan_ends_at?`, `current_period_end?` y
  `ai_credits`. El cliente ignora campos que Lightwake añada; uno que quite, **renombre** o cambie de
  tipo es un 502 `lightwake_bad_response` (por eso ningún campo tiene valor por defecto: un renombrado
  no puede convertirse en un cero).
- Autenticación: `Authorization: Bearer <JWT>` **firmado por esta consola** con su propia clave
  privada (EdDSA o ES256, cabecera `kid`). Claims: `iss`, `aud`, `sub`, `iat`, `exp` (≤ 5 min tras
  `iat`; aquí 60 s), `jti`, `scope` y `act`. El cliente firma **un token por llamada**, con `scope`
  `operator:read` y **nunca** de escritura, y `act` = el correo del operador humano que mira el panel
  (queda en el registro de Lightwake). Lightwake solo guarda la clave pública
  (`OPERATOR_API_PUBLIC_KEYS` = `{kid: PEM}`, `OPERATOR_API_ISSUER`, `OPERATOR_API_AUDIENCE`).
  401 token malo, 403 falta de scope, 503 sin configurar.
- Los errores llegan como `{"error": {"code", "message"}}`. Solo GET; `Cache-Control: no-store`.

## Escrituras y pantallas (2026-12-01, sobre el contrato de lightwake-cloud PR #27)

Con diseño aprobado en Pen (B1 selector, B2 espacios, B3 detalle, B4 diálogo de cortesía, B5 resumen,
B6 error de conexión y la lista móvil) la consola gana las pantallas y las acciones de escritura que
este ADR dejaba fuera. Lo medido y decidido:

- **Contrato** (rama `feat/operator-api-console` de `lightwake-cloud`, leída del código): lecturas
  `GET /workspaces?limit&after&q&plan&status`, `/workspaces/{id}` (con `members` y `ai_credits`),
  `/credits`, `/actions`, `/summary`; escrituras `POST .../courtesy {plan, ends_at, reason}`,
  `POST .../courtesy/end`, `POST .../credits {amount, expires_at?, reason}`,
  `PUT .../extra-seats {units, reason}`, `PUT .../cap {monthly_cap, reason}` (el encargo hablaba de
  `until` y `seats`; el código dice `ends_at` y `units`, y manda el código). `GET /operator/v1/plans`
  **no existe todavía** en esa rama: `list_plans` lo pide y, **solo ante un 404**, cae a una lista
  estática (Creador, Estudio, Productora; `free` es el plan por defecto y Lightwake lo rechaza como
  cortesía) marcada con un `TODO` para borrarla cuando exista.
- **Una escritura = un token nuevo + la misma clave.** Escritura pide `scope: operator:write` (un solo
  scope por token, nunca los dos), `act` obligatorio (se rechaza aquí, antes de salir, si falta) y la
  cabecera `Idempotency-Key` (8-128, `A-Za-z0-9_.:-`). Lightwake **quema cada `jti` una vez** en las
  escrituras, así que un reintento firma un token nuevo y reusa la clave. **El cliente nunca
  reintenta por su cuenta**: un tiempo agotado en una escritura deja el resultado DESCONOCIDO y el
  mensaje lo dice y dice que reenviar es seguro.
- **La clave la genera la pantalla y vive con el formulario** (`lib/lightwake.ts`): el mismo `key` y la
  huella de los valores con los que se dibujó viajan escondidos; si el formulario vuelve a dibujarse
  tras un 502/504 conserva la clave, y si la persona cambió algo se acuña una nueva (la misma clave
  con otro cuerpo es un 409 `idempotency_conflict`). Un refresco o un doble envío no aplican dos
  veces; `replayed` se enseña («Lightwake ya la tenía aplicada»).
- **Errores de escritura**: 409 `has_subscription` → 409 «cámbialo en Stripe» (y el botón de cortesía
  sale deshabilitado con esa frase cuando el origen del plan es una suscripción), 409
  `idempotency_conflict` → 409, 422 de Lightwake (código o lista de campos) → 422 con una frase en
  castellano sin valores, 404 → 404, y 400/401/403 de Lightwake → 502 (son culpa de la consola).
  Nunca se registra un motivo, un token o la clave de firma.
- **El testigo de turno del asistente no abre nada de Lightwake**, ni lecturas ni escrituras: el
  router lleva `deny_assistant_turn_token` (403). Un test lo ejecuta con un testigo real firmado.
- **Las pantallas** son páginas SSR que envían formularios a sí mismas (PRG), sin JavaScript
  imprescindible: diálogo `<dialog>` con motivo de 3-500 caracteres, el botón de envío se desactiva
  mientras viaja y sin `confirm()` ni validación nativa. El selector escribe la cookie
  `console_business`; la barra superior dice la fuente y, en Lightwake, EN LÍNEA o SIN CONEXIÓN.
- **Regla de la fecha de cortesía**: la persona elige un DÍA y la cortesía dura hasta el final de ese día
  en `Europe/Madrid` (23:59:59), que se manda como instante UTC; el último día elegible es el último
  cuyo final no pasa de 400 días desde ahora (Lightwake rechaza más con `too_long`).
- **Desviaciones deliberadas de los PNG**: el MRR enseña la cifra de la API (céntimos, `Intl`) rotulada
  como estimación a precios de catálogo sin IVA, en vez de «— € pendiente de Stripe»; la tabla de
  B6 cita `LIGHTWAKE_CLOUD_SIGNING_KEY`/`KEY_ID`/`OPERATOR_API_PUBLIC_KEYS`, no el token estático ni
  `BACKOFFICE_OPERATOR_EMAILS` (obsoletos), y cubre también `unreachable` y `upstream_error`; el
  detalle solo enseña campos que da la API (sin «1 plaza del plan + 1 extra» ni roles con género); el
  total «214 en total» de la lista móvil no está en la respuesta y se omite; el filtro de plan y
  estado lo aplica Lightwake, no el navegador; «Cargar más» pide una primera página mayor (hasta 200)
  y luego sigue el cursor `next`; en móvil el selector de negocio vive en la hoja del menú y no en
  la barra superior que dibuja el diseño de la lista móvil.
- **Orden de despliegue**: las pantallas exigen los campos nuevos de la API (`status`, `owner_emails`,
  `member_count`, `members`, `ai_credits` tipado y `/summary`), que están en `lightwake-cloud` PR #27.
  Hasta que esa versión esté desplegada, toda lectura falla con 502 `lightwake_bad_response` (a
  propósito: un campo que falta nunca es un cero). **No se enciende nada en producción hasta que el PR
  #27 esté en producción y el dueño haya puesto la clave y el `kid`.**

## Personas y lista de espera (2026-12-03, ola O1, sobre `lightwake-cloud` PR #36)

Aprobado por el dueño el 2026-12-03 (aerset#599, diseños B7–B9 de `aerset.pen`). Todo es de
**solo lectura**: la consola cambia espacios, nunca la cuenta de una persona.

- Cloud sirve `GET /operator/v1/users` (más nuevos primero, cursor opaco, `q`, `role`, `activity`
  y `counts` sobre todo el mundo), `GET /operator/v1/users/{id}` (con `plan` y `status` de cada
  espacio; 404 `no_such_user`) y `GET /operator/v1/waitlist` (cursor numérico, `status`
  `confirmed|pending|expired`, `counts` y `open`). Nunca devuelve tokens, sesiones ni contadores
  de envío.
- El BFF las expone como `GET /v1/lightwake/users`, `/users/{id}` (id con `^[A-Za-z0-9_-]{1,200}$`),
  `/waitlist` y `/waitlist/export.csv` (confirmados por defecto; pagina Cloud hasta 50×200 filas y,
  si no acaba, **falla** con 502 `lightwake_export_too_large` en vez de entregar media lista;
  neutraliza las celdas que una hoja de cálculo ejecutaría como fórmula).
- **Cloud antiguo**: un 404 sin el código propio de Cloud en estas rutas es 501
  `lightwake_not_offered` («aún no lo ofrece»), nunca «no existe»; así la consola puede llegar a un
  entorno antes que la versión de Cloud que la sirve.
- Pantallas `/lightwake/usuarios`, `/lightwake/usuarios/{id}` y `/lightwake/lista-espera` (+ la
  descarga `/lightwake/lista-espera.csv`, que reenvía con la cookie de la sesión). Respecto al
  diseño: el KPI «cuentas borradas» pasa a «sin espacio» (Cloud no guarda rastro de las cuentas
  borradas) y la columna es «Última actividad» (sesión viva o último espacio elegido), no «último
  acceso».



1. Generar un par de claves (Ed25519 o ECDSA P-256) y guardar la **privada** como
   `LIGHTWAKE_CLOUD_SIGNING_KEY` en `aerset-backoffice-secrets`.
2. En Lightwake Cloud: `OPERATOR_API_ISSUER` (por defecto aquí `aerset-backoffice`) y la **pública**
   en `OPERATOR_API_PUBLIC_KEYS` bajo un `kid`.
3. En los overlays de stg/pro: `LIGHTWAKE_CLOUD_URL` y `LIGHTWAKE_CLOUD_KEY_ID` (el mismo `kid`).

## Dinero y consumo de IA (2026-12-03, ola O2, sobre `lightwake-cloud` PR #38)

Diseños B10 (finanzas) y B11 (consumo de IA) de `aerset.pen`. **Solo lectura**: ni reembolsos ni
cambios de plan, y la clave de Stripe de Lightwake sigue **solo en Cloud**.

- Cloud sirve `GET /operator/v1/finance?month=YYYY-MM` y `GET /operator/v1/usage?month=YYYY-MM`
  (mes natural en UTC; sin `month`, el actual; un mes futuro o mal formado es 422 `bad_month`). El
  BFF las expone como `GET /v1/lightwake/finance` y `/usage`, con el mismo 501 `lightwake_not_offered`
  ante un Cloud antiguo. Pantallas `/lightwake/finanzas` y `/lightwake/consumo`, grupo «Dinero» del
  menú de Lightwake.
- **Finanzas lo lee Cloud de su Stripe, bloque a bloque** (movimientos de saldo → cobrado,
  comisiones, reembolsos y neto; facturas pagadas → IVA; payouts por fecha de llegada; cobros;
  suscripciones). Un bloque que la clave restringida no puede leer (Stripe contesta 403) llega como
  `available: false, reason: stripe_permission` y la pantalla **lo dice**; nunca se pinta como un
  cero, que se leería como «no se cobró nada». Dar el permiso de lectura en Stripe enciende el
  bloque sin desplegar. Cada bloque pagina hasta 50×100 y, si no acaba, se marca `truncated`.
- **Conciliación Stripe ↔ Cloud**: espacio de pago sin suscripción viva, plan distinto, y
  suscripción que ningún espacio reconoce. Las cortesías no cuentan. No sale ningún id de Stripe.
- **Consumo**: gastado = gastos vivos (no reembolsados) del mes, por espacio y por tipo de
  generación (el de la fila de `generations`; si no existe, «otros», para que la suma cuadre).
  **«Incluidos» y «comprados» son créditos CONCEDIDOS en el mes**, no lo gastado de cada lote: un
  gasto no guarda qué lote lo pagó y repartirlo sería inventar. El saldo y el «pausado por tope»
  son de **hoy**, sea cual sea el mes elegido. **El coste real** (Vertex, LiteLLM) sale como «—»
  hasta que se decida de dónde se lee.
- El asistente de la consola sigue sin poder leer nada de esto (`deny_assistant_turn_token`).

## El blog de Lightwake (2026-12-03, ola O3)

Diseños B1–B5 de `lightwake.pen` (lector) y la pantalla de la consola. **Aquí no hay Cloud de por
medio**: el blog vive en el proyecto de Sanity de Lightwake (`gwp113nm`, dataset `production`,
`aclMode` público) y la consola le escribe directamente, como ya hace con el de Aerset.

- **Un token por proyecto.** `LIGHTWAKE_SANITY_WRITE_TOKEN` (Secret `aerset-backoffice-secrets`,
  `optional: true`) y `LIGHTWAKE_SANITY_PROJECT_ID`/`_DATASET` en el ConfigMap base; `lightwake_blog.py`
  no lee ningún `settings.sanity_*` de Aerset y un test lo fija. Sin token, la pantalla es 503 con el
  nombre de lo que falta. Mismo modelo de borrador/publicado que `blog.py`, reutilizado.
- **Lo que Lightwake no tiene no se escribe**: ni lede ni tono. Categorías = documentos `category`;
  autor solo por nombre.
- **Publicar exige portada con texto alternativo** (422) y, si falta la fecha, la pone **dentro de
  la misma mutación** que publica: el lector solo enseña `publishedAt <= ahora`, y un artículo sin
  fecha estaría vivo en el dataset y ausente del blog.
- **La portada sube en crudo** (`POST …/cover?alt=`), tope 8 MiB leído por trozos (413), tipo por los
  BYTES y no por la cabecera (JPEG/PNG/WebP, 415). Se recorta y comprime en el CDN de imágenes de
  Sanity al servir, nunca en un pod.
- **El slug** sale de `aerset_domain.blog.slugify` y se rechaza por encima de 200 caracteres, que es
  lo más largo que el lector busca (`isSlug` de la web de Lightwake): uno más largo sería una tarjeta
  que enlaza a un 404.
- **stg y pro escriben el mismo blog** (un solo dataset): lo que se publica desde stg sale en
  `lightwake.app` en cuanto pro tenga el lector configurado. La pantalla lo avisa.
- El asistente de la consola sigue sin alcanzarlo (`deny_assistant_turn_token`).

## Qué queda fuera de este ADR

- ~~Toda pantalla de Lightwake y el selector visible~~ y ~~las acciones de escritura~~: **entran el
  2026-12-01**, ver «Escrituras y pantallas». Siguen fuera: dar una herramienta de Lightwake al
  asistente (decidido: el asistente nunca lee datos de Lightwake, ver «Consecuencias») y las acciones que Lightwake no ofrezca todavía (reembolsos, borrado de espacios).
- **La clave real, su emisión y su rotación** (rotar es añadir un `kid` nuevo en Lightwake, cambiar
  el firmante y quitar el viejo), ni el Secret con valor, ni el overlay de stg/pro (la URL y el `kid`
  quedan vacíos): no se toca producción, GitOps ni secretos.
- **Un paquete común entre negocios** (ver punto 7) y **fusionar bases o Stripe**: descartados.
- **La app de tenants** de ninguno de los dos negocios.

## Consecuencias

- **El asistente de plataforma NUNCA lee datos de clientes de Lightwake.** `require_admin` deja
  pasar el testigo de turno (`x-turn-token`) en cualquier `GET`, y estas pantallas leen correos y
  nombres de miembros y los motivos de la auditoría (`/workspaces/{id}`, `/actions`): dato personal
  de otro negocio. Por eso el router `/v1/lightwake` lleva una dependencia a nivel de router
  (`deny_assistant_turn_token`) que responde 403 a toda petición con cabecera `x-turn-token`, válida
  o no, en lecturas y escrituras; una ruta nueva queda cubierta sin acordarse. Un test con un testigo
  real firmado lo fija. Dar al agente una herramienta para Lightwake exigiría revertir esta decisión
  a propósito, no solo añadir la herramienta.
- El panel conserva **un solo proceso con credencial de dueño de una sola base**; la credencial de
  Lightwake es una clave de firma de tokens HTTP de solo lectura que no abre ninguna base.
- Una caída de Lightwake degrada **solo** sus pantallas (502/504); Aerset no se entera.
- Añadir un tercer negocio es añadir una clave a `BUSINESSES`, un prefijo y un módulo HTTP; ahí
  se decide si la copia de patrones del punto 7 ya pide un paquete.

## Alternativas descartadas

- **Conectar la consola a la base de Lightwake** (un segundo rol dueño): rompe la condición
  principal y duplica el blast radius en un solo pod.
- **Dos consolas**: dos puertas de operador, dos despliegues y dos sitios donde mirar para una sola
  persona.
- **Un paquete común desde ya** para puerta, webhook, dedupe, planes y libro de créditos: con dos
  negocios sería adivinar la abstracción; con tres se verá qué es común de verdad.
- **Reenviar tal cual los 401/403 de Lightwake**: ver punto 6.
