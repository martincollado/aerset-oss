// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';

export type Placement = components['schemas']['Placement'];
export type PilotHours = components['schemas']['PilotRow'];

/**
 * FORMACIÓN, and the first thing to know is what that screen IS.
 *
 * ## It is not a file of training records, and the phone did not invent one
 *
 * Measured against the contract before writing a line: there is no `training`
 * route, no `training_records` table and no expiry date for a course anywhere in
 * `schema.ts`. `apps/web/src/pages/studio/formacion.astro` has exactly two
 * halves — a SPONSORED listing of schools (`GET /v1/partners/placements/formacion`)
 * and the real hours each person has flown, read off the logbook
 * (`GET /v1/flights/stats`, `by_pilot`). This module holds the arithmetic of the
 * second half and nothing else, because the first one arrives ready to paint.
 *
 * ## `null` and `[]` are two different facts, and the screen says two things
 *
 * That is the studio's own treatment, taken with a reason: with the array starting
 * empty and the `catch` swallowing, a placements endpoint that was down told
 * whoever looked «todavía no hay centros en esta sección» — a screen inventing
 * something about the world, on the one section of the product that is commercial.
 * So the two reads keep their `null`, and the two sentences travel separately in
 * the catalogue (`unavailable` against `empty`).
 */

/**
 * Minutes as hours and minutes, the way the logbook already writes them.
 *
 * The web composes this in its own page with the units borrowed from
 * `studioFlights` — «h» and «min» — and pads the minutes to two digits so a column
 * of figures lines up. Both are kept: this is the same table, and a column whose
 * comma moves is a column nobody reads.
 *
 * **Zero is NOT formatted here.** «0 h 00 min» reads as a measurement of nothing
 * and a dash reads as «not measured»; both are wrong about the same fact, which is
 * that this person did not fly in that window. The screen says so with a word
 * (`never`) and this function is never called for it.
 */
export function asHours(minutes: number, minutesShort: string): string {
  const hours = Math.floor(minutes / 60);
  const rest = String(minutes % 60).padStart(2, '0');
  return `${hours} h ${rest} ${minutesShort}`;
}

/** The three fixed windows of one person, in the order the studio's table has them. */
export type HoursWindow = { label: string; minutes: number };

export function windowsOf(
  person: PilotHours,
  labels: { days30: string; days90: string; days365: string },
): HoursWindow[] {
  return [
    { label: labels.days30, minutes: person.minutes_30 },
    { label: labels.days90, minutes: person.minutes_90 },
    { label: labels.days365, minutes: person.minutes_365 },
  ];
}

/**
 * Whether this spelling of a name matched exactly one crew record.
 *
 * `crew_member_id` is `null` on NO match and on TWO — `routes/flight_stats.py`
 * writes down why, and it is the rule of `flight_papers.py`: picking one would
 * attribute somebody else's hours. So the phone says «this name matches no crew
 * record» and never «this person is not registered»: a freelance who flew one
 * afternoon has no reason to be on the register, which is the sentence the web
 * prints and the reason it is a statement of fact and not a warning.
 */
export function hasCrewRecord(person: PilotHours): boolean {
  return person.crew_member_id !== null;
}
