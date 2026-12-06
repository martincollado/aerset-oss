# ADR-063: Presupuesto de latencia: ninguna lectura por encima de 1 s en el p95 sin justificarla

**Fecha**: 2026-11-02 · **Estado**: aceptado · **Aceptado por**: Martin Collado, el dueño,
el 2026-11-02, con las enmiendas del p95, los streams, las sondas y la plantilla de ruta
([`DECISIONES.md`](../decisiones/DECISIONES.md)) · **Sustituye**: —

Es una norma **preventiva**: nace de un incidente medido en otro proyecto del dueño y no
describe ningún problema conocido de Aerset. Las secciones Contexto a Consecuencias no
dependen del stack; el anexo dice cómo se aplican aquí.

## Contexto

El 2026-11-02, en otro proyecto del dueño (una API Python de un solo proceso asyncio), la web
dejó de responder mientras se usaba de forma intensa. Lo medido en producción:

- La base de datos estuvo ociosa todo el tiempo: sus consultas tardaban milisegundos.
- Tres lecturas tardaban **4–7 s cada una sin carga**: reclasificaban cada cargo contra unas
  225 reglas y, por cada pareja cargo-regla, volvían a normalizar el mismo texto (**~244 000
  normalizaciones por petición**).
- Cada clic lanzaba **7 lecturas**. Al ser trabajo de CPU sobre un único bucle de eventos se
  ejecutaban una tras otra: la cola llegó a **20–30 s**, la web abortaba a los 10 s y hasta la
  sonda de salud caducaba, de modo que el pod podía salir del servicio.
- El contenedor estaba estrangulado por su límite de CPU, lo que duplicaba el tiempo de pared.

Ninguna prueba avisó: los tests comprueban que el resultado es correcto, no lo que cuesta. El
fallo creció en silencio con los datos hasta que un uso intenso lo hizo visible. Arreglado sin
cambiar el resultado (quitando trabajo repetido, no cambiando de lenguaje), las lecturas
pasaron a **0,23–0,37 s** de CPU por petición.

**Por qué se aplica aquí.** Aerset reúne las condiciones del incidente: una API FastAPI
asíncrona con SQLAlchemy sobre asyncpg, un motor de reglas de permisos que se evalúa por
aeronave y por rodaje, listas que crecen con los datos de cada estudio, un límite de CPU en
los pods y una sola sonda (`/healthz`) para arranque, disponibilidad y vida. Nada de esto está
medido como problema hoy; la norma fija el criterio antes de que lo sea.

## Decisión

1. **Presupuesto.** Ninguna petición de lectura que vea el usuario pasa de **1 s en el p95** en
   producción, medido por ruta. La mediana se mira como referencia y el máximo se vigila siempre,
   pero no son el criterio: en el incidente el daño era la COLA, y una mediana sana puede
   convivir con peticiones que esperan 20–30 s detrás de las demás.
   - Si una lectura necesita más (un informe, una exportación, una llamada a un tercero lento),
     se justifica por escrito junto al código y se saca del camino síncrono (trabajo en segundo
     plano con estado consultable; el worker ya existe) o se cachea.
   - **Lo que se transmite en directo no se mide por su duración total.** Un stream (los turnos
     del asistente por SSE, que pueden durar minutos y tienen 300 s de tope en el balanceador)
     se mide por el **tiempo hasta su primer evento**, que cumple el mismo presupuesto. Su
     duración completa no entra en el p95 de la ruta.
   - **Las llamadas a terceros son excepciones conocidas, no exentas.** Meteorología
     (Open-Meteo, AEMET), servicios de ENAIRE y geocodificación pueden tardar más de 1 s por
     causas ajenas. Cada ruta que dependa de uno lleva su justificación escrita, su tiempo de
     espera explícito y, donde el dato lo permita, caché; la parte propia de la ruta sigue
     dentro del presupuesto.
2. **Medir antes de arreglar, y con lo real.**
   - La fuente de verdad son los logs de acceso por ruta (mediana y máximo), no la sensación.
   - Se perfila con datos reales donde corre, en caliente, y se separa **CPU** de **espera**
     (base de datos, red, estrangulamiento). Un perfil en frío o en otra máquina engaña.
   - Antes de culpar al lenguaje o a la base de datos, se mira dónde se va el tiempo.
3. **Nada de CPU pesada en el bucle de eventos.** En un servidor async el cálculo bloquea a
   todos, incluida la sonda de salud. Lo pesado se hace barato (puntos 4–6), se lleva al worker o
   a un hilo (`asyncio.to_thread`). La sonda no puede quedar detrás de ese trabajo, y una
   sonda de vida que caduca bajo carga convierte la lentitud en caída: reinicia el pod justo
   cuando más se le necesita y pasa su carga al resto. Por eso la sonda de vida no puede ser más
   exigente que la de disponibilidad (ver Consecuencias).
