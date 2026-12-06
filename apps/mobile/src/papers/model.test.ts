// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Document } from './model';
import {
  daysUntil,
  EXPIRY_HORIZON_DAYS,
  groupPapers,
  paperHolder,
  papersSummary,
  summaryTone,
  validityOf,
} from './model';

/**
 * THE VALIDITY OF A PAPER, and the grouping, without a screen.
 *
 * These are the two answers the cards paint, so they are measured on their own:
 * every one of them is a date subtraction or a partition, and a component test
 * would prove them through three layers of rendering while telling you nothing
 * about the day a paper falls on the boundary.
 *
 * The clock is passed IN. A test that read `new Date()` would be a test that
 * changes its answer at midnight, and the four states of this file are exactly
 * the ones that live on a boundary.
 */

const TODAY = new Date(2026, 8, 10); // 10 September 2026, local calendar day.

function paper(over: Partial<Document> = {}): Document {
  return {
    id: 'doc-1',
    category: 'PILOT',
    kind: 'INSURANCE',
    title: 'Póliza RC 2026',
    crew_member_id: null,
    holder: null,
    issuer: null,
    doc_number: null,
    issued_on: null,
    expires_on: null,
    filename: 'seguro.pdf',
    content_type: 'application/pdf',
    size_bytes: 2189,
    ocr_status: 'SKIPPED',
    ocr_extracted: null,
    confirmed: true,
    notes: null,
    created_at: '2026-08-10T22:02:34.282420Z',
    covered_equipment_ids: [],
    ...over,
  };
}

describe('how many days are left', () => {
  it('counts CALENDAR days and not elapsed hours', () => {
    expect(daysUntil('2026-09-10', TODAY)).toBe(0);
    expect(daysUntil('2026-09-11', TODAY)).toBe(1);
    expect(daysUntil('2026-09-09', TODAY)).toBe(-1);
  });

  it('crosses the daylight-saving change without losing a day', () => {
    // Spain moves its clock on the last Sunday of October. Comparing local
    // instants gives 50,96 days here, which rounds to 51 by luck and to 50 with
    // the subtraction the other way round; pinning both ends to UTC midnight
    // makes it a count of days rather than of hours.
    expect(daysUntil('2026-10-31', TODAY)).toBe(51);
  });

  it('answers null to something that is not a date, instead of NaN', () => {
    expect(daysUntil('', TODAY)).toBeNull();
    expect(daysUntil('mañana', TODAY)).toBeNull();
  });
});

describe('which chip a paper wears', () => {
  it('is expired the day AFTER it expires and not on the day itself', () => {
    // The API's own arithmetic: a paper expiring today still covers today.
    expect(validityOf('2026-09-10', TODAY)).toEqual({ state: 'soon', days: 0 });
    expect(validityOf('2026-09-09', TODAY)).toEqual({ state: 'expired', days: -1 });
  });

  it('is «soon» up to the studio’s own horizon and «valid» one day past it', () => {
    const soon = validityOf('2026-12-09', TODAY); // 90 days
    expect(soon.state).toBe('soon');
    expect(soon.days).toBe(EXPIRY_HORIZON_DAYS);
    expect(validityOf('2026-12-10', TODAY).state).toBe('valid');
  });

  it('with NO date says so and never says «in force»', () => {
    // The whole point of a fourth state: an operations manual with no expiry is
    // the ordinary case, and «en vigor» about it would be an assertion nobody
    // recorded.
    expect(validityOf(null, TODAY)).toEqual({ state: 'unknown', days: null });
  });
});

describe('the summary of what is expiring', () => {
  it('counts the expired and the soon apart', () => {
    const summary = papersSummary(
      [
        paper({ id: 'a', expires_on: '2025-12-31' }),
        paper({ id: 'b', expires_on: '2026-09-01' }),
        paper({ id: 'c', expires_on: '2026-10-15' }),
        paper({ id: 'd', expires_on: '2027-03-31' }),
        paper({ id: 'e', expires_on: null }),
      ],
      TODAY,
    );
    expect(summary).toEqual({ expired: 2, soon: 1 });
  });

  it('gives the notice the WORST tone and not an average', () => {
    expect(summaryTone({ expired: 1, soon: 9 })).toBe('bad');
    expect(summaryTone({ expired: 0, soon: 1 })).toBe('warn');
    expect(summaryTone({ expired: 0, soon: 0 })).toBe('ok');
  });
});

describe('the folders', () => {
  const labels = {
    PILOT: 'Documentos del piloto',
    FLIGHT_PERMIT: 'Permisos de vuelo',
    unfiled: 'Fuera de nuestras carpetas',
  };

  it('always publishes the two known ones, empty included', () => {
    const [pilot, permits] = groupPapers([paper({ category: 'PILOT' })], labels);
    expect([pilot?.key, permits?.key]).toEqual(['PILOT', 'FLIGHT_PERMIT']);
    expect(permits?.items).toEqual([]);
    // An empty folder is a gap in a shoot's paperwork, so it has to be paintable.
    expect(permits?.unfiled).toBe(false);
  });

  it('does NOT lose a paper filed under a folder outside the vocabulary', () => {
    // `documents.category` was a bare `varchar(30)` with no `CHECK` until 0089,
    // and a row written straight to the database can still carry one. A screen
    // that filtered by folder would make it invisible instead of merely unbacked
    // — which is the bug the web's own screen fixed.
    const groups = groupPapers(
      [paper({ id: 'a', category: 'PILOT' }), paper({ id: 'x', category: 'OPERADOR' })],
      labels,
    );
    expect(groups).toHaveLength(3);
    const unfiled = groups.at(-1);
    expect(unfiled).toMatchObject({ key: 'OPERADOR', unfiled: true });
    expect(unfiled?.items.map((row) => row.id)).toEqual(['x']);
  });

  it('keeps the API’s order inside a folder and sorts nothing', () => {
    const groups = groupPapers(
      [paper({ id: 'first' }), paper({ id: 'second' }), paper({ id: 'third' })],
      labels,
    );
    expect(groups.at(0)?.items.map((row) => row.id)).toEqual(['first', 'second', 'third']);
  });
});

describe('whose paper it is', () => {
  it('joins the holder and the issuer the way the studio does', () => {
    expect(paperHolder(paper({ holder: 'Ana Pérez', issuer: 'AXA' }))).toBe('Ana Pérez · AXA');
    expect(paperHolder(paper({ holder: 'Ana Pérez' }))).toBe('Ana Pérez');
    // Nothing to say is `null` and never an empty string: the card decides not to
    // paint the line at all.
    expect(paperHolder(paper())).toBeNull();
  });
});
