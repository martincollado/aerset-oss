// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The rotation is SIGNED — carril C2, the half that runs on the handset.
 *
 * `attest-exchange.test.ts` next door pins the link; this file pins the five
 * decisions of `rotate`, and the first of them is the one that decides whether
 * this carril logs people out:
 *
 * 1. **A signature that cannot be made is NOT a rotation to attempt.** The studio
 *    reads an attested family rotating without a signature as a copied credential
 *    and revokes the whole family, so sending the plain body would be the app
 *    asking to be unlinked over a Secure Enclave that said no once. `network`, the
 *    credential untouched — which is §2.13's rule one level down.
 * 2. **What is signed is the refresh token being SPENT**, never the one about to
 *    arrive: the server derives the hash from the field of the request it is
 *    already looking the row up by.
 * 3. **The key id survives every rotation.** The API never sends it back, so a
 *    rotation that dropped it would turn an attested family into one that cannot
 *    sign its next rotation, i.e. a phone that revokes itself five minutes later.
 * 4. **An unattested family sends nothing**, which is every phone in the field.
 * 5. **The single flight still holds**, and with it the rule it protects: two
 *    rotations of one refresh token is what the server reads as a copy.
 *
 * The signer arrives as a dependency, so nothing native is loaded here — the same
 * split `renew.ts` already has for the clock, the storage and the attestor.
 */

import { createRenewal } from './renew';
import type { Stored } from './storage';

const PAIR = {
  token_id: 'tok-1',
  access_token: 'aea_new',
  refresh_token: 'aer_new',
  expires_in: 300,
};

/** An ATTESTED family: the key id is what says so, and the phone is the only holder. */
const ATTESTED: Stored = {
  token: 'aea_held',
  tokenId: 'tok-1',
  refreshToken: 'aer_held',
  expiresAt: 0,
  attestKeyId: 'key-from-the-link',
};

/** Everything linked before the first native build, and every simulator. */
const UNATTESTED: Stored = {
  token: 'aea_held',
  tokenId: 'tok-1',
  refreshToken: 'aer_held',
  expiresAt: 0,
  attestKeyId: null,
};

const LEGACY: Stored = { token: 'aex_de-siempre', tokenId: 'tok-0' };

type Signature = { keyId: string; clientData: string };

function harness(
  options: {
    body?: unknown;
    status?: number;
    sign?: (keyId: string, clientData: string) => Promise<string | null>;
  } = {},
) {
  const calls: { url: string; body: Record<string, unknown> }[] = [];
  const signed: Signature[] = [];
  const written: Stored[] = [];
  const unlinked = jest.fn();
  const fetcher = jest.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, body: JSON.parse(String(init?.body ?? '{}')) });
    const status = options.status ?? 200;
    return {
      ok: status >= 200 && status < 300,
      status,
      json: async () => options.body ?? PAIR,
    } as unknown as Response;
  }) as unknown as typeof fetch;
  const renewal = createRenewal({
    baseUrl: 'http://api.test',
    write: async (credential) => {
      written.push(credential);
    },
    onUnlinked: unlinked,
    fetch: fetcher,
    now: () => 1_000,
    attest: async () => null,
    signRotation: async (keyId, clientData) => {
      signed.push({ keyId, clientData });
      return options.sign ? options.sign(keyId, clientData) : 'BASE64-ASSERTION';
    },
  });
  return { renewal, calls, signed, written, unlinked };
}

describe('an attested family signs its rotations', () => {
  it('signs the refresh token it is SPENDING, with the key the link produced', async () => {
    const { renewal, calls, signed } = harness();
    renewal.adopt(ATTESTED);

    expect(await renewal.renew()).toBe('renewed');

    expect(signed).toEqual([{ keyId: 'key-from-the-link', clientData: 'aer_held' }]);
    expect(calls).toHaveLength(1);
    expect(calls[0]?.body).toEqual({ refresh_token: 'aer_held', assertion: 'BASE64-ASSERTION' });
  });

  it('never signs the token it is about to RECEIVE', async () => {
    // The binding the server checks is against the `refresh_token` field of the
    // very request it is answering. A signature over the new token could not be
    // made anyway — the phone does not know it yet — and asserting it keeps the
    // direction from being reversed by a refactor.
    const { renewal, signed } = harness();
    renewal.adopt(ATTESTED);
    await renewal.renew();
    expect(signed.map((s) => s.clientData)).not.toContain(PAIR.refresh_token);
  });

  it('carries the key id across the rotation, so the NEXT one can sign too', async () => {
    const { renewal, written, signed } = harness();
    renewal.adopt(ATTESTED);

    await renewal.renew();
    expect(written).toHaveLength(1);
    expect(written[0]?.attestKeyId).toBe('key-from-the-link');

    // And the credential the module now holds can sign again, with the token that
    // just arrived. Dropping the key id here is a phone that revokes itself five
    // minutes later, which is why this is asserted through a SECOND rotation.
    expect(await renewal.renew({ force: true })).toBe('renewed');
    expect(signed).toEqual([
      { keyId: 'key-from-the-link', clientData: 'aer_held' },
      { keyId: 'key-from-the-link', clientData: 'aer_new' },
    ]);
  });
});

