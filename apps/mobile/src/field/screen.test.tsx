// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { createApiClient } from '@/api/client';
import { es } from '@/i18n/es';
import type { QueueStorage } from '@/offline/queue';
import FieldScreen from '../../app/(app)/field';

/**
 * The field checklist, driven.
 *
 * ## Where the double is, and why it is THERE
 *
 * At the `fetch` boundary and nowhere above it. `createApiClient` — the
 * middleware, the `Bearer`, the 401 hook — the generated client, the queue, the
 * grouping and the overlay are all the real ones; what is faked is the wire. A
 * double at `@/api/client` would have proved that the screen calls a function
 * this file wrote, which is the shape of a test that cannot fail.
 *
 * `useSession` IS a double, and that one is honest: it is a provider, not
 * behaviour — it hands the screen a client, a catalogue and a storage port, and
 * building the real one here would drag in the keychain, the locale and a link
 * flow that has nothing to do with a checklist.
 */
const SHOOT = {
  id: 'shoot-1',
  scheduled_date: today(),
  start_time: '09:00:00',
  end_time: '11:30:00',
  project_title: 'Santander ciudad',
  location_name: 'La Magdalena',
};

const SECOND_SHOOT = { ...SHOOT, id: 'shoot-2', start_time: '18:00:00', project_title: 'Faro' };

const ITEMS = [
  { id: 'i1', section: 'Meteorología', label: 'Comprobar el viento', state: 'DONE', sort: 1000 },
  {
    id: 'i2',
    section: 'Preparativos',
    label: 'Preparar el landing pad',
    state: 'TODO',
    sort: 1001,
  },
  { id: 'i3', section: 'Preparativos', label: 'Revisar las hélices', state: 'TODO', sort: 1002 },
];

function today(): string {
  const now = new Date();
  const month = `${now.getMonth() + 1}`.padStart(2, '0');
  const day = `${now.getDate()}`.padStart(2, '0');
  return `${now.getFullYear()}-${month}-${day}`;
}

/** The phone's own storage, in memory. The queue itself knows no storage. */
function memory(seed: string | null = null): QueueStorage & { value(): string | null } {
  let held = seed;
  return {
    read: async () => held,
    write: async (_key, value) => {
      held = value;
    },
    value: () => held,
  };
}

type Wire = {
  shoots?: unknown;
  items?: unknown;
  /** Set to make the whole wire REJECT, which is what no aerial looks like. */
  down?: boolean;
  /** Set to make only the tick reject, which is what a queue is for. */
  tickDown?: boolean;
  status?: number;
  ticks: { item: string; state: string }[];
};

/**
 * The wire routes BY PATH, and that is not tidiness: «Hoy» is a panel now, so
 * this screen reads five things. A fetcher that answered the shoot list to every
 * address would hand the bell an array of shoots and the papers a row with no
 * `expires_on` — the assertions below would still pass, and they would be passing
 * over a screen nobody had driven. What the other four get here is the EMPTY
 * answer, so a failure injected for the checklist stays the checklist's: `status`
 * and `down` are honoured for the two addresses this file is about and for no
 * others.
 */
function wire(over: Partial<Wire> = {}): Wire {
  const state: Wire = { shoots: [SHOOT], items: ITEMS, ticks: [], ...over };
  const fetcher = async (input: Request) => {
    const url = new URL(input.url);
    const isTick = input.method === 'PATCH';
    if (isTick && state.tickDown) throw new TypeError('Network request failed');
    if (isTick) {
      state.ticks.push({
        item: url.pathname.split('/').pop() as string,
        state: url.searchParams.get('state') as string,
      });
      return json({}, 200);
    }
    const isChecklist = url.pathname.endsWith('/operational-checklist');
    const isDiary = url.pathname === '/v1/shoots';
    if (isChecklist || isDiary) {
      if (state.down) throw new TypeError('Network request failed');
      if (state.status && state.status !== 200) return json({ detail: 'no' }, state.status);
      return json(isChecklist ? state.items : state.shoots, 200);
    }
    // The panel's other four readers. A location with no coordinates written down
    // is the ordinary case and sends `03` to the phone, which has no permission
    // here — so the block says what it does not know instead of raising an alert.
    if (url.pathname.startsWith('/v1/locations/')) return json({ lat: null, lon: null }, 200);
    if (url.pathname === '/v1/notifications') return json([], 200);
    if (url.pathname === '/v1/documents/expiring') return json([], 200);
    if (url.pathname === '/v1/notifications/summary') return json({ unread: 0 }, 200);
    return json([], 200);
  };
  globalThis.fetch = fetcher as unknown as typeof fetch;
  return state;
}

