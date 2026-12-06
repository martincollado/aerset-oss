// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the voice settings sheet of `design/rodando/SPEC.md`
 * § Voz — opened from the voice indicator. Over the map and the voice bar on the
 * tablet (the status column stays in view); from under the status bar on the phone.
 *
 * Five choices, saved as the PERSON's preference (`PUT /v1/live/voice/preferences`,
 * migrations 0151 and 0154) so they follow the pilot across devices — except
 * «Silenciar», which is this device's (the screen keeps it in `localStorage`):
 *
 * 1. the STYLE: natural (default) or aeronautical phraseology, with the same sample
 *    alert in both, composed by the announcer itself (`live-announcer.ts`);
 * 2. the PARTE: every 10 / 15 / 30 min or off — in flight only;
 * 3. the VOICE: male or female, and nothing more — the owner's decision: the pilot
 *    chooses the gender (and the language, from the account); WHICH voice is ours.
 *    «Probar la voz» says the sample alert with the chosen gender, style and voice,
 *    with its earcon; repeated, it comes from the phrase cache and costs nothing;
 * 4. WHO speaks: the system voice (offline, no cost) or premium, with this month's
 *    minutes, when they renew and the ladder of every plan (0 · 15 · 60 · 240);
 * 5. mute.
 */

import { useState } from 'react';
import { studioButtonVariants } from '@/components/ui/button-studio';
import type { LiveVoiceMessages } from '@/lib/i18n/messages';
import { type AnnouncerStyle, compose } from '@/lib/live-announcer';
import {
  VOICE_STATUS_URL,
  type VoiceGender,
  type VoicePreferences,
  type VoiceStatus,
} from '@/lib/voice-premium';
import { quotaShare, renewsLabel, SAMPLE_FACTS, SAMPLE_REASON } from '@/lib/voice-ui';

/** The sample alert of the sheet, shared with the app (`packages/live-core/voice-ui.ts`). */
export { SAMPLE_FACTS, SAMPLE_REASON };

const KICKER = 'text-muted-foreground font-mono text-xs tracking-[0.16em] uppercase';
const NOTE = 'text-muted-foreground text-sm leading-snug';
const SEG_BASE =
  'h-12 min-w-0 flex-1 px-1 font-mono text-xs tracking-[0.1em] whitespace-nowrap uppercase focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-foreground';

interface Props {
  status: VoiceStatus | null;
  copy: LiveVoiceMessages;
  locale: 'es' | 'en';
  muted: boolean;
  onToggleMute(): void;
  onSaved(prefs: VoicePreferences): void;
  onTest(prefs: VoicePreferences): void;
  onClose(): void;
  phone?: boolean;
}

function fill(template: string, values: Record<string, string | number>): string {
  return template.replace(/\{(\w+)\}/g, (_, k: string) => String(values[k] ?? ''));
}

function Segmented<T extends string | number>({
  options,
  value,
  label,
  onPick,
}: {
  options: { value: T; label: string }[];
  value: T;
  label: string;
  onPick(v: T): void;
}) {
  return (
    <fieldset
      aria-label={label}
      className="border-control-border bg-control flex overflow-hidden rounded-lg border"
    >
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={String(o.value)}
            type="button"
            aria-pressed={on}
            onClick={() => onPick(o.value)}
            className={`${SEG_BASE} ${on ? 'bg-foreground text-background' : 'hover:bg-accent text-foreground'}`}
          >
            {o.label}
          </button>
        );
      })}
    </fieldset>
  );
}

