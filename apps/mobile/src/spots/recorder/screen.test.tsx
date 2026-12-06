// SPDX-License-Identifier: AGPL-3.0-or-later
import AsyncStorage from '@react-native-async-storage/async-storage';
import { act, render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { Platform } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import { SessionProvider } from '@/session/SessionProvider';
import RecorderScreen from '../../../app/(app)/studio/spots/[slug]/grabar';

/**
 * GRABAR LA RUTA A PIE, rendered, with the radio faked at the platform boundary.
 *
 * What is doubled is `expo-location` and `expo-task-manager` — the two native
 * modules — and NOT `src/spots/recorder/session.ts`, which is the code under
 * test: the task registration, the read-modify-write of the stored walk and the
 * two-step permission all run for real. Fixes are delivered exactly the way the
 * platform delivers them, by calling the task executor that `defineTask`
 * received, which is also what would break if that registration ever moved.
 *
 * The four things this file is FOR: that a walk survives arriving fix by fix and
 * leaves as ONE body with the five fields the route takes; that the address it
 * leaves by is the one `operations.ts` declares and not a literal; that a refusal
 * prints the API's own sentence; and that a denied BACKGROUND grant records
 * anyway and says what it costs.
 */
type Detail = components['schemas']['SpotDetail'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };
type Options = { params?: { path?: Record<string, string> }; body?: unknown };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockAnswers: Record<string, (options?: Options) => Promise<Answer>> = {};
const mockPosts: { path: string; options?: Options }[] = [];
const mockParams: { slug?: string } = {};
/** The spots this account can open. Everything else answers 404. */
const mockReachable = new Set<string>();

/** What the two grants answered. Both start granted; a test lowers one. */
const mockPermission = { foreground: true, background: true };
/** What the native side was asked to do, so the two mechanisms can be told apart. */
const mockRadio = { started: false, watching: false, stopped: 0 };

type Fix = { coords: Record<string, number | null>; timestamp: number };
type TaskBody = { data?: { locations: Fix[] }; error?: unknown };
type Executors = { run?: (body: TaskBody) => Promise<unknown> };
/** The callback of the FOREGROUND fallback, for the background-denied case. */
const mockWatcher: { emit?: (fix: Fix) => void } = {};

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => mockRouter,
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => mockParams,
  };
});

jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);

jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(async () => JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' })),
  setItemAsync: jest.fn(async () => undefined),
  deleteItemAsync: jest.fn(async () => undefined),
}));

jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'es' }] }));

/**
 * The executor `defineTask` was handed — the only way a fix arrives — kept INSIDE
 * the double and not in a `const` of this file.
 *
 * `session.ts` calls `defineTask` at module load, and the screen is imported at the
 * top of this file (below). A `const` here would still be in its temporal dead zone
 * when that import runs, because `jest.mock` factories and imports are hoisted above
 * it. It used to be dodged by requiring the screen INSIDE the first test, which put
 * ~520 ms of module graph (measured idle; 1.6-5.3 s with the machine loaded) inside
 * that test's 5 s — the timeout #302 chased.
 */
jest.mock('expo-task-manager', () => {
  const executors: { run?: (body: unknown) => Promise<unknown> } = {};
  return {
    defineTask: (_name: string, run: (body: unknown) => Promise<unknown>) => {
      executors.run = run;
    },
    __executors: executors,
  };
});

jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3, BestForNavigation: 6 },
  LocationActivityType: { Other: 1, Fitness: 3 },
  requestForegroundPermissionsAsync: async () => ({ granted: mockPermission.foreground }),
  requestBackgroundPermissionsAsync: async () => ({ granted: mockPermission.background }),
  hasStartedLocationUpdatesAsync: async () => mockRadio.started,
  startLocationUpdatesAsync: async () => {
    mockRadio.started = true;
  },
  stopLocationUpdatesAsync: async () => {
    mockRadio.started = false;
    mockRadio.stopped += 1;
  },
  watchPositionAsync: async (_options: unknown, callback: (fix: Fix) => void) => {
    mockRadio.watching = true;
    mockWatcher.emit = callback;
    return {
      remove: () => {
        mockRadio.watching = false;
      },
    };
  },
}));

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  // The real reader, because one of these tests is about a refusal PRINTING the
  // API's own sentence — a double that returns the fallback would pass either way.
  refusalText: (error: unknown, fallback: string) => {
    if (error && typeof error === 'object' && 'detail' in error) {
      const detail = (error as { detail?: unknown }).detail;
      if (typeof detail === 'string' && detail) return detail;
    }
    return fallback;
  },
  createApiClient: () => ({
    GET: (path: string, options?: Options) => {
      const answer = mockAnswers[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer(options);
    },
    POST: (path: string, options?: Options) => {
      mockPosts.push({ path, options });
      const answer = mockAnswers[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer(options);
    },
    DELETE: () => Promise.reject(new Error('no line')),
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });

const STUDIO = { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' };
const TRACKS = '/v1/spots/{spot_id}/tracks/recorded';

function detail(): Detail {
  return {
    id: 'sp-1',
    slug: 'mirador-de-liencres',
    name: 'Mirador de Liencres',
    lat: 43.4374,
    lon: -3.9682,
    difficulty: 'restringido',
    verification: 'verified',
    description: null,
    notes: null,
    takeoff_lat: null,
    takeoff_lon: null,
    takeoff_notes: null,
    takeoff_flags: [],
    environment: [],
    drone_types: [],
    obstacles: [],
    cautions: [],
    best_time: [],
    access_modes: [],
    access_minutes: null,
    access_difficulty: null,
    access_notes: null,
    classification: {},
    classified_at: null,
    created_at: '2026-08-01T09:00:00Z',
    author: null,
    author_handle: null,
    mine: false,
    rating_avg: null,
    rating_count: 0,
    video_provider: null,
    video_id: null,
  };
}

const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

/** The task the screen's module registered at import time (see the double above). */
const mockTask = (jest.requireMock('expo-task-manager') as { __executors: Executors }).__executors;

async function paint(node: ReactNode) {
  return await render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>{node}</SessionProvider>
    </SafeAreaProvider>,
  );
}

/** The screen, imported at the top: the module graph loads with the file, not in a test. */
async function paintRecorder() {
  return await paint(<RecorderScreen />);
}

/** One fix as the platform hands it over: epoch millis and a coords bag. */
function fix(seconds: number, lat = 43.4374): Fix {
  return {
    coords: {
      latitude: lat,
      longitude: -3.9682,
      altitude: 42,
      accuracy: 4,
      altitudeAccuracy: 3,
      heading: null,
      speed: 1.2,
    },
    timestamp: Date.now() + seconds * 1000,
  };
}

/**
 * Deliver a batch through the BACKGROUND task, the way iOS wakes the app.
 *
 * Inside `act` because the task is not a React event: it writes the walk to disk
 * and then tells the screen, so the state update lands outside anything React
 * knows about. Without it the assertions still pass and every one of them prints
 * a warning, which is how a suite stops being read.
 */
async function deliver(...fixes: Fix[]) {
  await act(async () => {
    await mockTask.run?.({ data: { locations: fixes } });
  });
}

const ME = {
  email: 'info@example.test',
  language_chosen: true,
  live_mode: false,
  name: 'Cierzo',
  notices_by_email: true,
  preferred_language: 'es',
  role: 'owner',
  tenant_id: 't',
  user_id: 'u-real',
};

function point(at: number, lat: number) {
  return {
    lat,
    lon: -3.9682,
    ele_m: 42,
    at: new Date(at).toISOString(),
    accuracy_m: 4,
    segment: 0,
  };
}

/**
 * A walk left on disk by the last run. By default it is a PAUSED walk for
 * «Faro del Caballo» (another spot), started an hour ago with two fixes.
 */
async function storeWalk(over: Record<string, unknown>) {
  const at = Date.now() - 3_600_000;
  await AsyncStorage.setItem(
    'aerset.spot-walk',
    JSON.stringify({
      spotId: 'sp-2',
      spotSlug: 'faro-del-caballo',
      spotName: 'Faro del Caballo',
      startedAt: new Date(at).toISOString(),
      endedAt: null,
      status: 'paused',
      points: [point(at + 60_000, 43.437), point(at + 120_000, 43.438)],
      activeMs: 120_000,
      legStartedAt: null,
      segment: 0,
      ...over,
    }),
  );
}

type Rendered = { props?: Record<string, unknown>; children?: (Rendered | string)[] | null };

/** The labels of every button on screen, top to bottom, off the rendered tree (glyphs dropped). */
function buttonLabels(): string[] {
  const labels: string[] = [];
  const text = (node: Rendered | string): string =>
    typeof node === 'string' ? node : (node.children ?? []).map(text).join('');
  const visit = (node: Rendered | string | null) => {
    if (!node || typeof node === 'string') return;
    if (node.props?.accessibilityRole === 'button')
      labels.push(
        text(node)
          .replace(/[→←↗↓]/g, '')
          .trim(),
      );
    for (const child of node.children ?? []) visit(child);
  };
  const tree = screen.toJSON() as Rendered | Rendered[] | null;
  for (const root of Array.isArray(tree) ? tree : [tree]) visit(root);
  return labels;
}

beforeEach(async () => {
  await AsyncStorage.clear();
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockAnswers['/v1/spots/{slug}'] = (options) => {
    // The recorder asks for ITS spot, and the blocked card asks whether the OTHER
    // one can be opened by this account: only the slugs in `mockReachable` answer.
    const slug = options?.params?.path?.slug ?? '';
    return mockReachable.has(slug)
      ? ok({
          ...detail(),
          slug,
          name: slug === 'mirador-de-liencres' ? 'Mirador de Liencres' : slug,
        })()
      : Promise.resolve({ error: { detail: 'No encontrado' }, response: { status: 404 } });
  };
  mockReachable.clear();
  mockReachable.add('mirador-de-liencres');
  mockPosts.length = 0;
  mockParams.slug = 'mirador-de-liencres';
  mockPermission.foreground = true;
  mockPermission.background = true;
  mockRadio.started = false;
  mockRadio.watching = false;
  mockRadio.stopped = 0;
  mockWatcher.emit = undefined;
  mockRouter.back.mockClear();
  mockRouter.push.mockClear();
  mockRouter.replace.mockClear();
});

describe('the walk recorder', () => {
  it('names the spot and offers exactly one action before anything is recorded', async () => {
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    expect(screen.getByText('Empezar a grabar')).toBeTruthy();
    // Nothing to pause, nothing to send, nothing to throw away.
    expect(screen.queryByText('Parar')).toBeNull();
    expect(screen.queryByText('Subir la ruta')).toBeNull();
    expect(screen.queryByText('Descartar la grabación')).toBeNull();
    // The figures read zero and the accuracy says it is still looking.
    expect(screen.getByText('0:00')).toBeTruthy();
    expect(screen.getByText(/precisión · buscando señal/)).toBeTruthy();
  });

  it('records fix by fix and sends ONE body with the points the route takes', async () => {
    mockAnswers[TRACKS] = ok({
      id: 'tr-9',
      name: 'Ruta a pie',
      point_count: 3,
      distance_m: 222,
      size_bytes: 1024,
      created_at: '2026-09-10T09:00:00Z',
      mine: true,
      polyline: null,
      decimated: false,
      dropped_low_accuracy: 0,
    });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(mockRadio.started).toBe(true));
    // With the background grant in hand it is the TASK that runs, never the
    // foreground watcher: both at once would file every fix twice.
    expect(mockRadio.watching).toBe(false);

    await deliver(fix(1, 43.437), fix(2, 43.438));
    await deliver(fix(3, 43.439));
    await waitFor(() => expect(screen.getByText('3')).toBeTruthy());
    // 0,001° of latitude twice over: 222 m, printed as metres.
    expect(screen.getByText('222 m')).toBeTruthy();

    await userEvent.press(screen.getByText('Parar'));
    await waitFor(() => expect(screen.getByText('Subir la ruta')).toBeTruthy());
    // Stopping turns the radio off, and it is not left running by the upload.
    expect(mockRadio.started).toBe(false);

    await userEvent.press(screen.getByText('Subir la ruta'));
    await waitFor(() => expect(mockPosts).toHaveLength(1));

    const call = mockPosts[0];
    // The address comes from `operations.ts`, which is what the contract guard
    // watches — never a literal written at the call site.
    expect(call?.path).toBe(TRACKS);
    expect(call?.options?.params?.path?.spot_id).toBe('sp-1');
    const body = call?.options?.body as {
      name?: string;
      started_at: string;
      ended_at: string;
      points: Record<string, unknown>[];
    };
    expect(body.name).toMatch(/^Ruta a pie · /);
    expect(typeof body.started_at).toBe('string');
    expect(typeof body.ended_at).toBe('string');
    expect(body.points).toHaveLength(3);
    expect(Object.keys(body.points[0] ?? {}).sort()).toEqual([
      'accuracy_m',
      'at',
      'ele_m',
      'lat',
      'leg',
      'lon',
    ]);
    // One leg, because nobody paused: the shape the route reads as one
    // `<trkseg>`, i.e. exactly what a walk with no pause was before legs
    // travelled at all.
    expect(body.points.map((point) => point.leg)).toEqual([0, 0, 0]);
    // Strictly forward, which is what the route refuses a walk for.
    const instants = body.points.map((point) => Date.parse(String(point.at)));
    expect(instants[1]).toBeGreaterThan(Number(instants[0]));
    expect(instants[2]).toBeGreaterThan(Number(instants[1]));

    await waitFor(() => expect(screen.getByText('La ruta ya está en la ficha.')).toBeTruthy());
  });

  it('prints the API OWN sentence when the walk is refused, and keeps the walk', async () => {
    mockAnswers[TRACKS] = () =>
      Promise.resolve({
        error: {
          detail: 'Los instantes de la traza no van hacia adelante.',
          code: 'recorded_track.time_goes_backwards',
        },
        response: { status: 422 },
      });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(mockRadio.started).toBe(true));
    await deliver(fix(1, 43.437), fix(2, 43.438));
    await userEvent.press(screen.getByText('Parar'));
    await waitFor(() => expect(screen.getByText('Subir la ruta')).toBeTruthy());

    await userEvent.press(screen.getByText('Subir la ruta'));
    await waitFor(() =>
      expect(screen.getByText('Los instantes de la traza no van hacia adelante.')).toBeTruthy(),
    );
    // A refusal is not a reason to throw away forty minutes of walking.
    expect(screen.getByText('Subir la ruta')).toBeTruthy();
  });

  it('does NOT offer «Reintentar» for a recorded_track refusal, and a second press does nothing', async () => {
    // The key is the whole reason it can tell: sending the identical body again
    // cannot make the clock run forwards. `detail` cannot answer that, and it
    // stops being answerable at all the day the same refusal arrives in English.
    mockAnswers[TRACKS] = () =>
      Promise.resolve({
        error: {
          detail: 'Los tramos de esa grabación llegan desordenados.',
          code: 'recorded_track.legs_out_of_order',
        },
        response: { status: 422 },
      });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(mockRadio.started).toBe(true));
    await deliver(fix(1, 43.437), fix(2, 43.438));
    await userEvent.press(screen.getByText('Parar'));
    await waitFor(() => expect(screen.getByText('Subir la ruta')).toBeTruthy());

    await userEvent.press(screen.getByText('Subir la ruta'));
    await waitFor(() => expect(mockPosts).toHaveLength(1));
    await waitFor(() =>
      expect(screen.getByText('Los tramos de esa grabación llegan desordenados.')).toBeTruthy(),
    );

    // The label never becomes «Reintentar» and the button no longer sends.
    expect(screen.queryByText('Reintentar')).toBeNull();
    await userEvent.press(screen.getByText('Subir la ruta'));
    expect(mockPosts).toHaveLength(1);
    // And the way out is still on screen: the walk is not thrown away.
    expect(screen.getByText('Descartar la grabación')).toBeTruthy();
  });

  it('a refusal with NO key is still retriable, because we cannot name it', async () => {
    // The branch only closes the door on what it can name. A 404 on a spot that
    // went away, a 402, anything the API answers with no key: same behaviour as
    // before the key travelled at all.
    let attempts = 0;
    mockAnswers[TRACKS] = () => {
      attempts += 1;
      return Promise.resolve({
        error: { detail: 'No hemos podido subir la ruta.' },
        response: { status: 409 },
      });
    };
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(mockRadio.started).toBe(true));
    await deliver(fix(1, 43.437), fix(2, 43.438));
    await userEvent.press(screen.getByText('Parar'));
    await waitFor(() => expect(screen.getByText('Subir la ruta')).toBeTruthy());

    await userEvent.press(screen.getByText('Subir la ruta'));
    await waitFor(() => expect(attempts).toBe(1));

    await userEvent.press(screen.getByText('Subir la ruta'));
    await waitFor(() => expect(attempts).toBe(2));
  });

  it('offers RETRY with no line, and says the recording is still on the phone', async () => {
    mockAnswers[TRACKS] = () => Promise.reject(new TypeError('Network request failed'));
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(mockRadio.started).toBe(true));
    await deliver(fix(1, 43.437), fix(2, 43.438));
    await userEvent.press(screen.getByText('Parar'));
    await waitFor(() => expect(screen.getByText('Subir la ruta')).toBeTruthy());

    await userEvent.press(screen.getByText('Subir la ruta'));
    await waitFor(() => expect(screen.getByText('Pendiente de subir')).toBeTruthy());
    expect(screen.getByText(/sigue guardada en el teléfono/)).toBeTruthy();
    expect(screen.getByText('Reintentar')).toBeTruthy();
  });

  it('records in the FOREGROUND when the background grant is withheld, and says what it costs', async () => {
    mockPermission.background = false;
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(mockRadio.watching).toBe(true));
    // The background task is NOT started: it is the other mechanism.
    expect(mockRadio.started).toBe(false);

    // The consequence, never a demand: what it costs, not what to grant.
    expect(screen.getByText('Con la pantalla encendida')).toBeTruthy();
    expect(screen.getByText(/la grabación se para al apagar la pantalla/)).toBeTruthy();
    expect(screen.queryByText(/debes/i)).toBeNull();
    expect(screen.queryByText(/tienes que dar/i)).toBeNull();

    // And it really records: the fixes arrive through the watcher instead, ONE
    // per callback — which is the delivery that used to lose one of the two.
    await act(async () => {
      mockWatcher.emit?.(fix(1, 43.437));
      mockWatcher.emit?.(fix(2, 43.438));
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await waitFor(() => expect(screen.getByText('2')).toBeTruthy());
  });

  it('on ANDROID runs the foreground SERVICE without asking for the background grant', async () => {
    // The manifest does not carry ACCESS_BACKGROUND_LOCATION (Google Play would
    // want a declaration for it): the service started on «Empezar» is what keeps
    // recording with the screen locked. A «denied» here must not matter.
    const os = jest.replaceProperty(Platform, 'OS', 'android');
    mockPermission.background = false;
    try {
      await paintRecorder();
      await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());
      await userEvent.press(screen.getByText('Empezar a grabar'));
      await waitFor(() => expect(mockRadio.started).toBe(true));
      expect(mockRadio.watching).toBe(false);
      expect(screen.queryByText('Con la pantalla encendida')).toBeNull();
    } finally {
      os.restore();
    }
  });

  it('says what to do when location is refused OUTRIGHT, and records nothing', async () => {
    mockPermission.foreground = false;
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(screen.getByText(/Sin acceso a la ubicación/)).toBeTruthy());
    expect(mockRadio.started).toBe(false);
    expect(mockRadio.watching).toBe(false);
    // Still nothing recorded, so the only action on offer is the same one.
    expect(screen.getByText('Empezar a grabar')).toBeTruthy();
  });

  it('pauses without losing what is walked, and resumes into a new leg', async () => {
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(mockRadio.started).toBe(true));
    await deliver(fix(1, 43.437), fix(2, 43.438));
    await waitFor(() => expect(screen.getByText('2')).toBeTruthy());

    await userEvent.press(screen.getByText('Pausa'));
    await waitFor(() => expect(screen.getByText('Seguir')).toBeTruthy());
    expect(mockRadio.started).toBe(false);
    // The fixes the platform keeps delivering after the pause are not walked.
    await deliver(fix(3, 43.6));
    expect(screen.getByText('2')).toBeTruthy();

    await userEvent.press(screen.getByText('Seguir'));
    await waitFor(() => expect(mockRadio.started).toBe(true));
    await deliver(fix(600, 43.537), fix(601, 43.538));
    await waitFor(() => expect(screen.getByText('4')).toBeTruthy());
    // 111 m in each leg and NOT the eleven kilometres of the drive between them.
    expect(screen.getByText('222 m')).toBeTruthy();
  });

  it('offers a walk found on disk WITHOUT taking any of the three ways out', async () => {
    const at = new Date(Date.now() - 3_600_000);
    await AsyncStorage.setItem(
      'aerset.spot-walk',
      JSON.stringify({
        spotId: 'sp-1',
        spotSlug: 'mirador-de-liencres',
        spotName: 'Mirador de Liencres',
        // Started by the credential that is linked now (`tok-1`, see the keychain
        // double above): this is the walk of a crash, not of another account.
        owner: { userId: null, tenantId: null, tokenId: 'tok-1' },
        startedAt: at.toISOString(),
        endedAt: null,
        // Still `recording` — nobody got to press «Parar».
        status: 'recording',
        points: [
          {
            lat: 43.437,
            lon: -3.9682,
            ele_m: 42,
            at: new Date(at.getTime() + 60_000).toISOString(),
            accuracy_m: 4,
            segment: 0,
          },
          {
            lat: 43.438,
            lon: -3.9682,
            ele_m: 42,
            at: new Date(at.getTime() + 120_000).toISOString(),
            accuracy_m: 4,
            segment: 0,
          },
        ],
        activeMs: 0,
        legStartedAt: at.toISOString(),
        segment: 0,
      }),
    );

    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Tenías una grabación a medias')).toBeTruthy());
    // Paused, not carrying on, and not thrown away: the three doors are offered.
    expect(screen.getByText('Seguir')).toBeTruthy();
    expect(screen.getByText('Parar')).toBeTruthy();
    expect(screen.getByText('Descartar la grabación')).toBeTruthy();
    expect(mockRadio.started).toBe(false);
    // Two minutes of walking, not the hour the phone spent switched off.
    expect(screen.getByText('2:00')).toBeTruthy();
  });

  it('says what to do when the half-done walk is from another spot: both exits, in place', async () => {
    mockReachable.add('faro-del-caballo');
    await storeWalk({ owner: { userId: null, tenantId: null, tokenId: 'tok-1' } });
    await paintRecorder();
    await waitFor(() =>
      expect(screen.getByText('La grabación a medias es de otro spot')).toBeTruthy(),
    );
    expect(screen.getByText(/Faro del Caballo/)).toBeTruthy();
    // What discarding would lose is on screen BEFORE anybody taps it.
    expect(screen.getByText(/Descartarla borra 2 puntos de la grabación empezada el/)).toBeTruthy();
    // The two ways out, and the second only because that spot can be opened.
    await waitFor(() => expect(screen.getByText(/Ir a esa grabación/)).toBeTruthy());
    expect(screen.getByText('Descartar esa grabación')).toBeTruthy();
    // And nothing here can be started over it: one walk at a time.
    expect(screen.queryByText('Empezar a grabar')).toBeNull();
  });

  it('does not offer «Ir a esa grabación» when this account cannot open that spot', async () => {
    // `mockReachable` holds only this spot: the other one answers 404.
    await storeWalk({ owner: { userId: null, tenantId: null, tokenId: 'tok-1' } });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Descartar esa grabación')).toBeTruthy());
    expect(screen.queryByText(/Ir a esa grabación/)).toBeNull();
  });

  it('goes to the other recording by REPLACING this screen', async () => {
    mockReachable.add('faro-del-caballo');
    await storeWalk({ owner: { userId: null, tenantId: null, tokenId: 'tok-1' } });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText(/Ir a esa grabación/)).toBeTruthy());
    await userEvent.press(screen.getByText(/Ir a esa grabación/));
    expect(mockRouter.replace).toHaveBeenCalledWith('/studio/spots/faro-del-caballo/grabar');
    // Still on disk: going there discards nothing.
    expect(await AsyncStorage.getItem('aerset.spot-walk')).not.toBeNull();
  });

  it('discards the stuck walk behind a confirmation, and records THIS spot without leaving', async () => {
    mockReachable.add('faro-del-caballo');
    await storeWalk({ owner: { userId: null, tenantId: null, tokenId: 'tok-1' } });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText(/Ir a esa grabación/)).toBeTruthy());

    const before = buttonLabels();
    expect(before).toEqual(['Ir a esa grabación', 'Descartar esa grabación']);
    await userEvent.press(screen.getByText('Descartar esa grabación'));

    // Rule (e): the slot the first tap landed on now holds the SAFE answer, and the
    // destructive one is a slot lower. Nothing has been deleted yet.
    const after = buttonLabels();
    expect(after).toEqual(['Ir a esa grabación', 'Conservarla', 'Sí, descartarla']);
    expect(after.indexOf('Sí, descartarla')).not.toBe(before.indexOf('Descartar esa grabación'));
    expect(await AsyncStorage.getItem('aerset.spot-walk')).not.toBeNull();

    // «Conservarla» backs out and keeps the walk.
    await userEvent.press(screen.getByText('Conservarla'));
    expect(buttonLabels()).toEqual(before);
    expect(await AsyncStorage.getItem('aerset.spot-walk')).not.toBeNull();

    await userEvent.press(screen.getByText('Descartar esa grabación'));
    await userEvent.press(screen.getByText('Sí, descartarla'));
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());
    expect(await AsyncStorage.getItem('aerset.spot-walk')).toBeNull();
    expect(screen.getByText('Grabación descartada.')).toBeTruthy();
    expect(screen.queryByText('La grabación a medias es de otro spot')).toBeNull();
    // The person never left the screen they came to.
    expect(mockRouter.replace).not.toHaveBeenCalled();
    expect(mockRouter.push).not.toHaveBeenCalled();
    expect(mockRouter.back).not.toHaveBeenCalled();
    expect(screen.getByText('Mirador de Liencres')).toBeTruthy();
  });

  it('after discarding, the ordinary recorder works for THIS spot', async () => {
    await storeWalk({ owner: { userId: null, tenantId: null, tokenId: 'tok-1' } });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Descartar esa grabación')).toBeTruthy());
    await userEvent.press(screen.getByText('Descartar esa grabación'));
    await userEvent.press(screen.getByText('Sí, descartarla'));
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(mockRadio.started).toBe(true));
    await deliver(fix(1, 43.437), fix(2, 43.438));
    await waitFor(() => expect(screen.getByText('2')).toBeTruthy());
    // The new walk is stamped with the credential that started it.
    const stored = JSON.parse((await AsyncStorage.getItem('aerset.spot-walk')) ?? '{}');
    expect(stored.spotSlug).toBe('mirador-de-liencres');
    expect(stored.owner).toEqual({ userId: null, tenantId: null, tokenId: 'tok-1' });
  });

  it('a walk of ANOTHER ACCOUNT is not resumable here, even for this very spot: discard only', async () => {
    mockAnswers['/v1/me'] = ok(ME);
    await storeWalk({
      spotId: 'sp-1',
      spotSlug: 'mirador-de-liencres',
      spotName: 'Mirador de Liencres',
      status: 'paused',
      owner: { userId: 'u-demo', tenantId: 't-demo', tokenId: 'tok-demo' },
    });
    await paintRecorder();
    await waitFor(() =>
      expect(screen.getByText('La grabación a medias es de otra cuenta')).toBeTruthy(),
    );
    // Only «Descartar»: nothing to resume, stop, upload, go to or start over it.
    expect(buttonLabels()).toEqual(['Descartar esa grabación']);
    expect(screen.queryByText('Seguir')).toBeNull();
    expect(screen.queryByText('Parar')).toBeNull();
    expect(screen.queryByText('Subir la ruta')).toBeNull();
    expect(screen.queryByText('Empezar a grabar')).toBeNull();
    expect(screen.queryByText(/Ir a esa grabación/)).toBeNull();
    expect(mockPosts).toHaveLength(0);

    await userEvent.press(screen.getByText('Descartar esa grabación'));
    await userEvent.press(screen.getByText('Sí, descartarla'));
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());
    expect(await AsyncStorage.getItem('aerset.spot-walk')).toBeNull();
    expect(mockPosts).toHaveLength(0);
  });

  it('the same PERSON in ANOTHER studio is another account too (the demo member can be the owner)', async () => {
    mockAnswers['/v1/me'] = ok(ME);
    await storeWalk({
      spotId: 'sp-1',
      spotSlug: 'mirador-de-liencres',
      spotName: 'Mirador de Liencres',
      owner: { userId: ME.user_id, tenantId: 't-demo', tokenId: 'tok-demo' },
    });
    await paintRecorder();
    await waitFor(() =>
      expect(screen.getByText('La grabación a medias es de otra cuenta')).toBeTruthy(),
    );
    expect(buttonLabels()).toEqual(['Descartar esa grabación']);
  });

  it('a walk with no owner (from before build 9) is also discard-only', async () => {
    await storeWalk({});
    await paintRecorder();
    await waitFor(() =>
      expect(screen.getByText('Hay una grabación a medias sin cuenta conocida')).toBeTruthy(),
    );
    expect(buttonLabels()).toEqual(['Descartar esa grabación']);
  });

  it('the SAME account after a re-link (new credential, same person) keeps its walk', async () => {
    mockAnswers['/v1/me'] = ok(ME);
    await storeWalk({
      spotId: 'sp-1',
      spotSlug: 'mirador-de-liencres',
      spotName: 'Mirador de Liencres',
      status: 'paused',
      owner: { userId: ME.user_id, tenantId: ME.tenant_id, tokenId: 'tok-antes-de-desenlazar' },
    });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Tenías una grabación a medias')).toBeTruthy());
    expect(screen.getByText('Seguir')).toBeTruthy();
    expect(screen.queryByText('La grabación a medias es de otra cuenta')).toBeNull();
  });

  it('labels a walk nobody has moved for days with its age, before it can be resumed by mistake', async () => {
    const week = Date.now() - 74 * 3_600_000;
    await storeWalk({
      spotId: 'sp-1',
      spotSlug: 'mirador-de-liencres',
      spotName: 'Mirador de Liencres',
      status: 'paused',
      owner: { userId: null, tenantId: null, tokenId: 'tok-1' },
      startedAt: new Date(week).toISOString(),
      points: [point(week + 60_000, 43.437), point(week + 120_000, 43.438)],
    });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Grabación antigua · hace 3 días')).toBeTruthy());
    expect(screen.getByText(/Lleva sin moverse desde entonces/)).toBeTruthy();
    // Still offered, never taken: the three ways out are there.
    expect(screen.getByText('Seguir')).toBeTruthy();
    expect(screen.getByText('Descartar la grabación')).toBeTruthy();
  });

  it('labels a STUCK walk with its age too, and a fresh one with none', async () => {
    const old = Date.now() - 30 * 3_600_000;
    await storeWalk({
      owner: { userId: null, tenantId: null, tokenId: 'tok-1' },
      startedAt: new Date(old).toISOString(),
      points: [point(old + 60_000, 43.437)],
    });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Grabación antigua · hace 1 día')).toBeTruthy());
    expect(screen.getByText(/Descartarla borra 1 punto de la grabación/)).toBeTruthy();
  });

  it('says nothing about age for a walk from the last hours', async () => {
    await storeWalk({ owner: { userId: null, tenantId: null, tokenId: 'tok-1' } });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Descartar esa grabación')).toBeTruthy());
    expect(screen.queryByText(/Grabación antigua/)).toBeNull();
  });

  it('reports what the API did with the walk, and never asks for it', async () => {
    mockAnswers[TRACKS] = ok({
      id: 'tr-9',
      name: 'Ruta a pie',
      point_count: 180,
      distance_m: 1840,
      size_bytes: 40_000,
      created_at: '2026-09-10T09:00:00Z',
      mine: true,
      polyline: null,
      decimated: true,
      dropped_low_accuracy: 12,
    });
    await paintRecorder();
    await waitFor(() => expect(screen.getByText('Empezar a grabar')).toBeTruthy());

    await userEvent.press(screen.getByText('Empezar a grabar'));
    await waitFor(() => expect(mockRadio.started).toBe(true));
    await deliver(fix(1, 43.437), fix(2, 43.438));
    await userEvent.press(screen.getByText('Parar'));
    await waitFor(() => expect(screen.getByText('Subir la ruta')).toBeTruthy());
    await userEvent.press(screen.getByText('Subir la ruta'));

    await waitFor(() => expect(screen.getByText(/se ha simplificado/)).toBeTruthy());
    expect(screen.getByText(/12 posiciones sin precisión suficiente/)).toBeTruthy();
    // The API's own figures, which are not the phone's preview.
    expect(screen.getByText(/1\.?840 m · 180 puntos/)).toBeTruthy();
  });
});
