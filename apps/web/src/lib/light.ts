// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The geometry of «La luz del día» (issue #279): which compass point an angle
 * is, where a sun sample lands on the plan-view drawing, which rows of the day
 * the slot's table prints, and which of the day's hours a storyboard frame is
 * about. NO imports on purpose, so `node --test` runs it without a bundler —
 * the shape of `citations.ts` — and so the storyboard island can import it
 * without dragging anything into the browser.
 *
 * NOTHING ASTRONOMICAL IS COMPUTED HERE. Every hour and every angle arrives
 * from `GET /v1/geo/light`, which runs `aerset_domain.solar` on the API: a
 * second solar model in the browser would be a second opinion about the same
 * sky, which is the failure the weather panel's header already forbids.
 */

/** The minimal shape of a sample this module reads (`api.ts::SunSample`). */
export interface Sample {
  time: string;
  elevation_deg: number;
  azimuth_deg: number;
}

/** The index of the nearest of eight compass points, clockwise from north. */
export function compassIndex(azimuthDeg: number): number {
  const normal = ((azimuthDeg % 360) + 360) % 360;
  return Math.round(normal / 45) % 8;
}

/**
 * Where a sample lands on a plan view of the sky: north up, the zenith at the
 * centre and the horizon on the circle of `radius`. The distance from the
 * centre is linear in ZENITH angle, so 45° of elevation sits half way out.
 * `null` below the horizon: nothing is drawn there.
 */
export function project(
  sample: Pick<Sample, 'elevation_deg' | 'azimuth_deg'>,
  centre: number,
  radius: number,
): { x: number; y: number } | null {
  if (sample.elevation_deg <= 0) return null;
  const r = (radius * (90 - Math.min(sample.elevation_deg, 90))) / 90;
  const a = (sample.azimuth_deg * Math.PI) / 180;
  return { x: centre + r * Math.sin(a), y: centre - r * Math.cos(a) };
}

/** A point `length` from the centre towards `azimuthDeg`: the shadow's arrow. */
export function towards(
  azimuthDeg: number,
  length: number,
  centre: number,
): { x: number; y: number } {
  const a = (azimuthDeg * Math.PI) / 180;
  return { x: centre + length * Math.sin(a), y: centre - length * Math.cos(a) };
}

/** The most rows the slot's table prints at the samples' own cadence. */
export const MAX_DENSE_ROWS = 13;

/**
 * The rows of the slot's table.
 *
 * A short slot is printed whole, every fifteen minutes. A long one keeps its
 * first and last sample and the ones on the hour in between: forty rows for a
 * ten-hour day is a table nobody reads, and the two ends are what bound the
 * slot. With no slot, the lit hours on the hour.
 */
export function tableRows<T extends Sample>(samples: T[], isSlot: boolean): T[] {
  if (!isSlot) return samples.filter((s) => s.elevation_deg > 0 && s.time.endsWith(':00'));
  if (samples.length <= MAX_DENSE_ROWS) return samples;
  return samples.filter((s, i) => i === 0 || i === samples.length - 1 || s.time.endsWith(':00'));
}

/** The sample in the middle of a list, or `null` for an empty one. */
export function middle<T>(samples: T[]): T | null {
  return samples.length === 0 ? null : (samples[Math.floor((samples.length - 1) / 2)] ?? null);
}

/**
 * Which of the day's hours a storyboard frame is about, keyed by its
 * `time_of_day` slug (`aerset_domain.storyboard.TIMES_OF_DAY`).
 *
 * The slugs are the storyboard's own vocabulary and nothing is guessed beyond
 * them: a slug this table does not know shows the sunrise and the sunset, which
 * is true of any day and claims nothing about the frame.
 */
export type LightPart =
  | 'morningBlue'
  | 'morningGolden'
  | 'sunrise'
  | 'sunset'
  | 'eveningGolden'
  | 'eveningBlue'
  | 'civilDusk'
  | 'bothGolden';

