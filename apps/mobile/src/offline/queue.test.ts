// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  enqueueTick,
  flushQueue,
  type PendingTick,
  QUEUE_KEY,
  type QueueStorage,
  readQueue,
  type SendOutcome,
  tickKey,
} from './queue';

function memory(
  initial: Record<string, string> = {},
): QueueStorage & { seen: Record<string, string> } {
  const seen = { ...initial };
  return {
    seen,
    read: async (key) => seen[key] ?? null,
    write: async (key, value) => {
      seen[key] = value;
    },
  };
}

const tick = (itemId: string, state: PendingTick['state'] = 'DONE'): PendingTick => ({
  shootId: 'shoot-1',
  itemId,
  state,
  at: '2026-09-09T08:00:00.000Z',
});

describe('the field queue', () => {
  it('keeps ONE intent per line, the last one', async () => {
    const storage = memory();
    await enqueueTick(storage, tick('a', 'DONE'));
    await enqueueTick(storage, tick('b', 'DONE'));
    const after = await enqueueTick(storage, tick('a', 'TODO'));

    expect(after.map(tickKey)).toEqual(['shoot-1:b', 'shoot-1:a']);
    expect(after.find((each) => each.itemId === 'a')?.state).toBe('TODO');
  });

  it('sends what is pending and empties itself', async () => {
    const storage = memory();
    await enqueueTick(storage, tick('a'));
    await enqueueTick(storage, tick('b'));

    const sent: string[] = [];
    const report = await flushQueue(storage, async (each) => {
      sent.push(each.itemId);
      return { ok: true };
    });

    expect(sent).toEqual(['a', 'b']);
    expect(report.sent.map((each) => each.itemId)).toEqual(['a', 'b']);
    expect(report).toMatchObject({ dropped: 0, remaining: [], stoppedAt: null });
    expect(await readQueue(storage)).toEqual([]);
  });

  it('STOPS on a network error and loses nothing', async () => {
    const storage = memory();
    await enqueueTick(storage, tick('a'));
    await enqueueTick(storage, tick('b'));

    let calls = 0;
    const report = await flushQueue(storage, async (): Promise<SendOutcome> => {
      calls += 1;
      return { ok: false, status: null };
    });

    // One attempt, not two: emptying a queue against a dead connection is how a
    // queue loses work.
    expect(calls).toBe(1);
    expect(report.stoppedAt).toBeNull();
    expect(report.remaining.map((each) => each.itemId)).toEqual(['a', 'b']);
    expect((await readQueue(storage)).map((each) => each.itemId)).toEqual(['a', 'b']);
  });

  it('drops a line the studio deleted (404) and carries on', async () => {
    const storage = memory();
    await enqueueTick(storage, tick('gone'));
    await enqueueTick(storage, tick('alive'));

    const report = await flushQueue(storage, async (each) =>
      each.itemId === 'gone' ? { ok: false, status: 404 } : { ok: true },
    );

    expect(report.sent.map((each) => each.itemId)).toEqual(['alive']);
    expect(report).toMatchObject({ dropped: 1, stoppedAt: null });
    expect(await readQueue(storage)).toEqual([]);
  });

  it('stops on a 401 and keeps the work for the next credential', async () => {
    const storage = memory();
    await enqueueTick(storage, tick('a'));
    const report = await flushQueue(storage, async () => ({ ok: false, status: 401 }));

    expect(report.stoppedAt).toBe(401);
    expect((await readQueue(storage)).map((each) => each.itemId)).toEqual(['a']);
  });

  it('reads an unreadable store as empty instead of refusing to start', async () => {
    const storage = memory({ [QUEUE_KEY]: 'not json at all' });
    expect(await readQueue(storage)).toEqual([]);
  });

  it('throws away an entry whose state is not one the contract publishes', async () => {
    const storage = memory({
      [QUEUE_KEY]: JSON.stringify([
        { shootId: 's', itemId: 'i', state: 'MAYBE', at: '2026-09-09T08:00:00.000Z' },
        { shootId: 's', itemId: 'j', state: 'DONE', at: '2026-09-09T08:00:00.000Z' },
      ]),
    });
    expect((await readQueue(storage)).map((each) => each.itemId)).toEqual(['j']);
  });
});
