// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { useWindowDimensions } from 'react-native';
import { createApiClient } from '@/api/client';
import { hourKey } from '@/fly/point';
import { es } from '@/i18n/es';
import { PENDING_KEY } from '@/import/pending';
import { NoticeCountContext } from '@/notices/count';
import { QUEUE_KEY, type QueueStorage } from '@/offline/queue';
import FieldScreen from '../../app/(app)/field';

/**
 * «HOY», THE PANEL, DRIVEN.
 *
 * ## Where the double is, and why it is THERE
 *
 * At the `fetch` boundary and nowhere above it, the seam `src/field/screen.test.tsx`
 * already chose: the middleware, the `Bearer`, the generated client, the queue,
 * the grouping and every one of the five blocks are the real ones. What is faked
 * is the wire — **per ADDRESS**, which is the whole point of this file: a panel
 * whose blocks degrade alone can only be shown to degrade alone by killing one
 * address and leaving the other four answering.
 *
 * `useSession` is a double for the reason the checklist's file writes down (it is
 * a provider, not behaviour), and `expo-location` because a simulator's GPS is not
 * a property of this screen.
 */
const TODAY = today();
const HOUR = hourKey(new Date());

const SHOOT = {
  id: 'shoot-1',
  location_id: 'loc-1',
  scheduled_date: TODAY,
  start_time: '09:00:00',
  end_time: '11:30:00',
  project_title: 'Santander ciudad',
  location_name: 'La Magdalena',
  // Contract 1.9.0 puts the point on the shoot's own row, in the LISTING as well
  // as the detail, so `03` no longer hops to `/v1/locations/{id}` for two numbers.
  location_lat: 43.4623,
  location_lon: -3.81,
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
];

/** The shapes measured against the live API for Santander on 2026-09-10. */
const WEATHER = {
  available: true,
  attribution: 'Previsión: Open-Meteo',
  lat: 43.4623,
  lon: -3.81,
  days: [],
  hours: [{ date: HOUR.date, hour: HOUR.hour, time: `${HOUR.date}T${HOUR.hour}`, wind_ms: 6.4 }],
  window: { date: HOUR.date, start: HOUR.hour, end: HOUR.hour, worst: 'CAUTION', concerns: [] },
  planetary_kp: { available: true, kp: 3, scale: null, attribution: 'Índice Kp: NOAA SWPC' },
};

const NOTICES = [
  {
    id: 'n1',
    kind: 'DOCUMENT_EXPIRY',
    title: 'El seguro caduca pronto',
    created_at: nowIso(),
    read_at: null,
  },
  {
    id: 'n2',
    kind: 'FLIGHT_IMPORT',
    title: 'Registro leído',
    created_at: nowIso(),
    read_at: nowIso(),
  },
  {
    id: 'n3',
    kind: 'BATTERY_HEALTH',
    title: 'Una batería pide revisión',
    created_at: nowIso(),
    read_at: null,
  },
];

const EXPIRING = [
  {
    id: 'd1',
    kind: 'INSURANCE',
    title: 'Seguro RC',
    expires_on: inDays(20),
    days_left: 20,
    confirmed: true,
    blocks_shoot_on: '2026-11-02',
  },
];

function today(): string {
  const now = new Date();
  const month = `${now.getMonth() + 1}`.padStart(2, '0');
  const day = `${now.getDate()}`.padStart(2, '0');
  return `${now.getFullYear()}-${month}-${day}`;
}

function inDays(days: number): string {
  const at = new Date();
  at.setDate(at.getDate() + days);
  const month = `${at.getMonth() + 1}`.padStart(2, '0');
  const day = `${at.getDate()}`.padStart(2, '0');
  return `${at.getFullYear()}-${month}-${day}`;
}

function nowIso(): string {
  return new Date().toISOString();
}

/** The phone's own storage, in memory and KEYED — the queue and the imports are two. */
function memory(seed: Record<string, string> = {}): QueueStorage {
  const held: Record<string, string> = { ...seed };
  return {
    read: async (key) => held[key] ?? null,
    write: async (key, value) => {
      held[key] = value;
    },
  };
}

type Wire = {
  shoots: unknown;
  items: unknown;
  /** Addresses whose `fetch` REJECTS, i.e. no line for that reader alone. */
  down: Set<string>;
  /** Addresses that answer a refusal. */
  status: Record<string, number>;
  asked: string[];
};

/**
 * Every address the panel reads, answered on its own. The two switches take a
 * PATH so a test can kill exactly one reader — which is the property under test.
 */
