// SPDX-License-Identifier: AGPL-3.0-or-later
import { chunk, formatBytes, MAX_FILES_PER_REQUEST, type PickedFile } from './api';
import {
  forgetJobs,
  MAX_JOBS_REMEMBERED,
  PENDING_KEY,
  type PendingJob,
  readPending,
  rememberJobs,
  writePending,
} from './pending';

/**
 * THE JOBS THIS PHONE IS WAITING ON, and the arithmetic around them.
 *
 * The storage is a PORT — a `read` and a `write` of strings, the shape the
 * checklist queue already uses — so this file drives the real module against a
 * `Map` and never a double of the module itself. What it is asserting is the one
 * property the import screen rests on: **leaving does not lose the batch.**
 */
function storage() {
  const rows = new Map<string, string>();
  return {
    rows,
    read: async (key: string) => rows.get(key) ?? null,
    write: async (key: string, value: string) => {
      rows.set(key, value);
    },
  };
}

function job(id: string, filename: string | null = `${id}.txt`): PendingJob {
  return { jobId: id, filename, at: '2026-09-10T09:00:00.000Z' };
}

describe('the pending import jobs', () => {
  it('remembers a batch and reads it back, name included', async () => {
    const store = storage();
    await rememberJobs(store, [job('a'), job('b')]);
    // The name is the only thing on the row a person recognises: a resumed list
    // of four uuids is a list nobody can act on.
    await expect(readPending(store)).resolves.toEqual([job('a'), job('b')]);
  });

  it('keeps what was already waiting when a second batch goes up', async () => {
    const store = storage();
    await rememberJobs(store, [job('a')]);
    await rememberJobs(store, [job('b')]);
    const left = await readPending(store);
    expect(left.map((row) => row.jobId)).toEqual(['a', 'b']);
  });

  it('updates an id it already has instead of duplicating it', async () => {
    const store = storage();
    await rememberJobs(store, [job('a', 'primero.txt')]);
    await rememberJobs(store, [job('a', 'segundo.txt')]);
    const left = await readPending(store);
    // Twice would mean polling it twice and drawing it twice.
    expect(left).toHaveLength(1);
    expect(left[0]?.filename).toBe('segundo.txt');
  });

  it('caps the list at what ONE poll can ask about, keeping the newest', async () => {
    const store = storage();
    const many = Array.from({ length: MAX_JOBS_REMEMBERED + 5 }, (_, index) => job(`j${index}`));
    await rememberJobs(store, many);
    const left = await readPending(store);
    expect(left).toHaveLength(MAX_JOBS_REMEMBERED);
    // The oldest go, because their proposal has had the longest to be confirmed.
    expect(left[0]?.jobId).toBe('j5');
  });

  it('forgets the jobs that became flights and nothing else', async () => {
    const store = storage();
    await rememberJobs(store, [job('a'), job('b'), job('c')]);
    const left = await forgetJobs(store, ['a', 'c']);
    expect(left.map((row) => row.jobId)).toEqual(['b']);
  });

  it('reads unreadable storage as empty instead of refusing to open the screen', async () => {
    const store = storage();
    store.rows.set(PENDING_KEY, '{half-writ');
    await expect(readPending(store)).resolves.toEqual([]);
  });

  it('drops a row that is not a job, and keeps the ones that are', async () => {
    const store = storage();
    await writePending(store, [job('a')]);
    store.rows.set(PENDING_KEY, JSON.stringify([job('a'), { jobId: 7 }, null]));
    await expect(readPending(store)).resolves.toEqual([job('a')]);
  });
});

describe('the arithmetic of an upload', () => {
  it('cuts a card into requests of the size the API accepts', () => {
    const files = Array.from({ length: 21 }, (_, index) => `f${index}`);
    const batches = chunk(files, MAX_FILES_PER_REQUEST);
    // Twenty-one files are TWO requests, and the second carries the one that is
    // left — not a refusal telling the pilot off for a batch this screen could
    // have arranged.
    expect(batches.map((batch) => batch.length)).toEqual([20, 1]);
    expect(batches.flat()).toEqual(files);
  });

  it('does not invent a batch for no files', () => {
    expect(chunk([] as PickedFile[], MAX_FILES_PER_REQUEST)).toEqual([]);
  });

  it('writes a size the way a person reads it, and says nothing when there is none', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1536)).toBe('1,5 kB');
    expect(formatBytes(2_400_000)).toBe('2,4 MB');
    // The picker does not always give a size, and a `0 B` would be a claim.
    expect(formatBytes(null)).toBeNull();
  });
});
