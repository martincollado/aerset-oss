// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import type { SunSample } from '@/lib/api';
import { miengo } from './test-zones.ts';
import {
  boxPolygon,
  cadastreDrawable,
  cadastreFeatures,
  canDraw3d,
  cells,
  cellsWithin,
  circle,
  insideBox,
  insideRings,
  lightPosition,
  MIN_WIDTH_PX,
  sunAt,
  towardsBearing,
  zoneBandLine,
  zonesOverTakeoff,
  zoneTone,
} from './view.ts';

const desktop = { width: 1440, screenShortSide: 900, finePointer: true, webgl2: true };

test('a computer and a tablet draw; a phone never does, even held sideways', () => {
  assert.equal(canDraw3d(desktop), 'draw');
  // An iPad: touch only, but its short side is a tablet's.
  assert.equal(
    canDraw3d({ width: 1024, screenShortSide: 768, finePointer: false, webgl2: true }),
    'draw',
  );
  // A phone upright.
  assert.equal(
    canDraw3d({ ...desktop, width: 375, screenShortSide: 375, finePointer: false }),
    'narrow',
  );
  // The same phone in landscape: 812 px wide, still a phone.
  assert.equal(
    canDraw3d({ width: 812, screenShortSide: 375, finePointer: false, webgl2: true }),
    'touch-only',
  );
  // A narrow desktop window is narrow whatever the device.
  assert.equal(canDraw3d({ ...desktop, width: MIN_WIDTH_PX - 1 }), 'narrow');
  assert.equal(canDraw3d({ ...desktop, webgl2: false }), 'no-webgl2');
});

test('the zone tones are the «dónde volar» map’s, and an unknown type is grey', () => {
  assert.equal(zoneTone('REQ_AUTHORIZATION'), 'prohibited');
  assert.equal(zoneTone('PROHIBITED'), 'prohibited');
  assert.equal(zoneTone('REQ_NOTIFICATION'), 'notice');
  assert.equal(zoneTone('CONDITIONAL'), 'notice');
  assert.equal(zoneTone('INFORMATION'), 'info');
  assert.equal(zoneTone('SOMETHING_NEW'), 'other');
  assert.equal(zoneTone(null), 'other');
});

test('a circle is closed and has the radius it was asked for', () => {
  const ring = circle(-3.7, 40.4, 100, 16);
  assert.deepEqual(ring[0], ring[ring.length - 1]);
  assert.equal(ring.length, 17);
  const [lon, lat] = ring[4]; // a quarter turn: due north
  assert.ok(Math.abs(lon - -3.7) < 1e-9);
  assert.ok(Math.abs((lat - 40.4) * 111_195 - 100) < 0.5);
});

test('the cells cover the square without leaving a gap at its edges', () => {
  const box = { west: -3.72, south: 40.4, east: -3.68, north: 40.43 };
  const grid = cells(box, 500);
  const xs = grid.flatMap((r) => r.map((p) => p[0]));
  const ys = grid.flatMap((r) => r.map((p) => p[1]));
  assert.equal(Math.min(...xs), box.west);
  assert.equal(Math.max(...xs), box.east);
  assert.equal(Math.min(...ys), box.south);
  assert.equal(Math.max(...ys), box.north);
  for (const r of grid) assert.deepEqual(r[0], r[4]);
});

test('towards a bearing: north is up and east is right', () => {
  const [lonN, latN] = towardsBearing(-3.7, 40.4, 0, 1000);
  assert.ok(latN > 40.4 && Math.abs(lonN - -3.7) < 1e-9);
  const [lonE, latE] = towardsBearing(-3.7, 40.4, 90, 1000);
  assert.ok(lonE > -3.7 && Math.abs(latE - 40.4) < 1e-9);
});

const sample = (time: string, elevation: number, azimuth: number): SunSample => ({
  time,
  elevation_deg: elevation,
  azimuth_deg: azimuth,
  shadow_ratio: null,
  shadow_azimuth_deg: null,
});

test('the sun is read at the shoot’s start, or at solar noon when there is none', () => {
  const samples = [sample('09:00', 20, 110), sample('10:00', 30, 130), sample('14:00', 55, 210)];
  assert.equal(sunAt(samples, '09:50:00', '14:05')?.time, '10:00');
  assert.equal(sunAt(samples, null, '14:05')?.time, '14:00');
  assert.equal(sunAt([], '10:00', null), null);
  assert.equal(sunAt(samples, null, null), null);
});

test('the light comes from the sun’s azimuth, measured down from the zenith', () => {
  assert.deepEqual(lightPosition(sample('14:00', 55, 210)), [1.5, 210, 35]);
  assert.deepEqual(lightPosition(sample('14:00', 30, -30)), [1.5, 330, 60]);
  // At or below the horizon there is no direction to light from.
  assert.equal(lightPosition(sample('22:00', -4, 300)), null);
  assert.equal(lightPosition(null), null);
});

