// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  addFix,
  ageOf,
  canUpload,
  currentAccuracyM,
  elapsedMs,
  formatElapsed,
  foundWalk,
  type Holder,
  idleMs,
  isAcceptableFix,
  isStale,
  isWalk,
  MIN_POINTS,
  ownership,
  pauseWalk,
  type RecordedPoint,
  recovered,
  resumeWalk,
  STALE_AFTER_MS,
  startWalk,
  stopWalk,
  toBody,
  type Walk,
  type WalkOwner,
  walkDistanceM,
} from './model';

/**
 * THE WALK, accumulated — the pure half of the recorder.
 *
 * What this file is FOR, beyond «it adds up»: that a fix the operating system can
 * really hand over and the API would really refuse is dropped as it ARRIVES and
 * not at upload time; that a pause does not bill the metres of the drive between
 * two legs; that the elapsed time is the time spent walking and not the wall
 * clock; and that a walk found on disk after a kill comes back paused at its last
 * fix instead of billing the night the phone spent switched off.
 */

/** Liencres, and a step of ~11 m east. Real coordinates, so the metres are real. */
const START = { lat: 43.4374, lon: -3.9682 };

function fix(over: Partial<RecordedPoint> = {}): RecordedPoint {
  return {
    lat: START.lat,
    lon: START.lon,
    ele_m: 42,
    at: '2026-09-10T08:00:00.000Z',
    accuracy_m: 4,
    ...over,
  };
}

function walkAt(at = '2026-09-10T08:00:00.000Z'): Walk {
  return startWalk({ spotId: 'sp-1', spotSlug: 'mirador-de-liencres', spotName: 'Mirador', at });
}

describe('a fix the API would refuse', () => {
  it('takes an ordinary one', () => {
    expect(isAcceptableFix(fix())).toBe(true);
  });

  it('drops the null island, which a cold provider on Android really emits', () => {
    expect(isAcceptableFix(fix({ lat: 0, lon: 0 }))).toBe(false);
    // A real zero on one axis is a real place, and the Gulf of Guinea is not it.
    expect(isAcceptableFix(fix({ lat: 0, lon: -3.9682 }))).toBe(true);
  });

  it('drops coordinates out of range and instants that are not instants', () => {
    expect(isAcceptableFix(fix({ lat: 91 }))).toBe(false);
    expect(isAcceptableFix(fix({ lon: -181 }))).toBe(false);
    expect(isAcceptableFix(fix({ lat: Number.NaN }))).toBe(false);
    expect(isAcceptableFix(fix({ at: 'ayer por la tarde' }))).toBe(false);
  });

  it('keeps a fix whose accuracy is terrible, because the API is the one authority', () => {
    // It answers `dropped_low_accuracy`; a second threshold here would disagree
    // with it in silence.
    expect(isAcceptableFix(fix({ accuracy_m: 300 }))).toBe(true);
    expect(isAcceptableFix(fix({ accuracy_m: null }))).toBe(true);
  });
});

describe('accumulating', () => {
  it('files every fix, and thins NOTHING', () => {
    let walk = walkAt();
    for (let index = 0; index < 50; index += 1) {
      walk = addFix(walk, fix({ at: new Date(Date.UTC(2026, 8, 10, 8, 0, index)).toISOString() }));
    }
    expect(walk.points).toHaveLength(50);
  });

  it('refuses an instant that does not move forward, so the body stays monotonic', () => {
    let walk = walkAt();
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:10.000Z' }));
    // A clock that resynced mid-walk, and a duplicate of the same millisecond.
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:05.000Z' }));
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:10.000Z' }));
    expect(walk.points).toHaveLength(1);
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:11.000Z' }));
    expect(walk.points).toHaveLength(2);
  });

  it('discards a fix that arrives while paused', () => {
    let walk = walkAt();
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:01.000Z' }));
    walk = pauseWalk(walk, '2026-09-10T08:00:02.000Z');
    // The platform keeps delivering for a moment after the radio is told to stop.
    const after = addFix(walk, fix({ at: '2026-09-10T08:00:03.000Z' }));
    expect(after).toBe(walk);
    expect(after.points).toHaveLength(1);
  });
});

