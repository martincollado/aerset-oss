// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * MATCHING THE CARD TO THE RECORD (2026-10-01): which second of the flight each
 * photo and video was taken at.
 *
 * ## Two clocks, and neither is the other
 *
 * The record's clock is the replay's `t_ms`, milliseconds from take-off, fed by
 * the aircraft's own UTC. The camera's is a WALL clock in local time, set from the
 * phone, written into each file (`exif.ts`, `mp4.ts`). The flight's annotated
 * start (`flown_on` + `start_time`) bridges them only roughly: it is a minute,
 * and it is the minute the RECORD began, which can be minutes before take-off.
 *
 * ## So the bridge is measured, from the record's OWN photo marks
 *
 * The record marks every shutter press (`photo` events) and every recording
 * (`video_start`). For the right offset `o`, a photo taken at camera time `c` sits
 * on a mark `e` with `c − o ≈ e`. So every difference `c − e` is a vote, the
 * offset with the most votes (1 s bins, the neighbours folded in) is the one the
 * card and the record agree on, and the final figure is the MEDIAN of the votes of
 * the files that matched — one stray file cannot move it. Photos and videos are
 * calibrated APART: cameras are known to write the video container's time in UTC
 * and the photo's in local time, and a whole number of hours between the two is
 * reported rather than averaged into nonsense.
 *
 * **A single match is trusted only near the annotated start.** One photo and one
 * mark always «agree»; a file from the flight before, the same afternoon, would
 * land on it. With one vote the offset must be within `LONE_VOTE_MS` of the
 * annotated start, or it is not accepted and the file is placed by that start —
 * and, being from another flight, falls outside the window and is refused with
 * «esta foto es de otro vuelo».
 *
 * ## What the person sees, and corrects
 *
 * `adjustMs` is the measured offset minus the annotated start: «ajustado +3 s».
 * A manual correction is added on top, for the case the marks cannot settle
 * (a card with no photos of this flight, a record with no marks).
 *
 * Pure and import-free, so `node --test` reads it.
 */

import type { WallMs } from './exif.ts';

export type CardKind = 'photo' | 'video';

export interface CardFile {
  /** Unique per file in this batch (name + size is enough). */
  key: string;
  kind: CardKind;
  /** The camera's wall clock at capture (photo) or at the start (video). */
  cameraMs: WallMs | null;
  durationMs: number | null;
}

export interface RecordMarks {
  /** The `photo` marks, `t_ms`. */
  photos: readonly number[];
  /** The recording stretches, `t_ms`; an open one has no length to compare. */
  clips: readonly { startMs: number; endMs: number; openEnd?: boolean; openStart?: boolean }[];
  /** The last sample's moment. */
  durationMs: number;
  /** The camera clock EXPECTED at take-off, from the annotated start, or `null`. */
  nominalMs: WallMs | null;
}

export interface KindCalibration {
  offsetMs: number;
  /** How many files of this kind landed on a mark. */
  paired: number;
  /** Largest distance of a paired file from its mark after the offset, ms. */
  spreadMs: number;
}

export interface Calibration {
  photo: KindCalibration | null;
  video: KindCalibration | null;
  /** The offset a kind with no pairs of its own uses: the other kind's, or the
   *  annotated start's. `null` when there is nothing at all to go by. */
  fallbackMs: number | null;
  method: 'marks' | 'annotated' | 'none';
  /** Measured offset minus the annotated start: «ajustado +3 s». */
  adjustMs: number | null;
  /** Photos and videos disagree by a whole number of quarter hours: the video
   *  container's clock is another zone. Each kind keeps its own offset. */
  videoZoneMs: number | null;
}

export type PlacedStatus = 'ok' | 'outside' | 'undated';

export interface Placed {
  key: string;
  status: PlacedStatus;
  /** On the record's clock, clamped to the record; `null` when undated/outside. */
  tMs: number | null;
  /** The offset applied to this file's camera clock (manual correction included). */
  offsetMs: number | null;
}

