// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The vocabulary of a shoot's connectivity (issue #305), in ONE place for the web.
 *
 * It mirrors `aerset_domain/mobile_coverage.py` and the CHECKs of migration
 * 0145; `packages/shared-domain/tests/test_mobile_coverage.py` crosses the three,
 * so a value added in one of them and not in the others is a red test and not a
 * checkbox the database refuses. It imports NOTHING, so a test runner and any
 * page can read it (the rule of `packages/numbers`).
 *
 * The ORDER is the domain's: the API folds every submission into it, so a form
 * painted in this order shows back exactly what was stored.
 */

/** What the crew needs a network FOR at the pilot's point. */
export const CONNECTIVITY_NEEDS = [
  'network_rtk',
  'live_stream',
  'telemetry',
  'field_downloads',
] as const;
export type ConnectivityNeed = (typeof CONNECTIVITY_NEEDS)[number];

/** After the shoot, what the pilot found. The pilot's word, never ours. */
export const COVERAGE_OBSERVED = ['present', 'intermittent', 'absent'] as const;
export type CoverageObserved = (typeof COVERAGE_OBSERVED)[number];

/** The width of the note — the form field's, and the CHECK's. */
export const NOTE_MAX_CHARS = 500;

/** Only the values this module knows, in its order and without repeats. What a
 *  form posts is the browser's word, so it is filtered before it is sent. */
export function knownNeeds(values: readonly string[]): ConnectivityNeed[] {
  return CONNECTIVITY_NEEDS.filter((need) => values.includes(need));
}

/** A posted observation, or `null` for «not noted» and for anything unknown. */
export function knownObserved(value: string | null | undefined): CoverageObserved | null {
  return (COVERAGE_OBSERVED as readonly string[]).includes(value ?? '')
    ? (value as CoverageObserved)
    : null;
}
