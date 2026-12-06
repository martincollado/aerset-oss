// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AersetClient } from '@/api/client';
import { type FlightMedia, readMedia } from './media';

/**
 * `replay.v1`, READ AND NEVER TRUSTED — what the phone's summary is drawn from.
 *
 * ## There is no `LLR1` decoder here, and that is a finding rather than a gap
 *
 * `CLAUDE.md` describes the stored blob — `LLR1` + a JSON header + the columns
 * back to back in the narrowest type that does not lose the datum, gzipped — and
 * that is the shape of the COLUMN, not of the wire. `apps/api`'s own
 * `routes/replay.py` says so in its header («the wire format and the stored
 * format are two different things on purpose») and it is the one place that
 * turns one into the other: `GET /v1/flights/{id}/telemetry` runs `decode_replay`
 * server-side and answers JSON. So a decoder on the phone would be a second
 * implementation of a private format, in a second language, to arrive at the
 * document the API already sends — and the first field the encoder added would
 * break it silently.
 *
 * What the phone does instead is what the browser does: read the document
 * defensively. `apps/web/src/lib/replay/types.ts` is the same contract seen from
 * the other client, and the two agree by both quoting the API and neither
 * quoting the other.
 *
 * ## `contract` is checked FIRST, and a document that fails it is not read
 *
 * The route serves `{}` as its OpenAPI schema — deliberately: the payload is
 * columnar and enormous, and typing it in the document would freeze it. So
 * `schema.ts` gives this address `unknown`, there is no generated type to lean
 * on, and the guard that would normally catch a rename
 * (`apps/api/tests/test_mobile_openapi_client.py`) has nothing to compare. That
 * is exactly the `/modelos` shape, so the answer is the browser's: read the
 * contract string before anything else, and refuse rather than paint an empty
 * summary that looks like a flight with no figures in it.
 *
 * ## Only what the SUMMARY prints is read
 *
 * Thirty-one columns arrive and four of them are looked at: the two coordinates
 * (the track's picture), `battery` (the one figure the header does not carry) and
 * `t_ms`, which since 2026-10-01 places the photos and the videos the record
 * marked on that picture (`media.ts`). The rest is dropped on the floor here
 * rather than carried into a type — a field this app never paints is a field it
 * cannot be wrong about.
 */

/** The one contract string this reader knows how to read. Same as the browser's. */
export const REPLAY_CONTRACT = 'replay.v1';

/** What the aircraft measured, as the header block of the payload serves it. */
export type ReplayFigures = {
  durationMin: number | null;
  /** Metres over the TAKE-OFF point. Never over sea level — ADR-026. */
  maxAltitudeM: number | null;
  maxDistanceM: number | null;
  travelledM: number | null;
  maxSpeedKmh: number | null;
  photoCount: number | null;
  videoSeconds: number | null;
  aircraftName: string | null;
};

/** One position of the track, in the order the aircraft recorded it. */
export type TrackPoint = { lat: number; lon: number };

/** One row of the timeline. The three severities are the API's own words. */
export type ReplayEvent = {
  tMs: number;
  kind: string;
  /** `info` · `warning` · `serious`, and anything else is printed as it arrived. */
  severity: string;
  code: string;
  message: string;
};

/** The battery's percentage at the first and the last sample that published one. */
export type BatterySpan = { start: number; end: number } | null;

