// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Attestation, assertForRotation, attestForLink } from './attest';
import type { Stored } from './storage';

/**
 * The credential's own life on this phone: exchanged, renewed, given back.
 *
 * Carril **B** of `docs/decisiones/acceso-movil-dossier.md` (issue #261), the
 * half that runs on the handset. It talks to four addresses and to nothing else,
 * and it holds no state but ONE promise — the in-flight renewal.
 *
 * ## Why this is not inside `SessionProvider`
 *
 * Because it has to be testable without a native module. The provider imports
 * `expo-secure-store` and `@react-native-async-storage/async-storage`, which
 * throw on import in the Node environment the suite runs in; the DECISIONS worth
 * pinning — when a renewal is due, that four calls at once produce one HTTP
 * request, that only a refused refresh unlinks — are exactly what a test can
 * reach if the storage and the clock arrive as arguments. Same split, and same
 * reason, as `src/notices/push-state.ts` and `src/auth/guard.ts`.
 *
 * ## The five rules this file exists to keep
 *
 * 1. **ONE flight.** A screen makes three or four calls at once, so three or
 *    four expiries land together. Without a shared promise that is three
 *    rotations, and rotation is single-use: two of them present a refresh token
 *    that the first has already spent, **which is exactly what the server reads
 *    as a copied credential** — the app would revoke its own family. This is the
 *    one place in the product where a missing lock is not a slow path but a
 *    logout.
 * 2. **Only a refused REFRESH unlinks.** Inherited from §2.13 and not re-decided
 *    here: a transport failure, a 5xx or a timeout is not a verdict on the
 *    credential, and the pilot with no coverage must not lose the checklist that
 *    exists precisely for having no coverage. `renew()` says `network` for those
 *    and the caller leaves the credential exactly where it is.
 * 3. **The deadline is LOCAL.** `expires_in` seconds turned into `Date.now() +
 *    …` the moment it arrives, because the phone's clock is the only one this
 *    comparison can use.
 * 4. **A credential is never adopted BACKWARDS.** `adopt()` refuses a credential
 *    of the same family whose deadline is earlier than the one held, because a
 *    caller that captured the credential before a rotation is holding a refresh
 *    token the server has already spent — and presenting a spent refresh is
 *    exactly what rule 1 is about. The single flight stops two rotations racing;
 *    this stops a rotation being UNDONE by whoever was reading the keychain while
 *    it happened. Measured on 2026-09-13: the cold start did that, once per launch.
 * 5. **An attested family SIGNS its rotations, and never sends one it could not
 *    sign.** Carril **C2**, added 2026-09-12. What is signed is the refresh token
 *    being spent, by the App Attest key that linked this phone; and when the
 *    Secure Enclave will not sign —the app was reinstalled, the device was
 *    restored— the rotation is **not attempted at all**, because the studio reads
 *    an attested family rotating without a signature as a copy and revokes the
 *    whole family. That is rule 2 applied one level down: a LOCAL failure is not a
 *    verdict on a credential, so the app must not volunteer for its own
 *    revocation. `network` is the outcome, the credential is untouched, and the
 *    next renewal tries again.
 */

/** How long before the deadline a renewal is due. */
export const RENEWAL_MARGIN_MS = 30_000;

/**
 * What a renewal answered.
 *
 * - `renewed` — there is a new access token; the request that was waiting can go.
 * - `unlinked` — the studio said no (the refresh was invalid, revoked, expired,
 *   its owner was removed, or it had already been spent). This is the ONLY one
 *   that wipes the phone.
 * - `network` — we could not ask. The credential is untouched and the request
 *   goes out with the token it already had, which may well still work.
 * - `not-due` — the access token in hand still has time on it, so nothing was
 *   asked. It is told apart from `renewed` on purpose: «I did nothing» and «I
 *   rotated the credential» are two different facts, and collapsing them would
 *   make the one test that counts HTTP calls unable to tell them apart.
 * - `nothing-to-renew` — a legacy credential, which does not expire.
 */
export type RenewalOutcome = 'renewed' | 'unlinked' | 'network' | 'not-due' | 'nothing-to-renew';

