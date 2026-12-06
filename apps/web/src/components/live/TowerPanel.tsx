// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Rodando's TOWER (#372): the crew's channel on screen — who is here, the calls, the
 * session's log, the chat line and the push-to-talk.
 *
 * Drawn in two places over ONE `useTower` state: the tablet's column (a tab beside
 * «Estado») and the phone's sheet. Two sentences are always on it, never folded away:
 * it does not replace the aeronautical radio nor the coordination with ATC, and it
 * works with the app open and the screen on (no VoIP push — a locked phone hears
 * nothing). A call received is NOT drawn here as an alarm: it goes to the alert queue
 * and commands the screen's alert card like any other (`RodandoScreen.tsx`).
 *
 * Widths (ADR-058): every block fills the panel; the call grid is a grid that ends in
 * full rows; text wraps (`break-words`), never «…».
 *
 * Height: the panel FILLS the column or the sheet it is given and only the session's
 * log scrolls — the calls stay at the top and the chat line and the push-to-talk at the
 * bottom, as a chat does. Rodando is a fixed screen on the tablet (rule e of the
 * sweep): a column that scrolls as a whole would take the push-to-talk off the screen.
 */

import { Check, LoaderCircle, Mic, Pause, Play, RadioTower, Send } from 'lucide-react';
import { type FormEvent, useEffect, useRef, useState } from 'react';
import type { LiveTowerMessages } from '@/lib/i18n/messages';
import { toolStepKey } from '@/lib/live-ask-progress';
import type { CrewAlertType, Sector, TowerMessage, TowerPresence } from '@/lib/tower';
import {
  type CallPresses,
  type CallStatus,
  callGroupStatus,
  callKey,
  callStatus,
  nextPruneIn,
  pressBegin,
  pressDone,
  pressPrune,
  transcriptState,
} from '../../../../../packages/live-core/crew.ts';
import type { Tower } from './useTower';
import { MAX_NOTE_MS } from './useTower';

const BTN =
  'inline-flex items-center justify-center gap-2 rounded-lg font-mono tracking-[0.1em] uppercase transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground disabled:opacity-60';
const BTN_OUTLINE = `${BTN} border-2 border-foreground bg-card text-foreground hover:bg-accent`;

/**
 * A crew call answers ONE tap with ONE button (owner, build 7: tapping one call «marca
 * todo el bloque»). Two things made the whole grid react: every call was `disabled`
 * while any one was in flight — and `disabled:opacity-60` dimmed them all at once —
 * and the ink calls had no pressed state of their own. So: no shared disabled, no
 * disabled-dim on these (the call in flight shows a spinner instead), and an `active:`
 * state on the button under the finger. The confirmation lives on that button too.
 */
const CALL_BTN =
  'inline-flex flex-col items-center justify-center gap-0.5 leading-tight rounded-lg font-mono tracking-[0.1em] uppercase transition-[color,background-color,transform,box-shadow] motion-safe:active:scale-[0.97] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground disabled:cursor-progress';
const CALL_PRIMARY = `${CALL_BTN} bg-foreground text-background hover:bg-foreground/90 active:bg-foreground/70`;
const CALL_OUTLINE = `${CALL_BTN} border-2 border-foreground bg-card text-foreground hover:bg-accent active:bg-foreground active:text-background`;
const CALL_QUIET = `${CALL_BTN} border-control-border bg-muted text-foreground border hover:bg-accent active:bg-foreground active:text-background`;
/** The ring the call just sent wears with its «Enviado», in both themes. */
const CALL_SENT_RING = 'ring-2 ring-foreground ring-offset-2 ring-offset-card';

