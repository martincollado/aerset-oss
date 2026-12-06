// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import { distanceKm } from '@/spots/near';

/**
 * THE PURE HALF OF «GRABAR LA RUTA A PIE»: a walk, accumulated.
 *
 * The screen next door owns the radio and the notification; everything that can
 * be wrong on its own lives here with a test — the split `src/fly/point.ts` and
 * `src/spots/sheet.ts` already make, and for the same reason: what a walk
 * measures, when a fix is refused and what body finally leaves the phone are
 * answers this file can be asked about without a simulator.
 *
 * ## The house rule survives: the phone does NOT compose the GPX
 *
 * `src/spots/gpx/index.ts` states it and it is not weakened here. What travels
 * is a list of FIXES — latitude, longitude, elevation, instant, accuracy — and
 * the API composes the document, exactly as it does for a file somebody uploads.
 * So there is one writer of a track's XML in the product, and a phone that
 * learns to record does not become a second one.
 *
 * ## What this file REFUSES, and why it refuses it here and not on arrival
 *
 * The route answers a refusal for a walk whose timestamps are not monotonic,
 * whose coordinates are out of range, or which is all at `(0, 0)`. Every one of
 * those is a fix the operating system can hand over — Android emits `(0, 0)`
 * from a cold provider, and a clock that resyncs mid-walk moves an instant
 * backwards — and the cost of noticing at upload time is somebody who walked for
 * forty minutes reading «los instantes no van hacia adelante». So a fix that
 * would make the body unacceptable is DROPPED as it arrives, one point out of
 * hundreds, and the walk stays uploadable.
 *
 * What is NOT dropped here is a low-accuracy fix. The API drops those itself and
 * SAYS how many (`dropped_low_accuracy`), which makes it the one authority on
 * that threshold; a second threshold on the phone would silently disagree with
 * it. The consequence is written down rather than hidden: **the distance this
 * file shows is the phone's own preview and the one on the sheet afterwards is
 * the API's**, computed over fewer points, so the second may be shorter.
 *
 * ## No decimation, on purpose
 *
 * Nothing thins the list. The route answers `decimated` — it decides whether a
 * walk was too dense and says so — and a phone that thinned first would be
 * deciding it twice, with the API unable to tell a sparse walk from a thinned
 * one. Three metres of `distanceInterval` over an hour's walk is a few thousand
 * points, which is a few hundred kilobytes of JSON: measured against the API's
 * own upload cap for a GPX (5 MB), that is not the constraint.
 */

/**
 * One fix, in the shape the route takes. Nothing else travels.
 *
 * The four measured fields are the phone's own — this is what a fix IS while the
 * walk is happening, and the leg it belongs to is added on the way out (see
 * `WalkPoint` and `toBody`). The wire shape it has to fit is
 * `components['schemas']['RecordedPoint']`, which is the contract's and not a
 * second copy of it; `toBody` returns that type, so a field renamed on the API
 * side is a compile error here rather than a body the route quietly refuses.
 */
export type RecordedPoint = {
  lat: number;
  lon: number;
  /** Metres above the ellipsoid, when the device gave one. */
  ele_m: number | null;
  /** ISO-8601 instant of the fix. */
  at: string;
  /** Radius of uncertainty in metres, when the device gave one. */
  accuracy_m: number | null;
};

/**
 * A fix plus the LEG it belongs to, and **since wave 69 the leg TRAVELS.**
 *
 * It exists for one number: the distance. Somebody who pauses at the car, drives
 * to the trailhead and resumes has two legs, and a sum that joined them across
 * the gap would print the drive. That was true of the preview from the first
 * day, and it was NOT true of the sheet afterwards: the body was one flat list,
 * so the API summed straight through the gap and the track that everybody reads
 * carried the twelve kilometres this file had just refused to count.
 *
 * So `toBody` emits it as `leg` on every point, the API writes one `<trkseg>`
 * per leg — which is GPX's own way of saying «the recorder was off between these
 * two points» — and the two distances agree about which metres are walked. The
 * house rule is untouched: what travels is still a list of FIXES and the server
 * still writes the XML.
 *
 * `segment` keeps the name it had on disk, and that is deliberate rather than
 * tidy: `isWalk` guards whatever comes back from storage and a walk written by
 * the previous version of the app has to go on loading. The rename happens on
 * the way out, in one place, which is also where the field could not be spread
 * into a request by accident.
 */
