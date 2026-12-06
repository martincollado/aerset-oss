// SPDX-License-Identifier: AGPL-3.0-or-later
import { api } from '@/lib/api';

/**
 * The figures the public web shows about itself.
 *
 * They come from `/v1/public/stats`, that is, from the database, and not from
 * hand-written constants: the front page's argument is that the catalogue is
 * maintained and that the community grows, and that argument is worth however
 * current the number beside it is. Every spot somebody publishes bumps it.
 *
 * ## If the API does not answer, the section is painted WITHOUT numbers
 *
 * `null` is not an error to be handled upstairs: it is «hoy no puedo decir
 * cuántos son». The sections handle it by hiding the counters and leaving the
 * text, which is still true. Both alternatives are worse: showing a «—» where
 * there should be a figure looks like a failure, and leaving the last good
 * numbers written in the code is exactly what we came here to remove.
 */
export interface PublicStats {
  reglas: number;
  aerodromos: number;
  areas_protegidas: number;
  corpus_documentos: number;
  corpus_fragmentos: number;
  modelos_equipo: number;
  spots: number;
  spots_semana: number;
  comunidades: number;
}

/** The figures, or `null` if right now they cannot be known. */
export async function getStats(): Promise<PublicStats | null> {
  return api.get<PublicStats>('/v1/public/stats').catch(() => null);
}

/**
 * `3796` → `3.796`.
 *
 * With a thousands separator and in Spanish: four digits in a row read like a
 * code, and the figure is there precisely so it reads as a quantity.
 *
 * BY HAND AND NOT `toLocaleString('es-ES')`: a regex in threes depends neither
 * on the locale data the image carries nor on the runtime version running it.
 *
 * **Amendment of 2026-08-20 (issue #226, the owner's decision).** The premise
 * this rule cited —«el contenedor no lleva ICU completo»— is MEASURED and it is
 * false: `node:26-alpine` carries ICU 78.3 on both architectures and in the
 * container running right now, so `Intl` is good for dates **and** for numbers
 * (i18n dossier §2.1, measured against the image of both webs). **The rule
 * stays and what changes is its reason**, which is the good one and is still
 * true: it is painted by hand so the format does not depend on the runtime
 * version, and because a column needs its decimals FIXED, which a library does
 * not promise between versions. This is an amendment of the RULE and not a
 * licence to rewrite: not a line of code has moved here.
 */
export function miles(n: number): string {
  return n.toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
}

/**
 * Below this many published spots the front page's community section does not
 * paint itself: a map of Spain with two lonely pins says «nobody is here» far
 * louder than any figure, and it says it in the very section that exists to
 * prove the opposite. The reasoning in full lives in `Comunidad.astro`.
 *
 * It lives HERE and not there because the page that mounts the section has to
 * ask the same question: the sections are numbered by hand (`// 01`, `// 02`…)
 * and a section that hides itself takes its numeral with it — measured in the
 * oleada 66 review, the front page read `01, 02, 04` with the API down, which
 * is the same bug `CtaFinal` already carries written in its own docstring for
 * `/producto`. Two copies of the threshold would drift; one is asked twice.
 */
export const MIN_SPOTS_TO_SHOW_COMMUNITY = 5;

/** Whether the community section earns its place with today's figures. */
export function communityIsWorthShowing(spots: number | null | undefined): boolean {
  return (spots ?? 0) >= MIN_SPOTS_TO_SHOW_COMMUNITY;
}
