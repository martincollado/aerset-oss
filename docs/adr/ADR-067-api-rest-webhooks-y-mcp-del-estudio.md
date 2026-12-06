# ADR-067: API REST con webhooks firmados y MCP del estudio, detrás de dos capacidades

**Fecha**: 2026-12-04 · **Estado**: propuesto (F4 de la épica [#609](https://github.com/martincollado/aerset/issues/609),
issues #294 y #295; falta la aceptación del dueño) · **Complementa**: ADR-056 (el MCP público, que
no se toca) y ADR-065 (los puntos de extensión) · **Número**: provisional, el humano fija el
definitivo al fusionar (hay otras ramas abiertas que también reservan número de migración).

## Contexto

Un estudio solo podía leer sus datos por la web y por una clave de solo lectura que abría UNA ruta
(el briefing de dron, #585). Las productoras piden integrar sus rodajes, vuelos y caducidades con
sus propias herramientas y con agentes. El MCP público (ADR-056) no sirve: no tiene credencial y
solo habla de normativa.

## Decisión

1. **Una API REST bajo `/v1/studio/...`** con las claves `aek_` de siempre, que ganan **alcances**
   (`read:shoots`, `read:flights`, `read:fleet`, `read:expirations`, `webhooks:manage`, `mcp:studio`
   y el anterior `drones:read`) y **caducidad opcional**. La clave se crea, lista y revoca por la
   API de claves existente (solo administradores); el texto completo se enseña una vez y se
   guarda su SHA-256. **No hay pantalla nueva**: la gestión de claves y de webhooks es solo API.
2. **Dos capacidades de `Entitlements`**, `api_rest` y `studio_mcp`. Cloud las abre para
   Productora (`Plan.EXPERT`); Community las mantiene cerradas salvo que el operador las abra con
   `API_REST_ENABLED=true` / `STUDIO_MCP_ENABLED=true` (un valor que no sea un sí o un no claro es
   un error de arranque). El núcleo no importa `aerset_cloud`. Se comprueban **al crear la clave y
   en cada petición** (`auth.require_capability`, el único sitio que contesta 402
   `api_key.capability_required`), así que bajar de plan cierra las claves ya emitidas en la
   siguiente llamada (el plan se lee en la sesión de la petición, sin caché; `Entitlements`
   recibe la `session` desde F1b). Una consulta de plan que falla es un error, nunca una puerta abierta.
3. **Lecturas con cursor por claves** (`[valor de orden, id]` en base64url; cursor inválido = 422
   `api_key.cursor_invalid`), una cubeta de ritmo por clave (`STUDIO_API_PER_MINUTE`) y la RLS de
   siempre: la clave pone el contexto del estudio dueño y nada más.
4. **Webhooks firmados.** `https` solamente; el destino se resuelve y **todas** las direcciones
   deben ser públicas, comprobado al crear el endpoint **y en cada intento** (un nombre puede
   apuntar mañana a `169.254.169.254`). El worker conecta a la dirección resuelta con `Host` y
   SNI del nombre original, **sin seguir redirecciones**, sin proxies del entorno y sin leer el
   cuerpo de la respuesta. Secreto por endpoint (`whsec_...`, visible al crear y al rotar);
   firma `X-Aerset-Signature: t=<unix>,v1=<HMAC-SHA256(secreto, "t." + cuerpo)>` con tolerancia
   de 300 s en el verificador de referencia.
5. **Entrega con buzón de salida (outbox).** El evento se encola en **la misma transacción** que
   el cambio (en un savepoint: un fallo al encolar se registra y no tumba la escritura del
   usuario), con `(endpoint_id, event_id)` único. El worker reclama lo vencido por una función
   `SECURITY DEFINER` con arrendamiento (`next_attempt_at` +10 min), reintenta con espera
   exponencial (30 s, 2 min, 10 min, 1 h, 6 h, 24 h; 7 intentos), guarda el registro de entregas
   (30 días) y **deshabilita el endpoint tras 10 fallos seguidos**, cerrando lo encolado como
   `endpoint_disabled`. Eventos: `shoot.updated`, `flight.logged`, `expiration.upcoming`; más
   `webhook.test`, que solo manda `POST .../test`.
6. **MCP del estudio** en `apps/mcp`, en `/studio/mcp` (el público sigue en `/mcp`, intacto). La
   misma clave con alcance `mcp:studio`; cinco herramientas, todas `read_only`: `list_shoots`,
   `get_shoot`, `shoot_viability`, `list_fleet` y `draft_shoot_proposal`. **El borrador valida y
   devuelve `persisted: false`; nunca escribe**: crear el rodaje lo confirma una persona. El MCP
   no guarda la clave: la reenvía en cada llamada a `/v1/studio-mcp/*`, que la valida de nuevo.
7. **Migración propia** (RLS `ENABLE` + `FORCE` y política por estudio en `webhook_endpoints` y
   `webhook_deliveries`). `aerset_app` **no tiene `SELECT` sobre `webhook_endpoints.secret`**
   (permiso por columna, y la columna es `deferred` en el ORM): el secreto se genera en Python
   y solo el worker lo lee.

## Límites que se aceptan y se dejan escritos

- **El worker no sabe qué edición es.** La capacidad se comprueba al **encolar** (en la API) y
  los endpoints se deshabilitan perezosamente con motivo `capability`. `expiration.upcoming` lo
  encola el worker sin preguntar a `Entitlements`: un estudio que baja de plan puede recibir
  esos avisos hasta que la API deshabilite el endpoint. Preguntarlo desde el worker exige darle
  edición (otra decisión).
- **El secreto del webhook se guarda tal cual** (HMAC lo necesita), protegido por permisos de
  columna, no cifrado. Cifrarlo con la clave de la aplicación es una mejora posible.
- Entrega **al menos una vez**: el receptor deduplica por el `id` del evento.
- No hay IPs de salida fijas ni mTLS; no se publica una lista de direcciones.
- Productora frente a «extra de pago» (#435) no está decidido: es una constante
  (`PLANS_WITH_STUDIO_INTEGRATIONS`) en `aerset_cloud`.

## Consecuencias

La API y el MCP son lo único del estudio que un tercero alcanza con una credencial; por eso cada
puerta repite la comprobación (clave, alcance, capacidad, ritmo) y ningún fallo de lectura abre.
Los literales de error nuevos están en el catálogo es/en y en `test_error_codes`.