export type WalkPoint = RecordedPoint & { segment: number };

export type WalkStatus = 'recording' | 'paused' | 'stopped';

/**
 * WHO started a walk, written when it starts and never rewritten.
 *
 * A walk on the phone belongs to the ACCOUNT that pressed «Empezar», not to the
 * phone: the same handset is linked to the App Review demo studio to record the
 * review video, unlinked, and linked again to the real one, and the walk it left
 * behind was the real account's problem on 2026-10-19 (a dead-end card, no way
 * out). So the walk carries two facts about the credential that started it:
 *
 * - `tokenId` — the credential's row id. It is in the keychain, so it is known
 *   OFFLINE and at a trailhead with no coverage, and it is stable across the
 *   rotations of one link. A new link is a new row.
 * - `userId` + `tenantId` — the person and the studio, off `GET /v1/me`. They are
 *   what recognise the SAME account after a re-link (a new `tokenId`), but
 *   `/v1/me` may not have been read yet, so they can be `null` and the walk is
 *   still recorded: recording must never wait for the account.
 */
export type WalkOwner = {
  userId: string | null;
  /**
   * The studio the person was in. **The person alone is not enough**: the App
   * Review demo link is minted for "a member of the demo studio", and nothing
   * forbids that member being the owner himself — the same user in two studios is
   * two accounts as far as a recording is concerned, because the credential that
   * uploads it speaks for ONE studio.
   */
  tenantId: string | null;
  tokenId: string | null;
};

export type Walk = {
  spotId: string;
  spotSlug: string;
  /** The spot's name, kept so a resumed walk can say what it belongs to. */
  spotName: string;
  startedAt: string;
  /** Set once, by `stopWalk`. */
  endedAt: string | null;
  status: WalkStatus;
  points: WalkPoint[];
  /**
   * Milliseconds already banked in CLOSED legs.
   *
   * The elapsed time is not `now − startedAt`: a walk that was paused for ten
   * minutes did not take ten minutes longer. It is not a count of fixes either —
   * standing still stops the fixes and does not stop the clock.
   */
  activeMs: number;
  /** When the leg in progress began. `null` while paused or stopped. */
  legStartedAt: string | null;
  /** The leg fixes are being filed under. */
  segment: number;
  /**
   * Absent on a walk written before build 9. **Absent means «nobody can say whose
   * this is», and it is treated as NOT yours** — see `ownership`.
   */
  owner?: WalkOwner;
};

/**
 * The fewest points that are a walk.
 *
 * The route refuses fewer, so «Subir» is not offered for fewer. Two is not a
 * guess about what is useful — a two-point track is a straight line and helps
 * nobody — it is the frontier below which there is nothing to compose at all,
 * and the useful/useless judgement belongs to whoever walked it.
 */
export const MIN_POINTS = 2;

/** A fix the API will take. Anything else is dropped as it arrives. */
export function isAcceptableFix(point: RecordedPoint): boolean {
  if (!Number.isFinite(point.lat) || !Number.isFinite(point.lon)) return false;
  if (point.lat < -90 || point.lat > 90) return false;
  if (point.lon < -180 || point.lon > 180) return false;
  // The null island. A cold provider on Android emits it, and a walk that is all
  // `(0, 0)` is refused whole — so not one of them is kept, because a single
  // (0,0) in the middle of Cantabria is a leg of 4.000 km in the preview.
  if (point.lat === 0 && point.lon === 0) return false;
  return Number.isFinite(Date.parse(point.at));
}

export function startWalk(at: {
  spotId: string;
  spotSlug: string;
  spotName: string;
  at: string;
  owner?: WalkOwner;
}): Walk {
  return {
    ...(at.owner ? { owner: at.owner } : {}),
    spotId: at.spotId,
    spotSlug: at.spotSlug,
    spotName: at.spotName,
    startedAt: at.at,
    endedAt: null,
    status: 'recording',
    points: [],
    activeMs: 0,
    legStartedAt: at.at,
    segment: 0,
  };
}

