// SPDX-License-Identifier: AGPL-3.0-or-later
import type { NoticesMessages } from '@/i18n/messages';

/**
 * What the row «Avisos en este teléfono» says, decided without touching a native
 * module.
 *
 * Split from `push.ts` for one reason and it is not tidiness: that file imports
 * `expo-notifications` and `expo-device`, which do not exist in the Node
 * environment the suite runs in (`jest.config.js`: «the suite is deliberately
 * made of PURE modules»). The states, the sentence for each and — since wave 75 —
 * the READING OF `expo-constants` are exactly what is worth pinning, so they live
 * where a test can reach them.
 */

/**
 * The three fields of `expo-constants` this app reads, and nothing else.
 *
 * A STRUCTURAL type and not an import of `Constants`: the point of naming the
 * shape here is that a test can hand this module the THREE different objects the
 * three runtimes actually produce — Expo Go, a development client, a store or
 * TestFlight build — without a native module in the room. `push.ts` fills it in
 * from the real `Constants`, field by field, which is also the list of what this
 * app depends on.
 */
export type ExpoEnvironment = {
  /**
   * `'expo'` inside Expo Go and `null` everywhere else — including a development
   * client, which is the distinction this whole type exists for. Deprecated in
   * favour of `executionEnvironment`, and read anyway: `executionEnvironment` is
   * `'storeClient'` for Expo Go AND for a dev client (`Constants.types.d.ts`
   * says so in as many words), so it cannot tell the two apart and this can.
   */
  appOwnership?: string | null;
  /**
   * `manifest2.extra.eas` — where the id lives when the manifest came from a
   * server (a dev client talking to Metro, a build launched by EAS Update).
   */
  easConfig?: { projectId?: string | null } | null;
  /**
   * `manifest2.extra.expoClient` on a served manifest, and the `app.config`
   * BAKED INTO THE BINARY at native build time on an embedded launch. The second
   * half is the trap: an installed build answers with the config of the tree it
   * was compiled from, so `app.json` changing today does not change what a phone
   * that was built yesterday says.
   */
  expoConfig?: { extra?: { eas?: { projectId?: string | null } | null } | null } | null;
};

/** A string with something in it, or `null`. */
function trimmed(value: string | null | undefined): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

/**
 * The Expo project this build belongs to, or `null`, read from BOTH places Expo
 * itself reads it from.
 *
 * This is not defensiveness: it is `getExpoPushTokenAsync`'s own resolution,
 * copied from its source (`expo-notifications/build/getExpoPushTokenAsync.js`),
 * which is `options.projectId || Constants.easConfig?.projectId ||
 * Constants.expoConfig?.extra?.eas?.projectId`. A gate that reads only the
 * SECOND of those is narrower than the call it guards — it refuses on a runtime
 * where the token would have been minted — and that is exactly the defect of
 * wave 75: the row said «no disponibles» on a development client whose
 * `easConfig.projectId` was there all along.
 *
 * The order is Expo's own: the SERVED manifest wins over the embedded config,
 * because the served one is the fresher of the two.
 */
export function projectIdOf(env: ExpoEnvironment): string | null {
  return trimmed(env.easConfig?.projectId) ?? trimmed(env.expoConfig?.extra?.eas?.projectId);
}

/**
 * Whether this is Expo Go, which is a different question from «is there a
 * project id» and was conflated with it until wave 75.
 *
 * **Expo Go has carried no remote push channel since SDK 53**, project id or
 * not: the app installed on the phone is Expo Go, so a device token minted there
 * belongs to Expo's own application and not to this one. So Expo Go is refused
 * for what it IS and not for something it is missing — which is why a dev client
 * and a TestFlight build, which are this app, pass here.
 */
export function runsInExpoGo(env: ExpoEnvironment): boolean {
  return env.appOwnership === 'expo';
}

