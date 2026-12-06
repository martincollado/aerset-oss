// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import {
  bearing,
  boundsOf,
  destination,
  distanceM,
  dropAnchors,
  frameFor,
  gimbalCone,
  gimbalReachM,
  groundSlab,
  ribbonSlab,
} from './geo.ts';

/**
 * The trigonometry the replay leans on, pinned where it decides something.
 *
 * `geo.ts` imports NOTHING, which is what lets `node --test` execute it — the
 * same property that makes `lib/hosts.ts` and `packages/numbers` testable here.
 *
 * What is pinned is not «the maths works»: it is the two places where getting it
 * wrong is invisible on screen. A `[lat, lon]` handed to MapLibre where it wants
 * `[lon, lat]` draws a track in the Indian Ocean and reports nothing; and a
 * camera looking at the horizon with an unclamped tangent throws its cone to the
 * next province, which reads as a bug in the log rather than in the drawing.
 */

// Santander's cathedral and the Faro de Cabo Mayor: two real points, about four
// kilometres apart, so a sign error or a swapped pair is off by an order of
// magnitude rather than by a rounding.
const CATHEDRAL = { lat: 43.4623, lon: -3.8047 };
const LIGHTHOUSE = { lat: 43.4903, lon: -3.7912 };

describe('distance', () => {
  test('two known points come out about 3,3 km apart', () => {
    const metres = distanceM(CATHEDRAL.lat, CATHEDRAL.lon, LIGHTHOUSE.lat, LIGHTHOUSE.lon);
    assert.ok(metres > 3000 && metres < 3700, `got ${metres}`);
  });

  test('a point to itself is zero', () => {
    assert.equal(distanceM(CATHEDRAL.lat, CATHEDRAL.lon, CATHEDRAL.lat, CATHEDRAL.lon), 0);
  });
});

describe('destination writes [lon, lat] and never the other way round', () => {
  test('a hundred metres north moves the LATITUDE', () => {
    const [lon, lat] = destination(CATHEDRAL.lat, CATHEDRAL.lon, 0, 100);
    assert.ok(lat > CATHEDRAL.lat, 'going north must raise the latitude');
    assert.ok(Math.abs(lon - CATHEDRAL.lon) < 1e-6, 'going north must not move the longitude');
    // And the pair is in GeoJSON order: longitude is the negative one here.
    assert.ok(lon < 0 && lat > 0);
  });

  test('going out and coming back lands where it started', () => {
    const [lon, lat] = destination(CATHEDRAL.lat, CATHEDRAL.lon, 137, 500);
    const back = distanceM(lat, lon, CATHEDRAL.lat, CATHEDRAL.lon);
    assert.ok(Math.abs(back - 500) < 1, `got ${back}`);
  });
});

describe('bearing', () => {
  test('the lighthouse is roughly north of the cathedral', () => {
    const course = bearing(CATHEDRAL.lat, CATHEDRAL.lon, LIGHTHOUSE.lat, LIGHTHOUSE.lon);
    assert.ok(course < 45 || course > 315, `got ${course}`);
  });
});

describe('the gimbal cone is clamped where the tangent blows up', () => {
  test('straight down at 100 m reaches about zero', () => {
    assert.ok(gimbalReachM(100, -90) < 1);
  });

  test('45° down at 100 m reaches about 100 m', () => {
    assert.ok(Math.abs(gimbalReachM(100, -45) - 100) < 1);
  });

  test('at the horizon it is CAPPED and not infinite', () => {
    // Unclamped this is `100 / tan(0)`, i.e. Infinity, and the polygon would
    // land in another province.
    assert.equal(gimbalReachM(100, 0), 600);
    assert.equal(gimbalReachM(100, -1), 600);
  });

  test('on the ground it is capped too, because there is no intersection', () => {
    assert.equal(gimbalReachM(0, -45), 600);
    assert.equal(gimbalReachM(Number.NaN, -45), 600);
  });

  test('the cone closes and has an arc rather than a corner', () => {
    const ring = gimbalCone(CATHEDRAL.lat, CATHEDRAL.lon, 100, 90, -45);
    assert.equal(ring.length, 9, 'aircraft + seven rays + the closing point');
    assert.deepEqual(ring[0], ring[ring.length - 1], 'a polygon ring must close');
    // Seven rays over a 70° field: the far edge is an arc, so no two of them
    // land on the same point.
    const far = new Set(ring.slice(1, 8).map((p) => p.join(',')));
    assert.equal(far.size, 7);
  });
});

describe('bounds', () => {
  test('a track with holes still frames what it has', () => {
    const box = boundsOf([43.1, Number.NaN, 43.3], [-3.2, Number.NaN, -3.0]);
    assert.deepEqual(box, [
      [-3.2, 43.1],
      [-3.0, 43.3],
    ]);
  });

  test('a track with nothing in it frames nothing', () => {
    assert.equal(boundsOf([Number.NaN], [Number.NaN]), null);
  });
});

