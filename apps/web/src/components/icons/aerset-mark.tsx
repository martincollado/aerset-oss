// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The Aerset mark (#317, variant «C2 · Visor con cruz»): the four corners of a
 * camera frame and a crosshair in the middle — the shot, from the air.
 *
 * Stroked in `currentColor` with no ground of its own, so the container paints
 * it (the ink square of the studio's rail, or nothing beside the wordmark) and
 * it follows the theme. The strokes are drawn heavy enough for 32 px, the size
 * the rails use; `public/brand/*.svg` carries the same geometry as files.
 *
 * The back office keeps its own copy (`apps/backoffice-web/.../aerset-mark.tsx`):
 * the two webs are separate pnpm workspaces and `packages/` cannot resolve
 * `react`. The geometry is the one thing to keep equal between them.
 */
export const AERSET_MARK_CORNERS = 'M13 23V13H23M41 13H51V23M51 41V51H41M23 51H13V41';
export const AERSET_MARK_CROSS = 'M32 22V42M22 32H42';

type Props = { className?: string; strokeWidth?: number };

export const AersetMark = ({ className, strokeWidth = 5 }: Props) => (
  <svg
    viewBox="0 0 64 64"
    aria-hidden="true"
    className={className}
    fill="none"
    stroke="currentColor"
  >
    <path d={AERSET_MARK_CORNERS} strokeWidth={strokeWidth} />
    <path d={AERSET_MARK_CROSS} strokeWidth={strokeWidth} />
  </svg>
);
