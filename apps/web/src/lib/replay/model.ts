// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The wire, turned ONCE into what the screen actually reads.
 *
 * Everything expensive happens here and happens exactly once per flight: the
 * columns become typed arrays, the chart data is decimated, the track is
 * decimated a second time for the map, the curtain's segments are precomputed
 * and the pilot's distance is measured sample by sample. After that, scrubbing
 * is indexed reads and nothing else — no allocation, no parsing, no `map()` in
 * the hot path.
 *
 * ## The two decimations, and why they are two
 *
 * The budget in issue #243 names them apart: **charts at 2 Hz, cursor at 10 Hz**.
 * They are not the same number because they answer different questions.
 *
 * - A chart is ~900 pixels wide and the flight is 432 seconds, so a point every
 *   half second is already two samples per pixel. Drawing all 4.323 would paint
 *   the same pixels five times over: measured at 4,3 ms per chart against 1,1 ms
 *   decimated, and there are five charts on screen.
 * - The cursor moves the aircraft on the map, and there ten samples a second is
 *   the difference between flying and teleporting. It costs nothing: it is one
 *   `setLngLat` and one `setData` of a four-point polygon.
 *
 * The decimation is a STRIDE and not an average. An average would smooth away
 * exactly what somebody opens this screen to find — the spike, the drop-out, the
 * one second the link fell — and a replay that hides the incident is worse than
 * no replay. The stride keeps real samples; the reader can always step to the
 * exact one with the arrow keys, which read the full-rate arrays.
 *
 * ## `NaN` for the map, `null` for the charts
 *
 * A typed array cannot hold `null`, so the map's columns carry `NaN` for a hole
 * and every reader checks `Number.isFinite`. The charts keep plain arrays with
 * their `null`s intact, because uPlot draws a GAP for a null and a line through
 * zero for a zero — see `types.ts`.
 */

import { distanceM } from './geo.ts';
import { type CardFile, cardFiles, type FlightMedia, readMedia } from './media.ts';
import { type PhotoMark, photoPulses, resolvePhotos } from './photos.ts';
import type {
  ChartSeriesName,
  ReplayEvent,
  ReplayFlight,
  ReplayPayload,
  ReplaySeries,
  SeriesName,
} from './types.ts';
import { REPLAY_CONTRACT } from './types.ts';

/** How many points the CHART wants per second. */
const CHART_HZ = 2;
/** How many vertices the map's track line is allowed. Above this the line is
 *  redrawn on every scrub for pixels that are already covered. */
const TRACK_VERTICES = 1400;
/** How many segments the height curtain is built from. Each one is a quad, and
 *  a quad is four vertices MapLibre re-tessellates whenever the cursor splits
 *  the ribbon in two. Measured: 350 rebuilds in well under a millisecond. */
const CURTAIN_SEGMENTS = 350;

export interface ChartData {
  /** Seconds from take-off — uPlot's x axis. */
  tSec: number[];
  /** For each decimated point, its index in the FULL arrays. That is what makes
   *  a hover on a chart able to move the aircraft to the real sample. */
  source: Int32Array;
  /** One entry per column the payload carried, plus the derived ones. Absent
   *  columns are not here at all, which is how a chart knows to say «no traía
   *  esta serie». */
  series: Partial<Record<ChartSeriesName, (number | null)[]>>;
}

/** One segment of the height curtain, precomputed. */
export interface CurtainSegment {
  /** `[[lon, lat], [lon, lat]]`, the segment's two ends. */
  a: [number, number];
  b: [number, number];
  /** Metres above the TAKE-OFF point at the segment's far end. */
  h: number;
  /** Milliseconds at the segment's far end — what the cursor is compared to. */
  t: number;
}

