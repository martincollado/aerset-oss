// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, renderHook, waitFor } from '@testing-library/react-native';
import { AppState, type AppStateStatus } from 'react-native';
import type { AersetClient } from '@/api/client';
import { CLOSE, type SocketEnvironment, type SocketLike } from './core';
import { useLiveSocket } from './useLiveSocket';

/**
 * «Rodando»'s live socket on the phone (ADR-059), with the world replaced: the ticket
 * goes through the typed client, the socket opens on this API's host, its `hello`
 * reaches the screen, and iOS's background closes it — on the way back the socket is
 * opened again and its `hello` is the resync.
 */

jest.mock('./api', () => ({
  socketTicket: jest.fn(async () => ({
    ok: true,
    data: { ticket: 't-1', path: '/v1/live/socket', heartbeat_s: 25 },
  })),
}));

class FakeSocket implements SocketLike {
  readyState = 0;
  sent: Record<string, unknown>[] = [];
  closed: number | null = null;
  onopen: ((ev: unknown) => unknown) | null = null;
  onmessage: ((ev: { data: unknown }) => unknown) | null = null;
  onclose: ((ev: { code?: number; reason?: string }) => unknown) | null = null;
  onerror: ((ev: unknown) => unknown) | null = null;
  readonly url: string;
  constructor(url: string) {
    this.url = url;
  }
  send(data: string) {
    this.sent.push(JSON.parse(data));
  }
  close(code?: number) {
    this.closed = code ?? 1000;
  }
}

function world() {
  const sockets: FakeSocket[] = [];
  const env: SocketEnvironment = {
    open: (url) => {
      const s = new FakeSocket(url);
      sockets.push(s);
      return s;
    },
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    clearTimeout: (h) => clearTimeout(h as ReturnType<typeof setTimeout>),
    now: () => Date.now(),
    random: () => 0.5,
  };
  return { env, sockets };
}

let appStateListener: ((s: AppStateStatus) => void) | null = null;
beforeEach(() => {
  appStateListener = null;
  jest.spyOn(AppState, 'addEventListener').mockImplementation((_type, cb) => {
    appStateListener = cb as (s: AppStateStatus) => void;
    return { remove: () => undefined } as ReturnType<typeof AppState.addEventListener>;
  });
});
afterEach(() => jest.restoreAllMocks());

const HELLO = {
  type: 'hello',
  protocol: 'aerset.live.v1',
  connection_id: 'c-1',
  shoot_id: 'sh-1',
  server_time: '2026-10-02T08:00:00Z',
  heartbeat_s: 25,
  session: null,
  ended: null,
  checklist: { phases: [], sentence: '', total: 0, ticked: 0 },
  tower: {
    type: 'tower',
    session_id: null,
    open: false,
    live: false,
    messages: [],
    transcripts: [],
    presence: [],
    transcribes: null,
    transcription_reason: null,
  },
  videos: { type: 'videos', session_id: null, videos: [] },
  live: null,
  traffic: null,
  watchers: [
    {
      user_name: 'Martín',
      device: 'phone',
      crew_role: 'pilot',
      me: true,
      this_device: true,
      visible: true,
      since: '2026-10-02T08:00:00Z',
    },
  ],
};

function handlers() {
  return {
    hello: jest.fn(),
    session: jest.fn(),
    checklist: jest.fn(),
    tower: jest.fn(),
    videos: jest.fn(),
    feed: jest.fn(),
    presence: jest.fn(),
  };
}

describe('the live socket on the phone', () => {
  it('opens on the API host with a ticket, authenticates and hands the hello over', async () => {
    const w = world();
    const on = handlers();
    const { result, unmount } = await renderHook(() =>
      useLiveSocket({
        client: {} as AersetClient,
        shootId: 'sh-1',
        device: 'tablet',
        enabled: true,
        auth: () => ({ session_id: null, tower_after: null }),
        on,
        environment: w.env,
      }),
    );
    await waitFor(() => expect(w.sockets).toHaveLength(1));
    const socket = w.sockets[0] as FakeSocket;
    expect(socket.url).toBe('ws://localhost:8000/v1/live/socket');
    await act(async () => socket.onopen?.({}));
    expect(socket.sent[0]).toMatchObject({ type: 'auth', ticket: 't-1', device: 'tablet' });
    await act(async () => socket.onmessage?.({ data: JSON.stringify(HELLO) }));
    expect(result.current.state).toBe('open');
    expect(result.current.watchers).toHaveLength(1);
    expect(on.hello).toHaveBeenCalledTimes(1);
    await act(async () =>
      socket.onmessage?.({ data: JSON.stringify({ type: 'session', session: null, ended: null }) }),
    );
    expect(on.session).toHaveBeenCalledTimes(1);
    await act(async () => unmount());
    expect(socket.closed).toBe(CLOSE.NORMAL);
  });

  it('the background closes it; the foreground opens a new one (the hello resyncs)', async () => {
    const w = world();
    const { result, unmount } = await renderHook(() =>
      useLiveSocket({
        client: {} as AersetClient,
        shootId: 'sh-1',
        device: 'phone',
        enabled: true,
        auth: () => ({}),
        on: handlers(),
        environment: w.env,
      }),
    );
    await waitFor(() => expect(w.sockets).toHaveLength(1));
    await act(async () => w.sockets[0]?.onopen?.({}));
    await act(async () => w.sockets[0]?.onmessage?.({ data: JSON.stringify(HELLO) }));
    expect(result.current.state).toBe('open');
    await act(async () => appStateListener?.('background'));
    expect(w.sockets[0]?.closed).toBe(CLOSE.NORMAL);
    expect(result.current.state).toBe('closed');
    await act(async () => appStateListener?.('active'));
    await waitFor(() => expect(w.sockets).toHaveLength(2));
    await act(async () => unmount());
  });

  it('nothing opens while it is not enabled (a frozen fixture, the switch off)', async () => {
    const w = world();
    const { result, unmount } = await renderHook(() =>
      useLiveSocket({
        client: {} as AersetClient,
        shootId: 'sh-1',
        device: 'phone',
        enabled: false,
        auth: () => ({}),
        on: handlers(),
        environment: w.env,
      }),
    );
    await act(async () => undefined);
    expect(w.sockets).toHaveLength(0);
    expect(result.current.state).toBe('closed');
    await act(async () => unmount());
  });
});
