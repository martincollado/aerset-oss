// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, render, screen, waitFor } from '@testing-library/react-native';
import { Text } from 'react-native';
import { SafeAreaProvider } from 'react-native-safe-area-context';

/**
 * What a cold start does with a STORED credential, by what the studio answers
 * and by what the OS answers.
 *
 * The seam is `@/api/client`; the storage is a fake secure store that already
 * holds a credential. Two rules under test, and they are the same rule read from
 * two sides: **only the studio's own «no» (401/403) may wipe the phone.** No
 * line is not a verdict, and neither is a cancelled Face ID prompt (carril A5 of
 * `docs/decisiones/acceso-movil-dossier.md`, §2.13).
 *
 * Since wave 76a the keychain is keyed by the API host, so these items live
 * under `…api.test` — the host of the address the mocked client answers. The
 * last block here is the one that would go red if the migration of the
 * pre-wave item ever stopped running from the provider's own cold start.
 */

type Answer = { data?: unknown; error?: unknown; response: { status: number } };
const mockTenant: { answer: (() => Promise<Answer>) | null } = { answer: null };
const store: Record<string, string> = {};
/** Set by a case to make the OS refuse to hand the CREDENTIAL over. */
const keychain: { refuse: Error | null; canGuard: boolean } = { refuse: null, canGuard: false };

jest.mock('expo-router', () => ({
  useSegments: () => [],
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
}));
jest.mock('@react-native-async-storage/async-storage', () =>
  require('@react-native-async-storage/async-storage/jest/async-storage-mock'),
);
jest.mock('expo-secure-store', () => ({
  WHEN_UNLOCKED_THIS_DEVICE_ONLY: 3,
  canUseBiometricAuthentication: jest.fn(() => keychain.canGuard),
  getItemAsync: jest.fn(async (key: string) => {
    // Keyed on the credential: the sibling guard flag is read first and
    // unguarded, so a refusal that applied to any key would never reach the
    // branch under test. Since wave 76a the flags have a prefix of their own
    // (`aerset.device-guard.…`), so naming the credential keys is enough.
    if (key === KEY && keychain.refuse) throw keychain.refuse;
    return store[key] ?? null;
  }),
  setItemAsync: jest.fn(async (key: string, value: string) => {
    store[key] = value;
  }),
  deleteItemAsync: jest.fn(async (key: string) => {
    delete store[key];
  }),
}));
jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'es' }] }));
jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: () => (mockTenant.answer ? mockTenant.answer() : Promise.reject(new Error('no line'))),
    DELETE: () => Promise.resolve({ response: { status: 204 } }),
  }),
}));

/**
 * Where this phone's credential lives, now that it is filed under the host of the
 * API this build talks to (`apiBaseUrl` is mocked above to `http://api.test`).
 */
const KEY = 'aerset.device-token.api.test';
const GUARD_KEY = 'aerset.device-guard.api.test';
/**
 * The ONE item every build shared before wave 76a, under the name from before the
 * rename of 2026-10-02. Nothing reads it any more (2026-11-02).
 */
const OLD_SINGLE_KEY = 'lowlevel.device-token'; // rename_aerset: keep (asserts the old name is ignored)

const METRICS = {
  frame: { x: 0, y: 0, width: 393, height: 852 },
  insets: { top: 59, left: 0, right: 0, bottom: 34 },
};

/**
 * The provider's `unlock`, captured so a case can press «Desbloquear» without
 * mounting the screen: this file is about the PROVIDER, and `src/auth/screens.test.tsx`
 * is where the button that calls it is rendered.
 */
const unlockRef: { run: (() => Promise<void>) | null } = { run: null };

