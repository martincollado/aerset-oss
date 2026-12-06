// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { es } from '@/i18n/es';
import { PALETTES } from '@/theme/tokens';
import { MapPicker } from './MapPicker';
import { MapView } from './MapView';
import { forgetBaseMap, OPENFREEMAP_CREDIT, OPENFREEMAP_STYLE, PNOA_CREDIT } from './style';
import { ZonesLayer, zonesCollection } from './ZonesLayer';

/**
 * THE MAP KIT, RENDERED — with the native module mocked.
 *
 * `@maplibre/maplibre-react-native` resolves to `__mocks__/@maplibre/` (a manual
 * mock of a node module, so jest picks it up on its own), which renders each of
 * its components as a `View` carrying its props. So what is asserted here is
 * exactly what the component HANDS the engine — the layers, their paint, the
 * source's data, the camera — and never what the engine draws with it.
 *
 * **The other half cannot be asserted from here and is said out loud instead**:
 * whether a GL surface actually paints, whether the orthophoto lands under the
 * labels, and whether a gesture feels right. Those need a dev client rebuilt with
 * the native module in it, which the simulator does not have until the
 * orchestrator builds one. `docs/MOBILE.md` carries the same sentence.
 */
const STYLE = {
  version: 8,
  sources: { openmaptiles: { type: 'vector', url: 'https://tiles.openfreemap.org/planet' } },
  layers: [
    { id: 'water', type: 'fill', paint: { 'fill-color': '#cfd8dc' } },
    { id: 'places', type: 'symbol', layout: { 'text-field': ['get', 'name:latin'] } },
  ],
};

const mockLocation = { granted: true, lat: 43.4623, lon: -3.81, throws: false };

jest.mock('expo-location', () => ({
  Accuracy: { Balanced: 3 },
  requestForegroundPermissionsAsync: jest.fn(async () => ({
    granted: mockLocation.granted,
    status: mockLocation.granted ? 'granted' : 'denied',
  })),
  getCurrentPositionAsync: jest.fn(async () => {
    if (mockLocation.throws) throw new Error('no fix');
    return { coords: { latitude: mockLocation.lat, longitude: mockLocation.lon, accuracy: 8 } };
  }),
}));

function serveTheStyle() {
  global.fetch = jest.fn(async (url: string) => {
    if (url === OPENFREEMAP_STYLE) return { ok: true, status: 200, json: async () => STYLE };
    return {
      ok: true,
      status: 200,
      json: async () => ({ attribution: 'OpenFreeMap &copy; OpenMapTiles' }),
    };
  }) as unknown as typeof fetch;
}

function refuseTheStyle() {
  global.fetch = jest.fn(async () => {
    throw new Error('no network');
  }) as unknown as typeof fetch;
}

const LABELS = {
  label: es.map.flyLabel,
  loadingLabel: es.map.loading,
  unavailableLabel: es.map.unavailable,
};

const SANTANDER = { lat: 43.4623, lon: -3.81 };

beforeEach(() => {
  forgetBaseMap();
  mockLocation.granted = true;
  mockLocation.throws = false;
  serveTheStyle();
});

afterEach(() => {
  forgetBaseMap();
  // @ts-expect-error the stub is the test's, not the runtime's
  global.fetch = undefined;
});

