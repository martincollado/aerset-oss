// SPDX-License-Identifier: AGPL-3.0-or-later
import { MEDIA_LIBRARY_ENABLED } from '@/lib/config';

/**
 * Where the media library EXISTS (ADR-060, epic #383).
 *
 * The flag is `config.ts::MEDIA_LIBRARY_ENABLED`, the SAME ConfigMap key the API
 * reads; what lives here is the two prefixes it hides and the one question the
 * middleware and the rail ask. With it off, `/studio/biblioteca` and its doors are
 * a 404 — the shape of `job-board.ts` — and the rail does not name the section: a
 * row that 404s is the «CTA a una puerta cerrada» of `DESIGN.md`.
 */
export const MEDIA_LIBRARY_PATHS = ['/studio/biblioteca', '/studio/api/medios'] as const;

export const mediaLibraryIsOn = (): boolean => MEDIA_LIBRARY_ENABLED;

export function mediaLibraryIsHidden(path: string): boolean {
  return (
    !MEDIA_LIBRARY_ENABLED &&
    MEDIA_LIBRARY_PATHS.some((prefix) => path === prefix || path.startsWith(`${prefix}/`))
  );
}
