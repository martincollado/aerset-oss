# ADR-065: Aerset es open core: el núcleo pregunta a puntos de extensión y Cloud los rellena

**Fecha**: 2026-12-04 · **Estado**: aceptado · **Aceptado por**: Martin Collado, el dueño, al
aprobar el plan open core (épica [#609](https://github.com/martincollado/aerset/issues/609);
D1 núcleo AGPL-3.0, D3 Cloud en un repositorio privado enganchado por entry points) ·
**Sustituye**: — (enmienda de hecho la frase «Stripe y planes viven en el núcleo» de `CLAUDE.md`,
sección *Entitlements*, a medida que lleguen las fases siguientes)

## Contexto

Hoy Stripe, los planes y los precios viven en el núcleo: `routes/billing.py`, `storage_addon.py`,
`stripe_util.py`, el webhook, `aerset_domain/entitlements.py` (`PLAN_LIMITS`, `PLAN_PRICING`,
`PLAN_MODELS`) y la columna `tenant_settings.plan`. Para abrir el núcleo (AGPL-3.0) y vender
Aerset Cloud sin bifurcar el código hace falta lo que ya hizo Lightwake (ADR-046 de ese
repositorio): que el núcleo **pregunte** y que la edición **responda**.

## Decisión

1. **Siete puntos de extensión**, en `aerset_domain.extensions` (`protocols.py`): `Edition`,
   `Entitlements`, `UsageMetering` (con los compañeros opcionales `gateway_key`, `settle` y
   `revoke_gateway_key`), `WorkspaceProvisioning`, `AuthProviders`, `BillingProvider` y
   `api_routers`. El núcleo solo los alcanza por `get_extensions()`.
2. **Descubrimiento**: el grupo de entry points `aerset.extensions` y la variable de entorno
   `AERSET_EXTENSIONS` (módulos separados por comas, cada uno con `register(extensions)`). Carga
   perezosa en la primera llamada, nunca al importar. Un plugin que falla al importar o al
   registrarse **tumba el arranque**: media edición pagada es peor que un fallo ruidoso.
3. **Las respuestas son valores, el núcleo cuenta y rechaza.** `Entitlements` contesta un `Limit`
   o una `Capability`; el núcleo mide el uso, compara y levanta el error de dominio. Solo se
   rechazan altas: lo que un estudio ya tiene nunca se quita. Los protocolos **no conocen
   planes**: `FREE/BASIC/PRO/EXPERT` son la forma que tiene Cloud de contestar.
4. **Community es la implementación por defecto**: sin Stripe, sin planes, sin créditos; una
   organización (se puede bajar con `MAX_WORKSPACES`), miembros con tope (`COMMUNITY_SEATS`, por
   defecto **5**: es el número de Lightwake, #609 no fija otro y queda a confirmar por el dueño) y
   la IA que sirve la instancia, sin cobrar. Entrada: correo, Google, Apple, Meta y OIDC; SAML y
   SCIM son `ee/`.
5. **Stripe nunca está en el núcleo.** Cloud es el paquete `aerset_cloud`: primero dentro del
   monorepo (`packages/aerset-cloud`), y cuando la puerta de F3 esté lista, el repositorio privado
   `aerset-cloud`. Se lleva los routers de facturación y el webhook, `stripe_util`, el catálogo
   (`sync_stripe_catalog`), el cupón de fundadores, los planes y precios y la dependencia `stripe`.
   `aerset_cloud` puede importar `aerset_api`; **nunca al revés**.
6. **Migraciones**: las de plan se quedan donde están (una migración aplicada no se mueve y la
   columna sigue en la base); `docs/extension-points.md` dice cuáles son de Cloud. Un núcleo sin
   Cloud arranca contra una base con esas columnas sin tocarlas.
7. **`backoffice-*` y `agent-admin` son Cloud**: se marcan en el árbol con un fichero `CLOUD`
   para que la puerta de F3 pueda excluirlos mecánicamente.

## Orden de entrega (F1)

1. Costuras: protocolos, Community, registro, ADR y documento (esta entrega; nadie los llama aún).
2. Stripe fuera: paquete `aerset_cloud`, routers por `api_routers`, dependencia y CI con y sin
   Cloud. No toca `tenancy.py`.
3. Planes y cupos detrás de `Entitlements`: **después de** #543 (reserva atómica de cupos) y
   #610 (LiteLLM), que editan las mismas funciones.
4. `UsageMetering` enganchado a `record_usage`/reserva y a la clave de LiteLLM
   (`gateway_key`/`settle`).

## Consecuencias

- Una imagen sin `aerset_cloud` arranca **sin** rutas de facturación y con cupos ilimitados; por
  eso cada despliegue de Cloud declara `AERSET_EDITION_EXPECTED=cloud` y el arranque falla en
  voz alta si el registro no lo cumple (paso 2).
- F2 (BYOK, #612) y F4 (`ee/`, #614) se construyen sobre estos protocolos.
- No hay `LICENSE` en el repositorio todavía: ponerlo es parte de abrir el núcleo, no de esta fase.
