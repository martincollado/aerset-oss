# ADR-058: los anchos los decide el contenedor, no el elemento

**Fecha**: 2026-10-01 · **Estado**: en el árbol, con su barrido automático
(`pnpm layout:audit`) · **Rama**: `feat/layout-widths`.

> El dueño, harto: «Sigues maquetando páginas donde los elementos no ocupan bien los
> anchos y no lo entiendo. Pon un ADR o algo, no te puede pasar siempre o casi
> siempre». Y lo precisó después: «No es que todo sea igual. En un sitio donde tienes
> un bento grid se entiende y se ocupa bien el ancho, pero hay casos en que hay una
> card o algo suelto, sin estar bien maquetado, y queda rarísimo».

## Qué cambia

Dos cosas, y la segunda es la que importa:

1. **Una regla escrita** (abajo), enlazada desde `DESIGN.md` («Anchos», al final de
   §6) y desde `CLAUDE.md`, para que todo agente la lea antes de maquetar.
2. **Un barrido que la comprueba en un navegador de verdad**:
   `scripts/layout_audit/` recorre cada página de la web pública, del estudio (con
   datos) y del panel a **375, 768, 1194×834 y 1440** y falla con el selector, el
   texto y una captura recortada de cada hallazgo. Una regla sin comprobación es la
   que lleva meses fallando «siempre o casi siempre»; ésta se mide.

## La regla

**Todo bloque pertenece a una rejilla o llena su contenedor.** Un bloque suelto se
resuelve de una de tres formas, y solo de esas tres:

1. **Ocupa todo el ancho** (`w-full` en una pila; `col-span-full` en una rejilla).
2. **Se agrupa con sus hermanos** en un bento o en una fila completa (la rejilla
   reparte, no deja huecos).
3. **Tiene un ancho de lectura justificado y alineado con la rejilla** — prosa, una
   tarjeta de entrada — y lo DICE en el marcado con `data-reading-width`.

Lo intencionado está bien y no se marca: un bento, una rejilla completa, una columna
de lectura de texto. Lo que se caza es el HUÉRFANO.

### Los contenedores de página: uno por superficie, y nadie más pone el tope

| superficie | layout | contenedor | tope |
|---|---|---|---|
| Estudio | `apps/web/src/layouts/Studio.astro` | `<main>` · `mx-auto w-full max-w-[1400px] px-6` | 1400 px |
| Estudio a pantalla completa (Rodando, 3D) | `Studio fullBleed` | `<main>` sin tope | el viewport |
| Marketing (portada, precios, producto) | `Marketing.astro` | `.container` (`global.css`: 80 rem + 1,5 rem de margen) | 1280 px |
| Páginas públicas sueltas (legal, contacto, lista de espera, normativa) | `Public.astro` | `mx-auto max-w-[1200px] px-6` | 1200 px |
| Portafolio del tenant | `Portfolio.astro` | `mx-auto max-w-[1200px] px-6` | 1200 px |
| Panel | `apps/backoffice-web/src/layouts/Admin.astro` | `<main>` · `min-w-0 flex-1 px-6 md:px-10` | el hueco junto al raíl |

Dentro de ese contenedor **ninguna pantalla vuelve a poner un tope de página**. Un
`max-w-*` dentro de una columna es la forma número uno del huérfano: la columna mide
lo que dice el layout y el bloque decide medir menos.

### Las reglas concretas (Tailwind v4 + shadcn, Astro con islas React)

- **Pila vertical**: los hijos de una pila ocupan el ancho completo. En un `flex
  flex-col` eso es el `align-items: stretch` por defecto — **nunca `items-start`** en
  una pila de tarjetas o de formularios. Un hijo que conserva su ancho (una ficha, un
  botón en línea, un chip) lo dice con `data-intrinsic-width`.
