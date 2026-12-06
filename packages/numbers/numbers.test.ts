// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Lo que `numbers.ts` promete, comprobado ejecutándolo (issue #178).
 *
 * Corre con el ejecutor de pruebas que trae Node —`node --test`— y sin ninguna
 * dependencia nueva: Node quita los tipos de un `.ts` por su cuenta desde la
 * 22.18, y meter un vitest en esta aplicación para once aserciones sería pagar
 * un árbol de dependencias integer por ellas.
 *
 * **Por eso `numbers.ts` no importa nada.** Es la condición para poder cargarlo
 * aquí sin un empaquetador que resuelva el alias `@/`, y de paso es lo que
 * mantiene el parseo en un fichero que se puede razonar solo.
 *
 * El barrido que impide que vuelva a aparecer un parseo crudo en una pantalla
 * está en `packages/shared-domain/tests/test_spanish_decimals.py`: eso mira el
 * árbol integer, esto mira que la función haga lo que dice.
 */

import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  DEFAULT_LOCALE,
  formatDecimals,
  formatNumber,
  numberLocale,
  readNumber,
  UnreadableNumber,
} from './numbers.ts';

const WEIGHT = { label: 'Peso (g)', integer: true, min: 0 };
const VIENTO = { label: 'Viento máx. (m/s)', min: 0, max: 40 };

test('la coma es un decimal, que es el fallo integer de la issue', () => {
  assert.equal(readNumber('12,5', VIENTO), 12.5);
  assert.equal(readNumber('0,9', VIENTO), 0.9);
  // Lo que hacía el ayudante viejo, escrito para que se vea la diferencia.
  assert.ok(Number.isNaN(Number('12,5')));
});

test('el punto se sigue leyendo: no se rompe lo que ya funcionaba', () => {
  assert.equal(readNumber('12.5', VIENTO), 12.5);
  assert.equal(readNumber('43.4623', { label: 'Latitud' }), 43.4623);
  assert.equal(readNumber('-3.8099', { label: 'Longitud' }), -3.8099);
});

test('con los dos separadores manda el último', () => {
  assert.equal(readNumber('1.184,50', { label: 'Coste' }), 1184.5);
  assert.equal(readNumber('1,184.50', { label: 'Coste' }), 1184.5);
});

test('un separador repetido solo puede ser de millares', () => {
  assert.equal(readNumber('1.184.500', { label: 'Coste' }), 1184500);
  assert.equal(readNumber('1,184,500', { label: 'Coste' }), 1184500);
});

test('el ruido de teclear un importe no cuenta', () => {
  assert.equal(readNumber(' 12,50 € ', { label: 'Coste' }), 12.5);
  assert.equal(readNumber('+20 %', { label: 'Comisión' }), 20);
  // Espacio duro y espacio fino, que es lo que pega quien copia de una web.
  assert.equal(readNumber('1 184,5', { label: 'Coste' }), 1184.5);
});

test('vacío es «no lo rellenaste», y eso sí es null', () => {
  assert.equal(readNumber('', WEIGHT), null);
  assert.equal(readNumber('   ', WEIGHT), null);
});

test('lo ilegible se dice en voz alta y NUNCA se va a null', () => {
  assert.throws(() => readNumber('abc', WEIGHT), UnreadableNumber);
  assert.throws(() => readNumber('12,5,5', WEIGHT), UnreadableNumber);
  assert.throws(() => readNumber('1e5', WEIGHT), UnreadableNumber);
  assert.throws(() => readNumber('-', WEIGHT), UnreadableNumber);
  assert.throws(() => readNumber('12 kg', WEIGHT), UnreadableNumber);
});

test('el mensaje nombra el campo y lo que se tecleó', () => {
  assert.throws(
    () => readNumber('abc', WEIGHT),
    (e: Error) => e.message.includes('Peso (g)') && e.message.includes('abc'),
  );
});

