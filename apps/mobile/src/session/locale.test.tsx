// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { Text } from 'react-native';
import { SessionProvider, useSession } from '@/session/SessionProvider';

/**
 * WHICH LANGUAGE THE APP IS IN, decided by the provider and by nothing else.
 *
 * Wave 81. Until it, `SessionProvider` read `expo-localization` once at boot and
 * that was the whole answer — so the language switch in `/studio/cuenta` moved
 * the mails and the API's refusals and left every screen in front of the person
 * exactly as it was. The account's preference is the answer now and the handset's
 * language is the fallback, and the three cases below are the three states that
 * fallback covers.
 *
 * ## The handset is `en` in this file, on purpose
 *
 * `src/account/screens.test.tsx` runs on a Spanish phone, so a preference of `es`
 * there is indistinguishable from the device's. Here they DISAGREE: every case is
 * a phone set to English, so «the account won» and «the phone won» are two
 * different sentences on screen and neither can pass by accident.
 *
 * ## Why `language_chosen` has a case of its own
 *
 * Because `preferred_language` cannot answer it. The column of migration 0096 is
 * nullable —«nobody has ever been asked»— and the field on the wire is resolved,
 * so an account nobody asked arrives as `'es'`. Reading that as a choice would
 * have put a Spanish app in front of an English phone, which is not a translation
 * problem but a worse product than the one that existed before the fix. Contract
 * 1.14.0 publishes the boolean; this is what holds the app to reading it.
 */

type Answer = { data?: unknown; error?: unknown; response: { status: number } };
const mockGet: Record<string, () => Promise<Answer>> = {};
const store: Record<string, string> = {};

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
/** A phone set to ENGLISH. The whole file rests on it disagreeing with the row. */
jest.mock('expo-localization', () => ({ getLocales: () => [{ languageCode: 'en' }] }));
jest.mock('@/api/client', () => ({
  apiBaseUrl: () => 'http://api.test',
  refusalText: (_error: unknown, fallback: string) => fallback,
  createApiClient: () => ({
    GET: (path: string) => {
      const answer = mockGet[path];
      if (!answer) return Promise.reject(new Error('no line'));
      return answer();
    },
    DELETE: () => Promise.resolve({ response: { status: 204 } }),
  }),
}));

/** Keyed by the API host since wave 76a; the mocked client answers `api.test`. */
const KEY = 'aerset.device-token.api.test';

const ok = (data: unknown) => () => Promise.resolve({ data, response: { status: 200 } });

const STUDIO = { tenant_id: 't', name: 'Estudio de pruebas', slug: 'pruebas', role: 'owner' };

function meRow(over: Record<string, unknown> = {}) {
  return {
    user_id: 'u-1',
    email: 'piloto@estudio.test',
    tenant_id: 't',
    role: 'owner',
    name: 'Marta Pérez',
    preferred_language: 'es',
    language_chosen: true,
    notices_by_email: true,
    ...over,
  };
}

/**
 * The locale and a SENTENCE, both.
 *
 * The code alone would pass over a provider that resolved `es` and handed out the
 * English catalogue anyway; the sentence alone would not say which of the two
 * inputs won. `copy.account.title` is the shortest thing that differs in the two
 * catalogues («Cuenta» / «Account»).
 */
function Probe() {
  const { locale, copy, state } = useSession();
  return <Text testID="probe">{`${state.status}|${locale}|${copy.account.title}`}</Text>;
}

/**
 * AWAITED, and the provider imported at the top (#302). `render` is async in this
 * version of the library, and un-awaited it raced the first `waitFor`: with the
 * provider's module graph (both catalogues) loading lazily inside the wrapper, a
 * loaded machine spent the whole second `waitFor` allows before anything was
 * rendered, and the test failed with «`render` function has not been called».
 */
async function boot() {
  await render(<Probe />, {
    wrapper: ({ children }) => <SessionProvider>{children}</SessionProvider>,
  });
}

beforeEach(() => {
  for (const key of Object.keys(mockGet)) delete mockGet[key];
  for (const key of Object.keys(store)) delete store[key];
  mockGet['/v1/tenant'] = ok(STUDIO);
});

it('a phone in ENGLISH whose account chose Spanish reads SPANISH', async () => {
  store[KEY] = JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' });
  mockGet['/v1/me'] = ok(meRow({ preferred_language: 'es', language_chosen: true }));

  await boot();

  await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('linked|es|Cuenta'));
});

it('a phone in ENGLISH whose account NOBODY asked reads English', async () => {
  // The wire says `es` — resolved, because the column is `NULL` — and that is the
  // trap: read as a choice it would hand this phone a Spanish app over an account
  // that never answered the question.
  store[KEY] = JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' });
  mockGet['/v1/me'] = ok(meRow({ preferred_language: 'es', language_chosen: false }));

  await boot();

  await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('linked|en|Account'));
});

it('an UNLINKED phone reads the handset: there is no account to ask', async () => {
  // No credential in the keychain, so the link screen is what follows — and its
  // own copy is the only thing that can be right there.
  await boot();

  await waitFor(() =>
    expect(screen.getByTestId('probe')).toHaveTextContent('anonymous|en|Account'),
  );
});

it('a read that could not be made leaves the handset answering', async () => {
  // `/v1/me` is not in the table, so the mocked client REJECTS — which is what
  // `fetch` does with no line. An account that could not be asked is UNKNOWN and
  // never a default: the app stays in the language of the phone rather than
  // falling to Spanish because a request failed.
  store[KEY] = JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' });

  await boot();

  await waitFor(() => expect(screen.getByTestId('probe')).toHaveTextContent('linked|en|Account'));
});

/**
 * THE ACCOUNT FOLLOWS THE LINK, not just the status (#472).
 *
 * `account` is reloaded when the status flips nobody → somebody. A link made while
 * ALREADY linked (the link screen is a route, and a link can be tapped on the
 * phone at any time) goes linked → linked, which flips nothing — and everything
 * that asks «is this mine?» of `account` would go on answering for the person who
 * has just left. The route recorder does exactly that for a recording on the
 * phone: a stale demo user matched against a walk the demo account started is
 * `mine`, and «Subir» would send it under the real credential.
 */
function WhoProbe() {
  const { account, link } = useSession();
  return (
    <>
      <Text testID="who">{account?.user_id ?? 'nobody'}</Text>
      <Text
        testID="relink"
        onPress={() => void link({ kind: 'legacy', token: 'aex_other', tokenId: 'tok-2' })}
      >
        relink
      </Text>
    </>
  );
}

it('forgets the previous person and asks again when a link is made WHILE linked', async () => {
  store[KEY] = JSON.stringify({ token: 'aex_test', tokenId: 'tok-1' });
  let who = 'u-demo';
  mockGet['/v1/me'] = () =>
    Promise.resolve({ data: meRow({ user_id: who }), response: { status: 200 } });
  await render(<WhoProbe />, {
    wrapper: ({ children }) => <SessionProvider>{children}</SessionProvider>,
  });
  await waitFor(() => expect(screen.getByTestId('who')).toHaveTextContent('u-demo'));

  // The second account answers differently, and the first read must not survive it.
  who = 'u-real';
  fireEvent.press(screen.getByTestId('relink'));
  await waitFor(() => expect(screen.getByTestId('who')).toHaveTextContent('u-real'));
});