export const PARTS_BY_TIME_OF_DAY: Record<string, LightPart[]> = {
  amanecer: ['morningBlue', 'sunrise', 'morningGolden'],
  hora_dorada: ['bothGolden'],
  atardecer: ['eveningGolden', 'sunset', 'eveningBlue'],
  noche: ['civilDusk'],
};

export const DEFAULT_PARTS: LightPart[] = ['sunrise', 'sunset'];

export function partsFor(timeOfDay: string | null | undefined): LightPart[] {
  return (timeOfDay && PARTS_BY_TIME_OF_DAY[timeOfDay]) || DEFAULT_PARTS;
}

/** What a storyboard frame reads of its shoot's day (`api.ts::DayLight`). */
export interface FrameLight {
  sunrise: string | null;
  sunset: string | null;
  civil_dusk: string | null;
  golden_hours: { start: string; end: string; part: 'morning' | 'evening' }[];
  blue_hours: { start: string; end: string; part: 'morning' | 'evening' }[];
}

/** The words around the hours (`BoardMessages['light']`), handed down. */
export interface FrameLightWords {
  label: string;
  golden: string;
  blue: string;
  sunrise: string;
  sunset: string;
  civilDusk: string;
  and: string;
}

/**
 * The one line under a storyboard frame: «Luz ese día · dorada 19:33–20:28 ·
 * puesta 20:11 · azul 20:28–20:40». `null` when the shoot's day has none of the
 * hours this frame is about — nothing is written rather than a label with no
 * figure behind it.
 */
export function frameLightLine(
  timeOfDay: string | null | undefined,
  light: FrameLight,
  words: FrameLightWords,
): string | null {
  const span = (i: { start: string; end: string }) => `${i.start}–${i.end}`;
  const of = (list: FrameLight['golden_hours'], part: 'morning' | 'evening') =>
    list.find((i) => i.part === part) ?? null;
  const pieces: string[] = [];
  for (const piece of partsFor(timeOfDay)) {
    let text: string | null = null;
    if (piece === 'bothGolden' && light.golden_hours.length > 0) {
      text = `${words.golden} ${light.golden_hours.map(span).join(` ${words.and} `)}`;
    } else if (piece === 'morningGolden' || piece === 'eveningGolden') {
      const i = of(light.golden_hours, piece === 'morningGolden' ? 'morning' : 'evening');
      text = i ? `${words.golden} ${span(i)}` : null;
    } else if (piece === 'morningBlue' || piece === 'eveningBlue') {
      const i = of(light.blue_hours, piece === 'morningBlue' ? 'morning' : 'evening');
      text = i ? `${words.blue} ${span(i)}` : null;
    } else if (piece === 'sunrise' && light.sunrise) {
      text = `${words.sunrise} ${light.sunrise}`;
    } else if (piece === 'sunset' && light.sunset) {
      text = `${words.sunset} ${light.sunset}`;
    } else if (piece === 'civilDusk' && light.civil_dusk) {
      text = `${words.civilDusk} ${light.civil_dusk}`;
    }
    if (text) pieces.push(text);
  }
  return pieces.length === 0 ? null : [words.label, ...pieces].join(' · ');
}

/* ── The day at a glance (#338) ─────────────────────────────────────────────
 *
 * The owner, 2026-09-30: «La luz del día» did not read — a table of hours and a
 * compass. What reads is ONE bar of the day, from before the dawn to after the
 * dusk, with the blue and golden hours painted and the shoot's slot marked, and
 * three sentences under it. Everything below is LAYOUT over hours the API
 * already served (`GET /v1/geo/light`): positions in percent, and which served
 * sample to quote. No angle is computed here.
 */

/** Minutes after local midnight of an `HH:MM`. */
export function minutesOf(hhmm: string): number {
  const [h, m] = hhmm.split(':').map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
}

export interface BarInterval {
  start: string;
  end: string;
  part: 'morning' | 'evening';
}

