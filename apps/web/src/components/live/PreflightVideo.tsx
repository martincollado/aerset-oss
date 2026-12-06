// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#370): the video of the site before take-off — recorded or uploaded
 * here, read by the worker, and shown beside the checklist it never blocks.
 *
 * ## What lives where
 *
 * - The STATE is one hook, `usePreflightVideo`, called once by `RodandoScreen`: the
 *   tablet bar and the phone card are two views of the same recorder, the same list
 *   and the same poll — two hooks would be two cameras and two pollers.
 * - The WIRE and its arithmetic are `lib/preflight-video.ts` (keyframe moments, the
 *   frame door, when to poll, the recorder's numbers), tested with `node --test`.
 * - The WORDS about the place are the server's: category, confidence, the
 *   disclaimer, the notes, the status, a refusal. This file carries the chrome
 *   (`PreflightVideoMessages`) and nothing that names what the video shows.
 *
 * ## It advises and never ticks (#223)
 *
 * A proposal is a checklist line the video MAY help with; «Marcar» ticks it through
 * the SAME path every other tick takes (`RodandoScreen::tickItem`: a session event,
 * queued when offline). Nothing is ticked by the reading. Confidence is a label, never
 * a colour: there is no green and no red verdict here.
 *
 * ## Async, always
 *
 * Recording, drawing the keyframes, uploading and the reading all run beside the
 * checklist: the panel sits under the map on a tablet (its reading opens OVER the
 * map, never over the column) and below the checklist on a phone.
 */

import { Camera, Check, Square, Upload, X } from 'lucide-react';
import { type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import type { PreflightVideoMessages } from '@/lib/i18n/messages';
import type { LiveChecklist, LiveChecklistItem } from '@/lib/live';
import { readVideoMeta } from '@/lib/media/mp4';
import {
  canAddAnother,
  canMark,
  FRAME_MAX_BYTES,
  FRAME_QUALITY,
  FRAME_QUALITY_RETRY,
  frameSize,
  frameSrc,
  keepPolling,
  keyframeMoments,
  MAX_DURATION_MS,
  MAX_RECORD_MS,
  MAX_VIDEO_BYTES,
  POLL_EVERY_MS,
  type PreflightProposal,
  type PreflightVideo,
  percentOf,
  pickRecordingType,
  problem,
  RECORD_BITS_PER_SECOND,
  RECORD_HEIGHT,
  RECORD_WIDTH,
  type SocketVideosPush,
  secondsLeft,
  uploadName,
  videoClient,
  wholeSeconds,
} from '@/lib/preflight-video';

// --- the state -----------------------------------------------------------------------

export type Capture =
  | { kind: 'idle' }
  | { kind: 'starting' }
  | { kind: 'recording'; elapsedMs: number }
  | { kind: 'preparing' }
  | { kind: 'uploading'; percent: number | null }
  | { kind: 'error'; message: string };

/** DEVELOPMENT ONLY (`?fixture=…&video=…` in `rodando.astro`): a frozen state. */
export interface PreflightVideoFixture {
  videos: PreflightVideo[];
  capture?: Capture;
  open?: boolean;
  /** The frames could not be drawn (the note under the progress). */
  noFrames?: boolean;
}

interface Options {
  shootId: string;
  /** The open session, or the ended one whose record is shown. */
  sessionId: string | null;
  /** The session is OPEN: recording, uploading, removing and ticking are offered. */
  live: boolean;
  copy: PreflightVideoMessages;
  /** The live socket is connected (ADR-059): the list arrives by `ingest`, nothing polls. */
  socketLive?: boolean;
  fixture?: PreflightVideoFixture | null;
}

export interface PreflightVideoState {
  copy: PreflightVideoMessages;
  live: boolean;
  /** Worth painting: an open session, or an ended one that has videos. */
  visible: boolean;
  videos: PreflightVideo[] | null;
  listFailed: boolean;
  capture: Capture;
  noFrames: boolean;
  stream: MediaStream | null;
  open: boolean;
  setOpen: (open: boolean) => void;
  record: () => void;
  stop: () => void;
  cancel: () => void;
  pickFile: (file: File) => void;
  dismissError: () => void;
  refresh: () => void;
  asking: string | null;
  ask: (videoId: string | null) => void;
  removing: string | null;
  remove: (videoId: string) => void;
  removeError: string | null;
  /** A `videos` push of the live socket. */
  ingest: (push: SocketVideosPush) => void;
}

/** The checklist line a proposal names, so «Marcar» can take the screen's own path. */
export function checklistItem(
  checklist: LiveChecklist | null,
  id: string,
): LiveChecklistItem | undefined {
  return checklist?.phases.flatMap((p) => p.items).find((i) => i.id === id);
}

/** Whether that line is closed on THIS screen (`undefined` when it is not in the list). */
export function checklistDone(checklist: LiveChecklist | null, id: string): boolean | undefined {
  const item = checklistItem(checklist, id);
  return item ? item.state !== 'TODO' : undefined;
}

function once(el: HTMLMediaElement, event: string, ms: number): Promise<boolean> {
  return new Promise((resolve) => {
    let timer = 0;
    const finish = (ok: boolean) => {
      window.clearTimeout(timer);
      el.removeEventListener(event, yes);
      el.removeEventListener('error', no);
      resolve(ok);
    };
    const yes = () => finish(true);
    const no = () => finish(false);
    timer = window.setTimeout(() => finish(false), ms);
    el.addEventListener(event, yes);
    el.addEventListener('error', no);
  });
}

function jpeg(canvas: HTMLCanvasElement, quality: number): Promise<Blob | null> {
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
}

/**
 * The clip's length and up to four keyframes, drawn in THIS browser (a hidden video
 * and a canvas). A frame the browser cannot decode, or that weighs more than the
 * server takes, is skipped: frames are optional and the reading uses the video.
 */
async function readClip(
  blob: Blob,
  knownMs: number | null,
): Promise<{ durationMs: number | null; frames: { blob: Blob; tMs: number }[] }> {
  const url = URL.createObjectURL(blob);
  const video = document.createElement('video');
  video.muted = true;
  video.playsInline = true;
  video.preload = 'auto';
  video.src = url;
  try {
    let durationMs = knownMs;
    const meta = await once(video, 'loadedmetadata', 8_000);
    if (meta && durationMs === null) {
      let seconds = video.duration;
      if (!Number.isFinite(seconds)) {
        // A WebM from a recorder has no length in its header until it is sought.
        video.currentTime = 1e9;
        await once(video, 'durationchange', 3_000);
        seconds = video.duration;
        video.currentTime = 0;
      }
      if (Number.isFinite(seconds) && seconds > 0) durationMs = Math.round(seconds * 1000);
    }
    if (durationMs === null)
      durationMs = (await readVideoMeta(blob).catch(() => null))?.durationMs ?? null;
    if (!meta || durationMs === null || durationMs > MAX_DURATION_MS)
      return { durationMs, frames: [] };
    if (video.readyState < 2) await once(video, 'loadeddata', 5_000);
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    const frames: { blob: Blob; tMs: number }[] = [];
    if (!context) return { durationMs, frames };
    for (const tMs of keyframeMoments(durationMs)) {
      video.currentTime = tMs / 1000;
      if (!(await once(video, 'seeked', 4_000))) continue;
      const size = frameSize(video.videoWidth, video.videoHeight);
      if (!size) continue;
      canvas.width = size.width;
      canvas.height = size.height;
      try {
        context.drawImage(video, 0, 0, size.width, size.height);
      } catch {
        continue;
      }
      let frame = await jpeg(canvas, FRAME_QUALITY);
      if (frame && frame.size > FRAME_MAX_BYTES) frame = await jpeg(canvas, FRAME_QUALITY_RETRY);
      if (frame && frame.size <= FRAME_MAX_BYTES) frames.push({ blob: frame, tMs });
    }
    return { durationMs, frames };
  } catch {
    return { durationMs: knownMs, frames: [] };
  } finally {
    video.removeAttribute('src');
    video.load();
    URL.revokeObjectURL(url);
  }
}

export function usePreflightVideo({
  shootId,
  sessionId,
  live,
  copy,
  socketLive = false,
  fixture = null,
}: Options): PreflightVideoState {
  const client = useRef(videoClient(shootId));
  client.current = videoClient(shootId);
  const [videos, setVideos] = useState<PreflightVideo[] | null>(fixture ? fixture.videos : null);
  const [listFailed, setListFailed] = useState(false);
  const [capture, setCapture] = useState<Capture>(fixture?.capture ?? { kind: 'idle' });
  const [noFrames, setNoFrames] = useState(Boolean(fixture?.noFrames));
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [open, setOpen] = useState(Boolean(fixture?.open));
  const [asking, ask] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState<string | null>(null);

  const recorder = useRef<MediaRecorder | null>(null);
  const cancelled = useRef(false);
  const ticker = useRef(0);
  const xhr = useRef<XMLHttpRequest | null>(null);
  const waiting = useRef(false);
  const videosRef = useRef(videos);
  videosRef.current = videos;

  const refresh = useCallback(async () => {
    if (fixture || !sessionId) return;
    const answer = await client.current.list(sessionId);
    if (answer.ok) {
      setVideos(answer.body);
      setListFailed(false);
    } else {
      setListFailed(true);
      setVideos((v) => v ?? []);
    }
  }, [fixture, sessionId]);

  // A push for a session this hook has not switched to yet (the screen is a render behind).
  const pushed = useRef<SocketVideosPush | null>(null);
  const sessionRef = useRef(sessionId);
  sessionRef.current = sessionId;
  const ingest = useCallback(
    (push: SocketVideosPush) => {
      if (fixture) return;
      if (push.session_id !== sessionRef.current) {
        pushed.current = push;
        return;
      }
      setVideos(push.videos);
      setListFailed(false);
    },
    [fixture],
  );

  // The first read, and again when the session changes (an ended session's record) —
  // from a push that came first, or from the API while the live socket is down.
  useEffect(() => {
    if (fixture || !sessionId) return;
    const held = pushed.current;
    if (held && held.session_id === sessionId) {
      pushed.current = null;
      setVideos(held.videos);
      setListFailed(false);
      return;
    }
    void refresh();
  }, [fixture, sessionId, refresh]);

  // The poll — the FALLBACK of the live socket (ADR-059): only while it is down, only
  // while a reading is on its way, and never with the tab hidden.
  useEffect(() => {
    if (fixture || !sessionId || socketLive || !keepPolling(videos)) return;
    const id = window.setTimeout(() => {
      if (document.visibilityState === 'visible') void refresh();
      else waiting.current = true;
    }, POLL_EVERY_MS);
    return () => window.clearTimeout(id);
  }, [fixture, sessionId, socketLive, videos, refresh]);

  useEffect(() => {
    if (fixture) return;
    const onVisible = () => {
      if (document.visibilityState !== 'visible' || !waiting.current) return;
      waiting.current = false;
      if (keepPolling(videosRef.current)) void refresh();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [fixture, refresh]);

  const stopTracks = useCallback(() => {
    window.clearInterval(ticker.current);
    setStream((s) => {
      for (const track of s?.getTracks() ?? []) track.stop();
      return null;
    });
  }, []);

  // Leaving the screen stops the camera and abandons an upload in flight.
  useEffect(
    () => () => {
      cancelled.current = true;
      if (recorder.current && recorder.current.state !== 'inactive') recorder.current.stop();
      window.clearInterval(ticker.current);
      xhr.current?.abort();
    },
    [],
  );
  useEffect(
    () => () => {
      for (const track of stream?.getTracks() ?? []) track.stop();
    },
    [stream],
  );

  const fail = useCallback((message: string) => setCapture({ kind: 'error', message }), []);

  const upload = useCallback(
    (form: FormData) => {
      if (!sessionId) return;
      setCapture({ kind: 'uploading', percent: 0 });
      const request = new XMLHttpRequest();
      xhr.current = request;
      request.open('POST', client.current.uploadUrl(sessionId));
      request.upload.onprogress = (e) =>
        setCapture({ kind: 'uploading', percent: percentOf(e.loaded, e.total) });
      request.onerror = () => fail(copy.uploadOffline);
      request.onload = () => {
        xhr.current = null;
        if (request.status === 201) {
          try {
            const created = JSON.parse(request.responseText) as PreflightVideo;
            setVideos((v) => [...(v ?? []).filter((x) => x.id !== created.id), created]);
          } catch {
            void refresh();
          }
          setCapture({ kind: 'idle' });
          setOpen(true);
          return;
        }
        if (request.status === 502 || request.status === 504) {
          fail(copy.uploadOffline);
          return;
        }
        void problem(new Response(request.responseText || null, { status: request.status })).then(
          ({ detail }) => fail(detail ?? copy.uploadFailed),
        );
      };
      request.send(form);
    },
    [sessionId, copy, fail, refresh],
  );

  const process = useCallback(
    async (blob: Blob, knownMs: number | null, type: string) => {
      setCapture({ kind: 'preparing' });
      setNoFrames(false);
      if (blob.size > MAX_VIDEO_BYTES) return fail(copy.tooBig);
      if (blob.size === 0) return fail(copy.notAVideo);
      const clip = await readClip(blob, knownMs);
      if (cancelled.current) return;
      if (clip.durationMs === null) return fail(copy.unreadable);
      if (clip.durationMs > MAX_DURATION_MS) return fail(copy.tooLong);
      setNoFrames(clip.frames.length === 0);
      const form = new FormData();
      form.append('video', blob, uploadName(type));
      form.append('duration_ms', String(Math.max(1, Math.min(MAX_DURATION_MS, clip.durationMs))));
      for (const frame of clip.frames) {
        form.append('frames', frame.blob, `frame-${frame.tMs}.jpg`);
        form.append('frame_t_ms', String(frame.tMs));
      }
      upload(form);
    },
    [copy, fail, upload],
  );

  const record = useCallback(async () => {
    if (!live || fixture) return;
    if (!navigator.mediaDevices?.getUserMedia) return fail(copy.noCamera);
    if (typeof MediaRecorder === 'undefined') return fail(copy.noRecorder);
    setOpen(true);
    setCapture({ kind: 'starting' });
    cancelled.current = false;
    let media: MediaStream;
    try {
      media = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: 'environment' },
          width: { ideal: RECORD_WIDTH },
          height: { ideal: RECORD_HEIGHT },
        },
        audio: false,
      });
    } catch (e) {
      const name = (e as { name?: string })?.name;
      return fail(
        name === 'NotAllowedError' || name === 'SecurityError' ? copy.cameraDenied : copy.noCamera,
      );
    }
    const type = pickRecordingType((t) => MediaRecorder.isTypeSupported(t));
    let rec: MediaRecorder;
    try {
      rec = new MediaRecorder(media, {
        ...(type ? { mimeType: type } : {}),
        videoBitsPerSecond: RECORD_BITS_PER_SECOND,
      });
    } catch {
      for (const track of media.getTracks()) track.stop();
      return fail(copy.noRecorder);
    }
    const chunks: Blob[] = [];
    const startedAt = Date.now();
    rec.ondataavailable = (e) => {
      if (e.data.size > 0) chunks.push(e.data);
    };
    rec.onstop = () => {
      stopTracks();
      recorder.current = null;
      if (cancelled.current) {
        setCapture({ kind: 'idle' });
        return;
      }
      const mime = rec.mimeType || type || 'video/webm';
      void process(
        new Blob(chunks, { type: mime }),
        Math.min(MAX_RECORD_MS, Date.now() - startedAt),
        mime,
      );
    };
    recorder.current = rec;
    setStream(media);
    rec.start(1_000);
    setCapture({ kind: 'recording', elapsedMs: 0 });
    ticker.current = window.setInterval(() => {
      const elapsedMs = Date.now() - startedAt;
      if (elapsedMs >= MAX_RECORD_MS) {
        window.clearInterval(ticker.current);
        if (rec.state !== 'inactive') rec.stop();
      }
      setCapture((c) => (c.kind === 'recording' ? { kind: 'recording', elapsedMs } : c));
    }, 250);
  }, [live, fixture, copy, fail, process, stopTracks]);

  const stop = useCallback(() => {
    const rec = recorder.current;
    if (rec && rec.state !== 'inactive') rec.stop();
  }, []);

  const cancel = useCallback(() => {
    cancelled.current = true;
    const rec = recorder.current;
    if (rec && rec.state !== 'inactive') rec.stop();
    else stopTracks();
    xhr.current?.abort();
    xhr.current = null;
    setCapture({ kind: 'idle' });
  }, [stopTracks]);

  const pickFile = useCallback(
    (file: File) => {
      if (!live || fixture) return;
      cancelled.current = false;
      if (file.type && !file.type.startsWith('video/')) return fail(copy.notAVideo);
      setOpen(true);
      void process(file, null, file.type || 'video/mp4');
    },
    [live, fixture, copy, fail, process],
  );

  const remove = useCallback(
    async (videoId: string) => {
      if (fixture) return;
      setRemoving(videoId);
      setRemoveError(null);
      const answer = await client.current.remove(videoId);
      setRemoving(null);
      ask(null);
      if (answer.ok || answer.status === 404) {
        setVideos((v) => (v ?? []).filter((x) => x.id !== videoId));
      } else {
        setRemoveError(answer.detail ?? copy.removeFailed);
      }
    },
    [fixture, copy],
  );

  return {
    copy,
    live,
    visible: Boolean(sessionId) && (live || (videos?.length ?? 0) > 0),
    videos,
    listFailed,
    capture,
    noFrames,
    stream,
    open,
    setOpen,
    record: () => void record(),
    stop,
    cancel,
    pickFile,
    dismissError: () => setCapture({ kind: 'idle' }),
    refresh: () => void refresh(),
    asking,
    ask,
    removing,
    remove: (id) => void remove(id),
    removeError,
    ingest,
  };
}

