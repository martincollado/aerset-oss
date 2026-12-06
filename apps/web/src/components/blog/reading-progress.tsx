// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import { motion } from 'motion/react';
import { studioButtonVariants } from '@/components/ui/button-studio';
import { scrollToTop, useReadingProgress } from '@/hooks/use-reading-progress';
import { cn } from '@/lib/utils';

const TICKS = 12;

// The ticks are decorative and their number never changes, but the key cannot
// be the index: they are listed once with an identity of their own and the lint
// is happy without anything being invented.
const MARKS = Array.from({ length: TICKS }, (_, i) => `marca-${i}`);

const ReadingProgress = ({ articleId, readMin }: { articleId: string; readMin: number }) => {
  const { progress, pct, remainingLabel } = useReadingProgress(articleId, readMin);
  const filled = Math.round(progress * TICKS);

  return (
    <div className="flex w-full flex-col items-end gap-3 text-right">
      <div className="flex w-full items-baseline justify-between border-b pb-2">
        <span className="text-meta-xs text-muted-foreground tracking-widest uppercase">Folio</span>
        <span className="font-display text-base leading-none tracking-tight tabular-nums">
          {pct}%
        </span>
      </div>

      <div className="flex w-full items-center gap-1">
        {MARKS.map((marca, i) => (
          <motion.span
            key={marca}
            aria-hidden
            className={cn(
              'h-3 flex-1 origin-center rounded-[1px]',
              i < filled ? 'bg-foreground' : 'bg-foreground/15',
            )}
            animate={{ scaleY: i === filled - 1 ? [1, 1.3, 1] : 1 }}
            transition={{ duration: 0.6, ease: 'easeOut' }}
          />
        ))}
      </div>

      <div className="text-meta-xs text-muted-foreground">{remainingLabel}</div>

      <button
        type="button"
        onClick={scrollToTop}
        className={cn(
          studioButtonVariants({ variant: 'row' }),
          'transition-opacity',
          progress < 0.15 && 'pointer-events-none opacity-0',
        )}
      >
        ↑ Arriba
      </button>
    </div>
  );
};

export default ReadingProgress;
