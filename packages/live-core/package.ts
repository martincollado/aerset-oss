// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): the offline PACKAGE — what the screen keeps so it degrades and
 * never breaks.
 *
 * When the session starts (and after every good answer while it runs) the screen
 * stores the last live answer, the checklist, the zones it draws and the session,
 * WITH THE TIME IT SAVED THEM. With no signal it paints that, and every datum keeps
 * saying how old it is: the light is arithmetic and stays true, the checklist is the
 * pilot's own, the forecast is a forecast — the traffic, new NOTAM and the Kp are
 * switched off, because an old position of an aircraft is a lie about where it is.
 *
 * ## Where it lives, and what it is NOT
 *
 * In each device's own storage, per shoot — the browser's `localStorage`
 * (`apps/web/src/lib/live-package.ts`), the phone's `AsyncStorage`
 * (`apps/mobile/src/live/package.ts`). It is a per-device convenience, not the
 * record: the session and its events are the API's (`shoot_sessions`), and a mark
 * made offline is QUEUED here and sent with its own time when the signal returns.
 * What is SHARED is this file: the shape, its version, and the rule that a package
 * that cannot be vouched for is not painted. The types of what it carries are each
 * client's own wire types, so the shape is generic on them.
 *
 * The base map's tiles are NOT in the package: they are whatever the HTTP cache of
 * the browser, or MapLibre's own tile cache on the phone, already holds from
 * having drawn them. The screens say so rather than «mapa guardado».
 */

export const PACKAGE_VERSION = 1;

/** A zone as the map draws it: the outline and the three facts its label needs. */
export interface PackedZone {
  name: string | null;
  identifier: string | null;
  kind: string | null;
  lower: number | null;
  lower_reference: string | null;
  upper: number | null;
  upper_reference: string | null;
  applies_at_height: boolean | null;
  rings: number[][][];
}

export interface LivePackage<Live = unknown, Checklist = unknown, Session = unknown, Event = unknown> {
  version: number;
  shootId: string;
  /** When it was written, ms. The age everything in it is painted with. */
  savedAt: number;
  live: Live | null;
  checklist: Checklist | null;
  zones: PackedZone[];
  session: Session | null;
  /** Marks and alerts made with no signal, waiting to be sent with their own time. */
  pending: { session: string; event: Event }[];
}

export function packageKey(shootId: string): string {
  return `aerset.rodando.${shootId}`;
}

/** Serialise, and measure: the screen prints the size it keeps. */
export function pack(p: LivePackage<unknown, unknown, unknown, unknown>): {
  text: string;
  bytes: number;
} {
  const text = JSON.stringify(p);
  return { text, bytes: new TextEncoder().encode(text).length };
}

/**
 * Read a stored package back, or `null` — for another shoot, another version or a
 * string that is not one. A package that cannot be vouched for is not painted.
 */
export function unpack<Live, Checklist, Session, Event>(
  raw: string | null,
  shootId: string,
): LivePackage<Live, Checklist, Session, Event> | null {
  if (!raw) return null;
  try {
    const p = JSON.parse(raw) as Partial<LivePackage<Live, Checklist, Session, Event>>;
    if (p.version !== PACKAGE_VERSION || p.shootId !== shootId) return null;
    if (typeof p.savedAt !== 'number') return null;
    return {
      version: PACKAGE_VERSION,
      shootId,
      savedAt: p.savedAt,
      live: p.live ?? null,
      checklist: p.checklist ?? null,
      zones: Array.isArray(p.zones) ? p.zones : [],
      session: p.session ?? null,
      pending: Array.isArray(p.pending) ? p.pending : [],
    };
  } catch {
    return null;
  }
}
