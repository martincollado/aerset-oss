// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import * as Location from 'expo-location';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { es } from '@/i18n/es';
import { forgetBaseMap, OPENFREEMAP_STYLE, PNOA_CREDIT } from '@/map';
import { PALETTES } from '@/theme/tokens';
import FlyScreen from '../../app/(app)/fly';

/**
 * «VOLAR AQUÍ», RENDERED.
 *
 * ## What is faked, and it is two seams
 *
 * `@/api/client`, the way `src/flights/screens.test.tsx` does it — a client whose
 * `GET` answers from a table, and a path with no entry REJECTS, because that is
 * what `openapi-fetch` does with no line. And `expo-location`, because a
 * simulator's GPS is not a property of this screen: what has to be right here is
 * what happens when the permission is refused and when the transport dies, and
 * neither of those can be arranged by moving a phone.
 *
 * Everything else is the real thing: the real `SessionProvider`, the real
 * catalogue, the real kit, the real `src/fly/point.ts`.
 *
 * The fixtures are the shapes MEASURED against the local API for Santander on
 * 2026-09-10 — four zones on the point, `worst: null`, `Kp 3.0` with no storm
 * rung, one airfield at 4,0 km and zero protected areas — so what is asserted is
 * what the product answers and not what a document says it could.
 */
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockAnswers: Record<string, () => Promise<Answer>> = {};
const mockLocation = {
  granted: true,
  lat: 43.4623,
  lon: -3.81,
  accuracy: 12,
  throws: false,
};

/**
 * The address this screen was opened at. Empty is the ordinary case — the tab —
 * and a pair is the handoff from a shoot or a location.
 */
const mockParams: { lat?: string; lon?: string } = {};

jest.mock('expo-router', () => {
  const { useEffect } = require('react');
  return {
    // no navigator here: the header draws no way back (src/nav/back.ts)
    useSegments: () => [],
    useRouter: () => ({ push: jest.fn(), replace: jest.fn(), back: jest.fn() }),
    useFocusEffect: (effect: () => void) => useEffect(effect, [effect]),
    useLocalSearchParams: () => mockParams,
  };
});

jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  requestForegroundPermissionsAsync: jest.fn(async () => ({
    granted: mockLocation.granted,
    status: mockLocation.granted ? 'granted' : 'denied',
    canAskAgain: true,
  })),
  getCurrentPositionAsync: jest.fn(async () => {
    if (mockLocation.throws) throw new Error('no fix');
    return {
      coords: {
        latitude: mockLocation.lat,
        longitude: mockLocation.lon,
        accuracy: mockLocation.accuracy,
        altitude: null,
        heading: null,
        speed: null,
        altitudeAccuracy: null,
      },
      timestamp: Date.UTC(2026, 8, 10, 7, 42, 0),
    };
  }),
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
      // No entry means a TRANSPORT failure, which is what the real client does
      // with no line: it REJECTS. A resolved «empty» answer would be a friendlier
      // client than the real one, and that is how a screen ships untested.
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
  }),
}));

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

/** ENAIRE's answer for the point, with its message as the HTML it really is. */
const AIRSPACE = {
  available: true,
  lat: 43.4623,
  lon: -3.81,
  zones: [
    {
      name: 'SANTANDER/Seve Ballesteros-Santander',
      identifier: 'LEXJ0',
      kind: 'Aeródromo',
      reasons: 'AIR_TRAFFIC',
      message:
        '<p><font color="#dc143c">NO permitido el vuelo a drones excepto coordinación.' +
        '</font></p><p>Realice su solicitud a través del contacto indicado.</p>',
      lower: 0,
      lower_reference: 'AGL',
      upper: 900,
      upper_reference: 'AGL',
      contact: { authority: 'AENA', phones: [], emails: [], service: null, url: null },
      updated: '2026-06-08T10:30:47',
      applies_at_height: true,
    },
    {
      name: 'TMA SANTANDER',
      identifier: 'LEXJ_TMA',
      kind: 'TMA',
      reasons: 'AIR_TRAFFIC',
      message: '<p>Nivel inferior: 1000ft AGL</p>',
      lower: 305,
      lower_reference: 'AMSL',
      upper: 4420,
      upper_reference: 'AMSL',
      contact: null,
      updated: '2026-06-08T10:30:47',
      applies_at_height: null,
    },
  ],
  notams: [],
  frequencies: [],
  terrain_elevation_m: 12,
  attribution: 'Zonas y NOTAM: ENAIRE. La última palabra la tiene su visor oficial.',
  viewer_url: 'https://drones.enaire.es/',
  obstacles: { available: false, radius_m: 2000, total: 0, obstacles: [] },
};