describe('MapView', () => {
  it('draws the frame and says so while the style downloads', async () => {
    // A download that never lands: the frame keeps its size so the screen does
    // not jump when the map arrives, and it says what it is waiting for.
    global.fetch = jest.fn(() => new Promise(() => {})) as unknown as typeof fetch;
    await render(<MapView center={SANTANDER} {...LABELS} />);
    expect(screen.getByTestId('map-placeholder')).toBeTruthy();
    expect(screen.getByText(es.map.loading)).toBeTruthy();
    expect(screen.queryByTestId('map')).toBeNull();
  });

  it('says what happened instead of leaving a blank square', async () => {
    refuseTheStyle();
    await render(<MapView center={SANTANDER} {...LABELS} />);
    // The map is a safety function — it is how somebody sees whether their point
    // falls in a UAS zone — so a failure is a sentence and never a hole.
    await waitFor(() => expect(screen.getByText(es.map.unavailable)).toBeTruthy());
  });

  it('opens the camera on the point, in the order MapLibre asks for', async () => {
    await render(<MapView center={SANTANDER} zoom={13} {...LABELS} />);
    const camera = await screen.findByTestId('map-camera');
    expect(camera.props.initialViewState).toEqual({ center: [-3.81, 43.4623], zoom: 13 });
  });

  it('turns north up and hides the compass and the scale bar by default', async () => {
    await render(<MapView center={SANTANDER} {...LABELS} />);
    const map = await screen.findByTestId('map');
    expect(map.props.touchRotate).toBe(false);
    expect(map.props.touchPitch).toBe(false);
    expect(map.props.compass).toBe(false);
    expect(map.props.scaleBar).toBe(false);
  });

  it('never leaves the attribution behind a tap', async () => {
    await render(<MapView center={SANTANDER} {...LABELS} />);
    const map = await screen.findByTestId('map');
    // MapLibre publishes its own behind a button; DESIGN.md: «una atribución
    // detrás de un clic no es una atribución visible».
    expect(map.props.attribution).toBe(false);
    expect(screen.getByTestId('map-credit-base').props.children).toBe('OpenFreeMap © OpenMapTiles');
  });

  it('credits the IGN exactly while its imagery is on screen', async () => {
    const { rerender } = await render(<MapView center={SANTANDER} {...LABELS} />);
    await screen.findByTestId('map');
    expect(screen.queryByTestId('map-credit-pnoa')).toBeNull();
    expect(screen.queryByTestId('map-pnoa-source')).toBeNull();

    await rerender(<MapView center={SANTANDER} orthophoto {...LABELS} />);
    await screen.findByTestId('map-pnoa-source');
    expect(screen.getByTestId('map-credit-pnoa').props.children).toBe(PNOA_CREDIT);
  });

  it('puts the orthophoto UNDER the first label layer, which is the hybrid', async () => {
    await render(<MapView center={SANTANDER} orthophoto {...LABELS} />);
    const layer = await screen.findByTestId('map-pnoa-layer');
    expect(layer.props.beforeId).toBe('places');
    expect(layer.props.type).toBe('raster');
  });

  it('hands a tap over as latitude and longitude, never as the raw pair', async () => {
    const taps: unknown[] = [];
    await render(<MapView center={SANTANDER} onPress={(point) => taps.push(point)} {...LABELS} />);
    const map = await screen.findByTestId('map');
    await fireEvent(map, 'press', { nativeEvent: { lngLat: [-3.9, 43.5] } });
    expect(taps).toEqual([{ lat: 43.5, lon: -3.9 }]);
  });

  it('falls back to the written credit when the download said nothing', async () => {
    global.fetch = jest.fn(async (url: string) => {
      if (url === OPENFREEMAP_STYLE) return { ok: true, status: 200, json: async () => STYLE };
      throw new Error('no tilejson');
    }) as unknown as typeof fetch;
    await render(<MapView center={SANTANDER} {...LABELS} />);
    await screen.findByTestId('map');
    expect(screen.getByTestId('map-credit-base').props.children).toBe(OPENFREEMAP_CREDIT);
  });
});

describe('ZonesLayer', () => {
  const zones = [
    {
      name: 'CTR SANTANDER',
      kind: 'REQ_AUTHORIZATION',
      rings: [
        [
          [-3.9, 43.4],
          [-3.7, 43.4],
          [-3.7, 43.6],
          [-3.9, 43.4],
        ],
      ],
    },
    {
      name: 'TMA SANTANDER',
      kind: 'RESTRICTED',
      rings: [
        [
          [-3.9, 43.4],
          [-3.7, 43.4],
          [-3.7, 43.6],
          [-3.9, 43.4],
        ],
      ],
    },
    {
      name: 'AVISO',
      kind: 'INFORMATION',
      rings: [
        [
          [-3.9, 43.4],
          [-3.7, 43.4],
          [-3.7, 43.6],
          [-3.9, 43.4],
        ],
      ],
    },
    {
      name: 'RARA',
      kind: 'SOMETHING_ELSE',
      rings: [
        [
          [-3.9, 43.4],
          [-3.7, 43.4],
          [-3.7, 43.6],
          [-3.9, 43.4],
        ],
      ],
    },
  ];

  it('colours each polygon by its servAIS CLASS, with the web s own mapping', () => {
    const light = PALETTES.light;
    const collection = zonesCollection(zones, light);
    expect(collection.features.map((feature) => feature.properties.color)).toEqual([
      light.destructive,
      light.warn,
      light.info,
      // A class servAIS does not publish today comes out grey: tinting it red or
      // amber would assert something we do not know.
      light.mutedForeground,
    ]);
  });

  it('drops a zone with no ring rather than drawing it on the null island', () => {
    const collection = zonesCollection(
      [{ name: 'SIN FORMA', kind: 'PROHIBITED', rings: [] }],
      PALETTES.light,
    );
    expect(collection.features).toEqual([]);
  });

  it('is ONE source with two layers, and the colour rides in the datum', async () => {
    await render(
      <MapView center={SANTANDER} {...LABELS}>
        <ZonesLayer zones={zones} />
      </MapView>,
    );
    const source = await screen.findByTestId('zones-source');
    expect(source.props.data.features).toHaveLength(4);

    const fill = screen.getByTestId('zones-fill');
    expect(fill.props.type).toBe('fill');
    expect(fill.props.paint).toEqual({ 'fill-color': ['get', 'color'], 'fill-opacity': 0.12 });

    const line = screen.getByTestId('zones-line');
    expect(line.props.type).toBe('line');
    expect(line.props.paint).toEqual({
      'line-color': ['get', 'color'],
      'line-opacity': 0.7,
      'line-width': 1.2,
    });
  });
});

