// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#370): the pre-flight video of the site — its wire, and the arithmetic
 * the browser does around it.
 *
 * Before take-off the crew records up to thirty seconds turning around the point;
 * the API stores the clip and up to four keyframes the BROWSER drew, the worker
 * reads it, and what comes back is a reading to show and checklist lines to
 * PROPOSE. Nothing here decides anything about the place: every sentence a screen
 * paints (labels, the disclaimer, the notes, the status, the error) is composed by
 * the server in the account's language, so this module carries field NAMES and
 * numbers, never a word of copy.
 *
 * ## The wire
 *
 * A mirror of `apps/api/src/aerset_api/routes/preflight_video.py`, paired field by
 * field in `packages/shared-domain/tests/test_wire_field_names.py` (`WEB_PREFLIGHT`).
 * Like `lib/live.ts`, it lives beside the island and not in `api.ts`, which opens
 * with `astro:env/server` and cannot reach a browser.
 *
 * ## The door
 *
 * The browser never talks to `/v1`: every call goes to `/studio/api/rodando-video`
 * (`pages/studio/api/rodando-video.ts`), and a frame's `url` — an API path — is
 * rewritten to that same door by `frameSrc`.
 *
 * Import-free on purpose, so `node --test` reads it as it is.
 */

// --- the wire ------------------------------------------------------------------------

export type PreflightStatus = 'queued' | 'running' | 'done' | 'failed';

export interface PreflightFrame {
  id: string;
  /** Milliseconds into the clip. */
  t_ms: number;
  /** An API path (`/v1/shoots/…/frames/…`): the page reads it through `frameSrc`. */
  url: string;
}

export interface PreflightObservation {
  category: string;
  category_label: string;
  /** What the model says is SEEN, in the account's language. */
  seen: string;
  where: string | null;
  /** The second of the clip where it is best seen, when the model said one. */
  at_s: number | null;
  confidence: string;
  confidence_label: string;
}

export interface PreflightProposal {
  ref: string;
  /** The checklist line it names TODAY; `null` if the line was deleted since. */
  checklist_item_id: string | null;
  label: string;
  /** `TODO` / `DONE` / `N_A` when the server read it. */
  state: string | null;
  reason: string;
}

export interface PreflightReading {
  observations: PreflightObservation[];
  proposals: PreflightProposal[];
  withheld: number;
  withheld_note: string | null;
  nothing_flagged_note: string | null;
  disclaimer: string;
  proposals_title: string;
  proposals_hint: string;
  read_at: string | null;
}

export interface PreflightVideo {
  id: string;
  session_id: string;
  shoot_id: string;
  flight_id: string | null;
  status: PreflightStatus;
  status_label: string;
  error: string | null;
  error_code: string | null;
  created_at: string;
  by_me: boolean;
  duration_ms: number;
  video_bytes: number;
  video_available: boolean;
  video_expires_at: string;
  video_deleted_at: string | null;
  retention_note: string;
  frames: PreflightFrame[];
  reading: PreflightReading | null;
}

// --- the numbers (the server's, mirrored; the server still checks every one) --------

/** The owner's thirty seconds: the recorder stops itself here. */
export const MAX_RECORD_MS = 30_000;
/** The server's ceiling: thirty seconds and a half of slack for an encoder. */
export const MAX_DURATION_MS = 31_500;
/** The measured cap of `aerset_domain.preflight_video.MAX_VIDEO_BYTES`. */
export const MAX_VIDEO_BYTES = 48 * 1024 * 1024;
export const MAX_FRAMES = 4;
export const FRAME_MAX_PX = 960;
export const FRAME_MAX_BYTES = 160 * 1024;
/** Three takes per session: room to record again, not a gallery. */
export const MAX_VIDEOS_PER_SESSION = 3;
/** The recorder's ask: 720p, ≈ 9,4 MB for thirty seconds at 2,5 Mbit/s. */
export const RECORD_WIDTH = 1280;
export const RECORD_HEIGHT = 720;
export const RECORD_BITS_PER_SECOND = 2_500_000;
/** The first JPEG quality tried for a keyframe, and the one tried when it is too heavy. */
export const FRAME_QUALITY = 0.7;
export const FRAME_QUALITY_RETRY = 0.5;
/** How often the list is asked while a reading is on its way. */
export const POLL_EVERY_MS = 4_000;

/** The browser's door for the whole feature. */
export const ROUTE = '/studio/api/rodando-video';

// --- the helpers -------------------------------------------------------------------------

/**
 * Where the keyframes are drawn: 12,5 · 37,5 · 62,5 · 87,5 % of the clip — the
 * middle of each quarter, so a turn around the point lands one frame per side and
 * none on the first or last instant, which is the shaky one. Whole milliseconds,
 * inside the clip, and distinct (the server refuses two frames at one moment).
 */
export function keyframeMoments(durationMs: number, count: number = MAX_FRAMES): number[] {
  if (!Number.isFinite(durationMs) || durationMs <= 0 || count <= 0) return [];
  const last = Math.max(0, Math.floor(durationMs) - 1);
  const out: number[] = [];
  for (let i = 0; i < Math.min(count, MAX_FRAMES); i++) {
    const at = Math.min(last, Math.max(0, Math.round(((i + 0.5) / count) * durationMs)));
    if (!out.includes(at)) out.push(at);
  }
  return out;
}