/**
 * The box answer, which is the ONLY one of the two airspace routes that carries
 * the polygons — and, since wave 70, the one the native map draws from. The
 * first zone has a ring and the second has none on purpose: a zone with no shape
 * is dropped rather than drawn on the null island.
 */
const RING = [
  [-3.9, 43.4],
  [-3.7, 43.4],
  [-3.7, 43.6],
  [-3.9, 43.4],
];

const ZONES = {
  available: true,
  truncated: false,
  zones: [
    { name: 'SANTANDER/Seve Ballesteros-Santander', rings: [RING], kind: 'REQ_AUTHORIZATION' },
    { name: 'TMA SANTANDER', rings: [], kind: 'INFORMATION' },
  ],
};

function weather(over: { worst?: string | null; concerns?: unknown[] } = {}) {
  const now = new Date();
  const pad = (value: number) => String(value).padStart(2, '0');
  const date = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const hour = `${pad(now.getHours())}:00`;
  return {
    available: true,
    lat: 43.4623,
    lon: -3.81,
    days: [],
    hours: [
      {
        time: `${date}T${hour}`,
        date,
        hour,
        wind_ms: 1.1,
        gusts_ms: 1.9,
        precipitation_probability: 0,
        visibility_m: 33580,
        temperature_c: 18.3,
        worst: over.worst ?? null,
        daylight: true,
      },
    ],
    window: {
      date,
      start: hour,
      end: `${hour.slice(0, 2)}:59`,
      worst: over.worst ?? null,
      concerns: over.concerns ?? [],
      sunrise: '07:48',
      sunset: '20:34',
      after_sunset: false,
    },
    attribution: 'Previsión: Open-Meteo',
    horizon_days: 7,
    limited_by_plan: true,
    planetary_kp: {
      available: true,
      scope: 'planetary',
      kp: 3,
      scale: null,
      observed_at: '2026-09-09T18:00:00+00:00',
      attribution: 'Índice Kp: NOAA SWPC',
      source_url: 'https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json',
    },
  };
}

const AERODROMES = {
  lat: 43.4623,
  lon: -3.81,
  radius_km: 30,
  aerodromes: [
    {
      icao: 'LEXJ',
      iata: 'SDR',
      name: 'Seve Ballesteros-Santander Airport',
      kind: 'AD',
      city: 'Santander',
      lat: 43.4271,
      lon: -3.82,
      elevation_m: 4.9,
      distance_km: 3.9965,
      frequencies: [{ kind: 'APP', description: 'APP', value: '118.375', notation: 'MHZ' }],
    },
  ],
  attribution: 'Aeródromos: OurAirports · dominio público',
  dataset_vintage: '2026-07-27',
};

const PROTECTED = {
  available: true,
  lat: 43.4623,
  lon: -3.81,
  areas: [],
  attribution: 'Fuente: © Ministerio para la Transición Ecológica y Reto Demográfico (MITECO)',
  dataset_vintage: null,
};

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

/** Everything answering, which is the shape Santander really returns. */
function everythingAnswers(over: { worst?: string | null; concerns?: unknown[] } = {}) {
  mockAnswers['/v1/geo/airspace'] = ok(AIRSPACE);
  mockAnswers['/v1/geo/public/zones'] = ok(ZONES);
  mockAnswers['/v1/geo/weather'] = ok(weather(over));
  mockAnswers['/v1/geo/aerodromes'] = ok(AERODROMES);
  mockAnswers['/v1/geo/protected-areas'] = ok(PROTECTED);
}

