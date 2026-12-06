// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import {
  AIRCRAFT_SCREEN_PX,
  absoluteAltitude,
  axisTicks,
  bandSide,
  decimateTrack,
  defaultCameraMode,
  demPixel,
  demTilesFor,
  type FlightColumns,
  followDistanceM,
  type GroundUnderTrack,
  heightOverGround,
  heightProfile,
  lerpAngle,
  limitOverGround,
  located,
  lowerIndex,
  metresPerPixel,
  nearestPoint,
  niceCeil,
  type ProfileZone,
  poseAt,
  profileAxisTop,
  referenceKind,
  sampleDem,
  smoothBearing,
  takeoffGround,
  takeoffIndex,
  terrariumMetres,
  timeTicks,
  toLocal,
  wrap180,
  zoneProfiles,
  zoomForCameraDistance,
} from './flight-view.ts';

/** A hand-made record: 0,1 s apart, flying east and climbing. */
function columns(n: number, extra: Partial<FlightColumns> = {}): FlightColumns {
  const tMs = Array.from({ length: n }, (_, i) => i * 100);
  return {
    n,
    tMs,
    lat: Array.from({ length: n }, () => 43.0),
    lon: Array.from({ length: n }, (_, i) => -3.0 + i * 1e-5),
    height: Array.from({ length: n }, (_, i) => i),
    pitch: Array.from({ length: n }, () => 0),
    roll: Array.from({ length: n }, () => 0),
    yaw: Array.from({ length: n }, () => 90),
    ...extra,
  };
}

// --- Time and interpolation --------------------------------------------------------

test('lowerIndex finds the sample at or before a moment, and clamps at both ends', () => {
  const t = [0, 100, 300, 600];
  assert.equal(lowerIndex(t, 4, -50), 0);
  assert.equal(lowerIndex(t, 4, 0), 0);
  assert.equal(lowerIndex(t, 4, 299), 1);
  assert.equal(lowerIndex(t, 4, 300), 2);
  // An uneven log: the search, not arithmetic, is what finds it.
  assert.equal(lowerIndex(t, 4, 599), 2);
  assert.equal(lowerIndex(t, 4, 5000), 3);
});

test('poseAt interpolates between the two samples around the cursor', () => {
  const c = columns(3);
  const p = poseAt(c, 150);
  assert.equal(p.index, 1);
  assert.ok(Math.abs(p.height - 1.5) < 1e-9);
  assert.ok(Math.abs(p.lon - (-3.0 + 1.5e-5)) < 1e-12);
  // At a sample it IS the sample.
  assert.equal(poseAt(c, 200).height, 2);
  // Past the end it stays on the last one.
  assert.equal(poseAt(c, 9999).height, 2);
});

test('the heading turns the SHORT way across north', () => {
  assert.equal(lerpAngle(170, -170, 0.5), 180);
  assert.equal(lerpAngle(-170, 170, 0.5), 180);
  assert.ok(Math.abs(lerpAngle(350, 10, 0.25) - -5) < 1e-9);
  const c = columns(2, { yaw: [179, -179] });
  assert.ok(Math.abs(Math.abs(poseAt(c, 50).yaw) - 180) < 1e-9);
});

test('a hole on one side takes the other side; a hole on both stays a hole', () => {
  const c = columns(3, { pitch: [Number.NaN, 4, Number.NaN] });
  assert.equal(poseAt(c, 50).pitch, 4);
  const blind = columns(2, { pitch: [Number.NaN, Number.NaN] });
  assert.ok(Number.isNaN(poseAt(blind, 50).pitch));
});

test('a sample before the GPS locked is not a position, and is never interpolated towards', () => {
  assert.equal(located(0, 0), false);
  assert.equal(located(Number.NaN, -3), false);
  assert.equal(located(0, -3), true);
  const c = columns(3, { lat: [0, 43, 43], lon: [0, -3, -3.0001] });
  assert.equal(takeoffIndex(c), 1);
  // Halfway between (0, 0) and the first fix: the fix, not the Gulf of Guinea.
  const p = poseAt(c, 50);
  assert.equal(p.lat, 43);
  assert.equal(p.lon, -3);
});

// --- The altitude reference ---------------------------------------------------------

