// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, waitFor } from '@testing-library/react-native';
import { Text } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

/**
 * THE COLD START THAT ROTATES, which is every cold start after five minutes of
 * quiet — and which used to rotate FIVE times.
 *
 * Measured on stg on 2026-09-13 (the owner's own phone, first open of the day):
 * `POST /v1/auth/refresh` answered **200** once and then **401
 * `refresh_refused reason=reused`** four times inside the same second, so the
 * studio did what carril B says and revoked the whole family — the live head
 * with it — and the phone landed on the link screen. Reproduced on the simulator
 * the same day with a trace through the API's own log, which is what named the
 * culprit: `begin` handed back the credential it had read from the keychain
 * AFTER the pre-flight inside `identify` had already rotated it.
 *
 * ## Why this file exists next to `cold-start.test.tsx`
 *
 * That one mocks `createApiClient` into something that answers; this one mocks
 * it into something that behaves like the REAL middleware — it awaits the
 * renewal before the request and reads the token afterwards. That is the whole
 * of what makes the rotation land inside `identify`, and without it the bug is
 * unreachable from a test: the provider never rotates on its own.
 *
 * The seam under it is the global `fetch`, which is what `src/auth/renew.ts`
 * uses when nobody hands it one. So `/v1/auth/refresh` is exercised for real,
 * including the rule that matters: the SECOND rotation of a spent refresh token
 * is answered 401, exactly as `app_rotate_extension_token` answers it.
 */

type Answer = { data?: unknown; error?: unknown; response: { status: number } };

const store: Record<string, string> = {};

/** Every `POST /v1/auth/refresh` the app made, with the refresh token it spent. */
const rotations: string[] = [];
/** Every request the mocked client sent, with the bearer it carried. */
const requests: { path: string; token: string | null }[] = [];

const GUARD_KEY = 'aerset.device-guard.api.test';

/** The moment the stored access token ran out: one minute before the test starts. */
const EXPIRED_AT = Date.now() - 60_000;

jest.mock('expo-router', () => ({
  useSegments: () => [],
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
}));
jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);
jest.mock('expo-secure-store', () => ({
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 3,
  canUseBiometricAuthentication: jest.fn(() => false),
  getItemAsync: jest.fn(async (key: string) => store[key] ?? null),
  setItemAsync: jest.fn(async (key: string, value: string) => {
    store[key] = value;
  }),
  deleteItemAsync: jest.fn(async (key: string) => {
    delete store[key];
  }),
}));
jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'es' }] }));

/**
 * The client, with the TWO halves of `createApiClient`'s middleware that decide
 * this: the pre-flight renewal before the request, and reading the credential
 * AFTER it rather than when the client was built.
 */
jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: (
    getToken: () => string | null,
    _onUnauthorised: () => void,
    renewer?: { renew(options?: { force?: boolean }): Promise<string> },
  ) => ({
    GET: async (path: string): Promise<Answer> => {
      if (renewer) await renewer.renew();
      requests.push({ path, token: getToken() });
      if (path === '/v1/tenant') {
        return {
          data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
          response: { status: 200 },
        };
      }
      return {
        data: { email: 'piloto@ejemplo.test', preferred_language: 'es', language_chosen: false },
        response: { status: 200 },
      };
    },
    DELETE: async () => ({ response: { status: 204 } }),
  }),
}));

const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

function Probe() {
  const { useSession } = require('@/session/SessionProvider');
  const { state } = useSession();
  return (
    <Text testID="state">{`${state.status}:${state.status === 'linked' ? state.token : ''}`}</Text>
  );
}

async function coldStart() {
  const { SessionProvider } = require('@/session/SessionProvider');
  return render(
    <SafeAreaProvider initialMetrics={METRICS}>
      <SessionProvider>
        <Probe />
      </SessionProvider>
    </SafeAreaProvider>,
  );
}