export interface ReplayModel {
  flight: ReplayFlight;
  sampleHz: number;
  n: number;
  durationMs: number;
  tMs: Int32Array;
  lat: Float64Array;
  lon: Float64Array;
  /** Metres above the TAKE-OFF point. Never above sea level (ADR-026). */
  height: Float32Array;
  speed: Float32Array;
  battery: Float32Array;
  yaw: Float32Array;
  /** The airframe's attitude in the log's degrees (nose up and right side down
   *  positive — measured, see `lib/aircraft3d/attitude.ts`). `NaN` where the
   *  log did not carry it. */
  pitch: Float32Array;
  roll: Float32Array;
  /** Whether ANY sample carries an attitude: what the 3D panel is gated on. */
  hasAttitude: boolean;
  gimbalYaw: Float32Array;
  gimbalPitch: Float32Array;
  /** Metres from the aircraft to the HOME point, per sample. */
  homeDistance: Float32Array | null;
  /** Metres from the aircraft to the PILOT, per sample. Null when the flight
   *  carries no pilot series — which is the normal case. */
  pilotDistance: Float32Array | null;
  pilot: { lat: Float64Array; lon: Float64Array } | null;
  home: { lat: number; lon: number } | null;
  /** The flight mode's CODE per sample, resolved through the payload's table. */
  modeCode: (i: number) => string;
  events: ReplayEvent[];
  /**
   * The embedded JPEGs, with their moment already worked out (#246).
   *
   * Resolved HERE and not at each of the three places that draw them — the map's
   * marks, the strip under the cursor and the viewer — because the resolution
   * reads the `isPhoto` column at FULL rate, which is a walk of 4.323 samples,
   * and because three readers working the same moment out apart is three
   * chances to disagree about which photo is which.
   */
  photos: PhotoMark[];
  /**
   * The shutter presses and the recording stretches the RECORD marked, whether
   * or not any picture came with them (`lib/replay/media.ts`). Resolved here,
   * once, for the same reason as `photos`: the ruler, the scrubber and the 3D
   * view draw the same list and must agree on which shot is which.
   */
  media: FlightMedia;
  chart: ChartData;
  /** The track, decimated for drawing, as `[lon, lat]` pairs. */
  track: [number, number][];
  /** For each track vertex, the millisecond it happened — so the line can be
   *  split at the cursor without searching the full array. */
  trackT: Int32Array;
  /**
   * For each track vertex, its index in the FULL arrays.
   *
   * The same trick as `chart.source` and for the same reason one floor along:
   * colouring the track by speed or by height needs the VALUE at each vertex,
   * and storing two more `Float32Array`s here would freeze today's two modes into
   * the model. An index reads any column — `model.speed[trackSource[k]]` — so a
   * third mode is a line in `colors.ts` and nothing at all here.
   */
  trackSource: Int32Array;
  curtain: CurtainSegment[];
  /** The pilot's track, decimated the same way. Null when there is none. */
  pilotTrack: [number, number][] | null;
}

/** Raised when the payload is not a shape this screen knows how to read. */
export class ReplayContractError extends Error {}

function toF64(source: number[] | undefined, n: number): Float64Array {
  const out = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const v = source?.[i];
    out[i] = typeof v === 'number' ? v : Number.NaN;
  }
  return out;
}

function toF32(source: (number | null)[] | undefined, n: number): Float32Array {
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const v = source?.[i];
    out[i] = typeof v === 'number' ? v : Number.NaN;
  }
  return out;
}

/**
 * Every column that came, decimated to `CHART_HZ`, with its holes intact.
 *
 * A column of nothing but nulls is dropped: `batteryCurrent` is null for the
 * whole of the reference flight and a chart drawn from it is an empty box with
 * an axis, which reads as «the current was zero» rather than «this aircraft does
 * not publish it». The screen says the second thing in words instead.
 */
function decimate(series: ReplaySeries, stride: number, n: number): ChartData['series'] {
  const out: ChartData['series'] = {};
  for (const [name, column] of Object.entries(series) as [SeriesName, unknown][]) {
    if (!Array.isArray(column)) continue;
    const picked: (number | null)[] = [];
    let real = 0;
    for (let i = 0; i < n; i += stride) {
      const v = (column as (number | boolean | null)[])[i];
      if (typeof v === 'number' && Number.isFinite(v)) {
        picked.push(v);
        real++;
      } else if (typeof v === 'boolean') {
        picked.push(v ? 1 : 0);
        real++;
      } else {
        picked.push(null);
      }
    }
    if (real > 0) out[name] = picked;
  }
  derive(out);
  return out;
}

