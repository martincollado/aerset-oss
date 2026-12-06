// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The MARKETING pages, with their `hreflang` alternates.
 *
 * ## The list is DERIVED and not typed out, and that is the point of this file
 *
 * `lib/constants.ts` says of itself that the addresses «live in
 * `lib/constants.ts`, once» — so the sitemap reads `NAV` and two of the three
 * footer columns instead of holding a fourth copy of the same paths. A page added
 * to the navigation is in the sitemap the same day, with nobody remembering to
 * come here; a page renamed cannot end up advertised at its old address, because
 * there is only one address.
 *
 * What that derivation cannot see is the pages the site reaches by a CTA rather
 * than by a menu, and those are the four of `seo.ts::PUBLIC_PAGE_EXTRAS`, each
 * with its reason. And what it must NOT include is
 * `FOOTER_NAV.account` — `/login` and `/signup` — which is dropped as a whole
 * column: a sign-in form is not a document, and asking a crawler to rank one
 * spends budget on a page nobody searches for.
 *
 * `seo.ts::SITEMAP_EXCLUDED` names every other public route that stays out, with
 * its reason, and `test_agent_surfaces.py` walks `src/pages/` and fails on a
 * public page that is neither derived nor excluded. That cross is what stops this
 * file becoming the stale hand-written sitemap every site eventually has.
 *
 * ## No `<lastmod>`, deliberately
 *
 * These pages change when somebody edits a component, and this process has no way
 * to know when that was: the only date available is «now», which would tell every
 * crawler that all twelve pages changed on every fetch. A `lastmod` that is
 * always today is worse than none — it is the field that teaches a crawler to
 * stop believing the field.
 *
 * ## `hreflang`, from `TRANSLATED_PATHS`
 *
 * The one source that knows which pages exist in English, and the same constant
 * the navigation and the layouts read. Astro declares no `i18n.fallback`
 * (`astro.config.ts` argues why at length), so an untranslated path under `/en/`
 * is a 404 — and an alternate pointing at a 404 is the one thing worse than no
 * alternate at all. Deriving it from that constant is what makes the two
 * impossible to disagree.
 */

import type { APIRoute } from 'astro';
import { FOOTER_NAV, NAV } from '@/lib/constants';
import { TRANSLATED_PATHS } from '@/lib/i18n';
import {
  alternatesFor,
  PUBLIC_PAGE_EXTRAS,
  publicPaths,
  type SitemapEntry,
  urlsetXml,
} from '@/lib/seo';

export const prerender = false;

export const GET: APIRoute = ({ url }) => {
  const origin = url.origin;
  const paths = publicPaths({
    nav: NAV,
    footerProduct: FOOTER_NAV.product,
    footerLegal: FOOTER_NAV.legal,
    extras: PUBLIC_PAGE_EXTRAS,
  });

  const entries: SitemapEntry[] = [];
  for (const path of paths) {
    const alternates = alternatesFor(path, origin, TRANSLATED_PATHS.en);
    entries.push({ loc: `${origin}${path}`, alternates });
    // The English address is its own entry and not only an alternate. A crawler
    // needs a `<url>` for it to be discovered at all; the alternate set says the
    // two are the same document and is RECIPROCAL — the same three links on both
    // — because a one-sided set is ignored in silence, which is the worst of the
    // three possible outcomes.
    if (alternates) {
      entries.push({ loc: `${origin}${path === '/' ? '/en' : `/en${path}`}`, alternates });
    }
  }

  return new Response(urlsetXml(entries), {
    headers: {
      'Content-Type': 'application/xml; charset=utf-8',
      'Cache-Control': 'public, max-age=3600',
    },
  });
};