/**
 * The studio's own answer, single-use exactly as the row is: the first
 * presentation of a refresh token rotates, and any later one is the copy showing
 * itself. That second branch is what made the bug visible on the wire, so it is
 * what this double has to reproduce.
 */
function theStudio() {
  const spent = new Set<string>();
  let minted = 0;
  return jest.fn(async (url: string, init?: RequestInit) => {
    if (!String(url).endsWith('/v1/auth/refresh')) {
      throw new Error(`unexpected call to ${url}`);
    }
    const body = JSON.parse(String(init?.body ?? '{}')) as { refresh_token?: string };
    const presented = String(body.refresh_token);
    rotations.push(presented);
    if (spent.has(presented)) {
      return new Response(JSON.stringify({ detail: 'reused' }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      });
    }
    spent.add(presented);
    minted += 1;
    return new Response(
      JSON.stringify({
        token_id: 'fila-1',
        access_token: `aea_${minted}`,
        refresh_token: `aer_${minted}`,
        expires_in: 300,
      }),
      { status: 200, headers: { 'content-type': 'application/json' } },
    );
  });
}

beforeEach(async () => {
  for (const key of Object.keys(store)) delete store[key];
  rotations.length = 0;
  requests.length = 0;
  global.fetch = theStudio() as unknown as typeof fetch;
  const { writeCredential } = require('@/auth/storage');
  await writeCredential({
    token: 'aea_gastado',
    tokenId: 'fila-1',
    refreshToken: 'aer_guardado',
    expiresAt: EXPIRED_AT,
  });
  store[GUARD_KEY] = 'plain';
});

describe('a cold start whose stored access token has run out', () => {
  it('rotates EXACTLY ONCE, and never presents the spent refresh again', async () => {
    // THE ASSERTION OF THIS FILE. One 200 and four `reused` is what stg recorded;
    // what the app is allowed to produce is one rotation and nothing else.
    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toContain('linked'));
    await waitFor(() => expect(requests.some((r) => r.path === '/v1/me')).toBe(true));

    expect(rotations).toEqual(['aer_guardado']);
  });

  it('publishes the token the rotation MINTED, not the one that expired', async () => {
    // The other half, and the one that produced the 401s on stg: `state.token`
    // is read directly by the screens that fetch a file or open a stream, so an
    // expired bearer there is a 401 per screen — each of which asks for a forced
    // renewal that presents the spent refresh.
    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('linked:aea_1'));
  });

  it('sends the FRESH bearer on every request after the rotation', async () => {
    await coldStart();

    await waitFor(() => expect(requests.some((r) => r.path === '/v1/me')).toBe(true));
    const afterTheRotation = requests.filter((r) => r.path !== '/v1/tenant');
    expect(afterTheRotation.length).toBeGreaterThan(0);
    for (const request of afterTheRotation) expect(request.token).toBe('aea_1');
  });

  it('leaves the keychain holding the ROTATED pair, so the next cold start works', async () => {
    // A rotation the keychain did not record is a refresh token the phone no
    // longer holds — and the next cold start would present the spent one, which
    // is this same incident one launch later.
    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('linked:aea_1'));
    const { readCredential } = require('@/auth/storage');
    const read = await readCredential();
    expect(read.outcome).toBe('found');
    expect(read.credential.refreshToken).toBe('aer_1');
    expect(read.credential.token).toBe('aea_1');
  });

  it('stays LINKED, which is the only outcome the owner ever saw fail', async () => {
    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('linked:aea_1'));
    // And the credential is still there: nothing wiped this phone.
    //
    // Asked of the KEYCHAIN and not of a key name, which wave 82e made the
    // difference: a rotation now writes the new pair under the OTHER of two
    // alternating aliases and deletes the old one, so that there is never an
    // instant with nothing stored (`src/auth/storage.ts`). Which alias holds it is
    // that module's business; what this line means is «the rotated pair is in the
    // keychain», and that is what it now says.
    expect(Object.values(store).join('\n')).toContain('aer_1');
  });
});