/** What the button says beside its name while it sends, and right after. */
function CallState({ status, copy }: { status: CallStatus; copy: LiveTowerMessages }) {
  if (status === 'sending')
    return (
      <span className="inline-flex items-center gap-1" data-call-state="sending">
        <LoaderCircle aria-hidden="true" className="size-3.5 motion-safe:animate-spin" />
        <span className="sr-only">{copy.callSending}</span>
      </span>
    );
  if (status === 'sent')
    return (
      // Under the call's name, smaller: a call four to a row has no room beside it.
      <span
        className="inline-flex items-center gap-1 text-[10px] tracking-[0.08em]"
        data-call-state="sent"
      >
        <Check aria-hidden="true" className="size-3" />
        {copy.callSent}
      </span>
    );
  return null;
}

const CALLS: CrewAlertType[] = ['stop', 'land', 'hold', 'traffic', 'people', 'battery'];
const SECTORS: Sector[] = ['nw', 'n', 'ne', 'w', 'e', 'sw', 's', 'se'];

interface Props {
  tower: Tower;
  copy: LiveTowerMessages;
  locale: 'es' | 'en';
  now: number;
  /** The phone's sheet: larger touch targets, the log above the controls. */
  phone?: boolean;
  /** The voice is muted: notes do not play on their own (said under the push-to-talk). */
  muted: boolean;
}

function clock(iso: string, locale: string): string {
  return new Date(iso).toLocaleTimeString(locale === 'en' ? 'en-GB' : 'es-ES', {
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'Europe/Madrid',
  });
}

function who(
  m: { sender_name: string | null; crew_role: string },
  copy: LiveTowerMessages,
): string {
  const role = copy.roles[m.crew_role as keyof typeof copy.roles] ?? m.crew_role;
  return `${m.sender_name ?? copy.deletedAccount} · ${role}`;
}

function presenceLine(p: TowerPresence, copy: LiveTowerMessages): string {
  const role = copy.roles[p.crew_role as keyof typeof copy.roles] ?? p.crew_role;
  return p.me ? `${copy.you} · ${role}` : `${p.user_name ?? copy.deletedAccount} · ${role}`;
}