/** A photo's mark and its file agree within this. EXIF is to the second. */
export const PHOTO_TOLERANCE_MS = 2_000;
/** A video's start and its `video_start` mark. The container is to the second. */
export const VIDEO_TOLERANCE_MS = 3_000;
/** A file this far outside the record is another flight's (the API's own grace). */
export const WINDOW_GRACE_MS = 60_000;
/** One vote is believed only this close to the annotated start (see the header). */
export const LONE_VOTE_MS = 15 * 60_000;
/** Beyond this from the annotated start no offset is a clock error: it is a date. */
export const MAX_CLOCK_SKEW_MS = 14 * 3_600_000;

const QUARTER_HOUR = 15 * 60_000;

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = sorted.length >> 1;
  return sorted.length % 2 ? sorted[mid] : Math.round((sorted[mid - 1] + sorted[mid]) / 2);
}

/**
 * The offset most files of one kind agree on, or `null`.
 *
 * `fits(file, mark)` adds what time alone cannot say — for a video, that its
 * length is the clip's.
 */
export function bestOffset<F extends { cameraMs: number }, M extends { t: number }>(
  files: readonly F[],
  marks: readonly M[],
  tolerance: number,
  nominalMs: number | null,
  fits: (file: F, mark: M) => boolean = () => true,
): KindCalibration | null {
  if (files.length === 0 || marks.length === 0) return null;
  const votes = new Map<number, number>();
  for (const f of files) {
    for (const m of marks) {
      if (!fits(f, m)) continue;
      const bin = Math.round((f.cameraMs - m.t) / 1000);
      votes.set(bin, (votes.get(bin) ?? 0) + 1);
    }
  }
  let bestBin: number | null = null;
  let bestScore = 0;
  for (const [bin, count] of votes) {
    const score = count + (votes.get(bin - 1) ?? 0) + (votes.get(bin + 1) ?? 0);
    const offset = bin * 1000;
    if (nominalMs !== null && Math.abs(offset - nominalMs) > MAX_CLOCK_SKEW_MS) continue;
    if (
      score > bestScore ||
      (score === bestScore &&
        bestBin !== null &&
        nominalMs !== null &&
        Math.abs(offset - nominalMs) < Math.abs(bestBin * 1000 - nominalMs))
    ) {
      bestScore = score;
      bestBin = bin;
    }
  }
  if (bestBin === null) return null;
  const guess = bestBin * 1000;

  // Each file to its nearest fitting mark under the guess; the median of those.
  const pairs: number[] = [];
  const used = new Set<number>();
  for (const f of files) {
    let best = -1;
    let gap = tolerance;
    marks.forEach((m, j) => {
      if (used.has(j) || !fits(f, m)) return;
      const d = Math.abs(f.cameraMs - guess - m.t);
      if (d <= gap) {
        gap = d;
        best = j;
      }
    });
    if (best >= 0) {
      used.add(best);
      pairs.push(f.cameraMs - marks[best].t);
    }
  }
  if (pairs.length === 0) return null;
  const offsetMs = median(pairs);
  if (pairs.length === 1 && (nominalMs === null || Math.abs(offsetMs - nominalMs) > LONE_VOTE_MS)) {
    return null;
  }
  return {
    offsetMs,
    paired: pairs.length,
    spreadMs: Math.max(...pairs.map((p) => Math.abs(p - offsetMs))),
  };
}

