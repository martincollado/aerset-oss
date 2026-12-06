// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { useWindowDimensions } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import { es } from '@/i18n/es';
import EditSpotScreen from '../../../app/(app)/studio/spots/[slug]/editar';
import NewSpotScreen from '../../../app/(app)/studio/spots/nuevo';

/**
 * SUBIR UN SPOT Y CORREGIRLO, rendered.
 *
 * What this file is FOR, and none of it is «it renders»: that the CREATE screen
 * sends the point the address carried, that an EDIT sends the whole row back —
 * with the video as a URL and the take-off point still on it — after touching one
 * field, that somebody else's spot never gets a form, and that a refusal carrying
 * a key does not offer to be retried.
 *
 * The map is doubled at the KIT's boundary (`@/map`) and not below it: what these
 * screens owe is to hand `MapPicker` a point and take one back, and whether a GL
 * surface paints is `src/map/components.test.tsx`'s question, asked there against
 * the native module's own mock.
 */
type Detail = components['schemas']['SpotDetail'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };
type Options = {
  params?: { path?: Record<string, string>; query?: Record<string, unknown> };
  body?: unknown;
};

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockAnswers: Record<string, (options?: Options) => Promise<Answer>> = {};
const mockPosts: { path: string; options?: Options }[] = [];
const mockPuts: { path: string; options?: Options }[] = [];
const mockGets: { path: string; options?: Options }[] = [];
const mockParams: { slug?: string; lat?: string; lon?: string } = {};
const mockLocation = { granted: false, lat: 43.4623, lon: -3.81 };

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

jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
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

jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  requestForegroundPermissionsAsync: async () => ({ granted: mockLocation.granted }),
  getCurrentPositionAsync: async () => ({
    coords: { latitude: mockLocation.lat, longitude: mockLocation.lon },
  }),
}));

/**
 * The map kit, doubled at its own boundary.
 *
 * The picker becomes a button that drops a fixed point, which is the only thing
 * this form asks of it: give me a point and draw the one I hand back. The
 * take-off marker is rendered as text so «it is drawn and never edited here» is
 * something a test can see.
 */
