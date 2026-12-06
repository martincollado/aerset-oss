// SPDX-License-Identifier: AGPL-3.0-or-later
import type { PendingTick } from '@/offline/queue';
import {
  applySent,
  type ChecklistItem,
  mergeQueue,
  pickTodaysShoot,
  progress,
  type Shoot,
  todayIso,
} from './today';

const shoot = (id: string, date: string, start: string | null): Shoot =>
  ({ id, scheduled_date: date, start_time: start }) as unknown as Shoot;

const item = (id: string, state: ChecklistItem['state']): ChecklistItem =>
  ({
    id,
    label: id,
    section: 'antes',
    state,
    sort: 0,
    origin: 'OPERATIONAL',
  }) as unknown as ChecklistItem;

const tick = (itemId: string, state: PendingTick['state'], shootId = 's1'): PendingTick => ({
  shootId,
  itemId,
  state,
  at: '2026-09-09T06:00:00.000Z',
});

describe('today', () => {
  it('is the phone’s calendar date and not UTC’s', () => {
    // 00:30 in Madrid on the 9th is still the 8th in UTC. A shoot filtered by
    // `toISOString()` would vanish for that hour every summer night.
    const local = new Date(2026, 8, 9, 0, 30, 0);
    expect(todayIso(local)).toBe('2026-09-09');
  });
});

describe('the shoot of the day', () => {
  it('takes the one scheduled today', () => {
    const chosen = pickTodaysShoot(
      [shoot('a', '2026-09-08', '08:00'), shoot('b', '2026-09-09', '10:00')],
      '2026-09-09',
    );
    expect(chosen?.id).toBe('b');
  });

  it('with two on the same day, the earliest, and one with no time is the later', () => {
    expect(
      pickTodaysShoot(
        [shoot('late', '2026-09-09', null), shoot('early', '2026-09-09', '07:15')],
        '2026-09-09',
      )?.id,
    ).toBe('early');
  });

  it('answers null rather than the first shoot of the book', () => {
    expect(pickTodaysShoot([shoot('a', '2026-09-08', '08:00')], '2026-09-09')).toBeNull();
    expect(pickTodaysShoot([], '2026-09-09')).toBeNull();
  });
});

describe('the queue laid over the list', () => {
  it('shows the tick that has not been sent yet', () => {
    const merged = mergeQueue([item('i1', 'TODO'), item('i2', 'TODO')], [tick('i1', 'DONE')], 's1');
    expect(merged.map((each) => [each.id, each.state, each.queued])).toEqual([
      ['i1', 'DONE', true],
      ['i2', 'TODO', false],
    ]);
  });

  it('ignores intents belonging to ANOTHER shoot', () => {
    const merged = mergeQueue([item('i1', 'TODO')], [tick('i1', 'DONE', 'other')], 's1');
    expect(merged[0]).toMatchObject({ state: 'TODO', queued: false });
  });

  it('counts what the pilot sees, queue included', () => {
    const merged = mergeQueue([item('i1', 'TODO'), item('i2', 'DONE')], [tick('i1', 'DONE')], 's1');
    expect(progress(merged)).toEqual({ done: 2, total: 2 });
  });
});

describe('what already reached the API', () => {
  it('stays ticked once it leaves the queue', () => {
    // The regression this exists for: after a successful flush the queue is
    // empty, so `mergeQueue` lays nothing over the list, and the list in memory
    // is the one read BEFORE the tick. Without folding, the counter goes back to
    // zero at the moment the work arrives.
    const items = [item('i1', 'TODO'), item('i2', 'TODO')];
    const after = applySent(items, [tick('i1', 'DONE')]);
    expect(progress(mergeQueue(after, [], 's1'))).toEqual({ done: 1, total: 2 });
  });

  it('leaves the list alone when nothing was sent', () => {
    const items = [item('i1', 'TODO')];
    expect(applySent(items, [])).toBe(items);
  });
});
