// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import {
  aboveLimit,
  CONTEXT_SECTIONS,
  compassIndex,
  readContext,
  readPapers,
  sectionState,
} from './context.ts';

/**
 * THE READER OF A CONTRACT WRITTEN BY ANOTHER HAND, tested where it hurts.
 *
 * `lib/replay/context.ts` is the only thing between two endpoints that are being
 * written in the same wave as this screen and a panel that would otherwise paint
 * an empty answer for a failed query — the one thing `geo.py` says about this very
 * data that must never happen. Everything it does is a degradation, and a
 * degradation is exactly the kind of code nobody notices going wrong: a renamed
 * field becomes a blank, a missing `available` becomes a green tick, an unknown
 * document standing becomes «vigente». So the three that matter are pinned here:
 *
 * 1. **The three states are three**, and an absent section is `pending` rather
 *    than `unavailable` — that is the difference between offering a button and
 *    apologising.
 * 2. **`unknown` is the floor**, never `valid`. A standing we cannot read has to
 *    fall on the side that says so.
 * 3. **A hole ends a stretch**, so a dropped link cannot be reported as one
 *    continuous excess over a limit.
 *
 * It imports nothing but the module under test, which is what lets `node --test`
 * run it with no bundler — the same rule `view.test.ts` and `geo.test.ts` follow.
 */

describe('the envelope of a section', () => {
  test('nothing at all is PENDING and not unavailable', () => {
    // The whole reason `sectionState` exists rather than a bare `available` read:
    // «nobody has computed this» is a button and «we could not» is a sentence.
    for (const raw of [null, undefined, 'no', 42, []]) {
      assert.equal(sectionState(raw).state, 'pending');
    }
  });

  test('available false is UNAVAILABLE and keeps the API sentence', () => {
    const envelope = sectionState({
      available: false,
      reason: 'los NOTAM solo pueden consultarse cerca de la fecha del vuelo',
    });
    assert.equal(envelope.state, 'unavailable');
    assert.equal(envelope.reason, 'los NOTAM solo pueden consultarse cerca de la fecha del vuelo');
  });

  test('a section with no available flag is not READY', () => {
    // A shape that moved must not read as an answer. `available` missing is the
    // most likely form of a rename, and it lands on `unavailable`.
    assert.equal(sectionState({ zones: [] }).state, 'unavailable');
  });

  test('a source with no name is dropped, and its date travels either spelling', () => {
    const envelope = sectionState({
      available: true,
      sources: [
        { url: 'https://x', as_of: '2026-03-01' },
        { name: 'ENAIRE', url: 'https://enaire', as_of: '2026-03-02' },
        { name: 'MITECO', asOf: '2026-03-03' },
      ],
    });
    assert.equal(envelope.sources.length, 2);
    assert.deepEqual(envelope.sources[0], {
      name: 'ENAIRE',
      url: 'https://enaire',
      asOf: '2026-03-02',
    });
    assert.equal(envelope.sources[1].asOf, '2026-03-03');
    assert.equal(envelope.sources[1].url, null);
  });
});

