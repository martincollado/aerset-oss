// SPDX-License-Identifier: AGPL-3.0-or-later
import Constants from 'expo-constants';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { Platform } from 'react-native';
import type { AersetClient } from '@/api/client';
import { type ExpoEnvironment, type PushFacts, projectIdOf, runsInExpoGo } from './push-state';

/**
 * The native half of the push channel: the permission, the token, and the two
 * listeners.
 *
 * Everything that can be DECIDED lives in `push-state.ts`, which is pure and
 * tested. What is left here is the part that talks to the OS and to Expo, and it
 * is written so that every failure is a STATE and never an exception: a phone
 * that cannot be rung still has the bell inside the app, which is the channel
 * that never fails.
 *
 * ## Why the gate reads TWO fields of `expo-constants` and not one
 *
 * Wave 75, from the owner's phone: a DEVELOPMENT CLIENT — not Expo Go — showed
 * «no disponibles en Expo Go» with `extra.eas.projectId` sitting in `app.json`
 * and the APNs key already on EAS. Two separate defects, both here:
 *
 * 1. **The id was looked for in one place and Expo looks in two.**
 *    `getExpoPushTokenAsync` resolves `Constants.easConfig?.projectId ||
 *    Constants.expoConfig?.extra?.eas?.projectId` (its own source, in this
 *    tree). Those are two different halves of the manifest: `easConfig` is
 *    `manifest2.extra.eas`, which is what a SERVED manifest carries, while
 *    `expoConfig` is `manifest2.extra.expoClient` — or, on an EMBEDDED launch,
 *    the `app.config` baked into the binary at native build time
 *    (`expo-constants/scripts/getAppConfig.js`), which describes the tree the
 *    build was compiled from and not the one on this laptop today. A gate that
 *    reads only the second refuses on runtimes where the call would have worked.
 *    `projectIdOf` now reads both, in Expo's own order.
 * 2. **«No project id» was being reported as «Expo Go».** They are not the same
 *    question. Expo Go since SDK 53 has no remote push channel AT ALL — the
 *    installed application is Expo Go, so a device token minted inside it rings
 *    Expo's app and not this one — and it is detected for what it is
 *    (`appOwnership === 'expo'`), not for a missing field. `executionEnvironment`
 *    cannot do it: it answers `'storeClient'` for Expo Go AND for a dev client.
 *
 * So the four hosts now land where they should: **simulator** →
 * `unsupported` (`Device.isDevice`, decided first, because nothing else is true
 * there), **Expo Go** → `unavailable`, **dev client / TestFlight / store** →
 * registers, and a build of ours that somehow went out with no id →
 * `unconfigured`, which is a sentence and not a button that throws.
 */

/** What the API's `platform` column accepts. `null` on the web, which is neither. */
export const PUSH_PLATFORM: 'ios' | 'android' | null =
  Platform.OS === 'ios' ? 'ios' : Platform.OS === 'android' ? 'android' : null;

/**
 * The three fields of `Constants` this app reads, named one by one.
 *
 * Spelled out rather than passing `Constants` whole, and that is the point: the
 * list is the app's whole dependency on `expo-constants` for this feature, and
 * the same three fields are what `push-state.test.ts` hands the pure half when
 * it plays Expo Go, a development client and a store build.
 */
function environment(): ExpoEnvironment {
  return {
    appOwnership: Constants.appOwnership,
    easConfig: Constants.easConfig,
    expoConfig: Constants.expoConfig as ExpoEnvironment['expoConfig'],
  };
}

/** The Expo project this build belongs to, or `null`. See `projectIdOf`. */
export function expoProjectId(): string | null {
  return projectIdOf(environment());
}

/** Whether the app is running inside Expo Go. See `runsInExpoGo`. */
export function inExpoGo(): boolean {
  return runsInExpoGo(environment());
}

/**
 * A foreground push shows OUR banner and not the system's.
 *
 * `shouldShowBanner: false` on purpose: the app is open and looking at the very
 * screen the notice is about is the ordinary case, so the OS's banner would cover
 * the thing it is announcing. `PushBanner` paints a `Notice` inside the app
 * instead, which can be tapped and, unlike the OS's, is the app's own typography.
 * The sound is kept — the pilot may have the phone in a pocket with the app open.
 */
export function configurePushHandler(): void {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowBanner: false,
      shouldShowList: true,
      shouldPlaySound: true,
      shouldSetBadge: false,
    }),
  });
}

/** The OS's answer, folded into the three words `push-state.ts` reads. */
async function permission(ask: boolean): Promise<PushFacts['permission']> {
  const current = await Notifications.getPermissionsAsync();
  if (current.granted) return 'granted';
  // `canAskAgain === false` is a NO that this screen cannot undo, so it is
  // reported as `denied` rather than as «not asked yet»: the difference matters
  // because one of the two has a button and the other has a sentence.
  if (!current.canAskAgain) return 'denied';
  if (!ask) return 'undetermined';
  const asked = await Notifications.requestPermissionsAsync();
  return asked.granted ? 'granted' : asked.canAskAgain ? 'undetermined' : 'denied';
}

