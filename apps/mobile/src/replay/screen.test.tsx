// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import * as WebBrowser from 'expo-web-browser';
import { useWindowDimensions } from 'react-native';
import { rememberFlights } from '@/flights/cache';
import { es } from '@/i18n/es';
import { SHARE_TOKENS_KEY } from '@/share/store';
import { REGULAR_MIN_WIDTH } from '@/ui/layout';
import ReplayScreen from '../../app/(app)/flights/[id]/replay';

/**
 * THE REPLAY, DRIVEN AT BOTH WIDTHS.
 *
 * Two things are pinned and neither is the replay itself: the map, the scrubber
 * and the charts are `apps/web`'s and are tested there.
 *
 * 1. **The LINK**, and above all WHEN it is minted. On a regular window on
 *    mount, because the `WebView` has nothing to load until it exists; on a
 *    compact one not until «Ver la reproducción completa» is pressed, because a
 *    summary needs no link and a screen must not hand out a live, revocable
 *    capability for being opened. Revoking the one being looked THROUGH closes
 *    the window on a regular half and leaves the summary standing on a compact
 *    one, which is looking through nothing.
 * 2. **The SWITCH** the owner asked for in wave 69m: on a phone a native summary
 *    and no `WebView` at all; on an iPad the page, exactly as before.
 *
 * The window is mocked at REGULAR by default so the tests that predate the
 * switch keep asserting what they always asserted, unedited; the compact half
 * asks for a phone explicitly.
 */

const FLIGHT = '03394021-5995-41a5-a752-140b0057a9d7';

const mockBack = jest.fn();
const mockCalls: { method: string; path: string; init?: unknown }[] = [];
const mockStore: Record<string, string> = {};
/** Every `source.uri` the mocked `WebView` was handed, in order. */
const mockLoaded: string[] = [];

let mockShares: unknown[] = [];
let mockCreated: unknown = null;
let mockCreateFails: unknown = null;
/** What `GET /v1/flights/{id}/telemetry` answers, and with what status. */
let mockTelemetry: { data?: unknown; status: number } = { status: 404 };
let mockContext: unknown = null;

const SHARES = '/v1/flights/{flight_id}/shares';
const TELEMETRY = '/v1/flights/{flight_id}/telemetry';
const CONTEXT = '/v1/flights/{flight_id}/context';

const mockClient = {
  GET: async (path: string, init?: unknown) => {
    mockCalls.push({ method: 'GET', path, init });
    if (path === TELEMETRY) {
      return mockTelemetry.status === 200
        ? { data: mockTelemetry.data, response: { status: 200 } }
        : { error: { detail: 'no telemetry' }, response: { status: mockTelemetry.status } };
    }
    if (path === CONTEXT) {
      return mockContext === null
        ? { error: { detail: 'not computed' }, response: { status: 404 } }
        : { data: mockContext, response: { status: 200 } };
    }
    return { data: mockShares, response: { status: 200 } };
  },
  POST: async (path: string, init?: unknown) => {
    mockCalls.push({ method: 'POST', path, init });
    if (mockCreateFails) return { error: mockCreateFails, response: { status: 422 } };
    return { data: mockCreated, response: { status: 201 } };
  },
  DELETE: async (path: string, init?: unknown) => {
    mockCalls.push({ method: 'DELETE', path, init });
    return { data: undefined, response: { status: 204 } };
  },
};

const mockSession: Record<string, unknown> = {
  copy: es,
  locale: 'es',
  baseUrl: 'http://192.0.2.182:8010',
  client: mockClient,
  queueStorage: {
    read: async (key: string) => mockStore[key] ?? null,
    write: async (key: string, value: string) => {
      mockStore[key] = value;
    },
  },
  state: {
    status: 'linked',
    token: 'aex_x',
    tokenId: 'tok-1',
    studio: 'Agencia AGL',
    role: 'owner',
  },
};

jest.mock('expo-router', () => ({
  // no navigator here: the header draws no way back (src/nav/back.ts)
  useSegments: () => [],
  useRouter: () => ({ back: (...args: unknown[]) => mockBack(...args), push: jest.fn() }),
  useLocalSearchParams: () => ({ id: FLIGHT }),
  Redirect: () => null,
}));
jest.mock('@/session/SessionProvider', () => ({
  useSession: () => mockSession,
  useOptionalSession: () => null,
}));
jest.mock('expo-web-browser', () => ({ openBrowserAsync: jest.fn(async () => undefined) }));
// `react-native-webview` is native: under jest-expo there is nothing to render.
// The double keeps the ONE fact this screen decides — which address it opens.
jest.mock('react-native-webview', () => {
  const { View } = require('react-native');
  return {
    WebView: ({ source, testID }: { source: { uri: string }; testID?: string }) => {
      mockLoaded.push(source.uri);
      return <View testID={testID} />;
    },
  };
});
/**
 * The hook is mocked at its OWN module and read through `react-native`'s barrel,
 * which is not a contradiction: that barrel exposes it through a lazy getter
 * that `require`s the same path on every access.
 */
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: jest.fn(),
}));

