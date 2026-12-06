// SPDX-License-Identifier: AGPL-3.0-or-later
import { Directory, File, Paths } from 'expo-file-system';
import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';
import type { AersetClient } from '@/api/client';
import { refusalText } from '@/api/client';
import type { components } from '@/api/schema';
import { xhrTransport } from '@/import/api';
import { call, type Reply } from './api';
import type { LiveChecklist, LiveChecklistItem } from './model';

/**
 * «Vídeo del sitio antes de despegar» (#370) on the phone: the calls, the numbers
 * and the small decisions, with no pixel in them (`PreflightVideoCard.tsx` draws).
 *
 * Every SENTENCE of a clip — its status, its error, the observations, the
 * disclaimer, the notes, the proposals' title and hint — comes from the API in the
 * account's language and is shown as it comes. This module keeps no copy of any
 * of them; the phone's own words are only its chrome (`copy.live.preflightVideo`).
 *
 * ## The frontiers copied here, and why each one is
 *
 * The API refuses everything below with its own sentence (422 `preflight_video.*`,
 * read from `aerset_domain/preflight_video.py`). They are copied because each one
 * is decided BEFORE the request — the recorder stops itself at 30 s, the frames are
 * shrunk before they travel, and a 200 MB clip from the library is refused on the
 * phone instead of after a quarter of an hour of mobile data. When the API moves
 * one, its refusal still says the right thing; this side only uploads less.
 */
export type PreflightVideo = components['schemas']['PreflightVideoOut'];
export type PreflightFrame = components['schemas']['PreflightFrameOut'];
export type PreflightReading = components['schemas']['PreflightReadingOut'];
export type PreflightObservation = components['schemas']['PreflightObservationOut'];
export type PreflightProposal = components['schemas']['PreflightProposalOut'];

/** The recorder's ceiling, in seconds (`MAX_DURATION_MS = 30_000`). */
export const MAX_SECONDS = 30;
/** What the API accepts with its tolerance (`MAX_DURATION_MS + DURATION_TOLERANCE_MS`). */
export const MAX_DURATION_MS = 31_500;
/** 720p: enough to read cables, branches and people at 30 m, light enough for 4G. */
export const VIDEO_QUALITY = '720p' as const;
/**
 * 6 Mb/s: 30 s is ~22 MB, under half the API's 48 MiB. The platforms' 720p default
 * runs 10-12 Mb/s on Android, which put a full clip at ~45 MB — a hair from the cap.
 */
export const VIDEO_BITRATE = 6_000_000;
/** The API's cap on the clip (`MAX_VIDEO_BYTES`). */
export const MAX_VIDEO_BYTES = 48 * 1024 * 1024;
/** The recorder stops itself a little before it, so a clip it makes is never refused. */
export const RECORD_MAX_BYTES = 46 * 1024 * 1024;
/** Keyframes per clip (`MAX_FRAMES`), their longest side and their weight. */
export const FRAME_COUNT = 4;
export const FRAME_MAX_PX = 960;
export const FRAME_MAX_BYTES = 160 * 1024;
/** JPEG quality of a keyframe: ~70-120 kB at 960 px for a landscape. */
export const FRAME_COMPRESS = 0.7;
/** A second, lighter pass when the first one still weighs more than the API takes. */
export const FRAME_COMPRESS_RETRY = 0.5;
/** How often the card re-reads while a clip is queued or being read. */
export const POLL_MS = 4000;

/**
 * The moments of the keyframes: the CENTRES of four equal quarters (12.5, 37.5,
 * 62.5 and 87.5 % of the clip) — never the first or last frame, which is the hand
 * pressing the button. Integers in ms, inside the clip.
 */
export function keyframeMoments(durationMs: number, count: number = FRAME_COUNT): number[] {
  if (!Number.isFinite(durationMs) || durationMs <= 0 || count <= 0) return [];
  const out: number[] = [];
  for (let i = 0; i < count; i += 1) {
    const at = Math.round(((i + 0.5) / count) * durationMs);
    out.push(Math.min(Math.max(0, at), Math.max(0, Math.floor(durationMs) - 1)));
  }
  return out;
}

/** Still in the worker's hands: the card keeps polling. */
export function isWorking(video: Pick<PreflightVideo, 'status'>): boolean {
  return video.status === 'queued' || video.status === 'running';
}

/** Poll while ANY clip of the session is queued or being read; stop when none is. */
export function shouldPoll(videos: readonly Pick<PreflightVideo, 'status'>[]): boolean {
  return videos.some(isWorking);
}

/** The countdown of the recorder: whole seconds left, never below zero. */
export function secondsLeft(elapsedMs: number): number {
  return Math.max(0, MAX_SECONDS - Math.floor(Math.max(0, elapsedMs) / 1000));
}

/**
 * The duration sent with a clip the phone RECORDED, measured by the clock from
 * «grabar» to the recorder's answer: at least 1 ms and never past the ceiling the
 * recorder enforces (the clock includes the camera's start-up, a few hundred ms).
 */
