// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Escanear equipo» in Rodando (issue #371): the camera, or seven letters typed.
 *
 * A label's QR names a piece; the shoot's checklist has one KIT line per piece
 * assigned (`aerset_domain/kit_checklist.py`), each carrying its piece's short
 * code. What a scan MEANS is decided in `packages/live-core/scan.ts` — the same
 * decision the phone makes — and this panel only does three things with it:
 *
 * - a line to tick is handed to the screen's own `onTick`, the SAME path as a tap
 *   (a normal checklist event with its `occurred_at`, queued in the offline package
 *   with no signal);
 * - a line already ticked, a code that no line names, or a QR that is not ours is
 *   SAID, and nothing is written — assigning kit is the shoot's page, not a scan;
 * - a code of ours that is not assigned is NAMED when there is a signal (the API
 *   answers it under RLS; another studio's code is the same 404 as nobody's).
 *
 * The camera is the browser's `BarcodeDetector` over `getUserMedia` (Chrome on
 * Android and on the desktop; not every Safari has it). Where there is none, or
 * the person says no, the panel says so and the typed code is the way — it is
 * printed under every label for exactly this. The camera stops when the panel
 * closes, and the viewfinder's repeats are let through once per window
 * (`scanGate`).
 *
 * The words never go past «está aquí» (#223): ticking a piece says it is on site,
 * not that it works or that anything is ready.
 */
import { Check, X } from 'lucide-react';
import { type FormEvent, useEffect, useMemo, useRef, useState } from 'react';
import type { LiveMessages } from '@/lib/i18n/messages';
import type { LiveChecklistItem, ScannedPiece } from '@/lib/live';
import { scanGate, scanOutcome } from '@/lib/live-scan';

/** What happened to a tick the panel handed over. */
export type TickResult = 'sent' | 'queued' | 'failed';

/** The browser's detector, typed only as far as this panel uses it. */
interface Detector {
  detect(source: CanvasImageSource): Promise<{ rawValue: string }[]>;
}
interface DetectorConstructor {
  new (options: { formats: string[] }): Detector;
  getSupportedFormats?: () => Promise<string[]>;
}

type CameraState = 'idle' | 'starting' | 'on' | 'unavailable' | 'denied';
type Said = { tone: 'ok' | 'info' | 'warn'; text: string } | null;

const DETECT_EVERY_MS = 300;

export interface KitScannerProps {
  lines: LiveChecklistItem[];
  copy: LiveMessages;
  online: boolean;
  onTick: (line: LiveChecklistItem) => Promise<TickResult>;
  /** The piece a code names, to say WHICH is not assigned. `null` = unknown or offline. */
  lookup: (code: string) => Promise<ScannedPiece | null>;
  onClose: () => void;
  /** DEVELOPMENT ONLY: a frozen state for screenshots — no camera, this text said. */
  fixture?: { said?: Said; camera?: CameraState } | null;
}

export default function KitScanner({
  lines,
  copy,
  online,
  onTick,
  lookup,
  onClose,
  fixture,
}: KitScannerProps) {
  const t = copy.scan;
  const video = useRef<HTMLVideoElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [camera, setCamera] = useState<CameraState>(fixture?.camera ?? 'idle');
  const [said, setSaid] = useState<Said>(fixture?.said ?? null);
  const [typed, setTyped] = useState('');
  const gate = useMemo(() => scanGate(), []);
  const linesRef = useRef(lines);
  linesRef.current = lines;
  const here = lines.filter((l) => l.state === 'DONE').length;

  async function handle(text: string) {
    if (!gate(text, Date.now())) return;
    const outcome = scanOutcome(linesRef.current, text);
    if (outcome.kind === 'unreadable') {
      setSaid({ tone: 'warn', text: t.unreadable });
      return;
    }
    if (outcome.kind === 'already') {
      setSaid({ tone: 'info', text: `${outcome.line.label}${t.alreadyAfter}` });
      return;
    }
    if (outcome.kind === 'not_assigned') {
      const piece = online && outcome.ref.kind === 'code' ? await lookup(outcome.ref.code) : null;
      setSaid({
        tone: 'warn',
        text: piece
          ? `${`${piece.brand ?? ''} ${piece.model}`.trim()}${t.notAssignedNamedAfter}`
          : t.notAssigned,
      });
      return;
    }
    const result = await onTick(outcome.line);
    setSaid(
      result === 'failed'
        ? { tone: 'warn', text: `${outcome.line.label}${t.failedAfter}` }
        : {
            tone: 'ok',
            text: `${outcome.line.label}${result === 'queued' ? t.queuedAfter : t.tickedAfter}`,
          },
    );
  }
  const handleRef = useRef(handle);
  handleRef.current = handle;

  // The camera: on when the panel opens, off when it closes. Never in a fixture.
  // biome-ignore lint/correctness/useExhaustiveDependencies: opened once per panel.
  useEffect(() => {
    if (fixture) return;
    const Ctor = (globalThis as { BarcodeDetector?: DetectorConstructor }).BarcodeDetector;
    if (!Ctor || !navigator.mediaDevices?.getUserMedia) {
      setCamera('unavailable');
      input.current?.focus();
      return;
    }
    let stream: MediaStream | null = null;
    let timer: number | undefined;
    let stopped = false;
    setCamera('starting');
    (async () => {
      try {
        const formats = (await Ctor.getSupportedFormats?.()) ?? ['qr_code'];
        if (!formats.includes('qr_code')) throw new Error('no qr_code');
      } catch {
        setCamera('unavailable');
        return;
      }
      try {
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: 'environment' } },
          audio: false,
        });
      } catch {
        if (!stopped) setCamera('denied');
        return;
      }
      if (stopped || !video.current) {
        for (const track of stream.getTracks()) track.stop();
        return;
      }
      video.current.srcObject = stream;
      await video.current.play().catch(() => undefined);
      setCamera('on');
      const detector = new Ctor({ formats: ['qr_code'] });
      const tick = async () => {
        if (stopped || !video.current) return;
        try {
          if (video.current.readyState >= 2) {
            const found = await detector.detect(video.current);
            const value = found[0]?.rawValue;
            if (value) await handleRef.current(value);
          }
        } catch {
          // A frame the detector could not read is not an event.
        }
        if (!stopped) timer = window.setTimeout(tick, DETECT_EVERY_MS);
      };
      tick();
    })();
    return () => {
      stopped = true;
      if (timer) window.clearTimeout(timer);
      for (const track of stream?.getTracks() ?? []) track.stop();
    };
  }, []);

  // Escape closes, like every dialog of the screen.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  function submit(event: FormEvent) {
    event.preventDefault();
    const text = typed.trim();
    if (!text) return;
    void handle(text);
    setTyped('');
  }

  const cameraLine =
    camera === 'starting'
      ? t.cameraStarting
      : camera === 'unavailable'
        ? t.cameraUnavailable
        : camera === 'denied'
          ? t.cameraDenied
          : camera === 'on'
            ? t.pointHint
            : null;

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:p-6">
      {/* The backdrop is a button of its own: a click outside closes, by keyboard too. */}
      <button
        type="button"
        tabIndex={-1}
        aria-label={t.close}
        className="absolute inset-0 cursor-default bg-black/60"
        onClick={onClose}
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="kit-scan-title"
        data-reading-width="a dialog over the command post"
        className="bg-background border-border relative flex max-h-full w-full flex-col overflow-hidden rounded-t-2xl border sm:max-w-xl sm:rounded-2xl"
      >
        <div className="border-border flex items-start justify-between gap-4 border-b px-5 py-4">
          <div className="min-w-0">
            <h2 id="kit-scan-title" className="font-display text-lg leading-tight uppercase">
              {t.title}
            </h2>
            <p className="text-muted-foreground mt-1 font-mono text-xs tracking-[0.12em] uppercase">
              {t.countBefore}
              {here}
              {t.countMiddle}
              {lines.length}
              {t.countAfter}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="border-control-border bg-muted grid size-11 shrink-0 place-items-center rounded-lg border"
            aria-label={t.close}
          >
            <X className="size-5" aria-hidden="true" />
          </button>
        </div>

        <div className="min-h-0 space-y-4 overflow-y-auto px-5 py-4">
          {lines.length === 0 ? (
            <p className="text-sm">{t.noKit}</p>
          ) : (
            <>
              {(camera === 'starting' || camera === 'on') && (
                <div className="bg-muted relative h-[min(36vh,300px)] w-full overflow-hidden rounded-xl">
                  <video
                    ref={video}
                    className="absolute inset-0 size-full object-cover"
                    muted
                    playsInline
                  />
                  <div
                    aria-hidden="true"
                    className="border-background/90 absolute inset-[18%] rounded-xl border-4"
                  />
                </div>
              )}
              {cameraLine && <p className="text-muted-foreground text-sm">{cameraLine}</p>}

              <form onSubmit={submit} className="flex flex-col gap-2 sm:flex-row sm:items-end">
                <label className="block min-w-0 flex-1 text-sm">
                  <span className="text-muted-foreground font-mono text-xs tracking-[0.12em] uppercase">
                    {t.codeLabel}
                  </span>
                  <input
                    ref={input}
                    value={typed}
                    onChange={(event) => setTyped(event.target.value)}
                    placeholder={t.codePlaceholder}
                    autoCapitalize="characters"
                    autoComplete="off"
                    spellCheck={false}
                    inputMode="text"
                    className="border-control-border bg-background mt-1 h-11 w-full rounded-lg border px-3 font-mono text-base tracking-[0.18em] uppercase"
                  />
                </label>
                <button
                  type="submit"
                  className="bg-primary text-primary-foreground h-11 w-full rounded-lg px-5 font-mono text-xs tracking-[0.08em] uppercase sm:w-auto"
                >
                  {t.submit}
                </button>
              </form>

              <p
                role="status"
                aria-live="polite"
                className={`min-h-6 border-l-4 pl-3 text-sm ${
                  said?.tone === 'ok'
                    ? 'border-ok'
                    : said?.tone === 'warn'
                      ? 'border-warn'
                      : said
                        ? 'border-info'
                        : 'border-transparent'
                }`}
              >
                {said?.text ?? ''}
              </p>

              <ul className="divide-border border-border divide-y rounded-xl border">
                {lines.map((line) => (
                  <li key={line.id} className="flex items-center gap-3 px-3 py-2.5">
                    <span
                      aria-hidden="true"
                      className={`grid size-7 shrink-0 place-items-center rounded-md ${
                        line.state === 'DONE'
                          ? 'bg-ok text-background'
                          : 'border-control-border border'
                      }`}
                    >
                      {line.state === 'DONE' && <Check className="size-4" />}
                    </span>
                    <span className="min-w-0 flex-1 text-sm break-words">{line.label}</span>
                    <span className="text-muted-foreground font-mono text-[11px] tracking-[0.12em] uppercase">
                      {line.state === 'DONE' ? t.here : t.pending}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
          <p className="text-muted-foreground text-xs">{t.scope}</p>
        </div>
      </div>
    </div>
  );
}