describe('the distance', () => {
  it('sums the great circle between consecutive fixes', () => {
    let walk = walkAt();
    // Three points 0,001° of latitude apart: 111,2 m each on this sphere.
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:01.000Z', lat: 43.437 }));
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:02.000Z', lat: 43.438 }));
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:03.000Z', lat: 43.439 }));
    expect(walkDistanceM(walk)).toBeCloseTo(222.4, 0);
  });

  it('does NOT bill the jump across a pause', () => {
    let walk = walkAt();
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:01.000Z', lat: 43.437 }));
    walk = pauseWalk(walk, '2026-09-10T08:00:02.000Z');
    // Ten minutes and eleven kilometres later — the drive to the trailhead.
    walk = resumeWalk(walk, '2026-09-10T08:10:00.000Z');
    walk = addFix(walk, fix({ at: '2026-09-10T08:10:01.000Z', lat: 43.537 }));
    walk = addFix(walk, fix({ at: '2026-09-10T08:10:02.000Z', lat: 43.538 }));
    // The second leg's own 111 m, and not the 11 km of the drive.
    expect(walkDistanceM(walk)).toBeCloseTo(111.2, 0);
    expect(walk.points.map((point) => point.segment)).toEqual([0, 1, 1]);
  });

  it('is zero for a walk with one fix', () => {
    const walk = addFix(walkAt(), fix({ at: '2026-09-10T08:00:01.000Z' }));
    expect(walkDistanceM(walk)).toBe(0);
  });
});

describe('the elapsed time', () => {
  it('is the wall clock MINUS the pauses', () => {
    let walk = walkAt('2026-09-10T08:00:00.000Z');
    walk = pauseWalk(walk, '2026-09-10T08:05:00.000Z');
    walk = resumeWalk(walk, '2026-09-10T08:20:00.000Z');
    // Five minutes walked, fifteen paused, and one more minute walking.
    expect(elapsedMs(walk, '2026-09-10T08:21:00.000Z')).toBe(6 * 60 * 1000);
    walk = stopWalk(walk, '2026-09-10T08:21:00.000Z');
    // Once stopped it stops, whatever `now` says afterwards.
    expect(elapsedMs(walk, '2026-09-10T09:00:00.000Z')).toBe(6 * 60 * 1000);
  });

  it('does not run while paused', () => {
    let walk = walkAt('2026-09-10T08:00:00.000Z');
    walk = pauseWalk(walk, '2026-09-10T08:05:00.000Z');
    expect(elapsedMs(walk, '2026-09-10T08:40:00.000Z')).toBe(5 * 60 * 1000);
  });

  it('banks nothing for a clock that moved backwards', () => {
    const walk = pauseWalk(walkAt('2026-09-10T08:00:00.000Z'), '2026-09-10T07:59:00.000Z');
    expect(walk.activeMs).toBe(0);
  });

  it('prints the hour only when there is one', () => {
    expect(formatElapsed(0)).toBe('0:00');
    expect(formatElapsed(247_000)).toBe('4:07');
    expect(formatElapsed(3_847_000)).toBe('1:04:07');
    expect(formatElapsed(-5)).toBe('0:00');
  });
});

describe('the walk found on disk', () => {
  it('closes the leg at the LAST FIX and comes back paused', () => {
    let walk = walkAt('2026-09-10T08:00:00.000Z');
    walk = addFix(walk, fix({ at: '2026-09-10T08:04:00.000Z' }));
    // The phone died here. `recovered` runs the next morning.
    const back = recovered(walk);
    expect(back.status).toBe('paused');
    // Four minutes of walking, not the fourteen hours the phone was off.
    expect(elapsedMs(back, '2026-09-10T22:00:00.000Z')).toBe(4 * 60 * 1000);
  });

  it('leaves a stopped walk exactly as it was, because it is waiting to be sent', () => {
    let walk = walkAt('2026-09-10T08:00:00.000Z');
    walk = addFix(walk, fix({ at: '2026-09-10T08:04:00.000Z' }));
    walk = stopWalk(walk, '2026-09-10T08:05:00.000Z');
    expect(recovered(walk)).toBe(walk);
    expect(recovered(walk).endedAt).toBe('2026-09-10T08:05:00.000Z');
  });

  it('recognises what it wrote and refuses anything else', () => {
    expect(isWalk(JSON.parse(JSON.stringify(walkAt())))).toBe(true);
    expect(isWalk(null)).toBe(false);
    expect(isWalk({ spotId: 'sp-1' })).toBe(false);
    expect(isWalk({ ...walkAt(), status: 'walking' })).toBe(false);
  });
});

