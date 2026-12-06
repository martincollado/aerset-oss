// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

import { X } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { useBannerVisibility } from '@/hooks/use-banner-visibility';
import type { BannerMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

/**
 * The closed-beta notice.
 *
 * The copy arrives as a PROPERTY from `Marketing.astro` (issue #226): this island
 * does not import the catalogue on purpose, because an `import` of the catalogue
 * from an island drags `es.ts` and `en.ts` into the BROWSER bundle —page copy
 * included—, and an object's properties are not tree-shaken. With the slice,
 * exactly one language travels in the document.
 */
const Banner = ({
  // The waiting list (#155), not a mailto: the mailbox was the path from before
  // the form existed, and a loose email does not enter any queue.
  url = '/lista-de-espera',
  initialVisible = true,
  copy,
}: {
  url?: string;
  initialVisible?: boolean;
  copy: BannerMessages;
}) => {
  const { isBannerVisible, dismissBanner } = useBannerVisibility(initialVisible);

  return (
    <div
      data-vt="banner"
      className={cn(
        'bg-foreground relative overflow-hidden transition-all duration-300',
        isBannerVisible ? 'h-14 opacity-100' : 'max-h-0 opacity-0',
        !isBannerVisible && 'pointer-events-none',
      )}
      style={{
        display: 'grid',
        gridTemplateRows: isBannerVisible ? '1fr' : '0fr',
      }}
    >
      <div className="overflow-hidden">
        {/* FIXED height of 3.5rem, not `py-3`. The map page computes its height
            with `100svh - 3.5rem`, and with vertical padding that constant was
            an assumption: on raising the text size for large screens the banner
            grew 9 px and /spots started scrolling. A measurement another layout
            depends on has to be imposed, not assumed. */}
        <div className="container flex h-14 items-center justify-between gap-4 pr-12">
          <div className="flex flex-1 items-center justify-center gap-3 sm:gap-4">
            {/* The spaces go INSIDE the interpolation, and not as `{' '}`
                between expressions: React separates two adjacent text nodes with
                a `<!-- -->` in the served HTML, so the readable version put two
                comments into a sentence that used to be a single node. It is
                invisible on screen and changes the served bytes, which is just
                what this migration has to be able to say it does not touch. */}
            <span className="text-background text-center text-sm">
              {`${copy.noticeBefore} `}
              <span className="font-semibold">{copy.noticeStrong}</span>
              {` ${copy.noticeAfter}`}
            </span>
            <Button size="sm" variant="secondary" asChild>
              <a href={url}>{copy.cta}</a>
            </Button>
          </div>
          <button
            type="button"
            onClick={dismissBanner}
            className={cn(
              'absolute top-1/2 right-4 -translate-y-1/2 rounded-sm p-1.5',
              'text-background/70 hover:text-background',
              'transition-all duration-200 hover:scale-110 hover:bg-white/10',
              'focus:ring-2 focus:ring-white/30 focus:outline-none',
            )}
            aria-label={copy.dismiss}
          >
            <X className="size-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
};

export default Banner;
