// SPDX-License-Identifier: AGPL-3.0-or-later
import { createContext, useContext } from 'react';
import type { Me } from '@/account/model';
import type { AersetClient } from '@/api/client';
import type { DeviceLink } from '@/auth/deep-link';
import type { CredentialGuard, LockReason } from '@/auth/storage';
import type { Locale } from '@/i18n';
import type { Messages } from '@/i18n/messages';
import type { QueueStorage } from '@/offline/queue';

/**
 * WHAT a session is, and the context that carries it — WITHOUT the machinery
 * that fills it.
 *
 * ## Why this is a file of its own, and it is not tidiness (wave 73, lane c)
 *
 * `SessionProvider` imports `@react-native-async-storage/async-storage` at the
 * top, and that module **throws on import** with no native side to talk to. So
 * the moment a piece of CHROME reads the session, everything that imports the
 * kit — `src/ui/index.ts`, and therefore `src/map/MapPicker.tsx`, the bench,
 * every screen — drags a native module behind it. Measured: two suites that
 * render no header at all and only import `@/ui` stopped running.
 *
 * The declaration and the machinery are two different things, and only the
 * second one needs a native module. Everything imported here is a TYPE, so it
 * is erased: at run time this file imports `react` and nothing else, which is
 * what makes it safe for chrome to read.
 *
 * `SessionProvider` still owns the writing, still re-exports these three names,
 * and remains the only place that talks to the keychain, the API client and the
 * queue's port.
 */
export type SessionState =
  | { status: 'loading' }
  | { status: 'anonymous' }
  /**
   * There IS a credential and the OS would not hand it over: a cancelled
   * prompt, a failed match, a handset that can no longer authenticate. A fourth
   * state and not a variant of `anonymous`, because the difference is the whole
   * point — nothing has been deleted, and `/link` would be the wrong screen.
   */
  | { status: 'locked'; reason: LockReason }
  | {
      status: 'linked';
      /**
       * The bearer of the MOMENT, rewritten on every rotation.
       *
       * Seven screens read it directly to fetch a file, open the assistant's
       * stream or download a GPX outside the typed client, so it is the one field
       * of this state that is not a description: it is a credential somebody is
       * about to present. **An expired one here is not a stale label, it is a 401
       * per screen** — and each of those asks for a forced renewal, which on
       * 2026-09-13 was presenting a refresh token the studio had already spent
       * (wave 82d). `SessionProvider` publishes `renewal.current()` for that
       * reason and never the credential the routine was carrying.
       */
      token: string;
      tokenId: string | null;
      studio: string | null;
      role: string | null;
      /** How this phone holds the credential, so Ajustes can SAY it (A5). */
      guard: CredentialGuard;
    };

export type SessionValue = {
  state: SessionState;
  copy: Messages;
  /**
   * The language every screen of this app is written in (wave 81).
   *
   * **It is the ACCOUNT's preference and no longer the handset's**, which was the
   * bug: `/studio/cuenta` offered a language switch, the PATCH landed in
   * `user."preferredLanguage"` — so the mails and the API's refusals moved — and
   * the phone's own screens did not move at all, because this value was read
   * once off `expo-localization` at boot and never again. Somebody pressed
   * «Cambiar a English» and nothing in front of them changed.
   *
   * The handset's language is the FALLBACK and it is still load-bearing: it
   * answers while the account is unknown (booting, no line), when the phone is
   * not linked at all — the link screen has no account to ask — and when nobody
   * has ever chosen (`Me.language_chosen === false`, contract 1.14.0). That last
   * case is why the boolean had to exist on the wire: the resolved
   * `preferred_language` cannot tell «chose Spanish» from «was never asked», and
   * treating the second as the first would put Spanish screens in front of an
   * English phone.
   */
  locale: Locale;
  /**
   * WHO this is, off `GET /v1/me` — read ONCE, here, for the whole app.
   *
   * It lives on the session because the locale above is derived from it: a value
   * loaded by a screen cannot decide the language of the screens before it. It is
   * `null` while unknown — booting, unlinked, or a read that failed — and every
   * reader has to treat that as «not known yet» and never as a default.
   *
   * `/studio/cuenta` used to fetch this itself. It no longer does: two callers of
   * one route is two answers about one person, and the one that decided the
   * language would have been the one nobody could see.
   */
  account: Me | null;
  /**
   * What the failed read answered, RAW, so the screen words it.
   *
   * The refusal object and not a sentence, deliberately: wording it here would
   * need the catalogue, the catalogue depends on the locale, and the locale
   * depends on this load — a cycle that would rebuild the loader on every
   * language change and re-run the cold start with it. The screen calls
   * `refusalText` with its own fallback, exactly as it did when it owned the
   * fetch.
   */
  accountFailure: unknown | null;
  /** Ask again. The one loader, so a retry cannot become a second reader. */
  reloadAccount(): Promise<void>;
  /**
   * Fold `MePreferencesOut` back in, so the screens change IN THE ACT.
   *
   * The answer of `PATCH /v1/me/preferences` and never what was asked for: the
   * route reads the row back, and a language applied optimistically that the
   * column disagreed with would be an app speaking one language over an account
   * that says another.
   */
  applyPreferences(next: {
    preferred_language: Locale;
    language_chosen: boolean;
    notices_by_email: boolean;
  }): void;
  baseUrl: string;
  client: AersetClient;
  queueStorage: QueueStorage;
  link(device: DeviceLink): Promise<{ ok: true } | { ok: false; detail: string }>;
  unlink(): Promise<{ revoked: boolean }>;
  /** Whether this handset can put a biometric in front of the credential (A5). */
  canGuard: boolean;
  /** Ask the OS again after a refused prompt. The one way out of `locked`. */
  unlock(): Promise<void>;
  /**
   * Turn the biometric lock on or off. It REWRITES the keychain entry, because
   * `requireAuthentication` is a property of the entry and not of the read —
   * from the token already in memory, so nobody is asked for a face twice in
   * one session.
   */
  setGuard(on: boolean): Promise<void>;
};

export const SessionContext = createContext<SessionValue | null>(null);

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error('useSession outside SessionProvider');
  return value;
}

/**
 * The session if there is one, and `null` if this tree has no provider above it.
 *
 * Its callers are the pieces of CHROME that read the session for themselves so
 * that no screen has to remember to pass it down — the way back and its coach
 * line (`src/nav/`). The reason it may not throw is the kit's own suite:
 * `src/ui/ui.test.tsx` renders every piece ON ITS OWN, so a piece of chrome that
 * threw with no provider would make the crumb untestable in isolation.
 * `useSession` keeps throwing, because everywhere else «no session» is a
 * programming error and not a state.
 */
export function useOptionalSession(): SessionValue | null {
  return useContext(SessionContext);
}
