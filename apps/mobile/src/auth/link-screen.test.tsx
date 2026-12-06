// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, render, screen, userEvent, waitFor } from '@testing-library/react-native';
import { type ReactNode, useState } from 'react';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import LinkScreen from '../../app/link';

/**
 * «ENLAZAR LA APP», rendered.
 *
 * It lives here and not beside the screen for the reason written in
 * `src/flights/screens.test.tsx`: `safe-area.test.ts` reads every `.tsx` under
 * `app/` as a screen. The seam is the same one — `@/api/client` — and everything
 * else is real, including `parseDeviceLink`, which is the whole point: the
 * refusal has to come from the reader the studio's link is tested against
 * (`deep-link.test.ts`), not from a copy of it.
 */

type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const mockRouter = { push: jest.fn(), replace: jest.fn(), back: jest.fn() };
/** `null` here means «this call has no line»: `openapi-fetch` REJECTS with none. */
const mockTenant: { answer: (() => Promise<Answer>) | null } = { answer: null };

jest.mock('expo-router', () => ({ useSegments: () => [], useRouter: () => mockRouter }));
/**
 * The address the OS handed this process, which the screen reads with
 * `Linking.useURL()`.
 *
 * A box and not a constant, because the whole of carril 80e is about WHEN this
 * value reaches the screen: on iOS `useURL()` reads `getInitialURL()` at every
 * mount and that call keeps answering the URL the app was cold-started with for
 * the life of the process, so a second mount is handed the same link again.
 */
const mockLinking: { url: string | null } = { url: null };
jest.mock('expo-linking', () => ({ useURL: () => mockLinking.url }));
/** The camera's scan callback, captured so a case can fire it like the hardware does. */
const mockCamera: { permission: boolean; onScan: ((event: { data: string }) => void) | null } = {
  permission: false,
  onScan: null,
};
jest.mock('expo-camera', () => ({
  CameraView: (props: { onBarcodeScanned?: (event: { data: string }) => void }) => {
    mockCamera.onScan = props.onBarcodeScanned ?? null;
    return null;
  },
  useCameraPermissions: () => [
    { granted: mockCamera.permission },
    jest.fn(async () => ({ granted: mockCamera.permission })),
  ],
}));
jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);
jest.mock('expo-secure-store', () => ({
  // No credential: this is the screen somebody sees before there is one.
  getItemAsync: jest.fn(async () => null),
  setItemAsync: jest.fn(async () => undefined),
  deleteItemAsync: jest.fn(async () => undefined),
}));
jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'es' }] }));
jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    // BY PATH since wave 81: the provider reads `GET /v1/me` as soon as the phone
    // is linked, to know which language the app is written in, so a
    // path-agnostic mock would have made «the credential was checked once» count
    // that read as a second check. The credential's check is `/v1/tenant` and
    // nothing else; anything else answers nothing, which is what this client does
    // for an address it has no entry for.
    GET: (path: string) =>
      path === '/v1/tenant' && mockTenant.answer
        ? mockTenant.answer()
        : Promise.reject(new Error('no line')),
  }),
}));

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

/**
 * Type an address into the field and press «Enlazar».
 *
 * **`userEvent` and never `fireEvent` here, and both halves were measured.**
 * `fireEvent.press` on the kit's button calls NOTHING — it is a `Pressable` with
 * a function `style` and function children, so the host `View` carries
 * `onResponder*` and no `onPress` prop — and `fireEvent.changeText` leaves the
 * re-render unflushed, so the button read back as still `disabled` and the press
 * was refused. Both failures are SILENT: the event does not throw, the assertion
 * afterwards fails, and it fails pointing at the screen instead of at the
 * keystroke. `userEvent` plays the whole gesture and awaits the render.
 */
async function submit(url: string) {
  const field = await screen.findByPlaceholderText('aerset://link?code=…');
  // Pasted, which is what somebody does with a link (#302: typed key by key it was
  // a re-render per character of a forty-character URL).
  await userEvent.paste(field, url);
  await userEvent.press(screen.getByRole('button', { name: 'Enlazar' }));
}

