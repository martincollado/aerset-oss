// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The verdict: the word, the colour and what it means. **One single copy.**
 *
 * It lives apart from `maps.ts` because things that are not maps paint it —the
 * card on `/studio/volar`, the spot's page, the community map's legend and an
 * author's public page—, and that last one is rendered on the server without
 * dragging any of MapLibre in to paint a coloured dot.
 *
 * ## It was the SAME table written four times (issue #221)
 *
 * `volar.astro`, `spots/mapa.astro` and `spots/[slug].astro` each carried their
 * own copy, with the text already diverged between them. Four copies of the
 * table that translates an airspace verdict into a sentence are four places
 * where the product can say different things about the same point, and the one
 * that gets read most is the one with the least detail. Now the three import
 * from here, and `packages/shared-domain/tests/test_proven_verdict.py` falls if
 * a fifth appears.
 *
 * ## The words are per LANGUAGE and the table is still ONE (issue #226, phase 3)
 *
 * The six labels and the six explanations are interface copy, so they translate.
 * What decides where they live is the guard above: `test_proven_verdict.py`
 * fails any web file that uses three or more of the six verdict values as object
 * KEYS, and this file is the single exception it names. Moving the sentences to
 * `lib/i18n` would put `libre:`, `sencillo:`… into `es.ts` **and** into `en.ts`,
 * i.e. turn one table into three and make the guard accuse the very move — so
 * the words stay here, beside the vocabulary they are keyed by, exactly as a
 * capability's name stays in `capacidades.ts` and a limits form in `planes.ts`.
 *
 * `WORDS` is a `Record<Locale, …>`, so a language the product serves and this
 * table does not **fails to compile** rather than falling back to Spanish on a
 * screen about airspace. The COLOURS are not in it: a colour is not copy, and
 * duplicating the six per language is six more places for the ramp to drift.
 *
 * ## The voice: it ADVISES, it does not assert (issue #223)
 *
 * «Libre. Sin zonas UAS ni espacios protegidos sobre el punto» was a sentence of
 * permission and it also claimed completeness: it said what there IS, when the
 * only thing we can say is what is ON RECORD in two concrete sources. So every
 * tone names its sources and its gap, and none of them ends without handing the
 * check back to whoever is going to fly.
 *
 * The label follows the same shape in all six: it describes what our sources
 * say, never what may be done. `desconocido` was already doing it right and is
 * where the register of the rest comes from. **The English side is held to the
 * same rule by the same guard**: `test_no_promises.py` carries an English
 * catalogue since the foundations phase, so «you can fly» here would be caught
 * the way «puedes volar» already was.
 *
 * ## And what arrives here comes already downgraded
 *
 * A permissive verdict stored without its three checks is served as
 * `desconocido` from the API (`aerset_domain.spots.displayable_verdict`), so
 * this table decides nothing about that and must not try to: the rule lives in
 * ONE place, and a mirror in TypeScript would be the second copy of a rule about
 * safety.
 *
 * The colours are an axis of PAPERWORK, not of danger, and every place that
 * shows one also shows the label: the colour on its own is a guess for whoever
 * has reduced colour perception.
 */

import type { Locale } from '@/lib/i18n';

export interface Tone {
  /** What our sources say, in two or three words. */
  label: string;
  /** Which sources, what is on record, and what is left to check. */
  hint: string;
  color: string;
}

/**
 * The six colours, which are NOT copy and therefore are not per language.
 *
 * They are still the mc-theme's rust and friends, and that is written debt:
 * `test_web_tokens.py::PENDING` names this file and nothing else, because here
 * the colour travels to a `style="background-color:…"` of HTML rather than to a
 * map, and three of the six meanings —«sin señales en contra», «fuera de
 * nuestras fuentes», «sin comprobar»— have no token in the brand yet. Do not
 * translate them into tokens one at a time: that is the half-migrated scale
 * `VolarMap.tsx` had to wait for `--warn` and `--info` to avoid.
 */
const COLOUR: Record<string, string> = {
  libre: '#3f9c5a',
  sencillo: '#b8860b',
  restringido: '#c4331a',
  urbano: '#2563eb',
  sin_cobertura: '#7c5cbf',
  desconocido: '#71717a',
};

/** What a tone SAYS. The colour is not in here; see `COLOUR`. */
type Words = Pick<Tone, 'label' | 'hint'>;

/**
 * The six sentences, per language.
 *
 * The Spanish half is the one that was here before this file learnt a second
 * language, copied without editing a word — the same discipline step 3 of
 * `lib/i18n/messages.ts` imposes on a page: an improvement smuggled into a
 * translation diff stops the diff answering «is this the same verdict?».
 */
