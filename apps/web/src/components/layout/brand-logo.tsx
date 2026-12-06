// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ComponentProps } from 'react';

import { AersetMark } from '@/components/icons/aerset-mark';
import { cn } from '@/lib/utils';

type BrandLogoProps = {
  /** "auto" follows the theme, "dark" forces white. Default inherits text color. */
  surface?: 'auto' | 'dark';
  className?: string;
  /** Where home IS, in the locale of the page. `i18n::pathIn` resolves it. */
  href: string;
  /** The accessible name. Copy, and the only part of the mark that is. */
  label: string;
} & Omit<ComponentProps<'a'>, 'href' | 'aria-label' | 'className'>;

/**
 * The Aerset lockup (#317): the mark — a camera frame with a crosshair — and the
 * word in JetBrains Mono, widely spaced, the same voice as every meta label of
 * the product. Both in `currentColor`, so it follows the theme.
 */
export const BrandLogo = ({ surface, className, href, label, ...rest }: BrandLogoProps) => (
  <a
    {...rest}
    href={href}
    aria-label={label}
    className={cn(
      'inline-flex items-center gap-2.5 font-mono text-xl leading-none font-medium tracking-[0.22em] md:text-2xl',
      surface === 'dark' && 'text-white',
      surface === 'auto' && 'dark:text-white',
      className,
    )}
  >
    <AersetMark className="size-[1.15em] shrink-0" strokeWidth={4.5} />
    <span>AERSET</span>
  </a>
);