export default function TowerPanel({ tower, copy, locale, now, phone = false, muted }: Props) {
  const [picking, setPicking] = useState<'traffic' | 'custom' | null>(null);
  const [custom, setCustom] = useState('');
  const [line, setLine] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  // PER CALL, never the tower's shared `sending`: see `CALL_BTN`.
  const [presses, setPresses] = useState<CallPresses>({});
  const [lineBusy, setLineBusy] = useState(false);
  const scroller = useRef<HTMLDivElement | null>(null);
  const count = tower.messages.length;

  // The newest message in view, as a chat does — and seen, since the panel is open.
  // The LOG scrolls, never the page: `scrollIntoView` would move every scrollable
  // ancestor too, the sheet sideways included.
  // biome-ignore lint/correctness/useExhaustiveDependencies: on a new message only.
  useEffect(() => {
    const box = scroller.current;
    // After the frame is laid out, or a late font leaves the newest line half under.
    const frame = requestAnimationFrame(() => {
      if (box) box.scrollTop = box.scrollHeight;
    });
    tower.markSeen();
    return () => cancelAnimationFrame(frame);
  }, [count]);

  // Each «Enviado» goes back to rest on its own after its moment.
  useEffect(() => {
    const wait = nextPruneIn(presses, Date.now());
    if (wait === null) return;
    const id = window.setTimeout(() => setPresses((p) => pressPrune(p, Date.now())), wait + 20);
    return () => window.clearTimeout(id);
  }, [presses]);

  /** Sends one call and marks ONLY its own button; the others stay live. */
  async function sendCall(key: string, body: Parameters<Tower['send']>[0]): Promise<boolean> {
    if (presses[key]?.phase === 'sending') return false;
    setProblem(null);
    setPresses((p) => pressBegin(p, key, Date.now()));
    const failed = await tower.send(body);
    setPresses((p) => pressDone(p, key, failed === null, Date.now()));
    if (failed) setProblem(failed);
    return failed === null;
  }

  async function call(type: CrewAlertType, sector?: Sector) {
    setPicking(null);
    await sendCall(callKey(type, sector), { kind: 'alert', alert_type: type, sector });
  }

  async function sendCustom(e: FormEvent) {
    e.preventDefault();
    const text = custom.trim();
    if (!text) return;
    if (await sendCall('custom', { kind: 'alert', alert_type: 'custom', text })) {
      setCustom('');
      setPicking(null);
    }
  }

  async function sendLine(e: FormEvent) {
    e.preventDefault();
    const text = line.trim();
    if (!text || lineBusy) return;
    setLineBusy(true);
    const failed = await tower.send({ kind: 'text', text });
    setLineBusy(false);
    if (failed) setProblem(failed);
    else setLine('');
  }

  // The wall clock and not the `now` prop: that one ticks for the countdowns, and a
  // confirmation has to appear the instant the answer lands.
  const at = Date.now();
  const statusOf = (type: CrewAlertType | 'custom'): CallStatus =>
    type === 'traffic'
      ? callGroupStatus(Object.values(presses), 'traffic', at)
      : callStatus(presses[type] ?? null, type, at);
  const ringIf = (status: CallStatus) => (status === 'sent' ? CALL_SENT_RING : '');

  const others = tower.presence.filter((p) => !p.me);
  const pttLeft =
    tower.ptt.phase === 'recording' && tower.ptt.startedAt !== null
      ? Math.max(0, Math.ceil((MAX_NOTE_MS - (now - tower.ptt.startedAt)) / 1000))
      : null;

  const head = (
    <div className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 font-mono text-xs tracking-[0.16em] uppercase">
        <p className="text-muted-foreground flex items-center gap-2">
          <RadioTower aria-hidden="true" className="size-4" />
          {'//'} {copy.title}
        </p>
        <p
          className={tower.connection === 'live' ? 'text-foreground' : 'text-muted-foreground'}
          aria-live="polite"
        >
          {copy.connection[tower.connection]}
        </p>
      </div>
      <p className="text-sm break-words">
        <span className="text-muted-foreground">{copy.here}: </span>
        {others.length === 0
          ? copy.alone
          : [...others, ...tower.presence.filter((p) => p.me)]
              .map((p) => presenceLine(p, copy))
              .join(' · ')}
      </p>
      <div className="border-info border-l-4 pl-3 text-[13px] leading-snug">
        <p className="font-medium">{copy.radio}</p>
        <p className="text-muted-foreground">{copy.appOpen}</p>
      </div>
    </div>
  );

  const calls = (
    <div className="@container">
      <p className="text-muted-foreground font-mono text-[11px] tracking-[0.14em] uppercase">
        {copy.alertsTitle}
      </p>
      {picking === 'traffic' ? (
        <div className="mt-2">
          <p className="text-sm font-medium">{copy.sectorTitle}</p>
          <div className="mt-2 grid grid-cols-3 gap-2">
            {SECTORS.map((s) => (
              <button
                key={s}
                type="button"
                className={`${CALL_OUTLINE} h-12 text-xs ${s === 'n' ? 'col-start-2' : ''}`}
                onClick={() => call('traffic', s)}
              >
                {copy.sectors[s]}
              </button>
            ))}
            <button
              type="button"
              className={`${CALL_OUTLINE} col-span-2 h-12 text-xs`}
              onClick={() => call('traffic')}
            >
              {copy.sectorUnknown}
            </button>
            <button
              type="button"
              className={`${BTN} border-control-border bg-muted h-12 border text-xs`}
              onClick={() => setPicking(null)}
            >
              {copy.cancel}
            </button>
          </div>
        </div>
      ) : picking === 'custom' ? (
        <form className="mt-2 space-y-2" onSubmit={sendCustom}>
          <input
            // biome-ignore lint/a11y/noAutofocus: the field the person just asked for.
            autoFocus
            className="border-control-border bg-card h-12 w-full rounded-lg border px-3 text-base"
            maxLength={80}
            value={custom}
            onChange={(e) => setCustom(e.target.value)}
            placeholder={copy.customPlaceholder}
            aria-label={copy.alerts.custom}
          />
          <div className="grid grid-cols-2 gap-2">
            <button
              type="button"
              className={`${BTN} border-control-border bg-muted h-12 border text-xs`}
              onClick={() => setPicking(null)}
            >
              {copy.cancel}
            </button>
            <button
              type="submit"
              className={`${CALL_PRIMARY} h-12 text-xs disabled:opacity-60`}
              disabled={statusOf('custom') === 'sending' || !custom.trim()}
              aria-busy={statusOf('custom') === 'sending'}
            >
              {copy.customSend}
              <CallState status={statusOf('custom')} copy={copy} />
            </button>
          </div>
        </form>
      ) : (
        <div className={`mt-2 grid gap-2 ${phone ? 'grid-cols-2' : 'grid-cols-4'}`}>
          {CALLS.map((type) => {
            const status = statusOf(type);
            return (
              <button
                key={type}
                type="button"
                data-call={type}
                className={`${type === 'stop' || type === 'land' ? CALL_PRIMARY : CALL_OUTLINE} ${phone ? 'h-14 text-sm' : 'h-11 px-1 text-xs'} font-semibold ${ringIf(status)}`}
                onClick={() => (type === 'traffic' ? setPicking('traffic') : call(type))}
                // Only the call in flight refuses a second tap: the others stay live.
                disabled={status === 'sending'}
                aria-busy={status === 'sending'}
              >
                {copy.alerts[type]}
                <CallState status={status} copy={copy} />
              </button>
            );
          })}
          <button
            type="button"
            data-call="custom"
            className={`${CALL_QUIET} ${phone ? 'col-span-full h-12' : 'col-span-2 h-11'} text-xs ${ringIf(statusOf('custom'))}`}
            onClick={() => setPicking('custom')}
          >
            {copy.alerts.custom}
            <CallState status={statusOf('custom')} copy={copy} />
          </button>
        </div>
      )}
      {/* The confirmation is ON the call that was sent; this line only tells a screen
          reader, so the grid does not grow a second «sent» under the first. */}
      <p className="sr-only" aria-live="polite">
        {tower.feedback ?? ''}
      </p>
      {problem && <p className="text-destructive mt-2 text-sm">{problem}</p>}
    </div>
  );

  const log = (
    <div>
      <p className="text-muted-foreground font-mono text-[11px] tracking-[0.14em] uppercase">
        {copy.logTitle}
      </p>
      {tower.messages.length === 0 ? (
        <p className="text-muted-foreground mt-2 text-sm">{copy.logEmpty}</p>
      ) : (
        <ol className="mt-2 space-y-2">
          {tower.messages.map((m) => (
            <LogEntry
              key={m.id}
              m={m}
              copy={copy}
              locale={locale}
              now={now}
              playing={tower.playing === m.id}
              noneText={
                copy.noteNone[tower.transcriptionReason as keyof typeof copy.noteNone] ??
                copy.noteNone.other
              }
              onPlay={() => (tower.playing === m.id ? tower.stopPlaying() : tower.play(m.id))}
            />
          ))}
        </ol>
      )}
    </div>
  );

  const pttLabel =
    tower.ptt.phase === 'recording'
      ? phone
        ? `${copy.pttRecording} · ${copy.pttLeft.replace('{s}', String(pttLeft ?? 0))}`
        : copy.pttLeft.replace('{s}', String(pttLeft ?? 0))
      : tower.ptt.phase === 'sending'
        ? phone
          ? copy.pttSending
          : copy.pttSendingShort
        : phone
          ? copy.pttIdle
          : copy.pttShort;
  const ptt = (
    <button
      type="button"
      className={`${tower.ptt.phase === 'recording' ? 'bg-destructive text-background' : 'bg-foreground text-background'} ${BTN} touch-none select-none ${phone ? 'h-16 w-full text-sm' : 'h-12 shrink-0 px-4 text-xs'} font-semibold`}
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture?.(e.pointerId);
        tower.ptt.press();
      }}
      onPointerUp={() => tower.ptt.release()}
      onPointerCancel={() => tower.ptt.cancel()}
      onContextMenu={(e) => e.preventDefault()}
      aria-label={copy.pttIdle}
      aria-pressed={tower.ptt.phase === 'recording'}
      disabled={tower.ptt.phase === 'sending'}
    >
      <Mic aria-hidden="true" className={phone ? 'size-5' : 'size-4'} />
      {pttLabel}
    </button>
  );
  const lineForm = (
    <form className="flex min-w-0 flex-1 gap-2" onSubmit={sendLine}>
      <input
        className="border-control-border bg-card h-12 min-w-0 flex-1 rounded-lg border px-3 text-base"
        maxLength={500}
        value={line}
        onChange={(e) => setLine(e.target.value)}
        placeholder={copy.composerPlaceholder}
        aria-label={copy.composerLabel}
      />
      {/* A chat row: the send button keeps its width beside the line (the phone's
          100 % rule for a form's action is for a form's LAST action, ADR-058). */}
      <button
        type="submit"
        data-intrinsic-width
        className={`${BTN_OUTLINE} h-12 shrink-0 px-3 text-xs`}
        disabled={lineBusy || !line.trim()}
        aria-label={copy.send}
        title={copy.send}
      >
        <Send aria-hidden="true" className="size-4" />
        {phone && <span className="hidden @[20rem]:inline">{copy.send}</span>}
      </button>
    </form>
  );
  const composer = (
    <div className="space-y-2">
      {phone ? (
        <>
          <div className="flex gap-2">{lineForm}</div>
          {ptt}
        </>
      ) : (
        <div className="flex gap-2">
          {lineForm}
          {ptt}
        </div>
      )}
      <p className="text-muted-foreground text-xs">
        {[
          tower.transcribes
            ? copy.transcribesYes
            : (copy.noteNone[tower.transcriptionReason as keyof typeof copy.noteNone] ??
              copy.noteNone.other),
          muted ? copy.autoplayMuted : null,
        ]
          .filter(Boolean)
          .join(' ')}
      </p>
      {tower.ptt.problem && <p className="text-destructive text-sm">{tower.ptt.problem}</p>}
    </div>
  );

  return (
    <div className="@container flex min-h-0 w-full flex-1 flex-col gap-3">
      <div className="shrink-0 space-y-3">
        {head}
        {calls}
      </div>
      <div
        ref={scroller}
        data-allow-scroll
        className="border-border min-h-24 flex-1 overflow-y-auto overscroll-contain border-t pt-3"
      >
        {log}
      </div>
      <div className="border-border shrink-0 border-t pt-3">{composer}</div>
    </div>
  );
}

