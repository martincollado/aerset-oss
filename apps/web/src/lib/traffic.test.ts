// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import type { ShootTraffic, TrafficAircraft, TrafficSource } from './api.ts';
import { EN } from './i18n/en.ts';
import { ES } from './i18n/es.ts';
import {
  altitudeLabel,
  credits,
  glyphFor,
  kindWord,
  opacityFor,
  outOfDate,
  scopeLine,
  sourceMark,
  sourceNotes,
  staleFor,
  statusLine,
} from './traffic.ts';

/**
 * The visible-traffic layer's sentences (#296), pinned where they are composed.
 *
 * The property is the study's §5 and the owner's: **no state of the layer is
 * ever an empty sky**. `test_no_promises.py` bans the forms («no hay tráfico»,
 * «there is no traffic») over the served copy; this file proves that each state
 * the API can answer reaches a sentence with its caveat, in both languages.
 */

const TES = ES.locationMap.traffic;
const TEN = EN.locationMap.traffic;

function src(name: TrafficSource['source'], over: Partial<TrafficSource> = {}): TrafficSource {
  return {
    source: name,
    available: true,
    reason: null,
    stale: false,
    fetched_at: '2026-09-23T08:44:04Z',
    age_s: 4,
    retry_after_s: null,
    attribution:
      name === 'adsb'
        ? '© adsb.lol contributors, ODbL'
        : 'Open Glider Network (glidernet.org), ODbL',
    licence: 'ODbL 1.0',
    licence_url: 'https://opendatacommons.org/licenses/odbl/1-0/',
    source_url:
      name === 'adsb'
        ? 'https://api.adsb.lol/api/openapi.json'
        : 'https://www.glidernet.org/ogn-data-usage/',
    ...over,
  };
}

function body(
  over: Partial<ShootTraffic> = {},
  adsb: Partial<TrafficSource> = {},
  ogn: Partial<TrafficSource> = {},
): ShootTraffic {
  return {
    available: true,
    reason: null,
    stale: false,
    experimental: true,
    lat: 40.37,
    lon: -3.78,
    radius_km: 15,
    ceiling_ft: 10000,
    refresh_s: 10,
    aircraft: [],
    sources: [src('adsb', adsb), src('ogn', ogn)],
    alerts: [],
    ...over,
  };
}

function aircraft(over: Partial<TrafficAircraft> = {}): TrafficAircraft {
  return {
    source: 'adsb',
    lat: 40.36,
    lon: -3.78,
    distance_km: 1.1,
    bearing_deg: 180,
    altitude_ft: 2825,
    altitude_kind: 'pressure',
    track_deg: 270.6,
    ground_speed_kt: 95,
    vertical_rate_fpm: null,
    type_code: 'P28A',
    category: 'A1',
    age_s: 2,
    ...over,
  };
}

test('the empty answer is said as what does not reach US, with its caveat', () => {
  const es_ = statusLine(body(), TES);
  assert.match(es_, /no nos llega ninguna aeronave que emita/);
  assert.match(es_, /no quiere decir que no haya/);
  assert.doesNotMatch(es_, /no hay tr[aá]fico|sin tr[aá]fico/i);
  const en_ = statusLine(body(), TEN);
  assert.match(en_, /does not mean there are none/);
  assert.doesNotMatch(en_, /there is no (air )?traffic/i);
});

test('a failure is never an empty sky either', () => {
  for (const state of [null, body({ available: false, reason: 'all_sources_unavailable' })]) {
    assert.match(statusLine(state, TES), /no quiere decir que no haya/);
    assert.match(statusLine(state, TEN), /does not mean there is none/);
  }
  assert.equal(
    statusLine(body({ available: false, reason: 'no_coordinates' }), TES),
    TES.noCoordinates,
  );
});

test('the age is the OLDEST of the sources that answered', () => {
  assert.match(statusLine(body({}, { age_s: 3 }, { age_s: 47 }), TES), /hace 47 s/);
  assert.match(
    statusLine(body({}, { age_s: 47 }, { available: false, age_s: null }), TEN),
    /47 s ago/,
  );
});

test('a stale source is NAMED, with its age, and the other keeps quiet', () => {
  const notes = sourceNotes(body({ stale: true }, { stale: true, age_s: 47 }), TES);
  assert.equal(notes.length, 1);
  assert.match(notes[0], /^De adsb\.lol se muestra la última respuesta conocida, de hace 47 s:/);
  const en = sourceNotes(body({ stale: true }, {}, { stale: true, age_s: 12 }), TEN);
  assert.match(
    en[0],
    /^From the Open Glider Network this is the last known answer, from 12 s ago:/,
  );
});

