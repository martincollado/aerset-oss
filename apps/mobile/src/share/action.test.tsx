// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { es } from '@/i18n/es';
import { ShareAction } from './ShareAction';
import { SHARE_TOKENS_KEY } from './store';

/**
 * «COMPARTIR», driven. What is pinned is the ADDRESS that leaves the phone and
 * the sentence that comes back when it cannot.
 */

const FLIGHT = '03394021-5995-41a5-a752-140b0057a9d7';

const mockCalls: { method: string; path: string }[] = [];
const mockStore: Record<string, string> = {};
let mockShares: unknown[] = [];
let mockCreated: unknown = null;
let mockCreateFails: unknown = null;

const mockSession: Record<string, unknown> = {
  copy: es,
  locale: 'es',
  client: {
    GET: async (path: string) => {
      mockCalls.push({ method: 'GET', path });
      return { data: mockShares, response: { status: 200 } };
    },
    POST: async (path: string) => {
      mockCalls.push({ method: 'POST', path });
      if (mockCreateFails) return { error: mockCreateFails, response: { status: 422 } };
      return { data: mockCreated, response: { status: 201 } };
    },
  },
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

jest.mock('@/session/SessionProvider', () => ({
  useSession: () => mockSession,
  useOptionalSession: () => null,
}));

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

describe('compartir un vuelo', () => {
  const declared = process.env.EXPO_PUBLIC_STUDIO_URL;
  const offered: { url: string; message: string; title: string }[] = [];
  const sheet = async (input: { url: string; message: string; title: string }) => {
    offered.push(input);
    return true;
  };

  beforeEach(() => {
    mockCalls.length = 0;
    offered.length = 0;
    for (const key of Object.keys(mockStore)) delete mockStore[key];
    mockShares = [];
    mockCreated = share({
      id: 'share-new',
      token: 'tok-new',
      url: 'http://localhost:3000/p/vuelo/tok-new',
    });
    mockCreateFails = null;
    process.env.EXPO_PUBLIC_STUDIO_URL = 'https://aerset.test';
  });

  afterAll(() => {
    if (declared === undefined) delete process.env.EXPO_PUBLIC_STUDIO_URL;
    else process.env.EXPO_PUBLIC_STUDIO_URL = declared;
  });

  it('offers the public address, not the studio one', async () => {
    await render(<ShareAction flightId={FLIGHT} sheet={sheet} />);
    fireEvent.press(screen.getByText(es.share.action));
    await waitFor(() => expect(offered).toHaveLength(1));
    expect(offered[0]).toEqual({
      url: 'https://aerset.test/p/vuelo/tok-new',
      message: es.share.message,
      title: es.share.dialogTitle,
    });
  });

  it('re-offers the link this phone already minted rather than making a second one', async () => {
    mockShares = [share({ id: 'share-live' })];
    mockStore[SHARE_TOKENS_KEY] = JSON.stringify([
      { shareId: 'share-live', flightId: FLIGHT, token: 'tok-live', at: '2026-09-08T10:00:00Z' },
    ]);
    await render(<ShareAction flightId={FLIGHT} sheet={sheet} />);
    fireEvent.press(screen.getByText(es.share.action));
    await waitFor(() => expect(offered).toHaveLength(1));
    expect(offered[0]?.url).toBe('https://aerset.test/p/vuelo/tok-live');
    expect(mockCalls.filter((call) => call.method === 'POST')).toHaveLength(0);
  });

  it('shows the API own sentence instead of ours when it refuses', async () => {
    mockCreateFails = { detail: 'Este vuelo no guarda telemetría.' };
    await render(<ShareAction flightId={FLIGHT} sheet={sheet} />);
    fireEvent.press(screen.getByText(es.share.action));
    await waitFor(() => expect(screen.getByText('Este vuelo no guarda telemetría.')).toBeTruthy());
    expect(offered).toHaveLength(0);
  });

  it('refuses to hand over a path with no host', async () => {
    delete process.env.EXPO_PUBLIC_STUDIO_URL;
    mockCreated = share({ id: 'share-new', token: 'tok-new', url: null });
    await render(<ShareAction flightId={FLIGHT} sheet={sheet} />);
    fireEvent.press(screen.getByText(es.share.action));
    await waitFor(() => expect(screen.getByText(es.replay.noBase)).toBeTruthy());
    expect(offered).toHaveLength(0);
  });
});
