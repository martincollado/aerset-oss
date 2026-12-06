// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The shared half of the agent surfaces: WHETHER this deployment publishes them,
 * and WHAT goes into the two `llms` files.
 *
 * It exists because four endpoints asked the same two questions and the first
 * version answered them inside one of the pages, which the other then imported —
 * a page importing a page. That works in Astro and it is the wrong shape: a page
 * is a route, so the import made a route's module the home of a rule that three
 * other routes depend on, and moving or renaming the route would move the rule.
 *
 * This module DOES import (`lib/config`, `lib/sanity`, `lib/normativa`), so unlike
 * `lib/seo.ts` and `lib/jsonld.ts` it is not executable by `node --test`. That is
 * the line: the composition lives there and is tested; the READING of the sources
 * lives here and is driven in a browser.
 */

import { MCP_SERVER_URL, PUBLIC_API } from '@/lib/agents';
import { ENVIRONMENT } from '@/lib/config';
import { getPublicRules } from '@/lib/normativa';
import { getSitemapPosts, verBorradores } from '@/lib/sanity';
import type { LlmsInput, RuleLine } from '@/lib/seo';

/**
 * IS THIS DEPLOYMENT THE ONE MEANT TO BE FOUND? One answer, four readers.
 *
 * `robots.txt`, `/llms.txt` and `/llms-full.txt` all ask it, and the condition is
 * an AND of two facts that FAILS CLOSED — public only where `ENVIRONMENT` is `pro`
 * **and** drafts are off:
 *
 *  - `verBorradores` alone is not enough: it derives from `SANITY_TOKEN`, so an
 *    environment with no Sanity configuration at all would read as production.
 *  - `ENVIRONMENT === 'pro'` alone is not enough either: it is a ConfigMap key, and
 *    a copied overlay is exactly how it ends up saying `pro` somewhere that is not.
 *
 * `=== 'pro'` and never `!== 'local'`, which is the direction `dev_auth_bypass_active`
 * already argues: the second fails OPEN the day a `sbx` or a preview environment
 * exists.
 *
 * **A laptop therefore publishes none of this**, and that is a consequence rather
 * than a decision: the shape of every file is covered by `lib/seo.test.ts` over the
 * pure builders, and driven in a browser against a production build with
 * `ENVIRONMENT=pro` in the environment. Weakening the condition so a laptop could
 * see the real file would be weakening it for a cluster.
 */
export function publiclyDiscoverable(): boolean {
  return ENVIRONMENT === 'pro' && !verBorradores;
}

/**
 * Everything the two `llms` files print, read ONCE from the sources of truth.
 *
 * Both files share it so the difference between them is how much of each entry is
 * printed and nothing else. Two loaders would be two answers to «what is in the
 * catalogue right now», and a map and a full text that disagreed about WHICH rules
 * exist would be worse than either.
 *
 * The two reads go in parallel because they are independent and one of them
 * crosses the network to Sanity; and each degrades on its own — `null` from either
 * becomes an empty list, and `llmsTxt` has a sentence for an empty catalogue that
 * says «hoy no lo tenemos» rather than «no hay reglas», which is the COMPLETENESS
 * claim #223 forbids.
 */
export async function llmsInput(origin: string): Promise<LlmsInput> {
  const [catalogue, posts] = await Promise.all([getPublicRules(), getSitemapPosts()]);

  const rules: RuleLine[] = (catalogue?.rules ?? []).map((rule) => ({
    code: rule.code,
    title: rule.title,
    authority: rule.authority,
    source_url: rule.source_url,
    reviewed_at: rule.reviewed_at,
    lead_time_days: rule.lead_time_days,
    lead_time_verified: rule.lead_time_verified,
    lead_time_note: rule.lead_time_note,
    description_md: rule.description_md,
    conditions_text: rule.conditions_text,
  }));

  return {
    origin,
    rules,
    // A post's TITLE is not in `getSitemapPosts` and is not asked for: the link
    // text is its slug read back as words. Asking for the title would be a second
    // query whose only use is a nicer label, and the slug is derived from the
    // title anyway — so it is the title with its punctuation removed, not
    // something else.
    posts: (posts ?? [])
      .filter((post) => Boolean(post.slug))
      .map((post) => ({ slug: post.slug, title: slugAsWords(post.slug) })),
    api: PUBLIC_API,
    mcpServerUrl: MCP_SERVER_URL,
  };
}

/** `manual-de-vuelo-seccion-legal` → `Manual de vuelo seccion legal`. */
function slugAsWords(slug: string): string {
  const words = slug.replace(/-/g, ' ').trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
