// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The media library's wire (ADR-060, epic #383): what `/v1/media*` answers, as the
 * studio reads it. Crossed field by field against the API's models by
 * `test_wire_field_names.py`.
 *
 * NO imports, so the island can take it (the rule of `packages/numbers`), and the
 * upload's pure helpers live here too so `node --test` can pin them.
 */

export interface MediaItem {
  id: string;
  kind: 'photo' | 'video';
  content_type: string;
  original_filename: string;
  size_bytes: number;
  duration_ms: number | null;
  codec: string | null;
  /** What `canPlayType` is asked before offering «Reproducir»; null → «descárgalo». */
  playback_hint: string | null;
  width: number | null;
  height: number | null;
  poster_url: string | null;
  created_at: string;
}

export interface MediaStorageUsage {
  used_bytes: number;
  capacity_bytes: number;
  stored_bytes: number;
  reserved_bytes: number;
  extra_bytes: number;
}

export interface MediaDownloads {
  used_bytes: number;
  limit_bytes: number;
}

export interface MediaFileLimits {
  photo_max_bytes: number;
  video_max_bytes: number;
}

export interface MediaLibrary {
  items: MediaItem[];
  total: number;
  page: number;
  page_size: number;
  storage: MediaStorageUsage;
  downloads: MediaDownloads;
  file_limits: MediaFileLimits;
}

export interface MediaUpload {
  upload_id: string;
  session_url: string;
  chunk_bytes: number;
  expires_at: string;
}

export interface MediaDownload {
  url: string;
  expires_in_s: number;
}

/** The kinds the library takes, by content type: the API's `media.PHOTO_TYPES`/`VIDEO_TYPES`. */
export const PHOTO_TYPES = [
  'image/jpeg',
  'image/png',
  'image/webp',
  'image/heic',
  'image/heif',
  'image/x-adobe-dng',
  'image/dng',
] as const;
export const VIDEO_TYPES = ['video/mp4', 'video/quicktime'] as const;

/**
 * The content type to announce for a file. Browsers leave `type` empty for HEIC
 * and DNG on some systems, so the extension decides when the browser does not.
 */
export function contentTypeOf(name: string, browserType: string): string | null {
  const t = (browserType || '').toLowerCase();
  if ((PHOTO_TYPES as readonly string[]).includes(t)) return t;
  if ((VIDEO_TYPES as readonly string[]).includes(t)) return t;
  const ext = name.toLowerCase().split('.').pop() ?? '';
  const byExt: Record<string, string> = {
    jpg: 'image/jpeg',
    jpeg: 'image/jpeg',
    png: 'image/png',
    webp: 'image/webp',
    heic: 'image/heic',
    heif: 'image/heif',
    dng: 'image/x-adobe-dng',
    mp4: 'video/mp4',
    m4v: 'video/mp4',
    mov: 'video/quicktime',
  };
  return byExt[ext] ?? null;
}

/** `photo`/`video` for a content type, or null. */
export function kindOf(contentType: string): 'photo' | 'video' | null {
  if ((PHOTO_TYPES as readonly string[]).includes(contentType)) return 'photo';
  if ((VIDEO_TYPES as readonly string[]).includes(contentType)) return 'video';
  return null;
}

/**
 * The byte ranges a resumable upload sends, `[start, endExclusive)`, each a
 * multiple of 256 KiB but the last — what GCS requires.
 */
export function chunks(total: number, chunk: number): Array<[number, number]> {
  const size = Math.max(256 * 1024, Math.floor(chunk / (256 * 1024)) * 256 * 1024);
  const out: Array<[number, number]> = [];
  for (let start = 0; start < total; start += size)
    out.push([start, Math.min(total, start + size)]);
  return out;
}

/**
 * Where a resumable session says it is: the `Range: bytes=0-N` of a 308 means the
 * next byte to send is N+1; no header means nothing has arrived.
 */
export function nextByte(range: string | null): number {
  const m = /bytes=0-(\d+)/.exec(range ?? '');
  return m ? Number(m[1]) + 1 : 0;
}

/** `183400` → `3:03`; `3720000` → `1:02:00`. */
export function formatDuration(ms: number | null): string | null {
  if (ms === null || ms < 0) return null;
  const s = Math.round(ms / 1000);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`;
}