test('the drawn relief is the reference, the API is the fallback, and both are compared', () => {
  const both = takeoffGround(312.4, 305.0);
  assert.deepEqual([both.metres, both.source], [312.4, 'drawn']);
  assert.ok(Math.abs((both.disagreementM ?? 0) - 7.4) < 1e-9);
  assert.deepEqual(takeoffGround(null, 305), { metres: 305, source: 'api', disagreementM: null });
  assert.deepEqual(takeoffGround(Number.NaN, null), {
    metres: 0,
    source: 'none',
    disagreementM: null,
  });
});

test('a sample is drawn at the take-off ground plus its height over the take-off', () => {
  const g = takeoffGround(300, null);
  assert.equal(absoluteAltitude(g, 0), 300);
  assert.equal(absoluteAltitude(g, 22.1), 322.1);
  // A missing height is drawn on the take-off's level, never at sea level.
  assert.equal(absoluteAltitude(g, Number.NaN), 300);
});

test('the height over the ground below is an estimate, and unknown without the relief there', () => {
  const g = takeoffGround(300, null);
  // Flying 40 m over the take-off, above a valley 25 m lower: 65 m over its floor.
  assert.equal(heightOverGround(g, 40, 275), 65);
  // Over a ridge 30 m higher than the take-off: 10 m.
  assert.equal(heightOverGround(g, 40, 330), 10);
  assert.equal(heightOverGround(g, 40, null), null);
});

test('toLocal is metres east and north', () => {
  const [x, y] = toLocal(43, -3, 43.001, -3);
  assert.ok(Math.abs(x) < 1e-9 && Math.abs(y - 111.19) < 0.1);
  const [ex] = toLocal(43, -3, 43, -2.999);
  assert.ok(Math.abs(ex - 81.3) < 0.2);
});

// --- Decimation ---------------------------------------------------------------------

test('decimation keeps the ends, drops a straight line and KEEPS a spike', () => {
  const n = 500;
  const height = Array.from({ length: n }, () => 30);
  height[250] = 80; // one second somebody opened this screen to find
  const c = columns(n, { height });
  const kept = decimateTrack(c, 2000, 0.5);
  assert.equal(kept[0], 0);
  assert.equal(kept[kept.length - 1], n - 1);
  assert.ok(kept.includes(250), 'the spike survives');
  assert.ok(kept.length < 10, `a straight line needs few vertices, got ${kept.length}`);
});

test('decimation skips the samples without a position', () => {
  const c = columns(6, { lat: [0, 0, 43, 43, 43, 43], lon: [0, 0, -3, -3.0001, -3.0002, -3.0003] });
  const kept = decimateTrack(c);
  assert.equal(kept[0], 2);
  assert.ok(!kept.includes(0) && !kept.includes(1));
});

test('decimation holds its budget on a long, wiggly record without recursing', () => {
  const n = 40_000;
  const c = columns(n, {
    lat: Array.from({ length: n }, (_, i) => 43 + Math.sin(i / 7) * 1e-4),
    height: Array.from({ length: n }, (_, i) => (i * 7) % 50),
  });
  const kept = decimateTrack(c, 1500, 0.5);
  assert.ok(kept.length <= 1500, `${kept.length}`);
  assert.equal(kept[kept.length - 1], n - 1);
});

// --- The camera ---------------------------------------------------------------------

test('the view opens still, on the overview, whatever the motion preference (#308)', () => {
  assert.equal(defaultCameraMode(), 'free');
});

test('the chasing camera turns smoothly, the short way, and converges', () => {
  let b = 170;
  b = smoothBearing(b, -170, 600, 600);
  // One time constant: ~63 % of the 20° turn, through 180 and not back through 0.
  assert.ok(Math.abs(turn180(b) - (170 + 20 * (1 - Math.exp(-1)))) < 1e-6, `${b}`);
  for (let i = 0; i < 50; i++) b = smoothBearing(b, -170, 100, 600);
  assert.ok(Math.abs(wrap180(b - -170)) < 0.1);
  // A heading nobody measured leaves the camera where it is.
  assert.equal(smoothBearing(42, Number.NaN, 100), 42);
});

/** 170 + 12,6 is 182,6, which `wrap180` writes −177,4: compare on the 0–360 circle. */
function turn180(b: number): number {
  return b < 0 ? b + 360 : b;
}

test('a click seeks the nearest vertex within reach, and nothing out of reach', () => {
  const pts = [10, 10, 100, 100, 104, 98];
  assert.equal(nearestPoint(pts, 103, 99), 2);
  assert.equal(nearestPoint(pts, 11, 12), 0);
  assert.equal(nearestPoint(pts, 500, 500), null);
});