/**
 * One fix, folded in. Returns the SAME walk when the fix is not kept.
 *
 * A fix that arrives while paused is discarded and not queued: the platform
 * keeps delivering for a moment after `stopLocationUpdatesAsync`, and those
 * metres belong to the pause somebody asked for.
 */
export function addFix(walk: Walk, point: RecordedPoint): Walk {
  if (walk.status !== 'recording') return walk;
  if (!isAcceptableFix(point)) return walk;
  const last = walk.points[walk.points.length - 1];
  // Strictly forward. `<=` and not `<`: two fixes at the same millisecond are not
  // a monotonic pair for a route that reads them in order, and the second one
  // carries no new metre anyway.
  if (last && Date.parse(point.at) <= Date.parse(last.at)) return walk;
  return { ...walk, points: [...walk.points, { ...point, segment: walk.segment }] };
}

export function pauseWalk(walk: Walk, at: string): Walk {
  if (walk.status !== 'recording') return walk;
  return {
    ...walk,
    status: 'paused',
    activeMs: walk.activeMs + legMs(walk, at),
    legStartedAt: null,
  };
}

export function resumeWalk(walk: Walk, at: string): Walk {
  if (walk.status !== 'paused') return walk;
  // A new leg, so the metres of the pause are never summed. See `WalkPoint`.
  return { ...walk, status: 'recording', legStartedAt: at, segment: walk.segment + 1 };
}

export function stopWalk(walk: Walk, at: string): Walk {
  if (walk.status === 'stopped') return walk;
  return {
    ...walk,
    status: 'stopped',
    activeMs: walk.activeMs + legMs(walk, at),
    legStartedAt: null,
    endedAt: at,
  };
}

function legMs(walk: Walk, at: string): number {
  if (!walk.legStartedAt) return 0;
  const span = Date.parse(at) - Date.parse(walk.legStartedAt);
  // A clock that moved backwards banks nothing rather than a negative leg.
  return Number.isFinite(span) && span > 0 ? span : 0;
}

/** Time actually spent walking, pauses excluded. */
export function elapsedMs(walk: Walk, now: string): number {
  return walk.activeMs + legMs(walk, now);
}

/**
 * The metres, leg by leg, on the haversine of `src/spots/near.ts`.
 *
 * That function is the one already printed next to a spot's name, so the phone
 * keeps ONE definition of «how far apart are these two coordinates» instead of a
 * second one that rounds differently in the same screen.
 */
export function walkDistanceM(walk: Walk): number {
  let metres = 0;
  for (let index = 1; index < walk.points.length; index += 1) {
    const from = walk.points[index - 1];
    const to = walk.points[index];
    if (!from || !to) continue;
    if (from.segment !== to.segment) continue;
    metres += distanceKm({ lat: from.lat, lon: from.lon }, { lat: to.lat, lon: to.lon }) * 1000;
  }
  return metres;
}

/** The last fix's accuracy, which is the only one worth showing while walking. */
export function currentAccuracyM(walk: Walk): number | null {
  return walk.points[walk.points.length - 1]?.accuracy_m ?? null;
}

export function canUpload(walk: Walk): boolean {
  return walk.status === 'stopped' && walk.endedAt !== null && walk.points.length >= MIN_POINTS;
}

/**
 * What `POST /v1/spots/{spot_id}/tracks/recorded` takes — **the CONTRACT's type**.
 *
 * It was written by hand while the route was landing and it is not any more:
 * `src/api/schema.ts` is generated from the live contract, so this is the one
 * shape and not a copy that agrees with it until somebody renames a field. See
 * `api.ts`'s header for the whole of that argument.
 */
export type RecordedTrackBody = components['schemas']['RecordedTrackIn'];

