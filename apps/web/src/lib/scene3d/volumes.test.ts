// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import type { SceneBox } from '@/lib/api';
import { type FlightColumns, heightProfile, zoneProfiles } from './flight-view.ts';
import { miengo, zone } from './test-zones.ts';
import { metresBetween } from './view.ts';
import {
  bandAt,
  clipRingToBox,
  DISPLAY_CEILING_M,
  densify,
  OUTSIDE,
  poleTicks,
  SHOOT_STUDY_MARGIN_M,
  STUDY_MIN_SIDE_M,
  shootStudyBox,
  studyBox,
  surfacePieces,
  volumeStates,
  withTransitions,
  ZONE_COLOUR_TOKENS,
  zoneBlocks,
  zoneColourTokens,
} from './volumes.ts';

/** The owner's real take-off in Miengo (43.4382, −4.0302). */
const MIENGO = { lon: -4.0302, lat: 43.4382 };

function widthM(b: SceneBox) {
  const mid = (b.south + b.north) / 2;
  return metresBetween([b.west, mid], [b.east, mid]);
}
function heightM(b: SceneBox) {
  const mid = (b.west + b.east) / 2;
  return metresBetween([mid, b.south], [mid, b.north]);
}

/** Twice the absolute area of an open or closed ring, degrees². */
function area(ring: number[][]): number {
  let a = 0;
  for (let k = 0; k < ring.length; k++) {
    const p = ring[k];
    const q = ring[(k + 1) % ring.length];
    a += p[0] * q[1] - q[0] * p[1];
  }
  return Math.abs(a) / 2;
}

// --- The study area -------------------------------------------------------------------

test('the study area is the track plus its margin, at least 800 m a side, inside the square', () => {
  const { box } = miengo();
  // A hover over the take-off: the box grows to the minimum side around it.
  const hover = studyBox([MIENGO, { ...MIENGO }], box);
  assert.ok(Math.abs(widthM(hover) - STUDY_MIN_SIDE_M) < 1, String(widthM(hover)));
  assert.ok(Math.abs(heightM(hover) - STUDY_MIN_SIDE_M) < 1, String(heightM(hover)));
  // A track 1 km east–west, centred in a wider square: 1 km + 2 × 300 m.
  const dLon = 500 / (111_195 * Math.cos((MIENGO.lat * Math.PI) / 180));
  const wide = studyBox(
    [
      { lon: MIENGO.lon - dLon, lat: MIENGO.lat },
      { lon: MIENGO.lon + dLon, lat: MIENGO.lat },
    ],
    { west: -4.1, south: 43.4, east: -3.9, north: 43.5 },
  );
  assert.ok(Math.abs(widthM(wide) - 1600) < 2, String(widthM(wide)));
  // The Miengo square is ±1 km: a track to its edge is clipped there, margin and all.
  const toTheEdge = studyBox([MIENGO, { lon: box.east, lat: MIENGO.lat }], box);
  assert.equal(toTheEdge.east, box.east);
  // Never beyond the square the zones were read in.
  const far = studyBox([{ lon: box.east - 0.0001, lat: box.north - 0.0001 }], box);
  assert.equal(far.east, box.east);
  assert.equal(far.north, box.north);
  // No located sample (the (0, 0) before the GPS locks is not one): the square.
  assert.deepEqual(studyBox([{ lon: 0, lat: 0 }], box), box);
});

test('the shoot’s study area reaches the 600 m disc around its point', () => {
  const { box } = miengo();
  const s = shootStudyBox(MIENGO, [], box);
  assert.equal(SHOOT_STUDY_MARGIN_M, 600);
  // 2 × 600 m, clamped by the ±1 km square only if it reached it (it does not).
  assert.ok(Math.abs(widthM(s) - 1200) < 2, String(widthM(s)));
  assert.ok(Math.abs(heightM(s) - 1200) < 2, String(heightM(s)));
});

// --- Clipping --------------------------------------------------------------------------

