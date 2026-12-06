// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHAT THE WHOLE RECORD SAYS, measured once — the figures the header did not
 * have (issue #254, «¿no nos faltan métricas?»).
 *
 * The header of the replay prints eleven figures and every one of them comes off
 * the `flights` row or off `_flight_header`. This module is the other half: the
 * figures that are IN the record, that nobody had asked the series for, and that
 * an operator or somebody investigating a flight looks at first. They are worked
 * out in the browser from the payload the page already downloaded, so none of
 * them costs a column, a migration or a byte on the wire.
 *
 * ## Every figure here was MEASURED on the reference record before being written
 *
 * `src/fixtures/replay-sample.json`, a real Mini 3 Pro flight of 4.323 samples.
 * That is not a formality: three of the candidates in the issue's list did not
 * survive the measurement, and the reasons are the whole value of this file.
 *
 * ### 1 · There is no «señal RC mínima», and there must not be one
 *
 * `rcDownlink` is published about ONCE A SECOND and the nine samples in between
 * read **0, not null**. `djilog` composes `rcSignal` as `min(uplink, downlink)`,
 * so on the reference record 3.771 of 4.323 samples — 87 % of the flight — read
 * «0 %» on a link that was never in trouble. A «señal RC mínima: 0 %» taken off
 * that column would be a number that sounds aeronautical without being one,
 * which is the rule ADR-026 states about the altitude, in another column.
 *
 * The same measurement kills «pérdidas de enlace» counted from the series: the
 * zero stretches are 262 of them. What IS honest is the parser's own event —
 * `djilog._frame_events` writes a `link_loss` only when BOTH directions read
 * zero, precisely because one of the two at zero is normal for a moment — so
 * that is what `linkLoss` counts. On the reference record the answer is zero
 * losses, and zero is a real answer.
 *
 * ### 2 · The vertical speed is measured over the HEIGHT, not over `velocityZ`
 *
 * The log's `zSpeed` is positive DOWNWARDS. Measured over the reference record:
 * of the 279 windows where the height moved more than 0,3 m/s, only 12 % carry
 * the same sign as the change in height. So a figure labelled «ascenso máximo»
 * taken straight off `velocityZ` would be the descent, upside down, with nothing
 * anywhere saying so.
 *
 * `charts.ts` draws that column with its sign untouched on purpose — the log's
 * own convention is what the aircraft published, and rewriting it there would
 * put the screen and the CSV export at odds. A FIGURE is a different thing from
 * a line: it carries a word, and the word has to be true. So the rate is
 * differenced out of `height`, which is metres above the take-off point and has
 * no convention to get wrong, over a ONE SECOND window: the column has 0,1 m of
 * resolution, so a sample-to-sample difference at 10 Hz quantises to 1 m/s steps
 * and would report a climb of 3 m/s for a hover.
 *
 * ### 3 · «Vuelta a casa» is asked of the event stream in two places
 *
 * `goHomeStatus` is the specific one and it carries the CAUSE; `flycState` only
 * says the aircraft is in `GoHome`. The reference record has the second and not
 * the first — the mode goes to `GoHome` at 6:38 and there is no `rth` event at
 * all — so counting only `rth` would answer «0» about a flight that plainly went
 * home. The two are read in that order and never added together: they are two
 * spellings of one episode, not two episodes.
 *
 * ## What this module never says
 *
 * Not one figure here is a verdict (#223). It counts what the record recorded
 * and names its own gaps: a figure that cannot be measured comes back `null`,
 * which the screen paints as the dash, and never as a zero.
 */

import type { ReplayModel } from './model.ts';
import type { ReplayEvent, ReplayPayload, ReplaySeries } from './types.ts';

/**
 * The vertical rate, in metres per second, both ways round.
 *
 * Both are POSITIVE magnitudes and the direction is in the name: a descent of
 * «-1,7 m/s» beside a climb of «2,7 m/s» asks the reader to work out a sign
 * convention on a screen whose whole point is not having to.
 */
export interface VerticalRates {
  climbMs: number | null;
  descentMs: number | null;
}

/** The link, counted from the events and never from the series. See the header. */
export interface LinkLosses {
  count: number;
  /** Total milliseconds between each loss and its recovery. */
  totalMs: number;
  /** True when a loss never got its `link_restored`, i.e. the record ends inside
   *  one. The screen says so rather than printing a duration that ran out with
   *  the file. */
  openAtTheEnd: boolean;
}

/** How many times the aircraft went home, and what the record called it. */
export interface GoHomeEpisodes {
  count: number;
  /** The DJI codes, in order, deduplicated. `GoHomeStatus` when the record
   *  carried it, otherwise the flight mode. The screen looks them up in the
   *  catalogue and prints an unknown one raw. */
  causes: string[];
  /** Which of the two readings answered. The screen does not print this; it is
   *  here so a test can pin which half fired. */
  from: 'go_home_status' | 'flight_mode' | 'none';
}

/** How long the aircraft spent in one flight mode. */
export interface ModeShare {
  code: string;
  ms: number;
}

/** Everything this module measures, in one object. */
export interface RecordFigures {
  /** The worst fix of the flight. `null` when the record carried no satellite
   *  count at all. */
  minSatellites: number | null;
  /** Degrees Celsius, the pack's own reading. */
  maxBatteryTempC: number | null;
  vertical: VerticalRates;
  linkLoss: LinkLosses;
  /** Events the record itself marked `serious` — DJI's word, not ours. */
  seriousCount: number;
  goHome: GoHomeEpisodes;
  /** Metres, the greatest measured distance to the CONTROLLER. `null` on every
   *  flight that carries no pilot series, which is the normal case and is also
   *  what a colleague who may not see it gets. */
  maxPilotDistanceM: number | null;
  /** Every mode the record went through, longest first. */
  modes: ModeShare[];
}

/** The flight modes that ARE a return to home. Two and not one: the parser
 *  emits whichever the firmware wrote. */
const GO_HOME_MODES = new Set(['GoHome', 'AutoGoHome']);

/** How wide the window the vertical rate is differenced over, in seconds. One,
 *  and the header says why. */
const RATE_WINDOW_S = 1;

/** The widest a window may stretch before it stops being a rate. A record skips
 *  whole seconds where the link went, and a difference taken across a 90-second
 *  hole is not a vertical speed, it is an average of a gap. */
const RATE_WINDOW_LIMIT_S = 2 * RATE_WINDOW_S;

function lowest(column: (number | null)[] | undefined): number | null {
  if (!column) return null;
  let best: number | null = null;
  for (const value of column) {
    if (typeof value !== 'number' || !Number.isFinite(value)) continue;
    if (best === null || value < best) best = value;
  }
  return best;
}

function highest(column: (number | null)[] | undefined): number | null {
  if (!column) return null;
  let best: number | null = null;
  for (const value of column) {
    if (typeof value !== 'number' || !Number.isFinite(value)) continue;
    if (best === null || value > best) best = value;
  }
  return best;
}

/**
 * The steepest climb and the steepest descent, out of the height column.
 *
 * Read the header before changing this to `velocityZ`: it was measured and it is
 * upside down.
 */
export function verticalRates(tMs: ArrayLike<number>, height: ArrayLike<number>): VerticalRates {
  const n = Math.min(tMs.length, height.length);
  let climb: number | null = null;
  let descent: number | null = null;
  if (n < 2) return { climbMs: null, descentMs: null };

  // The window is found by walking a second pointer forward rather than by
  // assuming a period: a log is not evenly spaced, which is the same reason
  // `indexAt` is a search and not an arithmetic index.
  let head = 0;
  for (let tail = 0; tail < n; tail++) {
    while (head < n && (tMs[head] - tMs[tail]) / 1000 < RATE_WINDOW_S) head++;
    if (head >= n) break;
    const seconds = (tMs[head] - tMs[tail]) / 1000;
    if (seconds <= 0 || seconds > RATE_WINDOW_LIMIT_S) continue;
    const from = height[tail];
    const to = height[head];
    if (!Number.isFinite(from) || !Number.isFinite(to)) continue;
    const rate = (to - from) / seconds;
    if (climb === null || rate > climb) climb = rate;
    if (descent === null || rate < descent) descent = rate;
  }
  return {
    climbMs: climb !== null && climb > 0 ? climb : null,
    descentMs: descent !== null && descent < 0 ? -descent : null,
  };
}

/**
 * The link, from the events.
 *
 * A `link_restored` with no loss open before it is ignored rather than counted:
 * the record can begin already recovered, and inventing a loss to pair it with
 * would put a number on a stretch nobody measured.
 */
export function linkLosses(events: readonly ReplayEvent[], durationMs: number): LinkLosses {
  let count = 0;
  let totalMs = 0;
  let openedAt: number | null = null;
  for (const event of events) {
    if (event.kind === 'link_loss') {
      if (openedAt === null) {
        openedAt = event.t_ms;
        count++;
      }
    } else if (event.kind === 'link_restored' && openedAt !== null) {
      totalMs += Math.max(0, event.t_ms - openedAt);
      openedAt = null;
    }
  }
  if (openedAt !== null) totalMs += Math.max(0, durationMs - openedAt);
  return { count, totalMs, openAtTheEnd: openedAt !== null };
}

/** The returns home, asked of `goHomeStatus` first and of the mode second. */
export function goHomeEpisodes(events: readonly ReplayEvent[]): GoHomeEpisodes {
  const specific = events.filter((event) => event.kind === 'rth');
  if (specific.length > 0) {
    return {
      count: specific.length,
      causes: [...new Set(specific.map((event) => event.code ?? '').filter(Boolean))],
      from: 'go_home_status',
    };
  }
  const coarse = events.filter(
    (event) => event.kind === 'flight_mode' && event.code !== null && GO_HOME_MODES.has(event.code),
  );
  if (coarse.length === 0) return { count: 0, causes: [], from: 'none' };
  return {
    count: coarse.length,
    causes: [...new Set(coarse.map((event) => event.code ?? '').filter(Boolean))],
    from: 'flight_mode',
  };
}

/**
 * How long each mode lasted, longest first.
 *
 * The last sample contributes nothing, because a mode is the stretch BETWEEN two
 * samples: charging the final instant to whatever mode it was in would add one
 * sample period out of nowhere to the mode the flight happened to end in.
 */
export function modeShares(model: ReplayModel): ModeShare[] {
  const total = new Map<string, number>();
  for (let i = 0; i < model.n - 1; i++) {
    const code = model.modeCode(i);
    if (!code) continue;
    total.set(code, (total.get(code) ?? 0) + (model.tMs[i + 1] - model.tMs[i]));
  }
  return [...total.entries()]
    .map(([code, ms]) => ({ code, ms }))
    .sort((a, b) => b.ms - a.ms || a.code.localeCompare(b.code));
}

/**
 * Every figure, in one pass each.
 *
 * It takes BOTH the payload and the model because they hold different halves at
 * different rates: the model's typed arrays are the full-rate columns the map
 * scrubs, and the ones this needs — satellites, the pack's temperature — are
 * only in the payload. Reading them off `model.chart.series` instead would be
 * reading a column DECIMATED to 2 Hz, and a minimum taken from every fifth
 * sample is not a minimum; the dip is exactly what the stride throws away.
 */
export function measure(payload: ReplayPayload, model: ReplayModel): RecordFigures {
  const series: ReplaySeries = payload.series ?? {};
  let maxPilotDistanceM: number | null = null;
  if (model.pilotDistance) {
    for (const value of model.pilotDistance) {
      if (!Number.isFinite(value)) continue;
      if (maxPilotDistanceM === null || value > maxPilotDistanceM) maxPilotDistanceM = value;
    }
  }
  return {
    minSatellites: lowest(series.satellites),
    maxBatteryTempC: highest(series.batteryTemp),
    vertical: verticalRates(model.tMs, model.height),
    linkLoss: linkLosses(model.events, model.durationMs),
    seriousCount: model.events.filter((event) => event.severity === 'serious').length,
    goHome: goHomeEpisodes(model.events),
    maxPilotDistanceM,
    modes: modeShares(model),
  };
}

/* ── Taking a stretch out ──────────────────────────────────────────────────── */

/**
 * The columns that never leave in a file.
 *
 * `isPhoto` and `isVideo` are flags and they DO leave — they are what say which
 * second of the flight a frame belongs to. What is not here, and cannot be, is
 * the pilot's own position: it is not part of `payload.series` at all
 * (`ReplayPayload.pilot` is its own object), so this exporter cannot reach it
 * even by accident. That is the shape #243 asked for — out of every export —
 * expressed as a type rather than as a filter somebody has to remember.
 */

/**
 * The stretch on screen, as a CSV, built in the browser.
 *
 * **It does not duplicate the API's exporter and it is not meant to.**
 * `GET /v1/flights/{id}/export.csv` takes no range, so asking it for a stretch
 * would mean a new query parameter, a second code path through
 * `flight_export.py` and a second answer to «what is a flight's CSV» — for data
 * this browser already has in full, at full rate, in memory. What leaves here is
 * the same samples the charts are drawn from, cut at the two edges of the zoom.
 *
 * The separator is a comma and the decimal point is a POINT, in every language.
 * That is not the #178 rule being broken, it is the other side of it: #178 is
 * about the numbers a PERSON reads and writes in a form, and this file is read
 * by a spreadsheet and by whatever the investigation runs it through. A figure
 * on screen takes the reader's convention; a machine-readable file takes the
 * one convention a machine can parse.
 */
export function rangeCsv(
  payload: ReplayPayload,
  model: ReplayModel,
  fromMs: number,
  toMs: number,
): string {
  const series: ReplaySeries = payload.series ?? {};
  const columns = (Object.keys(series) as (keyof ReplaySeries)[]).filter((name) =>
    Array.isArray(series[name]),
  );
  const head = ['t_ms', 'lat', 'lon', ...columns];
  const lines = [head.join(',')];

  for (let i = 0; i < model.n; i++) {
    const t = model.tMs[i];
    if (t < fromMs || t > toMs) continue;
    const row: string[] = [String(t), cell(model.lat[i]), cell(model.lon[i])];
    for (const name of columns) {
      row.push(cell((series[name] as (number | boolean | null)[])[i]));
    }
    lines.push(row.join(','));
  }
  // A trailing newline, because a file whose last line has none is a file some
  // readers hand back one row short.
  return `${lines.join('\n')}\n`;
}

/** One value, as a CSV cell. A hole is EMPTY and never a zero — same rule as the
 *  charts, one format down: a battery current written as 0 is a fault invented
 *  by the exporter. */
function cell(value: number | boolean | null | undefined): string {
  if (typeof value === 'boolean') return value ? '1' : '0';
  if (typeof value !== 'number' || !Number.isFinite(value)) return '';
  // Six decimals covers a coordinate to about a tenth of a metre and leaves
  // every other column untouched; `toString` alone emits `1.7000000476837158`
  // for a float32, which is precision the record never had.
  return String(Math.round(value * 1e6) / 1e6);
}

/**
 * What the file is called: `2022-10-03-vuelo-1f2e3d4c-06m12s-07m04s.csv`.
 *
 * The first three pieces are EXACTLY the shape `flight_export.filename` already
 * writes for the whole flight — date first so a downloads folder sorts itself,
 * then the head of the id so two flights of one day do not overwrite each other
 * — with the stretch appended. A studio's two export routes producing two
 * different naming schemes is two things to recognise in one folder, and the
 * stretch has to be visible without opening the file.
 */
export function rangeFilename(
  flownOn: string,
  flightId: string,
  fromMs: number,
  toMs: number,
): string {
  const stamp = (ms: number) => {
    const total = Math.max(0, Math.round(ms / 1000));
    return `${String(Math.floor(total / 60)).padStart(2, '0')}m${String(total % 60).padStart(2, '0')}s`;
  };
  return `${flownOn}-vuelo-${flightId.slice(0, 8)}-${stamp(fromMs)}-${stamp(toMs)}.csv`;
}
