# Las tipografías de LOWLEVEL, en el repositorio

Las tres familias del sistema Meridian, subconjunto **`latin`**, servidas desde
aquí y **no descargadas de Google en cada build**.

| familia | variable | pesos |
|---|---|---|
| Space Grotesk | `--font-display` | 400 · 500 · 600 · 700 |
| DM Sans | `--font-sans` | 400 · 500 · 600 · 700 |
| JetBrains Mono | `--font-mono` | 400 · 500 · 600 |

**Tres ficheros, 108 kB**: uno por familia, no uno por peso. Y **cinco `.ttf`
más para el teléfono**, que es otra historia y está abajo.

Google sirve la fuente **variable** —la misma URL para 400, 500, 600 y 700—, así
que la negrita sale del eje `wght` y es real, no sintetizada. Se comprobó: los
cuatro ficheros que se bajaban por peso eran idénticos byte a byte.

## Por qué están aquí y no se piden a `fonts.gstatic.com`

**El 2026-08-11 esa descarga tumbó CINCO builds** en despliegues distintos, con
`[CannotFetchFontFile]`, y dos de ellos seguidos. No era nuestro código: el build
dependía de que un servicio de terceros contestara **justo cuando quieres
publicar**.

Y el coste peor no era la espera. Un build que falla al azar **enseña a
reintentar sin mirar**, y así es como se cuela un fallo de verdad disfrazado de
fallo transitorio.

Es el mismo razonamiento que ya llevó a extraer el wordmark del logotipo a
contornos en vez de pedir la tipografía: si algo tiene que estar, está.

De paso el navegador de cada visitante deja de pedirle nada a Google, que tiene
su lado de privacidad.

## El subconjunto es `latin`, y basta

Cubre el castellano entero: acentos, `ñ`, `¡`, `¿`. `latin-ext` añade lenguas de
Europa central que este producto no usa, y son 11 ficheros más.

## Los cinco `.ttf`: por qué hay DOS formatos, y por qué son estáticos

`expo-font` carga `.ttf` y `.otf` en un teléfono y **no carga `woff2`**, que es
el formato de la web. Así que `apps/mobile` no podía usar las familias de la
marca y hasta la oleada 68 pedía la del sistema — dicho por escrito en
`docs/MOBILE.md` como el único punto abierto de su tema.

Los cinco se DERIVAN de los tres `woff2` de arriba con fontTools, así que no
hay una segunda fuente que mantener: se convierten y se instancian, no se
descargan otra vez.

| fichero | de | peso | quién lo usa |
|---|---|---|---|
| `space-grotesk-600-normal.ttf` | `space-grotesk-variable.woff2` | 600 | `--font-display` |
| `dm-sans-400-normal.ttf` | `dm-sans-variable.woff2` | 400 | `--font-sans` |
| `jetbrains-mono-400-normal.ttf` | `jetbrains-mono-variable.woff2` | 400 | `--font-mono` y el registro `.text-meta` |
| `jetbrains-mono-600-normal.ttf` | ídem | 600 | la pestaña ACTIVA, que se marca por tinta y peso y nunca por color |
| `dm-sans-600-normal.ttf` | `dm-sans-variable.woff2` | 600 | un `**bold**` dentro del texto corrido |

**Son estáticos y no variables, y eso está MEDIDO (2026-09-10, simulador de
iPhone 16 Pro, React Native 0.86 / iOS).** Primero se hizo lo barato: convertir
los tres variables a `.ttf` (`f.flavor = None`) y registrarlos como una familia
cada uno. Se pintó la misma cadena a 400, 600 y 700 en las tres familias y
**las tres líneas salieron idénticas píxel a píxel**: en iOS una familia
registrada así rinde UN peso, el del fichero, y `fontWeight` no hace nada — sin
error y sin aviso. Y el peso por defecto no es neutral: el subconjunto `latin`
de **Space Grotesk arranca en Light 300** (su tabla de nombres dice literalmente
«Space Grotesk Light»), así que la display de la marca habría salido tres
escalones por debajo del 600 que pide `global.css`. Por eso **un peso es una
FAMILIA** en el teléfono, y por eso hay cuatro ficheros y no tres.

### El quinto corte, y por qué la regla del cuarto se revisó (2026-09-10, #263)

Este README decía que **no** había corte negrita de DM Sans a propósito: «en este
sistema el énfasis dentro del texto corrido lo lleva la display o la tinta, nunca
un segundo peso de la familia de texto», y que un quinto corte era una decisión
sobre los activos de la marca. La decisión se tomó, aquí, y lo que la tomó fue un
sitio donde ya se estaba pagando.