describe('the body that leaves the phone', () => {
  function stopped(): Walk {
    let walk = walkAt('2026-09-10T08:00:00.000Z');
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:01.000Z', lat: 43.437 }));
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:02.000Z', lat: 43.438, ele_m: null }));
    return stopWalk(walk, '2026-09-10T08:05:00.000Z');
  }

  it('carries the six fields of a point, and the leg is one of them', () => {
    const body = toBody(stopped(), 'Ruta a pie · 10 sept 2026');
    expect(body).not.toBeNull();
    expect(body?.name).toBe('Ruta a pie · 10 sept 2026');
    expect(body?.started_at).toBe('2026-09-10T08:00:00.000Z');
    expect(body?.ended_at).toBe('2026-09-10T08:05:00.000Z');
    expect(body?.points).toHaveLength(2);
    expect(Object.keys(body?.points[0] ?? {}).sort()).toEqual([
      'accuracy_m',
      'at',
      'ele_m',
      'lat',
      'leg',
      'lon',
    ]);
    expect(body?.points[1]?.ele_m).toBeNull();
  });

  it('renames `segment` to `leg` and sends NEITHER name twice', () => {
    // The phone's field is not the wire's, and `toBody` is the one place that
    // knows both. A `segment` in the body would be a field the route ignores;
    // a point spread from storage would carry it.
    const body = toBody(stopped(), 'x');
    for (const point of body?.points ?? []) {
      expect('segment' in point).toBe(false);
      expect(point.leg).toBe(0);
    }
  });

  it('emits the leg of each fix, so the drive between two legs is not walked', () => {
    // Ten fixes at the car, a pause, and ten more twenty kilometres away: the
    // whole reason the leg travels. What the API does with it is write one
    // `<trkseg>` per leg and sum the distance WITHIN each — see
    // `community/recorded.py`.
    let walk = walkAt('2026-09-10T08:00:00.000Z');
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:01.000Z', lat: 43.4623 }));
    walk = addFix(walk, fix({ at: '2026-09-10T08:00:02.000Z', lat: 43.4624 }));
    walk = pauseWalk(walk, '2026-09-10T08:01:00.000Z');
    walk = resumeWalk(walk, '2026-09-10T08:31:00.000Z');
    walk = addFix(walk, fix({ at: '2026-09-10T08:31:01.000Z', lat: 43.64 }));
    walk = addFix(walk, fix({ at: '2026-09-10T08:31:02.000Z', lat: 43.6401 }));
    walk = stopWalk(walk, '2026-09-10T08:35:00.000Z');

    const body = toBody(walk, 'Con parada');

    expect(body?.points.map((point) => point.leg)).toEqual([0, 0, 1, 1]);
  });

  it('emits legs that never go backwards, which is what the route requires', () => {
    // `resumeWalk` only increments and `addFix` appends, so the property holds
    // by construction. It is asserted anyway because the refusal on the other
    // side —`recorded_track.legs_out_of_order`— says «update the app», i.e. it
    // exists for a client that broke exactly this.
    let walk = walkAt('2026-09-10T08:00:00.000Z');
    let at = 1;
    for (let round = 0; round < 4; round += 1) {
      walk = addFix(walk, fix({ at: `2026-09-10T08:00:0${at}.000Z` }));
      at += 1;
      walk = pauseWalk(walk, `2026-09-10T08:00:0${at}.000Z`);
      at += 1;
      walk = resumeWalk(walk, `2026-09-10T08:00:0${at}.000Z`);
      at += 1;
    }
    walk = addFix(walk, fix({ at: '2026-09-10T08:01:00.000Z' }));
    walk = stopWalk(walk, '2026-09-10T08:02:00.000Z');

    const legs = (toBody(walk, 'x')?.points ?? []).map((point) => point.leg);
    expect(legs.length).toBeGreaterThan(1);
    for (let index = 1; index < legs.length; index += 1) {
      expect(legs[index]).toBeGreaterThanOrEqual(legs[index - 1] ?? 0);
    }
  });

  it('leaves an empty name OUT rather than sending an empty string', () => {
    const body = toBody(stopped(), '   ');
    expect(body).not.toBeNull();
    expect('name' in (body ?? {})).toBe(false);
  });

  it('is null for a walk that is not finished or has too few points', () => {
    expect(toBody(walkAt(), 'x')).toBeNull();
    const thin = stopWalk(addFix(walkAt(), fix({ at: '2026-09-10T08:00:01.000Z' })), 'x-nope');
    expect(thin.points).toHaveLength(1);
    expect(MIN_POINTS).toBe(2);
    expect(canUpload(thin)).toBe(false);
    expect(toBody(thin, 'x')).toBeNull();
  });

  it('offers the last fix accuracy, which is the one worth showing', () => {
    expect(currentAccuracyM(walkAt())).toBeNull();
    const walk = addFix(walkAt(), fix({ at: '2026-09-10T08:00:01.000Z', accuracy_m: 7 }));
    expect(currentAccuracyM(walk)).toBe(7);
  });
});

