// SPDX-License-Identifier: AGPL-3.0-or-later
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Location from 'expo-location';
import * as TaskManager from 'expo-task-manager';
import { Platform } from 'react-native';
import { addFix, type RecordedPoint, type Walk } from './model';
import { clearWalk, readWalk, WALK_KEY, type WalkStore, writeWalk } from './storage';

/**
 * THE NATIVE HALF: the radio, the background task and the notification.
 *
 * ## This is the reason the app stopped being an Expo Go app
 *
 * A walk from the car to a cliff edge takes ten minutes with the phone in a
 * pocket and the screen locked. Nothing in Expo Go survives that: background
 * location needs a `UIBackgroundModes` of `location` in the binary's `Info.plist`
 * and a foreground service in the Android manifest, and both are properties of a
 * BUILD. So the recorder is `startLocationUpdatesAsync` with a task registered by
 * `expo-task-manager`, and it only works in the dev client and in a store build.
 *
 * `docs/MOBILE.md`, «Grabar la ruta a pie a un spot», carries the rest.
 *
 * ## The permission is asked in TWO steps, because Apple requires it
 *
 * iOS does not let an app ask for «Siempre» first: the only dialog the system
 * shows on a cold ask is «Mientras se usa». Asking for background before there
 * is a foreground grant is a dialog nobody sees, and the answer comes back
 * denied. So `askToRecord` asks for the foreground grant when the person opens
 * the screen and for the background one when they press «Empezar» — which is
 * also when the sentence «solo mientras grabas la ruta» is true, rather than a
 * promise made before anybody asked for anything.
 *
 * **Background denied is not a failure.** The walk is still recorded, in the
 * foreground, with `watchPositionAsync`, and the screen says what that costs:
 * lock the phone and the recording stops. The alternative — refusing to record
 * at all — turns a permission the person is entitled to withhold into a feature
 * they cannot use.
 *
 * ## Every fix is written to disk before anything else happens
 *
 * `absorb` is a read-modify-write of the stored walk, and it runs inside the
 * task — which is the only code that is alive when the app is not. A listener is
 * told afterwards, and there may be none: while the screen is gone there is
 * nobody to tell, and the walk is still complete when it comes back.
 */

/** The task's name. Registered once, at module load, as `defineTask` requires. */
export const WALK_TASK = 'aerset-spot-walk';

/**
 * Three metres between fixes.
 *
 * Small enough that a switchback on a path is a curve and not a chord — the
 * whole point of a track somebody else will follow — and large enough that
 * standing still at the viewpoint does not file a hundred fixes of GPS noise.
 * It is the distance and not a time interval for the same reason: what a track
 * records is a shape, and an interval files the wait at the gate.
 */
export const POINT_EVERY_M = 3;

/** AsyncStorage as the port, exactly as `SessionProvider` wires the offline queue. */
const store: WalkStore = {
  read: (key) => AsyncStorage.getItem(key),
  write: (key, value) => AsyncStorage.setItem(key, value),
  remove: (key) => AsyncStorage.removeItem(key),
};

type Listener = (walk: Walk) => void;
const listeners = new Set<Listener>();

