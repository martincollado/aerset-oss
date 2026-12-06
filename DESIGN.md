---
# GENERADO por scripts/gen_design_tokens.py desde apps/web/src/styles/global.css.
# No se edita a mano: cambia global.css y regenera. Las REGLAS de debajo sí.
version: alpha
name: Aerset
description: >-
  Consola de operaciones de vuelo para creadores de audiovisual aéreo: neutros
  oklch que se invierten con el tema, un único color cálido (destructive) para
  lo que impide volar, display Space Grotesk 600, registro meta en mono versal.
  Tailwind v4 + shadcn (radix-nova) + shadcnblocks pro. Los colores van por ROL.
colors:
  background: "#ffffff"
  foreground: "#0a0a0a"
  card: "#ffffff"
  card-foreground: "#0a0a0a"
  popover: "#ffffff"
  popover-foreground: "#0a0a0a"
  primary: "#171717"
  primary-foreground: "#fafafa"
  secondary: "#f5f5f5"
  secondary-foreground: "#171717"
  muted: "#f5f5f5"
  muted-foreground: "#6f6f6f"
  accent: "#f5f5f5"
  accent-foreground: "#171717"
  destructive: "#dd0000"
  ok: "#008235"
  warn: "#874f00"
  info: "#186bc5"
  border: "#e5e5e5"
  input: "#e5e5e5"
  control-border: "#868686"
  control: "#eeeeee"
  ring: "#a1a1a1"
  chart-1: "#d4d4d4"
  chart-2: "#737373"
  chart-3: "#525252"
  chart-4: "#404040"
  chart-5: "#262626"
themes:
  dark:
    selector: .dark
    colors:
      background: "#0a0a0a"
      foreground: "#fafafa"
      card: "#171717"
      card-foreground: "#fafafa"
      popover: "#171717"
      popover-foreground: "#fafafa"
      primary: "#e5e5e5"
      primary-foreground: "#171717"
      secondary: "#262626"
      secondary-foreground: "#fafafa"
      muted: "#262626"
      muted-foreground: "#a1a1a1"
      accent: "#262626"
      accent-foreground: "#fafafa"
      destructive: "#ff6467"
      ok: "#56d980"
      warn: "#f5aa00"
      info: "#60b0ff"
      border: "#232323"
      input: "#2f2f2f"
      control-border: "#717171"
      control: "#262626"
      ring: "#737373"
      chart-1: "#d4d4d4"
      chart-2: "#737373"
      chart-3: "#525252"
      chart-4: "#404040"
      chart-5: "#262626"
fonts:
  display: "Space Grotesk"
  sans: "DM Sans"
  mono: "JetBrains Mono"
weights:
  display: 600
  text: 400
typography:
  display-hero:
    fontFamily: "{fonts.display}"
    fontWeight: "{weights.display}"
    fontSize: "clamp(3rem, 8vw, 6rem)"
    lineHeight: "0.95"
    letterSpacing: "-0.025em"
  display-section:
    fontFamily: "{fonts.display}"
    fontWeight: "{weights.display}"
    fontSize: "clamp(2.25rem, 5vw, 3.75rem)"
    lineHeight: "1"
    letterSpacing: "-0.025em"
  body:
    fontFamily: "{fonts.sans}"
    fontWeight: "{weights.text}"
    fontSize: "1rem"
    lineHeight: "1.5"
  meta:
    fontFamily: "{fonts.mono}"
    fontSize: "0.6875rem"
    letterSpacing: "0.1em"
    textTransform: "uppercase"
  meta-xs:
    fontFamily: "{fonts.mono}"
    fontSize: "0.55rem"
    letterSpacing: "0.1em"
    textTransform: "uppercase"
  meta-2xs:
    fontFamily: "{fonts.mono}"
    fontSize: "0.5rem"
    letterSpacing: "0.1em"
    textTransform: "uppercase"
  data:
    fontFamily: "{fonts.mono}"
    fontVariantNumeric: "tabular-nums"
rounded:
  base: "0.625rem"
  sm: "0.375rem"
  md: "0.5rem"
  lg: "0.625rem"
  xl: "0.875rem"
  2xl: "1.125rem"
  3xl: "1.375rem"
  4xl: "1.625rem"
  full: "9999px"
layout:
  container-marketing: "80rem"
  container-studio: "1400px"
  container-public: "1200px"
  gutter: "1.5rem"
  section-y: "4rem / 6rem / 8rem"
  breakpoint-md: "768px"
  breakpoint-lg: "1024px"
  breakpoint-xl: "1280px"
  audit-viewports: "375, 768, 1194x834, 1440"
  target-action: "36px"
  target-row: "32px"
  target-coarse: "44px"
components:
  button-label:
    fontFamily: "{fonts.mono}"
    fontSize: "0.75rem"
    letterSpacing: "0.08em"
    textTransform: "uppercase"
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.primary-foreground}"
    rounded: "calc({rounded.base} - 2px)"
    height: "{layout.target-action}"
    rule: "one filled action per screen or major section"
  button-line:
    backgroundColor: "{colors.control}"
    borderColor: "{colors.control-border}"
    textColor: "{colors.foreground}"
    rounded: "calc({rounded.base} - 2px)"
    height: "{layout.target-action}"
    rule: "every other action: framed AND filled, never plain text"
  button-row:
    backgroundColor: "transparent"
    borderColor: "{colors.control-border}"
    textColor: "{colors.foreground}"
    rounded: "{rounded.sm}"
    height: "{layout.target-row}"
    rule: "an action that belongs to a row; 44px under pointer coarse"
  button-danger:
    backgroundColor: "transparent"
    borderColor: "{colors.destructive} at 45%"
    textColor: "{colors.destructive}"
    rounded: "calc({rounded.base} - 2px)"
    rule: "never where the previous click landed"
  button-quiet:
    textColor: "{colors.muted-foreground}"
    rule: "only cancel, dismiss, withdraw, answer no"
  card:
    backgroundColor: "{colors.card}"
    borderColor: "{colors.border}"
    rounded: "{rounded.lg}"
  field:
    borderColor: "{colors.input}"
    rounded: "{rounded.md}"
    rule: "type=text + inputmode, never native validation"
  chip:
    rounded: "{rounded.full}"
  focus-ring:
    width: "3px"
    color: "{colors.ring}"
    opacity: "0.5"
  notice-error:
    textColor: "{colors.destructive}"
    backgroundColor: "{colors.destructive} at 5%"
    rule: "never /10 behind destructive text"
  plan-notice:
    borderColor: "{colors.border}"
    textColor: "{colors.muted-foreground}"
    rule: "grey hairline, no fill, never destructive"
---
# DESIGN.md — el sistema de diseño de Aerset

> Reglas y medidas; **la historia de cada regla vive en
> [`docs/decisiones/diseno/`](docs/decisiones/diseno/README.md)** y se enlaza con → h·NNN
> (el método de `CLAUDE.md`: un capítulo se escribe entero aquí mientras su oleada
> está viva y, al cerrarse, aquí queda la regla y la narración baja al fichero).
> La tabla de tokens la genera `scripts/gen_design_tokens.py` y un test la compara.

Este fichero sigue el formato **DESIGN.md** (Google Labs, abierto, en alfa): arriba, una
cabecera YAML con los tokens que lee una máquina; debajo, las reglas que lee una persona o
un agente. **La cabecera la GENERA `scripts/gen_design_tokens.py` desde
`apps/web/src/styles/global.css`** (colores por rol en los dos temas, familias, pesos y
escala de radios leídos del CSS; tipografía, medidas y componentes escritos UNA vez en el
generador) y `test_design_tokens_table.py` la compara byte a byte: nunca se edita a mano.
Las referencias `{grupo.token}` apuntan a otro token de la propia cabecera.

## 0 · Cómo se usa este fichero (Claude, Codex y cualquier agente)

**Precedencia**: lo que diga el dueño en la conversación > este fichero > `CLAUDE.md` /
`AGENTS.md` > tus valores por defecto. Si este fichero y el código discrepan, manda
`global.css` para los tokens y el código para el comportamiento, y el fichero se arregla en
el mismo PR.