/** The size a frame is drawn at: no side over `FRAME_MAX_PX`, never enlarged. */
export function frameSize(
  width: number,
  height: number,
  max: number = FRAME_MAX_PX,
): { width: number; height: number } | null {
  if (!(width > 0) || !(height > 0)) return null;
  const scale = Math.min(1, max / Math.max(width, height));
  return {
    width: Math.max(1, Math.round(width * scale)),
    height: Math.max(1, Math.round(height * scale)),
  };
}

const FRAME_PATH =
  /^\/v1\/shoots\/([0-9a-f-]{36})\/preflight-videos\/([0-9a-f-]{36})\/frames\/([0-9a-f-]{36})$/i;

/**
 * A frame's API path rewritten to the browser's door. A `data:` image passes as it
 * is (the development fixtures embed theirs); anything else is `null`, so a path
 * the door does not serve is never put in an `<img>`.
 */
export function frameSrc(url: string): string | null {
  if (url.startsWith('data:image/')) return url;
  const m = FRAME_PATH.exec(url);
  if (!m) return null;
  const q = new URLSearchParams({ shoot: m[1], video: m[2], frame: m[3] });
  return `${ROUTE}?${q.toString()}`;
}

/** Whether some reading is still on its way, i.e. the list is worth asking again. */
export function keepPolling(videos: readonly PreflightVideo[] | null): boolean {
  return Boolean(videos?.some((v) => v.status === 'queued' || v.status === 'running'));
}

/** Whether another take may be recorded in this session. */
export function canAddAnother(videos: readonly PreflightVideo[] | null): boolean {
  return (videos?.length ?? 0) < MAX_VIDEOS_PER_SESSION;
}

/**
 * The container the recorder writes: MP4/H.264 where the browser can (Safari, and
 * Chrome since it learned to), WebM otherwise. `undefined` lets the browser choose.
 */
export function pickRecordingType(isTypeSupported: (type: string) => boolean): string | undefined {
  for (const type of [
    'video/mp4;codecs=avc1',
    'video/mp4',
    'video/webm;codecs=vp9',
    'video/webm;codecs=vp8',
    'video/webm',
  ]) {
    try {
      if (isTypeSupported(type)) return type;
    } catch {
      // A browser that throws on a type it does not know has not got it.
    }
  }
  return undefined;
}

/** The file name the upload carries — the server sniffs the header, never the name. */
export function uploadName(type: string): string {
  if (type.includes('mp4')) return 'entorno.mp4';
  if (type.includes('quicktime')) return 'entorno.mov';
  return 'entorno.webm';
}

/** The upload's progress as a whole percentage, `null` while the total is unknown. */
export function percentOf(loaded: number, total: number): number | null {
  if (!(total > 0)) return null;
  return Math.max(0, Math.min(100, Math.floor((loaded / total) * 100)));
}

/** Seconds left on the recorder, rounded up so it reads 30 … 1 and never 0 too early. */
export function secondsLeft(elapsedMs: number, maxMs: number = MAX_RECORD_MS): number {
  return Math.max(0, Math.ceil((maxMs - Math.max(0, elapsedMs)) / 1000));
}

/** A clip's length in whole seconds, never zero for a clip that has a length. */
export function wholeSeconds(ms: number): number {
  return ms > 0 ? Math.max(1, Math.round(ms / 1000)) : 0;
}

/** Whether a proposal can still be ticked from here. */
export function canMark(
  proposal: PreflightProposal,
  done: (itemId: string) => boolean | undefined,
): boolean {
  const id = proposal.checklist_item_id;
  if (!id) return false;
  const local = done(id);
  if (local !== undefined) return !local;
  return proposal.state !== 'DONE' && proposal.state !== 'N_A';
}

// --- the browser's calls (fetch only; the upload with progress lives in the island) --

export type VideoAnswer<T> =
  | { ok: true; body: T }
  | { ok: false; status: number; detail: string | null; network: boolean };

async function call<T>(input: string, init?: RequestInit): Promise<VideoAnswer<T>> {
  let res: Response;
  try {
    res = await fetch(input, { credentials: 'same-origin', cache: 'no-store', ...init });
  } catch {
    return { ok: false, status: 0, detail: null, network: true };
  }
  if (res.ok) {
    if (res.status === 204) return { ok: true, body: undefined as T };
    try {
      return { ok: true, body: (await res.json()) as T };
    } catch {
      return { ok: false, status: res.status, detail: null, network: false };
    }
  }
  const refused = await problem(res);
  return { ok: false, ...refused, network: res.status === 502 || res.status === 504 };
}

/** The status and the server's sentence of a refusal (a 502 has no body). */
export async function problem(res: Response): Promise<{ status: number; detail: string | null }> {
  const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
  return {
    status: res.status,
    detail: typeof body?.detail === 'string' ? body.detail : null,
  };
}

/** The calls for ONE shoot. */
export function videoClient(shootId: string) {
  const shoot = encodeURIComponent(shootId);
  return {
    list: (sessionId: string) =>
      call<PreflightVideo[]>(`${ROUTE}?shoot=${shoot}&session=${encodeURIComponent(sessionId)}`),
    remove: (videoId: string) =>
      call<void>(`${ROUTE}?shoot=${shoot}&video=${encodeURIComponent(videoId)}`, {
        method: 'DELETE',
      }),
    uploadUrl: (sessionId: string) =>
      `${ROUTE}?shoot=${shoot}&session=${encodeURIComponent(sessionId)}`,
  };
}

/** A `videos` push of «Rodando»'s live socket (`VideosPushOut`, ADR-059). */
export interface SocketVideosPush {
  type: 'videos';
  /** The session the clips belong to: the open one, or the one that just ended. */
  session_id: string | null;
  videos: PreflightVideo[];
}
