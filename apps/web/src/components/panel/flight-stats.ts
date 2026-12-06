// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHAT THE LOGBOOK ADDS UP, read field by field (issue #245, phase 4 «Flota»).
 *
 * `GET /v1/flights/stats?from=&to=` is written by another hand in this same wave
 * (agent 58b, `apps/api/src/aerset_api/routes/flight_stats.py`), so this module
 * is a **NORMALISER and not a mirror of a Pydantic model** — exactly what
 * `lib/replay/context.ts` is for the crossing of a flight, and for the same two
 * reasons written there:
 *
 *   1. a field renamed on the other side costs ONE file instead of six
 *      components, and
 *   2. a contract that MOVED cannot paint an empty panel that looks like an
 *      answer. Every figure degrades to `null`, every list to `[]`, and the
 *      screen prints «no consta» rather than a zero it made up.
 *
 * ## WHAT WAS ASSUMED, AND THE ELEVEN MONTHS THIS PANEL WAS DEAD (wave 77)
 *
 * The endpoint did not exist when this was written — measured, not guessed:
 * `routes/flight_stats.py` was absent from the tree on 2026-09-09. So the names
 * were the ones the issue's CHECKLIST names, guessed in this repository's wire
 * convention. **Seven of them guessed wrong**, and nothing anywhere went red: a
 * normaliser returns its OWN interfaces, so `astro check` agreed with whoever
 * wrote it last, the API agreed because a normaliser is not a contract, and the
 * fixture beside it had been written to the READER instead of to the route — so
 * `?fixture=1` painted a perfect panel that production could never paint. It is
 * the `battery-health.ts` incident of wave 76d, by the same hand, in the same
 * wave, on the bigger of the two screens.
 *
 * Measured on 2026-09-12 by running THIS function over the real body of
 * `GET /v1/flights/stats`, which is the only way any of it could be known:
 *
 * | the reader read | the route sends | what the screen showed |
 * |---|---|---|
 * | `totals.logged_flights` | `totals.imported` | «solo vuelos con registro» with no count |
 * | `totals.duration_min` | `totals.minutes` | total flight time: a dash |
 * | `totals.distance_m` | `totals.travelled_m` | distance flown: a dash |
 * | `averages.distance_m` | `averages.distance_from_home_m` | average distance: a dash |
 * | `…[].duration_min` (4 lists) | `…[].minutes` | every readout under every bar: a dash |
 * | `by_month[].month` as `YYYY-MM` | `YYYY-MM-01` (a `date`) | the monthly activity: EMPTY |
 * | `by_battery[].name ?? serial` | `battery_sn` (`name` is null unless registered) | the battery chart: EMPTY |
 * | `by_duration[].from_min` | `band: 'UNDER_5' \| …` | the duration chart: EMPTY |
 * | `locations` | `home_cells` | the locations map: EMPTY |
 * | `top.longest` / `top.furthest` | `top_longest` / `top_farthest` | the two top threes: EMPTY |
 *
 * Five whole blocks empty and six figures blank, in production, since wave 58 —
 * and the studio prints «no consta» for each, so it read as a product that had
 * nothing to say rather than as a reader that could not hear.
 *
 * **The lesson is 76d's and it is not «check the names».** A name guard would have
 * stayed green throughout, because the broken reader did not name the API's fields
 * — it named its own. What crosses the BEHAVIOUR is `flight-stats.test.ts` (it runs
 * under `node --test` and imports nothing, the rule of `packages/numbers`) over
 * `src/fixtures/flight-stats-sample.json`, which is now the ROUTE's shape and no
 * longer the reader's — and what keeps the fixture on the route's side of the wire
 * is `apps/api/tests/test_panel_fixtures.py`, which crosses its keys against the
 * Pydantic models FastAPI serialises. **A development mock written looking at the
 * reader is not a preview: it is a second wrong side that agrees with the first.**
 *
 * `either()` still reads a camelCase spelling of each name. It is kept, not as a
 * guess about the other side, but because a client that camelises is a shape this
 * reader survives — and it is precisely what could NOT save any of the ten rows
 * above, since a wrong word has no right spelling.
 *
 * **The single place to fix a rename is the `readX` function beside its shape.**
 * Nothing else in the panel touches a wire name: this file is the only one in
 * `components/panel/**` that says `'minutes'` out loud, which is the property that
 * makes a rename cost one file instead of six components.
 *
 * ## The one thing that is NOT a number: where a figure came from
 *
 * `maxima` (height, speed, distance from home) and the speed average can only
 * come from a flight that carries a RECORD — a row somebody typed has a date, a
 * duration and nothing else. So `totals.loggedFlights` travels beside them and
 * the screen prints it: «solo vuelos con registro». A maximum presented as if it
 * were over every flight would be a measurement of a set that never measured it.
 *
 * And the height is over the TAKE-OFF point and never above sea level (ADR-026,
 * and the reason is in CLAUDE.md): a figure that looks aeronautical without being
 * one is worse than not having it.
 */