describe('a signature that cannot be made is not a rotation to attempt', () => {
  it('answers `network` and makes NO request at all', async () => {
    const { renewal, calls, written, unlinked } = harness({ sign: async () => null });
    renewal.adopt(ATTESTED);

    expect(await renewal.renew()).toBe('network');

    // **Zero requests**, which is the whole decision: the studio's answer to an
    // attested family rotating unsigned is to revoke the family, so the app must
    // not volunteer for it over a Secure Enclave that said no once.
    expect(calls).toEqual([]);
    expect(written).toEqual([]);
    expect(unlinked).not.toHaveBeenCalled();
  });

  it('leaves the credential exactly where it was, so the next renewal can try again', async () => {
    const attempts: string[] = [];
    const { renewal, calls } = harness({
      sign: async (_keyId, clientData) => {
        attempts.push(clientData);
        return attempts.length === 1 ? null : 'BASE64-ASSERTION';
      },
    });
    renewal.adopt(ATTESTED);

    expect(await renewal.renew()).toBe('network');
    expect(renewal.current()).toEqual(ATTESTED);
    // A transient refusal costs a delay and not a logout: the same token is still
    // there to be spent when the enclave answers.
    expect(await renewal.renew()).toBe('renewed');
    expect(attempts).toEqual(['aer_held', 'aer_held']);
    expect(calls).toHaveLength(1);
  });

  it('does not unlink, because a LOCAL failure is not a verdict on a credential', async () => {
    const { renewal, unlinked } = harness({ sign: async () => null });
    renewal.adopt(ATTESTED);
    await renewal.renew({ force: true });
    expect(unlinked).not.toHaveBeenCalled();
  });
});

describe('everything that never attested rotates exactly as it did', () => {
  it('sends no assertion field at all for an unattested family', async () => {
    const { renewal, calls, signed } = harness();
    renewal.adopt(UNATTESTED);

    expect(await renewal.renew()).toBe('renewed');
    expect(signed).toEqual([]);
    expect(calls[0]?.body).toEqual({ refresh_token: 'aer_held' });
  });

  it('asks a LEGACY credential for nothing, because it has nothing to renew', async () => {
    const { renewal, calls, signed } = harness();
    renewal.adopt(LEGACY);
    expect(await renewal.renew({ force: true })).toBe('nothing-to-renew');
    expect(calls).toEqual([]);
    expect(signed).toEqual([]);
  });
});

describe('the single flight survives the signature', () => {
  it('turns four simultaneous renewals into ONE signature and ONE request', async () => {
    // The rule this protects is not performance: two rotations of one refresh token
    // is exactly what the server reads as a copied credential, so a lock that went
    // missing here would make the app revoke its own family on the first screen
    // that fires four calls together. The signature is inside the flight.
    const { renewal, calls, signed } = harness();
    renewal.adopt(ATTESTED);

    const outcomes = await Promise.all([
      renewal.renew(),
      renewal.renew(),
      renewal.renew(),
      renewal.renew(),
    ]);

    expect(outcomes).toEqual(['renewed', 'renewed', 'renewed', 'renewed']);
    expect(calls).toHaveLength(1);
    expect(signed).toHaveLength(1);
  });

  it('shares the flight even when the signature is what fails', async () => {
    const { renewal, calls, signed } = harness({ sign: async () => null });
    renewal.adopt(ATTESTED);

    const outcomes = await Promise.all([renewal.renew(), renewal.renew(), renewal.renew()]);

    expect(outcomes).toEqual(['network', 'network', 'network']);
    expect(signed).toHaveLength(1);
    expect(calls).toEqual([]);
  });
});

describe('the studio still decides, and the 401 still unlinks', () => {
  it('unlinks when the studio refuses a SIGNED rotation', async () => {
    // What this is: the counter did not advance, or the family was revoked while
    // the phone was asleep. The app cannot tell them apart and does not try — the
    // only action that helps in either is to link again.
    const { renewal, unlinked } = harness({ status: 401, body: { detail: 'no' } });
    renewal.adopt(ATTESTED);

    expect(await renewal.renew()).toBe('unlinked');
    expect(unlinked).toHaveBeenCalledTimes(1);
  });

  it('does NOT unlink on a 500, signature or no signature', async () => {
    const { renewal, unlinked } = harness({ status: 500 });
    renewal.adopt(ATTESTED);
    expect(await renewal.renew()).toBe('network');
    expect(unlinked).not.toHaveBeenCalled();
  });
});

describe('the link is where the key id is learnt', () => {
  function linkHarness(attested: { keyId: string; attestation: string } | null) {
    const calls: { url: string; body: Record<string, unknown> }[] = [];
    const fetcher = jest.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, body: JSON.parse(String(init?.body ?? '{}')) });
      const body = url.endsWith('/v1/link/challenge')
        ? { challenge: 'llq_nonce', expires_in: 300, required: true }
        : PAIR;
      return { ok: true, status: 200, json: async () => body } as unknown as Response;
    }) as unknown as typeof fetch;
    const renewal = createRenewal({
      baseUrl: 'http://api.test',
      write: async () => undefined,
      onUnlinked: () => undefined,
      fetch: fetcher,
      now: () => 1_000,
      attest: async () => attested,
    });
    return { renewal, calls };
  }

  it('files the key id with the credential when the device attested', async () => {
    const { renewal } = linkHarness({ keyId: 'key-1', attestation: 'BASE64' });
    const outcome = await renewal.exchange('aec_abc');
    expect(outcome.ok && outcome.credential.attestKeyId).toBe('key-1');
  });

  it('files NOTHING when the device could not attest, which is a simulator', async () => {
    const { renewal } = linkHarness(null);
    const outcome = await renewal.exchange('aec_abc');
    expect(outcome.ok && outcome.credential.attestKeyId).toBeNull();
  });

  it('files nothing for a LEGACY credential traded in for a pair', async () => {
    // Rule (b) of B5. A `aex_` never attested, so the pair it becomes has no key to
    // sign with — and the row it rewrites has no attestation either, so the studio
    // asks it for none.
    const { renewal } = linkHarness({ keyId: 'key-1', attestation: 'BASE64' });
    const outcome = await renewal.upgrade('aex_de-siempre');
    expect(outcome.ok && outcome.credential.attestKeyId).toBeNull();
  });
});