/**
 * The four addresses `renew.ts` talks to, served from here.
 *
 * It goes through the GLOBAL `fetch` and not through the `@/api/client` seam
 * because that is what the module does: `createRenewal` takes `deps.fetch ??
 * fetch`, and `SessionProvider` hands it none. Which is exactly what this file
 * needs — the count that matters to carril 80e is the number of
 * `POST /v1/link/exchange` that left the phone, and this is where they leave.
 */
const served: string[] = [];

function answering(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response;
}

function serveTheStudio() {
  served.length = 0;
  global.fetch = jest.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input)).pathname;
    served.push(path);
    if (path === '/v1/link/challenge') return answering({ challenge: 'un-nonce-del-estudio' });
    if (path === '/v1/link/exchange') {
      // A `code` is exchanged exactly once: the SECOND presentation of the same
      // one is what the studio refuses and what carril B3 reads as a copy.
      const spent = served.filter((seen) => seen === '/v1/link/exchange').length > 1;
      if (spent) return answering({ detail: 'Ese enlace ya no vale.' }, 401);
      return answering({
        token_id: 'tok-1',
        access_token: 'aea_uno',
        refresh_token: 'aer_uno',
        expires_in: 300,
      });
    }
    return answering({}, 404);
  }) as unknown as typeof fetch;
}

/** How many times ONE of the link routes was called. */
function calls(path: string): number {
  return served.filter((seen) => seen === path).length;
}

const LINKED_STUDIO = {
  data: { tenant_id: 't', name: 'Estudio', slug: 'e', role: 'owner' },
  response: { status: 200 },
};

beforeEach(() => {
  mockTenant.answer = null;
  mockRouter.replace.mockClear();
  mockCamera.permission = false;
  mockCamera.onScan = null;
  mockLinking.url = null;
  serveTheStudio();
});