export type Pair = {
  tokenId: string;
  accessToken: string;
  refreshToken: string;
  expiresIn: number;
};

export type LinkFailure = { ok: false; status: number | null; detail: string | null };
export type LinkSuccess = { ok: true; credential: Stored };
export type LinkOutcome = LinkSuccess | LinkFailure;

type Fetcher = typeof fetch;

type Clock = () => number;

/** What a stored credential says about itself, without asking anybody. */
export function isRotating(credential: Stored): boolean {
  return typeof credential.refreshToken === 'string' && credential.refreshToken.length > 0;
}

/**
 * Whether `held` is a LATER credential of the same family than `incoming`.
 *
 * The question this answers is «would adopting that one throw a rotation away?»,
 * and it exists because the answer is not always no. A rotation mints a brand new
 * pair; anybody holding the credential that was read from the keychain a moment
 * earlier is holding a refresh token the server has already SPENT, and presenting
 * a spent refresh is what `app_rotate_extension_token` reads as a copied
 * credential — it revokes the whole family, live head included.
 *
 * The comparison is the DEADLINE and not a counter, for the reason a counter does
 * not exist: nothing in `Stored` numbers the rotations, and adding a number would
 * be a second source of truth about the same order. `expiresAt` is minted by
 * `credentialFrom` as `now + expires_in`, so a rotation always carries a strictly
 * later one than the credential it replaced, on the phone's own clock, which is
 * the only clock either value was ever computed from.
 *
 * Three cases answer «no» on purpose, and each is a credential that is NOT behind:
 *
 * - **A different row** (`tokenId`). That is another credential entirely — a fresh
 *   link — and «older» is not a question that can be asked across two families: a
 *   new pair's deadline may well fall before the one held, and comparing them
 *   would refuse the link. **Trading a legacy `aex_` for a pair is NOT this case**:
 *   the row keeps its id for ever (migration 0120), so the pair that comes back
 *   from `POST /v1/auth/upgrade` is the same family, and the `aex_` the cold start
 *   is still carrying must not come back over it.
 * - **The same refresh token.** Re-adopting the very credential in hand is a
 *   no-op, and reading it as a regression would refuse the ordinary case: the
 *   cold start of a phone whose token was NOT due.
 * - **A legacy credential** (`held.expiresAt` missing). It has no clock, so there
 *   is nothing to compare and nothing to spend.
 */
function heldIsLaterThan(held: Stored | null, incoming: Stored): boolean {
  if (!held) return false;
  if (held.tokenId !== incoming.tokenId) return false;
  if (held.refreshToken === incoming.refreshToken) return false;
  if (typeof held.expiresAt !== 'number') return false;
  // A rotating credential with no deadline recorded is the one shape `renewalIsDue`
  // already treats as «ask again»: it cannot be shown to be newer than a pair that
  // carries one, so it loses to the credential in hand.
  if (typeof incoming.expiresAt !== 'number') return true;
  return held.expiresAt > incoming.expiresAt;
}

/**
 * Whether the access token held is due for renewal.
 *
 * A legacy credential is NEVER due: it has no refresh token and no expiry, and
 * asking would be asking about a clock it does not have.
 *
 * A rotating credential with no deadline recorded — which a build in the middle
 * of this migration can produce — is treated as due. Failing that way costs one
 * extra request; failing the other way is a phone that presents an expired token
 * for ever and reads the 401 as «the studio revoked me».
 */
export function renewalIsDue(credential: Stored | null, now: number): boolean {
  if (!credential || !isRotating(credential)) return false;
  if (typeof credential.expiresAt !== 'number') return true;
  return credential.expiresAt - now <= RENEWAL_MARGIN_MS;
}

/**
 * The local deadline of a pair, from the duration the API answered.
 *
 * `attestKeyId` is carried IN rather than read out of the answer, because the API
 * never sends it back and must not: it is the phone's own memory of which Secure
 * Enclave key this family belongs to, and a value that came from the server would
 * be the server telling the phone which key to sign with. At a link it is what the
 * attestation produced; at a rotation it is what the credential already held.
 */
