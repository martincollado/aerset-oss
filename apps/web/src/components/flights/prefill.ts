// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * One entrance for any flight record, and the form that comes out of it.
 *
 * Issue **#254**, wave 60. Three decisions live here rather than inside
 * `FlightLogImporter.tsx`, and the reason is the same for all three: they are
 * pure, they are the part that can be wrong without anything going red, and a
 * React component cannot be reached by `node --test`.
 *
 * ## 1. What a file IS, decided on its BYTES
 *
 * The owner's finding, 2026-09-09: the picker filtered by extension and the
 * macOS dialog greyed out his `.txt` records. The fix is not a wider `accept` —
 * it is that the extension was never evidence. `.txt` is what DJI Fly writes and
 * also what somebody renames a CSV to, and both CSV exporters let you type any
 * name you like. So the twelve first bytes decide, exactly as the API decides
 * (`routes/logbook.py::looks_like_a_dji_record`), and the two conditions are
 * transcribed here rather than guessed: a NUL inside the first twelve bytes (a
 * CSV cannot carry one), a `detail_offset` that points inside the file, and a
 * version byte the format is known to use.
 *
 * **The API still decides for real.** This copy exists so the screen can ask for
 * the DJI consent BEFORE the upload — which is the whole point of a consent —
 * and so a record renamed `.log` still reaches the right flow. When the two
 * disagree the API's verdict is what the row shows, because the API read the
 * whole file and this read twelve bytes.
 *
 * ## 2. What the record already knows
 *
 * The second finding of the same session: after reading a real record the form
 * still asked for the date, the two clock times and the place. The API fills
 * those in now (`build_prefill`), and this module is where the proposal becomes a
 * draft — including the FALLBACK, which is not decoration: a job that was read
 * before wave 60 carries `started_at` and no `flown_on`, and a screen that showed
 * an empty date for it would be showing a gap the record does not have.
 *
 * ## 3. Which fields were filled in for somebody, so the screen can say so
 *
 * A prefilled field that does not say where it came from is a field somebody has
 * to check twice. `readFromTheRecord` answers it per field, and it is derived
 * from the draft rather than declared beside it — a second list is a list that
 * disagrees.
 */

/** What a chosen file can be. The API's verdict is the one that counts. */
export type Kind = 'dji' | 'csv' | 'unsupported';

/** The prefix a DJI record starts with, before anything is decrypted. */
const DJI_HEADER_BYTES = 12;

/**
 * Versions of the DJI record format that identify the format AT ALL, 6 to 32.
 * Deliberately wider than what the worker can read: a version we recognise and
 * refuse tells its owner something true, while the same file falling through to
 * the CSV reader is told «we do not recognise this CSV», which is a lie about
 * their file. The same range as `_DJI_VERSIONS` in `routes/logbook.py`.
 */
const DJI_VERSION_MIN = 6;
const DJI_VERSION_MAX = 32;

/**
 * Is this a DJI record? `head` is the first twelve bytes and `size` the whole
 * file's length — the second is needed because `detail_offset` is checked
 * against it, and a truncated upload must NOT pass as a record.
 */
export function looksLikeADjiRecord(head: Uint8Array, size: number): boolean {
  if (head.length < DJI_HEADER_BYTES) return false;
  if (!head.slice(0, DJI_HEADER_BYTES).includes(0)) return false;
  // `detail_offset`, a little-endian u64 at offset 0. Read as a `BigInt` and not
  // as two 32-bit halves: the high word is 0 in all thirty-five of the owner's
  // records, and code that assumed that would pass a file whose high word is not.
  const view = new DataView(head.buffer, head.byteOffset, head.byteLength);
  const detailOffset = view.getBigUint64(0, true);
  if (detailOffset <= 0n || detailOffset > BigInt(size)) return false;
  return head[10] >= DJI_VERSION_MIN && head[10] <= DJI_VERSION_MAX;
}

/** What the NAME suggests. The fallback for a file whose head could not be read
 *  — a browser that refused the slice, a file that vanished from the disk — and
 *  never the first answer. */
export function kindOfName(name: string): Kind {
  const lower = name.toLowerCase();
  if (lower.endsWith('.txt')) return 'dji';
  if (lower.endsWith('.csv')) return 'csv';
  return 'unsupported';
}

/**
 * What a chosen file is, from its bytes and with its name as the fallback.
 *
 * A DJI record is decided by the header. Everything else is offered to the CSV
 * reader unless its name says it is something else entirely, and that asymmetry
 * is deliberate: the CSV reader answers with a sentence naming the columns it
 * expected, which is a better refusal than «we do not know this file» — and it
 * is the API's to give, not this screen's.
 */
export function kindOfFile(head: Uint8Array | null, size: number, name: string): Kind {
  if (head && looksLikeADjiRecord(head, size)) return 'dji';
  const byName = kindOfName(name);
  // A head that was read and is not DJI's cannot be a DJI record whatever the
  // name says: this is the case the owner hit from the other side, a `.txt` that
  // was really a CSV.
  if (head && byName === 'dji') return 'csv';
  return byName;
}

/** The first twelve bytes of a file, or `null` when they cannot be read. */
export async function headOf(file: Blob): Promise<Uint8Array | null> {
  try {
    return new Uint8Array(await file.slice(0, DJI_HEADER_BYTES).arrayBuffer());
  } catch {
    return null;
  }
}