/**
 * The base map's style, which `src/map/style.ts` fetches with the global `fetch`
 * and NOT through `@/api/client`. Without this stub every test of this file would
 * make a real request to OpenFreeMap — slow, flaky, and a network call inside a
 * suite that is otherwise entirely sealed.
 */
const MAP_STYLE = {
  version: 8,
  sources: { openmaptiles: { type: 'vector', url: 'https://tiles.openfreemap.org/planet' } },
  layers: [
    { id: 'water', type: 'fill', paint: { 'fill-color': '#cfd8dc' } },
    { id: 'places', type: 'symbol', layout: { 'text-field': ['get', 'name:latin'] } },
  ],
};

beforeEach(() => {
  forgetBaseMap();
  global.fetch = jest.fn(async (url: string) => ({
    ok: true,
    status: 200,
    json: async () =>
      url === OPENFREEMAP_STYLE ? MAP_STYLE : { attribution: 'OpenFreeMap &copy; OpenMapTiles' },
  })) as unknown as typeof fetch;
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  mockParams.lat = undefined;
  mockParams.lon = undefined;
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockLocation.granted = true;
  mockLocation.throws = false;
  mockLocation.accuracy = 12;
  (Location.requestForegroundPermissionsAsync as jest.Mock).mockClear();
  (Location.getCurrentPositionAsync as jest.Mock).mockClear();
});

afterEach(() => {
  forgetBaseMap();
  // @ts-expect-error the stub is the test's, not the runtime's
  global.fetch = undefined;
});

describe('«Volar aquí» with the permission refused', () => {
  it('says the door is closed and offers the coordinates by hand', async () => {
    mockLocation.granted = false;
    everythingAnswers();
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText(es.fly.permissionBody)).toBeTruthy());
    // NEUTRAL: there is nothing wrong and nothing that stops anybody flying —
    // there is a closed door. So no alert role is published for it.
    // The caps are `textTransform`, so the SOURCE string is what is in the tree —
    // which is the rule of `DESIGN.md` («la versal va en el CSS») made checkable.
    expect(screen.getByText(es.fly.permissionKicker)).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    // And the way round it is on the screen, in the mono register.
    expect(screen.getByLabelText(es.fly.manualLabel)).toBeTruthy();
    // Nothing was read, so no section that describes a point is painted.
    expect(screen.queryByText(es.fly.airspaceLabel)).toBeNull();
  });

  it('reads the point somebody types, and refuses one that is not on the globe', async () => {
    mockLocation.granted = false;
    everythingAnswers();
    const user = userEvent.setup();
    await paint(<FlyScreen />);
    await waitFor(() => expect(screen.getByText(es.fly.permissionBody)).toBeTruthy());

    const field = screen.getByLabelText(es.fly.manualLabel);
    await user.type(field, '91, -3.81');
    await user.press(screen.getByRole('button', { name: new RegExp(es.fly.manualSubmit, 'i') }));
    expect(screen.getByText(es.fly.manualInvalid)).toBeTruthy();

    await user.clear(field);
    await user.type(field, '43.4623, -3.8100');
    await user.press(screen.getByRole('button', { name: new RegExp(es.fly.manualSubmit, 'i') }));

    // The coordinates come back in the mono register, with a POINT.
    await waitFor(() => expect(screen.getByText('43.46230, -3.81000')).toBeTruthy());
    expect(screen.getByText(/SANTANDER\/Seve Ballesteros-Santander/)).toBeTruthy();
  });
});

