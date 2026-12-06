// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  CIRCLE_SEGMENTS,
  circleRing,
  closeRing,
  coverageBand,
  MAX_RADIUS_M,
  MIN_RADIUS_M,
  metresBetween,
  openRing,
  RADIUS_OUT_OF_RANGE,
  RING_SELF_INTERSECTS,
  RING_TOO_SHORT,
  ringAreaM2,
  selfIntersects,
  type Vertex,
  validateRadius,
  validateRing,
} from './areas.ts';

/**
 * The geometry of the editor, exercised with no map and no bundler (issue #260).
 *
 * What is pinned here is the three things that fail SILENTLY on a map: an
 * ellipse that looks like a circle, a bow tie that PostGIS stores without a
 * word, and a ring that is never closed. The rest of the editor — the clicks,
 * the drag of a vertex — needs a browser; this is the half that does not.
 */

const SANTANDER: Vertex = [-3.8099, 43.4623];

test('a circle is a circle in BOTH axes, not an ellipse', () => {
  // The flat approximation (metres / 111.320) is 38 % too wide here and looks
  // perfectly fine on screen, which is the whole reason this is measured.
  const ring = circleRing(SANTANDER[1], SANTANDER[0], 300);
  const distances = ring.map((v) => metresBetween(SANTANDER, v));
  for (const d of distances) assert.ok(Math.abs(d - 300) < 0.5, `radius ${d}`);
});

test('the ring is LON first and CLOSED', () => {
  const ring = circleRing(43.4623, -3.8099, 300);
  assert.equal(ring.length, CIRCLE_SEGMENTS + 1);
  assert.deepEqual(ring[0], ring[ring.length - 1]);
  // Longitude first: here the negative number is the longitude.
  for (const [lon, lat] of ring) {
    assert.ok(lon < 0, 'longitude first');
    assert.ok(lat > 0, 'latitude second');
  }
});

test('the circle holds at the equator and far north', () => {
  for (const lat of [0, 43.5, 65]) {
    const ring = circleRing(lat, 12, 1000);
    const far = Math.max(...ring.map((v) => metresBetween([12, lat], v)));
    assert.ok(Math.abs(far - 1000) < 2, `lat ${lat} gave ${far}`);
  }
});

test('closing a ring is idempotent and does not mutate its input', () => {
  const open: Vertex[] = [
    [0, 0],
    [1, 0],
    [1, 1],
  ];
  const closed = closeRing(open);
  assert.equal(open.length, 3);
  assert.equal(closed.length, 4);
  assert.deepEqual(closed[0], closed[3]);
  assert.deepEqual(closeRing(closed), closed);
});

test('opening a ring is the inverse and survives an already open one', () => {
  const open: Vertex[] = [
    [0, 0],
    [1, 0],
    [1, 1],
  ];
  assert.deepEqual(openRing(closeRing(open)), open);
  assert.deepEqual(openRing(open), open);
});

test('a bow tie is caught and a square is not', () => {
  assert.equal(
    selfIntersects([
      [0, 0],
      [1, 1],
      [1, 0],
      [0, 1],
    ]),
    true,
  );
  assert.equal(
    selfIntersects([
      [0, 0],
      [1, 0],
      [1, 1],
      [0, 1],
    ]),
    false,
  );
  // Clockwise is the same square.
  assert.equal(
    selfIntersects([
      [0, 0],
      [0, 1],
      [1, 1],
      [1, 0],
    ]),
    false,
  );
});

test('a concave outline is legitimate: an L-shaped field is an ordinary zone', () => {
  const ell: Vertex[] = [
    [0, 0],
    [2, 0],
    [2, 1],
    [1, 1],
    [1, 2],
    [0, 2],
  ];
  assert.equal(selfIntersects(ell), false);
  assert.equal(validateRing(ell), null);
});

test('a ring with fewer than three DISTINCT vertices is not a surface', () => {
  assert.equal(
    validateRing([
      [0, 0],
      [1, 1],
    ]),
    RING_TOO_SHORT,
  );
  assert.equal(
    validateRing([
      [0, 0],
      [1, 1],
      [1, 1],
    ]),
    RING_TOO_SHORT,
  );
  // A closed triangle IS one, even carrying four vertices.
  assert.equal(
    validateRing([
      [0, 0],
      [1, 0],
      [0, 1],
      [0, 0],
    ]),
    null,
  );
});

test('the bow tie is refused with its KEY and not with a sentence', () => {
  assert.equal(
    validateRing([
      [0, 0],
      [1, 1],
      [1, 0],
      [0, 1],
    ]),
    RING_SELF_INTERSECTS,
  );
});

test('a radius is checked at both ends', () => {
  assert.equal(validateRadius(300), null);
  assert.equal(validateRadius(MIN_RADIUS_M), null);
  assert.equal(validateRadius(MAX_RADIUS_M), null);
  assert.equal(validateRadius(MIN_RADIUS_M - 1), RADIUS_OUT_OF_RANGE);
  assert.equal(validateRadius(MAX_RADIUS_M + 1), RADIUS_OUT_OF_RANGE);
  assert.equal(validateRadius(null), RADIUS_OUT_OF_RANGE);
  assert.equal(validateRadius(Number.NaN), RADIUS_OUT_OF_RANGE);
});

test('the preview surface of a circle is the circle, to a tenth of a percent', () => {
  // The 64-sided polygon keeps 99,84 % of the circle by construction, so the
  // tolerance is the loss and not a fudge factor.
  const ring = circleRing(43.4623, -3.8099, 500);
  const circle = Math.PI * 500 * 500;
  const ratio = ringAreaM2(ring) / circle;
  assert.ok(ratio > 0.995 && ratio < 1.0, `ratio ${ratio}`);
});

test('the preview surface does not depend on which way the ring was drawn', () => {
  const ring = circleRing(43.4623, -3.8099, 500);
  const backwards = [...ring].reverse();
  assert.ok(Math.abs(ringAreaM2(ring) - ringAreaM2(backwards)) < 1);
});

test('a coverage that is not zero is never PRINTED as a zero', () => {
  assert.equal(coverageBand(0), 'edge');
  assert.equal(coverageBand(0.002), 'edge');
  assert.equal(coverageBand(0.005), 'partial');
  assert.equal(coverageBand(0.5), 'partial');
  assert.equal(coverageBand(1), 'whole');
});
