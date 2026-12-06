// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { useWindowDimensions } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import STATS_WIRE from '../../../web/src/fixtures/flight-stats-sample.json';
import FlightScreen from '../../app/(app)/flights/[id]';
import FlightsScreen from '../../app/(app)/flights/index';
import type { FlightStats } from './activity';
import { rememberFlights } from './cache';

/**
 * THE LOGBOOK AND ITS SHEET, rendered.
 *
 * ## Where this file lives, and why it is not next to the screens
 *
 * `jest.config.js` matches `src/**` only, and that is not an oversight to route
 * around: `src/ui/safe-area.test.ts` walks every `.tsx` under `app/` and demands
 * it import `Screen` from the kit, so a test file placed beside a screen would be
 * read as a screen and go red. The screens are imported by relative path from
 * here, which is the same tree either way.
 *
 * ## What is faked, and it is one seam
 *
 * `@/api/client`, so `createApiClient` hands back a client whose `GET` answers
 * from a table — the shape `src/api/client.test.ts` uses, one layer up. Everything
 * else is the real thing: the real `SessionProvider` (so the credential, the 401
 * path and the studio's name behave as they do on a phone), the real catalogue,
 * the real kit, the real `flights/cache`. `expo-router` is faked because a screen
 * outside a navigator has no navigation object to ask.
 *
 * ## The WINDOW is mocked, and its default is a phone
 *
 * Since wave 69m the logbook draws two panes on a regular window, so this suite
 * has to be able to say how wide the window is. It is mocked at the hook's own
 * module and read back through `react-native`'s barrel — the pairing
 * `layout.test.ts` writes down — and **every test that does not say otherwise
 * runs at 393 pt, i.e. COMPACT**. That default is the evidence and not a
 * convenience: the nine tests this file shipped with are unchanged, so what they
 * assert is that a phone still draws exactly what it drew before.
 */

type Flight = components['schemas']['FlightOut'];
type Equipment = components['schemas']['EquipmentOut'];

/**
 * What the logbook adds up, in the shape the ROUTE sends.
 *
 * The web's fixture and not one written here, and with no cast: `activity.test.tsx`
 * carries the whole argument, and the short of it is that this is the only sample
 * in the repository that was generated against the real body of
 * `GET /v1/flights/stats`. None of its aircraft is the `DRONE` of this file, which
 * is what keeps `paneSettled`'s count of «DJI Mavic 3 Pro» about the sheet.
 */
const STATS: FlightStats = STATS_WIRE;
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockParams: { id?: string; selected?: string } = {};
/** Path → what the client answers. A path with no entry rejects, i.e. no line. */
const mockAnswers: Record<string, () => Promise<Answer>> = {};

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => mockRouter,
    // On a phone this fires when the tab comes back; here mounting IS the focus.
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => mockParams,
  };
});

// The vendor's own jest double. Nothing on these screens touches the queue — it
// is the checklist's — but `SessionProvider` imports it to hand the queue its
// port, and the real module throws on import with no native side to talk to.
jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);

jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(async () => JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' })),
  setItemAsync: jest.fn(async () => undefined),
  deleteItemAsync: jest.fn(async () => undefined),
}));

jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'es' }] }));

jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;

