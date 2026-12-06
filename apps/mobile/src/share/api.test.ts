// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AersetClient } from '@/api/client';
import { createShare, ensureShare, loadShares, revokeShare, SHARE_DAYS } from './api';
import type { Share } from './model';
import { readRemembered, SHARE_TOKENS_KEY, type ShareStorage } from './store';

/**
 * REUSE OR MINT, and the contract is what makes the question interesting.
 *
 * `GET …/shares` answers `token: null` on every row but the one just created, so
 * «the link this flight already has» is only answerable for the links THIS phone
 * minted. Every case below is that sentence from one side or the other.
 */

const FLIGHT = '03394021-5995-41a5-a752-140b0057a9d7';
const NOW = new Date('2026-09-10T12:00:00Z');

function share(over: Partial<Share> = {}): Share {
  return {
    id: 'share-1',
    flight_id: FLIGHT,
    created_at: '2026-09-08T10:00:00+00:00',
    expires_at: '2026-09-15T10:00:00+00:00',
    includes_pilot: false,
    includes_photos: false,
    revoked_at: null,
    token: null,
    url: null,
    ...over,
  } as Share;
}

function memory(seed: string | null = null): ShareStorage & { value: string | null } {
  const box = {
    value: seed,
    read: async (key: string) => (key === SHARE_TOKENS_KEY ? box.value : null),
    write: async (key: string, value: string) => {
      if (key === SHARE_TOKENS_KEY) box.value = value;
    },
  };
  return box;
}

type Call = { method: string; path: string; init?: unknown };

function client(
  answers: {
    list?: { data?: Share[]; error?: unknown } | 'offline';
    create?: { data?: Share; error?: unknown } | 'offline';
    remove?: { data?: undefined; error?: unknown } | 'offline';
  },
  calls: Call[] = [],
): AersetClient {
  // A transport failure REJECTS out of `openapi-fetch` — it does not throw
  // synchronously — so the double rejects too. A double that threw on the call
  // itself would prove the code handles something `fetch` never does.
  const answer = (value: unknown) =>
    value === 'offline'
      ? Promise.reject(new TypeError('Network request failed'))
      : Promise.resolve(value);
  return {
    GET: (path: string, init?: unknown) => {
      calls.push({ method: 'GET', path, init });
      return answer(answers.list ?? { data: [] });
    },
    POST: (path: string, init?: unknown) => {
      calls.push({ method: 'POST', path, init });
      return answer(answers.create ?? { data: share({ token: 'tok-new' }) });
    },
    DELETE: (path: string, init?: unknown) => {
      calls.push({ method: 'DELETE', path, init });
      return answer(answers.remove ?? { data: undefined });
    },
  } as unknown as AersetClient;
}