// --- the pieces both layouts use --------------------------------------------------------

const BTN =
  'inline-flex items-center justify-center gap-2 rounded-lg font-mono tracking-[0.1em] uppercase transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground disabled:opacity-60';
const BTN_PRIMARY = `${BTN} bg-foreground text-background hover:bg-foreground/90`;
const BTN_OUTLINE = `${BTN} border border-control-border bg-muted text-foreground hover:bg-accent`;
const BTN_DANGER = `${BTN} bg-destructive text-background hover:bg-destructive/90`;
const BTN_QUIET = `${BTN} text-foreground underline-offset-4 hover:underline`;
const META = 'font-mono text-[11px] tracking-[0.14em] uppercase';

interface ViewProps {
  video: PreflightVideoState;
  /** Ticks a checklist line through the screen's own path (`tickItem`). */
  onMark: (itemId: string) => void;
  /** Whether a line is closed on this screen (`undefined` = not in the list). */
  isDone: (itemId: string) => boolean | undefined;
}

/** The single line that says where the video stands: for the bar and for the card. */
function statusLine(v: PreflightVideoState): { text: string; tone: 'muted' | 'ink' | 'danger' } {
  const c = v.copy;
  switch (v.capture.kind) {
    case 'starting':
      return { text: c.askingCamera, tone: 'ink' };
    case 'recording':
      return {
        text: `${c.recordingBefore}${secondsLeft(v.capture.elapsedMs)}${c.recordingAfter}`,
        tone: 'ink',
      };
    case 'preparing':
      return { text: c.preparing, tone: 'ink' };
    case 'uploading':
      return {
        text:
          v.capture.percent === null
            ? c.uploadingBefore.trim()
            : `${c.uploadingBefore}${v.capture.percent}${c.uploadingAfter}`,
        tone: 'ink',
      };
    case 'error':
      return { text: v.capture.message, tone: 'danger' };
  }
  if (v.listFailed) return { text: c.listFailed, tone: 'danger' };
  const last = v.videos?.at(-1);
  if (!last) return { text: v.live ? c.empty : c.recordTitle, tone: 'muted' };
  if (last.status === 'failed') return { text: last.error ?? last.status_label, tone: 'danger' };
  if (last.status === 'done' && last.reading) {
    const seen = last.reading.observations.length;
    const proposed = last.reading.proposals.length;
    return {
      text: [
        `${c.takeBefore}${v.videos?.length ?? 1}`,
        `${seen}${seen === 1 ? c.observationsOne : c.observationsMany}`,
        `${proposed}${proposed === 1 ? c.proposalsOne : c.proposalsMany}`,
      ].join(' · '),
      tone: 'ink',
    };
  }
  return { text: last.status_label, tone: 'ink' };
}

