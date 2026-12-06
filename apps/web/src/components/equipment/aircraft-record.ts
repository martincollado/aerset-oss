// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE TWO THINGS AN IMPORTED RECORD ADDS TO AN AIRCRAFT'S ROW, read field by field
 * (issue #245, phase 4 «Flota»).
 *
 * The firmware the records saw, and the split of the aircraft's hours between the
 * ones that came out of a register and the ones somebody typed. Both are published
 * by the API half of this same wave (agent 58a): `GET /v1/equipment/{id}` gains
 * `last_firmware` and `firmware_seen[]`, and `aircraft_hours` gains `from_log_min`
 * and `typed_min`.
 *
 * ## WHY THIS IS A READER HERE AND NOT TWO FIELDS ON `lib/api.ts`
 *
 * Because it was tried, and the guard bit — which is the guard working.
 * `Equipment` and `AircraftHours` are both PAIRED types: `packages/shared-domain/
 * tests/test_wire_field_names.py` crosses every field of them against `logbook.py`
 * and `equipment.py`, in both directions, and it refuses a field the page reads
 * that the API does not declare. That is the `/modelos` shape written down in
 * CLAUDE.md, and «the API lands next week» is not an exception to it: a paired type
 * that carries an unpaired field is a pair that has stopped being one.
 *
 * So the SCREEN reads what the wire may not carry yet, exactly the way
 * `components/panel/flight-stats.ts` reads the statistics endpoint and
 * `lib/replay/context.ts` reads the crossing. **When 58a lands the fields, the
 * right move is to declare them on `lib/api.ts`, pair them in
 * `test_wire_field_names.py` (`PAIRS` may only GROW) and delete this file** — and
 * until that day the screen degrades to «ningún registro lo ha traído», which is
 * the true sentence for every studio that has not imported one.
 */

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() !== '' ? value : null;
}

function figure(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

/**
 * One firmware version an imported record reported, WITH ITS DATE.
 *
 * A version with no date is an assertion — it says the aircraft is on that build
 * today, which is not something a flight log can know. What a log knows is «on this
 * date this aircraft reported this version», so the pair travels together and the
 * card prints both.
 */
export interface FirmwareSighting {
  version: string;
  firstSeen: string | null;
  lastSeen: string | null;
}

/**
 * The versions, newest first, with the ones that carry no version DROPPED.
 *
 * The order is the API's and is not re-sorted here: «newest first» over a list whose
 * dates may be absent would have to invent a comparison, and a firmware list in the
 * wrong order is a list that names the wrong current build.
 */
export function readFirmwareSeen(equipment: unknown): FirmwareSighting[] {
  if (!isRecord(equipment)) return [];
  const raw = equipment.firmware_seen ?? equipment.firmwareSeen;
  if (!Array.isArray(raw)) return [];
  const out: FirmwareSighting[] = [];
  for (const entry of raw) {
    if (!isRecord(entry)) continue;
    const version = text(entry.version);
    if (version === null) continue;
    out.push({
      version,
      firstSeen: text(entry.first_seen ?? entry.firstSeen),
      lastSeen: text(entry.last_seen ?? entry.lastSeen),
    });
  }
  return out;
}

/** Where the accumulated hours came from. `null` on either half is «no se sabe». */
export interface HoursSplit {
  fromLogMin: number | null;
  typedMin: number | null;
}

/**
 * The split, or `null` when the API sent neither half.
 *
 * `null` and not `{ fromLogMin: 0, typedMin: 0 }`: a zero there would claim that not
 * one hour of this aircraft came out of a record, about an aircraft whose entire
 * logbook may have been imported. The card then prints the total alone, which is
 * what it printed before this field existed.
 *
 * **Nothing here re-adds the total.** `AircraftHours.total_minutes` stays the one
 * figure maintenance is computed from: two places adding up the hours of an
 * aircraft is two dates for its next revision, which is the money-not-order failure
 * CLAUDE.md writes down for a record imported twice.
 */
export function readHoursSplit(hours: unknown): HoursSplit | null {
  if (!isRecord(hours)) return null;
  const fromLogMin = figure(hours.from_log_min ?? hours.fromLogMin);
  const typedMin = figure(hours.typed_min ?? hours.typedMin);
  if (fromLogMin === null && typedMin === null) return null;
  return { fromLogMin, typedMin };
}
