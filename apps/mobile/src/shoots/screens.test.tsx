// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { createApiClient } from '@/api/client';
import { es } from '@/i18n/es';
import type { QueueStorage } from '@/offline/queue';
import ShootScreen from '../../app/(app)/studio/rodajes/[id]';
import ShootsScreen from '../../app/(app)/studio/rodajes/index';

/**
 * THE DIARY AND ONE SHOOT'S SHEET, driven.
 *
 * ## Where the double is, and why it is THERE
 *
 * At the `fetch` boundary and nowhere above it — the shape `src/field/screen.test.tsx`
 * already uses. `createApiClient` (the middleware, the `Bearer`, the 401 hook), the
 * generated client, the queue, the grouping and the overlay are all the real ones;
 * what is faked is the wire. A double at `@/api/client` would have proved that the
 * screen calls a function this file wrote, which is the shape of a test that cannot
 * fail.
 *
 * `useSession` IS a double, and that one is honest: it is a provider, not
 * behaviour — it hands the screen a client, a catalogue and a storage port, and
 * building the real one here would drag in the keychain, the locale and a link
 * flow that has nothing to do with a diary.
 *
 * ## Where this file lives, and why it is not next to the screens
 *
 * `jest.config.js` matches `src/**` only, and `src/ui/safe-area.test.ts` walks
 * every `.tsx` under `app/` demanding it import `Screen` from the kit — so a test
 * placed beside a screen would be read as a screen and go red.
 */
/**
 * The two dates are RELATIVE to the phone's clock, because the split is.
 *
 * Where the boundary falls — that today counts as upcoming, that a day sorts
 * before another — is measured against a FIXED date in `model.test.ts`, which is
 * the only way to assert it without going red on some future morning. Here the
 * dates only have to land on the two sides of it.
 */
const TOMORROW = shift(2);
const LAST_MONTH = shift(-40);