function wire(over: Partial<Wire> = {}): Wire {
  const state: Wire = {
    shoots: [SHOOT],
    items: ITEMS,
    down: new Set(),
    status: {},
    asked: [],
    ...over,
  };
  const fetcher = async (input: Request) => {
    const url = new URL(input.url);
    const path = url.pathname;
    state.asked.push(path);
    if (state.down.has(path)) throw new TypeError('Network request failed');
    const refusal = state.status[path];
    if (refusal) return json({ detail: 'no' }, refusal);

    if (path === '/v1/shoots') return json(state.shoots, 200);
    if (path.endsWith('/operational-checklist')) return json(state.items, 200);
    // Deliberately still answered: this line is what would make the OLD hop
    // succeed, so the assertion that it is never asked for is not vacuous.
    if (path.startsWith('/v1/locations/')) return json({ lat: 43.4623, lon: -3.81 }, 200);
    if (path === '/v1/geo/weather') return json(WEATHER, 200);
    if (path === '/v1/notifications') return json(NOTICES, 200);
    if (path === '/v1/notifications/summary') return json({ unread: 5 }, 200);
    if (path === '/v1/documents/expiring') return json(EXPIRING, 200);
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

jest.mock('expo-router', () => ({
  // no navigator here: the header draws no way back (src/nav/back.ts)
  useSegments: () => [],
  useFocusEffect: (callback: () => void) => {
    const react = require('react');
    react.useEffect(callback, [callback]);
  },
  useRouter: () => ({ push: jest.fn(), replace: jest.fn() }),
}));

jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  getForegroundPermissionsAsync: jest.fn(async () => ({ granted: false, status: 'denied' })),
  getCurrentPositionAsync: jest.fn(async () => {
    throw new Error('no fix');
  }),
}));

jest.mock('@/session/SessionProvider', () => ({ useSession: () => mockSession }));

/**
 * HOW WIDE THE WINDOW IS, because this panel is composed differently on an iPad.
 *
 * Mocked at the hook's own module and read back through `react-native`'s barrel,
 * the pairing `layout.test.ts` writes down. **Every test that does not say
 * otherwise runs at 402 pt, i.e. COMPACT** — and the fact that none of the tests
 * that were here before needed an edit is the evidence that the phone did not
 * change.
 */
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;
const PHONE = { width: 402, height: 874, scale: 3, fontScale: 1 };
/** An iPad Air 11" on its side, which is the shot in `docs/mobile/shots/`. */
const IPAD_LANDSCAPE = { width: 1180, height: 820, scale: 2, fontScale: 1 };
/** The same iPad standing up: regular by width class, and with no room to split. */
const IPAD_PORTRAIT = { width: 820, height: 1180, scale: 2, fontScale: 1 };

beforeEach(() => {
  dimensions.mockReturnValue(PHONE);
});

/**
 * The rendered rows, by their style. `Screen` publishes no `testID` and adding
 * one to production chrome so a test can find it is paying for a test in the
 * app — the same reasoning `ui.test.tsx` writes down about its scroll area.
 */
type Painted = {
  type: string;
  props: { style?: Record<string, unknown> };
  children: Painted[] | null;
};

function panesOf(): Record<string, unknown>[] {
  const found: Painted[] = [];
  const walk = (node: unknown) => {
    if (!node || typeof node !== 'object') return;
    if (Array.isArray(node)) {
      for (const child of node) walk(child);
      return;
    }
    const typed = node as Painted;
    const style = (typed.props?.style ?? {}) as { flexDirection?: string; gap?: number };
    // The composition's own row: `space.xl` between two columns is the one gap
    // on this screen that is also a row.
    if (style.flexDirection === 'row' && style.gap === 24) found.push(typed);
    for (const child of typed.children ?? []) walk(child);
  };
  walk(screen.toJSON());
  return (found.at(0)?.children ?? []).map(
    (child) => (child.props?.style ?? {}) as Record<string, unknown>,
  );
}

/**
 * The bell's COUNT comes from the context the root layout fills, so the panel is
 * mounted under it exactly as `app/_layout.tsx` mounts it. Without the provider
 * `useNoticeCount()` answers `null` and the chip is not painted, which is the
 * honest behaviour for a tree with no provider — and would have let the assertion
 * below pass over a figure nobody was reading.
 */
function withBell({ children, unread }: { children: ReactNode; unread: number }) {
  return (
    <NoticeCountContext.Provider
      value={{ unread, refresh: jest.fn(), label: es.notices.bell, unreadWord: es.notices.unread }}
    >
      {children}
    </NoticeCountContext.Provider>
  );
}