const WORDS: Record<Locale, Record<string, Words>> = {
  es: {
    libre: {
      label: 'Sin señales en contra',
      hint: 'En nuestras fuentes (ENAIRE, MITECO) no consta ninguna zona UAS ni espacio protegido sobre el punto. Verifica el espacio aéreo antes de volar.',
    },
    sencillo: {
      label: 'Con trámite',
      hint: 'En nuestras fuentes consta algo que se resuelve con papeleo ordinario: aviso al gestor de un espacio protegido, o una zona con condiciones publicadas. Verifica antes de volar.',
    },
    restringido: {
      label: 'Con restricción',
      hint: 'En nuestras fuentes consta un entorno de aeródromo o una zona que exige autorización específica. Verifica antes de volar.',
    },
    urbano: {
      label: 'Entorno urbano',
      hint: 'Quien subió el spot lo describe como zona edificada: aplica el régimen de A1 y sus deberes de comunicación previa. Verifica antes de volar.',
    },
    sin_cobertura: {
      label: 'Fuera de nuestras fuentes',
      hint: 'Nuestras fuentes son españolas y este punto queda fuera, así que no hemos comprobado nada. Lo que ves lo aporta quien subió el spot — consulta a la autoridad aeronáutica del país antes de volar.',
    },
    desconocido: {
      label: 'Sin comprobar',
      hint: 'No consta una comprobación completa de este punto. No significa que esté libre: vuelve a comprobarlo desde la ficha, y verifica en ENAIRE antes de volar.',
    },
  },
  en: {
    libre: {
      label: 'Nothing on record against it',
      hint: 'Our sources (ENAIRE, MITECO) have no UAS zone and no protected area on record over this point. Check the airspace before you fly.',
    },
    sencillo: {
      label: 'Paperwork needed',
      hint: 'Our sources have something on record that ordinary paperwork settles: notice to the manager of a protected area, or a zone with published conditions. Check before you fly.',
    },
    restringido: {
      label: 'Restriction on record',
      hint: 'Our sources have an aerodrome environment on record, or a zone that asks for specific authorisation. Check before you fly.',
    },
    urbano: {
      label: 'Built-up surroundings',
      hint: 'Whoever uploaded the spot describes it as a built-up area: the A1 regime and its prior-notice duties apply. Check before you fly.',
    },
    sin_cobertura: {
      label: 'Outside our sources',
      hint: 'Our sources are Spanish and this point falls outside them, so we have checked nothing. What you see is contributed by whoever uploaded the spot — ask the country’s aviation authority before you fly.',
    },
    desconocido: {
      label: 'Not checked',
      hint: 'No complete check of this point is on record. That does not mean it is clear: check it again from the record sheet, and check ENAIRE before you fly.',
    },
  },
};

/**
 * A verdict's tone, with `desconocido` as the answer to whatever is not
 * recognised. Never `undefined`: a missing tone would leave the label blank
 * beside a coloured dot, that is, the colour on its own.
 *
 * The locale defaults to Spanish, and that default is the same one
 * `components/Flash.astro` carries with the same reason written on it: the four
 * surfaces that paint a tone pass it, and the pin drawings that only read
 * `.color` do not have to learn about languages to keep compiling.
 */
export function toneFor(difficulty: string | null | undefined, locale: Locale = 'es'): Tone {
  const key = toneKey(difficulty);
  return { ...WORDS[locale][key], color: COLOUR[key] };
}

/**
 * The verdict a tone is drawn for, with `desconocido` for whatever is not
 * recognised — the same fold `toneFor` applies, exposed because the clustered
 * maps (issue #299) register ONE pin image per verdict and a feature has to
 * name which one it wears. A second fold written in a map would be the second
 * reading of a tone this file exists to prevent.
 */
export function toneKey(difficulty: string | null | undefined): string {
  return difficulty != null && Object.hasOwn(COLOUR, difficulty) ? difficulty : 'desconocido';
}

/**
 * A locale as TEXT narrowed back to the closed union, falling to Spanish.
 *
 * It exists for the islands, and for one reason: `SpotsMap` and `SpotPanel`
 * carry `@numbers`'s `NumberLocale` —a wider union, eight languages— because
 * what they needed first was the convention `formatDecimals` takes, and
 * importing the site's `Locale` there would not be enough anyway: the value
 * arrives as a property from a page and is a string by the time it reaches a
 * browser bundle.
 *
 * It never throws and it never leaves the union, which is exactly the contract
 * of `numberLocale()` in `packages/numbers` and for the same reason: the worst
 * that can happen is a tone printed in the language it was printed in before
 * this parameter existed. `Object.hasOwn` and not `in`, because `in` walks the
 * prototype and `'toString'` would have got in as if it were a language.
 */
export function toneLocale(raw: string | null | undefined): Locale {
  return raw != null && Object.hasOwn(WORDS, raw) ? (raw as Locale) : 'es';
}

/**
 * The legend's order: from what asks least to what asks most, and `desconocido`
 * at the end because it is not a rung of the scale, it is its absence.
 *
 * **`desconocido` IS IN the legend since #221**, and before it was not: it was
 * true that almost no pin carried it, and it stopped being true the day a
 * verdict with no evidence gets downgraded. A colour on the map the legend does
 * not name is exactly what that legend exists to prevent.
 */
export const LEGEND_ORDER = [
  'libre',
  'sencillo',
  'restringido',
  'urbano',
  'sin_cobertura',
  'desconocido',
] as const;
