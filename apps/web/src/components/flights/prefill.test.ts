// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * ONE entrance for any record, and a form that stops asking what it was told.
 *
 * Issue **#254**, wave 60. Run with the runner this repository already has:
 *
 *     cd apps/web && pnpm test
 *
 * It is plain `node --test`, so **the `@/` alias does not resolve** and a
 * relative import needs its extension. That is why this file can only reach
 * `prefill.ts` — which imports NOTHING — and the two catalogue files, whose only
 * import is a type and is therefore erased. Same reach and same reason as
 * `tags.test.ts`.
 *
 * ## What is worth pinning here
 *
 * 1. **A file is what its BYTES say, not what its name says.** That is the whole
 *    of the owner's second finding read from the other side: the picker no longer
 *    carries an `accept`, so anything can be dropped on it, and the extension was
 *    never evidence in the first place — `.txt` is what DJI Fly writes and also
 *    what somebody renames a CSV to. The conditions are transcribed from the
 *    API's own header check, so this file is also the cross that keeps the two
 *    from drifting silently: they disagreeing means the screen asks for a consent
 *    the API will not want, or fails to ask for one it does.
 * 2. **The prefill covers the six fields the record can answer, and NOT the four
 *    it cannot.** A test that only checked the six would pass over a version that
 *    also filled in the shoot, which is exactly the field nobody can read off a
 *    black box.
 * 3. **The clock conversion.** The API does it, and this is the FALLBACK for a
 *    proposal parked before wave 60 — the one that carries `started_at` and no
 *    `flown_on`. It is pinned on the real DST boundary, because summer and winter
 *    differ by an hour in Spain and a fallback that only worked in one of them
 *    would look right half the year.
 * 4. **The consent copy says what ADR-026 obliges, in both languages.** The
 *    sentence is what somebody is given to judge, so a rewrite that softens «what
 *    travels to DJI is the encrypted key material» is a rewrite that changes what
 *    they agreed to. Checked over the served copy and not over a transcription.
 */

import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { EN } from '../../lib/i18n/en.ts';
import { ES } from '../../lib/i18n/es.ts';
import {
  type Draft,
  draftFromProposal,
  kindOfFile,
  kindOfName,
  looksLikeADjiRecord,
  partsInZone,
  readFromTheRecord,
} from './prefill.ts';

/**
 * The first twelve bytes of a DJI record, as the owner's thirty-five real ones
 * carry them: `detail_offset` = 809 as a little-endian u64, then two bytes, then
 * the version at offset 10. Built rather than pasted so each condition can be
 * broken one at a time — a fixture would only prove that this one file passes.
 */
function djiHead(options: { detailOffset?: bigint; version?: number } = {}): Uint8Array {
  const head = new Uint8Array(12);
  const view = new DataView(head.buffer);
  view.setBigUint64(0, options.detailOffset ?? 809n, true);
  head[10] = options.version ?? 14;
  return head;
}

/** The first twelve bytes of a CSV. What separates it is the absence of a NUL,
 *  which is the same fact `flightlog._text` uses one floor down. */
const csvHead = new TextEncoder().encode('latitude,lon');

const seed = { equipmentId: 'drone-1', pilot: 'Ana', duration: '18' };

describe('what a chosen file IS', () => {
  test('a DJI header is recognised', () => {
    assert.equal(looksLikeADjiRecord(djiHead(), 40_000), true);
  });

  test('a CSV header is not, and the NUL is what separates them', () => {
    assert.equal(looksLikeADjiRecord(csvHead, 40_000), false);
  });

  test('a truncated upload is NOT a record: detail_offset points past the file', () => {
    // The header survives a truncation, so this is the one condition a header
    // check alone cannot answer — it needs the file's own size.
    assert.equal(looksLikeADjiRecord(djiHead({ detailOffset: 809n }), 100), false);
  });

  test('a version outside 6..32 is not the format', () => {
    assert.equal(looksLikeADjiRecord(djiHead({ version: 33 }), 40_000), false);
    assert.equal(looksLikeADjiRecord(djiHead({ version: 5 }), 40_000), false);
    assert.equal(looksLikeADjiRecord(djiHead({ version: 6 }), 40_000), true);
    assert.equal(looksLikeADjiRecord(djiHead({ version: 32 }), 40_000), true);
  });

  test('a detail_offset of zero is not a record', () => {
    assert.equal(looksLikeADjiRecord(djiHead({ detailOffset: 0n }), 40_000), false);
  });

  test('fewer than twelve bytes is not a record', () => {
    assert.equal(looksLikeADjiRecord(new Uint8Array([0, 0, 0]), 40_000), false);
  });
});