// ---------------------------------------------------------------------------
// 1 · The shapes
// ---------------------------------------------------------------------------

/** The counters. `videoSeconds` is named after what it MEASURES and not after
 *  `details.videoTime`, which does not mean what it is called — CLAUDE.md
 *  measured 7.155 against a flight of 1.349 s. The three descriptions of this
 *  shape in the product agree on `video_seconds`. */
export interface FlightTotals {
  flights: number | null;
  /** How many of those carry an imported record. It is what makes `maxima`
   *  readable: everything below rests on this subset and not on `flights`. */
  loggedFlights: number | null;
  durationMin: number | null;
  distanceM: number | null;
  photos: number | null;
  videoSeconds: number | null;
}

/** The three maxima. ONLY over flights with a record — see the header. */
export interface FlightMaxima {
  /** Above the take-off point. Never above sea level. */
  altitudeM: number | null;
  speedKmh: number | null;
  distanceFromHomeM: number | null;
}

export interface FlightAverages {
  durationMin: number | null;
  distanceM: number | null;
  /** With a record only, like the maxima. */
  speedKmh: number | null;
}

/** One day of the annual activity map. `date` is `YYYY-MM-DD`. */
export interface ActivityDay {
  date: string;
  flights: number;
  durationMin: number | null;
}

/** One month, for the phone where 365 cells do not fit. `month` is `YYYY-MM`. */
export interface ActivityMonth {
  month: string;
  flights: number;
  durationMin: number | null;
}

/** Flights and time under one aircraft of the inventory. */
export interface AircraftTally {
  equipmentId: string | null;
  name: string;
  flights: number;
  durationMin: number | null;
}

/**
 * The same for a battery, and it carries the SERIAL.
 *
 * The serial is the join the record makes: a DJI log names its battery by serial
 * number and the inventory names it by brand and model, so a battery the log
 * mentions and the inventory does not has a serial and no `equipmentId`. That is
 * a real state and the screen says so instead of hiding the row.
 */
export interface BatteryTally extends AircraftTally {
  serial: string | null;
}

/**
 * A duration band, as the route names it plus the INCLUSIVE minutes it means.
 *
 * `band` is the wire's own word (`flight_stats.DURATION_BANDS`) and is what this
 * reader keys on; `fromMin`/`toMin` are derived from it once, here, by the table
 * below, because the label a screen prints is built out of the two numbers and
 * building it out of the key would put a fourth copy of these boundaries in a
 * component. `toMin === null` is the open top band.
 */
export interface DurationBand {
  band: string;
  fromMin: number;
  toMin: number | null;
  flights: number;
}

/** Flights that started in one hour of the day, local time. `hour` is 0..23. */
export interface HourTally {
  hour: number;
  flights: number;
}

