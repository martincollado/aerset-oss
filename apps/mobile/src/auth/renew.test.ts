// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  createRenewal,
  credentialFrom,
  isRotating,
  RENEWAL_MARGIN_MS,
  renewalIsDue,
} from './renew';
import type { Stored } from './storage';

/**
 * The credential's renewal, pinned where it can be reached without a handset.
 *
 * Carril **B6** of `docs/decisiones/acceso-movil-dossier.md`. Four properties,
 * and the first one is not a performance detail — it is the difference between
 * renewing and logging yourself out:
 *
 * 1. **Four calls at once produce ONE HTTP request.** A refresh token is
 *    single-use, so two rotations of the same secret is exactly what the server
 *    reads as a COPIED credential (`app_rotate_extension_token`'s `reused`
 *    branch), and its answer is to revoke the whole family — the live head
 *    included. Without a shared flight the app would revoke itself on the first
 *    screen that fires three calls together.
 * 2. **Only a refused REFRESH unlinks.** §2.13, inherited and not re-decided:
 *    no line, a 5xx and a timeout are not a verdict on the credential.
 * 3. **A LEGACY credential renews nothing.** Rule (a) of B5: no refresh token
 *    and no expiry means there is no clock to consult.
 * 4. **The deadline is local**, computed from `expires_in` and the phone's own
 *    clock, because that is the clock it will be compared against.
 */

const PAIR = {
  token_id: 'fila-1',
  access_token: 'aea_nuevo',
  refresh_token: 'aer_nuevo',
  expires_in: 300,
};

/** A pair with ten minutes left on it, i.e. comfortably outside the margin. */
const ROTATING: Stored = {
  token: 'aea_viejo',
  tokenId: 'fila-1',
  refreshToken: 'aer_viejo',
  expiresAt: 600_000,
};

const LEGACY: Stored = { token: 'aex_de-siempre', tokenId: 'fila-0' };

function answering(status: number, body: unknown = PAIR) {
  return jest.fn(
    async () =>
      new Response(JSON.stringify(body), {
        status,
        headers: { 'content-type': 'application/json' },
      }),
  );
}

function renewalWith(fetcher: jest.Mock, now = () => 0) {
  const written: Stored[] = [];
  const unlinked = jest.fn();
  const renewal = createRenewal({
    baseUrl: 'http://api.test',
    write: async (credential) => {
      written.push(credential);
    },
    onUnlinked: unlinked,
    fetch: fetcher as unknown as typeof fetch,
    now,
  });
  return { renewal, written, unlinked };
}

describe('what a stored credential says about itself', () => {
  it('tells a rotating pair from a legacy credential without asking anybody', () => {
    expect(isRotating(ROTATING)).toBe(true);
    expect(isRotating(LEGACY)).toBe(false);
  });

  it('never calls a legacy credential due, because it has no clock', () => {
    expect(renewalIsDue(LEGACY, Number.MAX_SAFE_INTEGER)).toBe(false);
    expect(renewalIsDue(null, 0)).toBe(false);
  });

  it('calls a pair due inside the margin and not before', () => {
    const deadline = ROTATING.expiresAt as number;
    expect(renewalIsDue(ROTATING, deadline - RENEWAL_MARGIN_MS - 1)).toBe(false);
    expect(renewalIsDue(ROTATING, deadline - RENEWAL_MARGIN_MS)).toBe(true);
    expect(renewalIsDue(ROTATING, deadline + 1)).toBe(true);
  });

  it('calls a pair with NO deadline recorded due, which is the safe direction', () => {
    // One extra request against a phone that presents an expired token for ever
    // and reads the 401 as «the studio revoked me».
    expect(renewalIsDue({ ...ROTATING, expiresAt: null }, 0)).toBe(true);
  });

  it('turns the duration the API answered into a LOCAL deadline', () => {
    // `expires_in` and never an instant from the server: a handset with a skewed
    // clock would renew far too early or never at all.
    expect(
      credentialFrom({ tokenId: 'f', accessToken: 'a', refreshToken: 'r', expiresIn: 300 }, 1_000),
    ).toEqual({
      token: 'a',
      tokenId: 'f',
      refreshToken: 'r',
      expiresAt: 301_000,
      // Carril C2: `null` unless a link actually attested, which is what says
      // «this family signs nothing» to `rotate`.
      attestKeyId: null,
    });
  });
});