describe('«Volar aquí» with everything answering', () => {
  it('paints one card per zone, with the class as its chip and ENAIRE’s own words', async () => {
    everythingAnswers();
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText('LEXJ0')).toBeTruthy());
    // The two zones the point lookup answered.
    expect(screen.getByText('SANTANDER/Seve Ballesteros-Santander')).toBeTruthy();
    expect(screen.getByText('TMA SANTANDER')).toBeTruthy();
    // Their limits, written the way the studio writes them.
    expect(screen.getByText('0–900 m AGL')).toBeTruthy();
    expect(screen.getByText('305–4420 m AMSL')).toBeTruthy();
    // The class is the CHIP and the airspace type is a second, neutral one — the
    // `kind` of the point lookup is «Aeródromo», which is identity, not severity.
    expect(screen.getByText('Aeródromo')).toBeTruthy();
    expect(screen.getByText('TMA')).toBeTruthy();
    // What the zone demands, verbatim and with the HTML gone.
    expect(screen.getByText(/NO permitido el vuelo a drones excepto coordinación\./)).toBeTruthy();
    expect(screen.queryByText(/font color/)).toBeNull();
    // An AMSL floor is «compruébalo» and never «no te alcanza».
    expect(screen.getByText(es.fly.zoneCheckWhy)).toBeTruthy();
    // Every section says its source, and the airspace one says ENAIRE's date.
    expect(screen.getByText(new RegExp(es.fly.airspaceSourceBefore))).toBeTruthy();
    // The source line is the catalogue's, never the API's Spanish string printed as is.
    expect(screen.getByText(new RegExp(es.fly.airspaceSource.replace('.', '\\.')))).toBeTruthy();
    // The terrain figure the AMSL floor rests on is shown rather than hidden.
    expect(screen.getByText(new RegExp(es.fly.terrainBefore))).toBeTruthy();
  });

  it('leads the weather with the API’s own verdict and its own concerns', async () => {
    everythingAnswers({
      worst: 'STOP',
      concerns: [
        {
          factor: 'GUSTS',
          severity: 'STOP',
          message: 'Rachas de 14 m/s, por encima de los 12 m/s que aguanta un multirrotor típico.',
        },
      ],
    });
    await paint(<FlyScreen />);

    // The sentence is the studio's, verbatim from `weather.window.stop`.
    await waitFor(() => expect(screen.getByText(es.fly.weatherStop)).toBeTruthy());
    // And the concern is the engine's, printed as it arrives.
    expect(screen.getByText(/Rachas de 14 m\/s/)).toBeTruthy();
    // A `bad` notice announces itself.
    expect(screen.getAllByRole('alert').length).toBeGreaterThan(0);
    // The five figures of the current hour, from the API and not re-derived.
    expect(screen.getByText('1.1 m/s')).toBeTruthy();
    expect(screen.getByText('1.9 m/s')).toBeTruthy();
    expect(screen.getByText('33.6 km')).toBeTruthy();
    expect(screen.getByText('18.3 °C')).toBeTruthy();
    // Said once, under the figures.
    expect(screen.getByText(es.fly.weatherCeiling)).toBeTruthy();
  });

  it('says «nada cruza los umbrales genéricos» and never that the flight is safe', async () => {
    everythingAnswers();
    await paint(<FlyScreen />);
    await waitFor(() => expect(screen.getByText(es.fly.weatherClear)).toBeTruthy());
    // The whole screen must not carry a sentence of permission.
    expect(screen.queryByText(/puedes volar/i)).toBeNull();
    expect(screen.queryByText(/está permitido/i)).toBeNull();
  });

  it('prints the Kp as a figure with no traffic light', async () => {
    everythingAnswers();
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText('Kp 3')).toBeTruthy());
    // Below where NOAA's scale begins is a fact about the SCALE, not a verdict.
    expect(screen.getByText(new RegExp(es.fly.kp.quiet))).toBeTruthy();
    expect(screen.getByText(es.fly.kp.planetary)).toBeTruthy();
    expect(screen.getByText(es.fly.kp.ceiling)).toBeTruthy();
  });

  it('names the airfield, its distance and its published frequency', async () => {
    everythingAnswers();
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText('LEXJ')).toBeTruthy());
    expect(screen.getByText('4.0 km')).toBeTruthy();
    expect(screen.getByText(/118\.375 MHz/)).toBeTruthy();
    // An empty protected-area list is «no consta», never «not protected».
    expect(screen.getByText(es.fly.protectedNone)).toBeTruthy();
  });
});

