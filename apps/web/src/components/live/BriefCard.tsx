// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341, wave D): the component `Rodando / Parte` of
 * `design/rodando/SPEC.md` § Voz — the periodic report, shown while it is SAID and
 * gathered after 20 s. Light left, wind against the limit, visible traffic: the
 * rows come from the SAME facts the voice says (`voice-ui.ts::briefRows` over
 * `live-announcer.ts::reportFacts`). Neutral, no coloured edge: it is routine
 * information, not an alert; and it always carries the traffic caveat.
 */

import { AudioLines } from 'lucide-react';
import type { LiveVoiceMessages } from '@/lib/i18n/messages';
import type { BriefRows } from '@/lib/voice-ui';

/** How long the card stays after the parte starts. */
export const BRIEF_CARD_MS = 20_000;

interface Props {
  rows: BriefRows;
  /** «18:00»: when the parte was given. */
  clock: string;
  copy: LiveVoiceMessages;
  phone?: boolean;
}

export default function BriefCard({ rows, clock, copy, phone = false }: Props) {
  const b = copy.brief;
  const value = phone ? 'text-sm' : 'text-[15px]';
  return (
    <section
      aria-live="polite"
      className={`bg-card border-control-border rounded-xl border p-5 ${phone ? '' : 'shadow-[0_8px_24px_rgb(0_0_0/0.10)]'}`}
    >
      <div className="flex items-center justify-between gap-3">
        <p className="flex items-center gap-2 font-mono text-[13px] font-semibold tracking-[0.14em] uppercase">
          <AudioLines aria-hidden="true" className="size-4" />
          {b.title} · {clock}
        </p>
        <p className="text-muted-foreground font-mono text-[11px] tracking-[0.14em] uppercase">
          {b.playing}
        </p>
      </div>
      <dl className="mt-3 grid grid-cols-[88px_minmax(0,1fr)] gap-x-3 gap-y-2">
        {(
          [
            [b.light, rows.light],
            [b.wind, rows.wind],
            [b.traffic, rows.traffic],
          ] as const
        ).map(([label, text]) => (
          <div key={label} className="contents">
            <dt className="text-muted-foreground pt-0.5 font-mono text-[11px] tracking-[0.14em] uppercase">
              {label}
            </dt>
            <dd className={`${value} leading-snug`}>{text}</dd>
          </div>
        ))}
      </dl>
      <p className="text-muted-foreground mt-3 font-mono text-[11px] tracking-[0.12em] uppercase">
        {b.caveat}
      </p>
    </section>
  );
}
