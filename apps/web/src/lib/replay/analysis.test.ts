// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
import { describe, test } from 'node:test';
import {
  goHomeEpisodes,
  linkLosses,
  measure,
  modeShares,
  rangeCsv,
  rangeFilename,
  verticalRates,
} from './analysis.ts';
import { parseReplay } from './model.ts';
import type { ReplayEvent, ReplayPayload } from './types.ts';

/**
 * THE MEASUREMENTS OF #254, PINNED AGAINST THE REAL RECORD.
 *
 * Every figure this module publishes was decided by measuring the reference
 * flight — `src/fixtures/replay-sample.json`, a Mini 3 Pro of 4.323 samples —
 * and three candidates from the issue's own list did not survive that
 * measurement. Those three are the ones worth a test, because each of them is a
 * number that looks perfectly reasonable and is wrong:
 *
 *  1. the vertical rate taken off `velocityZ`, which is UPSIDE DOWN;
 *  2. the link losses counted from `rcSignal`, which reads 0 for 87 % of a
 *     flight whose link never faltered;
 *  3. the returns home counted only from `rth` events, which answers zero about
 *     a flight that plainly went home.
 *
 * A test that only asserted «it returns a number» would pass on all three.
 * These assert the DIRECTION and the SOURCE.
 *
 * The fixture is read from disk rather than imported so that 1,6 MB cannot end
 * up in a bundle by accident, which is the same reason the two pages read it
 * that way. It is 4.323 samples, so the whole file parses in a few
 * milliseconds — measured, not assumed.
 */

const FIXTURE = new URL('../../fixtures/replay-sample.json', import.meta.url);

function reference(): { payload: ReplayPayload; model: ReturnType<typeof parseReplay> } {
  const payload = JSON.parse(readFileSync(FIXTURE, 'utf-8')) as ReplayPayload;
  return { payload, model: parseReplay(payload) };
}

/** A tiny synthetic model, for the properties the fixture cannot exercise. */
function events(...rows: [number, string][]): ReplayEvent[] {
  return rows.map(([t_ms, kind]) => ({ t_ms, kind, severity: 'info', code: null, message: null }));
}

describe('the vertical rate is measured over the HEIGHT', () => {
  test('a climb comes back as a climb', () => {
    // Ten seconds up at exactly 2 m/s, sampled at 10 Hz.
    const tMs = Array.from({ length: 101 }, (_, i) => i * 100);
    const height = tMs.map((t) => (t / 1000) * 2);
    const rates = verticalRates(tMs, height);
    assert.ok(rates.climbMs !== null && Math.abs(rates.climbMs - 2) < 0.01);
    assert.equal(rates.descentMs, null, 'a flight that only climbed has no descent');
  });

  test('a descent comes back POSITIVE and named as a descent', () => {
    const tMs = Array.from({ length: 101 }, (_, i) => i * 100);
    const height = tMs.map((t) => 30 - (t / 1000) * 1.5);
    const rates = verticalRates(tMs, height);
    assert.equal(rates.climbMs, null);
    assert.ok(rates.descentMs !== null && Math.abs(rates.descentMs - 1.5) < 0.01);
  });

  test('a hole in the height does not become a rate', () => {
    const tMs = [0, 1000, 2000];
    const height = [0, Number.NaN, 0];
    assert.deepEqual(verticalRates(tMs, height), { climbMs: null, descentMs: null });
  });

  test('a window stretched across a gap in the log is NOT a rate', () => {
    // The log skips ninety seconds — which the reference record does, where the
    // link went. A difference taken across that hole is an average of a gap.
    const tMs = [0, 90_000];
    const height = [0, 90];
    assert.deepEqual(verticalRates(tMs, height), { climbMs: null, descentMs: null });
  });

  test('THE PROBE: `velocityZ` disagrees with the height on the reference record', () => {
    // This is the measurement that decided the module, asserted rather than
    // narrated: on the reference flight the log's own vertical speed carries the
    // OPPOSITE sign to the change in height. The day a record arrives where it
    // does not, this test is what says the convention moved.
    const { payload, model } = reference();
    const column = payload.series.velocityZ ?? [];
    let same = 0;
    let counted = 0;
    for (let i = 1; i < model.n; i++) {
      const seconds = (model.tMs[i] - model.tMs[i - 1]) / 1000;
      if (seconds <= 0) continue;
      const change = (model.height[i] - model.height[i - 1]) / seconds;
      const published = column[i];
      if (Math.abs(change) < 0.3 || typeof published !== 'number' || published === 0) continue;
      counted++;
      if (change > 0 === published > 0) same++;
    }
    assert.ok(counted > 100, 'not enough moving samples to say anything');
    assert.ok(
      same / counted < 0.3,
      `the log's vertical speed agreed with the height ${same}/${counted} of the time, so it is ` +
        'no longer safe to say it is positive downwards — re-read the header of analysis.ts',
    );
  });
});

describe('the link is counted from the EVENTS', () => {
  test('a loss and its recovery are one episode with a duration', () => {
    const answer = linkLosses(events([1000, 'link_loss'], [4000, 'link_restored']), 10_000);
    assert.deepEqual(answer, { count: 1, totalMs: 3000, openAtTheEnd: false });
  });

  test('a loss that never recovers runs to the end and SAYS so', () => {
    const answer = linkLosses(events([8000, 'link_loss']), 10_000);
    assert.deepEqual(answer, { count: 1, totalMs: 2000, openAtTheEnd: true });
  });

  test('a recovery with no loss open before it invents nothing', () => {
    assert.deepEqual(linkLosses(events([500, 'link_restored']), 10_000), {
      count: 0,
      totalMs: 0,
      openAtTheEnd: false,
    });
  });

  test('THE PROBE: the reference record reads 0 % on the RC series and lost the link ZERO times', () => {
    // Both halves in one assertion, because either alone is misleading: the
    // series is zero most of the flight, and the honest answer is nevertheless
    // that nothing was lost.
    const { payload, model } = reference();
    const signal = payload.series.rcSignal ?? [];
    const zeros = signal.filter((v) => v === 0).length;
    assert.ok(
      zeros / signal.length > 0.5,
      'the RC series stopped reading zero most of the flight; re-read why there is no ' +
        '«señal RC mínima» figure before adding one',
    );
    assert.equal(linkLosses(model.events, model.durationMs).count, 0);
  });
});

