// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * `/llms.txt` — the map an agent reads instead of crawling four marketing pages.
 *
 * Measured on 2026-09-13 against `https://lowlevel.studio`: **404**, like
 * `/llms-full.txt`, `/robots.txt` and both sitemaps.
 *
 * ## What this is and what it is NOT
 *
 * It follows llmstxt.org: an `# H1` with the product's name, a `>` blockquote
 * summary, and `## sections` of markdown links. It is a MAP and not a copy of the
 * site — that is `/llms-full.txt`, which inlines each rule's text for an agent
 * that will make exactly one request.
 *
 * What it is deliberately not is an SEO surface. There is no keyword list, no
 * repeated phrasing and no synthetic page behind any of these links: every entry
 * points at something a person can read, and the whole file is generated from the
 * same sources the pages are — the rule list from `/v1/public/rules`, the posts
 * from Sanity, the API surface from `lib/agents.ts`. Nothing here is transcribed,
 * so nothing here can drift.
 *
 * ## Composed at REQUEST time, and the origin is the request's
 *
 * Every address in it carries the hostname, so a file frozen at build time would
 * publish production's addresses from the staging pod — the same measurement that
 * shaped `lib/seo.ts` and kept `@astrojs/sitemap` out. A static `public/llms.txt`
 * could not have named a single rule either: those come out of the database.
 *
 * ## The Spanish/English split is the i18n frontier said to a machine
 *
 * A short English preamble explains why the rest is in Spanish — the catalogue is
 * Spanish regulation and a translated rule would state nobody's obligation
 * anywhere (#226, decision 3) — and then the file is Spanish. The alternative,
 * `/en/llms.txt` with a translated catalogue, is exactly what the frontier exists
 * to forbid.
 *
 * ## The DRAFTS environment serves nothing
 *
 * Same condition as `robots.txt` and for the same reason: that deployment reads
 * production's database and dataset, so a map of it is a map of a second copy of
 * the whole product. It answers 404 there rather than an empty file — an empty
 * `llms.txt` is a claim that there is nothing to read.
 */

import type { APIRoute } from 'astro';
import { llmsInput, publiclyDiscoverable } from '@/lib/agent-map';
import { llmsTxt } from '@/lib/seo';

export const prerender = false;

export const GET: APIRoute = async ({ url }) => {
  if (!publiclyDiscoverable()) {
    return new Response('Not found', {
      status: 404,
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }

  const body = llmsTxt(await llmsInput(url.origin));

  return new Response(body, {
    headers: {
      // `text/plain` and not `text/markdown`: the spec calls it a markdown file
      // and every consumer reads it as text, while `text/markdown` makes a
      // browser download it instead of showing it — and a human reading this in a
      // tab is half of why it is worth writing.
      'Content-Type': 'text/plain; charset=utf-8',
      'Cache-Control': 'public, max-age=600',
    },
  });
};