const UPCOMING = {
  id: 'shoot-next',
  project_id: 'pr-1',
  location_id: 'lo-1',
  scheduled_date: TOMORROW,
  start_time: '19:30:00',
  end_time: '21:30:00',
  is_night: true,
  status: 'PERMITS_PENDING',
  max_height_m: 120,
  operation_type: 'VLOS',
  notes: 'Entrar por el camino de servicio',
  project_title: 'Faro de Cabo Mayor',
  location_name: 'Cabo Mayor',
  // On the shoot's own row since contract 1.9.0, in the LISTING as well as the
  // detail — so no screen hops to `/v1/locations/{id}` for two numbers.
  location_lat: 43.4913,
  location_lon: -3.7906,
  operator_name: null,
  equipment: [
    {
      id: 'eq-1',
      category: 'DRONE_STAB',
      brand: 'DJI',
      model: 'Mavic 3 Pro',
      status: 'OPERATIONAL',
      specs_source: 'CATALOG',
      class_label_confirmed_at: '2026-01-01T00:00:00Z',
      open_repairs: 0,
      weight_g: 958,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  equipment_warnings: [],
  unverified_specs: [],
  crew: [
    {
      id: 'cr-1',
      crew_member_id: 'cm-1',
      name: 'Ana Ruiz',
      first_name: 'Ana',
      role: 'PILOT',
      signs: true,
      competency_cert: 'A2-123',
    },
    {
      id: 'cr-2',
      crew_member_id: 'cm-2',
      name: 'Bruno Gil',
      first_name: 'Bruno',
      role: 'PILOT',
      signs: false,
    },
  ],
  permit_requests: [
    {
      id: 'pe-1',
      rule_code: 'CTR_COORDINATION',
      title: 'Coordinación en CTR',
      authority: 'ENAIRE',
      status: 'PENDING',
      deadline: null,
      submitted_at: null,
      reference: null,
      notes: null,
      unverified_inputs: [],
    },
  ],
  checklist_items: [],
  created_at: '2026-09-01T00:00:00Z',
  updated_at: '2026-09-01T00:00:00Z',
};

const PAST = {
  ...UPCOMING,
  id: 'shoot-old',
  scheduled_date: LAST_MONTH,
  // A window of its own, so an assertion about one card cannot be satisfied by
  // the other: two cards that agree on every field prove nothing about either.
  start_time: '10:00:00',
  end_time: '18:00:00',
  is_night: false,
  status: 'DONE',
  project_title: 'Santander ciudad',
  location_name: 'La Magdalena',
  // `null` is the ORDINARY case: a location written down by name and never
  // pinned. Nothing may be drawn at `0, 0`, which is a real place.
  location_lat: null,
  location_lon: null,
  crew: [],
  equipment: [],
  permit_requests: [],
};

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

const BRIEFING = {
  answer: 'Para este vuelo aplica el régimen **A3** [1].\n- Necesitas **seguro de RC** [2].',
  backend: 'gemini',
  citations: [
    {
      n: 1,
      source: 'BOE',
      title: 'RD 517/2024',
      url: null,
      doc_type: 'real_decreto',
      vintage: '2024',
    },
  ],
  context: {},
  disclaimer:
    'Esto no es asesoramiento legal. El operador es responsable de verificar la normativa vigente ante AESA, ENAIRE y el organismo que corresponda.',
};

function shift(days: number): string {
  const now = new Date();
  now.setDate(now.getDate() + days);
  return iso(now);
}

function iso(now: Date): string {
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
  shoot?: unknown;
  items?: unknown;
  briefing?: unknown;
  /** Set to make the whole wire REJECT, which is what no aerial looks like. */
  down?: boolean;
  /** Set to make only the tick reject, which is what a queue is for. */
  tickDown?: boolean;
  /** The status the SHEET answers with, so a 404 can be told from a 500. */
  sheetStatus?: number;
  briefingStatus?: number;
  ticks: { item: string; state: string }[];
  briefings: number;
};

function wire(over: Partial<Wire> = {}): Wire {
  const state: Wire = {
    shoots: [UPCOMING, PAST],
    shoot: UPCOMING,
    items: ITEMS,
    briefing: BRIEFING,
    ticks: [],
    briefings: 0,
    ...over,
  };
  const fetcher = async (input: Request) => {
    const url = new URL(input.url);
    if (state.down) throw new TypeError('Network request failed');

    if (input.method === 'PATCH') {
      if (state.tickDown) throw new TypeError('Network request failed');
      state.ticks.push({
        item: url.pathname.split('/').pop() as string,
        state: url.searchParams.get('state') as string,
      });
      return json({}, 200);
    }
    if (input.method === 'POST' && url.pathname.endsWith('/briefing')) {
      state.briefings += 1;
      if (state.briefingStatus && state.briefingStatus !== 200) {
        return json({ detail: 'Has usado las 10 consultas de este mes.' }, state.briefingStatus);
      }
      return json(state.briefing, 200);
    }
    if (url.pathname.endsWith('/operational-checklist')) return json(state.items, 200);
    if (url.pathname === '/v1/shoots') return json(state.shoots, 200);
    // Whatever is left is the SHEET.
    if (state.sheetStatus && state.sheetStatus !== 200) {
      return json({ detail: 'no' }, state.sheetStatus);
    }
    return json(state.shoot, 200);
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

const mockRouter = { push: jest.fn(), back: jest.fn(), replace: jest.fn() };
const mockParams: { id?: string } = {};

jest.mock('expo-router', () => ({
  // no navigator here: the header draws no way back (src/nav/back.ts)
  useSegments: () => [],
  // The real one runs the callback when the screen comes into view; the first
  // render IS the first focus, which is what the screens rely on.
  useFocusEffect: (callback: () => void) => {
    const react = require('react');
    react.useEffect(callback, [callback]);
  },
  useRouter: () => mockRouter,
  useLocalSearchParams: () => mockParams,
}));
jest.mock('@/session/SessionProvider', () => ({ useSession: () => mockSession }));

function mount(node: React.ReactElement, storage: QueueStorage = memory()) {
  mockSession.client = createApiClient(
    () => 'aex_x',
    () => undefined,
  );
  mockSession.queueStorage = storage;
  return render(node);
}

beforeEach(() => {
  mockRouter.push.mockClear();
  mockRouter.back.mockClear();
  mockParams.id = UPCOMING.id;
});

describe('the diary', () => {
  it('splits the list into what is coming and what already happened', async () => {
    wire();
    await mount(<ShootsScreen />);

    await waitFor(() => expect(screen.getByText(/PR.XIMOS/i)).toBeTruthy());
    // The numerals are part of the kicker's own string: `// 02  Próximos`.
    expect(screen.getByText(/\/\/ 02/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 03/)).toBeTruthy();
    expect(screen.getByText('Faro de Cabo Mayor')).toBeTruthy();
    expect(screen.getByText('Santander ciudad')).toBeTruthy();
  });

  it('wears the studio’s status vocabulary and its permits ladder', async () => {
    wire();
    await mount(<ShootsScreen />);

    await waitFor(() => expect(screen.getByText('Permisos pendientes')).toBeTruthy());
    expect(screen.getByText('Rodado')).toBeTruthy();
    // One PENDING request with no deadline is «1 pendiente»; a shoot the engine
    // found nothing for is «al día», which is a statement about the paperwork we
    // calculated and never a clearance.
    expect(screen.getByText('1 pendiente')).toBeTruthy();
    expect(screen.getByText('al día')).toBeTruthy();
  });

  it('carries the window, the night mark and the counts the row already brings', async () => {
    wire();
    await mount(<ShootsScreen />);

    await waitFor(() => expect(screen.getByText('19:30 – 21:30')).toBeTruthy());
    expect(screen.getByText(es.shoots.night)).toBeTruthy();
    expect(screen.getByText('1 equipo · 2 tripulantes')).toBeTruthy();
  });

  it('draws the point off the row, and DROPS it where the location was never pinned', async () => {
    wire();
    await mount(<ShootsScreen />);

    // Five decimals with a DOT in both languages: a coordinate is a code somebody
    // transcribes into ENAIRE, not a quantity they read.
    await waitFor(() => expect(screen.getByText('43.49130, -3.79060')).toBeTruthy());
    // The past shoot has none, and `null` is ordinary. Nothing at `0, 0`, which
    // is a real place in the Gulf of Guinea.
    expect(screen.queryByText('0.00000, 0.00000')).toBeNull();
    expect(screen.getAllByText(/^-?\d+\.\d{5}, /)).toHaveLength(1);
  });

  it('says what is missing and where a shoot is planned, with no way out', async () => {
    wire({ shoots: [] });
    await mount(<ShootsScreen />);

    await waitFor(() => expect(screen.getByText(es.shoots.empty)).toBeTruthy());
    expect(screen.getByText(/se planifican desde el estudio/)).toBeTruthy();
    // There is nothing on this phone that can plan a shoot, so no action.
    expect(screen.queryByRole('button', { name: /nuevo/i })).toBeNull();
  });

  it('with no line at all and nothing read yet, says so instead of failing', async () => {
    wire({ down: true });
    await mount(<ShootsScreen />);
    await waitFor(() => expect(screen.getByText(es.common.networkDown)).toBeTruthy());
    expect(screen.getByText(es.shoots.offlineBanner)).toBeTruthy();
  });
});

describe('the sheet of one shoot', () => {
  it('paints the blocks in reading order, numbered from 02', async () => {
    wire();
    await mount(<ShootScreen />);

    await waitFor(() => expect(screen.getByText(/LA OPERACI/i)).toBeTruthy());
    expect(screen.getByText(/\/\/ 02/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 03/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 04/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 05/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 06/)).toBeTruthy();
  });

  it('reads the operation, the kit and who flies off the shoot it was given', async () => {
    wire();
    await mount(<ShootScreen />);

    await waitFor(() => expect(screen.getByText('19:30 – 21:30')).toBeTruthy());
    expect(screen.getByText('Cabo Mayor')).toBeTruthy();
    expect(screen.getByText('120 m')).toBeTruthy();
    expect(screen.getByText('Entrar por el camino de servicio')).toBeTruthy();
    expect(screen.getByText(es.shoots.operation.ownOperator)).toBeTruthy();
    // The kit with its weight, which is what decides the regime.
    expect(screen.getByText('DJI Mavic 3 Pro')).toBeTruthy();
    expect(screen.getByText('958 g')).toBeTruthy();
    // Who flies, who signs, and the gap said where the person who can fix it is.
    expect(screen.getByText('Ana Ruiz')).toBeTruthy();
    expect(screen.getByText(es.shoots.crew.signs)).toBeTruthy();
    expect(screen.getByText(es.shoots.crew.noCompetency)).toBeTruthy();
  });

  it('offers «Volar aquí» over THIS point, now that the shoot carries one', async () => {
    wire();
    await mount(<ShootScreen />);

    await waitFor(() => expect(screen.getByText(es.shoots.operation.flyHere)).toBeTruthy());
    // The coordinate has its own row, and the note stops apologising: `/fly` has
    // read `?lat&lon` since wave 68 and this screen finally has the pair to hand
    // it (`location_lat`/`location_lon`, contract 1.9.0).
    expect(screen.getByText('43.49130, -3.79060')).toBeTruthy();
    expect(screen.getByText(es.shoots.operation.flyHerePointNote)).toBeTruthy();
    fireEvent.press(screen.getByText(es.shoots.operation.flyHere));
    expect(mockRouter.push).toHaveBeenCalledWith('/(app)/fly?lat=43.4913&lon=-3.7906');
  });

  it('keeps the OLD note, and the bare route, where the location was never pinned', async () => {
    // Two sentences because they are two promises, and one of them would be false
    // in the other case: with no point the screen opens `/fly` for where the
    // PHONE is, and says where the point would be.
    wire({ shoot: { ...UPCOMING, location_lat: null, location_lon: null } });
    await mount(<ShootScreen />);

    await waitFor(() => expect(screen.getByText(es.shoots.operation.flyHere)).toBeTruthy());
    expect(screen.getByText(es.shoots.operation.flyHereNote)).toBeTruthy();
    expect(screen.queryByText(es.shoots.operation.coordinate)).toBeNull();
    fireEvent.press(screen.getByText(es.shoots.operation.flyHere));
    expect(mockRouter.push).toHaveBeenCalledWith('/(app)/fly');
  });

  it('groups the checklist of THIS shoot and counts it in the studio’s words', async () => {
    wire();
    await mount(<ShootScreen />);

    await waitFor(() => expect(screen.getByText('Comprobar el viento')).toBeTruthy());
    expect(screen.getByText('Meteorología')).toBeTruthy();
    expect(screen.getByText('1/3 marcados · 2 pendientes')).toBeTruthy();
  });

  it('carries a tick through the SHARED queue and back: chip, then no chip', async () => {
    const store = memory();
    const line = wire({ tickDown: true });
    await mount(<ShootScreen />, store);
    await waitFor(() => expect(screen.getByText('Revisar las hélices')).toBeTruthy());

    // Ticked with no line. The count moves because the queue is part of what it
    // MEANS, and the chip is the caveat beside it.
    fireEvent.press(screen.getByLabelText(/Revisar las hélices/));
    await waitFor(() => expect(screen.getByText('1 sin enviar')).toBeTruthy());
    expect(screen.getByText('2/3 marcados · 1 pendientes')).toBeTruthy();
    // The queue keys by `shootId:itemId`, so the intent is filed under THIS shoot
    // and «Hoy» cannot drain it into another one.
    expect(store.value()).toContain(UPCOMING.id);
    expect(store.value()).toContain('i3');
    expect(line.ticks).toHaveLength(0);

    // Back into coverage.
    line.tickDown = false;
    fireEvent.press(screen.getByText(es.shoots.checklist.retry));
    await waitFor(() => expect(screen.queryByText('1 sin enviar')).toBeNull());
    expect(line.ticks).toEqual([{ item: 'i3', state: 'DONE' }]);
    // The count does NOT go backwards the moment the work arrives.
    expect(screen.getByText('2/3 marcados · 1 pendientes')).toBeTruthy();
    expect(JSON.parse(store.value() as string)).toEqual([]);
  });

  it('says where the lists come from when the shoot has none copied yet', async () => {
    wire({ items: [] });
    await mount(<ShootScreen />);
    await waitFor(() => expect(screen.getByText(es.shoots.checklist.empty)).toBeTruthy());
    expect(screen.getByText(/desde el estudio/)).toBeTruthy();
  });

  it('asks for the briefing on demand and renders it as plain blocks', async () => {
    const line = wire();
    await mount(<ShootScreen />);
    await waitFor(() => expect(screen.getByText(es.shoots.assistant.cta)).toBeTruthy());
    // Nothing on the phone asks for it by itself: it is metered.
    expect(line.briefings).toBe(0);

    fireEvent.press(screen.getByText(es.shoots.assistant.cta));
    await waitFor(() =>
      expect(screen.getByText('Para este vuelo aplica el régimen A3 [1].')).toBeTruthy(),
    );
    expect(line.briefings).toBe(1);
    // The emphasis markers are gone and the citation markers are not.
    expect(screen.getByText('Necesitas seguro de RC [2].')).toBeTruthy();
    expect(screen.getByText(/\[1\] RD 517\/2024/)).toBeTruthy();
    // The standing sentence is printed VERBATIM from the answer, never from the
    // catalogue: safety copy travels verbatim when a section moves.
    expect(screen.getByText(BRIEFING.disclaimer)).toBeTruthy();
  });

  it('shows the API’s own refusal instead of re-wording it', async () => {
    wire({ briefingStatus: 402 });
    await mount(<ShootScreen />);
    await waitFor(() => expect(screen.getByText(es.shoots.assistant.cta)).toBeTruthy());

    fireEvent.press(screen.getByText(es.shoots.assistant.cta));
    await waitFor(() =>
      expect(screen.getByText('Has usado las 10 consultas de este mes.')).toBeTruthy(),
    );
  });

  it('tells a shoot that is not there from a shoot that could not be read', async () => {
    wire({ sheetStatus: 404 });
    await mount(<ShootScreen />);
    await waitFor(() => expect(screen.getByText(es.shoots.notFound)).toBeTruthy());
    // The sentence, and NOT a second way back under it: the chevron of
    // `StudioHeader` is the one this screen has since wave 73c.
    expect(screen.queryByText(/Volver a los rodajes/)).toBeNull();
  });
});