describe('MapPicker', () => {
  async function pick(props: Partial<Parameters<typeof MapPicker>[0]> = {}) {
    const changes: { lat: number; lon: number }[] = [];
    const view = await render(
      <MapPicker
        value={null}
        takeoff={null}
        copy={es.map}
        onChange={(point) => changes.push(point)}
        {...props}
      />,
    );
    return { changes, view };
  }

  it('places the point with a tap', async () => {
    const { changes } = await pick();
    const map = await screen.findByTestId('picker-map');
    await fireEvent(map, 'press', { nativeEvent: { lngLat: [-3.81, 43.4623] } });
    expect(changes).toEqual([SANTANDER]);
  });

  it('does NOT move the point while the map is panned with the crosshair off', async () => {
    const { changes } = await pick({ value: SANTANDER });
    const map = await screen.findByTestId('picker-map');
    await fireEvent(map, 'regionDidChange', { nativeEvent: { center: [-4, 44] } });
    // A map that rewrote the point on every pan could not be looked around
    // before deciding.
    expect(changes).toEqual([]);
    expect(screen.queryByTestId('picker-crosshair')).toBeNull();
  });

  it('follows the centre once the crosshair is on', async () => {
    const { changes } = await pick({ value: SANTANDER });
    await screen.findByTestId('picker-map');
    await fireEvent.press(screen.getByText(es.map.adjustStart));
    expect(screen.getByTestId('picker-crosshair')).toBeTruthy();

    await fireEvent(screen.getByTestId('picker-map'), 'regionDidChange', {
      nativeEvent: { center: [-4, 44] },
    });
    expect(changes).toEqual([{ lat: 44, lon: -4 }]);
    expect(screen.getByText(es.map.adjustStop)).toBeTruthy();
  });

  it('reads the coordinates as a CODE: five decimals with a point', async () => {
    await pick({ value: { lat: 43.46231, lon: -3.80999 } });
    await screen.findByTestId('picker-map');
    expect(screen.getByTestId('picker-readout').props.children).toBe('43.46231, -3.80999');
  });

  it('says there is no point instead of drawing one at zero', async () => {
    await pick();
    await screen.findByTestId('picker-map');
    expect(screen.getByTestId('picker-readout').props.children).toBe(es.map.noPoint);
    expect(screen.queryByTestId('picker-pin')).toBeNull();
  });

  it('draws the take-off point in its OWN colour, and never edits it', async () => {
    await pick({ value: SANTANDER, takeoff: { lat: 43.46, lon: -3.8 } });
    const takeoff = await screen.findByTestId('picker-takeoff');
    expect(takeoff.props.lngLat).toEqual([-3.8, 43.46]);
    const pin = screen.getByTestId('picker-pin');
    expect(pin.props.lngLat).toEqual([-3.81, 43.4623]);
  });

  it('«Usar mi posición» places the phone s own fix', async () => {
    const { changes } = await pick();
    await screen.findByTestId('picker-map');
    await fireEvent.press(screen.getByText(es.map.useMyPosition));
    await waitFor(() => expect(changes).toEqual([SANTANDER]));
  });

  it('a refused permission is a closed door, not a failure', async () => {
    mockLocation.granted = false;
    const { changes } = await pick();
    await screen.findByTestId('picker-map');
    await fireEvent.press(screen.getByText(es.map.useMyPosition));
    await waitFor(() => expect(screen.getByText(es.map.permissionDenied)).toBeTruthy());
    expect(changes).toEqual([]);
  });

  it('a phone that cannot fix a position says so and leaves the tap open', async () => {
    mockLocation.throws = true;
    await pick();
    await screen.findByTestId('picker-map');
    await fireEvent.press(screen.getByText(es.map.useMyPosition));
    await waitFor(() => expect(screen.getByText(es.map.locationFailed)).toBeTruthy());
  });

  it('opens with the orthophoto on, because whoever marks a spot wants the GROUND', async () => {
    await pick({ value: SANTANDER });
    await screen.findByTestId('picker-map-pnoa-source');
    expect(screen.getByTestId('picker-map-credit-pnoa').props.children).toBe(PNOA_CREDIT);
  });
});
