// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * ONE FILE OF THE CARD, read in the browser: its kind, its time, its place and a
 * thumbnail — and nothing of it leaves the machine but those (2026-10-01).
 *
 * `exif.ts` and `mp4.ts` are the pure halves and are tested in Node; this is the
 * glue that needs a browser (a canvas, an `<img>`, a `<video>`), so it is kept
 * thin and it never throws: a file that cannot be read becomes a row that says so.
 *
 * ## The thumbnail
 *
 * At most `THUMB_SIDE` px on its long side, WebP at 0,72 — 8-25 KB for a DJI
 * frame. Safari cannot ENCODE WebP (its `toBlob('image/webp')` hands back a PNG),
 * so whatever comes back that is not WebP is redone as JPEG. Anything over
 * `THUMB_BUDGET` is redrawn smaller once. The API checks both limits again.
 *
 * - a JPEG is decoded as it is, with its EXIF orientation;
 * - a DNG cannot be decoded by a browser, but DJI's carry a JPEG preview, which is
 *   what is drawn; one without a preview has no thumbnail, said, and still marks
 *   its moment;
 * - a video is drawn from its first half-second through `<video>` and a canvas; a
 *   codec the browser cannot play (HEVC on some machines) means no thumbnail.
 */

import { isTiff, readPhotoMeta, type WallMs } from './exif.ts';
import { readVideoMeta } from './mp4.ts';

export const THUMB_SIDE = 320;
/** Under the API's 64 KiB, with room for the multipart. */
export const THUMB_BUDGET = 60 * 1024;

export type CardKind = 'photo' | 'video';

const PHOTO = /\.(jpe?g|dng)$/i;
const VIDEO = /\.(mp4|mov)$/i;

export function kindOf(name: string): CardKind | null {
  if (PHOTO.test(name)) return 'photo';
  if (VIDEO.test(name)) return 'video';
  return null;
}

export interface CardRead {
  key: string;
  name: string;
  kind: CardKind;
  cameraMs: WallMs | null;
  durationMs: number | null;
  /** The file's own GPS (EXIF or DJI's XMP), when it carries one. */
  lat: number | null;
  lon: number | null;
  /** Drawn later, on demand: a reference to what can be drawn. */
  source: Blob | null;
  isVideo: boolean;
}

/** Read one file's metadata. Never throws. */
export async function readCardFile(file: File): Promise<CardRead | null> {
  const kind = kindOf(file.name);
  if (!kind) return null;
  const key = `${file.name}·${file.size}·${file.lastModified}`;
  const base: CardRead = {
    key,
    name: file.name,
    kind,
    cameraMs: null,
    durationMs: null,
    lat: null,
    lon: null,
    source: null,
    isVideo: kind === 'video',
  };
  try {
    if (kind === 'video') {
      const meta = await readVideoMeta(file);
      return { ...base, cameraMs: meta.createdMs, durationMs: meta.durationMs, source: file };
    }
    const head = new Uint8Array(await file.slice(0, 1024 * 1024).arrayBuffer());
    const meta = readPhotoMeta(head);
    const source = isTiff(head)
      ? meta.preview
        ? file.slice(meta.preview.offset, meta.preview.offset + meta.preview.length, 'image/jpeg')
        : null
      : file;
    return { ...base, cameraMs: meta.capturedMs, lat: meta.lat, lon: meta.lon, source };
  } catch {
    return base;
  }
}

function encode(canvas: HTMLCanvasElement, type: string, quality: number): Promise<Blob | null> {
  return new Promise((done) => canvas.toBlob((b) => done(b), type, quality));
}

async function shrink(draw: CanvasImageSource, w: number, h: number): Promise<Blob | null> {
  for (const side of [THUMB_SIDE, 240]) {
    const scale = Math.min(1, side / Math.max(w, h));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(w * scale));
    canvas.height = Math.max(1, Math.round(h * scale));
    const ctx = canvas.getContext('2d');
    if (!ctx) return null;
    ctx.drawImage(draw, 0, 0, canvas.width, canvas.height);
    let blob = await encode(canvas, 'image/webp', 0.72);
    if (!blob || blob.type !== 'image/webp') blob = await encode(canvas, 'image/jpeg', 0.72);
    if (blob && blob.size <= THUMB_BUDGET) return blob;
  }
  return null;
}

async function imageThumb(source: Blob): Promise<Blob | null> {
  try {
    const bitmap = await createImageBitmap(source, { imageOrientation: 'from-image' });
    try {
      return await shrink(bitmap, bitmap.width, bitmap.height);
    } finally {
      bitmap.close();
    }
  } catch {
    return null;
  }
}

function videoThumb(source: Blob): Promise<Blob | null> {
  return new Promise((done) => {
    const url = URL.createObjectURL(source);
    const video = document.createElement('video');
    let settled = false;
    const finish = (blob: Blob | null) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      video.removeAttribute('src');
      video.load();
      URL.revokeObjectURL(url);
      done(blob);
    };
    const timer = setTimeout(() => finish(null), 10_000);
    video.muted = true;
    video.playsInline = true;
    video.preload = 'auto';
    video.onerror = () => finish(null);
    video.onloadeddata = () => {
      video.currentTime = Math.min(0.5, (video.duration || 1) / 2);
    };
    video.onseeked = () => {
      void shrink(video, video.videoWidth, video.videoHeight).then(finish, () => finish(null));
    };
    video.src = url;
  });
}

/** The thumbnail of a file already read, or `null` when it cannot be drawn. */
export async function thumbnailOf(read: CardRead): Promise<Blob | null> {
  if (!read.source) return null;
  return read.isVideo ? videoThumb(read.source) : imageThumb(read.source);
}