export type Replay = {
  figures: ReplayFigures;
  track: TrackPoint[];
  events: ReplayEvent[];
  battery: BatterySpan;
  /** The photos and the videos the record marked (`media.ts`). */
  media: FlightMedia;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function figure(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null;
}

/**
 * A fix at exactly (0, 0) is not a position, it is the samples before the GPS
 * locked. `routes/replay.py::_located` drops them for the same reason and says
 * it out loud: taken as good they send the trace to Null Island and turn a 300 m
 * flight into a 5.000 km one.
 */
function located(lat: number | null, lon: number | null): boolean {
  return lat !== null && lon !== null && (lat !== 0 || lon !== 0);
}

function readTrack(payload: Record<string, unknown>): TrackPoint[] {
  const lat = Array.isArray(payload.lat) ? payload.lat : [];
  const lon = Array.isArray(payload.lon) ? payload.lon : [];
  const points: TrackPoint[] = [];
  const count = Math.min(lat.length, lon.length);
  for (let i = 0; i < count; i += 1) {
    const a = figure(lat[i]);
    const b = figure(lon[i]);
    if (!located(a, b)) continue;
    // `located` narrowed both, and TypeScript cannot see through a helper.
    points.push({ lat: a as number, lon: b as number });
  }
  return points;
}

/**
 * The pack's percentage at the two ends of the flight.
 *
 * The FIRST and the LAST sample that published one, and not `Math.max`/`Math.min`:
 * a pack that was swapped mid-record, or a reading that glitched upward, would
 * make an extreme into a start. What is being said is «it left with this much and
 * came back with this much», which is a pair of instants and not a range.
 *
 * `null` when the column is absent or empty — several aircraft do not publish it,
 * and `docs/MOBILE.md`'s rule is that a hole says «no consta» and never a zero.
 */
function readBattery(payload: Record<string, unknown>): BatterySpan {
  const series = isRecord(payload.series) ? payload.series : {};
  const values = Array.isArray(series.battery) ? series.battery : [];
  let start: number | null = null;
  let end: number | null = null;
  for (const raw of values) {
    const value = figure(raw);
    if (value === null) continue;
    if (start === null) start = value;
    end = value;
  }
  return start === null || end === null ? null : { start, end };
}

function readEvents(payload: Record<string, unknown>): ReplayEvent[] {
  const rows = Array.isArray(payload.events) ? payload.events : [];
  const events: ReplayEvent[] = [];
  for (const raw of rows) {
    if (!isRecord(raw)) continue;
    const tMs = figure(raw.t_ms);
    if (tMs === null) continue;
    events.push({
      tMs,
      kind: text(raw.kind) ?? '',
      severity: text(raw.severity) ?? 'info',
      code: text(raw.code) ?? '',
      message: text(raw.message) ?? '',
    });
  }
  return events.sort((a, b) => a.tMs - b.tMs);
}

/**
 * The document, normalised, or `null` when it is not a `replay.v1` at all.
 *
 * Every figure is optional on the wire and every one of them can legitimately be
 * absent: a flight imported before migration 0109 carries no `travelled_m` and no
 * `max_speed_kmh` on its row, and the API computes those two from the track for
 * exactly that case — so what arrives here is already the best answer there is,
 * and a `null` means «this flight has no such figure» rather than «we did not
 * ask».
 */
export function readReplay(raw: unknown): Replay | null {
  if (!isRecord(raw)) return null;
  if (raw.contract !== REPLAY_CONTRACT) return null;
  const flight = isRecord(raw.flight) ? raw.flight : {};
  const events = readEvents(raw);
  const column = (value: unknown) => (Array.isArray(value) ? value.map(figure) : []);
  const tMs = column(raw.t_ms).map((t) => t ?? 0);
  return {
    figures: {
      durationMin: figure(flight.duration_min),
      maxAltitudeM: figure(flight.max_altitude_m),
      maxDistanceM: figure(flight.max_distance_m),
      travelledM: figure(flight.travelled_m),
      maxSpeedKmh: figure(flight.max_speed_kmh),
      photoCount: figure(flight.photo_count),
      videoSeconds: figure(flight.video_seconds),
      aircraftName: text(flight.aircraft_name),
    },
    track: readTrack(raw),
    events,
    battery: readBattery(raw),
    media: readMedia(
      events,
      { tMs, lat: column(raw.lat), lon: column(raw.lon) },
      { photoCount: figure(flight.photo_count), videoSeconds: figure(flight.video_seconds) },
    ),
  };
}

/** What a read of the black box can end in, and the three are not two. */
export type ReplayRead =
  | { state: 'ready'; replay: Replay }
  /** No telemetry for this flight (404), or a document that is not `replay.v1`. */
  | { state: 'absent' }
  /** There was no answer at all, or the API refused. */
  | { state: 'unreadable' };

/**
 * The black box of one flight, as the summary needs it.
 *
 * **The address is called through the generated client and is NOT in
 * `src/api/operations.ts`** — that file belongs to another lane of this wave, and
 * two agents editing one object literal in a shared tree is how one of the two
 * edits disappears. The path is still checked at compile time against
 * `schema.ts`, so a renamed route is a type error here; what is missing is the
 * far half of the guard (`apps/api/tests/test_mobile_openapi_client.py` reads
 * `operations.ts` to know what to compare). Three entries — `flightTelemetry`,
 * `flightEvents`, `flightContext` — belong there, and the reason they are not is
 * a lane boundary and nothing else.
 *
 * A rejection is caught, like every call in `src/share/api.ts`: `openapi-fetch`
 * does not swallow a transport failure, and an unguarded `await` on a phone in a
 * field is a red screen where a sentence belongs.
 */
export async function loadReplay(client: AersetClient, flightId: string): Promise<ReplayRead> {
  try {
    const answer = await client.GET('/v1/flights/{flight_id}/telemetry', {
      params: { path: { flight_id: flightId } },
    });
    // 404 is the API's way of saying «this flight has no black box», which is the
    // normal state of most rows of that table — a hand-typed flight, a CSV
    // import. It is not a failure and it does not get a «reintentar».
    if (answer.response?.status === 404) return { state: 'absent' };
    if (answer.error) return { state: 'unreadable' };
    const replay = readReplay(answer.data);
    return replay ? { state: 'ready', replay } : { state: 'absent' };
  } catch {
    return { state: 'unreadable' };
  }
}