function Probe() {
  const { useSession } = require('@/session/SessionProvider');
  const { state, unlock } = useSession();
  unlockRef.run = unlock;
  return (
    <Text testID="state">{`${state.status}:${state.status === 'linked' ? (state.studio ?? '?') : ''}`}</Text>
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

beforeEach(async () => {
  for (const key of Object.keys(store)) delete store[key];
  keychain.refuse = null;
  keychain.canGuard = false;
  const { writeCredential } = require('@/auth/storage');
  await writeCredential({ token: 'aex_stored', tokenId: '7d5fc419-0000-4000-8000-000000000000' });
  mockTenant.answer = null;
});

describe('a cold start with a stored credential', () => {
  it('stays linked when there is no line — no coverage is not a verdict', async () => {
    mockTenant.answer = null;
    await coldStart();
    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('linked:?'));
    const { readCredential } = require('@/auth/storage');
    expect((await readCredential()).outcome).toBe('found');
  });

  it('stays linked on a server failure, too', async () => {
    mockTenant.answer = async () => ({ error: { detail: 'boom' }, response: { status: 503 } });
    await coldStart();
    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('linked:?'));
  });

  it('wipes the phone only when the studio says no (401)', async () => {
    mockTenant.answer = async () => ({ error: { detail: 'revoked' }, response: { status: 401 } });
    await coldStart();
    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('anonymous:'));
    const { readCredential } = require('@/auth/storage');
    expect((await readCredential()).outcome).toBe('none');
  });

  it('reads the studio when the line is there', async () => {
    mockTenant.answer = async () => ({
      data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
      response: { status: 200 },
    });
    await coldStart();
    await waitFor(() =>
      expect(screen.getByTestId('state').props.children).toBe('linked:Cierzo Films'),
    );
  });
});

/**
 * The lock in front of the credential (carril A5), measured where it matters:
 * at the one read this app performs.
 */
describe('a cold start against a LOCKED keychain', () => {
  it('lands on `locked` and DELETES NOTHING — a refused prompt is not a verdict', async () => {
    keychain.refuse = new Error('User canceled the operation.');
    mockTenant.answer = async () => ({
      data: { tenant_id: 't', name: 'Estudio', slug: 'e', role: 'owner' },
      response: { status: 200 },
    });

    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('locked:'));
    // The studio is NOT opened, and the credential is exactly where it was.
    keychain.refuse = null;
    const { readCredential } = require('@/auth/storage');
    expect((await readCredential()).outcome).toBe('found');
  });

  it('never asks the studio anything, because there is nothing to ask WITH', async () => {
    keychain.refuse = new Error('Could not Authenticate the user: Timeout');
    let asked = 0;
    mockTenant.answer = async () => {
      asked += 1;
      return {
        data: { tenant_id: 't', name: 'E', slug: 'e', role: 'owner' },
        response: { status: 200 },
      };
    };

    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('locked:'));
    expect(asked).toBe(0);
  });

  it('is left by trying again, and only by trying again', async () => {
    keychain.refuse = new Error('User canceled the operation.');
    mockTenant.answer = async () => ({
      data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
      response: { status: 200 },
    });
    await coldStart();
    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('locked:'));

    // The OS relents on the second press, which is the ordinary case: a wet
    // finger, a glove, a prompt somebody dismissed by accident.
    keychain.refuse = null;
    await act(async () => {
      await unlockRef.run?.();
    });

    await waitFor(() =>
      expect(screen.getByTestId('state').props.children).toBe('linked:Cierzo Films'),
    );
  });
});

/**
 * The one-off upgrade of a phone linked BEFORE A5 existed.
 *
 * `chosen: false` is the sibling flag being absent, which is the only signal
 * that separates «this phone chose plain» from «this phone was never asked».
 */
describe('a phone linked before the lock existed', () => {
  it('is re-stored GUARDED once, after the credential has proved itself', async () => {
    keychain.canGuard = true;
    // Written by the shape an older build left behind: the credential and no flag.
    delete store[GUARD_KEY];
    mockTenant.answer = async () => ({
      data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
      response: { status: 200 },
    });

    await coldStart();

    await waitFor(() =>
      expect(screen.getByTestId('state').props.children).toBe('linked:Cierzo Films'),
    );
    await waitFor(() => expect(store[GUARD_KEY]).toBe('biometric'));
  });

  it('is NOT upgraded when the studio said no, so a dead token asks for no face', async () => {
    keychain.canGuard = true;
    delete store[GUARD_KEY];
    mockTenant.answer = async () => ({ error: { detail: 'revoked' }, response: { status: 401 } });

    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('anonymous:'));
    expect(store[GUARD_KEY]).toBeUndefined();
  });

  it('is NOT upgraded on a handset that cannot, and stops asking', async () => {
    keychain.canGuard = false;
    delete store[GUARD_KEY];
    mockTenant.answer = async () => ({
      data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
      response: { status: 200 },
    });

    await coldStart();

    await waitFor(() =>
      expect(screen.getByTestId('state').props.children).toBe('linked:Cierzo Films'),
    );
    expect(store[GUARD_KEY]).toBeUndefined();
  });
});