4. **No repetir trabajo puro.**
   - Lo que no cambia dentro de un bucle se calcula fuera del bucle.
   - Las funciones puras se memoizan. La clave de caché cubre **todas** las entradas, y para
     conjuntos de reglas o configuración es una huella de su **contenido** (no la identidad del
     objeto en memoria): editar una regla invalida sola.
   - El estado que el usuario cambia se lee siempre fresco. La caché guarda cálculos, no
     decisiones.
   - Una caché en memoria es **por proceso**: nada que deba verse igual en todas las réplicas o
     workers puede depender de ella.
5. **No cargar lo que no se lee.** Las columnas grandes (JSON crudo de terceros, blobs) no se
   decodifican en las consultas que no las usan; si algo las tocara por error, debe fallar en
   voz alta, no cargarlas a escondidas.
6. **Lo inmutable se descarga una vez.** Un objeto que nunca se sobrescribe (subida solo-crear,
   nombre versionado por contenido) se cachea por su URI.
7. **Contar lecturas por acción, no solo su tiempo.** Cada acción del usuario tiene una sola vía
   de refresco. En las pantallas con acciones en serie se documenta cuántas lecturas lanza un
   clic, y duplicar una lectura cara (la misma página pidiéndola por dos caminos) es un defecto.
8. **Primero lo que ya existe.** Caché en proceso con la biblioteca estándar. Nada de
   infraestructura nueva para resolver lo que arregla quitar trabajo repetido; y el ADR-003
   (solo PostgreSQL, sin Redis) sigue en pie: una caché compartida exigiría su propio ADR.
9. **Recursos según lo medido.** Los límites de CPU y memoria se fijan con datos de uso y
   estrangulamiento. Si el servicio se estrangula en uso normal, se sube el límite **y** se busca
   por qué consume tanto: subir recursos no sustituye al arreglo.
10. **Toda optimización demuestra que no cambia el resultado**, con una prueba proporcional a lo
    que cambia:
    - **Un cálculo puro reescrito** (el motor de reglas, una normalización, una agregación en
      Python): una prueba que compara la implementación nueva con la anterior, conservada en el
      test como referencia, con entradas variadas y una prueba en negativo que demuestre que
      detecta un fallo; y, cuando se pueda, la comparación de la salida vieja y la nueva con
      datos reales.
    - **Un cambio de consultas** (quitar un N+1, un `defer`, un índice, un `selectinload`): basta
      con que los tests de resultado que ya cubren la ruta sigan en verde y con que el número de
      consultas por petición baje, medido (punto 7 y la guardia de Consecuencias). Conservar la
      consulta vieja en el test no compra nada aquí.
    - Donde haya dinero (planes, cupos, cobros), además, el resultado de antes y de después el
      mismo día.

Cómo se hace cumplir: el punto 10 va en la sección «Cómo se ha comprobado» de la plantilla de PR
y, si el cambio toca alguna casilla de riesgo, en la revisión del diff entero (advisor o
`/code-review`), como ya exige la plantilla. Los puntos 1 y 7 se comprueban tras cada
despliegue que toque una pantalla, con los logs de acceso. Pendiente: una guardia en CI (ver
Consecuencias).

## Descartado

- **Reescribir el núcleo en otro lenguaje.** Descartado como primer paso: en el incidente la
  mayor parte del tiempo era trabajo repetido, que en cualquier lenguaje sigue siendo repetido.
  Queda abierto solo si, tras quitar la repetición, un cálculo medido sigue fuera de presupuesto.
- **Solo subir CPU o réplicas.** Descartado como único arreglo: escala el desperdicio, y las
  cachés en memoria no se reparten entre réplicas sin más diseño.
- **Una caché compartida desde el principio.** Descartado: añade red, despliegue y un punto de
  fallo para algo que una caché en proceso resuelve, y choca con el ADR-003.
- **Más tiempo de espera en la web.** Descartado: esconde el problema y alarga la cola.

## Consecuencias

- Gana: pantallas que responden con datos reales y uso intenso, y un criterio escrito antes del
  primer incidente.
- Cuesta: medir y documentar el coste de las lecturas nuevas, y escribir pruebas de
  equivalencia en cada optimización.
- Riesgo aceptado: una caché con la clave incompleta sirve un resultado viejo. Mitigación: clave
  por contenido de **todas** las entradas, prueba de que editar la entrada cambia la clave, y el
  estado del usuario fuera de la caché.
- Pendiente, no hecho por este ADR (cada uno sería su propio PR), en este orden:
  1. **La plantilla de ruta en el log.** La línea `http_request` guarda el `path` concreto
     (`/v1/shoots/<uuid>`), así que hoy no se puede sacar el p95 de UNA ruta sin agrupar a mano.
     Un campo `route` con la plantilla de FastAPI (`/v1/shoots/{shoot_id}`) en la misma línea es
     lo que hace medible el punto 1, y va antes que todo lo demás.
  2. Medir el p95, la mediana y el máximo por ruta de las lecturas actuales y anotar cuáles
     pasan hoy de 1 s. Este ADR no afirma que alguna lo haga.
  3. **Guardia en CI por número de consultas, no por tiempo.** Los tiempos en CI son inestables;
     el número de consultas no. Un contador con `event.listen(engine.sync_engine,
     "before_cursor_execute", …)` en los tests de las rutas calientes, con un tope por ruta que
     solo puede bajar sin una decisión escrita.
  4. **Separar el presupuesto de las sondas.** Hoy las tres usan `/healthz`, y la de vida
     (periodo 30 s, tiempo de espera 10 s) puede reiniciar un pod con el bucle ocupado. La de vida
     tiene que dar más margen que la de disponibilidad: que un pod lento salga del servicio está
     bien; que se reinicie por estar ocupado, no.
  5. Aviso en producción (`infra/monitoring/vmrule-aerset.yaml`) cuando el p95 de una ruta pase
     de 1 s.

