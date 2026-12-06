# Puntos de extensión (ADR-065)

El núcleo de Aerset (Community, AGPL-3.0) pregunta unas interfaces pequeñas en vez de ramificar
por edición. `aerset_cloud` y `ee/` ([`ee/README.md`](../ee/README.md), ADR-066) las sustituyen al arrancar. El código vive en
`aerset_domain.extensions`; el contrato exacto está en los docstrings de `protocols.py`.
Se copia la forma de [Lightwake](https://github.com/martincollado/lightwake) (`docs/extension-points.md`).

| Punto | Qué contesta | Community |
| --- | --- | --- |
| `Edition` | Qué edición corre y sus límites fijos (`max_workspaces`, `editor_seats`, `features`) | `community`, 1 organización, 5 miembros, sin funciones `ee` |
| `Entitlements` | `seat_limit(session, tenant)`, `limit(session, tenant, recurso)`, `capability(session, tenant, función)`, `allows(session, tenant, feature)`, `account_deletion_blockers(session, …)` | Todo ilimitado y permitido; los asientos salen de `Edition`; nada frena el borrado de cuenta |
| `UsageMetering` | `charge(AIUsage)`, `refund(tenant, referencia)`; opcionales `gateway_key`, `settle`, `revoke_gateway_key` | No cobra nada |
| `WorkspaceProvisioning` | `may_create_workspace(WorkspaceRequest)`: si alguien puede crear otra organización | Solo la primera; después, por invitación |
| `AuthProviders` | `methods()`: ids de entrada permitidos | correo, Google, Apple, Meta, OIDC (sin SAML ni SCIM) |
| `BillingProvider` | `cancel_subscriptions(ids) -> CancelResult`: lo único que el núcleo necesita de quien cobra (hoy, el borrado de cuenta; sin proveedor, una suscripción registrada rechaza el borrado) | Ninguno (`Extensions.billing is None`) |
| `AuditSink` | `emit(AuditRecord)`: a dónde van las acciones auditadas (`emit_audit()` nunca propaga un fallo) | Solo el log (`StructlogAuditSink`) |
| `api_routers` | Rutas HTTP que la edición añade a la API (checkout, portal, webhook, SCIM…) | Ninguna |

## Reglas para las implementaciones

- Siempre por `get_extensions()`; el núcleo nunca importa `aerset_cloud` ni `stripe`.
- Respuestas como **valores**: `None` es ilimitado, `False` es «no». El núcleo cuenta, compara y
  levanta el error de dominio (402 con su `code` y `upgradable`).
- Baratas en cada petición; lo lento (licencia, plan en Stripe) se cachea dentro.
- Solo se rechazan **altas**; lo que un estudio ya tiene no se quita ni se bloquea.
- `account_deletion_blockers` **falla cerrado**: una implementación que no la define ELLA misma
  (heredarla no cuenta) hace que el núcleo rechace el borrado con `billing_unchecked`.
- Un router de la edición comprueba su propia autorización en cada petición.

## Descubrimiento

1. Grupo de entry points `aerset.extensions`: cada entrada es un `register(extensions)` o un
   módulo que lo tiene (`aerset_cloud` se registra así, en su `pyproject.toml`).
2. `AERSET_EXTENSIONS=modulo_a,modulo_b`: módulos importables, cada uno con `register`.

Carga perezosa en el primer `get_extensions()`. Si un plugin falla al importar o registrarse, **el
arranque falla**. Sin plugins queda Community. Para tests: `reset_extensions()`.

## Topes del operador (Community)

| Variable | Efecto |
| --- | --- |
| `MAX_WORKSPACES` | Puede **bajar** el máximo de organizaciones (Community: 1); nunca subirlo |
| `COMMUNITY_SEATS` | Puede **bajar** los miembros por organización (por defecto 5, pendiente de confirmar por el dueño) |

Un valor que no sea un entero ≥ 1 es un error de arranque, no un límite silenciosamente levantado.

## Dónde estamos (F1, #611)

| Entrega | Estado |
| --- | --- |
| Protocolos, Community, registro, ADR-065 | Esta entrega |
| Stripe, webhook, fundadores y catálogo en `aerset_cloud`; CI con y sin Cloud | Entrega 2 |
| Planes y cupos detrás de `Entitlements` | Tras #543 y #610 |
| `UsageMetering` en `record_usage`/reserva y clave LiteLLM | Tras #543 y #610 |

### F4, parte `ee/` (#614, ADR-066)

| Entrega | Estado |
| --- | --- |
| `ee/` con licencia comercial provisional, licencia Ed25519 sin conexión, `Edition`/`Entitlements`/`AuthProviders`/`WorkspaceProvisioning` Enterprise, job `ee` del CI | Esta entrega |
| `AuditSink` (Community: log) y exportación JSONL/webhook firmado (`audit_export`) | Esta entrega; **lo emite SCIM**, el núcleo aún no audita sus propias acciones |
| SCIM v2 (Users y Groups, token por organización, migración 0173) | Esta entrega; escribe `member`/`invitation` (la excepción con nombre del ADR-066) |
| SAML | Esqueleto documentado, no implementado |
| `Entitlements.seat_limit` consultado por el núcleo (hoy solo lo usa SCIM) | Pendiente: va con los planes detrás de `Entitlements` |
| API REST con webhooks (#294) y MCP del estudio (#295); packs de créditos y asiento extra | Otras partes de #614

## Migraciones de plan: se quedan donde están, son de Cloud

Una migración aplicada no se mueve. Las que tocan la columna `tenant_settings.plan`, la
suscripción o Stripe son **de Cloud** aunque vivan en `apps/api/alembic/versions/`: un núcleo sin
Cloud las aplica igual (la columna existe y nadie la lee). Se listan en
[`docs/cloud-migrations.md`](cloud-migrations.md) (paso 2).

## `backoffice-*` y `agent-admin` son Cloud

`apps/backoffice-api`, `apps/backoffice-web` y `apps/agent-admin` llevan un fichero `CLOUD` en su
raíz. La puerta de F3 (la que publica el núcleo) los excluye leyendo ese marcador.


## Cupos por plan detrás de `Entitlements` (F1b)

Desde F1b el núcleo **no lee el plan**: `enforce_quota`, `enforce_shoot_quota` y `enforce_feature` (`apps/api/.../tenancy.py`) preguntan a `get_extensions().entitlements`, cuentan lo que el tenant tiene y lanzan el 402 ellos.

- **La sesión viaja.** Todos los métodos reciben la `session` de la petición: la respuesta de Cloud sale de una fila (`tenant_settings.plan`, creada como FREE si falta) y tiene que leerse en la misma transacción que el recuento.
- **El texto.** `Limit.plan`/`Capability.plan` llevan el nombre del plan tal como lo imprime la factura. Con él, el 402 es la frase de siempre (`quota_reached`, `feature_not_included`); sin él (Community) es «Esta instancia permite N …» y nunca ofrece mejorar de plan.
- **Las tablas no se mueven.** `PLAN_LIMITS`, `PLAN_MODELS`, `PLAN_PRICING` siguen en `aerset_domain/entitlements.py` (la web las refleja). `aerset_cloud.entitlements.PlanEntitlements` solo las envuelve.
- **Paridad.** `packages/shared-domain/tests/test_plan_parity_golden.py` fija cada (plan, columna): límite, texto es/en y `upgradable`. Se regenera solo a propósito (`UPDATE_GOLDEN=1`).
- **Aún en el núcleo (siguiente paso, de a una familia):** `enforce_storyboard`, `enforce_agent_query`, `enforce_job_posting`, `enforce_deferred_feature`, los gates de media y el tope de Places (#543) en `tenancy.py`; `live_voice.py`, `routes/geo.py`, `routes/scene.py`, `routes/storyboard.py`, `routes/documents.py`, `routes/support.py`, `routes/media.py` y `routes/live_voice.py` leen `get_plan`/`limits_for` directamente; el worker (`preflight_video`) también. **`routes/tenant.py` pinta los contadores de `/studio/ajustes` con `limits_for`**: en Community muestra los topes de FREE aunque ya no rechacen. Es el hueco visible de este PR y lo cierra el siguiente.
- **Imágenes.** Ningún caller de los tres `enforce_*` migrados vive fuera de la API (mcp, worker y agent no los importan), así que solo la imagen de la API necesita `aerset_cloud`, y ya lo lleva (#623).

## Capacidades de la API y del MCP del estudio (F4, #294 y #295, ADR-067)

`Entitlements.capability()` contesta dos capacidades opt-in más: `api_rest` (la API REST bajo
`/v1/studio/...` y sus webhooks firmados) y `studio_mcp` (el MCP autenticado del estudio).

| Edición | Respuesta |
| --- | --- |
| Community | Cerradas, salvo que el operador las abra para toda la instancia con `API_REST_ENABLED=true` / `STUDIO_MCP_ENABLED=true` |
| Cloud | Abiertas para Productora (`PLANS_WITH_STUDIO_INTEGRATIONS` en `aerset_cloud.entitlements`); el plan se lee en la sesión de la petición, en cada llamada (sin caché: bajar de plan cierra la puerta en la siguiente); un fallo de lectura es un error, nunca una puerta abierta |

Un valor que no sea un sí o un no claro es un error de arranque (`startup_checks`). El núcleo las
pregunta en `auth.require_capability` (crear la clave y cada petición) y al encolar un webhook; los
errores son 402 `api_key.capability_required`. El worker no conoce la edición: ver ADR-067.