const TONE = { muted: 'text-muted-foreground', ink: 'text-foreground', danger: 'text-destructive' };

function busy(v: PreflightVideoState): boolean {
  return ['starting', 'recording', 'preparing', 'uploading'].includes(v.capture.kind);
}

function Running({ label }: { label: string }) {
  return (
    <span className="inline-flex items-center gap-2" data-intrinsic-width>
      <span
        aria-hidden="true"
        className="bg-foreground size-2 shrink-0 rounded-full motion-safe:animate-pulse"
      />
      {label}
    </span>
  );
}

/** «Grabar» and «Subir un vídeo», or why there is no room for another take. */
function Actions({ v, phone }: { v: PreflightVideoState; phone?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  const c = v.copy;
  if (!v.live) return null;
  if (!canAddAnother(v.videos)) {
    return <p className="text-muted-foreground text-sm">{c.limitReached}</p>;
  }
  const first = (v.videos?.length ?? 0) === 0;
  const size = phone ? 'h-12 px-4 text-xs' : 'h-11 px-4 text-xs';
  return (
    <div
      className={
        phone ? 'relative grid grid-cols-1 gap-2.5' : 'relative flex flex-wrap items-center gap-2.5'
      }
    >
      <button
        type="button"
        className={`${BTN_PRIMARY} ${size}`}
        onClick={v.record}
        disabled={busy(v)}
      >
        <Camera aria-hidden="true" className="size-4" />
        {first ? c.record : c.recordAnother}
      </button>
      <button
        type="button"
        className={`${BTN_OUTLINE} ${size}`}
        onClick={() => input.current?.click()}
        disabled={busy(v)}
      >
        <Upload aria-hidden="true" className="size-4" />
        {c.upload}
      </button>
      <input
        ref={input}
        type="file"
        accept="video/*"
        capture="environment"
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e) => {
          const file = e.currentTarget.files?.[0];
          e.currentTarget.value = '';
          if (file) v.pickFile(file);
        }}
      />
    </div>
  );
}