- **Rejillas**: `grid-cols-[repeat(n,minmax(0,1fr))]` (lo que ya es `grid-cols-n` en
  Tailwind v4) y **`min-w-0` en todo hijo flex o grid que lleve texto**, para que una
  palabra larga no empuje la columna. Una rejilla con un número de tarjetas que no
  llena su última fila se resuelve con `col-span-full` en la suelta, con otro reparto
  de columnas por ancho (`sm:grid-cols-2 lg:grid-cols-3`), o, si el número de celdas
  lo deciden los DATOS, con pistas que se pliegan:
  `grid-cols-[repeat(auto-fit,minmax(min(100%,16rem),1fr))]`. `auto-fit` colapsa las
  pistas vacías, así que una tarjeta sola ocupa la fila y tres llenan tres columnas;
  `min(100%, …)` impide que el mínimo desborde un teléfono. Lo que sigue pudiendo dejar
  una última fila a medias —una galería de muchas filas— lo dice con
  `data-allow-partial-row`. Un número FIJO de tarjetas que no casa con las columnas
  (cinco en dos) se resuelve con `sm:[&>*:last-child:nth-child(odd)]:col-span-full`.
- **Una rejilla de N columnas tiene N hijos**: si un envoltorio mete el mapa y su tarjeta
  en un solo `<div>`, «lado a lado» es una columna con una pista vacía al lado (la ficha
  de un spot lo llevó así desde que se escribió).
- **Nada de `max-w-*` sueltos** en tarjetas, formularios o tablas dentro de una
  columna. Si un formulario corto no debe estirarse a 1400 px, se pone en una rejilla
  con lo que explica (`lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]`), no flotando.
- **Formularios**: en móvil (< 640 px) inputs, selects, textareas y el botón de enviar
  van al 100 %. En escritorio, un botón al final de un formulario puede ser
  intrínseco; un input no.
- **Tablas**: el desplazamiento horizontal es del CONTENEDOR (`overflow-x-auto` en el
  marco de `ListPanel`), **nunca de la página**. Una tabla que no cabe pasa a
  tarjetas bajo `md` (`.table-stack`) o se desplaza dentro de su caja.
- **Texto**: partir línea antes que «…» (`break-words`, `min-w-0`). Solo se trunca un
  IDENTIFICADOR (un hash, un nombre de fichero, un id) y entonces lleva
  `data-allow-truncate` con el texto entero en `title`.
- **Pantallas de tamaño fijo** (Rodando en una tableta apaisada, 1194×834): todo cabe
  sin desplazarse. Una región que desplaza a propósito lo dice con
  `data-allow-scroll` (la lista del raíl del estudio, en una ventana más baja que sus
  secciones).
- **Un puesto de mando no comparte el ancho con el raíl**: `Studio commandPost`
  pliega el raíl a sus iconos por debajo de 1440 px (`COMMAND_POST_RAIL_FOLDS_BELOW_PX`).
  A 1194×834 el raíl abierto se comía 255 px de un mapa que es la razón de la pantalla,
  la tarjeta de respuesta lo tapaba entero y la barra de voz partía «VOZ ACTIVA · EN
  VUELO» en tres líneas. Abrirlo allí es un clic que NO se recuerda: el plegado es de la
  pantalla, la cookie es de la persona.

### Los atributos de excepción, y por qué son atributos

Una excepción escrita en el marcado viaja con el elemento: si alguien lo mueve o lo
copia, la excepción va con él y se lee al lado de la clase que la necesita. Una lista
de selectores en el guion se queda atrás.

| atributo | dice | ejemplo |
|---|---|---|
| `data-allow-truncate` | aquí el «…» es correcto | un hash, una clave de objeto |
| `data-intrinsic-width` | este bloque conserva su ancho | una ficha de estado, un botón en línea |
| `data-reading-width` | ancho de lectura justificado y alineado | la tarjeta de entrar, una columna de prosa |
| `data-allow-partial-row` | el número de celdas lo deciden los datos | una galería de registros |
| `data-allow-scroll` | esta región desplaza a propósito en una pantalla fija | una lista larga dentro de Rodando |
| `data-layout-ignore` | DOM de un tercero | un lienzo de mapa, una gráfica |

## El barrido

`scripts/layout_audit/` y nada más que Node y Chrome: el protocolo de DevTools por el
WebSocket de Node, como se han hecho todas las capturas de este repositorio, sin
Playwright ni una dependencia nueva que la política de 24 h de pnpm tendría que dejar
pasar.

