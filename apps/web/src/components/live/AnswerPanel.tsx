// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the component `Rodando / Respuesta` of
 * `design/rodando/SPEC.md` § Voz — what «Preguntar» is doing, over the map on the
 * tablet (bottom right, 440 px) and above the tiles on the phone.
 *
 * Listening (the words so far, when the browser transcribes), thinking (with
 * «Cancelar»), the answer read aloud (with «Parar»), the answer interrupted by an
 * alert (with «Repetir la respuesta»), and the three that are not voice: the text
 * field, the assistant's quota spent (a link to the plans, or to Support at the top
 * plan) and a problem. Neutral card: the voice is not a condition of the flight, so
 * no semantic colour. The answer carries the assistant's rule (#223): it advises
 * with our sources and authorises nothing.
 */

import { AudioLines, Check, CirclePause, Keyboard, Mic, MicOff, Share2 } from 'lucide-react';
import { useState } from 'react';
import { studioButtonVariants } from '@/components/ui/button-studio';
import type { LiveVoiceMessages } from '@/lib/i18n/messages';
import { glueUnits } from '@/lib/spoken-text';
import { clockOf } from '@/lib/voice-ui';
import AskProgressCard from './AskProgressCard';
import type { VoiceAsk } from './useVoiceAsk';

const KICKER = 'font-mono text-[13px] font-semibold tracking-[0.14em] uppercase';
/** The source line: a block of its own, the card's full width, never squeezed beside a
 *  button (at 390 px it used to wrap into three mono lines next to «Parar»). */
const FOOT =
  'text-muted-foreground mt-4 border-control-border border-t pt-3 font-mono text-[11px] leading-snug tracking-[0.12em] break-words uppercase';
/** Actions fill the card's width: one per row on the phone, side by side on wider. */
const ACTIONS = 'mt-4 flex flex-col gap-3 sm:flex-row';
/** Two actions one above the other, whatever the width (the answer with its share). */
const STACKED = 'mt-4 flex flex-col gap-3';
const BTN =
  'inline-flex min-h-12 w-full min-w-0 items-center justify-center rounded-lg border border-control-border bg-control px-5 py-2 text-center font-mono text-sm tracking-[0.12em] break-words text-foreground uppercase hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground sm:flex-1';
const QUIET_BTN = `${studioButtonVariants({ variant: 'quiet' })} min-h-12 w-full whitespace-normal text-xs sm:flex-1`;

/**
 * «Compartir con la tripulación» (migration 0160): the answer is the asker's until they
 * share it. `null` = no button (no open session, no answer id, or the card is not the
 * asker's). `shared` comes from the tower's log, so another device of mine that shared
 * it shows it here too.
 */
export interface AnswerShare {
  status: 'idle' | 'sending' | 'shared';
  problem: string | null;
  onShare(): void;
}

interface Props {
  ask: VoiceAsk;
  copy: LiveVoiceMessages;
  locale: 'es' | 'en';
  /** «Open-Meteo · hace 3 min»: how old the screen's data is, beside the answer. */
  dataAge: string | null;
  phone?: boolean;
  share?: AnswerShare | null;
}

function quoted(text: string, locale: string): string {
  return locale === 'en' ? `“${text}”` : `«${text}»`;
}

