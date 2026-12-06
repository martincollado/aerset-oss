// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHAT EXPORTED THE FILE A FLIGHT WAS READ FROM. Brand names, so they are not
 * copy and they are not translated — the same decision, and the same map, as
 * `apps/web/src/components/flights/Logbook.astro`.
 *
 * A map and not a ternary, and that is written down over there too: with the DJI
 * record there is a THIRD source, and `x === 'LITCHI' ? … : …` labelled every DJI
 * flight «Airdata» — the quiet kind of wrong, because the row still paints.
 *
 * An unknown source is printed AS IT ARRIVED rather than hidden: the API is
 * allowed to grow a fourth exporter without the phone deciding it does not
 * exist.
 */
const SOURCE_NAME: Record<string, string> = {
  LITCHI: 'Litchi',
  AIRDATA: 'Airdata',
  DJI: 'DJI',
};

export function sourceName(source: string | null | undefined): string | null {
  if (!source) return null;
  return SOURCE_NAME[source] ?? source;
}
