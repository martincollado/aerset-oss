// SPDX-License-Identifier: AGPL-3.0-or-later
import type { PlanNoticeCopy } from '@/lib/capacidades';
import { cn } from '@/lib/utils';

/**
 * `PlanNotice.astro`, for an island (issue #306).
 *
 * An island cannot mount an `.astro` component, and the one place that needs the
 * notice inside React is the analysis screen's 3D switch. So this paints the
 * SAME markup from the SAME composed copy: the page asks
 * `capacidades.ts::planNotice` on the server and hands the result down, and this
 * file composes nothing — no plan name, no verb, no connector. A second author
 * of «no incluido en tu plan X» is the failure `capacidades.ts` exists to
 * remove.
 *
 * The register is the grey of the original: hairline on the left, mono label,
 * the link as the only ink. Nothing here is broken and nothing stops a flight.
 */
export default function PlanNoticeCard({
  notice,
  className,
}: {
  notice: PlanNoticeCopy;
  className?: string;
}) {
  return (
    <div className={cn('border-border border-l-2 py-1 pl-3', className)} data-plan-notice>
      <p className="text-meta text-muted-foreground">{notice.label}</p>
      <p className="text-muted-foreground mt-1.5 text-sm">
        {notice.sentence}{' '}
        <a
          href={notice.link === 'plans' ? '/precios' : '/studio/soporte'}
          className="text-foreground underline underline-offset-4"
        >
          {notice.linkLabel}
        </a>
      </p>
    </div>
  );
}
