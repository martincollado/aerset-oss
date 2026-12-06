// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando»: what «Preguntar» is doing NOW, while the answer is being made.
 *
 * The owner, 2026-10-01: «cuando se pone en pensando e igual no da respuesta en
 * segundos es una ux horrible … que por streaming te diga qué está haciendo en ese
 * momento como lo hace el asistente». So the card is the studio assistant's own
 * activity chrome (`components/agent/Activity.tsx`: the rotor, the client's
 * stopwatch in whole seconds, one row per consultation that gets its tick when it
 * ends) fed by `/v1/live/voice/ask/stream` — plus Rodando's two steps of its own, the
 * transcription before and the voice after. The headline names the step under way.
 *
 * Two differences from the chat panel, both on purpose:
 * - **Nothing here is spoken**: in flight a voice saying «consultando la meteo» is
 *   noise over the radio. The steps are painted; the voice says the answer.
 * - **No green tick**: the card is neutral like the rest of the answer (a voice is
 *   not a condition of the flight), so a finished step is a tick in ink-grey.
 *
 * `prefers-reduced-motion`: the rotor stops (its `RotorStyle` carries the media
 * query) and the stopwatch keeps counting — less is shown, never something else.
 */

import { elapsed, Rotor, RotorStyle, took, useElapsed } from '@/components/agent/Activity';
import type { LiveVoiceMessages } from '@/lib/i18n/messages';
import { currentStep, progressRows } from '@/lib/live-ask-progress';
import { glueUnits } from '@/lib/spoken-text';
import type { VoiceAsk } from './useVoiceAsk';

const KICKER = 'font-mono text-[13px] font-semibold tracking-[0.14em] uppercase';
const FOOT =
  'text-muted-foreground mt-4 border-control-border border-t pt-3 font-mono text-[11px] leading-snug tracking-[0.12em] break-words uppercase';
const BTN =
  'inline-flex min-h-12 w-full min-w-0 items-center justify-center rounded-lg border border-control-border bg-control px-5 py-2 text-center font-mono text-sm tracking-[0.12em] break-words text-foreground uppercase hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground sm:flex-1';

interface Props {
  ask: VoiceAsk;
  copy: LiveVoiceMessages;
  locale: 'es' | 'en';
  card: string;
  answerSize: string;
}

function quoted(text: string, locale: string): string {
  return locale === 'en' ? `“${text}”` : `«${text}»`;
}

export default function AskProgressCard({ ask, copy, locale, card, answerSize }: Props) {
  const p = copy.panel;
  const progress = ask.progress;
  const ms = useElapsed(progress?.startedAt ?? null);
  const rows = progress ? progressRows(progress) : [];
  const now = progress ? currentStep(progress) : 'thinking';
  const heard = progress?.heard || ask.heard;
  return (
    <section className={card} aria-busy="true">
      <RotorStyle />
      <p className={`${KICKER} flex items-center gap-2`}>
        <Rotor />
        {/* The step under way is what a screen reader hears change; the
            stopwatch is a `timer`, which a live region would read every second. */}
        <span role="status" className="min-w-0 flex-1 break-words">
          {p.steps[now]}
        </span>
        {progress && (
          <span
            role="timer"
            aria-label={p.elapsedLabel}
            className="text-muted-foreground shrink-0 tabular-nums"
          >
            {elapsed(ms)}
          </span>
        )}
      </p>
      {heard && (
        <p className="text-muted-foreground mt-2 text-sm break-words">{quoted(heard, locale)}</p>
      )}
      {progress?.answer && (
        // The text is printed the moment the turn ends; the voice follows.
        <p className={`mt-3 ${answerSize} text-pretty break-words`}>{glueUnits(progress.answer)}</p>
      )}
      {rows.length > 0 && (
        <ul className="mt-3 space-y-1.5" data-ask-steps>
          {rows.map((row) => (
            <li key={row.id} className="flex items-center gap-2 text-sm">
              {row.state === 'running' ? (
                <Rotor className="text-muted-foreground" />
              ) : (
                <span
                  aria-hidden="true"
                  className="text-muted-foreground w-[1.05em] shrink-0 text-center font-mono leading-none"
                >
                  {row.state === 'failed' ? '✕' : '✓'}
                </span>
              )}
              <span
                className={
                  row.state === 'running'
                    ? 'min-w-0 flex-1 break-words'
                    : 'text-muted-foreground min-w-0 flex-1 break-words'
                }
              >
                {p.steps[row.key]}
                {row.state === 'failed' ? ` · ${p.stepFailed}` : ''}
              </span>
              {row.ms > 0 && (
                <span className="text-muted-foreground shrink-0 font-mono text-[11px] tabular-nums">
                  {took(row.ms)}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className={FOOT}>{p.thinkingFoot}</p>
      <div className="mt-4 flex flex-col gap-3 sm:flex-row">
        <button type="button" className={BTN} onClick={ask.cancel}>
          {p.cancel}
        </button>
      </div>
    </section>
  );
}