/**
 * The three shapes of the flight (#254), pinned where getting them wrong is
 * INVISIBLE rather than wrong-looking.
 *
 * All three are `fill-extrusion`, which extrudes a 2D footprint: a footprint
 * with no area draws nothing at all, with no error anywhere, and that is
 * precisely the state 84 % of the reference flight's segments are in — the
 * aircraft hovers, so its median decimated segment is seven centimetres long.
 * Every assertion below is about a segment that short.
 */

/** Two points seven centimetres apart, which is the MEDIAN of the reference
 *  flight and therefore the case that has to work. */
const HOVER_A: [number, number] = [-3.16, 43.128];
const HOVER_B: [number, number] = destination(43.128, -3.16, 71, 0.07);
/** Two points eight metres apart, which is its ninetieth percentile. */
const TRANSIT_B: [number, number] = destination(43.128, -3.16, 90, 8);

const RIBBON = { widthM: 2, thicknessM: 0.8, minLengthM: 2.5 };

/** The longest side of a slab's ring, in metres. */
function longestSide(ring: [number, number][]): number {
  let most = 0;
  for (let i = 1; i < ring.length; i++) {
    const span = distanceM(ring[i - 1][1], ring[i - 1][0], ring[i][1], ring[i][0]);
    if (span > most) most = span;
  }
  return most;
}

describe('the ribbon flies at the height of the flight', () => {
  test('the slab is a BAND under the flight height, not a wall from the ground', () => {
    const slab = ribbonSlab(HOVER_A, TRANSIT_B, 22, RIBBON, 0);
    assert.equal(slab.top, 22);
    assert.ok(Math.abs(slab.base - 21.2) < 1e-9, `got ${slab.base}`);
    // The whole point of the shape: a fixed thickness that FOLLOWS the flight.
    assert.ok(Math.abs(slab.top - slab.base - RIBBON.thicknessM) < 1e-9);
  });

  test('base is never at or above top, not even for a flight on the ground', () => {
    // `fill-extrusion` draws nothing for base >= height and says nothing about
    // it, and a log's first samples are legitimately at zero.
    for (const height of [0, 0.1, Number.NaN]) {
      const slab = ribbonSlab(HOVER_A, TRANSIT_B, height, RIBBON, 0);
      assert.ok(slab.top > slab.base, `top ${slab.top} base ${slab.base} for ${height}`);
      assert.ok(slab.base >= 0, `a base below the ground for ${height}`);
    }
  });

  test('a seven-centimetre segment still has AREA', () => {
    const slab = ribbonSlab(HOVER_A, HOVER_B, 15, RIBBON, 0);
    const along = longestSide(slab.ring);
    // Buffered sideways alone this ring would be a line: zero area, no shape.
    assert.ok(along >= RIBBON.minLengthM - 0.01, `got ${along}`);
    assert.ok(along <= RIBBON.minLengthM + 0.01, `got ${along}`);
  });

  test('a segment shorter than the ribbon is wide CARRIES the course in', () => {
    // A bearing between two points seven centimetres apart is noise: it swings
    // through the whole compass over a hover and the slabs come out a starburst.
    assert.equal(ribbonSlab(HOVER_A, HOVER_B, 15, RIBBON, 137).course, 137);
    // A segment that is long enough says which way it points for itself.
    const moving = ribbonSlab(HOVER_A, TRANSIT_B, 15, RIBBON, 137);
    assert.ok(Math.abs(moving.course - 90) < 1, `got ${moving.course}`);
  });

  test('the ring closes, which MapLibre does not do for you', () => {
    const slab = ribbonSlab(HOVER_A, TRANSIT_B, 15, RIBBON, 0);
    assert.equal(slab.ring.length, 5);
    assert.deepEqual(slab.ring[0], slab.ring[4]);
  });
});

describe('the curtain and the drop lines run from the ground', () => {
  test('the base is the ground and the top is the flight', () => {
    const slab = groundSlab(HOVER_A, TRANSIT_B, 22, 4, 2.5, 0);
    assert.equal(slab.base, 0);
    assert.equal(slab.top, 22);
  });

  test('a flight on the ground still draws something', () => {
    assert.ok(groundSlab(HOVER_A, TRANSIT_B, 0, 4, 2.5, 0).top >= 1);
  });

  test('a drop line is built from ONE point and still has area', () => {
    // The drop line is raised over the segment's far end, so both ends are the
    // same coordinate — the degenerate case, on purpose.
    const slab = groundSlab(HOVER_B, HOVER_B, 22, 0.6, 0.6, 0);
    assert.ok(longestSide(slab.ring) > 0.5, 'a drop line with no footprint');
  });
});

