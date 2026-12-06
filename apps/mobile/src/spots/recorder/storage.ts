// SPDX-License-Identifier: AGPL-3.0-or-later
import { isWalk, type Walk } from './model';

/**
 * The walk on disk, so a crash mid-walk is not a walk lost.
 *
 * ## Why every fix is written and not just the finished walk
 *
 * Because the failure this is here for is the one where nobody gets to press
 * «Parar»: the phone runs out of battery on the way back, iOS kills the app
 * while the screen is locked, somebody swipes it away from the switcher. In all
 * three there is no moment to save at — so the save happens as the fixes arrive,
 * in `session.ts`, and this module is only the shape of it.
 *
 * A write per batch of fixes at three metres is one write every few seconds, of
 * a JSON document that grows to a few hundred kilobytes over an hour. That is
 * the same order as `src/offline/queue.ts`, and it is measured against the
 * alternative, which is losing the walk.
 *
 * ## Why AsyncStorage and not a file
 *
 * The app already has AsyncStorage wired as a PORT — `SessionProvider` hands the
 * offline queue exactly this shape — so a second kind of storage would be a
 * second thing to mock, a second thing to clear on unlink and a second thing to
 * reason about when the disk is full. The port is also what keeps this file
 * testable under Node: nothing here imports a native module.
 *
 * ## What this file does NOT do: decide what a recovered walk means
 *
 * `readWalk` gives back exactly what was written, because it is called from two
 * places that want two different things. The background task reads it to append
 * a fix and must get the walk as it stands; the screen reads it at open and has
 * to close the leg the dead phone left hanging, which is `model.ts::recovered`
 * and is applied there. Folding the recovery in here would pause a live
 * recording on every single fix.
 */
export type WalkStore = {
  read(key: string): Promise<string | null>;
  write(key: string, value: string): Promise<void>;
  remove(key: string): Promise<void>;
};

/**
 * ONE walk at a time, and the key says nothing about which spot.
 *
 * Two walks in flight is not a state this app can be in: a person walks one
 * approach at a time, and a second recording started while the first is open
 * would leave two foreground services fighting over the same task name. The walk
 * itself carries `spotId`, so what is stored knows where it belongs.
 */
export const WALK_KEY = 'aerset.spot-walk';

/**
 * The stored walk, or `null`.
 *
 * Unreadable is `null` — the rule `readQueue` already writes down: the
 * alternative is a screen that cannot open because of a half-written document,
 * and half-written is exactly what a kill mid-write leaves behind.
 */
export async function readWalk(store: WalkStore): Promise<Walk | null> {
  const raw = await store.read(WALK_KEY);
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    return isWalk(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export async function writeWalk(store: WalkStore, walk: Walk): Promise<void> {
  await store.write(WALK_KEY, JSON.stringify(walk));
}

export async function clearWalk(store: WalkStore): Promise<void> {
  await store.remove(WALK_KEY);
}
