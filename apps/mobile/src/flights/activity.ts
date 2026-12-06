// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import { formatDuration } from '@/format';
import type { Locale } from '@/i18n';

/**
 * WHAT THE LOGBOOK ADDS UP, for a phone — the CHEAP half of the studio's
 * «Actividad» block (`apps/web/src/components/flights/ActivityBlock.astro`,
 * wave 77a).
 *
 * That block is two halves and 77a named the price of each: «three lists of rows;
 * the year grid is the expensive half». This module is the arithmetic of the three
 * lists — flights per aircraft, per battery and per hour of the day over the last
 * twelve months — plus the three longest flights.
 *
 * **And the year, as TWELVE MONTH ROWS** (`byMonth`, wave 79d). The 53×7 grid of
 * 371 days is still not here and never will be in that shape: it was MEASURED and
 * it failed on nodes (454) and on legibility (cells of 5,4 pt whose only channel
 * is colour, with no `title` to hover on a phone) — `docs/MOBILE.md`, oleada 78
 * carril b, amended by this one. What replaced it is the shape that measurement
 * left on the table and that `apps/web/src/components/panel/flight-stats.ts`
 * already prepares in writing, «for the phone, where 365 cells do not fit»: a
 * fourth list, one row per calendar month of the window.
 *
 * ## It reads the GENERATED types and is deliberately NOT a normaliser
 *
 * The web has `components/panel/flight-stats.ts`, a hand-written reader that maps
 * every wire name to an interface of its own — and wave 77a had to open that file
 * because **seven of its names were wrong and nothing anywhere went red**: a
 * normaliser returns its own shapes, so the type checker agreed with whoever wrote
 * it last while five blocks of the panel painted empty in production for eleven
 * months.
 *
 * The phone is in the opposite position and the difference is the whole reason this
 * file is thirty lines and not six hundred: `src/api/schema.ts` is GENERATED from
 * the API's own OpenAPI document and `apps/api/tests/test_mobile_openapi_client.py`
 * keeps it in step, so `by_aircraft[].minutes` is a name `tsc` checks. Writing a
 * second normaliser here would throw that away and re-import the exact failure —
 * a reader that names its own fields cannot be wrong about the wire, because it
 * never mentions it.
 *
 * So every type below is `components['schemas'][…]`, every field is read straight
 * off it, and `activity.test.ts` runs this module over
 * `apps/web/src/fixtures/flight-stats-sample.json` — the fixture 77a re-generated
 * against the real body of `GET /v1/flights/stats` — so a rename breaks the build
 * and a change of MEANING breaks a test.
 *
 * ## A proportion is against ITS OWN list, and never against the total
 *
 * Each bar is `flights / the busiest row of the same list`. Sharing one scale
 * across the three would make the battery list —where one pack of seven flights is
 * the ordinary state— a row of slivers, and the hour list a flat line. What the
 * three lists answer is «which of these, more», one question per list.
 *
 * And the figure travels as a NUMBER beside every bar: a width is not readable by
 * anyone who cannot see it, and `DESIGN.md`'s rule is that colour —or here, length—
 * is never the only channel.
 */

/** The whole answer of `GET /v1/flights/stats`, as the generated client declares it. */
export type FlightStats = components['schemas']['FlightStats'];
/** One of the three longest flights, with whether there is a black box to replay. */
export type TopFlight = components['schemas']['TopFlight'];

/**
 * One row of one list: a name, a count, a proportion and a second fact.
 *
 * `fraction` is `0..1` and is what the bar's width comes out of. It is computed
 * HERE and not in the component so the arithmetic can be asserted without
 * rendering anything — the property `Grid.tsx` already writes down for
 * `columnsFor`.
 */
export type ActivityRow = {
  /** Stable identity for the list's key. Never an index: rows are re-derived. */
  key: string;
  label: string;
  flights: number;
  /** `0..1` against the busiest row of THIS list. `0` when the list is all zeros. */
  fraction: number;
  /** Flight time, where the row carries any. `null` is «no consta» and prints grey. */
  note: string | null;
  /**
   * «sin emparejar», and it exists for ONE case that is the common one: a battery
   * the aircraft's log names by serial and the inventory does not hold. Measured
   * over the owner's own records, the packs a log mentions are in the inventory
   * zero times until somebody types them in — so the row stays and says what it
   * is, rather than disappearing.
   */
  tag: string | null;
};

/** One list, plus what the API left out of its OWN answer. */
export type ActivityList = {
  rows: ActivityRow[];
  /**
   * `aircraft_omitted` / `batteries_omitted`: the route caps its lists and says
   * how many it dropped. Printing it is the difference between «you fly two
   * aircraft» and «here are the two you fly most».
   */
  omitted: number;
};