/** Whoever is looking at the screen right now. There may be nobody. */
export function onWalk(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** A platform fix in the API's own shape. `timestamp` is epoch milliseconds. */
export function toPoint(fix: Location.LocationObject): RecordedPoint {
  return {
    lat: fix.coords.latitude,
    lon: fix.coords.longitude,
    ele_m: fix.coords.altitude,
    at: new Date(fix.timestamp).toISOString(),
    accuracy_m: fix.coords.accuracy,
  };
}

/**
 * The tail of the write chain. **This is what keeps a fix from being lost.**
 *
 * `absorb` is a read-modify-write of one document, and the foreground path
 * (`watchPositionAsync`) delivers ONE fix per callback with nothing serialising
 * them: two callbacks a few milliseconds apart both read the walk as it was,
 * both append their own fix, and the second write wins — **one of the two metres
 * gone, with no error anywhere**. Found by driving the screen with two fixes in
 * a row through the foreground fallback: the counter said one.
 *
 * The background path hides it, because the task hands over a BATCH and one
 * batch is one fold; that is exactly what made it worth writing down rather than
 * fixing quietly, because the mechanism that has the bug is the one that only
 * runs when the person withheld a permission.
 */
let chain: Promise<unknown> = Promise.resolve();

/**
 * Fold a batch of fixes into the stored walk. **The only writer of the walk.**
 *
 * Batched because that is how the platform delivers: iOS hands over several
 * deferred fixes at once when it wakes the app, and folding them one write at a
 * time would be one write per fix at the worst possible moment.
 *
 * Serialised because of the header above. The chain swallows its own failure so
 * one unreadable document cannot wedge every fix that comes after it — a walk
 * that lost a write is still a walk.
 */
export function absorb(fixes: readonly Location.LocationObject[]): Promise<Walk | null> {
  const next = chain.then(() => fold(fixes));
  chain = next.catch(() => undefined);
  return next;
}

async function fold(fixes: readonly Location.LocationObject[]): Promise<Walk | null> {
  const stored = await readWalk(store);
  if (!stored) return null;
  let walk = stored;
  for (const fix of fixes) walk = addFix(walk, toPoint(fix));
  if (walk === stored) return stored;
  await writeWalk(store, walk);
  for (const listener of listeners) listener(walk);
  return walk;
}

TaskManager.defineTask<{ locations: Location.LocationObject[] }>(
  WALK_TASK,
  async ({ data, error }) => {
    // An error here is the platform saying it could not fix — a tunnel, a
    // provider switched off mid-walk. There is nothing to record and nothing to
    // tell anybody: the screen already prints the accuracy of the last fix, and
    // a walk that stops advancing says more than a line about a provider.
    if (error) return;
    const fixes = data?.locations ?? [];
    if (fixes.length === 0) return;
    await absorb(fixes);
  },
);

export type PermissionOutcome = {
  /** Without this there is no recording at all. */
  foreground: boolean;
  /** Without this the recording stops when the screen locks, and the screen says so. */
  background: boolean;
};

/** Step one, on opening the screen: the grant every other screen already asks for. */
export async function askForeground(): Promise<boolean> {
  const answer = await Location.requestForegroundPermissionsAsync();
  return answer.granted;
}

/**
 * Step two, on «Empezar»: the background grant, asked only once the first is in.
 *
 * The order is Apple's and it is not a preference. See the header.
 */
export async function askToRecord(): Promise<PermissionOutcome> {
  const foreground = await askForeground();
  if (!foreground) return { foreground: false, background: false };
  // ANDROID NEVER ASKS FOR THE BACKGROUND GRANT. There the recording is a
  // FOREGROUND SERVICE of type `location` (the `foregroundService` block in
  // `beginUpdates`), started on «Empezar» with the screen in front of the person,
  // and a user-initiated foreground service keeps receiving fixes with the screen
  // locked WITHOUT `ACCESS_BACKGROUND_LOCATION` — expo-location's own
  // `startLocationUpdatesAsync` only demands that grant when there is no service.
  // Holding the permission anyway would cost a background-location declaration
  // (and a video) in Google Play for something the notification already covers,
  // so the manifest does not carry it (`app.json` → `blockedPermissions`), and
  // asking for it here would only throw.
  if (Platform.OS === 'android') return { foreground: true, background: true };
  try {
    const answer = await Location.requestBackgroundPermissionsAsync();
    return { foreground: true, background: answer.granted };
  } catch {
    // A build with no background entitlement throws rather than answering
    // «denied». It is the same outcome for the person — the recording will stop
    // with the screen — so it is reported as the same thing.
    return { foreground: true, background: false };
  }
}

/** The Android notification's two lines. Copy, so it comes from the catalogue. */
export type ServiceCopy = { notificationTitle: string; notificationBody: string };

/** The foreground-only subscription, held so it can be stopped. */
let watching: Location.LocationSubscription | null = null;

/**
 * Start the radio. `background` decides WHICH of the two mechanisms runs.
 *
 * They are not layered: running both would file every fix twice, and the second
 * copy would be dropped by `addFix` for a timestamp that does not advance —
 * silently, which is the worst way to be wrong about a distance.
 */
export async function beginUpdates(copy: ServiceCopy, background: boolean): Promise<void> {
  if (background) {
    if (await Location.hasStartedLocationUpdatesAsync(WALK_TASK)) return;
    await Location.startLocationUpdatesAsync(WALK_TASK, {
      accuracy: Location.Accuracy.BestForNavigation,
      distanceInterval: POINT_EVERY_M,
      // Never. The system pauses updates «to save battery when the location is
      // unlikely to change», which is precisely what standing at a gate looking
      // for the path is — and it does not resume until significant movement, so
      // the first metres of the walk would be missing from every recording.
      pausesUpdatesAutomatically: false,
      // The blue bar on iOS. It is not a compliance line: it is how somebody
      // with the phone in a pocket can tell the recording is still running.
      showsBackgroundLocationIndicator: true,
      activityType: Location.LocationActivityType.Fitness,
      foregroundService: {
        notificationTitle: copy.notificationTitle,
        notificationBody: copy.notificationBody,
        // The service dies with the app. A notification that outlives the app it
        // belongs to is a notification nobody can act on.
        killServiceOnDestroy: true,
      },
    });
    return;
  }
  if (watching) return;
  watching = await Location.watchPositionAsync(
    { accuracy: Location.Accuracy.BestForNavigation, distanceInterval: POINT_EVERY_M },
    (fix) => {
      void absorb([fix]);
    },
  );
}

/** Stop both, whichever was running. Idempotent: «Parar» may arrive twice. */
export async function endUpdates(): Promise<void> {
  if (watching) {
    watching.remove();
    watching = null;
  }
  try {
    if (await Location.hasStartedLocationUpdatesAsync(WALK_TASK)) {
      await Location.stopLocationUpdatesAsync(WALK_TASK);
    }
  } catch {
    // Stopping a task that is not running is not an error worth a sentence: the
    // person pressed «Parar» and the radio is off, which is what they asked for.
  }
}

/** The walk on disk, untouched. `model.ts::recovered` is what the screen applies. */
export function storedWalk(): Promise<Walk | null> {
  return readWalk(store);
}

export function saveWalk(walk: Walk): Promise<void> {
  return writeWalk(store, walk);
}

/** Uploaded, or discarded. The two ways a walk stops existing. */
export function forgetWalk(): Promise<void> {
  return clearWalk(store);
}

export { WALK_KEY };