- `stack.sh up` levanta lo que mide: el Postgres efímero de `scripts/ci_postgres.sh`,
  la API, el BFF del panel, la web y el panel en desarrollo, en puertos propios
  (13000, 14322, 18000, 18003) para no pisar un `docker compose up`, y siembra
  (`seed_local.py`) el estudio de demostración de App Review —el MISMO
  `scripts/seed_review_studio.py`, por las puertas del producto— más un cliente de
  nombre largo, y abre una sesión del panel firmada con su secreto local.
- `audit.mjs` recorre `routes.mjs` (todas las páginas de las tres superficies; los
  `{id}` se resuelven contra la API local) a los cuatro anchos, espera a que no quede
  nada `aria-busy`, recorre la página una vez para que se disparen las apariciones
  por desplazamiento, y corre `detect.js` dentro de la página.
- `detect.js` son las reglas, cada una con su excepción:

| hallazgo | qué mide |
|---|---|
| `page-scroll` | la página desplaza en horizontal; nombra el elemento más externo que se sale |
| `truncated` | texto con «…», `line-clamp` o recortado con `overflow: hidden` |
| `overflow` | lo que se VE (una caja visible o el texto) sale de su caja |
| `orphan-width` | una caja más estrecha que el 90 % de su columna mientras sus hermanos la llenan |
| `orphan-floating` | una caja por debajo del 75 % de una columna ancha, pegada a la izquierda y con más de 120 px de aire a la derecha |
| `orphan-grid` | una tarjeta sola en una fila de una rejilla de 2+ columnas, o la última fila descolgada |
| `form-narrow` | en móvil, un campo o el botón de enviar por debajo del 85 % del formulario |
| `fixed-overflow` | una pantalla de tamaño fijo que obliga a desplazarse |
| `http-error` | la propia página contesta ≥ 400 |

«Caja» es lo que el ojo compara: borde en tres lados, sombra, fondo distinto del de
su padre, o una tabla, un formulario, un `fieldset`. Un párrafo no es una caja y por
eso una columna de prosa no se acusa.

Una rejilla de más de dos filas es una galería y su última fila es de los datos, no
de la maqueta: no se acusa.

**Cómo se corre, y qué deja**:

```bash
scripts/layout_audit/stack.sh up                   # una vez (~2 min)
pnpm layout:audit                                   # todo: ~120 páginas × 4 anchos
pnpm layout:audit -- --only rodajes --shots         # una zona, con captura de cada página
pnpm layout:audit -- --surface panel --viewports 375,1440
scripts/layout_audit/stack.sh down
```

`.layout-audit/report/report.md` agrupa por página y ancho: el tipo, la frase, el
selector, el texto y la ruta de la captura recortada (`crops/`). Sale con 1 si hay
hallazgos (`--no-fail` para mirar sin cortar).

## En el CI: no todavía, y por qué

**No se añade como job, y la decisión es medida, no pereza.** El barrido necesita la
pila entera —base migrada y sembrada, API, BFF, las dos webs— más un Chrome en el
runner. Hoy el job `python` ya levanta la base (17 s) y los jobs `web` y
`backoffice-web` ya instalan las dependencias; lo que falta es:

1. **Chrome en los runners propios**, que no está en `scripts/setup_runner.sh` y que
   desde aquí no se puede comprobar. La salida limpia es la imagen oficial de
   Playwright (`mcr.microsoft.com/playwright`) con `--network host`: el guion ya
   busca Chrome en `PLAYWRIGHT_BROWSERS_PATH`.
2. **`test_ci_local.py`**: un job nuevo tiene que estar en `scripts/ci_local.sh` o en
   `WITHOUT_SCRIPT_WITH_REASON`, que solo puede encoger.
3. **El coste**: el subconjunto `--ci` (las 15 páginas `representative` × 4 anchos)
   tarda ~1 min con la pila caliente; la pila fría, ~3 min. En paralelo a los demás
   jobs no alarga el camino crítico, pero ocupa un runner.