/**
 * ONE CELL of the locations map, with how many flights started in it.
 *
 * **A cell and never a trace.** The API buckets take-off points into squares of
 * roughly a kilometre and publishes the centre plus a count, which is what lets
 * this map exist at all: a panel that drew the tracks would be publishing where
 * somebody flies at metre resolution on the first screen of the day, and it would
 * be 1,6 MB per flight down the wire (CLAUDE.md measures the JSON of one).
 */
export interface LocationCell {
  lat: number;
  lon: number;
  flights: number;
}

/** A flight in one of the two top threes, with the way to reproduce it. */
export interface TopFlight {
  id: string;
  flownOn: string | null;
  /** What a person called it (migration 0106). `null` is the normal state. */
  name: string | null;
  durationMin: number | null;
  /** Furthest point from take-off (`distance_from_home_m`). The distance
   *  TRAVELLED is not in these two lists and never was: the route publishes it
   *  only as a total, so a `distanceM` here would be a field nothing could fill. */
  maxDistanceM: number | null;
  /** Whether there is telemetry to replay. `false` hides the link rather than
   *  offering one that lands on «este vuelo no tiene telemetría». */
  hasTelemetry: boolean;
}

/** Flights and hours per pilot, as the logbook recorded the name. NOT a level
 *  and NOT a currency verdict: #247 decided there are no pilot levels. */
export interface PilotTally {
  name: string;
  flights: number;
  durationMin: number | null;
}

/** Everything the panel's «Vuelos» section draws. */
export interface FlightStats {
  totals: FlightTotals;
  maxima: FlightMaxima;
  averages: FlightAverages;
  activity: { byDay: ActivityDay[]; byMonth: ActivityMonth[] };
  byAircraft: AircraftTally[];
  byBattery: BatteryTally[];
  byDuration: DurationBand[];
  byHour: HourTally[];
  locations: LocationCell[];
  top: { longest: TopFlight[]; furthest: TopFlight[] };
  byPilot: PilotTally[];
  /** When the API computed this. Printed: a figure without its date is an
   *  assertion, and this product does not make those. */
  asOf: string | null;
}

// ---------------------------------------------------------------------------
// 2 · Reading, field by field
// ---------------------------------------------------------------------------

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() !== '' ? value : null;
}

/** A finite number, or nothing. A zero that came out of `null`, `''`, `NaN` or
 *  `Infinity` would be a measurement this screen invented. */