/** The live camera while recording, with the countdown and «Parar». */
function Recorder({ v }: { v: PreflightVideoState }) {
  const preview = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    if (preview.current) preview.current.srcObject = v.stream;
  }, [v.stream]);
  if (v.capture.kind !== 'recording' && v.capture.kind !== 'starting') return null;
  const left = v.capture.kind === 'recording' ? secondsLeft(v.capture.elapsedMs) : null;
  const progress =
    v.capture.kind === 'recording' ? Math.min(1, v.capture.elapsedMs / MAX_RECORD_MS) : 0;
  return (
    <div className="space-y-2.5">
      <div className="relative overflow-hidden rounded-xl bg-black">
        <video
          ref={preview}
          aria-label={v.copy.previewLabel}
          className="aspect-video max-h-[52vh] w-full object-cover"
          autoPlay
          muted
          playsInline
        />
        {left !== null && (
          <p
            aria-hidden="true"
            className="bg-background/90 text-foreground absolute top-3 left-3 rounded-md px-3 py-1.5 font-mono text-sm tracking-[0.14em] tabular-nums"
            data-intrinsic-width
          >
            <span className="bg-destructive mr-2 inline-block size-2.5 rounded-full motion-safe:animate-pulse" />
            {left}
            {v.copy.secondsUnit}
          </p>
        )}
      </div>
      <div className="bg-muted h-1.5 overflow-hidden rounded-full" aria-hidden="true">
        <span
          className="bg-foreground block h-full transition-[width] duration-200 motion-reduce:transition-none"
          style={{ width: `${progress * 100}%` }}
        />
      </div>
      <div className="flex flex-wrap items-center gap-2.5">
        <button
          type="button"
          className={`${BTN_PRIMARY} h-12 min-w-0 flex-1 px-5 text-sm`}
          onClick={v.stop}
          disabled={v.capture.kind !== 'recording'}
        >
          <Square aria-hidden="true" className="size-4" />
          {v.copy.stop}
        </button>
        <button type="button" className={`${BTN_OUTLINE} h-12 px-5 text-xs`} onClick={v.cancel}>
          {v.copy.cancel}
        </button>
      </div>
    </div>
  );
}