La propuesta, para cuando se decida: un job `layout` en `lowlevel-ci`, con
`needs: cambios` y `if: web || backoffice_web`, que haga `ci_postgres.sh start &&
migrate`, `stack.sh up` sin volver a levantar la base, y `pnpm layout:audit -- --ci`
dentro de la imagen de Playwright, subiendo `.layout-audit/report/` como artefacto. Y
`ci_local.sh layout` con los mismos pasos.

Mientras tanto la comprobación es una regla de trabajo, escrita en `CLAUDE.md`:
**ninguna pantalla se enseña ni se despliega sin `pnpm layout:audit -- --only <su
ruta>` en verde.**

## Lo que encontró, y lo que se arregló

Medido el 2026-10-01 sobre ~115 páginas × 4 anchos (460 combinaciones), con la pila de
`stack.sh` y el estudio de demostración sembrado.

| | panel | estudio | web | total |
|---|---|---|---|---|
| antes (primera versión del detector) | 53 | 183 | 201 | 437 |
| después | 0 | 0 | 33 | 33 |

Los 437 de antes incluyen falsos positivos que afinaron el detector (contenido de un
`<details>` cerrado, controles nativos que un realce dibuja de 1 px, la barra de 2 px de
un progreso, rejillas de datos de 53 columnas, pistas colapsadas de `auto-fit`, columnas
centradas con `items-center`): cada uno es ahora una regla del detector y no una
excepción en el marcado. Los 33 que quedan son de la portada, `/precios` y la sección
común de spots, que otra rama (`feat/landing-rodando`) está rehaciendo; van listados en el
PR para esa rama.

Lo que el barrido encontró y no era de anchos: **`/modelos` del panel contestaba 500**
(`null.toFixed` sobre un precio por caracteres que la API manda como `null`).

Los huérfanos de verdad, y su arreglo, por forma:

- **Una rejilla con un hijo**: la ficha de un spot metía el mapa y su tarjeta en un solo
  `<div>` dentro de `lg:grid-cols-2` — una columna vacía al lado desde 1024 px.
- **Una tarjeta sola en una fila de datos**: los rodajes de un proyecto (`ul` de 3
  columnas con un rodaje), los premios y sugerencias de spots, las fichas de un spot (4 +
  2) → `auto-fit`.
- **Un número fijo que no casa**: las notas del storyboard, los gráficos de la flota (5
  en 2 columnas), la primera fila del formulario de catálogo del panel (3 en 2), el campo
  único del formulario de responsable de una incidencia → `col-span-full` o columnas
  que cuadran.
- **`max-w` suelto en una caja**: los avisos y la ficha de usuario del panel, el
  formulario de copiloto, el de App Review, el de alertas de empleo, el de nueva
  incidencia, los de contacto y lista de espera, la tarjeta de «Rodando» sin acceso.
- **La página desplaza**: tablas sin marco (localizaciones, formación, libro de vuelo,
  las de la marca del panel), y las filas de pendientes y de viabilidad del rodaje que
  ya iban a tres columnas a 768 px.
- **«…»**: la miga de pan (el nombre de un cliente o de un rodaje), el raíl (el nombre
  del rodaje), los selects realzados, la traza del motor en `/producto` y el título de
  Rodando.
- **Móvil**: el botón de enviar de todo formulario donde se escribe (regla de
  `global.css`), los filtros del catálogo y la bolsa, el selector de mes del panel, los
  campos de cupones.
- **Rodando a 1194×834**: el raíl plegado (ver la regla del puesto de mando), el título
  que parte línea y la barra de voz en una línea.

## Consecuencias

- Una pantalla nueva pasa el barrido antes de enseñarse. Una excepción es un atributo
  con su motivo al lado, nunca una línea en el guion.
- El barrido mide lo que pinta un Chrome de escritorio con los datos de demostración:
  un nombre de 90 caracteres que no esté en la siembra no lo ve. Por eso la siembra
  lleva un cliente de nombre largo a propósito, y por eso la regla es estructural
  (`min-w-0`, `break-words`) y no «que pase el barrido».
- No mide el tema oscuro por defecto (`--dark` sí) ni Safari.
