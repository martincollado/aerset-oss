# Índice de ADR

Una decisión de arquitectura de Aerset, con su estado. **Dónde viven**: los ADR-001 a ADR-054
están en [`README.md`](../../README.md) (raíz), sección «1. Architecture decisions»; desde el
ADR-055 cada uno es un fichero de esta carpeta (el motivo: un `README.md` de 250.000 caracteres
editado por varios agentes a la vez se pierde entero). Los números ADR-014 y ADR-015 no constan en
ningún sitio del repositorio.

## Regla

**Un ADR se sustituye con un ADR nuevo; nunca se reescribe.** La decisión vieja pasa a
`sustituida por ADR-NNN` en la columna de estado y su texto no se toca (como mucho, un aviso al
principio que apunta al nuevo). Lo que sí se corrige en un ADR existente son los enlaces rotos y
los errores de transcripción. Las enmiendas ya escritas dentro de los ADR-001, 006, 011, 017 y 026
son historia anterior a esta regla y se quedan como están; a partir de ahora un cambio de fondo
es un ADR nuevo, que se anota también en
[`docs/decisiones/DECISIONES.md`](../decisiones/DECISIONES.md) si viene de una decisión del dueño.

**Cómo leer las columnas.** *Estado* sale del propio texto del ADR; si el ADR no declara estado, se
marca **vigente (sin registro de aceptación)** y no se afirma quién lo aceptó. *Aceptada por/fecha*
solo se rellena cuando el texto lo dice; en los demás casos figura la fecha del encabezado, si la
hay, como **fecha del texto** (no es una aceptación).

## ADR en esta carpeta