/**
 * What state the row is in, without registering anything.
 *
 * `ask` is `false` here always: reading the state must never open a dialogue. The
 * one place that asks is `enablePush`, behind a button somebody pressed.
 */
export async function readPushFacts(registered: boolean, wanted: boolean): Promise<PushFacts> {
  return {
    device: Device.isDevice && PUSH_PLATFORM !== null,
    expoGo: inExpoGo(),
    project: expoProjectId() !== null,
    permission: await permission(false),
    registered,
    wanted,
  };
}

/**
 * Ask, mint a token and hand it to the API. `false` when any of the three
 * refuses, and never a throw.
 *
 * `ask` is what separates the two callers. **On LINK it is `true`**: somebody has
 * just deliberately connected this phone to a studio, which is the one moment the
 * question «may we tell you when something happens» explains itself. **On a cold
 * start it is `false`**, and that is a decision rather than caution: iOS shows the
 * permission dialogue ONCE ever, so an app that spends it on a launch nobody
 * asked for has spent it on a screen the person was not reading. When permission
 * is already granted, a cold start registers silently — which is what keeps the
 * token fresh after the OS rotates it.
 */
export async function enablePush(
  client: AersetClient,
  { ask }: { ask: boolean },
): Promise<boolean> {
  const project = expoProjectId();
  // Expo Go is refused HERE too and not only in the row: `PushGate` calls this on
  // every cold start with nothing on screen, and inside Expo Go the token that
  // came back would name Expo's application.
  if (!project || inExpoGo() || !PUSH_PLATFORM || !Device.isDevice) return false;
  try {
    if ((await permission(ask)) !== 'granted') return false;
    const token = await Notifications.getExpoPushTokenAsync({ projectId: project });
    if (!token?.data) return false;
    const { error } = await client.POST('/v1/devices/push-token', {
      body: {
        token: token.data,
        platform: PUSH_PLATFORM,
        app_version: Constants.expoConfig?.version ?? null,
      },
    });
    if (error) return false;
    // The switch and the registration are turned on TOGETHER, because the row in
    // Ajustes is one row: a handset registered against a person who has said «no
    // pushes» would be a screen showing «encendidos» over a channel that is off.
    await client.PATCH('/v1/devices/preferences', { body: { notices_by_push: true } });
    return true;
  } catch (failure) {
    // Said out loud in development and nowhere else, the rule `SessionProvider`
    // already follows: on a phone this is «los avisos no están encendidos», and
    // for whoever is running the app against a laptop it is a cause.
    if (__DEV__) console.warn('push: could not register', String(failure));
    return false;
  }
}

/**
 * This phone stops being rung: the registration is deleted AND the person's
 * switch goes off.
 *
 * Both, and in that order. Deleting alone would leave the switch claiming the
 * channel is on; flipping the switch alone would leave a row in the studio's
 * table for a phone that is not listening. Neither throws: the caller repaints
 * from what the API answers next.
 */
export async function disablePush(client: AersetClient): Promise<boolean> {
  try {
    const project = expoProjectId();
    if (project && !inExpoGo() && PUSH_PLATFORM && Device.isDevice) {
      const token = await Notifications.getExpoPushTokenAsync({ projectId: project });
      if (token?.data) {
        await client.DELETE('/v1/devices/push-token/{token}', {
          params: { path: { token: token.data } },
        });
      }
    }
    await client.PATCH('/v1/devices/preferences', { body: { notices_by_push: false } });
    return true;
  } catch (failure) {
    if (__DEV__) console.warn('push: could not unregister', String(failure));
    return false;
  }
}

/**
 * Unlinking: forget the token before the credential goes.
 *
 * **Belt AND braces, and both are needed.** The FK cascade of migration 0118
 * takes the row when the `extension_tokens` row is DELETED — but unlinking
 * REVOKES, and revoking deliberately keeps the row («the row is the audit
 * trail»). What stops the phone being rung after that is the JOIN inside
 * `app_platform_push_tokens()`, on the server. This is the fast path: it leaves
 * no row behind at all, and it is best-effort because a phone with no line still
 * has to be able to unlink.
 */
export async function forgetThisPhone(client: AersetClient): Promise<void> {
  await disablePush(client);
}

/** The two listeners, handed to the banner. Re-exported so it is the only file
 * in the app that names `expo-notifications`. */
export const onPushReceived = Notifications.addNotificationReceivedListener;
export const onPushTapped = Notifications.addNotificationResponseReceivedListener;

/** What a push of ours carries in `data` (`jobs/notice_push.py::expo_message`). */
export type PushPayload = { href?: string | null; kind?: string | null; id?: string | null };

/** The payload of a notification, or an empty one. Never throws on a stranger. */
export function payloadOf(data: unknown): PushPayload {
  if (!data || typeof data !== 'object') return {};
  const { href, kind, id } = data as PushPayload;
  return {
    href: typeof href === 'string' ? href : null,
    kind: typeof kind === 'string' ? kind : null,
    id: typeof id === 'string' ? id : null,
  };
}
