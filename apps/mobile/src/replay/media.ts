// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE PHOTOS AND THE VIDEOS ON THE PHONE — read off the record's own marks.
 *
 * The same reading the web does in `apps/web/src/lib/replay/media.ts`, written
 * again here on purpose: the two clients agree by both quoting the API and
 * neither quoting the other (`telemetry.ts`'s header). What they share is the
 * contract — `photo`, `video_start` and `video_stop` rows of `flight_events`,
 * each with its `t_ms` — and the rules:
 *
 * - one SHOT per `photo` event, placed on the sample nearest its moment;
 * - one CLIP per `video_start` … `video_stop`; a start with no stop runs to the
 *   last sample (`openEnd`), a stop with no start began with the record
 *   (`openStart`), and both are SAID;
 * - the counts come from the events and are checked against the header's
 *   `photo_count` / `video_seconds`; where they disagree the events win and the
 *   screen prints the header's figure beside them.
 *
 * On the phone this is a picture and a sentence: no clock to seek, no 3D — the
 * owner's rule, «en el móvil nada de 3D, lo más sencillo».
 */

export type MediaShot = { n: number; tMs: number; lat: number | null; lon: number | null };

export type MediaClip = {
  n: number;
  startMs: number;
  endMs: number;
  openEnd: boolean;
  openStart: boolean;
  /** The track positions inside the clip, for the picture. */
  points: { lat: number; lon: number }[];
};

export type MediaSummary = {
  photos: number;
  videos: number;
  videoMs: number;
  openEnds: number;
  openStarts: number;
  declaredPhotos: number | null;
  declaredVideoSeconds: number | null;
  photosDiffer: boolean;
  videoDiffers: boolean;
};

export type FlightMedia = { shots: MediaShot[]; clips: MediaClip[]; summary: MediaSummary };

/** The samples, as the payload carries them: three parallel columns. */
export type Samples = {
  tMs: readonly number[];
  lat: readonly (number | null)[];
  lon: readonly (number | null)[];
};

/** One sample per frame of the header lags a clip; then the header rounds. */
export function videoTolerance(clips: number): number {
  return clips + 1;
}

function located(lat: number | null | undefined, lon: number | null | undefined): boolean {
  return (
    typeof lat === 'number' &&
    typeof lon === 'number' &&
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    (lat !== 0 || lon !== 0)
  );
}

/** The sample nearest a moment, by binary search: a log is not evenly spaced. */
export function nearestSample(tMs: readonly number[], t: number): number {
  const n = tMs.length;
  if (n === 0) return -1;
  const at = (i: number) => tMs[i] ?? 0;
  if (t <= at(0)) return 0;
  if (t >= at(n - 1)) return n - 1;
  let lo = 0;
  let hi = n - 1;
  while (lo < hi - 1) {
    const mid = (lo + hi) >> 1;
    if (at(mid) <= t) lo = mid;
    else hi = mid;
  }
  return t - at(lo) <= at(hi) - t ? lo : hi;
}

/** At most this many positions per clip reach the SVG — the picture is 330 pt. */
const CLIP_MAX_POINTS = 120;

export function readMedia(
  events: readonly { tMs: number; kind: string }[],
  samples: Samples,
  declared: { photoCount: number | null; videoSeconds: number | null },
): FlightMedia {
  const rank = (k: string) => (k === 'video_stop' ? 0 : k === 'video_start' ? 1 : 2);
  const ordered = events
    .filter((e) => e.kind === 'photo' || e.kind === 'video_start' || e.kind === 'video_stop')
    .map((e, at) => ({ e, at }))
    .sort((a, b) => a.e.tMs - b.e.tMs || rank(a.e.kind) - rank(b.e.kind) || a.at - b.at)
    .map(({ e }) => e);
  const end = samples.tMs[samples.tMs.length - 1] ?? 0;

  const place = (t: number) => {
    const i = nearestSample(samples.tMs, t);
    const lat = samples.lat[i];
    const lon = samples.lon[i];
    return located(lat, lon)
      ? { lat: lat as number, lon: lon as number }
      : { lat: null, lon: null };
  };
  const between = (from: number, to: number) => {
    const out: { lat: number; lon: number }[] = [];
    for (let i = 0; i < samples.tMs.length; i += 1) {
      const t = samples.tMs[i] ?? Number.NaN;
      if (!(t >= from && t <= to)) continue;
      const lat = samples.lat[i];
      const lon = samples.lon[i];
      if (located(lat, lon)) out.push({ lat: lat as number, lon: lon as number });
    }
    if (out.length <= CLIP_MAX_POINTS) return out;
    const stride = Math.ceil(out.length / CLIP_MAX_POINTS);
    const kept = out.filter((_, k) => k % stride === 0);
    const last = out[out.length - 1];
    if (last && kept[kept.length - 1] !== last) kept.push(last);
    return kept;
  };

  const shots: MediaShot[] = [];
  const clips: MediaClip[] = [];
  let open: number | null = null;
  const clip = (startMs: number, endMs: number, openEnd: boolean, openStart: boolean) => {
    clips.push({
      n: clips.length + 1,
      startMs,
      endMs,
      openEnd,
      openStart,
      points: between(startMs, endMs),
    });
  };
  for (const event of ordered) {
    const t = Math.max(0, event.tMs);
    if (event.kind === 'photo') shots.push({ n: shots.length + 1, tMs: t, ...place(t) });
    else if (event.kind === 'video_start') {
      if (open === null) open = t;
    } else if (open !== null) {
      clip(open, Math.max(open, t), false, false);
      open = null;
    } else {
      clip(0, t, false, true);
    }
  }
  if (open !== null) clip(open, Math.max(open, end), true, false);

  const videoMs = clips.reduce((sum, c) => sum + (c.endMs - c.startMs), 0);
  return {
    shots,
    clips,
    summary: {
      photos: shots.length,
      videos: clips.length,
      videoMs,
      openEnds: clips.filter((c) => c.openEnd).length,
      openStarts: clips.filter((c) => c.openStart).length,
      declaredPhotos: declared.photoCount,
      declaredVideoSeconds: declared.videoSeconds,
      photosDiffer: declared.photoCount !== null && declared.photoCount !== shots.length,
      videoDiffers:
        declared.videoSeconds !== null &&
        Math.abs(declared.videoSeconds - videoMs / 1000) > videoTolerance(clips.length),
    },
  };
}

/** `4 min 20 s` · `45 s` · `1 h 2 min`, whole seconds. */
export function spanText(
  ms: number,
  units: { hours: string; minutes: string; seconds: string },
): string {
  const total = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return m > 0 ? `${h} ${units.hours} ${m} ${units.minutes}` : `${h} ${units.hours}`;
  if (m > 0) return s > 0 ? `${m} ${units.minutes} ${s} ${units.seconds}` : `${m} ${units.minutes}`;
  return `${s} ${units.seconds}`;
}

export type MediaWords = {
  photoOne: string;
  photoMany: string;
  videoOne: string;
  videoMany: string;
  none: string;
  hours: string;
  minutes: string;
  seconds: string;
};

/** «12 fotos · 3 vídeos (4 min 20 s)». */
export function summaryText(
  summary: MediaSummary,
  words: MediaWords,
  count: (n: number) => string = String,
): string {
  const parts: string[] = [];
  if (summary.photos > 0) {
    parts.push(
      (summary.photos === 1 ? words.photoOne : words.photoMany).replace(
        '{n}',
        count(summary.photos),
      ),
    );
  }
  if (summary.videos > 0) {
    const videos = (summary.videos === 1 ? words.videoOne : words.videoMany).replace(
      '{n}',
      count(summary.videos),
    );
    parts.push(`${videos} (${spanText(summary.videoMs, words)})`);
  }
  return parts.length === 0 ? words.none : parts.join(' · ');
}