/**
 * The SIX states, in the order they are reached.
 *
 * - `unsupported` — a simulator, or the web. Push tokens are a property of a
 *   physical handset and Expo refuses them elsewhere; saying so is better than a
 *   button that fails once.
 * - `unavailable` — **Expo Go**, which since SDK 53 carries no remote push
 *   channel at all. A state and not an error, and decided by WHAT THE HOST IS
 *   rather than by something missing: the project id is in `app.json` and Expo
 *   Go can read it, and it would still be the wrong application being rung.
 * - `unconfigured` — this is our own build (a dev client, TestFlight, the store)
 *   and it carries no Expo project id in either of the two places Expo looks.
 *   That is a build that went out without it, which nobody can fix from this
 *   screen — so it says so instead of offering a button that would throw.
 * - `denied` — the OS said no, and only the OS can take that back.
 * - `failed` — the OS says YES and this handset is still not registered, with the
 *   person's switch on. Measured on 2026-09-21: it folded into `off`, whose
 *   sentence is «apagados» and whose button is «encender» — the one somebody has
 *   just pressed. A loop, and the only state where the app knows something the
 *   person cannot see.
 * - `off` — everything is possible and this handset is not registered, or the
 *   person turned the copy off.
 * - `on` — registered and wanted.
 *
 * **`unavailable` and `unconfigured` used to be one state and that was the bug.**
 * Folding «Expo Go» into «no project id» meant a development client with a
 * perfectly good id was told it was Expo Go, and the sentence sent whoever read
 * it to look for something that was already there.
 */
export type PushState =
  | 'unsupported'
  | 'unavailable'
  | 'unconfigured'
  | 'denied'
  | 'failed'
  | 'off'
  | 'on';

export type PushFacts = {
  /** A physical handset. `expo-device`'s `isDevice`. */
  device: boolean;
  /** Whether this app is running inside Expo Go. `runsInExpoGo`. */
  expoGo: boolean;
  /** Whether `projectIdOf` found an id, in EITHER of the two places. */
  project: boolean;
  /** The OS's answer: `granted`, `denied`, or `undetermined`. */
  permission: 'granted' | 'denied' | 'undetermined';
  /** Whether the API holds a registration for THIS credential. */
  registered: boolean;
  /** The PERSON's switch (`"user".notices_by_push`). */
  wanted: boolean;
};

/**
 * The row's state. Ordered so the reason that CANNOT be changed from this screen
 * is reported first: telling somebody to turn a switch on when the OS has already
 * refused would be a screen sending them round a loop.
 *
 * Expo Go is asked about BEFORE the project id, and the order is the fix: inside
 * Expo Go the id is present and irrelevant, so deciding on the id first would
 * make the honest sentence unreachable.
 */
export function pushState(facts: PushFacts): PushState {
  if (!facts.device) return 'unsupported';
  if (facts.expoGo) return 'unavailable';
  if (!facts.project) return 'unconfigured';
  if (facts.permission === 'denied') return 'denied';
  // THE OS SAID YES AND NOTHING IS LISTENING, with the switch on. It is not
  // «apagados»: the person already did the only thing this screen asks of them,
  // so repeating the ask is the loop measured on 2026-09-21. What is left is a
  // cause the app cannot name (a build with no Firebase inside, no line, a
  // provider having a bad minute), so the row says the true half — permission is
  // fine, the registration is not — and offers to try again.
  if (facts.permission === 'granted' && !facts.registered && facts.wanted) return 'failed';
  return facts.registered && facts.wanted ? 'on' : 'off';
}

/**
 * The words for a state, and whether there is anything to press.
 *
 * `action` is `null` for the four states this screen cannot change — a button
 * that cannot work is the thing this whole family of decisions exists to avoid
 * (`StudioButton`'s `quiet`, `document_expiry.STUDIO_URL`, the same rule).
 */