**Antes de escribir una línea de UI**, en este orden:

1. **Busca el bloque en shadcnblocks pro** (§10). Siempre, aunque la pantalla parezca
   trivial; el PR dice qué buscaste y qué salió.
2. **Decide la superficie**: marketing (Meridian, §11), estudio (registro de instrumento,
   §6), panel (raíl, `Admin.astro`) o teléfono (`apps/mobile/src/ui/*`). Cada una tiene su
   contenedor (§6 «Anchos») y su kit de acciones; no se mezclan.
3. **Colores solo por ROL** (`bg-card`, `text-muted-foreground`, `border-control-border`):
   nunca un hexadecimal, un `neutral-*` ni un alfa sobre el gris obrero (§2).
4. **Jerarquía de acciones** (§6): una primaria rellena; lo demás con marco y relleno; lo
   que lleva a otro sitio, con glifo.
5. **Copia**: asesora y nunca da permiso (§1, regla de oro); cada dato con su fuente y su
   fecha; la versal en el CSS, nunca en el texto.

**Antes de enseñar o desplegar** (no son opcionales):

- `pnpm layout:audit -- --only <ruta>` en verde (ADR-058; pila con
  `scripts/layout_audit/stack.sh up`).
- Capturas en **claro y oscuro, escritorio y móvil**, juzgadas como un extraño en cinco
  segundos («Legible antes de "bien"», §6).
- `scripts/action_inventory.py --check` y los guardias de contraste/tokens del árbol en
  verde.

**Toda pantalla nueva o cambiada trae su matriz de estados y su recorrido de teclado**
(también un diálogo, una hoja o una isla; se incluye en el PR, con capturas):

- **Matriz de estados**: cada pantalla enumera los estados que le tocan y diseña y captura
  CADA UNO —no basta el feliz—: *carga* (el esqueleto o el dron de §7, nunca un hueco en
  blanco), *vacío* (honesto y con su salida, `EmptyState`), *error* (la frase de la API por
  su `code`, con cómo se sale; nunca un 422 o un 500 en crudo), *guardando*, *guardado*,
  *conflicto o sin permiso* (409, 402 o 403 explicados, con la salida que sí existe) y *sin
  conexión* donde la pantalla tenga conexión (Rodando, formularios largos del teléfono). Un
  estado que no aplica se tacha en la matriz con su motivo; un estado sin captura no está
  diseñado. «Legible antes de "bien"» (§6) rige también para los estados raros.
- **Teclado**: toda acción se alcanza con Tab **en orden visual**, con el foco VISIBLE
  (el anillo de §4, nunca `outline: none` suelto); Enter y Espacio activan lo que es botón o
  enlace; **Escape cierra** diálogos, hojas y menús y devuelve el foco a quien los abrió; y no
  hay trampa de teclado (un cajón abierto no se puede abandonar solo con el ratón). Se
  comprueba recorriendo la pantalla entera sin tocar el ratón.

**Mapa con las secciones estándar del formato**: *Overview* → §1 · *Colors* → §2 ·
*Typography* → §3 · *Layout* → §4 y §6 «Anchos» · *Elevation & Depth* y *Shapes* → §4 ·
*Components* → §7 y §10 · *Do's and Don'ts* → §6 y §8. Lo propio de Aerset y no del formato:
la marca (§5), Meridian (§11), Pencil (§12) y qué es portable a otra herramienta (§13).

## 1 · Qué es Aerset y cómo habla

