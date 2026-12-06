// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { useWindowDimensions } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import { es } from '@/i18n/es';
import SpotSheetScreen from '../../app/(app)/studio/spots/[slug]';
import SpotsScreen from '../../app/(app)/studio/spots/index';

/**
 * COMUNIDAD, rendered.
 *
 * Fixtures are the four spots the local database really holds around Santander and
 * the coordinate the simulator is set to (`43.4623, -3.8100`). Typed against the
 * GENERATED client and never cast: a field renamed in `routes/spots.py` fails here
 * instead of painting a blank card.
 *
 * What this file is FOR, beyond «it renders»: that the route is asked the NEAR
 * question and never the box one, that a pin with no `distance_km` is not painted
 * at zero, that the verdict travels with the sentence that hands the check back,
 * that «No sugerir» POSTs, and that a spot with no uploaded track says so instead
 * of the phone drawing one.
 *
 * The ORDER is no longer asserted here and that is not a hole: the route orders by
 * distance in PostGIS since contract 1.9.0, so what this screen owes is to paint
 * the answer in the order it arrived — re-sorting would be a second authority on
 * the same question — and the ordering itself is pinned in
 * `apps/api/tests/test_spots_near.py`.
 */
type Pin = components['schemas']['SpotPin'];
type Suggestion = components['schemas']['SpotSuggestionOut'];
type Detail = components['schemas']['SpotDetail'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };
type Options = {
  params?: { path?: Record<string, string>; query?: Record<string, unknown> };
  body?: unknown;
};

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockAnswers: Record<string, (options?: Options) => Promise<Answer>> = {};
const mockGets: { path: string; options?: Options }[] = [];
const mockPosts: { path: string; key?: string; options?: Options }[] = [];
const mockDeletes: { path: string; options?: Options }[] = [];
const mockOpened: string[] = [];
const mockLinked: string[] = [];
const mockShared: string[] = [];
const mockLocation = { granted: true, lat: 43.4623, lon: -3.81, fails: false };
/** The address the sheet is opened at. `[slug].tsx` reads it and nothing else. */
const mockParams: { slug?: string } = {};
const mockPicked: { canceled: boolean; uri: string; name: string } = {
  canceled: true,
  uri: 'file:///tmp/foto.heic',
  name: 'foto.heic',
};

/** Where a `<Redirect>` was pointed, which is how the deep link is asserted. */
const mockRedirects: unknown[] = [];

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => mockRouter,
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => mockParams,
    Redirect: ({ href }: { href: unknown }) => {
      mockRedirects.push(href);
      return null;
    },
  };
});

/**
 * HOW WIDE THE WINDOW IS. Mocked at the hook's own module and read back through
 * `react-native`'s barrel, the pairing `layout.test.ts` writes down.
 *
 * **Every test that does not say otherwise runs at 393 pt, i.e. COMPACT** — one
 * column, the sheet pushed — and none of the tests that were here before this
 * wave needed an edit.
 */
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

jest.mock('expo-image-manipulator', () => ({
  SaveFormat: { JPEG: 'jpeg' },
  ImageManipulator: {
    manipulate: (uri: string) => ({
      renderAsync: async () => ({ saveAsync: async () => ({ uri: `${uri}.jpg` }) }),
    }),
  },
}));

jest.mock('expo-image-picker', () => ({
  requestCameraPermissionsAsync: async () => ({ granted: true }),
  requestMediaLibraryPermissionsAsync: async () => ({ granted: true }),
  launchCameraAsync: async () => mockPickedAsset(),
  launchImageLibraryAsync: async () => mockPickedAsset(),
}));

jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: true, assets: [] }),
}));

function mockPickedAsset() {
  if (mockPicked.canceled) return { canceled: true, assets: [] };
  return {
    canceled: false,
    assets: [{ uri: mockPicked.uri, fileName: mockPicked.name, mimeType: 'image/heic' }],
  };
}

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
  getCurrentPositionAsync: async () => {
    if (mockLocation.fails) throw new Error('no fix');
    return { coords: { latitude: mockLocation.lat, longitude: mockLocation.lon } };
  },
}));

jest.mock('expo-web-browser', () => ({
  openBrowserAsync: async (url: string) => {
    mockOpened.push(url);
  },
}));

jest.mock('expo-sharing', () => ({
  isAvailableAsync: async () => true,
  shareAsync: async (uri: string) => {
    mockShared.push(uri);
  },
}));