describe('ensureShare', () => {
  it('re-offers the live link this phone still holds the token of', async () => {
    const live = share({ id: 'share-live' });
    const storage = memory(
      JSON.stringify([
        { shareId: 'share-live', flightId: FLIGHT, token: 'tok-live', at: '2026-09-08T10:00:00Z' },
      ]),
    );
    const calls: Call[] = [];
    const made = await ensureShare({
      client: client({ list: { data: [live] } }, calls),
      storage,
      flightId: FLIGHT,
      now: NOW,
    });

    expect(made).toMatchObject({ ok: true });
    if (!made.ok) throw new Error('unreachable');
    expect(made.value.created).toBe(false);
    expect(made.value.token).toBe('tok-live');
    // The whole point: nothing was minted.
    expect(calls.filter((call) => call.method === 'POST')).toHaveLength(0);
  });

  it('mints one when the live link was made elsewhere, because its token came back once', async () => {
    const elsewhere = share({ id: 'share-web' });
    const storage = memory();
    const calls: Call[] = [];
    const made = await ensureShare({
      client: client(
        {
          list: { data: [elsewhere] },
          create: {
            data: share({ id: 'share-new', token: 'tok-new', url: 'https://x/p/vuelo/tok-new' }),
          },
        },
        calls,
      ),
      storage,
      flightId: FLIGHT,
      now: NOW,
    });

    if (!made.ok) throw new Error('unreachable');
    expect(made.value.created).toBe(true);
    expect(made.value.token).toBe('tok-new');
    // And the phone writes it down, or it could not re-offer it next time.
    expect(await readRemembered(storage)).toEqual([
      { shareId: 'share-new', flightId: FLIGHT, token: 'tok-new', at: NOW.toISOString() },
    ]);
  });

  it('does not reuse a revoked or an expired link', async () => {
    const rows = [
      share({ id: 'dead', revoked_at: '2026-09-09T10:00:00+00:00' }),
      share({ id: 'old', expires_at: '2026-09-01T10:00:00+00:00' }),
    ];
    const storage = memory(
      JSON.stringify([
        { shareId: 'dead', flightId: FLIGHT, token: 'a', at: '2026-09-08T10:00:00Z' },
        { shareId: 'old', flightId: FLIGHT, token: 'b', at: '2026-09-08T10:00:00Z' },
      ]),
    );
    const made = await ensureShare({
      client: client({
        list: { data: rows },
        create: { data: share({ id: 'fresh', token: 'c' }) },
      }),
      storage,
      flightId: FLIGHT,
      now: NOW,
    });

    if (!made.ok) throw new Error('unreachable');
    expect(made.value.created).toBe(true);
  });

  it('asks for the API own window: the body carries the defaults and no form values', async () => {
    const calls: Call[] = [];
    await ensureShare({ client: client({}, calls), storage: memory(), flightId: FLIGHT, now: NOW });
    const post = calls.find((call) => call.method === 'POST');
    expect(post?.init).toMatchObject({
      params: { path: { flight_id: FLIGHT } },
      body: { expires_in_days: SHARE_DAYS, includes_pilot: false, includes_photos: false },
    });
  });

  it('prunes the tokens of rows the API no longer has, and keeps other flights', async () => {
    const storage = memory(
      JSON.stringify([
        { shareId: 'gone', flightId: FLIGHT, token: 'a', at: '2026-09-08T10:00:00Z' },
        { shareId: 'other', flightId: 'another-flight', token: 'b', at: '2026-09-08T10:00:00Z' },
      ]),
    );
    await ensureShare({
      client: client({ list: { data: [] }, create: { data: share({ id: 'fresh', token: 'c' }) } }),
      storage,
      flightId: FLIGHT,
      now: NOW,
    });
    const kept = await readRemembered(storage);
    expect(kept.map((row) => row.shareId).sort()).toEqual(['fresh', 'other']);
  });

  it('a transport failure is «no answer at all» and never a refusal', async () => {
    const made = await ensureShare({
      client: client({ list: 'offline' }),
      storage: memory(),
      flightId: FLIGHT,
      now: NOW,
    });
    expect(made).toEqual({ ok: false, offline: true, detail: null });
  });

  it('carries the API own refusal through, so «ya tienes cinco enlaces» survives', async () => {
    const detail = { detail: 'Ya tienes cinco enlaces vivos de este vuelo.' };
    const made = await ensureShare({
      client: client({ list: { data: [] }, create: { error: detail } }),
      storage: memory(),
      flightId: FLIGHT,
      now: NOW,
    });
    expect(made).toEqual({ ok: false, offline: false, detail });
  });

  it('a POST that came back without a token is a refusal, never a link of empty string', async () => {
    const made = await ensureShare({
      client: client({ list: { data: [] }, create: { data: share({ id: 'x', token: null }) } }),
      storage: memory(),
      flightId: FLIGHT,
      now: NOW,
    });
    expect(made.ok).toBe(false);
  });
});

describe('the three calls', () => {
  it('lists with the flight in the path and reads an absent body as empty', async () => {
    const calls: Call[] = [];
    const listed = await loadShares(client({ list: { data: undefined } }, calls), FLIGHT);
    expect(listed).toEqual({ ok: true, value: [] });
    expect(calls[0]).toMatchObject({
      method: 'GET',
      path: '/v1/flights/{flight_id}/shares',
      init: { params: { path: { flight_id: FLIGHT } } },
    });
  });

  it('revokes by the two ids and reads a 204 as done', async () => {
    const calls: Call[] = [];
    const done = await revokeShare(client({}, calls), FLIGHT, 'share-1');
    expect(done).toEqual({ ok: true, value: null });
    expect(calls[0]).toMatchObject({
      method: 'DELETE',
      path: '/v1/flights/{flight_id}/share/{share_id}',
      init: { params: { path: { flight_id: FLIGHT, share_id: 'share-1' } } },
    });
  });

  it('a revoke that could not be sent is offline and not a refusal', async () => {
    const done = await revokeShare(client({ remove: 'offline' }), FLIGHT, 'share-1');
    expect(done).toEqual({ ok: false, offline: true, detail: null });
  });

  it('createShare surfaces the refusal of a flight with no telemetry', async () => {
    const detail = { detail: 'Este vuelo no guarda telemetría.' };
    const made = await createShare(client({ create: { error: detail } }), FLIGHT);
    expect(made).toEqual({ ok: false, offline: false, detail });
  });
});
