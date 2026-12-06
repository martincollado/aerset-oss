// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';

import {
  kitLinesOf,
  normalizeCode,
  readScan,
  type ScanLine,
  scanGate,
  scanOutcome,
} from './live-scan.ts';

/**
 * The SAME fixture the Python half runs (`test_equipment_code.py`): a code folds the
 * same way on the server and on the device, or a scan finds nothing offline that the
 * server would have found.
 */
const CASES = JSON.parse(
  readFileSync(
    new URL('../../../../packages/live-core/fixtures/equipment_codes.json', import.meta.url),
    'utf8',
  ),
) as {
  normalize: { input: string; expected: string | null }[];
  scan: { input: string; expected: unknown }[];
};

describe('a short code', () => {
  for (const c of CASES.normalize) {
    it(`folds ${JSON.stringify(c.input)}`, () => {
      assert.equal(normalizeCode(c.input), c.expected);
    });
  }
});

describe('a scanned text', () => {
  for (const c of CASES.scan) {
    it(`reads ${JSON.stringify(c.input)}`, () => {
      assert.deepEqual(readScan(c.input), c.expected);
    });
  }
});

const lines: (ScanLine & { phase: string })[] = [
  {
    id: 'l-drone',
    state: 'TODO',
    label: 'DJI Mini 4 Pro · SN1',
    equipment_id: '019f8ec6-5398-7000-8000-0000000000ab',
    equipment_code: '7K2P9QX',
    phase: 'before_takeoff',
  },
  {
    id: 'l-battery',
    state: 'DONE',
    label: 'Batería 1',
    equipment_id: 'b',
    equipment_code: 'BATT001',
    phase: 'before_takeoff',
  },
  {
    id: 'l-filter',
    state: 'N_A',
    label: 'Filtros ND',
    equipment_id: 'f',
    equipment_code: 'ND00001',
    phase: 'before_takeoff',
  },
  // An ordinary line: no piece, never matched whatever is scanned.
  { id: 'l-props', state: 'TODO', label: 'Hélices', phase: 'before_takeoff' },
];

describe('what a scan means for the shoot', () => {
  it('ticks the unticked line of the piece, by short code or by the long label', () => {
    const short = scanOutcome(lines, 'https://app.aerset.com/q/7k2p9qx');
    assert.equal(short.kind, 'tick');
    assert.equal(short.kind === 'tick' && short.line.id, 'l-drone');
    const long = scanOutcome(
      lines,
      'https://app.aerset.com/studio/equipo?pieza=019F8EC6-5398-7000-8000-0000000000AB',
    );
    assert.equal(long.kind === 'tick' && long.line.id, 'l-drone');
  });

  it('says a ticked line is already ticked, and writes nothing', () => {
    const r = scanOutcome(lines, 'BATT001');
    assert.equal(r.kind, 'already');
  });

  it('turns «does not apply» into «here»: a scan proves the piece is on site', () => {
    assert.equal(scanOutcome(lines, 'ND00001').kind, 'tick');
  });

  it('says a code of ours that no line names is not assigned to this shoot', () => {
    const r = scanOutcome(lines, 'https://app.aerset.com/q/ZZZZZZZ');
    assert.deepEqual(r, { kind: 'not_assigned', ref: { kind: 'code', code: 'ZZZZZZZ' } });
  });

  it('says a QR that is not one of our labels is unreadable', () => {
    assert.deepEqual(scanOutcome(lines, 'https://example.com/menu'), { kind: 'unreadable' });
    assert.deepEqual(scanOutcome(lines, ''), { kind: 'unreadable' });
  });

  it('only kit lines take part', () => {
    assert.deepEqual(
      kitLinesOf([{ items: lines }]).map((l) => l.id),
      ['l-drone', 'l-battery', 'l-filter'],
    );
  });
});

describe('the camera sees one label many times', () => {
  it('lets one scan of a text through per window', () => {
    const gate = scanGate(1000);
    assert.equal(gate('A', 0), true);
    assert.equal(gate('A', 500), false);
    assert.equal(gate('B', 600), true);
    assert.equal(gate('A', 700), true);
    assert.equal(gate('A', 1800), true);
  });
});