| ADR | Tema | Estado | Aceptada por / fecha |
|---|---|---|---|
| [055](ADR-055-la-api-en-su-dominio.md) | La API contesta en su propio dominio; la protege el `Bearer`, no el reenvío de la web | Aplicado en staging; producción fuera de alcance en el texto (una nota de cabecera añade que producción tiene ruta desde la oleada 73) | Sin registro de aceptación. Fecha del texto: 2026-09-09 |
| [056](ADR-056-servidor-mcp-publico.md) | Servidor MCP público de solo lectura (`apps/mcp`) | Aplicado en el árbol; staging expuesto, producción no (según el texto). Enmienda la frase «todavía no hay MCP» del ADR-001 | Sin registro de aceptación. Fecha del texto: 2026-09-13 |
| [057](ADR-057-el-agente-en-su-servicio.md) | El asistente sale de la API: `apps/agent`, con su propio rol de base de datos | En el árbol; «NO desplegado» en el texto original (el ADR-001 de `README.md` ya lo cuenta como servicio) | Sin registro de aceptación. Fecha del texto: 2026-09-17 |
| [058](ADR-058-los-anchos-los-decide-el-contenedor.md) | Los anchos los decide el contenedor, no el elemento | En el árbol, con su barrido automático (`pnpm layout:audit`) | Petición del dueño citada en el texto. Fecha del texto: 2026-10-01 |
| [059](ADR-059-rodando-en-tiempo-real.md) | Rodando en un WebSocket, con PostgreSQL como abanico | En el árbol | Petición del dueño citada en el texto. Fecha del texto: 2026-10-02 |
| [060](ADR-060-originales-privados-de-foto-y-video.md) | Originales privados de foto y vídeo; sin transcodificar y sin vídeo público alojado | Aprobada por el dueño (las ocho decisiones del estudio, tal y como se recomendaron). Enmienda la regla «no alojar ni transcodificar vídeo» de `CLAUDE.md` | El dueño, 2026-10-02 |
| [061](ADR-061-compartir-una-respuesta-de-preguntar.md) | Una respuesta de «Preguntar» es de quien pregunta y se comparte a propósito | En el árbol | Petición del dueño citada en el texto. Fecha del texto: 2026-10-02 |
| [062](ADR-062-comprobacion-de-tipos.md) | Comprobación de tipos en el CI con pyright y ty, como un trinquete | En el árbol | Petición del dueño citada en el texto (`docs/decisiones/DECISIONES.md`, 2026-10-19) |
| [063](ADR-063-presupuesto-de-latencia.md) | Presupuesto de latencia: ninguna lectura por encima de 1 s en el p95 sin justificarla (preventivo; nace de un incidente medido en otro proyecto) | En el árbol | Aceptado por el dueño (`docs/decisiones/DECISIONES.md`, 2026-11-02) |
| [064](ADR-064-consola-comun-de-negocios.md) | El back office es la consola común de los negocios SaaS del dueño (Aerset y Lightwake): selector de negocio, Lightwake por HTTP y nunca por su base | En el árbol: navegación con `business`, selector, `LightwakeCloudClient` (lecturas y las cinco escrituras de operador), `/v1/lightwake/*`, las pantallas Resumen/Espacios/detalle y los manifiestos | Decisión del dueño citada en el texto (paráfrasis). Fecha del texto: 2026-11-29 |
| [065](ADR-065-puntos-de-extension-open-core.md) | Open core: el núcleo pregunta a siete puntos de extensión (`Edition`, `Entitlements`, `UsageMetering`, `WorkspaceProvisioning`, `AuthProviders`, `BillingProvider`, `api_routers`) y `aerset_cloud` los rellena; Stripe nunca en el núcleo | En el árbol: costuras y Community (F1 de #609); la migración de Stripe y planes va por fases | El dueño al aprobar la épica #609 (D1, D3). Fecha del texto: 2026-12-04 |
| [066](ADR-066-edicion-enterprise-ee.md) | La edición Enterprise vive en `ee/` (`aerset_ee`): licencia `AS1` Ed25519 verificada sin conexión, SCIM v2 real con la excepción con nombre de escribir `member`/`invitation`, SAML como esqueleto y `AuditSink` mínimo en el núcleo (amplía los «siete puntos» del ADR-065) | Propuesta (F4 de #609, parte `ee/` de #614) | El dueño al fusionar. Fecha del texto: 2026-12-04 |
| [067](ADR-067-api-rest-webhooks-y-mcp-del-estudio.md) | API REST del estudio con webhooks firmados y MCP del estudio, detrás de las capacidades `api_rest` y `studio_mcp`; la clave gana alcances y el borrador del MCP nunca escribe | Propuesto (F4 de #609, issues #294 y #295) | Pendiente de aceptación del dueño. Fecha del texto: 2026-12-04 |

## ADR en `README.md` (sección 1)

Se buscan por su número en [`README.md`](../../README.md). Ninguno declara estado salvo lo indicado.

| ADR | Tema | Estado | Aceptada por / fecha |
|---|---|---|---|
| 001 | Siete apps (api, web, worker, backoffice-api, backoffice-web, mcp, agent) | Vigente, enmendada en el propio texto (worker 2026-08-06, `apps/mcp` 2026-09-13, `apps/agent` 2026-09-17) | Sin registro de aceptación |
| 002 | Una sola app Astro sirve marketing, estudio y portfolios | Vigente (sin registro de aceptación) | Sin registro |
| 003 | Solo PostgreSQL, sin Redis | Vigente (sin registro de aceptación) | Sin registro |
| 004 | El vídeo se incrusta, nunca se aloja | Vigente para el portfolio público; ADR-060 enmienda la regla «no alojar vídeo» para los originales privados del estudio | Sin registro |
| 005 | Better Auth + Google + plugin de organización, alta abierta | Vigente (sin registro de aceptación) | Sin registro |
| 006 | El aislamiento lo impone PostgreSQL, no la aplicación | Vigente, con dos enmiendas escritas (2026-08-11 y 2026-08-12) | Sin registro |
| 007 | La interfaz del estudio son formularios SSR (PRG), sin framework de cliente | Vigente (sin registro de aceptación) | Sin registro |
| 008 | El motor de permisos es una función pura sobre un catálogo en base de datos | Vigente (sin registro de aceptación) | Sin registro |
| 009 | El catálogo de reglas es un activo de la plataforma | Vigente (sin registro de aceptación) | Sin registro |
| 010 | Los cambios de plan no son alcanzables desde el CRUD de la aplicación | Vigente (sin registro de aceptación) | Sin registro |
| 011 | Cada estudio tiene un subdominio, gratis | Vigente, con dos enmiendas escritas (2026-08-12: #101 y #157) | Sin registro |
| 012 | La consulta de zonas de ENAIRE es una sugerencia, solo para los indicadores aeronáuticos | Vigente (sin registro de aceptación) | Sin registro |
| 013 | Las áreas protegidas vienen de MITECO, no de ENAIRE | Vigente (sin registro de aceptación) | Sin registro |
| 014 | No consta en el repositorio | — | — |
| 015 | No consta en el repositorio | — | — |
| 016 | El back office es un servicio aparte y conecta como dueño | Vigente (sin registro de aceptación) | Sin registro |
| 017 | Las trazas del agente van a LangSmith y dicen quién preguntó | Vigente, con una enmienda escrita (2026-08-07) | Sin registro |
| 018 | El manual de vuelo se compone con ruedas de Python puro y su PDF es efímero | Vigente (sin registro de aceptación) | Sin registro |
| 019 | Un solo montaje de logs en JSON, con la petición atada a cada línea | Vigente (sin registro de aceptación) | Sin registro |
| 020 | El soporte es una tabla nuestra, no un widget | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-11 |
| 021 | Una aeronave puede no estar en el catálogo, y el veredicto dice de quién son los números | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-11 |
| 022 | Techos de dependencias, y por qué el argumento de la AGPL no se generaliza | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-11 |
| 023 | La miniatura del portfolio se pesa al entrar y nunca pasa por un proxy | Vigente (sin registro de aceptación); extiende el ADR-004 | Fecha del texto: 2026-08-11 |
| 024 | Los avisos se reparten por lo que se puede afirmar desde cada sitio y no añaden servicio | Vigente (sin registro de aceptación); extiende el ADR-019 | Fecha del texto: 2026-08-11 |
| 025 | Las cabeceras de seguridad se reparten por lo que la cabecera ES; la CSP pública es parcial a propósito | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-11 |
| 026 | El registro de vuelo se interpreta aquí, solo en formatos sin cifrar | Vigente, con dos enmiendas escritas (la primera de 2026-09-08) | Fecha del texto: 2026-08-12 |
| 027 | Un tipo de documento nombra el PAPEL, y el reconocimiento lo propone | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 028 | Un cliente es una fila del estudio y su nombre es opt-in dos veces | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 029 | La lista de espera la acota el TOKEN y la dirección solo cuenta al confirmarla | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 030 | Un piloto es una FICHA del estudio y el papeleo se comprueba por persona | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 031 | Lo que se borra lo dice la función que borra, y Stripe se cancela antes del COMMIT | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 032 | Los ficheros del corpus viven en GCS, un bucket por entorno, y el worker los lee con su identidad | Vigente (sin registro de aceptación); enmienda una decisión de la issue #130 | Fecha del texto: 2026-08-12 |
| 033 | La vista previa de borradores no se construye, se ENLAZA, y nunca apunta a producción | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 034 | Una reparación no reinicia un contador: puede ser el ORIGEN del servicio que sí lo hace | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 035 | Un slug se SUELTA, no se libera: la dirección vieja sigue redirigiendo y nadie más la toma | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 036 | El precio se pregunta a quien ya levantó la mano, y solo tras confirmar | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 037 | El libro analítico es una pantalla APARTE y no imprime margen | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 038 | Una invitación de equipo es de Better Auth y es lo que abre la puerta de la beta | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 039 | Dos palancas de plan que no cuestan nada por llamada: la marca de agua al servir y la previsión por profundidad | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 040 | React entra en el panel como islas montadas por nosotros (la hidratación de Astro es un script en línea que la CSP descarta) | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 041 | Un asiento se LIBERA sacando a la persona: el trabajo se queda y el último administrador no puede irse | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 042 | El modelo se elige por PLAN y desde el panel; el registro de quién lo cambió paga el salir de GitOps | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 043 | Una transcripción es de la PERSONA y se comparte por un acto; el borrado que la RLS se saltaría | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 044 | Los límites de ritmo viven donde está la IDENTIDAD y donde se llama al TERCERO, y el número se mide antes | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-12 |
| 045 | Las teselas del mapa dejan Google: OpenFreeMap de base y ortofotos PNOA del IGN de satélite; el geocodificador se queda | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-13 |
| 046 | Pertenecer a dos estudios es una ELECCIÓN que se recuerda; salir de uno es la baja aplicada a uno mismo | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-13 |
| 047 | Las dos preguntas de un clic son una OPINIÓN: la frontera es el AUTOR, y cerrar sin contestar es una respuesta | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-13 |
| 048 | Un formulario de contacto público es un amplificador salvo que el resumen vaya al REMITENTE | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-14 |
| 049 | La media de un spot la escribe UNA definidora, nunca el votante | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-14 |
| 050 | El marcado de clase es de la UNIDAD; el catálogo solo sabe lo que dice su fuente sobre la producción actual | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-17 |
| 051 | Las checklists operativas cuelgan del RODAJE y cada línea declara qué la respalda | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-20 |
| 052 | La bolsa de empleo publica una COPIA sin el pin; revelar es el único acto que cruza la frontera | Aceptada (el texto dice «accepted 2026-08-20», issue #231, fase 1) | Fecha del texto: 2026-08-20; no nombra quién aceptó |
| 053 | El manual de vuelo CITA la norma y nunca da permiso | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-20 |
| 054 | El control de origen pasa al middleware, porque el callback de Apple es un POST de sitio cruzado por diseño | Vigente (sin registro de aceptación) | Fecha del texto: 2026-08-20 |
