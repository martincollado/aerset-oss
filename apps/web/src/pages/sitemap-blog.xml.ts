// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The blog posts, from Sanity, with `_updatedAt` as `<lastmod>`.
 *
 * Measured against production on 2026-09-13: `/blog` lists **thirteen** posts and
 * not one of their addresses was discoverable except by following a link, because
 * there was no sitemap at all. This is the set that most needs one — the listing
 * paginates, so a crawler reaching page 1 has no way to know pages 2 and 3 exist
 * beyond the `?pagina=` links.
 *
 * ## The listing pages are NOT in here, and that is a decision
 *
 * `/blog?pagina=2` is the same content sliced differently; what should be indexed
 * is the posts. `/blog` itself is in `sitemap-paginas.xml` through `NAV`, once.
 *
 * ## No `xhtml:link`
 *
 * The blog is not translated and the reason is not «not yet»: localisation is the
 * CMS's, which means fields per language or sibling documents, i.e. a schema
 * change in Sanity and somebody to write. It is the one row of the i18n
 * exclusions table with a review date rather than a permanent reason.
 *
 * ## Sanity down is an EMPTY sitemap, never a 500
 *
 * `getSitemapPosts` answers `null` when the CMS is unconfigured or unreachable,
 * and this returns a valid empty `<urlset>`. The three sets degrade separately on
 * purpose — see `lib/seo.ts::sitemapIndexXml`.
 */

import type { APIRoute } from 'astro';
import { getSitemapPosts } from '@/lib/sanity';
import { type SitemapEntry, urlsetXml } from '@/lib/seo';

export const prerender = false;

export const GET: APIRoute = async ({ url }) => {
  const origin = url.origin;
  const posts = await getSitemapPosts();

  const entries: SitemapEntry[] = (posts ?? [])
    // A post with no slug has no address. `FILTRO_ARCHIVO` already demands
    // `defined(slug.current)`, so this cannot happen today — it is kept because
    // the alternative when it does is a `<loc>` ending in `undefined`, which is a
    // URL a crawler will fetch and a 404 we published ourselves.
    .filter((post) => Boolean(post.slug))
    .map((post) => ({
      loc: `${origin}/blog/${post.slug}`,
      // The DAY and not the instant: `_updatedAt` is an ISO timestamp, and a
      // sitemap that changes its `lastmod` by seconds on every save invites a
      // re-crawl for an edit nobody would notice.
      lastmod: post.updatedAt?.slice(0, 10) || undefined,
    }));

  return new Response(urlsetXml(entries), {
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