/** The camera clock's offset against the record, measured from its own marks. */
export function calibrate(files: readonly CardFile[], marks: RecordMarks): Calibration {
  const dated = files.filter((f): f is CardFile & { cameraMs: number } => f.cameraMs !== null);
  const photo = bestOffset(
    dated.filter((f) => f.kind === 'photo'),
    marks.photos.map((t) => ({ t })),
    PHOTO_TOLERANCE_MS,
    marks.nominalMs,
  );
  const video = bestOffset(
    dated.filter((f) => f.kind === 'video'),
    marks.clips.filter((c) => !c.openStart).map((c) => ({ t: c.startMs, c })),
    VIDEO_TOLERANCE_MS,
    marks.nominalMs,
    (f, m) =>
      m.c.openEnd ||
      f.durationMs === null ||
      Math.abs(f.durationMs - (m.c.endMs - m.c.startMs)) <=
        Math.max(VIDEO_TOLERANCE_MS, 0.05 * (m.c.endMs - m.c.startMs)),
  );
  const measured = photo ?? video;
  let videoZoneMs: number | null = null;
  if (photo && video) {
    const d = video.offsetMs - photo.offsetMs;
    const quarters = Math.round(d / QUARTER_HOUR) * QUARTER_HOUR;
    if (quarters !== 0 && Math.abs(d - quarters) <= 10_000) videoZoneMs = quarters;
  }
  return {
    photo,
    video,
    fallbackMs: measured ? measured.offsetMs : marks.nominalMs,
    method: measured ? 'marks' : marks.nominalMs !== null ? 'annotated' : 'none',
    adjustMs: measured && marks.nominalMs !== null ? measured.offsetMs - marks.nominalMs : null,
    videoZoneMs,
  };
}

/**
 * Where each file lands on the record's clock, with a manual correction on top.
 *
 * A photo is the record's when it falls inside it (with the grace); a video when
 * any part of it does. Outside is «otro vuelo», undated is «sin hora».
 */
export function place(
  files: readonly CardFile[],
  marks: RecordMarks,
  calibration: Calibration,
  manualMs = 0,
): Placed[] {
  return files.map((file) => {
    const own = file.kind === 'photo' ? calibration.photo : calibration.video;
    const base = own?.offsetMs ?? calibration.fallbackMs;
    if (file.cameraMs === null || base === null) {
      return { key: file.key, status: 'undated', tMs: null, offsetMs: null };
    }
    const offsetMs = base - manualMs;
    const t = file.cameraMs - offsetMs;
    const end = t + (file.kind === 'video' ? (file.durationMs ?? 0) : 0);
    const inside = end >= -WINDOW_GRACE_MS && t <= marks.durationMs + WINDOW_GRACE_MS;
    if (!inside) return { key: file.key, status: 'outside', tMs: null, offsetMs };
    return {
      key: file.key,
      status: 'ok',
      tMs: Math.max(0, Math.min(Math.round(t), marks.durationMs)),
      offsetMs,
    };
  });
}

/** The camera wall clock expected at take-off, from `flown_on` + `HH:MM[:SS]`. */
export function nominalStart(flownOn: string | null, startTime: string | null): WallMs | null {
  if (!flownOn || !startTime) return null;
  const d = /^(\d{4})-(\d{2})-(\d{2})$/.exec(flownOn);
  const t = /^(\d{2}):(\d{2})(?::(\d{2}))?/.exec(startTime);
  if (!d || !t) return null;
  return Date.UTC(+d[1], +d[2] - 1, +d[3], +t[1], +t[2], +(t[3] ?? 0));
}

/** «+3 s», «−1 min 12 s», «+2 h» — the adjustment, signed, to the second. */
export function signedSpan(
  ms: number,
  units: { hours: string; minutes: string; seconds: string },
): string {
  const sign = ms < 0 ? '−' : '+';
  let rest = Math.round(Math.abs(ms) / 1000);
  const h = Math.floor(rest / 3600);
  rest -= h * 3600;
  const m = Math.floor(rest / 60);
  const s = rest - m * 60;
  const parts = [
    h ? `${h} ${units.hours}` : '',
    m ? `${m} ${units.minutes}` : '',
    s || (!h && !m) ? `${s} ${units.seconds}` : '',
  ].filter(Boolean);
  return `${sign}${parts.join(' ')}`;
}
