// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { es } from '@/i18n/es';
import NoticesScreen from '../../app/notices';

/**
 * The bell's list, driven — and what it is really about is the THIRD case of a
 * tap.
 *
 * A notice's `href` is written for the studio, because the jobs that ring bells
 * have one reader in mind and a phone was not it. So most of them lead to a screen
 * this app does not have, and what is pinned here is that such a tap is neither a
 * navigation to nowhere nor silence: it marks the notice read like any other and
 * says where the thing lives.
 */
const mockPush = jest.fn();
const mockCalls: { path: string; init?: unknown }[] = [];
const mockOpened: string[] = [];

let mockRows: unknown[] = [];
let mockListFails = false;

const mockClient = {
  GET: async (path: string, init?: unknown) => {
    mockCalls.push({ path, init });
    if (path === '/v1/notifications') {
      if (mockListFails)
        return { error: { detail: 'Nada que hacer aquí.' }, response: { status: 403 } };
      return { data: mockRows, response: { status: 200 } };
    }
    return { data: { unread: 0 }, response: { status: 200 } };
  },
  POST: async (path: string, init?: unknown) => {
    mockCalls.push({ path, init });
    return { data: {}, response: { status: 200 } };
  },
};

const mockSession: Record<string, unknown> = {
  copy: es,
  locale: 'es',
  baseUrl: 'http://192.0.2.182:8010',
  client: mockClient,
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
  useRouter: () => ({ push: (...args: unknown[]) => mockPush(...args) }),
  router: { push: (...args: unknown[]) => mockPush(...args) },
  Redirect: () => null,
  useFocusEffect: (effect: () => void) => {
    const { useEffect } = require('react');
    useEffect(effect, [effect]);
  },
}));
jest.mock('expo-linking', () => ({
  openURL: async (url: string) => {
    mockOpened.push(url);
  },
}));
/**
 * The OS's half of the push state, faked — `expo-device` and `expo-notifications`
 * import under `jest-expo` and answer nothing useful in Node. `isDevice` is a
 * LET because the nudge only exists on a real handset, and a simulator is decided
 * before everything else.
 */
/**
 * The project id, which is the OTHER half of «can this handset ring». Without it
 * the state is `unconfigured` — a build that went out without it — and the nudge
 * is deliberately silent there, so a test of the nudge has to supply one.
 */
jest.mock('expo-constants', () => ({
  __esModule: true,
  default: {
    appOwnership: null,
    easConfig: { projectId: 'd9b5d0a0-28fa-42ea-bbce-3be0ddcdd7f4' },
    expoConfig: { extra: { eas: { projectId: 'd9b5d0a0-28fa-42ea-bbce-3be0ddcdd7f4' } } },
  },
}));

let mockIsDevice = false;
let mockGranted = false;
jest.mock('expo-device', () => ({
  get isDevice() {
    return mockIsDevice;
  },
}));
jest.mock('expo-notifications', () => ({
  setNotificationHandler: jest.fn(),
  getPermissionsAsync: jest.fn(async () => ({ granted: mockGranted, canAskAgain: true })),
  requestPermissionsAsync: jest.fn(async () => ({ granted: mockGranted, canAskAgain: true })),
  getExpoPushTokenAsync: jest.fn(async () => ({ data: '' })),
  addNotificationReceivedListener: jest.fn(() => ({ remove: jest.fn() })),
  addNotificationResponseReceivedListener: jest.fn(() => ({ remove: jest.fn() })),
}));

jest.mock('@/session/SessionProvider', () => ({
  useSession: () => mockSession,
  useOptionalSession: () => null,
}));

function notice(over: Record<string, unknown> = {}) {
  return {
    id: 'aviso-1',
    kind: 'FLIGHT_IMPORT',
    severity: 'INFO',
    title: 'Un registro se ha leído entero',
    body: 'Ya puedes confirmarlo en el libro de vuelo.',
    href: '/studio/vuelos',
    created_at: new Date().toISOString(),
    read_at: null,
    ...over,
  };
}

