// SPDX-License-Identifier: AGPL-3.0-or-later
import { distanceKm, formatDistance, NEAR_RADIUS_KM, nearParam } from './near';

/**
 * WHAT IS NEAR THIS PHONE, and what is LEFT of it here.
 *
 * The box and the sort are gone: `GET /v1/public/spots` takes
 * `near=<lat>,<lon>&radius_km=<n>` since contract 1.9.0, measures with PostGIS
 * and orders by distance, so the two properties this file used to pin — that the
 * box was wide enough east–west at 43° N, and that the order beat the API's
 * rating order — are now the route's and are asserted in
 * `apps/api/tests/test_spots_near.py`.
 *
 * What is asserted here is what the phone still does: the shape of the `near`
 * parameter, the haversine the RECORDER measures a walked leg with, and how a
 * distance is printed for a reader.
 *
 * The anchors are unchanged: the four spots the local database really holds
 * around Santander and the coordinate the simulator is set to.
 */
const HERE = { lat: 43.4623, lon: -3.81 };

describe('what is asked for', () => {
  it('spells the point as the route reads it: lat first, comma, lon', () => {
    // `lon,lat` is the mistake every geospatial API makes somebody make once, and
    // it fails by answering the WRONG spots rather than by erroring — which is why
    // the separator and the order live in one function.
    expect(nearParam(HERE)).toBe('43.4623,-3.81');
  });

  it('asks for a radius the edge will accept, and not for its ceiling', () => {
    // `MAX_RADIO_KM` is 150 and a bigger value is the edge's 422. Fifty is what
    // this screen has always drawn its box around, and it is deliberately not
    // raised now that the route could take three times as much.
    expect(NEAR_RADIUS_KM).toBeLessThanOrEqual(150);
    expect(NEAR_RADIUS_KM).toBe(50);
  });
});

describe('the distance', () => {
  it('is zero at the point itself', () => {
    expect(distanceKm(HERE, HERE)).toBeCloseTo(0, 6);
  });

  it('measures Mirador de Liencres and Faro del Caballo, the two real ones', () => {
    // Both are rows of the local database; the figures are the great circle from
    // the simulator's coordinate, which is what the card prints.
    expect(distanceKm(HERE, { lat: 43.4374, lon: -3.9682 })).toBeCloseTo(13.067, 3);
    expect(distanceKm(HERE, { lat: 43.4622, lon: -3.4489 })).toBeCloseTo(29.144, 3);
  });

  it('is symmetric', () => {
    const there = { lat: 43.4374, lon: -3.9682 };
    expect(distanceKm(HERE, there)).toBeCloseTo(distanceKm(there, HERE), 9);
  });
});

describe('the distance as it is printed', () => {
  it('is metres under a kilometre, so somebody can decide to walk', () => {
    expect(formatDistance(0.34, 'es', { kmShort: 'km', metresShort: 'm' })).toBe('340 m');
    expect(formatDistance(0.34, 'en', { kmShort: 'km', metresShort: 'm' })).toBe('340 m');
  });

  it('is kilometres with ONE decimal above it, the register the aerodromes use', () => {
    expect(formatDistance(13.4823, 'es', { kmShort: 'km', metresShort: 'm' })).toBe('13,5 km');
    expect(formatDistance(13.4823, 'en', { kmShort: 'km', metresShort: 'm' })).toBe('13.5 km');
  });

  it('follows the reader language, because a distance IS a quantity somebody reads', () => {
    // The written exception is the COORDINATE, four lines further down the card.
    expect(formatDistance(12345.6, 'es', { kmShort: 'km', metresShort: 'm' })).toBe('12.345,6 km');
    expect(formatDistance(12345.6, 'en', { kmShort: 'km', metresShort: 'm' })).toBe('12,345.6 km');
  });

  it('leaves a four-digit figure ungrouped in Spanish, which is CLDR and not a bug', () => {
    // `minimumGroupingDigits` is 2 for `es`, so `1234` is written without a dot and
    // `12345` with one. Pinned because it looks like a missing separator and is not:
    // reaching for a hand-written grouper here would be a second convention.
    expect(formatDistance(1234.5, 'es', { kmShort: 'km', metresShort: 'm' })).toBe('1234,5 km');
    expect(formatDistance(1234.5, 'en', { kmShort: 'km', metresShort: 'm' })).toBe('1,234.5 km');
  });

  it('keeps the decimal on a round figure instead of dropping it', () => {
    expect(formatDistance(2, 'es', { kmShort: 'km', metresShort: 'm' })).toBe('2,0 km');
  });
});
