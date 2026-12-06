// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): the ACTIVE alert, in its six types.
 *
 * Each type is told by its ICON and its label as well as its colour (DESIGN: never
 * by colour alone): `radio-tower` (a crew call, #372), `plane`, `wind`, `file-text`,
 * `sunset`, `satellite`, `wifi-off`.
 * `--warn` applies and does not prevent; ink is the state of our own data;
 * `--destructive` only when the datum ALREADY exceeds the aircraft's limit
 * (`live-alerts.ts::toneOf`). There is no green one: an alert never says «all clear».
 */

import { FileText, Plane, RadioTower, Satellite, Sunset, WifiOff, Wind } from 'lucide-react';
import type { LiveMessages } from '@/lib/i18n/messages';
import type { LiveAlert } from '@/lib/live';
import { splitSentence, toneOf } from '@/lib/live-alerts';

const ICONS = {
  // A person of the crew calling from the tower (#372).
  crew: RadioTower,
  traffic: Plane,
  wind: Wind,
  notam: FileText,
  light: Sunset,
  kp: Satellite,
  data: WifiOff,
} as const;

const TONE = {
  warn: { frame: 'border-warn', text: 'text-warn', bar: 'bg-warn' },
  ink: { frame: 'border-foreground', text: 'text-foreground', bar: 'bg-foreground' },
  destructive: { frame: 'border-destructive', text: 'text-destructive', bar: 'bg-destructive' },
} as const;

interface Props {
  alert: LiveAlert;
  copy: LiveMessages;
  /** Composed title/body for the client's own alert (the connection one), which carries a time. */
  override?: { title: string; body: string } | null;
  /** «ADSB.LOL + OGN · 17:51 · HACE 4 S». */
  sourceLine: string;
  size: 'tablet' | 'phone';
}

export default function AlertCard({ alert, copy, override, sourceLine, size }: Props) {
  const tone = TONE[toneOf(alert)];
  const type = alert.type as keyof typeof ICONS;
  const Icon = ICONS[type] ?? WifiOff;
  const { title, body } = override ?? splitSentence(alert.message);
  const phone = size === 'phone';
  return (
    <div
      role="alert"
      className={`bg-card relative flex overflow-hidden rounded-xl border-2 ${tone.frame}`}
    >
      <span aria-hidden="true" className={`w-2 shrink-0 ${tone.bar}`} />
      <div className={phone ? 'min-w-0 px-4 py-3.5' : 'min-w-0 px-5 py-3'}>
        <p
          className={`flex items-center gap-3 font-mono font-medium tracking-[0.18em] uppercase ${tone.text} ${phone ? 'text-[13px]' : 'text-sm'}`}
        >
          <Icon aria-hidden="true" className={phone ? 'size-5' : 'size-6'} strokeWidth={2} />
          {copy.alertWord} · {copy.alertTypes[type] ?? alert.type}
        </p>
        <p
          className={`font-display text-foreground mt-1.5 leading-tight font-semibold ${phone ? 'text-[21px]' : 'text-[22px]'}`}
        >
          {title}
        </p>
        {body && <p className={`text-muted-foreground mt-2 text-[15px]`}>{body}</p>}
        <p className="text-muted-foreground mt-2 font-mono text-[11px] tracking-[0.14em] uppercase">
          {sourceLine}
        </p>
      </div>
    </div>
  );
}