describe('the single flight', () => {
  it('turns four simultaneous renewals into ONE request', async () => {
    // THE ASSERTION OF THIS FILE. Two rotations of the same refresh token is
    // what the server reads as a copy, and it answers by revoking the family.
    const fetcher = answering(200);
    const { renewal, written } = renewalWith(fetcher);
    renewal.adopt({ ...ROTATING, expiresAt: 0 });

    const outcomes = await Promise.all([
      renewal.renew(),
      renewal.renew(),
      renewal.renew(),
      renewal.renew(),
    ]);

    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(outcomes).toEqual(['renewed', 'renewed', 'renewed', 'renewed']);
    expect(written).toHaveLength(1);
    expect(written[0]?.token).toBe('aea_nuevo');
  });

  it('lets a LATER renewal ask again once the first has landed', async () => {
    const fetcher = answering(200);
    const { renewal } = renewalWith(fetcher);
    renewal.adopt({ ...ROTATING, expiresAt: 0 });

    await renewal.renew();
    await renewal.renew({ force: true });
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it('does not ask at all while the deadline is comfortably away', async () => {
    const fetcher = answering(200);
    const { renewal } = renewalWith(fetcher, () => 0);
    renewal.adopt(ROTATING);

    expect(await renewal.renew()).toBe('not-due');
    expect(fetcher).not.toHaveBeenCalled();
  });

  it('asks anyway when FORCED, which is what a 401 does', async () => {
    // The deadline said there was time left and the server disagreed, so the
    // clock is not the thing to consult.
    const fetcher = answering(200);
    const { renewal } = renewalWith(fetcher, () => 0);
    renewal.adopt(ROTATING);

    expect(await renewal.renew({ force: true })).toBe('renewed');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});

describe('a credential is never adopted BACKWARDS', () => {
  /**
   * The owner's bug, measured on stg on 2026-09-13 and reproduced on the
   * simulator: ONE rotation answered 200 and four more presented the SPENT
   * refresh token, `refresh_refused reason=reused` each time, so the studio
   * revoked the whole family — head included — and the phone landed on the link
   * screen. Nothing had gone wrong in the flight: the rotation was undone by
   * somebody handing back the credential they had read before it happened.
   */

  it('ignores the credential a caller captured BEFORE the rotation', async () => {
    // THE ASSERTION OF THIS BLOCK. `stored` is what a cold start read from the
    // keychain; by the time it is handed back, its refresh token is spent.
    const stored: Stored = { ...ROTATING, expiresAt: 0 };
    const { renewal, written } = renewalWith(answering(200), () => 1_000);
    renewal.adopt(stored);

    expect(await renewal.renew()).toBe('renewed');
    expect(renewal.current()?.refreshToken).toBe('aer_nuevo');

    renewal.adopt(stored);

    expect(renewal.current()?.refreshToken).toBe('aer_nuevo');
    expect(renewal.current()?.token).toBe('aea_nuevo');
    // And the proof that the ignoring is what matters and not the bookkeeping:
    // the very next renewal spends the FRESH refresh, so the server never sees
    // the spent one twice.
    expect(written).toHaveLength(1);
  });

  it('does NOT rotate again after a stale adopt, because nothing is due', async () => {
    // The second half of the same fact, from the caller's side: with `held`
    // reverted the pre-flight read an expired deadline and asked for a rotation
    // the credential in hand did not need — which is where the second `reused`
    // came from.
    const stored: Stored = { ...ROTATING, expiresAt: 0 };
    const fetcher = answering(200);
    const { renewal } = renewalWith(fetcher, () => 1_000);
    renewal.adopt(stored);
    await renewal.renew();
    expect(fetcher).toHaveBeenCalledTimes(1);

    renewal.adopt(stored);

    expect(await renewal.renew()).toBe('not-due');
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('adopts a LATER credential of the same family, which is what a rotation is', async () => {
    // The guard may not be a lock: a fresher pair must still get in, or a
    // rotation performed anywhere else would be thrown away.
    const { renewal } = renewalWith(answering(200), () => 1_000);
    renewal.adopt(ROTATING);

    renewal.adopt({
      ...ROTATING,
      token: 'aea_mas_nuevo',
      refreshToken: 'aer_mas_nuevo',
      expiresAt: 900_000,
    });

    expect(renewal.current()?.refreshToken).toBe('aer_mas_nuevo');
  });

  it('adopts another ROW, because «older» cannot be asked across two families', async () => {
    // A fresh link mints a new credential whose deadline may well be earlier
    // than the one held — comparing them would refuse the link.
    const { renewal } = renewalWith(answering(200), () => 1_000);
    renewal.adopt(ROTATING);

    const another: Stored = {
      token: 'aea_otro',
      tokenId: 'fila-9',
      refreshToken: 'aer_otro',
      expiresAt: 1,
    };
    renewal.adopt(another);

    expect(renewal.current()?.tokenId).toBe('fila-9');
  });

  it('re-adopting the SAME credential is a no-op and not a regression', async () => {
    // The ordinary cold start: nothing was due, so nothing rotated, and the
    // routine hands back exactly what it read.
    const { renewal } = renewalWith(answering(200), () => 0);
    renewal.adopt(ROTATING);

    renewal.adopt({ ...ROTATING });

    expect(renewal.current()?.refreshToken).toBe('aer_viejo');
  });

  it('always forgets on `adopt(null)`, because that is what unlinking is', async () => {
    const { renewal } = renewalWith(answering(200), () => 0);
    renewal.adopt(ROTATING);

    renewal.adopt(null);

    expect(renewal.current()).toBeNull();
  });

  it('does not let the LEGACY credential come back over the pair it was traded for', async () => {
    // The row keeps its id for ever (migration 0120), so the pair minted by
    // `POST /v1/auth/upgrade` is the SAME family as the `aex_` it replaced. The
    // rule (b) exchange of B5 runs inside the cold start, so the routine around
    // it is still holding the legacy credential when it comes back — exactly the
    // shape that undid the rotation, one verb further along.
    const legacyOfThisRow: Stored = { token: 'aex_de-siempre', tokenId: 'fila-1' };
    const { renewal } = renewalWith(answering(200), () => 1_000);
    renewal.adopt(legacyOfThisRow);

    expect((await renewal.upgrade('aex_de-siempre')).ok).toBe(true);

    renewal.adopt(legacyOfThisRow);
    expect(renewal.current()?.refreshToken).toBe('aer_nuevo');
  });
});

describe('a 401 storm rotates ONCE', () => {
  it('turns four simultaneous forced renewals into ONE request', async () => {
    // Four screens each get a 401 and each asks for a forced renewal. Without
    // the shared flight that is four rotations of one refresh token, i.e. three
    // `reused` refusals and a revoked family — the same ending as a stale adopt,
    // reached from the other side.
    const fetcher = answering(200);
    const { renewal, written } = renewalWith(fetcher, () => 0);
    renewal.adopt(ROTATING);

    const outcomes = await Promise.all([
      renewal.renew({ force: true }),
      renewal.renew({ force: true }),
      renewal.renew({ force: true }),
      renewal.renew({ force: true }),
    ]);

    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(outcomes).toEqual(['renewed', 'renewed', 'renewed', 'renewed']);
    expect(written).toHaveLength(1);
  });

  it('unlinks ONCE when that single rotation is the one refused', async () => {
    const fetcher = answering(401, {});
    const { renewal, unlinked } = renewalWith(fetcher, () => 0);
    renewal.adopt(ROTATING);

    const outcomes = await Promise.all([
      renewal.renew({ force: true }),
      renewal.renew({ force: true }),
      renewal.renew({ force: true }),
      renewal.renew({ force: true }),
    ]);

    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(outcomes).toEqual(['unlinked', 'unlinked', 'unlinked', 'unlinked']);
    expect(unlinked).toHaveBeenCalledTimes(1);
  });
});

describe('what unlinks and what does not', () => {
  it('unlinks ONLY when the refresh itself is refused', async () => {
    const { renewal, unlinked } = renewalWith(answering(401, {}));
    renewal.adopt({ ...ROTATING, expiresAt: 0 });

    expect(await renewal.renew()).toBe('unlinked');
    expect(unlinked).toHaveBeenCalledTimes(1);
  });

  it('FORGETS the credential the studio refused, so the next 401 does not repeat it', async () => {
    // Four screens in flight when the family is revoked: the first 401 unlinks,
    // and the other three must not each present the dead refresh again. That
    // burst is what filled the studio's log while the phone was already on the
    // link screen.
    const fetcher = answering(401, {});
    const { renewal, unlinked } = renewalWith(fetcher, () => 0);
    renewal.adopt({ ...ROTATING, expiresAt: 0 });

    expect(await renewal.renew()).toBe('unlinked');
    expect(renewal.current()).toBeNull();

    expect(await renewal.renew({ force: true })).toBe('nothing-to-renew');
    expect(await renewal.renew({ force: true })).toBe('nothing-to-renew');
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(unlinked).toHaveBeenCalledTimes(1);
  });

  it('does NOT unlink with no line at all', async () => {
    // §2.13: the pilot with no coverage must not lose the checklist that exists
    // precisely for having no coverage.
    const fetcher = jest.fn(async () => {
      throw new Error('no line');
    });
    const { renewal, unlinked, written } = renewalWith(fetcher as unknown as jest.Mock);
    renewal.adopt({ ...ROTATING, expiresAt: 0 });

    expect(await renewal.renew()).toBe('network');
    expect(unlinked).not.toHaveBeenCalled();
    expect(written).toHaveLength(0);
    expect(renewal.current()?.token).toBe('aea_viejo');
  });

  it('does NOT unlink on a 500', async () => {
    const { renewal, unlinked } = renewalWith(answering(500, {}));
    renewal.adopt({ ...ROTATING, expiresAt: 0 });

    expect(await renewal.renew()).toBe('network');
    expect(unlinked).not.toHaveBeenCalled();
  });

  it('does NOT unlink a legacy credential, which has nothing to renew', async () => {
    const fetcher = answering(200);
    const { renewal, unlinked } = renewalWith(fetcher);
    renewal.adopt(LEGACY);

    expect(await renewal.renew({ force: true })).toBe('nothing-to-renew');
    expect(fetcher).not.toHaveBeenCalled();
    expect(unlinked).not.toHaveBeenCalled();
  });

  it('refuses to store half a credential from a 200 it does not recognise', async () => {
    // A phone that looks linked and cannot renew is worse than one that says it
    // could not renew.
    const { renewal, written } = renewalWith(answering(200, { access_token: 'aea_x' }));
    renewal.adopt({ ...ROTATING, expiresAt: 0 });

    expect(await renewal.renew()).toBe('network');
    expect(written).toHaveLength(0);
  });
});

describe('the three addresses it talks to', () => {
  it('exchanges the one-time code of the QR for a pair', async () => {
    const fetcher = answering(200);
    const { renewal } = renewalWith(fetcher, () => 1_000);

    const outcome = await renewal.exchange('aec_abc');
    expect(outcome.ok && outcome.credential).toEqual({
      token: 'aea_nuevo',
      tokenId: 'fila-1',
      refreshToken: 'aer_nuevo',
      expiresAt: 301_000,
      attestKeyId: null,
    });
    // **Since carril C1 the exchange is the SECOND call**: the first asks for the
    // attestation nonce, because Apple signs over a challenge the studio issued
    // and there is nothing to attest before that answer arrives. Here that first
    // call comes back without a `challenge` —this stub answers the same body to
    // everything— so the body falls through to the plain one, which is the whole
    // fallback and is pinned properly in `attest-exchange.test.ts`.
    const [challengeUrl] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(challengeUrl).toBe('http://api.test/v1/link/challenge');
    const [url, init] = fetcher.mock.calls[1] as unknown as [string, RequestInit];
    expect(url).toBe('http://api.test/v1/link/exchange');
    expect(JSON.parse(String(init.body))).toEqual({ code: 'aec_abc' });
  });

  it('carries the API\u2019s own sentence back when the code is refused', async () => {
    const { renewal } = renewalWith(answering(401, { detail: 'Ese enlace ya no vale.' }));
    const outcome = await renewal.exchange('aec_gastado');
    expect(outcome).toEqual({ ok: false, status: 401, detail: 'Ese enlace ya no vale.' });
  });

  it('trades a LEGACY token for a pair with the token as the BEARER', async () => {
    // Rule (b) of B5. The route runs behind `current_principal`, so the legacy
    // credential is what authenticates the exchange of itself.
    const fetcher = answering(200);
    const { renewal } = renewalWith(fetcher);

    expect((await renewal.upgrade('aex_de-siempre')).ok).toBe(true);
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('http://api.test/v1/auth/upgrade');
    expect((init.headers as Record<string, string>).authorization).toBe('Bearer aex_de-siempre');
  });

  it('gives the secret back and never raises, whatever the studio answers', async () => {
    const fetcher = jest.fn(async () => {
      throw new Error('no line');
    });
    const { renewal } = renewalWith(fetcher as unknown as jest.Mock);
    // Unlinking wipes the phone whether or not the studio could be reached; what
    // changes is only what the screen says afterwards.
    await expect(renewal.revoke('aer_x')).resolves.toBeUndefined();
  });
});
