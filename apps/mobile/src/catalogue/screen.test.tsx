// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, userEvent, waitFor } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import type { components } from '@/api/schema';
import { onlyAircraft, search } from '@/catalogue/model';
import CatalogueScreen from '../../app/(app)/studio/catalogo';

/**
 * CATÁLOGO, rendered — plus the two pure halves the screen leans on, because the
 * filter is the one behaviour on this screen that is arithmetic and not a reading.
 *
 * One seam (`@/api/client`), the safe-area guard's reason for the file's location,
 * and `expo-web-browser` faked so «Abrir la ficha oficial» can be measured against
 * the `source_url` the catalogue carries.
 */

type EquipmentModel = components['schemas']['EquipmentModelOut'];
type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockAnswers: Record<string, () => Promise<Answer>> = {};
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
const refused = () => () => Promise.resolve({ error: { detail: 'no' }, response: { status: 500 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };
const MODELS = '/v1/equipment-models';

/** Typed against the generated client and NOT cast, for the reason the crew suite writes down. */
function model(over: Partial<EquipmentModel> = {}): EquipmentModel {
  return {
    id: 'em-1',
    brand: 'DJI',
    model: 'Mini 3 Pro',
    category: 'DRONE_STAB',
    weight_g: 249,
    eas_class: 'C0',
    has_camera: true,
    source_url: null,
    reviewed_at: null,
    has_image: false,
    // The fields the contract gives a default to are REQUIRED in the generated
    // client (openapi-typescript treats a default as non-nullable), so a fixture
    // that leaves them out builds a row the screen's type refuses — tsc was red
    // on this file from 1.17.0 (2026-09-18) to 2026-09-21 and nobody ran it.
    has_model: false,
    model_version: null,
    model_author: null,
    model_licence: null,
    model_source_url: null,
    model_yaw_deg: 0,
    ...over,
  };
}

const OPEN_CATEGORY = {
  summary: 'El régimen que aplica a este aparato es A1.',
  subcategories: ['A1', 'A3'],
  city: 'Puede sobrevolarse a personas ajenas, evitando multitudes.',
  field: 'A 150 m de zonas residenciales, comerciales o industriales.',
  requirements: ['Registro de operador UAS', 'Formación A1/A3'],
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

beforeEach(() => {
  for (const key of Object.keys(mockAnswers)) delete mockAnswers[key];
  mockAnswers['/v1/tenant'] = ok(STUDIO);
  mockOpenBrowser.mockClear();
});

describe('what the catalogue narrows to', () => {
  it('keeps only the two categories the open-category profile exists for', () => {
    const rows = [
      model({ id: 'a', category: 'DRONE_STAB' }),
      model({ id: 'b', category: 'DRONE_FPV' }),
      model({ id: 'c', category: 'CAMERA' }),
      model({ id: 'd', category: 'BATTERY' }),
      model({ id: 'e', category: 'ACCESSORY' }),
    ];
    expect(onlyAircraft(rows).map((one) => one.id)).toEqual(['a', 'b']);
  });

  it('folds BOTH sides of the search, so `dji` finds `DJI` and `mavic` finds `Mavic`', () => {
    const rows = [
      model({ id: 'a', brand: 'DJI', model: 'Mavic 3 Pro' }),
      model({ id: 'b', brand: 'Autel', model: 'EVO II' }),
    ];
    expect(search(rows, 'dji').map((one) => one.id)).toEqual(['a']);
    expect(search(rows, 'mavic').map((one) => one.id)).toEqual(['a']);
    expect(search(rows, 'AUTEL').map((one) => one.id)).toEqual(['b']);
    // An empty query is not a filter.
    expect(search(rows, '   ')).toHaveLength(2);
  });
});

describe('the list', () => {
  it('paints one card per aircraft and leaves the rest of the catalogue out', async () => {
    mockAnswers[MODELS] = ok([
      model({ id: 'em-1', brand: 'DJI', model: 'Mini 3 Pro' }),
      model({ id: 'em-2', brand: 'Autel', model: 'EVO II', category: 'DRONE_FPV' }),
      model({ id: 'em-3', brand: 'DJI', model: 'Osmo Pocket 3', category: 'CAMERA' }),
    ]);
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('Catálogo')).toBeTruthy());
    expect(screen.getByText('Mini 3 Pro')).toBeTruthy();
    expect(screen.getByText('EVO II')).toBeTruthy();
    // A camera has no `open_category`, so it would come out as a name and a weight.
    expect(screen.queryByText('Osmo Pocket 3')).toBeNull();
    // The two facts that decide the regime, on the CLOSED card.
    expect(screen.getAllByText('249 g · C0')).toHaveLength(2);
    expect(screen.getAllByText('2 aeronaves').length).toBeGreaterThan(0);
  });

  it('writes the singular for one aircraft', async () => {
    mockAnswers[MODELS] = ok([model()]);
    await paint(<CatalogueScreen />);
    // `getAllByText` and not `getByText`: with no numeral, `Kicker` renders the label
    // as the SECOND child of its `<Text>`, and the matcher sees both the node and its
    // run. What is asserted is the singular, not how many nodes carry it.
    await waitFor(() => expect(screen.getAllByText('1 aeronave').length).toBeGreaterThan(0));
    expect(screen.queryByText('1 aeronaves')).toBeNull();
  });
});

describe('the search field', () => {
  it('filters the list as you type, with no second read', async () => {
    mockAnswers[MODELS] = ok([
      model({ id: 'em-1', brand: 'DJI', model: 'Mini 3 Pro' }),
      model({ id: 'em-2', brand: 'Autel', model: 'EVO II' }),
    ]);
    const user = userEvent.setup();
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('EVO II')).toBeTruthy());
    await user.type(screen.getByPlaceholderText('Buscar por marca o modelo'), 'mini');

    expect(screen.getByText('Mini 3 Pro')).toBeTruthy();
    expect(screen.queryByText('EVO II')).toBeNull();
    // The count follows what is on the SCREEN and not what was read.
    expect(screen.getAllByText('1 aeronave').length).toBeGreaterThan(0);
  });

  it('names what was typed when nothing matches, and offers the way out', async () => {
    mockAnswers[MODELS] = ok([model()]);
    const user = userEvent.setup();
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('Mini 3 Pro')).toBeTruthy());
    await user.type(screen.getByPlaceholderText('Buscar por marca o modelo'), 'parrot');

    expect(screen.getByText('Ninguna aeronave coincide con «parrot».')).toBeTruthy();
    const [clear] = screen.getAllByText('Quitar filtro');
    if (!clear) throw new Error('the empty state offers no way out of the filter');
    await user.press(clear);
    expect(screen.getByText('Mini 3 Pro')).toBeTruthy();
  });

  it('does not offer to clear a filter nobody set', async () => {
    mockAnswers[MODELS] = ok([model()]);
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('Mini 3 Pro')).toBeTruthy());
    expect(screen.queryByText('Quitar filtro')).toBeNull();
  });
});