describe('linking this phone', () => {
  it('offers pasting FIRST and keeps the camera folded away', async () => {
    await paint(<LinkScreen />);

    await waitFor(() => expect(screen.getByText('Enlazar con tu estudio')).toBeTruthy());
    expect(screen.getByText(/Pegar el enlace/)).toBeTruthy();
    expect(screen.getByPlaceholderText('aerset://link?code=…')).toBeTruthy();
    // The viewfinder only exists while scanning; what is offered is the button.
    expect(screen.getByText(/Escanear el código/)).toBeTruthy();
    expect(screen.queryByText(/Cerrar la cámara/)).toBeNull();
    // No numeral on this screen, and therefore none on its sections (#204).
    expect(screen.queryByText(/\/\/ \d\d/)).toBeNull();
  });

  it('sends whoever says no to the camera back to the field that works', async () => {
    await paint(<LinkScreen />);
    await waitFor(() => expect(screen.getByText(/Escanear el código/)).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: /Escanear el código/ }));

    expect(screen.getByText(/Sin permiso de cámara no se puede leer el código/)).toBeTruthy();
    // The viewfinder is NOT opened: a black rectangle over the paste field would
    // be worse than the sentence.
    expect(screen.queryByText(/Cerrar la cámara/)).toBeNull();
    expect(screen.getByPlaceholderText('aerset://link?code=…')).toBeTruthy();
  });

  it('refuses a link that is not ours with the sentence from the catalogue', async () => {
    await paint(<LinkScreen />);
    await submit('https://example.com/link?token=aex_abc');

    await waitFor(() =>
      expect(screen.getByText('Ese enlace no es de Aerset o le falta la credencial.')).toBeTruthy(),
    );
    // A refusal announces itself, and nothing was attempted against the API.
    expect(screen.getByRole('alert')).toBeTruthy();
    expect(mockRouter.replace).not.toHaveBeenCalled();
  });

  it('refuses an Aerset link with no credential in it', async () => {
    await paint(<LinkScreen />);
    await submit('aerset://link?id=tok-1');

    await waitFor(() =>
      expect(screen.getByText('Ese enlace no es de Aerset o le falta la credencial.')).toBeTruthy(),
    );
  });

  it('says there is no line instead of blaming a credential that is fine', async () => {
    await paint(<LinkScreen />);
    // The link parses; what fails is the check, with no answer at all.
    await submit('aerset://link?token=aex_abc&id=tok-1');

    await waitFor(() => expect(screen.getByText('Sin conexión.')).toBeTruthy());
    expect(screen.getByText(/comprueba la cobertura/)).toBeTruthy();
    // `warn` and not `bad`: no signal does not stop anybody flying, so it must
    // not announce itself as an alert.
    expect(screen.queryByRole('alert')).toBeNull();
    expect(mockRouter.replace).not.toHaveBeenCalled();
  });

  it('links ONCE when the camera fires the same code frame after frame', async () => {
    // A real viewfinder fires `onBarcodeScanned` on every frame the code is in
    // view, and `busy` is React state that has not flipped yet by the second
    // frame. Measured on a real iPhone on 2026-09-11: every extra call wrote
    // the credential again and Face ID asked in a loop.
    mockCamera.permission = true;
    let identified = 0;
    mockTenant.answer = () => {
      identified += 1;
      return Promise.resolve({
        data: { tenant_id: 't', name: 'Estudio', slug: 'e', role: 'owner' },
        response: { status: 200 },
      });
    };
    await paint(<LinkScreen />);
    await waitFor(() => expect(screen.getByText(/Escanear el código/)).toBeTruthy());
    await userEvent.press(screen.getByRole('button', { name: /Escanear el código/ }));
    await waitFor(() => expect(mockCamera.onScan).not.toBeNull());

    const scan = mockCamera.onScan;
    if (!scan) throw new Error('the viewfinder did not open');
    scan({ data: 'aerset://link?token=aex_abc&id=tok-1' });
    scan({ data: 'aerset://link?token=aex_abc&id=tok-1' });
    scan({ data: 'aerset://link?token=aex_abc&id=tok-1' });

    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith('/(app)/flights'));
    expect(identified).toBe(1);
    expect(mockRouter.replace).toHaveBeenCalledTimes(1);
    const { setItemAsync } = require('expo-secure-store');
    // Since wave 76a the credential is filed under the host of the API this
    // build talks to — `apiBaseUrl` is mocked above to `http://api.test` — so the
    // key carries it. The sibling guard flag has a prefix of its own
    // (`aerset.device-guard.…`) and is not counted here.
    const credentialWrites = (setItemAsync as jest.Mock).mock.calls.filter(
      ([key]) => key === 'aerset.device-token.api.test',
    );
    expect(credentialWrites).toHaveLength(1);
  });

  it('goes to the logbook when the credential proves itself', async () => {
    mockTenant.answer = () =>
      Promise.resolve({
        data: { tenant_id: 't', name: 'Estudio', slug: 'e', role: 'owner' },
        response: { status: 200 },
      });
    await paint(<LinkScreen />);
    await submit('aerset://link?token=aex_abc&id=tok-1');

    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith('/(app)/flights'));
  });
});

/**
 * CARRIL 80e — the address the app was COLD-STARTED with, handed over twice.
 *
 * Measured on the iPhone 17 Pro Max simulator on 2026-09-12: ONE
 * `xcrun simctl openurl` of a `aerset://link?code=…` produced two and three
 * `POST /v1/link/challenge` and two `POST /v1/link/exchange`, both of them 200
 * for a code that is single-use — so the studio held two families for one
 * phone and the next rotation died with `refresh_refused reason=reused`.
 *
 * The cause is not this screen firing twice: it is `Linking.useURL()` reading
 * `getInitialURL()` at every mount, which on iOS answers the process's launch
 * URL and never clears it (`RCTLinkingManager.mm`). So the guard cannot be a
 * `useRef` — a ref is exactly what a second mount does not share — and these two
 * cases are the two shapes that takes: two screens alive at once, and one after
 * the other.
 *
 * **Every case here uses its OWN code**, because the guard is per PROCESS and
 * the suite is one process. That is not a workaround, it is the same fact the
 * screen is built on.
 */
