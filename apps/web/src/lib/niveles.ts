// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The community's level ladder — a MIRROR of the server's, and therefore DATA.
 *
 * ## Why it is not in the message catalogue
 *
 * `aerset_domain.spots::LEVELS` is the authority and the API already answers
 * `level_name` out of it, which is what `/studio/spots` prints in its big
 * figure. This table is read for one thing only: to say what the NEXT rung is
 * called. Translating it would give the same person two names for one level —
 * the served one in the card and a translated one in the sentence right below —
 * which is the #65 failure with a passport, the same argument that keeps the
 * four plan names out of the catalogue.
 *
 * So it lives here, beside `capacidades.ts`, `planes.ts` and `preguntas.ts`, in
 * the family of files that hold words on purpose because those words are read
 * by CODE and mirror something the server owns. It came out of the page on
 * 2026-08-24 (issue #226, phase 3): a migrated screen may carry no inline copy,
 * and a table that is deliberately NOT copy still looks like copy to the guard
 * that sweeps for it — moving it is what makes both statements true at once.
 *
 * **It may only be edited together with the domain's tuple, and since
 * 2026-08-24 something checks that.** It used to say the two were «not crossed
 * by a test today», which is an admission and not a guard — the same sentence
 * `test_maplibre_twins.py` was written to delete. What an out-of-date copy here
 * produces is a sentence promising a level that never arrives, in a page that
 * returns 200, with nothing red anywhere; the cross is
 * `packages/shared-domain/tests/test_community_levels.py`, and it compares the
 * thresholds, the names AND the order, because `nextLevel` is a `find`.
 */
export interface Nivel {
  /** Accumulated points at which the rung is reached. */
  at: number;
  /** What the server calls it. Not translated; see the header. */
  name: string;
}

export const LEVELS: readonly Nivel[] = [
  { at: 0, name: 'Novato' },
  { at: 50, name: 'Explorador' },
  { at: 150, name: 'Cartógrafo' },
  { at: 400, name: 'Veterano' },
  { at: 1000, name: 'Leyenda' },
];

/** The next rung up from an accumulated total, or `null` at the top. */
export function nextLevel(points: number): Nivel | null {
  return LEVELS.find((level) => level.at > points) ?? null;
}
