// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Sanity CDN image URLs, as PURE STRING functions.
 *
 * Its own module and not a corner of `lib/sanity.ts` for one mechanical reason:
 * the blog's magazine and its cover plate are React ISLANDS, and `lib/sanity.ts`
 * builds a `createClient` at module scope. Importing these two helpers from
 * there would drag `@sanity/client` — and the dataset, the token branch and the
 * whole server-side query surface — into a browser bundle. Nothing here imports
 * anything, which is what makes it safe on both sides of the boundary.
 */

/**
 * A Sanity asset URL asked for at the size it is going to be DRAWN at.
 *
 * ## Why this exists, with the bytes (wave 84c)
 *
 * `lib/sanity.ts` brings covers as `asset->url`, which is the ORIGINAL upload
 * and carries no transform. Measured on 2026-09-14 against the production
 * build: `/blog` weighed **3.186.352 B** and its LCP was **10.527 ms** on the
 * mobile lab profile, because twelve 1376x768 JPEGs came down whole — the
 * eleven thumbnails to be painted in a **140 px** column, and the cover plate
 * to be painted across one. One of those files is 209.836 B; the same asset at
 * `?w=280&auto=format` is **9.102 B**. That is 96% of a thumbnail thrown away
 * on the wire, eleven times over.
 *
 * `asset->url` is NOT replaced with the builder (`urlFor`) because the builder
 * needs the image OBJECT and the queries already project the plain string; the
 * CDN accepts the same parameters on the URL, and keeping the projection means
 * no query changes and no new shape crossing the server/island boundary.
 *
 * - `auto=format` and not `fm=webp`: the CDN negotiates by `Accept`, so a
 *   browser that does not take WebP still gets a JPEG instead of nothing. It is
 *   what `urlFor` already asks for.
 * - `fit=max` never enlarges, so an asset smaller than `width` comes back
 *   untouched rather than upscaled.
 * - `q=72` is the CDN's own default band for WebP; it is written down so that
 *   changing it is a decision and not a default drifting under us.
 *
 * Anything that is not a Sanity CDN address comes back UNCHANGED — that covers
 * the empty string when there is no CMS, and it is what keeps this safe to call
 * unconditionally at the point of use.
 */
export function sizedImage(url: string, width: number): string {
  if (!url.startsWith('https://cdn.sanity.io/')) return url;
  return `${url}${url.includes('?') ? '&' : '?'}w=${width}&q=72&auto=format&fit=max`;
}

/**
 * `srcset` for the same asset at several widths, for the one image on a page
 * that is big enough for the browser's choice to be worth a candidate list.
 */
export function sizedImageSet(url: string, widths: readonly number[]): string | undefined {
  if (!url.startsWith('https://cdn.sanity.io/')) return undefined;
  return widths.map((w) => `${sizedImage(url, w)} ${w}w`).join(', ');
}
