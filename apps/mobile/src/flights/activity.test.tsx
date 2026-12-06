// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen } from '@testing-library/react-native';
import { es } from '@/i18n/es';
import WIRE from '../../../web/src/fixtures/flight-stats-sample.json';
import { ActivityBlock, MonthList } from './ActivityBlock';
import {
  byAircraft,
  byBattery,
  byHour,
  byMonth,
  type FlightStats,
  flewNothing,
  MAX_MONTH_ROWS,
} from './activity';

/**
 * «ACTIVIDAD», over the SHAPE THE ROUTE SENDS and not over one written here.
 *
 * ## The fixture is the WEB's, read across the tree on purpose
 *
 * `apps/web/src/fixtures/flight-stats-sample.json` is what wave 77a re-generated
 * against the real body of `GET /v1/flights/stats`, and what
 * `apps/api/tests/test_panel_fixtures.py` crosses key by key against the Pydantic
 * models FastAPI serialises. So it is the only sample in this repository that is
 * on the ROUTE's side of the wire.
 *
 * A copy under `src/flights/` was the obvious alternative and it is the failure
 * 77a paid for: «a development mock written looking at the reader is not a preview,
 * it is a second wrong side that agrees with the first». Two samples drift, and the
 * one that drifts is always the one nobody generates.
 *
 * ## TWO guards, and the second is the one that catches what 77a could not
 *
 * 1. **`const WIRE_STATS: FlightStats = WIRE`**, with no cast anywhere. `tsc`
 *    checks the fixture structurally against `components['schemas']['FlightStats']`
 *    — the GENERATED types — so a field the API renames breaks the build here.
 * 2. **`onlyDeclaredFields`**, a deep proxy that THROWS when the section reads a
 *    key the answer does not carry. That is the half a name guard cannot do: the
 *    broken reader of 77a «did not name the API's fields — it named its own», so a
 *    check on names would have stayed green throughout. What crosses the behaviour
 *    is rendering the real component over the real shape and refusing to invent.
 */
const WIRE_STATS: FlightStats = WIRE;

jest.mock('expo-router', () => ({ useRouter: () => ({ push: jest.fn() }) }));

/**
 * The session, faked at ONE seam: the catalogue and the language.
 *
 * The real `SessionProvider` would drag in the keychain, the offline queue and a
 * client, none of which this section touches — it takes its answer as a prop. The
 * catalogue is the REAL one (`es`), because half of what is asserted here is that
 * a sentence exists in it and gets printed.
 */
jest.mock('@/session/SessionProvider', () => ({
  useSession: () => ({ copy: require('@/i18n/es').es, locale: 'es' }),
}));

const words = es.flights.stats;

/**
 * A deep proxy that allows only what the object HAS, and throws otherwise.
 *
 * `Reflect.has` and not `Object.hasOwn`, so an array keeps `map`, `length` and its
 * iterator while a data field that is not there still throws — which is the whole
 * point: `row.duration_min` over a wire that says `minutes` is a read of nothing,
 * and in production that is a dash under every bar rather than an error.
 *
 * Symbols pass: React, Jest and the runtime probe for them (`Symbol.iterator`,
 * `Symbol.toPrimitive`, the async ones), and a probe is not a claim about the wire.
 */
function onlyDeclaredFields<T>(value: T, path = 'stats'): T {
  if (value === null || typeof value !== 'object') return value;
  return new Proxy(value as object, {
    get(target, key, receiver) {
      if (typeof key === 'symbol') return Reflect.get(target, key, receiver);
      if (!Reflect.has(target, key)) {
        throw new Error(
          `the section read \`${path}.${key}\`, which GET /v1/flights/stats does not send`,
        );
      }
      return onlyDeclaredFields(Reflect.get(target, key, receiver), `${path}.${key}`);
    },
  }) as T;
}

/** The same answer with no flight inside the window. The window is NOT empty. */
const NOTHING_FLOWN: FlightStats = {
  ...WIRE_STATS,
  totals: { ...WIRE_STATS.totals, flights: 0, minutes: 0 },
  by_aircraft: [],
  by_battery: [],
  by_hour: WIRE_STATS.by_hour.map((slot) => ({ ...slot, flights: 0 })),
  top_longest: [],
  top_farthest: [],
};