describe('the BYTES win over the name, which is the owner’s second finding', () => {
  test('a record renamed .log still reaches the DJI flow', () => {
    assert.equal(kindOfFile(djiHead(), 40_000, 'DJIFlightRecord.log'), 'dji');
  });

  test('a CSV renamed .txt reaches the CSV flow and NOT the DJI one', () => {
    // The case that used to cost a consent nobody needed and a keychain request
    // to DJI for a file DJI never encrypted.
    assert.equal(kindOfFile(csvHead, 40_000, 'vuelo.txt'), 'csv');
  });

  test('with no head readable the name is the fallback and nothing else', () => {
    assert.equal(kindOfFile(null, 40_000, 'vuelo.txt'), 'dji');
    assert.equal(kindOfFile(null, 40_000, 'vuelo.csv'), 'csv');
    assert.equal(kindOfFile(null, 40_000, 'vuelo.pdf'), 'unsupported');
  });

  test('the name check is case insensitive, because a card writes .TXT', () => {
    assert.equal(kindOfName('DJIFlightRecord_2026-05-31.TXT'), 'dji');
    assert.equal(kindOfName('VUELO.CSV'), 'csv');
  });
});

describe('the clock, in the zone of the take-off point', () => {
  test('summer: UTC 15:48 is 17:48 in Madrid', () => {
    assert.deepEqual(partsInZone('2026-05-31T15:48:13+00:00', 'Europe/Madrid'), {
      date: '2026-05-31',
      time: '17:48',
    });
  });

  test('winter: the SAME clock is 16:48, so the offset is not a constant', () => {
    assert.deepEqual(partsInZone('2026-01-15T15:48:13+00:00', 'Europe/Madrid'), {
      date: '2026-01-15',
      time: '16:48',
    });
  });

  test('the Canaries are their own zone and stay on UTC in winter', () => {
    assert.deepEqual(partsInZone('2026-01-15T15:48:13+00:00', 'Atlantic/Canary'), {
      date: '2026-01-15',
      time: '15:48',
    });
  });

  test('the conversion can move the DATE, which is why it is not just the hour', () => {
    // 23:30 UTC on the 31st is 01:30 on the 1st in Madrid. A prefill that
    // converted the time and kept the UTC date would put the flight on the wrong
    // day, in the column a logbook is read by.
    assert.deepEqual(partsInZone('2026-05-31T23:30:00+00:00', 'Europe/Madrid'), {
      date: '2026-06-01',
      time: '01:30',
    });
  });

  test('no zone means UTC, which is what the screen said before any of this', () => {
    assert.deepEqual(partsInZone('2026-05-31T15:48:13+00:00', null), {
      date: '2026-05-31',
      time: '15:48',
    });
  });

  test('an unknown zone falls back to UTC instead of throwing', () => {
    assert.deepEqual(partsInZone('2026-05-31T15:48:13+00:00', 'Mars/Olympus'), {
      date: '2026-05-31',
      time: '15:48',
    });
  });

  test('a stamp that does not parse is nothing, never «Invalid Date»', () => {
    assert.equal(partsInZone('not a date', 'Europe/Madrid'), null);
  });
});

describe('the draft the record leaves', () => {
  const proposal = {
    flown_on: '2026-05-31',
    start_time: '17:48:13',
    end_time: '18:06:00',
    times_zone: 'Europe/Madrid',
    times_are_utc: true,
    place: 'Santander (Cantabria)',
    place_source: 'cartociudad' as const,
  };

  test('the six the record can answer arrive filled in', () => {
    const draft = draftFromProposal(proposal, seed);
    assert.equal(draft.flownOn, '2026-05-31');
    assert.equal(draft.startTime, '17:48');
    assert.equal(draft.endTime, '18:06');
    assert.equal(draft.duration, '18');
    assert.equal(draft.place, 'Santander (Cantabria)');
    assert.equal(draft.equipmentId, 'drone-1');
  });

  test('the seconds are cut, or the time field renders EMPTY with no error', () => {
    // `input type="time"` rejects a value carrying seconds unless `step` allows
    // them, and it does it silently. The trap the logbook already wrote down.
    assert.equal(draftFromProposal(proposal, seed).startTime, '17:48');
  });

  test('what the record cannot know is left alone', () => {
    const draft = draftFromProposal(proposal, seed);
    assert.equal(draft.shootId, '');
    assert.equal(draft.activity, '');
    assert.equal(draft.notes, '');
    // The pilot is the studio's default and NOT a reading, which is why it
    // arrives through the seed and is not marked as read from the record.
    assert.equal(draft.pilot, 'Ana');
  });

  test('the FALLBACK: a proposal parked before wave 60 has only the stamps', () => {
    // The worker stores `asdict(summary)`, so a job read before the API learned
    // to finish the proposal carries `started_at`/`ended_at` and no `flown_on`.
    // An empty date there would be showing a gap the record does not have.
    const draft = draftFromProposal(
      {
        started_at: '2026-05-31T15:48:13+00:00',
        ended_at: '2026-05-31T16:06:00+00:00',
        times_zone: 'Europe/Madrid',
        times_are_utc: true,
      },
      seed,
    );
    assert.equal(draft.flownOn, '2026-05-31');
    assert.equal(draft.startTime, '17:48');
    assert.equal(draft.endTime, '18:06');
  });

  test('the fallback without a zone stays in UTC and says nothing else', () => {
    const draft = draftFromProposal(
      { started_at: '2026-05-31T15:48:13+00:00', times_are_utc: true },
      seed,
    );
    assert.equal(draft.startTime, '15:48');
  });

  test('a record that says nothing leaves every field empty', () => {
    const draft = draftFromProposal({}, { ...seed, duration: '' });
    assert.equal(draft.flownOn, '');
    assert.equal(draft.startTime, '');
    assert.equal(draft.place, '');
  });
});