jest.mock('expo-file-system', () => ({
  Paths: { cache: { uri: 'file:///cache/' } },
  Directory: class {
    exists = true;
    create() {}
  },
  File: class {
    name: string;
    constructor(_folder: unknown, name: string) {
      this.name = name;
    }
    static async downloadFileAsync() {
      return { uri: 'file:///cache/spot-tracks/tr-1-ruta.gpx' };
    }
  },
}));

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: (path: string, options?: Options) => {
      mockGets.push({ path, options });
      const answer = mockAnswers[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer(options);
    },
    POST: (path: string, options?: Options) => {
      mockPosts.push({ path, key: options?.params?.path?.key, options });
      const answer = mockAnswers[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer(options);
    },
    DELETE: (path: string, options?: Options) => {
      mockDeletes.push({ path, options });
      const answer = mockAnswers[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer(options);
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const refused = () => () => Promise.resolve({ error: { detail: 'no' }, response: { status: 500 } });
/** A 204: the rating and the report answer with no body at all. */
const accepted = () => () => Promise.resolve({ response: { status: 204 } });
const notFound = () => () =>
  Promise.resolve({ error: { detail: 'no existe' }, response: { status: 404 } });

const STUDIO = { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' };

function pin(over: Partial<Pin> = {}): Pin {
  return {
    id: 'sp-1',
    slug: 'mirador-de-liencres',
    name: 'Mirador de Liencres',
    lat: 43.4374,
    lon: -3.9682,
    difficulty: 'restringido',
    verification: 'verified',
    rating_avg: 4,
    rating_count: 3,
    // The route measures it now. `null` is the box door and means «not measured
    // against this phone», which is NOT zero — zero means standing on it.
    distance_km: 13.067,
    ...over,
  };
}

function suggestion(over: Partial<Suggestion> = {}): Suggestion {
  return {
    key: 'site:43.462:-3.810',
    lat: 43.462,
    lon: -3.81,
    flights: 4,
    days: 3,
    first_flown_on: '2026-05-14',
    last_flown_on: '2026-08-30',
    max_altitude_m: 118,
    place: 'Santander',
    announced: false,
    ...over,
  };
}

const dimensions = useWindowDimensions as unknown as jest.Mock;
const PHONE = { width: 393, height: 852, scale: 3, fontScale: 1 };
/** An iPad Air 11" on its side: the narrowest window that fits list AND sheet. */
const IPAD_LANDSCAPE = { width: 1180, height: 820, scale: 2, fontScale: 1 };
/** The same iPad standing up — regular by width class, with no room to split. */
const IPAD_PORTRAIT = { width: 820, height: 1180, scale: 2, fontScale: 1 };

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
  mockGets.length = 0;
  mockPosts.length = 0;
  mockDeletes.length = 0;
  mockOpened.length = 0;
  mockLinked.length = 0;
  mockShared.length = 0;
  mockLocation.granted = true;
  mockLocation.fails = false;
  mockParams.slug = undefined;
  mockPicked.canceled = true;
  mockRouter.push.mockClear();
  mockRouter.back.mockClear();
  mockRedirects.length = 0;
  dimensions.mockReturnValue(PHONE);
});

describe('what is near the phone', () => {
  it('paints a card per spot with its handle, its point and the route own distance', async () => {
    mockAnswers['/v1/public/spots'] = ok([pin()]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);

    await waitFor(() => expect(screen.getByText('Comunidad')).toBeTruthy());
    expect(screen.getByText('Mirador de Liencres')).toBeTruthy();
    // The spot's own handle: the address the web, the map and every share link use.
    expect(screen.getByText('mirador-de-liencres')).toBeTruthy();
    expect(screen.getByText('43.43740, -3.96820')).toBeTruthy();
    // `distance_km` as the route measured it, printed with ONE decimal — the
    // register `/studio/volar` already uses for an aerodrome.
    expect(screen.getByText('13,1 km')).toBeTruthy();
    expect(screen.getByText(/1 spot$/)).toBeTruthy();
  });

  it('asks the NEAR door with a radius, and never sends a box alongside it', async () => {
    mockAnswers['/v1/public/spots'] = ok([pin()]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());

    const asked = mockGets.find((call) => call.path === '/v1/public/spots');
    const query = asked?.options?.params?.query ?? {};
    expect(query.near).toBe('43.4623,-3.81');
    // The radius this screen has always used, and NOT the edge's 150 km ceiling:
    // three times the radius is three times the rows for a question nobody asked.
    expect(query.radius_km).toBe(50);
    // The two doors are EXCLUSIVE: a corner alongside `near` is a 422
    // (`spot.bad_near`), so the box is not sent at all.
    expect(query.north).toBeUndefined();
    expect(query.south).toBeUndefined();
    expect(query.east).toBeUndefined();
    expect(query.west).toBeUndefined();
  });

  it('paints the order the ROUTE answered in, and does not re-sort it', async () => {
    // PostGIS ordered these; the screen's job is to paint them in that order.
    // Re-sorting on the phone would be a second authority on the same question.
    mockAnswers['/v1/public/spots'] = ok([
      pin({
        id: 'near',
        slug: 'mirador-de-liencres',
        name: 'Mirador de Liencres',
        distance_km: 13.067,
      }),
      pin({
        id: 'far',
        slug: 'faro-del-caballo',
        name: 'Faro del Caballo',
        lat: 43.4622,
        lon: -3.4489,
        distance_km: 29.144,
      }),
    ]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());

    const names = screen
      .getAllByText(/Mirador de Liencres|Faro del Caballo/)
      .map((node) => node.props.children);
    expect(names[0]).toBe('Mirador de Liencres');
    expect(names[1]).toBe('Faro del Caballo');
  });

  it('says «sin medir» for a null distance, and NEVER draws it as zero', async () => {
    // `null` is the box door: nothing was measured against this phone. Zero is a
    // real reading and means standing on it, so the two cannot share a string.
    mockAnswers['/v1/public/spots'] = ok([pin({ distance_km: null })]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);

    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    expect(screen.getByText('sin medir')).toBeTruthy();
    expect(screen.queryByText('0 m')).toBeNull();
    expect(screen.queryByText('0,0 km')).toBeNull();
  });

  it('prints a ZERO distance as zero, because standing on it is a real answer', async () => {
    mockAnswers['/v1/public/spots'] = ok([pin({ distance_km: 0 })]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);

    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    expect(screen.getByText('0 m')).toBeTruthy();
    expect(screen.queryByText('sin medir')).toBeNull();
  });

  it('carries the verdict as the web WORDS it, and never as a permission', async () => {
    mockAnswers['/v1/public/spots'] = ok([
      pin({ id: 'a', slug: 'a', difficulty: 'libre' }),
      pin({ id: 'b', slug: 'b', lat: 43.4623, lon: -3.8101, difficulty: 'desconocido' }),
    ]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);

    await waitFor(() => expect(screen.getByText('Sin señales en contra')).toBeTruthy());
    expect(screen.getByText('Sin comprobar')).toBeTruthy();
    // «Libre» would be a sentence of permission and a claim of completeness.
    expect(screen.queryByText('Libre')).toBeNull();
    expect(screen.queryByText(/permitido/i)).toBeNull();
    expect(screen.queryByText(/puedes volar/i)).toBeNull();
    // And no sentence ends without handing the check back.
    expect(
      screen.getByText(
        /En nuestras fuentes \(ENAIRE, MITECO\) no consta ninguna zona UAS ni espacio protegido sobre el punto\. Verifica el espacio aéreo antes de volar\./,
      ),
    ).toBeTruthy();
  });

  it('says whether the community has been there, and prints «sin valoraciones» honestly', async () => {
    mockAnswers['/v1/public/spots'] = ok([
      pin({ id: 'a', slug: 'a', verification: 'verified', rating_avg: 4, rating_count: 3 }),
      pin({
        id: 'b',
        slug: 'b',
        lat: 43.4623,
        lon: -3.8101,
        verification: 'unverified',
        rating_avg: null,
        rating_count: 0,
      }),
    ]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Verificado')).toBeTruthy());
    expect(screen.getByText('Sin verificar')).toBeTruthy();
    expect(screen.getByText('4.0 · 3')).toBeTruthy();
    expect(screen.getByText('sin valoraciones')).toBeTruthy();
  });

  it('names the sources ONCE under the list', async () => {
    mockAnswers['/v1/public/spots'] = ok([pin()]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);
    await waitFor(() =>
      expect(screen.getByText('Datos de ENAIRE y MITECO · no es asesoramiento legal')).toBeTruthy(),
    );
  });

  it('says what to do about a denied permission, and still reads the suggestions', async () => {
    mockLocation.granted = false;
    mockAnswers['/v1/spots/suggestions'] = ok([suggestion()]);
    await paint(<SpotsScreen />);
    await waitFor(() =>
      expect(
        screen.getByText(/Sin permiso de ubicación no se puede ordenar por distancia/),
      ).toBeTruthy(),
    );
    // The suggestions do not depend on where the phone is.
    expect(screen.getByText('Santander')).toBeTruthy();
  });

  it('says an empty box is empty, and where the first spot comes from', async () => {
    mockAnswers['/v1/public/spots'] = ok([]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Aquí no hay spots todavía')).toBeTruthy());
    expect(screen.getByText('Sé quien suba el primero, desde el estudio.')).toBeTruthy();
  });

  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers['/v1/public/spots'] = refused();
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('No se han podido leer los spots.')).toBeTruthy());
    expect(screen.getByRole('alert')).toBeTruthy();
  });
});

describe('taking one to the field', () => {
  it('hands the uploaded track to the share sheet', async () => {
    mockAnswers['/v1/public/spots'] = ok([pin()]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    mockAnswers['/v1/spots/{slug}'] = ok({ id: 'sp-1', slug: 'mirador-de-liencres' });
    mockAnswers['/v1/spots/{spot_id}/tracks'] = ok([{ id: 'tr-1', name: 'Ruta', size_bytes: 100 }]);
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Llevar al campo')).toBeTruthy());

    await userEvent.press(screen.getByText('Llevar al campo'));
    await waitFor(() => expect(mockShared).toHaveLength(1));
    expect(screen.getByText('La ruta se ha pasado al teléfono.')).toBeTruthy();
  });

  it('says there is nothing to take rather than drawing a GPX from a coordinate', async () => {
    mockAnswers['/v1/public/spots'] = ok([pin()]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    mockAnswers['/v1/spots/{slug}'] = ok({ id: 'sp-1', slug: 'mirador-de-liencres' });
    mockAnswers['/v1/spots/{spot_id}/tracks'] = ok([]);
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Llevar al campo')).toBeTruthy());

    await userEvent.press(screen.getByText('Llevar al campo'));
    await waitFor(() =>
      expect(screen.getByText(/Este spot no tiene ninguna ruta subida/)).toBeTruthy(),
    );
    // The sentence says why, and the phone composed nothing.
    expect(screen.getByText(/La app no dibuja uno/)).toBeTruthy();
    expect(mockShared).toHaveLength(0);
  });

  it('pushes the sheet SCREEN, and no longer hands the reader to a browser', async () => {
    mockAnswers['/v1/public/spots'] = ok([pin()]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Ver la ficha completa')).toBeTruthy());

    await userEvent.press(screen.getByText('Ver la ficha completa'));
    await waitFor(() => expect(mockRouter.push).toHaveBeenCalledTimes(1));
    expect(mockRouter.push).toHaveBeenCalledWith('/studio/spots/mirador-de-liencres');
    // This app carries an API credential and not a web session, so the browser
    // could have landed on the studio's login. Nothing opens one now.
    expect(mockOpened).toHaveLength(0);
    // And the arrow is gone with it: in this catalogue it means «this leaves».
    // The glyph never travels inside the catalogue string: it is markup.
    expect(screen.queryByText('Ver la ficha completa →')).toBeNull();
  });
});

describe('the fields this studio already flies from', () => {
  it('paints the take-off count, the window and the height, with the point in mono', async () => {
    mockAnswers['/v1/public/spots'] = ok([]);
    mockAnswers['/v1/spots/suggestions'] = ok([suggestion()]);
    await paint(<SpotsScreen />);

    await waitFor(() => expect(screen.getByText('Santander')).toBeTruthy());
    expect(screen.getByText('43.46200, -3.81000')).toBeTruthy();
    expect(screen.getByText('4 despegues en 3 días distintos')).toBeTruthy();
    expect(screen.getByText(/Entre el .* y el /)).toBeTruthy();
    expect(screen.getByText('Hasta 118 m sobre el punto de despegue')).toBeTruthy();
  });

  it('says so when none of those flights carries a height', async () => {
    mockAnswers['/v1/public/spots'] = ok([]);
    mockAnswers['/v1/spots/suggestions'] = ok([suggestion({ max_altitude_m: null })]);
    await paint(<SpotsScreen />);
    await waitFor(() =>
      expect(screen.getByText('Ninguno de esos vuelos trae altura anotada')).toBeTruthy(),
    );
  });

  it('calls a place with no municipality name by what it is', async () => {
    mockAnswers['/v1/public/spots'] = ok([]);
    mockAnswers['/v1/spots/suggestions'] = ok([suggestion({ place: null })]);
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Sin nombre de municipio')).toBeTruthy());
  });

  it('POSTs «No sugerir» and takes the row off the list', async () => {
    mockAnswers['/v1/public/spots'] = ok([]);
    mockAnswers['/v1/spots/suggestions'] = ok([suggestion()]);
    mockAnswers['/v1/spots/suggestions/{key}/dismiss'] = ok({
      dismissed: true,
      // `announced: false` is a real answer and stops nothing: since migration 0117
      // the silence has a row of its own, so this works on a field the weekly sweep
      // has not announced yet.
      announced: false,
    });
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('No sugerir')).toBeTruthy());

    await userEvent.press(screen.getByText('No sugerir'));
    await waitFor(() => expect(mockPosts).toHaveLength(1));
    // A POST and never a link: a mail scanner follows links, and here a robot's
    // click would silence a field its owner never saw.
    expect(mockPosts[0]?.path).toBe('/v1/spots/suggestions/{key}/dismiss');
    expect(mockPosts[0]?.key).toBe('site:43.462:-3.810');
    await waitFor(() => expect(screen.getByText('No se volverá a sugerir')).toBeTruthy());
    expect(screen.queryByText('Santander')).toBeNull();
  });

  it('keeps the row when the silence could not be written', async () => {
    mockAnswers['/v1/public/spots'] = ok([]);
    mockAnswers['/v1/spots/suggestions'] = ok([suggestion()]);
    mockAnswers['/v1/spots/suggestions/{key}/dismiss'] = refused();
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('No sugerir')).toBeTruthy());

    await userEvent.press(screen.getByText('No sugerir'));
    await waitFor(() => expect(screen.getByText('No se pudo silenciar')).toBeTruthy());
    expect(screen.getByText('Santander')).toBeTruthy();
  });

  it('says what has to happen for a field to appear here', async () => {
    mockAnswers['/v1/public/spots'] = ok([]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    await paint(<SpotsScreen />);
    await waitFor(() =>
      expect(screen.getByText('Todavía no hay ningún sitio repetido')).toBeTruthy(),
    );
    expect(screen.getByText(/Cuando vueles tres veces en un mismo sitio/)).toBeTruthy();
  });
});

/**
 * THE FULL SHEET, rendered.
 *
 * The fixture is the Santander spot the local database holds, with the
 * classification bag shaped exactly as `community/classification.py` writes it —
 * typed against the GENERATED client and never cast, so a field renamed in
 * `routes/spots.py` fails here instead of painting a blank line.
 *
 * What this half is FOR: that the four reads are independent — a panel or a
 * ratings page that fails leaves the sheet whole —, that «Recomprobar» is offered
 * ONLY over `desconocido` (#221's frontier), that a review and a report POST and
 * that withdrawing ASKS with the counts in front of the button before it deletes.
 */
function detail(over: Partial<Detail> = {}): Detail {
  return {
    id: 'sp-1',
    slug: 'mirador-de-liencres',
    name: 'Mirador de Liencres',
    lat: 43.4374,
    lon: -3.9682,
    difficulty: 'restringido',
    verification: 'verified',
    description: 'Un mirador sobre las dunas, con el faro enfrente.',
    notes: 'El último tramo es de tierra.',
    takeoff_lat: null,
    takeoff_lon: null,
    takeoff_notes: null,
    takeoff_flags: [],
    environment: ['costa'],
    drone_types: ['dron_estabilizado'],
    obstacles: [],
    cautions: ['aves'],
    best_time: ['puesta_sol'],
    access_modes: ['coche'],
    access_minutes: 12,
    access_difficulty: 2,
    access_notes: 'Se aparca en el arcén, en la curva.',
    classification: {
      complete: true,
      reasons: ['Entorno de aeródromo sobre el punto'],
      zones: [
        { name: 'CTR SANTANDER', lower: 0, lower_reference: 'AGL', applies_at_height: true },
        { name: 'TMA SANTANDER', lower: 305, lower_reference: 'AGL', applies_at_height: false },
      ],
      protected_areas: [{ name: 'Dunas de Liencres' }],
      nearest_aerodrome: { name: 'LEXJ', distance_km: 8.4 },
      judged_at_height_m: 120,
    },
    classified_at: '2026-08-30T09:00:00Z',
    created_at: '2026-08-01T09:00:00Z',
    author: 'Ana Ruiz',
    author_handle: null,
    mine: false,
    rating_avg: 4,
    rating_count: 3,
    video_provider: null,
    video_id: null,
    ...over,
  };
}

function review(over: Partial<components['schemas']['RatingOut']> = {}) {
  return {
    id: 'rt-1',
    rating: 5,
    comment: 'Se vuela de miedo al atardecer.',
    flew_on: '2026-08-14',
    created_at: '2026-08-15T18:00:00Z',
    author_name: 'Bruno Sáez',
    author_handle: 'bruno',
    mine: false,
    ...over,
  };
}

/** One page of reviews, answered from the offset the screen asked for. */
function ratingsPage(items: ReturnType<typeof review>[], total = items.length) {
  return (options?: Options) => {
    const offset = Number(options?.params?.query?.offset ?? 0);
    return Promise.resolve({
      data: {
        total,
        average: 4.3,
        distribution: [
          { stars: 5, count: 2 },
          { stars: 4, count: 1 },
          { stars: 3, count: 0 },
          { stars: 2, count: 0 },
          { stars: 1, count: 0 },
        ],
        items: items.slice(offset, offset + 20),
      },
      response: { status: 200 },
    });
  };
}

function seedSheet(spot: Detail = detail()) {
  mockParams.slug = spot.slug;
  mockAnswers['/v1/spots/{slug}'] = ok(spot);
  mockAnswers['/v1/public/spots/{slug}/panel'] = ok({
    id: spot.id,
    slug: spot.slug,
    name: spot.name,
    lat: spot.lat,
    lon: spot.lon,
    difficulty: spot.difficulty,
    verification: spot.verification,
    rating_avg: spot.rating_avg,
    rating_count: spot.rating_count,
    photos: [
      { id: 'ph-1', width: 1600, height: 1200, caption: null },
      { id: 'ph-2', width: 1600, height: 1200, caption: null },
    ],
    tracks: [],
    reasons: [],
    zone_names: [],
    protected_areas: [],
    environment: ['Costa'],
    drone_types: ['Dron estabilizado'],
    obstacles: [],
    cautions: ['Aves'],
    best_time: ['Ideal para puesta de sol'],
    access_modes: ['En coche'],
  });
  mockAnswers['/v1/spots/{spot_id}/tracks'] = ok([
    { id: 'tr-1', name: 'Aproximación', point_count: 412, distance_m: 1840, mine: false },
  ]);
  mockAnswers['/v1/spots/{spot_id}/ratings'] = ratingsPage([review()], 3);
  return spot;
}

describe('the spot sheet', () => {
  it('paints the sections the web paints, with the coordinate as the kicker', async () => {
    seedSheet();
    await paint(<SpotSheetScreen />);

    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    // Five decimals with a DOT: a coordinate is transcribed, not read. The
    // numeral is a SIBLING node inside the kicker, so the match is by pattern.
    expect(screen.getByText(/43\.43740, -3\.96820/)).toBeTruthy();
    // 04 · the airspace, with the verdict and the sentence that hands the check back.
    expect(screen.getByText('Con restricción')).toBeTruthy();
    expect(screen.getByText(/Verifica antes de volar/)).toBeTruthy();
    expect(screen.getByText('· Entorno de aeródromo sobre el punto')).toBeTruthy();
    expect(screen.getByText('CTR SANTANDER · suelo 0 AGL')).toBeTruthy();
    // «Checked and ruled out» is a FACT and only the explicit `false` earns it.
    expect(
      screen.getByText('TMA SANTANDER · suelo 305 AGL · fuera de tu alcance legal'),
    ).toBeTruthy();
    expect(screen.getByText('Dunas de Liencres')).toBeTruthy();
    expect(screen.getByText('LEXJ · 8,4 km')).toBeTruthy();
    // The date is not a detail: a classification with none reads as a present fact.
    expect(
      screen.getByText(/Comprobado el .* · a 120 m sobre el terreno · no es asesoramiento legal/),
    ).toBeTruthy();
    // 05 · the card, with the labels the PANEL already translated. «Verificado»
    // is said TWICE on purpose: as a chip beside the verdict and as a row of the
    // card, exactly where the web says it.
    expect(screen.getAllByText('Verificado')).toHaveLength(2);
    expect(screen.getByText('4.0 / 5 · 3')).toBeTruthy();
    expect(screen.getByText('Ana Ruiz')).toBeTruthy();
    expect(screen.getByText('· Ideal para puesta de sol')).toBeTruthy();
    // 06 · getting there, the scale's name AND its sentence.
    expect(screen.getByText('2 · Fácil')).toBeTruthy();
    expect(
      screen.getByText('Menos de 15 minutos por camino claro y sin desnivel apreciable.'),
    ).toBeTruthy();
    expect(screen.getByText('En coche')).toBeTruthy();
    expect(screen.getByText('12 min')).toBeTruthy();
    // 08 · the route, and 09 · the place in its author's words.
    expect(screen.getByText('Aproximación')).toBeTruthy();
    expect(screen.getByText('1.8 km · 412 puntos')).toBeTruthy();
    expect(screen.getByText('Un mirador sobre las dunas, con el faro enfrente.')).toBeTruthy();
  });

  it('says «se aparca en el propio punto» instead of printing zero minutes', async () => {
    seedSheet(detail({ access_minutes: 0 }));
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Se aparca en el propio punto')).toBeTruthy());
  });

  it('stays WHOLE when the panel and the reviews fail', async () => {
    seedSheet();
    mockAnswers['/v1/public/spots/{slug}/panel'] = refused();
    delete mockAnswers['/v1/spots/{spot_id}/ratings'];
    await paint(<SpotSheetScreen />);

    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    // With no panel the vocabulary falls back to the raw slugs, opened.
    expect(screen.getByText('· puesta sol')).toBeTruthy();
    expect(screen.getByText(/Todavía no ha valorado nadie este sitio\./)).toBeTruthy();
    expect(screen.getByText('Todavía no hay ninguna foto de este sitio.')).toBeTruthy();
  });

  it('answers a slug that is not there with «no encontrado» and a way back', async () => {
    mockParams.slug = 'no-existe';
    mockAnswers['/v1/spots/{slug}'] = notFound();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('No encontrado')).toBeTruthy());
    // A 404 is its own answer and not something to retry.
    expect(screen.queryByText('Volver a intentarlo')).toBeNull();
  });
});

