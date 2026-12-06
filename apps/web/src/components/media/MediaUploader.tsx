// SPDX-License-Identifier: AGPL-3.0-or-later
import { useRef, useState } from 'react';
import { studioButtonVariants } from '@/components/ui/button-studio';
import { formatBytes } from '@/lib/media-bytes';
import { chunks, contentTypeOf, kindOf, type MediaUpload, nextByte } from '@/lib/media-library';

/**
 * The library's UPLOAD (ADR-060, epic #383): straight to GCS, never through a pod.
 *
 * For each file: ask the BFF to open an upload (`POST /studio/api/medios/subidas`) —
 * the API checks the quota and the plan's per-file maximum and answers a resumable
 * session URL or a 402 with its sentence —, send the bytes to that URL in chunks
 * of `chunk_bytes` with `Content-Range` (GCS answers 308 with `Range` until the last
 * one), draw a POSTER in the browser (a frame of the video, or the photo shrunk),
 * and finish (`…/completar`), where the API reads the real size and the header.
 *
 * The copy arrives as a prop: an island never imports the catalogue (it would drag
 * both languages to the browser).
 */
export interface UploaderCopy {
  choose: string;
  hint: string;
  preparing: string;
  uploading: string;
  finishing: string;
  done: string;
  failed: string;
  cancel: string;
  cancelled: string;
  seePlans: string;
  typeNotTaken: string;
  tooBigBefore: string;
  tooBigAfter: string;
  network: string;
}

interface Row {
  id: number;
  name: string;
  size: number;
  state: 'preparing' | 'uploading' | 'finishing' | 'done' | 'failed' | 'cancelled';
  sent: number;
  message?: string;
  upgradable?: boolean;
}

interface Props {
  locale: 'es' | 'en';
  photoMaxBytes: number;
  videoMaxBytes: number;
  copy: UploaderCopy;
}

const POSTER_SIDE = 640;
const POSTER_MAX = 256 * 1024;

async function canvasBlob(canvas: HTMLCanvasElement): Promise<Blob | null> {
  for (const [type, quality] of [
    ['image/webp', 0.8],
    ['image/jpeg', 0.8],
    ['image/jpeg', 0.6],
  ] as const) {
    const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, type, quality));
    // Safari's canvas does not encode WebP and hands back a PNG instead.
    if (
      blob &&
      (blob.type === 'image/webp' || blob.type === 'image/jpeg') &&
      blob.size <= POSTER_MAX
    ) {
      return blob;
    }
  }
  return null;
}

function draw(source: CanvasImageSource, w: number, h: number): HTMLCanvasElement | null {
  if (!w || !h) return null;
  const scale = Math.min(1, POSTER_SIDE / Math.max(w, h));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(w * scale);
  canvas.height = Math.round(h * scale);
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  ctx.drawImage(source, 0, 0, canvas.width, canvas.height);
  return canvas;
}

/** A poster drawn in THIS browser; `null` when it cannot decode the file (a DNG, an
 *  HEVC on a Chrome without decoder) — the original is stored all the same. */
async function posterOf(file: File, kind: 'photo' | 'video'): Promise<Blob | null> {
  try {
    if (kind === 'photo') {
      const bitmap = await createImageBitmap(file);
      const canvas = draw(bitmap, bitmap.width, bitmap.height);
      bitmap.close();
      return canvas ? await canvasBlob(canvas) : null;
    }
    const url = URL.createObjectURL(file);
    try {
      const video = document.createElement('video');
      video.muted = true;
      video.playsInline = true;
      video.preload = 'auto';
      video.src = url;
      await new Promise<void>((ok, ko) => {
        const timer = setTimeout(() => ko(new Error('timeout')), 8000);
        video.onloadeddata = () => {
          video.currentTime = Math.min(1, (video.duration || 2) / 2);
        };
        video.onseeked = () => {
          clearTimeout(timer);
          ok();
        };
        video.onerror = () => {
          clearTimeout(timer);
          ko(new Error('decode'));
        };
      });
      const canvas = draw(video, video.videoWidth, video.videoHeight);
      return canvas ? await canvasBlob(canvas) : null;
    } finally {
      URL.revokeObjectURL(url);
    }
  } catch {
    return null;
  }
}

async function problem(res: Response): Promise<{ message: string; upgradable: boolean }> {
  try {
    const body = await res.json();
    return {
      message: String(body.detail ?? body.title ?? res.statusText),
      upgradable: Boolean(body.upgradable),
    };
  } catch {
    return { message: res.statusText || String(res.status), upgradable: false };
  }
}

