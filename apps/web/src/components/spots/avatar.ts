// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Somebody's face in the community, drawn and not uploaded.
 *
 * ## Why initials and not a photo
 *
 * A profile photo looks like the obvious thing and brings three we do not want
 * yet: a bucket to serve on every card (and `media.ts` already warns that there
 * are NO thumbnails, so it would be megabytes per spot anybody looks at), an
 * upload form, and the duty to moderate images of strangers in a product with
 * nobody moderating. A disc with two letters costs zero of the three things and
 * does the work that really matters here: making a list of contributions stop
 * looking like a table and an author stop being an identifier.
 *
 * When the thumbnail worker exists, this is replaced by the photo without
 * throwing anything away: the slot, the size and the anchoring are decided.
 *
 * ## The colour comes from the identifier, not from the name
 *
 * It derives from a stable key of the account and not from what you are called,
 * so changing your signature does NOT change your colour. That is what makes
 * somebody recognisable at a glance in a list, which is the only reason an
 * avatar exists. If it hung off the name, editing it would turn you into another
 * person in the eyes of whoever was following you.
 */

/** Twelve tones spread around the wheel, all at the same lightness so that none
 *  stands out over the others — this identifies, it does not rank. */
const TONOS = 12;

/**
 * A stable, small hash (32-bit FNV-1a).
 *
 * Deterministic between server and browser on purpose: the same avatar has to
 * come out of the SSR and of the hydration, or the first paint changes colour in
 * front of whoever is looking.
 */
function hash(value: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < value.length; i++) {
    h ^= value.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

/**
 * The first two letters that get read: initial of the first name and of the
 * surname, or the first two of the name when there is only one.
 *
 * `Intl.Segmenter` and not `[0]`: a name can start with an emoji or with a
 * letter made of several code units, and cutting by index splits the character
 * in half and paints a lozenge with a question mark.
 */
function iniciales(nombre: string): string {
  const segmenter = new Intl.Segmenter('es', { granularity: 'grapheme' });
  const palabras = nombre
    .split(/\s+/)
    .map((p) => p.trim())
    .filter(Boolean);
  if (palabras.length === 0) return '?';

  const firstOf = (palabra: string) => [...segmenter.segment(palabra)][0]?.segment ?? '';
  if (palabras.length === 1) {
    const letras = [...segmenter.segment(palabras[0])].slice(0, 2);
    return letras
      .map((l) => l.segment)
      .join('')
      .toUpperCase();
  }
  return (firstOf(palabras[0]) + firstOf(palabras[1])).toUpperCase();
}

export interface AvatarOptions {
  /** Side of the square, in CSS pixels. */
  size?: number;
}

/**
 * A `data:` URI with the avatar, ready for an `<img src>`.
 *
 * A data URI and not a component for the same reason as `pinDataUri` in
 * `maps.ts`: it serves the same in a static `.astro` as inside an island, asks
 * nothing of the network and can be used as a map marker the day it is needed.
 */
export function avatarDataUri(
  userKey: string,
  nombre: string,
  { size = 96 }: AvatarOptions = {},
): string {
  const tono = (hash(userKey) % TONOS) * (360 / TONOS);
  const letras = iniciales(nombre);

  // The background goes dark and the text light in both themes. An avatar that
  // changes colour when the theme changes stops identifying anybody, which is
  // its only job; and with these values the contrast is over 4.5:1 against the
  // white of the text in any of the twelve tones.
  const background = `hsl(${tono}, 42%, 32%)`;

  const svg = [
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96" width="${size}" height="${size}">`,
    `<rect width="96" height="96" rx="48" fill="${background}"/>`,
    // Space Grotesk is the brand's display face; if it has not loaded, the
    // fallback stack keeps weight and width similar instead of jumping to serif.
    '<text x="48" y="48" text-anchor="middle" dominant-baseline="central"',
    ' font-family="Space Grotesk, DM Sans, system-ui, sans-serif"',
    ` font-size="${letras.length > 1 ? 34 : 42}" font-weight="600" fill="#fafafa"`,
    ' letter-spacing="1">',
    letras.replace(/&/g, '&amp;').replace(/</g, '&lt;'),
    '</text></svg>',
  ].join('');

  return `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(svg)}`;
}