describe('«Volar aquí» when a source cannot be asked', () => {
  it('with no line at all, raises the band and says nothing about the sky', async () => {
    // Not one entry, so every call REJECTS — which is what no signal looks like.
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText(es.fly.offlineBanner)).toBeTruthy());
    // «No lo sabemos» and never «cielo libre».
    expect(screen.getByText(es.fly.airspaceFailed)).toBeTruthy();
    expect(screen.getByText(es.fly.airspaceFailedBody)).toBeTruthy();
    expect(screen.queryByText(es.fly.zonesNone)).toBeNull();
  });

  it('with ENAIRE down and the rest alive, the band stays DOWN', async () => {
    everythingAnswers();
    delete mockAnswers['/v1/geo/airspace'];
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText(es.fly.airspaceFailed)).toBeTruthy());
    // One dead route is not «no tienes cobertura», and the four that answered are
    // still on the screen.
    expect(screen.queryByText(es.fly.offlineBanner)).toBeNull();
    expect(screen.getByText(es.fly.weatherClear)).toBeTruthy();
    expect(screen.getByText('LEXJ')).toBeTruthy();
  });

  it('reads `available: false` as «we do not know», not as an empty answer', async () => {
    everythingAnswers();
    mockAnswers['/v1/geo/airspace'] = ok({ ...AIRSPACE, available: false, zones: [] });
    mockAnswers['/v1/geo/protected-areas'] = ok({ ...PROTECTED, available: false });
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText(es.fly.airspaceFailed)).toBeTruthy());
    // The one answer that route must never give.
    expect(screen.queryByText(es.fly.zonesNone)).toBeNull();
    expect(screen.getByText(es.fly.protectedUnavailable)).toBeTruthy();
    expect(screen.queryByText(es.fly.protectedNone)).toBeNull();
  });

  it('with the permission held and no fix, says the phone could not place itself', async () => {
    mockLocation.throws = true;
    everythingAnswers();
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText(es.fly.locationFailed)).toBeTruthy());
    // `warn` and not `bad`: not having a fix does not stop anybody flying.
    expect(screen.queryByRole('alert')).toBeNull();
  });
});

/**
 * THE POINT SOMEBODY HANDED OVER (`?lat&lon`).
 *
 * Two screens link here and both used to print a note saying this screen could
 * not take a point. What is asserted is the part that makes the handoff safe
 * rather than merely present: that the screen SAYS which point it is answering
 * about, and that it does not quietly go and ask the phone instead.
 */
describe('«Volar aquí» opened with a point in the address', () => {
  it('answers about THAT coordinate and names it where the point is named', async () => {
    mockParams.lat = '43.4623';
    mockParams.lon = '-3.8100';
    everythingAnswers();
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText('43.46230, -3.81000')).toBeTruthy());
    // The section's own label, not a badge somewhere: a screen that answers
    // about somewhere else and looks the same is worse than one that cannot.
    expect(screen.getByText(new RegExp(es.fly.linkedLabel))).toBeTruthy();
    expect(screen.getByText(es.fly.linkedBody)).toBeTruthy();
    // And it never asked the phone where it is.
    expect(Location.requestForegroundPermissionsAsync).not.toHaveBeenCalled();
    // «Medido» is about a FIX, and there was none: printing an hour beside a
    // coordinate that arrived in an address would be saying it was measured.
    expect(screen.queryByText(es.fly.measuredAt)).toBeNull();
    expect(screen.queryByText(es.fly.update)).toBeNull();
  });

  it('says nothing about a permission nobody needs', async () => {
    mockParams.lat = '43.4623';
    mockParams.lon = '-3.8100';
    mockLocation.granted = false;
    everythingAnswers();
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText(es.fly.linkedBody)).toBeTruthy());
    expect(screen.queryByText(es.fly.permissionBody)).toBeNull();
    expect(screen.queryByText(es.fly.permissionAsk)).toBeNull();
  });

  it('goes back to this phone`s position when asked, and only then', async () => {
    mockParams.lat = '43.4623';
    mockParams.lon = '-3.8100';
    everythingAnswers();
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText(es.fly.linkedBody)).toBeTruthy());
    await userEvent.press(screen.getByText(es.fly.useMyPosition));

    // A section's label is rendered INSIDE its kicker, together with the
    // numeral, so what is in the tree is «// 02  Dónde estás» and not the label
    // on its own.
    await waitFor(() => expect(screen.getByText(new RegExp(es.fly.whereLabel))).toBeTruthy());
    expect(screen.queryByText(es.fly.linkedBody)).toBeNull();
    expect(Location.requestForegroundPermissionsAsync).toHaveBeenCalled();
  });

  it('falls back to the phone, silently, when the pair cannot be read', async () => {
    // `parsePoint` refuses an out-of-range figure rather than clamping it, and
    // there is nothing useful to say to somebody who did not type that address.
    mockParams.lat = '91';
    mockParams.lon = 'nope';
    everythingAnswers();
    await paint(<FlyScreen />);

    // A section's label is rendered INSIDE its kicker, together with the
    // numeral, so what is in the tree is «// 02  Dónde estás» and not the label
    // on its own.
    await waitFor(() => expect(screen.getByText(new RegExp(es.fly.whereLabel))).toBeTruthy());
    expect(screen.queryByText(es.fly.linkedBody)).toBeNull();
    expect(Location.requestForegroundPermissionsAsync).toHaveBeenCalled();
  });
});

