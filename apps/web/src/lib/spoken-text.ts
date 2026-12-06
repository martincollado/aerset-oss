// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The answer of «Preguntar» as it is SHOWN and HEARD (#341): plain text, units in full.
 *
 * NO imports on purpose: `node --test` runs it without a bundler, like `emphasis.ts`.
 *
 * The API already serves the answer as plain text
 * (`aerset_domain/spoken_answer.py::plain_text`) and asks the assistant for spoken
 * prose. This is the browser's half of the same defence, for two reasons: a server
 * older than that fix (or a fixture) can still hand over Markdown, and the system
 * voice (`speechSynthesis`) reads exactly the string it is given — «asterisco
 * asterisco uno coma nueve siete eme barra ese», which is the owner's capture of
 * 2026-10-01 in the ear.
 *
 * Two functions, the Python pair's twins and fixed by the same cases in
 * `spoken-text.test.ts`:
 * - `plainSpokenText` takes the Markdown out and KEEPS THE WORDS (never a figure);
 * - `speakable` spells the units after a number, for the voice only — the card
 *   keeps «10,7 m/s» as written.
 */

const FENCE = /^\s*(?:```|~~~).*$/gm;
const IMAGE = /!\[([^\]]*)\]\([^)]*\)/g;
const LINK = /\[([^\]]+)\]\([^)]*\)/g;
const REF_LINK = /\[([^\]]+)\]\[[^\]]*\]/g;
const AUTOLINK = /<((?:https?|mailto):[^>\s]+)>/g;
const CITATION = /\s?\[\d+(?:\s*[,\u2013-]\s*\d+)*\]/g;
const INLINE_CODE = /`+([^`]*)`+/g;
const HEADING = /^\s{0,3}#{1,6}\s*/gm;
const QUOTE = /^\s{0,3}>\s?/gm;
const RULE = /^\s{0,3}(?:[-*_]\s*){3,}$/gm;
const BULLET = /^\s*(?:[-*+•·]|\d{1,3}[.)])\s+/gm;
const TABLE_DIVIDER = /^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$/gm;
const STRONG = /(\*\*|__)(?=\S)([\s\S]+?)(?<=\S)\1/g;
const STRIKE = /~~(?=\S)([\s\S]+?)(?<=\S)~~/g;
const EM_STAR = /(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])/g;
const EM_UNDER = /(?<![\w_])_(?=\S)([^_\n]+?)(?<=\S)_(?![\w_])/g;
const LEFTOVER = /\*+|(?<!\S)#+(?=\S)|~~/g;
const SNAKE = /(?<=\w)_(?=\w)/g;
const SENTENCE_END = /[.!?…:;»”)]$/;

function tableRow(line: string): string {
  return line
    .trim()
    .replace(/^\||\|$/g, '')
    .split('|')
    .map((c) => c.trim())
    .filter(Boolean)
    .join(', ');
}

/** The same words with no Markdown, as ONE paragraph of prose. Idempotent. */
export function plainSpokenText(text: string): string {
  if (!text) return '';
  let out = text.replace(/\r\n/g, '\n');
  out = out.replace(FENCE, '').replace(TABLE_DIVIDER, '');
  out = out
    .split('\n')
    .map((line) => ((line.match(/\|/g) ?? []).length >= 2 ? tableRow(line) : line))
    .join('\n');
  out = out
    .replace(IMAGE, '$1')
    .replace(LINK, '$1')
    .replace(REF_LINK, '$1')
    .replace(AUTOLINK, '$1')
    .replace(CITATION, '')
    .replace(INLINE_CODE, '$1')
    .replace(RULE, '')
    .replace(HEADING, '')
    .replace(QUOTE, '')
    .replace(BULLET, '');
  for (let i = 0; i < 3; i += 1) {
    const before = out;
    out = out
      .replace(STRONG, '$2')
      .replace(STRIKE, '$1')
      .replace(EM_STAR, '$1')
      .replace(EM_UNDER, '$1');
    if (out === before) break;
  }
  out = out.replace(LEFTOVER, '').replace(SNAKE, ' ');

  const sentences: string[] = [];
  for (const raw of out.split('\n')) {
    const line = raw.split(/\s+/).filter(Boolean).join(' ');
    if (!line) continue;
    const last = sentences.length - 1;
    if (last >= 0 && !SENTENCE_END.test(sentences[last])) sentences[last] += '.';
    sentences.push(line);
  }
  return sentences
    .join(' ')
    .replace(/\s+([,.;:!?])/g, '$1')
    .trim();
}

type Unit = readonly [pattern: string, one: string, many: string];

const UNITS: Record<'es' | 'en', readonly Unit[]> = {
  es: [
    ['m/s', 'metro por segundo', 'metros por segundo'],
    ['km/h', 'kilómetro por hora', 'kilómetros por hora'],
    ['kts?|kn|nudos?', 'nudo', 'nudos'],
    ['km', 'kilómetro', 'kilómetros'],
    ['h', 'hora', 'horas'],
    ['ft', 'pie', 'pies'],
    ['hPa', 'hectopascal', 'hectopascales'],
    ['MHz', 'megahercio', 'megahercios'],
    ['min', 'minuto', 'minutos'],
    ['°C|ºC', 'grado', 'grados'],
    ['%', 'por ciento', 'por ciento'],
    ['m', 'metro', 'metros'],
  ],
  en: [
    ['m/s', 'metre per second', 'metres per second'],
    ['km/h', 'kilometre per hour', 'kilometres per hour'],
    ['kts?|kn|knots?', 'knot', 'knots'],
    ['km', 'kilometre', 'kilometres'],
    ['h', 'hour', 'hours'],
    ['ft', 'foot', 'feet'],
    ['hPa', 'hectopascal', 'hectopascals'],
    ['MHz', 'megahertz', 'megahertz'],
    ['min', 'minute', 'minutes'],
    ['°C|ºC', 'degree', 'degrees'],
    ['%', 'percent', 'percent'],
    ['m', 'metre', 'metres'],
  ],
};

const SINGULAR = new Set(['1', '1,0', '1.0']);

/** `text` with the units after a number spelled out, for a voice to read. */
export function speakable(text: string, locale: string = 'es'): string {
  const units = UNITS[locale === 'en' ? 'en' : 'es'];
  let out = text;
  for (const [unit, one, many] of units) {
    const pattern = new RegExp(`(?<![\\w.,])(\\d+(?:[.,]\\d+)?)\\s?(?:${unit})(?![\\w/])`, 'g');
    out = out.replace(pattern, (_m, n: string) => `${n} ${SINGULAR.has(n) ? one : many}`);
  }
  return out;
}

/**
 * For the CARD only: a figure and its unit never part at a line break («3,8» at the
 * end of one line and «m/s» at the start of the next, measured at 390 px). Joins
 * them with a no-break space; the words are untouched.
 */
export function glueUnits(text: string): string {
  return text.replace(
    /(\d)\s(?=(?:m\/s|km\/h|km|kts?|kn|ft|hPa|MHz|min|h|m|%|°C|ºC)(?![\w/]))/g,
    '$1\u00a0',
  );
}
