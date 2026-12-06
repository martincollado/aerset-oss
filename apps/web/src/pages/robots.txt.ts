// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * `/robots.txt` — which did not exist. Measured on 2026-09-13 against
 * `https://lowlevel.studio`: **404**.
 *
 * A 404 here is not neutral. Most crawlers treat it as «no restrictions», so the
 * site was not being blocked — but it was also publishing nothing: no `Sitemap:`
 * line, so every address had to be found by following a link, and no statement at
 * all about the AI crawlers, at a moment when the default assumption in the
 * industry is that a site that says nothing would rather not be read. The file is
 * the cheapest place to say the opposite out loud.
 *
 * ## An endpoint and not `public/robots.txt`, and that is the whole design
 *
 * A static file under `public/` would be one file for three environments, served
 * by the Node adapter BEFORE the middleware runs — so it could not tell the
 * drafts deployment from production, and it could not carry a `Sitemap:` line
 * with the right hostname on it. Both of those are the same bug: content frozen
 * at build time cannot know where it is being served.
 *
 * ## The `noindex` rule of the drafts environment, kept
 *
 * `SocialMeta.astro` makes the whole site `noindex` wherever `verBorradores` is
 * true, and its argument is quoted in full there: that deployment reads the same
 * dataset and the same database as production, so indexing it would publish a
 * second copy of the entire product under another hostname with unpublished
 * articles inside. **A `<meta>` tag cannot say that to something that never
 * fetches an HTML page**, which is exactly what a crawler does when it reads
 * `robots.txt` first — so the same decision is repeated here, in the file that
 * gets read first.
 *
 * The condition is an AND of two facts and it fails CLOSED: the public file is
 * served only where `ENVIRONMENT === 'pro'` **and** drafts are off. Either one
 * failing gives `Disallow: /`.
 *
 *   - `verBorradores` alone was not enough: it is derived from `SANITY_TOKEN`,
 *     and an environment with no Sanity token configured at all would read as
 *     production.
 *   - `ENVIRONMENT === 'pro'` alone was not enough either: it is a ConfigMap key,
 *     and a copied overlay is exactly how it ends up saying `pro` somewhere that
 *     is not.
 *
 * **Local development therefore gets `Disallow: /` too**, and that is a
 * consequence rather than a decision: the shape of the public file is verified by
 * `lib/seo.test.ts` over the pure function, and driven in a browser against a
 * production build with `ENVIRONMENT=pro` in the environment. Weakening the
 * condition so a laptop could see the real file would be weakening it for a
 * cluster.
 */

import type { APIRoute } from 'astro';
import { publiclyDiscoverable } from '@/lib/agent-map';
import { AI_CRAWLERS, DISALLOWED_PATHS } from '@/lib/agents';
import { isStudioHost } from '@/lib/hosts';
import { robotsTxt } from '@/lib/seo';

export const prerender = false;

export const GET: APIRoute = ({ url }) => {
  // ONE authority for «is this the deployment meant to be found», shared with
  // the two `llms` files: see `lib/agent-map.ts::publiclyDiscoverable`.
  //
  // The studio host (`app.`) is never the one, in any environment and whether
  // or not `APP_HOST_SPLIT` is on: it serves the same site as the apex, so
  // indexing it would be the duplicate `apexRedirectFor` exists to prevent.
  const studioHost = isStudioHost(url.hostname);
  const indexable = publiclyDiscoverable() && !studioHost;

  const body = robotsTxt({
    // `url.origin` and never `Astro.site`: `site` is baked into the image at
    // build time from a `--build-arg` that carries ONE value for both clusters
    // (`https://lowlevel.studio`), so a staging pod would publish production's
    // sitemap address. The long version of the measurement is in the header of
    // `lib/seo.ts`.
    origin: url.origin,
    indexable,
    studioHost,
    // EVERY row, `directiveOnly` included — and those are the ones that matter
    // most here: `Google-Extended` and `Applebot-Extended` never crawl anything,
    // so `robots.txt` is the ONLY place they exist. Their absence would not be
    // neutral either: for both vendors, silence is the permissive answer, and a
    // decision that was never written down is a decision nobody can revisit.
    crawlers: AI_CRAWLERS,
    disallowed: DISALLOWED_PATHS,
  });

  return new Response(body, {
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      // Ten minutes at the edge. Long enough that a crawl of a thousand URLs
      // does not re-render this a thousand times, short enough that turning the
      // site off in a hurry is not a day-long wait.
      'Cache-Control': 'public, max-age=600',
      // The belt for the case this file is about: where nothing may be indexed,
      // say it in the header too. A header reaches a crawler that fetched the
      // file and then ignored its contents, which is not hypothetical — several
      // of the agents named inside it publish that they may do exactly that.
      ...(indexable ? {} : { 'X-Robots-Tag': 'noindex, nofollow' }),
    },
  });
};
