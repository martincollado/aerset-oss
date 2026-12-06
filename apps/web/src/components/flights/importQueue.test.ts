// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE ARITHMETIC OF A MASS IMPORT — `importQueue.ts` (issue #248, wave 64).
 *
 * What is asserted here is what actually broke when the owner dropped his
 * thirty-five records in at once, and every one of these probes fails against the
 * screen as it was:
 *
 * 1. **Thirty-five files do not travel in one request.** They travel in groups
 *    small enough for the API's cap, which is what stopped the whole card being
 *    refused with `flight_log.too_many_files`.
 * 2. **The groups do not all go at once either.** At most `UPLOAD_LANES` are in
 *    flight, and the assertion is on the OBSERVED peak rather than on the
 *    constant — a pool that leaked one lane would still read three in the source.
 * 3. **A group that fails does not stop the others**, which is the property nine
 *    good records depend on when the tenth request never lands.
 * 4. **The bar and the counts are measured against the same denominator.**
 * 5. **The digest is the SHA-256 the API stores**, checked against a value
 *    computed outside this repository — a digest of our own making would agree
 *    with itself and with nothing else.
 *
 * `node --test` with no browser: that is the whole point of the module existing.
 * `crypto.subtle` and `Blob` are both global in Node 22.
 */

import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import {
  chunk,
  digestOf,
  isSettled,
  POLL_CHUNK,
  progressOf,
  type Stage,
  UPLOAD_CHUNK,
  UPLOAD_LANES,
  withLanes,
} from './importQueue.ts';

/** The API's caps, as they stand. They are NOT imported — there is nothing to
 *  import them from on this side — so they are written down with their source,
 *  which is what makes this probe say something the day one of them moves. */
const API_FILES_PER_REQUEST = 20; // logbook.py::MAX_FILES_PER_REQUEST
const API_JOBS_PER_QUESTION = 60; // logbook.py::MAX_JOBS_PER_QUESTION

test('a card of thirty-five records fits the upload cap, in groups', () => {
  const files = Array.from({ length: 35 }, (_, n) => n);
  const groups = chunk(files, UPLOAD_CHUNK);

  // The bug, stated: one request with all of them in it was over the cap and the
  // whole card came back refused.
  assert.ok(files.length > API_FILES_PER_REQUEST);
  for (const group of groups) {
    assert.ok(
      group.length <= API_FILES_PER_REQUEST,
      `a group of ${group.length} files is over the API's cap of ${API_FILES_PER_REQUEST}`,
    );
  }
  // Nothing is lost and nothing is sent twice.
  assert.deepEqual(groups.flat(), files);
});

test('one poll asks about every job of a card, under the cap', () => {
  const jobs = Array.from({ length: 35 }, (_, n) => n);
  const groups = chunk(jobs, POLL_CHUNK);

  assert.ok(
    POLL_CHUNK <= API_JOBS_PER_QUESTION,
    'the poll would ask about more jobs than the API answers, and every tick would be refused',
  );
  // Thirty-five rows is ONE request a tick and not thirty-five, which is the
  // measurement this route was added for.
  assert.equal(groups.length, 1);
});

test('a size of zero does not loop for ever', () => {
  assert.deepEqual(chunk([1, 2, 3], 0), [[1], [2], [3]]);
  assert.deepEqual(chunk([], 5), []);
});

test('at most UPLOAD_LANES tasks are ever in flight, and the order is kept', async () => {
  let live = 0;
  let peak = 0;
  const tasks = Array.from({ length: 12 }, (_, n) => async () => {
    live += 1;
    peak = Math.max(peak, live);
    await new Promise((resolve) => setTimeout(resolve, 5));
    live -= 1;
    return n;
  });

  const out = await withLanes(tasks, UPLOAD_LANES);

  assert.equal(peak, UPLOAD_LANES, `${peak} requests were in flight at once`);
  assert.deepEqual(out, [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
});

test('a task that throws does not stop the others', async () => {
  const tasks = [
    async () => 'a',
    async () => {
      throw new Error('the tenth request never landed');
    },
    async () => 'c',
  ];

  const out = await withLanes(tasks, 2);

  assert.deepEqual(out, ['a', undefined, 'c']);
});

test('the bar and the counts are measured over the same rows', () => {
  const stages: Stage[] = [
    'saved',
    'saved',
    'duplicate',
    'failed',
    'ready',
    'reading',
    'uploading',
    'unsent',
  ];

  const progress = progressOf(stages);

  assert.equal(progress.total, 8);
  assert.equal(progress.saved, 2);
  assert.equal(progress.duplicate, 1);
  assert.equal(progress.failed, 1);
  assert.equal(progress.ready, 1);
  assert.equal(progress.moving, 2);
  assert.equal(progress.waiting, 1);
  // Five of the eight are no longer moving: two flights, a duplicate, a refusal
  // and a proposal.
  assert.equal(progress.percent, Math.round((5 / 8) * 100));
});

test('an empty list is 0 % and never NaN', () => {
  assert.equal(progressOf([]).percent, 0);
  assert.equal(progressOf([]).total, 0);
});

test('every row of a finished card reads 100 %', () => {
  const stages: Stage[] = ['saved', 'duplicate', 'failed', 'unsupported'];
  assert.equal(progressOf(stages).percent, 100);
  for (const stage of stages) assert.ok(isSettled(stage));
});

test('a proposal waiting to be confirmed is finished for the bar and not for the fold', () => {
  // The distinction the screen leans on: the bar counts a proposal as done —
  // nothing is going to happen to it on its own — while the fold must never hide
  // it, because it is exactly the row that still wants a person.
  assert.equal(progressOf(['ready']).percent, 100);
  assert.equal(isSettled('ready'), false);
});

test('the digest is the SHA-256 the API stores', async () => {
  // The digest of the three bytes `abc`, which is the most published SHA-256
  // there is. Taken from outside this repository on purpose: a value computed by
  // the same code it checks agrees with itself and with nothing else, and what
  // has to hold here is agreement with `hashlib.sha256(data).hexdigest()`.
  const known = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad';

  assert.equal(await digestOf(new Blob([new TextEncoder().encode('abc')])), known);
});

test('the same bytes under two names are the same digest', async () => {
  // Which is the whole premise of the precheck: a card copied before it was
  // wiped comes back with `DJIFlightRecord_2.txt` beside `DJIFlightRecord.txt`,
  // and the name is not what says they are the same record.
  const bytes = new Uint8Array([0x29, 0x03, 0, 0, 0, 0, 0, 0, 0xb4, 0x01, 14, 2]);

  assert.equal(await digestOf(new Blob([bytes])), await digestOf(new Blob([bytes])));
});