test('the aircraft is kept at a constant screen size', () => {
  // At the equator, z0: the whole world across 512 px.
  assert.ok(Math.abs(metresPerPixel(0, 0) - 78271.5) < 1);
  const at18 = metresPerPixel(43, 18);
  assert.ok(at18 > 0.2 && at18 < 0.25);
  assert.ok(AIRCRAFT_SCREEN_PX * at18 < 12);
});

// --- The real record ------------------------------------------------------------------

test('on the reference record: the track decimates under budget and poses stay on it', () => {
  const raw = JSON.parse(
    readFileSync(new URL('../../fixtures/replay-sample.json', import.meta.url), 'utf-8'),
  );
  const s = raw.series;
  const num = (a: (number | null)[]) => a.map((v) => (typeof v === 'number' ? v : Number.NaN));
  const c: FlightColumns = {
    n: raw.t_ms.length,
    tMs: raw.t_ms,
    lat: num(raw.lat),
    lon: num(raw.lon),
    height: num(s.height),
    pitch: num(s.pitch),
    roll: num(s.roll),
    yaw: num(s.yaw),
  };
  const kept = decimateTrack(c);
  // 133 at the default tolerance when this was written (see DRAW_TOLERANCE_M).
  assert.ok(kept.length > 100 && kept.length <= 2000, `${kept.length} of ${c.n}`);
  // The highest sample (22,1 m) is a vertex of the drawn line.
  const top = Math.max(...(c.height as number[]).filter(Number.isFinite));
  assert.ok(kept.some((i) => c.height[i] === top));
  // Every pose between two samples stays between them in height.
  for (let t = 0; t < raw.t_ms[raw.t_ms.length - 1]; t += 1234) {
    const p = poseAt(c, t);
    const a = c.height[p.index];
    const b = c.height[Math.min(c.n - 1, p.index + 1)];
    assert.ok(p.height >= Math.min(a, b) - 1e-6 && p.height <= Math.max(a, b) + 1e-6);
  }
  // The `altitude` column is `height` minus a constant: the measurement the module
  // header rests on, pinned so a new reference record that breaks it is noticed.
  const alt = num(s.altitude);
  const offsets = new Set<string>();
  for (let i = 5; i < c.n; i++) offsets.add((alt[i] - (c.height[i] as number)).toFixed(2));
  assert.deepEqual([...offsets], ['-45.06']);
});

// --- The vertical profile (2026-09-24) --------------------------------------------

test('a published reference is placed over the ground, over the sea, or not at all', () => {
  for (const r of ['AGL', 'SFC', 'gnd ']) assert.equal(referenceKind(r), 'agl');
  for (const r of ['AMSL', 'MSL', 'ALT']) assert.equal(referenceKind(r), 'amsl');
  // A flight level is a pressure altitude and WGS84 an ellipsoid: neither is placed.
  for (const r of ['FL', 'STD', 'WGS84', '', null]) assert.equal(referenceKind(r), null);
});

test('terrarium decodes as Terrain Tiles documents it', () => {
  // metres = R·256 + G + B/256 − 32768
  assert.equal(terrariumMetres(128, 0, 0), 0);
  assert.equal(terrariumMetres(128, 18, 128), 18.5);
  assert.equal(terrariumMetres(127, 255, 0), -1);
});

test('the DEM pixel of a point, and the tiles a bilinear read of it needs', () => {
  // (0°, 0°) is the middle of the world at every zoom.
  const mid = demPixel(0, 0, 12);
  assert.equal(mid.x, 256 * 2 ** 11);
  assert.ok(Math.abs(mid.y - 256 * 2 ** 11) < 1e-6);
  // Miengo at z12: tile 2002/1498, from the OSM wiki slippy-map formula
  // (y = (1 − ln(tan φ + sec φ)/π)/2 · 2^z), written differently from `demPixel`.
  const p = demPixel(-4.0302, 43.4382, 12);
  assert.equal(Math.floor(p.x / 256), 2002);
  assert.equal(Math.floor(p.y / 256), 1498);
  const keys = demTilesFor([{ lon: -4.0302, lat: 43.4382 }], 12);
  assert.ok(keys.includes('12/2002/1498'));
  assert.ok(keys.length >= 1 && keys.length <= 4);
  // A sample without a position (the (0, 0) before the fix) asks for nothing.
  assert.deepEqual(demTilesFor([{ lon: 0, lat: 0 }], 12), []);
});