/** An iPhone 16 Pro in portrait: compact, and what the whole kit is composed for. */
const PHONE = { width: 393, height: 852, scale: 3, fontScale: 1 };
/** An iPad Pro 12.9" in portrait: regular by any measure, and the shape lane b is for. */
const IPAD = { width: 1024, height: 1366, scale: 2, fontScale: 1 };

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: (path: string) => {
      const answer = mockAnswers[path];
      // No entry means a TRANSPORT failure, which is what `openapi-fetch` does
      // with no line: it REJECTS. A resolved «empty» answer would be a friendlier
      // client than the real one, and that is how a screen ships untested.
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const refused = () => () => Promise.resolve({ error: { detail: 'no' }, response: { status: 500 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

/**
 * The fleet's one aircraft, typed against the generated client and NOT cast.
 *
 * A cast here would be the one thing this file cannot afford: the contract guard
 * (`apps/api/tests/test_mobile_openapi_client.py`) watches the operations, and
 * `tsc` is what watches the SHAPE — so a fixture that lies about `EquipmentOut`
 * would keep these tests green through a field rename.
 */
const DRONE: Equipment = {
  id: 'eq-1',
  category: 'DRONE_STAB',
  brand: 'DJI',
  model: 'Mavic 3 Pro',
  status: 'OPERATIONAL',
  specs_source: 'CATALOG',
  class_label_confirmed_at: '2026-01-01T00:00:00Z',
  code: '7K2P9QX',
  open_repairs: 0,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

function flight(over: Partial<Flight> = {}): Flight {
  return {
    id: 'fl-1',
    equipment_id: 'eq-1',
    flown_on: '2026-05-31',
    duration_min: 18,
    activity: null,
    created_at: '2026-06-01T00:00:00Z',
    end_time: null,
    has_telemetry: false,
    location_id: null,
    notes: null,
    pilot_name: null,
    place: 'Santander (Cantabria)',
    shoot_id: null,
    start_time: null,
    ...over,
  };
}

/** The 393 pt phone this kit is composed for, so the header can ask for insets. */
const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

async function paint(node: ReactNode) {
  // The provider is the real one, so it checks the stored credential against
  // `GET /v1/tenant` before it says «linked» — exactly as on a cold start.
  const { SessionProvider } = require('@/session/SessionProvider');
  const view = await render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>{node}</SessionProvider>
    </SafeAreaProvider>,
  );
  return view;
}

beforeEach(() => {
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockAnswers['/v1/equipment'] = ok([DRONE]);
  mockAnswers['/v1/flights/stats'] = ok(STATS);
  mockParams.id = undefined;
  mockParams.selected = undefined;
  mockRouter.push.mockClear();
  mockRouter.replace.mockClear();
  mockRouter.back.mockClear();
  dimensions.mockReturnValue(PHONE);
  rememberFlights([]);
});

describe('the logbook', () => {
  it('paints one card per flight and counts what is on the screen', async () => {
    mockAnswers['/v1/flights'] = ok([
      flight({ id: 'fl-1', duration_min: 18, flown_on: '2026-05-31' }),
      flight({ id: 'fl-2', duration_min: 90, flown_on: '2026-07-20', place: 'Playa de Castilla' }),
    ]);
    await paint(<FlightsScreen />);

    await waitFor(() => expect(screen.getByText('Libro de vuelo')).toBeTruthy());
    // The count is the studio's own line: how many, and how long in total.
    expect(screen.getByText(/2 vuelos · 1 h 48 min en total/)).toBeTruthy();
    // One card per flight, and the aircraft's name resolved against the fleet.
    expect(screen.getAllByText('DJI Mavic 3 Pro')).toHaveLength(2);
    expect(screen.getByText('Santander (Cantabria)')).toBeTruthy();
    expect(screen.getByText('Playa de Castilla')).toBeTruthy();
  });

  it('writes the singular when there is one flight', async () => {
    mockAnswers['/v1/flights'] = ok([flight({ duration_min: 45 })]);
    await paint(<FlightsScreen />);
    await waitFor(() => expect(screen.getByText(/1 vuelo · 45 min en total/)).toBeTruthy());
  });

  it('says what is missing and where the book fills from, with no way out', async () => {
    mockAnswers['/v1/flights'] = ok([]);
    await paint(<FlightsScreen />);

    await waitFor(() =>
      expect(screen.getByText('Aún no has registrado ningún vuelo')).toBeTruthy(),
    );
    expect(screen.getByText(/El libro se rellena desde el estudio/)).toBeTruthy();
    // There is nothing on this phone that can add a flight, so no action.
    expect(screen.queryByRole('button', { name: /anotar/i })).toBeNull();
    // And «Actividad» is NOT drawn: the sentence above already says what is
    // missing, so a second dashed box would be the same sentence twice.
    expect(screen.queryByText('Por aeronave')).toBeNull();
  });

  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers['/v1/flights'] = refused();
    await paint(<FlightsScreen />);

    await waitFor(() =>
      expect(screen.getByText('No se ha podido leer el libro de vuelo.')).toBeTruthy(),
    );
    expect(screen.getByText(/Volver a intentarlo/)).toBeTruthy();
    // A bad notice announces itself; `ui.test.tsx` pins the role on the kit.
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('with no line at all and nothing read yet, says so instead of failing', async () => {
    // No entry for `/v1/flights` in the table: the client rejects, which is what
    // no line looks like out of `openapi-fetch`.
    await paint(<FlightsScreen />);
    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
    expect(screen.getByText(/Este es el libro tal y como se leyó la última vez/)).toBeTruthy();
    // One outage, one sentence. «Actividad» is about the same failed connection,
    // so a second notice under it would be the product saying it twice.
    expect(screen.queryByText(/No se ha podido leer la actividad/)).toBeNull();
  });

  it('hangs «Actividad» under the book as the SECOND section of the screen', async () => {
    mockAnswers['/v1/flights'] = ok([flight()]);
    await paint(<FlightsScreen />);

    await waitFor(() => expect(screen.getByText('Por aeronave')).toBeTruthy());
    // `01` is the book and `02` is the sums: one index over one screen (#204).
    expect(screen.getByText(/\/\/ 01/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 02/)).toBeTruthy();
    // The three lists and the top three, all of it under the same header.
    expect(screen.getByText('Por batería')).toBeTruthy();
    expect(screen.getByText('Por hora del día')).toBeTruthy();
    expect(screen.getByText('Los tres vuelos más largos')).toBeTruthy();
  });

  it('a failed sums read costs the SECTION and never the book', async () => {
    mockAnswers['/v1/flights'] = ok([flight()]);
    mockAnswers['/v1/flights/stats'] = refused();
    await paint(<FlightsScreen />);

    await waitFor(() =>
      expect(screen.getByText('No se ha podido leer la actividad.')).toBeTruthy(),
    );
    // The book is untouched — the rule the fleet read already follows.
    expect(screen.getByText('DJI Mavic 3 Pro')).toBeTruthy();
    expect(screen.getByText(/1 vuelo · 18 min en total/)).toBeTruthy();
    // And not one invented figure under the header.
    expect(screen.queryByText('Por aeronave')).toBeNull();
  });

  it('with no line at all for the sums, says the same thing as a refusal', async () => {
    mockAnswers['/v1/flights'] = ok([flight()]);
    // No entry: the client REJECTS, which is «there was no answer». What a reader
    // can do about either is identical, so there is one sentence.
    delete mockAnswers['/v1/flights/stats'];
    await paint(<FlightsScreen />);

    await waitFor(() =>
      expect(screen.getByText('No se ha podido leer la actividad.')).toBeTruthy(),
    );
    expect(screen.getByText('DJI Mavic 3 Pro')).toBeTruthy();
  });
});

describe('the sheet of one flight', () => {
  it('renders the three blocks from the row the list handed it', async () => {
    const row = flight({
      id: 'fl-9',
      flown_on: '2026-05-31',
      start_time: '12:30:00',
      end_time: '12:48:00',
      duration_min: 18,
      pilot_name: 'Ana Pérez',
      activity: 'Planos generales',
      max_altitude_m: 120,
      max_distance_m: 336,
      track_points: 118,
      log_source: 'DJI',
      battery_sn: '0X8ZK6600FGHIJ',
      has_telemetry: true,
    });
    rememberFlights([row]);
    mockParams.id = 'fl-9';
    // The book must NOT be read: the row came with the tap.
    await paint(<FlightScreen />);

    await waitFor(() => expect(screen.getByText('Ana Pérez')).toBeTruthy());
    // 02 · el vuelo
    expect(screen.getByText('12:30 – 12:48')).toBeTruthy();
    expect(screen.getByText('DJI Mavic 3 Pro')).toBeTruthy();
    expect(screen.getByText('Planos generales')).toBeTruthy();
    // 03 · lo que midió, with Spanish figures and the height note
    expect(screen.getByText('18 min')).toBeTruthy();
    expect(screen.getByText('120 m')).toBeTruthy();
    expect(screen.getByText('336 m')).toBeTruthy();
    expect(screen.getByText(/sobre el punto de despegue/)).toBeTruthy();
    // 04 · la caja negra
    expect(screen.getByText('118')).toBeTruthy();
    expect(screen.getByText('DJI')).toBeTruthy();
    expect(screen.getByText('0X8ZK6600FGHIJ')).toBeTruthy();
    expect(screen.getByText(/Ver la reproducción en la web/)).toBeTruthy();
    // The numerals continue the screen's own `01`.
    expect(screen.getByText(/\/\/ 02/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 04/)).toBeTruthy();
    // The headline IS the date, so the date is not also a row: on the phone that
    // came out as the same fact twice, four points apart.
    expect(screen.getAllByText('31 may 2026')).toHaveLength(1);
    expect(screen.queryByText('Fecha')).toBeNull();
  });

  it('gives the headline to the name a black box wrote, and keeps the date', async () => {
    rememberFlights([flight({ id: 'fl-8', display_name: 'Costa quebrada' })]);
    mockParams.id = 'fl-8';
    await paint(<FlightScreen />);

    await waitFor(() => expect(screen.getByText('Costa quebrada')).toBeTruthy());
    // Now the date has nowhere else to be, so it takes its row back.
    expect(screen.getByText('Fecha')).toBeTruthy();
    expect(screen.getByText('31 may 2026')).toBeTruthy();
  });

  it('re-reads the page when the cache is cold, which is a deep link', async () => {
    mockAnswers['/v1/flights'] = ok([
      flight({ id: 'other', place: 'Liérganes' }),
      flight({ id: 'fl-7', place: 'Faro de Cabo Mayor', pilot_name: 'Luis Ruiz' }),
    ]);
    mockParams.id = 'fl-7';
    await paint(<FlightScreen />);

    await waitFor(() => expect(screen.getByText('Faro de Cabo Mayor')).toBeTruthy());
    expect(screen.getByText('Luis Ruiz')).toBeTruthy();
    // Nothing of the other row leaks into this sheet.
    expect(screen.queryByText('Liérganes')).toBeNull();
  });

  it('says a flight stores no telemetry, and offers no replay', async () => {
    rememberFlights([flight({ id: 'fl-3', has_telemetry: false })]);
    mockParams.id = 'fl-3';
    await paint(<FlightScreen />);

    await waitFor(() => expect(screen.getByText('Este vuelo no guarda telemetría.')).toBeTruthy());
    expect(screen.queryByText(/Ver la reproducción/)).toBeNull();
  });
});

/**
 * THE TWO PANES, which is the whole of wave 69m lane b.
 *
 * Every test here does the same thing the compact ones do and asserts the
 * opposite outcome, which is what makes the pair worth having: a list that
 * NAVIGATES and a list that CHOOSES look identical in a screenshot.
 */
describe('the logbook on a regular window', () => {
  const BOOK = [
    flight({ id: 'fl-1', duration_min: 18, flown_on: '2026-05-31', pilot_name: 'Ana Pérez' }),
    flight({
      id: 'fl-2',
      duration_min: 90,
      flown_on: '2026-07-20',
      place: 'Playa de Castilla',
      pilot_name: 'Luis Ruiz',
    }),
  ];

  beforeEach(() => {
    dimensions.mockReturnValue(IPAD);
    mockAnswers['/v1/flights'] = ok(BOOK);
  });

  /**
   * The pane has finished: its own fleet read has landed and the aircraft has a
   * NAME in the sheet — three occurrences, two cards plus the sheet.
   *
   * It is a real assertion (`FlightDetail` resolves `equipment_id` against
   * `/v1/equipment` on its own, in the pane exactly as in the route) and it is
   * also what keeps a state update from landing after the test has ended, which
   * React reports as an unwrapped `act`.
   */
  async function paneSettled() {
    await waitFor(() => expect(screen.getAllByText('DJI Mavic 3 Pro')).toHaveLength(3));
  }

  /**
   * A tap, with the work it starts allowed to finish inside the same `act`.
   *
   * Choosing a flight mounts the sheet, and the sheet reads the fleet: that read
   * resolves in a microtask AFTER the press has returned, so a bare
   * `fireEvent.press` leaves React applying state outside an act scope and
   * saying so on the console. The `await` inside is what drains it.
   */
  async function choose(label: string) {
    await act(async () => {
      fireEvent.press(screen.getByLabelText(label));
    });
  }

  it('draws the list and, with nothing chosen, says what the pane is for', async () => {
    await paint(<FlightsScreen />);

    await waitFor(() => expect(screen.getByText('Libro de vuelo')).toBeTruthy());
    // The book is all there, exactly as on a phone.
    expect(screen.getAllByText('DJI Mavic 3 Pro')).toHaveLength(2);
    expect(screen.getByText(/2 vuelos · 1 h 48 min en total/)).toBeTruthy();
    // And the right half says what it is waiting for rather than sitting blank.
    expect(screen.getByText('Elige un vuelo de la lista')).toBeTruthy();
    // Nothing of a sheet is on screen yet — not even the block headers. `02` IS
    // there, and it is «Actividad» in the master column, not the sheet.
    expect(screen.queryByText(/\/\/ 03/)).toBeNull();
  });

  it('SELECTS on a tap and draws the sheet beside the list, with no navigation', async () => {
    await paint(<FlightsScreen />);
    await waitFor(() => expect(screen.getByText('Elige un vuelo de la lista')).toBeTruthy());

    await choose('31 may 2026 · 18 min');

    // The sheet of THAT flight, drawn in the pane.
    await waitFor(() => expect(screen.getByText('Ana Pérez')).toBeTruthy());
    // TWICE: once in the card and once in the sheet. That repetition is the
    // shape of a master-detail and not a bug — the list is the index and the
    // pane is the page.
    expect(screen.getAllByText('Santander (Cantabria)')).toHaveLength(2);
    // The list did not go anywhere: this is one screen with two halves.
    expect(screen.getByText('Libro de vuelo')).toBeTruthy();
    expect(screen.getByText('Playa de Castilla')).toBeTruthy();
    // And the placeholder is gone.
    expect(screen.queryByText('Elige un vuelo de la lista')).toBeNull();
    // THE POINT: no push. A tap on an iPad is a choice, not a door.
    expect(mockRouter.push).not.toHaveBeenCalled();
    await paneSettled();
  });

  it('continues ONE index across the two panes: the sheet opens at 03', async () => {
    await paint(<FlightsScreen />);
    await waitFor(() => expect(screen.getByText('Libro de vuelo')).toBeTruthy());
    await choose('31 may 2026 · 18 min');

    // The left column has spent `01` on the book and `02` on «Actividad», so the
    // sheet on the right runs `03` … `06`. An index that restarted halfway across
    // the same screen is not an index (#204).
    await waitFor(() => expect(screen.getByText(/\/\/ 03/)).toBeTruthy());
    expect(screen.getByText(/\/\/ 04/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 05/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 06/)).toBeTruthy();
    // And exactly one of each of the column's own two, which is what makes it one
    // index and not two that happen to start in different places.
    expect(screen.getAllByText(/\/\/ 01/)).toHaveLength(1);
    expect(screen.getAllByText(/\/\/ 02/)).toHaveLength(1);
    await paneSettled();
  });

  it('draws «Actividad» in the MASTER column, on both shapes of window', async () => {
    await paint(<FlightsScreen />);
    // Under the book and beside the placeholder: the section is written once, so
    // the two panes cannot end up with two readings of the same twelve months.
    await waitFor(() => expect(screen.getByText('Por aeronave')).toBeTruthy());
    expect(screen.getByText('Elige un vuelo de la lista')).toBeTruthy();
  });

  it('publishes which card is chosen, and marks it with ink rather than a hue', async () => {
    await paint(<FlightsScreen />);
    await waitFor(() => expect(screen.getByText('Libro de vuelo')).toBeTruthy());

    expect(screen.getByLabelText('31 may 2026 · 18 min').props.accessibilityState).toMatchObject({
      selected: false,
    });
    await choose('31 may 2026 · 18 min');

    await waitFor(() =>
      expect(screen.getByLabelText('31 may 2026 · 18 min').props.accessibilityState).toMatchObject({
        selected: true,
      }),
    );
    // The other row stays unselected: choosing is not toggling.
    expect(
      screen.getByLabelText('20 jul 2026 · 1 h 30 min').props.accessibilityState,
    ).toMatchObject({ selected: false });
    await paneSettled();
  });

  it('swaps the pane when another flight is chosen', async () => {
    await paint(<FlightsScreen />);
    await waitFor(() => expect(screen.getByText('Libro de vuelo')).toBeTruthy());

    await choose('31 may 2026 · 18 min');
    await waitFor(() => expect(screen.getByText('Ana Pérez')).toBeTruthy());
    await choose('20 jul 2026 · 1 h 30 min');

    await waitFor(() => expect(screen.getByText('Luis Ruiz')).toBeTruthy());
    // Nothing of the previous sheet is left behind, which is what the `key` on
    // `FlightDetail` buys: the pane is remounted rather than patched.
    expect(screen.queryByText('Ana Pérez')).toBeNull();
    await paneSettled();
  });

  it('opens the flight a deep link named, with no tap at all', async () => {
    // `?selected=` is what `[id].tsx` redirects to on a regular window, and what
    // a pasted address carries.
    mockParams.selected = 'fl-2';
    await paint(<FlightsScreen />);

    await waitFor(() => expect(screen.getByText('Luis Ruiz')).toBeTruthy());
    expect(screen.queryByText('Elige un vuelo de la lista')).toBeNull();
    expect(mockRouter.push).not.toHaveBeenCalled();
    await paneSettled();
  });
});

describe('a flight’s own address', () => {
  it('on a COMPACT window draws the sheet, and does not redirect', async () => {
    rememberFlights([flight({ id: 'fl-9', pilot_name: 'Ana Pérez' })]);
    mockParams.id = 'fl-9';
    await paint(<FlightScreen />);

    await waitFor(() => expect(screen.getByText('Ana Pérez')).toBeTruthy());
    // And the BODY draws no way back of its own. Since wave 73c the chevron
    // lives in `StudioHeader` on every pushed screen, so the sheet's old
    // «Volver al libro de vuelo» was the second one on the same screen. The
    // header's is not visible here on purpose — the double of `expo-router`
    // answers `useSegments: () => []`, i.e. «no navigator», which is what makes
    // this an assertion about the BODY and nothing else.
    expect(screen.queryByText(/Volver al libro de vuelo/)).toBeNull();
    expect(mockRouter.replace).not.toHaveBeenCalled();
  });

  it('on a REGULAR window replaces itself with the two-pane logbook', async () => {
    dimensions.mockReturnValue(IPAD);
    rememberFlights([flight({ id: 'fl-9', pilot_name: 'Ana Pérez' })]);
    mockParams.id = 'fl-9';
    await paint(<FlightScreen />);

    await waitFor(() =>
      expect(mockRouter.replace).toHaveBeenCalledWith({
        pathname: '/(app)/flights',
        params: { selected: 'fl-9' },
      }),
    );
    // `replace` and not `push`: a screen nobody can ever see must not be left on
    // the stack for «atrás» to walk back through.
    expect(mockRouter.push).not.toHaveBeenCalled();
    // And it draws no second copy of the sheet meanwhile.
    expect(screen.queryByText('Ana Pérez')).toBeNull();
  });
});
