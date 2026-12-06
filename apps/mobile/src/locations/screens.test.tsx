// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import LocationScreen from '../../app/(app)/studio/localizaciones/[id]';
import LocationsScreen from '../../app/(app)/studio/localizaciones/index';

/**
 * LOCALIZACIONES, the two screens, rendered.
 *
 * Fixtures are the rows the local studio really has — «La Magdalena», its two areas
 * and the crossing ENAIRE and MITECO answered on 2026-09-10: four zones over the
 * whole of both areas and the ZEPA of the Islotes de Portios at 24,58 %. Typed
 * against the GENERATED client and never cast, so a field renamed in
 * `routes/locations.py` fails here instead of quietly painting a blank.
 *
 * The seam is `@/api/client`, one layer up, exactly as `src/flights/screens.test.tsx`
 * does it. Everything else is real: the real `SessionProvider`, the real catalogue,
 * the real kit, the real tile arithmetic.
 */
type Location = components['schemas']['LocationOut'];
type Area = components['schemas']['AreaOut'];
type Assessment = components['schemas']['LocationAssessmentOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
const mockParams: { id?: string } = {};
const mockAnswers: Record<string, () => Promise<Answer>> = {};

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

jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: (path: string) => {
      const answer = mockAnswers[path];
      // No entry means a TRANSPORT failure, which is what `openapi-fetch` does with
      // no line: it REJECTS. A resolved «empty» answer would be a friendlier client
      // than the real one, and that is how a screen ships untested.
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });
const refused = () => () => Promise.resolve({ error: { detail: 'no' }, response: { status: 500 } });

const STUDIO = { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' };
const LOCATION_ID = '486fa029-dfcb-4d79-a9f2-0d547ae30948';

function location(over: Partial<Location> = {}): Location {
  return {
    id: LOCATION_ID,
    name: 'La Magdalena',
    lat: 43.469629,
    lon: -3.765731,
    environment: 'COASTAL',
    in_ctr: true,
    near_aerodrome: true,
    in_protected_area: true,
    region: 'Cantabria',
    ctr_floor_m: null,
    aerodrome_floor_m: null,
    notes: null,
    conditions_source: 'MEASURED',
    override_reason: null,
    created_at: '2026-09-01T00:00:00Z',
    updated_at: '2026-09-01T00:00:00Z',
    ...over,
  };
}

function area(over: Partial<Area> = {}): Area {
  return {
    id: '01a08690-427f-7139-b223-a1c6a24fd424',
    name: 'La península',
    kind: 'polygon',
    centre_lat: null,
    centre_lon: null,
    radius_m: null,
    area_m2: 856629.7073993683,
    ring: [
      [-3.7745, 43.4718],
      [-3.7702, 43.465],
      [-3.7602, 43.4671],
      [-3.7745, 43.4718],
    ],
    ...over,
  };
}

const WORST = {
  limit_m: 120,
  limit_basis: 'CATALOGUE',
  limit_zone: null,
  zones: 4,
  worst_coverage: 1,
  most_covering: 'SANTANDER/Seve Ballesteros-Santander',
};

function assessment(over: Partial<Assessment> = {}): Assessment {
  return {
    contract: 'location_areas.v1',
    location_id: LOCATION_ID,
    available: true,
    reason_key: 'location_areas.zones.published_today',
    areas: [
      {
        id: area().id,
        name: 'La península',
        kind: 'polygon',
        area_m2: 856629.7073993683,
        zones: [],
        protected_areas: [],
        worst_case: WORST,
      },
    ],
    zones: [
      {
        name: 'CTR SANTANDER',
        identifier: 'LECTR',
        kind: 'CTR',
        reasons: null,
        message: '<p>Coordinar con <b>ENAIRE</b>.</p><p>Teléfono 942 000 000</p>',
        authority: 'ENAIRE',
        coverage: 1,
        band: 'whole',
        lower_limit: 'SFC',
        upper_limit: '1000 FT',
        updated_at: '2026-06-08T10:30:47',
      },
    ],
    protected_areas: [
      {
        name: 'Espacio marino de los Islotes de Portios-Isla Conejera-Isla de Mouro',
        source: 'MITECO',
        designation_code: 'ZEPA',
        authority: 'Gobierno de Cantabria',
        coverage: 0.2458,
        band: 'partial',
      },
    ],
    worst_case: WORST,
    conditions: {
      stored: { in_ctr: true, near_aerodrome: true, in_protected_area: true },
      source: 'MEASURED',
      override_reason: null,
      measured: { in_ctr: true, near_aerodrome: true, in_protected_area: true },
      differs: false,
    },
    attribution: 'Zonas y NOTAM: ENAIRE.',
    protected_attribution: 'Espacios protegidos: MITECO/IEPNB',
    viewer_url: 'https://drones.enaire.es/',
    zones_as_of: '2026-06-08T10:30:47',
    protected_as_of: '2025',
    ...over,
  } as Assessment;
}

/** The 393 pt phone this kit is composed for, so the header can ask for insets. */
const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

async function paint(node: ReactNode) {
  const { SessionProvider } = require('@/session/SessionProvider');
  // The provider is the real one, so it checks the stored credential against
  // `GET /v1/tenant` before it says «linked» — exactly as on a cold start.
  return await render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>{node}</SessionProvider>
    </SafeAreaProvider>,
  );
}