test('un campo integer rechaza el decimal en vez de redondearlo', () => {
  assert.equal(readNumber('1184', WEIGHT), 1184);
  // `1.184` es la única cadena de verdad ambigua: se lee como 1,184 y por eso
  // un campo integer la para. Antes de esto se guardaba 1,184 g sin decir nada.
  assert.throws(() => readNumber('1.184', WEIGHT), UnreadableNumber);
  // Pero con la coma delante ya no hay duda y entra como 1184.
  assert.equal(readNumber('1.184,00', WEIGHT), 1184);
});

test('el rango se comprueba aquí, que es donde se puede explicar', () => {
  assert.equal(readNumber('40', VIENTO), 40);
  assert.throws(() => readNumber('41', VIENTO), UnreadableNumber);
  assert.throws(() => readNumber('-1', VIENTO), UnreadableNumber);
  assert.throws(
    () => readNumber('600', { label: 'Altura máx. (m)', integer: true, min: 0, max: 500 }),
    (e: Error) => e.message.includes('entre 0 y 500'),
  );
});

test('pintar es la vuelta del viaje', () => {
  assert.equal(formatNumber(0.9), '0,9');
  assert.equal(formatNumber(1184.5), '1184,5');
  assert.equal(formatNumber(12), '12');
  assert.equal(formatNumber(-3.8099), '-3,8099');
  // Un `Decimal` de la API llega como cadena.
  assert.equal(formatNumber('12.5'), '12,5');
});

test('lo que no consta se pinta vacío, nunca cero', () => {
  assert.equal(formatNumber(null), '');
  assert.equal(formatNumber(undefined), '');
  assert.equal(formatNumber(''), '');
  assert.equal(formatNumber(Number.NaN), '');
  assert.equal(formatNumber(0), '0');
});

test('en una tabla los decimales van fijos y el hueco es una raya', () => {
  assert.equal(formatDecimals(5.4), '5,4');
  assert.equal(formatDecimals(5), '5,0');
  assert.equal(formatDecimals(1.234, 2), '1,23');
  // «No lo sé» no es cero, y en un parte meteorológico eso decide un vuelo.
  assert.equal(formatDecimals(null), '—');
  assert.equal(formatDecimals(undefined), '—');
  assert.equal(formatDecimals(Number.NaN), '—');
  assert.equal(formatDecimals(0), '0,0');
});

test('ida y vuelta: lo pintado se vuelve a leer igual', () => {
  for (const n of [0.9, 12.5, 1184.5, -3.8099, 0, 40]) {
    assert.equal(readNumber(formatNumber(n), { label: 'x' }), n);
  }
});

// ---------------------------------------------------------------------------
// El idioma (issue #226). El banco es el que MIDIÓ el dossier de i18n, con sus
// diez entradas y sus tres idiomas, para que lo medido allí se pueda volver a
// comprobar aquí en vez de tener que releer una tabla en un documento.
// ---------------------------------------------------------------------------

/** Las diez entradas del dossier y lo que cada idioma tiene que leer.
 *  `null` es «esa forma no se escribe en ese idioma», así que no se comprueba. */
const BENCH: Array<{ written: string; es: number | null; de: number | null; en: number | null }> = [
  { written: '12,5', es: 12.5, de: 12.5, en: 12.5 },
  { written: '12.5', es: 12.5, de: 12.5, en: 12.5 },
  { written: '1.184,50', es: 1184.5, de: 1184.5, en: null },
  { written: '1,184.50', es: 1184.5, de: null, en: 1184.5 },
  // Los DOS fallos que midió el dossier, y los únicos casos que mueve el locale.
  { written: '1.184', es: 1.184, de: 1184, en: 1.184 },
  { written: '1,184', es: 1.184, de: 1.184, en: 1184 },
  { written: '1.184.500', es: 1184500, de: 1184500, en: null },
  { written: '1,184,500', es: 1184500, de: null, en: 1184500 },
  { written: '0,9', es: 0.9, de: 0.9, en: 0.9 },
];

test('el banco de tres idiomas del dossier, entrada a entrada', () => {
  for (const row of BENCH) {
    for (const locale of ['es', 'de', 'en'] as const) {
      const expected = row[locale];
      if (expected === null) continue;
      assert.equal(
        readNumber(row.written, { label: 'x', locale }),
        expected,
        `«${row.written}» en ${locale}`,
      );
    }
  }
});

