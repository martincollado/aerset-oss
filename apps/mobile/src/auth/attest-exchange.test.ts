// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The link, with a proof of the device attached — carril C1, the FLOW.
 *
 * `attest.test.ts` next door is about what this handset can do; this file is
 * about the two round trips `renew.exchange` makes because of it, and about the
 * one property that matters more than any of them: **every failure falls through
 * to the plain body.** A phone that refused to link locally because it could not
 * attest would be this module guessing a policy it cannot read
 * (`APP_ATTEST_REQUIRED`), and guessing it in the direction that makes a handset
 * unlinkable.
 *
 * The attestor arrives as a dependency, so nothing native is loaded here — the
 * same split `renew.ts` already has for the clock and the storage, and the
 * reason that file lives outside `SessionProvider` at all.
 */

import { createRenewal } from './renew';

const PAIR = {
  token_id: 'tok-1',
  access_token: 'aea_new',
  refresh_token: 'aer_new',
  expires_in: 300,
};

function json(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as unknown as Response;
}

type Call = { url: string; body: Record<string, unknown> };

/** The nth call, asserted to exist — `noUncheckedIndexedAccess` is on here. */
function nth(calls: Call[], index: number): Call {
  const call = calls[index];
  if (!call) throw new Error(`expected at least ${index + 1} calls, got ${calls.length}`);
  return call;
}

function harness(
  responses: (call: Call) => Response | Promise<Response>,
  attest?: (challenge: string) => Promise<{ keyId: string; attestation: string } | null>,
) {
  const calls: Call[] = [];
  const fetcher = jest.fn(async (url: string, init?: RequestInit) => {
    const call = { url, body: JSON.parse(String(init?.body ?? '{}')) };
    calls.push(call);
    return responses(call);
  }) as unknown as typeof fetch;
  const renewal = createRenewal({
    baseUrl: 'http://api.test',
    write: async () => undefined,
    onUnlinked: () => undefined,
    fetch: fetcher,
    now: () => 1_000,
    attest: attest ?? (async () => null),
  });
  return { renewal, calls };
}

describe('an attested link', () => {
  it('asks for a nonce, attests against it, and sends both halves', async () => {
    const { renewal, calls } = harness(
      (call) =>
        call.url.endsWith('/v1/link/challenge')
          ? json({ challenge: 'llq_nonce', expires_in: 300, required: true })
          : json(PAIR),
      async (challenge) => ({ keyId: `key-for-${challenge}`, attestation: 'BASE64' }),
    );

    const outcome = await renewal.exchange('aec_abc');

    expect(outcome.ok).toBe(true);
    expect(calls.map((c) => c.url)).toEqual([
      'http://api.test/v1/link/challenge',
      'http://api.test/v1/link/exchange',
    ]);
    expect(nth(calls, 1).body).toEqual({
      code: 'aec_abc',
      key_id: 'key-for-llq_nonce',
      attestation: 'BASE64',
    });
  });

  it('attests against the nonce the STUDIO issued and never one of its own', async () => {
    // The whole point of the first round trip. A challenge the phone chose would
    // let a captured attestation be replayed against any code.
    const seen: string[] = [];
    const { renewal } = harness(
      (call) =>
        call.url.endsWith('/v1/link/challenge')
          ? json({ challenge: 'llq_from-the-studio', expires_in: 300, required: true })
          : json(PAIR),
      async (challenge) => {
        seen.push(challenge);
        return { keyId: 'k', attestation: 'a' };
      },
    );
    await renewal.exchange('aec_abc');
    expect(seen).toEqual(['llq_from-the-studio']);
  });

  it('never sends the challenge back: what the phone holds is Apple’s answer', async () => {
    const { renewal, calls } = harness(
      (call) =>
        call.url.endsWith('/v1/link/challenge')
          ? json({ challenge: 'llq_nonce', expires_in: 300, required: true })
          : json(PAIR),
      async () => ({ keyId: 'k', attestation: 'a' }),
    );
    await renewal.exchange('aec_abc');
    expect(nth(calls, 1).body).not.toHaveProperty('challenge');
    // And no client data hash either: the server derives it from the challenge
    // it issued, so one arriving from here would be the verifier's expected
    // value coming from the thing being verified.
    expect(nth(calls, 1).body).not.toHaveProperty('client_data_hash');
  });
});

describe('everything that cannot attest falls through to the plain body', () => {
  it('sends only the code when this handset has no App Attest', async () => {
    const { renewal, calls } = harness(
      (call) =>
        call.url.endsWith('/v1/link/challenge')
          ? json({ challenge: 'llq_nonce', expires_in: 300, required: false })
          : json(PAIR),
      async () => null,
    );

    const outcome = await renewal.exchange('aec_abc');

    expect(outcome.ok).toBe(true);
    expect(nth(calls, 1).body).toEqual({ code: 'aec_abc' });
  });

  it('links anyway when the challenge route cannot be reached', async () => {
    // A studio running a build with no `/v1/link/challenge` is exactly this
    // case, and it must keep linking phones.
    const { renewal, calls } = harness((call) =>
      call.url.endsWith('/v1/link/challenge') ? json({ detail: 'nope' }, 404) : json(PAIR),
    );

    expect((await renewal.exchange('aec_abc')).ok).toBe(true);
    expect(nth(calls, 1).body).toEqual({ code: 'aec_abc' });
  });

  it('links anyway when the challenge request REJECTS', async () => {
    const calls: string[] = [];
    const fetcher = jest.fn(async (url: string, init?: RequestInit) => {
      calls.push(url);
      if (url.endsWith('/v1/link/challenge')) throw new TypeError('Network request failed');
      void init;
      return json(PAIR);
    }) as unknown as typeof fetch;
    const renewal = createRenewal({
      baseUrl: 'http://api.test',
      write: async () => undefined,
      onUnlinked: () => undefined,
      fetch: fetcher,
      now: () => 1_000,
      attest: async () => ({ keyId: 'k', attestation: 'a' }),
    });

    expect((await renewal.exchange('aec_abc')).ok).toBe(true);
    expect(calls).toEqual([
      'http://api.test/v1/link/challenge',
      'http://api.test/v1/link/exchange',
    ]);
  });

  it('links anyway when the challenge answer carries no challenge', async () => {
    const { renewal, calls } = harness(
      (call) => (call.url.endsWith('/v1/link/challenge') ? json({ required: true }) : json(PAIR)),
      async () => ({ keyId: 'k', attestation: 'a' }),
    );
    expect((await renewal.exchange('aec_abc')).ok).toBe(true);
    expect(nth(calls, 1).body).toEqual({ code: 'aec_abc' });
  });
});

describe('the studio is the one that refuses', () => {
  it('passes a 403 through with its sentence, and keeps no credential', async () => {
    const { renewal } = harness((call) =>
      call.url.endsWith('/v1/link/challenge')
        ? json({ challenge: 'llq_nonce', expires_in: 300, required: true })
        : json({ detail: 'Este estudio solo enlaza teléfonos…' }, 403),
    );

    const outcome = await renewal.exchange('aec_abc');

    expect(outcome).toEqual({
      ok: false,
      status: 403,
      detail: 'Este estudio solo enlaza teléfonos…',
    });
    expect(renewal.current()).toBeNull();
  });
});
