// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The labels of a flight: which are READINGS and which are somebody's word.
 *
 * Issue **#245**, wave 58. `PUT /v1/flights/{id}/tags` takes manual labels and
 * only manual labels; the automatic ones are what the record measured and the API
 * keeps them whatever anybody sends. This module is the frontier between the two,
 * and it is a module rather than a handful of expressions in the page because the
 * same distinction has to hold in three places at once — the chip that is painted,
 * the editor that offers a `×`, and the filter that lists what exists.
 *
 * ## The keys are ENGLISH and the words are in the catalogue
 *
 * `high_speed`, `night`, `rth_battery`, and the place as `region:<code>`. Same
 * split as `lib/replay/dji.ts` and for the same measured reason: a key is a fact
 * about a reading and is identical in every language, so a copy of it per locale
 * is a fact that drifts per locale; the words are copy and belong where copy is
 * reviewed. `label()` therefore takes the dictionary instead of importing the
 * catalogue — this module is reachable from a browser script, and importing
 * `i18n/messages` drags every page's copy into the bundle.
 *
 * **A key this table has never heard of is PRINTED, not swallowed.** The API can
 * grow a reading before this screen learns its word, and a label nobody can see is
 * worse than one shown in its raw form: the second is untidy, the first is the
 * screen quietly disagreeing with the server about what a flight carries.
 *
 * ## It imports NOTHING, and that is on purpose
 *
 * Not the API client (which reads `astro:env/server` and cannot cross into a
 * browser), not the catalogue. So it can be executed by `pnpm test` — a relative
 * import with an extension is the only kind that runner resolves — and the shapes
 * it takes are declared structurally right here. `FlightTag` in `lib/api.ts` is
 * the wire's name for the same thing and stays the authority on the wire.
 */

/** What a label is, structurally. The wire's version is `FlightTag`. */
export interface Tag {
  tag: string;
  kind: 'auto' | 'manual';
}

/**
 * The readings the record can trip, as keys.
 *
 * Not a closed list the screen enforces — the API decides what it measures — but
 * the ones this catalogue has words for, which is what `tags.test.ts` crosses
 * against both locales so a reading cannot ship without its sentence.
 */
export const AUTOMATIC_TAGS = ['high_speed', 'night', 'rth_battery'] as const;

/**
 * Where the flight happened, as `region:<code>`.
 *
 * The code travels RAW and is painted raw next to the catalogue's word for
 * «zona». The product's own region vocabulary is nineteen INE long-form names
 * (`SPAIN_REGIONS` in `lib/forms.ts`) and a country is not in it at all, so a
 * table here mapping codes to names would be a translation this screen invented:
 * a wrong region on a flight is worse than a code somebody has to look up, and it
 * would be wrong silently. When the API publishes the name, the name is what
 * arrives and this prefix is where it lands.
 */
export const REGION_PREFIX = 'region:';

/** How many manual labels a flight may carry, and how long one may be. Refused
 *  rather than truncated, the discipline of issue #178: silently cutting
 *  somebody's text is the failure this repository keeps paying for. */
export const MANUAL_TAG_LIMIT = 20;
export const MANUAL_TAG_MAX_LENGTH = 40;

/** Trimmed, empties dropped, duplicates dropped case-insensitively, order kept.
 *  Two spellings of one label in one list is a chip somebody cannot delete: the
 *  `×` removes one and the other stays. */
function clean(values: readonly string[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const raw of values) {
    const value = raw.trim();
    if (!value) continue;
    const key = value.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(value);
  }
  return out;
}

/**
 * The two halves of a flight's labels.
 *
 * **A label whose `kind` is not `manual` is treated as automatic**, and that
 * direction is the safe one: an unknown kind painted as manual would offer a `×`
 * on something the API will refuse to delete, so the screen would show a
 * deletion that never happened.
 */
export function splitTags(tags: readonly Tag[] | null | undefined): {
  automatic: string[];
  manual: string[];
} {
  const list = Array.isArray(tags) ? tags : [];
  const kept = list.filter((one) => one && typeof one.tag === 'string');
  return {
    automatic: clean(kept.filter((one) => one.kind !== 'manual').map((one) => one.tag)),
    manual: clean(kept.filter((one) => one.kind === 'manual').map((one) => one.tag)),
  };
}

/**
 * A key turned into a word; the key itself when this catalogue has no word for
 * it. `region:<code>` becomes «<regionWord> <code>» — the word and the code, so a
 * chip says what kind of fact it is even for a code nobody recognises.
 */
export function label(
  dictionary: Readonly<Record<string, string>>,
  regionWord: string,
  tag: string,
): string {
  if (tag.startsWith(REGION_PREFIX)) {
    const code = tag.slice(REGION_PREFIX.length).trim();
    return code ? `${regionWord} ${code}` : regionWord;
  }
  return dictionary[tag] ?? tag;
}

/**
 * What somebody typed into the editor, as a list.
 *
 * Commas separate, because that is what a person types without being taught a
 * syntax. Over the length or over the count it returns `null` rather than a
 * shortened list: the caller then says what the limit is, and nothing was
 * silently thrown away.
 */
export function parseManualTags(raw: string): string[] | null {
  const values = clean(raw.split(','));
  if (values.length > MANUAL_TAG_LIMIT) return null;
  if (values.some((value) => value.length > MANUAL_TAG_MAX_LENGTH)) return null;
  return values;
}

/** The editor's field, filled from what the flight carries. The separator is the
 *  one `parseManualTags` reads, so a round trip through the field changes nothing. */
export function manualTagsText(manual: readonly string[]): string {
  return manual.join(', ');
}

/**
 * Every label that exists across a set of flights, for the filter bar.
 *
 * Automatic ones first and then manual ones, each group alphabetical: the
 * readings are the same handful on every screen, so keeping them in one place
 * means the bar does not reshuffle as a logbook grows. Sorted with the reader's
 * locale, because `Array.sort` on strings puts `Ñ` after `Z`.
 */
export function tagIndex(
  flights: readonly { tags?: Tag[] }[],
  locale: string,
): { automatic: string[]; manual: string[] } {
  const automatic = new Set<string>();
  const manual = new Set<string>();
  for (const flight of flights) {
    const split = splitTags(flight.tags);
    for (const tag of split.automatic) automatic.add(tag);
    for (const tag of split.manual) manual.add(tag);
  }
  const byName = (a: string, b: string) => a.localeCompare(b, locale);
  return {
    automatic: [...automatic].sort(byName),
    manual: [...manual].sort(byName),
  };
}

/** Does this flight carry that exact label? The comparison is EXACT and not a
 *  substring: `region:ES` must not select `region:ES-CB`, which is the mistake
 *  the community handle guard already writes down (`spots.py`). */
export function hasTag(flight: { tags?: Tag[] }, tag: string): boolean {
  const split = splitTags(flight.tags);
  return split.automatic.includes(tag) || split.manual.includes(tag);
}