test('a ring clipped to a box keeps its winding and puts the new vertices ON the side', () => {
  const box = { west: 0, south: 0, east: 1, north: 1 };
  // A diamond that cuts the square's four corners off: an octagon comes back.
  const ring = [
    [-0.25, 0.5],
    [0.5, -0.25],
    [1.25, 0.5],
    [0.5, 1.25],
    [-0.25, 0.5],
  ];
  const clipped = clipRingToBox(ring, box);
  assert.deepEqual(clipped[0], clipped[clipped.length - 1], 'closed');
  for (const [x, y] of clipped) {
    assert.ok(x >= 0 && x <= 1 && y >= 0 && y <= 1);
  }
  // Every vertex the clipping made sits EXACTLY on a side: no tolerance needed.
  const onSide = clipped.filter(([x, y]) => x === 0 || x === 1 || y === 0 || y === 1);
  assert.equal(clipped.length, 9, 'eight vertices and the closing one');
  assert.equal(onSide.length, 9, String(onSide.length));
  // A ring entirely outside leaves nothing, never a degenerate sliver.
  assert.deepEqual(
    clipRingToBox(
      [
        [5, 5],
        [6, 5],
        [6, 6],
        [5, 5],
      ],
      box,
    ),
    [],
  );
});

// --- The blocks (Miengo) ---------------------------------------------------------------

test('Miengo: the CTR is a block with ONE real edge; the TMA covers the study area', () => {
  const { box, tma, ctr } = miengo();
  const study = studyBox([MIENGO, { lon: -4.024, lat: 43.444 }], box);
  const blocks = zoneBlocks([ctr, tma], box, study);
  assert.deepEqual(
    blocks.map((b) => b.i),
    [0, 1],
  );
  const [c, t] = blocks;
  // The CTR: its diagonal is real (clipped to the study area it is still one
  // edge), everything along the study area's sides is a cut.
  const real = c.edges.filter((e) => !e.cut);
  assert.equal(real.length, 1);
  assert.ok(c.edges.some((e) => e.cut));
  assert.equal(c.coversStudy, false);
  assert.equal(c.label.onEdge, true);
  // The label stands on the diagonal, halfway along it.
  const [a, b] = [real[0].a, real[0].b];
  assert.ok(Math.abs(metresBetween([c.label.lon, c.label.lat], a) - metresBetween(a, b) / 2) < 1);
  // Where the real edge meets the cut, a SOLID vertical: it bounds the real wall.
  assert.ok(c.corners.filter((k) => !k.cut).length >= 2);
  // The TMA: every edge is a cut, every corner of the study area a dashed vertical.
  assert.equal(t.coversStudy, true);
  assert.ok(t.edges.every((e) => e.cut));
  assert.equal(t.corners.length, 4);
  assert.ok(t.corners.every((k) => k.cut));
  assert.equal(t.label.onEdge, false);
  assert.ok(Math.abs(t.label.lon - (study.west + study.east) / 2) < 1e-9);
});

test('a zone that is not drawn, or does not reach the study area, is no block', () => {
  const { box, tma, ctr } = miengo();
  const study = studyBox([MIENGO], box);
  const notDrawn = { ...tma, drawn: false, base_m: null, top_m: null, reason: 'flight_level' };
  const elsewhere = zone({
    rings: [
      [
        [box.west, box.south],
        [box.west + 0.001, box.south],
        [box.west + 0.001, box.south + 0.001],
        [box.west, box.south],
      ],
    ],
  });
  assert.deepEqual(
    zoneBlocks([notDrawn, elsewhere, ctr], box, study).map((b) => b.i),
    [2],
  );
});

test('the surface pieces cover the footprint exactly, and a hole stays a hole', () => {
  const study = { west: 0, south: 0, east: 0.01, north: 0.01 };
  const outer = [
    [0.001, 0.001],
    [0.009, 0.001],
    [0.009, 0.009],
    [0.001, 0.009],
    [0.001, 0.001],
  ];
  const hole = [
    [0.004, 0.004],
    [0.004, 0.006],
    [0.006, 0.006],
    [0.006, 0.004],
    [0.004, 0.004],
  ];
  const sum = (pieces: ReturnType<typeof surfacePieces>) =>
    pieces.reduce((s, p) => s + area(p.contour) - p.holes.reduce((h, r) => h + area(r), 0), 0);
  const solid = surfacePieces([outer], study, 200);
  assert.ok(Math.abs(sum(solid) - area(outer)) < 1e-12, `${sum(solid)} vs ${area(outer)}`);
  const holed = surfacePieces([outer, hole], study, 200);
  assert.ok(
    Math.abs(sum(holed) - (area(outer) - area(hole))) < 1e-12,
    `${sum(holed)} vs ${area(outer) - area(hole)}`,
  );
  // Cells no bigger than asked: a wall of 25 m follows the relief, so does a face.
  for (const p of solid) {
    const xs = p.contour.map((q) => q[0]);
    assert.ok(Math.max(...xs) - Math.min(...xs) <= 0.01 / 3 + 1e-12);
  }
});

