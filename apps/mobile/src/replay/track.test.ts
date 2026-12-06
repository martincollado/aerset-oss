// SPDX-License-Identifier: AGPL-3.0-or-later
import { tileGrid } from '@/locations/tiles';
import type { TrackPoint } from './telemetry';
import { boundsOfTrack, downsample, TRACK_MAX_POINTS, trackPath } from './track';

function line(count: number): TrackPoint[] {
  return Array.from({ length: count }, (_, index) => ({
    lat: 43.46 + index * 0.0001,
    lon: -3.81 + index * 0.0001,
  }));
}

describe('the track as a picture', () => {
  it('leaves a short track exactly as it arrived', () => {
    const points = line(120);
    expect(downsample(points)).toEqual(points);
  });

  it('thins a real record to about one vertex per point of screen', () => {
    const kept = downsample(line(4323));
    expect(kept.length).toBeLessThanOrEqual(TRACK_MAX_POINTS + 1);
    expect(kept.length).toBeGreaterThan(TRACK_MAX_POINTS / 2);
  });

  it('KEEPS the last point whatever the stride lands on', () => {
    // Dropping it moves where the flight ended, and the end of a track is the
    // half a reader looks at — «did it come back».
    const points = line(4001);
    const kept = downsample(points);
    expect(kept[kept.length - 1]).toEqual(points[points.length - 1]);
    expect(kept[0]).toEqual(points[0]);
  });

  it('boxes the track from lat/lon, which is the OPPOSITE order of a stored ring', () => {
    const bounds = boundsOfTrack([
      { lat: 43.46, lon: -3.82 },
      { lat: 43.48, lon: -3.8 },
    ]);
    expect(bounds).toEqual({ west: -3.82, east: -3.8, south: 43.46, north: 43.48 });
  });

  it('has no box when there is not one usable position', () => {
    expect(boundsOfTrack([])).toBeNull();
  });

  it('draws an OPEN path, so two positions are a leg and not a surface', () => {
    const points: TrackPoint[] = [
      { lat: 43.46, lon: -3.82 },
      { lat: 43.48, lon: -3.8 },
    ];
    const bounds = boundsOfTrack(points);
    if (!bounds) throw new Error('the fixture has a box');
    const path = trackPath(points, tileGrid(bounds, { size: 300 }));
    expect(path).toMatch(/^M[\d.-]+ [\d.-]+ L/);
    // `ringPath` closes with `Z`; closing a flight would draw a leg home the
    // aircraft never flew.
    expect(path).not.toContain('Z');
  });

  it('has nothing to draw for a flight that never moved', () => {
    const points: TrackPoint[] = [{ lat: 43.46, lon: -3.82 }];
    const bounds = boundsOfTrack(points);
    if (!bounds) throw new Error('the fixture has a box');
    expect(trackPath(points, tileGrid(bounds, { size: 300, zoom: 15 }))).toBeNull();
  });
});