test('the bilinear read weighs the four pixels, and a hole makes it null', () => {
  const plane = (ix: number, iy: number) => ix * 10 + iy;
  // Halfway between pixel centres 0 and 1 on both axes.
  assert.equal(sampleDem(1, 1, plane), 5.5);
  // At a pixel centre it IS the pixel.
  assert.equal(sampleDem(3.5, 2.5, plane), 32);
  assert.equal(
    sampleDem(1, 1, (ix) => (ix === 1 ? null : 0)),
    null,
  );
});

/** A flight of 10 samples, 1 s apart, walking east across x = 0.5 at 40 m over take-off. */
function crossing(extra: Partial<FlightColumns> = {}): FlightColumns {
  const n = 10;
  return {
    n,
    tMs: Array.from({ length: n }, (_, i) => i * 1000),
    lat: Array.from({ length: n }, () => 0.5),
    lon: Array.from({ length: n }, (_, i) => 0.05 + i * 0.1),
    height: Array.from({ length: n }, () => 40),
    pitch: Array.from({ length: n }, () => 0),
    roll: Array.from({ length: n }, () => 0),
    yaw: Array.from({ length: n }, () => 90),
    ...extra,
  };
}

const BOX = { west: 0, south: 0, east: 1, north: 1 };

/** The east half of the box, a CTR from 60 m AGL to 305 m AGL. */
function ctrEast(over: Partial<ProfileZone> = {}): ProfileZone {
  return {
    drawn: true,
    rings: [
      [
        [0.5, 0],
        [1, 0],
        [1, 1],
        [0.5, 1],
        [0.5, 0],
      ],
    ],
    lower_m: 60,
    lower_reference: 'AGL',
    upper_m: 305,
    upper_reference: 'AGL',
    terrain_m: null,
    ...over,
  };
}

test('the height over the ground under the aircraft, and the take-off fallback', () => {
  const c = crossing();
  const ground: GroundUnderTrack = {
    takeoffM: 18,
    // The ground falls 2 m a sample: the aircraft ends 18 m further from it.
    belowM: Float32Array.from({ length: c.n }, (_, i) => 18 - 2 * i),
  };
  const p = heightProfile(c, ground);
  assert.equal(p.reference, 'ground');
  assert.equal(p.metres[0], 40);
  assert.equal(p.metres[9], 58);
  assert.equal(p.maxShiftM, 18);
  // No relief: the height over take-off, said as such.
  const flat = heightProfile(c, null);
  assert.equal(flat.reference, 'takeoff');
  assert.equal(flat.metres[9], 40);
  // One located sample without relief makes the whole profile fall back, never a mix.
  const holed = { ...ground, belowM: Float32Array.from(ground.belowM) };
  holed.belowM[4] = Number.NaN;
  assert.equal(heightProfile(c, holed).reference, 'takeoff');
});

test("an AMSL limit is placed with the ground under the aircraft, or the zone's terrain", () => {
  assert.equal(limitOverGround(60, 'AGL', 500, null), 60);
  assert.equal(limitOverGround(1372, 'AMSL', 372, 400), 1000);
  // Without the relief, the terrain figure the API placed the zone with.
  assert.equal(limitOverGround(1372, 'AMSL', null, 400), 972);
  assert.equal(limitOverGround(1372, 'AMSL', null, null), null);
  assert.equal(limitOverGround(95, 'FL', 0, 0), null);
  assert.equal(limitOverGround(null, 'AGL', 0, 0), null);
  assert.equal(bandSide(40, 60, 305), 'below');
  assert.equal(bandSide(60, 60, 305), 'within');
  assert.equal(bandSide(400, 60, 305), 'above');
});

