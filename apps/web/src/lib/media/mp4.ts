// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE START AND THE LENGTH OF A DRONE VIDEO, read in the browser (2026-10-01).
 *
 * An MP4 or a MOV off the card is gigabytes, and none of it is read except its
 * box headers and one box: `moov/mvhd`, the movie header, which carries the
 * container's `creation_time` (seconds since 1904-01-01) and its `duration` in
 * its own `timescale`. The walk asks the file for sixteen bytes at a time
 * (`Blob.slice`), so a 4 GB clip costs a handful of small reads wherever `moov`
 * sits — DJI writes it at the END.
 *
 * ## The zone of `creation_time` is not trusted, and does not need to be
 *
 * ISO 14496-12 says UTC; plenty of cameras write their local wall clock there.
 * The value is returned as a NAIVE moment, and the match (`match.ts`) calibrates
 * the videos against the record's own `video_start` marks — so whichever it is,
 * a constant offset falls out, and a whole number of hours between the videos and
 * the photos is detected and said rather than assumed.
 *
 * Import-free; `Blob` exists in Node too, so `node --test` reads it.
 */

import type { WallMs } from './exif.ts';

export interface VideoMeta {
  /** `mvhd.creation_time` as a naive wall clock, or `null` when absent or zero. */
  createdMs: WallMs | null;
  durationMs: number | null;
}

/** 1904-01-01T00:00:00Z in Unix milliseconds. */
const MAC_EPOCH_MS = Date.UTC(1904, 0, 1);

/** At most this many boxes are walked at one level: a real file has a dozen. */
const MAX_BOXES = 4096;

async function bytes(file: Blob, offset: number, length: number): Promise<Uint8Array> {
  return new Uint8Array(await file.slice(offset, offset + length).arrayBuffer());
}

function u32(b: Uint8Array, at: number): number {
  return ((b[at] << 24) | (b[at + 1] << 16) | (b[at + 2] << 8) | b[at + 3]) >>> 0;
}

function u64(b: Uint8Array, at: number): number {
  return u32(b, at) * 2 ** 32 + u32(b, at + 4);
}

/** The box called `type` among the children of `[from, to)`, as `[payload, end]`. */
async function findBox(
  file: Blob,
  from: number,
  to: number,
  type: string,
): Promise<[number, number] | null> {
  let at = from;
  for (let n = 0; n < MAX_BOXES && at + 8 <= to; n++) {
    const head = await bytes(file, at, 16);
    if (head.length < 8) return null;
    let size = u32(head, 0);
    const name = String.fromCharCode(head[4], head[5], head[6], head[7]);
    let header = 8;
    if (size === 1) {
      if (head.length < 16) return null;
      size = u64(head, 8);
      header = 16;
    } else if (size === 0) {
      size = to - at;
    }
    if (size < header) return null;
    if (name === type) return [at + header, Math.min(to, at + size)];
    at += size;
  }
  return null;
}

/** The container's start and length, or nulls when the file is not an ISO BMFF. */
export async function readVideoMeta(file: Blob): Promise<VideoMeta> {
  const none: VideoMeta = { createdMs: null, durationMs: null };
  const moov = await findBox(file, 0, file.size, 'moov');
  if (!moov) return none;
  const mvhd = await findBox(file, moov[0], moov[1], 'mvhd');
  if (!mvhd) return none;
  const b = await bytes(file, mvhd[0], Math.min(40, mvhd[1] - mvhd[0]));
  const version = b[0];
  let created: number;
  let scale: number;
  let duration: number;
  if (version === 1) {
    if (b.length < 32) return none;
    created = u64(b, 4);
    scale = u32(b, 20);
    duration = u64(b, 24);
  } else {
    if (b.length < 20) return none;
    created = u32(b, 4);
    scale = u32(b, 12);
    duration = u32(b, 16);
  }
  return {
    createdMs: created > 0 ? MAC_EPOCH_MS + created * 1000 : null,
    durationMs: scale > 0 && duration > 0 ? Math.round((duration / scale) * 1000) : null,
  };
}
