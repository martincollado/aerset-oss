// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE PHOTOS AND THE VIDEOS OF A FLIGHT, read off the record's own marks.
 *
 * ## Why this exists: the record KNOWS, and it was buried in a list
 *
 * The photo strip of the cockpit (`PhotoStrip.tsx`) draws the JPEGs a DJI
 * record carries INSIDE it, and the owner's Mini 3 Pro embeds none — so on all
 * 34 of his flights the strip is not there. Measured in production on
 * 2026-10-01, the record does say when the shutter fired and when the camera
 * was recording: `flight_events` held 164 `photo` rows and 104 `video_start` /
 * 104 `video_stop` rows, each with its millisecond. Until this file those were
 * three more lines among the mode changes of the event list.
 *
 * This module turns them into the two things a screen can draw on the flight:
 *
 * - a SHOT per `photo` event — a moment and, through the track, a place;
 * - a CLIP per `video_start` … `video_stop` pair — a stretch of the track.
 *
 * And it counts them, because the header has carried `photo_count` and
 * `video_seconds` since 0105 and a summary that disagreed with them in silence
 * would be two numbers for one fact.
 *
 * ## The events WIN, and the screen says so
 *
 * The two header figures come out of the same frames as the events
 * (`djilog.py`: a `photo` event per frame with `isPhoto`, the seconds summed
 * over frames with `isVideo`), so on an ordinary record they agree. Where they do
 * not — the importer's event cap dropped some marks, a record from an older
 * parser, a stop that never came — what is drawn is what is COUNTED here, one
 * mark per event, and the summary prints the header's figure beside it rather
 * than quietly picking one. Choosing the events is choosing the half a person
 * can check: every photo counted is a mark they can press.
 *
 * ## A start without a stop ends at the end of the record, and says it
 *
 * A pilot who lands while recording, or a record cut short, leaves a
 * `video_start` with nothing after it. The clip runs to the last sample and is
 * flagged `openEnd`, so the screen can write «sin marca de fin» instead of
 * inventing a moment. The mirror case — a `video_stop` with no start, a camera
 * already recording when the record began — starts at zero and is `openStart`.
 *
 * ## Pure, and in this folder's import style
 *
 * No DOM and relative `.ts` imports, so `node --test` reads it as the browser
 * does (the rule every file of `lib/replay` follows).
 */

/** The three event kinds this file reads. Spelled as migration 0105 spells them. */
export const PHOTO_KIND = 'photo';
export const VIDEO_START_KIND = 'video_start';
export const VIDEO_STOP_KIND = 'video_stop';

/** Whether an event is one of the three this module reads. */
export function isMediaEvent(event: { kind: string }): boolean {
  return (
    event.kind === PHOTO_KIND || event.kind === VIDEO_START_KIND || event.kind === VIDEO_STOP_KIND
  );
}

/** The smallest slice of an event this module needs. `ReplayEvent` fits it. */
export interface MediaEvent {
  t_ms: number;
  kind: string;
}

/** Where the aircraft was at a moment: the sample index and its position. */
export interface MediaPlace {
  index: number;
  lat: number | null;
  lon: number | null;
}

/** One press of the shutter, as the record marked it. */
export interface MediaShot {
  /** Its place in the flight's photos, from 1. */
  n: number;
  tMs: number;
  /** The sample nearest that moment, and its position — `null` when the record
   *  had no fix there (a (0, 0) before the GPS locked is not a position). */
  index: number;
  lat: number | null;
  lon: number | null;
}

/** One stretch of recording. */
export interface MediaClip {
  /** Its place in the flight's videos, from 1. */
  n: number;
  startMs: number;
  endMs: number;
  /** There was no `video_stop`: the clip runs to the end of the record. */
  openEnd: boolean;
  /** There was no `video_start`: the camera was already recording at the start. */
  openStart: boolean;
}