describe('the airspace of a spot nobody checked', () => {
  it('offers «Volver a comprobar» ONLY over «desconocido», and re-reads after it', async () => {
    seedSheet(detail({ difficulty: 'desconocido', classification: {}, classified_at: null }));
    mockAnswers['/v1/spots/{spot_id}/reclassify'] = ok({
      difficulty: 'restringido',
      previous: 'desconocido',
      complete: true,
      classified_at: '2026-09-10T10:00:00Z',
      reasons: [],
    });
    await paint(<SpotSheetScreen />);

    await waitFor(() => expect(screen.getByText('Sin comprobar')).toBeTruthy());
    expect(screen.getByText(/no es asesoramiento legal/)).toBeTruthy();

    await userEvent.press(screen.getByText('Volver a comprobar'));
    await waitFor(() => expect(mockPosts).toHaveLength(1));
    // A POST and never a GET: a link scanner's click would call ENAIRE, Google
    // Geocoding — billed per call — and Open-Meteo, on this studio's account.
    expect(mockPosts[0]?.path).toBe('/v1/spots/{spot_id}/reclassify');
    // And the sheet is read again, because the verdict has moved.
    await waitFor(() =>
      expect(mockGets.filter((call) => call.path === '/v1/spots/{slug}')).toHaveLength(2),
    );
  });

  it('does NOT offer it over a verdict that WAS checked', async () => {
    seedSheet();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Con restricción')).toBeTruthy());
    // #195 withdrew the scheduled refresh; this button does not reopen it.
    expect(screen.queryByText('Volver a comprobar')).toBeNull();
  });

  it('says a 429 as a WAIT and never as a failure', async () => {
    // `RECLASSIFY_SPOT` is 20/hour per user. Nothing is broken, nothing is for
    // sale, and the only useful thing to say is how long — in the reader's
    // language, because the API's own 429 sentence is hard-coded Spanish.
    seedSheet(detail({ difficulty: 'desconocido', classification: {}, classified_at: null }));
    mockAnswers['/v1/spots/{spot_id}/reclassify'] = () =>
      Promise.resolve({
        error: {
          detail: 'Has vuelto a comprobar muchos spots seguidos.',
          retry_after_seconds: 900,
        },
        response: { status: 429 },
      });
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Volver a comprobar')).toBeTruthy());

    await userEvent.press(screen.getByText('Volver a comprobar'));
    await waitFor(() => expect(screen.getByText(/Vuelve a intentarlo dentro de 15 minutos/)));
    // NOT the failure sentence: the point could be re-checked, just not now.
    expect(screen.queryByText(es.spotSheet.airspace.recheckFailed)).toBeNull();
    // And the sheet is NOT re-read: nothing moved.
    expect(mockGets.filter((call) => call.path === '/v1/spots/{slug}')).toHaveLength(1);
  });
});

