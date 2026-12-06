// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * `/sitemap-index.xml` — 404 before this wave, together with `/sitemap.xml`.
 *
 * It lists the three sitemaps and nothing else. Why an index at all for a site
 * of forty URLs, and why three files, is argued in `lib/seo.ts::sitemapIndexXml`:
 * the three sets DEGRADE differently — the pages come from constants and cannot
 * fail, the rule pages come from the API and the posts come from Sanity — and one
 * flat file would let a bad minute at Sanity publish a sitemap missing the rule
 * pages, which a crawler reads as «those addresses are gone».
 *
 * ## Why this is not a static file either
 *
 * The same reason as `robots.txt`, and here it bites twice: every `<loc>` carries
 * the hostname, and the hostname baked at build time is production's in both
 * clusters (see `lib/seo.ts`). A staging sitemap advertising production URLs is
 * not a cosmetic problem — it is the staging pod telling Google to go index
 * somewhere else's copy.
 *
 * ## No `<lastmod>` on the index
 *
 * It would have to be the newest `lastmod` inside each child, which means
 * fetching all three to answer this one — three API and Sanity reads for a field
 * whose only effect is to suggest a re-crawl. The children carry their own dates,
 * where they are facts (`reviewed_at`, `publishedAt`) rather than «now».
 */

import type { APIRoute } from 'astro';
import { SITEMAPS, sitemapIndexXml } from '@/lib/seo';

export const prerender = false;

export const GET: APIRoute = ({ url }) => {
  const body = sitemapIndexXml(SITEMAPS.map((path) => ({ loc: `${url.origin}${path}` })));

  return new Response(body, {
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, max-age=600',
    },
  });
};