/** The status line, the upload's bar, and the browser's own failure with its way out. */
function Progress({ v }: { v: PreflightVideoState }) {
  const line = statusLine(v);
  const c = v.copy;
  const uploading = v.capture.kind === 'uploading' ? v.capture.percent : null;
  return (
    <div className="space-y-2">
      <p
        role="status"
        aria-live={v.capture.kind === 'recording' ? 'off' : 'polite'}
        className={`text-sm leading-snug ${TONE[line.tone]}`}
      >
        {v.capture.kind === 'preparing' || v.capture.kind === 'uploading' ? (
          <Running label={line.text} />
        ) : (
          line.text
        )}
      </p>
      {v.capture.kind === 'uploading' && (
        <div className="bg-muted h-1.5 overflow-hidden rounded-full" aria-hidden="true">
          <span
            className="bg-foreground block h-full transition-[width] duration-200 motion-reduce:transition-none"
            style={{ width: `${uploading ?? 0}%` }}
          />
        </div>
      )}
      {v.noFrames && (v.capture.kind === 'uploading' || v.capture.kind === 'idle') && (
        <p className="text-muted-foreground text-xs">{c.noFrames}</p>
      )}
      {v.capture.kind === 'uploading' && (
        <button type="button" className={`${BTN_QUIET} h-9 px-0 text-xs`} onClick={v.cancel}>
          {c.cancel}
        </button>
      )}
      {v.capture.kind === 'error' && (
        <button
          type="button"
          className={`${BTN_OUTLINE} h-10 px-4 text-xs`}
          onClick={v.dismissError}
          data-intrinsic-width
        >
          {c.retry}
        </button>
      )}
      {v.listFailed && v.capture.kind === 'idle' && (
        <button
          type="button"
          className={`${BTN_OUTLINE} h-10 px-4 text-xs`}
          onClick={v.refresh}
          data-intrinsic-width
        >
          {c.retry}
        </button>
      )}
    </div>
  );
}

