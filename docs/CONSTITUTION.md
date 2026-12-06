# Constitución de Aerset

> Lo que NO se negocia, en una página. No sustituye a [`CLAUDE.md`](../CLAUDE.md) (reglas y
> trampas, con su detalle) ni a [`DESIGN.md`](../DESIGN.md) (cómo se ve): las resume y dice
> dónde vive el porqué de cada una. Si algo de abajo choca con el código, el código está mal
> o falta una decisión: se arregla uno de los dos en el mismo PR, y la decisión se anota en
> [`docs/decisiones/DECISIONES.md`](decisiones/DECISIONES.md). Lo que diga el dueño en la
> conversación manda sobre este fichero, y entonces el fichero se corrige.

## Principios

1. **El producto asesora y nunca da permiso.** Ninguna frase de Aerset afirma que algo se
   puede hacer, que alguien cumple o que garantizamos algo; dice qué régimen aplica, quién lo
   exige, con su fuente y su fecha, y manda la decisión a la autoridad. Un plazo legal jamás
   lo decide un modelo de lenguaje. Regla del dueño (#223); detalle en el capítulo «The
   product ADVISES» de [`CLAUDE.md`](../CLAUDE.md), vigilada por
   [`test_no_promises.py`](../packages/shared-domain/tests/test_no_promises.py).

2. **El aislamiento entre estudios lo hace la base de datos, no la aplicación.** Cada tabla de
   un estudio lleva `tenant_id` con RLS `ENABLE` y `FORCE` (salvo las excepciones escritas en
   `NO_FORCE_WITH_REASON`); la API conecta en ejecución como
   `aerset_app` (`NOSUPERUSER NOBYPASSRLS`) y **nunca** con el rol dueño `aerset`, que solo
   usan las migraciones y los servicios de plataforma por funciones con interruptor. `FORCE`
   obliga también al dueño, y **un cero no es un éxito**: una consulta que devuelve cero filas
   sin error puede ser el aislamiento funcionando o una lectura rota, y se comprueba cuál.
   Detalle: «Tenancy» en [`CLAUDE.md`](../CLAUDE.md) y
   [`test_tenant_isolation.py`](../apps/api/tests/test_tenant_isolation.py).

3. **La API es la autoridad.** La validación, el plan, los cupos (402) y el dinero se deciden
   en el servidor, nunca en la pantalla ni en el teléfono. El plan solo lo escribe el webhook
   de Stripe por `app_apply_subscription()`; ninguna ruta de la aplicación lo toca. La web
   habla con la API solo desde el servidor. Detalle: «Entitlements» y «Hard rules» en
   [`CLAUDE.md`](../CLAUDE.md),
   [`test_money_authority.py`](../packages/shared-domain/tests/test_money_authority.py).

4. **Nada llega a la pantalla en crudo.** Un error de la API es `application/problem+json`
   con un `code` (`familia.motivo`) y la pantalla lo traduce a una frase; un 422, un 500 o un
   identificador interno nunca se pintan tal cual, ni en la web, ni en el panel, ni en el
   teléfono. Detalle: «El CABLE del idioma» y «Las negativas del ESTUDIO» en
   [`CLAUDE.md`](../CLAUDE.md),
   [`test_error_codes.py`](../packages/shared-domain/tests/test_error_codes.py).

5. **Los secretos no viajan.** Ni en `argv`, ni en un log, ni en el chat, ni en un fichero del
   repositorio: se leen de un Secret, se pasan por `stdin` y los logs tachan lo que suena a
   credencial. Cuando el dueño tiene que meter uno, se le da un comando que lo lee del
   portapapeles. Detalle: «Logs» en [`CLAUDE.md`](../CLAUDE.md) y
   [`docs/PENDIENTE-DUENO.md`](PENDIENTE-DUENO.md) §17.2.

6. **No se fabrican resultados.** «Funciona» se dice con el comando que se ha ejecutado y su
   salida delante; una cifra se mide, no se supone; una prueba que puede pasar sin comprobar
   nada no cuenta. La verificación de lo visible atraviesa la pantalla (capturas en claro y
   oscuro, escritorio y móvil), no solo la API. Detalle: «Testing» en
   [`CLAUDE.md`](../CLAUDE.md) y «Antes de enseñar o desplegar» en [`DESIGN.md`](../DESIGN.md) §0.

7. **Se despliega en orden y con evidencia.** Primero stg, se verifica la imagen que de
   verdad corre (las etiquetas de los pods y [`release_verify.sh`](../scripts/release_verify.sh)
   desde internet), y solo entonces pro. Nunca con un check en rojo; en un lote de varios PR
   la migración va la primera y no se juntan dos con el mismo número. Detalle: [`docs/RELEASES.md`](RELEASES.md) y «Lo que un
   release tiene que DEMOSTRAR» en [`CLAUDE.md`](../CLAUDE.md).

8. **Las decisiones del dueño mandan y quedan escritas.** Una decisión se registra con su
   fecha, su cita literal cuando la hay y su alcance; se sustituye con una entrada nueva, nunca
   se borra ni se reescribe. Registro: [`docs/decisiones/DECISIONES.md`](decisiones/DECISIONES.md);
   precedencia en [`DESIGN.md`](../DESIGN.md) §0.

9. **Móvil sencillo, sin 3D.** El 3D es solo de la web de escritorio; en el teléfono (app y
   navegador) la misma información va en texto o 2D y no se descarga lo pesado. Regla del
   dueño (2026-09-23); detalle en «Móvil sencillo y sin 3D» de [`DESIGN.md`](../DESIGN.md) §6.

10. **Los anchos los decide el contenedor, no el elemento.** Todo bloque pertenece a una
    rejilla o llena su contenedor, y el barrido `pnpm layout:audit` lo comprueba en un
    navegador antes de enseñar o desplegar. Detalle: [ADR-058](adr/ADR-058-los-anchos-los-decide-el-contenedor.md)
    y «Anchos» en [`DESIGN.md`](../DESIGN.md) §6.

## Glosario

Los términos son los del producto y del código; cada línea remite a donde se explica entera
(capítulo de [`CLAUDE.md`](../CLAUDE.md), ADR o documento).

| Término | Qué es |
|---|---|
| Estudio / tenant | La unidad de aislamiento: **un tenant es una organización de Better Auth** (cada cuenta nueva recibe la suya). Todo dato suyo lleva `tenant_id` y RLS. «Tenancy» |
| Organización | El objeto de Better Auth que ES el estudio; sus personas son miembros. «Tenancy» |
| Miembro / rol | Persona de un estudio con rol `owner` > `admin` > `member`. Sacarla no borra lo que hizo. «Sacar a alguien de TU estudio» |
| Plan y cupo | El plan (Gratis · Piloto · Estudio · Productora; en base `FREE`/`BASIC`/`PRO`/`EXPERT`) fija los límites de `entitlements.py`; un **cupo** es un tope de volumen o de gasto que, agotado, contesta 402. «Entitlements» |
| Proyecto | El encargo de un cliente al que cuelgan rodajes; lleva su cliente y su marca de confidencialidad. «Para quién se hace cada cosa» |
| Rodaje | Una jornada de grabación (`shoots`): fecha, localización, tripulación, aeronave y todo el papeleo que el motor evalúa. «Purpose» |
| Localización | El lugar de un rodaje (tabla `locations`, con su tope por plan). «Entitlements» |
| Rodando | La vista en vivo del rodaje, en la web y en el teléfono: checklists, meteo, tráfico, voz y la torre, en tiempo real por un WebSocket. ADR-059 |
| Sesión de Rodando | Una sesión ABIERTA por rodaje (`shoot_sessions`) cuyos eventos solo se añaden; es el registro de lo que pasó en el rodaje. «Rodando: el backend de la vista en vivo» |
| Torre | La torre de control de la tripulación: avisos, chat y notas de voz entre las personas de un estudio con Rodando abierto en la misma sesión. «Rodando: la torre de control» |
| Aviso | Una notificación (`notifications`): campana dentro del producto, y además correo y push; la campana es la fuente de verdad. «Avisos» |
| Spot | Un lugar de la comunidad, de su AUTOR y no de un estudio (tercera clase de dato, sin `tenant_id`), con valoración y ruta. «Tenancy» |
| Operador | El operador UAS registrado ante AESA que responde del vuelo (bloque `op_*` del estudio); puede no ser quien pilota. «Más de un piloto, observadores, y el operador que no eres tú» |
| Piloto | Persona que vuela; es una ficha del estudio, no hace falta cuenta. ADR-030 |
| Ficha de tripulación | La fila de `crew_members`: la persona del estudio con su rol y sus documentos; la cuenta es un atributo opcional de la ficha. ADR-030 |
| Manual de vuelo | El PDF del rodaje (antes «dossier»): requisitos citados con su norma y su fuente, y lo que consta o no consta; nunca un veredicto de conformidad. «El dossier pasa a llamarse MANUAL DE VUELO» |
| Régimen A1 / A2 / A3 / específica | Subcategorías de la categoría abierta EASA según peso y clase de la aeronave (A1, A2, A3) y la categoría específica, fuera de ella; el producto nombra el régimen y lo que exige, no si se puede volar. `permits/open_category.py` |
| Catálogo normativo | Las reglas globales (`permit_rules` con `tenant_id IS NULL`) que mantiene la plataforma: un cambio llega a todos los estudios. «Mental model» |
| Regla | Una fila del catálogo con sus condiciones, su plazo, `source_url` y `reviewed_at`; el estudio puede desactivar las globales y añadir las suyas. «Mental model» |
| Plazo verificado | `lead_time_verified`: si el plazo de la regla se contrastó con el artículo que lo dice (verificado, corregido o no verificable con motivo); la API lo deriva y nunca lo acepta del cliente. «Mental model» |
| Caja negra | El registro de vuelo cifrado `.txt` de DJI, que se descifra en el servidor y permite reproducir el vuelo; no se guarda el `.txt`. «La caja negra» |
| Importación DJI | El trabajo que lee un registro de vuelo y PROPONE; no crea nada por su cuenta. «La caja negra» |
| Cortesía | Plan de pago concedido sin cobrar: una suscripción REAL de Stripe con descuento del 100 %, de modo que el webhook sigue siendo el único que escribe el plan. `courtesy.py` del back office |
| Fundadores | La oferta de lanzamiento con descuento para las primeras plazas, contadas por Stripe y no por una tabla nuestra. «Entitlements» y [`DECISIONES.md`](decisiones/DECISIONES.md) |
| Biblioteca de medios | Las fotos y vídeos ORIGINALES y privados del estudio, con capacidad por plan, subida directa a GCS y sin transcodificar. ADR-060 |
| Add-on de almacenamiento | Paquetes de 50 GB que añaden capacidad (no descargas) como línea de cantidad de la misma suscripción. «Fotos y vídeos del estudio: capacidad por plan» |
| Panel / back office | El panel de plataforma (`apps/backoffice-*`): ve todos los estudios, conecta como dueño de la base por funciones con interruptor y nunca es alcanzable desde un camino de estudio. ADR-016 |
| Worker | El proceso de trabajos programados (`apps/worker`): ingesta del corpus, avisos de caducidad, barridos; escribe tablas de referencia que la API solo lee. ADR-001 |
| Vigilante | El trabajo `watchdog` del worker que mira `job_runs` y avisa por correo; no puede anunciar su propia muerte, eso lo vigila Kubernetes. «Avisos» |
| Corpus | Las fuentes normativas indexadas (con su fecha y su fuente) en las que busca el asistente y el servidor MCP público. ADR-056 |
| Asistente | El agente que contesta preguntas del estudio con el corpus y sus herramientas, en su propio servicio con un rol de base de solo lectura. ADR-057 |