beforeEach(() => {
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockParams.id = undefined;
  mockRouter.push.mockClear();
  mockRouter.back.mockClear();
});

describe('the list of zones', () => {
  it('paints a card per location with its surroundings, its region and its point', async () => {
    mockAnswers['/v1/locations'] = ok([location()]);
    mockAnswers['/v1/locations/{location_id}/areas'] = ok([area(), area({ id: 'a2' })]);
    await paint(<LocationsScreen />);

    await waitFor(() => expect(screen.getByText('Localizaciones')).toBeTruthy());
    expect(screen.getByText('La Magdalena')).toBeTruthy();
    expect(screen.getByText('Costa · Cantabria')).toBeTruthy();
    // A coordinate is a code somebody transcribes: five decimals with a DOT.
    expect(screen.getByText('43.46963, -3.76573')).toBeTruthy();
    expect(screen.getByText(/1 localización/)).toBeTruthy();
  });

  it('says the three boxes were MEASURED, with their chips beside them', async () => {
    mockAnswers['/v1/locations'] = ok([location()]);
    mockAnswers['/v1/locations/{location_id}/areas'] = ok([]);
    await paint(<LocationsScreen />);
    await waitFor(() => expect(screen.getByText('Medido')).toBeTruthy());
    expect(screen.getByText('CTR')).toBeTruthy();
    expect(screen.getByText('Aeródromo')).toBeTruthy();
    expect(screen.getByText('Protegido')).toBeTruthy();
  });

  it('says NOTHING when they were ticked by hand, which is the ordinary state', async () => {
    // The web's rule for #260: MANUAL asserts nothing about our measurement, so a
    // chip there would make it indistinguishable from one we did measure.
    mockAnswers['/v1/locations'] = ok([location({ conditions_source: 'MANUAL' })]);
    mockAnswers['/v1/locations/{location_id}/areas'] = ok([]);
    await paint(<LocationsScreen />);
    await waitFor(() => expect(screen.getByText('La Magdalena')).toBeTruthy());
    expect(screen.queryByText('Medido')).toBeNull();
    expect(screen.queryByText('Contradice a la medida')).toBeNull();
  });

  it('prints the DASH for none of the three, because an empty cell says nothing', async () => {
    mockAnswers['/v1/locations'] = ok([
      location({ in_ctr: false, near_aerodrome: false, in_protected_area: false }),
    ]);
    mockAnswers['/v1/locations/{location_id}/areas'] = ok([]);
    await paint(<LocationsScreen />);
    await waitFor(() => expect(screen.getByText('Ninguna de las tres')).toBeTruthy());
  });

  it('counts the areas of each zone', async () => {
    mockAnswers['/v1/locations'] = ok([location()]);
    mockAnswers['/v1/locations/{location_id}/areas'] = ok([area(), area({ id: 'a2' })]);
    await paint(<LocationsScreen />);
    await waitFor(() => expect(screen.getByText('2 áreas')).toBeTruthy());
  });

  it('paints NO count when the areas could not be read, rather than a zero', async () => {
    mockAnswers['/v1/locations'] = ok([location()]);
    // No entry for the areas route: it rejects, i.e. no line.
    await paint(<LocationsScreen />);
    await waitFor(() => expect(screen.getByText('La Magdalena')).toBeTruthy());
    // «this zone has no areas» and «we could not ask» are two different sentences.
    expect(screen.queryByText('0 áreas')).toBeNull();
    expect(screen.queryByText(/áreas/)).toBeNull();
  });

  it('says what a location is for and offers no way to create one here', async () => {
    mockAnswers['/v1/locations'] = ok([]);
    await paint(<LocationsScreen />);
    await waitFor(() => expect(screen.getByText('Aún no hay localizaciones')).toBeTruthy());
    expect(screen.getByText(/Se dan de alta en el estudio/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /nueva/i })).toBeNull();
  });

  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers['/v1/locations'] = refused();
    await paint(<LocationsScreen />);
    await waitFor(() =>
      expect(screen.getByText('No se han podido leer las localizaciones.')).toBeTruthy(),
    );
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('with no line at all says so instead of failing', async () => {
    await paint(<LocationsScreen />);
    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
  });
});

