// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Leer y pintar números como los escribe el público de este producto: con COMA.
 *
 * ## Por qué existe este fichero (issue #178)
 *
 * `Number("12,5")` es **`NaN`**, no `12,5`. El ayudante `num()` de `forms.ts`
 * hacía exactamente eso y contestaba `null` cuando no podía leer: o sea que
 * quien tecleaba `0,9` en el peso de su dron —que es como escribe decimales el
 * 100% de quien vuela en España— **veía desaparecer el dato al guardar, sin un
 * solo error y con el formulario diciendo que se había guardado**. Salió una vez
 * en el importe de una reparación (#113) y se arregló allí; el agujero seguía
 * abierto en nueve pantallas más.
 *
 * La regla del repositorio ya estaba escrita y esto es aplicarla en un sitio:
 * **«no lo pude leer» y «no lo rellenaste» no se escriben igual.** Un hueco es
 * `null`; algo ilegible es un error en voz alta con el nombre del campo delante.
 *
 * ## Por qué vive en `packages/` y no dentro de una aplicación
 *
 * Lo usan las DOS webs —el estudio y el panel de plataforma— y son dos
 * workspaces de pnpm distintos, cada uno con su `pnpm-workspace.yaml` y su
 * lock, sin ningún workspace raíz. Un paquete `workspace:` obligaría a
 * fusionarlos: dos `Dockerfile`, tres jobs de CI, el compose y los dos locks.
 *
 * **No hace falta, y lo que lo evita es la línea de abajo: este fichero no
 * importa NADA.** Sin imports no hay nada que resolver, así que basta con que
 * cada `tsconfig.json` lo alias por ruta (`@numbers`) y que cada `Dockerfile`
 * lo copie, exactamente igual que `packages/brand-fonts`. La propiedad que
 * existía para poder correr `node --test` sin empaquetador resultó ser también
 * la que lo hace compartible — **así que un `import` aquí no rompe una cosa,
 * rompe dos**, y `test_spanish_decimals.py` lo fija.
 *
 * ## El campo tiene que ser `text`, no `number` — y es parte del arreglo
 *
 * Un `<input type="number">` NO es la mitad inocente del problema:
 *
 * 1. **Con coma devuelve la cadena VACÍA.** Su algoritmo de saneamiento del
 *    valor solo admite un *floating-point number* de la especificación, que
 *    lleva punto. Al enviar el formulario no llega `"43,4623"` que este fichero
 *    pueda arreglar: llega `""`. O sea que el mejor parseador del mundo, puesto
 *    detrás de un `type="number"`, **no ve nunca la coma** y el dato se pierde
 *    igual.
 * 2. **`min`, `max` y `step` bloquean el formulario ENTERO.** Es la regla que
 *    `DESIGN.md` ya escribe tres veces (el DNI de tripulación, el importe de una
 *    reparación, la casilla del consentimiento): la validación nativa se niega a
 *    enviar nada cuando un campo no cumple, así que una altura de 600 m impedía
 *    guardar también el resto del rodaje.
 *
 * Por eso los campos numéricos del estudio son `type="text"` con `inputmode`
 * —`decimal` si admite decimales, `numeric` si no— y **el rango se comprueba
 * aquí**, que es donde se puede contar en español y nombrar el campo. Se pierde
 * la flechita de subir y bajar; se gana que el dato llegue.
 *
 * ## Qué se admite, decidido y no heredado de `Number()`
 *
 * - `12,5` → 12,5. La coma es el separador decimal.
 * - `12.5` → 12,5. El punto también, porque es lo que este mismo producto pinta
 *   en los marcadores de posición y lo que pega quien copia de una ficha técnica.
 * - `1.184,50` y `1,184.50` → 1184,5. Con los dos separadores presentes **manda
 *   el último**: el otro solo puede ser de millares. No hay ambigüedad posible.
 * - `1.184.500` y `1,184,500` → 1184500. Un separador repetido solo puede ser de
 *   millares, porque el decimal no puede aparecer dos veces.
 * - `1.184` → **1,184**, no 1184. Ésta es la única de verdad ambigua y se
 *   resuelve hacia el punto decimal para no cambiarle el significado a lo que
 *   hoy ya funciona (los valores que la propia pantalla repinta llevan punto).
 *   En un campo integer eso no se guarda mal en silencio: `integer: true` lo
 *   **rechaza en voz alta** diciendo que se escriba `1184`.
 * - Se ignoran los espacios (los de ancho fino y los duros incluidos), el `€`,
 *   el `%` y un `+` delante. Cualquier otra cosa es ilegible y se dice.
 *
 * ## Pintar es la otra mitad, y sin ella el arreglo dura hasta reeditar
 *
 * Un campo que acepta `0,9` y lo repinta `0.9` sigue estando roto, solo que
 * tarda más en notarse. `formatNumber` es lo que se pone en el `value` de esos
 * campos y en las cifras de pantalla.
 *
 * **A mano y NUNCA con `toLocaleString('es-ES')`**: un formato que decide una
 * biblioteca es un formato que cambia con la versión del runtime, y aquí hace
 * falta que no cambie — `formatDecimals` existe además para FIJAR los decimales
 * de una columna, que es lo que hace que se pueda leer.
 *
 * **Enmienda del 2026-08-20 (issue #226, decisión del dueño).** Esta regla
 * citaba «el Node del contenedor de la web no lleva ICU completo, así que ahí
 * devuelve basura sin dar ningún error». Esa premisa está MEDIDA y es falsa:
 * `node:26-alpine` trae ICU 78.3 en las dos arquitecturas, así que `Intl` sirve
 * para fechas **y** para números (dossier de i18n §2.1). La regla se queda con
 * el motivo de arriba, que es el bueno; **no se ha reescrito una línea de código
 * apoyándose en la medida**, y este fichero sigue sin importar nada, que es lo
 * que lo hace ejecutable con `node --test` y compartible por ruta entre las dos
 * webs.
 *
 * **Ojo con «terminar el barrido»: la carencia SÍ es cierta del lado PYTHON.**
 * `stripe_money.py`, `test_stripe_money.py` y `tenancy.py` hablan de la imagen
 * de la API, donde el dossier midió (§2.7) que no hay **ningún** locale
 * instalado. Esa premisa no se ha enmendado porque no está caducada.
 *
 * **Sin separador de millares, a propósito.** Un `1.184` dentro de un `<input>`
 * es justo la cadena ambigua del párrafo de arriba, escrita por nosotros. Para
 * una cifra de LECTURA que sí lo quiera está `miles()` en `lib/stats.ts`.
 *
 * ## Las coordenadas son la excepción, y está razonada
 *
 * `lat`/`lon` se LEEN con coma como todo lo demás —nunca se pierde nada— pero se
 * repintan con punto. No son una cantidad que se lea: son un código que se
 * transcribe, como una matrícula o un número de serie (por eso `DESIGN.md` las
 * pone en monoespaciada al lado de esos dos). Van copiadas a ENAIRE, a Google
 * Maps y al formulario del Ministerio, y ahí la coma no vale. Además el mapa de
 * `SpotPicker` escribe ese mismo campo desde JavaScript con punto: repintar con
 * coma dejaría el mismo campo de la misma pantalla con dos formas según se
 * hubiera tecleado o pinchado. **Eso no depende del idioma de nadie**, así que
 * el `locale` de abajo no las toca.
 *
 * ## El idioma entra por UN sitio y solo por uno (issue #226)
 *
 * El dossier de i18n midió este módulo contra tres idiomas antes de tocarlo, y
 * el resultado es la razón de que el arreglo sea un parámetro y no una
 * reescritura: **`readNumber` acierta 8 de 10 para es-ES, de-DE y en-GB por
 * igual**, porque su regla —«con los dos separadores manda el último; uno
 * repetido solo puede ser de millares»— es agnóstica de idioma. El alemán
 * escribe `1.234,56` igual que el español y el inglés `1,234.56`, y las dos
 * formas ya se leían bien.
 *
 * Falla exactamente **dos** casos, uno por idioma, y los dos por un factor de
 * 1.000: el separador ÚNICO que agrupa tres cifras. `1.184` en alemán son mil
 * ciento ochenta y cuatro y aquí se leían 1,184; `1,184` en inglés, lo mismo.
 * Ésa es la cadena que la sección de arriba llama «la única de verdad ambigua»,
 * y es el ÚNICO punto donde el `locale` participa. Todo lo demás sale byte a
 * byte igual que antes en todos los idiomas, y hay un test que lo exige.
 *
 * **El castellano es la excepción escrita y no se mueve.** Por convención, en
 * castellano `1.184` también son mil ciento ochenta y cuatro; aquí se sigue
 * leyendo 1,184 porque es lo que este producto ya hacía y cambiarlo movería en
 * silencio el significado de un dato guardado — la misma regla que decidió no
 * tocar las URL al meter el prefijo de idioma. El caso peligroso ya falla en voz
 * alta por otro lado: `integer: true` lo rechaza diciendo que se escriba `1184`.
 *
 * **Un idioma que no esté en `CONVENTIONS` no compila.** No hay defecto que
 * caiga a otra cosa: es la propiedad del `Record<Locale, Messages>` del catálogo
 * de mensajes traída aquí, y por el mismo motivo — una convención adivinada
 * pierde un dato sin dar ningún error. Añadir uno es comprobar su convención
 * contra CLDR, y eso lo hace una persona.
 *
 * ## Y las CUATRO frases de `UnreadableNumber` también son de idioma (issue #226)
 *
 * Este módulo compone mensajes: «No hemos podido leer «Peso (g)»…». Tres
 * capítulos de i18n cerraron diciendo que eso «no lo arregla un parámetro de
 * convención: es copia, y su sitio es el catálogo de mensajes, que del lado del
 * navegador todavía no existe». **Su sitio resultó ser este fichero**, y el
 * motivo es la primera línea de la cabecera: aquí no se importa NADA. Un
 * catálogo aparte lo importaría —o le pasaría las frases desde fuera, que es
 * poner la copia en las diez pantallas otra vez— y con eso se pierden de golpe
 * las dos propiedades que hacen que esto funcione: `node --test` sin empaquetador
 * y compartirlo por ruta entre las dos webs. Así que la tabla va AL LADO de la
 * de convenciones, que es además donde alguien la va a buscar.
 *
 * **Son DOS vocabularios y no uno, y eso es la decisión.** Una convención
 * numérica es un hecho mecánico que se comprueba contra CLDR; una frase es copia
 * que alguien tiene que escribir. Así que `CONVENTIONS` sigue teniendo ocho
 * idiomas y `WORDING` tiene los DOS que este producto sirve, con `SPEAKS`
 * cruzando los dos vocabularios: un idioma cuya convención se sabe leer pero
 * cuyas palabras nadie ha escrito se contesta en castellano, a propósito y no
 * por omisión. Es la misma dirección de siempre —un mensaje en el idioma
 * equivocado se recupera, media frase en cada uno no— y hoy no le pasa a nadie:
 * una sesión solo puede ser `es` o `en`, así que los otros seis no son
 * alcanzables. `SPEAKS` es un `Record` cerrado justo para que añadir una novena
 * convención OBLIGUE a contestar en qué idioma se le habla.
 *
 * **El ejemplo de la frase sale de `formatNumber` y no está escrito a mano.**
 * «por ejemplo 12,5» es una convención, no una palabra: escrito literal, la
 * frase inglesa le enseñaría una coma decimal a quien acaba de equivocarse por
 * un separador. Derivarlo es lo único que no puede contradecir a la convención
 * que se está aplicando dos líneas más arriba. El castellano sale byte a byte
 * igual, y hay una prueba que lo exige.
 */

/**
 * Los idiomas cuya convención numérica está escrita aquí.
 *
 * No es «los idiomas de la UE»: es la lista de los que alguien ha comprobado.
 * `es`, `de` y `en` son los tres que midió el dossier; los otros cinco
 * comparten convención con el alemán (coma decimal) y entran porque son los que
 * el análisis europeo pone sobre la mesa. Un código que falte es un error de
 * compilación en quien lo pasa, nunca una lectura silenciosa en otra convención.
 */
export type NumberLocale = 'es' | 'de' | 'fr' | 'it' | 'nl' | 'pl' | 'pt' | 'en';

interface Convention {
  /** El carácter que separa la parte decimal en este idioma. */
  decimal: ',' | '.';
  /**
   * Qué es un separador ÚNICO que agrupa tres cifras (`1.184`) cuando NO es el
   * decimal de este idioma.
   *
   * `true` solo en castellano, y es la excepción del párrafo de la cabecera: lo
   * que hoy ya funciona no cambia de significado.
   */
  singleIsDecimal: boolean;
}

const CONVENTIONS: Record<NumberLocale, Convention> = {
  es: { decimal: ',', singleIsDecimal: true },
  de: { decimal: ',', singleIsDecimal: false },
  fr: { decimal: ',', singleIsDecimal: false },
  it: { decimal: ',', singleIsDecimal: false },
  nl: { decimal: ',', singleIsDecimal: false },
  pl: { decimal: ',', singleIsDecimal: false },
  pt: { decimal: ',', singleIsDecimal: false },
  en: { decimal: '.', singleIsDecimal: false },
};

/** El idioma en el que está escrito el producto. Todo lo demás lo hereda. */
export const DEFAULT_LOCALE: NumberLocale = 'es';

/**
 * La convención de una cadena que viene de FUERA del sistema de tipos.
 *
 * La unión de arriba es cerrada a propósito, así que dentro de TypeScript no
 * hace falta comprobar nada: quien pasa un idioma que no está no compila. Pero
 * hay un sitio donde el idioma deja de ser un tipo y vuelve a ser texto — el
 * `data-` que la página le deja escrito a un `<script>` del navegador, que es
 * como este repositorio pasa un valor del servidor a un script sin `define:vars`
 * (la regla de la CSP en `CLAUDE.md`). Ahí `dataset.locale` es `string |
 * undefined` y hay que volver a entrar en la unión.
 *
 * **Falla al castellano y nunca levanta**, que es la dirección segura: lo peor
 * que puede pasar es que un campo se pinte como se pintaba antes de que este
 * parámetro existiera. Y se mira con `Object.hasOwn` y no con `in`, porque `in`
 * recorre el prototipo y `'toString'` habría entrado como si fuera un idioma.
 */
export function numberLocale(raw: string | null | undefined): NumberLocale {
  return raw != null && Object.hasOwn(CONVENTIONS, raw) ? (raw as NumberLocale) : DEFAULT_LOCALE;
}

/**
 * Los idiomas en los que este módulo tiene PALABRAS, que son menos que aquéllos
 * en los que sabe leer un número.
 *
 * Los dos que este producto sirve (`lib/i18n::LOCALES`, `language.LOCALES`). No
 * se puede derivar de `NumberLocale` y no debe: ahí caben ocho porque una
 * convención se comprueba contra una tabla, y aquí caben dos porque una frase la
 * escribe alguien. Confundirlos es cómo se publica media traducción.
 */
export type NumberWording = 'es' | 'en';

/** Las cuatro cosas que `readNumber` puede tener que decir. */
interface Wording {
  /** No hay forma de leer lo que se escribió. `example` sale de `formatNumber`. */
  unreadable(label: string, text: string, example: string): string;
  /** La columna es entera y se leyó un decimal. Nunca se redondea en silencio. */
  notAnInteger(label: string, value: string): string;
  /** Fuera de rango con los dos extremos escritos. */
  between(label: string, min: string, max: string): string;
  /** Fuera de rango por abajo, sin techo declarado. */
  tooSmall(label: string, min: string): string;
  /** Fuera de rango por arriba, sin suelo declarado. */
  tooBig(label: string, max: string): string;
}

/**
 * Las frases, por idioma. **Ni una sola es nueva en castellano**: están cortadas
 * carácter a carácter de los `throw` que las llevaban dentro, y `numbers.test.ts`
 * las fija contra una transcripción hecha antes de moverlas.
 *
 * Son funciones y no plantillas con huecos a propósito: no hay `format()` aquí
 * —este fichero no importa nada— y una función le da al compilador lo que en
 * Python da el `str.format` cruzado por un test: un idioma que se deja un dato
 * fuera no compila, en vez de leerse perfectamente sin el número por el que la
 * frase existe.
 */
const WORDING: Record<NumberWording, Wording> = {
  es: {
    unreadable: (label, text, example) =>
      `No hemos podido leer «${label}»: «${text}». Escríbelo en números, por ejemplo ${example}.`,
    notAnInteger: (label, value) =>
      `«${label}» va en números enteros y hemos leído ${value}. ` +
      'Si querías separar los millares, escríbelo sin puntos.',
    between: (label, min, max) => `«${label}» tiene que estar entre ${min} y ${max}.`,
    tooSmall: (label, min) => `«${label}» no puede ser menor que ${min}.`,
    tooBig: (label, max) => `«${label}» no puede ser mayor que ${max}.`,
  },
  en: {
    unreadable: (label, text, example) =>
      `We could not read «${label}»: «${text}». Write it in figures, for example ${example}.`,
    // «sin puntos» no se traduce literal: el separador que sobra depende de la
    // convención, y nombrar el carácter equivocado es peor que no nombrarlo.
    notAnInteger: (label, value) =>
      `«${label}» takes whole numbers and we read ${value}. ` +
      'If you meant to group thousands, write it with no separators.',
    between: (label, min, max) => `«${label}» has to be between ${min} and ${max}.`,
    tooSmall: (label, min) => `«${label}» cannot be lower than ${min}.`,
    tooBig: (label, max) => `«${label}» cannot be higher than ${max}.`,
  },
};

/**
 * En qué idioma se le habla a cada convención.
 *
 * `Record<NumberLocale, …>` cerrado a propósito: añadir una novena convención
 * obliga a contestar esta pregunta en el mismo commit, en vez de que la frase
 * caiga en castellano sin que nadie lo haya decidido. Los seis que contestan
 * `es` sin ser castellano son la ausencia escrita de la cabecera — se sabe leer
 * su número y nadie ha escrito sus palabras — y hoy no los alcanza ninguna
 * sesión, porque una sesión solo puede ser `es` o `en`.
 */
const SPEAKS: Record<NumberLocale, NumberWording> = {
  es: 'es',
  de: 'es',
  fr: 'es',
  it: 'es',
  nl: 'es',
  pl: 'es',
  pt: 'es',
  en: 'en',
};

/** Un número que no se ha podido leer. Nunca se convierte en `null` callado. */
export class UnreadableNumber extends Error {}

export interface NumberSpec {
  /** Cómo se llama el campo EN PANTALLA. Es lo que va en el mensaje de error. */
  label: string;
  /** `true` cuando la columna es entera: un decimal se rechaza, no se redondea. */
  integer?: boolean;
  min?: number;
  max?: number;
  /**
   * En qué convención numérica está escribiendo quien rellena el campo.
   *
   * Solo decide el caso ambiguo de la cabecera; omitirlo es castellano, que es
   * exactamente lo que hacía este módulo antes de existir el parámetro.
   */
  locale?: NumberLocale;
}

/** Lo que se descarta antes de mirar el número: espacios de cualquier ancho,
 *  el símbolo de la moneda, el del porcentaje y un `+` de cortesía. */
const NOISE = /[\s   €%+]/g;

/** Lo único que se acepta ya normalizado. Un punto, y decimales detrás. */
const CANONICAL = /^-?\d+(?:\.\d+)?$/;

/**
 * Quita los separadores de millares COMPROBANDO que agrupan de tres en tres.
 *
 * Es lo que distingue `1.184.500` de `12,5,5`. Sin esta comprobación, borrar el
 * separador repetido convierte una cadena sin sentido en el número 1255 — o sea
 * el mismo fallo de la issue con otra cara: un dato inventado en vez de un dato
 * perdido. `null` es «esto no es una agrupación de millares».
 */
function stripGroupers(text: string, separator: string): string | null {
  const sign = text.startsWith('-') ? '-' : '';
  const body = sign ? text.slice(1) : text;
  const groups = body.split(separator);
  if (groups.length === 1) return text;
  if (!/^\d{1,3}$/.test(groups[0] ?? '')) return null;
  if (!groups.slice(1).every((g) => /^\d{3}$/.test(g))) return null;
  return sign + groups.join('');
}

/**
 * Deja una cadena escrita por una persona en la forma que entiende `Number()`.
 *
 * Aislada del resto para poder razonarla sola: aquí se decide cuál de los dos
 * separadores era el decimal. `null` es «no hay forma de leer esto».
 *
 * **El `locale` entra en UNA rama y solo en una** — la del separador único —,
 * que es lo que permite afirmar que ningún otro caso cambia de respuesta al
 * traducir el producto. Las dos de arriba son aritmética de la cadena, no
 * convención de nadie.
 */
function normalise(raw: string, rule: Convention): string | null {
  const clean = raw.replace(NOISE, '');
  const commas = (clean.match(/,/g) ?? []).length;
  const dots = (clean.match(/\./g) ?? []).length;

  // Los dos presentes: manda el último, el otro solo puede ser de millares.
  // No hay nada que preguntarle al idioma; la propia cadena lo dice.
  if (commas > 0 && dots > 0) {
    const decimal = clean.lastIndexOf(',') > clean.lastIndexOf('.') ? ',' : '.';
    const grouper = decimal === ',' ? '.' : ',';
    if ((decimal === ',' ? commas : dots) > 1) return null;
    const [wholePart, fractionPart] = clean.split(decimal);
    const withoutGroupers = stripGroupers(wholePart ?? '', grouper);
    return withoutGroupers === null ? null : `${withoutGroupers}.${fractionPart}`;
  }
  // Repetido: solo puede ser de millares, porque el decimal no sale dos veces.
  if (commas > 1) return stripGroupers(clean, ',');
  if (dots > 1) return stripGroupers(clean, '.');

  // Un separador ÚNICO: la única cadena de verdad ambigua, y la única que
  // depende del idioma.
  const single = commas === 1 ? ',' : dots === 1 ? '.' : null;
  if (single !== null && single !== rule.decimal && !rule.singleIsDecimal) {
    // Es el separador de MILLARES de este idioma. Solo se le cree si de verdad
    // agrupa de tres en tres: así un alemán que pegue `12.5` de una ficha
    // técnica sigue leyendo 12,5 en vez de un error — la misma tolerancia que
    // este módulo ya tenía, no una excepción nueva.
    const grouped = stripGroupers(clean, single);
    if (grouped !== null) return grouped;
  }
  // Una coma sola es el separador decimal. Un punto solo ya lo está.
  return clean.replace(',', '.');
}

/**
 * Lee un número escrito por una persona. `null` es «no lo rellenó»; lo ilegible
 * levanta `UnreadableNumber` con una frase que se le puede enseñar a alguien.
 */
export function readNumber(raw: string, spec: NumberSpec): number | null {
  const text = raw.trim();
  if (!text) return null;

  const locale = spec.locale ?? DEFAULT_LOCALE;
  // La CONVENCIÓN y las PALABRAS salen del mismo `locale` y son dos preguntas
  // distintas: cómo se escribe un número aquí, y en qué idioma se le habla a
  // quien lo escribió. Ver `SPEAKS`.
  const says = WORDING[SPEAKS[locale]];
  const normalised = normalise(text, CONVENTIONS[locale]);
  const value =
    normalised !== null && CANONICAL.test(normalised) ? Number(normalised) : Number.NaN;
  if (!Number.isFinite(value)) {
    // El ejemplo es DERIVADO: en inglés, «12.5». Escrito a mano, la frase que
    // corrige un separador enseñaría el separador de otro idioma.
    throw new UnreadableNumber(says.unreadable(spec.label, text, formatNumber(12.5, locale)));
  }

  if (spec.integer && !Number.isInteger(value)) {
    throw new UnreadableNumber(says.notAnInteger(spec.label, formatNumber(value, locale)));
  }

  const { min, max } = spec;
  if (min !== undefined && value < min) {
    throw new UnreadableNumber(
      max !== undefined
        ? says.between(spec.label, formatNumber(min, locale), formatNumber(max, locale))
        : says.tooSmall(spec.label, formatNumber(min, locale)),
    );
  }
  if (max !== undefined && value > max) {
    throw new UnreadableNumber(
      min !== undefined
        ? says.between(spec.label, formatNumber(min, locale), formatNumber(max, locale))
        : says.tooBig(spec.label, formatNumber(max, locale)),
    );
  }
  return value;
}

/**
 * `0.9` → `'0,9'`. Lo que se pone en el `value` de un campo y en las cifras.
 *
 * Acepta también la CADENA, y desde el repaso #166 eso es un cinturón y no un
 * requisito: un `Decimal` de la API llegaba serializado así (`max_wind_ms`) —el
 * contrato de `api.ts` decía `number` y el JSON mandaba `"8.0"`— y ahora la API
 * lo serializa como número (`viento_como_numero`). Se conserva porque lo que
 * pintaba bien tiene que seguir pintando bien, pero **la tolerancia de aquí no
 * es lo que arregla ese fallo**: su hermana `formatDecimals` no la tiene, y por
 * eso las 29 fichas con dato salían con un guion. Y `''` para lo que no consta:
 * un campo vacío es «no lo sé», que en este producto nunca es lo mismo que un
 * cero.
 *
 * **Pintar SÍ es de idioma de punta a punta, al revés que leer** (issue #226):
 * aquí no hay nada ambiguo que resolver, hay una convención que aplicar. Sin
 * `locale` sale castellano, que es lo que salía antes de existir el parámetro.
 * Sigue sin separador de millares en todos los idiomas, y por el motivo de la
 * cabecera: un `1.184` dentro de un `<input>` es la cadena ambigua escrita por
 * nosotros, y ahora además significaría cosas distintas según quién la lea.
 */
export function formatNumber(
  value: number | string | null | undefined,
  locale: NumberLocale = DEFAULT_LOCALE,
): string {
  if (value === null || value === undefined || value === '') return '';
  const n = typeof value === 'string' ? Number(value) : value;
  if (!Number.isFinite(n)) return '';
  return String(n).replace('.', CONVENTIONS[locale].decimal);
}

/**
 * `5.4` → `'5,4'` con los decimales FIJOS, y `'—'` cuando no hay dato.
 *
 * Es lo que quieren las tablas: una columna donde `5` sale «5» y `5,4` sale
 * «5,4» se lee mal, porque la coma deja de estar en el mismo sitio en cada fila.
 * `formatNumber` es para el `value` de un campo —ahí un `5,0` sobra— y esto para
 * lo que se lee.
 *
 * El hueco se pinta con la raya y no con un cero: en este producto «no lo sé» no
 * es «cero», y en un parte meteorológico esa diferencia decide un vuelo.
 */
export function formatDecimals(
  value: number | null | undefined,
  decimals = 1,
  absent = '—',
  locale: NumberLocale = DEFAULT_LOCALE,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return absent;
  return value.toFixed(decimals).replace('.', CONVENTIONS[locale].decimal);
}