/**
 * The body, or `null` when there is not a walk to send.
 *
 * `segment` becomes `leg` HERE and not at the call site, so neither name can
 * leak into a request by somebody spreading the stored point — the phone's field
 * is not the wire's, and one function knows both. An empty name is left OUT
 * rather than sent empty: the route's `name` is optional and the API's own
 * default is a better sentence than an empty string in a list.
 *
 * The legs come out NON-DECREASING because `resumeWalk` only ever increments and
 * `addFix` appends, which is what the route requires — a body whose legs go
 * backwards is refused with `recorded_track.legs_out_of_order`, and that refusal
 * says «update the app» precisely because no walk can produce it.
 */
export function toBody(walk: Walk, name: string): RecordedTrackBody | null {
  if (!canUpload(walk) || walk.endedAt === null) return null;
  const trimmed = name.trim();
  return {
    ...(trimmed ? { name: trimmed } : {}),
    started_at: walk.startedAt,
    ended_at: walk.endedAt,
    points: walk.points.map((point) => ({
      lat: point.lat,
      lon: point.lon,
      ele_m: point.ele_m,
      at: point.at,
      accuracy_m: point.accuracy_m,
      leg: point.segment,
    })),
  };
}

/**
 * `1:04:07` over an hour, `4:07` under it.
 *
 * The mono register, and the hour dropped when there is none: a walk from the
 * car is minutes, and `0:04:07` reads like a stopwatch that is broken. No
 * locale is consulted — a duration written this way is the same in both, and it
 * is a figure somebody compares against the one they remember, not a sentence.
 */
