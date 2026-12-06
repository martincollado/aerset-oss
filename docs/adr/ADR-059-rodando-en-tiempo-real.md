# ADR-059: Rodando vive en un WebSocket, y el abanico es PostgreSQL

**Fecha**: 2026-10-02 · **Estado**: en el árbol · **Rama**: `feat/rodando-realtime` ·
**Historia y porqués**: [`docs/decisiones/rodando-tiempo-real.md`](../decisiones/rodando-tiempo-real.md)

## Contexto

Rodando se sincronizaba sondeando, y lo que no se sondeaba (la sesión, la checklist) no
llegaba a los demás dispositivos hasta recargar. El dueño pidió tiempo real con
WebSockets, sin sondeo mientras haya conexión y con un respaldo honesto cuando no.

## Decisión

1. **Transporte: WebSocket** (`WS /v1/live/socket`), un socket por pantalla abierta,
   autenticado en el primer frame con un billete de 60 s firmado con una clave derivada
   de `AGENT_TURN_SECRET`. Nada de cookies en el socket: la web pide el billete por su
   BFF con la sesión y el teléfono con su `lla_`.
2. **Abanico: `LISTEN/NOTIFY` de PostgreSQL** en el canal `shoot_live`, payload
   `"<rodaje>:<tema>"`, tocado dentro de la transacción que escribe. Una conexión LISTEN
   por proceso (`ChannelHub`). Quien recibe RELEE bajo RLS: el `NOTIFY` no lleva datos.
3. **Estado entero al conectar** (`hello`): conectar es la puesta al día.
4. **Datos externos refrescados por el servidor**: un alimentador por rodaje en toda la
   plataforma (bloqueo de asesoría de sesión), solo con alguien mirando, por las mismas
   funciones de ruta (cachés y cubos de siempre); resultado en `shoot_live_feed`.
5. **Respaldo**: sondeo con backoff SOLO con el socket caído; la pantalla dice «En
   directo» / «Conectando…» / «Respaldo».
6. **Autorización**: tenant del billete + interruptor `live_mode` + que el rodaje exista
   en ese tenant, revalidados cada 60 s (y la credencial `lla_` del teléfono).

## Descartado

- **SSE** (lo que ya tenía la torre): unidireccional, una conexión por canal, ventanas de
  25 s por el tiempo de petición del balanceador, y el cliente no puede decir «estoy en
  segundo plano». No hubo bloqueo medido que lo justificara como plan B.
- **Redis pub/sub**: un servicio nuevo para lo que PostgreSQL ya hace con la conexión que
  tenemos; el volumen (decenas de rodajes vivos) está tres órdenes por debajo de su techo.
- **Datos en el `NOTIFY`**: cruzarían tenants en un canal compartido y pasarían el tope de
  8.000 bytes.

## Consecuencias

- Migración 0159: `shoot_live_watchers` y `shoot_live_feed`, las dos `FORCE` RLS por tenant.
- Los proveedores (adsb.lol, Open-Meteo, ENAIRE) reciben una llamada por RODAJE y no por
  pantalla.
- El SSE de la torre sigue en la API para los binarios publicados del teléfono; ningún
  cliente del árbol lo abre (`test_tower_sse_vocabulary.py`).
- Las dos pasarelas dejan pasar el socket y lo mantienen vivo: ver «Medidas».

## Medidas a través de las pasarelas (2026-10-02, tras el despliegue)

Dos sockets abiertos con billetes reales, un timbre `pg_notify('shoot_live', '<rodaje>:session')`
tocado en el primario y uno de los sockets callado (solo `pong`) seis minutos:

| | stg `api.aerset.app` (Cloudflare → Istio RKE2) | pro `api.aerset.com` (GCLB → PSC → Istio del gateway compartido) |
|---|---|---|
| upgrade | 153–208 ms | 109–182 ms |
| billete → `hello` | 410–501 ms | 298–380 ms |
| timbre → push en los DOS sockets | 21 ms después de volver `psql` | 8–18 ms después de volver `psql` |
| socket callado 6 min | vivo, 14 latidos, ningún cierre | vivo, 14 latidos, ningún cierre |

Local: el inicio de sesión por REST llega a los dos sockets a los 43 ms; entre dos pestañas
del navegador, 238 ms del clic a la otra pantalla.

**La sospecha del balanceador de producción no se cumplió**: `lowlevel-bes-global` tiene el
`timeoutSec` por defecto (30 s) y la documentación del ALB lo describe como la vida máxima de
un WebSocket, pero el socket vivió 368 s sin cortes. No hizo falta un backend propio para
`/v1/live/socket` (el guion que lo crearía se retiró sin aplicarse). La vida máxima de 3.600 s
la decide el servidor (4000 RENEW) y no se ha medido a través de las pasarelas.