function figure(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/** A count: a finite number floored at zero, and `0` where there is nothing.
 *  Used where the absence and the zero really are the same thing — how many
 *  flights fell in a bucket the API itself emitted. */
function count(value: unknown): number {
  const n = figure(value);
  return n === null || n < 0 ? 0 : Math.round(n);
}

function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

/** A field under either the wire's snake_case or a camelCase spelling of it. */
function either(raw: unknown, snake: string, camel: string): unknown {
  if (!isRecord(raw)) return undefined;
  return raw[snake] ?? raw[camel];
}

/**
 * The minutes of a row, and it is ONE function because the route says `minutes`
 * in five places.
 *
 * `totals`, `activity.by_day`, `activity.by_month`, `by_aircraft` and `by_battery`
 * all carry `minutes`; this reader called it `duration_min` in all five and
 * therefore printed a dash under every bar of the panel. Reading it in one place is
 * what makes the next rename one line instead of five, and what stops four of the
 * five being fixed.
 */
function minutesOf(raw: unknown): number | null {
  return figure(either(raw, 'minutes', 'minutes'));
}

function totalsOf(raw: unknown): FlightTotals {
  return {
    flights: figure(either(raw, 'flights', 'flights')),
    // `imported` and not `logged_flights`: the route splits the range by
    // `log_source IS NULL`, so the half that carries a record is the imported one.
    loggedFlights: figure(either(raw, 'imported', 'imported')),
    // `minutes` throughout the route. It is the same unit — the whole product
    // stores flight time in minutes — with a different word, which is why this
    // one was invisible: the figure was simply never there.
    durationMin: figure(either(raw, 'minutes', 'minutes')),
    // `travelled_m` and not `distance_m`, and the name is doing work: it is the
    // length of the TRACK, summed only over the flights whose context has been
    // computed (the route says so in `coverage.travelled_m` and in a `note`), not
    // the distance from home.
    distanceM: figure(either(raw, 'travelled_m', 'travelledM')),
    photos: figure(either(raw, 'photos', 'photos')),
    videoSeconds: figure(either(raw, 'video_seconds', 'videoSeconds')),
  };
}

function maximaOf(raw: unknown): FlightMaxima {
  return {
    altitudeM: figure(either(raw, 'altitude_m', 'altitudeM')),
    speedKmh: figure(either(raw, 'speed_kmh', 'speedKmh')),
    distanceFromHomeM: figure(either(raw, 'distance_from_home_m', 'distanceFromHomeM')),
  };
}

function averagesOf(raw: unknown): FlightAverages {
  return {
    durationMin: figure(either(raw, 'duration_min', 'durationMin')),
    // The mean DISTANCE FROM HOME and not a mean of the track lengths: the route
    // has no average of `travelled_m` because that sum covers a subset, and a mean
    // over a subset presented as a mean over the range is the arithmetic mistake
    // `Coverage` exists to prevent.
    distanceM: figure(either(raw, 'distance_from_home_m', 'distanceFromHomeM')),
    speedKmh: figure(either(raw, 'speed_kmh', 'speedKmh')),
  };
}

/** `YYYY-MM-DD`, checked as a SHAPE and not parsed. A `Date` here would drag the
 *  runtime's time zone into a calendar the API already resolved. */
const DAY = /^\d{4}-\d{2}-\d{2}$/;
/**
 * A month, and it has to accept BOTH spellings.
 *
 * The route's `MonthCount.month` is a `date` — `date_trunc('month', …)` — so
 * Pydantic serialises it as `2026-03-01` and not as `2026-03`. The first cut of
 * this reader demanded `^\d{4}-\d{2}$` and therefore dropped **every** month, which
 * is the whole monthly activity gone with no error anywhere. It keeps its own
 * output at `YYYY-MM` (the phone's block is a list of months, not of days) and
 * TRUNCATES rather than reformats: cutting a prefix cannot move a month across a
 * boundary, and `new Date('2026-03-01')` read back in another zone can.
 */
const MONTH = /^(\d{4}-\d{2})(-\d{2})?$/;

function daysOf(raw: unknown): ActivityDay[] {
  const out: ActivityDay[] = [];
  for (const entry of list(raw)) {
    const date = text(either(entry, 'date', 'date'));
    if (date === null || !DAY.test(date)) continue;
    out.push({
      date,
      flights: count(either(entry, 'flights', 'flights')),
      durationMin: minutesOf(entry),
    });
  }
  return out;
}

function monthsOf(raw: unknown): ActivityMonth[] {
  const out: ActivityMonth[] = [];
  for (const entry of list(raw)) {
    const matched = MONTH.exec(text(either(entry, 'month', 'month')) ?? '');
    if (matched === null) continue;
    out.push({
      month: matched[1],
      flights: count(either(entry, 'flights', 'flights')),
      durationMin: minutesOf(entry),
    });
  }
  return out;
}

/**
 * A row of a tally, with the NAME resolved to something printable.
 *
 * A row with no name at all is dropped: a bar labelled with nothing is a bar
 * nobody can read, and it would be the only one in the chart that answers no
 * question. The `fallback` is what the API sends for a battery the record names
 * by serial and the inventory does not hold — that row is legitimate and keeps
 * its serial as its name.
 */
function tallyOf(raw: unknown): AircraftTally | null {
  if (!isRecord(raw)) return null;
  // `battery_sn` is in the fallback chain and its absence is what emptied the
  // battery chart: the route sends `name: null` for a pack nobody registered —
  // which is the COMMON case, measured over the owner's 35 records — and a `serial`
  // only on the aircraft rows. So a row whose only identifier was the recorded
  // serial had no name, and a row with no name is dropped by the rule below.
  const name =
    text(either(raw, 'name', 'name')) ??
    text(either(raw, 'battery_sn', 'batterySn')) ??
    text(either(raw, 'serial', 'serial')) ??
    text(either(raw, 'model', 'model'));
  if (name === null) return null;
  return {
    equipmentId: text(either(raw, 'equipment_id', 'equipmentId')),
    name,
    flights: count(either(raw, 'flights', 'flights')),
    durationMin: minutesOf(raw),
  };
}

function batteriesOf(raw: unknown): BatteryTally[] {
  const out: BatteryTally[] = [];
  for (const entry of list(raw)) {
    const tally = tallyOf(entry);
    if (tally === null) continue;
    // The recorded serial IS the serial for a battery row: `battery_sn` is what the
    // aircraft wrote down and the only identifier a pack nobody registered has.
    out.push({
      ...tally,
      serial:
        text(either(entry, 'battery_sn', 'batterySn')) ?? text(either(entry, 'serial', 'serial')),
    });
  }
  return out;
}

function aircraftOf(raw: unknown): AircraftTally[] {
  const out: AircraftTally[] = [];
  for (const entry of list(raw)) {
    const tally = tallyOf(entry);
    if (tally !== null) out.push(tally);
  }
  return out;
}

/**
 * The four bands the route names, with the minutes each one MEANS.
 *
 * The wire carries a word and not a pair of numbers — `by_duration: [{band:
 * 'UNDER_5', flights: n}, …]` — and this reader demanded `from_min`, so the whole
 * chart was empty. The boundaries are transcribed here from the route's own `CASE`
 * (`flight_stats._DISTRIBUTION`: `< 5`, `< 10`, `< 20`, else) and they are
 * INCLUSIVE, which is what a label built out of them can say truthfully: a flight
 * of 4 minutes is in the first band and one of 20 is in the last.
 *
 * **A flight of zero minutes is in NO band**, by the route's decision and for a
 * good reason: a duration of zero is a flight nobody wrote a duration for, not a
 * short flight. It shows up as the gap between the bands' sum and `totals.flights`,
 * which `coverage.duration_min` names.
 *
 * A band the route stops sending disappears from the chart; a band it INVENTS is
 * dropped here rather than drawn with no bounds, because a bar with no label is a
 * bar nobody can read.
 */
const BAND_MINUTES: Record<string, [number, number | null]> = {
  UNDER_5: [1, 4],
  FROM_5_TO_10: [5, 9],
  FROM_10_TO_20: [10, 19],
  OVER_20: [20, null],
};

function bandsOf(raw: unknown): DurationBand[] {
  const out: DurationBand[] = [];
  for (const entry of list(raw)) {
    const band = text(either(entry, 'band', 'band'));
    const bounds = band === null ? undefined : BAND_MINUTES[band];
    if (band === null || bounds === undefined) continue;
    out.push({
      band,
      fromMin: bounds[0],
      toMin: bounds[1],
      flights: count(either(entry, 'flights', 'flights')),
    });
  }
  return out.sort((a, b) => a.fromMin - b.fromMin);
}

/**
 * The twenty-four hours, and the HOLES FILLED WITH ZERO.
 *
 * This is the one place a zero is written where the API sent nothing, and it is
 * not an exception to the rule of the header: an hour of the day that no flight
 * started in IS zero flights — the set is closed and we own both ends of it, so
 * nothing is being invented. Without this the chart would have a ragged x axis
 * and «nobody flies at 6 a.m.» would look like a gap in the data.
 */
function hoursOf(raw: unknown): HourTally[] {
  const flights = new Array<number>(24).fill(0);
  let seen = false;
  for (const entry of list(raw)) {
    const hour = figure(either(entry, 'hour', 'hour'));
    if (hour === null || hour < 0 || hour > 23) continue;
    flights[Math.round(hour)] += count(either(entry, 'flights', 'flights'));
    seen = true;
  }
  if (!seen) return [];
  return flights.map((value, hour) => ({ hour, flights: value }));
}

function cellsOf(raw: unknown): LocationCell[] {
  const out: LocationCell[] = [];
  for (const entry of list(raw)) {
    const lat = figure(either(entry, 'lat', 'lat'));
    const lon = figure(either(entry, 'lon', 'lon'));
    // Out of range is dropped rather than clamped: MapLibre draws a latitude of
    // 200 somewhere, silently, and «somewhere» on a map of where somebody flies
    // is worse than one cell fewer.
    if (lat === null || lon === null) continue;
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180) continue;
    out.push({ lat, lon, flights: count(either(entry, 'flights', 'flights')) });
  }
  return out;
}