export function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  const pad = (value: number) => String(value).padStart(2, '0');
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(seconds)}` : `${minutes}:${pad(seconds)}`;
}

/**
 * A walk found on disk at the next open, made safe to look at.
 *
 * The one that was still `recording` when the app died is the interesting case,
 * and the naive answer — carry on, the leg is still open — bills every hour the
 * phone spent switched off as an hour of walking. So the open leg is closed at
 * the LAST FIX, which is the last instant this app can honestly say somebody was
 * moving, and the walk comes back PAUSED: it is offered to resume, upload or
 * discard, and none of those three is chosen for the person.
 *
 * A walk that was already stopped comes back untouched: it is waiting to be
 * uploaded and its `ended_at` is a fact.
 */
export function recovered(walk: Walk): Walk {
  if (walk.status !== 'recording') return walk;
  const last = walk.points[walk.points.length - 1];
  return { ...pauseWalk(walk, last?.at ?? walk.legStartedAt ?? walk.startedAt), status: 'paused' };
}

/** Is that a walk this app wrote? The guard for whatever comes back off disk. */
export function isWalk(value: unknown): value is Walk {
  if (!value || typeof value !== 'object') return false;
  const walk = value as Record<string, unknown>;
  return (
    typeof walk.spotId === 'string' &&
    typeof walk.spotSlug === 'string' &&
    typeof walk.spotName === 'string' &&
    typeof walk.startedAt === 'string' &&
    (walk.endedAt === null || typeof walk.endedAt === 'string') &&
    (walk.status === 'recording' || walk.status === 'paused' || walk.status === 'stopped') &&
    Array.isArray(walk.points) &&
    typeof walk.activeMs === 'number' &&
    (walk.legStartedAt === null || typeof walk.legStartedAt === 'string') &&
    typeof walk.segment === 'number' &&
    (walk.owner === undefined || isOwner(walk.owner))
  );
}

function isOwner(value: unknown): value is WalkOwner {
  if (!value || typeof value !== 'object') return false;
  const owner = value as Record<string, unknown>;
  return (
    (owner.userId === null || typeof owner.userId === 'string') &&
    (owner.tenantId === null || typeof owner.tenantId === 'string') &&
    (owner.tokenId === null || typeof owner.tokenId === 'string')
  );
}

/**
 * Who is linked RIGHT NOW. `settled` says whether `/v1/me` has answered (or
 * failed): until it has, a `userId` of `null` means «not read yet» and not «has
 * none», and `ownership` will not condemn a walk on that evidence.
 */
export type Holder = {
  userId: string | null;
  tenantId: string | null;
  tokenId: string | null;
  settled: boolean;
};

/**
 * - `mine` — started by the credential that is linked, or by the same person IN
 *   THE SAME STUDIO.
 * - `other` — started by somebody else, as far as can be proven.
 * - `unlabelled` — a walk from before build 9: it does not say. **Not yours.**
 *   The stuck walk that prompted this was exactly that, and the cost of the
 *   alternative is a recording uploaded under the wrong account; the cost of
 *   this is a discard on a walk nobody was mid-way through at the update.
 * - `pending` — cannot be told yet (a different credential, the walk knows its
 *   person, and `/v1/me` has not answered). The screen waits instead of flashing
 *   «de otra cuenta» at somebody who only re-linked.
 */
export type Ownership = 'mine' | 'other' | 'unlabelled' | 'pending';

export function ownership(walk: Walk, holder: Holder): Ownership {
  const owner = walk.owner;
  // A walk stamped when neither id was known (a legacy credential, no account read)
  // says as little as one with no stamp at all.
  if (!owner || (owner.userId === null && owner.tenantId === null && owner.tokenId === null)) {
    return 'unlabelled';
  }
  if (owner.tokenId !== null && owner.tokenId === holder.tokenId) return 'mine';
  const knowsItsPerson = owner.userId !== null && owner.tenantId !== null;
  if (knowsItsPerson && holder.userId !== null && holder.tenantId !== null) {
    return owner.userId === holder.userId && owner.tenantId === holder.tenantId ? 'mine' : 'other';
  }
  // The walk knows its person and we do not know ours yet: wait for `/v1/me`.
  if (knowsItsPerson && !holder.settled) return 'pending';
  return 'other';
}

/**
 * What the walk on disk is, from the point of view of THIS screen.
 *
 * Ownership comes BEFORE the slug, and that order is the point: a walk with this
 * spot's slug used to be adopted in silence, which with two accounts on one phone
 * is the way a recording ends up uploaded by the wrong person.
 */
export type Found =
  | { kind: 'none' }
  | { kind: 'pending' }
  /** Yours and for this spot: the recorder takes it up (paused, see `recovered`). */
  | { kind: 'mine' }
  /** Yours, for another spot: blocks this one until it is finished or discarded. */
  | { kind: 'elsewhere' }
  /** Somebody else's, or unlabelled: never resumed, never sent. Discard only. */
  | { kind: 'foreign'; unlabelled: boolean };

export function foundWalk(walk: Walk | null, slug: string, holder: Holder): Found {
  if (!walk) return { kind: 'none' };
  const whose = ownership(walk, holder);
  if (whose === 'pending') return { kind: 'pending' };
  if (whose === 'other' || whose === 'unlabelled') {
    return { kind: 'foreign', unlabelled: whose === 'unlabelled' };
  }
  return { kind: walk.spotSlug === slug ? 'mine' : 'elsewhere' };
}

/** A walk nobody has touched for this long is labelled with its age. */
export const STALE_AFTER_MS = 24 * 3_600_000;

/**
 * How long ago the walk last MOVED: its last fix, or its start when it has none.
 *
 * Not `now − startedAt`: a walk that has been recording for three hours is not
 * old. What the label is for is the recording that was left on the phone last
 * week and is about to be resumed by mistake.
 */
export function idleMs(walk: Walk, now: string): number {
  const last = walk.points[walk.points.length - 1];
  const since = Date.parse(last?.at ?? walk.startedAt);
  const span = Date.parse(now) - since;
  return Number.isFinite(span) && span > 0 ? span : 0;
}

export function isStale(walk: Walk, now: string): boolean {
  return idleMs(walk, now) >= STALE_AFTER_MS;
}

/** The age as a unit and a count, for the catalogue to word. Hours below a day. */
export function ageOf(ms: number): { unit: 'hours' | 'day' | 'days'; n: number } {
  const hours = Math.max(1, Math.floor(ms / 3_600_000));
  if (hours < 24) return { unit: 'hours', n: hours };
  const days = Math.floor(hours / 24);
  return days === 1 ? { unit: 'day', n: 1 } : { unit: 'days', n: days };
}
