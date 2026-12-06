// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * SHARING A REPLAY, and EXPORTING one (issue #248).
 *
 * Two small vocabularies and their readers. They live beside `context.ts` and
 * for the same reason: the endpoints behind them are being written in the same
 * wave as this, their only reader, so nothing here is typed by assertion —
 * `readShare` and `readShares` validate what arrived and drop what they cannot
 * identify, exactly as `readContext` does one file over.
 *
 * ## The token is shown ONCE and that is a decision, not a limitation
 *
 * `POST …/share` answers with the link. Every later read of the list answers
 * with the share's id, its expiry and what it includes — never the token again.
 * So the dialog shows it once, with a copy button, and says so before the person
 * closes it: a link that can be re-read at will is a link whose revocation means
 * nothing, and the whole point of `DELETE …/share/{id}` is that it does.
 */

/** The four shapes a flight can leave in. They are the FORMATS, not a plan
 *  capability: «tus datos son tuyos» has no gate in front of it (#248). */
export const EXPORT_FORMATS = ['csv', 'gpx', 'kml', 'geojson'] as const;

export type ExportFormat = (typeof EXPORT_FORMATS)[number];

export function isExportFormat(value: string): value is ExportFormat {
  return (EXPORT_FORMATS as readonly string[]).includes(value);
}

/** Days a link may live for. One is «para esta tarde»; thirty is the ceiling,
 *  and it is a ceiling on purpose: a link with no end is a publication. */
export const SHARE_MIN_DAYS = 1;
export const SHARE_MAX_DAYS = 30;
export const SHARE_DEFAULT_DAYS = 7;

/** A live link, as the list publishes it. NEVER the token — see the header. */
export interface FlightShare {
  id: string;
  /** ISO instant. `null` only if the API stopped sending it, which the row says
   *  in words rather than by painting «caduca el —». */
  expires_at: string | null;
  created_at: string | null;
  /** What the person ticked when they made it. Both default to FALSE, and the
   *  dialog paints them unticked for that reason: the trace of the pilot and the
   *  photographs leave the studio only when somebody says so. */
  includes_pilot: boolean;
  includes_photos: boolean;
  /** True once the link is past its date. Worked out by the API, which is the
   *  one clock this cannot get wrong. */
  expired: boolean;
}

/** What `POST …/share` answers: the live link's row plus the token, once. */
export interface FlightShareCreated extends FlightShare {
  /** The whole address, ready to copy. Composed by the API so that the studio
   *  never has to guess which host it is served under. */
  url: string;
}

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() !== '' ? value.trim() : null;
}

export function readShare(value: unknown): FlightShare | null {
  const raw = record(value);
  if (!raw) return null;
  const id = text(raw.id);
  if (!id) return null;
  return {
    id,
    expires_at: text(raw.expires_at),
    created_at: text(raw.created_at),
    // Anything that is not literally `true` is `false`. A widened truthiness
    // check here would turn the string `"false"` into a shared pilot trace.
    includes_pilot: raw.includes_pilot === true,
    includes_photos: raw.includes_photos === true,
    expired: raw.expired === true,
  };
}

export function readShares(value: unknown): FlightShare[] {
  if (!Array.isArray(value)) return [];
  return value.map(readShare).filter((one): one is FlightShare => one !== null);
}

/** The answer to making one. Without a `url` there is nothing to give anybody,
 *  so it is `null` and the dialog says the link could not be made. */
export function readShareCreated(value: unknown): FlightShareCreated | null {
  const base = readShare(value);
  const raw = record(value);
  const url = raw ? text(raw.url) : null;
  if (!base || !url) return null;
  return { ...base, url };
}

/**
 * THE WHOLE LOGBOOK WITH ITS TELEMETRY, which is a job and not a download.
 *
 * A ZIP of every flight cannot be built inside a request, so the API answers a
 * job id and the worker leaves a notice when it is done (#248). What the screen
 * holds meanwhile is this: the id, the state and, at the end, where the file is.
 */
export interface HistoryExportJob {
  id: string;
  /** `pending` · `running` · `done` · `failed`, as the import job already
   *  spells them. An unknown state is carried as it arrived. */
  status: string;
  /** Where to fetch the file once it exists. The address carries the FORMAT
   *  (`archive.zip` / `archive.pdf`), so the page follows it instead of
   *  composing one — and cannot compose it wrongly. */
  url: string | null;
  /** What the API said when it could not do it, in the reader's language. */
  detail: string | null;
  /** `zip` or `pdf` (#241 phase 3). Defaults to `zip` when the field is not
   *  there, which is what every job written before that phase is. */
  format: HistoryFormat;
}

/** The two shapes the whole logbook can leave in (#241 phase 3). The four of
 *  `EXPORT_FORMATS` are ONE flight's files and these are the whole book's: a
 *  reader looking for `csv` here is looking at the wrong door. */
export const HISTORY_FORMATS = ['zip', 'pdf'] as const;

export type HistoryFormat = (typeof HISTORY_FORMATS)[number];

export function isHistoryFormat(value: string): value is HistoryFormat {
  return (HISTORY_FORMATS as readonly string[]).includes(value);
}

/**
 * What is asked for. **Every field is optional and an empty object is «the whole
 * book, zipped»**, which is what this screen sent before the filters existed.
 *
 * The dates are `from_date`/`to_date` and not `from`/`to` because that is what
 * the API calls them, and it calls them that because what arrives is what was
 * ASKED while what comes back (`covers_*`) is what the export COVERS — two
 * different facts that would be one name away from being confused.
 */
export interface HistoryExportAsk {
  format?: HistoryFormat;
  from_date?: string;
  to_date?: string;
  pilot?: string;
  aircraft?: string;
}

export function readHistoryExport(value: unknown): HistoryExportJob | null {
  const raw = record(value);
  if (!raw) return null;
  const id = text(raw.id) ?? text(raw.job_id);
  if (!id) return null;
  const format = text(raw.format);
  return {
    id,
    status: text(raw.status) ?? 'pending',
    url: text(raw.url) ?? text(raw.download_url),
    detail: text(raw.detail),
    // A format we do not know is read as a ZIP rather than carried through: the
    // only thing this field decides on screen is which word is printed, and
    // printing a word the API invented would be worse than printing the one the
    // page has always printed. What decides where the bytes come from is `url`.
    format: format && isHistoryFormat(format) ? format : 'zip',
  };
}

/** Is the file there? Written once so the page and the endpoint cannot disagree
 *  about what «listo» means. */
export function historyExportIsReady(job: HistoryExportJob): boolean {
  return job.status === 'done' && job.url !== null;
}
