// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import { rememberFlights } from '@/flights/cache';
import OccurrencesScreen from '../../app/(app)/studio/sucesos/index';
import NewOccurrenceScreen from '../../app/(app)/studio/sucesos/nuevo';

/**
 * SUCESOS, RENDERED — the list and the form.
 *
 * Same arrangement as `src/flights/screens.test.tsx` and `src/papers/screen.test.tsx`:
 * one faked seam (`@/api/client`), the real provider, the real catalogue and the
 * real kit. The two native modules the form reaches — the GPS and the picker — are
 * faked, and what is asserted through them is the CALL and the BODY, which is the
 * half a laptop can check. That the sheets themselves open is in the wave's report,
 * measured on the simulator.
 *
 * The multipart send is measured HERE and not by talking to another lane: the fake
 * client keeps the request it was given, so the assertion is on the `FormData` and
 * on the `bodySerializer` returning it untouched — which is the one thing that,
 * left out, makes the API answer 422 about a field that IS there.
 */

type Occurrence = components['schemas']['OccurrenceOut'];
type Vocabulary = components['schemas']['VocabularyOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockAnswers: Record<string, () => Promise<Answer>> = {};
const mockPosts: Record<string, (init: PostInit) => Promise<Answer>> = {};
type PostInit = {
  body?: unknown;
  params?: { path?: Record<string, string> };
  bodySerializer?: (body: unknown) => unknown;
};
/** Every POST the screen made, in order, with what the client would have sent. */
const posts: { path: string; init: PostInit; serialised: unknown }[] = [];
/** Every `FormData.append` this process saw. See the multipart test for why. */
const appended: [string, unknown][] = [];

/**
 * The n-th POST, or an error naming what is missing.
 *
 * `noUncheckedIndexedAccess` is on in this app's `tsconfig`, so an index access is
 * `T | undefined` — and the honest answer to that in a test is to fail loudly with
 * the reason rather than to assert `!` and get «cannot read property of undefined»
 * three lines later.
 */
function post(index: number) {
  const found = posts[index];
  if (!found) throw new Error(`the screen made ${posts.length} POSTs, not ${index + 1}`);
  return found;
}

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => mockRouter,
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => ({}),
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

const mockLocationPermission = jest.fn(async () => ({ granted: true }));
const mockPosition = jest.fn(async () => ({
  coords: { latitude: 43.3861, longitude: -4.2891 },
}));

jest.mock('expo-location', () => ({
  requestForegroundPermissionsAsync: () => mockLocationPermission(),
  getCurrentPositionAsync: () => mockPosition(),
}));

const mockPickerPermission = jest.fn(async () => ({ granted: true }));
const mockLibrary = jest.fn(async () => ({
  canceled: false,
  assets: [{ uri: 'file:///tmp/IMG_0111.heic', mimeType: 'image/heic', fileName: 'IMG_0111.heic' }],
}));

// The conversion is a NATIVE module and there is no simulator behind this
// process. What is faked is that it answers with a JPEG copy, which is what the
// device does; the measurement that made it necessary is in `photos.ts`.
jest.mock('expo-image-manipulator', () => ({
  SaveFormat: { JPEG: 'jpeg' },
  ImageManipulator: {
    manipulate: (uri: string) => ({
      renderAsync: async () => ({
        saveAsync: async () => ({ uri: `${uri}.converted.jpg` }),
      }),
    }),
  },
}));

jest.mock('expo-image-picker', () => ({
  requestCameraPermissionsAsync: () => mockPickerPermission(),
  requestMediaLibraryPermissionsAsync: () => mockPickerPermission(),
  launchCameraAsync: () => mockLibrary(),
  launchImageLibraryAsync: () => mockLibrary(),
}));

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (error: unknown, fallback: string) => {
    const detail = (error as { detail?: unknown } | null)?.detail;
    return typeof detail === 'string' && detail ? detail : fallback;
  },
  createApiClient: () => ({
    GET: (path: string) => {
      const answer = mockAnswers[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
    POST: (path: string, init: PostInit) => {
      // Recorded exactly as `openapi-fetch` would see it, INCLUDING what the
      // serialiser does to the body — that is the property under test.
      posts.push({
        path,
        init,
        serialised: init.bodySerializer ? init.bodySerializer(init.body) : init.body,
      });
      const answer = mockPosts[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer(init);
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const created = (data: unknown) => () => Promise.resolve({ data, response: { status: 201 } });

const STUDIO = {
  tenant_id: 't',
  name: 'Estudio de pruebas',
  slug: 'pruebas',
  role: 'owner',
  operator: {},
};

/** The vocabulary as the route serves it, typed and not cast. */
const VOCABULARY: Vocabulary = {
  section: [
    { value: 'AIR_OPS', label: 'Operaciones aéreas' },
    { value: 'TECHNICAL', label: 'Técnico' },
  ],
  occurrence_class: [
    { value: 'NOT_DETERMINED', label: 'Sin determinar' },
    { value: 'INCIDENT', label: 'Incidente' },
    { value: 'ACCIDENT', label: 'Accidente' },
  ],
  flight_phase: [{ value: 'CRUISE', label: 'Crucero' }],
  status: [
    { value: 'DRAFT', label: 'Borrador' },
    { value: 'CLOSED', label: 'Cerrado' },
  ],
  aircraft_damage: [],
  vlos: [],
  operation_category: [],
  reported_to_authority: [],
  probable_cause: [],
  flight_area: [],
  untranslated: ['section', 'probable_cause', 'flight_area'],
};

function report(over: Partial<Occurrence> = {}): Occurrence {
  return {
    id: 'occ-1',
    identified: true,
    occurred_at: '2026-09-05T18:20:00Z',
    place: 'Playa de Comillas',
    section: 'AIR_OPS',
    section_label: 'Operaciones aéreas',
    occurrence_code: null,
    occurrence_code_text: null,
    occurrence_class: 'INCIDENT',
    flight_phase: 'CRUISE',
    flight_area: null,
    probable_cause: null,
    aircraft_damage: null,
    weather_relevant: null,
    vlos: null,
    operation_category: null,
    status: 'DRAFT',
    narrative_public: null,
    flight_date: null,
    flight_place: null,
    created_at: '2026-09-05T18:25:00Z',
    updated_at: '2026-09-05T18:25:00Z',
    // Both carry a default in Python and neither is optional on the wire, so the
    // fixture states them: a cast to paper over that is exactly what would keep
    // these tests green through a field rename.
    available_acts: [],
    transitions: [],
    ...over,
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

/** Fills the four fields `OccurrenceIn` demands, and nothing else. */
async function fillTheMinimum(user: ReturnType<typeof userEvent.setup>) {
  // By ACCESSIBLE NAME and never by position in the tree: on this platform there
  // is no `<label for>`, so each field carries its own `accessibilityLabel` — and
  // a test that reached the third `TextInput` would keep passing while a screen
  // reader announced nothing.
  // `paste` and not `type` (#302): what is asserted is what is SENT, and typing
  // it key by key re-renders the whole form per character — measured on the
  // report form with the machine loaded, 1.3 s → 0.5 s per test.
  await user.paste(screen.getByLabelText('Sitio'), 'Playa de Comillas');
  await user.paste(screen.getByLabelText('Asunto'), 'Enlace perdido');
  await user.press(screen.getByLabelText('Operaciones aéreas'));
  await user.paste(
    screen.getByLabelText('Solo tú y quien gestiona los partes'),
    'Se cortó el vídeo dos veces.',
  );
}

beforeEach(() => {
  appended.length = 0;
  jest.spyOn(FormData.prototype, 'append').mockImplementation(function (
    this: FormData,
    name: string,
    value: unknown,
  ) {
    appended.push([name, value]);
  } as typeof FormData.prototype.append);
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  for (const key of Object.keys(mockPosts)) delete mockPosts[key];
  posts.length = 0;
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockAnswers['/v1/occurrences/vocabulary'] = ok(VOCABULARY);
  mockRouter.push.mockClear();
  mockRouter.back.mockClear();
  mockLocationPermission.mockReset();
  mockLocationPermission.mockResolvedValue({ granted: true });
  mockPickerPermission.mockReset();
  mockPickerPermission.mockResolvedValue({ granted: true });
  rememberFlights([]);
});

afterEach(() => {
  jest.restoreAllMocks();
});

describe('the list of reports', () => {
  it('renders the served vocabulary as chips, and the instant as the row’s name', async () => {
    mockAnswers['/v1/occurrences'] = ok([report()]);
    await paint(<OccurrencesScreen />);

    await waitFor(() => expect(screen.getByText('Incidencias')).toBeTruthy());
    // The section's own heading, served by the API and never transcribed here.
    expect(screen.getByText('Operaciones aéreas')).toBeTruthy();
    expect(screen.getByText('Incidente')).toBeTruthy();
    expect(screen.getByText('Borrador')).toBeTruthy();
    expect(screen.getByText('Crucero')).toBeTruthy();
    expect(screen.getByText('Playa de Comillas')).toBeTruthy();
    expect(screen.getByText('1 parte')).toBeTruthy();
  });

  it('says WHO reads which half before the list, and marks the rows it cannot show whole', async () => {
    mockAnswers['/v1/occurrences'] = ok([
      report({ id: 'mine', title: 'Enlace perdido', identified: true }),
      // A colleague's report: the API sends the de-identified projection, so the
      // subject is `null`. That is the normal result of article 16(2).
      report({ id: 'theirs', title: null, identified: false }),
    ]);
    await paint(<OccurrencesScreen />);

    await waitFor(() =>
      expect(screen.getByText(/De cada parte, el resto del equipo ve/)).toBeTruthy(),
    );
    expect(screen.getByText('Enlace perdido')).toBeTruthy();
    // Said on the ROW too, and once: only the row that is not whole carries it.
    expect(screen.getAllByText('Sin identificar')).toHaveLength(1);
  });

  it('keeps the rows readable when the vocabulary alone fails', async () => {
    mockAnswers['/v1/occurrences'] = ok([report()]);
    delete mockAnswers['/v1/occurrences/vocabulary'];
    await paint(<OccurrencesScreen />);

    await waitFor(() => expect(screen.getByText('Playa de Comillas')).toBeTruthy());
    // The annex's heading travels on the row itself, so the section survives; the
    // class comes out as its own raw value rather than as a blank.
    expect(screen.getByText('Operaciones aéreas')).toBeTruthy();
    expect(screen.getByText('INCIDENT')).toBeTruthy();
  });

  it('with no line at all and nothing read yet, says so instead of failing', async () => {
    await paint(<OccurrencesScreen />);
    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
  });

  it('keeps the reports on screen when the line drops over a page already read', async () => {
    mockAnswers['/v1/occurrences'] = ok([report({ title: 'Enlace perdido' })]);
    await paint(<OccurrencesScreen />);
    await waitFor(() => expect(screen.getByText('Enlace perdido')).toBeTruthy());

    delete mockAnswers['/v1/occurrences'];
    await waitFor(() => expect(screen.getByText('Enlace perdido')).toBeTruthy());
  });
});

describe('writing a report', () => {
  it('posts the body with the narrative and the position the phone read', async () => {
    mockPosts['/v1/occurrences'] = created(report({ id: 'occ-new' }));
    const user = userEvent.setup();
    await paint(<NewOccurrenceScreen />);
    await waitFor(() => expect(screen.getByText('Escribir un parte')).toBeTruthy());

    await fillTheMinimum(user);
    await user.press(screen.getByRole('button', { name: /usar mi posición/i }));
    await waitFor(() => expect(screen.getByText('43.38610, -4.28910')).toBeTruthy());
    await user.press(screen.getByRole('button', { name: /Guardar el parte/i }));

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(post(0).path).toBe('/v1/occurrences');
    expect(post(0).init.body).toMatchObject({
      place: 'Playa de Comillas',
      title: 'Enlace perdido',
      section: 'AIR_OPS',
      occurrence_class: 'NOT_DETERMINED',
      narrative_private: 'Se cortó el vídeo dos veces.',
      narrative_public: null,
      lat: 43.3861,
      lon: -4.2891,
      status: 'DRAFT',
    });
    // Back to the list, which re-reads on focus: the new report arrives on top by
    // the API's own order and not by anything spliced in here.
    await waitFor(() => expect(mockRouter.back).toHaveBeenCalled());
  });

  it('says what is missing BEFORE the round trip', async () => {
    const user = userEvent.setup();
    await paint(<NewOccurrenceScreen />);
    await waitFor(() => expect(screen.getByText('Escribir un parte')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: /Guardar el parte/i }));
    await waitFor(() =>
      expect(
        screen.getByText('Faltan el sitio, el asunto, la sección o el relato reservado.'),
      ).toBeTruthy(),
    );
    // Nothing travelled: the API's 422 is honest and arrives after somebody has
    // already pressed send with a story typed in a field.
    expect(posts).toHaveLength(0);
  });

  it('shows the photograph BEFORE sending it, and attaches it AFTER the report', async () => {
    mockPosts['/v1/occurrences'] = created(report({ id: 'occ-new' }));
    mockPosts['/v1/occurrences/{occurrence_id}/attachments'] = created({
      available: true,
      items: [],
      max_bytes: 10_485_760,
      accepted: ['image/jpeg'],
    });
    const user = userEvent.setup();
    await paint(<NewOccurrenceScreen />);
    await waitFor(() => expect(screen.getByText('Escribir un parte')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: /elegir del carrete/i }));
    // `DESIGN.md`: a file is SEEN before it is sent.
    await waitFor(() => expect(screen.getByText('IMG_0111.jpg')).toBeTruthy());
    expect(screen.getByText('1 foto')).toBeTruthy();

    await fillTheMinimum(user);
    await user.press(screen.getByRole('button', { name: /Guardar el parte/i }));

    await waitFor(() => expect(posts).toHaveLength(2));
    // The ORDER: the report cannot carry the picture, because the attachment route
    // needs its id.
    expect(posts.map((made) => made.path)).toEqual([
      '/v1/occurrences',
      '/v1/occurrences/{occurrence_id}/attachments',
    ]);
    expect(post(1).init.params?.path).toEqual({ occurrence_id: 'occ-new' });

    // The body is a `FormData` and the serialiser hands it back UNTOUCHED. Without
    // that, `openapi-fetch` JSON-encodes it and the API answers 422 about a `file`
    // field that IS there.
    const sent = post(1).serialised as FormData;
    expect(sent).toBe(post(1).init.body);
    expect(sent instanceof FormData).toBe(true);
    // The PART is checked through the `append` this process saw and not by reading
    // it back: `attachments.ts` records the measurement — the `FormData` of this
    // environment is Node's, which coerces the object to `"[object Object]"`, so
    // reading it back would measure the polyfill and not the code.
    expect(appended).toEqual([
      [
        'file',
        {
          // CONVERTED: an iPhone's library gives HEIC and the route's own list is
          // jpeg/png/webp/pdf. Measured against the API on the simulator before
          // this conversion existed: the report was written and `items` came back
          // EMPTY.
          uri: 'file:///tmp/IMG_0111.heic.converted.jpg',
          name: 'IMG_0111.jpg',
          type: 'image/jpeg',
        },
      ],
    ]);
    // And no `Content-Type` is written by hand: RN computes the multipart boundary
    // itself, and one without a boundary makes the server unable to split parts.
    expect(post(1).init).not.toHaveProperty('headers');
  });

  it('keeps the report when a photograph does not make it, and says so', async () => {
    mockPosts['/v1/occurrences'] = created(report({ id: 'occ-new' }));
    // The attachment route refuses (too big, or the table has not shipped).
    mockPosts['/v1/occurrences/{occurrence_id}/attachments'] = () =>
      Promise.resolve({ error: { detail: 'demasiado grande' }, response: { status: 422 } });
    const user = userEvent.setup();
    await paint(<NewOccurrenceScreen />);
    await waitFor(() => expect(screen.getByText('Escribir un parte')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: /elegir del carrete/i }));
    await waitFor(() => expect(screen.getByText('IMG_0111.jpg')).toBeTruthy());
    await fillTheMinimum(user);
    await user.press(screen.getByRole('button', { name: /Guardar el parte/i }));

    await waitFor(() => expect(screen.getByText(/El parte está guardado/)).toBeTruthy());
    // The screen STAYS: going back would hide that a picture did not make it.
    expect(mockRouter.back).not.toHaveBeenCalled();
  });

  it('prints the API’s own refusal rather than re-wording it', async () => {
    mockPosts['/v1/occurrences'] = () =>
      Promise.resolve({
        error: { detail: 'Ese epígrafe no está en la lista oficial.' },
        response: { status: 422 },
      });
    const user = userEvent.setup();
    await paint(<NewOccurrenceScreen />);
    await waitFor(() => expect(screen.getByText('Escribir un parte')).toBeTruthy());

    await fillTheMinimum(user);
    await user.press(screen.getByRole('button', { name: /Guardar el parte/i }));

    await waitFor(() =>
      expect(screen.getByText('Ese epígrafe no está en la lista oficial.')).toBeTruthy(),
    );
  });

  it('says the position was refused and lets the report be written anyway', async () => {
    mockLocationPermission.mockResolvedValue({ granted: false });
    const user = userEvent.setup();
    await paint(<NewOccurrenceScreen />);
    await waitFor(() => expect(screen.getByText('Escribir un parte')).toBeTruthy());

    await user.press(screen.getByRole('button', { name: /usar mi posición/i }));
    await waitFor(() =>
      expect(
        screen.getByText('Sin permiso de ubicación no se puede leer la posición.'),
      ).toBeTruthy(),
    );
    // The button is still there: a refusal is not a dead end.
    expect(screen.getByRole('button', { name: /usar mi posición/i })).toBeTruthy();
  });

  it('with no vocabulary offers no chooser and refuses to send', async () => {
    delete mockAnswers['/v1/occurrences/vocabulary'];
    await paint(<NewOccurrenceScreen />);

    await waitFor(() =>
      expect(screen.getByText(/No hemos podido leer las listas de la autoridad/)).toBeTruthy(),
    );
    // A chooser with no options reads as a broken control, so nothing is painted.
    expect(screen.queryByLabelText('Operaciones aéreas')).toBeNull();
    expect(screen.getByRole('button', { name: /Guardar el parte/i })).toBeDisabled();
  });

  it('offers the flights of the logbook page the phone already read', async () => {
    rememberFlights([
      {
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
        place: 'Santander',
        shoot_id: null,
        start_time: null,
      },
    ]);
    mockPosts['/v1/occurrences'] = created(report({ id: 'occ-new' }));
    const user = userEvent.setup();
    await paint(<NewOccurrenceScreen />);
    await waitFor(() => expect(screen.getByText('Escribir un parte')).toBeTruthy());

    expect(screen.getByLabelText('Sin vuelo enlazado')).toBeTruthy();
    await user.press(screen.getByLabelText('31 may 2026 · Santander'));
    await fillTheMinimum(user);
    await user.press(screen.getByRole('button', { name: /Guardar el parte/i }));

    await waitFor(() => expect(posts).toHaveLength(1));
    expect(post(0).init.body).toMatchObject({ flight_id: 'fl-1' });
  });
});