function topOf(raw: unknown): TopFlight[] {
  const out: TopFlight[] = [];
  for (const entry of list(raw)) {
    const id = text(either(entry, 'id', 'id')) ?? text(either(entry, 'flight_id', 'flightId'));
    if (id === null) continue;
    out.push({
      id,
      flownOn: text(either(entry, 'flown_on', 'flownOn')),
      // `name` is what the route sends, and it is never empty: `display_name` when
      // somebody named the flight and the ISO date otherwise. `display_name` stays
      // in the chain because it is the column's own name and costs nothing.
      name:
        text(either(entry, 'name', 'name')) ?? text(either(entry, 'display_name', 'displayName')),
      durationMin: figure(either(entry, 'duration_min', 'durationMin')),
      // The furthest point from take-off. `max_distance_m` is the COLUMN's name and
      // `distance_from_home_m` is the wire's, and the wire's is the one that arrives.
      maxDistanceM:
        figure(either(entry, 'distance_from_home_m', 'distanceFromHomeM')) ??
        figure(either(entry, 'max_distance_m', 'maxDistanceM')),
      hasTelemetry: either(entry, 'has_telemetry', 'hasTelemetry') === true,
    });
  }
  return out;
}

function pilotsOf(raw: unknown): PilotTally[] {
  const out: PilotTally[] = [];
  for (const entry of list(raw)) {
    const name =
      text(either(entry, 'name', 'name')) ?? text(either(entry, 'pilot_name', 'pilotName'));
    if (name === null) continue;
    out.push({
      name,
      // The wire (58b) carries three fixed windows; the panel's year is the 365-day one.
      flights: count(
        either(entry, 'flights_365', 'flights365') ?? either(entry, 'flights', 'flights'),
      ),
      durationMin: figure(
        either(entry, 'minutes_365', 'minutes365') ?? either(entry, 'duration_min', 'durationMin'),
      ),
    });
  }
  return out;
}