function json(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

const mockSession: Record<string, unknown> = {
  state: {
    status: 'linked',
    token: 'aex_x',
    tokenId: 'tok-1',
    studio: 'Cierzo Films',
    role: 'owner',
  },
  copy: es,
  locale: 'es',
  baseUrl: 'http://localhost:8000',
};

jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  // The panel never REQUESTS the permission — see `src/today/HereNow.tsx` — so
  // what has to be doubled is the read, and its honest answer on a simulator
  // that was never asked is «not granted».
  getForegroundPermissionsAsync: jest.fn(async () => ({ granted: false, status: 'undetermined' })),
  getCurrentPositionAsync: jest.fn(async () => {
    throw new Error('no fix');
  }),
}));

jest.mock('expo-router', () => ({
  // no navigator here: the header draws no way back (src/nav/back.ts)
  useSegments: () => [],
  // The real one runs the callback when the screen comes into view; the first
  // render IS the first focus, which is what the screen relies on.
  useFocusEffect: (callback: () => void) => {
    const react = require('react');
    react.useEffect(callback, [callback]);
  },
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
}));
jest.mock('@/session/SessionProvider', () => ({ useSession: () => mockSession }));

function mount(storage: QueueStorage) {
  mockSession.client = createApiClient(
    () => 'aex_x',
    () => undefined,
  );
  mockSession.queueStorage = storage;
  return render(<FieldScreen />);
}