describe('what the logbook adds up', () => {
  it('reads ONLY fields the generated schema declares', async () => {
    // The guard is the proxy, so the assertion is that this renders at all. A
    // field the section invented throws out of the render with its own name in
    // the message.
    await render(
      <ActivityBlock
        n="02"
        state={{ kind: 'read', stats: onlyDeclaredFields(WIRE_STATS) }}
        onRetry={jest.fn()}
      />,
    );
    // The four lists are on screen, so the read really went through the proxy —
    // and `byMonth` is the one that reads `activity.by_month` and `range`, which
    // nothing else in this section touches.
    expect(screen.getByText(words.byMonth)).toBeTruthy();
    expect(screen.getByText(words.byAircraft)).toBeTruthy();
    expect(screen.getByText(words.byBattery)).toBeTruthy();
    expect(screen.getByText(words.byHour)).toBeTruthy();
  });

  it('says what the window is, with the API’s own dates and never a computed one', async () => {
    await render(
      <ActivityBlock n="02" state={{ kind: 'read', stats: WIRE_STATS }} onRetry={jest.fn()} />,
    );
    // `range` is what the route answers; it can be CLAMPED, so it is what gets
    // printed. 2025-09-12 → 2026-09-08 in this fixture.
    expect(screen.getByText(/Los últimos 12 meses · 12 sept 2025 – 08 sept 2026/)).toBeTruthy();
  });

  it('draws the three lists with a figure beside every bar', async () => {
    await render(
      <ActivityBlock n="02" state={{ kind: 'read', stats: WIRE_STATS }} onRetry={jest.fn()} />,
    );

    expect(screen.getByText(words.byAircraft)).toBeTruthy();
    expect(screen.getByText(words.byBattery)).toBeTruthy();
    expect(screen.getByText(words.byHour)).toBeTruthy();

    // The busiest aircraft of the fixture, with its count and its flight time.
    expect(screen.getByText('DJI Mini 3 Pro')).toBeTruthy();
    expect(screen.getByLabelText(/DJI Mini 3 Pro · 512 vuelos · 125 h 53 min/)).toBeTruthy();
    // A length is not a fact for whoever cannot see it: every row publishes ONE
    // sentence carrying the name, the count and the second line.
    expect(screen.getByLabelText(/DJI Mini 3 Pro/).props.accessible).toBe(true);
  });

  it('labels a battery the inventory does not hold, and never hides the row', async () => {
    await render(
      <ActivityBlock n="02" state={{ kind: 'read', stats: WIRE_STATS }} onRetry={jest.fn()} />,
    );
    const unpaired = WIRE_STATS.by_battery.find((row) => row.equipment_id === null);
    if (!unpaired) throw new Error('the fixture no longer carries an unpaired pack');
    // Its label falls back to the SERIAL, which is the only identifier it has.
    expect(screen.getByText(unpaired.battery_sn)).toBeTruthy();
    expect(screen.getAllByText(new RegExp(words.unpaired)).length).toBeGreaterThan(0);
  });

  it('offers the replay only where there is a black box to replay', async () => {
    await render(
      <ActivityBlock n="02" state={{ kind: 'read', stats: WIRE_STATS }} onRetry={jest.fn()} />,
    );
    expect(screen.getByText(words.topLongest)).toBeTruthy();

    const withBox = WIRE_STATS.top_longest.filter((flight) => flight.has_telemetry).length;
    // `Reproducir` is the sheet's own word — one action, one label.
    expect(screen.getAllByText(es.replay.open)).toHaveLength(withBox);
    const without = WIRE_STATS.top_longest.length - withBox;
    expect(screen.queryAllByText(words.noBlackBox)).toHaveLength(without);
  });

  it('while the sums are in flight, says so instead of leaving a hole', async () => {
    await render(<ActivityBlock n="02" state={{ kind: 'loading' }} onRetry={jest.fn()} />);
    expect(screen.getByText(es.common.loading)).toBeTruthy();
    // And no figure of any kind, least of all a zero.
    expect(screen.queryByText(words.byAircraft)).toBeNull();
    expect(screen.queryByText('0')).toBeNull();
  });

  it('a failed read paints NOTHING and says so, with the way back', async () => {
    const retry = jest.fn();
    await render(<ActivityBlock n="02" state={{ kind: 'failed' }} onRetry={retry} />);

    expect(screen.getByText(words.failed)).toBeTruthy();
    expect(screen.getByText(words.failedBody)).toBeTruthy();
    expect(screen.getByText(es.flights.retry)).toBeTruthy();
    // THE POINT of this test: not one invented figure. «0 vuelos por aeronave»
    // over a read that never arrived is the screen asserting something about the
    // world, which is the one thing `flight_stats` itself refuses to do.
    expect(screen.queryByText(words.byAircraft)).toBeNull();
    expect(screen.queryByText(words.topLongest)).toBeNull();
    expect(screen.queryByText('0')).toBeNull();
  });

  it('with no flight inside the window, says THAT and not «no has volado»', async () => {
    await render(
      <ActivityBlock n="02" state={{ kind: 'read', stats: NOTHING_FLOWN }} onRetry={jest.fn()} />,
    );
    expect(screen.getByText(words.empty)).toBeTruthy();
    expect(screen.getByText(words.emptyBody)).toBeTruthy();
    // The lists are gone with it: there is nothing to compare.
    expect(screen.queryByText(words.byAircraft)).toBeNull();
  });
});