describe('the returns home are asked of two readings, in order', () => {
  test('`goHomeStatus` answers when the record carried it', () => {
    const rows: ReplayEvent[] = [
      { t_ms: 100, kind: 'rth', severity: 'warning', code: 'RCOnekeyGoHome', message: null },
      { t_ms: 200, kind: 'flight_mode', severity: 'info', code: 'GoHome', message: null },
    ];
    const answer = goHomeEpisodes(rows);
    assert.equal(answer.from, 'go_home_status');
    assert.equal(answer.count, 1, 'the two readings are one episode, never two');
    assert.deepEqual(answer.causes, ['RCOnekeyGoHome']);
  });

  test('the flight mode answers when it did not', () => {
    const answer = goHomeEpisodes(
      events([100, 'flight_mode']).map((e) => ({ ...e, code: 'GoHome' })),
    );
    assert.equal(answer.from, 'flight_mode');
    assert.equal(answer.count, 1);
  });

  test('THE PROBE: the reference record went home and carries no `rth` event', () => {
    const { model } = reference();
    assert.equal(
      model.events.some((event) => event.kind === 'rth'),
      false,
    );
    const answer = goHomeEpisodes(model.events);
    assert.equal(answer.from, 'flight_mode');
    assert.equal(answer.count, 1, 'the reference flight went home exactly once');
  });
});

describe('the record-wide figures of the reference flight', () => {
  test('they are the ones measured on 2026-09-09', () => {
    const { payload, model } = reference();
    const figures = measure(payload, model);
    assert.equal(figures.minSatellites, 25);
    assert.ok(figures.maxBatteryTempC !== null && Math.abs(figures.maxBatteryTempC - 35.7) < 0.05);
    assert.equal(figures.seriousCount, 0);
    // The record carries no pilot series, which is the normal case and is the
    // dash on screen rather than a zero.
    assert.equal(figures.maxPilotDistanceM, null);
    // The modes, longest first, and the sum is the flight.
    assert.equal(figures.modes[0].code, 'GPSGentle');
    const total = figures.modes.reduce((sum, share) => sum + share.ms, 0);
    assert.ok(Math.abs(total - model.durationMs) < 1000);
  });

  test('the mode breakdown does not charge the last sample to anybody', () => {
    const { model } = reference();
    const shares = modeShares(model);
    assert.ok(shares.length > 1);
    assert.ok(shares.every((share) => share.ms >= 0));
  });
});

describe('taking the stretch out', () => {
  test('the CSV carries the samples of the range and nothing else', () => {
    const { payload, model } = reference();
    const csv = rangeCsv(payload, model, 10_000, 20_000);
    const lines = csv.trimEnd().split('\n');
    const head = lines[0].split(',');
    assert.equal(head[0], 't_ms');
    assert.deepEqual(head.slice(1, 3), ['lat', 'lon']);
    // Every wire column travels; the pilot's own series is not among them,
    // because it is not part of `payload.series` at all.
    assert.ok(head.includes('height') && head.includes('rcSignal'));
    assert.ok(!head.some((name) => name.startsWith('pilot')));

    const first = Number(lines[1].split(',')[0]);
    const last = Number(lines[lines.length - 1].split(',')[0]);
    assert.ok(first >= 10_000 && last <= 20_000);
    // 10 Hz over ten seconds, both ends included.
    assert.ok(lines.length > 90 && lines.length < 110, `${lines.length} lines`);
  });

  test('a hole is an EMPTY cell and never a zero', () => {
    const { payload, model } = reference();
    const csv = rangeCsv(payload, model, 0, 500);
    const head = csv.split('\n')[0].split(',');
    const column = head.indexOf('batteryCurrent');
    assert.ok(column > 0, 'the reference record carries an all-null battery current');
    for (const line of csv.trimEnd().split('\n').slice(1)) {
      assert.equal(line.split(',')[column], '');
    }
  });

  test('a flag travels as 1 and 0, which is what a spreadsheet can read', () => {
    const { payload, model } = reference();
    const csv = rangeCsv(payload, model, 0, 300);
    const head = csv.split('\n')[0].split(',');
    const column = head.indexOf('isVideo');
    const values = new Set(
      csv
        .trimEnd()
        .split('\n')
        .slice(1)
        .map((line) => line.split(',')[column]),
    );
    for (const value of values) assert.ok(value === '0' || value === '1', value);
  });

  test('the decimal point is a POINT, in every language', () => {
    const { payload, model } = reference();
    const csv = rangeCsv(payload, model, 0, 200);
    assert.ok(csv.split('\n')[1].includes('.'), 'a coordinate has to carry its decimals');
  });

  test('the file is named the way the API names a whole flight, plus the stretch', () => {
    assert.equal(
      rangeFilename('2022-10-03', '1f2e3d4c-0000-4000-8000-000000000001', 372_000, 424_000),
      '2022-10-03-vuelo-1f2e3d4c-06m12s-07m04s.csv',
    );
  });
});
