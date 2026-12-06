// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  groupBySection,
  type MergedItem,
  type Shoot,
  sectionNumeral,
  timeWindow,
  todaysShoots,
} from './today';

/**
 * The pure half of the field screen's new work: which shoots are today, how the
 * list breaks into blocks, and how a block and an hour are written.
 *
 * It lives beside `today.test.ts` rather than inside it because that file pins
 * the queue's overlay and this one pins the SHAPE of the screen; two files also
 * mean two lanes can edit them without meeting.
 */
function shoot(id: string, date: string, start: string | null, end: string | null = null): Shoot {
  return {
    id,
    scheduled_date: date,
    start_time: start,
    end_time: end,
    project_title: `Rodaje ${id}`,
    location_name: 'La Magdalena',
  } as unknown as Shoot;
}

function item(id: string, section: string): MergedItem {
  return {
    id,
    section,
    label: `Punto ${id}`,
    state: 'TODO',
    queued: false,
  } as unknown as MergedItem;
}

describe('which shoots are today', () => {
  it('keeps ALL of them and not only the first', () => {
    const diary = [
      shoot('a', '2026-09-10', '12:00'),
      shoot('b', '2026-09-11', '09:00'),
      shoot('c', '2026-09-10', '09:00'),
    ];
    expect(todaysShoots(diary, '2026-09-10').map((each) => each.id)).toEqual(['c', 'a']);
  });

  it('puts a shoot with no hour LAST: one with an hour is the one about to fly', () => {
    const diary = [shoot('sin', '2026-09-10', null), shoot('con', '2026-09-10', '18:00')];
    expect(todaysShoots(diary, '2026-09-10').map((each) => each.id)).toEqual(['con', 'sin']);
  });

  it('answers nothing for a day with nothing in it', () => {
    expect(todaysShoots([shoot('a', '2026-09-12', '09:00')], '2026-09-10')).toEqual([]);
  });

  it('does not reorder the caller’s array', () => {
    // `sort` is in place, so a shared diary would come back shuffled for anybody
    // else holding it — including the screen's own state.
    const diary = [shoot('a', '2026-09-10', '12:00'), shoot('c', '2026-09-10', '09:00')];
    const before = diary.map((each) => each.id);
    todaysShoots(diary, '2026-09-10');
    expect(diary.map((each) => each.id)).toEqual(before);
  });
});

describe('the list, in blocks', () => {
  it('groups consecutive lines under their section, in the order they arrived', () => {
    const blocks = groupBySection([
      item('1', 'Meteorología'),
      item('2', 'Preparativos'),
      item('3', 'Preparativos'),
    ]);
    expect(blocks.map((block) => block.section)).toEqual(['Meteorología', 'Preparativos']);
    expect(blocks[1]?.items).toHaveLength(2);
  });

  it('keeps two RUNS with the same heading apart', () => {
    // Two lists copied onto one shoot can each carry a «Meteorología». Merging
    // them by name would put the day-before's points inside the preflight's.
    const blocks = groupBySection([
      item('1', 'Meteorología'),
      item('2', 'Preparativos'),
      item('3', 'Meteorología'),
    ]);
    expect(blocks).toHaveLength(3);
  });

  it('answers nothing for a shoot with no list on it', () => {
    expect(groupBySection([])).toEqual([]);
  });
});

describe('a section’s numeral', () => {
  it('starts at 02, because the screen’s header is 01', () => {
    expect(sectionNumeral(0)).toBe('02');
  });

  it('is two digits until it is not', () => {
    expect(sectionNumeral(7)).toBe('09');
    expect(sectionNumeral(98)).toBe('100');
  });
});

describe('the window a shoot is flown in', () => {
  it('drops the seconds the API publishes', () => {
    expect(timeWindow({ start_time: '09:00:00', end_time: '11:30:00' })).toBe('09:00 – 11:30');
  });

  it('says the one hour it has when there is only one', () => {
    expect(timeWindow({ start_time: '09:00:00', end_time: null })).toBe('09:00');
    expect(timeWindow({ start_time: null, end_time: '11:30:00' })).toBe('11:30');
  });

  it('answers NOTHING with no hour at all, so the screen can say what it does not know', () => {
    expect(timeWindow({ start_time: null, end_time: null })).toBeNull();
  });
});