export function credentialFrom(pair: Pair, now: number, attestKeyId: string | null = null): Stored {
  return {
    token: pair.accessToken,
    tokenId: pair.tokenId,
    refreshToken: pair.refreshToken,
    expiresAt: now + pair.expiresIn * 1000,
    attestKeyId,
  };
}

function pairOf(body: unknown): Pair | null {
  if (!body || typeof body !== 'object') return null;
  const raw = body as Record<string, unknown>;
  const { token_id: tokenId, access_token: access, refresh_token: refresh } = raw;
  const expires = raw.expires_in;
  if (typeof tokenId !== 'string' || typeof access !== 'string') return null;
  if (typeof refresh !== 'string' || typeof expires !== 'number') return null;
  return { tokenId, accessToken: access, refreshToken: refresh, expiresIn: expires };
}

function detailOf(body: unknown): string | null {
  if (body && typeof body === 'object') {
    const detail = (body as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail) return detail;
  }
  return null;
}

export type Renewal = {
  /** Exchange the one-time code of a QR for a pair. Carril B2. */
  exchange(code: string): Promise<LinkOutcome>;
  /** Trade a LEGACY `aex_` for a pair, in place and once. Carril B5, rule (b). */
  upgrade(token: string): Promise<LinkOutcome>;
  /** Give back what this phone holds, RFC 7009. Answers nothing and never raises. */
  revoke(token: string): Promise<void>;
  /**
   * Renew if it is due, sharing ONE flight with everybody who asks meanwhile.
   *
   * `force` is what a 401 uses: the deadline said there was time left and the
   * server disagreed, so the clock is not the thing to consult.
   */
  renew(options?: { force?: boolean }): Promise<RenewalOutcome>;
  /** The credential of the moment, whatever the last renewal left behind. */
  current(): Stored | null;
  /**
   * Adopt a credential (a fresh link, a restored keychain) as the current one.
   *
   * **A credential that is BEHIND the one held is ignored**, because adopting it
   * would put a spent refresh token back in play; `adopt(null)` always forgets.
   * See `heldIsLaterThan`.
   */
  adopt(credential: Stored | null): void;
};

