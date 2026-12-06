// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the component `Rodando / Indicador de voz` of
 * `design/rodando/SPEC.md` § Voz — what the voice is doing, in a state line and a
 * detail line, and the door to the voice settings.
 *
 * The voice speaks ONLY IN FLIGHT (`live-speech.ts::voiceState`): «en espera» until
 * the «antes de despegar» checklist is complete, «en vuelo» with the next parte,
 * and quiet again after «al aterrizar». Muted is the pilot's choice and wins.
 *
 * And it ALWAYS says who speaks (the coordinator's rule with the voice intents):
 * «Voz premium», or «Voz del sistema · sin minutos premium este mes» — with the
 * reason it fell back (no minutes, offline, an error, a plan without it, the pilot's
 * own choice). The voice never cuts an alert, it changes who says it, and a change
 * the pilot is not told about reads as a fault. No semantic colour — the voice is
 * not a condition of the flight; states go by icon and text.
 */

import { AudioLines, ChevronRight, Hourglass, VolumeX } from 'lucide-react';
import type { LiveVoiceMessages } from '@/lib/i18n/messages';
import type { IndicatorState, VoiceSource } from '@/lib/voice-ui';

/** «Voz premium» / «Voz del sistema · sin conexión». */
export function sourceLine(source: VoiceSource, copy: LiveVoiceMessages): string {
  const c = copy.indicator;
  if (source.source === 'premium') return c.premiumVoice;
  if (source.why === null) return c.systemVoice;
  return c.sourceWhy.replace('{voice}', c.systemVoice).replace('{why}', c.why[source.why]);
}

interface Props {
  state: IndicatorState;
  /** Who speaks now, and why the system voice when it is the system voice. */
  source: VoiceSource;
  /** The detail of `active`/`briefing`: «Próximo parte en 12 min» / «… a las 18:15». */
  detail: string;
  copy: LiveVoiceMessages;
  phone?: boolean;
  onOpen(): void;
  className?: string;
}

export default function VoiceIndicator({
  state,
  source,
  detail,
  copy,
  phone = false,
  onOpen,
  className = '',
}: Props) {
  const c = copy.indicator;
  const lines: Record<IndicatorState, [string, string]> = {
    active: [phone ? c.activeShort : c.active, detail],
    briefing: [phone ? c.briefingShort : c.briefing, detail],
    waiting: [c.waiting, c.waitingDetail],
    landed: [c.landed, c.landedDetail],
    muted: [c.muted, c.mutedDetail],
  };
  const [title, line] = lines[state];
  const who = sourceLine(source, copy);
  const Icon =
    state === 'muted'
      ? VolumeX
      : state === 'waiting' || state === 'landed'
        ? Hourglass
        : AudioLines;
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={`${title}. ${who}. ${line ? `${line}. ` : ''}${c.open}`}
      className={`border-control-border bg-control hover:bg-accent flex w-full min-w-0 items-center rounded-xl border text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground ${phone ? 'min-h-14 gap-3 px-3 py-2' : 'min-h-16 gap-4 px-5 py-2'} ${className}`}
    >
      <Icon aria-hidden="true" className={`${phone ? 'size-6' : 'size-7'} shrink-0`} />
      <span aria-live="polite" className="min-w-0 flex-1">
        <span
          className={`block font-mono font-semibold uppercase ${phone ? 'text-[11px] leading-tight tracking-[0.1em]' : 'text-[13px] leading-tight tracking-[0.14em] break-words'}`}
        >
          {title}
        </span>
        <span
          data-voice-source={source.source}
          className={`block break-words ${phone ? 'text-[13px] leading-snug' : 'text-sm leading-snug'} ${source.source === 'premium' ? 'font-medium' : ''}`}
        >
          {who}
        </span>
        {line && (
          <span
            className={`text-muted-foreground block ${phone ? 'text-[13px] leading-snug' : 'text-sm leading-snug'}`}
          >
            {line}
          </span>
        )}
      </span>
      <ChevronRight aria-hidden="true" className="size-4 shrink-0" />
    </button>
  );
}
