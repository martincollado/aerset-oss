// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The reads this phone is waiting on, remembered across a screen being left.
 *
 * ## Why this exists at all
 *
 * A DJI record is not read inside the request that uploads it: the API answers
 * **202 with a job id** and a worker asks DJI for a keychain (0,88 s of network
 * measured over 34 real records) before parsing anything. So the wait is seconds
 * to a minute, and on a phone «seconds to a minute» means the person locks the
 * screen, answers a message, or taps another tab. If the job ids only lived in a
 * component's state, coming back would show an empty screen and the proposals
 * would sit on the server, confirmable by nobody — the file uploaded, the money
 * spent at DJI, and no way to reach the result short of a computer.
 *
 * So the ids go to `AsyncStorage`, and reopening the screen resumes the poll.
 *
 * ## What is stored, and what is deliberately NOT
 *
 * The **id and the file's name**, and nothing else. Not the status — that is the
 * server's answer and a copy of it here would be a second, staler truth about a
 * row this phone does not own. Not the proposal either, for the same reason plus
 * a sharper one: a proposal holds where somebody was at what time, and a
 * movement record does not get a second home in a key-value store when one poll
 * fetches it.
 *
 * The name IS kept, because it is the only thing on the row a person recognises.
 * A resumed list showing four uuids is a list nobody can act on.
 *
 * ## The same port as the checklist queue, and on purpose
 *
 * `PendingStorage` is `QueueStorage`'s shape (`src/offline/queue.ts`): a `read`
 * and a `write` of strings. This module knows no `AsyncStorage`, which is what
 * lets it be tested without a native side and what keeps the storage decision in
 * one place — `SessionProvider`, which already hands the queue its port.
 *
 * ## Why a job is dropped ONLY on `confirmed`
 *
 * A confirmed job produced a flight, so its story is over and the logbook is
 * where it lives now. Everything else stays, **`failed` and `duplicate`
 * included**, and that is the decision worth writing down: the tempting rule is
 * «drop anything final», and it would make a record that failed while the phone
 * was in a pocket disappear without a word — the person would come back to an
 * empty screen and conclude the import worked. A failure somebody has not read
 * yet is not finished.
 *
 * What bounds the list is `MAX_JOBS_REMEMBERED`, newest kept, because that is
 * what one poll can ask about.
 */

export type PendingStorage = {
  read(key: string): Promise<string | null>;
  write(key: string, value: string): Promise<void>;
};

export type PendingJob = {
  jobId: string;
  /** What the file was called on this phone. `null` when the picker gave none. */
  filename: string | null;
  /** When it was uploaded, ISO-8601. It decides who is dropped when the cap bites. */
  at: string;
};

export const PENDING_KEY = 'aerset.import-jobs';

/**
 * How many ids are kept. **Sixty, and the number is the API's**
 * (`logbook.py::MAX_JOBS_PER_QUESTION`): the poll asks about all of them in one
 * request, and asking about sixty-one would be a 422 naming a limit this side
 * chose to exceed. It is written here because the poll's shape depends on it, and
 * it is the ONLY number of the API's that this app copies — the file cap and the
 * size cap arrive inside their own refusals instead.
 */
export const MAX_JOBS_REMEMBERED = 60;

function isPending(value: unknown): value is PendingJob {
  if (!value || typeof value !== 'object') return false;
  const row = value as Record<string, unknown>;
  return (
    typeof row.jobId === 'string' &&
    row.jobId.length > 0 &&
    (row.filename === null || typeof row.filename === 'string') &&
    typeof row.at === 'string'
  );
}

export async function readPending(storage: PendingStorage): Promise<PendingJob[]> {
  const raw = await storage.read(PENDING_KEY);
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(isPending);
  } catch {
    // Unreadable is empty, the same answer the checklist queue gives and for the
    // same reason: an app that cannot open its own import screen because of a
    // half-written file is worse than one that lost track of a job whose
    // proposal is still on the server and still reachable from the studio.
    return [];
  }
}

export async function writePending(storage: PendingStorage, jobs: PendingJob[]): Promise<void> {
  await storage.write(PENDING_KEY, JSON.stringify(jobs));
}

/**
 * Remember these jobs, keeping whatever was already waiting.
 *
 * An id already on the list is UPDATED rather than duplicated — the same file
 * uploaded twice in one session would otherwise be polled twice and drawn twice —
 * and the newest survive the cap, because the oldest of sixty-one is the one
 * whose proposal somebody has already had the longest to confirm.
 */
export async function rememberJobs(
  storage: PendingStorage,
  jobs: PendingJob[],
): Promise<PendingJob[]> {
  const current = await readPending(storage);
  const byId = new Map(current.map((job) => [job.jobId, job]));
  for (const job of jobs) byId.set(job.jobId, job);
  const merged = [...byId.values()].slice(-MAX_JOBS_REMEMBERED);
  await writePending(storage, merged);
  return merged;
}

/**
 * These jobs became flights. Returns what is left, so a caller need not read
 * again.
 *
 * A set and not one id at a time because the poll can find several `confirmed`
 * in the same tick — somebody confirming from the studio while the phone
 * watches — and three writes of the same key in a row is three chances for the
 * last one to be built on a stale read.
 */
export async function forgetJobs(
  storage: PendingStorage,
  jobIds: readonly string[],
): Promise<PendingJob[]> {
  if (jobIds.length === 0) return readPending(storage);
  const gone = new Set(jobIds);
  const left = (await readPending(storage)).filter((job) => !gone.has(job.jobId));
  await writePending(storage, left);
  return left;
}