/** The counts the summary prints, and how they sit against the header's. */
export interface MediaSummary {
  photos: number;
  videos: number;
  /** Milliseconds of recording, summed over the clips. */
  videoMs: number;
  openEnds: number;
  openStarts: number;
  /** `flight.photo_count` and `flight.video_seconds`, as served — `null` when the
   *  row has none, which is not a disagreement. */
  declaredPhotos: number | null;
  declaredVideoSeconds: number | null;
  photosDiffer: boolean;
  videoDiffers: boolean;
}

export interface FlightMedia {
  shots: MediaShot[];
  clips: MediaClip[];
  summary: MediaSummary;
  /** The files of the CARD a person matched to the flight (0155), by time. */
  files: CardFile[];
}

/** One matched file of the card, as the screen holds it (`ReplayMedia`, narrowed). */
export interface CardFile {
  id: string;
  kind: 'photo' | 'video';
  filename: string;
  tMs: number;
  durationMs: number | null;
  lat: number | null;
  lon: number | null;
  positionSource: string | null;
  /** This site's door to the thumbnail (`addresses.ts`), or `null`. */
  thumbUrl: string | null;
}

/** The wire rows, narrowed and in time order. An unknown kind is dropped, not drawn. */
export function cardFiles(
  rows: readonly {
    id: string;
    kind: string;
    filename: string;
    t_ms: number;
    duration_ms: number | null;
    lat: number | null;
    lon: number | null;
    position_source: string | null;
    thumb_url: string | null;
  }[],
): CardFile[] {
  return rows
    .filter((r) => (r.kind === 'photo' || r.kind === 'video') && Number.isFinite(r.t_ms))
    .map((r) => ({
      id: r.id,
      kind: r.kind as 'photo' | 'video',
      filename: r.filename,
      tMs: r.t_ms,
      durationMs: typeof r.duration_ms === 'number' ? r.duration_ms : null,
      lat: typeof r.lat === 'number' ? r.lat : null,
      lon: typeof r.lon === 'number' ? r.lon : null,
      positionSource: r.position_source,
      thumbUrl: r.thumb_url,
    }))
    .sort((a, b) => a.tMs - b.tMs || a.filename.localeCompare(b.filename));
}

/**
 * How far apart the header's seconds of video and the clips' may be and still be
 * the same figure.
 *
 * The header sums the time BETWEEN consecutive recording frames, so a clip of
 * `k` frames counts `k − 1` intervals; a clip drawn from its start event to its
 * stop event spans `k` of them. That is one sample — a tenth of a second at
 * 10 Hz — per clip, and then the header rounds to the second. One second per
 * clip plus one for the rounding is the honest bound; anything wider is a real
 * disagreement and is said.
 */
export function videoTolerance(clips: number): number {
  return clips + 1;
}

/**
 * The shots and the clips of a flight, from its events.
 *
 * `locate` answers «where was the aircraft at this moment» — the model passes
 * its own `indexAt` over the full-rate columns, so a shot sits on the same
 * sample the cursor would. `durationMs` is the last sample's moment: it is where
 * an open clip ends.
 *
 * The events are read in TIME order whatever order they came in. Two events at
 * the same millisecond are kept apart by kind: a stop and a start written in the
 * same frame (a pilot who stops and starts again inside a tenth of a second) are
 * one clip ending and another beginning, never a clip of zero length.
 */
