// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import TrainingScreen from '../../app/(app)/studio/formacion';

/**
 * FORMACIÓN, rendered.
 *
 * Same one seam as the logbook's own suite (`@/api/client`), same reason for living
 * under `src/**` (the safe-area guard walks `app/`), and the same rule: a path with
 * no entry REJECTS, which is what no line looks like out of `openapi-fetch`.
 *
 * `expo-web-browser` is faked so a press can be MEASURED: what this screen promises
 * is that the sponsored link opens the partner's own address, never one of ours.
 */

type Placement = components['schemas']['Placement'];
type PilotRow = components['schemas']['PilotRow'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockAnswers: Record<string, () => Promise<Answer>> = {};
// `mock`-prefixed so the module factory of `jest.mock` may reach it: jest
// hoists those factories above every `const`, and only that prefix is allowed.
const mockOpenBrowser = jest.fn(async (_url: string) => ({ type: 'opened' }));

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => ({}),
  };
});

jest.mock('expo-web-browser', () => ({
  openBrowserAsync: (url: string) => mockOpenBrowser(url),
}));

jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);

jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(async () => JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' })),
  setItemAsync: jest.fn(async () => undefined),
  deleteItemAsync: jest.fn(async () => undefined),
}));

jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'es' }] }));

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: (path: string) => {
      const answer = mockAnswers[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };
const PLACEMENTS = '/v1/partners/placements/{surface}';
const STATS = '/v1/flights/stats';

function placement(over: Partial<Placement> = {}): Placement {
  return {
    id: 'pl-1',
    title: 'Curso A2 presencial en Santander',
    body: 'Dos jornadas y examen oficial.',
    cta: 'Ver el curso',
    url: 'https://escuela.example/a2',
    partner: 'Escuela del Norte',
    sponsored: true,
    ...over,
  };
}

/** Typed against the generated client and NOT cast, for the reason the crew suite writes down. */
function hours(over: Partial<PilotRow> = {}): PilotRow {
  return {
    pilot_name: 'Ana Pérez',
    crew_member_id: null,
    flights_30: 0,
    minutes_30: 0,
    flights_90: 0,
    minutes_90: 0,
    flights_365: 0,
    minutes_365: 0,
    ...over,
  };
}

/** Only `by_pilot` is read, so the rest of the panel travels as the empty shape. */
function stats(byPilot: PilotRow[]) {
  return {
    contract: 'flight-stats/1',
    as_of: '2026-05-01T09:00:00Z',
    range: { from: '2025-05-01', to: '2026-05-01', days: 366, empty: false },
    totals: {},
    maxima: {},
    averages: {},
    coverage: {},
    notes: [],
    activity: {},
    by_aircraft: [],
    aircraft_omitted: 0,
    by_battery: [],
    batteries_omitted: 0,
    by_duration: [],
    by_hour: [],
    home_cells: [],
    cells_omitted: 0,
    top_longest: [],
    top_farthest: [],
    by_pilot: byPilot,
    pilots_omitted: 0,
  };
}

const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

async function paint(node: ReactNode) {
  const { SessionProvider } = require('@/session/SessionProvider');
  return render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>{node}</SessionProvider>
    </SafeAreaProvider>,
  );
}

beforeEach(() => {
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockOpenBrowser.mockClear();
});

describe('the sponsored listing', () => {
  it('says it is advertising in the lead AND on every card', async () => {
    mockAnswers[PLACEMENTS] = ok([placement(), placement({ id: 'pl-2', title: 'STS-01' })]);
    mockAnswers[STATS] = ok(stats([]));
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getByText('Formación')).toBeTruthy());
    expect(screen.getByText('Son espacios patrocinados')).toBeTruthy();
    // On the CARD too: somebody may land here from a direct link.
    expect(screen.getAllByText('Patrocinado')).toHaveLength(2);
    expect(screen.getAllByText('Escuela del Norte')).toHaveLength(2);
    expect(screen.getByText('Curso A2 presencial en Santander')).toBeTruthy();
    // And the disclaimer that says we neither teach nor certify.
    expect(screen.getByText(/Aerset no imparte formación ni certifica a nadie/)).toBeTruthy();
  });

  it('opens the PARTNER’s own address and never one of ours', async () => {
    mockAnswers[PLACEMENTS] = ok([placement()]);
    mockAnswers[STATS] = ok(stats([]));
    const user = userEvent.setup();
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getByText('Ver el curso')).toBeTruthy());
    await user.press(screen.getByText('Ver el curso'));
    expect(mockOpenBrowser).toHaveBeenCalledWith('https://escuela.example/a2');
  });

  it('tells «there are none» apart from «we could not ask»', async () => {
    mockAnswers[PLACEMENTS] = ok([]);
    mockAnswers[STATS] = ok(stats([]));
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getByText(/Todavía no hay centros/)).toBeTruthy());
    expect(screen.queryByText(/No hemos podido leer esta sección/)).toBeNull();
  });

  it('says it could not be read instead of inventing an empty section', async () => {
    // No entry for the placements path: that read rejects.
    mockAnswers[STATS] = ok(stats([]));
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getByText(/No hemos podido leer esta sección/)).toBeTruthy());
    // The sentence that would be a claim about our partners is NOT on screen.
    expect(screen.queryByText(/Todavía no hay centros/)).toBeNull();
  });
});