/** What the bar reads of the day (`api.ts::DayLight`). */
export interface BarDay {
  sunrise: string | null;
  sunset: string | null;
  civil_dawn: string | null;
  civil_dusk: string | null;
  golden_hours: BarInterval[];
  blue_hours: BarInterval[];
  window: { start: string; end: string } | null;
}

export type BarKind = 'night' | 'day' | 'golden' | 'blue';

export interface BarSegment {
  kind: BarKind;
  /** Percent of the bar, from its left edge. */
  left: number;
  width: number;
  start: string;
  end: string;
}

export interface DayBar {
  /** The bar's two ends, minutes after midnight. */
  from: number;
  to: number;
  /** In PAINT order: the night underneath, then the day, the golden, the blue. */
  segments: BarSegment[];
  slot: { left: number; width: number; start: string; end: string } | null;
  ticks: { label: string; left: number }[];
}

const hhmmOf = (minutes: number) =>
  `${String(Math.floor(minutes / 60) % 24).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;

/**
 * The bar of the day: from an hour before the first light the API names (the
 * morning blue hour, else the civil dawn, else the sunrise) to an hour after
 * the last, widened to hold the slot, on whole hours. `null` without a sunrise
 * or a sunset — there is no day to draw, and an empty bar would read as night.
 */
export function dayBar(day: BarDay): DayBar | null {
  if (!day.sunrise || !day.sunset) return null;
  const morningBlue = day.blue_hours.find((i) => i.part === 'morning');
  const eveningBlue = day.blue_hours.find((i) => i.part === 'evening');
  const first = minutesOf(morningBlue?.start ?? day.civil_dawn ?? day.sunrise);
  const last = minutesOf(eveningBlue?.end ?? day.civil_dusk ?? day.sunset);
  const slotStart = day.window ? minutesOf(day.window.start) : null;
  // A slot that crosses midnight keeps what falls on this day (the API's rule).
  const slotEnd =
    day.window && slotStart != null
      ? minutesOf(day.window.end) > slotStart
        ? minutesOf(day.window.end)
        : 24 * 60
      : null;
  const from = Math.max(0, Math.floor((Math.min(first, slotStart ?? first) - 60) / 60) * 60);
  const to = Math.min(24 * 60, Math.ceil((Math.max(last, slotEnd ?? last) + 60) / 60) * 60);
  const span = to - from;
  const pct = (m: number) => ((Math.min(Math.max(m, from), to) - from) / span) * 100;
  const seg = (kind: BarKind, start: number, end: number): BarSegment => ({
    kind,
    left: pct(start),
    width: pct(end) - pct(start),
    start: hhmmOf(start),
    end: hhmmOf(end),
  });
  const segments: BarSegment[] = [
    seg('night', from, to),
    seg('day', minutesOf(day.sunrise), minutesOf(day.sunset)),
    ...day.golden_hours.map((i) => seg('golden', minutesOf(i.start), minutesOf(i.end))),
    ...day.blue_hours.map((i) => seg('blue', minutesOf(i.start), minutesOf(i.end))),
  ].filter((s) => s.width > 0);
  const step = span > 16 * 60 ? 180 : 120;
  const ticks: DayBar['ticks'] = [];
  for (let m = Math.ceil(from / step) * step; m <= to; m += step) {
    ticks.push({ label: hhmmOf(m), left: pct(m) });
  }
  const slot =
    slotStart != null && slotEnd != null && day.window
      ? {
          left: pct(slotStart),
          width: Math.max(pct(slotEnd) - pct(slotStart), 0.6),
          start: day.window.start,
          end: day.window.end,
        }
      : null;
  return { from, to, segments, slot, ticks };
}

/** A served sample, as the sentences read it. */
export interface SaysSample {
  time: string;
  elevation_deg: number;
  shadow_ratio: number | null;
}

export interface SaysDay {
  sunrise: string | null;
  sunset: string | null;
  solar_noon: string | null;
  noon_elevation_deg: number | null;
  golden_hours: BarInterval[];
  samples: SaysSample[];
  window: { start: string; end: string; samples: SaysSample[] } | null;
}

/** What the sun does in the slot, as a shape the screen words. */
export type SunSays =
  | { kind: 'descends' | 'rises'; from: number; to: number }
  | { kind: 'steady'; at: number }
  | { kind: 'sets'; from: number; at: string | null }
  | { kind: 'comesUp'; at: string | null; to: number }
  | { kind: 'below' }
  | { kind: 'noon'; at: string | null; elevation: number | null };

export type ShadowSays =
  | { kind: 'range'; min: number; max: number }
  | { kind: 'one'; ratio: number }
  | { kind: 'none' }
  | { kind: 'noon'; ratio: number };

export type GoldenSays =
  | { kind: 'morning' | 'evening'; start: string; end: string }
  | { kind: 'none' };

export interface LightSays {
  sun: SunSays;
  shadows: ShadowSays;
  golden: GoldenSays;
}

/**
 * The three sentences under the bar, as shapes: where the sun goes during the
 * slot (its FIRST and LAST served sample), how long the shadows are during it
 * (the served ratios of the lit samples), and the golden hour of the half of
 * the day the slot is in. Without a slot: the sun and the shadow at solar noon
 * (the served sample nearest to it) and the evening's golden hour.
 */
export function lightSays(day: SaysDay): LightSays {
  const slot = day.window && day.window.samples.length > 0 ? day.window : null;
  let sun: SunSays;
  let shadows: ShadowSays;
  if (slot) {
    const a = slot.samples[0].elevation_deg;
    const b = slot.samples[slot.samples.length - 1].elevation_deg;
    sun =
      a <= 0 && b <= 0
        ? { kind: 'below' }
        : a > 0 && b <= 0
          ? { kind: 'sets', from: a, at: day.sunset }
          : a <= 0 && b > 0
            ? { kind: 'comesUp', at: day.sunrise, to: b }
            : Math.abs(a - b) < 1
              ? { kind: 'steady', at: (a + b) / 2 }
              : { kind: a > b ? 'descends' : 'rises', from: a, to: b };
    const ratios = slot.samples
      .filter((s) => s.elevation_deg > 0 && s.shadow_ratio != null)
      .map((s) => s.shadow_ratio as number);
    shadows =
      ratios.length === 0
        ? { kind: 'none' }
        : Math.max(...ratios) - Math.min(...ratios) < 0.1
          ? { kind: 'one', ratio: ratios[0] }
          : { kind: 'range', min: Math.min(...ratios), max: Math.max(...ratios) };
  } else {
    sun = { kind: 'noon', at: day.solar_noon, elevation: day.noon_elevation_deg };
    const noon = day.solar_noon ? minutesOf(day.solar_noon) : 12 * 60;
    const nearest = [...day.samples]
      .filter((s) => s.shadow_ratio != null && s.elevation_deg > 0)
      .sort((x, y) => Math.abs(minutesOf(x.time) - noon) - Math.abs(minutesOf(y.time) - noon))[0];
    shadows = nearest ? { kind: 'noon', ratio: nearest.shadow_ratio as number } : { kind: 'none' };
  }
  const noon = day.solar_noon ? minutesOf(day.solar_noon) : 12 * 60;
  const middleOfSlot = slot
    ? (minutesOf(slot.start) + Math.max(minutesOf(slot.end), minutesOf(slot.start))) / 2
    : null;
  const part: 'morning' | 'evening' =
    middleOfSlot != null && middleOfSlot < noon ? 'morning' : 'evening';
  const pick =
    day.golden_hours.find((i) => i.part === part) ?? day.golden_hours.find((i) => i.part !== part);
  const golden: GoldenSays = pick
    ? { kind: pick.part, start: pick.start, end: pick.end }
    : { kind: 'none' };
  return { sun, shadows, golden };
}