export function readMedia(
  events: readonly MediaEvent[],
  durationMs: number,
  locate: (tMs: number) => MediaPlace,
  declared: { photo_count?: number | null; video_seconds?: number | null } = {},
): FlightMedia {
  const ordered = events
    .filter((e) => Number.isFinite(e.t_ms) && isMediaEvent(e))
    // Stable by time, and at the same millisecond a STOP before a START.
    .map((e, at) => ({ e, at }))
    .sort((a, b) => {
      if (a.e.t_ms !== b.e.t_ms) return a.e.t_ms - b.e.t_ms;
      const rank = (k: string) => (k === VIDEO_STOP_KIND ? 0 : k === VIDEO_START_KIND ? 1 : 2);
      return rank(a.e.kind) - rank(b.e.kind) || a.at - b.at;
    })
    .map(({ e }) => e);

  const shots: MediaShot[] = [];
  const clips: MediaClip[] = [];
  let open: number | null = null;
  const end = Math.max(0, durationMs);

  for (const event of ordered) {
    const t = Math.max(0, event.t_ms);
    if (event.kind === PHOTO_KIND) {
      const place = locate(t);
      shots.push({ n: shots.length + 1, tMs: t, ...place });
    } else if (event.kind === VIDEO_START_KIND) {
      // A second start while one is open is the record repeating itself, not a
      // second camera: the clip keeps its first start.
      if (open === null) open = t;
    } else if (open !== null) {
      clips.push({
        n: clips.length + 1,
        startMs: open,
        endMs: Math.max(open, t),
        openEnd: false,
        openStart: false,
      });
      open = null;
    } else {
      // A stop with nothing open: the camera was recording before the record
      // began. From the first sample, and flagged.
      clips.push({ n: clips.length + 1, startMs: 0, endMs: t, openEnd: false, openStart: true });
    }
  }
  if (open !== null) {
    clips.push({
      n: clips.length + 1,
      startMs: open,
      endMs: Math.max(open, end),
      openEnd: true,
      openStart: false,
    });
  }

  const videoMs = clips.reduce((sum, clip) => sum + (clip.endMs - clip.startMs), 0);
  const declaredPhotos = typeof declared.photo_count === 'number' ? declared.photo_count : null;
  const declaredVideoSeconds =
    typeof declared.video_seconds === 'number' ? declared.video_seconds : null;

  return {
    shots,
    clips,
    files: [],
    summary: {
      photos: shots.length,
      videos: clips.length,
      videoMs,
      openEnds: clips.filter((c) => c.openEnd).length,
      openStarts: clips.filter((c) => c.openStart).length,
      declaredPhotos,
      declaredVideoSeconds,
      photosDiffer: declaredPhotos !== null && declaredPhotos !== shots.length,
      videoDiffers:
        declaredVideoSeconds !== null &&
        Math.abs(declaredVideoSeconds - videoMs / 1000) > videoTolerance(clips.length),
    },
  };
}

/** The clip a moment falls inside, or `-1`. Linear: a flight has a handful. */
export function clipAt(clips: readonly MediaClip[], tMs: number): number {
  for (let i = 0; i < clips.length; i++) {
    if (tMs >= clips[i].startMs && tMs <= clips[i].endMs) return i;
  }
  return -1;
}

/** What the summary sentence is built from. Strings only: a catalogue that
 *  travels as an island property may not carry a function. */
export interface MediaSummaryWords {
  photoOne: string;
  photoMany: string;
  videoOne: string;
  videoMany: string;
  none: string;
  hours: string;
  minutes: string;
  seconds: string;
}

/**
 * `4 min 20 s`, `45 s`, `1 h 2 min`. Whole seconds, rounded: the clips come
 * from a 10 Hz record and a tenth would be a precision the camera never had.
 */
export function spanText(
  ms: number,
  words: Pick<MediaSummaryWords, 'hours' | 'minutes' | 'seconds'>,
): string {
  const total = Math.max(0, Math.round(ms / 1000));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return m > 0 ? `${h} ${words.hours} ${m} ${words.minutes}` : `${h} ${words.hours}`;
  if (m > 0) return s > 0 ? `${m} ${words.minutes} ${s} ${words.seconds}` : `${m} ${words.minutes}`;
  return `${s} ${words.seconds}`;
}

/**
 * «12 fotos · 3 vídeos (4 min 20 s)» — the line at the top.
 *
 * `{n}` is the count, written by the caller's number format so a Spanish reader
 * gets `1.234`. Half of it is dropped when that half is zero: «0 vídeos» beside
 * twelve photos is a figure nobody asked about.
 */
export function summaryText(
  summary: MediaSummary,
  words: MediaSummaryWords,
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