test('the ceiling disc keeps the cells near the point and drops the corners', () => {
  const box = { west: -3.72, south: 40.4, east: -3.68, north: 40.43 };
  const grid = cells(box, 200);
  const near = cellsWithin(grid, -3.7, 40.415, 600);
  assert.ok(near.length > 0 && near.length < grid.length);
  // A disc of 600 m in cells of 200 m: about π·3² ≈ 28 cells.
  assert.ok(near.length >= 24 && near.length <= 36, String(near.length));
});

test('the Catastro parts become one extrusion per polygon, and a part without height none', () => {
  const square = [
    [
      [-4.1, 43.39],
      [-4.099, 43.39],
      [-4.099, 43.391],
      [-4.1, 43.39],
    ],
  ];
  const fc = cadastreFeatures([
    { floors: 3, height_m: 10.98, polygons: [square, square] },
    { floors: 0, height_m: null, polygons: [square] },
    { floors: null, height_m: null, polygons: [square] },
  ]);
  assert.equal(fc.features.length, 2);
  assert.equal(fc.features[0].properties.height, 10.98);
  assert.deepEqual(fc.features[0].geometry.coordinates, square);
});

test('the box the OpenStreetMap buildings are filtered against is closed, lon first', () => {
  const p = boxPolygon({ west: -4.2, south: 43.3, east: -4.1, north: 43.4 });
  const ring = p.coordinates[0];
  assert.equal(ring.length, 5);
  assert.deepEqual(ring[0], ring[4]);
  assert.deepEqual(ring[0], [-4.2, 43.3]);
  assert.deepEqual(ring[2], [-4.1, 43.4]);
});

test('only an answer with a box and a part with height swaps OpenStreetMap out', () => {
  const box = { west: -4.2, south: 43.3, east: -4.1, north: 43.4 };
  const base = {
    available: true,
    reason: null,
    box,
    metres_per_floor: 3.66,
    consulted_at: null,
    attribution: 'Fuente: Dirección General del Catastro',
    licence: 'CC BY 4.0',
    licence_url: 'https://creativecommons.org/licenses/by/4.0/',
  };
  const part = { floors: 2, height_m: 7.32, polygons: [] };
  assert.equal(cadastreDrawable({ ...base, parts: [part] }), true);
  assert.equal(cadastreDrawable({ ...base, parts: [] }), false);
  assert.equal(cadastreDrawable({ ...base, parts: [{ ...part, height_m: null }] }), false);
  assert.equal(cadastreDrawable({ ...base, box: null, parts: [part] }), false);
  assert.equal(
    cadastreDrawable({ ...base, available: false, reason: 'no_parts', parts: [] }),
    false,
  );
  assert.equal(cadastreDrawable(null), false);
});

test('point in polygon: even–odd over every ring, holes subtract and islands add', () => {
  const outer = [
    [0, 0],
    [4, 0],
    [4, 4],
    [0, 4],
    [0, 0],
  ];
  const hole = [
    [1, 1],
    [1, 3],
    [3, 3],
    [3, 1],
    [1, 1],
  ];
  const island = [
    [10, 10],
    [11, 10],
    [11, 11],
    [10, 10],
  ];
  const rings = [outer, hole, island];
  assert.equal(insideRings(rings, 0.5, 0.5), true);
  assert.equal(insideRings(rings, 2, 2), false, 'inside the hole');
  assert.equal(insideRings(rings, 10.8, 10.3), true, 'inside the second island');
  assert.equal(insideRings(rings, 5, 5), false);
  assert.equal(insideRings([], 1, 1), false);
  assert.equal(insideBox({ west: 0, south: 0, east: 1, north: 1 }, 1, 1), true);
  assert.equal(insideBox({ west: 0, south: 0, east: 1, north: 1 }, 1.0001, 0.5), false);
});

test('the band line is the PUBLISHED band, never our conversion', () => {
  const { ctr } = miengo();
  assert.equal(
    zoneBandLine(
      { ...ctr, name: 'CTR SANTANDER', lower_text: '60 M AGL', upper_text: '305 M AGL' },
      '?',
    ),
    'CTR SANTANDER · 60 M AGL – 305 M AGL',
  );
  assert.equal(
    zoneBandLine({ ...ctr, name: null, lower_text: null }, 'Sin nombre'),
    'Sin nombre · — – 305 M AGL',
  );
});

test('the chip names every zone over the take-off point, drawn or not (#308)', () => {
  const { tma, ctr } = miengo();
  const over = { ...ctr, over_point: true };
  const notDrawn = { ...ctr, drawn: false, over_point: true, base_m: null, top_m: null };
  // Since #308 the zone covering the whole study area is a block like any other,
  // so it is named with the rest instead of in a group of its own.
  assert.deepEqual(
    zonesOverTakeoff([over, { ...tma, over_point: true }, notDrawn, ctr]),
    [0, 1, 2],
  );
});
