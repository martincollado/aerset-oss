// SPDX-License-Identifier: AGPL-3.0-or-later
import AsyncStorage from '@react-native-async-storage/async-storage';
import { getLocales } from 'expo-localization';
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Me } from '@/account/model';
import { apiBaseUrl, createApiClient } from '@/api/client';
import { createRenewal, isRotating } from '@/auth/renew';
import {
  canGuardCredential,
  clearCredential,
  readCredential,
  type Stored,
  writeCredential,
} from '@/auth/storage';
import { copyFor, DEFAULT_LOCALE, isLocale, type Locale, setRefusalLocale } from '@/i18n';
import type { QueueStorage } from '@/offline/queue';
import { SessionContext, type SessionState, type SessionValue } from './context';

/**
 * WHAT a session is lives in `./context`, which imports nothing but React.
 * This file is the MACHINERY — the keychain, the API client, the queue's port —
 * and it is re-exported here so the forty-odd screens that already say
 * `from '@/session/SessionProvider'` keep saying it. The split exists because
 * `AsyncStorage` throws on import with no native side, so a piece of CHROME that
 * reads the session would drag it behind the whole kit; `context.ts` carries the
 * reason.
 */
export {
  type SessionState,
  type SessionValue,
  useOptionalSession,
  useSession,
} from './context';

/** AsyncStorage as the queue's port. The queue itself knows no storage. */
const queueStorage: QueueStorage = {
  read: (key) => AsyncStorage.getItem(key),
  write: (key, value) => AsyncStorage.setItem(key, value),
};

/**
 * What the HANDSET is set to — the fallback, and never the answer on its own.
 *
 * It is what the app reads while it does not know the account (booting, no line),
 * on the link screen where there is no account to ask, and when nobody has ever
 * chosen a language. It stopped being the whole answer in wave 81: see `locale`
 * in `./context`.
 */
function deviceLocale(): Locale {
  const tag = getLocales()[0]?.languageCode ?? null;
  return isLocale(tag) ? tag : DEFAULT_LOCALE;
}