/**
 * The whole payload, or `null` when there is nothing readable at all.
 *
 * `null` is «hoy no puedo decir cuántos son» and the panel prints the section's
 * unavailable state — never zeros, which would read as «no has volado nunca».
 * That distinction is the one `lib/stats.ts` already writes down for the public
 * figures, one floor up.
 */
export function readFlightStats(raw: unknown): FlightStats | null {
  if (!isRecord(raw)) return null;
  const activity = isRecord(raw.activity) ? raw.activity : {};
  return {
    totals: totalsOf(raw.totals),
    maxima: maximaOf(raw.maxima),
    averages: averagesOf(raw.averages),
    activity: {
      byDay: daysOf(either(activity, 'by_day', 'byDay')),
      byMonth: monthsOf(either(activity, 'by_month', 'byMonth')),
    },
    byAircraft: aircraftOf(either(raw, 'by_aircraft', 'byAircraft')),
    byBattery: batteriesOf(either(raw, 'by_battery', 'byBattery')),
    byDuration: bandsOf(either(raw, 'by_duration', 'byDuration')),
    byHour: hoursOf(either(raw, 'by_hour', 'byHour')),
    // `home_cells` and not `locations`: the route's name says what the cells ARE —
    // the square-kilometre cell each flight TOOK OFF from — and this reader asked
    // for a word the route has never sent, so the map has been empty since wave 58.
    locations: cellsOf(either(raw, 'home_cells', 'homeCells')),
    // Both lists are TOP-LEVEL on the wire (`top_longest`, `top_farthest`) and
    // never nested under a `top` object, and «farthest» is the spelling that
    // arrives. The reader's own shape keeps its nesting and its `furthest`, because
    // that is what the section reads and renaming it would be a second edit for no
    // gain — the translation happens here, once, which is this file's whole job.
    top: {
      longest: topOf(either(raw, 'top_longest', 'topLongest')),
      furthest: topOf(either(raw, 'top_farthest', 'topFarthest')),
    },
    byPilot: pilotsOf(either(raw, 'by_pilot', 'byPilot')),
    asOf: text(either(raw, 'as_of', 'asOf')),
  };
}

