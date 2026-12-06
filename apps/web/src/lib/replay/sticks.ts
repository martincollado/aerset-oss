// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE FOUR STICK CHANNELS, turned into two points on two squares (issue #256).
 *
 * The log carries four numbers and no layout at all: `rcAileron`, `rcElevator`,
 * `rcThrottle` and `rcRudder` are what the controller sent, and WHICH THUMB was
 * on which of them is a setting of the transmitter that never reaches the file.
 * That is the whole reason this module exists as a separate, pure thing: the
 * normalisation is a fact about the format and the layout is a preference of the
 * reader, and mixing them is how an instrument ends up lying to a left-handed
 * pilot with confidence.
 *
 * ## THE WIRE CARRIES TWO SHAPES, MEASURED, and this reads both
 *
 * `aerset_domain.djilog._SERIES` stores the four as raw `u16` and says why:
 * «stick positions raw in `u16`: they are a controller's counts (364-1684 on
 * this hardware) and converting them to a percentage here would be this module
 * deciding what a stick means». So the API serves **counts, 1024 = centre**.
 *
 * The screen's own reference record does NOT. Measured over
 * `src/fixtures/replay-sample.json` — the anonymised Mini 3 Pro of 4.323 samples
 * the replay screen was built against before the API existed — every one of the
 * four runs from **−64,453125 to +64,453125 with 0 at the centre**, in steps of
 * 0,1953125. Those are not arbitrary numbers: 64,453125 is exactly
 * `660 / 1024 × 100`, and 0,1953125 is `2 / 1024 × 100`. The fixture holds the
 * same counts already expressed as a percentage of the centre value.
 *
 * The two halves of `replay.v1` were written by two hands and `test_the_payload_
 * has_the_shape_the_SCREEN_was_built_against` crosses their SHAPE and says out
 * loud that it does not cross the values. This is a place where the values
 * differ, so an instrument that assumed either one would be wrong on half the
 * flights it is opened on — and wrong SILENTLY, drawing a plausible dot. It
 * reads both instead, and it decides per column and once per flight rather than
 * per sample: see `stickScale`.
 *
 * ## THE SIGNS, MEASURED against what the aircraft then did
 *
 * The four are normalised so that **up and right are positive**, and that is not
 * a convention picked for the drawing: it is what the reference record does.
 * Measured over the 4.323 samples, taking each channel where the pilot actually
 * moved it (|value| > 0,08 of full travel) and the aircraft's answer half a
 * second later:
 *
 * | channel    | the aircraft's answer          | r     | samples |
 * |------------|--------------------------------|-------|---------|
 * | `rcElevator` | speed along its own nose     | +0,93 | 686     |
 * | `rcAileron`  | speed to its own right       | +0,77 | 296     |
 * | `rcThrottle` | rate of climb over `height`  | +0,63 | 338     |
 * | `rcRudder`   | rate of change of `yaw`      | +0,63 | 550     |
 *
 * So elevator forward IS above the centre, and the right-hand stick pushed up
 * really is the aircraft going where its camera is pointing. `sticks.test.ts`
 * re-measures all four and fails if any of them stops behaving that way; the
 * reason it is worth a test is that all four are equally plausible upside down
 * and nothing on screen would look broken.
 *
 * One trap in that measurement is worth writing down because it is in the record
 * and not in this module: **`velocityZ` is positive DOWNWARDS** (r = −0,67
 * against the derivative of `height`), which is the same upside-down column
 * `lib/replay/analysis.ts` refuses to measure the vertical rate from. The
 * throttle is crossed against `height` for that reason.
 *
 * ## What «no data» is, and why it may not be drawn as a centred dot
 *
 * The sticks sit EXACTLY at the centre for 83,7 % to 91,6 % of the reference
 * flight, one channel to the next — a drone hovers, and a hovering pilot is not
 * touching anything. That is precisely why a record with no stick columns must
 * not fall back to a dot in the middle: it is the one drawing that a reader
 * cannot tell from a real, correct, extremely common reading. Absent is `null`
 * here, all the way out to the component, which says so in words.
 */

import type { ReplaySeries, SeriesName } from './types.ts';

/** The four columns the transmitter publishes, in the catalogue's order. */
export const STICK_CHANNELS = ['rcAileron', 'rcElevator', 'rcThrottle', 'rcRudder'] as const;
export type StickChannel = (typeof STICK_CHANNELS)[number];

