// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): «Preguntar» — the component `Rodando / Preguntar` of
 * `design/rodando/SPEC.md` § Voz. ONE big button, held to talk; the only filled
 * primary of the screen.
 *
 * Four states: rest (filled, «Mantén pulsado»), listening (filled + ring + the
 * microphone's level bars, «Suelta para enviar»), thinking (control skin, «Con esta
 * pantalla») and answering (filled, «Mantén para otra»). No wake word: nothing
 * listens unless the button is held (pointer, or Space / Enter held). Sliding the
 * pointer off the button while held cancels; Escape too.
 *
 * It is NEVER hidden: without premium minutes it listens with the browser, without
 * a recogniser it opens a text field, and with the assistant's quota spent it says
 * so (`useVoiceAsk.ts`, `voice-ui.ts::askMode`). The state lives in the hook so the
 * tablet and the phone mount the same question.
 */

import { Loader, Mic } from 'lucide-react';
import { useRef } from 'react';
import type { LiveVoiceMessages } from '@/lib/i18n/messages';
import type { VoiceAsk } from './useVoiceAsk';

/** How far outside the button a held pointer may wander before it cancels. */
const SLIDE_OFF_PX = 24;
const BAR_SHAPE = [0.35, 0.6, 0.85, 1, 0.7, 1, 0.8, 0.55, 0.4];

const BASE =
  'relative flex touch-none items-center gap-3 rounded-xl px-5 py-2 text-left select-none transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground';

interface Props {
  ask: VoiceAsk;
  copy: LiveVoiceMessages;
  /** 64 px on both layouts; the phone's row decides the width. */
  className?: string;
}

export default function AskButton({ ask, copy, className = 'w-full' }: Props) {
  const node = useRef<HTMLButtonElement | null>(null);
  const { phase } = ask;
  const listening = phase === 'listening';
  const thinking = phase === 'thinking';
  const answering = phase === 'answering' || phase === 'answered' || phase === 'interrupted';

  const hint = listening
    ? copy.ask.listeningHint
    : thinking
      ? copy.ask.thinkingHint
      : answering
        ? copy.ask.again
        : ask.mode === 'no_quota'
          ? copy.ask.noQuotaHint
          : ask.mode === 'text'
            ? copy.ask.typeHint
            : copy.ask.idleHint;
  const title = listening ? copy.ask.listening : thinking ? copy.ask.thinking : copy.ask.idle;
  const skin = thinking
    ? 'border border-control-border bg-control text-foreground'
    : 'bg-primary text-primary-foreground hover:bg-primary/90';

  const outside = (e: React.PointerEvent) => {
    const r = node.current?.getBoundingClientRect();
    if (!r) return false;
    return (
      e.clientX < r.left - SLIDE_OFF_PX ||
      e.clientX > r.right + SLIDE_OFF_PX ||
      e.clientY < r.top - SLIDE_OFF_PX ||
      e.clientY > r.bottom + SLIDE_OFF_PX
    );
  };

  return (
    <button
      ref={node}
      type="button"
      aria-label={copy.ask.label}
      aria-pressed={listening}
      aria-busy={thinking}
      disabled={thinking}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        ask.press();
      }}
      onPointerMove={(e) => {
        if (listening && outside(e)) ask.slideOut();
      }}
      onPointerUp={() => ask.release()}
      onPointerCancel={() => ask.slideOut()}
      onKeyDown={(e) => {
        if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) {
          e.preventDefault();
          ask.press();
        } else if (e.key === 'Escape') ask.slideOut();
      }}
      onKeyUp={(e) => {
        if (e.key === ' ' || e.key === 'Enter') {
          e.preventDefault();
          ask.release();
        }
      }}
      onContextMenu={(e) => e.preventDefault()}
      className={`${BASE} ${skin} ${listening ? 'ring-foreground/50 ring-[5px]' : ''} min-h-16 ${className}`}
    >
      {thinking ? (
        <Loader aria-hidden="true" className="size-7 shrink-0 motion-safe:animate-spin" />
      ) : (
        <Mic aria-hidden="true" className="size-7 shrink-0" />
      )}
      <span className="min-w-0 flex-1">
        <span className="block font-mono text-base leading-tight font-semibold tracking-[0.14em] break-words uppercase">
          {title}
        </span>
        <span className="mt-0.5 block font-mono text-[11px] leading-snug tracking-[0.14em] break-words uppercase">
          {hint}
        </span>
      </span>
      {listening && (
        <span aria-hidden="true" className="flex h-8 shrink-0 items-center gap-[3px]">
          {BAR_SHAPE.map((shape, i) => {
            // Without a measured level (the browser's recogniser) the bars stand
            // still at half height: an honest «listening», not a fake meter.
            const lvl = ask.level ?? 0.5;
            const h = Math.max(0.18, Math.min(1, shape * (0.3 + lvl)));
            return (
              <span
                // biome-ignore lint/suspicious/noArrayIndexKey: a fixed row of nine bars.
                key={i}
                className="bg-primary-foreground w-[3px] rounded-full"
                style={{ height: `${Math.round(h * 100)}%` }}
              />
            );
          })}
        </span>
      )}
    </button>
  );
}