/**
 * The columns the log does not carry and a chart needs. See `DerivedSeriesName`.
 *
 * It writes into the DECIMATED table on purpose: these are drawn and never
 * scrubbed, so there is no reason to pay for them at full rate. And a hole stays
 * a hole — `cellSpread` where either cell is missing is `null`, not zero, because
 * a spread of zero is a perfectly balanced pack and that is the opposite of «we
 * do not know».
 */
function derive(table: ChartData['series']): void {
  const first = table.cellVoltage1;
  const second = table.cellVoltage2;
  if (!first || !second) return;
  const spread: (number | null)[] = [];
  let real = 0;
  for (let i = 0; i < first.length; i++) {
    const a = first[i];
    const b = second[i];
    if (typeof a === 'number' && typeof b === 'number') {
      spread.push(Math.abs(a - b));
      real++;
    } else {
      spread.push(null);
    }
  }
  if (real > 0) table.cellSpread = spread;
}

/**
 * The payload, ready to be scrubbed.
 *
 * It throws on a contract it does not know rather than drawing what it can: the
 * API is written by another hand, this is its only reader, and a shape that
 * moved must fail where somebody can see it. The page catches it and prints the
 * `dji.unavailable` wording.
 */
export function parseReplay(payload: ReplayPayload): ReplayModel {
  if (payload?.contract !== REPLAY_CONTRACT) {
    throw new ReplayContractError(`contract ${String(payload?.contract)}`);
  }

  const n = Math.min(
    payload.t_ms?.length ?? 0,
    payload.lat?.length ?? Number.POSITIVE_INFINITY,
    payload.lon?.length ?? Number.POSITIVE_INFINITY,
  );
  if (!Number.isFinite(n) || n < 2) throw new ReplayContractError('empty track');

  const tMs = new Int32Array(n);
  for (let i = 0; i < n; i++) tMs[i] = payload.t_ms[i] | 0;

  const lat = toF64(payload.lat, n);
  const lon = toF64(payload.lon, n);
  const s = payload.series ?? {};
  const height = toF32(s.height, n);
  const speed = toF32(s.speed, n);
  const battery = toF32(s.battery, n);
  const yaw = toF32(s.yaw, n);
  const pitch = toF32(s.pitch, n);
  const roll = toF32(s.roll, n);
  const hasAttitude = pitch.some((v) => !Number.isNaN(v)) && yaw.some((v) => !Number.isNaN(v));
  const gimbalYaw = toF32(s.gimbalYaw, n);
  const gimbalPitch = toF32(s.gimbalPitch, n);

  const home = payload.flight?.home ?? null;
  let homeDistance: Float32Array | null = null;
  if (home && Number.isFinite(home.lat) && Number.isFinite(home.lon)) {
    homeDistance = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      homeDistance[i] = Number.isFinite(lat[i])
        ? distanceM(home.lat, home.lon, lat[i], lon[i])
        : Number.NaN;
    }
  }

  let pilot: ReplayModel['pilot'] = null;
  let pilotDistance: Float32Array | null = null;
  if (payload.pilot?.lat?.length) {
    const plat = toF64(payload.pilot.lat as number[], n);
    const plon = toF64(payload.pilot.lon as number[], n);
    pilot = { lat: plat, lon: plon };
    pilotDistance = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      pilotDistance[i] =
        Number.isFinite(plat[i]) && Number.isFinite(lat[i])
          ? distanceM(plat[i], plon[i], lat[i], lon[i])
          : Number.NaN;
    }
  }

  const sampleHz = payload.sample_hz > 0 ? payload.sample_hz : 10;
  const chartStride = Math.max(1, Math.round(sampleHz / CHART_HZ));
  const tSec: number[] = [];
  const source: number[] = [];
  for (let i = 0; i < n; i += chartStride) {
    tSec.push(tMs[i] / 1000);
    source.push(i);
  }

  const trackStride = Math.max(1, Math.ceil(n / TRACK_VERTICES));
  const track: [number, number][] = [];
  const trackT: number[] = [];
  const trackSource: number[] = [];
  for (let i = 0; i < n; i += trackStride) {
    if (!Number.isFinite(lat[i]) || !Number.isFinite(lon[i])) continue;
    track.push([lon[i], lat[i]]);
    trackT.push(tMs[i]);
    trackSource.push(i);
  }
  // The LAST sample always goes in, whatever the stride left out: a track that
  // stops eleven metres before the landing is a track that says the aircraft
  // never came back.
  if (Number.isFinite(lat[n - 1]) && trackT[trackT.length - 1] !== tMs[n - 1]) {
    track.push([lon[n - 1], lat[n - 1]]);
    trackT.push(tMs[n - 1]);
    trackSource.push(n - 1);
  }

  let pilotTrack: [number, number][] | null = null;
  if (pilot) {
    pilotTrack = [];
    for (let i = 0; i < n; i += trackStride) {
      if (Number.isFinite(pilot.lat[i]) && Number.isFinite(pilot.lon[i])) {
        pilotTrack.push([pilot.lon[i], pilot.lat[i]]);
      }
    }
    if (pilotTrack.length < 2) pilotTrack = null;
  }

  const curtainStride = Math.max(1, Math.ceil(n / CURTAIN_SEGMENTS));
  const curtain: CurtainSegment[] = [];
  for (let i = curtainStride; i < n; i += curtainStride) {
    const j = i - curtainStride;
    if (!Number.isFinite(lat[i]) || !Number.isFinite(lat[j])) continue;
    curtain.push({
      a: [lon[j], lat[j]],
      b: [lon[i], lat[i]],
      h: Number.isFinite(height[i]) ? height[i] : 0,
      t: tMs[i],
    });
  }

  const events = Array.isArray(payload.events) ? payload.events : [];
  const media0 = readMedia(
    events,
    tMs[n - 1],
    (t) => {
      const i = nearestIndex(tMs, t);
      const located = Number.isFinite(lat[i]) && Number.isFinite(lon[i]) && (lat[i] || lon[i]);
      return { index: i, lat: located ? lat[i] : null, lon: located ? lon[i] : null };
    },
    payload.flight ?? {},
  );

  const media = { ...media0, files: cardFiles(Array.isArray(payload.media) ? payload.media : []) };

  const labels = payload.flight_mode?.labels ?? [];
  const index = payload.flight_mode?.index ?? [];
  const modeIndex = new Uint8Array(n);
  for (let i = 0; i < n; i++) modeIndex[i] = index[i] ?? 255;

  return {
    flight: payload.flight,
    sampleHz,
    n,
    durationMs: tMs[n - 1],
    tMs,
    lat,
    lon,
    height,
    speed,
    battery,
    yaw,
    pitch,
    roll,
    hasAttitude,
    gimbalYaw,
    gimbalPitch,
    homeDistance,
    pilotDistance,
    pilot,
    home,
    modeCode: (i: number) => labels[modeIndex[i]] ?? '',
    events,
    // The FULL-rate flag column and not the decimated one: at 2 Hz a shutter
    // that lasts three samples is a pulse the stride can step straight over,
    // and a photo whose moment was skipped is a mark the timeline never lights.
    photos: withCardPhotos(
      resolvePhotos(
        Array.isArray(payload.photos) ? payload.photos : [],
        photoPulses(s.isPhoto, tMs),
      ),
      media.files,
    ),
    media,
    chart: { tSec, source: Int32Array.from(source), series: decimate(s, chartStride, n) },
    track,
    trackT: Int32Array.from(trackT),
    trackSource: Int32Array.from(trackSource),
    curtain,
    pilotTrack,
  };
}

