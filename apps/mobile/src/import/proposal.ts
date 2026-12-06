// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';

/**
 * What a finished read PROPOSES, read out of an untyped dictionary.
 *
 * ## Why this file exists and is not a type from `schema.ts`
 *
 * Because the contract genuinely publishes `proposal` as
 * `{ [key: string]: unknown } | null` — `FlightImportJobOut.proposal` is a bare
 * `dict` on the API's model, and `openapi-typescript` cannot invent a shape the
 * document does not describe. So the choice is not «typed or untyped», it is
 * «checked here or cast and hoped for». One reader, with one place that decides
 * what a missing field means, is the cheapest honest answer.
 *
 * The names are the API's, verbatim, and they come from two places that agree by
 * construction: `djilog.DjiFlightSummary` (what the worker measured) and
 * `logbook.py::complete_the_dji_proposal`, which adds the four the screen reads —
 * `flown_on`, `start_time`, `end_time`, `place` — plus `equipment_id`, the
 * aircraft matched by its serial against the inventory. Anything absent comes out
 * `null` and the screen simply does not draw that line.
 *
 * ## The rule this file serves, and it is a rule of the product
 *
 * **«Una propuesta de la máquina se enseña solo cuando DISCREPA»** (`DESIGN.md`).
 * So `equipment_id` being filled means the aircraft is settled and the screen must
 * not ask again: the record carried a serial, the studio has that airframe, and
 * putting a picker in front of somebody to re-choose what was just read is the
 * failure #254 reported on the web. The picker appears **only** when
 * `equipment_id` is `null`, which is the honest case — the serial is not in the
 * inventory, or the record carried none.
 *
 * ## And nothing measured travels back
 *
 * `confirmBody` sends the human fields and NOT the track, the maxima or the
 * format. That is not thrift: `confirm_flight_import` refuses the whole
 * `FlightLogRef` block from the body and takes it off the job, because the parse
 * happened in the worker and «what asserts something about OUR reading is
 * derived, never accepted». Sending it would be sending something the API is
 * right to ignore, and the day it stopped ignoring it a client could write a
 * track no file ever measured.
 */
export type Proposal = {
  /** `YYYY-MM-DD`, in the zone of the take-off point. */
  flownOn: string | null;
  /** `HH:MM:SS`, same zone. `null` when the record carried no clock. */
  startTime: string | null;
  endTime: string | null;
  /** Minutes airborne, as the record measured them. */
  durationMin: number | null;
  /** The studio's own Location if one is near, else the reverse geocode. */
  place: string | null;
  /** `location` or `cartociudad` — which of the two the place came from. */
  placeSource: string | null;
  /** What the black box calls the airframe («Mini 3 Pro»), not the studio's name. */
  aircraftName: string | null;
  /** The airframe of the INVENTORY whose serial matched. `null` is «ask». */
  equipmentId: string | null;
  /** How many samples the track kept. */
  trackPoints: number | null;
  /**
   * The zone the two clock times were moved INTO, or `null`.
   *
   * `null` is not «UTC»: it is «nothing was converted», which is what the API
   * answers outside Spain's two zones. The screen has to say so, because a time
   * that is UTC and looks local is the one error nobody catches by reading.
   */
  timesZone: string | null;
};

function text(row: Record<string, unknown>, key: string): string | null {
  const value = row[key];
  return typeof value === 'string' && value.length > 0 ? value : null;
}

function count(row: Record<string, unknown>, key: string): number | null {
  const value = row[key];
  // `Number.isFinite` and not `typeof === 'number'`: JSON can carry a `NaN`
  // through a hand-written client and a `NaN` drawn on a card reads as a bug in
  // the aircraft rather than in the reading.
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

export function readProposal(raw: unknown): Proposal {
  const row = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
  return {
    flownOn: text(row, 'flown_on'),
    startTime: text(row, 'start_time'),
    endTime: text(row, 'end_time'),
    durationMin: count(row, 'duration_min'),
    place: text(row, 'place'),
    placeSource: text(row, 'place_source'),
    aircraftName: text(row, 'aircraft_name'),
    equipmentId: text(row, 'equipment_id'),
    trackPoints: count(row, 'track_points'),
    timesZone: text(row, 'times_zone'),
  };
}

/** Is there enough here to create a flight? The API's own floor: `FlightIn`
 *  requires `flown_on`, and an aircraft has to have been chosen or matched. */
export function isConfirmable(proposal: Proposal, equipmentId: string | null): boolean {
  return proposal.flownOn !== null && (equipmentId ?? proposal.equipmentId) !== null;
}

/**
 * The body of `POST /v1/flights/import/{job_id}/confirm`: the proposal's OWN
 * values, and the aircraft.
 *
 * `duration_min` travels even though the API would derive it from the two clock
 * times, and that is deliberate: the record measured the airborne minutes, and
 * the derivation from `start`/`end` is wall-clock arithmetic that disagrees the
 * moment a flight crosses midnight or the times were never read. Sent
 * explicitly, it wins (`FlightIn`: «Sent explicitly, it wins»).
 *
 * Nothing is invented. The shoot, the activity, the pilot and the notes are the
 * four things a record cannot know, and this app does not ask for them: the
 * flight lands in the book with what the file said, and the studio is where the
 * rest is written. That is ADR-026's consequence, not a shortcut — a phone that
 * demanded a shoot before it would save a flight would be a phone that stops
 * flights being written down.
 */
export function confirmBody(
  proposal: Proposal,
  equipmentId: string,
): components['schemas']['FlightIn'] {
  return {
    equipment_id: equipmentId,
    // Checked by `isConfirmable` before this is called; the fallback exists so
    // the type is honest and never so a date is guessed.
    flown_on: proposal.flownOn ?? '',
    start_time: proposal.startTime,
    end_time: proposal.endTime,
    duration_min: proposal.durationMin,
    place: proposal.place,
  };
}
