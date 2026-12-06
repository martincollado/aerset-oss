// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The gates that wait for the end of the beta (issue #306), on the web's side.
 *
 * The owner's decision of 2026-09-23: the September features get their plan,
 * printed on `/precios`, and **none of these doors closes during the closed
 * beta**. ONE environment key decides it, `PLAN_GATES_ENFORCED`, read here by
 * `lib/config.ts` and by the API out of the SAME ConfigMap key, so a screen and a
 * route cannot disagree about whether a door is shut.
 *
 * ## Why this file imports nothing
 *
 * So `node --test` can run it and so the two states of the switch are pinned by
 * a test instead of by a hand-edited environment. `capacidades.ts` hands it the
 * switch; this only knows WHICH gates wait and what waiting means.
 *
 * ## The list is a mirror, not a decision
 *
 * The authority is `entitlements.DEFERRED_GATES` in Python;
 * `test_plan_gates_switch.py` crosses the two and fails if they part. A gate that
 * is here and not there would be marked open on a screen that the API closes —
 * the 402 as the first news of a plan, which is #65 again.
 */
export const DEFERRED_GATES = [
  'advanced_weather',
  'flight_3d',
  'gnss_terrain',
  'cadastre_heights',
  'equipment_labels',
] as const;

export type DeferredGate = (typeof DEFERRED_GATES)[number];

/** Whether this column waits for the end of the beta. */
export function isDeferredGate(key: string): key is DeferredGate {
  return (DEFERRED_GATES as readonly string[]).includes(key);
}

/**
 * Whether a capability the plan table closes is ACTUALLY closed right now.
 *
 * Any gate that is not deferred closes as it always did, whichever way the
 * switch is set — `extended_forecast`, the storyboards and the rest are not this
 * decision. A deferred one closes only once `enforced` is on.
 */
export function gateCloses(key: string, enforced: boolean): boolean {
  return enforced || !isDeferredGate(key);
}
