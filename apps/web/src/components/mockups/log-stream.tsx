// SPDX-License-Identifier: AGPL-3.0-or-later
import type { LogStreamMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

/**
 * The engine trace, as a marketing mock-up.
 *
 * Its copy arrives as a PROPERTY (issue #226), the same as the studio mock-up's
 * and for the same reason: this is fiction, not a capture, and an island that
 * imported the catalogue would drag every page's copy into the browser bundle.
 *
 * The LEVEL of a line is a key and never a word — it is what picks the colour,
 * so a translated «alert» would silently come out grey.
 */
const LEVEL_TONE = {
  alert: 'text-destructive',
  warn: 'text-foreground',
  ok: 'text-foreground/60',
  info: 'text-muted-foreground',
} as const;

const LogStream = ({ copy }: { copy: LogStreamMessages }) => (
  <div className="border-foreground/15 bg-card/80 overflow-hidden rounded-sm border shadow-2xl backdrop-blur-xl select-none">
    <div className="border-foreground/10 flex items-center justify-between border-b px-4 py-3">
      <div className="text-muted-foreground flex items-center gap-2 font-mono text-xs">
        <span className="bg-destructive size-2 animate-pulse rounded-full" />
        <span className="hidden sm:inline">aerset/motor · </span>
        {copy.header}
      </div>
      <span className="text-meta border-foreground/15 text-muted-foreground rounded border px-2 py-0.5">
        {copy.live}
      </span>
    </div>
    <div className="divide-foreground/5 divide-y font-mono text-xs">
      {copy.lines.map((l, i) => (
        <div
          key={i}
          className="grid grid-cols-[5rem_auto_minmax(0,1fr)] items-baseline gap-3 px-4 py-2 md:gap-4"
        >
          <span className="text-muted-foreground tabular-nums">{l.time}</span>
          <span className={LEVEL_TONE[l.level]}>▸</span>
          <span
            className={cn(
              // ADR-058: a line of the trace WRAPS; «…» would cut the very
              // fact the mock-up exists to show (the zone, the lead time).
              'min-w-0 break-words',
              l.level === 'alert' ? 'text-foreground' : 'text-muted-foreground',
            )}
          >
            {l.message}
          </span>
        </div>
      ))}
    </div>
  </div>
);

export default LogStream;