/** The centre of the raw counts, which is DJI's own. See the header. */
export const COUNTS_CENTRE = 1024;
/** Full travel in counts: 1684 − 1024, and 1024 − 364. */
export const COUNTS_TRAVEL = 660;
/**
 * The floor of the transmitter's counts (`COUNTS_FLOOR` below is the SHAPE
 * threshold, a different question). Below it the value is not a deflection
 * but a hole: the sample before the RC link is up reads 0 in the real record
 * (measured in staging, 2026-09-09: one sample of 4 323, the first), and drawn
 * as a count it would be a thumb slammed to the corner for one tick.
 */
export const COUNTS_HARDWARE_FLOOR = COUNTS_CENTRE - COUNTS_TRAVEL;
/** Full travel in the fixture's centred form: `660 / 1024 × 100`. */
export const CENTRED_TRAVEL = (COUNTS_TRAVEL / COUNTS_CENTRE) * 100;

/**
 * Which of the two shapes a column is in.
 *
 * `null` is a column with nothing readable in it, which is not the same as a
 * column that is not there: a log can carry `rcThrottle` full of holes.
 */
export type StickScale = 'counts' | 'centred';

/**
 * The one number that tells the two shapes apart, and it cannot be borderline.
 *
 * The centred form is bounded by ±64,46 by construction and the counts form
 * never leaves 364…1684, so anything at all above 200 is counts and anything
 * below is centred. It is deliberately far from BOTH bands rather than halfway
 * between them: a threshold at, say, 100 would sit one rounding away from a
 * centred value.
 */
const COUNTS_FLOOR = 200;

/**
 * The shape of a column, decided ONCE over the whole column.
 *
 * Once and not per sample for a reason that is not only speed: a per-sample
 * decision would read a centred column's 0 as «centred» and a counts column's
 * 1024 as «counts» quite happily, and then read a centred +64 as centred and a
 * counts 364 as centred too — i.e. it would flip shape inside one flight. The
 * shape is a property of the producer, so it is measured like one.
 */
export function stickScale(column: readonly (number | null)[] | undefined): StickScale | null {
  if (!column) return null;
  let seen = false;
  for (const value of column) {
    if (typeof value !== 'number' || !Number.isFinite(value)) continue;
    seen = true;
    if (Math.abs(value) >= COUNTS_FLOOR) return 'counts';
  }
  return seen ? 'centred' : null;
}

/** One sample, in [−1, 1], or `null` where the log has a hole. */
export function normalise(value: number | null | undefined, scale: StickScale): number | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  if (scale === 'counts' && value < COUNTS_HARDWARE_FLOOR) return null;
  const unit =
    scale === 'counts' ? (value - COUNTS_CENTRE) / COUNTS_TRAVEL : value / CENTRED_TRAVEL;
  // Clamped rather than trusted: a transmitter trimmed past its own end stop
  // exists, and a dot outside the square reads as a bug in the drawing.
  return Math.max(-1, Math.min(1, unit));
}

/**
 * The four channels of a flight, normalised once, at FULL RATE.
 *
 * Full rate and not the chart's decimated table, which is the one every other
 * number on these screens is read from (`CursorReadout`). The chart is decimated
 * to 2 Hz because 900 pixels cannot show more, and the cursor runs at 10 Hz: for
 * a battery percentage those are the same picture, and for a thumb they are not.
 * A trail of «the last five ticks» over a 2 Hz table is one distinct position
 * repeated five times, which is the gesture erased rather than drawn.
 *
 * It costs four `Float32Array`s of the flight's length — 69 KB for the reference
 * record — built once, and after that reading a frame is four indexed loads.
 * `NaN` is the hole, like every other typed column on this screen; a channel the
 * log never carried, or carried empty, is `null` and the instrument says so.
 */
export interface StickTable {
  /** One column per channel, `NaN` where the log had nothing. */
  channels: Record<StickChannel, Float32Array | null>;
  /** True when at least one of the four came back with something in it. */
  present: boolean;
  /** What each column was read as, kept for the test and for a bug report. */
  scales: Record<StickChannel, StickScale | null>;
}