/**
 * HOW MANY HOST NODES A RENDERED TREE COSTS, counted the way wave 78 counted the
 * 454 of the grid it refused.
 *
 * A host node is one with a STRING type — `View`, `Text` — which is what becomes a
 * real `UIView` on the far side of the bridge. A component is not one: `MonthList`
 * and `Kicker` render into the tree and cost nothing themselves, which is exactly
 * why the budget is written in hosts and not in elements.
 */
function hostNodes(node: unknown): number {
  if (node === null || typeof node !== 'object') return 0;
  if (Array.isArray(node))
    return node.reduce((total: number, child) => total + hostNodes(child), 0);
  const json = node as { type?: unknown; children?: unknown };
  return (typeof json.type === 'string' ? 1 : 0) + hostNodes(json.children);
}

/**
 * THE YEAR AS TWELVE MONTH ROWS — the shape that replaced the grid wave 78
 * measured and refused.
 *
 * Every assertion here is over the SAME fixture the rest of this file uses, whose
 * window (`2025-09-12 → 2026-09-08`) is the one the phone actually asks for: no
 * `from`/`to` at all, so the route answers its own 365 days.
 */
describe('the year, month by month', () => {
  it('enumerates the calendar months the WINDOW touches, and there are thirteen', () => {
    const rows = byMonth(WIRE_STATS, 'es', 'min');
    // A 365-day window ends mid-month, so it touches thirteen months and not
    // twelve — a partial September at each end. Dropping one would lose the 42
    // flights the first one carries out of a total the line above prints.
    expect(rows.map((row) => row.key)).toEqual([
      '2025-09',
      '2025-10',
      '2025-11',
      '2025-12',
      '2026-01',
      '2026-02',
      '2026-03',
      '2026-04',
      '2026-05',
      '2026-06',
      '2026-07',
      '2026-08',
      '2026-09',
    ]);
    // Chronological, so the CURRENT month is last — the web's grid runs oldest on
    // the left and today on the right (`ActivityMap.astro` builds from `gridStart`
    // rightwards), and twelve rows are that same line stood on end.
    expect(rows[0]?.key).toBe('2025-09');
    expect(rows[rows.length - 1]?.key).toBe('2026-09');
  });

  it('draws a month with NO flights, because an empty month is an answer', () => {
    // The fixture flew every month, so the case is built: March removed from the
    // answer is a studio that did not fly in March, and the row must stay.
    const noMarch: FlightStats = {
      ...WIRE_STATS,
      activity: {
        ...WIRE_STATS.activity,
        by_month: WIRE_STATS.activity.by_month.filter((month) => month.month !== '2026-03-01'),
      },
    };
    const rows = byMonth(noMarch, 'es', 'min');
    expect(rows).toHaveLength(13);
    const march = rows.find((row) => row.key === '2026-03');
    expect(march).toBeTruthy();
    expect(march?.flights).toBe(0);
    // No bar and no flight time: «0 min» over a month nobody flew is a
    // measurement nobody took.
    expect(march?.fraction).toBe(0);
    expect(march?.note).toBeNull();
  });

  it('is proportional to the busiest MONTH, and never to another list’s top', () => {
    const rows = byMonth(WIRE_STATS, 'es', 'min');
    const top = Math.max(...WIRE_STATS.activity.by_month.map((month) => month.flights));
    expect(top).toBe(119);
    const busiest = rows.find((row) => row.flights === top);
    expect(busiest?.key).toBe('2026-07');
    expect(busiest?.fraction).toBe(1);
    for (const row of rows) expect(row.fraction).toBeCloseTo(row.flights / top, 10);
    // The aircraft list's own top is 512, so sharing a scale would flatten every
    // month into a sliver. Two lists, two questions.
    expect(Math.max(...WIRE_STATS.by_aircraft.map((row) => row.flights))).toBe(512);
  });

  it('writes the YEAR into every label, because the list holds September twice', () => {
    const rows = byMonth(WIRE_STATS, 'es', 'min');
    expect(rows[0]?.label).toBe('sept 25');
    expect(rows[rows.length - 1]?.label).toBe('sept 26');
    // Without the year those two rows are «sept» and «sept» with different
    // figures, which is a puzzle and not a label.
    expect(new Set(rows.map((row) => row.label)).size).toBe(rows.length);
  });

  it('speaks the month LONG, because «sept 25» read aloud is not a date', () => {
    const rows = byMonth(WIRE_STATS, 'es', 'min');
    expect(rows[0]?.spoken).toBe('septiembre de 2025');
    const english = byMonth(WIRE_STATS, 'en', 'min');
    expect(english[0]?.spoken).toBe('September 2025');
    // The column keeps the short spelling in both, and seven glyphs is the widest
    // it ever is — which is the measure `MONTH_LABEL_FLEX` was sized against.
    expect(english[0]?.label).toBe('Sept 25');
    for (const row of [...rows, ...english]) expect(row.label.length).toBeLessThanOrEqual(7);
  });

  it('caps the rows, so a ten-year window is not 121 rows on a phone', () => {
    // `MAX_RANGE_DAYS` on the route is 3653, so this is a window a caller can ask
    // for. What it gets is the most recent thirteen, and the line above the list
    // still prints the window the API answered.
    const decade: FlightStats = {
      ...WIRE_STATS,
      range: { ...WIRE_STATS.range, from: '2016-09-12' },
    };
    const rows = byMonth(decade, 'es', 'min');
    expect(rows).toHaveLength(MAX_MONTH_ROWS);
    expect(rows[rows.length - 1]?.key).toBe('2026-09');
  });

  it('draws NOTHING when the window’s own dates do not parse', () => {
    // Figures over months nobody can name would be a claim about a year this
    // phone invented. The line above the list is already printing the dates raw.
    const broken: FlightStats = {
      ...WIRE_STATS,
      range: { ...WIRE_STATS.range, from: 'not-a-date' },
    };
    expect(byMonth(broken, 'es', 'min')).toEqual([]);
    const backwards: FlightStats = {
      ...WIRE_STATS,
      range: { ...WIRE_STATS.range, from: '2026-09-01', to: '2025-09-01' },
    };
    expect(byMonth(backwards, 'es', 'min')).toEqual([]);
  });

  it('never parses a wire date through `new Date(string)`', () => {
    // A month of the answer read as `new Date('2026-03-01')` is midnight UTC seen
    // through the runtime's zone, so a phone west of Greenwich would file March's
    // flights under February — with nothing going red. The months are integers
    // here, and the proof is that the answer does not move with the zone.
    const shifted: FlightStats = {
      ...WIRE_STATS,
      activity: {
        ...WIRE_STATS.activity,
        // The wire sends the first of the month; the reader must also take the
        // bare `YYYY-MM` the web's own reader normalises to.
        by_month: WIRE_STATS.activity.by_month.map((month) => ({
          ...month,
          month: month.month.slice(0, 7),
        })),
      },
    };
    expect(byMonth(shifted, 'es', 'min').map((row) => row.flights)).toEqual(
      byMonth(WIRE_STATS, 'es', 'min').map((row) => row.flights),
    );
  });

  it('publishes ONE accessible sentence a row, with the long month in it', async () => {
    await render(
      <ActivityBlock n="02" state={{ kind: 'read', stats: WIRE_STATS }} onRetry={jest.fn()} />,
    );
    expect(screen.getByText(words.byMonth)).toBeTruthy();
    // The busiest month of the fixture, with its count and its flight time.
    expect(screen.getByText('jul 26')).toBeTruthy();
    const july = screen.getByLabelText('julio de 2026 · 119 vuelos · 29 h 29 min');
    expect(july.props.accessible).toBe(true);
    // And the figure is INK beside the bar, not only a width.
    expect(screen.getByText('119 · 29 h 29 min')).toBeTruthy();
  });

  it('costs FIVE host nodes a row, so twelve months are 60', async () => {
    const rows = byMonth(WIRE_STATS, 'es', 'min');
    expect(rows).toHaveLength(13);
    // The marginal cost of a row, measured by subtracting two renders rather than
    // asserted against a total — a section that grows a wrapper is caught even if
    // somebody also removes one from the chrome.
    const whole = hostNodes(
      (await render(<MonthList label={words.byMonth} rows={rows} />)).toJSON(),
    );
    const one = hostNodes(
      (await render(<MonthList label={words.byMonth} rows={rows.slice(0, 1)} />)).toJSON(),
    );
    const perRow = (whole - one) / (rows.length - 1);
    expect(perRow).toBe(5);
    // The budget, as wave 79d wrote it before drawing anything: 60 for twelve.
    expect(perRow * 12).toBeLessThanOrEqual(60);
    // And what the real thirteen-month answer costs, section chrome included.
    expect(whole).toBe(68);
  });

  it('says nothing at all rather than an empty sentence', async () => {
    // There is no `noMonth` in the catalogue on purpose: the rows come from the
    // window, so the only way this list is empty is a window that did not parse —
    // and then the line above it is already printing those dates raw.
    await render(<MonthList label={words.byMonth} rows={[]} />);
    expect(screen.queryByText(words.byMonth)).toBeNull();
  });
});