test('los dos fallos de ×1000 que midió el dossier están cerrados', () => {
  // Sin locale se lee castellano, o sea exactamente lo de antes.
  assert.equal(readNumber('1.184', { label: 'Coste' }), 1.184);
  assert.equal(readNumber('1.184', { label: 'Coste', locale: 'de' }), 1184);
  assert.equal(readNumber('1,184', { label: 'Coste', locale: 'en' }), 1184);
  // Y la vuelta de cada uno sigue siendo el decimal de su idioma.
  assert.equal(readNumber('1,184', { label: 'Coste', locale: 'de' }), 1.184);
  assert.equal(readNumber('1.184', { label: 'Coste', locale: 'en' }), 1.184);
});

test('el castellano NO se mueve: es la excepción escrita', () => {
  // La única forma en la que el locale por defecto se puede haber roto es que
  // alguien «arregle» el castellano de paso. `1.184` sigue valiendo 1,184.
  assert.equal(readNumber('1.184', { label: 'x' }), 1.184);
  assert.equal(readNumber('1.184', { label: 'x', locale: 'es' }), 1.184);
  // Y el caso peligroso sigue fallando en voz alta por el otro lado.
  assert.throws(() => readNumber('1.184', WEIGHT), UnreadableNumber);
});

test('el idioma solo toca el separador único: todo lo demás sale idéntico', () => {
  // La propiedad que hace acotado el cambio, comprobada y no prometida: sobre
  // todo lo que NO es un separador único agrupando tres cifras, los ocho
  // idiomas contestan lo mismo. Un `1.184` fuera de esta lista, a propósito.
  const unchanged = ['12,5', '12.5', '1.184,50', '1,184.50', '1.184.500', '1,184,500', '0,9', '40'];
  const localesToCheck = ['es', 'de', 'fr', 'it', 'nl', 'pl', 'pt', 'en'] as const;
  for (const written of unchanged) {
    const answers = localesToCheck.map((locale) => readNumber(written, { label: 'x', locale }));
    assert.equal(
      new Set(answers).size,
      1,
      `«${written}» se lee distinto según el idioma: ${answers.join(' / ')}`,
    );
  }
});

test('un decimal pegado de una ficha técnica se sigue leyendo en cualquier idioma', () => {
  // `12.5` en alemán: el punto no agrupa de tres, así que no puede ser de
  // millares y solo queda el decimal. Es la tolerancia de este módulo, que no
  // se pierde al parametrizar.
  assert.equal(readNumber('12.5', { label: 'x', locale: 'de' }), 12.5);
  assert.equal(readNumber('12,5', { label: 'x', locale: 'en' }), 12.5);
  assert.equal(readNumber('43.4623', { label: 'Latitud', locale: 'de' }), 43.4623);
});

test('lo ilegible lo sigue siendo en todos los idiomas', () => {
  for (const locale of ['es', 'de', 'en'] as const) {
    assert.throws(() => readNumber('12,5,5', { label: 'x', locale }), UnreadableNumber);
    assert.throws(() => readNumber('abc', { label: 'x', locale }), UnreadableNumber);
    assert.equal(readNumber('', { label: 'x', locale }), null);
  }
});

test('pintar sí es de idioma de punta a punta', () => {
  assert.equal(formatNumber(0.9), '0,9');
  assert.equal(formatNumber(0.9, 'es'), '0,9');
  assert.equal(formatNumber(0.9, 'de'), '0,9');
  assert.equal(formatNumber(0.9, 'en'), '0.9');
  assert.equal(formatNumber(1184.5, 'en'), '1184.5');
  assert.equal(formatDecimals(5, 1, '—', 'en'), '5.0');
  assert.equal(formatDecimals(5), '5,0');
  // El hueco no se traduce: es un signo, no una palabra.
  assert.equal(formatDecimals(null, 1, '—', 'en'), '—');
});

