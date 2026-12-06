// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The frontier between a READING and somebody's word, and the order of the book.
 *
 * Issue **#245**, wave 58. Run with the runner this repository already has:
 *
 *     cd apps/web && pnpm test
 *
 * It is plain `node --test`, so **the `@/` alias does not resolve** and a
 * relative import needs its extension. That is why this file can only reach
 * `tags.ts` and `sorting.ts` — which import NOTHING — and the two catalogue
 * files, whose only import is a type and is therefore erased. Same reach and same
 * reason as `lib/replay/dji.test.ts`.
 *
 * ## What is worth pinning here
 *
 * 1. **Every reading has a word in every language.** A key the catalogue has no
 *    sentence for is painted raw — which is the honest fallback and also the
 *    silent one: an operator reads `rth_battery` in the middle of a Spanish row
 *    and nobody reports it. This is the cross that makes that impossible.
 * 2. **The two kinds cannot be confused.** An unknown `kind` is AUTOMATIC, which
 *    is the safe direction: painted as manual it would offer a `×` on a
 *    measurement, and the row would show a deletion that never happened.
 * 3. **Nothing measured sorts LAST.** Most of a logbook has no distance at all,
 *    and a comparator that treated the absence as a small number would put those
 *    rows at the top of «por distancia» — a screen answering the opposite of what
 *    it was asked, with no error anywhere.
 */

import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { EN } from '../../lib/i18n/en.ts';
import { ES } from '../../lib/i18n/es.ts';
import { DEFAULT_SORT, isSortKey, SORT_KEYS, sortFlights } from './sorting.ts';
import {
  AUTOMATIC_TAGS,
  label,
  MANUAL_TAG_LIMIT,
  MANUAL_TAG_MAX_LENGTH,
  manualTagsText,
  parseManualTags,
  REGION_PREFIX,
  splitTags,
  tagIndex,
} from './tags.ts';

describe('every reading has a word, in every language', () => {
  for (const [name, catalogue] of [
    ['es', ES],
    ['en', EN],
  ] as const) {
    test(`${name} says something for every automatic label`, () => {
      const words = catalogue.flightTags.auto as Record<string, string>;
      for (const key of AUTOMATIC_TAGS) {
        assert.ok(
          typeof words[key] === 'string' && words[key].trim().length > 0,
          `${name} has no word for the reading \`${key}\`, so the row would print the key`,
        );
      }
    });

    test(`${name} carries no word for a reading that does not exist`, () => {
      // The other direction, and it is the one that rots: a key renamed on the
      // API's side leaves its old sentence behind, and the new key then prints raw
      // while the catalogue still looks complete.
      const words = Object.keys(catalogue.flightTags.auto);
      const known = new Set<string>(AUTOMATIC_TAGS);
      for (const key of words) {
        assert.ok(known.has(key), `${name} has a word for \`${key}\`, which no reading uses`);
      }
    });

    test(`${name} has a word for the place`, () => {
      assert.ok(catalogue.flightTags.region.trim().length > 0);
    });
  }
});

describe('a reading and somebody’s word', () => {
  test('they are told apart by kind and never by their text', () => {
    const split = splitTags([
      { tag: 'night', kind: 'auto' },
      { tag: 'night', kind: 'manual' },
    ]);
    assert.deepEqual(split.automatic, ['night']);
    assert.deepEqual(split.manual, ['night']);
  });

  test('an unknown kind is automatic, which is the safe direction', () => {
    // Painted as manual it would carry a `×` over a measurement the API refuses
    // to delete: the screen would show a deletion that never happened.
    const split = splitTags([{ tag: 'whatever', kind: 'reading' } as never]);
    assert.deepEqual(split.automatic, ['whatever']);
    assert.deepEqual(split.manual, []);
  });

  test('nothing is a normal answer', () => {
    for (const value of [undefined, null, []] as const) {
      const split = splitTags(value);
      assert.deepEqual(split.automatic, []);
      assert.deepEqual(split.manual, []);
    }
  });

  test('one label twice is one chip', () => {
    // Two spellings of one label is a chip somebody cannot delete: the `×`
    // removes one and the other stays.
    const split = splitTags([
      { tag: 'Playa', kind: 'manual' },
      { tag: ' playa ', kind: 'manual' },
    ]);
    assert.deepEqual(split.manual, ['Playa']);
  });
});

