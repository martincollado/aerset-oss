// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): WHEN the voice speaks — the owner's rule, and it lives with the
 * queue, not with any voice.
 *
 * The voice speaks only IN FLIGHT:
 *
 * - it waits, silent, until the «antes de despegar» checklist is complete — before
 *   that the pilot is on the ground setting up, and a voice talking over a
 *   pre-flight is noise;
 * - in flight it says the alerts (as the queue decides) and a PARTE every
 *   `BRIEF_EVERY_MIN` minutes: the time, the gusts against the aircraft's limit,
 *   the light left and whether an alert is active;
 * - it goes quiet again once «al aterrizar» is complete.
 *
 * «Preguntar» (the repeat button) works ALWAYS, in any state and even muted: it is
 * the pilot asking, not the product interrupting.
 *
 * Every alert is still RECORDED in the session whatever the voice's state — the rule
 * is about sound, not about the log.
 *
 * A phase with no items counts as complete: a shoot with no «antes de despegar» list
 * does not keep the voice waiting for ever. `N_A` counts as done, like the checklist
 * screen counts it. Pure (`now` is an input), so `node --test` pins it.
 */

/** What this module reads of the live checklist: phases with their items' states. */
export interface PhasedChecklist {
  phases: readonly { phase: string; items: readonly { state: string }[] }[];
}

export type VoiceState = 'idle' | 'waiting' | 'flying' | 'landed';

export const BRIEF_EVERY_MIN = 15;

function phaseComplete(checklist: PhasedChecklist | null, phase: string): boolean {
  const items = checklist?.phases.find((p) => p.phase === phase)?.items ?? [];
  return items.every((i) => i.state !== 'TODO');
}

/** Where the voice stands, from the session and the checklist. */
export function voiceState(sessionOpen: boolean, checklist: PhasedChecklist | null): VoiceState {
  if (!sessionOpen) return 'idle';
  if (!phaseComplete(checklist, 'before_takeoff')) return 'waiting';
  const landing = checklist?.phases.find((p) => p.phase === 'after_landing')?.items ?? [];
  // «Landed» needs a landing list that exists AND is complete: an empty one would
  // otherwise land the flight the moment it took off.
  if (landing.length > 0 && phaseComplete(checklist, 'after_landing')) return 'landed';
  return 'flying';
}

/** When the next parte is due, counting from when the flight started. */
export function nextBriefAt(
  flyingSince: number,
  now: number,
  everyMin: number = BRIEF_EVERY_MIN,
): number {
  // The pilot chooses 10 / 15 / 30 min (wave D, `voice_preferences`); 0 = never,
  // which the screen handles by not speaking — the clock still runs.
  const every = Math.max(1, everyMin || BRIEF_EVERY_MIN) * 60_000;
  const elapsed = Math.max(0, now - flyingSince);
  return flyingSince + (Math.floor(elapsed / every) + 1) * every;
}

/** Whole minutes to the next parte, rounded up (never «0 min» while one is pending). */
export function minutesToBrief(
  flyingSince: number,
  now: number,
  everyMin: number = BRIEF_EVERY_MIN,
): number {
  return Math.max(1, Math.ceil((nextBriefAt(flyingSince, now, everyMin) - now) / 60_000));
}

export interface BriefWords {
  briefBefore: string;
  briefAfter: string;
  gustsBefore: string;
  gustsMiddle: string;
  gustsAfter: string;
  gustsNoLimit: string;
  sunsetBefore: string;
  sunsetAfter: string;
  hour: string;
  hours: string;
  minute: string;
  minutes: string;
  and: string;
  noAlert: string;
  alertBefore: string;
}

/** «2 horas y 1 minuto» — a countdown as it is SAID, not as it is printed. */
export function spokenDuration(totalMinutes: number, w: BriefWords): string {
  const h = Math.floor(totalMinutes / 60);
  const m = totalMinutes % 60;
  const hours = h > 0 ? `${h} ${h === 1 ? w.hour : w.hours}` : '';
  const minutes = m > 0 || h === 0 ? `${m} ${m === 1 ? w.minute : w.minutes}` : '';
  return [hours, minutes].filter(Boolean).join(w.and);
}

export interface BriefFacts {
  clock: string;
  /** Already written with the reader's decimal mark. */
  gusts: string | null;
  limit: string | null;
  sunsetInMin: number | null;
  /** The active alert's first sentence, or null. */
  alert: string | null;
}

/**
 * The parte, composed from what the screen shows. It never says the sky is clear:
 * with no alert it says so AND that not all traffic broadcasts (#223).
 */
export function briefing(f: BriefFacts, w: BriefWords): string {
  const parts = [`${w.briefBefore}${f.clock}${w.briefAfter}`];
  if (f.gusts !== null) {
    parts.push(
      f.limit !== null
        ? `${w.gustsBefore}${f.gusts}${w.gustsMiddle}${f.limit}${w.gustsAfter}`
        : `${w.gustsBefore}${f.gusts}${w.gustsNoLimit}`,
    );
  }
  if (f.sunsetInMin !== null && f.sunsetInMin >= 0) {
    parts.push(`${w.sunsetBefore}${spokenDuration(f.sunsetInMin, w)}${w.sunsetAfter}`);
  }
  parts.push(f.alert ? `${w.alertBefore}${f.alert}` : w.noAlert);
  return parts.join(' ');
}