describe('la campana', () => {
  beforeEach(() => {
    mockCalls.length = 0;
    mockOpened.length = 0;
    mockPush.mockReset();
    mockListFails = false;
    mockRows = [notice()];
    delete process.env.EXPO_PUBLIC_STUDIO_URL;
  });

  it('asks for the WHOLE list and not only the backlog', async () => {
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText('Un registro se ha leído entero')).toBeTruthy());
    const list = mockCalls.find((call) => call.path === '/v1/notifications');
    // `unread_only: false`: the badge counts the unread and this screen is where
    // somebody comes to see what has happened, including what they have seen.
    expect(list?.init).toMatchObject({ params: { query: { unread_only: false } } });
  });

  it('says which section each notice is about, and when', async () => {
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText('Libro de vuelo')).toBeTruthy());
    expect(screen.getByText('ahora mismo')).toBeTruthy();
    expect(screen.getByText('Ya puedes confirmarlo en el libro de vuelo.')).toBeTruthy();
  });

  it('marks one read and follows it when this app has the screen', async () => {
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText('Un registro se ha leído entero')).toBeTruthy());
    fireEvent.press(screen.getByLabelText(`Un registro se ha leído entero · ${es.notices.unread}`));
    await waitFor(() =>
      expect(mockCalls.some((c) => c.path === '/v1/notifications/{notification_id}/read')).toBe(
        true,
      ),
    );
    expect(mockPush).toHaveBeenCalledWith('/(app)/flights');
  });

  it('says «esto vive en el estudio» when it does, and still marks it read', async () => {
    mockRows = [notice({ href: '/studio/documentos', title: 'Caduca un seguro' })];
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText('Caduca un seguro')).toBeTruthy());
    fireEvent.press(screen.getByLabelText(`Caduca un seguro · ${es.notices.unread}`));

    await waitFor(() => expect(screen.getByText(es.notices.inTheStudio)).toBeTruthy());
    expect(mockPush).not.toHaveBeenCalled();
    expect(mockCalls.some((c) => c.path === '/v1/notifications/{notification_id}/read')).toBe(true);
    // With no address configured the sentence names the PATH and offers no
    // button: a button that leads nowhere is worse than no button.
    expect(screen.getByText('/studio/documentos')).toBeTruthy();
    // The arrow is MARKUP since wave 68's second pass, so the label is a clean
    // sentence and the glyph is a sibling hidden from the accessibility tree.
    expect(screen.queryByText(es.notices.openInStudio)).toBeNull();
  });

  it('offers the address when somebody said where the studio is', async () => {
    process.env.EXPO_PUBLIC_STUDIO_URL = 'https://aerset.test';
    mockRows = [notice({ href: '/studio/documentos', title: 'Caduca un seguro' })];
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText('Caduca un seguro')).toBeTruthy());
    fireEvent.press(screen.getByLabelText(`Caduca un seguro · ${es.notices.unread}`));
    await waitFor(() => expect(screen.getByText(es.notices.openInStudio)).toBeTruthy());
    fireEvent.press(screen.getByText(es.notices.openInStudio));
    await waitFor(() => expect(mockOpened).toEqual(['https://aerset.test/studio/documentos']));
  });

  it('never draws a notice about paying (App Store 3.1.1, Google Play payments)', async () => {
    mockRows = [
      notice(),
      notice({
        id: 'aviso-2',
        kind: 'TRIAL_ENDING',
        title: 'Tu prueba de Estudio acaba pronto',
        body: 'Empezaremos a cobrar 29 € al mes.',
        href: '/studio/ajustes',
      }),
    ];
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText('Un registro se ha leído entero')).toBeTruthy());
    expect(screen.queryByText('Tu prueba de Estudio acaba pronto')).toBeNull();
    expect(screen.queryByText(/€/)).toBeNull();
  });

  it('clears the whole backlog in one gesture', async () => {
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText(`1 ${es.notices.unread}`)).toBeTruthy());
    fireEvent.press(screen.getByText(es.notices.markAll));
    await waitFor(() =>
      expect(mockCalls.some((c) => c.path === '/v1/notifications/read-all')).toBe(true),
    );
  });

  it('says nothing is waiting rather than looking broken', async () => {
    mockRows = [];
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText(es.notices.empty)).toBeTruthy());
    expect(screen.getByText(es.notices.emptyBody)).toBeTruthy();
    // No count line and no «marcar todo» over an empty list.
    expect(screen.queryByText(es.notices.markAll)).toBeNull();
  });

  it('shows the API’s own sentence when it refuses', async () => {
    mockListFails = true;
    await render(<NoticesScreen />);
    // The refusal travels in `detail`, already in the reader's language, and the
    // app SHOWS it rather than writing its own — `refusalText`, the house rule.
    await waitFor(() => expect(screen.getByText('Nada que hacer aquí.')).toBeTruthy());
  });
});

/**
 * «Este teléfono no suena», in the list and not only in Ajustes.
 *
 * This is the case wave 21/09 measured on a real Android and nothing could see:
 * an already-linked phone reinstalled, cold-started linked, never asked — and the
 * person reporting «pero le di a permitir». The list is where somebody already
 * is when they wonder why nothing woke them.
 */
describe('the nudge about this handset', () => {
  beforeEach(() => {
    mockCalls.length = 0;
    mockPush.mockReset();
    mockListFails = false;
    mockRows = [];
  });

  afterEach(() => {
    mockIsDevice = false;
    mockGranted = false;
  });

  it('is silent on a simulator, where nothing about push is true', async () => {
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText(es.notices.empty)).toBeTruthy());
    expect(screen.queryByText(es.notices.pushNudgeKicker)).toBeNull();
  });

  it('says so on a real handset that is not registered, and offers the way out', async () => {
    mockIsDevice = true;
    await render(<NoticesScreen />);
    await waitFor(() => expect(screen.getByText(es.notices.pushNudgeKicker)).toBeTruthy());
    // The verb, and the screen it leads to: all three states are fixed in Ajustes.
    fireEvent.press(screen.getByText(es.notices.pushNudgeAction));
    expect(mockPush).toHaveBeenCalledWith('/settings');
  });

  it('does not claim the list itself is broken', async () => {
    mockIsDevice = true;
    await render(<NoticesScreen />);
    // The sentence has to leave the bell standing, or a channel being off reads
    // as an outage of the screen somebody is looking at.
    await waitFor(() => expect(screen.getByText(/campana de aquí sigue funcionando/)).toBeTruthy());
  });
});