describe('the context', () => {
  test('nothing readable is null, which is one sentence and not eight buttons', () => {
    assert.equal(readContext(null), null);
    assert.equal(readContext('{}'), null);
    assert.equal(readContext([]), null);
  });

  test('an empty envelope still yields the nine sections, all pending', () => {
    const context = readContext({});
    assert.ok(context);
    assert.equal(CONTEXT_SECTIONS.length, 9);
    assert.equal(context.window.state, 'pending');
    assert.equal(context.track.state, 'pending');
    assert.equal(context.zones.state, 'pending');
    assert.equal(context.notam.state, 'pending');
    assert.equal(context.protectedAreas.state, 'pending');
    assert.equal(context.height.state, 'pending');
    assert.equal(context.terrain.state, 'pending');
    assert.equal(context.weather.state, 'pending');
    assert.equal(context.kp.state, 'pending');
    // The obstacle survey lives INSIDE the terrain and carries its own state, so a
    // terrain nobody worked out must not read as «no obstacles».
    assert.equal(context.terrain.data.obstacles.state, 'pending');
    assert.deepEqual(context.zones.data, []);
    assert.equal(context.height.data.limitM, null);
  });

  test('a ring of fewer than three points is dropped rather than drawn as nothing', () => {
    const context = readContext({
      sections: {
        zones: {
          available: true,
          zones: [
            {
              name: 'LEVX',
              lower_limit: '0 m AGL',
              upper_limit: '120 m AGL',
              rings: [
                [
                  [-3.7, 40.4],
                  [-3.6, 40.4],
                ],
                [
                  [-3.7, 40.4],
                  [-3.6, 40.4],
                  [-3.6, 40.5],
                ],
              ],
            },
          ],
        },
      },
    });
    assert.ok(context);
    assert.equal(context.zones.state, 'ready');
    assert.equal(context.zones.data.length, 1);
    assert.equal(context.zones.data[0].rings.length, 1);
    assert.equal(context.zones.data[0].upperLimit, '120 m AGL');
  });

  test('an empty READY list is an answer and not a failure', () => {
    const context = readContext({ sections: { protected_areas: { available: true, areas: [] } } });
    assert.ok(context);
    assert.equal(context.protectedAreas.state, 'ready');
    assert.deepEqual(context.protectedAreas.data, []);
  });

  test('the height section carries three different numbers and no verdict', () => {
    const context = readContext({
      sections: {
        height: {
          available: true,
          limit_m: 120,
          limit_basis: 'UAS_ZONE',
          limit_zone: 'LEVX',
          height_max_m: 137.4,
          max_allowed_height_m: 500,
        },
      },
    });
    assert.ok(context);
    assert.deepEqual(context.height.data, {
      limitM: 120,
      limitBasis: 'zone',
      limitZone: 'LEVX',
      flownMaxM: 137.4,
      loggedAllowedM: 500,
    });
  });

  test('a limit basis this screen has no sentence for names none', () => {
    const context = readContext({
      sections: { height: { available: true, limit_m: 120, limit_basis: 'SOMETHING_NEW' } },
    });
    assert.ok(context);
    assert.equal(context.height.data.limitBasis, null);
    assert.equal(context.height.data.limitM, 120);
  });

  test('a figure that is not a finite number is nothing and never a zero', () => {
    const context = readContext({
      sections: {
        terrain: { available: true, elevation_m: null },
        kp: { available: true, kp: 'four' },
        weather: { available: true, wind_ms: Number.NaN, gusts_ms: 8.2, cloud_cover_pct: 0 },
      },
    });
    assert.ok(context);
    assert.equal(context.terrain.data.elevationM, null);
    assert.equal(context.kp.data.value, null);
    assert.equal(context.weather.data.windMs, null);
    assert.equal(context.weather.data.gustsMs, 8.2);
    // A real zero is a real reading and must survive: only `null`, `NaN` and a
    // non-number mean «we do not know».
    assert.equal(context.weather.data.cloudCoverPct, 0);
  });
});