/** The words the three lists need. They travel as arguments, never imported. */
export type ActivityLabels = {
  /** `min`, for the flight time under a row. */
  minutesShort: string;
  /** «sin emparejar» — a pack the inventory does not hold. */
  unpaired: string;
  /** The `h` that turns `8` into `08 h` in the hour list. */
  hourSuffix: string;
};

/**
 * The proportion of one row against the busiest of its list.
 *
 * A `top` of zero returns `0` and never `NaN`: a list of zeros is a list with no
 * shape, and `0/0` painted as a width is the one arithmetic that reaches the
 * screen as a crash instead of as a wrong figure.
 */
function share(flights: number, top: number): number {
  if (top <= 0 || flights <= 0) return 0;
  return Math.min(1, flights / top);
}

function busiest(rows: readonly { flights: number }[]): number {
  return rows.reduce((top, row) => (row.flights > top ? row.flights : top), 0);
}

/**
 * Flight time as the logbook already writes it. `formatDuration` and not a second
 * spelling: the count line at the top of this very screen prints «1 h 48 min` with
 * it, and a column of figures whose comma moves is a column nobody reads.
 *
 * **Zero is `null` and not «0 min».** A row the route emitted with no minutes is a
 * row nobody wrote a duration for — `coverage.duration_min` is what names how many
 * — and a zero printed as a measurement is the screen inventing one.
 */
function timeOf(minutes: number, minutesShort: string): string | null {
  return minutes > 0 ? formatDuration(minutes, minutesShort) : null;
}

/**
 * ONE MONTH OF THE YEAR, with the same four facts every other row carries plus the
 * month written out for whoever is listening instead of looking.
 *
 * `label` is the short form that goes in the column («sept 25»); `spoken` is the
 * long one («septiembre de 2025»). Two spellings of one month, and the second
 * exists because a screen reader pronouncing «sept 25» says «sept twenty-five»,
 * which is not a date. The web's grid does not have this problem — it puts the ISO
 * day in a `title` — and a phone has no `title`, so the sentence is composed here.
 */
export type MonthRow = ActivityRow & { spoken: string };

/**
 * The most month rows this list will ever draw, and it is thirteen and not twelve.
 *
 * A 365-day window is what the phone asks for (no `from`/`to` at all, see
 * `flights/index.tsx`) and it ENDS mid-month, so it touches **thirteen** calendar
 * months: `2025-09-12 → 2026-09-08` is a partial September, eleven whole months and
 * a partial September again. Twelve rows would therefore mean dropping one of the
 * two — and the first one carries 42 flights in the fixture, which the `totals`
 * line three lines above prints inside its 1.000. A section that silently loses
 * flights it is adding up is the failure this whole module is written against.
 *
 * So the rows are the calendar months the window TOUCHES, most recent last, capped
 * here. The cap matters for one reason: `MAX_RANGE_DAYS` on the route is 3653, so a
 * caller that ever passes a ten-year window would otherwise get 121 rows on a
 * phone. It gets the most recent thirteen, and the window line above the list —
 * which is the API's own `range` and never a computed one — still says what was
 * added up.
 */
export const MAX_MONTH_ROWS = 13;

/** `YYYY-MM` out of either spelling the wire can carry. Checked as a SHAPE. */
const MONTH_PREFIX = /^(\d{4})-(0[1-9]|1[0-2])(?:-\d{2})?$/;

/**
 * A month as ONE integer, so the twelve are enumerated by counting and not by
 * walking a calendar.
 *
 * `year * 12 + (month - 1)`: adding one to it is «the next month» in every month
 * of every year, with no leap day, no 31st that does not exist in the month after,
 * and above all **no `Date`**. `new Date('2026-03-01')` is midnight UTC read back
 * through the runtime's zone, and a phone in São Paulo would see it as February —
 * which is how a month row ends up in the wrong year with nothing going red. The
 * web's own reader refuses to parse these strings for the same reason and says so.
 */
function monthIndex(value: string): number | null {
  const matched = MONTH_PREFIX.exec(value);
  if (matched === null) return null;
  const year = Number(matched[1]);
  const month = Number(matched[2]);
  return year * 12 + (month - 1);
}

/** Back to `YYYY-MM`, which is this list's key and the wire's own prefix. */
function monthKey(index: number): string {
  const year = Math.floor(index / 12);
  const month = (index % 12) + 1;
  return `${String(year).padStart(4, '0')}-${String(month).padStart(2, '0')}`;
}