describe('the drop lines are picked by TIME and by DISTANCE, never by one', () => {
  // A hover: sixty samples a second apart on the same spot, then a transit.
  const hover: [number, number][] = Array.from({ length: 60 }, () => HOVER_A);
  const away: [number, number][] = Array.from({ length: 20 }, (_, k) =>
    destination(43.128, -3.16, 90, 10 * (k + 1)),
  );
  const ends = [...hover, ...away];
  const times = ends.map((_, k) => k * 1000);

  test('sixty seconds of hovering contribute exactly ONE line', () => {
    const picked = dropAnchors(ends, times, 5000, 5);
    const overTheHover = picked.filter((at) => at < hover.length);
    assert.equal(overTheHover.length, 1, `got ${overTheHover.length}`);
    assert.equal(overTheHover[0], 0, 'the first segment is always taken');
  });

  test('a transit contributes one every window', () => {
    const picked = dropAnchors(ends, times, 5000, 5);
    const overTheTransit = picked.filter((at) => at >= hover.length);
    // Twenty seconds of transit at one sample a second, five seconds apart.
    assert.equal(overTheTransit.length, 4, `got ${overTheTransit.length}`);
  });

  test('time alone would stack twelve lines on the hover', () => {
    // The probe: with the ground condition off, the rule this function exists
    // for stops working. If this ever equals 1 the test above proves nothing.
    const naive = dropAnchors(ends, times, 5000, 0).filter((at) => at < hover.length);
    assert.ok(naive.length > 10, `got ${naive.length}`);
  });

  test('a hole in the track is skipped rather than drawn at zero', () => {
    const holes: [number, number][] = [[Number.NaN, Number.NaN], HOVER_A, TRANSIT_B];
    assert.deepEqual(dropAnchors(holes, [0, 1000, 60000], 5000, 5), [1, 2]);
  });
});

describe('the frame is arithmetic and not a guess', () => {
  // The reference flight of #254: 132 m across and 45 m deep, on a canvas the
  // studio really gives this island.
  const FLIGHT: [[number, number], [number, number]] = [
    [-3.16023717870888, 43.127826651095944],
    [-3.1586101621555382, 43.12823445570377],
  ];

  test('the box really is the 132 x 45 m this file keeps citing', () => {
    const [[west, south], [east, north]] = FLIGHT;
    assert.ok(Math.abs(distanceM(south, west, south, east) - 132) < 2);
    assert.ok(Math.abs(distanceM(south, west, north, west) - 45) < 2);
  });

  test('the same box on the same canvas always gives the same zoom', () => {
    // Which is the whole reason this is not `fitBounds`: that one answered
    // 15,54 and 17,50 for these very arguments on consecutive loads.
    const first = frameFor(FLIGHT, 1180, 360, 48, 22);
    const second = frameFor(FLIGHT, 1180, 360, 48, 22);
    assert.deepEqual(first, second);
    // 45 m over 264 usable pixels is the tighter axis: 0,17 m/px, i.e. z19,35,
    // less half a step for the tilt.
    assert.ok(Math.abs(first.zoom - 18.85) < 0.05, `got ${first.zoom}`);
  });

  test('the ceiling is what decides for a small flight, and it is honoured', () => {
    assert.equal(frameFor(FLIGHT, 1180, 360, 48, 17.5).zoom, 17.5);
  });

  test('a wider flight zooms OUT below the ceiling', () => {
    const wide: [[number, number], [number, number]] = [
      [-3.2, 43.1],
      [-3.1, 43.13],
    ];
    assert.ok(frameFor(wide, 1180, 360, 48, 17.5).zoom < 17.5);
  });

  test('the centre is the middle of the box', () => {
    const { center } = frameFor(FLIGHT, 1180, 360, 48, 17.5);
    assert.ok(Math.abs(center[0] - -3.1594236704) < 1e-6, `got ${center[0]}`);
    assert.ok(Math.abs(center[1] - 43.1280305534) < 1e-6, `got ${center[1]}`);
  });

  test('a flight that never moved takes the ceiling instead of an infinity', () => {
    // `132 / 0` is Infinity and `log2` of it is Infinity: a camera at that zoom
    // renders nothing at all, with no error.
    const still: [[number, number], [number, number]] = [
      [-3.16, 43.128],
      [-3.16, 43.128],
    ];
    assert.equal(frameFor(still, 1180, 360, 48, 17.5).zoom, 17.5);
  });

  test('a canvas smaller than its own padding does not produce a negative zoom', () => {
    const tiny = frameFor(FLIGHT, 40, 20, 48, 17.5);
    assert.ok(Number.isFinite(tiny.zoom) && tiny.zoom >= 1, `got ${tiny.zoom}`);
  });
});