const dimensions = useWindowDimensions as unknown as jest.Mock;

/** An iPad in portrait: the narrowest window this app calls regular. */
function regular() {
  dimensions.mockReturnValue({
    width: REGULAR_MIN_WIDTH,
    height: 1024,
    scale: 2,
    fontScale: 1,
  });
}

/** An iPhone 17 Pro in portrait, which is what the owner was holding. */
function compact() {
  dimensions.mockReturnValue({ width: 402, height: 874, scale: 3, fontScale: 1 });
}

function share(over: Record<string, unknown> = {}) {
  return {
    id: 'share-1',
    flight_id: FLIGHT,
    created_at: '2026-09-08T10:00:00+00:00',
    expires_at: '2126-09-15T10:00:00+00:00',
    includes_pilot: false,
    includes_photos: false,
    revoked_at: null,
    token: null,
    url: null,
    ...over,
  };
}

/** `replay.v1` as `routes/replay.py` composes it, cut to what the summary reads. */
function replayPayload(over: Record<string, unknown> = {}) {
  return {
    contract: 'replay.v1',
    t_ms: [0, 1000, 2000],
    lat: [0, 43.4623, 43.4628],
    lon: [0, -3.81, -3.8103],
    series: { battery: [96, 80, 38] },
    events: [
      { t_ms: 41000, kind: 'app_warn', severity: 'warning', code: 'GPSAtti', message: 'Modo ATTI' },
    ],
    flight: {
      duration_min: 18,
      max_altitude_m: 118,
      max_distance_m: 412,
      travelled_m: 2140,
      max_speed_kmh: 44,
      photo_count: 21,
      video_seconds: 300,
      aircraft_name: 'Mini 3 Pro',
    },
    ...over,
  };
}