/**
 * The month's name in the reader's language, WRAPPED like everything else that
 * touches `Intl`.
 *
 * `format.ts` says why in full and the reason has not expired: the product has
 * already been bitten by a runtime with no ICU, **with no error at all**, so every
 * call here has a fallback that is the plain `YYYY-MM` — worse-looking, never
 * wrong. `node_modules/react-native` ships no document that promises Hermes has
 * month names, so it was MEASURED on the simulator instead (`docs/MOBILE.md`,
 * oleada 79d): `Intl.DateTimeFormat` answers «sept 25» and «septiembre de 2025» on
 * the device, which is what this is allowed to rest on.
 *
 * The day is pinned to the 1st in UTC and only the month and the year are ever
 * printed from it, so no zone can move the answer: the input already IS a month.
 */
function monthName(key: string, locale: Locale, options: Intl.DateTimeFormatOptions): string {
  try {
    const [year, month] = key.split('-').map(Number);
    if (!year || !month) return key;
    return new Intl.DateTimeFormat(locale === 'es' ? 'es-ES' : 'en-GB', options).format(
      new Date(Date.UTC(year, month - 1, 1)),
    );
  } catch {
    return key;
  }
}

/**
 * The short label without the apostrophe some ICU versions put before a
 * two-digit year: CLDR 47+ (Node 26, ICU 79) writes `en-GB` as «Sept ’25», which
 * is eight glyphs against the seven `MONTH_LABEL_FLEX` was sized for, while older
 * data (and Hermes on the device, measured in wave 79d) writes «Sept 25». Both
 * runtimes must print the same column, so the mark is dropped instead of trusted.
 */
