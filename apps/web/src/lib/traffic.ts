// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The visible-traffic layer's logic that is not a map (#296, #304).
 *
 * `components/LocationMap.astro` draws; this decides WHAT the sentences under the
 * map say, how faded an aircraft is and which glyph it wears. It lives apart so
 * `node --test` can pin the one property that matters most here: **no state of
 * the layer is ever said as an empty sky**. An empty list is «no nos llega
 * ninguna aeronave que emita», a failure is «no hemos podido consultarlo», and
 * both carry their other half («eso no quiere decir que no haya»), because what
 * transmits nothing is not drawn by either network.
 *
 * Since #304 there are TWO networks (adsb.lol and the Open Glider Network) and
 * each fails on its own, so a source that is missing, stale or incomplete gets a
 * sentence of its own that NAMES it (`sourceNotes`), while the other one keeps
 * drawing.
 *
 * It imports types only — the rule `packages/numbers` follows — so the map's
 * browser script takes it without pulling the API client in.
 */

import type { ShootTraffic, TrafficAircraft, TrafficSource } from '@/lib/api';
import type { TrafficLayerMessages } from '@/lib/i18n/messages';

export type Glyph = 'rotor' | 'plane' | 'glider' | 'wing' | 'dot';

/**
 * Which glyph an aircraft wears, by its ADS-B emitter category (OGN's types are
 * mapped onto the same table by the API): A7 rotorcraft, B1 glider, B4 hang
 * glider or paraglider, B2/B3/B6 (lighter-than-air, parachutist, unmanned) a
 * plain dot — an aeroplane's outline on a balloon would be a claim about it.
 */
export function glyphFor(category: string | null): Glyph {
  if (category === 'A7') return 'rotor';
  if (category === 'B1') return 'glider';
  if (category === 'B4') return 'wing';
  if (category === 'B2' || category === 'B3' || category === 'B6') return 'dot';
  return 'plane';
}

/** The word for what it is. A1 is «light (< 15.500 lb)» in the same table. */
export function kindWord(category: string | null, copy: TrafficLayerMessages): string {
  switch (category) {
    case 'A7':
      return copy.kindRotor;
    case 'A1':
      return copy.kindLight;
    case 'B1':
      return copy.kindGlider;
    case 'B4':
      return copy.kindWing;
    case 'B2':
      return copy.kindBalloon;
    case 'B3':
      return copy.kindParachute;
    case 'B6':
      return copy.kindDrone;
    default:
      return copy.kindOther;
  }
}

/** The network's name as the per-source sentences write it. */
export function sourceName(source: TrafficSource['source'], copy: TrafficLayerMessages): string {
  return source === 'ogn' ? copy.nameOgn : copy.nameAdsb;
}

/** The network in an aircraft's label, short. */
export function sourceMark(source: TrafficSource['source'], copy: TrafficLayerMessages): string {
  return source === 'ogn' ? copy.markerOgn : copy.markerAdsb;
}

/**
 * How visible an aircraft is, by how old its position is.
 *
 * Fifteen seconds is the worst latency the study measured end to end (§3.4:
 * p90 of 2-3 s at the source, plus our cache and the cadence): under it the dot
 * is where the aircraft was a moment ago. Past it the dot fades, and past a
 * minute it is a ghost — at 100 kt that is three kilometres, so it is drawn to
 * say «something was here», never «something is here». A STALE answer (served
 * because the source could not give a new one) never draws at full strength.
 */
export function opacityFor(ageS: number | null, stale: boolean): number {
  const base = ageS === null ? 0.6 : ageS <= 15 ? 1 : ageS <= 60 ? 0.6 : 0.35;
  return stale ? Math.min(base, 0.6) : base;
}

/** Whether the source that reported this aircraft answered with a stale answer. */
export function staleFor(a: TrafficAircraft, body: ShootTraffic): boolean {
  return body.sources.find((s) => s.source === a.source)?.stale ?? body.stale;
}

/** «2825 ft (presión)», or «altitud desconocida». Feet as they arrive: integers. */
export function altitudeLabel(a: TrafficAircraft, copy: TrafficLayerMessages): string {
  if (a.altitude_ft === null) return copy.altitudeUnknown;
  const unit = a.altitude_kind === 'geometric' ? copy.geometricUnit : copy.pressureUnit;
  return `${Math.round(a.altitude_ft)} ${unit}`;
}

/** «Radio de 15 km alrededor del punto, por debajo de 10000 ft.» — numbers from the API. */
export function scopeLine(body: ShootTraffic, copy: TrafficLayerMessages): string {
  return `${copy.scopeBefore}${body.radius_km}${copy.scopeMiddle}${body.ceiling_ft}${copy.scopeAfter}`;
}

function age(seconds: number | null, copy: TrafficLayerMessages): string {
  return seconds === null
    ? ''
    : ` ${copy.ageBefore}${Math.max(0, Math.round(seconds))}${copy.ageAfter}`;
}

/**
 * The status line, whole, for one answer — or for no answer (`null`).
 *
 * Every branch that has no aircraft to show says why in a sentence that ends in
 * its own caveat; none of them is silence and none of them is a verdict. The age
 * is the OLDEST of the sources that answered: «updated N s ago» may not promise
 * more freshness than the older half of the map has.
 */
export function statusLine(body: ShootTraffic | null, copy: TrafficLayerMessages): string {
  if (body === null) return copy.unavailable;
  if (!body.available) {
    return body.reason === 'no_coordinates' ? copy.noCoordinates : copy.unavailable;
  }
  const ages = body.sources.filter((s) => s.available && s.age_s !== null).map((s) => s.age_s);
  const oldest = ages.length ? Math.max(...(ages as number[])) : null;
  const n = body.aircraft.length;
  const when = `${copy.updated}${age(oldest, copy)}`;
  const what = n === 0 ? copy.empty : `${n} ${n === 1 ? copy.aircraftOne : copy.aircraftMany}`;
  return `${when} · ${what}`;
}

/**
 * One sentence per source that is not whole — missing, stale, or (OGN) with
 * devices left out because their privacy choice could not be checked — each one
 * NAMING the source. Empty when both answered fresh and whole, and when neither
 * answered at all (the status line already says that).
 */
export function sourceNotes(body: ShootTraffic | null, copy: TrafficLayerMessages): string[] {
  if (body === null || !body.available) return [];
  const notes: string[] = [];
  for (const s of body.sources) {
    const name = sourceName(s.source, copy);
    if (!s.available) {
      notes.push(`${copy.missingBefore}${name}${copy.missingAfter}`);
      continue;
    }
    if (s.stale) {
      notes.push(
        `${copy.staleBefore}${name}${copy.staleMiddle}${age(s.age_s, copy)}${copy.staleAfter}`,
      );
    }
    if (s.reason === 'privacy_unverified') notes.push(copy.privacyUnverified);
  }
  return notes;
}

/** Both licences, in the order the answer lists the sources: ODbL §4.3 for each. */
export function credits(body: ShootTraffic): { label: string; href: string }[] {
  return body.sources.map((s) => ({ label: s.attribution, href: s.licence_url }));
}

/**
 * Whether what the map shows is older than the layer can vouch for: three
 * refresh periods with no answer (a tab the network dropped, a BFF that 502s).
 * The markers then fade as if stale, and the status says the source failed.
 */
export function outOfDate(lastAnswerMs: number, nowMs: number, refreshS: number): boolean {
  return nowMs - lastAnswerMs > refreshS * 3 * 1000;
}