describe('the photographs of a spot, and what completes a review', () => {
  it('refuses to open a picker for a slot that does not exist', async () => {
    // The cap is the API's (`community/media.py::MAX_PER_SPOT`) and stays the
    // API's; what this buys is that nobody walks to a viewpoint, takes a picture
    // and waits through an upload to be told there was never a slot.
    seedSheet();
    mockAnswers['/v1/public/spots/{slug}/panel'] = ok({
      photos: Array.from({ length: 8 }, (_, index) => ({
        id: `ph-${index}`,
        width: 1600,
        height: 1200,
        caption: null,
      })),
    });
    mockPicked.canceled = false;
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Elegir de la galería')).toBeTruthy());
    expect(screen.getByText(/ya tiene las 8 fotos que caben/)).toBeTruthy();

    await userEvent.press(screen.getByText('Elegir de la galería'));
    await waitFor(() =>
      expect(screen.getAllByText(/ya tiene las 8 fotos que caben/).length).toBe(2),
    );
    // Nothing was uploaded and nothing was asked of the picker's permission.
    expect(mockPosts.filter((call) => call.path === '/v1/spots/{spot_id}/photos')).toHaveLength(0);
  });

  it('asks in the row before deleting a photograph, with «Cancelar» where «Borrar» was', async () => {
    // `DESIGN.md`: a destructive act confirms IN PLACE, and the destructive button
    // is NOT where the one just pressed was — the second tap of somebody in a
    // hurry lands where the first one did.
    seedSheet(detail({ mine: true }));
    mockAnswers['/v1/spots/photos/{photo_id}'] = accepted();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Portada')).toBeTruthy());

    const [firstTrash] = screen.getAllByText('Borrar');
    if (!firstTrash) throw new Error('the spot is mine, so its photographs carry a trash');
    await userEvent.press(firstTrash);
    // One press deletes NOTHING.
    expect(mockDeletes).toHaveLength(0);
    await waitFor(() => expect(screen.getByText(/Se borra para todo el mundo/)).toBeTruthy());
    expect(screen.getByText('Cancelar')).toBeTruthy();

    await userEvent.press(screen.getByText('Sí, borrarla'));
    await waitFor(() => expect(mockDeletes).toHaveLength(1));
    expect(mockDeletes[0]?.path).toBe('/v1/spots/photos/{photo_id}');
  });

  it('asks in the row before deleting your own track, and one press deletes nothing', async () => {
    // The same shape as the photograph above, in section `08`: the trash turns
    // into «Cancelar» in its own slot and the destructive button opens where
    // nothing was. Until this test the track was the last destructive control
    // on the sheet that fired on the first tap.
    seedSheet(detail({ mine: true }));
    mockAnswers['/v1/spots/{spot_id}/tracks'] = ok([
      { id: 'tr-1', name: 'Aproximación', point_count: 412, distance_m: 1840, mine: true },
    ]);
    mockAnswers['/v1/spots/tracks/{track_id}'] = accepted();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Aproximación')).toBeTruthy());

    const trashes = screen.getAllByText('Borrar');
    const trash = trashes[trashes.length - 1];
    if (!trash) throw new Error('the track is mine, so its row carries a trash');
    await userEvent.press(trash);
    expect(mockDeletes.filter((call) => call.path === '/v1/spots/tracks/{track_id}')).toHaveLength(
      0,
    );
    await waitFor(() =>
      expect(screen.getByText(/La ruta se borra para todo el mundo/)).toBeTruthy(),
    );

    await userEvent.press(screen.getByText('Sí, borrar la ruta'));
    await waitFor(() =>
      expect(
        mockDeletes.filter((call) => call.path === '/v1/spots/tracks/{track_id}'),
      ).toHaveLength(1),
    );
  });

  it('says what completes a review and never what it pays', async () => {
    // #77 took the price off the gesture precisely because pricing a star made it
    // the best-paid minute in the product. The sentence names the two halves and
    // no number.
    seedSheet();
    await paint(<SpotSheetScreen />);
    await waitFor(() =>
      expect(
        screen.getByText(/Una reseña se completa con un comentario y una foto tuya/),
      ).toBeTruthy(),
    );
    // No number and no currency IN THE SENTENCE. It is asserted over the node and
    // not over the screen because section `08` DOES promise «+20 puntos» for a
    // track — copy that predates this and belongs to another lane.
    const sentence = screen.getByText(/Una reseña se completa con un comentario y una foto tuya/)
      .props.children;
    expect(String(sentence)).not.toMatch(/\d/);
    expect(String(sentence)).not.toMatch(/punto/i);
  });
});