describe('the checklist of today’s shoot', () => {
  it('groups the lines into the blocks the API returned, with NO numeral of their own', async () => {
    wire();
    await mount(memory());
    await waitFor(() => expect(screen.getByText(/METEOROL/i)).toBeTruthy());
    expect(screen.getByText('Comprobar el viento')).toBeTruthy();
    expect(screen.getByText('Revisar las hélices')).toBeTruthy();
    // A block's heading is a heading and not a section of the COLUMN: how many
    // blocks the API returns is its answer, so they cannot spend the panel's
    // numerals. `02` belongs to «el rodaje de hoy» and nothing under it is
    // numbered — which is why `Meteorología` renders without a `//` in front.
    // The caps are `textTransform`, so the node still carries the API's word.
    expect(screen.getByText('Meteorología')).toBeTruthy();
    // And the column stops at `06` with two blocks on screen, exactly as it
    // would with twelve: the panel's numerals do not move with the API's answer.
    expect(screen.getByText(/\/\/ 06/)).toBeTruthy();
    expect(screen.queryByText(/\/\/ 07/)).toBeNull();
  });

  it('writes the done count in the studio’s own words, and the shoot over it', async () => {
    wire();
    await mount(memory());
    await waitFor(() => expect(screen.getByText('Santander ciudad')).toBeTruthy());
    expect(screen.getByText('La Magdalena')).toBeTruthy();
    expect(screen.getByText(`${today()} · 09:00 – 11:30`)).toBeTruthy();
    expect(screen.getByText('1/3 marcados · 2 pendientes')).toBeTruthy();
  });

  it('carries a tick through the queue and back: chip, then no chip', async () => {
    const store = memory();
    const line = wire({ tickDown: true });
    await mount(store);
    await waitFor(() => expect(screen.getByText('Revisar las hélices')).toBeTruthy());

    // Ticked with no line. The count moves because the queue is part of what it
    // MEANS, and the chip is the caveat beside it.
    fireEvent.press(screen.getByLabelText(/Revisar las hélices/));
    await waitFor(() => expect(screen.getByText('1 sin enviar')).toBeTruthy());
    expect(screen.getByText('2/3 marcados · 1 pendientes')).toBeTruthy();
    expect(store.value()).toContain('i3');
    expect(line.ticks).toHaveLength(0);
    // A transport failure, and only that, raises the band.
    expect(screen.getByText(es.today.offlineBanner)).toBeTruthy();

    // Back into coverage.
    line.tickDown = false;
    fireEvent.press(screen.getByText(es.field.retry));
    await waitFor(() => expect(screen.queryByText('1 sin enviar')).toBeNull());
    expect(line.ticks).toEqual([{ item: 'i3', state: 'DONE' }]);
    // The count does NOT go backwards the moment the work arrives.
    expect(screen.getByText('2/3 marcados · 1 pendientes')).toBeTruthy();
    expect(JSON.parse(store.value() as string)).toEqual([]);
    expect(screen.queryByText(es.today.offlineBanner)).toBeNull();
  });

  it('reads a tick the phone had kept from a previous run', async () => {
    wire({ tickDown: true });
    const kept = JSON.stringify([
      { shootId: SHOOT.id, itemId: 'i2', state: 'DONE', at: '2026-09-10T08:00:00Z' },
    ]);
    await mount(memory(kept));
    await waitFor(() => expect(screen.getByText('1 sin enviar')).toBeTruthy());
    expect(screen.getByText('2/3 marcados · 1 pendientes')).toBeTruthy();
  });

  it('says an empty day is an ANSWER, and where it is decided', async () => {
    wire({ shoots: [{ ...SHOOT, scheduled_date: '2020-01-01' }] });
    await mount(memory());
    await waitFor(() => expect(screen.getByText(es.field.noShootToday)).toBeTruthy());
    expect(screen.getByText(es.field.noShootTodayBody)).toBeTruthy();
    // «The diary decides» is information and must NOT interrupt: an alert role
    // that fires for a note is one nobody reads.
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('offers the way back from a failed read, and takes it', async () => {
    const line = wire({ status: 500 });
    await mount(memory());
    await waitFor(() => expect(screen.getByText(es.field.failed)).toBeTruthy());
    expect(screen.getByRole('alert')).toBeTruthy();

    // A failed read does NOT also claim the day is empty: «no lo sé» and «no
    // hay nada» are two different answers and only one can be true.
    expect(screen.queryByText(es.field.noShootToday)).toBeNull();

    line.status = 200;
    fireEvent.press(screen.getByText(new RegExp(es.field.retryLoad)));
    await waitFor(() => expect(screen.queryByText(es.field.failed)).toBeNull());
    expect(screen.getByText('Santander ciudad')).toBeTruthy();
  });

  it('reaches the SECOND shoot of the day, which used to be unreachable', async () => {
    const line = wire({ shoots: [SHOOT, SECOND_SHOOT] });
    await mount(memory());
    await waitFor(() => expect(screen.getByText(es.field.chooseShoot)).toBeTruthy());
    // The earliest is the one shown, which is the one this screen used to pick.
    expect(screen.getByText('1/3 marcados · 2 pendientes')).toBeTruthy();

    line.items = [{ ...ITEMS[0], id: 'j1', section: 'Entorno', label: 'Mirar el mar' }];
    fireEvent.press(screen.getByLabelText('Faro'));
    await waitFor(() => expect(screen.getByText('Mirar el mar')).toBeTruthy());
    expect(screen.getByText('1/1 marcados · 0 pendientes')).toBeTruthy();
  });
});