/* -------------------------------------------------------------------------- */
/* The draft                                                                   */
/* -------------------------------------------------------------------------- */

/** Only what this module reads of a proposal. Written structurally so the tests
 *  do not have to build a whole `DjiFlightImport` to ask one question. */
export interface ProposalForDraft {
  flown_on?: string | null;
  start_time?: string | null;
  end_time?: string | null;
  duration_min?: number | null;
  place?: string | null;
  place_source?: 'location' | 'cartociudad' | null;
  times_zone?: string | null;
  times_are_utc?: boolean;
  equipment_id?: string | null;
  /** The worker's own stamps, in ISO. The fallback for a proposal read before
   *  wave 60, whose derived fields the API had not composed yet. */
  started_at?: string | null;
  ended_at?: string | null;
}

/** What the pilot confirms. Prefilled from the record, edited by hand. */
export interface Draft {
  equipmentId: string;
  flownOn: string;
  shootId: string;
  place: string;
  startTime: string;
  endTime: string;
  duration: string;
  activity: string;
  pilot: string;
  notes: string;
}

/**
 * The date and the two clock times of an ISO stamp, in a named zone.
 *
 * `sv-SE` and not a hand-rolled offset: the Swedish locale formats as
 * `YYYY-MM-DD HH:mm:ss`, which is ISO's own order, so the parts come out in the
 * shape `input type="date"` and `input type="time"` want with no arithmetic and
 * no table of daylight-saving dates in this file. `Intl` carries the zone data.
 *
 * `null` for a stamp that does not parse: a form that shows «Invalid Date» in a
 * date field is worse than a form that shows an empty one.
 */
export function partsInZone(
  iso: string,
  zone: string | null,
): { date: string; time: string } | null {
  const moment = new Date(iso);
  if (Number.isNaN(moment.getTime())) return null;
  try {
    const text = new Intl.DateTimeFormat('sv-SE', {
      timeZone: zone ?? 'UTC',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).format(moment);
    const [date, time] = text.split(' ');
    return date && time ? { date, time: time.slice(0, 5) } : null;
  } catch {
    // An unknown zone name. The stamp is still worth showing, in UTC, which is
    // what the screen said before any of this existed.
    return partsInZone(iso, null);
  }
}

/** `HH:MM` out of whatever the API sent — it publishes `HH:MM:SS`, and an
 *  `input type="time"` renders EMPTY for a value with seconds unless `step`
 *  allows them, with no error anywhere. The trap the logbook already wrote down. */
const clock = (value: string | null | undefined): string => (value ?? '').slice(0, 5);

export interface DraftSeed {
  /** The aircraft the API matched by serial, when it matched one. */
  equipmentId: string;
  pilot: string;
  /** Already in this person's convention (`@numbers`). */
  duration: string;
}

/**
 * The form as the record leaves it.
 *
 * Everything the record can answer is answered here; the four it cannot —
 * shoot, activity, pilot and notes — are left as they were. The pilot is the
 * studio's default and not a reading, which is why it arrives through the seed.
 */
export function draftFromProposal(proposal: ProposalForDraft, seed: DraftSeed): Draft {
  const zone = proposal.times_zone ?? null;
  const started = proposal.started_at ? partsInZone(proposal.started_at, zone) : null;
  const ended = proposal.ended_at ? partsInZone(proposal.ended_at, zone) : null;
  return {
    equipmentId: seed.equipmentId,
    flownOn: proposal.flown_on ?? started?.date ?? '',
    shootId: '',
    place: proposal.place ?? '',
    startTime: clock(proposal.start_time) || (started?.time ?? ''),
    endTime: clock(proposal.end_time) || (ended?.time ?? ''),
    duration: seed.duration,
    activity: '',
    pilot: seed.pilot,
    notes: '',
  };
}

/** The fields of the form a record can fill in at all. The four that are missing
 *  — shoot, activity, pilot and notes — are the ones nobody can read off a black
 *  box, and the screen groups them apart for exactly that reason. */
export type ReadableField = 'aircraft' | 'date' | 'place' | 'startTime' | 'endTime' | 'duration';

/**
 * Which fields this record actually filled in, so each one can say so.
 *
 * Derived from the draft that will be painted, never declared beside it: a
 * second list is a list that ends up claiming «leído del registro» over an empty
 * box. The aircraft is the exception and travels as an argument, because what
 * makes it read is the SERIAL matching the inventory and that match is the API's.
 *
 * Two of the six carry a MORE specific sentence on screen and therefore never
 * get the generic mark, which is a decision and not a gap: the aircraft says
 * «encontrada por su número de serie» with the serial beside it, and the
 * duration says «lo ha medido el registro» in the help line it has always had.
 * Painting both would be saying the same thing twice under one field.
 */
export function readFromTheRecord(draft: Draft, matchedBySerial: boolean): Set<ReadableField> {
  const filled = new Set<ReadableField>();
  if (matchedBySerial) filled.add('aircraft');
  if (draft.flownOn) filled.add('date');
  if (draft.place) filled.add('place');
  if (draft.startTime) filled.add('startTime');
  if (draft.endTime) filled.add('endTime');
  if (draft.duration) filled.add('duration');
  return filled;
}