describe('the ficha that folds open', () => {
  it('paints the specs the web shows, in the web´s order and units', async () => {
    mockAnswers[MODELS] = ok([
      model({
        year_released: 2022,
        weight_g: 249,
        eas_class: 'C0',
        flight_time_min: 34,
        max_speed_ms: 16,
        max_wind_ms: 10.7,
        temp_min_c: -10,
        temp_max_c: 40,
        ip_rating: 'IP54',
      }),
    ]);
    const user = userEvent.setup();
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('Ver la ficha')).toBeTruthy());
    expect(screen.queryByText('249 g')).toBeNull();

    await user.press(screen.getByText('Ver la ficha'));

    expect(screen.getByText('2022')).toBeTruthy();
    expect(screen.getByText('249 g')).toBeTruthy();
    // The class marking with the note that says what it bounds.
    expect(screen.getByText('C0 · menos de 250 g')).toBeTruthy();
    expect(screen.getByText('34 min')).toBeTruthy();
    expect(screen.getByText('16 m/s')).toBeTruthy();
    // One decimal and the reader's separator: a wind limit is a quantity, not a code.
    expect(screen.getByText('10,7 m/s')).toBeTruthy();
    expect(screen.getByText('-10 a 40 °C')).toBeTruthy();
    expect(screen.getByText('IP54')).toBeTruthy();
    expect(screen.getByText('Cerrar la ficha')).toBeTruthy();
  });

  it('leaves a spec the maker does not publish OUT instead of drawing a dash', async () => {
    mockAnswers[MODELS] = ok([model()]);
    const user = userEvent.setup();
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('Ver la ficha')).toBeTruthy());
    await user.press(screen.getByText('Ver la ficha'));

    expect(screen.getByText('249 g')).toBeTruthy();
    // The catalogue carries its own source and its review date for exactly this.
    expect(screen.queryByText('Año')).toBeNull();
    expect(screen.queryByText('Autonomía máx')).toBeNull();
    expect(screen.queryByText('—')).toBeNull();
  });

  it('says an aircraft carries NO class label, because that is a regime', async () => {
    mockAnswers[MODELS] = ok([model({ eas_class: null })]);
    const user = userEvent.setup();
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('Ver la ficha')).toBeTruthy());
    // On the closed card too, because it is a REGIME and not a missing figure.
    expect(screen.getByText('249 g · sin marcado')).toBeTruthy();
    await user.press(screen.getByText('Ver la ficha'));
    // The one row drawn even when absent: it decides which subcategory it flies in.
    expect(screen.getAllByText('sin marcado').length).toBeGreaterThan(0);
  });

  it('prints the engine´s own block with the GAP above it, never below', async () => {
    mockAnswers[MODELS] = ok([model({ open_category: OPEN_CATEGORY })]);
    const user = userEvent.setup();
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('Ver la ficha')).toBeTruthy());
    await user.press(screen.getByText('Ver la ficha'));

    // Composed by the permit engine and painted as it arrives.
    expect(screen.getByText('El régimen que aplica a este aparato es A1.')).toBeTruthy();
    expect(screen.getByText(/evitando multitudes/)).toBeTruthy();
    expect(screen.getByText(/A 150 m de zonas residenciales/)).toBeTruthy();
    expect(screen.getByText('· Registro de operador UAS')).toBeTruthy();
    expect(screen.getByText('· Formación A1/A3')).toBeTruthy();
    // Without this line the summary reads as a verdict about a concrete flight.
    expect(screen.getByText(/No mira las zonas UAS del punto/)).toBeTruthy();
    expect(screen.getByText('Vuelo en ciudad')).toBeTruthy();
    expect(screen.getByText('Vuelo en campo')).toBeTruthy();
  });

  it('carries the disclaimer and opens the maker´s OWN sheet', async () => {
    mockAnswers[MODELS] = ok([
      model({
        source_url: 'https://www.dji.com/global/mini-3-pro/specs',
        reviewed_at: '2026-08-12',
      }),
    ]);
    const user = userEvent.setup();
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('Ver la ficha')).toBeTruthy());
    await user.press(screen.getByText('Ver la ficha'));

    expect(
      screen.getByText(
        'Datos del fabricante, para verificar antes de volar. No es asesoramiento legal.',
      ),
    ).toBeTruthy();
    expect(screen.getByText('revisado 2026-08-12')).toBeTruthy();

    await user.press(screen.getByText('Abrir la ficha oficial'));
    expect(mockOpenBrowser).toHaveBeenCalledWith('https://www.dji.com/global/mini-3-pro/specs');
  });

  it('says a model has no photograph yet rather than drawing a broken frame', async () => {
    mockAnswers[MODELS] = ok([model({ has_image: false })]);
    const user = userEvent.setup();
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('Ver la ficha')).toBeTruthy());
    await user.press(screen.getByText('Ver la ficha'));
    expect(screen.getByText('sin foto todavía')).toBeTruthy();
  });
});

describe('when it cannot be read', () => {
  it('turns a refusal into a notice with the way back', async () => {
    mockAnswers[MODELS] = refused();
    await paint(<CatalogueScreen />);

    await waitFor(() => expect(screen.getByText('No se ha podido leer el catálogo.')).toBeTruthy());
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('with no line at all and nothing read yet, says so instead of failing', async () => {
    await paint(<CatalogueScreen />);
    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
  });

  it('says the catalogue is empty and who maintains it, with no way out', async () => {
    mockAnswers[MODELS] = ok([]);
    await paint(<CatalogueScreen />);

    await waitFor(() =>
      expect(screen.getByText('Todavía no hay aeronaves en el catálogo')).toBeTruthy(),
    );
    expect(screen.getByText(/lo mantenemos nosotros con las fichas del fabricante/)).toBeTruthy();
    // Reference data: nothing on this phone can add a model.
    expect(screen.queryByPlaceholderText('Buscar por marca o modelo')).toBeNull();
  });
});