function clock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ''
    : d.toLocaleTimeString('es-ES', {
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
        timeZone: 'Europe/Madrid',
      });
}

function Frames({ video, copy }: { video: PreflightVideo; copy: PreflightVideoMessages }) {
  const shown = video.frames
    .map((f) => ({ ...f, src: frameSrc(f.url) }))
    .filter((f): f is typeof f & { src: string } => f.src !== null);
  if (shown.length === 0) return null;
  const cols =
    shown.length === 1
      ? 'grid-cols-1'
      : shown.length === 2
        ? 'grid-cols-2'
        : shown.length === 3
          ? 'grid-cols-3'
          : 'grid-cols-2 @[30rem]:grid-cols-4';
  return (
    <figure className="space-y-1.5">
      <figcaption className={`text-muted-foreground ${META}`}>{copy.framesTitle}</figcaption>
      <ul className={`grid gap-2 ${cols}`}>
        {shown.map((f) => {
          const second = Math.round(f.t_ms / 1000);
          return (
            <li key={f.id} className="min-w-0">
              <img
                src={f.src}
                alt={`${copy.frameAltBefore}${second}`}
                loading="lazy"
                className="bg-muted aspect-video w-full rounded-md object-cover"
              />
              <p className={`text-muted-foreground mt-1 ${META} tabular-nums`}>
                {copy.secondBefore}
                {second}
              </p>
            </li>
          );
        })}
      </ul>
    </figure>
  );
}

function Proposal({
  proposal,
  copy,
  markable,
  live,
  onMark,
}: {
  proposal: PreflightProposal;
  copy: PreflightVideoMessages;
  markable: boolean;
  live: boolean;
  onMark: (id: string) => void;
}) {
  const id = proposal.checklist_item_id;
  return (
    <li className="border-border flex items-start gap-3 border-t py-2.5 first:border-t-0">
      <div className="min-w-0 flex-1">
        <p className="text-base leading-snug font-medium break-words">{proposal.label}</p>
        <p className="text-muted-foreground mt-0.5 text-sm leading-snug break-words">
          {proposal.reason}
        </p>
      </div>
      {live && id && markable && (
        <button
          type="button"
          className={`${BTN_OUTLINE} h-11 shrink-0 px-4 text-xs`}
          onClick={() => onMark(id)}
          aria-label={`${copy.markLabelBefore}${proposal.label}`}
          data-intrinsic-width
        >
          {copy.mark}
        </button>
      )}
      {id && !markable && (
        <span
          className={`text-muted-foreground inline-flex h-11 shrink-0 items-center gap-1.5 ${META}`}
          data-intrinsic-width
        >
          <Check aria-hidden="true" className="size-4" />
          {copy.marked}
        </span>
      )}
    </li>
  );
}