export function recordedDuration(elapsedMs: number): number {
  return Math.min(MAX_SECONDS * 1000, Math.max(1, Math.round(elapsedMs)));
}

/** «segundo 4»: a moment in ms or s as the whole second a person reads. */
export function wholeSecond(ms: number): number {
  return Math.max(0, Math.round(ms / 1000));
}

/** The size a keyframe is shrunk to: the longest side at most `max`, or untouched. */
export function fitWithin(
  width: number,
  height: number,
  max: number = FRAME_MAX_PX,
): { width: number; height: number } | null {
  if (!(width > 0 && height > 0)) return null;
  const longest = Math.max(width, height);
  if (longest <= max) return null;
  const scale = max / longest;
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

/** The part's name and type from the file the camera or the library handed over. */
export function videoPart(
  uri: string,
  mimeType: string | null | undefined,
): {
  name: string;
  type: string;
} {
  const ext = (/\.([a-z0-9]+)(?:\?.*)?$/i.exec(uri)?.[1] ?? '').toLowerCase();
  if (mimeType === 'video/quicktime' || ext === 'mov') {
    return { name: 'site.mov', type: 'video/quicktime' };
  }
  if (mimeType === 'video/webm' || ext === 'webm') return { name: 'site.webm', type: 'video/webm' };
  return { name: 'site.mp4', type: 'video/mp4' };
}

/**
 * Why a clip from the LIBRARY is refused on the phone, or `null` when it may go.
 * A recorded clip never gets here: the recorder already stopped at both ceilings.
 */
export function libraryRefusal(asset: {
  duration?: number | null;
  fileSize?: number | null;
}): 'noDuration' | 'tooLong' | 'tooBig' | null {
  const duration = asset.duration ?? null;
  if (duration === null || !Number.isFinite(duration) || duration <= 0) return 'noDuration';
  if (duration > MAX_DURATION_MS) return 'tooLong';
  if (asset.fileSize != null && asset.fileSize > MAX_VIDEO_BYTES) return 'tooBig';
  return null;
}

/**
 * The checklist line a proposal would tick, or `null` when there is nothing to do:
 * no line behind it, a line the screen's checklist does not carry, or a line that
 * is ALREADY done — the «Marcar» button is hidden then. The screen's checklist is
 * the truth and not the proposal's `state`, which is a photograph of the moment
 * the video was read.
 */
export function markableItem(
  proposal: Pick<PreflightProposal, 'checklist_item_id'>,
  checklist: LiveChecklist | null,
): LiveChecklistItem | null {
  const id = proposal.checklist_item_id;
  if (!id || !checklist) return null;
  for (const phase of checklist.phases) {
    const item = phase.items.find((i) => i.id === id);
    if (item) return item.state === 'DONE' ? null : item;
  }
  return null;
}

/** The newest clip first: the one somebody just recorded is the one they look at. */
export function newestFirst(videos: readonly PreflightVideo[]): PreflightVideo[] {
  return [...videos].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
}

// ---- the keyframes ----------------------------------------------------------------

type Thumbnailer = (
  uri: string,
  options: { time: number; quality: number },
) => Promise<{ uri: string; width: number; height: number }>;

/**
 * `expo-video-thumbnails`, or `null` on a binary built before it was added.
 *
 * Its JavaScript calls `requireNativeModule` AT IMPORT, so a dev client (or a store
 * build reached by an update) without the native half throws right there — and an
 * `import` at the top of this file would take the whole of «Rodando» down with it.
 * The keyframes are OPTIONAL in the API, so without the module the clip simply
 * travels alone and the worker reads the video itself.
 */
export function loadThumbnailer(): Thumbnailer | null {
  try {
    const module = require('expo-video-thumbnails') as { getThumbnailAsync?: Thumbnailer };
    return typeof module.getThumbnailAsync === 'function' ? module.getThumbnailAsync : null;
  } catch {
    return null;
  }
}

/** Bytes of a local file, or `null` if the platform cannot say. */
function bytesOf(uri: string): number | null {
  try {
    const size = new File(uri).size;
    return typeof size === 'number' && Number.isFinite(size) ? size : null;
  } catch {
    return null;
  }
}

/** One keyframe as a JPEG the API takes (≤ 960 px, ≤ 160 KiB), or `null`. */
async function shrink(thumb: {
  uri: string;
  width: number;
  height: number;
}): Promise<string | null> {
  const size = fitWithin(thumb.width, thumb.height);
  for (const compress of [FRAME_COMPRESS, FRAME_COMPRESS_RETRY]) {
    const context = ImageManipulator.manipulate(thumb.uri);
    if (size) context.resize(size);
    const rendered = await context.renderAsync();
    const saved = await rendered.saveAsync({ format: SaveFormat.JPEG, compress });
    const bytes = bytesOf(saved.uri);
    // Unknown size: sent, and the API is the arbiter (it refuses with its sentence).
    if (bytes === null || bytes <= FRAME_MAX_BYTES) return saved.uri;
  }
  return null;
}

export type Keyframe = { uri: string; tMs: number };

/**
 * Up to four keyframes of a local clip, at `keyframeMoments`. Every failure costs
 * that frame and nothing else — no module, a moment the decoder cannot seek to, a
 * frame that will not shrink under the cap — and none of them blocks the upload.
 */
export async function extractKeyframes(
  videoUri: string,
  durationMs: number,
  thumbnailer: Thumbnailer | null = loadThumbnailer(),
): Promise<Keyframe[]> {
  if (!thumbnailer) return [];
  const out: Keyframe[] = [];
  for (const tMs of keyframeMoments(durationMs)) {
    try {
      const thumb = await thumbnailer(videoUri, { time: tMs, quality: 1 });
      const uri = await shrink(thumb);
      if (uri) out.push({ uri, tMs });
    } catch {
      // That moment only; see the docstring.
    }
  }
  return out;
}

// ---- the calls --------------------------------------------------------------------

export type Clip = {
  uri: string;
  mimeType: string | null;
  durationMs: number;
};

/**
 * Hand the clip and its keyframes to the API. Multipart through `xhrTransport` —
 * Expo's `fetch` cannot stream a `{ uri }` part (`src/import/api.ts` has the
 * measurement) — which is also what reports the upload's progress.
 */
export function uploadPreflightVideo(
  client: AersetClient,
  upload: {
    shootId: string;
    sessionId: string;
    clip: Clip;
    frames: readonly Keyframe[];
  },
  onProgress?: (fraction: number) => void,
): Promise<Reply<PreflightVideo>> {
  const form = new FormData();
  const part = videoPart(upload.clip.uri, upload.clip.mimeType);
  form.append('video', { uri: upload.clip.uri, ...part } as unknown as Blob);
  form.append('duration_ms', String(Math.round(upload.clip.durationMs)));
  upload.frames.forEach((frame, index) => {
    form.append('frames', {
      uri: frame.uri,
      name: `frame-${index + 1}.jpg`,
      type: 'image/jpeg',
    } as unknown as Blob);
    form.append('frame_t_ms', String(Math.round(frame.tMs)));
  });
  return call(() =>
    client.POST('/v1/shoots/{shoot_id}/sessions/{session_id}/preflight-videos', {
      params: { path: { shoot_id: upload.shootId, session_id: upload.sessionId } },
      body: form as never,
      bodySerializer: (b: unknown) => b as FormData,
      fetch: xhrTransport(form, (sent, total) => onProgress?.(Math.min(1, sent / total))),
    }),
  );
}

export function listPreflightVideos(
  client: AersetClient,
  shootId: string,
  sessionId: string,
): Promise<Reply<PreflightVideo[]>> {
  return call(() =>
    client.GET('/v1/shoots/{shoot_id}/sessions/{session_id}/preflight-videos', {
      params: { path: { shoot_id: shootId, session_id: sessionId } },
    }),
  );
}

/**
 * «Quitar el vídeo». Written apart from `call` because a 204 comes back from
 * `openapi-fetch` with `data: undefined`, which `call` reads as a refusal.
 */
export async function removePreflightVideo(
  client: AersetClient,
  shootId: string,
  videoId: string,
): Promise<Reply<null>> {
  try {
    const answer = await client.DELETE('/v1/shoots/{shoot_id}/preflight-videos/{video_id}', {
      params: { path: { shoot_id: shootId, video_id: videoId } },
    });
    if (answer.response?.ok) return { ok: true, data: null };
    const error = answer.error as unknown;
    const code =
      error && typeof error === 'object' && 'code' in error
        ? String((error as { code?: unknown }).code ?? '') || null
        : null;
    return {
      ok: false,
      status: answer.response?.status ?? null,
      detail: refusalText(error, '') || null,
      code,
    };
  } catch {
    return { ok: false, status: null, detail: null, code: null };
  }
}

/**
 * The local `file://` of one keyframe, or `null`. The image is behind the
 * credential and React Native's `<Image>` sends no header, so it is downloaded
 * with one into the cache — the path `src/projects/sketch.ts` measured. A frame
 * never changes under its id, so a copy already on disk is reused.
 */
export async function fetchFrame({
  baseUrl,
  token,
  frame,
}: {
  baseUrl: string;
  token: string | null;
  frame: Pick<PreflightFrame, 'id' | 'url'>;
}): Promise<string | null> {
  try {
    const folder = new Directory(Paths.cache, 'preflight-frames');
    if (!folder.exists) folder.create({ idempotent: true });
    const destination = new File(folder, `${frame.id}.jpg`);
    if (destination.exists && (destination.size ?? 0) > 0) return destination.uri;
    const url = /^https?:\/\//.test(frame.url) ? frame.url : `${baseUrl}${frame.url}`;
    const downloaded = await File.downloadFileAsync(url, destination, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      idempotent: true,
    });
    return downloaded.uri;
  } catch {
    return null;
  }
}
