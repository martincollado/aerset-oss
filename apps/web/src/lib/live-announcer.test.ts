// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The web's announcer says, byte for byte, what the server's says (#341, wave D).
 *
 * The golden file is written by pytest from `aerset_domain/live_announcer.py`
 * (`test_live_announcer.py`); this reads it and composes every case here. A
 * difference is a voice that says one thing in the browser and another through
 * the premium voice — so it is red, not a warning.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import {
  announce,
  announcerFor,
  COMPOSABLE,
  CREW_CUSTOM_REASON,
  compose,
  normalise,
  REASONS,
  REPORT_REASON,
  written,
} from './live-announcer.ts';

const GOLDEN = new URL(
  '../../../../packages/shared-domain/tests/fixtures/live_announcer_golden.json',
  import.meta.url,
);

interface Case {
  reason: string;
  facts: Record<string, unknown>;
  locale: string;
  style: string;
  intent: string;
  phrase: string;
}

const cases = JSON.parse(readFileSync(GOLDEN, 'utf8')) as Case[];

test('the golden file is not empty and covers every reason', () => {
  assert.ok(cases.length > 50);
  assert.deepEqual(new Set(cases.map((c) => c.reason)), new Set(COMPOSABLE));
  assert.ok(REASONS.includes(REPORT_REASON));
});

test('the crew free text is composable and never premium (#372)', () => {
  assert.ok(COMPOSABLE.includes(CREW_CUSTOM_REASON));
  assert.ok(!REASONS.includes(CREW_CUSTOM_REASON));
  assert.equal(
    written(CREW_CUSTOM_REASON, { crew_role: 'pilot', text: ' a \n b ' }, 'es'),
    'El piloto dice: a b',
  );
  assert.equal(written('crew.stop', { crew_role: 'observer' }, 'en'), 'The observer asks to stop.');
  // The announcer composes it for the system voice: the premium voice is never asked.
  const said = announcerFor('natural').compose(
    { reason: CREW_CUSTOM_REASON, facts: { crew_role: 'crew', text: 'Cable' }, message: 'x' },
    'es',
  );
  assert.equal(said, 'Aviso de la tripulación. Alguien de la tripulación dice: Cable');
});

test('every golden phrase is composed identically here', () => {
  const wrong = cases
    .map((c) => ({ c, said: compose(c.reason, c.facts, c.locale, c.style) }))
    .filter(({ c, said }) => said !== c.phrase)
    .map(({ c, said }) => `${c.reason}/${c.locale}/${c.style}\n  py: ${c.phrase}\n  ts: ${said}`);
  assert.deepEqual(wrong, []);
});

test('every golden phrase has the same INTENT here — the earcon and the opening', () => {
  const wrong = cases
    .map((c) => ({ c, intent: announce(c.reason, c.facts, c.locale, c.style).intent }))
    .filter(({ c, intent }) => intent !== c.intent)
    .map(({ c, intent }) => `${c.reason}/${c.locale}/${c.style}: py ${c.intent}, ts ${intent}`);
  assert.deepEqual(wrong, []);
});

test('no phrase any voice says carries an audio tag', () => {
  for (const c of cases) assert.ok(!/[[\]]/.test(c.phrase), c.phrase);
});

test('the pronunciation pass is for every voice, and only whole words', () => {
  assert.equal(normalise('El NOTAM y el NOTAMS', 'es'), 'El nótam y el NOTAMS');
  assert.equal(normalise('índice Kp 6', 'es'), 'índice ka pe 6');
  assert.equal(normalise('desde SFC', 'es', 'aeronautical'), 'desde superficie');
  assert.equal(normalise('NOTAM active', 'en'), 'NO-tam active');
});

test('an unknown reason throws, and the Announcer falls back to the API sentence', () => {
  assert.throws(() => compose('live.free.text', {}, 'es'));
  const said = announcerFor('natural').compose(
    { reason: 'live.something.new', facts: {}, message: 'La frase de la API.' },
    'es',
  );
  assert.equal(said, 'La frase de la API.');
});