describe('the word a chip carries', () => {
  test('a reading is looked up', () => {
    assert.equal(label(ES.flightTags.auto, ES.flightTags.region, 'night'), 'noche');
    assert.equal(label(EN.flightTags.auto, EN.flightTags.region, 'night'), 'night');
  });

  test('a place is the word and the code, raw', () => {
    assert.equal(
      label(ES.flightTags.auto, ES.flightTags.region, `${REGION_PREFIX}ES-CB`),
      'zona ES-CB',
    );
  });

  test('a place with no code is just the word', () => {
    assert.equal(label(ES.flightTags.auto, ES.flightTags.region, REGION_PREFIX), 'zona');
  });

  test('a key nobody recognises is PRINTED and not swallowed', () => {
    // The API can grow a reading before this screen learns its word. A label
    // nobody can see is the screen quietly disagreeing with the server.
    assert.equal(label(ES.flightTags.auto, ES.flightTags.region, 'wind_gusts'), 'wind_gusts');
  });
});

describe('what somebody types into the editor', () => {
  test('commas separate and the blanks go', () => {
    assert.deepEqual(parseManualTags(' playa , , faro '), ['playa', 'faro']);
  });

  test('a round trip through the field changes nothing', () => {
    const typed = parseManualTags('playa, faro') ?? [];
    assert.deepEqual(parseManualTags(manualTagsText(typed)), typed);
  });

  test('over a limit it REFUSES instead of shortening', () => {
    // Silently cutting somebody's text is the failure of #178 one field along.
    assert.equal(parseManualTags('x'.repeat(MANUAL_TAG_MAX_LENGTH + 1)), null);
    const many = Array.from({ length: MANUAL_TAG_LIMIT + 1 }, (_, i) => `t${i}`);
    assert.equal(parseManualTags(many.join(',')), null);
  });

  test('exactly at the limit goes through', () => {
    assert.deepEqual(parseManualTags('x'.repeat(MANUAL_TAG_MAX_LENGTH))?.length, 1);
  });
});

describe('the labels the book carries', () => {
  test('readings first, each group alphabetical, no duplicates', () => {
    const index = tagIndex(
      [
        {
          tags: [
            { tag: 'night', kind: 'auto' },
            { tag: 'faro', kind: 'manual' },
          ],
        },
        {
          tags: [
            { tag: 'high_speed', kind: 'auto' },
            { tag: 'faro', kind: 'manual' },
          ],
        },
        { tags: [{ tag: 'ñora', kind: 'manual' }] },
      ],
      'es',
    );
    assert.deepEqual(index.automatic, ['high_speed', 'night']);
    // `Array.sort` on strings puts `Ñ` after `Z`; the reader's locale does not.
    assert.deepEqual(index.manual, ['faro', 'ñora']);
  });
});

describe('the order of the logbook', () => {
  const rows = [
    { flown_on: '2026-01-01', duration_min: 10, max_distance_m: 500 },
    { flown_on: '2026-03-01', duration_min: 30, max_distance_m: null },
    { flown_on: '2026-02-01', duration_min: 20, max_distance_m: 900 },
  ];

  test('the default is what was flown last', () => {
    assert.ok(isSortKey(DEFAULT_SORT));
    assert.deepEqual(
      sortFlights(rows, DEFAULT_SORT).map((r) => r.flown_on),
      ['2026-03-01', '2026-02-01', '2026-01-01'],
    );
  });

  test('a value the address did not offer is not one', () => {
    for (const value of ['ascending', '', null, undefined]) assert.equal(isSortKey(value), false);
    for (const key of SORT_KEYS) assert.ok(isSortKey(key));
  });

  test('by duration, longest first', () => {
    assert.deepEqual(
      sortFlights(rows, 'duration').map((r) => r.duration_min),
      [30, 20, 10],
    );
  });

  test('by distance, and nothing measured goes LAST', () => {
    assert.deepEqual(
      sortFlights(rows, 'distance').map((r) => r.max_distance_m),
      [900, 500, null],
    );
  });

  test('the list it was given is not reordered', () => {
    const original = [...rows];
    sortFlights(rows, 'distance');
    assert.deepEqual(rows, original);
  });

  test('a tie falls back to the date, so the list does not shuffle', () => {
    const tied = [
      { flown_on: '2026-01-01', duration_min: 10, max_distance_m: null },
      { flown_on: '2026-05-01', duration_min: 10, max_distance_m: null },
    ];
    assert.deepEqual(
      sortFlights(tied, 'duration').map((r) => r.flown_on),
      ['2026-05-01', '2026-01-01'],
    );
  });
});
