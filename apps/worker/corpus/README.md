# Regulatory corpus

The knowledge the agent cites when it explains *how* to comply. The deterministic
permit engine decides *what* a flight needs; this corpus only explains and cites.

## Dónde viven los ficheros (issue #172)

Los PDF **no están en el repositorio** (`files/.gitignore`): son 85 MB de
publicaciones de terceros, algunas con la redistribución restringida. Eso es una
decisión y sigue en pie; lo que ha cambiado es que ya no significa «viven en un
portátil».

| Entorno | Almacén | Quién lo lee |
|---|---|---|
| local | `apps/worker/corpus/files/` | tú, con `uv run` |
| stg | `gs://YOUR_LEGACY_PROJECT-corpus-stg` | el pod del worker, con su propia identidad |
| pro | `gs://YOUR_LEGACY_PROJECT-corpus` | ídem |

La clave del objeto **es la ruta del manifiesto**, sin prefijo: `gs://…/aesa/x.pdf`
y `files/aesa/x.pdf` son el mismo listado. Un bucket por entorno, y el motivo
está en `aerset_worker/corpus/store.py`: un documento ya declarado y
*sustituido* en el bucket llegaría a producción en la siguiente ingesta sin que
nadie lo decida, y la credencial de stg vive en un fichero descargable que no
tiene por qué alcanzar el corpus que cita el asistente de producción.

La cuenta del worker tiene `storage.objects.get` **solo** sobre esos dos buckets
(rol `aersetCorpusReader`, ver `infra/gcp/storage.sh`). No puede listarlos, no
puede escribir en ellos y no tiene lectura de contenido en ningún otro sitio.

## Adding a document

1. Get the current PDF from the source (AESA, MITECO). Drop it under `files/`,
   e.g. `files/aesa/guia-a2.pdf`.
2. Add or enable its `[[document]]` block in [`manifest.toml`](manifest.toml).
   Set exactly one of `path` (the file you dropped) or `url` (a public document).
   Fill `source`, `doc_type`, `vintage`, and — for MITECO — `license`/`attribution`.
3. Set `enabled = true`.

### Solo una parte de un fichero: `pages`

Un PDF que es una RECOPILACIÓN —varias guías dentro del mismo fichero— entra por
partes. `pages = "37-203, 297-331"`, 1-based e inclusivo tal y como el documento
numera sus propias páginas, y **solo sobre un `path`**: una página web no tiene
páginas y aceptarlo ahí sería un recorte que nadie hizo.

**Varias entradas pueden compartir un mismo `path`.** Cada una se identifica por
su rango (`file://…#page=37-203`), así que no chocan en la clave `(source, url)`
— y son varias a propósito: la cita dice qué guía es, y `_MAX_POR_DOCUMENTO` en
`packages/shared-domain/.../aerset_domain/retrieval.py` limita los trozos POR
DOCUMENTO, así que fundir
tres guías en una fila deja que la más larga ahogue a las otras dos.

Tres cosas que se comprueban solas y conviene saber por qué:

- **Los rangos no pueden solaparse ni ir desordenados.** Un solape paga dos veces
  el mismo texto y le da a la búsqueda dos copias de él.
- **Un rango que se sale del documento es un error**, no un recorte más corto:
  significa que el fichero del almacén no es la edición que describe la entrada.
- **El rango se ata a una EDICIÓN.** Una revisión nueva mueve las páginas sin
  cambiar nada más; hay que volver a medirlas con el índice delante. Por eso
  `vintage` lleva la revisión.