/** One take: its frames, its status or its reading, and the way to remove it. */
function Take({
  video,
  n,
  v,
  onMark,
  isDone,
}: {
  video: PreflightVideo;
  n: number;
  v: PreflightVideoState;
  onMark: (id: string) => void;
  isDone: (id: string) => boolean | undefined;
}) {
  const c = v.copy;
  const reading = video.reading;
  const waiting = video.status === 'queued' || video.status === 'running';
  const asking = v.asking === video.id;
  return (
    <article className="space-y-3" aria-labelledby={`take-${video.id}`}>
      <header className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <p id={`take-${video.id}`} className={`${META} text-foreground`}>
          {c.takeBefore}
          {n} · {wholeSeconds(video.duration_ms)}
          {c.secondsUnit} · {clock(video.created_at)}
        </p>
        <p
          className={`${META} ${video.status === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}
        >
          {waiting ? <Running label={video.status_label} /> : video.status_label}
        </p>
      </header>

      <Frames video={video} copy={c} />

      {video.status === 'failed' && video.error && (
        <p className="text-destructive text-sm leading-snug">{video.error}</p>
      )}

      {reading && (
        <p className="border-info text-foreground border-l-4 pl-3 text-sm leading-snug">
          {reading.disclaimer}
        </p>
      )}
      {/* What the pilot can ACT on goes first in a narrow panel (a tablet's map
          column); side by side with what is seen once there is room for both. */}
      {reading && (
        <div
          className={`grid gap-3 ${reading.proposals.length > 0 ? '@[52rem]:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] @[52rem]:gap-6' : ''}`}
        >
          <div className="min-w-0 space-y-3 @[52rem]:order-1">
            {reading.nothing_flagged_note && (
              <p className="text-muted-foreground text-sm leading-snug">
                {reading.nothing_flagged_note}
              </p>
            )}
            {reading.observations.length > 0 && (
              <section className="space-y-1">
                <h4 className={`text-muted-foreground ${META}`}>{c.observationsTitle}</h4>
                <ul>
                  {reading.observations.map((o, i) => (
                    <li
                      // biome-ignore lint/suspicious/noArrayIndexKey: an observation has no id and the list never reorders.
                      key={i}
                      className="border-border border-t py-2.5 first:border-t-0"
                    >
                      <p className={`${META} text-muted-foreground`}>
                        <span className="text-foreground">{o.category_label}</span> ·{' '}
                        {o.confidence_label}
                      </p>
                      <p className="mt-1 text-base leading-snug break-words">{o.seen}</p>
                      {(o.where || o.at_s !== null) && (
                        <p className="text-muted-foreground mt-0.5 text-sm leading-snug">
                          {[
                            o.where,
                            o.at_s !== null ? `${c.secondBefore}${Math.round(o.at_s)}` : null,
                          ]
                            .filter(Boolean)
                            .join(' · ')}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {reading.withheld_note && (
              <p className="text-muted-foreground text-sm leading-snug">{reading.withheld_note}</p>
            )}
          </div>
          {reading.proposals.length > 0 && (
            <section className="border-border order-first min-w-0 self-start rounded-lg border px-3 py-2.5 @[52rem]:order-2">
              <h4 className="font-display text-base font-semibold">{reading.proposals_title}</h4>
              <p className="text-muted-foreground mt-0.5 text-sm">{reading.proposals_hint}</p>
              <ul className="mt-1.5">
                {reading.proposals.map((p) => (
                  <Proposal
                    key={p.ref}
                    proposal={p}
                    copy={c}
                    live={v.live}
                    markable={canMark(p, isDone)}
                    onMark={onMark}
                  />
                ))}
              </ul>
            </section>
          )}
        </div>
      )}

      <footer className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <p className="text-muted-foreground min-w-0 flex-1 text-xs leading-snug">
          {video.retention_note}
        </p>
        {v.live &&
          (asking ? (
            <span className="flex flex-wrap items-center justify-end gap-2" role="alert">
              <span className="text-destructive text-sm">{c.removeQuestion}</span>
              <button
                type="button"
                className={`${BTN_DANGER} h-10 px-4 text-xs`}
                onClick={() => v.remove(video.id)}
                disabled={v.removing === video.id}
              >
                {c.removeConfirm}
              </button>
              <button
                type="button"
                className={`${BTN_OUTLINE} h-10 px-4 text-xs`}
                onClick={() => v.ask(null)}
              >
                {c.cancel}
              </button>
            </span>
          ) : (
            <button
              type="button"
              className={`${BTN_QUIET} h-10 px-0 text-xs`}
              onClick={() => v.ask(video.id)}
              data-intrinsic-width
            >
              {c.remove}
            </button>
          ))}
      </footer>
    </article>
  );
}

/** Everything the panel says: the recorder, the progress, the actions and the takes. */
function Body({ video: v, onMark, isDone, phone }: ViewProps & { phone?: boolean }) {
  const c = v.copy;
  const takes = v.videos ?? [];
  const recording = v.capture.kind === 'recording' || v.capture.kind === 'starting';
  return (
    <div className="@container space-y-4">
      {v.live && takes.length === 0 && !recording && (
        <div className="space-y-1">
          <p className="text-base leading-snug">{c.lead}</p>
          <p className="text-muted-foreground text-sm">{c.emptyHint}</p>
        </div>
      )}
      <Recorder v={v} />
      {/* With takes on screen their own headers say where each stands: the line
          above them only speaks while something is happening. */}
      {!recording &&
        (v.capture.kind !== 'idle' || v.listFailed || (takes.length === 0 && !v.live)) && (
          <Progress v={v} />
        )}
      {v.removeError && <p className="text-destructive text-sm">{v.removeError}</p>}
      {takes.length > 0 && (
        <div className="space-y-5">
          {[...takes].reverse().map((t, i) => (
            <div key={t.id} className={i > 0 ? 'border-border border-t pt-4' : undefined}>
              <Take video={t} n={takes.length - i} v={v} onMark={onMark} isDone={isDone} />
            </div>
          ))}
        </div>
      )}
      {!recording && v.live && (
        <div
          className={takes.length > 0 ? 'border-border space-y-1.5 border-t pt-4' : 'space-y-1.5'}
        >
          <Actions v={v} phone={phone} />
          {canAddAnother(v.videos) && <p className="text-muted-foreground text-xs">{c.costNote}</p>}
        </div>
      )}
    </div>
  );
}

function Kicker({ children }: { children: ReactNode }) {
  return <p className={`text-muted-foreground ${META} tracking-[0.16em]`}>{children}</p>;
}

/**
 * TABLET and DESKTOP: a one-line bar under the map, and the panel OVER the map when
 * opened — the column with the checklist stays where it is. Mounted inside the map
 * column, whose wrapper is the positioned ancestor of the overlay.
 */
export function PreflightVideoBar(props: ViewProps) {
  const v = props.video;
  const c = v.copy;
  const line = statusLine(v);
  const takes = v.videos?.length ?? 0;
  const last = v.videos?.at(-1);
  const reading = last?.status === 'done' && last.reading !== null;
  const waiting =
    v.capture.kind === 'idle' && (last?.status === 'queued' || last?.status === 'running');
  const shown = v.open || v.capture.kind === 'recording' || v.capture.kind === 'starting';
  return (
    <>
      <div className="border-border hidden shrink-0 border-t px-4 py-2.5 lg:block">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <div className="min-w-0 flex-1">
            <Kicker>{c.kicker}</Kicker>
            <p
              role="status"
              aria-live={v.capture.kind === 'recording' ? 'off' : 'polite'}
              className={`mt-0.5 text-sm leading-snug break-words ${TONE[line.tone]}`}
            >
              {(busy(v) && v.capture.kind !== 'recording') || waiting ? (
                <Running label={line.text} />
              ) : (
                line.text
              )}
            </p>
            {v.capture.kind === 'uploading' && (
              <div className="bg-muted mt-1.5 h-1 overflow-hidden rounded-full" aria-hidden="true">
                <span
                  className="bg-foreground block h-full transition-[width] duration-200 motion-reduce:transition-none"
                  style={{ width: `${v.capture.percent ?? 0}%` }}
                />
              </div>
            )}
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2.5" data-intrinsic-width>
            {takes > 0 && (
              <button
                type="button"
                className={`${BTN_OUTLINE} h-11 px-4 text-xs`}
                onClick={() => v.setOpen(true)}
                aria-expanded={shown}
              >
                {reading ? c.openReading : c.openTake} →
              </button>
            )}
            {takes === 0 && !busy(v) && <Actions v={v} />}
            {v.capture.kind === 'uploading' && (
              <button
                type="button"
                className={`${BTN_OUTLINE} h-11 px-4 text-xs`}
                onClick={v.cancel}
              >
                {c.cancel}
              </button>
            )}
          </div>
        </div>
      </div>
      {shown && (
        <div
          className="bg-background absolute inset-0 z-30 hidden flex-col lg:flex"
          role="dialog"
          aria-modal="false"
          aria-labelledby="preflight-video-title"
        >
          <div className="border-border flex items-center justify-between gap-4 border-b px-6 py-3">
            <div className="min-w-0">
              <p
                id="preflight-video-title"
                className="font-display text-xl leading-tight font-semibold break-words"
              >
                {v.live ? c.title : c.recordTitle}
              </p>
            </div>
            <button
              type="button"
              className={`${BTN_OUTLINE} h-11 shrink-0 px-4 text-xs`}
              onClick={() => {
                if (v.capture.kind === 'recording' || v.capture.kind === 'starting') v.cancel();
                v.setOpen(false);
              }}
            >
              <X aria-hidden="true" className="size-4" />
              {c.close}
            </button>
          </div>
          <div className="relative min-h-0 flex-1 overflow-y-auto px-6 py-4" data-allow-scroll>
            <Body {...props} />
          </div>
        </div>
      )}
    </>
  );
}

/** PHONE: the same panel, inline under the checklist. */
export function PreflightVideoCard(props: ViewProps) {
  const c = props.video.copy;
  return (
    <section
      className="border-border bg-card rounded-xl border p-3.5"
      aria-labelledby="preflight-video-phone-title"
    >
      <h3
        id="preflight-video-phone-title"
        className="font-display mb-3 text-lg leading-tight font-semibold"
      >
        {props.video.live ? c.title : c.recordTitle}
      </h3>
      <Body {...props} phone />
    </section>
  );
}