describe('whose a walk on the phone is', () => {
  const OWNER: WalkOwner = { userId: 'u-real', tenantId: 't-real', tokenId: 'tok-1' };
  const owned = (owner?: WalkOwner): Walk =>
    startWalk({
      spotId: 'sp-1',
      spotSlug: 'mirador-de-liencres',
      spotName: 'Mirador',
      at: '2026-09-10T08:00:00.000Z',
      ...(owner ? { owner } : {}),
    });
  const holder = (over: Partial<Holder> = {}): Holder => ({
    userId: null,
    tenantId: null,
    tokenId: null,
    settled: true,
    ...over,
  });
  /** Who is linked now, as `/v1/me` says it once it has answered. */
  const real = { userId: 'u-real', tenantId: 't-real' };

  it('is stamped when it starts, and the stamp survives pausing, stopping and storage', () => {
    const walk = stopWalk(
      pauseWalk(owned(OWNER), '2026-09-10T08:10:00.000Z'),
      '2026-09-10T08:20:00.000Z',
    );
    expect(walk.owner).toEqual(OWNER);
    expect(JSON.parse(JSON.stringify(walk)).owner).toEqual(OWNER);
    expect(isWalk(JSON.parse(JSON.stringify(walk)))).toBe(true);
  });

  it('still loads a walk written before build 9, which has no owner, and refuses a mangled one', () => {
    expect(isWalk(JSON.parse(JSON.stringify(owned())))).toBe(true);
    expect(owned().owner).toBeUndefined();
    expect(isWalk({ ...owned(), owner: 'yo' })).toBe(false);
    expect(isWalk({ ...owned(), owner: { userId: 7, tenantId: null, tokenId: null } })).toBe(false);
    expect(isWalk({ ...owned(), owner: { userId: null, tokenId: null } })).toBe(false);
  });

  it('is mine when the credential is the same one, with no line and no account read', () => {
    expect(ownership(owned(OWNER), holder({ tokenId: 'tok-1', settled: false }))).toBe('mine');
    // A walk started before `/v1/me` answered still knows its credential.
    const early = owned({ userId: null, tenantId: null, tokenId: 'tok-1' });
    expect(ownership(early, holder({ tokenId: 'tok-1' }))).toBe('mine');
  });

  it('is mine after a re-link: a new credential for the same person in the same studio', () => {
    expect(ownership(owned(OWNER), holder({ ...real, tokenId: 'tok-2' }))).toBe('mine');
  });

  it('is somebody else’s when the person differs, and nothing proves otherwise', () => {
    expect(
      ownership(owned(OWNER), holder({ userId: 'u-demo', tenantId: 't-real', tokenId: 'tok-9' })),
    ).toBe('other');
    // The credential differs and `/v1/me` failed: unproven is not mine.
    expect(ownership(owned(OWNER), holder({ tokenId: 'tok-9', settled: true }))).toBe('other');
    // Two phones with no credential id at all do not match each other on `null`.
    const idless = owned({ userId: 'u-real', tenantId: 't-real', tokenId: null });
    expect(ownership(idless, holder({ tokenId: null }))).toBe('other');
  });

  it('is somebody else’s when the SAME person is in ANOTHER studio', () => {
    // The App Review demo link is minted for "a member of the demo studio", and
    // that member can be the owner himself. The person alone must not match.
    const demo = owned({ userId: 'u-real', tenantId: 't-demo', tokenId: 'tok-demo' });
    expect(ownership(demo, holder({ ...real, tokenId: 'tok-2' }))).toBe('other');
  });

  it('waits, and does not condemn, while the account has not answered', () => {
    expect(ownership(owned(OWNER), holder({ tokenId: 'tok-2', settled: false }))).toBe('pending');
    // A walk that never learned its person has nothing to wait for.
    const early = owned({ userId: null, tenantId: null, tokenId: 'tok-1' });
    expect(ownership(early, holder({ tokenId: 'tok-2', settled: false }))).toBe('other');
  });

  it('does not say whose a walk with no owner is — and not yours is the safe answer', () => {
    expect(ownership(owned(), holder({ ...real, tokenId: 'tok-1' }))).toBe('unlabelled');
    const blank = owned({ userId: null, tenantId: null, tokenId: null });
    expect(ownership(blank, holder({ tokenId: 'tok-1' }))).toBe('unlabelled');
  });

  it('judges the OWNER before the spot, so a walk of this very spot is not adopted from another account', () => {
    const here = owned({ userId: 'u-demo', tenantId: 't-demo', tokenId: 'tok-demo' });
    expect(foundWalk(here, 'mirador-de-liencres', holder({ ...real, tokenId: 'tok-1' }))).toEqual({
      kind: 'foreign',
      unlabelled: false,
    });
    expect(foundWalk(owned(), 'mirador-de-liencres', holder({ tokenId: 'tok-1' }))).toEqual({
      kind: 'foreign',
      unlabelled: true,
    });
  });

  it('classifies my own walk by spot, and a missing one as none', () => {
    const mine = holder({ tokenId: 'tok-1' });
    expect(foundWalk(null, 'mirador-de-liencres', mine)).toEqual({ kind: 'none' });
    expect(foundWalk(owned(OWNER), 'mirador-de-liencres', mine)).toEqual({ kind: 'mine' });
    expect(foundWalk(owned(OWNER), 'faro-de-ajo', mine)).toEqual({ kind: 'elsewhere' });
    const waiting = holder({ tokenId: 'tok-2', settled: false });
    expect(foundWalk(owned(OWNER), 'faro-de-ajo', waiting)).toEqual({ kind: 'pending' });
  });
});

