// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { ImagePlus } from 'lucide-react';
import { useCallback, useMemo, useRef, useState } from 'react';
import { studioButtonVariants } from '@/components/ui/button-studio';
import type { FlightMediaMessages } from '@/lib/i18n/messages';
import { type CardRead, readCardFile, thumbnailOf } from '@/lib/media/card';
import {
  calibrate,
  nominalStart,
  type Placed,
  place,
  type RecordMarks,
  signedSpan,
} from '@/lib/media/match';
import { studioMediaAddress, studioMediaCollection } from '@/lib/replay/addresses';
import { type CardFile, cardFiles } from '@/lib/replay/media';
import { clock, indexAt, type ReplayModel } from '@/lib/replay/model';
import type { ReplayMedia } from '@/lib/replay/types';
import { cn } from '@/lib/utils';

/**
 * THE CARD, MATCHED TO THE FLIGHT (2026-10-01): drop the drone's files on the
 * flight's screen, see where each one lands, correct the clock, and keep a
 * thumbnail of each — never the original.
 *
 * ## The four steps, and where each happens
 *
 * 1. **Read** — in the browser (`lib/media/card.ts`): the EXIF of a JPEG/DNG, the
 *    `mvhd` of an MP4/MOV. Nothing is sent.
 * 2. **Match** — in the browser (`lib/media/match.ts`): the camera clock's offset
 *    measured against the record's own photo and video marks, shown as «ajustado
 *    +3 s», correctable by hand. A file outside the record says «esta foto es de
 *    otro vuelo» and is not offered.
 * 3. **Review** — the list, before anything is saved. Nothing is written until
 *    «Asociar».
 * 4. **Save** — one small request per file, four at a time, each with its moment,
 *    its place (the camera's GPS when the file carries it, the track's otherwise)
 *    and a ≤ 320 px thumbnail drawn here. The API checks the moment and the
 *    thumbnail again (`routes/flight_media.py`).
 *
 * ## Accessible
 *
 * The drop zone is also a BUTTON that opens the file picker, so a keyboard and a
 * screen reader never need to drag anything; progress and refusals are announced
 * (`aria-live`).
 */

interface Props {
  model: ReplayModel;
  flightId: string;
  copy: FlightMediaMessages;
  locale: NumberLocale;
  /** The saved files changed: the screen redraws the marks from this list. */
  onFiles: (files: CardFile[]) => void;
}

type Phase =
  | { step: 'idle' }
  | { step: 'reading'; done: number; total: number }
  | { step: 'review'; reads: CardRead[]; rejected: { name: string }[] }
  | { step: 'saving'; done: number; total: number };

const PARALLEL = 4;

function fill(template: string, values: Record<string, string>): string {
  return template.replace(/\{(\w+)\}/g, (whole, key: string) => values[key] ?? whole);
}