function shortLabel(label: string): string {
  return label.replace(/\s*[’']\s*(?=\d)/u, ' ');
}

/**
 * THE YEAR AS TWELVE MONTH ROWS — the shape the discarded grid left on the table.
 *
 * ## The months come from the WINDOW, and the counts from the answer
 *
 * Two different sources on purpose. `activity.by_month` only carries months that
 * have flights (`GROUP BY date_trunc('month', …)` emits no row for a month nobody
 * flew), so a list built from it alone would be a list with holes in it — and a
 * missing March reads as «March is not in this window» when what it means is
 * «zero flights in March». **An empty month is information**, and it is the one
 * fact a grid of squares gives away for free and a list has to go and fetch.
 *
 * So the rows are enumerated from `range.from` to `range.to` — the window the API
 * says it added up, never one this phone computed — and the counts are looked up in
 * `by_month`. A month with no answer is a row with `0`, a bar of nothing and no
 * flight time at all: `timeOf` returns `null` for zero minutes, because «0 min»
 * over a month nobody flew is a measurement nobody took.
 *
 * ## The proportion is against the busiest MONTH, like every other list here
 *
 * `flights / the busiest row of this same list`, which for the fixture makes July
 * (119) the full-width row and the partial September (15) an eighth of it. Sharing
 * a scale with the aircraft list would be comparing a month against a drone.
 *
 * ## The label carries the YEAR, and that is not decoration
 *
 * «sept 25», not «sept». The list can hold the same month TWICE — a 365-day window
 * touches thirteen calendar months and both ends are the same month one year apart —
 * so without the year the first and the last row of the real answer are two rows
 * reading «sept» with different figures, which is a puzzle and not a label. It is on
 * every row and not only on the ambiguous ones because a column whose labels change
 * shape from row to row is a column that does not line up, and lining up is the
 * whole reason these figures are mono.
 *
 * ## Chronological, and THE CURRENT MONTH IS LAST
 *
 * The studio's `ActivityMap.astro` builds its cells from `gridStart` (the Monday of
 * `from`) rightwards to `gridEnd`, so on the web the year reads oldest on the LEFT
 * and today on the RIGHT — and its month labels sit over the columns in that same
 * order. Twelve rows read top to bottom are that same line stood on end, so today
 * is at the BOTTOM. Reversing it would put the same data in the opposite direction
 * from the drawing this one replaces, on the same product, for the sake of saving a
 * reader one glance — and the glance is not saved either: the sum of the window is
 * three lines above, in `totals`.
 */
export function byMonth(stats: FlightStats, locale: Locale, minutesShort: string): MonthRow[] {
  const first = monthIndex(stats.range.from);
  const last = monthIndex(stats.range.to);
  // A window whose own dates do not parse draws NO rows rather than a year of
  // zeros: the figures would be a claim about months nobody can name.
  if (first === null || last === null || last < first) return [];

  const counted = new Map<string, { flights: number; minutes: number }>();
  for (const month of stats.activity.by_month) {
    const index = monthIndex(month.month);
    if (index === null) continue;
    counted.set(monthKey(index), { flights: month.flights, minutes: month.minutes });
  }

  const from = Math.max(first, last - (MAX_MONTH_ROWS - 1));
  const keys: string[] = [];
  for (let index = from; index <= last; index++) keys.push(monthKey(index));

  const top = keys.reduce((most, key) => Math.max(most, counted.get(key)?.flights ?? 0), 0);
  return keys.map((key) => {
    const found = counted.get(key);
    const flights = found?.flights ?? 0;
    return {
      key,
      label: shortLabel(monthName(key, locale, { month: 'short', year: '2-digit' })),
      spoken: monthName(key, locale, { month: 'long', year: 'numeric' }),
      flights,
      fraction: share(flights, top),
      note: timeOf(found?.minutes ?? 0, minutesShort),
      tag: null,
    };
  });
}

/** Flights per aircraft of the inventory, busiest first as the route sends them. */
export function byAircraft(stats: FlightStats, labels: ActivityLabels): ActivityList {
  const top = busiest(stats.by_aircraft);
  return {
    rows: stats.by_aircraft.map((row) => ({
      key: row.equipment_id,
      label: row.name,
      flights: row.flights,
      fraction: share(row.flights, top),
      note: timeOf(row.minutes, labels.minutesShort),
      tag: null,
    })),
    omitted: stats.aircraft_omitted,
  };
}

/**
 * Flights per battery, and the identity of a row is NOT always a name.
 *
 * `BatteryRow.name` is the inventory's word for the pack and it is `null` unless
 * somebody registered it; `battery_sn` is what the aircraft wrote down and is
 * always there. So the label falls back to the serial — which is a real
 * identifier and the only one an unregistered pack has — and the row carries
 * «sin emparejar» so nobody reads the serial as a model name.
 */
export function byBattery(stats: FlightStats, labels: ActivityLabels): ActivityList {
  const top = busiest(stats.by_battery);
  return {
    rows: stats.by_battery.map((row) => ({
      // The serial is unique per pack and is the key even for a registered one:
      // `equipment_id` is null exactly where the name is, so it cannot be the key.
      key: row.battery_sn,
      label: row.name ?? row.battery_sn,
      flights: row.flights,
      fraction: share(row.flights, top),
      note: timeOf(row.minutes, labels.minutesShort),
      tag: row.equipment_id === null ? labels.unpaired : null,
    })),
    omitted: stats.batteries_omitted,
  };
}

/**
 * Flights per hour of the day, and ONLY the hours that have any.
 *
 * The route sends all twenty-four, zeros included, and the studio's chart draws
 * every one of them because in a chart the GAP is the shape — twenty-four bars
 * read as a clock. A LIST is not a chart: eighteen rows saying «0» carry no
 * information and they bury the six that do. The pattern survives the filter
 * («08 h, 10 h, 12 h, 16 h, 17 h, 19 h» is the same day), and how many flights
 * recorded no hour at all is a fact the route publishes separately
 * (`coverage.hour_of_day`) rather than one this list can imply.
 *
 * The hour is padded to two digits so the column lines up, and `hourSuffix` is
 * the catalogue's — never a literal `h` in this file.
 */
export function byHour(stats: FlightStats, labels: ActivityLabels): ActivityList {
  const flown = stats.by_hour.filter((slot) => slot.flights > 0);
  const top = busiest(flown);
  return {
    rows: flown.map((slot) => ({
      key: String(slot.hour),
      label: `${String(slot.hour).padStart(2, '0')} ${labels.hourSuffix}`,
      flights: slot.flights,
      fraction: share(slot.flights, top),
      note: null,
      tag: null,
    })),
    // The route caps nothing here — a day has twenty-four hours — so there is
    // nothing that could have been left out.
    omitted: 0,
  };
}

/**
 * The three longest flights of the window.
 *
 * `top_longest` and not `top_farthest`, and the choice is the screen's question:
 * this is the LOGBOOK, whose columns are date, aircraft, place and duration, so
 * «the longest» is the row a reader can find in the list above. Distance from home
 * is a figure of the panel and needs the maxima beside it to be read at all.
 *
 * `name` is never empty on this wire — `display_name` when somebody named the
 * flight and the ISO date otherwise — so nothing here invents a placeholder.
 */
export function topLongest(stats: FlightStats): TopFlight[] {
  return stats.top_longest;
}

/**
 * Whether the window holds no flight at all, which is what the honest empty state
 * rests on.
 *
 * `totals.flights` and NOT the three lists: `by_battery` is empty on almost every
 * real studio (a pack is only named by an imported record) and `by_hour` is empty
 * for a book typed without times, so «all three lists are empty» would print «no
 * has volado» over a logbook with flights in it.
 *
 * And it is NOT `range.empty`, which means something else entirely: that `from`
 * came after `to`.
 */
export function flewNothing(stats: FlightStats): boolean {
  return stats.totals.flights === 0;
}