export default function MediaUploader({ locale, photoMaxBytes, videoMaxBytes, copy }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [rows, setRows] = useState<Row[]>([]);
  const aborts = useRef(new Map<number, AbortController>());
  const seq = useRef(0);

  const patch = (id: number, change: Partial<Row>) =>
    setRows((all) => all.map((r) => (r.id === id ? { ...r, ...change } : r)));

  async function uploadOne(file: File, id: number): Promise<boolean> {
    const contentType = contentTypeOf(file.name, file.type);
    const kind = contentType ? kindOf(contentType) : null;
    if (!contentType || !kind) {
      patch(id, { state: 'failed', message: copy.typeNotTaken });
      return false;
    }
    const max = kind === 'video' ? videoMaxBytes : photoMaxBytes;
    if (file.size > max) {
      patch(id, {
        state: 'failed',
        message: `${copy.tooBigBefore}${formatBytes(max, locale)}${copy.tooBigAfter}`,
        upgradable: true,
      });
      return false;
    }
    const abort = new AbortController();
    aborts.current.set(id, abort);
    let opened: MediaUpload;
    try {
      const res = await fetch('/studio/api/medios/subidas', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          filename: file.name,
          content_type: contentType,
          size_bytes: file.size,
        }),
        signal: abort.signal,
      });
      if (!res.ok) {
        patch(id, { state: 'failed', ...(await problem(res)) });
        return false;
      }
      opened = await res.json();
    } catch {
      patch(id, { state: 'failed', message: copy.network });
      return false;
    }
    patch(id, { state: 'uploading' });
    try {
      let start = 0;
      for (const [from, to] of chunks(file.size, opened.chunk_bytes)) {
        if (from < start) continue;
        let attempt = 0;
        for (;;) {
          try {
            const res = await fetch(opened.session_url, {
              method: 'PUT',
              headers: { 'Content-Range': `bytes ${from}-${to - 1}/${file.size}` },
              body: file.slice(from, to),
              signal: abort.signal,
            });
            if (res.status === 308) {
              const next = nextByte(res.headers.get('Range'));
              start = next > 0 ? next : to;
            } else if (res.ok) {
              start = file.size;
            } else {
              throw new Error(String(res.status));
            }
            break;
          } catch (err) {
            if (abort.signal.aborted || ++attempt >= 3) throw err;
            await new Promise((ok) => setTimeout(ok, 1000 * attempt));
          }
        }
        patch(id, { sent: Math.min(start, file.size) });
      }
    } catch {
      if (abort.signal.aborted) {
        await fetch(`/studio/api/medios/subidas/${opened.upload_id}`, { method: 'DELETE' }).catch(
          () => null,
        );
        patch(id, { state: 'cancelled' });
      } else {
        patch(id, { state: 'failed', message: copy.network });
      }
      return false;
    } finally {
      aborts.current.delete(id);
    }
    patch(id, { state: 'finishing', sent: file.size });
    const form = new FormData();
    const poster = await posterOf(file, kind);
    if (poster)
      form.append('poster', poster, poster.type === 'image/webp' ? 'poster.webp' : 'poster.jpg');
    const done = await fetch(`/studio/api/medios/subidas/${opened.upload_id}/completar`, {
      method: 'POST',
      body: form,
    }).catch(() => null);
    if (!done?.ok) {
      patch(id, { state: 'failed', ...(done ? await problem(done) : { message: copy.network }) });
      return false;
    }
    patch(id, { state: 'done' });
    return true;
  }

  async function onFiles(files: FileList | null) {
    if (!files?.length) return;
    const queued = Array.from(files).map((file) => ({ file, id: ++seq.current }));
    setRows((all) => [
      ...all,
      ...queued.map(({ file, id }) => ({
        id,
        name: file.name,
        size: file.size,
        state: 'preparing' as const,
        sent: 0,
      })),
    ]);
    let any = false;
    // One after another: a 4 GB upload already saturates an uplink, and the quota is
    // checked per file with what the previous one reserved.
    for (const { file, id } of queued) any = (await uploadOne(file, id)) || any;
    if (input.current) input.current.value = '';
    if (any) {
      const next = new URL(window.location.href);
      next.searchParams.set('ok', 'created');
      next.searchParams.delete('pagina');
      window.location.assign(next.toString());
    }
  }

  const label = (r: Row): string =>
    ({
      preparing: copy.preparing,
      uploading: `${copy.uploading} · ${formatBytes(r.sent, locale)} / ${formatBytes(r.size, locale)}`,
      finishing: copy.finishing,
      done: copy.done,
      failed: copy.failed,
      cancelled: copy.cancelled,
    })[r.state];

  return (
    <div className="w-full border border-dashed border-border p-5">
      <div className="flex flex-wrap items-center gap-3">
        <label className="inline-flex cursor-pointer items-center gap-2 bg-foreground px-4 py-2 font-mono text-xs uppercase tracking-[0.12em] text-background hover:opacity-90">
          <input
            ref={input}
            type="file"
            multiple
            className="sr-only"
            accept="image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif,.dng,video/mp4,video/quicktime,.mov,.mp4"
            onChange={(e) => onFiles(e.currentTarget.files)}
          />
          {copy.choose}
        </label>
        <p className="min-w-0 text-sm text-muted-foreground">{copy.hint}</p>
      </div>
      {rows.length > 0 && (
        <ul className="mt-4 space-y-3" aria-live="polite">
          {rows.map((r) => (
            <li key={r.id} className="min-w-0">
              <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
                <span className="min-w-0 break-words text-sm">{r.name}</span>
                <span
                  className={`font-mono text-xs ${r.state === 'failed' ? 'text-destructive' : 'text-muted-foreground'}`}
                >
                  {label(r)}
                </span>
              </div>
              <div className="mt-1 h-[2px] w-full bg-border">
                <div
                  className={
                    r.state === 'failed' ? 'h-full bg-destructive' : 'h-full bg-foreground'
                  }
                  style={{ width: `${r.size ? Math.round((r.sent / r.size) * 100) : 0}%` }}
                />
              </div>
              {r.message && (
                <p className="mt-1 text-sm text-destructive" role="alert">
                  {r.message}{' '}
                  {r.upgradable && (
                    <a href="/precios" className="underline">
                      {copy.seePlans}
                    </a>
                  )}
                </p>
              )}
              {r.state === 'uploading' && (
                <button
                  type="button"
                  className={`mt-1 ${studioButtonVariants({ variant: 'quiet' })}`}
                  onClick={() => aborts.current.get(r.id)?.abort()}
                >
                  {copy.cancel}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