describe('la reproducción', () => {
  const declared = process.env.EXPO_PUBLIC_STUDIO_URL;

  beforeEach(() => {
    mockCalls.length = 0;
    mockLoaded.length = 0;
    for (const key of Object.keys(mockStore)) delete mockStore[key];
    mockBack.mockReset();
    (WebBrowser.openBrowserAsync as jest.Mock).mockClear();
    mockShares = [];
    mockCreated = share({
      id: 'share-new',
      token: 'tok-new',
      url: 'http://localhost:3000/p/vuelo/tok-new',
    });
    mockCreateFails = null;
    mockTelemetry = { status: 404 };
    mockContext = null;
    rememberFlights([]);
    regular();
    process.env.EXPO_PUBLIC_STUDIO_URL = 'http://192.0.2.182:4330';
  });

  afterAll(() => {
    if (declared === undefined) delete process.env.EXPO_PUBLIC_STUDIO_URL;
    else process.env.EXPO_PUBLIC_STUDIO_URL = declared;
  });

  it('opens the PUBLIC page of the token, against the web this build was told about', async () => {
    await render(<ReplayScreen />);
    await waitFor(() => expect(screen.getByTestId('replay-webview')).toBeTruthy());
    // NOT the API's `http://localhost:3000/…`: inside a simulator `localhost` is
    // the simulator. See `src/replay/url.ts`.
    expect(mockLoaded).toEqual(['http://192.0.2.182:4330/p/vuelo/tok-new']);
  });

  it('says out loud that looking at this minted a share link, and how to stop it', async () => {
    await render(<ReplayScreen />);
    await waitFor(() => expect(screen.getByText(es.replay.noticeTitle)).toBeTruthy());
    expect(screen.getByText(es.replay.noticeBody)).toBeTruthy();
    expect(screen.getByText(es.replay.revoke)).toBeTruthy();
  });

  it('re-offers the live link this phone minted instead of making a second one', async () => {
    mockShares = [share({ id: 'share-live' })];
    mockStore[SHARE_TOKENS_KEY] = JSON.stringify([
      { shareId: 'share-live', flightId: FLIGHT, token: 'tok-live', at: '2026-09-08T10:00:00Z' },
    ]);
    await render(<ReplayScreen />);
    await waitFor(() => expect(screen.getByTestId('replay-webview')).toBeTruthy());
    expect(mockLoaded).toEqual(['http://192.0.2.182:4330/p/vuelo/tok-live']);
    expect(mockCalls.filter((call) => call.method === 'POST')).toHaveLength(0);
  });

  it('revoking the link it is looking THROUGH closes the window', async () => {
    await render(<ReplayScreen />);
    await waitFor(() => expect(screen.getByTestId('replay-webview')).toBeTruthy());
    fireEvent.press(screen.getByText(es.replay.revoke));
    await waitFor(() => expect(screen.getByText(es.replay.revokedTitle)).toBeTruthy());
    expect(screen.queryByTestId('replay-webview')).toBeNull();
    expect(mockCalls.find((call) => call.method === 'DELETE')).toMatchObject({
      path: '/v1/flights/{flight_id}/share/{share_id}',
      init: { params: { path: { flight_id: FLIGHT, share_id: 'share-new' } } },
    });
    // The plaintext goes with the row it named.
    expect(JSON.parse(mockStore[SHARE_TOKENS_KEY] ?? '[]')).toEqual([]);
  });

  it('shows the API own refusal and offers to try again', async () => {
    mockCreateFails = { detail: 'Ya tienes cinco enlaces vivos de este vuelo.' };
    await render(<ReplayScreen />);
    await waitFor(() =>
      expect(screen.getByText('Ya tienes cinco enlaces vivos de este vuelo.')).toBeTruthy(),
    );
    expect(screen.getByText(es.replay.retry)).toBeTruthy();
    expect(screen.queryByTestId('replay-webview')).toBeNull();
  });

  it('a build that does not know where the web is says so, and offers NO retry', async () => {
    delete process.env.EXPO_PUBLIC_STUDIO_URL;
    mockCreated = share({ id: 'share-new', token: 'tok-new', url: null });
    await render(<ReplayScreen />);
    await waitFor(() => expect(screen.getByText(es.replay.noBase)).toBeTruthy());
    expect(screen.queryByText(es.replay.retry)).toBeNull();
  });

  it('lists the live links and says which ones it cannot re-open', async () => {
    mockShares = [share({ id: 'share-web' })];
    mockCreated = share({ id: 'share-new', token: 'tok-new' });
    await render(<ReplayScreen />);
    await waitFor(() => expect(screen.getByTestId('replay-webview')).toBeTruthy());
    fireEvent.press(screen.getByText(`${es.share.listHeading} · 1`));
    await waitFor(() => expect(screen.getByText(/Hecho desde otro sitio/)).toBeTruthy());
  });

  /**
   * THE OWNER'S VERDICT, driven: «en el móvil un resumen, y si quieres ver más,
   * ábrelo en el iPad o en la web».
   */
  describe('en un teléfono', () => {
    beforeEach(() => {
      compact();
      mockTelemetry = { status: 200, data: replayPayload() };
    });

    /**
     * What `GET …/shares` answers ONCE the `POST` of a tap has landed.
     *
     * The mocked list is a snapshot and does not remember what the `POST`
     * created, and on this half that is the difference between a band and no
     * band: the screen draws it from the LIST, which is the only thing that also
     * knows about a link minted in the studio. Called just before the press, so
     * the row is not there while the test is checking that nothing was minted.
     */
    function listedAfterTap() {
      mockShares = [share({ id: 'share-new' })];
    }

    it('draws the SUMMARY and mounts no WebView at all', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      expect(screen.queryByTestId('replay-webview')).toBeNull();
      expect(mockLoaded).toEqual([]);
    });

    it('reads WHICH links this flight has, because that is what decides the band', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      // A read and not a mint: `GET` says whether a link exists, `POST` makes one.
      expect(
        mockCalls.filter((call) => call.path === SHARES && call.method === 'GET').length,
      ).toBeGreaterThan(0);
      expect(mockCalls.filter((call) => call.method === 'POST')).toHaveLength(0);
    });

    it('prints the figures the black box measured, in the reader own language', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      expect(screen.getByText('18 min')).toBeTruthy();
      expect(screen.getByText('118 m')).toBeTruthy();
      expect(screen.getByText('412 m')).toBeTruthy();
      // The five that are only here: `FlightOut` publishes none of them.
      // `2140` and not `2.140`: Spanish CLDR sets `minimumGroupingDigits` to 2,
      // so a four-digit figure carries no thousands separator. That is what
      // `formatMetres` produces and it is why the figure is not written by hand.
      expect(screen.getByText('2140 m')).toBeTruthy();
      expect(screen.getByText('44 km/h')).toBeTruthy();
      expect(screen.getByText('96 % → 38 %')).toBeTruthy();
      // The photos and the video are what the record MARKED (2026-10-01), and
      // this payload marks none while its header says 21 and 300 s: the rows
      // print the marks and the sentence under the track says what disagreed.
      expect(
        screen.getByText(
          'El resumen del registro dice 21 fotos; aquí se cuentan las 0 que el registro marca una a una.',
        ),
      ).toBeTruthy();
      expect(
        screen.getByText(
          'El resumen del registro suma 5 min de vídeo; aquí se cuentan los tramos marcados con inicio y fin (0 s).',
        ),
      ).toBeTruthy();
    });

    it('draws the track as a still picture and lists what happened', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-track-map')).toBeTruthy());
      expect(screen.getByText('Modo ATTI')).toBeTruthy();
      // The three words the API uses, and the minute since take-off.
      expect(screen.getByText(es.replay.severity.warning)).toBeTruthy();
      expect(screen.getByText('0:41')).toBeTruthy();
    });

    it('mints NOTHING by being opened, and says nothing about a link either', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      // The whole point: a summary is read from the API and needs no link, so
      // arriving must not leave a live, revocable one behind.
      expect(mockCalls.filter((call) => call.method === 'POST')).toHaveLength(0);
      expect(screen.queryByText(es.replay.noticeTitle)).toBeNull();
      expect(screen.queryByText(es.share.listHeading)).toBeNull();
    });

    it('the TAP mints it and opens the SHARE URL in the system browser, not in a WebView', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      // And it says which device the page was designed for.
      expect(screen.getByText(es.replay.openFullBody)).toBeTruthy();

      fireEvent.press(screen.getByText(es.replay.openFull));

      await waitFor(() =>
        expect(WebBrowser.openBrowserAsync).toHaveBeenCalledWith(
          'http://192.0.2.182:4330/p/vuelo/tok-new',
        ),
      );
      expect(mockCalls.filter((call) => call.method === 'POST')).toHaveLength(1);
      expect(screen.queryByTestId('replay-webview')).toBeNull();
    });

    it('and only THEN does the band appear, with its «Revocar»', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      listedAfterTap();
      fireEvent.press(screen.getByText(es.replay.openFull));
      await waitFor(() => expect(screen.getByText(es.replay.noticeTitle)).toBeTruthy());
      expect(screen.getByText(es.replay.noticeBody)).toBeTruthy();
      expect(screen.getByText(es.replay.revoke)).toBeTruthy();
      expect(screen.getByText(`${es.share.listHeading} · 1`)).toBeTruthy();
    });

    it('a link made from the STUDIO puts the band up without any tap, and no button that lies', async () => {
      // Live, revocable, and this phone never held its plaintext — so the band
      // is true and its «Revocar» would name nothing. The row underneath is
      // where that link is revoked, and it says where it was made.
      mockShares = [share({ id: 'share-web' })];
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByText(es.replay.noticeTitle)).toBeTruthy());
      expect(mockCalls.filter((call) => call.method === 'POST')).toHaveLength(0);
      expect(screen.queryByText(es.replay.revoke)).toBeNull();
      fireEvent.press(screen.getByText(`${es.share.listHeading} · 1`));
      await waitFor(() => expect(screen.getByText(/Hecho desde otro sitio/)).toBeTruthy());
    });

    it('revoking the link leaves the SUMMARY standing: it was never looking through it', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      listedAfterTap();
      fireEvent.press(screen.getByText(es.replay.openFull));
      await waitFor(() => expect(screen.getByText(es.replay.revoke)).toBeTruthy());

      mockShares = [];
      fireEvent.press(screen.getByText(es.replay.revoke));

      await waitFor(() => expect(screen.queryByText(es.replay.noticeTitle)).toBeNull());
      // The window that closes on an iPad is a `WebView`; here there is none.
      expect(screen.queryByText(es.replay.revokedTitle)).toBeNull();
      expect(screen.getByTestId('replay-summary')).toBeTruthy();
      expect(screen.getByText(es.replay.openFull)).toBeTruthy();
    });

    it('prints the weather and the zones of that day when the context answers', async () => {
      mockContext = {
        flight_id: FLIGHT,
        computed_at: '2026-06-11T13:00:00Z',
        version: 'context.v1',
        calculation: 1,
        sections: {
          weather: { available: true, wind_ms: 4, gusts_ms: 9, temperature_c: 21 },
          zones: {
            available: true,
            reason: 'Zonas publicadas hoy, no las vigentes a la hora del vuelo.',
            zones: [{ identifier: 'ES-TMA-SDR', name: 'TMA Santander', kind: 'INFORMATION' }],
          },
        },
      };
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByText('4 m/s')).toBeTruthy());
      expect(screen.getByText('9 m/s')).toBeTruthy();
      expect(screen.getByText('21 °C')).toBeTruthy();
      expect(screen.getByText('ES-TMA-SDR · TMA Santander')).toBeTruthy();
      // Printed on a READY section too: `zones` always carries one.
      expect(
        screen.getByText('Zonas publicadas hoy, no las vigentes a la hora del vuelo.'),
      ).toBeTruthy();
    });

    it('says «no se ha podido consultar» rather than «ninguna» when a section broke', async () => {
      mockContext = {
        flight_id: FLIGHT,
        computed_at: '2026-06-11T13:00:00Z',
        version: 'context.v1',
        calculation: 1,
        sections: {
          weather: { available: false, reason: 'El archivo meteorológico no respondió.' },
          zones: { available: false, reason: 'ENAIRE no respondió.' },
        },
      };
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByText('ENAIRE no respondió.')).toBeTruthy());
      expect(screen.getByText('El archivo meteorológico no respondió.')).toBeTruthy();
      expect(screen.queryByText(es.replay.contextZonesNone)).toBeNull();
    });

    it('draws no context block at all when nobody has computed it', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      expect(screen.queryByText(es.replay.blockContext)).toBeNull();
      // And the exit is still there: the context is what the platform ADDS.
      expect(screen.getByText(es.replay.openFull)).toBeTruthy();
    });

    it('numbers the way out CONTINUOUSLY, whether or not the context is drawn', async () => {
      // Caught on the simulator on 2026-09-10: the screen printed `// 04` and
      // then `// 06`, because `05` is the context and there was none. An index
      // that skips is not an index (#204), so the numeral is asked for.
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      expect(screen.getByText(`// 05  ${es.replay.blockFull}`)).toBeTruthy();
      expect(screen.queryByText(`// 06  ${es.replay.blockFull}`)).toBeNull();
    });

    it('the link takes the LAST numeral, so pressing the way out never renumbers it', async () => {
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-summary')).toBeTruthy());
      expect(screen.queryByText(`// 06  ${es.replay.blockLink}`)).toBeNull();

      listedAfterTap();
      fireEvent.press(screen.getByText(es.replay.openFull));

      await waitFor(() => expect(screen.getByText(`// 06  ${es.replay.blockLink}`)).toBeTruthy());
      // The one that must NOT have moved under the finger that pressed it.
      expect(screen.getByText(`// 05  ${es.replay.blockFull}`)).toBeTruthy();
    });

    it('and it steps to 06 once the context of that day has a block of its own', async () => {
      mockContext = {
        flight_id: FLIGHT,
        computed_at: '2026-06-11T13:00:00Z',
        version: 'context.v1',
        calculation: 1,
        sections: {
          weather: { available: true, wind_ms: 4 },
          zones: { available: true, zones: [] },
        },
      };
      await render(<ReplayScreen />);
      await waitFor(() =>
        expect(screen.getByText(`// 05  ${es.replay.blockContext}`)).toBeTruthy(),
      );
      expect(screen.getByText(`// 06  ${es.replay.blockFull}`)).toBeTruthy();

      listedAfterTap();
      fireEvent.press(screen.getByText(es.replay.openFull));
      await waitFor(() => expect(screen.getByText(`// 07  ${es.replay.blockLink}`)).toBeTruthy());
    });

    it('a flight with no black box says so, and does not offer a retry', async () => {
      mockTelemetry = { status: 404 };
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByText(es.flights.noTelemetry)).toBeTruthy());
      expect(screen.queryByText(es.replay.retry)).toBeNull();
      expect(screen.queryByTestId('replay-webview')).toBeNull();
    });

    it('a read that FAILED is a different sentence, and it offers to try again', async () => {
      mockTelemetry = { status: 503 };
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByText(es.replay.summaryFailed)).toBeTruthy());
      expect(screen.getByText(es.replay.retry)).toBeTruthy();
    });

    it('does not read the black box on an iPad: the page asks for it itself', async () => {
      regular();
      await render(<ReplayScreen />);
      await waitFor(() => expect(screen.getByTestId('replay-webview')).toBeTruthy());
      expect(mockCalls.filter((call) => call.path === TELEMETRY)).toHaveLength(0);
      expect(mockCalls.filter((call) => call.path === CONTEXT)).toHaveLength(0);
      expect(mockCalls.filter((call) => call.path === SHARES).length).toBeGreaterThan(0);
    });
  });
});
