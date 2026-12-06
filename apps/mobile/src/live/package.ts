// SPDX-License-Identifier: AGPL-3.0-or-later
import AsyncStorage from '@react-native-async-storage/async-storage';
import { type LivePackage as CorePackage, pack, packageKey, unpack } from './core';
import type { LiveChecklist, PendingEvent, SessionEventIn, ShootLive, ShootSession } from './model';

/**
 * «Rodando» (#341): the offline PACKAGE on the phone — what the command post keeps so
 * it degrades and never breaks when the valley eats the signal.
 *
 * The shape, its version and the rule that a package that cannot be vouched for is
 * not painted are SHARED with the web (`packages/live-core/package.ts`). What is the
 * phone's is where it lives: `AsyncStorage`, per shoot — on disk, so it survives the
 * app being killed in a pocket, which `localStorage` in a browser tab does not
 * promise. Every read and write is wrapped: a full disk costs the package, never the
 * screen.
 *
 * The map's tiles are not in it: MapLibre keeps its own tile cache of what it has
 * already drawn, and the screen says «caché del mapa» rather than «mapa guardado».
 */
export type LivePackage = CorePackage<ShootLive, LiveChecklist, ShootSession, SessionEventIn>;

export async function loadPackage(shootId: string): Promise<LivePackage | null> {
  try {
    return unpack<ShootLive, LiveChecklist, ShootSession, SessionEventIn>(
      await AsyncStorage.getItem(packageKey(shootId)),
      shootId,
    );
  } catch {
    return null;
  }
}

/** Store it; the bytes it takes on success, `null` when the device refused. */
export async function savePackage(p: LivePackage): Promise<number | null> {
  const { text, bytes } = pack(p);
  try {
    await AsyncStorage.setItem(packageKey(p.shootId), text);
    return bytes;
  } catch {
    return null;
  }
}

export type { PendingEvent };