test('ida y vuelta en cada idioma, que es lo que evita el viaje roto', () => {
  for (const locale of ['es', 'de', 'fr', 'it', 'nl', 'pl', 'pt', 'en'] as const) {
    for (const n of [0.9, 12.5, 1184.5, -3.8099, 0, 40]) {
      assert.equal(
        readNumber(formatNumber(n, locale), { label: 'x', locale }),
        n,
        `${n} en ${locale}`,
      );
    }
  }
});

// ---------------------------------------------------------------------------
// El idioma que llega desde FUERA del sistema de tipos, y el viaje entero de un
// campo del estudio (issue #226, la pasada de los llamadores).
// ---------------------------------------------------------------------------

test('un idioma que llega como texto vuelve a entrar en la unión', () => {
  assert.equal(numberLocale('es'), 'es');
  assert.equal(numberLocale('en'), 'en');
  assert.equal(numberLocale('de'), 'de');
});

test('lo que no es un idioma cae al defecto y NO levanta', () => {
  // Es lo que puede llegar de un `data-` que no está, de uno vacío, o de una
  // columna con un valor que ya no servimos. Lo peor que puede pasar es que un
  // campo se pinte como se pintaba antes de que existiera el parámetro.
  assert.equal(numberLocale(undefined), DEFAULT_LOCALE);
  assert.equal(numberLocale(null), DEFAULT_LOCALE);
  assert.equal(numberLocale(''), DEFAULT_LOCALE);
  assert.equal(numberLocale('gl'), DEFAULT_LOCALE);
  assert.equal(numberLocale('es-ES'), DEFAULT_LOCALE);
});

test('una clave del PROTOTIPO no es un idioma', () => {
  // `'toString' in CONVENTIONS` contesta `true`, así que un `in` habría dejado
  // pasar estas tres como si fueran convenciones y `CONVENTIONS[raw]` habría
  // devuelto una función. Por eso se mira con `Object.hasOwn`.
  for (const key of ['toString', 'constructor', '__proto__', 'hasOwnProperty']) {
    assert.equal(numberLocale(key), DEFAULT_LOCALE, key);
  }
});

test('EL VIAJE DEL CAMPO: lo pintado en un idioma se relee en ESE idioma', () => {
  // La trampa de la vuelta de #178 con pasaporte. Cada fila es un campo real del
  // estudio con su tope, y lo que se comprueba es el viaje entero: se pinta el
  // valor guardado, se relee lo pintado, y tiene que salir el mismo número.
  const fields = [
    { label: 'Peso (g)', integer: true, min: 0, value: 1184 },
    { label: 'Viento máx. (m/s)', min: 0, max: 40, value: 10.5 },
    { label: 'Altura máx. (m)', integer: true, min: 0, max: 500, value: 120 },
    { label: 'Coste (€)', min: 0, value: 184.5 },
    { label: 'Tiempo de vuelo (min)', integer: true, min: 0, value: 0 },
  ];
  for (const locale of ['es', 'de', 'en'] as const) {
    for (const { value, ...spec } of fields) {
      const painted = formatNumber(value, locale);
      assert.equal(readNumber(painted, { ...spec, locale }), value, `${spec.label} en ${locale}`);
    }
  }
});

test('EL VIAJE ROTO: pintar en un idioma y leer en otro cambia el número', () => {
  // La sonda del viaje de arriba. Sin ella, aquel test podría pasar por vacuidad
  // el día que `formatNumber` dejara de depender del idioma: lo que hace falta
  // demostrar es que las dos mitades TIENEN que casar.
  //
  // Un peso de 1184 g pintado en inglés es `1184` —sin separador de millares, la
  // regla de la cabecera— así que ése no se rompe. El que se rompe es el DECIMAL,
  // que es el caso de este producto: 10,5 m/s de viento.
  const painted = formatNumber(10.5, 'en'); // '10.5'
  assert.equal(readNumber(painted, { label: 'Viento máx. (m/s)', locale: 'en' }), 10.5);
  // Leído como si el campo fuera alemán, el punto es de millares… pero no agrupa
  // de tres, así que este módulo lo tolera y sigue dando 10,5. La rotura de
  // verdad es la de al lado.
  assert.equal(readNumber(painted, { label: 'Viento máx. (m/s)', locale: 'de' }), 10.5);
  // Y ésta es la que sí cambia el número: mil ciento ochenta y cuatro con cinco.
  const german = formatNumber(1.184, 'de'); // '1,184'
  assert.equal(readNumber(german, { label: 'x', locale: 'de' }), 1.184);
  assert.equal(readNumber(german, { label: 'x', locale: 'en' }), 1184);
});