test('densify: both ends kept, never further apart than asked', () => {
  const pts = densify([0, 43], [0.01, 43], 25);
  assert.deepEqual(pts[0], [0, 43]);
  assert.deepEqual(pts[pts.length - 1], [0.01, 43]);
  for (let k = 0; k + 1 < pts.length; k++) assert.ok(metresBetween(pts[k], pts[k + 1]) <= 25);
});

// --- Heights ---------------------------------------------------------------------------

test('the band at a point: AGL as published, AMSL minus the ground, the top capped at 600', () => {
  const { tma, ctr } = miengo();
  assert.deepEqual(bandAt(ctr, 12), { floor: 60, top: 305, capped: false });
  // 4420 m AMSL over 18 m of ground is far above the drawing's ceiling.
  assert.deepEqual(bandAt(tma, 18), { floor: 305, top: DISPLAY_CEILING_M, capped: true });
  // An AMSL floor under the ground at that point starts at the ground.
  const amsl = zone({
    lower_m: 100,
    lower_reference: 'AMSL',
    upper_m: 300,
    upper_reference: 'AMSL',
  });
  assert.deepEqual(bandAt(amsl, 150), { floor: 0, top: 150, capped: false });
  // Without the relief an AMSL limit falls back to the zone's terrain figure, and
  // with neither it cannot be placed.
  assert.deepEqual(bandAt({ ...amsl, terrain_m: 50 }, null), {
    floor: 50,
    top: 250,
    capped: false,
  });
  assert.equal(bandAt(amsl, null), null);
});

// --- Colours ---------------------------------------------------------------------------

test('one colour per drawn zone, the lowest floor first, never green', () => {
  const { tma, ctr } = miengo();
  const notDrawn = { ...ctr, drawn: false, base_m: null, top_m: null };
  assert.deepEqual(zoneColourTokens([tma, notDrawn, ctr]), ['--info', null, '--destructive']);
  assert.ok(!(ZONE_COLOUR_TOKENS as readonly string[]).includes('--ok'));
  // A fifth zone repeats the first colour: its label still names it.
  const five = [0, 10, 20, 30, 40].map((b) => zone({ base_m: b }));
  assert.equal(zoneColourTokens(five)[4], ZONE_COLOUR_TOKENS[0]);
});

// --- The aircraft against the volumes ----------------------------------------------------

/** A track that crosses into the Miengo CTR's outline at 54 m, then climbs to 70 m. */
function crossing(): FlightColumns {
  const lat = [43.4382, 43.4382, 43.443, 43.443, 43.443, 43.4382];
  const lon = [-4.0302, -4.0302, -4.0302, -4.0302, -4.0302, -4.0302];
  const height = [0, 54, 54, 70, 54, 0];
  const n = lat.length;
  return {
    n,
    tMs: Array.from({ length: n }, (_, i) => i * 1000),
    lat,
    lon,
    height,
    pitch: new Array(n).fill(0),
    roll: new Array(n).fill(0),
    yaw: new Array(n).fill(0),
  };
}

test('the track is in a zone’s colour only while inside its outline AND between floor and top', () => {
  const { box, tma, ctr } = miengo();
  const c = crossing();
  const profile = heightProfile(c, null);
  const bands = zoneProfiles(c, [ctr, tma], box, profile, null).zones;
  const states = volumeStates(profile, bands);
  // Outside the outline at 54 m, inside it at 54 m (under the 60 m floor), at 70 m
  // (inside the CTR), back under the floor, and home again.
  assert.deepEqual([...states], [OUTSIDE, OUTSIDE, OUTSIDE, 0, OUTSIDE, OUTSIDE]);
});

test('the drawn track keeps the samples on both sides of every change of state', () => {
  const states = Int16Array.from([-1, -1, -1, 0, 0, -1, -1]);
  assert.deepEqual(withTransitions([0, 6], states), [0, 2, 3, 4, 5, 6]);
});

test('the pole is ticked at the floors of the zones over the point, lowest first', () => {
  const { tma, ctr } = miengo();
  // Inside the CTR's outline (north of its diagonal) and under the TMA.
  assert.deepEqual(poleTicks([tma, ctr], -4.0302, 43.443, 20), [
    { i: 1, floorM: 60 },
    { i: 0, floorM: 305 },
  ]);
  // South of the diagonal only the TMA is over the point.
  assert.deepEqual(poleTicks([tma, ctr], MIENGO.lon, MIENGO.lat, 20), [{ i: 0, floorM: 305 }]);
  // A zone from the ground has no floor to mark.
  assert.deepEqual(poleTicks([zone({ rings: tma.rings })], MIENGO.lon, MIENGO.lat, 20), []);
});