test('a stretch is the run of samples inside the outline, below the band', () => {
  const c = crossing();
  const { zones, outsideSquare } = zoneProfiles(c, [ctrEast()], BOX, heightProfile(c, null), null);
  assert.equal(outsideSquare.length, 0);
  assert.equal(zones.length, 1);
  const [s] = zones[0].stretches;
  // Samples 5..9 are east of x = 0.5.
  assert.equal(zones[0].stretches.length, 1);
  assert.equal(s.from, 5);
  assert.equal(s.to, 9);
  assert.equal(s.tFromMs, 5000);
  assert.equal(s.tToMs, 9000);
  assert.deepEqual(s.sides, ['below']);
  assert.equal(s.maxM, 40);
  assert.equal(s.withinMs, 0);
  assert.equal(s.closestM, 20);
  // The band is painted only inside the stretch.
  assert.ok(Number.isNaN(zones[0].lowerM[4]));
  assert.equal(zones[0].lowerM[5], 60);
  assert.equal(zones[0].upperM[9], 305);
});

test('climbing into the band counts the time at its height, and leaving splits stretches', () => {
  // Out and back: inside for 5..7, outside for 8, inside again for 9.
  const lon = [0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.45, 0.85];
  const height = [0, 10, 20, 30, 40, 50, 70, 80, 80, 80];
  const c = crossing({ lon, height });
  const [zp] = zoneProfiles(c, [ctrEast()], BOX, heightProfile(c, null), null).zones;
  assert.equal(zp.stretches.length, 2);
  const [first, second] = zp.stretches;
  assert.deepEqual([first.from, first.to], [5, 7]);
  assert.deepEqual(first.sides, ['below', 'within']);
  assert.equal(first.withinMs, 2000);
  assert.equal(first.maxM, 80);
  assert.equal(first.closestM, 10);
  assert.deepEqual([second.from, second.to], [9, 9]);
});

test('a sample outside the square is UNKNOWN, never outside the zone', () => {
  const lon = [0.5, 0.6, 1.4, 1.5, 0.7];
  const c = crossing({
    n: 5,
    lon,
    tMs: [0, 1000, 2000, 3000, 4000],
    lat: [0.5, 0.5, 0.5, 0.5, 0.5],
  });
  const { zones, outsideSquare } = zoneProfiles(c, [ctrEast()], BOX, heightProfile(c, null), null);
  assert.deepEqual(outsideSquare, [{ from: 2, to: 3 }]);
  // The stretch breaks at the square's edge instead of spanning the unknown.
  assert.deepEqual(
    zones[0].stretches.map((s) => [s.from, s.to]),
    [
      [0, 1],
      [4, 4],
    ],
  );
});

test('a zone that is not drawn is not profiled, and a flight level is not placed', () => {
  const c = crossing();
  const p = heightProfile(c, null);
  assert.equal(zoneProfiles(c, [ctrEast({ drawn: false })], BOX, p, null).zones.length, 0);
  const [fl] = zoneProfiles(c, [ctrEast({ upper_reference: 'FL' })], BOX, p, null).zones;
  assert.equal(fl.stretches.length, 0);
});

test('the axis keeps the 120 m line and the flight with room above it', () => {
  // A 22 m hover still gets the 120 m line on the axis.
  assert.equal(profileAxisTop(22), 150);
  assert.equal(profileAxisTop(66), 150);
  // A 400 m flight gets 20 % above it, rounded to a step a person reads.
  assert.equal(profileAxisTop(400), 500);
  assert.equal(profileAxisTop(Number.NaN), 150);
  assert.equal(niceCeil(144), 150);
  assert.equal(niceCeil(481), 500);
  assert.deepEqual(axisTicks(150), [0, 50, 100, 150]);
  assert.deepEqual(axisTicks(500), [0, 200, 400]);
  // The reference flight is 7 min 12 s: minute ticks, never more than eight.
  const ticks = timeTicks(432_200);
  assert.equal(ticks[1], 60_000);
  assert.ok(ticks.length <= 8);
});

test('the chasing camera clears the blocks: far enough along its view to fly above them', () => {
  // Aircraft at 54 m, blocks up to 600 m, 60 m of margin, pitch 60°: the camera
  // is (660 − 54) / cos 60° = 1.212 m away, and its altitude is exactly 660 m.
  const d = followDistanceM(54, 660, 60, 300);
  assert.ok(Math.abs(d - 1212) < 1e-6, String(d));
  assert.ok(Math.abs(54 + d * Math.cos(Math.PI / 3) - 660) < 1e-6);
  // Already above: the minimum distance.
  assert.equal(followDistanceM(700, 660, 60, 300), 300);
  // The zoom that puts it there, back through the pixel size.
  const z = zoomForCameraDistance(d, 43.44, 840);
  assert.ok(Math.abs(840 * metresPerPixel(43.44, z) - d) < 1e-6);
});
