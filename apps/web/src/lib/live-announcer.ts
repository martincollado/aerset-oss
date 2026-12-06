// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the ANNOUNCER — the twin of
 * `aerset_domain/live_announcer.py`, held equal by the golden file. It lives in
 * `packages/live-core/announcer.ts` since the phone speaks it too (the system voice
 * of the iPad has to say the alert in the pilot's style with no network), and its
 * words are GENERATED there by `scripts/gen_live_announcer_words.py`.
 */
export * from '../../../../packages/live-core/announcer.ts';