describe('the hours per person', () => {
  it('reads them off the logbook and says so, without judging anybody', async () => {
    mockAnswers[PLACEMENTS] = ok([]);
    mockAnswers[STATS] = ok(
      stats([hours({ minutes_30: 108, minutes_90: 300, minutes_365: 1245, flights_365: 41 })]),
    );
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getByText('Horas por persona')).toBeTruthy());
    expect(screen.getByText('Ana Pérez')).toBeTruthy();
    // The logbook's own units, with the minutes padded so a column lines up.
    expect(screen.getByText('1 h 48 min')).toBeTruthy();
    expect(screen.getByText('5 h 00 min')).toBeTruthy();
    expect(screen.getByText('20 h 45 min')).toBeTruthy();
    expect(screen.getByText('41')).toBeTruthy();
    // Where the figures come from, and that they are counted and not a verdict.
    expect(screen.getByText(/Sale del libro de vuelo/)).toBeTruthy();
    expect(screen.getByText(/Son horas contadas, nada más/)).toBeTruthy();
  });

  it('SAYS a window with no flying instead of writing `0 h 00 min`', async () => {
    mockAnswers[PLACEMENTS] = ok([]);
    mockAnswers[STATS] = ok(stats([hours({ minutes_365: 60, flights_365: 2 })]));
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getAllByText('sin vuelos')).toHaveLength(2));
    expect(screen.getByText('1 h 00 min')).toBeTruthy();
    expect(screen.queryByText('0 h 00 min')).toBeNull();
  });

  it('states a name that matched no ficha, and never calls it a warning', async () => {
    mockAnswers[PLACEMENTS] = ok([]);
    mockAnswers[STATS] = ok(stats([hours()]));
    await paint(<TrainingScreen />);

    await waitFor(() =>
      expect(
        screen.getByText('Este nombre no coincide con ninguna ficha de tripulación.'),
      ).toBeTruthy(),
    );
    expect(screen.queryByText('Con ficha de tripulación')).toBeNull();
  });

  it('marks the one that matched exactly one ficha', async () => {
    mockAnswers[PLACEMENTS] = ok([]);
    mockAnswers[STATS] = ok(stats([hours({ crew_member_id: 'cm-1' })]));
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getByText('Con ficha de tripulación')).toBeTruthy());
    expect(screen.queryByText(/no coincide con ninguna ficha/)).toBeNull();
  });

  it('says there is nothing to count when no flight carries a pilot', async () => {
    mockAnswers[PLACEMENTS] = ok([]);
    mockAnswers[STATS] = ok(stats([]));
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getByText('Todavía no hay horas que contar')).toBeTruthy());
    expect(screen.getByText(/las horas aparecen aquí solas/)).toBeTruthy();
  });

  it('losing the hours does NOT take the listing down', async () => {
    mockAnswers[PLACEMENTS] = ok([placement()]);
    // No entry for the stats path: that read rejects on its own.
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getByText('Curso A2 presencial en Santander')).toBeTruthy());
    expect(screen.getByText(/El resto de la sección sigue en pie/)).toBeTruthy();
    expect(screen.queryByText('Todavía no hay horas que contar')).toBeNull();
  });
});

describe('what this screen deliberately cannot do', () => {
  it('offers no way to add a training record, because the product files none', async () => {
    mockAnswers[PLACEMENTS] = ok([placement()]);
    mockAnswers[STATS] = ok(stats([hours({ minutes_365: 60 })]));
    await paint(<TrainingScreen />);

    await waitFor(() => expect(screen.getByText('Formación')).toBeTruthy());
    // There is no `training` route and no expiry for a course anywhere in the
    // contract, so there is no form and no expiry chip to draw.
    expect(screen.queryByText(/Nueva/i)).toBeNull();
    expect(screen.queryByText(/caduca/i)).toBeNull();
  });

  it('raises the band only when BOTH reads have no line', async () => {
    // Neither path has an entry: both reject.
    await paint(<TrainingScreen />);
    await waitFor(() =>
      expect(screen.getByText(/Esto es lo que se leyó la última vez/)).toBeTruthy(),
    );
  });
});
