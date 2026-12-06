// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): the offline PACKAGE in this BROWSER — what the screen keeps so it
 * degrades and never breaks.
 *
 * The shape, its version and the rule that a package that cannot be vouched for is
 * not painted live once, in `packages/live-core/package.ts`, shared with the phone
 * (which keeps the same package in `AsyncStorage`). What is the web's is WHERE it is
 * kept: this browser's `localStorage`, per shoot, every read and write wrapped — a
 * private window or a full quota must leave the screen working, only without the
 * package.
 */

import {
  type LivePackage as CorePackage,
  pack,
  packageKey,
  unpack,
} from '../../../../packages/live-core/package.ts';
import type { LiveChecklist, SessionEventIn, ShootLive, ShootSession } from './live.ts';

export {
  PACKAGE_VERSION,
  type PackedZone,
  pack,
  packageKey,
  unpack,
} from '../../../../packages/live-core/package.ts';

export type LivePackage = CorePackage<ShootLive, LiveChecklist, ShootSession, SessionEventIn>;

/** Store it; `bytes` on success, `null` when the browser refused (quota, private mode). */
export function savePackage(p: LivePackage): number | null {
  const { text, bytes } = pack(p);
  try {
    localStorage.setItem(packageKey(p.shootId), text);
    return bytes;
  } catch {
    return null;
  }
}

export function loadPackage(shootId: string): LivePackage | null {
  try {
    return unpack<ShootLive, LiveChecklist, ShootSession, SessionEventIn>(
      localStorage.getItem(packageKey(shootId)),
      shootId,
    );
  } catch {
    return null;
  }
}