describe('the papers', () => {
  test('nothing readable is null, which is one sentence and not five empty blocks', () => {
    assert.equal(readPapers(null), null);
    assert.equal(readPapers('{}'), null);
  });

  test('a standing we cannot read is UNKNOWN and never expired', () => {
    // The one thing this block must not do: turn a missing date into an
    // accusation. `null` is what the API sends for an expiry nobody has
    // confirmed, and it lands on «no consta».
    const papers = readPapers({
      pilot: {
        available: true,
        papers: [
          { kind: 'PILOT_A1A3', title: 'A1/A3', valid_on_flight_date: true },
          { kind: 'PILOT_A2', title: 'A2', valid_on_flight_date: false },
          { kind: 'MEDICAL', title: 'Médico', valid_on_flight_date: null },
          { kind: 'RADIO', title: 'Radio' },
        ],
      },
    });
    assert.ok(papers);
    assert.deepEqual(
      papers.pilot.papers.map((paper) => paper.standing),
      ['valid', 'expired', 'unknown', 'unknown'],
    );
  });

  test('an absent `confirmed` does not mark a document as unconfirmed', () => {
    // Our own doubt printed as the API's is worse than no warning: only an
    // explicit `false` — the OCR case the API words itself — marks the row.
    const papers = readPapers({
      operator: {
        available: true,
        papers: [
          { kind: 'A', title: 'A' },
          { kind: 'B', title: 'B', confirmed: false },
        ],
      },
    });
    assert.ok(papers);
    assert.deepEqual(
      papers.operator.papers.map((paper) => paper.confirmed),
      [true, false],
    );
  });

  test('a document with neither kind nor title is dropped: nothing to print it by', () => {
    const papers = readPapers({
      operator: { available: true, papers: [{ expires_on: '2030-01-01' }] },
    });
    assert.ok(papers);
    assert.deepEqual(papers.operator.papers, []);
  });

  test('a document with only a kind still prints, by its kind', () => {
    const papers = readPapers({ operator: { available: true, papers: [{ kind: 'INSURANCE' }] } });
    assert.ok(papers);
    assert.equal(papers.operator.papers[0].title, 'INSURANCE');
  });

  test('the API sentence of an AVAILABLE block is kept, because that is the contract', () => {
    // `aircraft.matched`, `permits.computed`, `zones` — an available block carries
    // a sentence saying WHICH question it answered, and dropping it would drop
    // exactly that.
    const papers = readPapers({
      aircraft: { available: true, reason: 'La aeronave del vuelo es DJI Mini 3 Pro.' },
    });
    assert.ok(papers);
    assert.equal(papers.aircraft.state, 'ready');
    assert.equal(papers.aircraft.reason, 'La aeronave del vuelo es DJI Mini 3 Pro.');
  });

  test('the serial discrepancy has three states and null is not false', () => {
    const missing = readPapers({ aircraft: { available: true } });
    assert.ok(missing);
    assert.equal(missing.aircraft.serialMatches, null);
    const differs = readPapers({
      aircraft: { available: true, serial_matches: false, discrepancy: 'no coincide' },
    });
    assert.ok(differs);
    assert.equal(differs.aircraft.serialMatches, false);
    assert.equal(differs.aircraft.discrepancy, 'no coincide');
  });

  test('a pilot name that matched several files keeps them all and chooses none', () => {
    const papers = readPapers({
      pilot: {
        available: false,
        reason: 'coincide con 2 fichas',
        name_on_the_flight: 'L. Ortega',
        candidates: [
          { id: 'a', name: 'Lucía Ortega' },
          { id: 'b', name: 'María Ortega' },
          { name: 'sin id' },
        ],
      },
    });
    assert.ok(papers);
    assert.equal(papers.pilot.crewMemberId, null);
    // The one with no id is dropped: a candidate that cannot be opened is a row
    // that says «there is another one» and gives nowhere to look.
    assert.equal(papers.pilot.candidates.length, 2);
    assert.equal(papers.pilot.nameOnTheFlight, 'L. Ortega');
  });

  test('the storyboard is null when the shoot carries none, not an empty block', () => {
    const none = readPapers({ shoot: { available: false, reason: 'sin rodaje' } });
    assert.ok(none);
    assert.equal(none.shoot.storyboard, null);
    const some = readPapers({
      shoot: {
        available: true,
        shoot_id: 's1',
        storyboard: { available: true, project_id: 'p1', frames: 12, frames_for_this_shoot: 4 },
      },
    });
    assert.ok(some);
    assert.equal(some.shoot.storyboard?.state, 'ready');
    assert.equal(some.shoot.storyboard?.framesForThisShoot, 4);
  });

  test('a requirement with no code and no title is dropped, and its papers travel', () => {
    const papers = readPapers({
      permits: {
        available: true,
        requirements: [
          { authority: 'AESA' },
          {
            code: 'OPERATOR_REGISTRATION',
            title: 'Registro de operador',
            proofs: ['Número de operador'],
            gaps: [],
            papers: [
              { kind: 'OPERATOR_REGISTRATION', title: 'Registro', valid_on_flight_date: true },
            ],
          },
        ],
      },
    });
    assert.ok(papers);
    assert.equal(papers.permits.requirements.length, 1);
    assert.equal(papers.permits.requirements[0].papers[0].standing, 'valid');
    assert.deepEqual(papers.permits.requirements[0].proofs, ['Número de operador']);
  });
});