function mount(storage: QueueStorage = memory(), unread = 0) {
  mockSession.client = createApiClient(
    () => 'aex_x',
    () => undefined,
  );
  mockSession.queueStorage = storage;
  return render(withBell({ children: <FieldScreen />, unread }));
}

describe('«Hoy», the studio’s panel on a phone', () => {
  it('composes the five blocks in order, under a header numbered 01', async () => {
    wire();
    await mount();
    await waitFor(() => expect(screen.getByText('Santander ciudad')).toBeTruthy());

    // The order is the screen's argument: the shoot first, and everything under
    // it arranged by what it has to be read AGAINST.
    const column = screen
      .getAllByText(/\/\/ \d\d/)
      .map((node) => (node.props.children as unknown[]).join(''));
    expect(column).toEqual([
      `// 01  ${es.today.kicker}`,
      `// 02  ${es.today.shootLabel}`,
      `// 03  ${es.today.hereLabel}`,
      `// 04  ${es.today.noticesLabel}`,
      `// 05  ${es.today.papersLabel}`,
      `// 06  ${es.today.pendingLabel}`,
    ]);
  });

  it('paints `02` from the checklist and `03` from the shoot’s OWN point, with NO extra read', async () => {
    const line = wire();
    await mount();
    await waitFor(() => expect(screen.getByText('1/2 marcados · 1 pendientes')).toBeTruthy());

    // The point arrives ON the shoot (`location_lat`/`location_lon`), so the
    // weather is asked about where the flying is — never about the kitchen the
    // phone is standing in at seven in the morning — and the hop to
    // `/v1/locations/{id}` is gone. The fetcher still ANSWERS that address, so
    // this assertion fails if the hop comes back rather than passing by accident.
    expect(line.asked).not.toContain('/v1/locations/loc-1');
    expect(screen.getByText(es.today.herePointShoot, { exact: false })).toBeTruthy();
    expect(screen.getByText('43.46230, -3.81000', { exact: false })).toBeTruthy();
    // The verdict is the API's, in the studio's own words, with its ceiling.
    expect(screen.getByText(es.fly.weatherCaution)).toBeTruthy();
    expect(screen.getByText('6.4 m/s')).toBeTruthy();
    expect(screen.getByText('Kp 3')).toBeTruthy();
    expect(screen.getByText(es.fly.weatherCeiling)).toBeTruthy();
  });

  it('paints `04` from the bell and `05` from the papers, each with its own figure', async () => {
    wire();
    await mount(memory(), 5);
    await waitFor(() => expect(screen.getByText('El seguro caduca pronto')).toBeTruthy());

    // The unread count is the badge's own, NOT the length of these three rows:
    // this block asks for three, so counting them would say «3 sin leer» over an
    // inbox holding five.
    expect(screen.getByText(`5 ${es.notices.unread}`)).toBeTruthy();
    expect(screen.getByText('Una batería pide revisión')).toBeTruthy();
    expect(screen.getByText('1 caduca pronto')).toBeTruthy();
    // The one field only `/v1/documents/expiring` can fill in.
    expect(screen.getByText(es.papers.blocksShootBefore, { exact: false })).toBeTruthy();
  });

  it('says «todo en vigor» out loud rather than hiding the block', async () => {
    wire({ status: {} });
    globalThis.fetch = (async (input: Request) => {
      const path = new URL(input.url).pathname;
      if (path === '/v1/shoots') return json([SHOOT], 200);
      if (path.endsWith('/operational-checklist')) return json(ITEMS, 200);
      if (path === '/v1/documents/expiring') return json([], 200);
      return json([], 200);
    }) as unknown as typeof fetch;
    await mount();
    await waitFor(() => expect(screen.getByText(es.papers.summaryAllValid)).toBeTruthy());
    expect(screen.getByText(es.today.papersHorizon)).toBeTruthy();
  });

  it('counts what is waiting ON THIS PHONE in `06`: imports and unsent ticks', async () => {
    wire({ down: new Set(['/v1/shoots/shoot-1/operational-checklist/items/i2']) });
    await mount(
      memory({
        [PENDING_KEY]: JSON.stringify([{ jobId: 'j1', filename: 'DJI.txt', at: nowIso() }]),
        [QUEUE_KEY]: JSON.stringify([
          { shootId: SHOOT.id, itemId: 'i2', state: 'DONE', at: nowIso() },
        ]),
      }),
    );
    await waitFor(() => expect(screen.getByText(es.today.pendingImportsOne)).toBeTruthy());
    expect(screen.getByText(es.today.pendingTicks)).toBeTruthy();
    // The tick figure comes DOWN from the checklist, so it is the same number the
    // chip four blocks up is showing.
    expect(screen.getByText(`1 ${es.field.queued}`)).toBeTruthy();
  });

  it('lets ONE reader fail without taking the other four down', async () => {
    // The bell's address rejects — no line for that reader alone.
    wire({ down: new Set(['/v1/notifications']) });
    await mount();
    await waitFor(() => expect(screen.getByText(es.today.noticesFailed)).toBeTruthy());

    // Its own retry sits beside the failure, and the four beside it answered.
    expect(screen.getByText(new RegExp(es.today.retry))).toBeTruthy();
    expect(screen.getByText('Santander ciudad')).toBeTruthy();
    expect(screen.getByText(es.fly.weatherCaution)).toBeTruthy();
    expect(screen.getByText('1 caduca pronto')).toBeTruthy();
    expect(screen.getByText(es.today.pendingNothing)).toBeTruthy();
    // And the band is raised ONCE, at the top, for a TRANSPORT failure.
    expect(screen.getByText(es.today.offlineBanner)).toBeTruthy();
  });

  it('does not raise the band for a REFUSAL, which is not «no tienes cobertura»', async () => {
    wire({ status: { '/v1/documents/expiring': 500 } });
    await mount();
    await waitFor(() => expect(screen.getByText(es.today.papersFailed)).toBeTruthy());
    expect(screen.queryByText(es.today.offlineBanner)).toBeNull();
    expect(screen.getByText('Santander ciudad')).toBeTruthy();
  });

  it('answers an empty day with the NEXT shoot and the way to the diary', async () => {
    wire({
      shoots: [
        { ...SHOOT, id: 'past', scheduled_date: '2020-01-01' },
        { ...SHOOT, id: 'next', scheduled_date: '2099-04-30', project_title: 'Faro' },
      ],
    });
    await mount();
    await waitFor(() => expect(screen.getByText(es.field.noShootToday)).toBeTruthy());

    expect(screen.getByText(es.today.nextShootBefore, { exact: false })).toBeTruthy();
    expect(screen.getByText('Faro', { exact: false })).toBeTruthy();
    expect(screen.getByText(new RegExp(es.today.openShoots))).toBeTruthy();
    // «The diary decides» is information and must NOT interrupt, and neither may
    // any of the four blocks under it on a day when nothing is wrong.
    expect(screen.queryByRole('alert')).toBeNull();
    // With no shoot there is no location, so `03` falls through to the phone —
    // which has not granted anything, and says so instead of asking for it.
    expect(screen.getByText(es.today.hereNoPoint)).toBeTruthy();
  });

  describe('on an iPad', () => {
    it('splits into two columns in LANDSCAPE, with the checklist in the reading pane', async () => {
      dimensions.mockReturnValue(IPAD_LANDSCAPE);
      wire();
      await mount();
      await waitFor(() => expect(screen.getByText('Santander ciudad')).toBeTruthy());

      // The shoot and its checklist on the left at a phone's measure — which is
      // what the landscape shot of wave 69m showed running the full 720 pt
      // reading column — and everything read AGAINST them on the right.
      expect(panesOf()).toEqual([{ width: 396 }, { flex: 1, maxWidth: 720 }]);

      // Both columns are the same blocks in the same order: what moved is where
      // they are drawn, and nothing else.
      const column = screen
        .getAllByText(/\/\/ \d\d/)
        .map((node) => (node.props.children as unknown[]).join(''));
      expect(column).toEqual([
        `// 01  ${es.today.kicker}`,
        `// 02  ${es.today.shootLabel}`,
        `// 03  ${es.today.hereLabel}`,
        `// 04  ${es.today.noticesLabel}`,
        `// 05  ${es.today.papersLabel}`,
        `// 06  ${es.today.pendingLabel}`,
      ]);
    });

    it('stays ONE column in portrait, which is the room and not the width class', async () => {
      // 820 pt minus the rail and the gutters is 556, and two panes need 780.
      // The class says «regular»; the measurement says no.
      dimensions.mockReturnValue(IPAD_PORTRAIT);
      wire();
      await mount();
      await waitFor(() => expect(screen.getByText('Santander ciudad')).toBeTruthy());
      expect(panesOf()).toEqual([]);
      expect(screen.getByText(es.fly.weatherCaution)).toBeTruthy();
    });

    it('leaves the PHONE with no row at all, which is what a fragment buys', async () => {
      wire();
      await mount();
      await waitFor(() => expect(screen.getByText('Santander ciudad')).toBeTruthy());
      expect(panesOf()).toEqual([]);
    });
  });
});