describe('how old a walk on the phone is', () => {
  const base = Date.parse('2026-09-10T08:00:00.000Z');
  const at = (ms: number) => new Date(base + ms).toISOString();

  it('counts from the last fix, and from the start when there is none', () => {
    const empty = walkAt(at(0));
    expect(idleMs(empty, at(3_600_000))).toBe(3_600_000);
    const moved = addFix(empty, fix({ at: at(10 * 3_600_000) }));
    expect(idleMs(moved, at(11 * 3_600_000))).toBe(3_600_000);
  });

  it('is stale from 24 hours, and not an hour before', () => {
    const walk = walkAt(at(0));
    expect(isStale(walk, at(STALE_AFTER_MS - 3_600_000))).toBe(false);
    expect(isStale(walk, at(STALE_AFTER_MS))).toBe(true);
  });

  it('never goes negative when the phone’s clock is behind the walk', () => {
    expect(idleMs(walkAt(at(5_000)), at(0))).toBe(0);
  });

  it('is told in hours under a day, then in days, with the singular on its own', () => {
    expect(ageOf(90 * 60_000)).toEqual({ unit: 'hours', n: 1 });
    expect(ageOf(23 * 3_600_000)).toEqual({ unit: 'hours', n: 23 });
    expect(ageOf(30 * 3_600_000)).toEqual({ unit: 'day', n: 1 });
    expect(ageOf(6 * 24 * 3_600_000)).toEqual({ unit: 'days', n: 6 });
  });
});