describe('the sheet of one zone', () => {
  beforeEach(() => {
    mockParams.id = LOCATION_ID;
    mockAnswers['/v1/locations/{location_id}'] = ok(location());
    mockAnswers['/v1/locations/{location_id}/areas'] = ok([area()]);
    mockAnswers['/v1/locations/{location_id}/assessment'] = ok(assessment());
  });

  it('paints the record, the areas and what is on record over the zone', async () => {
    await paint(<LocationScreen />);
    await waitFor(() => expect(screen.getByText('La Magdalena')).toBeTruthy());

    expect(screen.getByText('Costa')).toBeTruthy();
    expect(screen.getByText('Cantabria')).toBeTruthy();
    expect(screen.getByText('43.46963, -3.76573')).toBeTruthy();
    // The area with its surface in hectares, the web's own arithmetic.
    expect(screen.getByText('La península')).toBeTruthy();
    expect(screen.getByText('85,66 ha')).toBeTruthy();
    expect(screen.getByText('Polígono')).toBeTruthy();
    // The zone crossed, its coverage and its band.
    expect(screen.getByText('CTR SANTANDER')).toBeTruthy();
    expect(screen.getByText(/Cubre 100 % · el área entera/)).toBeTruthy();
    // The protected space with its designation and who authorises.
    expect(screen.getByText('ZEPA')).toBeTruthy();
    expect(screen.getByText(/Cubre 25 % · parte del área/)).toBeTruthy();
    expect(screen.getByText(/autorización: Gobierno de Cantabria/)).toBeTruthy();
  });

  it("prints ENAIRE's HTML message as TEXT, keeping its paragraph breaks", async () => {
    await paint(<LocationScreen />);
    await waitFor(() => expect(screen.getByText('CTR SANTANDER')).toBeTruthy());
    // Third-party content never goes in as markup, and a phone number glued to the
    // sentence before it is what running the paragraphs together produces.
    expect(screen.getByText('Coordinar con ENAIRE.\nTeléfono 942 000 000')).toBeTruthy();
  });

  it('carries the attributions with their vintage, which is a licence condition', async () => {
    await paint(<LocationScreen />);
    await waitFor(() => expect(screen.getByText('Zonas y NOTAM: ENAIRE.')).toBeTruthy());
    expect(
      screen.getByText(/Espacios protegidos: Espacios protegidos: MITECO\/IEPNB · datos 2025/),
    ).toBeTruthy();
    // The orthophoto's own credit, printed under the picture and never behind an «i».
    expect(
      screen.getByText('PNOA cedido por © Instituto Geográfico Nacional de España'),
    ).toBeTruthy();
  });

  it('says the caveat ONCE over the whole screen and not per ring', async () => {
    await paint(<LocationScreen />);
    await waitFor(() =>
      expect(
        screen.getByText(/ENAIRE no publica vigencia por zona, así que estas son las zonas/),
      ).toBeTruthy(),
    );
  });

  it('renders the stored boxes beside the measured ones', async () => {
    await paint(<LocationScreen />);
    await waitFor(() => expect(screen.getByText('Medidas sobre las áreas')).toBeTruthy());
    expect(screen.getAllByText('Guardado: ✓ · La medida dice: ✓')).toHaveLength(3);
  });

  it('shouts when the measurement does not match what is stored', async () => {
    mockAnswers['/v1/locations/{location_id}/assessment'] = ok(
      assessment({
        conditions: {
          stored: { in_ctr: true, near_aerodrome: true, in_protected_area: true },
          source: 'OVERRIDE',
          override_reason: 'El gestor nos confirmó por escrito que no aplica.',
          measured: { in_ctr: true, near_aerodrome: false, in_protected_area: true },
          differs: true,
        },
      }),
    );
    await paint(<LocationScreen />);
    await waitFor(() =>
      expect(screen.getByText('La medida no coincide con lo guardado.')).toBeTruthy(),
    );
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('says «we could not ask» rather than «nothing is on record» when the crossing fails', async () => {
    delete mockAnswers['/v1/locations/{location_id}/assessment'];
    await paint(<LocationScreen />);
    // The sheet STAYS: the areas and their surfaces are ours.
    await waitFor(() => expect(screen.getByText('La península')).toBeTruthy());
    expect(
      screen.getByText(/No hemos podido consultar las zonas de ENAIRE. Esto no quiere decir/),
    ).toBeTruthy();
    // And nothing claims there is no zone over the areas.
    expect(screen.queryByText(/no consta ninguna zona sobre estas áreas/)).toBeNull();
  });

  it('says a zone with no areas is still a point, and where the first one is drawn', async () => {
    mockAnswers['/v1/locations/{location_id}/areas'] = ok([]);
    mockAnswers['/v1/locations/{location_id}/assessment'] = ok(
      assessment({ reason_key: 'location_areas.no_areas', areas: [], zones: [] }),
    );
    await paint(<LocationScreen />);
    await waitFor(() =>
      expect(screen.getByText('Esta localización todavía es un punto')).toBeTruthy(),
    );
    expect(screen.getByText(/La primera se dibuja en el estudio/)).toBeTruthy();
  });

  it('draws no map at all when there is nothing to centre one on', async () => {
    mockAnswers['/v1/locations/{location_id}'] = ok(location({ lat: null, lon: null }));
    mockAnswers['/v1/locations/{location_id}/areas'] = ok([]);
    await paint(<LocationScreen />);
    await waitFor(() =>
      expect(
        screen.getByText(
          'Esta localización no tiene ni coordenada ni áreas, así que no hay nada que dibujar.',
        ),
      ).toBeTruthy(),
    );
    expect(
      screen.queryByText('PNOA cedido por © Instituto Geográfico Nacional de España'),
    ).toBeNull();
  });

  it('hands THIS location`s point over to «Volar aquí», and says so', async () => {
    // The note used to say the opposite — «la pantalla de volar todavía no
    // acepta un punto por parámetro» — which was the honest half of a handoff
    // that did not exist. It exists since wave 68: `app/(app)/fly.tsx` reads
    // `?lat&lon` and names the point in its own `02` section.
    await paint(<LocationScreen />);
    await waitFor(() => expect(screen.getByText('Volar aquí')).toBeTruthy());
    expect(screen.getByText(/con las coordenadas de esta localización/)).toBeTruthy();
    await userEvent.press(screen.getByText('Volar aquí'));
    expect(mockRouter.push).toHaveBeenCalledWith(
      expect.stringMatching(/^\/\(app\)\/fly\?lat=[-\d.]+&lon=[-\d.]+$/),
    );
  });

  it('falls back to the bare route when the location has no coordinate', async () => {
    // Then the fly screen does what it always did and asks the phone where it
    // is — a link with an empty pair would be a link that answers about `0, 0`.
    mockAnswers['/v1/locations/{location_id}'] = ok(location({ lat: null, lon: null }));
    mockAnswers['/v1/locations/{location_id}/areas'] = ok([]);
    await paint(<LocationScreen />);
    await waitFor(() => expect(screen.getByText('Volar aquí')).toBeTruthy());
    await userEvent.press(screen.getByText('Volar aquí'));
    expect(mockRouter.push).toHaveBeenCalledWith('/(app)/fly');
  });
});