export function buildSticks(series: ReplaySeries | undefined, n: number): StickTable {
  const channels = {} as Record<StickChannel, Float32Array | null>;
  const scales = {} as Record<StickChannel, StickScale | null>;
  let present = false;
  for (const name of STICK_CHANNELS) {
    const column = series?.[name as SeriesName] as (number | null)[] | undefined;
    const scale = stickScale(column);
    scales[name] = scale;
    if (!column || scale === null) {
      channels[name] = null;
      continue;
    }
    const out = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const unit = normalise(column[i], scale);
      out[i] = unit === null ? Number.NaN : unit;
    }
    channels[name] = out;
    present = true;
  }
  return { channels, present, scales };
}

/**
 * Whether a flight has anything to put on this instrument.
 *
 * Takes the decimated chart table as well as the wire's, because the map panel
 * decides which switches to offer from the MODEL and never sees the payload —
 * and `model.ts` drops a column with no real value in it, so «the key is there»
 * already means «there is something in it».
 */
export function hasSticks(series: Partial<Record<string, unknown>> | undefined): boolean {
  if (!series) return false;
  return STICK_CHANNELS.some((name) => series[name] !== undefined);
}

/* ══════════════════════════════════════════════════════════════════════════
   THE LAYOUT, which is the reader's and never the record's
   ══════════════════════════════════════════════════════════════════════════ */

/**
 * The three ways the four channels are wired to two thumbs.
 *
 * They are a property of the TRANSMITTER and the log does not carry them, so
 * they are offered as a choice and remembered per reader (`lib/replay/view.ts`
 * and `lib/replay/analysis-view.ts`). Mode 2 is the default because it is what
 * every DJI controller ships set to and what the reference record was flown on;
 * a reader who flies mode 1 changes it once.
 *
 * The three differ in exactly two ways, and naming them is what keeps the table
 * below readable:
 *
 * - **which thumb holds the throttle**: the left one in modes 2 and 3, the right
 *   one in mode 1 (and the elevator swaps with it);
 * - **which thumb holds the rudder**: the throttle's thumb in modes 1 and 2, the
 *   other one in mode 3 (the rudder swaps with the aileron).
 */
export const STICK_MODES = ['mode1', 'mode2', 'mode3'] as const;
export type StickMode = (typeof STICK_MODES)[number];

/** What every DJI transmitter ships set to. */
export const DEFAULT_STICK_MODE: StickMode = 'mode2';

/** The two channels one thumb moves: `x` across, `y` up. */
export interface StickAxes {
  x: StickChannel;
  y: StickChannel;
}

export interface StickLayout {
  left: StickAxes;
  right: StickAxes;
}

export const STICK_LAYOUTS: Record<StickMode, StickLayout> = {
  // Elevator left, throttle right; rudder stays with the throttle's thumb.
  mode1: {
    left: { x: 'rcRudder', y: 'rcElevator' },
    right: { x: 'rcAileron', y: 'rcThrottle' },
  },
  // The default. Throttle and rudder left, elevator and aileron right.
  mode2: {
    left: { x: 'rcRudder', y: 'rcThrottle' },
    right: { x: 'rcAileron', y: 'rcElevator' },
  },
  // Mode 2 with the two horizontal channels swapped.
  mode3: {
    left: { x: 'rcAileron', y: 'rcThrottle' },
    right: { x: 'rcRudder', y: 'rcElevator' },
  },
};

/** A stored or hand-typed value, checked against what exists today. */
export function readStickMode(value: unknown, fallback: StickMode = DEFAULT_STICK_MODE): StickMode {
  return typeof value === 'string' && (STICK_MODES as readonly string[]).includes(value)
    ? (value as StickMode)
    : fallback;
}

/** Where one thumb is at one sample: each axis in [−1, 1], or `null`. */
export interface StickPoint {
  x: number | null;
  y: number | null;
}

/**
 * The two points at one sample, under one layout.
 *
 * A single axis can be `null` on its own, and it is drawn as such: a controller
 * whose throttle column is missing and whose rudder is not is a real record, and
 * moving the dot only sideways says more than refusing to draw it.
 */
export function stickPoints(
  table: StickTable,
  index: number,
  mode: StickMode,
): { left: StickPoint; right: StickPoint } {
  const layout = STICK_LAYOUTS[mode];
  const read = (channel: StickChannel): number | null => {
    const column = table.channels[channel];
    if (!column || index < 0 || index >= column.length) return null;
    const value = column[index];
    return Number.isNaN(value) ? null : value;
  };
  return {
    left: { x: read(layout.left.x), y: read(layout.left.y) },
    right: { x: read(layout.right.x), y: read(layout.right.y) },
  };
}