test('una COORDENADA se relee igual en los idiomas que servimos', () => {
  // La excepción razonada: se pinta con PUNTO en todos los idiomas, así que
  // tiene que poder leerse bajo el defecto —que es lo que hacen las seis
  // llamadas de `lat`/`lon` del estudio— y bajo el inglés.
  for (const locale of ['es', 'en'] as const) {
    assert.equal(readNumber('43.4623', { label: 'Latitud', min: -90, max: 90, locale }), 43.4623);
    assert.equal(readNumber('-3.809', { label: 'Longitud', min: -180, max: 180, locale }), -3.809);
    // Y la coma se sigue leyendo, que es lo que impide perder el dato de quien
    // la teclea.
    assert.equal(readNumber('43,4623', { label: 'Latitud', min: -90, max: 90, locale }), 43.4623);
  }
});

test('el hueco de una columna sigue siendo una raya en cualquier idioma', () => {
  for (const locale of ['es', 'de', 'en'] as const) {
    assert.equal(formatDecimals(null, 1, '—', locale), '—');
    assert.equal(formatDecimals(undefined, 2, '—', locale), '—');
  }
});

// ─────────────────────────────────────── las CUATRO frases, por idioma (#226) ──
//
// Tres capítulos de i18n cerraron diciendo que estos mensajes «no los arregla un
// parámetro de convención: son copia». La tabla vive DENTRO de `numbers.ts` por
// la primera línea de su cabecera —este fichero no importa nada— y eso es lo que
// se comprueba aquí: que las frases existen en los dos idiomas que el producto
// sirve, que el castellano no ha movido un byte, y que el EJEMPLO sale de la
// convención en vez de estar escrito a mano.

/** Transcritas del código ANTES de que existiera la tabla, renderizadas.
 *  Compararlas contra la tabla habría pasado dijeran lo que dijeran. */
const SPANISH_AS_IT_WAS = {
  ilegible:
    'No hemos podido leer «Peso (g)»: «abc». Escríbelo en números, por ejemplo 12,5.',
  noEntero:
    '«Peso (g)» va en números enteros y hemos leído 1,184. ' +
    'Si querías separar los millares, escríbelo sin puntos.',
  entre: '«Altura máx. (m)» tiene que estar entre 0 y 500.',
  menorQue: '«Peso (g)» no puede ser menor que 0.',
  mayorQue: '«Viento máx. (m/s)» no puede ser mayor que 40.',
};

const ONLY_MAX = { label: 'Viento máx. (m/s)', max: 40 };
const HEIGHT = { label: 'Altura máx. (m)', integer: true, min: 0, max: 500 };

const messageOf = (fn: () => unknown): string => {
  try {
    fn();
  } catch (e) {
    return (e as Error).message;
  }
  throw new Error('no levantó, así que no hay mensaje que mirar');
};

test('el castellano de las cuatro frases no ha movido un byte', () => {
  assert.equal(messageOf(() => readNumber('abc', WEIGHT)), SPANISH_AS_IT_WAS.ilegible);
  assert.equal(messageOf(() => readNumber('1.184', WEIGHT)), SPANISH_AS_IT_WAS.noEntero);
  assert.equal(messageOf(() => readNumber('600', HEIGHT)), SPANISH_AS_IT_WAS.entre);
  assert.equal(messageOf(() => readNumber('-1', WEIGHT)), SPANISH_AS_IT_WAS.menorQue);
  assert.equal(messageOf(() => readNumber('41', ONLY_MAX)), SPANISH_AS_IT_WAS.mayorQue);
});