/**
 * The sample nearest a moment, by binary search.
 *
 * The obvious `Math.round(t / period)` is wrong and was tried: a log is not
 * evenly spaced. The reference flight skips 200 ms twice and a dropped link
 * skips whole seconds, so an arithmetic index walks off the data exactly when
 * something interesting happened.
 */
export function indexAt(model: ReplayModel, tMs: number): number {
  return nearestIndex(model.tMs, tMs, model.n);
}

/** `indexAt` over a bare column, for the parse that has no model yet. */
function nearestIndex(t: Int32Array, tMs: number, n: number = t.length): number {
  let lo = 0;
  let hi = n - 1;
  if (hi <= 0 || tMs <= t[0]) return 0;
  if (tMs >= t[hi]) return hi;
  while (lo < hi - 1) {
    const mid = (lo + hi) >> 1;
    if (t[mid] <= tMs) lo = mid;
    else hi = mid;
  }
  return tMs - t[lo] <= t[hi] - tMs ? lo : hi;
}

/** `mm:ss`, which is the only clock a replay needs — an hour of flight is four
 *  batteries and nobody has one in a single log. */
export function clock(ms: number): string {
  const total = Math.max(0, Math.round(ms / 1000));
  const m = Math.floor(total / 60);
  const sec = total % 60;
  return `${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}

/**
 * The DECIMATED index nearest a moment — what a chart cursor sits on.
 *
 * It is a second search and not `indexAt` divided by the stride, because the
 * stride only describes the ideal case: the reference flight skips 200 ms twice
 * and a dropped link skips whole seconds, so arithmetic walks off the data
 * exactly where something happened. Same reasoning as `indexAt`, one resolution
 * down.
 */
export function chartIndexAt(model: ReplayModel, tMs: number): number {
  const t = model.chart.tSec;
  const n = t.length;
  if (n === 0) return 0;
  const seconds = tMs / 1000;
  let lo = 0;
  let hi = n - 1;
  if (seconds <= t[0]) return 0;
  if (seconds >= t[hi]) return hi;
  while (lo < hi - 1) {
    const mid = (lo + hi) >> 1;
    if (t[mid] <= seconds) lo = mid;
    else hi = mid;
  }
  return seconds - t[lo] <= t[hi] - seconds ? lo : hi;
}

/**
 * A shared x range, so zooming one chart zooms the five.
 *
 * It lives beside the player and not inside a React state for the same reason:
 * a drag is a stream of events and a re-render of the whole screen per event is
 * what turns a smooth zoom into a stepped one. `null` is «the whole flight»,
 * which is also what the reset button writes.
 */
export class SharedZoom {
  private listeners = new Set<(range: [number, number] | null) => void>();
  private range: [number, number] | null = null;

  get value(): [number, number] | null {
    return this.range;
  }

  subscribe(fn: (range: [number, number] | null) => void): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  /** `from` names the chart that moved, so it does not fight its own echo. */
  set(range: [number, number] | null, from?: unknown): void {
    const same =
      (range === null && this.range === null) ||
      (range !== null &&
        this.range !== null &&
        range[0] === this.range[0] &&
        range[1] === this.range[1]);
    if (same) return;
    this.range = range;
    for (const fn of this.listeners) {
      if (fn !== from) fn(range);
    }
  }
}

/**
 * The record's photos and the card's PHOTOS that have a thumbnail, as one list
 * of marks (2026-10-01).
 *
 * One list on purpose: the cockpit's strip, its map pins with their hover
 * thumbnail and the viewer already draw `photos`, so a matched photo shows up in
 * all three with no second code path. Videos stay out — a still in a strip of
 * stills would read as a photo; they live on the analysis ruler as stretches.
 * Ordered by moment, the record's first at a tie; `slot` is renumbered so the
 * viewer counts the list it walks.
 */
export function withCardPhotos(
  record: readonly PhotoMark[],
  files: readonly CardFile[],
): PhotoMark[] {
  const own = record.filter((p) => p.source !== 'card');
  const card: PhotoMark[] = files
    .filter((f) => f.kind === 'photo' && f.thumbUrl)
    .map((f) => ({
      id: `card-${f.id}`,
      url: f.thumbUrl as string,
      tMs: f.tMs,
      lat: f.lat,
      lon: f.lon,
      slot: 0,
      source: 'card' as const,
      mediaId: f.id,
    }));
  if (card.length === 0) return own;
  return [...own, ...card]
    .map((p, at) => ({ p, at }))
    .sort(
      (a, b) =>
        (a.p.tMs ?? Number.POSITIVE_INFINITY) - (b.p.tMs ?? Number.POSITIVE_INFINITY) ||
        a.at - b.at,
    )
    .map(({ p }, at) => ({ ...p, slot: at + 1 }));
}

/** The model with another list of card files: the analysis adds and removes them. */
export function withFiles(model: ReplayModel, files: CardFile[]): ReplayModel {
  return {
    ...model,
    media: { ...model.media, files },
    photos: withCardPhotos(model.photos, files),
  };
}
