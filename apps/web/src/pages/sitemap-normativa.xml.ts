// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The rule pages, one `<url>` each, with `reviewed_at` as `<lastmod>`.
 *
 * **`reviewed_at` and never «now»**, which is the whole reason this set has a
 * sitemap of its own: that column is the day a human last checked the row against
 * its source (migration 0064), so it is a real modification date for the claim the
 * page makes. `sitemap-paginas.xml` deliberately carries no `lastmod` because for
 * those pages the only date available is «now», and a `lastmod` that is always
 * today is the field that teaches a crawler to stop believing the field.
 *
 * ## SPANISH ONLY, so no `xhtml:link` here at all
 *
 * The i18n frontier of #226: the permit catalogue is not translated, so these
 * pages exist under no `/en/` prefix. An alternate set would be a claim that a
 * translation exists — pointing at a 404, since `astro.config.ts` declares no
 * `i18n.fallback`.
 *
 * ## The API being down is an EMPTY sitemap and never a 500
 *
 * `getPublicRules` answers `null` for «hoy no se puede saber», and this returns a
 * valid empty `<urlset>` with a 200. The three sets are separate files precisely
 * so this degrades on its own: inside one flat sitemap, a bad minute here would
 * publish a document missing the blog too, which a crawler reads as «those
 * addresses are gone».
 */

import type { APIRoute } from 'astro';
import { getPublicRules, ruleSlug } from '@/lib/normativa';
import { type SitemapEntry, urlsetXml } from '@/lib/seo';

export const prerender = false;

export const GET: APIRoute = async ({ url }) => {
  const origin = url.origin;
  const catalogue = await getPublicRules();

  const entries: SitemapEntry[] = catalogue
    ? [
        // The index first: it is what every rule page links back to, and the
        // freshest review in the catalogue is the honest date for it.
        {
          loc: `${origin}/normativa`,
          lastmod: catalogue.reviewed_through ?? undefined,
        },
        ...catalogue.rules.map((rule) => ({
          loc: `${origin}/normativa/${ruleSlug(rule.code)}`,
          lastmod: rule.reviewed_at ?? undefined,
        })),
      ]
    : [];

  return new Response(urlsetXml(entries), {
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      // Five minutes, the TTL the endpoint behind it already caches with
      // (`routes/public_rules.py::TTL_SECONDS`). A longer one here would make
      // this file claim a freshness the data it lists does not have.
      'Cache-Control': 'public, max-age=300',
    },
  });
};
