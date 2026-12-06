// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Shoot } from '@/field/today';
import { es } from '@/i18n/es';
import {
  expirySummary,
  firstBlockedShoot,
  latestNotices,
  nextShoot,
  PANEL_SECTIONS,
  panelNumeral,
  papersLine,
  pointOf,
} from './panel';

/**
 * The panel's arithmetic, on its own.
 *
 * What is asserted here is what a rendered component could not be made to assert:
 * that the column's numerals do not move, that «el próximo» is a different
 * question from «el de hoy», and that the paperwork's line is the studio's own
 * sentence rather than a second wording of it.
 */
const SHOOT = {
  id: 's1',
  scheduled_date: '2026-09-10',
  start_time: '09:00:00',
  project_title: 'Santander ciudad',
} as unknown as Shoot;

function shoot(over: Partial<Shoot>): Shoot {
  return { ...SHOOT, ...over } as Shoot;
}

describe('the panel’s column', () => {
  it('numbers the five blocks 02…06, after the header’s 01', () => {
    expect(PANEL_SECTIONS.map(panelNumeral)).toEqual(['02', '03', '04', '05', '06']);
  });

  it('gives each block a numeral that does not depend on what any reader answered', () => {
    // The whole point: `panelNumeral` takes the SECTION and never an index, so
    // there is no argument a caller could pass that would shift «Papeles» to `04`
    // on a day the checklist came back with one block fewer.
    expect(panelNumeral('papers')).toBe('05');
    expect(panelNumeral('pending')).toBe('06');
  });
});

describe('the next shoot', () => {
  const today = '2026-09-10';

  it('is the earliest one STRICTLY after today', () => {
    const found = nextShoot(
      [
        shoot({ id: 'later', scheduled_date: '2026-09-20' }),
        shoot({ id: 'today', scheduled_date: today }),
        shoot({ id: 'soon', scheduled_date: '2026-09-12' }),
        shoot({ id: 'past', scheduled_date: '2026-09-01' }),
      ],
      today,
    );
    expect(found?.id).toBe('soon');
  });

  it('does not offer one of TODAY, which has its own block above', () => {
    expect(nextShoot([shoot({ scheduled_date: today })], today)).toBeNull();
  });

  it('breaks a same-day tie by the hour, and an hourless shoot goes last', () => {
    const found = nextShoot(
      [
        shoot({ id: 'hourless', scheduled_date: '2026-09-12', start_time: null }),
        shoot({ id: 'early', scheduled_date: '2026-09-12', start_time: '07:00:00' }),
      ],
      today,
    );
    expect(found?.id).toBe('early');
  });

  it('answers null on an empty diary rather than throwing', () => {
    expect(nextShoot([], today)).toBeNull();
  });
});

describe('the point the weather is asked about', () => {
  it('is the location’s when it has both figures', () => {
    expect(pointOf({ lat: 43.4623, lon: -3.81 })).toEqual({ lat: 43.4623, lon: -3.81 });
  });

  it('is nothing when either is missing, so the block falls through to the phone', () => {
    // Both are nullable on `LocationOut`, and half a coordinate is not a place.
    expect(pointOf({ lat: 43.4623, lon: null })).toBeNull();
    expect(pointOf({ lat: null, lon: null })).toBeNull();
    expect(pointOf({})).toBeNull();
    expect(pointOf(null)).toBeNull();
  });

  it('keeps a ZERO, which is a coordinate and not a hole', () => {
    expect(pointOf({ lat: 0, lon: 0 })).toEqual({ lat: 0, lon: 0 });
  });
});

describe('the paperwork’s summary', () => {
  const today = new Date(2026, 8, 10);

  it('counts expired and expiring with the papers screen’s own arithmetic', () => {
    const summary = expirySummary(
      [{ expires_on: '2026-08-01' }, { expires_on: '2026-09-30' }, { expires_on: '2026-10-30' }],
      today,
    );
    expect(summary).toEqual({ expired: 1, soon: 2 });
  });

  it('writes the studio’s line, word for word', () => {
    expect(papersLine({ expired: 2, soon: 1 }, es.papers)).toBe('2 caducados · 1 caduca pronto');
    expect(papersLine({ expired: 1, soon: 0 }, es.papers)).toBe('1 caducado');
    expect(papersLine({ expired: 0, soon: 0 }, es.papers)).toBe(es.papers.summaryAllValid);
  });

  it('prints the EARLIEST shoot a paper stops covering, because it bites first', () => {
    expect(
      firstBlockedShoot([
        { blocks_shoot_on: '2026-11-02' },
        { blocks_shoot_on: null },
        { blocks_shoot_on: '2026-09-14' },
      ]),
    ).toBe('2026-09-14');
    expect(firstBlockedShoot([{ blocks_shoot_on: null }])).toBeNull();
    expect(firstBlockedShoot([])).toBeNull();
  });
});

describe('how many notices fit', () => {
  it('is three, and a shorter list is not padded', () => {
    expect(latestNotices([1, 2, 3, 4, 5])).toEqual([1, 2, 3]);
    expect(latestNotices([1])).toEqual([1]);
    expect(latestNotices([])).toEqual([]);
  });
});