/**
 * Who this phone is, for as long as the credential lives.
 *
 * ## There is no login form here, and there never will be
 *
 * The house rule is «nunca usuario+contraseña». The credential is minted in the
 * studio, on a computer, by somebody who is already authenticated there, and it
 * arrives as a link. So this provider has exactly three verbs — `link`,
 * `unlink`, and the involuntary one, `expire` — and no fourth.
 *
 * ## The 401 is wired here and not at each call site
 *
 * `createApiClient` is handed the callback: a credential that stops working
 * drops the session once, wherever the request came from. Doing it per screen is
 * how one screen ends up showing a spinner for ever while another has already
 * logged out.
 *
 * ## Since carril B the credential ROTATES, and three things follow from it
 *
 * `src/auth/renew.ts` owns the renewal — one flight for everybody, the deadline
 * kept locally, only a refused refresh unlinking. What stays here is the wiring,
 * and each of the three is a decision:
 *
 * 1. **`state.token` is kept FRESH on every rotation.** Seven screens read it to
 *    fetch a file, open the assistant's stream or download a GPX outside the
 *    typed client, so a token frozen at link time would be a five-minute
 *    credential handed to whoever bypasses the middleware. One `setState` every
 *    four and a half minutes is the whole cost.
 * 2. **A LEGACY `aex_` is exchanged ONCE, on the first cold start that works**
 *    (rule (b) of B5) — after the credential has proved itself, so a handset
 *    holding a revoked token is not asked to swap it. If the exchange cannot be
 *    made, nothing is lost: the legacy credential keeps working exactly as it
 *    did, which is rule (a).
 * 3. **Unlinking hands back the SECRET and not a row id.** `POST /v1/auth/revoke`
 *    (RFC 7009) is the door for a rotating pair; a legacy credential still goes
 *    through `DELETE /v1/extension-tokens/{id}` because that is what a link
 *    printed before wave 75 gave this phone to revoke with.
 */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<SessionState>({ status: 'loading' });

  /**
   * WHO this is, and the language that follows from it (wave 81).
   *
   * `account` is `GET /v1/me`, read once below for the whole app; the locale is
   * derived from it and falls back to the handset's, with the three cases and
   * their reasons written on `locale` in `./context`.
   *
   * **`language_chosen` and not `preferred_language` alone**: the resolved value
   * cannot tell «chose Spanish» from «was never asked» — the column of migration
   * 0096 is nullable and the field is not — and reading the second as the first
   * would hand an English handset a Spanish app over an account nobody ever
   * asked. Contract 1.14.0 publishes the boolean for exactly this.
   */
  const [account, setAccount] = useState<Me | null>(null);
  const [accountFailure, setAccountFailure] = useState<unknown | null>(null);
  const device = useMemo(deviceLocale, []);
  const locale = account?.language_chosen ? account.preferred_language : device;
  const copy = useMemo(() => {
    // The plan's 402 is worded by the app (`refusalText`), in this language.
    setRefusalLocale(locale);
    return copyFor(locale);
  }, [locale]);

  /**
   * The keychain prompt, through a REF — and this is the load-bearing half of
   * letting the locale change at all.
   *
   * Everything below that talks to the OS needs this sentence, and until wave 81
   * it was read straight off `copy`, on the written premise that `copy` «cannot
   * change while this provider is mounted». **That premise is now false**:
   * pressing «Cambiar a English» changes it. Left as a dependency it would have
   * rebuilt `renewal` — throwing away the one in-flight promise that must never
   * be duplicated, which is how a spent refresh is presented twice and the whole
   * credential family is revoked — and it would have rebuilt `begin`, whose
   * effect would then have run the COLD START again and asked somebody for their
   * face because they had changed a language.
   *
   * A ref, rewritten on every render, keeps those callbacks stable and still
   * hands the OS the sentence of the moment.
   */
  const prompt = useRef(copy.guard.prompt);
  prompt.current = copy.guard.prompt;

  // A ref and not the state: the middleware runs inside a request and must read
  // the credential of the moment, not the one captured when the client was made.
  const token = useRef<string | null>(null);

  // Set to `false` by the cleanup below, and read by every `await` that comes
  // back after this provider has gone. A ref and not a local of the effect,
  // because `unlock` re-runs the same routine from a button press and needs the
  // same brake.
  const alive = useRef(true);

  const expire = useCallback(() => {
    token.current = null;
    void clearCredential();
    setState({ status: 'anonymous' });
  }, []);

  /**
   * The renewal, built ONCE for the life of this provider.
   *
   * Rebuilding it would throw away the in-flight promise, which is the one piece
   * of state that must not be duplicated: two renewals in the air present the
   * same refresh token twice, and the server reads a refresh that comes back
   * after being spent as **a copied credential** and revokes the whole family.
   * So everything it needs arrives through refs and through callbacks that
   * cannot change, and the dependency list below says which and why.
   */
  const renewal = useMemo(
    () =>
      createRenewal({
        baseUrl: apiBaseUrl(),
        async write(credential) {
          token.current = credential.token;
          // Rewriting the keychain on every rotation is what makes the pair
          // survive a cold start, and it costs no prompt: `writeCredential`
          // deletes before writing, so every write is an `Add`, which never asks
          // for a face (measured on a real iPhone on 2026-09-11). The stored
          // preference is honoured because no `biometric` option is passed.
          await writeCredential(credential, { prompt: prompt.current });
          if (!alive.current) return;
          // The seven screens that read `state.token` directly get the token of
          // the moment. Without this a download would present a spent `aea_`.
          setState((current) =>
            current.status === 'linked'
              ? { ...current, token: credential.token, tokenId: credential.tokenId }
              : current,
          );
        },
        onUnlinked: () => expire(),
      }),
    // ONE dependency, and `copy` deliberately is not on it any more (wave 81).
    // `expire` is a `useCallback` with no dependencies of its own, so it cannot
    // change while this provider is mounted. The prompt used to be here on the
    // premise that the locale was read once at boot; the account's preference now
    // moves it, and a rebuild throws away the in-flight promise — the one piece
    // of state that cannot be duplicated. It travels through `prompt` instead,
    // which is what that ref is for. **What must not happen is a rebuild**, so
    // anything added to this list later has to be checked for stability first.
    [expire],
  );

  const client = useMemo(
    () => createApiClient(() => token.current, expire, renewal),
    [expire, renewal],
  );

  /**
   * WHO this is — `GET /v1/me`, read ONCE for the whole app (wave 81).
   *
   * ## Why it is here and not on the screen that used to own it
   *
   * Because the app's language is derived from it, and a value a SCREEN loads
   * cannot decide the language of the screens before it. `/studio/cuenta` fetched
   * this route itself, painted the account's language in a row, and offered a
   * switch that changed it — and the app went on reading the handset. Moving the
   * read up is what closes that, and it keeps the count at one reader: two
   * callers of one route are two answers about one person, and the one deciding
   * the language would have been the one nobody could see.
   *
   * ## It words nothing, on purpose
   *
   * The refusal is kept RAW. Wording it here would need the catalogue, the
   * catalogue follows the locale, and the locale follows this load — so a
   * sentence here would put `copy` in this callback's dependencies, rebuild it on
   * every language change, and re-run the effect below. The screen calls
   * `refusalText` with its own fallback, exactly as it did before.
   *
   * A failure leaves the account UNKNOWN and never a default: the language falls
   * back to the handset's, which is the honest answer to «we could not ask».
   */
  const loadAccount = useCallback(async () => {
    try {
      // The answer is read WITHOUT narrowing on `error` first, the same way round
      // `identify` reads `/v1/tenant` and for the same reason: this route declares
      // no error response in the contract, so the failing branch of
      // `FetchResponse` collapses to `never` and `answer.error` does not exist as
      // a property. What there is instead is a body or no body.
      const answer = await client.GET('/v1/me');
      if (!alive.current) return;
      if (!answer.data) {
        setAccountFailure(answer.error ?? {});
        return;
      }
      setAccountFailure(null);
      setAccount(answer.data);
    } catch {
      // A transport failure REJECTS — `openapi-fetch` does not swallow it — so
      // this is «no line», which is not a verdict on anything. The account stays
      // unknown and the language falls back to the handset's.
      if (!alive.current) return;
      setAccountFailure({});
    }
  }, [client]);

  const identify = useCallback(
    async (credential: Stored) => {
      token.current = credential.token;
      renewal.adopt(credential);
      try {
        // The status is read BEFORE the narrowing: `GET /v1/tenant` declares no
        // error response in the contract, so the failing branch of
        // `FetchResponse` collapses to `never` and `response` would not survive
        // an `if (error)`. Reading it first is the honest way round, and it is
        // what lets a 401 be told from «the aerial is down».
        const answer = await client.GET('/v1/tenant');
        const status = answer.response.status;
        if (answer.error || !answer.data) {
          token.current = null;
          return { ok: false as const, status };
        }
        return {
          ok: true as const,
          studio: answer.data.name ?? null,
          role: answer.data.role ?? null,
        };
      } catch (failure) {
        // Said out loud in development and nowhere else: a transport failure
        // has a cause (a wrong address, a blocked port, a certificate) and the
        // screen's «no connection» is the right sentence for the pilot but the
        // wrong one for whoever is running the app against a laptop.
        if (__DEV__) console.warn('link: transport failure', String(failure));
        // **`openapi-fetch` does not swallow a transport failure: `fetch`
        // REJECTS and the rejection travels straight through.** Found by
        // running the app against an API it could not reach — the screen was
        // replaced by a red «Failed to fetch» instead of saying the phone has no
        // line, which on a device is a crash and not a message. A `status` of
        // `null` is what the rest of this file already reads as «no answer at
        // all», so the failure joins the path that already existed.
        token.current = null;
        return { ok: false as const, status: null };
      }
    },
    [client, renewal],
  );

  /**
   * Rule (b) of B5: a legacy `aex_` traded ONCE for a rotating pair.
   *
   * It runs only after the credential has already proved itself, so a handset
   * holding a revoked token is never asked to swap it — and it is allowed to
   * fail: rule (a) says the legacy credential goes on working exactly as it did,
   * so a phone with no line, or against an API that predates carril B, simply
   * keeps what it has. Nothing is deleted here in ANY branch.
   */
  const upgradeIfLegacy = useCallback(
    async (credential: Stored): Promise<Stored> => {
      if (isRotating(credential)) return credential;
      const outcome = await renewal.upgrade(credential.token);
      if (!outcome.ok) {
        if (__DEV__) console.warn('link: the legacy credential stays as it is', outcome.status);
        renewal.adopt(credential);
        return credential;
      }
      token.current = outcome.credential.token;
      await writeCredential(outcome.credential, { prompt: prompt.current });
      return outcome.credential;
    },
    // `copy` is gone from here for the reason `prompt` exists: the sentence is
    // read off the ref, so a language change cannot rebuild this.
    [renewal],
  );

  /**
   * The cold start, and the ONE read of the keychain in this app.
   *
   * It is a callback rather than the body of the effect because `unlock` runs
   * exactly the same thing: a refused prompt leaves the credential where it is,
   * so «Desbloquear» is this routine again and never a second, shorter version
   * of it that could come to disagree with this one.
   */
  const begin = useCallback(async () => {
    setState({ status: 'loading' });
    // The prompt's own title travels from the catalogue: `storage.ts` holds no
    // copy, and the OS is the one drawing this dialogue.
    const read = await readCredential(prompt.current);
    if (!alive.current) return;
    if (read.outcome === 'locked') {
      // **Nothing is deleted here, ever** (dossier §2.13). A cancelled prompt is
      // not the studio saying no, and the screen that follows says so.
      setState({ status: 'locked', reason: read.reason });
      return;
    }
    if (read.outcome === 'none') {
      setState({ status: 'anonymous' });
      return;
    }
    const stored = read.credential;
    // The credential is checked on start-up rather than trusted: a token
    // revoked while the app was closed would otherwise show a logbook screen
    // that only fails once somebody pulls to refresh.
    const proof = await identify(stored);
    if (!alive.current) return;
    if (!proof.ok && (proof.status === 401 || proof.status === 403)) {
      // The studio said NO: revoked, or never ours. Only that wipes the phone.
      await clearCredential();
      setState({ status: 'anonymous' });
      return;
    }
    // Anything else — no line at all (`status: null`), a 5xx, a timeout — is
    // not a verdict on the credential and must not be read as one. Measured in
    // the simulator on 2026-09-10: a cold start while the API was unreachable
    // unlinked the phone for good, which in the field means the pilot with no
    // coverage loses the checklist that exists precisely for no coverage. The
    // phone stays linked with what it knows (studio and role unknown until the
    // next successful read); every screen already says «no connection» for a
    // `null` status.
    //
    // **The one-off exchange of B5 rule (b) happens only when the credential
    // WORKED**, for the same reason the A5 guard upgrade below does: a handset
    // whose token the studio has revoked is on its way to the link screen.
    const settled = proof.ok ? await upgradeIfLegacy(stored) : stored;
    if (!alive.current) return;
    // **What is published is the credential of the MOMENT and never the one this
    // routine has been carrying**, and that is the sharp edge of this function.
    // `identify` above made a real request, and the renewal's pre-flight rotates
    // inside it whenever the stored access token is past its deadline — which is
    // every cold start after five minutes of quiet. By the time it returns, the
    // credential read from the keychain is one rotation behind: its access token
    // is expired and its refresh token has been SPENT.
    //
    // Handing that one back cost two things, both measured on the simulator on
    // 2026-09-13 and both invisible from here: `renewal.adopt` put the spent
    // refresh back in play (now refused by `adopt` itself, but this is the caller
    // that was doing it), and `state.token` published an EXPIRED bearer to the
    // seven screens that read it directly — so the next request 401s, asks for a
    // forced renewal, and that renewal presents the spent refresh. One rotation
    // in, `refresh_refused reason=reused` out, and the studio revokes the family.
    //
    // `renewal.current()` is the one answer that cannot be stale: it is whatever
    // the last rotation left behind. The fallback is the legacy case, where there
    // is nothing to rotate and nothing was ever held.
    const credential = renewal.current() ?? settled;
    token.current = credential.token;
    renewal.adopt(credential);
    // **The one-off upgrade of a phone linked BEFORE A5 existed.** `chosen` is
    // false only when the sibling flag is missing, so this runs once and then
    // never again — and it runs AFTER the credential survived the check, so a
    // handset holding a revoked token is not asked for a face on its way to the
    // link screen. If the OS refuses, `writeCredential` stores it unguarded and
    // records that, which is what stops this retrying on every cold start.
    const guard =
      !read.chosen && canGuardCredential()
        ? await writeCredential(credential, { biometric: true, prompt: prompt.current })
        : read.guard;
    if (!alive.current) return;
    setState({
      status: 'linked',
      token: credential.token,
      tokenId: credential.tokenId,
      studio: proof.ok ? proof.studio : null,
      role: proof.ok ? proof.role : null,
      guard,
    });
    // `copy` may NOT be listed here, and it is the sharpest consequence of the
    // locale becoming changeable: this callback is a `useEffect` dependency, so a
    // language change would re-run the cold start — a second keychain read, and a
    // Face ID prompt, for somebody who pressed a language switch.
  }, [identify, renewal, upgradeIfLegacy]);

  useEffect(() => {
    alive.current = true;
    void begin();
    return () => {
      alive.current = false;
    };
  }, [begin]);

  /**
   * Ask who this is as soon as there IS somebody, and forget it when there is not.
   *
   * Keyed on the STATUS and never on `state`: the access token is rewritten every
   * four and a half minutes by the rotation, so `state` as a dependency would
   * re-read this route every four and a half minutes for the life of the app. The
   * status flips exactly twice — nobody → somebody, and back — and the second
   * person on a handset always passes through `anonymous` on the way in, because
   * the link screen is only reachable from there.
   *
   * **Clearing on the way out matters as much as loading on the way in**: a phone
   * that unlinks and lands on the link screen must not go on speaking the language
   * of the account that has just left it.
   */
  const linked = state.status === 'linked';
  /** Whether a link is in place RIGHT NOW, readable from `link` without depending on `state`. */
  const linkedNow = useRef(false);
  linkedNow.current = linked;
  useEffect(() => {
    if (!linked) {
      setAccount(null);
      setAccountFailure(null);
      return;
    }
    void loadAccount();
  }, [linked, loadAccount]);

  const link = useCallback<SessionValue['link']>(
    async (device) => {
      // A one-time code is EXCHANGED before anything else: what the QR carries
      // since carril B2 is not a credential, so there is nothing to present
      // until the studio hands a pair back.
      let credential: Stored;
      if (device.kind === 'code') {
        const exchanged = await renewal.exchange(device.code);
        if (!exchanged.ok) {
          return {
            ok: false,
            detail:
              exchanged.status === null
                ? // `null` is «no answer at all»: no line, or an address that
                  // answers nothing. Saying «no se ha podido enlazar» there sends
                  // somebody to check a code that is perfectly fine.
                  copy.common.networkDown
                : // The API answers RFC 7807 with the sentence already written in
                  // the reader's language, so the app SHOWS it rather than
                  // guessing which of the five reasons it was — which is exactly
                  // what §1.2 refuses to tell it.
                  (exchanged.detail ?? copy.link.failed),
          };
        }
        credential = exchanged.credential;
      } else {
        credential = { token: device.token, tokenId: device.tokenId };
      }

      const proof = await identify(credential);
      if (!proof.ok) {
        return {
          ok: false,
          detail:
            proof.status === 401
              ? copy.common.sessionExpired
              : proof.status === null
                ? copy.common.networkDown
                : copy.link.failed,
        };
      }
      // A legacy link is traded for a pair straight away, so a phone linked from
      // a studio that has not been redeployed yet still ends up on the shape
      // that expires.
      const upgraded = await upgradeIfLegacy(credential);
      // The credential of the MOMENT, for the reason written at the end of
      // `begin`. A fresh pair is nowhere near its deadline, so nothing rotates
      // inside `identify` on this path today — and reading `current()` here is
      // what keeps that a property of the CLOCK rather than of this function's
      // order, which is how the cold start came to publish a spent credential.
      const settled = renewal.current() ?? upgraded;
      // Re-linking uses the phone's CURRENT preference (A5): `writeCredential`
      // reads the sibling flag, so somebody who turned the lock off does not get
      // it back by linking again, and a first link on a capable handset gets it.
      const guard = await writeCredential(settled, { prompt: prompt.current });
      token.current = settled.token;
      renewal.adopt(settled);
      setState({
        status: 'linked',
        token: settled.token,
        tokenId: settled.tokenId,
        studio: proof.studio,
        role: proof.role,
        guard,
      });
      // **A link made WHILE ALREADY LINKED is another account.** The effect above
      // is keyed on the status, which does not change on linked → linked, so
      // without this `account` would go on being the PREVIOUS person's — and
      // everything that asks «is this mine?» of it (a route recording on the
      // phone, `spots/recorder/model.ts::ownership`) would answer for somebody who
      // has just left. Forgotten here, and asked again for the new credential.
      if (linkedNow.current) {
        setAccount(null);
        setAccountFailure(null);
        void loadAccount();
      }
      return { ok: true };
    },
    [copy, identify, loadAccount, renewal, upgradeIfLegacy],
  );

  /**
   * Ask the OS again. The one way out of `locked`, and the reason `begin` is a
   * callback: a refused prompt left the credential exactly where it was, so
   * «Desbloquear» is the cold start again and never a shorter version of it.
   */
  const unlock = useCallback<SessionValue['unlock']>(async () => {
    await begin();
  }, [begin]);

  /**
   * Flip the biometric lock, from the token ALREADY IN MEMORY.
   *
   * Rewriting is the only way to change `requireAuthentication`, and reading the
   * credential back first would raise a second prompt in a session that has
   * already been unlocked once — the cold start did it. Turning the lock OFF
   * from an unlocked session is therefore possible without a fresh prompt, and
   * that is the accepted cost: the OS asked at launch, and the alternative is
   * asking somebody for a face twice to change a setting.
   */
  const setGuard = useCallback<SessionValue['setGuard']>(
    async (on) => {
      if (state.status !== 'linked') return;
      // The credential the renewal holds and not a pair rebuilt from the state:
      // the state carries the bearer and the row id, and rewriting from it would
      // drop the refresh token and the deadline — a phone that turned Face ID on
      // and became legacy in the same breath.
      const held = renewal.current() ?? {
        token: state.token,
        tokenId: state.tokenId,
      };
      const guard = await writeCredential(held satisfies Stored, {
        biometric: on,
        prompt: prompt.current,
      });
      if (!alive.current) return;
      // The state carries what the OS ACCEPTED and not what was asked for: a
      // guarded write can fall back (see `writeCredential`), and the settings
      // row has to say the truth rather than the intention.
      setState({ ...state, guard });
    },
    [renewal, state],
  );

  const unlink = useCallback<SessionValue['unlink']>(async () => {
    const current = state.status === 'linked' ? state : null;
    const held = renewal.current();
    let revoked = false;
    // Revoking is the half that matters: wiping the phone leaves a live
    // credential in the studio's list, which is the failure the extension's
    // own screen already names («puedes revocarla cuando quieras»).
    //
    // Wrapped for the same reason `identify` is: a transport failure REJECTS,
    // and unlinking has to wipe the phone whether or not the studio could be
    // reached. What changes is only what the screen says afterwards.
    if (held && isRotating(held)) {
      // RFC 7009: hand over the secret this phone holds. The refresh is what is
      // given back rather than the access token, because it is the one that
      // outlives the five minutes — and the definer revokes the whole family
      // from either of the two.
      try {
        await renewal.revoke(held.refreshToken ?? held.token);
        revoked = true;
      } catch {
        revoked = false;
      }
    } else if (current?.tokenId) {
      try {
        const { error } = await client.DELETE('/v1/extension-tokens/{token_id}', {
          params: { path: { token_id: current.tokenId } },
        });
        revoked = !error;
      } catch {
        revoked = false;
      }
    }
    token.current = null;
    renewal.adopt(null);
    await clearCredential();
    setState({ status: 'anonymous' });
    return { revoked };
  }, [client, renewal, state]);

  // Read once per render and not inside the value: it is a synchronous call into
  // a native module, and it cannot change while this provider is mounted — the
  // OS sends the app to the background to enrol a face.
  const canGuard = useMemo(canGuardCredential, []);

  /**
   * `MePreferencesOut` folded back in, so the screens change IN THE ACT.
   *
   * What the route ANSWERED and never what was asked for — the route reads the
   * row back, and a language applied optimistically that the column disagreed
   * with would be an app speaking one language over an account that says another.
   * It writes into the same state the loader fills, so there is still one place
   * where the app's language is decided.
   */
  const applyPreferences = useCallback<SessionValue['applyPreferences']>((next) => {
    setAccount((was) => (was ? { ...was, ...next } : was));
  }, []);

  const value = useMemo<SessionValue>(
    () => ({
      state,
      copy,
      locale,
      account,
      accountFailure,
      reloadAccount: loadAccount,
      applyPreferences,
      baseUrl: apiBaseUrl(),
      client,
      queueStorage,
      link,
      unlink,
      canGuard,
      unlock,
      setGuard,
    }),
    [
      state,
      copy,
      locale,
      account,
      accountFailure,
      loadAccount,
      applyPreferences,
      client,
      link,
      unlink,
      canGuard,
      unlock,
      setGuard,
    ],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