describe('what people say, and what you say', () => {
  it('paints the average, the spread and a review, with «Anónimo» for no name', async () => {
    seedSheet();
    mockAnswers['/v1/spots/{spot_id}/ratings'] = ratingsPage(
      [review(), review({ id: 'rt-2', author_name: null, author_handle: null, comment: null })],
      2,
    );
    await paint(<SpotSheetScreen />);

    await waitFor(() => expect(screen.getByText('4.3')).toBeTruthy());
    expect(screen.getByText('de 5 · 2 valoraciones')).toBeTruthy();
    expect(screen.getByText('Se vuela de miedo al atardecer.')).toBeTruthy();
    expect(screen.getByText('Bruno Sáez')).toBeTruthy();
    // `author_name` at null is somebody with their public page off, not a gap.
    expect(screen.getByText('Anónimo')).toBeTruthy();
    expect(screen.getByText('Sin comentario.')).toBeTruthy();
  });

  it('POSTs a review and re-reads the FIRST page instead of splicing it in', async () => {
    seedSheet();
    mockAnswers['/v1/spots/{spot_id}/rating'] = accepted();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('5 · excelente')).toBeTruthy());

    await userEvent.press(screen.getByText('4 · bueno'));
    await userEvent.press(screen.getByText('Publicar valoración'));

    await waitFor(() => expect(mockPosts).toHaveLength(1));
    expect(mockPosts[0]?.path).toBe('/v1/spots/{spot_id}/rating');
    expect(mockPosts[0]?.options?.body).toEqual({ rating: 4, comment: null, flew_on: null });
    // The API recomputes the average and the spread over the same rows, so the
    // screen asks again rather than adding a row by hand.
    await waitFor(() =>
      expect(mockGets.filter((call) => call.path === '/v1/spots/{spot_id}/ratings')).toHaveLength(
        2,
      ),
    );
    expect(screen.getByText('Tu valoración está publicada.')).toBeTruthy();
  });

  it('refuses a half-typed date before sending anything', async () => {
    seedSheet();
    mockAnswers['/v1/spots/{spot_id}/rating'] = accepted();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('5 · excelente')).toBeTruthy());

    await userEvent.press(screen.getByText('3 · correcto'));
    await userEvent.type(screen.getByLabelText('cuándo volaste'), '2026-02-31');
    await userEvent.press(screen.getByText('Publicar valoración'));

    await waitFor(() =>
      expect(screen.getByText('Esa fecha no existe. La forma es AAAA-MM-DD.')).toBeTruthy(),
    );
    expect(mockPosts).toHaveLength(0);
  });

  it('grows the list by OFFSET when «ver más» is pressed', async () => {
    seedSheet();
    mockAnswers['/v1/spots/{spot_id}/ratings'] = ratingsPage(
      Array.from({ length: 21 }, (_row, at) =>
        review({ id: `rt-${at}`, comment: `Reseña número ${at}` }),
      ),
      21,
    );
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Reseña número 0')).toBeTruthy());
    expect(screen.queryByText('Reseña número 20')).toBeNull();

    await userEvent.press(screen.getByText('Ver más reseñas'));
    await waitFor(() => expect(screen.getByText('Reseña número 20')).toBeTruthy());
    const pages = mockGets.filter((call) => call.path === '/v1/spots/{spot_id}/ratings');
    expect(pages[pages.length - 1]?.options?.params?.query?.offset).toBe(20);
    // The first twenty are still there: «ver más» appends, it does not page away.
    expect(screen.getByText('Reseña número 0')).toBeTruthy();
  });

  it('says out loud why your OWN spot has no form', async () => {
    seedSheet(detail({ mine: true }));
    await paint(<SpotSheetScreen />);
    // A rule that is not explained reads as a bug.
    await waitFor(() =>
      expect(
        screen.getByText(/Este sitio lo propusiste tú, así que no puedes valorarlo/),
      ).toBeTruthy(),
    );
    expect(screen.queryByText('Publicar valoración')).toBeNull();
  });
});