export function createRenewal(deps: {
  baseUrl: string;
  /** Persist the rotated credential. It is awaited, so a lost write cannot go unnoticed. */
  write(credential: Stored): Promise<void>;
  /** The studio said no. The caller wipes the phone; this module never does. */
  onUnlinked(): void;
  fetch?: Fetcher;
  now?: Clock;
  /**
   * How this handset proves itself (carril C1). It has a DEFAULT so that
   * `SessionProvider` needs no change at all: attestation is a property of the
   * device, not a choice the session makes, and threading it through would put
   * the decision in a screen that cannot make it. Tests hand in their own.
   *
   * It answers `null` wherever there is no App Attest — a simulator, the web
   * build, Expo Go, any Android handset — and that is a STATE and not an error.
   */
  attest?: (challenge: string) => Promise<Attestation | null>;
  /**
   * How this handset SIGNS a rotation (carril C2). Same default-and-injection
   * shape as `attest` above and for the same reason: whether a phone can sign is a
   * property of the device, not a choice a screen makes.
   *
   * It answers `null` when the Secure Enclave will not sign — which Apple lists as
   * app reinstallation, device migration and restoration from a backup — and
   * `rotate` treats that as «no line» rather than as a rotation to attempt.
   */
  signRotation?: (keyId: string, clientData: string) => Promise<string | null>;
}): Renewal {
  const call = deps.fetch ?? fetch;
  const now = deps.now ?? Date.now;
  const attest = deps.attest ?? attestForLink;
  const signRotation = deps.signRotation ?? assertForRotation;
  let held: Stored | null = null;
  // The single flight. A promise and not a boolean: what the callers that arrive
  // late need is to WAIT for the answer, not to be told that somebody else is
  // already asking and carry on with the token that just expired.
  let inFlight: Promise<RenewalOutcome> | null = null;

  async function post(path: string, body: unknown, token?: string): Promise<Response> {
    return call(`${deps.baseUrl}${path}`, {
      method: 'POST',
      headers: {
        'content-type': 'application/json',
        ...(token ? { authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify(body),
    });
  }

  async function pairFrom(
    run: () => Promise<Response>,
    attestKeyId: string | null = null,
  ): Promise<LinkOutcome> {
    let answer: Response;
    try {
      answer = await run();
    } catch {
      // A transport failure REJECTS — `openapi-fetch` does not swallow it and
      // neither does `fetch`. `status: null` is what the rest of this app already
      // reads as «no answer at all».
      return { ok: false, status: null, detail: null };
    }
    let body: unknown = null;
    try {
      body = await answer.json();
    } catch {
      body = null;
    }
    if (!answer.ok) return { ok: false, status: answer.status, detail: detailOf(body) };
    const pair = pairOf(body);
    // A 200 whose shape we do not recognise is NOT a link. Storing half a
    // credential would leave a phone that looks linked and cannot renew.
    if (!pair) return { ok: false, status: answer.status, detail: null };
    return { ok: true, credential: credentialFrom(pair, now(), attestKeyId) };
  }

  async function rotate(): Promise<RenewalOutcome> {
    const credential = held;
    if (!credential || !isRotating(credential)) return 'nothing-to-renew';
    const body: Record<string, unknown> = { refresh_token: credential.refreshToken };
    if (credential.attestKeyId) {
      // Carril **C2**. What is signed is the refresh token about to be spent: the
      // API already has it (it is the field above), it minted it one rotation ago
      // from its own CSPRNG, and it is single-use — so it is the nonce this
      // signature needs and there is no challenge round trip on this path.
      const signature = await signRotation(credential.attestKeyId, String(credential.refreshToken));
      if (!signature) {
        // **The rotation is NOT attempted**, and that is the decision. An attested
        // family that rotates without a signature is what the studio reads as a
        // copied credential, and its answer is to revoke the family — so sending
        // the plain body here would be the app asking to be unlinked over a
        // Secure Enclave that said no once. `network` leaves the credential exactly
        // where it is (rule 2), the access token in hand may well still work, and
        // the next renewal asks again. The one state this cannot recover from —
        // the key is gone for good, because the app was reinstalled or the phone
        // restored — ends in a 401 from an EXPIRED access token, which is the
        // ordinary «link again» and the right advice.
        return 'network';
      }
      body.assertion = signature;
    }
    let answer: Response;
    try {
      answer = await post('/v1/auth/refresh', body);
    } catch {
      return 'network';
    }
    if (answer.status === 401 || answer.status === 403) {
      // The studio said NO — revoked, spent, expired, or its owner removed. The
      // app cannot tell them apart and does not try: the only action that helps
      // in all of them is to link again.
      //
      // **The credential is FORGOTTEN before the caller is told**, and that is not
      // tidiness: whatever the studio just refused, it refused the family, so the
      // refresh in hand can never succeed again. Left in `held`, every screen that
      // was mid-request gets its own 401, asks for its own forced renewal, and
      // presents that dead refresh once more — which is the burst of
      // `refresh_refused` the studio's log fills up with while the phone is already
      // on the link screen. Measured on 2026-09-13. `renew()` then answers
      // `nothing-to-renew`, which `createApiClient` already reads as «unlink», so
      // the second 401 ends where the first one did and does not travel.
      held = null;
      deps.onUnlinked();
      return 'unlinked';
    }
    if (!answer.ok) return 'network';
    let pair: Pair | null = null;
    try {
      pair = pairOf(await answer.json());
    } catch {
      pair = null;
    }
    if (!pair) return 'network';
    // The key id is the phone's own memory and is carried across the rotation:
    // the API never sends it back, so losing it here would turn an attested
    // family into one that cannot sign its NEXT rotation — i.e. into a phone
    // that revokes itself five minutes later.
    const renewed = credentialFrom(pair, now(), credential.attestKeyId ?? null);
    held = renewed;
    // **Written before the request that was waiting goes out.** A rotation the
    // keychain did not record is a refresh token the phone no longer holds:
    // the next cold start would present the spent one, and the server would
    // read that as the copy showing itself and revoke the whole family.
    await deps.write(renewed);
    return 'renewed';
  }

  /**
   * The exchange body, with a proof of this device when there is one to make.
   *
   * Carril **C1**, and the two round trips are the protocol rather than an
   * optimisation waiting to happen: Apple signs over a nonce the STUDIO issued,
   * so there is nothing to attest until `POST /v1/link/challenge` has answered.
   *
   * **Every failure falls through to the plain body**, deliberately. A handset
   * that cannot attest, a challenge route that cannot be reached, an Apple
   * service having a bad minute — from here they are one fact («no proof to
   * send») and the studio is the only place that decides what to do about it
   * (`APP_ATTEST_REQUIRED`). Refusing locally would be this module guessing a
   * policy it cannot read, and guessing it in the direction that makes a phone
   * unlinkable.
   *
   * **It never returns the challenge**, which is why the refusal that comes back
   * is the studio's own: what the phone holds is Apple's answer, not ours.
   *
   * **Since carril C2 it also hands back the KEY ID**, which is the one thing this
   * act produces that outlives it: the credential about to be minted will have to
   * sign every rotation it ever makes with that key, and the only moment it can be
   * learnt is this one. Returned beside the body rather than read off the response,
   * because the API never sends it back and must not — a key id coming from the
   * server would be the server choosing which key the phone signs with.
   */
  async function proof(
    code: string,
  ): Promise<{ body: Record<string, unknown>; keyId: string | null }> {
    const plain = { body: { code }, keyId: null };
    let answer: Response;
    try {
      answer = await post('/v1/link/challenge', { code });
    } catch {
      return plain;
    }
    if (!answer.ok) return plain;
    let challenge: unknown = null;
    try {
      challenge = (await answer.json())?.challenge;
    } catch {
      challenge = null;
    }
    if (typeof challenge !== 'string' || !challenge) return plain;
    const attested = await attest(challenge);
    if (!attested) return plain;
    return {
      body: { code, key_id: attested.keyId, attestation: attested.attestation },
      keyId: attested.keyId,
    };
  }

  return {
    current: () => held,
    adopt(credential) {
      // **A credential is never adopted BACKWARDS**, and that is the whole of what
      // this guard buys: a caller holding the credential it read a moment ago —
      // the cold start's keychain read, a screen that captured it before a
      // rotation — must not put a SPENT refresh token back in `held`. The server
      // reads that spent token, presented again, as the copy showing itself and
      // revokes the family. Measured on the simulator on 2026-09-13: one rotation
      // and then `refresh_refused reason=reused`, which is the owner's stg trace.
      //
      // `adopt(null)` is always honoured: it is how unlinking FORGETS, and the one
      // call that is never a stale read.
      if (credential && heldIsLaterThan(held, credential)) return;
      held = credential;
    },
    async exchange(code) {
      // The body is built BEFORE the retrying wrapper, because building it makes
      // a request of its own (the challenge) and `pairFrom` exists to run ONE.
      const attested = await proof(code);
      const outcome = await pairFrom(
        () => post('/v1/link/exchange', attested.body),
        // **The key id is filed with the credential and only when the studio
        // accepted it**: a phone that remembered a key for a link that was refused
        // would try to sign the rotations of a credential it does not have.
        attested.keyId,
      );
      if (outcome.ok) held = outcome.credential;
      return outcome;
    },
    async upgrade(token) {
      const outcome = await pairFrom(() => post('/v1/auth/upgrade', {}, token));
      if (outcome.ok) held = outcome.credential;
      return outcome;
    },
    async revoke(token) {
      try {
        await post('/v1/auth/revoke', { token });
      } catch {
        // Unlinking wipes this phone whether or not the studio could be reached
        // — the rule `SessionProvider` has followed since it existed. What
        // changes is only what the screen says afterwards.
      }
    },
    async renew(options) {
      if (!options?.force && !renewalIsDue(held, now())) {
        return held && isRotating(held) ? 'not-due' : 'nothing-to-renew';
      }
      if (inFlight) return inFlight;
      inFlight = rotate().finally(() => {
        inFlight = null;
      });
      return inFlight;
    },
  };
}
