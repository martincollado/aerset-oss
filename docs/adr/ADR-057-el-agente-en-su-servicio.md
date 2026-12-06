# ADR-057: el asistente sale de la API — `apps/agent`, un servicio con su propio rol

> **(Hoy, tras #317, 2026-09-29):** el producto se llama Aerset; los nombres internos
> de este ADR (`apps/agent`, el rol `lowlevel_agent`, `lowlevel-agent`) no cambian a
> propósito.

**Fecha**: 2026-09-17 · **Oleada** 89, carril **A** · **Estado**: en el árbol; **NO
desplegado** (la 90 monta el cable; `httpx` lo movió el carril del 2026-09-17, no la 91).

> **Tercer ADR fuera del `README.md`**, como el 055 y el 056 y por la misma razón: la
> oleada la comparten cinco agentes y un `README.md` de 250 000 caracteres editado por
> dos a la vez se pierde entero. `docs/adr/` es el sitio desde el 056; la sección 1
> del `README.md` gana una línea que remite aquí.

## Qué cambia

`apps/agent` es un servicio **interno** que se queda con todo lo que hoy vive en
`apps/api/src/lowlevel_api/agent/`: el turno de chat, las nueve herramientas, la
búsqueda del corpus, el briefing, el prompt, las citas, el turno vacío, la reserva por
modelo retirado y el trazado. Son **siete** aplicaciones desde hoy.

La API se queda con el cable HTTP y con todo lo que no es razonar: la identidad, el
cupo, las sesiones de la 0076 y **el precio**.

Y con él, tres cosas que no existían: el rol de base `lowlevel_agent` (migración
**0129**), la primera `NetworkPolicy` del producto, y `AGENT_URL` en el ConfigMap
compartido.

## Por qué un servicio y no un módulo

El ADR-001 dice que cada proceso separado tiene que justificar el separarse, y el
argumento más fuerte aquí no es el acoplamiento sino la **credencial**.

| lo que se mide | módulo dentro de `apps/api` | servicio propio |
|---|---|---|
| Con qué rol lee el bucle de herramientas | `lowlevel_app`: `SELECT/INSERT/UPDATE/DELETE` sobre todo el producto | `lowlevel_agent`: `SELECT` sobre dieciocho tablas |
| Quién tiene la clave del proveedor | el pod que da a internet | un pod ClusterIP sin ruta |
| Qué se despliega para cambiar el prompt | la API entera, con sus 218 rutas | una imagen de 8005 |
| Cuánta memoria cuesta el SDK | medido: la API pasó de 512 a **640 MiB** al encender el agente, 109 MiB solo por importar `google-genai` | ese coste vive donde se usa |

**La fila que decide es la primera.** Un bucle de herramientas que dirige un modelo de
lenguaje es, por construcción, código cuyo camino de ejecución elige un tercero: lo
que escribe el operador. Ese proceso corriendo con el rol que puede escribir en
`shoots`, `documents` y `flights` es una superficie que no hace falta tener. Con la
0129 el peor caso de una inyección de prompt es leer lo que ese tenant ya podía leer —
y **solo con el contexto de RLS puesto**, porque las doce tablas de tenant son `FORCE
ROW LEVEL SECURITY` y sin contexto contestan cero filas.

Las dos alternativas se consideraron y se descartan por escrito:

* **Un módulo con un `engine` propio dentro de la API.** No arregla ninguna de las
  cuatro filas: el rol es el del proceso, no el del módulo.
* **Dos conexiones dentro del mismo proceso** (la API abriendo una sesión como
  `lowlevel_agent` para las herramientas). Arregla la primera fila y ninguna otra, y
  añade la peor propiedad de todas: dos credenciales en el mismo espacio de memoria,
  donde elegir la equivocada es un import y no un despliegue.

## Por qué `google-genai` dentro del agente y no en la API

Es la enmienda del dueño del 2026-09-17, después de leer §2 del dossier: «no quiero
mezclar, no me importa tener google-genai si hace falta, vamos a por ello, pero por
favor toda la lógica del agente en el servicio del agente; separemos bien las líneas
de negocio entre api, agente y worker».

Así que el extra `[google]` de `pydantic-ai-slim` entra aquí y **la API deja de hacer
la llamada del asistente**. Lo que la API conserva de Gemini es el OCR y las imágenes,
que no son el agente: la misma clave, bajo el mismo nombre, en dos pods que la usan
para cosas distintas — la forma que `META_CLIENT_SECRET` ya tiene entre la web y la
API, y por el mismo motivo (dos nombres es cómo uno se rota y el otro no).

La variante que se descarta con esto es la que el dossier llamaba B: dejar la llamada
al modelo en la API y que el agente solo orqueste. Habría dejado la clave en el pod
que da a internet para ganar exactamente nada.

## Dónde queda la frontera, en una tabla

| | `apps/api` | `apps/agent` |
|---|---|---|
| Identidad | la autentica y la **firma en la petición** | la **recibe**; no valida sesión, no lee cookie, no sabe qué es un `Bearer` |
| Cupo | 402 antes de abrir el stream | no lo mira |
| Transcripción | `agent_sessions`/`agent_messages` (0076) | no guarda nada |
| Precio | `record_usage`, **la autoridad** | cuenta tokens y los devuelve en el evento `turn` |
| Eventos SSE | añade `session`, convierte `turn` en `done` | emite `call`, `sources`, `delta` y un `turn` — **nunca `session` ni `done`** |
| Rol de base | `lowlevel_app` | `lowlevel_agent`, `SELECT` sobre 18 tablas |

**Que el agente no escriba `usage_events` es la mitad dura de esto**, y por eso está en
la migración y no solo en una convención: con `INSERT` ahí, el precio pasaría a ser la
opinión de dos escritores, y el segundo sería un proceso que dirige un modelo.

Y que la identidad viaje **en la petición** y jamás como argumento de una herramienta
es la propiedad que `ToolContext` ya tenía: el modelo no puede apuntar una herramienta
a los datos de otro porque no tiene dónde escribir ese campo.

## Por qué ClusterIP sin `HTTPRoute`

El `mcp` de ADR-056 es público porque su valor entero es que lo llame un agente ajeno.
Éste es lo contrario: su único llamante es un pod de este namespace, tiene la clave del
proveedor y un rol de base, y **no tiene identidad propia con la que negarle nada a
nadie**. Una ruta pública sería una superficie sin puerta.

Lo que sostiene esa confianza no es un token, es la red, y son dos cosas:

1. **`Service` ClusterIP y ninguna `HTTPRoute`** — ni en `base/` ni en los overlays.
   No es una etapa: no hay ruta que colocar en ninguna parte.
2. **`NetworkPolicy`**, la primera del producto. Entrada: el pod de la API, al 8005,
   y nadie más. Salida: DNS, PostgreSQL, y el 443 de internet menos los rangos
   privados y el enlace-local del servidor de metadatos.

**Y se dice en voz alta lo que esto NO hace**: una `NetworkPolicy` la aplica el CNI, y
un clúster cuyo CNI no la implemente **no aplica nada, en silencio**. Es la forma de
fallo que este repositorio ya conoce — un cero, no un mensaje. Debajo sigue estando que
el `Service` es ClusterIP y no tiene ruta.

Se consideró un token compartido entre la API y el agente y se descarta: sería un
secreto más que rotar, en los dos lados, para autenticar un salto que ya está acotado
por la red — y un secreto que se rota mal deja el asistente caído sin decir por qué.

## El rol propio contra reutilizar `lowlevel_app`

Reutilizarlo era gratis en trabajo y es exactamente lo que este ADR compra evitando.
La 0129 concede `SELECT` sobre dieciocho tablas —enumeradas leyendo `tools.py`,
`flight.py`, `retrieval.py` y `context.py`, no de memoria— y nada más.

Medido en local el 2026-09-17, con el rol nuevo:

```
sin contexto:            SELECT count(*) FROM shoots → 0      (sin error)
con app.tenant_id:       SELECT count(*) FROM shoots → 4
has_table_privilege(…, 'shoots','INSERT')            → false
has_table_privilege(…, 'usage_events','SELECT')      → false
lowlevel_agent puede SELECT 18 relaciones de `public` que PUBLIC no puede ya
```

Ese primer cero es la trampa del `FORCE` y **es lo que se quiere**: `db.py::session_for`
pone `app.tenant_id` y `app.user_id` en cada transacción antes de que corra una
herramienta, y el día que deje de hacerlo el síntoma será un asistente diciéndole a un
piloto que su estudio está vacío, con mucha soltura. Por eso no hay `BYPASSRLS` aquí y
no lo habrá.

**El rol lo crean tres sitios y hay que saberlo antes de leer la 0129**: CNPG en el
clúster (`spec.managed.roles`, con `lowlevel-agent-credentials`), el SQL de init en
local, y la propia migración **solo si no existe, sin contraseña y sin `LOGIN`**. Esa
tercera rama existe porque el Job de migración es un hook PreSync de la Application de
las apps y el clúster de base es OTRA Application: sin ella, un `GRANT` puede correr
antes de que CNPG haya reconciliado el rol, reventar, y atascar el despliegue entero.
Una contraseña escrita en una migración sería una contraseña en git.

## Lo que hay que ver el día que se aprovisione un clúster

`AGENT_DATABASE_URL` es una clave **OBLIGATORIA** del Secret `lowlevel-secrets`: sin
`optional: true`, a propósito. Un clúster al que le falte deja el pod en
`CreateContainerConfigError` en vez de arrancar y caer al valor por defecto, que es
correcto en un portátil y es un pod hablando con nada en un clúster. Es la issue #149 y
es el fallo que se quiere — queda escrito aquí y en la tabla de
`infra/kustomize/base/README.md` porque es lo que alguien verá sin explicación el día
que recree un Secret desde esa tabla.

`LANGSMITH_API_KEY` es la única con `optional: true` en este pod, y por un motivo
distinto de las asimetrías entre entornos: el trazado es **opt-in** y su ausencia es un
estado legítimo. Una traza lleva la pregunta del operador y el texto del corpus.

**Y la región va escrita, no heredada.** Medido: `langsmith.integrations.otel
.configure()` no acepta una URL — su exportador lee `LANGSMITH_ENDPOINT` y, si no está,
se va a `https://api.smith.langchain.com`, Estados Unidos. Así que la clave sola
mandaría los turnos de un producto europeo a la región por defecto sin un solo error, y
por eso `OTEL_EXPORTER_OTLP_ENDPOINT` es obligatorio junto con ella y los dos overlays
lo fijan en `https://eu.api.smith.langchain.com/otel`.

## Lo que NO se crea, y cada ausencia es una decisión

* **Ningún almacén de sesiones.** Las de la 0076 mandan y son de la API.
* **Ninguna `HTTPRoute`**, ni pública ni de staging.
* **Ninguna `ServiceAccount` con anotación de GCP.** Este proceso no toca un bucket.
  Tiene una propia igualmente, y solo porque la `NetworkPolicy` necesita un pod con
  nombre al que apuntar que no sea `default`.
* **Ninguna clave de modelo nueva en la API.** Conserva `GEMINI_API_KEY` para OCR e
  imágenes y nada más.

## Los guardias, y uno está ROJO a propósito

* `apps/agent/tests/test_agent_service_boundary.py` recorre los dos árboles con `ast` y
  se pone rojo si se nombran. **Hoy está rojo con un hallazgo real**: `prompt.py` lee
  `PERMISSION_SHAPES` de `lowlevel_api.evals.bench` y `briefing.py` alcanza ese mismo
  módulo por nombre con `importlib`. Ese catálogo es la frontera legal del #223 y no es
  de la API — el servidor MCP ya lee una tercera copia de él: va a
  `packages/shared-domain`. **No se le ofrece lista de excepciones**, que es lo que
  este repositorio hace con una deuda tolerable, porque ésta no lo es: es el único
  import que metería `lowlevel_api` entero en este proceso.
* `packages/shared-domain/tests/test_no_promises.py` gana `apps/agent/src/lowlevel_agent`
  en `PYTHON_TREES` el mismo día que nace el árbol. Sacó cuatro hallazgos en
  `briefing.py`, los cuatro **la misma decisión que ya estaba escrita** para
  `generation.py`: es el PROMPT el que prohíbe esas formas, y tiene que nombrarlas para
  prohibirlas.
* `test_code_is_english.py` entra con techo **cero**, el precedente de `apps/mobile` y
  `apps/mcp`: un árbol que nace en cero es el único techo que no se puede gastar.
* `test_release_paths.py` y `test_secret_blast_radius.py` cubren el release y el
  Deployment, y sus sondas se dispararon contra los ficheros nuevos.

## Lo que decide el dueño

1. **Cuándo sale.** Esto no está desplegado: la 90 monta el cable y la 91 mueve
   `httpx` — que desde el 2026-09-17 ya no existe en nuestro código: los 19 módulos se movieron a httpx2 y lo vigila `test_one_http_client.py`. La imagen `agent` no está en el `images` por defecto de `release.yaml`, a
   propósito — sale con la API cuando el cable se mueve.
2. **Los dos Secrets que hay que crear a mano antes del primer sync**:
   `lowlevel-agent-credentials` (CNPG) y la clave `AGENT_DATABASE_URL` dentro de
   `lowlevel-secrets`. `infra/RUNBOOK.md` §4 lleva los comandos.
3. **La discrepancia de región que este ADR destapa y no arregla**:
   `LANGSMITH_ENDPOINT`, que es el que lee **la API**, apunta hoy a la región de EEUU
   en los dos overlays. El agente escribe la suya y no la lee, así que esto no cambia
   nada de la API — pero las dos claves viven en el mismo ConfigMap y no dicen lo
   mismo, y eso es de quien decide dónde se guardan las preguntas de los clientes.
