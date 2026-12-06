// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { EN } from '../i18n/en.ts';
import { ES } from '../i18n/es.ts';
import { FLIGHT_ACTIONS, FLIGHT_MODES, GO_HOME_STATUS, label } from './dji.ts';

/**
 * The catalogue says a word for EVERY code the log can carry, in every language.
 *
 * Run with the runner this repository already has:
 *
 *     cd apps/web && pnpm test
 *
 * `pnpm test` is plain `node --test`, so the `@/` alias does not resolve and a
 * relative import needs its extension. That is why this file can only reach
 * `dji.ts` —which imports NOTHING— and the two catalogue files, whose only
 * import is a type and is therefore erased. `model.ts` and `player.ts` are out
 * of reach here on purpose: they import each other without extensions, which is
 * what the browser's bundler wants and what this runner cannot follow.
 *
 * ## What this guards, and why a type could not
 *
 * The codes are a fact about a file format and live once, in `dji.ts`; the words
 * are copy and live in `i18n/{es,en}.ts`. Typing the catalogue as
 * `Record<FlightModeCode, string>` would check the KEYS and nothing else — it
 * would say nothing about the entry somebody left in English while translating
 * the block, which is the failure that actually happens and the one nobody
 * reports, because the screen still renders.
 *
 * The other direction matters as much: a code the table invents is a word that
 * will never be printed, and a dictionary with rubbish in it is a dictionary
 * nobody trusts.
 */

const TABLES = [
  { name: 'modes', codes: FLIGHT_MODES, es: ES.replay.modes, en: EN.replay.modes },
  { name: 'actions', codes: FLIGHT_ACTIONS, es: ES.replay.actions, en: EN.replay.actions },
  { name: 'goHome', codes: GO_HOME_STATUS, es: ES.replay.goHome, en: EN.replay.goHome },
] as const;

describe("DJI's vocabulary is complete in both languages", () => {
  for (const table of TABLES) {
    test(`${table.name}: every code has a Spanish and an English word`, () => {
      for (const code of table.codes) {
        assert.equal(typeof table.es[code], 'string', `${table.name}.${code} is missing in es`);
        assert.notEqual(table.es[code].trim(), '', `${table.name}.${code} is empty in es`);
        assert.equal(typeof table.en[code], 'string', `${table.name}.${code} is missing in en`);
        assert.notEqual(table.en[code].trim(), '', `${table.name}.${code} is empty in en`);
      }
    });

    test(`${table.name}: neither language invents a code`, () => {
      const known = new Set<string>(table.codes);
      for (const key of Object.keys(table.es)) {
        assert.ok(known.has(key), `es has ${table.name}.${key}, which dji.ts does not list`);
      }
      for (const key of Object.keys(table.en)) {
        assert.ok(known.has(key), `en has ${table.name}.${key}, which dji.ts does not list`);
      }
    });
  }

  test('the three lists have the size the parser publishes', () => {
    // 38 named variants + `Unknown`, 35 + `Unknown` and 7 + `Unknown`, from
    // `lvauvillier/dji-log-parser`, branch `master`,
    // `dji-log-parser/src/record/osd.rs`, read on 2026-09-08. Pinned as a number
    // so that a code deleted by accident is louder than a code added on purpose.
    assert.equal(FLIGHT_MODES.length, 39);
    assert.equal(FLIGHT_ACTIONS.length, 36);
    assert.equal(GO_HOME_STATUS.length, 8);
  });
});

describe('an unknown code is printed and never swallowed', () => {
  test('a code the table has never met comes back as itself', () => {
    assert.equal(label(ES.replay.modes, 'ModeFromNextFirmware'), 'ModeFromNextFirmware');
  });

  test('no code at all is an empty string, not the word «null»', () => {
    assert.equal(label(ES.replay.modes, null), '');
  });

  test('a known code comes back translated', () => {
    assert.equal(label(ES.replay.modes, 'GPSAtti'), 'GPS');
    assert.equal(label(EN.replay.actions, 'OutOfControlGoHome'), 'Return to home on link loss');
  });
});
