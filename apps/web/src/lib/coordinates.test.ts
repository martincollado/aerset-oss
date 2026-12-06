// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { formatPoint, parseCoordinates } from './coordinates.ts';

const near = (a: number, b: number) => Math.abs(a - b) < 1e-6;

test('what Google Maps copies reads as lat, lon', () => {
  const p = parseCoordinates('43.235495, -4.219424');
  assert.ok(p && near(p.lat, 43.235495) && near(p.lon, -4.219424) && !p.swapped);
});

test('a decimal comma is read, and the comma between the two is not a decimal', () => {
  for (const text of ['43,235495, -4,219424', '43,235495,-4,219424', '43,235495 -4,219424']) {
    const p = parseCoordinates(text);
    assert.ok(p && near(p.lat, 43.235495) && near(p.lon, -4.219424), text);
  }
});

test('degrees, minutes and seconds with their letters, O for oeste included', () => {
  const g = parseCoordinates(`43°14'07.8"N 4°13'10.0"W`);
  assert.ok(g && near(g.lat, 43 + 14 / 60 + 7.8 / 3600) && near(g.lon, -(4 + 13 / 60 + 10 / 3600)));
  const o = parseCoordinates('43º 14\' 7,8" N, 4º 13\' 10" O');
  assert.ok(o && o.lon < 0 && near(o.lat, g.lat));
  const s = parseCoordinates('28.1 N, 15.4 W');
  assert.ok(s && near(s.lat, 28.1) && near(s.lon, -15.4));
});

test('a pair in lon/lat order is turned round, and says so', () => {
  const p = parseCoordinates('-4.219424, 43.235495');
  assert.ok(p?.swapped && near(p.lat, 43.235495) && near(p.lon, -4.219424));
  const big = parseCoordinates('120.5, 35.2');
  assert.ok(big?.swapped && near(big.lat, 35.2));
  // Outside Spain an ambiguous pair stays as written.
  const as = parseCoordinates('10.5, 20.5');
  assert.ok(as && !as.swapped && near(as.lat, 10.5));
});

test('a Google Maps address gives its point', () => {
  const at = parseCoordinates('https://www.google.com/maps/@43.2354951,-4.2194244,17z');
  assert.ok(at && near(at.lat, 43.2354951));
  const bang = parseCoordinates(
    'https://www.google.com/maps/place/Ucieda/@43.2,-4.3,14z/data=!3d43.235495!4d-4.219424',
  );
  assert.ok(bang && near(bang.lat, 43.235495) && near(bang.lon, -4.219424));
});

test('what cannot be read is null, never a guess', () => {
  for (const text of ['', 'Ucieda', '43.2', '43.2, -4.2, 100', '95, 200', 'https://example.com/']) {
    assert.equal(parseCoordinates(text), null, text);
  }
  // A place name around the pair does not get in the way.
  const named = parseCoordinates('Monte Ucieda 43.2, -4.2');
  assert.ok(named && near(named.lat, 43.2));
});

test('a point is written back with a dot, lat first', () => {
  assert.equal(formatPoint({ lat: 43.2354951, lon: -4.2194244 }), '43.235495, -4.219424');
});