El caso para el que se escribió es la guía EASA de categoría específica
(issue #36): 617 páginas de las que 271 son los dos reglamentos europeos que este
corpus ya sirve en castellano, más un PDRA que ya está suelto. El razonamiento
completo, con lo medido, está en el propio `manifest.toml`.
4. Súbelo al entorno que toque y **después** ejecuta la ingesta allí. Son dos
   actos: subir un fichero no cambia el corpus de nadie.

```bash
# Modo de prueba (por defecto): dice qué subiría y no escribe nada.
uv run python scripts/sync_corpus_files.py local-a-stg
uv run python scripts/sync_corpus_files.py local-a-stg --ejecutar
uv run python scripts/sync_corpus_files.py stg-a-pro --ejecutar
```

Tres propiedades de ese script, y ninguna es un `--force`: el bucket de cada
entorno está escrito en el código y no en una variable; las rutas van en un solo
sentido —`pro` no es origen de ninguna, así que el corpus de producción no puede
volver hacia atrás—; y sube **lo que el manifiesto declara**, nunca lo que haya
en el directorio. Se ejecuta con **tus** credenciales de GCS, no con las del
worker: esa cuenta no puede escribir en estos buckets.

## Ingesting

From the repo root:

```bash
# Real embeddings via Ollama (the chosen runtime): `ollama pull bge-m3` first,
# then serve it. Same model and 1024-dim as the schema, no ~2 GB in the image.
EMBEDDINGS_BACKEND=ollama EMBEDDINGS_URL=http://localhost:11434 \
  uv run python -m aerset_worker.ingest_corpus

# A single source:
EMBEDDINGS_BACKEND=ollama uv run python -m aerset_worker.ingest_corpus --only AESA

# Dev embeddings — pipeline only, vectors are NOT semantic (tests/local):
uv run python -m aerset_worker.ingest_corpus

# bge-m3 in-process instead of Ollama (~2 GB ONNX download, no server):
EMBEDDINGS_BACKEND=bge-m3 uv run --extra embeddings python -m aerset_worker.ingest_corpus
```

> The **API must embed queries with the same backend** it was ingested with, or
> retrieval returns noise. Set `EMBEDDINGS_BACKEND`/`EMBEDDINGS_URL` on the API
> to match (e.g. `ollama` + `http://localhost:11434`).

Re-running is safe, and the summary line says what each document cost:

| estado | qué pasó | qué se paga |
|---|---|---|
| `unchanged` | mismo texto y mismo embedder | nada |
| `metadata` | el manifiesto cambió, el texto no | nada: no se re-trocea ni se re-embebe |
| `re-embedded` | mismo texto, **otro** `EMBEDDINGS_BACKEND` | los embeddings del documento entero |
| `re-chunked` | mismo texto y mismo backend, **otro** `CHUNKER_VERSION` | ídem |
| `updated` | el texto cambió (documento nuevo, o extractor nuevo) | ídem |
| `created` | no estaba | ídem |

**El checksum es del CUERPO, así que no puede decir si el vector sigue siendo el
bueno** — y hasta la issue #80 era lo único que se miraba. Cambiar el backend y
volver a ingerir devolvía `unchanged` para todo documento cuyo PDF no se hubiera
movido, y sus vectores se quedaban en el espacio del modelo anterior mientras la
API preguntaba en el nuevo. Medido en local el 2026-08-12, diez días después de
la mudanza a `gemini`: **dos de veintitrés documentos seguían en `ollama`**, 38
trozos, a distancia coseno **0,97–1,02** contra **0,20–0,32** del mejor acierto
real. Invisibles a cualquier pregunta, sin un solo error y con el contador
diciendo 23. Por eso el embedder entra en la condición de salto.

Y tres estados más, que son los que antes acababan todos en el mismo sitio
—una excepción, una línea de log y un resumen que terminaba en verde—:

| estado | qué pasó | qué lo arregla |
|---|---|---|
| `missing` | el manifiesto lo declara y el almacén no lo tiene | subirlo (`sync_corpus_files.py`) |
| `denied` | el almacén contestó 403 | un binding, NUNCA volver a subirlo |
| `unreadable` | se alcanza y no sale texto | mirar el documento |

**La ingesta ahora sale con código distinto de cero si alguno de esos aparece.**
El 2026-08-12, dentro del pod de stg: 21 `missing corpus file`, 2 `unchanged`, y
el proceso terminó diciendo que todo había ido bien.

## Retirar un documento: `--purge-extra`

> **Hasta el 2026-08-21 retirar del manifiesto NO borraba nada**, y hay que
> saberlo para leer cualquier entorno que lleve sin purgar desde entonces: el
> runner solo recorría las entradas `enabled` y nada barría lo que sobraba, así
> que un documento con `enabled = false` seguía en `corpus_chunks`, seguía
> entrando en la ventana de `retrieve` y seguía citándose. Retirar de verdad era
> un `DELETE` a mano con el rol dueño.

```bash
# Ingiere lo que el manifiesto declara y DESPUÉS retira lo que ya no declara.
uv run python -m aerset_worker.ingest_corpus --purge-extra
```

Imprime los tres números —cuántos sobran, cuántos trozos se llevan, cuántos
quedan— y una línea por documento retirado. Cuatro propiedades, todas en
`aerset_worker/corpus/purge.py`:

- **Es un acto de una persona.** No lo llama ningún trabajo programado y no
  puede: es la única operación del corpus que no se deshace volviendo a
  ejecutarla. Un documento re-ingerido cuesta ~0,12 €; uno borrado del que ya no
  queda el PDF no vuelve por ningún camino.
- **Mirar antes NO necesita un modo de prueba**: `corpus_health` ya publica esas
  mismas filas como `extra` cada mañana, con su título y su motivo, y sale de la
  MISMA definición (`review.declared_keys`).
- **Va después de la ingesta y no se ejecuta si la ingesta dejó documentos
  fuera.** Con ficheros que el almacén no tiene, el corpus está en un estado que
  nadie ha comprobado, y ése es exactamente el momento en que un borrado
  irreversible no corre.
- **Dos frenos, y el segundo se escribió porque ya se cobró un corpus**: se
  rechaza un manifiesto sin ninguna entrada `enabled`, y uno que **no reconoce
  ninguna fila de esta base** — apuntar a otro manifiesto no da error, da un
  borrado completo. El 2026-08-21 el propio banco de pruebas de ese módulo se
  llevó los 26 documentos y los 3.142 trozos del corpus local en 1,17 s y con
  diez tests en verde.

`corpus_health` sigue contando `extra` **sin encender la luz roja**, y el
argumento cambió de cimiento sin cambiar de conclusión: ahora sí hay un remedio,
pero cuesta un borrado irreversible que decide una persona, no algo que despierte
a nadie a las tres de la mañana.

## Qué avisa de que el corpus está desfasado

El trabajo diario `corpus_health` (07:00), y desde la issue #172 hace la
comparación en vez de contar filas: carga cada documento, lo extrae con el
extractor de HOY y compara el checksum y el embedder con lo que hay ingerido —
llamando a la MISMA función que usa la ingesta para decidir qué no comprar
(`ingest.is_up_to_date`), para que el informe y la ingesta no puedan discrepar.

Si algo no cuadra, **cierra su fila de `job_runs` en `error`**, que es lo único
que el vigilante lee; a los dos fallos seguidos manda correo. No arregla nada:
reingerir cuesta ~0,12 € y es una decisión de una persona.

Lo que costaba no tenerlo: stg y producción sirvieron durante cuatro meses texto
extraído por el motor que la issue #138 quitó por licencia. Mismo documento,
`923ffba4…` aquí contra `dcbfec84…` allí. Ni un error, ni una línea de log, y el
contador diciendo 23.

> **En local puede salir rojo por el embebedor y no es un falso positivo.** El
> contenedor del worker trae `EMBEDDINGS_BACKEND=dev` por defecto, y si ingeriste
> el corpus desde el host con `gemini`, los 23 documentos salen `stale` — que es
> exactamente lo que pasaría si ejecutaras la ingesta ahí: se re-embeberían
> enteros. Pon el mismo backend en los dos sitios, o ejecuta la salud desde el
> host.

## Ejecutar la ingesta en un entorno desplegado

No está programada, y es una decisión (#172): re-embebe, la pasada completa
cuesta ~0,12 €, y el corpus cambia cuando lo cambia una persona. Lo que sí se
puede es lanzarla desde el clúster, con la identidad propia del worker:

```bash
kubectl --context $CTX_STG -n aerset exec deploy/aerset-worker -- \
  python -m aerset_worker.ingest_corpus

# Con la retirada de lo que el manifiesto ya no declara (ver arriba):
kubectl --context $CTX_STG -n aerset exec deploy/aerset-worker -- \
  python -m aerset_worker.ingest_corpus --purge-extra
```

El `--context` no es adorno: stg y pro viven en clústeres distintos y los dos
comandos son idénticos salvo por él (`infra/RUNBOOK.md`).

The runner connects as the **owner** role (`ADMIN_DATABASE_URL`) because the
corpus tables are reference data the API role only reads.

## What happens

`ingest_corpus` reads the manifest → `extract` turns each PDF/HTML into clean
text (PyMuPDF, Markdown with tables) → `ingest` chunks it on paragraph
boundaries, embeds each chunk and upserts into `corpus_documents` /
`corpus_chunks`. The API's `/v1/agent/.../briefing` endpoint then retrieves and
cites these chunks.

> This corpus supports planning and explanation. It is **not legal advice**.
> Every citation shows its source and vintage; the operator verifies the current
> regulation with AESA/ENAIRE.
