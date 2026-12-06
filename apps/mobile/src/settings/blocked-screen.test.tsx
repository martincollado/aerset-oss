// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import type { components } from '@/api/schema';
import { es } from '@/i18n/es';
import BlockedScreen from '../../app/blocked';

/**
 * «USUARIOS BLOQUEADOS», driven — the half of guideline 1.2 that UNDOES a block.
 *
 * What this pins is the two things that would be wrong without failing: that
 * «Desbloquear» reaches `DELETE /v1/spots/blocks/{block_id}` with the row's own
 * id (the list is nobody else's to enumerate, so the id is the only referent
 * there is), and that a row with no public name is drawn as a STATE rather than
 * as a dash — on this screen somebody with their page switched off is the
 * ordinary case, because the block's whole point is that their profile has
 * stopped being visible to the person reading this list.
 *
 * The rows are typed off the GENERATED client and never cast: a field renamed in
 * `routes/spots.py` fails here instead of painting a blank line.
 */
type Block = components['schemas']['BlockOut'];

const mockCalls: { verb: string; path: string; init?: unknown }[] = [];
let mockRows: Block[] = [];
let mockListFails = false;
let mockDeleteFails = false;

const mockClient = {
  GET: async (path: string, init?: unknown) => {
    mockCalls.push({ verb: 'GET', path, init });
    if (mockListFails) {
      return { error: { detail: 'Nada que hacer aquí.' }, response: { status: 403 } };
    }
    return { data: { items: mockRows }, response: { status: 200 } };
  },
  DELETE: async (path: string, init?: unknown) => {
    mockCalls.push({ verb: 'DELETE', path, init });
    if (mockDeleteFails) {
      return { error: { detail: 'No se ha podido.' }, response: { status: 500 } };
    }
    // Idempotent, and the screen re-reads rather than splicing: the route is the
    // authority on what is left.
    mockRows = [];
    return { response: { status: 204 } };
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
    studio: 'Cierzo Films',
    role: 'owner',
  },
};

jest.mock('expo-router', () => ({
  // no navigator here: the header draws no way back (src/nav/back.ts)
  useSegments: () => [],
  useRouter: () => ({ push: jest.fn(), back: jest.fn() }),
  Redirect: () => null,
  useFocusEffect: (effect: () => void) => {
    const { useEffect } = require('react');
    useEffect(effect, [effect]);
  },
}));
jest.mock('@/session/SessionProvider', () => ({
  useSession: () => mockSession,
  useOptionalSession: () => null,
}));

function block(over: Partial<Block> = {}): Block {
  return {
    id: '0f4d3a2b-0000-4000-8000-000000000001',
    handle: 'ana',
    name: 'Ana Ruiz',
    created_at: '2026-09-11T10:00:00Z',
    ...over,
  };
}

describe('usuarios bloqueados', () => {
  beforeEach(() => {
    mockCalls.length = 0;
    mockListFails = false;
    mockDeleteFails = false;
    mockRows = [block()];
  });

  it('reads the private list and names everybody on it', async () => {
    await render(<BlockedScreen />);
    await waitFor(() => expect(screen.getByText('Ana Ruiz')).toBeTruthy());
    expect(mockCalls.some((call) => call.path === '/v1/spots/blocks')).toBe(true);
    // The date the block was made, which is the only thing a row has to place it.
    expect(screen.getByText(/bloqueado el/i)).toBeTruthy();
    // And the two facts nobody can see from the screen: it is private, and the
    // person on it was not told.
    expect(screen.getByText(es.blocked.explained)).toBeTruthy();
  });

  it('draws a row with no public name as a STATE, not as a dash', async () => {
    // Somebody with their page switched off can be blocked, and undoing it must
    // not require them to have one — which is why `BlockOut` leads with an id.
    mockRows = [block({ name: null, handle: null })];
    await render(<BlockedScreen />);
    await waitFor(() => expect(screen.getByText(es.blocked.unnamed)).toBeTruthy());
    expect(screen.queryByText('—')).toBeNull();
    expect(screen.getByText(es.blocked.unblock)).toBeTruthy();
  });

  it('unblocks by the row’s OWN id and then re-reads the list', async () => {
    await render(<BlockedScreen />);
    await waitFor(() => expect(screen.getByText('Ana Ruiz')).toBeTruthy());

    fireEvent.press(screen.getByText(es.blocked.unblock));
    await waitFor(() => expect(mockCalls.some((call) => call.verb === 'DELETE')).toBe(true));
    const sent = mockCalls.find((call) => call.verb === 'DELETE');
    expect(sent?.path).toBe('/v1/spots/blocks/{block_id}');
    expect(sent?.init).toMatchObject({
      params: { path: { block_id: '0f4d3a2b-0000-4000-8000-000000000001' } },
    });
    // What comes back is said; nothing is said about the other person.
    await waitFor(() => expect(screen.getByText(es.blocked.unblocked)).toBeTruthy());
    // Re-read and not spliced: the list is empty because the ROUTE says so.
    expect(screen.getByText(es.blocked.empty)).toBeTruthy();
  });

  it('says an empty list is an answer, and where a block is made', async () => {
    mockRows = [];
    await render(<BlockedScreen />);
    await waitFor(() => expect(screen.getByText(es.blocked.empty)).toBeTruthy());
    expect(screen.getByText(es.blocked.emptyBody)).toBeTruthy();
  });

  it('turns a refused read into a notice with the way back', async () => {
    mockListFails = true;
    await render(<BlockedScreen />);
    await waitFor(() => expect(screen.getByText('Nada que hacer aquí.')).toBeTruthy());
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('keeps the row when the unblock is refused, and says so', async () => {
    mockDeleteFails = true;
    await render(<BlockedScreen />);
    await waitFor(() => expect(screen.getByText('Ana Ruiz')).toBeTruthy());

    fireEvent.press(screen.getByText(es.blocked.unblock));
    await waitFor(() => expect(screen.getByText('No se ha podido.')).toBeTruthy());
    // Still blocked, because the route said no.
    expect(screen.getByText('Ana Ruiz')).toBeTruthy();
  });
});