/**
 * The screen, mounted again from scratch inside the SAME session.
 *
 * A change of `key` is a real unmount and a real mount — every `useRef` and
 * every piece of state of the first instance is gone — which is exactly what
 * carril 80e is about: the guard cannot live in a ref, because that is what a
 * second mount does not inherit.
 */
let remount: (() => void) | null = null;

function Remounting() {
  const [generation, setGeneration] = useState(0);
  remount = () => setGeneration((n) => n + 1);
  return <LinkScreen key={generation} />;
}

describe('the link the phone was cold-started with', () => {
  it('exchanges ONCE when two mounts are handed the same address', async () => {
    mockTenant.answer = () => Promise.resolve(LINKED_STUDIO);
    mockLinking.url = 'aerset://link?code=aec_dos_montajes';

    // Two instances alive at once under one session, which is what the fork's
    // redirect to `/link` makes of a deep link that is already mounting it.
    await paint(
      <>
        <LinkScreen />
        <LinkScreen />
      </>,
    );

    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith('/(app)/flights'));
    expect(calls('/v1/link/exchange')).toBe(1);
    expect(calls('/v1/link/challenge')).toBe(1);
    // And it arrives ONCE: two `replace` on the same address is a second
    // transition the person watches happen for no reason.
    expect(mockRouter.replace).toHaveBeenCalledTimes(1);
  });

  it('says NOTHING when the screen is mounted again with the same address', async () => {
    // The ghost, measured: link, «Desenlazar este móvil», and this screen comes
    // back — a new mount, the same launch URL, and before carril 80e a
    // `POST /v1/link/exchange` with the spent code answering 401 under a red
    // «Ese enlace ya no vale» that nobody had asked for.
    //
    // The remount is a change of `key` inside ONE session (see `Remounting`)
    // and not a second `render`, because the second mount of the real thing
    // happens under the session that is already there — and because a second
    // provider would leave its own cold start resolving after the case ends.
    mockTenant.answer = () => Promise.resolve(LINKED_STUDIO);
    mockLinking.url = 'aerset://link?code=aec_dos_veces';

    await paint(<Remounting />);
    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith('/(app)/flights'));

    await act(async () => {
      remount?.();
    });
    await waitFor(() => expect(screen.getByText('Enlazar con tu estudio')).toBeTruthy());

    expect(calls('/v1/link/exchange')).toBe(1);
    expect(calls('/v1/link/challenge')).toBe(1);
    expect(mockRouter.replace).toHaveBeenCalledTimes(1);
    // The second delivery is a NO-OP and not a refusal: nothing is announced and
    // no notice is painted over a screen somebody has just arrived at.
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByText(/Ese enlace ya no vale/)).toBeNull();
  });

  it('still refuses, out loud, a link PASTED by hand after one was delivered', async () => {
    // The memory belongs to the addresses the OS hands over on its own. A press
    // is somebody acting, and a screen that silently ignores a press is worse
    // than the round trip it saves.
    mockTenant.answer = () => Promise.resolve(LINKED_STUDIO);
    mockLinking.url = 'aerset://link?code=aec_entregado';
    await paint(<LinkScreen />);
    await waitFor(() => expect(mockRouter.replace).toHaveBeenCalledWith('/(app)/flights'));

    await submit('https://example.com/link?token=aex_abc');
    await waitFor(() =>
      expect(screen.getByText('Ese enlace no es de Aerset o le falta la credencial.')).toBeTruthy(),
    );
  });

  it('ignores an address that is not ours instead of painting a refusal', async () => {
    // `useURL()` hands over everything the OS opened this process with, and in
    // development that is routinely the dev client's own address.
    mockLinking.url = 'aerset://expo-development-client/?url=http%3A%2F%2F127.0.0.1%3A8081';
    await paint(<LinkScreen />);

    await waitFor(() => expect(screen.getByText('Enlazar con tu estudio')).toBeTruthy());
    expect(calls('/v1/link/challenge')).toBe(0);
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