/**
 * The arithmetic, asserted without rendering anything — the property `Grid.tsx`
 * already writes down for `columnsFor`.
 */
describe('the proportion of a row', () => {
  const labels = { minutesShort: 'min', unpaired: 'sin emparejar', hourSuffix: 'h' };

  it('is against the busiest row of ITS OWN list, never against the total', () => {
    const aircraft = byAircraft(WIRE_STATS, labels);
    const [first] = aircraft.rows;
    if (!first) throw new Error('the fixture no longer carries an aircraft');
    // The busiest row of a list is always full width, whatever the other lists hold.
    expect(first.fraction).toBe(1);
    const top = Math.max(...WIRE_STATS.by_aircraft.map((row) => row.flights));
    for (const [index, row] of aircraft.rows.entries()) {
      expect(row.fraction).toBeCloseTo((WIRE_STATS.by_aircraft[index]?.flights ?? 0) / top, 10);
    }
  });

  it('is 0 and never NaN when a list has no flights at all', () => {
    const hours = byHour(NOTHING_FLOWN, labels);
    // Every slot filtered out, so there is no list and no division.
    expect(hours.rows).toEqual([]);
    const battery = byBattery(NOTHING_FLOWN, labels);
    expect(battery.rows).toEqual([]);
  });

  it('keeps only the hours that HAVE flights, and pads them to two digits', () => {
    const hours = byHour(WIRE_STATS, labels);
    const flown = WIRE_STATS.by_hour.filter((slot) => slot.flights > 0);
    expect(hours.rows).toHaveLength(flown.length);
    expect(hours.rows.length).toBeLessThan(24);
    for (const row of hours.rows) expect(row.label).toMatch(/^\d{2} h$/);
    // A list of eighteen rows saying «0» buries the six that carry the day's shape.
    for (const row of hours.rows) expect(row.flights).toBeGreaterThan(0);
  });

  it('carries what the route left out of its OWN answer', async () => {
    const capped: FlightStats = { ...WIRE_STATS, aircraft_omitted: 2 };
    expect(byAircraft(capped, labels).omitted).toBe(2);
    await render(
      <ActivityBlock n="02" state={{ kind: 'read', stats: capped }} onRetry={jest.fn()} />,
    );
    expect(screen.getByText(`2 ${words.omitted}`)).toBeTruthy();
  });

  it('reads «flew nothing» off the TOTAL and never off the three lists', () => {
    // `by_battery` is empty on almost every real studio — a pack is only named by
    // an imported record — so «all three lists are empty» would print «no has
    // volado» over a logbook with flights in it.
    const noPacks: FlightStats = { ...WIRE_STATS, by_battery: [] };
    expect(flewNothing(noPacks)).toBe(false);
    expect(flewNothing(NOTHING_FLOWN)).toBe(true);
    // And NOT `range.empty`, which means something else entirely: that `from` came
    // after `to`.
    const backwards: FlightStats = {
      ...WIRE_STATS,
      range: { ...WIRE_STATS.range, empty: true },
    };
    expect(flewNothing(backwards)).toBe(false);
  });
});
