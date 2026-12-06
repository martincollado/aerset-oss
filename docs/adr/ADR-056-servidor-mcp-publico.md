# ADR-056: la plataforma como herramienta de los agentes — un servidor MCP público

> **(Hoy, tras #317, 2026-09-29):** el producto se llama Aerset y el servidor MCP público
> es `https://mcp.aerset.com/mcp` (`mcp.lowlevel.studio` sigue sirviendo 12 meses); en
> stg, `mcp.aerset.app`. Las imágenes viven en `europe-west1-docker.pkg.dev/YOUR_PROJECT/lowlevel/*`.
> El alta en los registros públicos con el nombre nuevo está en `docs/PENDIENTE-DUENO.md` §6.
> Lo de abajo conserva los nombres y las mediciones de su fecha.

**Fecha**: 2026-09-13 · **Oleada** 83, carril **c** · **Estado**: aplicado en el árbol;
**staging expuesto por `HTTPRoute`, producción NO** (ver «Lo que decide el dueño»).

> **Segundo ADR que vive fuera del `README.md`**, igual que el 055 y por la misma razón:
> esta oleada la comparten tres agentes y un `README.md` de 250 000 caracteres editado
> por dos a la vez se pierde entero. El 055 dejó la decisión abierta —«o se pega en el
> `README.md` o `docs/adr/` pasa a ser el sitio»—; este fichero la asume por precedente
> y **sí añade una línea en la sección 1 del `README.md` que remite aquí**, que es lo que
> faltaba para que no estuviera en los dos sitios a medias.

## Qué cambia

`apps/mcp` es un **servidor MCP público y de solo lectura** que expone el conocimiento
normativo de LOWLEVEL y el motor de trámites como **herramientas que un agente llama**.
Cinco herramientas, ningún credencial, ninguna escritura, ninguna generación.

Y con él dos rutas nuevas en la API, que son las que no existían:
`GET /v1/public/regulation/search` y `GET /v1/public/regulation/requirements`.

**El ADR-001 decía «still no MCP»** y lo justificaba así: *«llega el día que se quiera
operar el producto por chat, y hasta entonces es superficie muerta»*. Esa condición **no
se ha cumplido y no es la que abre esto**. Lo que abre esto es la pregunta del dueño del
2026-09-13 —*posicionar LOWLEVEL donde miran los agentes cuando alguien pregunta por
drones en España*— y la respuesta es la mitad disruptiva de esa pregunta: **no una página
que el agente rastrea, sino una herramienta que el agente ejecuta**. El ADR-001 queda
enmendado en su conclusión y no en su razonamiento: el MCP que era superficie muerta era
el de operar el estudio por chat, y ése sigue sin construirse.

## La decisión, y las alternativas medidas

| opción | qué consigue | por qué no basta |
|---|---|---|
| **páginas rastreables** (carril 83b) | que el modelo *haya leído* la norma en su entrenamiento o en su búsqueda | es una foto: el modelo cita lo que recordó, sin fecha y sin poder preguntar por un punto concreto. **No se descarta: es la otra mitad y se hace en paralelo.** |
| **un `plugin manifest`** (`ai-plugin.json`) | descubrimiento en un ecosistema | **muerto.** El formato de los plugins de ChatGPT quedó retirado; escribir uno hoy es superficie que ningún cliente lee. |
| **un fichero OpenAPI como «actions»** | un agente puede llamar a la API si alguien se lo configura | la API ya publica su OpenAPI en `/openapi.json` y eso **no es descubrimiento**: no hay registro, no hay negociación de capacidades, no hay anotación de «esto no escribe», y el agente tiene que recibir las 218 rutas para encontrar las cinco que le sirven. |
| **servidor MCP** ← elegido | protocolo con descubrimiento (`list_tools`), esquemas, anotaciones de solo lectura, registros públicos, y **clientes que ya existen** | es un proceso más que desplegar y una dependencia nueva. Se acepta: es el único de los cuatro en el que el agente *ejecuta* en vez de *recordar*. |

**Y las dos mitades no compiten, se necesitan.** 83b hace que el producto sea legible y
citable; esto hace que sea consultable. Una página dice qué exige la norma en general;
una herramienta contesta qué exige sobre *este punto*, *esta fecha* y *esta aeronave* —
que es lo que nadie más puede contestar, porque hace falta el corpus, el motor y ENAIRE.

## Las cinco herramientas

| herramienta | qué contesta | contra qué ruta |
|---|---|---|
| `search_regulation(query, limit)` | pasajes literales del corpus, con documento, URL y fecha | `GET /v1/public/regulation/search` **(nueva)** |
| `flight_requirements(lat, lon, date, drone_weight_g, class_marking, night, environment)` | la lista de requisitos del MOTOR, con plazos y autoridad | `GET /v1/public/regulation/requirements` **(nueva)** |
| `uas_zones(bbox)` | los polígonos de zonas UAS de ENAIRE en un rectángulo | `GET /v1/geo/public/zones` |
| `spots_near(lat, lon, radius_km)` | puntos de vuelo de la comunidad | `GET /v1/public/spots` |
| `rules_catalogue()` | el catálogo entero de trámites | `GET /v1/public/rules` (carril 83b) |

**El servidor no habla con la base de datos.** Habla con nuestra API por HTTP (`API_URL`),
así que no tiene credencial, no importa el ORM, no importa `permits/engine.py` y **no
puede equivocarse con RLS**, porque no hay nada en el proceso con lo que equivocarse. Lo
único que toma de `packages/shared-domain` es `observability.py` —el montaje de logs de
ADR-019—, igual que el worker.

La consecuencia se dice en voz alta: **este proceso no puede ensanchar lo que es
público**. Si una herramienta devuelve algo que no debería, el arreglo está en `apps/api`,
y el mismo arreglo lo cierra a la vez para la web y para el móvil.

### Salida real de cada una, contra el corpus y ENAIRE de verdad

Recortadas, del 2026-09-13, conducidas con el cliente oficial (`mcp.Client`) contra el
servidor corriendo bajo granian en el contenedor:

```
server: lowlevel 0.1.0
tools: search_regulation, flight_requirements, uas_zones, spots_near, rules_catalogue
```

**1 · `search_regulation("¿necesito comunicar algo para volar de noche?", limit=3)`**

```json
{ "available": true, "corpus_documents": 26,
  "passages": [
    { "title": "Guía para impartir formación práctica en STS-01/STS-02 (UAS-FOR-P01-GU12)",
      "source": "AESA", "vintage": "2024 (GU12 Ed.02)", "text": "Requisitos de UAS para su […]" },
    { "title": "Temario oficial de formación A1/A3 (Ed. 12)",
      "source": "AESA", "vintage": "2024 (Ed. 12)", "text": "Condiciones generales de vuelo […]" },
    { "title": "Normativa y reglamentación aeronáutica — introducción a la categoría específica",
      "source": "APUNTES", "vintage": "sin fecha", "text": "1. Volaremos nuestro UAS […]" } ],
  "disclaimer": "Orientación con fuentes, no autorización. LOWLEVEL no concede permisos ni los
                 tramita: lo que figura aquí es lo que consta en nuestras fuentes citadas, con
                 la fecha de cada una. La última palabra la tienen AESA y el visor oficial de
                 ENAIRE, y cada decisión operativa se consulta con la autoridad antes del vuelo." }
```

El tercero es `source: "APUNTES"` con `vintage: "sin fecha"`, o sea que **la penalización
de 0,06 y la fecha viajan hasta el agente**: quien lo cite puede decir que es un apunte de
curso sin fecha y no una publicación oficial. Eso es exactamente lo que una página
rastreada no puede transmitir.

**2 · `flight_requirements(43.4623, -3.8099, "2026-10-15", 900, "C2", false, "URBAN")`** —
Santander centro, 900 g con marcado C2, entorno urbano:

```
regime: Por marcado C2, el régimen que aplica es A2 o A3 · 30 m de personas en A2
subcategories: ['A2', 'A3']

requirements (7):
  AESA_OPERATOR            AESA                     plazo=None  vence=None        verificado=False
  INSURANCE_RC             —                        plazo=None  vence=None        verificado=False
  URBAN_INTERIOR           Ministerio del Interior  plazo=5     vence=2026-10-10  verificado=True
  DRI_REMOTE_ID            AESA                     plazo=None  vence=None        verificado=False
  SPECIFIC_CATEGORY_DECL   AESA                     plazo=30    vence=2026-09-15  verificado=False
  CTR_COORDINATION         ENAIRE / proveedor ATS   plazo=30    vence=2026-09-15  verificado=True
  AERODROME_PROXIMITY      ENAIRE                   plazo=30    vence=2026-09-15  verificado=True

zones (4, de ENAIRE en vivo):
  SANTANDER/Seve Ballesteros   Aeródromo   0 AGL .. 900 AGL    aplica=True
  CTR SANTANDER                CTR        60 AGL .. 305 AGL    aplica=True
  TMA SANTANDER                TMA       305 AGL .. 4420 AMSL  aplica=False
  ATZ SANTANDER                ATZ        60 AMSL .. 4633 AGL  aplica=None

nearest_aerodrome_km: 4.0 | judged_at_height_m: 120 | protected_areas: []
```

**`aplica=None` en el ATZ es la pieza que hace honesto todo lo demás.** Su suelo está en
AMSL, esta ruta no consulta la elevación del terreno, así que no se puede decidir — y
`_zone_applies` devuelve `None`, que **cuenta** (se falla del lado restrictivo). No se
inventa un terreno y no se descarta la zona. El campo `not_covered` lo dice en la propia
respuesta, fuente por fuente:

```
not_covered[0]: NOTAM: no se consultan aquí. Un NOTAM acota una ventana temporal y esta
                respuesta no describe un vuelo con horas; el visor de ENAIRE los publica.
not_covered[1]: Elevación del terreno: no se consulta, así que el suelo de una zona
                expresado en AMSL queda sin decidir y la zona CUENTA.
not_covered[2]: Obstáculos, meteorología y frecuencias: fuera de esta respuesta. Viven en
                `/v1/geo/airspace` y `/v1/geo/weather`, que sí llevan sesión porque cada
                llamada cuesta dinero a un proveedor.
```

**Enumeradas una por una y no como «parcial»**, porque un agente al que se le dice «esto
está incompleto» solo puede repetir la frase, y uno al que se le dice *qué fuentes no se
consultaron* puede ir a buscarlas.

Con 249 g y entorno rural la lista se queda en cuatro
(`AESA_OPERATOR`, `INSURANCE_RC`, `CTR_COORDINATION`, `AERODROME_PROXIMITY`) y el régimen
pasa a «Por peso, el régimen que aplica es la subcategoría A1»: el motor es el mismo que
el del estudio y se comporta igual.

**3 · `uas_zones("-3.83,43.44,-3.78,43.48")`** — tres zonas con sus polígonos (15, 38 y 8
vértices), su `kind` (`REQ_AUTHORIZATION`), sus límites y `updated_at: 2026-06-08T10:30:47`
—la fecha de ENAIRE, noventa y cinco días de antigüedad— más `viewer_url:
https://drones.enaire.es/`.

**4 · `spots_near(43.4429, -3.9581, 40)`** — «Mirador de Liencres» a 1,02 km,
`difficulty: restringido`, `verification: verified`, `rating_avg: 4.0`, y
`note_on_verdicts` diciendo que esa dificultad es la del día en que se comprobó y no se
recalcula sola (#195).

**5 · `rules_catalogue()`** — las 10 reglas globales, `reviewed_through: 2026-08-12`,
`licence: CC-BY-4.0`, y el `notice` del propio catálogo como disclaimer, que es el que
explica qué significa `lead_time_verified: false`. Se prefiere al genérico a propósito: es
la frase que un consumidor de este conjunto de datos más necesita.

**6 · `uas_zones("esto no es una caja")`** — `available: false` y una nota **con un ejemplo
trabajado**: «`bbox` se escribe «oeste,sur,este,norte» […] Ejemplo: «-3.75,40.38,-3.65,40.46»».
El llamante es un programa que va a reintentar, así que una negativa que solo dice
«inválido» produce un bucle y una que enseña la forma produce una llamada corregida. **No
sale de la máquina**: la caja mal formada se rechaza aquí y ENAIRE no se llega a llamar.

## El modelo de coste, con los números que este repositorio ya midió

| herramienta | qué cuesta una llamada sin caché | tercero |
|---|---|---|
| `search_regulation` | **1 embedding facturado** de `gemini-embedding-2`: 10,85 tokens medidos por llamada (`costs.MEASURED_QUERY_EMBEDDING_TOKENS` / `EMBEDDINGS_PER_AGENT_QUERY`) → **0,0000020 €**, hasta **0,0000033 €** si salta el diccionario de la #218 y la variante inglesa viaja en el mismo `batchEmbedContents`. Más 1 o 2 búsquedas HNSW sobre 3.078 trozos. | Gemini (dinero nuestro) |
| `flight_requirements` | **1 llamada a servAIS** de ENAIRE (180-210 ms, 28.819 bytes medidos el 2026-09-11 sobre Santander) + 2 consultas a nuestro Postgres. **El motor es gratis**: puro, determinista, sin I/O. | ENAIRE (licencia, no dinero) |
| `uas_zones` | 1 llamada a servAIS, con la caché de `zone_cache.py` delante (10 min, caja ajustada a 0,05°). | ENAIRE |
| `spots_near` | solo nuestro Postgres (`spots.geog`, índice GIST desde la 0029). | — |
| `rules_catalogue` | solo nuestro Postgres, y con TTL en la propia ruta. | — |

**El caso peor de una llamada completa es ~0,0000033 € de tokens ajenos**, o sea 0,12 % de
lo que cuesta la respuesta del asistente (0,0027 €). La factura no es el riesgo; el riesgo
es la licencia de ENAIRE y el bucle.

### La frontera de la generación, y por qué es la decisión más importante de este ADR

**Ninguna herramienta llama a un modelo de lenguaje. Nunca.** `search_regulation` devuelve
pasajes y no un resumen.

Tres razones, y la tercera es la que manda:

1. **Dinero.** Una respuesta generada cuesta 0,0027 € medidos, mil veces el embedding.
   Pagar inferencia por un desconocido anónimo no tiene techo.
2. **Autoría.** El llamante *es* un modelo. Darle un segundo modelo nuestro es poner
   nuestro nombre en una frase que no ha escrito ninguno de los dos.
3. **La regla F6.** El motor decide QUÉ y el agente explica CÓMO. Devolver pasajes deja el
   CÓMO en el lado del llamante, que es donde la F6 lo pone; devolver prosa nuestra sobre
   el caso concreto de alguien sería cruzar la frontera desde el lado nuevo.

Lo demás que NO se expone, con su motivo: **datos de tenant** (no hay credencial en el
proceso), **el asistente** (`/v1/agent/*` es capacidad medida, con cupo y atada a los
rodajes de un estudio: es una función del producto, no un bien público) y **cualquier
escritura** (cinco GET, y `ToolAnnotations(read_only_hint=True)` lo dice en el protocolo y
no solo en la prosa).

## El modelo de abuso

**No hay autenticación y no puede haberla**: un agente anónimo es el llamante para el que
esto existe. Así que lo que acota es lo mismo que acota el mapa público, con la misma
forma y por el mismo argumento.

**Dos cubos globales nuevos que DEGRADAN**, en `rate_limits.py` con su razón escrita:
`REGULATION_SEARCH_PER_MINUTE` (60/min) y `REGULATION_SEARCH_PER_HOUR` (600/h).

- **Globales, porque es lo único que esta ruta puede ver con honradez.** Ni por IP (la API
  no la ve — ADR-055 — y leer `x-forwarded-for` aquí es la capa suplantable que la #216
  quitó de tres cupos), ni por identidad (un llamante MCP no tiene, por definición), ni por
  consulta (la caché ya acota una consulta a una llamada por TTL; lo que un cubo por
  consulta NO acota es el ataque, que consiste justo en variar la consulta).
- **Cuentan la llamada al PROVEEDOR y no la petición.** El orden es caché → semáforo →
  búsqueda, igual que el carril D1, y moverlo pone rojo
  `test_public_regulation.py::test_a_hit_spends_nothing_from_either_window`.
- **Degradan y no cortan.** Un 429 global sobre esto es el interruptor de lo que este ADR
  construye: un agente que recibe un 429 no le cuenta nada al piloto. Pasada la cota se
  sirve la última respuesta conocida de esa consulta si la hay —pasajes reales con sus
  fechas reales— y si no `available: false` con `Retry-After` **en un 200**, porque lo que
  dice es verdad: es una espera, no una avería.
- **SIN MEDIR, y lo dicen.** La ruta nace con el tope, así que no hay ritmo del que sacar
  un pico: los dos números salen del COSTE del camino, la disciplina de `WEBHOOK_META`.
  60/min es una llamada por segundo sostenida —la forma que ya usan los dos webhooks y la
  pareja de ENAIRE— y son 0,00012 € por minuto; 600/h son 0,86 € al mes sostenido. **El
  contador que falta es la línea `public_regulation_embedding`**, y hay que releer los dos
  números tras una semana de ella, exactamente como se hizo con `public_zones_upstream`.

**`flight_requirements` gasta los cubos del MAPA** (`ZONES_ENAIRE_PER_MINUTE`/`_PER_HOUR`)
y no una tercera pareja: lo que esos cubos acotan es *cuánto podemos martillear a ENAIRE*,
y al otro lado está el mismo servAIS. Dos presupuestos para una relación es como un tope
deja de significar algo.

**Y el tope por IP sigue pendiente y fuera de este carril.** Es el D2 del ADR-055: un
`EnvoyFilter` de límite local por IP en el Gateway COMPARTIDO de producción,
entregado como diff SIN aplicar en el repo de infraestructura. Cuando
se aplique, cubrirá también este nombre si el dueño lo publica en pro. **`apps/mcp` no
añade ningún tope propio**: habla con la API por HTTP y lo que se acota es la llamada al
proveedor, que ocurre en la API.

**`MAX_QUERY_CHARS = 500`** es lo único que hay entre los dos cubos y un llamante que
manda una novela por llamada: el embedding se factura por token, así que la longitud ES
coste. 500 caracteres son ~125 tokens, siete veces la pregunta más larga que ha recibido
este producto.

## La frontera legal (#223), y dónde está puesta

**Todas las herramientas llevan `disclaimer` en el CUERPO, en un campo requerido con
defecto.** En el cuerpo y no en una cabecera, y eso es la mitad de la decisión: un
resultado MCP es JSON que un modelo lee, y un modelo lee el cuerpo. Una cabecera la quita
cualquier cliente entre nosotros y el modelo que está a punto de escribirle a un piloto.

- **Se prefiere la frase de la API cuando la API contestó** (`DISCLAIMER` de
  `public_regulation.py`, `NOTICE` de `public_rules.py`), así que la frontera se redacta en
  un sitio. La copia de `apps/mcp` es solo para los caminos donde no hubo respuesta de
  arriba — y en ésos callarse sería peor, porque un resultado sin disclaimer es el que un
  modelo cita sin la salvedad.
- **Las descripciones de las herramientas se escriben como `description=` y NO como
  docstrings**, a propósito: `test_no_promises.py` barre los literales de cadena y **excluye
  los docstrings por posición**. La copia más consecuente de esta aplicación —lo que un
  modelo lee antes de decidir qué significa nuestra respuesta— tiene que estar DENTRO del
  barrido, y para eso tiene que ser un literal. `apps/mcp/src/lowlevel_mcp` está añadido a
  `PYTHON_TREES`.
- **Cada fuente lleva su fecha**: `vintage` en cada pasaje, `reviewed_at` y `source_url` en
  cada regla, `updated_at` de ENAIRE en cada zona, `checked_at` nuestro en cada respuesta.
- **Una ausencia se dice como ausencia en NUESTRAS fuentes**, nunca en el mundo. Y
  `available: false` y una lista vacía son respuestas DISTINTAS: la primera es «no pudimos
  preguntar», la segunda «preguntamos y no hay nada». Un agente ramifica por ese campo, y
  confundirlas es la mentira que este servidor no puede contar.

### El hueco que encontró el test, y que no estaba previsto

`evals.bench.PERMISSION_SHAPES` es **la mitad ESPAÑOLA** del catálogo del #223 — su propio
comentario lo dice: solo se copian las formas que puede producir una respuesta de chat, y
el asistente contesta en español. **`you can fly here, no restrictions` pasa de largo.**

Las descripciones de estas cinco herramientas son bilingües a propósito (el corpus lo es
desde la #36 y las preguntas llegan en los dos idiomas), así que cruzar solo contra la
mitad española habría dejado sin vigilar justo la mitad que un modelo angloparlante lee.

`apps/mcp/tests/test_disclaimer.py` carga el catálogo COMPLETO desde
`test_no_promises.py` con `importlib` —`FORBIDDEN_BY_LOCALE`, o sea `PERMISSION` +
`COMPLETENESS` + `PERMISSION_EN` + `COMPLETENESS_EN`— en vez de copiarlo: ya hay dos copias
de esa tabla en el repositorio y una tercera sería la que se separa. Y sigue cruzando
`PERMISSION_SHAPES` además, que es lo que falla si la réplica del banco crece un patrón
que el original perdió.

**Un test lo fija en la otra dirección también**
(`test_the_bench_replica_alone_would_NOT_have_caught_the_english`): si algún día la réplica
sí caza inglés, ese test se pone rojo y es buena noticia — dice que hay que reescribir el
argumento de este apartado en vez de dejarlo convertirse en mentira.

## El tenant: por qué NO hay centinela de plataforma

`retrieve()` exige `tenant_id` sin defecto a propósito, y su cabecera explica por qué: es
lo que hace imposible que un sitio nuevo que busque en el corpus se olvide de pagar su
embedding. **Un llamante MCP no tiene tenant, por construcción.**

`usage_events.tenant_id` es **NOT NULL** y lleva clave ajena contra `organization`. Son
las tres salidas que la #195 enumeró para la reclasificación de spots, y aquí son las
mismas tres:

1. **Cobrárselo a alguien.** No hay nadie: nadie ha pedido nada y no hay autor.
2. **Un centinela de plataforma en `organization`.** **Rechazado.** Es una fila falsa en la
   tabla de estudios, o sea un estudio que toda pantalla que cuenta estudios tendría que
   aprender a saltar, y una factura que nadie puede leer. Es además una migración y una
   decisión sobre qué significa esa tabla — que es exactamente lo que la #195 dejó abierto
   y no se cierra de paso al pasar por aquí.
3. **Dejarlo fuera de `usage_events`, con un contador que SÍ existe.** ← **elegido.**

Lo que se escribe en su lugar: **`retrieve()` acepta `tenant_id: str | None`, y `None`
sigue sin ser un defecto.** Un sitio nuevo aún no puede llamar a esa función sin contestar
la pregunta por escrito; lo que pierde es la posibilidad de contestarla por accidente. Con
`None` no se escribe fila y se escribe **línea**: `public_regulation_embedding`, con el
modelo, los tokens y cuántas variantes se embebieron — más los dos cubos de
`rate_limit`, que es la forma que el mapa público ya usa para una llamada a un tercero que
no se puede imputar a nadie.

Medido en la ejecución de hoy, dos llamadas reales:

```json
{"model": "gemini-embedding-2", "tokens": 11, "variants": 1, "_msg": "public_regulation_embedding"}
{"model": "gemini-embedding-2", "tokens": 15, "variants": 1, "_msg": "public_regulation_embedding"}
```

## Tres cosas que se midieron y habrían fallado solo en producción

### 1 · El `Host` por defecto del SDK es un 421 en cada llamada

Lo más caro de este fichero y lo único que **no puede fallar en un portátil ni en CI**.
`streamable_http_app()` tiene `host="127.0.0.1"` por defecto, y el SDK lee eso como «es un
servidor local» y **enciende la protección contra DNS rebinding con la lista limitada a
localhost**. Medido el 2026-09-13 contra el SDK 2.2.0:

| cómo se construye la app | `Host: mcp.lowlevel.now` | `Host: 192.0.2.7:8004` (la sonda) |
|---|---|---|
| el defecto (`host="127.0.0.1"`, nada más) | **421** | **421** |
| `host="0.0.0.0"`, nada más | 200 — y también `evil.example.com` | 200 |
| `host="0.0.0.0"` + `allowed_hosts` ← esto | 200 | 421, y `/healthz` 200 |

La primera fila es lo que escribe cualquiera: detrás de un Gateway que reenvía el `Host`
real es un 421 en absolutamente todas las peticiones, con un cuerpo de cuatro palabras y
ninguna pista de que lo ha hecho un defecto. La segunda fila es lo que se busca para que la
primera deje de pasar, y **apaga la protección en silencio** — el middleware se
autodesactiva cuando no recibe ajustes.

Y la mitad que se habría descubierto por un pod que nunca llega a `ready`: **la sonda del
kubelet manda `Host: <podIP>:<port>`**, que no está en la lista. `/healthz` sobrevive
porque un `custom_route` queda FUERA del middleware de seguridad del transporte, así que la
sonda pasa y `/mcp` sigue comprobado. Las dos mitades están fijadas en
`apps/mcp/tests/test_host_header.py`, y `MCP_ALLOWED_HOSTS` se registra en el log de
arranque porque su estar mal es invisible.

### 2 · Los límites de una zona son NÚMEROS, y el primer modelo dijo texto

`ZoneSeen.lower_limit: str | None` y cada llamada real a Santander era un **500**: ENAIRE
contesta `0.0` y `900.0`, floats, y los ejemplares del test no. Se arregla adoptando la
forma que `AirspaceZone` de `geo.py` ya tiene —valor y referencia vertical por separado,
`lower`/`lower_reference`— que es la respuesta del producto a esta misma pregunta y la que
evita el error de las unidades que una vez leyó pies como metros.

**Encontrado conduciendo la herramienta de punta a punta**, no por un test de formas. Es
la razón de que esa ejecución esté en este ADR.

### 3 · Un `AsyncSession` no sirve dos consultas a la vez

`nearest_aerodrome_km` volvía `None` con LEXJ a 4,0 km. En el log,
`spot_aerodromes_unavailable` con el mensaje de SQLAlchemy: *«this session is provisioning
a new connection; concurrent operations are not permitted»*. Poner `_protected` y
`_nearest_aerodrome` juntos en un `gather` las hace competir por la misma sesión, y como
las dos capturan su propia excepción **el síntoma no es un 500: es un campo silenciosamente
vacío para siempre**. Arreglado: la llamada a ENAIRE (httpx2, sin sesión) sigue concurrente
y las dos consultas van una detrás de otra.

> **PARA EL COORDINADOR: `community/classification.py::classify_point` tiene el MISMO
> `gather` y por tanto el mismo fallo.** Reúne `_zones` (httpx2), `_protected` (sesión) y
> `_nearest_aerodrome` (sesión), así que en cada clasificación de un spot una de las dos
> consultas de base pierde. Efecto medible: `aerodromes_available` sale `false` y
> `nearest_aerodrome_km` no entra nunca en el veredicto, de modo que **la regla de los 8 km
> de `AERODROME_RESTRICTED_KM` no ha mordido nunca** — lo que salva la mayoría de los casos
> es que el polígono del CTR suele cazarlos igual. No se toca aquí: es fichero de otro
> carril y arreglarlo cambia veredictos guardados, que es una conversación con el dueño.

## La frontera de RLS, que es la única cosa aquí que podría filtrar

`GET /v1/public/regulation/requirements` lee `permit_rules`, cuya política de lectura es
`USING (tenant_id IS NULL OR tenant_id = app_current_tenant())`. Las conexiones están
agrupadas, así que **en una cuya última usuaria fue un estudio, `app.tenant_id` sigue
puesto** — y no limpiarlo serviría las reglas propias de ese estudio a un llamante anónimo,
en silencio y solo a veces.

`public_rules()` llama a `set_tenant_context(session, "")` **explícitamente**, que es la
misma franqueza por la que existe `community.context.set_user_context(None)`, y
`app_current_tenant()` es `nullif(current_setting(...), '')`, así que la cadena vacía de
verdad es NULL y de verdad deja solo las filas globales. Además el `SELECT` escribe
`tenant_id IS NULL` a mano: si la política se relajara algún día, la ruta seguiría leyendo
solo el catálogo. Lo fija
`test_public_regulation.py::TestTheRulesAreReadWithTheTenantContextCLEARED`, contra los
statements que la sesión recibió, que es lo único observable.

Tampoco se consulta ningún `TenantRuleOverride`, por la razón inversa: un código
desactivado es la decisión de un estudio sobre su propia operación, y aplicarla a todo el
mundo sería ese estudio editando la respuesta pública.

## Qué no lleva refusal, y es a propósito

El llamante es un programa. Toda entrada mala en las dos rutas nuevas la rechaza la
validación de FastAPI (`min_length`, `ge`/`le`), que contesta 422 nombrando el campo —
bastante más útil a un agente que una frase en español —, así que **estas dos rutas no
añaden nada a `refusals.py` ni al catálogo de mensajes**. Lo único que NO es una negativa
es un punto fuera de España: eso es una RESPUESTA (`covered: false`), la forma que
`community.classification` ya eligió, porque «esto no lo cubrimos» es información y no una
petición rechazada.

## Despliegue

- **`apps/mcp`**, imagen `europe-west1-docker.pkg.dev/YOUR_LEGACY_PROJECT/lowlevel/mcp` (hoy `…/YOUR_PROJECT/lowlevel/mcp`),
  puerto **8004**, granian con 2 trabajadores, `uid 1001`, sin paquetes de sistema y sin
  binarios ajenos: es la imagen más pequeña de las cinco.
- **`infra/kustomize/base/mcp/`**: Deployment (2 réplicas, `RollingUpdate`,
  `topologySpreadConstraints`, sondas en `/healthz`, `preStop sleep 5`), Service
  (`lowlevel-mcp-svc`, 80 → `http`), PDB. **Sin ServiceAccount** (no toca ningún bucket) y
  **sin un solo `secretKeyRef`** — el único workload del producto que no pide nada.
- **`HTTPRoute` SOLO en el overlay de stg** (`mcp.lowlevel.now`), fuera de `base/` y por la
  razón del ADR-055: **el overlay de pro parchea `parentRefs` de TODOS los `HTTPRoute` por
  `kind` y sin nombre**, así que una ruta en `base/` la adoptaría producción sola.
  Olvidarse deja pro CERRADO, que es la dirección segura.
- `.github/workflows/release-mcp.yaml` es `release-worker.yaml` con el nombre sustituido, y
  **está comprobado**: deshacer la sustitución reproduce el otro fichero byte a byte.
  `release.yaml` gana el trabajo `mcp` y la entrada en `CONOCIDAS`; **no entra en el
  `images` por defecto**, porque se libera cuando cambia y ése es otro ritmo.
- `docker-compose.yml` + `.override.yml`: servicio `mcp` en 8004 con recarga en caliente.
  Arranca **healthy** y las cinco herramientas contestan a través de la red de compose.

## Lo que decide el dueño

1. **Si `mcp.lowlevel.studio` se publica en producción.** Hoy NO hay `HTTPRoute` de pro, a
   propósito. Publicarlo es copiar un fichero al overlay de pro con el otro hostname.
2. **`*.lowlevel.now` NO TIENE REGISTRO DNS PÚBLICO** —vuelto a medir hoy, igual que el
   ADR-055— así que `mcp.lowlevel.now` **solo resuelve dentro de la LAN o la VPN** y un
   agente de internet no llega. TLS no hace falta (`wildcard-lowlevel-now-tls` ya cubre el
   comodín). Hace falta un registro proxado en Cloudflare, y es del dueño.
3. **Cloudflare Access (#237) cubre `*.lowlevel.now` y solo dejaría pasar al dueño.** No
   está aplicada hoy, así que no hay conflicto — pero **un servidor MCP detrás de un login
   de Access es un servidor que ningún agente puede usar**, y una app de *Bypass* sobre este
   host entero quitaría justo la protección que la #237 compra. Es una decisión.
4. **Los registros públicos de servidores MCP.** Dar de alta `mcp.lowlevel.studio` en los
   directorios es lo que convierte esto en descubrimiento de verdad, y es publicar en
   nombre de la empresa: no se hace desde aquí.
5. **Releer los dos topes** tras una semana de `public_regulation_embedding`, como se hizo
   con `public_zones_upstream`. Hasta entonces su `reason` no puede perder el `SIN MEDIR`.

## Enmienda 2026-09-13 — publicado en producción el mismo día

El dueño, al leer que el servidor quedaba solo en stg: «¿por qué no está el MCP público? Si es solo de consulta». Decisión tomada: `mcp.lowlevel.studio` se publica en producción (`overlays/pro/httproute-mcp.yaml`, copia de la de stg con el hostname y el `parentRefs` de pro), `MCP_SERVER_URL` de `apps/web/src/lib/agents.ts` pasa a esa dirección y `/llms.txt` la anuncia. El argumento de «el dueño decide después de verlo» era suyo y lo cerró. Lo que sigue pendiente y no cambia: el tope por IP en el Gateway (D2, diff sin aplicar), el registro en los directorios de MCP y la relectura de los dos cubos de `regulation/search` tras una semana.
