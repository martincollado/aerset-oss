// SPDX-License-Identifier: AGPL-3.0-or-later
import { REPLAY_CONTRACT, readReplay } from './telemetry';

/**
 * `replay.v1`, READ — and read the way the API really serves it.
 *
 * The fixture below is the shape of `routes/replay.py`'s answer: the columnar
 * payload out of `decode_replay`, plus the `flight` header block, `events` and
 * `contract`, exactly as that route composes them. It is small — six samples —
 * because what is being pinned is the READING and never the format: the format
 * is `apps/api`'s and it is checked there, against a fixture the API's own hand
 * did not write (`test_wire_field_names.py`).
 *
 * **There is no `LLR1` decoder to test**, and that is the finding this file
 * carries: the wire is JSON and the stored blob is not, and the one place that
 * turns one into the other lives in the API. See the module's header.
 */
function payload(over: Record<string, unknown> = {}) {
  return {
    contract: REPLAY_CONTRACT,
    t_ms: [0, 1000, 2000, 3000, 4000, 5000],
    // The first two samples are (0, 0): the fixes before the GPS locked, which
    // both CSV parsers and `djilog` drop for the same reason.
    lat: [0, 0, 43.4623, 43.4625, 43.463, 43.4628],
    lon: [0, 0, -3.81, -3.8102, -3.8105, -3.8103],
    series: {
      height: [0, 1.2, 30.5, 61, 88.4, 40],
      battery: [null, 96, 94, 80, 61, 38],
      speed: [0, 1.1, 8.4, 12.2, 9, 2],
    },
    events: [
      { t_ms: 41000, kind: 'app_warn', severity: 'warning', code: 'GPSAtti', message: 'Modo ATTI' },
      { t_ms: 0, kind: 'flight_mode', severity: 'info', code: 'EngineStart', message: '' },
    ],
    flight: {
      id: 'f1',
      flown_on: '2026-06-11',
      start_time: '12:30',
      duration_min: 18,
      aircraft_name: 'Mini 3 Pro',
      aircraft_sn: 'SN-1',
      max_altitude_m: 118,
      max_distance_m: 412,
      travelled_m: 2140,
      max_speed_kmh: 44.1,
      home: { lat: 43.4623, lon: -3.81 },
      photo_count: 21,
      video_seconds: 300,
      firmware: '01.00.0500',
      app_version: '1.9.0',
    },
    ...over,
  };
}

describe('reading the black box', () => {
  it('takes the eight figures off the header block the API composes', () => {
    const replay = readReplay(payload());
    expect(replay?.figures).toEqual({
      durationMin: 18,
      maxAltitudeM: 118,
      maxDistanceM: 412,
      travelledM: 2140,
      maxSpeedKmh: 44.1,
      photoCount: 21,
      videoSeconds: 300,
      aircraftName: 'Mini 3 Pro',
    });
  });

  it('refuses a document that is not `replay.v1` instead of painting an empty flight', () => {
    // The route serves `{}` as its OpenAPI schema, so there is no generated type
    // to lean on and no contract guard upstream. This is the `/modelos` lesson:
    // fail where somebody can see it.
    expect(readReplay(payload({ contract: 'replay.v2' }))).toBeNull();
    expect(readReplay({ lat: [1], lon: [1] })).toBeNull();
    expect(readReplay(null)).toBeNull();
    expect(readReplay('LLR1')).toBeNull();
  });

  it('drops the samples taken before the GPS locked, and keeps the rest in order', () => {
    const replay = readReplay(payload());
    // Four positions and not six: (0, 0) is not a position, it is the fixes
    // before the lock — taken as good they send the trace to Null Island.
    expect(replay?.track).toHaveLength(4);
    expect(replay?.track[0]).toEqual({ lat: 43.4623, lon: -3.81 });
    expect(replay?.track[3]).toEqual({ lat: 43.4628, lon: -3.8103 });
  });

  it('reads the battery at the two ENDS of the flight and never its extremes', () => {
    // `null` at the first sample: the pack had not published yet. What is said
    // is «it left with this much and came back with this much», so the first and
    // the last READING win — a max/min would turn a glitch into a start.
    expect(readReplay(payload())?.battery).toEqual({ start: 96, end: 38 });
  });

  it('says «no consta» rather than zero when the aircraft publishes no battery', () => {
    const bare = payload({ series: { height: [0, 1] } });
    expect(readReplay(bare)?.battery).toBeNull();
  });

  it('sorts the timeline by its own clock, which the wire does not promise', () => {
    const replay = readReplay(payload());
    expect(replay?.events.map((event) => event.code)).toEqual(['EngineStart', 'GPSAtti']);
    // The three words the API's own CHECK admits, carried through untouched: a
    // screen that declared `warn` painted every warning grey (wave 55b).
    expect(replay?.events[1]?.severity).toBe('warning');
  });

  it('survives a flight that carries none of the figures', () => {
    // A row imported before migration 0109 has no `travelled_m` and no
    // `max_speed_kmh`, and the API computes those from the track for exactly
    // that case — so a `null` here means «this flight has no such figure».
    const thin = payload({ flight: { id: 'f1' }, series: {}, events: [], lat: [], lon: [] });
    const replay = readReplay(thin);
    expect(replay?.figures.travelledM).toBeNull();
    expect(replay?.figures.maxSpeedKmh).toBeNull();
    expect(replay?.track).toEqual([]);
    expect(replay?.events).toEqual([]);
  });

  it('drops a malformed event instead of crashing on the flight around it', () => {
    const messy = payload({ events: [{ kind: 'rth' }, 'nope', null, { t_ms: 5, kind: 'imu' }] });
    const replay = readReplay(messy);
    expect(replay?.events).toHaveLength(1);
    // A severity the wire did not carry defaults to the mildest word, never to
    // a fourth one the API's CHECK would not admit.
    expect(replay?.events[0]).toMatchObject({ tMs: 5, kind: 'imu', severity: 'info' });
  });
});