describe('reporting a spot', () => {
  it('opens the panel, POSTs the reason and says nothing happens automatically', async () => {
    seedSheet();
    mockAnswers['/v1/spots/{spot_id}/report'] = accepted();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText(es.spotSheet.report.open)).toBeTruthy());

    await userEvent.press(screen.getByText(es.spotSheet.report.open));
    await waitFor(() => expect(screen.getByText('No se puede volar ahí')).toBeTruthy());
    await userEvent.press(screen.getByText('No se puede volar ahí'));
    await userEvent.press(screen.getByText('Enviar'));

    await waitFor(() => expect(mockPosts).toHaveLength(1));
    expect(mockPosts[0]?.path).toBe('/v1/spots/{spot_id}/report');
    // The VALUES are the vocabulary the database stores and they do not move.
    expect(mockPosts[0]?.options?.body).toEqual({ reason: 'ilegal', detail: null });
    await waitFor(() =>
      expect(screen.getByText(/Un spot no desaparece porque alguien lo reporte/)).toBeTruthy(),
    );
  });
});

/**
 * BLOCKING WHOEVER PUT THE SPOT UP (App Review guideline 1.2, wave 76, lane b).
 *
 * What is pinned here is the three things that would be wrong without failing:
 * that the first press blocks NOBODY — the confirmation is in place and never a
 * native dialogue —, that the body names the SLUG and not a handle (`BlockIn`
 * takes exactly one referent and `author_handle` is `null` for anybody with
 * their public page off), and that a successful block LEAVES the sheet, because
 * migration 0121 has just made this address answer 404 for whoever pressed it.
 *
 * And the frontier: it is not offered on your own spot, where the route's only
 * possible answer is `block.yourself`.
 */
