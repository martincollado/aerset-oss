// SPDX-License-Identifier: AGPL-3.0-or-later
import type { EquipmentModel } from '@/lib/api';

/**
 * THE 3D MODEL OF A CATALOGUE AIRCRAFT, as the product reads it (issue #273).
 *
 * Nothing here is a registry any more: the file is uploaded from the back
 * office, the worker optimises it and the API publishes `has_model` with the
 * credit beside it (`EquipmentModel`). What this module owns is the SHAPE the
 * two viewers take, and the one translation — a catalogue row into it — so
 * the catalogue page and the replay page cannot compose the address or the
 * credit differently.
 *
 * ## The credit is a licence obligation — and own work has none
 *
 * A model with a credit is somebody else's work under a Creative Commons
 * licence that demands the author be named wherever the work is shown, the
 * same discipline as the PNOA attribution on the maps. A model with NO credit
 * is the owner's own work (amended 2026-09-19: «si yo modelo en Blender un
 * dron no tengo por qué atribuir a nadie») and the screens print nothing under
 * it but the note that a mesh represents an aircraft and certifies nothing.
 * `has_model` alone decides whether there is a viewer; the credit decides
 * what is written beneath it. The `licenceUrl` is derived from the licence's
 * label for the handful of Creative Commons labels, and falls back to the
 * work's own page, which states its licence.
 *
 * ## It is a model OF the aircraft and not the manufacturer's
 *
 * The catalogue photo rule (#135) with a twist: a community model REPRESENTS
 * the airframe well enough to show its attitude, and certifies nothing. The
 * screens say so beside the credit.
 */
export interface AircraftModel3D {
  /** The served address of the optimised `.glb`, through the studio's proxy. */
  url: string;
  /** What the viewer calls it: the catalogue's brand and model. */
  title: string;
  /** The credit, or `null` for own work — the three go together. */
  credit: ModelCredit | null;
  /**
   * Radians to rotate the file about Y so that its nose points to +Z (the
   * frame `attitude.ts` assumes). A quarter turn chosen in the back office by
   * looking at the viewer, or measured by the worker on the file; the API
   * resolves the two and carries the result in degrees.
   */
  yawOffset: number;
}

export interface ModelCredit {
  author: string;
  /** The page the credit links to: the WORK, not the author's profile — or the
   *  licence deed when the work has no page of its own. */
  sourceUrl: string;
  licence: string;
  licenceUrl: string;
}

/** The Creative Commons deeds, by the label the back office stores. */
const LICENCE_URLS: Record<string, string> = {
  'CC BY 4.0': 'https://creativecommons.org/licenses/by/4.0/',
  'CC BY-SA 4.0': 'https://creativecommons.org/licenses/by-sa/4.0/',
  'CC BY-NC 4.0': 'https://creativecommons.org/licenses/by-nc/4.0/',
  'CC0 1.0': 'https://creativecommons.org/publicdomain/zero/1.0/',
};

/** Where the studio fetches a model's file: the proxy beside the photo's. */
export function modelUrl(modelId: string, version: string | null): string {
  // The version is part of the ADDRESS and not a cache hint: the proxy sends
  // the file `immutable` for a year, and measured in stg on 2026-09-20 an
  // address without it kept every browser on the old derivative after the
  // worker had rebuilt the model — the propellers stayed still after the fix
  // that made them spin. A new key is a new address.
  const base = `/api/catalogo/${modelId}/modelo`;
  return version ? `${base}?v=${encodeURIComponent(version)}` : base;
}

/**
 * A catalogue row's 3D model, or `null` — and `null` is the normal case.
 *
 * `has_model` alone decides. The credit is what the row carries: an author
 * makes one (its licence and page may be missing, and then the deed or the
 * label stands in); no author is own work and `credit` is `null`.
 */
export function aircraftFromCatalogue(m: EquipmentModel): AircraftModel3D | null {
  if (!m.has_model) return null;
  return {
    url: modelUrl(m.id, m.model_version),
    title: `${m.brand} ${m.model}`,
    credit: creditOf(m),
    yawOffset: ((m.model_yaw_deg ?? 0) * Math.PI) / 180,
  };
}

function creditOf(m: EquipmentModel): ModelCredit | null {
  if (!m.model_author) return null;
  const licence = m.model_licence ?? '';
  const deed = LICENCE_URLS[licence];
  return {
    author: m.model_author,
    licence,
    licenceUrl: deed ?? m.model_source_url ?? '',
    sourceUrl: m.model_source_url ?? deed ?? '',
  };
}

/** Folds a brand and a model name the way the catalogue and a DJI log spell them. */
export function modelKey(brand: string | null, model: string | null): string {
  return `${brand ?? ''} ${model ?? ''}`.toLowerCase().replace(/\s+/g, ' ').trim();
}

/** Brands whose name a log may or may not write in front of the model's. */
const BRAND_PREFIXES = ['dji '];

/**
 * The catalogue row a flight's aircraft name points at, or `null`.
 *
 * A DJI log is not consistent about the brand — the reference record writes
 * `aircraft_name: "DJI Mini 3 Pro"`, the owner's own imports write «Mini 3
 * Pro» (measured on the local flight of 2026-05-31) — so a bare name is tried
 * with each known brand in front of it, and a branded one without.
 */
export function catalogueRowFor(
  aircraftName: string | null,
  rows: EquipmentModel[],
): EquipmentModel | null {
  const key = modelKey(aircraftName, null);
  if (!key) return null;
  const candidates = [key];
  for (const brand of BRAND_PREFIXES) {
    candidates.push(key.startsWith(brand) ? key.slice(brand.length) : brand + key);
  }
  for (const c of candidates) {
    const hit = rows.find((r) => modelKey(r.brand, r.model) === c);
    if (hit) return hit;
  }
  return null;
}
