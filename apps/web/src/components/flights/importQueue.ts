// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE QUEUE OF A MASS IMPORT — the arithmetic behind `FlightLogImporter.tsx`
 * (issue #248, wave 64).
 *
 * ## Why this is a module and not four more functions inside the island
 *
 * Because it is the half that can be MEASURED. Everything here is a pure
 * function over plain values — how many files go in one request, how many
 * requests are allowed to be in flight, what the progress bar says, what a digest
 * of some bytes is — and `node --test` can hold all of it without a browser, a
 * React renderer or a server. The island keeps what is genuinely a screen:
 * `useState`, the rows, the words.
 *
 * The split is the same one `prefill.ts` already made next door and for the same
 * reason: the bug this wave fixes was arithmetic (thirty-five files in one
 * request against a cap of twenty; thirty-five requests a second against one
 * row each), and arithmetic that lives inside a component is arithmetic nothing
 * asserts.
 *
 * ## What was measured before any of this was written
 *
 * The owner's card holds **thirty-five** records. Dropped in at once, on
 * 2026-09-09:
 *
 * - **The upload was ONE request with thirty-five files in it** and the API
 *   refuses more than twenty (`flight_log.too_many_files`), so the whole card
 *   came back refused and every row went red. Not «slow»: impossible.
 * - **The poll was one request per reading row per second.** Thirty-five rows is
 *   thirty-five requests a second, each one opening a session, setting the RLS
 *   context and reading one row, for the whole of a read.
 * - **Nothing was asked before uploading**, so a card dropped in twice paid for
 *   thirty-five uploads and thirty-five keychain requests to be told
 *   `duplicate`.
 *
 * The three numbers below are the answer to the first two, and `digestOf` is
 * what the third one needed.
 */

/**
 * How many files ride in ONE request.
 *
 * Six, and the number is bounded from both sides. Above: the API takes at most
 * twenty per request and that number is ITS number — it arrives inside its own
 * refusal, which names it — so this stays well under whatever it is rather than
 * copying it. Below: one file per request is thirty-five round trips and throws
 * away the whole point of the batch route, which is that ten records are parked
 * in one transaction.
 *
 * Six also bounds the BYTES in flight: with `MAX_BYTES` at 20 MB a request is at
 * most 120 MB in the worst imaginable case, and about 12 MB for the owner's real
 * records — a size a phone on a hotel connection can finish.
 */
export const UPLOAD_CHUNK = 6;

/**
 * How many of those requests may be in flight at once.
 *
 * Three. Not one — thirty-five files would then be six requests strictly one
 * after the other, and the last file would not START going up until the first
 * five groups had finished. Not «all of them», which is what the screen used to
 * do in the sense that mattered: one enormous request whose failure was total.
 *
 * Three is also under the six-per-host connection budget every browser keeps, so
 * the poll that runs at the same time is not queued behind the uploads — which
 * is the failure that would make a progress bar freeze while everything works.
 */
export const UPLOAD_LANES = 3;

/**
 * How many jobs one poll asks about.
 *
 * Forty. It is a CHUNK SIZE and not a copy of the API's cap: `GET
 * /v1/flights/import` refuses more than sixty in one question and says so with a
 * key, and the day that number moves down this has to move with it — which is
 * why the relationship is written here rather than assumed. What it must never
 * be is «all of them», because a person who drops two hundred files would then
 * have every tick refused and a screen that says nothing.
 */
export const POLL_CHUNK = 40;

/** The same, for the digests asked about before an upload. Same reasoning. */
export const HASH_CHUNK = 40;

/**
 * Where one row is. It is per FILE and not per screen, which is the whole of the
 * mass import: with a global phase, one failed record would have stopped
 * thirty-four good ones.
 *
 * `unsent` is a file that has been chosen and not uploaded — the only state a
 * person can still take back without anything having left the machine.
 */
export type Stage =
  | 'unsent'
  | 'unsupported'
  | 'uploading'
  | 'queued'
  | 'reading'
  | 'ready'
  | 'saving'
  | 'saved'
  | 'duplicate'
  | 'failed';

/** The stages that are still moving on their own. A row in one of these is a row
 *  the progress bar counts as «not finished», and the poll loop keeps asking
 *  about it. */
const IN_FLIGHT: ReadonlySet<Stage> = new Set<Stage>(['uploading', 'queued', 'reading', 'saving']);

/** The stages nothing else will happen to unless a person presses something. */
const SETTLED: ReadonlySet<Stage> = new Set<Stage>(['saved', 'duplicate', 'failed', 'unsupported']);

export function isInFlight(stage: Stage): boolean {
  return IN_FLIGHT.has(stage);
}

export function isSettled(stage: Stage): boolean {
  return SETTLED.has(stage);
}

/** What the bar and the counts under it say. Every field is a COUNT of rows, so
 *  they sum to `total` and a screen cannot print a percentage over a different
 *  denominator than the one beside it. */
export interface Progress {
  total: number;
  /** Chosen and not sent: nothing has left this machine. */
  waiting: number;
  /** On its way up, or being read. */
  moving: number;
  /** A proposal is on the row, waiting for somebody to confirm it. */
  ready: number;
  /** A flight exists. */
  saved: number;
  /** The same record, already imported. Not a failure and never painted as one. */
  duplicate: number;
  /** Refused: by the API, by the reader, or before the upload by its digest. */
  failed: number;
  /** Between 0 and 100. What it measures is «rows that are no longer moving»,
   *  which is the only honest denominator: a row is finished when it is a flight,
   *  a proposal, a duplicate or a refusal. */
  percent: number;
}

/** The tally, from the stages alone. */
export function progressOf(stages: Stage[]): Progress {
  const count = (of: Stage) => stages.filter((stage) => stage === of).length;
  const total = stages.length;
  const waiting = count('unsent');
  const moving = stages.filter((stage) => IN_FLIGHT.has(stage)).length;
  const ready = count('ready');
  const saved = count('saved');
  const duplicate = count('duplicate');
  const failed = count('failed') + count('unsupported');
  const finished = total - waiting - moving;
  return {
    total,
    waiting,
    moving,
    ready,
    saved,
    duplicate,
    failed,
    // A bar over zero rows is 0 % and not `NaN`, which is what `0/0` paints.
    percent: total === 0 ? 0 : Math.round((finished / total) * 100),
  };
}

/** `items` in groups of at most `size`, in order. A `size` under one would loop
 *  for ever, so it is clamped rather than trusted. */
export function chunk<T>(items: T[], size: number): T[][] {
  const step = Math.max(1, Math.floor(size));
  const groups: T[][] = [];
  for (let i = 0; i < items.length; i += step) groups.push(items.slice(i, i + step));
  return groups;
}

/**
 * Run these tasks with at most `lanes` of them in flight, and keep the ORDER of
 * the answers.
 *
 * A worker-pool and not `Promise.all` over slices: with slices, a group of six
 * files waits for the slowest of its five neighbours before the next six start,
 * so one 20 MB record stalls a lane that has nothing to do. Here a lane that
 * finishes takes the next task immediately.
 *
 * **A task that throws does not stop the others.** That is the whole shape of
 * this flow — nine records that went up must not be re-uploaded because the
 * tenth request never landed — so a rejection is returned as `undefined` in its
 * position and the caller reads it off the rows, which is where the verdicts
 * live anyway.
 */
export async function withLanes<T>(
  tasks: (() => Promise<T>)[],
  lanes: number,
): Promise<(T | undefined)[]> {
  const out: (T | undefined)[] = new Array(tasks.length);
  let next = 0;
  const lane = async () => {
    for (;;) {
      const mine = next++;
      if (mine >= tasks.length) return;
      try {
        out[mine] = await tasks[mine]();
      } catch {
        out[mine] = undefined;
      }
    }
  };
  await Promise.all(Array.from({ length: Math.max(1, Math.floor(lanes)) }, lane));
  return out;
}

/**
 * The SHA-256 of these bytes, as lower-case hexadecimal.
 *
 * The same digest the API stores on the job (`hashlib.sha256(data).hexdigest()`,
 * migration 0105), so the two sides compare the same number — and it is computed
 * here, in the browser, precisely so the question «have you seen this file» can be
 * asked without the file.
 *
 * `crypto.subtle` is native everywhere this studio runs and needs no library. It
 * is only available in a SECURE context, which localhost and https both are; a
 * browser that refuses it gets `null` and the file simply goes up, which is what
 * this product did before this wave. A precheck that failed closed would refuse
 * to import anything over a hardened browser setting.
 */
export async function digestOf(file: Blob): Promise<string | null> {
  const subtle = globalThis.crypto?.subtle;
  if (!subtle) return null;
  try {
    const digest = await subtle.digest('SHA-256', await file.arrayBuffer());
    return Array.from(new Uint8Array(digest))
      .map((byte) => byte.toString(16).padStart(2, '0'))
      .join('');
  } catch {
    return null;
  }
}