/** The tools a shared answer consulted, as nouns («la normativa»), once each, in order. */
function consultedLine(
  consulted: readonly string[] | null,
  sources: LiveTowerMessages['sharedAnswer']['sources'],
): string | null {
  if (!consulted?.length) return null;
  const words: string[] = [];
  for (const name of consulted) {
    const word = sources[toolStepKey(name)];
    if (!words.includes(word)) words.push(word);
  }
  return words.join(' · ');
}

function LogEntry({
  m,
  copy,
  locale,
  now,
  playing,
  noneText,
  onPlay,
}: {
  m: TowerMessage;
  copy: LiveTowerMessages;
  locale: 'es' | 'en';
  now: number;
  playing: boolean;
  /** Why notes are not transcribed NOW (the studio's plan and minutes). */
  noneText: string;
  onPlay(): void;
}) {
  const meta = `${m.by_me ? copy.you : who(m, copy)} · ${clock(m.created_at, locale)}`;
  if (m.kind === 'alert') {
    const word = m.alert_type ? copy.alertWords[m.alert_type] : copy.alertWords.custom;
    return (
      <li className="bg-card border-warn flex overflow-hidden rounded-lg border">
        <span aria-hidden="true" className="bg-warn w-1.5 shrink-0" />
        <div className="min-w-0 px-3 py-2">
          <p className="text-warn font-mono text-[11px] font-medium tracking-[0.14em] break-words uppercase">
            {word} · {meta}
          </p>
          <p className="mt-0.5 text-[15px] leading-snug break-words">{m.message ?? m.text}</p>
        </div>
      </li>
    );
  }
  if (m.kind === 'ask') {
    // A «Preguntar» answer SHARED by its asker (migration 0160): who shared it, the
    // question, the assistant's words and the assistant's rule (#223). A neutral card:
    // it is information, never a condition, and it is never spoken.
    const s = copy.sharedAnswer;
    const by = m.by_me ? s.byYou : s.by.replace('{who}', who(m, copy));
    const consulted = consultedLine(m.consulted, s.sources);
    const answeredAt = m.answered_at
      ? s.answeredAt.replace('{clock}', clock(m.answered_at, locale))
      : null;
    return (
      <li className="bg-card border-border rounded-lg border px-3 py-2">
        <p className="text-muted-foreground font-mono text-[11px] tracking-[0.14em] break-words uppercase">
          {s.kicker} · {by} · {clock(m.created_at, locale)}
        </p>
        {m.question && (
          <p className="text-muted-foreground mt-1 text-sm break-words">
            {locale === 'en' ? `“${m.question}”` : `«${m.question}»`}
          </p>
        )}
        <p className="mt-1 text-[15px] leading-snug text-pretty break-words">
          {m.answer ?? m.text}
        </p>
        <p className="text-muted-foreground mt-2 font-mono text-[11px] leading-snug tracking-[0.12em] break-words uppercase">
          {[consulted ? s.consulted.replace('{list}', consulted) : null, answeredAt]
            .filter(Boolean)
            .join(' · ')}
          <span className="mt-0.5 block font-sans text-xs tracking-normal normal-case">
            {s.advisory}
          </span>
        </p>
      </li>
    );
  }
  if (m.kind === 'text') {
    return (
      <li
        className={`rounded-lg px-3 py-2 ${m.by_me ? 'bg-muted' : 'bg-card border-border border'}`}
      >
        <p className="text-muted-foreground font-mono text-[11px] tracking-[0.14em] break-words uppercase">
          {meta}
        </p>
        <p className="mt-0.5 text-[15px] leading-snug break-words whitespace-pre-wrap">{m.text}</p>
      </li>
    );
  }
  const state = transcriptState(m, now);
  const transcript =
    state === 'done'
      ? `«${m.transcript}»`
      : state === 'pending'
        ? copy.notePending
        : state === 'empty'
          ? copy.noteEmpty
          : state === 'failed'
            ? copy.noteFailed
            : noneText;
  const seconds = copy.noteSeconds.replace(
    '{s}',
    String(Math.max(1, Math.round((m.audio_ms ?? 0) / 1000))),
  );
  return (
    <li className={`rounded-lg px-3 py-2 ${m.by_me ? 'bg-muted' : 'bg-card border-border border'}`}>
      <p className="text-muted-foreground font-mono text-[11px] tracking-[0.14em] break-words uppercase">
        {copy.noteLabel} · {meta}
      </p>
      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1.5">
        {m.audio_available ? (
          <button
            type="button"
            className={`${BTN_OUTLINE} h-10 px-3 text-xs`}
            onClick={onPlay}
            aria-pressed={playing}
          >
            {playing ? (
              <Pause aria-hidden="true" className="size-4" />
            ) : (
              <Play aria-hidden="true" className="size-4" />
            )}
            {playing ? copy.notePlaying : copy.notePlay} · {seconds}
          </button>
        ) : (
          <p className="text-muted-foreground text-xs">{copy.noteExpired}</p>
        )}
      </div>
      <p
        className={`mt-1 text-[15px] leading-snug break-words ${state === 'done' ? '' : 'text-muted-foreground text-sm'}`}
      >
        {transcript}
      </p>
    </li>
  );
}
