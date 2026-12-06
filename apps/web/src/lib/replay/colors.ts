// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The two places a colour is decided on this screen, and they are not the same
 * question.
 *
 * 1. **What colour the TRACK is drawn in**, which is a way of reading the flight:
 *    start→fin, by speed or by height. It is a per-viewer view and lives in
 *    `view.ts`; the ramp and its domain live here.
 * 2. **What colour the FLIGHT is**, which is a fact the whole studio reads — the
 *    label somebody puts on a flight so they can find it in a list of four
 *    hundred. It is stored on the row (`flights.color`, migration 0106) and it
 *    travels as `#rrggbb`.
 *
 * ## The wire is a HEX, and the screen still offers six choices and not a wheel
 *
 * The column is `#rrggbb` with a `CHECK` and nothing narrower, so anything this
 * product ever wants to store fits. What the picker OFFERS is six values, and
 * that is a decision of this screen rather than of the schema:
 *
 * - **A hex has to be legible in both themes, and most are not.** The studio
 *   renders on `#ffffff` and on `#0a0a0a`, and a colour picked against one of
 *   them disappears into the other. The six below sit at OKLCH lightness 0,62 —
 *   the band where a swatch keeps contrast against BOTH grounds — and it is
 *   measured, not asserted: the worst case is 3,42:1 against the light canvas
 *   (green) and 4,96:1 against the dark one (red), so every one of the six clears
 *   the 3:1 that WCAG 1.4.11 asks of a graphical object in either theme. A wheel
 *   hands the reader ten thousand values that fail one of the two.
 * - Six colours are six colours somebody can tell apart in a list. Sixteen
 *   million are one colour nobody can name.
 * - The absence of a colour is a value too (`null`), and it is the default: a
 *   product that assigns colours nobody asked for has decided what the reader's
 *   list means.
 *
 * **A colour that did NOT come from this palette is still painted.** `flightColor`
 * validates the shape and not the membership, so a value set by a future picker,
 * by the API or by another screen shows as itself rather than as «no colour» —
 * refusing to draw a legal row would be this screen deciding what the column may
 * hold. Only a value that is not a hex at all is read as «no colour».
 */

import type { ExpressionSpecification } from 'maplibre-gl';
import type { ReplayModel } from '@/lib/replay/model';
import type { TrackColorBy } from '@/lib/replay/view';

/** One offered colour: the word for it and the hex that gets stored. */
export interface FlightColorChoice {
  /** A key of `replay.colorNames`. A NAME and not a sentence, so the copy stays
   *  in the catalogue and this file holds no half-translation. */
  name: string;
  /** `#rrggbb`, lower case, which is how the API stores it. */
  hex: string;
}

/** The six the picker offers, in the order it shows them. See the header for
 *  where the lightness comes from and what it was measured against. */
export const FLIGHT_PALETTE: readonly FlightColorChoice[] = [
  { name: 'amber', hex: '#bb7400' },
  { name: 'blue', hex: '#4385e4' },
  { name: 'green', hex: '#369e4e' },
  { name: 'red', hex: '#e24947' },
  { name: 'violet', hex: '#9769dc' },
  { name: 'grey', hex: '#868686' },
];

/** `#rrggbb`, either case. The same shape the API's own `CHECK` admits. */
export const FLIGHT_COLOR_SHAPE = /^#[0-9a-fA-F]{6}$/;

/**
 * The value the API sent, as a hex this screen can paint, or `null`.
 *
 * Folded to lower case because the API folds it too (`_human_fields`): two
 * spellings of one colour would make the picker fail to mark the swatch that is
 * already chosen, which reads as «the colour did not save».
 */
export function flightColor(raw: string | null | undefined): string | null {
  return typeof raw === 'string' && FLIGHT_COLOR_SHAPE.test(raw) ? raw.toLowerCase() : null;
}

/**
 * The three token NAMES of the ramp, low to high.
 *
 * The names are here and the RESOLUTION is not: `token()` reads a CSS custom
 * property off the live document and `maplibre-comun` pulls in `maplibre-gl` and
 * a `?worker&url` asset to do it, so a module that resolved them here could not
 * be opened by `node --test` at all — and the two pure functions below are
 * exactly the kind that has to be tested. `FlightMap` resolves them, once, from
 * the same tokens it resolves everything else against, and hands them in.
 *
 * Blue → green → amber, and the absence of red is deliberate (#223). A ramp that
 * ends in `--destructive` says «this part of the flight was bad», which is a
 * verdict about a flight the product has not judged and is not ours to give: 18
 * m/s is the cruise of a Mini 3 Pro and 120 m is a legal height in most of
 * Spain. Three hues that are merely DIFFERENT let the eye find the fast stretch
 * without being told what to think about it.
 */
export const RAMP_TOKENS = ['--info', '--ok', '--warn'] as const;

export interface TrackRamp {
  /** The three resolved colours, low to high. */
  colors: [string, string, string];
  /** The value each of the three sits at, in the series' own unit. */
  stops: [number, number, number];
}

/**
 * What the legend prints beside the ramp, in the unit a READER uses.
 *
 * Three numbers and not two, because a ramp with only its ends labelled asks the
 * eye to interpolate a colour it cannot interpolate: the middle stop is where
 * `--ok` sits, and it is the one the track spends most of its length near.
 *
 * **The numbers here are SCALED and the ramp's `stops` are not**, and the two
 * must not be confused: MapLibre compares against the column as the wire carries
 * it (metres per second), while the reader of this screen is looking at a header
 * that says «22,8 km/h» three centimetres higher up. A legend whose high end did
 * not equal that figure would read as two different maxima for one flight.
 */