Aerset (LOWLEVEL hasta el 2026-09-29, #317): SaaS para creadores de audiovisual aéreo
—estudio de producción, motor de permisos UAS españoles, portfolio público—. Voz
**técnico-editorial**: una consola de operaciones de vuelo, precisión antes que
calidez. **La credibilidad es atribución, no adjetivos**: todo dato nombra fuente y
fecha (`ENAIRE servAIS (ED-318) · MITECO/IEPNB`); un texto de seguridad se mueve
literal, nunca parafraseado. Honestidad: sin testimonios ni cifras inventadas, lo futuro con su rótulo, y **un
CTA a una puerta cerrada es peor que decir que la puerta está cerrada**. En un
consentimiento, los dos botones idénticos (AEPD).

**LA REGLA DE ORO (#223): el producto ASESORA y NUNCA da permiso.** Ninguna
pantalla dice que un vuelo, punto o aeronave concretos están permitidos, cumplen o
están cubiertos. Se nombra el RÉGIMEN y quién lo exige, la FUENTE y su fecha, y el
hueco en voz alta. El marketing de PROPÓSITO («Planifica. Legaliza. Rueda.») se
queda; la línea es gramatical y la vigila `packages/shared-domain/tests/test_no_promises.py`.

| Mal (afirma) | Bien (asesora) |
|---|---|
| «Libre. Sin zonas UAS ni espacios protegidos sobre el punto.» | «Sin señales en contra»: «En nuestras fuentes (ENAIRE, MITECO) no consta ninguna zona UAS ni espacio protegido sobre el punto. Verifica el espacio aéreo antes de volar.» |
| «Subcategoría A1 · puedes volar en ciudad» · «Campo: sin problema» | «El régimen que aplica es A1» y lo que exige; encima, lo que el resumen NO mira (espacio aéreo, noche, papeleo). |
| «No hay tráfico» | «Ahora mismo no nos llega ninguna aeronave que emita su posición en este radio. Eso no quiere decir que no haya ninguna.» |

Una PROHIBICIÓN citada con su artículo sí es la forma buena («sin respuesta
afirmativa expresa no se puede volar, art. 43.1 del RD 517/2024»). → [h·021](docs/decisiones/diseno/021-veredicto-de-spot.md), `CLAUDE.md` «The product ADVISES».

## 2 · Tokens

De `apps/web/src/styles/global.css` (`:root` claro, `.dark` oscuro). Se usan por ROL
(`bg-card`, `text-muted-foreground`), **nunca** un valor crudo, un hexadecimal ni un
peldaño `neutral-*`. El sRGB lo calcula `aerset_domain/brand.py` (Ottosson, recorte
por canal como el navegador). Tras tocar un token: `uv run python scripts/gen_design_tokens.py`.

<!-- tokens:begin · generado por scripts/gen_design_tokens.py, no editar a mano -->

| Token | Claro · oklch | Claro | Oscuro · oklch | Oscuro |
|---|---|---|---|---|
| `--background` | `oklch(1 0 0)` | `#ffffff` | `oklch(0.145 0 0)` | `#0a0a0a` |
| `--foreground` | `oklch(0.145 0 0)` | `#0a0a0a` | `oklch(0.985 0 0)` | `#fafafa` |
| `--card` | `oklch(1 0 0)` | `#ffffff` | `oklch(0.205 0 0)` | `#171717` |
| `--card-foreground` | `oklch(0.145 0 0)` | `#0a0a0a` | `oklch(0.985 0 0)` | `#fafafa` |
| `--popover` | `oklch(1 0 0)` | `#ffffff` | `oklch(0.205 0 0)` | `#171717` |
| `--popover-foreground` | `oklch(0.145 0 0)` | `#0a0a0a` | `oklch(0.985 0 0)` | `#fafafa` |
| `--primary` | `oklch(0.205 0 0)` | `#171717` | `oklch(0.922 0 0)` | `#e5e5e5` |
| `--primary-foreground` | `oklch(0.985 0 0)` | `#fafafa` | `oklch(0.205 0 0)` | `#171717` |
| `--secondary` | `oklch(0.97 0 0)` | `#f5f5f5` | `oklch(0.269 0 0)` | `#262626` |
| `--secondary-foreground` | `oklch(0.205 0 0)` | `#171717` | `oklch(0.985 0 0)` | `#fafafa` |
| `--muted` | `oklch(0.97 0 0)` | `#f5f5f5` | `oklch(0.269 0 0)` | `#262626` |
| `--muted-foreground` | `oklch(0.541 0 0)` | `#6f6f6f` | `oklch(0.708 0 0)` | `#a1a1a1` |
| `--accent` | `oklch(0.97 0 0)` | `#f5f5f5` | `oklch(0.269 0 0)` | `#262626` |
| `--accent-foreground` | `oklch(0.205 0 0)` | `#171717` | `oklch(0.985 0 0)` | `#fafafa` |
| `--destructive` | `oklch(0.55 0.245 27.325)` | `#dd0000` | `oklch(0.704 0.191 22.216)` | `#ff6467` |
| `--ok` | `oklch(0.527 0.154 150)` | `#008235` | `oklch(0.792 0.171 151)` | `#56d980` |
| `--warn` | `oklch(0.48 0.13 75)` | `#874f00` | `oklch(0.79 0.17 78)` | `#f5aa00` |
| `--info` | `oklch(0.53 0.16 255)` | `#186bc5` | `oklch(0.74 0.14 250)` | `#60b0ff` |
| `--border` | `oklch(0.922 0 0)` | `#e5e5e5` | `oklch(1 0 0 / 10%)` | `#232323 †` |
| `--input` | `oklch(0.922 0 0)` | `#e5e5e5` | `oklch(1 0 0 / 15%)` | `#2f2f2f †` |
| `--control-border` | `oklch(0.62 0 0)` | `#868686` | `oklch(0.55 0 0)` | `#717171` |
| `--control` | `oklch(0.95 0 0)` | `#eeeeee` | `oklch(0.27 0 0)` | `#262626` |
| `--ring` | `oklch(0.708 0 0)` | `#a1a1a1` | `oklch(0.556 0 0)` | `#737373` |
| `--chart-1` | `oklch(0.87 0 0)` | `#d4d4d4` | `oklch(0.87 0 0)` | `#d4d4d4` |
| `--chart-2` | `oklch(0.556 0 0)` | `#737373` | `oklch(0.556 0 0)` | `#737373` |
| `--chart-3` | `oklch(0.439 0 0)` | `#525252` | `oklch(0.439 0 0)` | `#525252` |
| `--chart-4` | `oklch(0.371 0 0)` | `#404040` | `oklch(0.371 0 0)` | `#404040` |
| `--chart-5` | `oklch(0.269 0 0)` | `#262626` | `oklch(0.269 0 0)` | `#262626` |

† Lleva alfa: el hexadecimal va aplanado sobre el `--background` de su tema.
Fuera de la tabla: `--sidebar-*` (8 tokens), la piel del raíl lateral (estudio y panel), copia de la de shadcn.

**Contrastes medidos** (WCAG 2.x sobre el sRGB de arriba; ✗ = por debajo del mínimo):

| Par | Claro | Oscuro | Mínimo |
|---|---|---|---|
| `--foreground` sobre `--background` (tinta) | 19,79:1 | 18,96:1 | 4,50:1 |
| `--muted-foreground` sobre `--background` | 5,04:1 | 7,63:1 | 4,50:1 |
| `--muted-foreground` sobre `--muted` (hover, `<code>`) | 4,62:1 | 5,83:1 | 4,50:1 |
| `--primary-foreground` sobre `--primary` (`.btn-primary`) | 17,16:1 | 14,22:1 | 4,50:1 |
| `--foreground` sobre `--control` (`.btn-line`) | 17,10:1 | 14,43:1 | 4,50:1 |
| `--control-border` sobre `--background` (marco) | 3,64:1 | 4,08:1 | 3,00:1 |
| `--control-border` sobre `--muted` | 3,34:1 | 3,11:1 | 3,00:1 |
| `--control-border` sobre `--control` (su relleno) | 3,15:1 | 3,11:1 | 3,00:1 |
| `--destructive` sobre `--background` | 5,15:1 | 6,84:1 | 4,50:1 |
| `--destructive` sobre su tinte `/5` | 4,71:1 | 6,56:1 | 4,50:1 |
| `--warn` sobre `--background` | 6,65:1 | 10,04:1 | 4,50:1 |
| `--warn` sobre `--muted` (tierra del mapa) | 6,10:1 | 7,66:1 | 4,50:1 |
| `--info` sobre `--background` | 5,34:1 | 8,62:1 | 4,50:1 |
| `--info` sobre `--muted` | 4,90:1 | 6,58:1 | 4,50:1 |
| `--ok` sobre `--background` | 4,94:1 | 11,00:1 | 4,50:1 |
| PROHIBIDO: `--muted-foreground` al 70 % sobre `--background` | 2,81:1 ✗ | 4,20:1 ✗ | 4,50:1 |
| PROHIBIDO: `--destructive` sobre su tinte `/10` | 4,30:1 ✗ | 6,19:1 | 4,50:1 |
| Marco viejo: `--input` sobre `--background` | 1,26:1 ✗ | 1,47:1 ✗ | 3,00:1 |

<!-- tokens:end -->

### Roles y semánticos

- **Página y texto**: `--background` papel, `--foreground` tinta (el par de máximo
  contraste, para el dato más importante); `--card` siempre con `border-border`.
  `--muted-foreground` es el gris obrero y **el SUELO del tema claro** (a 0,7 % de
  luz de 4,5:1 sobre `--muted`): no hay variante «atenuada»; la jerarquía sale del
  peso, el tamaño y el sitio. → [h·012](docs/decisiones/diseno/012-alfa-sobre-el-texto.md)
- **Acción**: `--primary` se invierte con el tema (no es «el color de marca»).
  `--control` / `--control-border` son la piel de una acción enmarcada;
  `--control-border` es el único token nacido con el 3:1 de WCAG 1.4.11. `--input`
  es solo el filete de un CAMPO (1,26:1, no vale como marco de acción). `--accent`
  es la superficie de HOVER de shadcn, no énfasis de marca. → [h·017](docs/decisiones/diseno/017-el-marco.md)
- **`--destructive`** — «esto impide volar, está caducado o falta». El ÚNICO color
  cálido. **No** para: un límite de plan, «sin comprobar», un botón de volver a
  comprobar, una pregunta para una persona, una miniatura que falta en la página
  pública ni un interruptor. Tinte detrás de su texto: como mucho `/5`.
  → [h·014](docs/decisiones/diseno/014-destructive-sobre-su-tinte.md)
- **`--warn`** — «aplica y no impide» (zona que pide comunicación previa,
  aeródromo en el panel). No escala el error: lo escalona. → [h·001](docs/decisiones/diseno/001-paleta-meridian-warn-info.md)
- **`--info`** — «es información, no una condición» (zona informativa, espacio
  protegido en el panel, recordatorio de cobertura, tráfico visible). → [h·022](docs/decisiones/diseno/022-mapa-de-otro.md)
- **`--ok`** — estado operativo y nada más: permiso aprobado, checklist completa,
  spot verificado. **Nunca** «puedes volar»: el semáforo del rodaje no pinta
  `NOTHING_FLAGGED` en verde y un bloque 3D nunca es verde. Nunca decoración.
- **Rojo y ámbar** se separan mal bajo deuteranopia (razón de luminancia 1,29 en
  claro; el ΔE 19,7 escrito es del rojo ANTERIOR y no se ha recalculado). Donde haya
  sitio, segunda señal: trazo discontinuo o rótulo. → [h·001](docs/decisiones/diseno/001-paleta-meridian-warn-info.md)
- **`--chart-1..5`** es una rampa gris IGUAL en los dos temas (invisible por un
  extremo en cada uno). Una sola serie va en `--foreground` sobre `--card`. → [h·028](docs/decisiones/diseno/028-primera-grafica.md)
- **Alfa**: prohibido sobre `--muted-foreground` (también `opacity-N` sobre texto
  que hereda ese color); sobre `--foreground` o una superficie oscura es
  composición (`foreground/15` para filetes y rellenos, nunca texto).
  → [h·012](docs/decisiones/diseno/012-alfa-sobre-el-texto.md), [h·013](docs/decisiones/diseno/013-escala-neutral-a-pelo.md)
- **`.text-chrome`**: el relleno metálico de display, **una palabra por pantalla
  como mucho**, nunca en el logo. Las secciones oscuras dentro de una página clara
  son `class="dark bg-background"` + `data-section-dark`. → [h·001](docs/decisiones/diseno/001-paleta-meridian-warn-info.md)

## 3 · Tipografía

Tres familias por la Font API de Astro (`astro.config.ts`, ficheros en
`packages/brand-fonts/`), cada una en 400/500/600 (700 en las dos primeras):

| Rol | Familia | Variable | Uso |
|---|---|---|---|
| Display | **Space Grotesk** | `font-display` | Titulares, peso 600 (`--display-weight`), tracking apretado |
| Texto | **DM Sans** | `font-sans` | Cuerpo, peso 400 (`--text-weight`) |
| Meta y datos | **JetBrains Mono** | `font-mono` | Rótulos, cifras, coordenadas, matrículas, DNI, horas: todo lo que alguien transcribe |

- **Sin cursiva, a propósito.** No se declara ningún corte `italic`; `global.css`
  endereza `em` en los titulares para que el navegador no la sintetice, y en el blog
  `*t*` se pinta recto. No se inventa sustituto. → [h·036](docs/decisiones/diseno/036-blog.md)
- **El registro meta** (el hábito más reconocible): `.text-meta` 0,6875rem (11 px),
  `.text-meta-xs` 0,55rem, `.text-meta-2xs` 0,5rem (8 px); mono, versal,
  `tracking-widest`. `-2xs` es para ATRIBUCIONES y rótulos de dos palabras; una
  explicación va en `text-xs` en caja baja. Una frase larga dentro de un `<label>`
  deshace el registro (`font-sans normal-case tracking-normal`). → [h·018](docs/decisiones/diseno/018-embudo-gis.md), [h·034](docs/decisiones/diseno/034-formulario-publico.md)
- **Antetítulo numerado**: `// 01 · Nombre de sección`, numeral sin atenuar. En un
  `.tsx` va entre llaves (`{'// 02 · Nombre'}`) o JSX lo lee como comentario.
  → [h·029](docs/decisiones/diseno/029-configurador.md)
- **La versal va en el CSS** (`uppercase` o `.text-meta`), nunca en el texto
  fuente: un lector de pantalla deletrea «MIR». → [h·031](docs/decisiones/diseno/031-versal-en-el-css.md)
- **Escala de marketing**: hero `text-5xl md:text-7xl lg:text-8xl` con
  `leading-[0.95] tracking-tight text-balance`; secciones `text-4xl md:text-6xl`.
  La raíz sube a 17 px desde 1920 px y a 18,5 px desde 2560 px: todo en `rem`.
- **Números**: coma decimal (`packages/numbers`, nunca `toLocaleString`); las
  coordenadas con PUNTO, en mono y `whitespace-nowrap`. → [h·022](docs/decisiones/diseno/022-mapa-de-otro.md)
- **Teléfono**: un peso es una FAMILIA (`.ttf` estáticos: el variable no honra
  `fontWeight`); un campo a 16 pt o iOS hace zoom. → [h·038](docs/decisiones/diseno/038-marca-en-el-telefono.md)

## 4 · Espaciado, radios, sombras y movimiento

- **Contenedores**: `.container` = 80rem, `padding-inline: 1.5rem` (nuestra
  `@utility` sustituye a la de Tailwind). El estudio usa `max-w-[1400px]`.
  `.section-padding` = `py-16 md:py-24 lg:py-32`; `.hero-padding` para héroes.
- **Rejillas de tarjetas**: `gap-4/6` con cada tarjeta con su borde, o filete en la
  CELDA (`border-r border-b` + `overflow-hidden -mr-px -mb-px`). Una por sección.
  `gap-px bg-border` SOLO si el número de celdas no lo deciden los datos. → [h·011](docs/decisiones/diseno/011-antipatrones-de-maquetacion.md)
- **Radio**: `--radius: 0.625rem` y su escala (`sm` 0,6× … `4xl` 2,6×). Tarjetas
  `rounded-lg`, chips `rounded-full`, botones del estudio `--radius` − 2 px.
- **Objetivos**: 36 px (`.btn-line`, `.btn-primary`), 32 px (`.btn-row`), 44 px bajo
  `pointer: coarse`; en el teléfono 44 pt es el suelo (con `hitSlop`, no engordando
  la caja).
- **Sombras**: casi ninguna. El foco es un anillo de 3 px de `--ring` al 50 %
  (`box-shadow`) en las cuatro clases `.btn-*`; los campos, al 25 %. `.btn-line`
  lleva `0 1px 2px` al 5 %. Nada de sombras decorativas.
- **Movimiento** (`motion/react`): navegación con `EASE = [0.32, 0.72, 0, 1]` y el
  corchete `[ Activo ]`; secciones y pie con `[0.16, 1, 0.3, 1]`; el héroe, paralaje
  de ratón ±4°. En pantallas de trabajo no se anima la entrada de datos.
- **`prefers-reduced-motion`**, siempre: `hooks/use-prefers-reduced-motion.ts` en
  React; en CSS cada animación del bloque LOADING se apaga en su `@media`
  (`test_loading_motion.py`); View Transitions a `navigation: none`; el 3D salta
  sin animar. Única excepción: la línea «está tardando más de lo normal».
- **Esperas**: el dron de `components/loading/DroneMark.astro`; el indicador de
  navegación aparece a los 180 ms; los mapas pulsan su fondo (`data-map-loading`)
  hasta `load` o hasta `settle()` en el camino sin mapa.

## 5 · Marca

Ficheros en `apps/web/public/brand/`, **generados** por `scripts/brand_assets.py`
(ver su `README.md`). El isotipo es un visor de cámara con cruz
(`components/icons/aerset-mark.tsx`); el wordmark «AERSET» son PATHS de JetBrains
Mono 500 con 0,22 em de tracking, porque un SVG en `<img>` no hereda fuentes.

| Fichero | Cuándo |
|---|---|
| `logo-horizontal-light.svg` | Logo completo sobre fondo claro: prensa, README, presentaciones |
| `logo-horizontal-dark.svg` | Lo mismo sobre fondo oscuro |
| `logo-mark-square.svg` | Isotipo con esquina redondeada: avatares, GitHub, Slack, iconos de app |
| `logo-mark-circle.svg` | Isotipo para avatares circulares |
| `apps/web/public/favicon.svg` | Favicon (el panel lleva el mismo) |
| `apps/mobile/assets/icon.png` · `adaptive-icon.png` · `splash-icon.png` | Icono y arranque de la app (1024 px) |
| `apps/web/public/og.jpg` | Tarjeta social; dirección estable, fuera de `/_astro/` a propósito |

- Solo neutros (tinta y papel). Nunca el lima de mc-theme. No estirar, no rotar,
  sin degradados. El isotipo solo donde ocho letras serían una mancha (avatar,
  favicon).
- **Zona de respeto y tamaño mínimo: NO están definidos.** No hay cifra escrita en
  ningún fichero de marca; cuando haga falta, se decide y se escribe aquí.
- En la página pública de un tenant (`/p/<slug>`) la marca es la del tenant:
  `og:site_name` y la imagen son suyas, no nuestras.

## 6 · Reglas de uso

### Jerarquía de acciones

Las seis reglas de la oleada 69, más el marco de la 75. Lo vigila
`scripts/action_inventory.py --check` (y `action-frames.test.ts` sobre el HTML servido).

- **(a)** UNA acción primaria rellena por pantalla o sección mayor: el verbo por el
  que existe. Lo demás baja a `.btn-line`; nada sube.
- **(b)** Toda acción que lleva a otro sitio es SECUNDARIA CON MARCO y lleva glifo:
  `→` dentro del producto, `↗` al salir (pestaña nueva), `↓` descarga. `.btn-row`
  cuando pertenece a una FILA. Nunca un enlace subrayado en un párrafo ni un control
  que es solo texto.
- **(c)** El nivel `quiet` (solo texto) es para cancelar, descartar, retirar y
  responder «no». Un atajo («Ver todos →») no es un «no»: lleva marco.
- **(d)** Las acciones van AGRUPADAS, arriba (`slot="acciones"` de `PageHeader`) o
  al final; nunca repartidas en la prosa.
- **(e)** Una destructiva no ocupa el sitio donde acaba de haber otra acción: el
  segundo clic cae donde cayó el primero.
- **(f)** El nombre accesible dice verbo y destino («Abrir en Maps»); el glifo va
  `aria-hidden` en su propio `<span>`, nunca dentro del catálogo.
- **Cita frente a acción**: una CITA va en línea dentro de la frase y nombra un
  documento (subrayada); una ACCIÓN va sola y empieza por verbo o destino (marco).
- **Las acciones DESTACAN** (dueño, 2026-09-11: «parece todo texto plano sin
  acciones»): `.btn-line` tiene relleno `--control` y marco `--control-border`; la
  tinta de `.btn-row` es `--foreground`, no el gris de la prosa; lo que separa
  `row` de `line` es el TAMAÑO y el relleno, nunca el contraste. No volver a
  «minimalizar» sin preguntar. En el teléfono, la misma jerarquía y todo `:hover`
  es un PULSAR. → [h·016](docs/decisiones/diseno/016-jerarquia-de-acciones.md), [h·017](docs/decisiones/diseno/017-el-marco.md)

### El marco, el numeral y el registro de instrumento

- **El numeral de una sección es identidad**: un bloque reutilizable lo recibe por
  propiedad; al tocar una columna se renumera entera; al partir una pantalla, cada
  mitad empieza en su 01. **El numeral de una pantalla del estudio empieza en 01**
  (2026-08-13, #204), sigue el orden del DOM y no se recalcula en ejecución: un
  hueco dice «esa sección no tiene nada que decir aquí». Una pantalla de una sola
  pieza no lleva numeral. Lo vigila `test_screen_numeral.py`. → [h·025](docs/decisiones/diseno/025-numeral-de-seccion.md)
- **El registro de instrumento es un componente**: el estudio habla con
  `StudioButton`/`studioButtonVariants` y `.btn-*`, nunca con el `<Button>` de
  Meridian (píldora de 44 px con un `<canvas>` WebGL por botón). → [h·020](docs/decisiones/diseno/020-registro-de-instrumento.md)
- **Raíl del estudio** (#301): todo a la vista, UNA fila actual en TINTA con
  `aria-current`, iconos en todas las filas, «dónde estoy» arriba a la izquierda; el
  menú de la cuenta tiene su tope en el TIPO y vaciarlo no es llenar el raíl. → [h·032](docs/decisiones/diseno/032-contenedores-cabecera-y-peligro.md)

### Estados por forma, nunca solo por color

Lo marcado o activo se distingue por **tinta y fondo** (con `aria-pressed` o
`aria-current`), por la forma del icono o por el trazo: el color ya significa algo
sobre un vuelo, y todo punto de color lleva su palabra. El dato principal de un mapa
es **tinta sobre papel** (punto del rodaje: 18,15:1 claro, 14,48:1 oscuro); clúster =
aro con cifra, sin color; ADS-B relleno y OGN en contorno; GNSS por forma. → [h·004](docs/decisiones/diseno/004-el-mapa-sin-tokens.md), [h·006](docs/decisiones/diseno/006-spots-agrupados.md), [h·018](docs/decisiones/diseno/018-embudo-gis.md), [h·037](docs/decisiones/diseno/037-chat-del-asistente.md)

### Lo que el plan no incluye va en gris

`PlanNotice`: filete de un pelo en `--border`, rótulo `.text-meta`, frase en gris,
**sin relleno y sin `destructive`**; se dice ANTES del 402, nombra el plan que lo
abre, nunca el precio, y arriba del todo manda a Soporte. El tope del asistente
lleva el mismo marco, jamás el de una avería. Se marca la SECCIÓN solo si está
cerrada entera, y se dice también lo que no se cobra en ningún plan. Qué es de pago
lo decide `lib/capacidades.ts`, nunca una pantalla. → [h·024](docs/decisiones/diseno/024-plan-en-gris.md), [h·037](docs/decisiones/diseno/037-chat-del-asistente.md)

### Móvil sencillo y sin 3D

Regla del dueño (2026-09-23): el 3D y lo pesado son SOLO para la web en escritorio
o tableta. En el teléfono (app y web estrecha) la MISMA información en texto o 2D,
sin descargar el paquete pesado: puerta CSS `hidden md:block` más `canDraw3d` antes
del `import()` dinámico (`test_scene3d_gate.py`). La app de Expo no recibe estas
vistas. → [h·007](docs/decisiones/diseno/007-rodaje-en-3d.md), `CLAUDE.md` «El rodaje en 3D».

### Legible antes de «bien»

Regla del dueño (2026-09-24): lo visual no está bien porque desapareció el fallo
buscado; tiene que entenderse **en cinco segundos por un extraño**, juzgado en
capturas (claro y oscuro, escritorio y móvil) ANTES de desplegar o de decirlo. En
marketing, más estricto: si no se lee, fuera. Una vista contesta la pregunta del
usuario («¿mi vuelo entró en una zona?»), no solo dibuja datos. → [h·007](docs/decisiones/diseno/007-rodaje-en-3d.md)

### Mapas, clústeres y 3D

- Un estilo de mapa no lee CSS: el token se convierte pintándolo en un lienzo de
  1×1 (`lib/maplibre-comun.ts`, gemelo `maplibre-panel.ts`). Una sola rampa papel →
  tinta (tierra `--muted`, vías `--border`, agua `--ring`, rótulos
  `--muted-foreground`), sin `isDark()`; se viste por `source-layer`, nunca por id.
  → [h·004](docs/decisiones/diseno/004-el-mapa-sin-tokens.md)
- La atribución del PNOA es condición de licencia: `compact: false`. Lo que el mapa
  NO pinta se dice donde se echaría en falta; la ausencia de una capa se explica
  dentro del mapa. Rellenos translúcidos solo donde el SOLAPE es el dato.
  → [h·005](docs/decisiones/diseno/005-mapa-del-panel.md)
- Clústeres (#299): relleno `--background`, aro y cifra `--foreground`,
  `point_count` crudo, todas las capas `*-allow-overlap`; la cifra cuenta lo
  cargado y la frase lo dice pasado el techo. → [h·006](docs/decisiones/diseno/006-spots-agrupados.md)
- Un mapa pequeño de una ficha es MapLibre con `interactive: false`, no una imagen
  de pago por visita; lo que se pierde sin JavaScript se dice. → [h·010](docs/decisiones/diseno/010-ficha-de-spot-sin-imagen.md)
- 3D: nunca un volumen translúcido macizo; se dibuja lo que lo limita (aristas,
  bordes, discontinuo donde cortó el dibujo) y el tope de 600 m se dice. El color
  identifica la zona, no la gravedad, y **`--ok` queda fuera**. Etiquetas que no
  salen del lienzo ni se pisan. La vista se ABRE, nada gira solo. → [h·007](docs/decisiones/diseno/007-rodaje-en-3d.md),
  [h·008](docs/decisiones/diseno/008-vuelo-en-3d.md), `CLAUDE.md` «Los volúmenes».

### Correo y PDF fuera del navegador

El COLOR se deriva de `brand.py` (a mano, el correo vistió la paleta muerta un año);
la TIPOGRAFÍA no se incrusta en el PDF (fuentes base-14). La marca se reconoce por el
registro: rótulos mono versales con numeral, filetes de un pelo, gris obrero,
`--destructive` solo para lo que falta o impide volar, mono para lo transcribible.
En papel **la hoja se separa** (membrete y pie con marca, proyecto, fecha y
`pág. n/total`, nunca en las anexadas); en el correo cada texto lleva su fondo.
→ [h·003](docs/decisiones/diseno/003-correo-y-dossier.md), `CLAUDE.md` «Email».

### Imágenes optimizadas en el build

Ninguna imagen se transforma en el pod (Sharp en ejecución: 17,6 s por imagen con
50m de CPU y `/_image` en 500). Ni `<Image>` de `astro:assets`: la fuente va a
`src/assets/`, se declara en `scripts/optimize_images.mjs` (`pnpm run images`), se
importa con `?url` y se pinta con `<img>`/`<picture>` con `width`, `height`,
`sizes`, `loading` y `decoding`. Calidad por contenido (foto q72, captura q90); AVIF
solo donde paga. Única excepción: `/og.jpg`. Lo vigila `test_web_images.py`.
→ [h·009](docs/decisiones/diseno/009-imagenes-en-la-web.md)

### Formularios, confirmaciones y huecos

- Nada de validación nativa (`required`, `type="email"`, `pattern`,
  `type="number"`): bloquea el formulario ENTERO en silencio. `type="text"` +
  `inputmode`, y el servidor contesta. → [h·034](docs/decisiones/diseno/034-formulario-publico.md)
- Nunca `confirm()`: la confirmación va en la fila (`RowDelete.astro`) con el botón
  destructivo donde NO estaba el que se pulsó. → [h·037](docs/decisiones/diseno/037-chat-del-asistente.md)
- La frase de consentimiento y los topes se le PREGUNTAN al servidor; una copia en
  la plantilla se separa. Un enlace que actúa por `GET` solo si equivocarse es
  recuperable (la baja sí, confirmar no). Un mismo hecho con dos lectores tiene
  UNA copia (la revelación de la bolsa). → [h·034](docs/decisiones/diseno/034-formulario-publico.md), [h·023](docs/decisiones/diseno/023-la-bolsa.md)
- Elegir no es mandar; lo publicado y lo que se va a mandar, en columnas distintas.
  Un fichero que no está se DIBUJA: en `destructive` donde está quien lo arregla,
  neutro en la página pública del tenant. → [h·033](docs/decisiones/diseno/033-subir-un-fichero.md)
- «Sin medir», «no consta», «sin clasificar» se escriben en gris y sin alarma; una
  propuesta de la máquina solo se enseña cuando DISCREPA. Una pregunta para una
  persona va en gris aunque el impedimento de encima vaya en `destructive`; cerrar
  es un ACTO con su propio botón. → [h·033](docs/decisiones/diseno/033-subir-un-fichero.md), [h·030](docs/decisiones/diseno/030-registro-de-averias.md)
- Un documento de identidad va en mono y sin restricción nativa; si borrar exige
  antes otra cosa, el botón sale deshabilitado con la frase que dice qué. → [h·027](docs/decisiones/diseno/027-padron-de-personas.md)

### Composición de pantallas densas y gráficas

- Lo que se lee junto se coloca junto (un formulario al lado de lo que cambia); lo
  que dice «hoy no vueles» va a ancho completo arriba; el ancho lo decide la forma
  del dato; nada de `grid-flow-dense`; la atribución viaja con su dato; la ausencia
  de una tarjeta se explica. → [h·026](docs/decisiones/diseno/026-rejilla-bento.md)
- Una gráfica: lo no medido no se dibuja (la cifra parcial lleva `≥`), sin
  animación, eje con coma, encima de la tabla y nunca en su lugar; una isla no puede
  ser el único sitio de un dato. → [h·028](docs/decisiones/diseno/028-primera-grafica.md)
- Un configurador deriva sus opciones de la tabla, abre en lo más barato y no
  pregunta lo que nadie puede contestar. → [h·029](docs/decisiones/diseno/029-configurador.md)

### Anchos

**Los anchos los decide el contenedor, no el elemento. Todo bloque pertenece a una
rejilla o llena su contenedor.** Un bloque suelto se resuelve de una de tres formas:
ocupa todo el ancho (`w-full`, `col-span-full`), se agrupa con sus hermanos en un bento
o una fila completa, o lleva un ancho de lectura justificado y alineado con la rejilla
(`data-reading-width`). Un bento, una rejilla completa o una columna de prosa están
bien; lo que no, es el HUÉRFANO: la tarjeta sola en una fila de tres, la caja con un
`max-w` flotando con aire a la derecha, la última fila descolgada.

| Regla | Cómo |
|---|---|
| Un contenedor de página por superficie | estudio `max-w-[1400px]`, marketing `.container`, páginas públicas `max-w-[1200px]`, panel el hueco junto al raíl; dentro, nadie pone otro tope |
| Pilas al ancho completo | `flex-col` con `stretch` (nunca `items-start` en una pila de cajas); un chip o un botón en línea lleva `data-intrinsic-width` |
| Rejillas que reparten | `grid-cols-n` + `min-w-0` en cada hijo con texto; la suelta va `col-span-full`; galería de datos → `data-allow-partial-row` |
| Formularios | en móvil, campos y botón de enviar al 100 % |
| Tablas | desplaza su marco (`overflow-x-auto`) o pasa a tarjetas (`.table-stack`), nunca la página |
| Texto | partir línea antes que «…»; solo un identificador se trunca, con `data-allow-truncate` y `title` |
| Pantallas fijas (Rodando, 1194×834) | todo cabe sin desplazarse; lo que desplaza a propósito, `data-allow-scroll` |

**Se comprueba, no se recuerda**: `pnpm layout:audit` (con `scripts/layout_audit/stack.sh
up` antes) recorre todas las páginas a 375, 768, 1194×834 y 1440 y da el selector y la
captura de cada huérfano, texto cortado o desbordamiento. Ninguna pantalla se enseña
sin pasarlo. → [ADR-058](docs/adr/ADR-058-los-anchos-los-decide-el-contenedor.md)

## 7 · Componentes

**ANTES DE ESCRIBIR UI A MANO, SE BUSCA EN SHADCNBLOCKS PRO — REGLA DEL DUEÑO.** La licencia
es nuestra y el catálogo tiene miles de bloques: reinventar uno que ya existe cuesta más y
sale peor. El camino es el **MCP `shadcn`** (el que lleva la clave de shadcnblocks; NO el
viejo `Shadcn_UI`, que es el registro público y tiene `list_blocks` roto):
`search_items_in_registries` → `view_items_in_registries` / `get_item_examples_from_registries`
→ `get_add_command_for_items`. Sin el MCP, lo mismo por la CLI:
`pnpm dlx shadcn@latest search @shadcnblocks -q …`. Se busca SIEMPRE, y el PR dice qué se
buscó y qué salió. Si el bloque es de VENTA y la pantalla de TRABAJO (bento, team,
timeline, data table), se compone con el kit del estudio y se dice por qué. `components/ui/**` es vendorizado:
se arregla en el sitio de la llamada (salvo las dos divergencias de `ui/button.tsx`).

| Componente | Para qué |
|---|---|
| `ui/button-studio.tsx` (`StudioButton`) · `.btn-primary/-line/-row/-danger` | Acciones del estudio y del panel: `default`/`outline`/`row`/`rowDanger`/`danger`/`quiet` |
| `ui/button.tsx` (Meridian) | Solo marketing, en islas `.tsx`; nunca en tablas |
| `MeridianAction.astro` | Acción de marketing en un `.astro`, sin isla ni anillo (por defecto) |
| `MeridianAction.tsx` | La misma con anillo del sombreador, cuando convive con primarias que lo tienen |
| `ActionButton.astro` · `ActionPanel.astro` | La acción de cabecera que abre un formulario, desplegado bajo la cabecera |
| `PageHeader.astro` · `SectionHeader.astro` · `Kicker.astro` | Antetítulo `// NN` + título; sección con su atajo; el numeral |
| `Breadcrumb.astro` | «Dónde estoy» y la vuelta, igual en todas las pantallas |
| `ListPanel.astro` · `.table-stack` | Marco de una tabla; tabla que pasa a tarjetas bajo `md` (cada `<td>` con `data-label`) |
| `FormPanel.astro` | Panel de alta/edición junto a una lista, plegado salvo cuando el formulario ES el trabajo |
| `EmptyState.astro` | Estado vacío honesto, con su salida en `.btn-line` |
| `Notice.astro` | Aviso con `role="alert"` (sobre `ui/alert`) |
| `PlanNotice.astro` · `PlanNoticeCard.tsx` | Lo que el plan no incluye, en gris |
| `Flash.astro` | Confirmación tras un PRG (`?ok=<clave>`) |
| `RowDelete.astro` | Borrado confirmado en la fila, sin `confirm()` |
| `Combobox.tsx` | Desplegable: isla con `<input type="hidden">`, `client:load` |
| `SelectEnhancer.astro` | El `<select>` mejorado de las pantallas aún sin migrar |
| `Tag.astro` | Píldora de estado (`default`/`accent`/`warn`/`ok`/`mute`), sin partir |
| `LegalNote.astro` | «No es asesoramiento legal», donde falta de verdad (no en cada botón) |
| `PieceThumb.astro` | Miniatura de portfolio con su último escalón dibujado |
| `Pagination.astro` | Paginación por enlaces, sin isla |
| `loading/DroneMark.astro` · `Skeleton.astro` · `PendingSection.astro` | Esperas y server islands |
| `components/spots/difficulty.ts` | Los seis tonos del veredicto de un spot: una tabla, nunca otra copia |
| `Isla.astro` (panel) | Monta React sin `client:*`, cuyos `<script>` en línea bloquea la CSP del panel |
| `apps/mobile/src/ui/*` | El espejo en el teléfono: `Screen` posee el área segura; `Stack` posee los huecos |

## 8 · Antipatrones

- ❌ Una acción escrita como prosa (palabra subrayada, gris de la frase). → [h·016](docs/decisiones/diseno/016-jerarquia-de-acciones.md)
- ❌ `text-muted-foreground/70` (2,81:1) y cualquier alfa u `opacity` sobre el gris obrero. → [h·012](docs/decisiones/diseno/012-alfa-sobre-el-texto.md)
- ❌ Un peldaño `neutral-*` a pelo: no se invierte con el tema. → [h·013](docs/decisiones/diseno/013-escala-neutral-a-pelo.md)
- ❌ `bg-destructive/10` detrás de `text-destructive` en claro (4,30:1). → [h·014](docs/decisiones/diseno/014-destructive-sobre-su-tinte.md)
- ❌ `var(--color-accent)` como énfasis (es un gris de hover); degradados gigantes rotados (Chromium deja de pintar lo de debajo). → [h·011](docs/decisiones/diseno/011-antipatrones-de-maquetacion.md)
- ❌ Componer Radix (Tabs, Dialog, Popover…) desde un `.astro`; React donde basta HTML; `client:visible` en un campo. → [h·035](docs/decisiones/diseno/035-desplegables.md)
- ❌ `<Button asChild>` en un `.astro` (sirve un `<a>` sin una clase); un `<style>` devuelto por un render de React (viaja una vez por instancia). → [h·019](docs/decisiones/diseno/019-lo-que-escribe-el-servidor.md)
- ❌ Una isla con su propio `<form>` dentro del `<form>` de la página. → [h·015](docs/decisiones/diseno/015-astro-rompe-en-silencio.md)
- ❌ Un enlace en línea que empieza en la línea siguiente al texto (Astro se come el espacio: `{' '}`). → [h·015](docs/decisiones/diseno/015-astro-rompe-en-silencio.md)
- ❌ `gap-px bg-border` en una rejilla cuyo número de celdas deciden los datos. → [h·011](docs/decisiones/diseno/011-antipatrones-de-maquetacion.md)
- ❌ Más de una palabra `.text-chrome` por pantalla; cursiva sintética. → [h·002](docs/decisiones/diseno/002-tipografia-maquetacion-movimiento.md)
- ❌ Un límite de plan con el marco de una avería. → [h·037](docs/decisiones/diseno/037-chat-del-asistente.md)
- ❌ Un color nuevo para marcar un estado (activo, votado, capa encendida). → [h·021](docs/decisiones/diseno/021-veredicto-de-spot.md)
- ❌ Un volumen translúcido grande en 3D: tiñe todo lo que tiene detrás. → [h·007](docs/decisiones/diseno/007-rodaje-en-3d.md)
- ❌ Un enlace escrito POR EL MODELO hecho clicable (sí el del corpus). → [h·037](docs/decisiones/diseno/037-chat-del-asistente.md)
- ❌ Un `.btn-primary` dentro de un menú: se come el menú. → [h·032](docs/decisiones/diseno/032-contenedores-cabecera-y-peligro.md)
- ❌ Un numeral que se recalcula al pintar, o dos secciones con el mismo. → [h·025](docs/decisiones/diseno/025-numeral-de-seccion.md)
- ❌ `<Image>` de `astro:assets` o una imagen en `public/` que no sea `/og.jpg`. → [h·009](docs/decisiones/diseno/009-imagenes-en-la-web.md)
- ❌ Una hoja de estilos que nadie importa: es una fuente citable (así volvió mc-theme). → [h·031](docs/decisiones/diseno/031-versal-en-el-css.md)
- ❌ Una foto de catálogo generada por un modelo (`CLAUDE.md` «What NOT to do»).
- ❌ Una pantalla del teléfono debajo de la barra de estado; un kit que compila pero no se ha mirado. → [h·038](docs/decisiones/diseno/038-marca-en-el-telefono.md)

## 9 · Dónde vive cada cosa

| Qué | Dónde |
|---|---|
| Tokens (fuente de verdad) | `apps/web/src/styles/global.css`; la copia del panel en `apps/backoffice-web/src/styles/global.css` |
| Conversión oklch → sRGB y contraste | `packages/shared-domain/src/aerset_domain/brand.py` (+ `test_brand.py`) |
| Cabecera YAML y tabla de tokens de este fichero | `scripts/gen_design_tokens.py` (+ `test_design_tokens_table.py`) |
| Registro de bloques y estilo de shadcn | `apps/web/components.json` (y el del panel), servidor MCP `shadcn` en `~/.claude.json` |
| Manual de marca del panel | `/docs/marca`, generado por `scripts/gen_docs_brand.py` |
| Tokens del teléfono | `apps/mobile/src/theme/tokens.ts` (calculados y comparados en `tokens.test.ts`) |
| Banco de pruebas visual | `/dev/tokens` en `apps/web` y en la app (solo desarrollo) |
| Tipografías | `packages/brand-fonts/`, declaradas en `apps/web/astro.config.ts` |
| Ficheros de marca | `apps/web/public/brand/` (generados por `scripts/brand_assets.py`) |
| Diseño en Pencil | `design/aerset.pen` y sus exportaciones en `design/aerset-assets/` (se abre desde ahí con Pencil; ver `design/README.md`) |
| La historia de cada regla | `docs/decisiones/diseno/` ([índice](docs/decisiones/diseno/README.md)) |

## 10 · Cómo se construye: Tailwind v4 + shadcn + shadcnblocks pro

**Tailwind v4, sin `tailwind.config`.** Todo vive en `global.css` (uno por app):
`@import 'tailwindcss'`, `@import 'tw-animate-css'`, `@import 'shadcn/tailwind.css'` y
`@custom-variant dark (&:is(.dark *))`. Los tokens se declaran en `:root` y `.dark` como
`oklch(...)` y se publican a Tailwind con `@theme inline` (`--color-background:
var(--background)`…), así que cada rol es una utilidad: `bg-background`, `text-foreground`,
`bg-card`, `border-border`, `bg-control`, `border-control-border`, `text-muted-foreground`,
`text-destructive`/`warn`/`info`/`ok`. Un token nuevo: `:root` + `.dark` + `@theme inline`
+ `uv run python scripts/gen_design_tokens.py` (cabecera y tabla) + la variable del `.pen`
(§12), en el MISMO PR. `.container` es nuestra `@utility` (80rem, 1.5rem de margen), no la
de Tailwind.

- **`shadcn/tailwind.css` NO es opcional** con el estilo `radix-nova`: sin él, las clases
  `data-active:`/`data-open:` del kit se leen como «el atributo existe», React escribe
  `data-active="false"` en todas las filas y todas salen activas (medido en el panel, #277).
- Clases arbitrarias solo para lo que el sistema ya mide (`text-[0.6875rem]` del registro
  meta vive en `.text-meta`, no repartido por las pantallas).

**shadcn** (`components.json`): estilo `radix-nova`, `baseColor: neutral`,
`cssVariables: true`, iconos `lucide`, alias `@/components`, `@/lib/utils`,
`@/components/ui`. El registro `@shadcnblocks` lleva la cabecera
`Bearer ${SHADCNBLOCKS_API_KEY}`: **la clave nunca se escribe en un fichero versionado**.

**shadcnblocks pro, SIEMPRE primero (regla del dueño).** El camino es el **MCP `shadcn`**
(`npx shadcn@latest mcp`, con `SHADCNBLOCKS_API_KEY` por referencia en `~/.claude.json`), en
este orden:

1. `search_items_in_registries` (registro `@shadcnblocks`, términos del trabajo: «pricing»,
   «data table», «sidebar», «feature tabs»…).
2. `view_items_in_registries` y `get_item_examples_from_registries` para leer el código y
   las variantes ANTES de elegir.
3. `get_add_command_for_items` → `pnpm dlx shadcn@latest add @shadcnblocks/<nombre>` en la
   app que toca.
4. `get_audit_checklist` al terminar.

Sin MCP, la CLI: `pnpm dlx shadcn@latest search @shadcnblocks -q <término>` / `view` /
`add` (imprime un aviso ANTES del JSON: córtalo antes de parsear). **No uses el MCP viejo
`Shadcn_UI`**: es el registro público y su `list_blocks` devuelve éxito con cero ficheros.
Un bloque que contesta «You are not authorized» está fuera del tramo licenciado: busca otro.

**Después del `add`, cinco comprobaciones**, cada una con su fallo medido:

- **El diff de `package.json`**: el registro radix-nova importa `from "cn"` y la CLI añade
  la dependencia `cn` de npm; se revierte y se importa `@/lib/utils`.
- **Colores**: el bloque llega con `neutral-*`, `zinc-*`, hexadecimales o alfas; se pasan a
  ROLES (§2). Un `bg-muted/50` sobre texto gris es un antipatrón (§8).
- **El registro de la superficie**: en el estudio, `StudioButton`/`.btn-*`; el `<Button>`
  de Meridian solo en marketing (§11). Acciones con la jerarquía de §6.
- **`components/ui/**` es vendorizado**: no se edita (la siguiente instalación lo pisa); se
  corrige en el sitio de la llamada.
- **React solo donde hay interacción.** Si el bloque es estático, se porta su IDIOMA a
  `.astro` sin isla (así nació `FeatureTabs.astro` desde `feature175`). En una app sin
  React se porta la gramática, no el componente (`button-group-interactive-3` → `.btn-row-on`
  en el panel). Radix nunca se compone desde un `.astro`; en el panel las islas se montan con
  `Isla.astro`, nunca con `client:*` (CSP).

Si el bloque es de VENTA y la pantalla de TRABAJO (bento, team, timeline), se compone con el
kit del estudio y se dice por qué en el PR.

## 11 · Lo aprendido de Meridian

La identidad de Aerset es la plantilla **Meridian** (licencia comprada, 2026-08-03):
sus tokens, sus tres familias y su estética, **portados** a Astro 7 — nunca su andamiaje.
Lo que costó aprender y no se vuelve a pagar:

- **Migrar tokens no basta: hay que migrar la COMPOSICIÓN.** El panel necesitó una segunda
  pasada con el mismo cromo que el estudio: antetítulo `// 00` + titular display por
  página, rejillas `gap-px bg-border` dentro de `rounded-lg border overflow-hidden` con
  celdas `bg-card`, avisos sobre `bg-destructive/5`.
- **El `<Button>` de Meridian es de marketing**: píldora de 44 px con un `<canvas>` WebGL
  por botón. En el estudio y en tablas jamás; en un `.astro` de marketing,
  `MeridianAction.astro` (sin isla).
- **Degradados gigantes ROTADOS: prohibidos** (Chromium deja de pintar lo que hay debajo).
  Solo radiales sin rotar.
- **`.text-chrome`**: una palabra por pantalla como mucho, nunca en el logo.
- **Secciones oscuras dentro de una página clara**: `class="dark bg-background"` +
  `data-section-dark`, nunca colores a mano.
- **Movimiento**: curvas de §4, paralaje de ratón ±4° en el héroe, nada animado en
  pantallas de trabajo, y `prefers-reduced-motion` siempre.
- **El héroe pinta un PÓSTER primero** y la escena pesada llega tras `load`, con puertas
  (ancho, memoria, WebGL2, sin reduced-motion ni Save-Data). Una intro que «se construye»
  sobre un póster ya construido se lee como la página yendo hacia atrás: arranca en reposo.
- **Sobre todo, la lección del dueño**: Meridian es minimalista y el producto se volvió
  «todo texto plano sin acciones». La marca se queda; las acciones DESTACAN (§6).

## 12 · Pencil (`.pen`): el espejo visual, nunca la fuente

`design/aerset.pen` (98 variables con todos los tokens en los dos temas, 32 componentes,
las hojas de fundamentos y cinco plantillas; exportaciones en `design/aerset-assets/`) es
donde se EXPLORA y se enseña una pantalla antes de programarla. **La fuente de verdad es el
código**: `global.css` → la cabecera de este fichero → las variables del `.pen`, en ese
sentido y en el mismo PR.

- **Por qué no puede ser la fuente**: un `.pen` va cifrado y solo se lee con el MCP de
  Pencil. Codex, un Claude sin ese MCP, el CI y cualquier `grep` no lo ven: una regla que
  solo viva en el `.pen` no existe para la mitad de los agentes, y un test no puede
  comprobarla.
- **Cuándo sí**: diseñar con el dueño una pantalla o un flujo nuevos, comparar opciones,
  componer plantillas (App Store, OG, correos). Aprobado el diseño, se construye con
  shadcnblocks (§10) y, si la composición se vuelve un componente reutilizable, entra al
  `.pen`.
- **Nunca**: un token o una medida que solo esté en el `.pen`; leerlo con `Read`/`grep`
  (está cifrado: solo por el MCP).

## 13 · Llevarlo a otra herramienta: el núcleo portable

Este sistema está escrito para poder sacarse de Aerset. Lo que viaja **tal cual**:

- La arquitectura de tokens: roles oklch con dos temas, `control`/`control-border` para
  las acciones (el único marco nacido con el 3:1), un solo color cálido reservado para lo
  que impide seguir, `warn`/`info`/`ok` escalonados, la rampa de gráficas.
- La tríada tipográfica (display, texto y mono para todo lo que se transcribe) y el
  registro meta en versal con su antetítulo `// 01 · Sección`.
- §6 entero salvo mapas y PDF: jerarquía de acciones, estados por forma, el gris de lo que
  el plan no incluye, móvil sencillo, legible antes de «bien», formularios sin validación
  nativa ni `confirm()`, anchos (ADR-058) con su barrido, imágenes optimizadas en el build.
- §8 (los antipatrones de maquetación y de color), §10 (el flujo de shadcnblocks) y §12.
- El patrón de la cabecera GENERADA: `scripts/gen_design_tokens.py` + su test.

Lo que es **de Aerset** y se reescribe para otro producto: la voz y la regla de oro de §1
(asesorar sin dar permiso es una obligación legal de ESTE dominio), la marca de §5, mapas,
3D y PDF de §6, y los componentes concretos de §7.

**Receta para la herramienta nueva**:

1. Copia `DESIGN.md`, `scripts/gen_design_tokens.py` y
   `packages/shared-domain/tests/test_design_tokens_table.py` (ajusta rutas).
2. Escribe su `global.css` con SUS colores pero los MISMOS nombres de rol, y regenera: la
   cabecera YAML y la tabla salen solas.
3. `components.json` con `radix-nova`, `cssVariables` y el registro `@shadcnblocks`
   (`Bearer ${SHADCNBLOCKS_API_KEY}`); el MCP `shadcn` es global y ya sirve.
4. Reescribe §1 y §5, borra lo marcado como de Aerset arriba y conserva el resto.
5. Duplica el `.pen`, cambia sus variables por las del `global.css` nuevo, y monta el
   barrido de anchos antes de la primera pantalla.