// ---------------------------------------------------------------------------
// 3 · What the screen asks of the numbers
// ---------------------------------------------------------------------------

/**
 * Is there anything at all to draw?
 *
 * A studio that has never flown gets ONE honest sentence and not eleven panels
 * of dashes. The question is asked over the flights the API counted and not over
 * the length of a list: a payload whose lists all failed to parse is still a
 * studio with flights, and answering «no has volado» there would be a lie about
 * the studio instead of a report about us.
 */
export function hasFlights(stats: FlightStats | null): boolean {
  if (stats === null) return false;
  const flights = stats.totals.flights;
  if (flights !== null) return flights > 0;
  return stats.activity.byDay.length > 0 || stats.byAircraft.length > 0;
}

/** `754` → `X h YY min`, in the two words the catalogue holds. Minutes are the
 *  unit the whole product stores flight time in (`AircraftHours.total_minutes`),
 *  so nothing is converted on the way in. */
export function asHours(
  minutes: number | null,
  hourUnit: string,
  minuteUnit: string,
): string | null {
  if (minutes === null || !Number.isFinite(minutes) || minutes < 0) return null;
  const whole = Math.round(minutes);
  return `${Math.floor(whole / 60)} ${hourUnit} ${String(whole % 60).padStart(2, '0')} ${minuteUnit}`;
}

/**
 * The five steps of the activity map, worked out from THIS studio's own year.
 *
 * Fixed thresholds (1, 2, 4, 8) would paint a studio that flies twice a week in
 * one tone and one that flies twenty times a day in another, so the same drawing
 * would mean two different things. The scale is quantile-ish over the days that
 * have at least one flight: the busiest day is always the darkest, which is what
 * makes a year readable at a glance.
 *
 * Returns the upper bound of each of the four lower steps; anything above the
 * last one is the darkest. An empty year returns four zeros and every day is
 * painted as «nothing», which is the truth.
 */
export function activitySteps(days: readonly ActivityDay[]): [number, number, number, number] {
  const busy = days
    .map((day) => day.flights)
    .filter((flights) => flights > 0)
    .sort((a, b) => a - b);
  if (busy.length === 0) return [0, 0, 0, 0];
  const at = (fraction: number) =>
    busy[Math.min(busy.length - 1, Math.floor(busy.length * fraction))];
  // Monotonic by construction, and de-duplicated by `Math.max`: a studio whose
  // every flying day has exactly one flight collapses the four steps onto 1, and
  // then there are two tones —nothing and something— which is all the data can
  // say.
  const one = Math.max(1, at(0.25));
  const two = Math.max(one, at(0.5));
  const three = Math.max(two, at(0.75));
  const four = Math.max(three, at(0.9));
  return [one, two, three, four];
}

/** Which of the five tones a day falls in: `0` = no flights, `4` = the busiest. */
export function activityStep(flights: number, steps: readonly number[]): 0 | 1 | 2 | 3 | 4 {
  if (flights <= 0) return 0;
  if (flights <= steps[0]) return 1;
  if (flights <= steps[1]) return 2;
  if (flights <= steps[2]) return 3;
  return 4;
}