export default function VoiceSettings({
  status,
  copy,
  locale,
  muted,
  onToggleMute,
  onSaved,
  onTest,
  onClose,
  phone = false,
}: Props) {
  const s = copy.settings;
  const [prefs, setPrefs] = useState<VoicePreferences>(
    status?.preferences ?? {
      style: 'natural',
      report_every_min: 15,
      premium: true,
      voice_gender: 'm',
    },
  );
  const [note, setNote] = useState<string | null>(null);
  const premiumOffered = Boolean(
    status && status.minutes_limit > 0 && status.reason !== 'not_configured',
  );
  const premiumChosen = premiumOffered && prefs.premium;

  const save = async (next: VoicePreferences) => {
    setPrefs(next);
    setNote(null);
    try {
      const res = await fetch(VOICE_STATUS_URL, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(next),
      });
      setNote(res.ok ? s.saved : s.saveFailed);
      if (res.ok) onSaved(next);
    } catch {
      setNote(s.saveFailed);
    }
  };

  const example = (style: AnnouncerStyle) => compose(SAMPLE_REASON, SAMPLE_FACTS, locale, style);
  const q = (t: string) => (locale === 'en' ? `“${t}”` : `«${t}»`);
  const why =
    status?.reason === 'not_configured'
      ? s.notConfigured
      : status && status.minutes_limit === 0
        ? s.notInPlan
        : null;

  const styleBlock = (
    <section>
      <p className={KICKER}>{`// 01 · ${s.style}`}</p>
      <div className="mt-3">
        <Segmented
          label={s.style}
          value={prefs.style}
          options={[
            { value: 'natural' as const, label: s.styles.natural },
            { value: 'aeronautical' as const, label: s.styles.aeronautical },
          ]}
          onPick={(style) => void save({ ...prefs, style })}
        />
      </div>
      <p className={`${KICKER} mt-4 text-[11px]`}>{s.sameAlert}</p>
      <div className="mt-2 space-y-3">
        {(['natural', 'aeronautical'] as const).map((style) => (
          <div
            key={style}
            className={`rounded-xl p-4 ${prefs.style === style ? 'border-foreground border-2' : 'border-control-border border'}`}
          >
            <p className="font-mono text-[11px] tracking-[0.14em] uppercase">
              {s.styles[style]}
              {style === 'natural' ? ` · ${s.byDefault}` : ''}
            </p>
            <p className={`mt-1 ${phone ? 'text-sm' : 'text-base'} leading-snug`}>
              {q(example(style))}
            </p>
          </div>
        ))}
      </div>
      <p className={`${NOTE} mt-3`}>{s.styleNote}</p>
    </section>
  );

  const briefBlock = (
    <section>
      <p className={KICKER}>{`// 02 · ${s.brief}`}</p>
      <div className="mt-3">
        <Segmented
          label={s.brief}
          value={prefs.report_every_min}
          options={(status?.report_every_options ?? [10, 15, 30, 0])
            .slice()
            .sort((a, b) => (a === 0 ? 1 : b === 0 ? -1 : a - b))
            .map((n) => ({ value: n, label: n === 0 ? s.off : fill(s.every, { n }) }))}
          onPick={(n) => void save({ ...prefs, report_every_min: n })}
        />
      </div>
      <p className={`${NOTE} mt-3`}>{s.briefNote}</p>
    </section>
  );

  const testButton = (
    <button
      type="button"
      onClick={() => onTest({ ...prefs, premium: premiumChosen })}
      className="border-control-border bg-control hover:bg-accent h-12 w-full rounded-lg border px-4 font-mono text-xs tracking-[0.14em] uppercase sm:w-auto"
    >
      {s.test}
    </button>
  );

  const genderBlock = (
    <section>
      <p className={KICKER}>{`// 03 · ${s.gender}`}</p>
      <div className="mt-3">
        <Segmented<VoiceGender>
          label={s.gender}
          value={prefs.voice_gender}
          options={(['m', 'f'] as const).map((g) => ({ value: g, label: s.genders[g] }))}
          onPick={(voice_gender) => void save({ ...prefs, voice_gender })}
        />
      </div>
      <p className={`${NOTE} mt-3`}>{s.genderNote}</p>
      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
        {testButton}
        <p className={`${NOTE} min-w-0 flex-1 basis-48`}>{s.testNote}</p>
      </div>
    </section>
  );

  const radio = (on: boolean) => (
    <span
      aria-hidden="true"
      className={`grid size-6 shrink-0 place-items-center rounded-full border-2 ${on ? 'border-foreground' : 'border-control-border'}`}
    >
      {on && <span className="bg-foreground size-3 rounded-full" />}
    </span>
  );

  const voiceBlock = (
    <section>
      <p className={KICKER}>{`// 04 · ${s.voice}`}</p>
      <fieldset aria-label={s.voice} className="mt-3 space-y-3">
        <button
          type="button"
          aria-pressed={!premiumChosen}
          onClick={() => void save({ ...prefs, premium: false })}
          className={`flex w-full items-center gap-4 rounded-xl p-4 text-left ${!premiumChosen ? 'border-foreground border-2' : 'border-control-border border'}`}
        >
          {radio(!premiumChosen)}
          <span>
            <span className="block text-base font-medium">{s.system}</span>
            <span className="text-muted-foreground block text-sm">{s.systemNote}</span>
          </span>
        </button>
        <button
          type="button"
          aria-pressed={premiumChosen}
          disabled={!premiumOffered}
          onClick={() => void save({ ...prefs, premium: true })}
          className={`flex w-full items-center gap-4 rounded-xl p-4 text-left disabled:opacity-60 ${premiumChosen ? 'border-foreground border-2' : 'border-control-border border'}`}
        >
          {radio(premiumChosen)}
          <span className="min-w-0 flex-1">
            <span className="block text-base font-medium">{s.premium}</span>
            <span className="text-muted-foreground block text-sm">{why ?? s.premiumNote}</span>
          </span>
          {status && status.minutes_limit > 0 && (
            <span className="font-mono text-xs tracking-[0.14em] uppercase">
              {fill(s.badge, { n: status.minutes_used })}
            </span>
          )}
        </button>
      </fieldset>
      {status && status.minutes_limit > 0 && (
        <div className="bg-muted mt-3 h-2 overflow-hidden rounded-full" aria-hidden="true">
          <div className="bg-foreground h-full" style={{ width: `${quotaShare(status) * 100}%` }} />
        </div>
      )}
      {status && (
        <div className="mt-2 space-y-1 font-mono text-[11px] tracking-[0.14em] uppercase">
          {status.minutes_limit > 0 && (
            <p>{fill(s.used, { used: status.minutes_used, limit: status.minutes_limit })}</p>
          )}
          <p className="text-muted-foreground">
            {fill(s.renews, { date: renewsLabel(status.renews_on, locale) })}
          </p>
          <p className="text-muted-foreground">
            {fill(s.ladder, { ladder: status.plan_minutes.join(' · ') })}
          </p>
        </div>
      )}
      {status && status.minutes_limit > 0 && (
        <p className="text-muted-foreground mt-2 text-xs leading-relaxed">{s.cacheNote}</p>
      )}
    </section>
  );

  const muteBlock = (
    <section className="flex items-start justify-between gap-4">
      <div>
        <p className={KICKER}>{`// 05 · ${s.mute}`}</p>
        <p className={`${NOTE} mt-1`}>{s.muteNote}</p>
      </div>
      <button
        type="button"
        aria-pressed={muted}
        aria-label={s.mute}
        onClick={onToggleMute}
        className={`relative h-9 w-16 shrink-0 rounded-full border-2 transition-colors ${muted ? 'border-foreground bg-foreground' : 'border-control-border bg-control'}`}
      >
        <span
          aria-hidden="true"
          className={`absolute top-1/2 size-6 -translate-y-1/2 rounded-full transition-[left] motion-reduce:transition-none ${muted ? 'bg-background left-[calc(100%-1.75rem)]' : 'bg-card border-control-border left-1 border'}`}
        />
      </button>
    </section>
  );

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={s.title}
      className={`bg-background text-foreground @container overflow-y-auto ${phone ? 'rounded-t-[18px] border-t border-border px-4 pt-5 pb-8' : 'h-full px-8 py-7'}`}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onClose();
      }}
    >
      <div className="flex items-baseline justify-between gap-4">
        <h2 className={`font-display font-semibold ${phone ? 'text-[22px]' : 'text-[26px]'}`}>
          {s.title}
        </h2>
        <button
          type="button"
          // biome-ignore lint/a11y/noAutofocus: the sheet takes the focus it opened for.
          autoFocus
          onClick={onClose}
          className={`${studioButtonVariants({ variant: 'quiet' })} text-sm`}
        >
          {s.close}
        </button>
      </div>
      {/* The container decides (ADR-058): in the tablet's map column (~460 px) one
          column, so a segmented control never clips «Aeronáutico» or «Apagado». */}
      <div className={`mt-6 grid gap-8 ${phone ? '' : '@[44rem]:grid-cols-2'}`}>
        {styleBlock}
        <div className="space-y-8">
          {briefBlock}
          {genderBlock}
          {voiceBlock}
          {muteBlock}
        </div>
      </div>
      {note && (
        <p role="status" className="text-muted-foreground mt-6 text-sm">
          {note}
        </p>
      )}
    </div>
  );
}