export interface RampLegend {
  low: number;
  /** Halfway, where the middle colour of the ramp sits. */
  mid: number;
  high: number;
  /** How many decimals the three points are written with. */
  decimals: number;
  /** The unit, already spaced. Not copy: `m`, `km/h`. */
  unit: string;
}

/**
 * Which column each mode reads, how its legend is written, and in what unit.
 *
 * **`scale` is what turns the stored unit into the printed one and it applies to
 * the LEGEND only.** Speed travels as metres per second — that is what the log
 * carries and what `charts.ts` plots — and the flight header has printed
 * `max_speed_kmh` since the API's first version, so the legend follows the
 * header: 6,34 m/s × 3,6 = 22,8 km/h, which is the number already on screen.
 * One decimal for the same reason, so the two can be compared digit by digit.
 *
 * The chart panel prints the horizontal speed in km/h too (`charts.ts`, a display
 * `scale` of 3.6 over the record's m/s), so the header, the legend, the chart and
 * the live figure agree on one unit for one screen. The vertical speed stays in
 * m/s, which is how a pilot reads a climb.
 */
const BY_MODE: Record<
  Exclude<TrackColorBy, 'time'>,
  {
    column: keyof Pick<ReplayModel, 'speed' | 'height'>;
    decimals: number;
    unit: string;
    scale: number;
  }
> = {
  speed: { column: 'speed', decimals: 1, unit: ' km/h', scale: 3.6 },
  // Above the TAKE-OFF point, like every height on this screen (ADR-026).
  height: { column: 'height', decimals: 0, unit: ' m', scale: 1 },
};

/**
 * The lowest and highest real value of a column, ignoring its holes.
 *
 * `NaN` is a hole and never a zero — `model.ts` puts it there on purpose — so
 * the sweep asks `Number.isFinite` rather than comparing, because every
 * comparison with `NaN` is false and `Math.min` would answer `NaN` for the whole
 * flight the moment one sample is missing.
 */
export function domainOf(values: Float32Array): [number, number] | null {
  let low = Number.POSITIVE_INFINITY;
  let high = Number.NEGATIVE_INFINITY;
  for (let i = 0; i < values.length; i++) {
    const v = values[i];
    if (!Number.isFinite(v)) continue;
    if (v < low) low = v;
    if (v > high) high = v;
  }
  if (low > high) return null;
  return [low, high];
}

/**
 * The ramp for a mode, or `null` when the log did not carry that column.
 *
 * `null` is what makes the panel say so in words and fall back to start→fin,
 * instead of drawing a track in one flat colour that reads as «this flight had
 * the same speed throughout».
 *
 * A flight whose column never moves — a hover, a series stuck at one value — has
 * `low === high`, and three stops at the same number is an expression MapLibre
 * refuses (its `interpolate` needs strictly ascending stops, and it throws
 * rather than drawing). The span is widened by a hair in that case, which paints
 * the whole track at the low end of the ramp: correct, because it IS all one
 * value.
 */
export function trackRamp(
  model: ReplayModel,
  mode: TrackColorBy,
  colors: [string, string, string],
): { ramp: TrackRamp; legend: RampLegend; column: Float32Array } | null {
  if (mode === 'time') return null;
  const spec = BY_MODE[mode];
  const column = model[spec.column];
  const domain = domainOf(column);
  if (!domain) return null;
  const [low, high] = domain;
  const span = high - low || Math.max(1e-6, Math.abs(low) * 1e-6 + 1e-6);
  return {
    ramp: { colors, stops: [low, low + span / 2, low + span] },
    legend: {
      low: low * spec.scale,
      mid: (low + span / 2) * spec.scale,
      high: (low + span) * spec.scale,
      decimals: spec.decimals,
      unit: spec.unit,
    },
    column,
  };
}

/**
 * The colour of a shape, by the active mode, as a MapLibre data expression.
 *
 * `['case', ['has', mode], …, neutral]` and not a bare `interpolate`: a feature
 * with no value for that mode would make `interpolate` read `null`, which
 * MapLibre refuses, and coalescing it to the low stop would paint «we do not
 * know» as «the slowest part of the flight». The two are different facts and the
 * panel's legend prints the second one with its words.
 *
 * It lives here and not in `FlightMap` — which is where it was written — so it
 * can be executed by `node --test`: `maplibre-gl` is reached as a TYPE only, and
 * a type import is erased, which is the same property that lets `domainOf` and
 * `trackRamp` be tested at all (see the header of `RAMP_TOKENS`).
 *
 * The stops are in the column's OWN unit and never the legend's: `RampLegend`
 * is scaled for a reader and this is compared against what the wire carries.
 */
export function trackColorExpression(
  mode: Exclude<TrackColorBy, 'time'>,
  stops: [number, number, number],
  colors: [string, string, string],
  neutral: string,
): ExpressionSpecification {
  return [
    'case',
    ['has', mode],
    [
      'interpolate',
      ['linear'],
      ['get', mode],
      stops[0],
      colors[0],
      stops[1],
      colors[1],
      stops[2],
      colors[2],
    ],
    neutral,
  ];
}