describe('the stretch above the limit', () => {
  test('no limit is no answer at all', () => {
    assert.equal(aboveLimit([0, 1000], [10, 20], null), null);
    assert.equal(aboveLimit([0, 1000], [10, 20], Number.NaN), null);
  });

  test('a sample AT the limit is not above it', () => {
    const found = aboveLimit([0, 1000, 2000], [119, 120, 121], 120);
    assert.ok(found);
    assert.equal(found.spans.length, 1);
    assert.deepEqual(found.spans[0], { fromMs: 2000, toMs: 2000, peakM: 121 });
    assert.equal(found.peakM, 121);
  });

  test('a HOLE ends the stretch instead of joining across it', () => {
    // The failure this pins: reading a dropped link as «still above» would report
    // one continuous excess where the record does not know. Two stretches is the
    // truth, and it is also what the chart draws.
    const height = new Float32Array([130, 140, Number.NaN, 150, 100]);
    const found = aboveLimit([0, 1000, 2000, 3000, 4000], height, 120);
    assert.ok(found);
    assert.equal(found.spans.length, 2);
    assert.deepEqual(found.spans[0], { fromMs: 0, toMs: 1000, peakM: 140 });
    assert.deepEqual(found.spans[1], { fromMs: 3000, toMs: 3000, peakM: 150 });
  });

  test('a flight that ends above the limit still closes its stretch', () => {
    const found = aboveLimit([0, 1000, 2000], [100, 130, 135], 120);
    assert.ok(found);
    assert.equal(found.spans.length, 1);
    assert.equal(found.spans[0].toMs, 2000);
    assert.equal(found.seconds, 1);
  });

  test('a flight that never went over reports no stretch and still its peak', () => {
    const found = aboveLimit([0, 1000], [40, 80], 120);
    assert.ok(found);
    assert.deepEqual(found.spans, []);
    assert.equal(found.peakM, 80);
    assert.equal(found.seconds, 0);
  });

  test('a column of nothing but holes has no peak to report', () => {
    const found = aboveLimit([0, 1000], new Float32Array([Number.NaN, Number.NaN]), 120);
    assert.ok(found);
    assert.deepEqual(found.spans, []);
    assert.ok(Number.isNaN(found.peakM));
  });
});

describe('the wind of that hour', () => {
  test('the four figures #262 added are read, and the height comes from the PAYLOAD', () => {
    // Not spelled into a label here: ERA5 publishes 10 m and 100 m and has no 80 m
    // level (measured), so the height is a fact the API sends and a copy that
    // hard-coded it would be a number living in two places.
    const context = readContext({
      sections: {
        weather: {
          available: true,
          wind_ms: 8.59,
          wind_direction_deg: 286,
          pressure_hpa: 1008.6,
          wind_ms_aloft: 13.19,
          wind_direction_deg_aloft: 289,
          aloft_m: 100,
          at: '2026-05-13T22:00',
        },
      },
    });
    assert.ok(context);
    assert.equal(context.weather.data.windDirectionDeg, 286);
    assert.equal(context.weather.data.pressureHpa, 1008.6);
    assert.equal(context.weather.data.windMsAloft, 13.19);
    assert.equal(context.weather.data.windDirectionDegAloft, 289);
    assert.equal(context.weather.data.aloftM, 100);
    assert.equal(context.weather.data.at, '2026-05-13T22:00');
  });

  test('a section written before #262 degrades to holes and never to zeroes', () => {
    // The row is STORED, so a flight crossed last month has none of these fields.
    // A zero would be a wind that blew from due north and a sea-level pressure of
    // nothing — two measurements this screen would have invented.
    const context = readContext({ sections: { weather: { available: true, wind_ms: 3.4 } } });
    assert.ok(context);
    assert.equal(context.weather.state, 'ready');
    assert.equal(context.weather.data.windMs, 3.4);
    assert.equal(context.weather.data.windDirectionDeg, null);
    assert.equal(context.weather.data.windMsAloft, null);
    assert.equal(context.weather.data.aloftM, null);
  });
});

describe('the compass', () => {
  test('each point owns the arc CENTRED on it, so 350 degrees is north', () => {
    // Without the half-sector offset, N would run from 0 to 22,5 and a wind at
    // 350 — plainly north — would come out NNO. That off-by-half is the whole
    // reason this is a function and not an inline division.
    assert.equal(compassIndex(0), 0);
    assert.equal(compassIndex(350), 0);
    assert.equal(compassIndex(11), 0);
    assert.equal(compassIndex(12), 1);
    assert.equal(compassIndex(90), 4);
    assert.equal(compassIndex(180), 8);
    assert.equal(compassIndex(270), 12);
    assert.equal(compassIndex(286), 13);
    assert.equal(compassIndex(359.9), 0);
  });

  test('the index NEVER leaves the sixteen, whatever the bearing', () => {
    // The rose is read straight out of a catalogue by this index, so a
    // seventeenth would be `undefined` painted where a direction should be.
    for (let deg = -720; deg <= 720; deg += 0.5) {
      const point = compassIndex(deg);
      assert.ok(point !== null && point >= 0 && point < 16, `${deg} gave ${point}`);
    }
  });

  test('what is not a number is a HOLE, so no compass is drawn at all', () => {
    // A needle stuck at north for a bearing nobody measured is a reading this
    // panel invented, which is the one thing the whole feature exists to prevent.
    assert.equal(compassIndex(null), null);
    assert.equal(compassIndex(Number.NaN), null);
    assert.equal(compassIndex(Number.POSITIVE_INFINITY), null);
  });
});