jest.mock('@/map', () => {
  const { Pressable, Text } = require('react-native');
  return {
    MapPicker: ({
      value,
      onChange,
      takeoff,
    }: {
      value: { lat: number; lon: number } | null;
      onChange: (point: { lat: number; lon: number }) => void;
      takeoff: { lat: number; lon: number } | null;
    }) => (
      <Pressable accessibilityRole="button" onPress={() => onChange({ lat: 43.5, lon: -3.9 })}>
        <Text>{value ? `pin ${value.lat}, ${value.lon}` : 'sin punto'}</Text>
        <Text>{takeoff ? `despegue ${takeoff.lat}, ${takeoff.lon}` : 'sin despegue'}</Text>
      </Pressable>
    ),
  };
});

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (error: unknown, fallback: string) =>
    error && typeof error === 'object' && 'detail' in error
      ? String((error as { detail: unknown }).detail)
      : fallback,
  createApiClient: () => ({
    GET: (path: string, options?: Options) => {
      mockGets.push({ path, options });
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
    PUT: (path: string, options?: Options) => {
      mockPuts.push({ path, options });
      const answer = mockAnswers[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer(options);
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });

const STUDIO = { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' };

const VOCABULARY = {
  locale: 'es',
  access_modes: { coche_y_caminata: 'En coche y luego andando' },
  environment: { costa: 'Costa / mar' },
  drone_types: { estabilizado: 'Dron estabilizado' },
  obstacles: { ninguno: 'Sin obstáculos importantes' },
  cautions: { muy_ventosa: 'Suele hacer mucho viento' },
  best_time: { puesta_sol: 'Ideal para puesta de sol' },
  takeoff_flags: { landing_pad: 'Conviene llevar landing pad' },
  awards: [],
};

function spot(over: Partial<Detail> = {}): Detail {
  return {
    id: 'sp-1',
    slug: 'mirador-de-liencres',
    name: 'Mirador de Liencres',
    lat: 43.4322,
    lon: -3.9611,
    description: 'Acantilado',
    notes: null,
    takeoff_lat: 43.4325,
    takeoff_lon: -3.9615,
    takeoff_flags: ['landing_pad'],
    takeoff_notes: null,
    environment: ['costa'],
    drone_types: ['estabilizado'],
    obstacles: [],
    cautions: [],
    best_time: [],
    access_modes: ['coche_y_caminata'],
    access_minutes: 12,
    access_difficulty: 2,
    access_notes: null,
    video_provider: 'youtube',
    video_id: 'dQw4w9WgXcQ',
    classification: {},
    classified_at: null,
    created_at: '2026-09-01T10:00:00Z',
    difficulty: 'libre',
    mine: true,
    rating_avg: null,
    rating_count: 0,
    verification: 'unverified',
    ...over,
  };
}

const dimensions = useWindowDimensions as unknown as jest.Mock;
const PHONE = { width: 393, height: 852, scale: 3, fontScale: 1 };
const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

async function paint(node: ReactNode) {
  const { SessionProvider } = require('@/session/SessionProvider');
  return await render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>{node}</SessionProvider>
    </SafeAreaProvider>,
  );
}

beforeEach(() => {
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockAnswers['/v1/public/spots/vocabulary'] = ok(VOCABULARY);
  mockGets.length = 0;
  mockPosts.length = 0;
  mockPuts.length = 0;
  mockParams.slug = undefined;
  mockParams.lat = undefined;
  mockParams.lon = undefined;
  mockLocation.granted = false;
  mockRouter.push.mockClear();
  mockRouter.replace.mockClear();
  mockRouter.back.mockClear();
  dimensions.mockReturnValue(PHONE);
});

describe('subir un spot', () => {
  it('opens on the point the address carried, and publishes it', async () => {
    mockParams.lat = '43.4623';
    mockParams.lon = '-3.81';
    mockAnswers['/v1/spots'] = ok({ ...spot(), slug: 'faro-del-caballo' });
    await paint(<NewSpotScreen />);

    await waitFor(() => expect(screen.getByText('Subir un spot')).toBeTruthy());
    expect(screen.getByText('pin 43.4623, -3.81')).toBeTruthy();

    await userEvent.paste(screen.getByLabelText(es.spotForm.name), 'Faro del Caballo');
    await userEvent.press(screen.getByText(es.spotForm.publish));

    await waitFor(() => expect(mockPosts).toHaveLength(1));
    const body = mockPosts[0]?.options?.body as Record<string, unknown>;
    expect(mockPosts[0]?.path).toBe('/v1/spots');
    expect(body.name).toBe('Faro del Caballo');
    expect(body.lat).toBe(43.4623);
    expect(body.lon).toBe(-3.81);
    // Nothing is invented for what nobody filled in — `null` and not «».
    expect(body.description).toBeNull();
    expect(body.video).toBeNull();
    expect(body.takeoff_lat).toBeNull();
    // The address the API answered with, never one composed out of the name.
    expect(mockRouter.replace).toHaveBeenCalledWith('/studio/spots/faro-del-caballo');
  });

  it('asks the vocabulary route for the reader’s own language and paints its terms', async () => {
    await paint(<NewSpotScreen />);
    await waitFor(() => expect(screen.getByText('Subir un spot')).toBeTruthy());

    const asked = mockGets.find((call) => call.path === '/v1/public/spots/vocabulary');
    expect(asked?.options?.params?.query?.locale).toBe('es');
    // The keys are the STORED values; what the locale changes is what is painted.
    expect(screen.getByText('Ideal para puesta de sol')).toBeTruthy();
  });

  it('refuses to send an incomplete form and says WHAT is missing', async () => {
    await paint(<NewSpotScreen />);
    await waitFor(() => expect(screen.getByText('Subir un spot')).toBeTruthy());

    await userEvent.press(screen.getByText(es.spotForm.publish));

    // Each half is accused where it can be fixed: the name beside its box, the
    // pin in the banner, because a pin has no box. Both at once and never one
    // round trip at a time.
    await waitFor(() => expect(screen.getByText(es.spotForm.problems.nameTooShort)).toBeTruthy());
    expect(screen.getByText(es.spotForm.problems.pointRequired)).toBeTruthy();
    expect(mockPosts).toHaveLength(0);
  });

  it('takes the point the picker hands back', async () => {
    await paint(<NewSpotScreen />);
    await waitFor(() => expect(screen.getByText('sin punto')).toBeTruthy());

    await userEvent.press(screen.getByText('sin punto'));
    await waitFor(() => expect(screen.getByText('pin 43.5, -3.9')).toBeTruthy());
  });

  it('does NOT offer «Reintentar» over a refusal it can name', async () => {
    mockParams.lat = '43.4623';
    mockParams.lon = '-3.81';
    mockAnswers['/v1/spots'] = () =>
      Promise.resolve({
        error: { detail: 'Valores desconocidos', code: 'spot.unknown_values' },
        response: { status: 422 },
      });
    await paint(<NewSpotScreen />);
    await waitFor(() => expect(screen.getByText('Subir un spot')).toBeTruthy());
    await userEvent.paste(screen.getByLabelText(es.spotForm.name), 'Faro del Caballo');
    await userEvent.press(screen.getByText(es.spotForm.publish));

    // The API's own sentence, shown and not re-worded.
    await waitFor(() => expect(screen.getByText('Valores desconocidos')).toBeTruthy());
    expect(screen.queryByText(es.spotForm.retry)).toBeNull();
    // And nothing typed was lost by the failed save.
    expect(screen.getByDisplayValue('Faro del Caballo')).toBeTruthy();
  });
});

describe('corregir un spot propio', () => {
  it('sends the WHOLE row back after touching one field', async () => {
    mockParams.slug = 'mirador-de-liencres';
    mockAnswers['/v1/spots/{slug}'] = ok(spot());
    mockAnswers['/v1/spots/{spot_id}'] = ok(spot({ name: 'Mirador de Liencres!' }));
    await paint(<EditSpotScreen />);

    await waitFor(() => expect(screen.getByText('Corregir el spot')).toBeTruthy());
    // The sheet's take-off point is on the map, and its video is in the field.
    expect(screen.getByText('despegue 43.4325, -3.9615')).toBeTruthy();
    expect(screen.getByDisplayValue('https://www.youtube.com/watch?v=dQw4w9WgXcQ')).toBeTruthy();

    await userEvent.type(screen.getByLabelText(es.spotForm.name), '!');
    await userEvent.press(screen.getByText(es.spotForm.save));

    await waitFor(() => expect(mockPuts).toHaveLength(1));
    expect(mockPuts[0]?.path).toBe('/v1/spots/{spot_id}');
    expect(mockPuts[0]?.options?.params?.path?.spot_id).toBe('sp-1');
    const body = mockPuts[0]?.options?.body as Record<string, unknown>;
    // A PUT REPLACES the row, so what the form did not touch travels back — the
    // video as a canonical URL, the take-off point, the ticked terms and the
    // access figures.
    expect(body.name).toBe('Mirador de Liencres!');
    expect(body.video).toBe('https://www.youtube.com/watch?v=dQw4w9WgXcQ');
    expect(body.takeoff_lat).toBe(43.4325);
    expect(body.takeoff_lon).toBe(-3.9615);
    expect(body.takeoff_flags).toEqual(['landing_pad']);
    expect(body.access_minutes).toBe(12);
    expect(body.access_difficulty).toBe(2);
    expect(body.environment).toEqual(['costa']);
    expect(mockRouter.replace).toHaveBeenCalledWith('/studio/spots/mirador-de-liencres');
  });

  it('gives somebody else’s spot no form at all, and the same sentence as one that is not there', async () => {
    mockParams.slug = 'mirador-de-liencres';
    mockAnswers['/v1/spots/{slug}'] = ok(spot({ mine: false }));
    await paint(<EditSpotScreen />);

    await waitFor(() => expect(screen.getByText(es.spotForm.notFound)).toBeTruthy());
    expect(screen.queryByLabelText(es.spotForm.name)).toBeNull();
    expect(mockPuts).toHaveLength(0);
  });
});