export default function AnswerPanel({
  ask,
  copy,
  locale,
  dataAge,
  phone = false,
  share = null,
}: Props) {
  const [typed, setTyped] = useState('');
  const p = copy.panel;
  const { phase } = ask;
  if (phase === 'idle') return null;
  const card = `bg-card border-control-border rounded-xl border p-5 ${phone ? '' : 'shadow-[0_8px_24px_rgb(0_0_0/0.12)]'}`;
  // The answer is read in a glance, mid-flight: a size up from body text, a relaxed
  // measure, and `text-pretty` so a short last line does not dangle.
  const answerSize = phone ? 'text-base leading-normal' : 'text-lg leading-relaxed';
  const question = ask.heard ? (
    <p className="text-muted-foreground mt-2 text-sm break-words">{quoted(ask.heard, locale)}</p>
  ) : null;

  if (phase === 'listening') {
    return (
      <section className={card} aria-live="polite">
        <p className={`${KICKER} flex items-center gap-2`}>
          <Mic aria-hidden="true" className="size-4" />
          {p.listening}
        </p>
        <p className={`mt-3 text-xl ${ask.heard ? '' : 'text-muted-foreground'}`}>
          {ask.heard
            ? quoted(ask.heard, locale)
            : ask.mode === 'premium'
              ? p.recording
              : p.speakNow}
        </p>
        <p className={FOOT}>{p.listeningFoot}</p>
      </section>
    );
  }

  if (phase === 'thinking') {
    // What is being done NOW, as the stream tells it (`AskProgressCard.tsx`).
    return (
      <AskProgressCard ask={ask} copy={copy} locale={locale} card={card} answerSize={answerSize} />
    );
  }

  if ((phase === 'answering' || phase === 'answered') && ask.answer) {
    const speaking = phase === 'answering';
    return (
      <section className={card} aria-live="polite">
        <p className={`${KICKER} flex items-center gap-2`}>
          <AudioLines aria-hidden="true" className="size-4" />
          {speaking ? p.answer : p.answerText}
        </p>
        {question}
        {/* Plain text by contract (#341): the API serves it so and `useVoiceAsk`
            strips whatever Markdown a server older than that still sends. */}
        <p className={`mt-3 ${answerSize} text-pretty break-words`}>
          {glueUnits(ask.answer.answer)}
        </p>
        {ask.answer.truncated && (
          <p className="text-muted-foreground mt-2 text-sm">{p.truncated}</p>
        )}
        <p className={FOOT}>
          {[p.source, dataAge].filter(Boolean).join(' · ')}
          <span className="mt-1 block font-sans text-xs tracking-normal normal-case">
            {p.advisory}
          </span>
        </p>
        {/* With «Compartir con la tripulación» the two actions stack: side by side in a
            440 px card the share broke into three lines of mono capitals. */}
        <div className={share ? STACKED : ACTIONS}>
          <button type="button" className={BTN} onClick={speaking ? ask.stop : ask.close}>
            {speaking ? p.stop : p.close}
          </button>
          {share && (
            <button
              type="button"
              className={BTN}
              onClick={share.onShare}
              disabled={share.status !== 'idle'}
              aria-live="polite"
            >
              {share.status === 'shared' ? (
                <Check aria-hidden="true" className="mr-2 size-4 shrink-0" />
              ) : (
                <Share2 aria-hidden="true" className="mr-2 size-4 shrink-0" />
              )}
              {share.status === 'shared'
                ? p.shared
                : share.status === 'sending'
                  ? p.sharing
                  : p.share}
            </button>
          )}
        </div>
        {share && share.status !== 'shared' && (
          <p className="text-muted-foreground mt-2 text-sm text-pretty">
            {share.problem ? (
              <span className="text-destructive">{share.problem}</span>
            ) : (
              p.shareHint
            )}
          </p>
        )}
      </section>
    );
  }

  if (phase === 'interrupted' && ask.answer) {
    const type = ask.interruptedBy?.type ?? 'data';
    const name = p.alertTypes[type as keyof typeof p.alertTypes] ?? type;
    return (
      <section className={card} aria-live="polite">
        <p className={`${KICKER} flex items-center gap-2`}>
          <CirclePause aria-hidden="true" className="size-4" />
          {p.interrupted}
        </p>
        {question}
        <p className={`text-muted-foreground mt-3 ${answerSize} text-pretty break-words`}>
          {p.interruptedBody.replace('{type}', name)}
        </p>
        <p className={FOOT}>
          {[ask.interruptedBy ? clockOf(ask.interruptedBy.at, locale) : null, p.alert, name]
            .filter(Boolean)
            .join(' · ')}
        </p>
        <div className={ACTIONS}>
          <button type="button" className={BTN} onClick={ask.repeat}>
            {p.repeatAnswer}
          </button>
        </div>
      </section>
    );
  }

  if (phase === 'typing') {
    return (
      <section className={card}>
        <p className={`${KICKER} flex items-center gap-2`}>
          <Keyboard aria-hidden="true" className="size-4" />
          {p.typing}
        </p>
        <p className="text-muted-foreground mt-2 text-sm">{ask.problem ?? p.typingWhy}</p>
        <form
          className="mt-3 flex flex-col gap-3 sm:flex-row"
          onSubmit={(e) => {
            e.preventDefault();
            ask.submit(typed);
            setTyped('');
          }}
        >
          <input
            // biome-ignore lint/a11y/noAutofocus: the field IS what the button opened.
            autoFocus
            type="text"
            value={typed}
            maxLength={1000}
            onChange={(e) => setTyped(e.target.value)}
            placeholder={p.placeholder}
            aria-label={p.typing}
            className="border-control-border bg-background h-12 w-full min-w-0 rounded-lg border px-3 text-base sm:flex-1"
          />
          <button
            type="submit"
            className={`${BTN} sm:w-auto sm:flex-none`}
            disabled={!typed.trim()}
          >
            {p.send}
          </button>
        </form>
        <div className={ACTIONS}>
          <button type="button" className={QUIET_BTN} onClick={ask.close}>
            {p.close}
          </button>
        </div>
      </section>
    );
  }

  if (phase === 'no_quota') {
    const top = ask.noQuota ? !ask.noQuota.upgradable : false;
    return (
      <section className={card}>
        <p className={`${KICKER} flex items-center gap-2`}>
          <MicOff aria-hidden="true" className="size-4" />
          {p.noQuota}
        </p>
        <p className="mt-2 text-base leading-snug">
          {ask.noQuota?.detail ?? (top ? p.noQuotaTop : p.noQuotaBody)}
        </p>
        <div className={ACTIONS}>
          <a
            className={BTN}
            href={top ? '/studio/soporte' : locale === 'en' ? '/en/precios' : '/precios'}
          >
            {top ? p.support : p.plans}
          </a>
          <button type="button" className={QUIET_BTN} onClick={ask.close}>
            {p.close}
          </button>
        </div>
      </section>
    );
  }

  // A problem: said, and the button is ready for another question.
  return (
    <section className={card} aria-live="assertive">
      <p className={`${KICKER} flex items-center gap-2`}>
        <MicOff aria-hidden="true" className="size-4" />
        {copy.ask.idle}
      </p>
      <p className="mt-2 text-base break-words">{ask.problem ?? p.failed}</p>
      <div className={ACTIONS}>
        <button type="button" className={QUIET_BTN} onClick={ask.close}>
          {p.close}
        </button>
      </div>
    </section>
  );
}