`apps/mobile/app/(app)/studio/normativa.tsx` pinta el `description_md` de un
artículo con sus tramos en `**negrita**` como NODOS, y sin familia de texto
enfatizada los pinta moviendo la TINTA de gris a `--foreground`. Eso funciona
mientras el párrafo que los rodea es gris y **desaparece en cuanto un tramo en
negrita cae en un párrafo que ya es `--foreground`**: una norma perdiendo su
énfasis sin que falle nada en ninguna parte.

Y la regla vieja no describía la marca, describía solo al teléfono: `global.css`
le pide a `fonts.gstatic.com` DM Sans 400·500·600·700 y un `<strong>` sale a 600
en las 33 pantallas de la web desde el primer día. Así que el corte no añade nada
a la identidad — la pone al día en el único sitio donde faltaba. Lo que sigue sin
existir a propósito es una cursiva: Space Grotesk no la trae y `global.css`
endereza la que el navegador sintetizaría.

### Cómo se regeneran

Sin automatismo, igual que los `woff2`. Los dos comandos, desde la raíz del
repositorio:

```bash
# 1 · convertir (lo que NO se usa hoy, escrito porque es el primer paso y el
#     que demuestra por qué no basta)
uv run --with fonttools --with brotli python -c "from fontTools.ttLib import TTFont; f=TTFont('packages/brand-fonts/dm-sans-variable.woff2'); f.flavor=None; f.save('/tmp/dm-sans-variable.ttf')"

# 2 · instanciar el corte que se sirve
uv run --with fonttools --with brotli python - <<'EOF'
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

f = TTFont('packages/brand-fonts/space-grotesk-variable.woff2')  # o dm-sans-variable.woff2
# `updateFontNames=False`: los STAT de estos subconjuntos NO declaran un valor
# de eje en 600 (Space Grotesk nombra 300/400/500/700 y JetBrains Mono
# 400/500/700/800), así que fontTools se niega a derivar un nombre que no puede
# leer. El corte interpola perfectamente — el eje es continuo — y los nombres se
# escriben a mano justo después.
static = instancer.instantiateVariableFont(f, {'wght': 600}, updateFontNames=False, inplace=True)
for nid, value in ((1, 'Space Grotesk SemiBold'), (2, 'Regular'), (4, 'Space Grotesk SemiBold'), (6, 'SpaceGrotesk-SemiBold')):
    static['name'].setName(value, nid, 3, 1, 0x409)
    static['name'].setName(value, nid, 1, 0, 0)
static['OS/2'].usWeightClass = 600
static.flavor = None
static.save('packages/brand-fonts/space-grotesk-600-normal.ttf')
EOF
```

El de DM Sans es el MISMO comando con otros tres nombres —`DM Sans SemiBold`,
`DM Sans SemiBold`, `DMSans-SemiBold`— y la misma nota sobre `updateFontNames`:
el subconjunto `latin` de DM Sans declara un solo eje (`wght`, de 100 a 1000, por
defecto 400) y su STAT tampoco nombra el 600. Comprobado sobre el fichero
resultante: `fvar` fuera, `usWeightClass` 600 y los cuatro nombres escritos.

Quien añada un corte lo declara además en `apps/mobile/src/theme/fonts.ts` (el
mapa que registra `expo-font`) y en `TYPE`/`FONT` de
`apps/mobile/src/theme/tokens.ts`; `apps/mobile/src/ui/ui.test.tsx` cruza los
dos y cae si una familia se queda sin fichero.

## Licencia

Las tres son **SIL Open Font License 1.1**, que permite alojarlas y
redistribuirlas, y **eso alcanza a los cuatro `.ttf` derivados**: la OFL permite
modificar y redistribuir la obra —convertir de formato e instanciar un eje son
modificaciones— siempre que se distribuyan bajo la misma licencia y no se
vendan por separado. Los cuatro viven aquí, junto a `OFL.txt`, que es lo que la
licencia pide. **Y el nombre reservado, LEÍDO de las fuentes y no del
`OFL.txt` de aquí, que es la plantilla con sus huecos sin rellenar**: la OFL
prohíbe distribuir una modificación bajo el Reserved Font Name del original, y
la cláusula se declara detrás del copyright, en el nombre 0 de la tabla de
nombres. Medido el 2026-09-10 sobre los tres `woff2`: «Copyright 2020 The Space
Grotesk Project Authors (…)», «… The DM Sans Project Authors (…)» y «… The
JetBrains Mono Project Authors (…)», **ninguno con `with Reserved Font Name`**.
Así que conservar «Space Grotesk SemiBold» en el `.ttf` instanciado es correcto
y además es lo honesto — el fichero ES esa tipografía en ese peso. Ver
`OFL.txt`.

## Cómo se actualizan

No hay automatismo, a propósito: una tipografía no cambia sola. Si hiciera falta
otro peso, se baja de `fonts.googleapis.com/css2` con el subconjunto `latin`, se
guarda con el mismo patrón `familia-peso-estilo.woff2` y se declara en los DOS
`astro.config.ts` (web y back office).
