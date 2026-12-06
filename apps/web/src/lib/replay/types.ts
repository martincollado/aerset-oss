// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The `replay.v1` wire shape, exactly as `GET /v1/flights/{id}/telemetry`
 * serves it (issue #243).
 *
 * ## Why the wire is COLUMNAR and not a list of samples
 *
 * A flight is 4.323 samples × 31 series. As a list of objects that is 1,6 MB of
 * JSON with the key names repeated 134.000 times; as parallel arrays it is the
 * numbers and nothing else, and every column lands in the browser as a single
 * `Array` that `model.ts` copies straight into a typed array with no per-sample
 * allocation. The screen scrubs at 60 fps because of that copy, not in spite of
 * it: reading `height[i]` out of a `Float32Array` is one indexed load, reading
 * `samples[i].height` is a pointer chase plus a shape lookup.
 *
 * ## `null` is a HOLE and never a zero
 *
 * Several series are absent on some aircraft — `batteryCurrent` is null for the
 * whole of the reference flight, the Mini 3 Pro does not publish it. They travel
 * as `null` per sample and they must stay `null` all the way to the chart: uPlot
 * draws a GAP for a null and a line through zero for a 0, and a battery current
 * that dives to zero is a fault, so inventing it would be inventing an incident.
 * That is why the chart series keep `(number | null)[]` and only the columns the
 * MAP needs are narrowed to typed arrays.
 *
 * ## The contract is checked, not assumed
 *
 * `contract` is read before anything else. The API is written by another hand
 * and this screen is the only reader; a shape that changed underneath must fail
 * where somebody can see it, not paint an empty map.
 */

/** The one contract string this screen knows how to read. */
export const REPLAY_CONTRACT = 'replay.v1';

/** What the header prints. Distances in metres, speeds in km/h, as served. */
export interface ReplayFlight {
  id: string;
  /** ISO date. */
  flown_on: string;
  /** `HH:MM`, local to the flight, or null when the log carried no clock. */
  start_time: string | null;
  duration_min: number | null;
  aircraft_name: string | null;
  /** Serial numbers travel so the sheet can name the airframe; the screen shows
   *  the name and never the serial. */
  aircraft_sn: string | null;
  /**
   * Metres above the TAKE-OFF point. Never above sea level: ADR-026 keeps the
   * altitude out of every figure the product prints, because a number that looks
   * aeronautical without being one is worse than no number.
   */
  max_altitude_m: number | null;
  max_distance_m: number | null;
  travelled_m: number | null;
  max_speed_kmh: number | null;
  home: { lat: number; lon: number } | null;
  photo_count: number | null;
  /** Seconds of video the FRAMES measured, not `details.videoTime` — that field
   *  reported five times the flight's length on a real log (wave 55a). */
  video_seconds: number | null;
  /**
   * The flight controller's firmware and the app that recorded the flight
   * (issue #254).
   *
   * They travel because they cannot be DERIVED: every other figure this screen
   * prints it works out from the series, and these two only exist on the row —
   * read out of the DJI record's own header at import time (migration 0105). For
   * somebody reading a flight after an incident they are the first question
   * after «which airframe», and no amount of telemetry answers either.
   *
   * `null` across the pair is the normal state and not a hole: a hand-typed row
   * and a CSV import both leave it, and the screen prints the dash.
   */
  firmware: string | null;
  app_version: string | null;
}

/** Every column the contract can carry. All of them are optional on the wire:
 *  what an aircraft does not publish simply is not there. */
export interface ReplaySeries {
  height?: (number | null)[];
  vpsHeight?: (number | null)[];
  altitude?: (number | null)[];
  speed?: (number | null)[];
  velocityX?: (number | null)[];
  velocityY?: (number | null)[];
  velocityZ?: (number | null)[];
  battery?: (number | null)[];
  batteryVoltage?: (number | null)[];
  batteryTemp?: (number | null)[];
  batteryCurrent?: (number | null)[];
  batteryFullCapacity?: (number | null)[];
  batteryRemainedCapacity?: (number | null)[];
  cellVoltage1?: (number | null)[];
  cellVoltage2?: (number | null)[];
  satellites?: (number | null)[];
  rcSignal?: (number | null)[];
  rcUplink?: (number | null)[];
  rcDownlink?: (number | null)[];
  pitch?: (number | null)[];
  roll?: (number | null)[];
  yaw?: (number | null)[];
  gimbalPitch?: (number | null)[];
  gimbalRoll?: (number | null)[];
  gimbalYaw?: (number | null)[];
  rcAileron?: (number | null)[];
  rcElevator?: (number | null)[];
  rcThrottle?: (number | null)[];
  rcRudder?: (number | null)[];
  isPhoto?: (boolean | null)[];
  isVideo?: (boolean | null)[];
}

/** The name of a column, so a chart can name the one it draws. */
export type SeriesName = keyof ReplaySeries;

/**
 * A series the log does NOT carry and the screen works out, for a chart that
 * needs it.
 *
 * There is one, and it earns its place: `cellSpread` is the difference between
 * the two cell voltages, which is the figure that says a battery is failing
 * before any single cell looks wrong — two cells at 3,80 V is a healthy pack and
 * 3,95 against 3,65 is a pack with one weak cell, and both read as «3,8 V
 * average». It is computed AFTER decimation (`model.ts`), because it is only
 * ever drawn and never scrubbed: a derived column on the hot path would be 4.323
 * subtractions per flight to answer a question no frame asks.
 *
 * It is deliberately its own type and not a member of `ReplaySeries`: that
 * interface is the WIRE, and putting something the API never sends into it would
 * be the shape of the `/modelos` incident — a hand-written type that blesses a
 * field nobody serves.
 */
export type DerivedSeriesName = 'cellSpread';

/** Anything a chart can be asked to draw: a real column or a derived one. */
export type ChartSeriesName = SeriesName | DerivedSeriesName;

/**
 * The kinds of event the log yields. Anything else is drawn as a plain mark
 * rather than dropped: an unknown kind is a parser that grew, not a bug here.
 */
export type EventKind =
  | 'flight_mode'
  | 'flight_action'
  | 'app_tip'
  | 'app_warn'
  | 'app_serious_warn'
  | 'photo'
  | 'video_start'
  | 'video_stop'
  | 'rth'
  | 'link_loss'
  | 'link_restored'
  | 'limit_reached'
  | 'imu'
  | 'compass';

/** info · warn · serious. It decides the colour and NOTHING else — the screen
 *  never turns a severity into a verdict about the flight (#223). */
/** The three words the database admits (`_SEVERITIES` in migration 0105), spelled
 *  the same here on purpose: a `warn` beside a `warning` painted every warning
 *  grey, like an `info`, without a single error (found by 55b, wave 55). */
export type EventSeverity = 'info' | 'warning' | 'serious';

export interface ReplayEvent {
  t_ms: number;
  kind: EventKind | string;
  severity: EventSeverity | string;
  /** A DJI code (`GPSAtti`, `RCOnekeyGoHome`…) when the event has one. It is
   *  looked up in the catalogue; an unknown code is printed raw. */
  code: string | null;
  /** Free text the app itself wrote, already in the aircraft's language. It is
   *  printed as it arrives — translating somebody else's warning would be
   *  rewriting it. */
  message: string | null;
}

/**
 * One JPEG the record carried inside it, as the row travels (0105, issue #246).
 *
 * **`t_ms` is nullable and the interface said `number` until #246**, which is
 * the `/modelos` shape one field along: the API has always served `NULL` there —
 * there is no per-photo timestamp in the DJI format, so `FlightPhoto` refuses to
 * invent one — and a type that promised a number let every reader index a
 * timeline with `null` and see nothing go red. `lib/replay/photos.ts` is what
 * works the moment out, from the `isPhoto` pulses, and it can only do that
 * because the hole is declared.
 *
 * `id` was missing from this interface for the same reason and with the same
 * effect: the row has carried one since the route existed and no reader could
 * name it. `test_wire_field_names.py` pairs `PhotoOut` with this interface since
 * #246 precisely so neither can drift again.
 */
export interface ReplayPhoto {
  id: string;
  /** Milliseconds from take-off, or `null` — which is the NORMAL case. See above. */
  t_ms: number | null;
  /**
   * Where to fetch the bytes: a path on this API and never a signed URL.
   *
   * Two routes write it and the reader cannot tell them apart, which is the
   * point — `/v1/flights/{id}/photos/{photo}` behind a session, and
   * `/v1/public/replay/{token}/photos/{photo}` behind a live link that was
   * minted with the photos in it.
   */
  url: string;
  lat: number | null;
  lon: number | null;
}

/**
 * One file of the aircraft's CARD a person matched to this flight (migration
 * 0155): its moment on the record's clock, maybe a place, and a thumbnail the
 * browser drew. The original never left the person's machine.
 *
 * `thumb_url` is the API's path; the page rewrites it to a door of this site
 * before the island sees it (`addresses.ts`), because the browser holds no token.
 */
export interface ReplayMedia {
  id: string;
  kind: 'photo' | 'video' | string;
  filename: string;
  t_ms: number;
  duration_ms: number | null;
  lat: number | null;
  lon: number | null;
  /** `camera` (the file's own GPS) or `track` (where the aircraft was then). */
  position_source: string | null;
  /** The camera's wall clock as the file wrote it, ISO with no zone. */
  captured_local: string | null;
  clock_offset_ms: number | null;
  thumb_url: string | null;
}

/**
 * The flight mode per sample, as a dictionary plus an index — the same trick as
 * the series: 4.323 strings become 4.323 bytes and a handful of labels.
 */
export interface ReplayFlightMode {
  labels: string[];
  index: number[];
}

/**
 * Where the PILOT was, sample by sample.
 *
 * `null` is the normal case: the series is stored apart, is deletable on its
 * own, is out of the CSV export and is not served to the rest of the team. When
 * it IS here, the screen owes the reader that sentence next to the figure — see
 * `replay.pilotOnlyYou` in the catalogue.
 */
export interface ReplayPilot {
  lat: (number | null)[];
  lon: (number | null)[];
}

export interface ReplayPayload {
  contract: string;
  flight: ReplayFlight;
  sample_hz: number;
  point_count: number;
  t_ms: number[];
  lat: number[];
  lon: number[];
  series: ReplaySeries;
  flight_mode: ReplayFlightMode;
  events: ReplayEvent[];
  photos: ReplayPhoto[];
  /** The card's files matched to the flight (0155). Absent on older payloads. */
  media?: ReplayMedia[];
  pilot: ReplayPilot | null;
}
