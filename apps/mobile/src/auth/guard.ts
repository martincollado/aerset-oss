// SPDX-License-Identifier: AGPL-3.0-or-later
import type { GuardMessages } from '@/i18n/messages';
import type { CredentialGuard, LockReason } from './storage';

/**
 * What the screens SAY about the lock in front of the credential.
 *
 * Split from `storage.ts` for the reason `src/notices/push-state.ts` gives for
 * the same split: that file imports `expo-secure-store`, which does not exist in
 * the Node environment the suite runs in, while the four states and the sentence
 * for each are exactly what is worth pinning. So the decisions live where a test
 * can reach them without a native module, and this file imports nothing but
 * types.
 *
 * Carril **A5** of `docs/decisiones/acceso-movil-dossier.md`.
 */

/**
 * The four states of the row «Pedir Face ID al abrir», in the order they are
 * reached.
 *
 * - `elsewhere` — the web. There is no keychain to put a biometric in front of,
 *   and the link screen already says a web build remembers nothing. The row is
 *   not drawn at all: a disabled switch about a store that does not exist is
 *   noise.
 * - `unavailable` — the handset cannot authenticate: nothing enrolled, no
 *   hardware, or an enrolment the OS does not rate as strong. The row IS drawn,
 *   disabled, with the reason — because the question «is my credential behind
 *   Face ID?» deserves an answer, and «no, and here is why» is one.
 * - `off` — it can, and this phone has the credential stored unguarded.
 * - `on` — guarded.
 */
export type GuardRowState = 'elsewhere' | 'unavailable' | 'off' | 'on';

export function guardRowState(facts: {
  web: boolean;
  can: boolean;
  guard: CredentialGuard | null;
}): GuardRowState {
  if (facts.web || facts.guard === 'web') return 'elsewhere';
  if (!facts.can) return 'unavailable';
  return facts.guard === 'biometric' ? 'on' : 'off';
}

/**
 * What to call the thing the OS will ask for.
 *
 * Rendering the OS's REAL name («Face ID» against «Touch ID») is not attempted,
 * and that is a decision rather than a gap: telling them apart needs
 * `expo-local-authentication`'s `supportedAuthenticationTypesAsync`, i.e. a
 * second native dependency for one word. Naming both on iOS is true on every
 * handset; «la biometría» is what Android's own settings call it.
 */
export function guardMethod(os: string, copy: GuardMessages): string {
  return os === 'ios' ? copy.methodIos : copy.methodAndroid;
}

/**
 * The row's words, and whether there is anything to press.
 *
 * `action` is `null` for `unavailable`, the same rule `pushRow` follows: a
 * button that cannot work is the thing this family of decisions exists to
 * avoid.
 */
export function guardRow(
  state: GuardRowState,
  os: string,
  copy: GuardMessages,
): { label: string; value: string; explain: string | null; action: string | null; on: boolean } {
  const label = os === 'ios' ? copy.askIos : copy.askAndroid;
  switch (state) {
    case 'elsewhere':
    case 'unavailable':
      return {
        label,
        value: copy.unavailable,
        explain: copy.unavailableBody,
        action: null,
        on: false,
      };
    case 'off':
      return { label, value: copy.off, explain: copy.explained, action: copy.turnOn, on: false };
    case 'on':
      return { label, value: copy.on, explain: copy.explained, action: copy.turnOff, on: true };
  }
}

/**
 * What the «Desbloquear» screen says, by why the OS said no.
 *
 * `relink` is `null` for `refused` on purpose: trying again is what fixes a
 * cancelled prompt, and offering a second door beside it would invite somebody
 * to burn a credential over a mistyped code. `unavailable` cannot be retried
 * into working, so there the second door is the only door.
 */
export function lockNotice(
  reason: LockReason,
  os: string,
  copy: GuardMessages,
): { kicker: string; title: string; body: string; retry: string; relink: string | null } {
  if (reason === 'unavailable') {
    return {
      kicker: copy.lockedKicker,
      title: copy.unavailableTitle,
      body: copy.unavailableExplain,
      retry: copy.retry,
      relink: copy.relink,
    };
  }
  return {
    kicker: copy.lockedKicker,
    title: copy.lockedTitle,
    body: copy.lockedBody.replace('{method}', guardMethod(os, copy)),
    retry: copy.retry,
    relink: null,
  };
}