export function pushRow(
  state: PushState,
  copy: NoticesMessages,
): {
  value: string;
  explain: string | null;
  action: string | null;
  on: boolean;
  /**
   * Whether pressing `action` leaves the app for the OS's own settings instead of
   * toggling anything. True in exactly one state, `denied`.
   *
   * A flag and not a second function because the caller renders ONE button: what
   * changes is what it does, and a screen deciding that by re-deriving the state
   * would be the state machine written twice.
   */
  opensSettings?: boolean;
} {
  switch (state) {
    case 'unsupported':
      // A simulator (or a platform with no push channel): not a missing
      // project, nothing to configure — the Expo Go sentence would send
      // somebody to look for a projectId that is already there.
      return {
        value: copy.pushUnsupported,
        explain: copy.pushUnsupportedBody,
        action: null,
        on: false,
      };
    case 'unavailable':
      return {
        value: copy.pushUnavailable,
        explain: copy.pushUnavailableBody,
        action: null,
        on: false,
      };
    case 'unconfigured':
      return {
        value: copy.pushUnconfigured,
        explain: copy.pushUnconfiguredBody,
        action: null,
        on: false,
      };
    case 'denied':
      // The ONE state whose button does not live in this app. `action` used to be
      // null here under «a button that cannot work is worse than none»; the rule
      // stands and does not reach this case, because `Linking.openSettings()`
      // works and it is the only door left once the OS has stopped asking.
      return {
        value: copy.pushDenied,
        explain: copy.pushDeniedBody,
        action: copy.pushOpenSettings,
        on: false,
        opensSettings: true,
      };
    case 'failed':
      return {
        value: copy.pushFailed,
        explain: copy.pushFailedBody,
        action: copy.pushRetry,
        on: false,
      };
    case 'off':
      return {
        value: copy.pushOff,
        explain: copy.pushExplained,
        action: copy.pushEnable,
        on: false,
      };
    case 'on':
      return {
        value: copy.pushOn,
        explain: copy.pushExplained,
        action: copy.pushDisable,
        on: true,
      };
  }
}

/**
 * The one line the BELL'S LIST shows when this handset is not going to ring, or
 * `null` when there is nothing worth saying there.
 *
 * ## Why this exists at all
 *
 * Measured on 2026-09-21, on a real phone: an Android that was ALREADY linked got
 * the app reinstalled, cold-started linked, and `PushGate` deliberately did not
 * ask — iOS spends that dialogue once ever, so a start that finds a stored
 * credential must not open it. Correct, and it left the permission undetermined
 * with the ONLY sentence saying so inside a row of Ajustes nobody had a reason to
 * open. The person's own report was «pero le di a permitir», and the product had
 * no way to tell them otherwise.
 *
 * So the list that exists to say «something is waiting for you» also says «and
 * this phone will not wake you for it».
 *
 * ## Why only two states
 *
 * `off`, `failed` and `denied` are the three somebody can still act on, and
 * `denied` and `failed` differ in WHERE the action is. The other three
 * (`unsupported`, `unavailable`, `unconfigured`) are facts about the runtime or
 * the build: repeating them on every visit to the bell would be a banner that
 * nobody can dismiss and nobody can fix, which is the shape of a warning people
 * learn to read past. They keep their honest sentence in Ajustes, which is where
 * somebody goes to ask the question.
 *
 * `on` returns `null`, obviously, and so does a state this module does not know:
 * the list is not the place to discover a bug in this file.
 */
export function pushNudge(
  state: PushState | null,
  copy: NoticesMessages,
): { kicker: string; title: string; action: string } | null {
  if (state !== 'off' && state !== 'denied' && state !== 'failed') return null;
  const title =
    state === 'denied'
      ? copy.pushNudgeDenied
      : state === 'failed'
        ? copy.pushFailedBody
        : copy.pushNudgeOff;
  return {
    kicker: copy.pushNudgeKicker,
    title,
    // Every one of the three is fixed on the SAME screen, even the one whose
    // button then leaves for the OS: sending somebody straight to the phone's
    // settings from here would skip the sentence that explains why.
    action: copy.pushNudgeAction,
  };
}