describe('«Volar aquí» draws the point and the zones on a NATIVE map', () => {
  /**
   * The map is the native module, mocked at `__mocks__/@maplibre/` — so what is
   * asserted is what the screen HANDS the engine and never what the engine
   * paints. That second half needs a dev client rebuilt with the module in it,
   * which the simulator does not have until the orchestrator builds one.
   */
  it('centres on the point the rest of the screen is about', async () => {
    everythingAnswers();
    await paint(<FlyScreen />);
    const camera = await screen.findByTestId('fly-map-camera');
    // MapLibre asks for `[lon, lat]`; the screen prints `lat, lon`. The order is
    // the trap, so it is the assertion.
    expect(camera.props.initialViewState.center).toEqual([-3.81, 43.4623]);
  });

  it('draws the ZONES that carry a ring, coloured by their servAIS class', async () => {
    everythingAnswers();
    await paint(<FlyScreen />);
    const source = await screen.findByTestId('zones-source');
    // Two zones came back and only one has a polygon: the other is dropped
    // rather than drawn at (0, 0).
    expect(source.props.data.features).toHaveLength(1);
    expect(source.props.data.features[0].properties.name).toBe(
      'SANTANDER/Seve Ballesteros-Santander',
    );
    // `REQ_AUTHORIZATION` is `destructive`, the same table the chip beside it
    // reads — one answer about the same polygon, not two.
    expect(source.props.data.features[0].properties.color).toBe(PALETTES.light.destructive);
    expect(screen.getByTestId('zones-fill').props.paint['fill-opacity']).toBe(0.12);
  });

  it('opens on the base map and credits the IGN only once its imagery is asked for', async () => {
    everythingAnswers();
    const user = userEvent.setup();
    await paint(<FlyScreen />);
    await screen.findByTestId('fly-map');
    // The orthophoto is OFF by default here: this screen answers about airspace,
    // and the vector base map is where the zone outlines read.
    expect(screen.queryByTestId('fly-map-pnoa-source')).toBeNull();
    expect(screen.queryByText(PNOA_CREDIT)).toBeNull();

    await user.press(screen.getByRole('button', { name: new RegExp(es.map.orthophotoOn, 'i') }));
    await waitFor(() => expect(screen.getByTestId('fly-map-pnoa-source')).toBeTruthy());
    // A licence condition, printed under the map exactly while it is being seen.
    expect(screen.getByText(PNOA_CREDIT)).toBeTruthy();
  });

  it('says the map is unavailable instead of leaving a hole, and keeps every word', async () => {
    everythingAnswers();
    global.fetch = jest.fn(async () => {
      throw new Error('no network');
    }) as unknown as typeof fetch;
    await paint(<FlyScreen />);

    await waitFor(() => expect(screen.getByText(es.map.unavailable)).toBeTruthy());
    // The screen is not a map with some text around it: the cards, the limits
    // and ENAIRE's own sentence are the answer, and they are all still there.
    expect(screen.getByText(/SANTANDER\/Seve Ballesteros-Santander/)).toBeTruthy();
    expect(screen.getByText('0–900 m AGL')).toBeTruthy();
  });
});