## Anexo: cómo se aplica en Aerset

Solo lo que existe en el repositorio.

- **Latencia por ruta.** El middleware ASGI de `packages/shared-domain/src/aerset_domain/observability.py`
  escribe una línea `http_request` por petición, con `method`, `path`, `status` y `duration_ms`
  (logger `aerset.request`), también `http_request_failed` en los 500. El p95, la mediana y el
  máximo por ruta se sacan de esos logs en VictoriaLogs (ver `infra/monitoring/README.md`). El
  campo es `path` (con lo sensible tachado), no una plantilla de ruta: hasta que exista el campo
  `route` (pendiente 1), las rutas con identificador hay que agruparlas al consultar.
- **Streams.** El middleware mide la duración COMPLETA de la respuesta, así que las rutas del
  asistente que transmiten por SSE salen con la duración del turno entero. Se excluyen del p95
  al consultar y su tiempo hasta el primer evento se mide aparte (punto 1).
- **Sondas.** `infra/kustomize/base/api/deployment.yaml`: arranque cada 5 s (24 fallos), disponibilidad
  cada 10 s (3 fallos, 5 s de espera) y vida cada 30 s (10 s de espera), las tres sobre
  `/healthz` (pendiente 4).
- **Perfil en el pod, con datos reales y solo lectura.** `kubectl -n aerset exec -i <pod> --
  python - < perfil.py`, con `cProfile` sobre la función del endpoint ejecutada una vez antes
  para medir en caliente, y `time.process_time()` frente a `time.perf_counter()` para separar CPU
  de espera.
- **Estrangulamiento.** `cat /sys/fs/cgroup/cpu.stat` dentro del contenedor (`nr_throttled`,
  `throttled_usec`). El script de medición comparte el límite con el servidor: sus tiempos de
  pared son orientativos. Los límites viven en `infra/kustomize/base/<servicio>/deployment.yaml`
  y en los parches de `infra/kustomize/overlays/`; la API tiene hoy `limits.cpu: 500m`.
- **Procesos.** La imagen de producción de la API arranca granian con 2 workers y 4 hilos de
  ejecución (`apps/api/Dockerfile`): cada worker tiene su propia memoria, así que una caché en
  proceso se calienta dos veces y no se comparte (punto 4). La sonda de arranque, disponibilidad
  y vida es la misma, `/healthz`; si una petición pesada la retrasa, el pod sale del servicio.
- **Memoizar.** `functools.lru_cache` para funciones puras de argumentos inmutables (ya se usa
  para la configuración); para claves construidas a mano, un diccionario acotado con el mismo
  cuidado: la huella es el contenido de todas las entradas y el resultado se devuelve sin
  exponer el objeto cacheado a quien pueda modificarlo. Sin hilos compartiendo la caché salvo con
  un `Lock`.
- **Columnas grandes.** Con SQLAlchemy 2.0 asíncrono (`sqlalchemy[asyncio]`, asyncpg),
  `select(Modelo).options(defer(Modelo.columna, raiseload=True))` en las consultas que no leen la
  columna: tocarla lanza una excepción en vez de una consulta oculta (en async, además, la carga
  perezosa no funciona).
- **Trabajo pesado fuera del bucle.** El worker (`apps/worker`) para lo que se pueda diferir con
  estado consultable; `asyncio.to_thread` para lo corto que bloquea (ya lo usa `media_store.py`).
- **Pruebas de equivalencia.** `pytest` (con `pytest-asyncio`): la implementación vieja se
  conserva en el test como referencia y se compara con entradas variadas generadas con una
  semilla fija, más un caso que rompa la nueva a propósito para comprobar que la prueba falla.
  `uv run pytest <ruta>` sobre lo tocado, como pide la plantilla de PR.

**Descartado del anexo de origen, por no existir aquí:** `cachetools` (no es dependencia;
`lru_cache` basta y añadir una exigiría su propio PR), una biblioteca de pruebas basadas en
propiedades (no está en el entorno), Valkey/Redis (ADR-003), el nombre del logger del otro
proyecto (aquí es `aerset.request`), y los detalles de su despliegue y de su PR. Las apps
`apps/web`, `apps/backoffice-web`, `apps/mobile` y `apps/extension` quedan fuera de este anexo,
que es de servicios Python; el presupuesto del punto 1 se mide en la API que consumen.