export default function CardMatcher({ model, flightId, copy, locale, onFiles }: Props) {
  const [phase, setPhase] = useState<Phase>({ step: 'idle' });
  const [manualS, setManualS] = useState(0);
  /** What the field shows: a draft («-», «-1») is kept while it is being typed. */
  const [manualText, setManualText] = useState('0');
  const setManual = useCallback((s: number) => {
    setManualS(s);
    setManualText(String(s));
  }, []);
  const [dragging, setDragging] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [askAll, setAskAll] = useState(false);
  /** The saved list, FOLDED by default: the ruler's lane already shows every file,
   *  and fifteen rows unfolded pushed the graphs a screen down. */
  const [listOpen, setListOpen] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const count = (n: number) => formatDecimals(n, 0, '—', locale);
  const files = model.media.files;

  const marks = useMemo<RecordMarks>(
    () => ({
      photos: model.media.shots.map((s) => s.tMs),
      clips: model.media.clips,
      durationMs: model.durationMs,
      nominalMs: nominalStart(model.flight.flown_on, model.flight.start_time),
    }),
    [model],
  );

  const read = useCallback(
    async (list: FileList | File[]) => {
      setProblem(null);
      const all = Array.from(list);
      const reads: CardRead[] = [];
      const rejected: { name: string }[] = [];
      setPhase({ step: 'reading', done: 0, total: all.length });
      for (let i = 0; i < all.length; i++) {
        const got = await readCardFile(all[i]);
        if (got) reads.push(got);
        else rejected.push({ name: all[i].name });
        setPhase({ step: 'reading', done: i + 1, total: all.length });
      }
      setManual(0);
      setPhase({ step: 'review', reads, rejected });
    },
    [setManual],
  );

  const reads = phase.step === 'review' ? phase.reads : [];
  const calibration = useMemo(() => calibrate(reads, marks), [reads, marks]);
  const placed = useMemo<Placed[]>(
    () => place(reads, marks, calibration, manualS * 1000),
    [reads, marks, calibration, manualS],
  );
  const saved = useMemo(() => new Set(files.map((f) => f.filename)), [files]);
  const ready = reads
    .map((r, i) => ({ r, p: placed[i] }))
    .filter(({ r, p }) => p?.status === 'ok' && !saved.has(r.name));

  const save = async () => {
    const queue = [...ready];
    const total = queue.length;
    let done = 0;
    const added: ReplayMedia[] = [];
    const failed: string[] = [];
    setPhase({ step: 'saving', done, total });
    const worker = async () => {
      for (let next = queue.shift(); next; next = queue.shift()) {
        const { r, p } = next;
        const t = p.tMs ?? 0;
        const form = new FormData();
        form.set('kind', r.kind);
        form.set('filename', r.name);
        form.set('t_ms', String(t));
        if (r.durationMs) form.set('duration_ms', String(r.durationMs));
        if (r.cameraMs !== null) {
          form.set('captured_local', new Date(r.cameraMs).toISOString().replace('Z', ''));
        }
        // The camera clock against the ANNOTATED start («ajustado +43 s»), not the
        // raw offset — that one is a whole date in milliseconds and says nothing.
        if (p.offsetMs !== null && marks.nominalMs !== null) {
          form.set('clock_offset_ms', String(p.offsetMs - marks.nominalMs));
        }
        const i = indexAt(model, t);
        const trackLat = model.lat[i];
        const trackLon = model.lon[i];
        if (r.lat !== null && r.lon !== null) {
          form.set('lat', String(r.lat));
          form.set('lon', String(r.lon));
          form.set('position_source', 'camera');
        } else if (
          Number.isFinite(trackLat) &&
          Number.isFinite(trackLon) &&
          (trackLat || trackLon)
        ) {
          form.set('lat', String(trackLat));
          form.set('lon', String(trackLon));
          form.set('position_source', 'track');
        }
        const thumb = await thumbnailOf(r);
        if (thumb)
          form.set('thumb', thumb, thumb.type === 'image/webp' ? 'thumb.webp' : 'thumb.jpg');
        try {
          const res = await fetch(studioMediaCollection(flightId), { method: 'POST', body: form });
          const body = (await res.json()) as ReplayMedia & { error?: string };
          if (!res.ok) failed.push(`${r.name}: ${body.error ?? copy.addFailed}`);
          else
            added.push({
              ...body,
              thumb_url: body.thumb_url ? studioMediaAddress(flightId, body.id) : null,
            });
        } catch {
          failed.push(`${r.name}: ${copy.addFailed}`);
        }
        done++;
        setPhase({ step: 'saving', done, total });
      }
    };
    await Promise.all(Array.from({ length: Math.min(PARALLEL, total) }, worker));
    onFiles(cardFiles([...files.map(toWire), ...added]));
    // Every refusal, each with its file: one line per file that did not go.
    setProblem(failed.length ? failed.join('\n') : null);
    setPhase({ step: 'idle' });
  };

  const removeOne = async (file: CardFile) => {
    setProblem(null);
    try {
      const res = await fetch(studioMediaAddress(flightId, file.id), { method: 'DELETE' });
      if (!res.ok && res.status !== 404) throw new Error(String(res.status));
      onFiles(files.filter((f) => f.id !== file.id));
    } catch {
      setProblem(copy.removeFailed);
    }
  };

  const removeAll = async () => {
    setProblem(null);
    setAskAll(false);
    try {
      const res = await fetch(studioMediaCollection(flightId), { method: 'DELETE' });
      if (!res.ok) throw new Error(String(res.status));
      onFiles([]);
    } catch {
      setProblem(copy.removeFailed);
    }
  };

  const units = { hours: copy.hours, minutes: copy.minutes, seconds: copy.seconds };
  const start = model.flight.start_time ?? '—';
  const offsetLine = (() => {
    if (calibration.method === 'none') return copy.byNothing;
    if (calibration.method === 'annotated') return fill(copy.byAnnotated, { start });
    const paired = (calibration.photo?.paired ?? 0) + (calibration.video?.paired ?? 0);
    const adjust =
      calibration.adjustMs !== null
        ? fill(copy.adjusted, { adjust: signedSpan(calibration.adjustMs, units), start })
        : '';
    return [adjust, fill(copy.measuredBy, { n: count(paired) })].filter(Boolean).join(' · ');
  })();

  const statusOf = (r: CardRead, p: Placed | undefined): { text: string; ok: boolean } => {
    if (saved.has(r.name)) return { text: copy.already, ok: false };
    if (!p || p.status === 'undated') return { text: copy.undated, ok: false };
    if (p.status === 'outside') {
      return { text: r.kind === 'photo' ? copy.outsidePhoto : copy.outsideVideo, ok: false };
    }
    const where = r.lat !== null ? copy.positionCamera : copy.positionTrack;
    return { text: `${fill(copy.statusAt, { t: clock(p.tMs ?? 0) })} · ${where}`, ok: true };
  };

  const onDrop = (event: React.DragEvent) => {
    event.preventDefault();
    setDragging(false);
    if (event.dataTransfer.files.length) void read(event.dataTransfer.files);
  };

  return (
    <div className="mt-2 flex flex-col gap-2" data-card-matcher>
      {/* The zone IS a button: a keyboard opens the picker, a mouse can drop. */}
      <button
        type="button"
        onClick={() => picker.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        disabled={phase.step === 'reading' || phase.step === 'saving'}
        className={cn(
          'flex w-full flex-col items-start gap-1 rounded-md border border-dashed border-control-border px-3 py-2 text-left hover:bg-accent',
          dragging && 'border-foreground bg-accent',
        )}
        data-card-drop
      >
        <span className={cn(studioButtonVariants({ variant: 'row' }), 'pointer-events-none')}>
          <ImagePlus aria-hidden="true" className="size-3.5" />
          {dragging ? copy.dropActive : copy.addFiles}
        </span>
        <span className="text-[11px] text-muted-foreground">{copy.dropHint}</span>
      </button>
      <input
        ref={picker}
        type="file"
        multiple
        accept=".jpg,.jpeg,.dng,.mp4,.mov,image/jpeg,video/mp4,video/quicktime"
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onChange={(e) => {
          if (e.target.files?.length) void read(e.target.files);
          e.target.value = '';
        }}
      />

      <p aria-live="polite" className="text-[11px] text-foreground">
        {phase.step === 'reading' &&
          fill(copy.reading, { n: count(phase.done), total: count(phase.total) })}
        {phase.step === 'saving' &&
          fill(copy.saving, { n: count(phase.done), total: count(phase.total) })}
        {problem && <span className="whitespace-pre-line text-foreground">{problem}</span>}
      </p>

      {phase.step === 'review' && (
        <section className="rounded-md border border-border p-3" aria-labelledby="card-review">
          <h3 id="card-review" className="text-meta text-muted-foreground">
            {copy.reviewHeading}
          </h3>
          <p className="mt-1 text-xs text-foreground" data-card-offset>
            <span className="text-muted-foreground">{copy.offsetLabel}: </span>
            {offsetLine}
          </p>
          {calibration.videoZoneMs !== null && (
            <p className="mt-0.5 text-[11px] text-muted-foreground">
              {fill(copy.videoZone, { shift: signedSpan(calibration.videoZoneMs, units) })}
            </p>
          )}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 text-[11px] text-muted-foreground">
              {copy.manualLabel}
              <input
                type="text"
                inputMode="numeric"
                value={manualText}
                onChange={(e) => {
                  // Whole seconds, signed; anything else is ignored rather than
                  // read as zero (a comma, a stray letter).
                  const m = /^\s*([-−]?)(\d{0,6})\s*$/.exec(e.target.value);
                  if (!m) return;
                  setManualText(e.target.value);
                  setManualS((m[1] ? -1 : 1) * Number(m[2] || 0));
                }}
                className="w-20 rounded-md border border-input bg-background px-2 py-1 font-mono text-xs text-foreground"
              />
            </label>
            <button
              type="button"
              className={studioButtonVariants({ variant: 'row' })}
              onClick={() => setManual(manualS - 1)}
            >
              {copy.minusSecond}
            </button>
            <button
              type="button"
              className={studioButtonVariants({ variant: 'row' })}
              onClick={() => setManual(manualS + 1)}
            >
              {copy.plusSecond}
            </button>
            {manualS !== 0 && (
              <button
                type="button"
                className={studioButtonVariants({ variant: 'row' })}
                onClick={() => setManual(0)}
              >
                {copy.resetManual}
              </button>
            )}
          </div>
          <ul className="mt-2 max-h-64 divide-y divide-border overflow-y-auto">
            {phase.reads.map((r, i) => {
              const status = statusOf(r, placed[i]);
              return (
                <li key={r.key} className="flex flex-wrap items-baseline gap-x-3 py-1 text-xs">
                  <span className="min-w-0 break-all font-mono text-foreground">{r.name}</span>
                  <span className={status.ok ? 'text-foreground' : 'text-muted-foreground'}>
                    {status.text}
                  </span>
                </li>
              );
            })}
            {phase.rejected.map((r) => (
              <li
                key={`x-${r.name}`}
                className="flex flex-wrap items-baseline gap-x-3 py-1 text-xs"
              >
                <span className="min-w-0 break-all font-mono text-foreground">{r.name}</span>
                <span className="text-muted-foreground">{copy.notCard}</span>
              </li>
            ))}
          </ul>
          <div className="mt-2 flex flex-wrap gap-2">
            {ready.length > 0 ? (
              <button
                type="button"
                className={studioButtonVariants({ variant: 'default' })}
                onClick={() => void save()}
                data-card-confirm
              >
                {fill(copy.confirm, { n: count(ready.length) })}
              </button>
            ) : (
              <p className="text-xs text-muted-foreground">{copy.nothingToAdd}</p>
            )}
            <button
              type="button"
              className={studioButtonVariants({ variant: 'row' })}
              onClick={() => setPhase({ step: 'idle' })}
            >
              {copy.cancel}
            </button>
          </div>
        </section>
      )}

      {files.length > 0 && phase.step !== 'review' && (
        <section aria-labelledby="card-saved" className="rounded-md border border-border p-3">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h3 id="card-saved" className="text-meta text-muted-foreground">
              {copy.savedHeading} · {count(files.length)}
            </h3>
            {askAll ? (
              <span className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                {fill(copy.removeAllAsk, { n: count(files.length) })}
                <button
                  type="button"
                  className={studioButtonVariants({ variant: 'row' })}
                  onClick={() => void removeAll()}
                >
                  {copy.removeAllConfirm}
                </button>
                <button
                  type="button"
                  className={studioButtonVariants({ variant: 'row' })}
                  onClick={() => setAskAll(false)}
                >
                  {copy.cancel}
                </button>
              </span>
            ) : (
              <span className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  aria-expanded={listOpen}
                  aria-controls="card-saved-list"
                  className={studioButtonVariants({ variant: 'row' })}
                  onClick={() => setListOpen(!listOpen)}
                >
                  {listOpen ? copy.hideList : fill(copy.showList, { n: count(files.length) })}
                </button>
                <button
                  type="button"
                  className={studioButtonVariants({ variant: 'row' })}
                  onClick={() => setAskAll(true)}
                >
                  {copy.removeAll}
                </button>
              </span>
            )}
          </div>
          {listOpen && (
            <ul
              id="card-saved-list"
              className="mt-2 grid grid-cols-[repeat(auto-fill,minmax(min(100%,13rem),1fr))] gap-2"
              data-allow-partial-row
            >
              {files.map((f) => (
                <li
                  key={f.id}
                  className="flex min-w-0 items-center gap-2 rounded-md border border-border p-1.5"
                >
                  {f.thumbUrl ? (
                    <img
                      src={f.thumbUrl}
                      alt=""
                      loading="lazy"
                      className="h-10 w-14 shrink-0 rounded-sm bg-muted object-cover"
                    />
                  ) : (
                    <span className="flex h-10 w-14 shrink-0 items-center justify-center rounded-sm bg-muted text-[10px] text-muted-foreground">
                      {copy.noThumb}
                    </span>
                  )}
                  <span className="min-w-0 flex-1">
                    <span className="block break-all font-mono text-[11px] text-foreground">
                      {f.filename}
                    </span>
                    <span className="block font-mono text-[11px] text-muted-foreground">
                      {clock(f.tMs)}
                      {f.durationMs ? ` – ${clock(f.tMs + f.durationMs)}` : ''}
                    </span>
                  </span>
                  <button
                    type="button"
                    className={studioButtonVariants({ variant: 'row' })}
                    onClick={() => void removeOne(f)}
                    aria-label={`${copy.remove} ${f.filename}`}
                  >
                    {copy.remove}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

/** A screen file back to the wire's shape, so one list merges with the API's answer. */
function toWire(f: CardFile): ReplayMedia {
  return {
    id: f.id,
    kind: f.kind,
    filename: f.filename,
    t_ms: f.tMs,
    duration_ms: f.durationMs,
    lat: f.lat,
    lon: f.lon,
    position_source: f.positionSource,
    captured_local: null,
    clock_offset_ms: null,
    thumb_url: f.thumbUrl,
  };
}