describe('blocking the person who put a spot up', () => {
  it('blocks NOTHING on the first press: the button only asks', async () => {
    seedSheet();
    mockAnswers['/v1/spots/blocks'] = ok({
      id: 'bl-1',
      handle: null,
      name: 'Ana Ruiz',
      created_at: '2026-09-11T10:00:00Z',
    });
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText(es.spotSheet.block.open)).toBeTruthy());

    await userEvent.press(screen.getByText(es.spotSheet.block.open));
    // The question, in place, with what it does and does not do — and nothing
    // has been sent.
    await waitFor(() => expect(screen.getByText(es.spotSheet.block.ask)).toBeTruthy());
    expect(mockPosts.filter((call) => call.path === '/v1/spots/blocks')).toHaveLength(0);
    // The «no» half is there and it is the one that took the opener's slot.
    expect(screen.queryByText(es.spotSheet.block.open)).toBeNull();
    expect(screen.getAllByText(es.spotSheet.cancel).length).toBeGreaterThan(0);
  });

  it('POSTs the SLUG to /v1/spots/blocks, says what changed and goes back', async () => {
    seedSheet();
    mockAnswers['/v1/spots/blocks'] = ok({
      id: 'bl-1',
      handle: null,
      name: 'Ana Ruiz',
      created_at: '2026-09-11T10:00:00Z',
    });
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText(es.spotSheet.block.open)).toBeTruthy());

    await userEvent.press(screen.getByText(es.spotSheet.block.open));
    await userEvent.press(screen.getByText(es.spotSheet.block.confirm));

    await waitFor(() =>
      expect(mockPosts.filter((call) => call.path === '/v1/spots/blocks')).toHaveLength(1),
    );
    const sent = mockPosts.find((call) => call.path === '/v1/spots/blocks');
    // The referent is the spot's handle-free SLUG. `BlockIn` refuses both keys
    // and refuses neither (`block.name_one`), so exactly one travels — and it is
    // the one this screen is certain of.
    expect(sent?.options?.body).toEqual({ spot: 'mirador-de-liencres' });
    // The sheet has just become invisible to whoever pressed it (0121 is a
    // RESTRICTIVE policy, not a filter this app applies), so the screen leaves
    // rather than re-reading itself into «No encontrado».
    expect(mockRouter.back).toHaveBeenCalledTimes(1);
  });

  it('is not offered on your OWN spot, where the route can only refuse', async () => {
    seedSheet(detail({ mine: true }));
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    expect(screen.queryByText(es.spotSheet.block.open)).toBeNull();
  });

  it('promises nothing about the other person, and never says they were told', async () => {
    seedSheet();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText(es.spotSheet.block.open)).toBeTruthy());
    await userEvent.press(screen.getByText(es.spotSheet.block.open));

    // One direction and no oracle: their map does not change and they are not
    // told, so the sentence in front of the button says both.
    const asked = await screen.findByText(es.spotSheet.block.ask);
    expect(asked).toBeTruthy();
    expect(es.spotSheet.block.ask).toMatch(/no se le avisa/);
    expect(es.spotSheet.block.done).toMatch(/no se le ha avisado/);
    // And nothing anywhere in the block copy claims the spot was taken down or
    // that anything happened to somebody's account.
    for (const line of Object.values(es.spotSheet.block)) {
      expect(line).not.toMatch(/denunci|elimina|suspend|expulsa/i);
    }
  });
});

describe('withdrawing your own spot', () => {
  it('ASKS with the counts in front of the button, then deletes and goes back', async () => {
    seedSheet(detail({ mine: true }));
    mockAnswers['/v1/spots/{spot_id}'] = ok({
      slug: 'mirador-de-liencres',
      photos: 2,
      tracks: 1,
      ratings: 3,
      orphan_blobs: 0,
    });
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Retirar')).toBeTruthy());

    // The button that opens this deletes nothing: the destructive one lives
    // inside, below what it takes down.
    await userEvent.press(screen.getByText('Retirar'));
    await waitFor(() =>
      expect(
        screen.getByText('· La ficha desaparece del mapa y su dirección deja de existir.'),
      ).toBeTruthy(),
    );
    expect(screen.getByText('· Se van 2 fotos, las que subió cualquiera.')).toBeTruthy();
    expect(screen.getByText('· Se va 1 ruta de aproximación.')).toBeTruthy();
    expect(screen.getByText('· Se borran 3 valoraciones que dejaron otras personas.')).toBeTruthy();
    // And what does NOT happen, which is as much part of the decision.
    expect(screen.getByText(/· Los puntos que ya cobraste se quedan/)).toBeTruthy();
    expect(mockDeletes).toHaveLength(0);

    await userEvent.press(screen.getByText('Sí, retirarlo'));
    await waitFor(() => expect(mockDeletes).toHaveLength(1));
    expect(mockDeletes[0]?.path).toBe('/v1/spots/{spot_id}');
    // Back to the list: this address has just stopped existing.
    expect(mockRouter.back).toHaveBeenCalledTimes(1);
  });

  it('is not offered on somebody else’s spot, and neither is the editor', async () => {
    seedSheet();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    expect(screen.queryByText('Retirar')).toBeNull();
    expect(screen.queryByText(es.spotSheet.edit)).toBeNull();
  });

  it('sends the owner to the editor SCREEN of this app, never to a browser', async () => {
    // Wave 71: «Editar» stopped being a browser hand-off. What the sentence beside
    // it says stopped being an apology and became what the form is going to ask
    // for — including the one field that is not text (#195: moving the pin is the
    // only thing that re-checks the airspace).
    seedSheet(detail({ mine: true }));
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText(es.spotSheet.edit)).toBeTruthy());
    expect(screen.getByText(/once campos y siete vocabularios/)).toBeTruthy();

    await userEvent.press(screen.getByText(es.spotSheet.edit));
    await waitFor(() => expect(mockRouter.push).toHaveBeenCalledTimes(1));
    expect(mockRouter.push).toHaveBeenCalledWith('/studio/spots/mirador-de-liencres/editar');
    // No browser was opened: the door is a screen of this app now.
    expect(mockOpened).toHaveLength(0);
  });
});

describe('the media of a spot', () => {
  it('offers the VIDEO as a watch page, and only when the spot carries one', async () => {
    seedSheet(detail({ video_provider: 'youtube', video_id: 'dQw4w9WgXcQ' }));
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText(es.spotSheet.video)).toBeTruthy());

    await userEvent.press(screen.getByText(es.spotSheet.video));
    await waitFor(() => expect(mockOpened).toHaveLength(1));
    expect(mockOpened[0]).toBe('https://www.youtube.com/watch?v=dQw4w9WgXcQ');
  });

  it('marks the first photograph as the cover and hides «Borrar» on a spot that is not yours', async () => {
    seedSheet();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Portada')).toBeTruthy());
    expect(screen.getByText('Foto 2')).toBeTruthy();
    // `PhotoOut` carries no `mine`, so the button is only drawn where it can work.
    expect(screen.queryByText('Borrar')).toBeNull();
  });

  it('converts a HEIC picked on an iPhone before uploading it', async () => {
    seedSheet();
    mockPicked.canceled = false;
    mockAnswers['/v1/spots/{spot_id}/photos'] = ok({
      id: 'ph-3',
      width: 1600,
      height: 1200,
      caption: null,
    });
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Elegir de la galería')).toBeTruthy());

    await userEvent.press(screen.getByText('Elegir de la galería'));
    await waitFor(() => expect(mockPosts).toHaveLength(1));
    expect(mockPosts[0]?.path).toBe('/v1/spots/{spot_id}/photos');
    await waitFor(() => expect(screen.getByText('La foto ya está en la ficha.')).toBeTruthy());
    // The sheet is read again so the gallery shows what was just uploaded.
    expect(mockGets.filter((call) => call.path === '/v1/spots/{slug}').length).toBeGreaterThan(1);
  });

  it('hands the uploaded track to the share sheet from the sheet too', async () => {
    seedSheet();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Llevar al campo')).toBeTruthy());

    await userEvent.press(screen.getByText('Llevar al campo'));
    await waitFor(() => expect(mockShared).toHaveLength(1));
    expect(screen.getByText('La ruta se ha pasado al teléfono.')).toBeTruthy();
  });

  it('offers RECORDING the walk first, and keeps the file picker as the second way', async () => {
    seedSheet();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Grabar la ruta a pie')).toBeTruthy());
    // The two doors, in this order: walk it, or upload a file you already have.
    expect(screen.getByText('Subir un GPX')).toBeTruthy();

    await userEvent.press(screen.getByText('Grabar la ruta a pie'));
    expect(mockRouter.push).toHaveBeenCalledWith('/studio/spots/mirador-de-liencres/grabar');
  });

  it('no longer sends anybody to somebody ELSE app for the GPX', async () => {
    // The owner's sentence: «para el GPX ya tenemos app móvil, no necesitamos
    // recomendar apps de terceros». A spot with no track used to answer it with
    // «el fichero de tu reloj o tu móvil vale»; now it invites the walk.
    seedSheet();
    mockAnswers['/v1/spots/{spot_id}/tracks'] = ok([]);
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText(/grábala andando con esta app/)).toBeTruthy());
    expect(screen.queryByText(/tu reloj/)).toBeNull();
  });
});