test('a missing source is named while the other one draws', () => {
  const b = body(
    { aircraft: [aircraft()] },
    {},
    { available: false, reason: 'upstream_unavailable' },
  );
  assert.deepEqual(sourceNotes(b, TES), [
    `${TES.missingBefore}la Open Glider Network${TES.missingAfter}`,
  ]);
  assert.match(sourceNotes(b, TEN)[0], /^No data from the Open Glider Network right now/);
  // The aircraft that DID come are still counted and drawn.
  assert.match(statusLine(b, TES), /· 1 aeronave que emite su posición$/);
});

test('OGN devices left out for privacy are said, never counted', () => {
  const notes = sourceNotes(body({}, {}, { reason: 'privacy_unverified' }), TES);
  assert.deepEqual(notes, [TES.privacyUnverified]);
  assert.doesNotMatch(TES.privacyUnverified, /\d/);
  assert.doesNotMatch(TEN.privacyUnverified, /\d/);
});

test('nothing is noted when both answered fresh and whole, or when neither did', () => {
  assert.deepEqual(sourceNotes(body(), TES), []);
  assert.deepEqual(sourceNotes(null, TES), []);
  assert.deepEqual(sourceNotes(body({ available: false }), TES), []);
});

test('an aircraft says which network reported it, short', () => {
  assert.equal(sourceMark('adsb', TES), 'ADS-B');
  assert.equal(sourceMark('ogn', TEN), 'OGN');
});

test('both licences travel, in the order of the sources', () => {
  assert.deepEqual(
    credits(body()).map((c) => c.label),
    ['© adsb.lol contributors, ODbL', 'Open Glider Network (glidernet.org), ODbL'],
  );
});

test('the count agrees with the list, in both numbers', () => {
  assert.match(
    statusLine(body({ aircraft: [aircraft()] }), TES),
    /· 1 aeronave que emite su posición$/,
  );
  assert.match(
    statusLine(body({ aircraft: [aircraft(), aircraft({ source: 'ogn' })] }), TES),
    /· 2 aeronaves que emiten su posición$/,
  );
});

test('the scope line prints the numbers the API served, not a copy of them', () => {
  assert.equal(
    scopeLine(body({ radius_km: 15, ceiling_ft: 10000 }), TES),
    'Radio de 15 km alrededor del punto, por debajo de 10000 ft.',
  );
  assert.match(scopeLine(body({ radius_km: 9 }), TEN), /^Radius of 9 km/);
});

test('the altitude says WHICH altitude it is, and never invents one', () => {
  assert.equal(altitudeLabel(aircraft(), TES), '2825 ft (presión)');
  assert.equal(altitudeLabel(aircraft({ altitude_kind: 'geometric' }), TEN), '2825 ft (GNSS)');
  assert.equal(
    altitudeLabel(aircraft({ altitude_ft: null, altitude_kind: null }), TES),
    TES.altitudeUnknown,
  );
});

test('a rotorcraft wears the rotor glyph and its own word', () => {
  assert.equal(glyphFor('A7'), 'rotor');
  assert.equal(glyphFor('A1'), 'plane');
  assert.equal(glyphFor(null), 'plane');
  assert.equal(kindWord('A7', TES), 'Helicóptero');
  assert.equal(kindWord('A3', TEN), 'Aircraft');
});

test('what the Open Glider Network adds wears its own glyph and word', () => {
  assert.equal(glyphFor('B1'), 'glider');
  assert.equal(glyphFor('B4'), 'wing');
  for (const c of ['B2', 'B3', 'B6']) assert.equal(glyphFor(c), 'dot');
  assert.equal(kindWord('B1', TES), 'Planeador');
  assert.equal(kindWord('B4', TES), 'Parapente o ala delta');
  assert.equal(kindWord('B4', TEN), 'Paraglider or hang glider');
});

test("an aircraft fades with ITS source's staleness, not the other one's", () => {
  const b = body({ stale: true }, { stale: false }, { stale: true });
  assert.equal(staleFor(aircraft({ source: 'adsb' }), b), false);
  assert.equal(staleFor(aircraft({ source: 'ogn' }), b), true);
});

test('an old position fades, and a stale answer never draws at full strength', () => {
  assert.equal(opacityFor(2, false), 1);
  assert.ok(opacityFor(30, false) < opacityFor(2, false));
  assert.ok(opacityFor(90, false) < opacityFor(30, false));
  assert.ok(opacityFor(2, true) < 1);
  assert.ok(opacityFor(null, false) < 1);
});

test('three refresh periods with no answer is out of date, two is not', () => {
  assert.equal(outOfDate(0, 20_000, 10), false);
  assert.equal(outOfDate(0, 31_000, 10), true);
});