test('las cinco salen en inglés cuando quien escribe lee inglés', () => {
  // Genérico y no `object`: el spread de un `object` pierde `label`, y entonces
  // lo que se estaría comprobando es otra llamada.
  const en = <T,>(spec: T) => ({ ...spec, locale: 'en' as const });
  assert.equal(
    messageOf(() => readNumber('abc', en(WEIGHT))),
    'We could not read «Peso (g)»: «abc». Write it in figures, for example 12.5.',
  );
  assert.equal(
    messageOf(() => readNumber('600', en(HEIGHT))),
    '«Altura máx. (m)» has to be between 0 and 500.',
  );
  assert.equal(
    messageOf(() => readNumber('-1', en(WEIGHT))),
    '«Peso (g)» cannot be lower than 0.',
  );
  assert.equal(
    messageOf(() => readNumber('41', en(ONLY_MAX))),
    '«Viento máx. (m/s)» cannot be higher than 40.',
  );
  // El caso NO ENTERO no es el mismo en los dos idiomas y por eso va aparte:
  // la cadena ambigua del inglés es `1,184` —su separador de millares—, que
  // entra sin protestar como 1184; en castellano es `1.184` y la para el
  // `integer`. Dos idiomas, dos cadenas, la misma regla.
  assert.equal(readNumber('1,184', en(WEIGHT)), 1184);
  assert.equal(
    messageOf(() => readNumber('1.5', en(WEIGHT))),
    '«Peso (g)» takes whole numbers and we read 1.5. ' +
      'If you meant to group thousands, write it with no separators.',
  );
});

test('el EJEMPLO de la frase sale de la convención, no de la mano de nadie', () => {
  // Escrito a mano, la frase que corrige un separador enseñaría el de otro
  // idioma. Es la aserción que se pone roja si alguien «arregla» la plantilla.
  assert.ok(messageOf(() => readNumber('abc', WEIGHT)).includes('12,5'));
  assert.ok(messageOf(() => readNumber('abc', { ...WEIGHT, locale: 'en' })).includes('12.5'));
});

test('la etiqueta del campo NO se traduce: la escribe la pantalla', () => {
  // Es el mismo argumento que el nombre de un dron en el aviso de un rodaje: lo
  // que va entre comillas es un dato de la pantalla que llama, no copia de aquí.
  for (const locale of ['es', 'en'] as const) {
    assert.ok(messageOf(() => readNumber('abc', { label: 'Peso (g)', locale })).includes('Peso (g)'));
  }
});

test('una convención sin palabras propias contesta en castellano, y no calla', () => {
  // Los seis idiomas de `CONVENTIONS` que no están en `WORDING`. Hoy no los
  // alcanza ninguna sesión —solo `es` y `en` lo son— y la dirección es la de
  // siempre: un mensaje en el idioma equivocado se recupera, media frase en cada
  // idioma no. Lo que NO puede pasar es que se quede sin frase.
  for (const locale of ['de', 'fr', 'it', 'nl', 'pl', 'pt'] as const) {
    const dicho = messageOf(() => readNumber('abc', { label: 'Peso (g)', locale }));
    assert.ok(dicho.startsWith('No hemos podido leer'), `${locale}: ${dicho}`);
    // Y el EJEMPLO sigue siendo el de SU convención, que es la mitad que sí se
    // sabe: en alemán la coma decimal, aunque la frase venga en castellano.
    assert.ok(dicho.includes('12,5'), `${locale}: ${dicho}`);
  }
});

test('las dos mitades son de idiomas distintos y eso es a propósito', () => {
  // La convención decide el número; el vocabulario decide las palabras. Un
  // alemán lee su `1.184` como 1184 —eso es lo que hace `CONVENTIONS`— y recibe
  // la frase en castellano —eso es lo que hace `SPEAKS`—, sin que una cosa
  // arrastre a la otra.
  assert.equal(readNumber('1.184', { label: 'x', locale: 'de' }), 1184);
  assert.ok(
    messageOf(() => readNumber('1.5', { label: 'x', integer: true, locale: 'de' })).includes(
      'va en números enteros',
    ),
  );
});