describe('two panes, on an iPad', () => {
  /** The sheet's own reads, so the right pane has something to draw. */
  function sheetAnswers() {
    mockAnswers['/v1/public/spots'] = ok([pin()]);
    mockAnswers['/v1/spots/suggestions'] = ok([]);
    mockAnswers['/v1/spots/{slug}'] = ok(detail());
    mockAnswers['/v1/public/spots/{slug}/panel'] = ok({ photos: [] });
    mockAnswers['/v1/spots/{spot_id}/tracks'] = ok([]);
    mockAnswers['/v1/spots/{spot_id}/ratings'] = ok({
      items: [],
      total: 0,
      average: null,
      distribution: [],
    });
  }

  it('says what the right pane is for before anything has been chosen', async () => {
    dimensions.mockReturnValue(IPAD_LANDSCAPE);
    sheetAnswers();
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    expect(screen.getByText('Elige un spot de la lista')).toBeTruthy();
  });

  it('opens the sheet IN PLACE and pushes nothing', async () => {
    dimensions.mockReturnValue(IPAD_LANDSCAPE);
    sheetAnswers();
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Ver la ficha completa')).toBeTruthy());

    await userEvent.press(screen.getByText('Ver la ficha completa'));
    // The sheet's own kicker, which since wave 69m is the pane's `04`.
    await waitFor(() => expect(screen.getByText(/\/\/ 04/)).toBeTruthy());
    expect(mockRouter.push).not.toHaveBeenCalled();
    // The list is still there beside it, which is the whole point of the layout.
    expect(screen.getByText('mirador-de-liencres')).toBeTruthy();
    // And the sheet draws no «Volver» at all — in the pane there is nowhere to
    // go back to (the list is two centimetres to the left) and on the pushed
    // screen the chevron is `StudioHeader`'s, since wave 73c.
    expect(screen.queryByText(/^volver$/i)).toBeNull();
  });

  it('CONTINUES the master`s index in the detail pane instead of restarting it', async () => {
    // `DESIGN.md` (#204), and the defect wave 69m fixed: the pane used to open
    // at `01` beside a list that was already on `03`, i.e. two indexes on one
    // screen and two answers to «dónde estoy». The logbook already did it right
    // — `01` on the left, `02`–`05` on the right — and now so does this.
    dimensions.mockReturnValue(IPAD_LANDSCAPE);
    sheetAnswers();
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Ver la ficha completa')).toBeTruthy());
    // The master spends the first three.
    expect(screen.getByText(/\/\/ 01/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 02/)).toBeTruthy();
    expect(screen.getByText(/\/\/ 03/)).toBeTruthy();

    await userEvent.press(screen.getByText('Ver la ficha completa'));
    // The sheet opens at `04` and NEVER draws a second `01`.
    await waitFor(() => expect(screen.getByText(/\/\/ 04/)).toBeTruthy());
    expect(screen.getAllByText(/\/\/ 01/)).toHaveLength(1);
    // The airspace block is the sheet's fourth section, so in the pane it lands
    // on `07`. Asserted by the LABEL, which is what ties a numeral to a section.
    expect(screen.getByText(`// 07  ${es.spotSheet.airspace.label}`)).toBeTruthy();
  });

  it('keeps the PUSHED sheet at `01`, because there it IS the screen', async () => {
    mockParams.slug = 'mirador-de-liencres';
    sheetAnswers();
    await paint(<SpotSheetScreen />);
    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    expect(screen.getByText(/\/\/ 01/)).toBeTruthy();
    // And the same airspace block is back on `04`, where the route puts it.
    expect(screen.getByText(`// 04  ${es.spotSheet.airspace.label}`)).toBeTruthy();
  });

  it('PUSHES on an iPad in portrait, because two panes do not fit there', async () => {
    dimensions.mockReturnValue(IPAD_PORTRAIT);
    sheetAnswers();
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText('Ver la ficha completa')).toBeTruthy());

    await userEvent.press(screen.getByText('Ver la ficha completa'));
    await waitFor(() => expect(mockRouter.push).toHaveBeenCalledTimes(1));
    expect(mockRouter.push).toHaveBeenCalledWith('/studio/spots/mirador-de-liencres');
  });

  it('answers a DEEP LINK with the list carrying that selection', async () => {
    // Honouring `/studio/spots/<slug>` literally would push the sheet on top of
    // a layout that is already showing it.
    dimensions.mockReturnValue(IPAD_LANDSCAPE);
    mockParams.slug = 'mirador-de-liencres';
    await paint(<SpotSheetScreen />);
    // Rendered rather than counted: React may render this wrapper more than once
    // and every one of those has to point at the same place.
    await waitFor(() => expect(mockRedirects.length).toBeGreaterThan(0));
    for (const href of mockRedirects) {
      expect(href).toEqual({
        pathname: '/studio/spots',
        params: { slug: 'mirador-de-liencres' },
      });
    }
  });

  it('opens that deep link ALREADY SELECTED once the list has it', async () => {
    dimensions.mockReturnValue(IPAD_LANDSCAPE);
    mockParams.slug = 'mirador-de-liencres';
    sheetAnswers();
    await paint(<SpotsScreen />);
    await waitFor(() => expect(screen.getByText(/\/\/ 04/)).toBeTruthy());
    expect(screen.queryByText('Elige un spot de la lista')).toBeNull();
  });

  it('keeps the COMPACT deep link a PUSHED screen, and draws one way back and not two', async () => {
    mockParams.slug = 'mirador-de-liencres';
    sheetAnswers();
    await paint(<SpotSheetScreen />);
    // The sheet itself, at the address that was asked for: no redirect to the
    // two-pane list, which is what a regular window would have done.
    await waitFor(() => expect(screen.getByText('Mirador de Liencres')).toBeTruthy());
    expect(mockRedirects).toHaveLength(0);
    // The body's own «volver» is GONE: `StudioHeader` has carried the chevron on
    // every pushed screen since wave 73c, and two of them on one screen is the
    // defect wave 75 removed. The header's is not drawn under this double of
    // `expo-router` (`useSegments: () => []` — «no navigator»), so what this
    // pins is the body.
    expect(screen.queryByText(/^volver$/i)).toBeNull();
  });
});
