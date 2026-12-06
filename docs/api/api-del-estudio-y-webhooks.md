# API del estudio, webhooks y MCP del estudio — contrato (issues #294, #295, ADR-067)

Disponible para estudios **Productora** en Aerset Cloud y, en Community, solo si el operador lo
abre (`API_REST_ENABLED`, `STUDIO_MCP_ENABLED`). Sin la capacidad, la API contesta **402** con
`code: "api_key.capability_required"` (crear una clave, o usarla); sin el alcance, **403**; con una
clave inexistente, revocada o caducada, **401** `api_key.invalid`; por encima del ritmo, **429**.

La gestión de claves y de webhooks es **solo por API** (no hay pantalla todavía).

## Autenticación y claves

```
Authorization: Bearer aek_<43 caracteres>
```

`POST /v1/api-keys` (sesión de administrador) con `{"name", "scopes": [...], "expires_at": null|futuro}`.
El texto completo sale **una vez**. Alcances: `read:shoots`, `read:flights`, `read:fleet`,
`read:expirations`, `webhooks:manage`, `mcp:studio` (y `drones:read`, el del briefing). Una clave
no abre rutas del estudio con sesión ni al revés. Llámala solo desde un servidor.

## Lecturas (`/v1/studio/...`)

| Ruta | Alcance |
|---|---|
| `GET /shoots`, `/shoots/{id}`, `/shoots/{id}/viability` | `read:shoots` |
| `POST /shoots/draft` (valida, **no guarda**: `persisted: false`) | `read:shoots` |
| `GET /flights` | `read:flights` |
| `GET /fleet` | `read:fleet` |
| `GET /expirations` | `read:expirations` |

Las listas son `{"items": [...], "next_cursor": "..."|null}`; `?limit=` y `?cursor=` (opaco; uno
inválido es 422 `api_key.cursor_invalid`).

## Webhooks (`/v1/studio/webhooks`, alcance `webhooks:manage`)

`POST` (crea; la respuesta trae el `secret` **una vez**), `GET` (lista), `GET/PATCH/DELETE /{id}`,
`POST /{id}/rotate-secret`, `POST /{id}/test` (202; encola `webhook.test`; 409 si está
deshabilitado), `GET /{id}/deliveries` (registro paginado, sin carga). Máximo 10 endpoints.
La URL tiene que ser `https` y resolver solo a direcciones públicas; si no, 422 con
`webhook.url_not_https`, `webhook.url_private`, `webhook.url_unresolvable` o `webhook.url_invalid`.
Reactivar un endpoint (`enabled: true`) reinicia su contador de fallos.

### Eventos

`shoot.updated` (`changes`: `created`, `updated`, `deleted`), `flight.logged` y
`expiration.upcoming` (a 30, 7 y 1 días y el día de la caducidad). El cuerpo:

```json
{"id": "<uuid, tu clave de idempotencia>", "type": "shoot.updated", "api_version": "2026-12-04",
 "created_at": "...", "data": {...}}
```

Cabeceras: `X-Aerset-Signature`, `X-Aerset-Event`, `X-Aerset-Delivery` (= `id`).

### Verificar la firma

`X-Aerset-Signature: t=<unix>,v1=<hex>` donde `v1 = HMAC-SHA256(secreto, "<t>." + cuerpo_tal_cual)`.
Calcula sobre los **bytes recibidos**, compara en tiempo constante y rechaza un `t` a más de 300 s.
Un reintento se firma de nuevo con un `t` nuevo; el `id` no cambia: deduplica por él.

```python
import hashlib, hmac, time


def verify(secret: str, header: str, body: bytes, tolerance: int = 300) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(","))
    t = int(parts["t"])
    if abs(time.time() - t) > tolerance:
        return False
    expected = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, parts["v1"])
```

### Entrega y reintentos

Un 2xx es éxito; todo lo demás (otro código, tiempo agotado, destino rechazado) es un intento
fallido. **No se siguen redirecciones** (un 3xx falla). Espera entre intentos: 30 s, 2 min, 10 min,
1 h, 6 h, 24 h (7 intentos en total). Tras **10 fallos seguidos** el endpoint se deshabilita solo
(`disabled_reason: "consecutive_failures"`) y lo encolado se cierra. Entrega al menos una vez.
El registro conserva 30 días el estado, el código HTTP y un error corto, nunca la respuesta.

## MCP del estudio

`https://mcp.aerset.com/studio/mcp` con la misma clave (alcance `mcp:studio`). Cinco herramientas,
todas de solo lectura: `list_shoots`, `get_shoot`, `shoot_viability`, `list_fleet`,
`draft_shoot_proposal` (no guarda). Es distinto del MCP público de normativa (`/mcp`, sin clave).
