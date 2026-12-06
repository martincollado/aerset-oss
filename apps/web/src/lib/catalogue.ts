// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The studio catalogue's logic that is not markup (issue #276).
 *
 * Three questions, answered once so the grid, the model page and the «add to my
 * kit» page cannot answer them differently:
 *
 * - **Which shelf** a catalogue row sits on, and in which order the shelves go.
 *   The URL carries a Spanish slug (`?tipo=baterias`) because it is an address a
 *   person reads and shares; the code keys on the enum.
 * - **How many of this model the studio already owns**, counted by
 *   `catalog_model_id` — the link the inventory keeps when a unit was added from
 *   the catalogue (#78). A unit typed by hand and later matched by brand+model is
 *   linked the same way by the API, so it counts too.
 * - **What flies with an aircraft**: the components worth offering right after
 *   adding one. The catalogue has NO compatibility table (owner's decision,
 *   2026-09-23: suggest by name and brand, never claim a fit), so the ranking is a
 *   SUGGESTION and the screen always offers «see every component» beside it.
 *
 * It imports types only, so an island could take it without pulling the API
 * client — the rule `packages/numbers` follows.
 */

import type { Equipment, EquipmentCategory, EquipmentModel } from '@/lib/api';

/** The shelves, in the order a pilot looks for things: aircraft first. */
export const SHELVES: readonly { slug: string; category: EquipmentCategory }[] = [
  { slug: 'drones', category: 'DRONE_STAB' },
  { slug: 'fpv', category: 'DRONE_FPV' },
  { slug: 'camaras', category: 'CAMERA' },
  { slug: 'baterias', category: 'BATTERY' },
  { slug: 'mandos', category: 'REMOTE' },
  { slug: 'gimbals', category: 'GIMBAL' },
  { slug: 'opticas', category: 'LENS' },
  { slug: 'filtros', category: 'FILTER' },
  { slug: 'accesorios', category: 'ACCESSORY' },
];

const AIRCRAFT: ReadonlySet<EquipmentCategory> = new Set(['DRONE_STAB', 'DRONE_FPV']);

export function isAircraft(category: EquipmentCategory): boolean {
  return AIRCRAFT.has(category);
}

/** The shelf a `?tipo=` names, or `null` for «everything» and for a slug we do not know. */
export function shelfFor(slug: string | null | undefined): EquipmentCategory | null {
  return SHELVES.find((s) => s.slug === slug)?.category ?? null;
}

export function slugFor(category: EquipmentCategory): string {
  return SHELVES.find((s) => s.category === category)?.slug ?? 'accesorios';
}

/** Lower case, no accents, single spaces: what a search compares. */
export function fold(text: string): string {
  return text
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .trim();
}

/**
 * Whether a row answers a search. Every word typed has to appear somewhere in
 * «brand model», in any order: «mini 4 bateria» finds «DJI Batería Mini 4 Pro».
 */
export function matches(model: EquipmentModel, query: string): boolean {
  const words = fold(query).split(' ').filter(Boolean);
  if (words.length === 0) return true;
  const haystack = fold(`${model.brand} ${model.model}`);
  return words.every((w) => haystack.includes(w));
}

/** How many units of each catalogue row the studio owns, keyed by the row's id. */
export function ownedByModel(equipment: readonly Equipment[]): Map<string, number> {
  const owned = new Map<string, number>();
  for (const item of equipment) {
    if (!item.catalog_model_id) continue;
    owned.set(item.catalog_model_id, (owned.get(item.catalog_model_id) ?? 0) + 1);
  }
  return owned;
}

/**
 * The shelves whose SAME-BRAND rows are worth offering after an aircraft even
 * when their name does not name it: a controller or a case goes with any aircraft
 * of the brand. Batteries and filters are cut for ONE airframe, so they enter
 * only when their name names this one — otherwise «Batería … Air 3» lands next to
 * a Mini 4 Pro. Cameras, lenses and gimbals are ground kit and follow the same
 * rule.
 */
const GENERIC_KIT: ReadonlySet<EquipmentCategory> = new Set(['REMOTE', 'ACCESSORY']);

/** A name as whole words: «air 3s» is ["air", "3s"], so «3» does not match «3S». */
function wordsOf(text: string): string[] {
  return fold(text)
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean);
}

/**
 * The words of an aircraft's name that identify it among its siblings: «Mini 4
 * Pro» and not «DJI». A component whose name carries ALL of them, as WHOLE words,
 * was made for it — «Batería de Vuelo Inteligente Mini 4 Pro», «Juego de filtros
 * ND Mini 4 Pro». Whole words and not substrings: «Air 3» is inside «Air 3S».
 */
function identifyingWords(aircraft: EquipmentModel): string[] {
  const brand = fold(aircraft.brand);
  return wordsOf(aircraft.model).filter((w) => w !== brand);
}

/**
 * The components worth offering after adding `aircraft`, best first.
 *
 * Two tiers, and the order is the whole of the claim: (1) the component's name
 * carries every identifying word of the aircraft's, whatever its shelf; (2) same
 * brand, on the generic shelves (controllers and accessories). Everything else is left out — the screen links to the full
 * shelves for that. Within a tier the shelves keep their usual order, then the
 * name. Aircraft are never suggested as components of an aircraft.
 */
export function suggestComponents(
  aircraft: EquipmentModel,
  catalogue: readonly EquipmentModel[],
  limit = 6,
): EquipmentModel[] {
  const words = identifyingWords(aircraft);
  const brand = fold(aircraft.brand);
  const shelfRank = (c: EquipmentCategory) => SHELVES.findIndex((s) => s.category === c);
  const scored = catalogue
    .filter((m) => !isAircraft(m.category))
    .map((m) => {
      const name = new Set(wordsOf(m.model));
      const named = words.length > 0 && words.every((w) => name.has(w));
      const sameBrand = fold(m.brand) === brand && GENERIC_KIT.has(m.category);
      return { m, score: named ? 2 : sameBrand ? 1 : 0 };
    })
    .filter((x) => x.score > 0);
  scored.sort(
    (a, b) =>
      b.score - a.score ||
      shelfRank(a.m.category) - shelfRank(b.m.category) ||
      a.m.model.localeCompare(b.m.model),
  );
  return scored.slice(0, limit).map((x) => x.m);
}