/**
 * The cold start of a phone that holds a credential filed under the host of the
 * API this build talks to.
 *
 * This is the block that says the owner's bug is gone from the place it was
 * felt. «Cada vez que actualizo la app me pide enlazar otra vez» happened
 * because two builds share one keychain and pointed at two backends, so each
 * presented the other's credential, got a 401, and a 401 unlinks ON PURPOSE.
 * The move of the old shared item is gone since 2026-11-02 (owner's decision:
 * a phone that still holds only that item links again).
 */
describe('a cold start on a credential keyed by host', () => {
  beforeEach(() => {
    for (const key of Object.keys(store)) delete store[key];
    store[KEY] = JSON.stringify({ token: 'aex_de-antes', tokenId: 'fila-vieja' });
  });

  it('stays LINKED and does not ask anybody to link again', async () => {
    mockTenant.answer = async () => ({
      data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
      response: { status: 200 },
    });

    await coldStart();

    await waitFor(() =>
      expect(screen.getByTestId('state').props.children).toBe('linked:Cierzo Films'),
    );
    expect(store[KEY]).toContain('aex_de-antes');
  });

  it('presents the credential it holds, so the studio is asked with the right one', async () => {
    // The half a key-level test cannot see: what actually goes on the wire.
    let presented: string | null = null;
    mockTenant.answer = async () => {
      const { readCredential } = require('@/auth/storage');
      const read = await readCredential();
      presented = read.outcome === 'found' ? read.credential.token : null;
      return {
        data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
        response: { status: 200 },
      };
    };

    await coldStart();

    await waitFor(() =>
      expect(screen.getByTestId('state').props.children).toBe('linked:Cierzo Films'),
    );
    expect(presented).toBe('aex_de-antes');
  });

  it('stays LINKED with no line at all, which is when an update is least welcome', async () => {
    // The two rules meet here: a phone that cannot reach the studio stays
    // linked, because «no coverage» is not a verdict. A pilot who updates
    // in a field must not lose the checklist that exists for having no line.
    mockTenant.answer = null;

    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('linked:?'));
    expect(store[KEY]).toContain('aex_de-antes');
  });

  it('lands on LOCKED, and DELETES NOTHING, when the face is refused', async () => {
    // §2.13: a dismissed dialogue is not the studio saying no, so the item is
    // exactly where it was and «Desbloquear» retries.
    keychain.refuse = new Error('User canceled the operation.');
    store[GUARD_KEY] = 'biometric';
    mockTenant.answer = async () => ({
      data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
      response: { status: 200 },
    });

    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('locked:'));
    expect(store[KEY]).toContain('aex_de-antes');

    // And the ordinary ending: the second press works.
    keychain.refuse = null;
    await act(async () => {
      await unlockRef.run?.();
    });
    await waitFor(() =>
      expect(screen.getByTestId('state').props.children).toBe('linked:Cierzo Films'),
    );
    expect(store[KEY]).toContain('aex_de-antes');
  });

  it('still gets its ONE A5 upgrade, because a credential with no flag was never asked', async () => {
    // A phone linked before A5 has no flag at all, and `chosen: false` is the
    // only thing that separates «chose plain» from «was never asked».
    keychain.canGuard = true;
    mockTenant.answer = async () => ({
      data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
      response: { status: 200 },
    });

    await coldStart();

    await waitFor(() =>
      expect(screen.getByTestId('state').props.children).toBe('linked:Cierzo Films'),
    );
    await waitFor(() => expect(store[GUARD_KEY]).toBe('biometric'));
  });

  it('is wiped only by the studio saying no, exactly as before', async () => {
    mockTenant.answer = async () => ({ error: { detail: 'revoked' }, response: { status: 401 } });

    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('anonymous:'));
    expect(store[KEY]).toBeUndefined();
  });

  it('does NOT adopt the item every build shared before the rename: it asks to link', async () => {
    delete store[KEY];
    store[OLD_SINGLE_KEY] = JSON.stringify({ token: 'aex_de-antes', tokenId: 'fila-vieja' });
    mockTenant.answer = async () => ({
      data: { tenant_id: 't', name: 'Cierzo Films', slug: 'cierzo', role: 'owner' },
      response: { status: 200 },
    });

    await coldStart();

    await waitFor(() => expect(screen.getByTestId('state').props.children).toBe('anonymous:'));
    expect(store[KEY]).toBeUndefined();
  });
});