describe('which fields say «leído del registro»', () => {
  const filled: Draft = {
    equipmentId: 'drone-1',
    flownOn: '2026-05-31',
    shootId: '',
    place: 'Santander (Cantabria)',
    startTime: '17:48',
    endTime: '18:06',
    duration: '18',
    activity: '',
    pilot: 'Ana',
    notes: '',
  };

  test('the six that were filled in, and only those', () => {
    const read = readFromTheRecord(filled, true);
    assert.deepEqual([...read].sort(), [
      'aircraft',
      'date',
      'duration',
      'endTime',
      'place',
      'startTime',
    ]);
  });

  test('an EMPTY field never claims to have been read', () => {
    // The whole reason this is derived from the draft instead of declared beside
    // it: a second list ends up marking a box that came out blank.
    const read = readFromTheRecord({ ...filled, place: '', endTime: '' }, true);
    assert.equal(read.has('place'), false);
    assert.equal(read.has('endTime'), false);
    assert.equal(read.has('date'), true);
  });

  test('the aircraft is read only when the SERIAL matched the inventory', () => {
    // Without a match the selector simply opens on the first drone, which is a
    // default and not a reading.
    assert.equal(readFromTheRecord(filled, false).has('aircraft'), false);
  });

  test('the four the record cannot know are never in the set', () => {
    // Compared as plain strings on purpose: `ReadableField` cannot even NAME
    // these four, so the check is that the union has not quietly grown to
    // include a field the record can never answer.
    const read = [...readFromTheRecord(filled, true)] as string[];
    for (const field of ['shootId', 'activity', 'pilot', 'notes']) {
      assert.equal(read.includes(field), false, field);
    }
  });
});

describe('the consent block is GONE, and the picker promises nothing in its place', () => {
  // ADR-026's amendment 3, 2026-09-09. The owner decided that uploading a DJI
  // record asks for nothing — «importas y lees, punto» — with the alternative of
  // one acceptance per studio put to him and turned down. These tests REPLACE the
  // seven that pinned the notice, the checkbox and the missing-permission step:
  // there is no block to word, so what is pinned instead is that nothing came
  // back and that the copy the picker DOES show makes no promise about consents.
  for (const [name, copy] of [
    ['es', ES.flightImport],
    ['en', EN.flightImport],
  ] as const) {
    test(`${name}: no key of the block survives in the catalogue`, () => {
      // A key left behind is copy for a screen that no longer exists — dead copy
      // is what a translator spends a morning on, and worse, what somebody wires
      // back up believing it is live.
      // Read as KEYS and not with `in`: the interface no longer declares them,
      // so a type-level check would be the compiler agreeing with itself.
      const keys = Object.keys(copy);
      for (const key of ['consent', 'consentStep']) {
        assert.equal(keys.includes(key), false, `${name}: \`${key}\` is still in the catalogue`);
      }
      assert.equal(
        Object.keys(copy.errors).includes('consentRequired'),
        false,
        `${name}: errors.consentRequired is still in the catalogue`,
      );
    });

    test(`${name}: what the picker shows promises nothing about a permission`, () => {
      // The upload copy is what a pilot reads before dropping a file. It names
      // the formats and nothing else — a leftover «acepta», «permiso» or
      // «consent» there would point at a step that does not exist any more.
      const shown = [
        copy.lead,
        copy.accepts,
        copy.picker.title,
        copy.readFile,
        copy.unsupportedFile,
      ]
        .join(' ')
        .toLowerCase();
      // `acepta` on its own is NOT one of these, and that is measured rather than
      // an oversight: `accepts` opens with «Aceptamos el registro .txt de DJI
      // Fly», which is the picker naming the formats it takes. Banning the bare
      // stem would accuse the one sentence this block also asserts has to stay.
      for (const word of ['permiso', 'consentimiento', 'consent', 'casilla', 'tick the box']) {
        assert.equal(shown.includes(word), false, `${name}: the picker still says «${word}»`);
      }
      // And it still says what it takes, which is the half that must not be lost.
      assert.ok(shown.includes('dji'), `${name}: the picker no longer names the DJI record`);
      assert.ok(shown.includes('csv'), `${name}: the picker no longer names the CSV`);
    });
  }
});
