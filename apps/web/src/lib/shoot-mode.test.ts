// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { daysFromToday, screenForOldMode, shootMoment, todayInMadrid } from './shoot-mode.ts';

test('the moment is decided by the calendar day, not by the hour', () => {
  assert.equal(shootMoment('2026-10-10', '2026-10-10'), 'today');
  assert.equal(shootMoment('2026-10-10', '2026-10-09'), 'before');
  assert.equal(shootMoment('2026-10-10', '2026-10-11'), 'after');
});

test('days are counted in whole calendar days, across a change of hour too', () => {
  assert.equal(daysFromToday('2026-10-13', '2026-10-10'), 3);
  assert.equal(daysFromToday('2026-10-08', '2026-10-10'), -2);
  // The last Sunday of October is 25 hours long in Madrid; still one day.
  assert.equal(daysFromToday('2026-10-26', '2026-10-25'), 1);
  assert.equal(daysFromToday('2027-01-01', '2026-12-31'), 1);
});

test('an old ?modo= address lands on the screen that replaced it', () => {
  assert.equal(screenForOldMode('rodaje'), 'rodando');
  assert.equal(screenForOldMode('planificacion'), 'resumen');
  assert.equal(screenForOldMode('otra'), null);
  assert.equal(screenForOldMode(null), null);
});

test('today is Madrid’s, not UTC’s', () => {
  // 23:30 UTC on the 9th is already the 10th in Madrid (summer time).
  assert.equal(todayInMadrid(new Date('2026-10-09T23:30:00Z')), '2026-10-10');
});
