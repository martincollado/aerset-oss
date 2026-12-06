// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE WEB FOR AGENTS: who reads this site without being a person, by name.
 *
 * Wave 83. The owner's observation is the premise: more of the traffic that
 * matters arrives through an assistant than through a search box, and an
 * assistant is not a browser — it does not run our JavaScript, it does not
 * scroll, and it cites whatever it can quote with a source beside it. Measured
 * against `https://lowlevel.studio` on 2026-09-13, before a line of this
 * existed: `/robots.txt` 404, `/sitemap-index.xml` 404, `/llms.txt` 404, zero
 * `application/ld+json` on `/`, `/producto`, `/precios` and `/blog`, and no
 * public address at all for the one genuinely citable thing the product has —
 * the sourced permit catalogue. So what an agent found here was a marketing
 * site with no machine-readable layer whatsoever.
 *
 * ## This table is the SINGLE authority, and it has three readers
 *
 *   1. `pages/robots.txt.ts` names every token in an explicit `User-agent`
 *      block. Not for tidiness: a bare `User-agent: *` is a rule about
 *      everybody and says nothing about a vendor that reads only its own
 *      block, and several of these vendors publish exactly that behaviour.
 *   2. `middleware.ts` recognises a crawler on the way in and writes ONE json
 *      line per hit (`crawler_hit`), which is the only way the effect of any of
 *      this can be seen — the web has no request log otherwise (ADR: only the
 *      Python pods log).
 *   3. `docs/decisiones/geo-dossier.md` prints it as a table with the vendor
 *      documentation URL beside every row, because that is the only thing that
 *      makes a token checkable a year from now.
 *
 * The three read the same array, so a token cannot be allowed in `robots.txt`
 * and be invisible in the log, which is the shape this would rot into.
 *
 * ## EVERY TOKEN IS ALLOWED, and that is a decision with a reason
 *
 * The default reflex of the last two years has been to block the AI crawlers,
 * and for a publisher whose product IS the text that is the right reflex. It is
 * the wrong one here, and the argument is not ideological: this product's moat
 * is not the prose on `/normativa`, it is the maintained catalogue underneath it
 * plus the engine that evaluates a shoot against it. A sourced sentence quoted
 * by an assistant with our name and a link on it is the distribution we cannot
 * buy; the same sentence withheld is a competitor's sentence being quoted
 * instead. So the crawlers are allowed BY NAME — and `Disallow` is spent only on
 * the places where a crawl is waste or a leak (the studio, the API, the language
 * endpoint), which is what makes the allowance readable as a decision.
 *
 * **What is NOT here, and must not arrive**: a token nobody can source. Every
 * row carries the vendor's own published documentation URL, fetched on
 * 2026-09-13, and the one candidate that could not be sourced was left out with
 * its reason written down (`anthropic-ai`, see `UNSOURCED_TOKENS`). A robots.txt
 * that names tokens copied from a blog aggregator is a file that claims to
 * govern traffic that does not exist.
 */

/** What a vendor says its crawler is FOR. The words are the vendor's, shortened. */
export type CrawlerPurpose =
  /** Indexes so the vendor's search or assistant can surface and LINK the page. */
  | 'search'
  /** Crawls to build datasets for training foundation models. */
  | 'training'
  /** Fetches a page because a PERSON just asked something that needs it. */
  | 'user'
  /** Checks pages submitted as advertising. */
  | 'ads';

export interface Crawler {
  /**
   * The `User-agent` token, spelled as the vendor spells it.
   *
   * Matching in robots.txt is case-insensitive (RFC 9309 §2.2.1), so the case
   * is documentation rather than behaviour — which is why `bingbot` is lower
   * case here: that is how Microsoft writes it, in the file and in its own
   * user-agent string.
   */
  readonly token: string;
  readonly vendor: string;
  readonly purpose: CrawlerPurpose;
  /** The vendor's own page that publishes this token. Checked 2026-09-13. */
  readonly docs: string;
  /**
   * This token is a robots.txt DIRECTIVE and never a real user agent.
   *
   * Apple says it outright about `Applebot-Extended` — it «doesn't crawl» and is
   * «only used to determine how to use the data crawled by the Applebot user
   * agent» — and Google says the same about `Google-Extended`. It matters here
   * for exactly one reason: these must stay out of the log matcher. A pattern
   * that waits for a hit from something that cannot produce one is a pattern
   * that looks live and is dead, which is the failure mode this repository keeps
   * paying for.
   */
  readonly directiveOnly?: true;
  /**
   * A vendor's published note that this agent may IGNORE robots.txt, because a
   * person asked for the page.
   *
   * Kept because it is the honest reading of the allowance: for these rows the
   * `Allow` we write is an agreement, not a control. Nothing in the code
   * branches on it — it is printed in the dossier so nobody reads the file as a
   * guarantee.
   */
  readonly mayIgnoreRobots?: true;
}

/**
 * Every non-human reader this site names, sorted by vendor.
 *
 * Nineteen rows. The list is deliberately not «every bot on the internet»: the
 * scrapers that identify as a browser cannot be named, and naming an
 * unidentifiable agent is how a table stops describing anything. What is here is
 * what publishes a token and documents it.
 */
export const AI_CRAWLERS: readonly Crawler[] = [
  // ── OpenAI ────────────────────────────────────────────────────────────────
  // Four tokens, and `OAI-AdsBot` is the one the brief did not list: OpenAI
  // publishes it on the same page, so leaving it out would make this table a
  // selection rather than a copy of what the vendor says.
  {
    token: 'GPTBot',
    vendor: 'OpenAI',
    purpose: 'training',
    docs: 'https://developers.openai.com/api/docs/bots',
  },
  {
    token: 'OAI-SearchBot',
    vendor: 'OpenAI',
    purpose: 'search',
    docs: 'https://developers.openai.com/api/docs/bots',
  },
  {
    token: 'ChatGPT-User',
    vendor: 'OpenAI',
    purpose: 'user',
    docs: 'https://developers.openai.com/api/docs/bots',
  },
  {
    token: 'OAI-AdsBot',
    vendor: 'OpenAI',
    purpose: 'ads',
    docs: 'https://developers.openai.com/api/docs/bots',
  },
  // ── Anthropic ─────────────────────────────────────────────────────────────
  // THREE tokens and not four: `anthropic-ai` is not one of them. See
  // `UNSOURCED_TOKENS`.
  {
    token: 'ClaudeBot',
    vendor: 'Anthropic',
    purpose: 'training',
    docs: 'https://support.claude.com/en/articles/8896518-does-anthropic-crawl-data-from-the-web-and-how-can-site-owners-block-the-crawler',
  },
  {
    token: 'Claude-SearchBot',
    vendor: 'Anthropic',
    purpose: 'search',
    docs: 'https://support.claude.com/en/articles/8896518-does-anthropic-crawl-data-from-the-web-and-how-can-site-owners-block-the-crawler',
  },
  {
    token: 'Claude-User',
    vendor: 'Anthropic',
    purpose: 'user',
    docs: 'https://support.claude.com/en/articles/8896518-does-anthropic-crawl-data-from-the-web-and-how-can-site-owners-block-the-crawler',
  },
  // ── Google ────────────────────────────────────────────────────────────────
  {
    token: 'Googlebot',
    vendor: 'Google',
    purpose: 'search',
    docs: 'https://developers.google.com/search/docs/crawling-indexing/google-common-crawlers',
  },
  {
    token: 'Google-Extended',
    vendor: 'Google',
    purpose: 'training',
    docs: 'https://developers.google.com/search/docs/crawling-indexing/google-common-crawlers',
    directiveOnly: true,
  },
  // ── Microsoft ─────────────────────────────────────────────────────────────
  // Lower case because that is how Microsoft writes it, in robots.txt and
  // inside its own user-agent string (`bingbot/2.0`). It is also the entry
  // point of Copilot's index, which is why it belongs in this table and not
  // only in a search-engine one.
  {
    token: 'bingbot',
    vendor: 'Microsoft',
    purpose: 'search',
    docs: 'https://www.bing.com/webmaster/help/which-crawlers-does-bing-use-8c184ec0',
  },
  // ── Apple ─────────────────────────────────────────────────────────────────
  {
    token: 'Applebot',
    vendor: 'Apple',
    purpose: 'search',
    docs: 'https://support.apple.com/en-us/119829',
  },
  {
    token: 'Applebot-Extended',
    vendor: 'Apple',
    purpose: 'training',
    docs: 'https://support.apple.com/en-us/119829',
    directiveOnly: true,
  },
  // ── Perplexity ────────────────────────────────────────────────────────────
  {
    token: 'PerplexityBot',
    vendor: 'Perplexity',
    purpose: 'search',
    docs: 'https://docs.perplexity.ai/guides/bots',
  },
  {
    token: 'Perplexity-User',
    vendor: 'Perplexity',
    purpose: 'user',
    docs: 'https://docs.perplexity.ai/guides/bots',
    mayIgnoreRobots: true,
  },
  // ── DuckDuckGo ────────────────────────────────────────────────────────────
  {
    token: 'DuckAssistBot',
    vendor: 'DuckDuckGo',
    purpose: 'search',
    docs: 'https://duckduckgo.com/duckduckgo-help-pages/results/duckassistbot/',
  },
  // ── Mistral ───────────────────────────────────────────────────────────────
  // `MistralAI-Index` is the token the brief did not list and the one that
  // matters most of the three: it is the one that feeds the search Vibe answers
  // from, i.e. the one that can cite us.
  {
    token: 'MistralAI-Index',
    vendor: 'Mistral',
    purpose: 'search',
    docs: 'https://docs.mistral.ai/robots/',
  },
  {
    token: 'MistralAI-User',
    vendor: 'Mistral',
    purpose: 'user',
    docs: 'https://docs.mistral.ai/robots/',
  },
  // ── Meta ──────────────────────────────────────────────────────────────────
  // `meta-webindexer` is Meta's search indexer and is NOT in the brief's list
  // because it is newer than the list is; it is the row that decides whether
  // Meta AI can cite and link us, so it is exactly the one this wave wants.
  {
    token: 'meta-webindexer',
    vendor: 'Meta',
    purpose: 'search',
    docs: 'https://developers.facebook.com/docs/sharing/webmasters/web-crawlers/',
  },
  {
    token: 'meta-externalagent',
    vendor: 'Meta',
    purpose: 'training',
    docs: 'https://developers.facebook.com/docs/sharing/webmasters/web-crawlers/',
  },
  // ── Amazon ────────────────────────────────────────────────────────────────
  {
    token: 'Amazonbot',
    vendor: 'Amazon',
    purpose: 'training',
    docs: 'https://developer.amazon.com/amazonbot',
  },
  // ── Common Crawl ──────────────────────────────────────────────────────────
  // Not a product: the corpus half the open models are trained on. Allowing it
  // is the cheapest way into a training set we are not otherwise in.
  {
    token: 'CCBot',
    vendor: 'Common Crawl',
    purpose: 'training',
    docs: 'https://commoncrawl.org/ccbot',
  },
];

/**
 * The tokens that were CONSIDERED and left out, with the reason.
 *
 * It exists so the absence is a decision and not an oversight — the next person
 * to compare this file against a blog post about AI crawlers arrives with
 * exactly these names in hand.
 */
export const UNSOURCED_TOKENS: readonly { token: string; reason: string }[] = [
  {
    token: 'anthropic-ai',
    reason:
      "Anthropic's own crawler page publishes THREE tokens (ClaudeBot, " +
      'Claude-SearchBot, Claude-User) and this is not one of them. It circulates ' +
      'in third-party robots.txt lists as a legacy name. Fetched 2026-09-13: not ' +
      'present. A token nobody publishes governs no traffic, and writing it would ' +
      'make this file look more current than it is.',
  },
  {
    token: 'ClaudeBot-Web',
    reason: 'Same page, same check: not published. Left out for the same reason.',
  },
  {
    token: 'DuckDuckBot',
    reason:
      "DuckDuckGo's plain search crawler. Documented and real, but it is not an " +
      'assistant surface and DuckDuckGo says its AI answers come from ' +
      '`DuckAssistBot`. Out because this table is about who can CITE us, and a ' +
      'row that changes nothing is a row that gets copied without being read.',
  },
  {
    token: 'meta-externalfetcher',
    reason:
      'Published by Meta, and Meta also publishes that it «may bypass robots.txt ' +
      'rules». Naming it would be writing a rule that its own vendor says does ' +
      'not apply to it.',
  },
];

/**
 * Paths no crawler is asked to fetch, each with the reason it is on the list.
 *
 * `Disallow` is not a security control and nothing here depends on it being
 * obeyed — every one of these is already refused or gated by `middleware.ts`.
 * What it buys is that a crawl budget is not spent on addresses that answer 302
 * or 404, which for `/studio` alone is thirty-eight screens of redirect.
 */
export const DISALLOWED_PATHS: readonly { path: string; reason: string }[] = [
  {
    path: '/studio/',
    reason:
      'The session area. Every address under it answers 302 to /login for anybody ' +
      'without a cookie, so a crawl of it is a crawl of one redirect per screen.',
  },
  {
    path: '/colaboracion/',
    reason: 'The partner area, behind the same session gate.',
  },
  {
    path: '/api/',
    reason:
      'The proxy and the auth callbacks. Not documents: what lives here is JSON ' +
      'and OAuth hand-offs. The PUBLIC api surface an agent should use is named in ' +
      '/llms.txt instead, which is the difference between hiding something and ' +
      'pointing at the right door.',
  },
  {
    path: '/idioma/',
    reason:
      'The endpoint that WRITES the language cookie and then navigates. A crawler ' +
      'following it would be recording a reading preference nobody chose, and ' +
      'would collect a 302 for it.',
  },
  {
    path: '/entrar/',
    reason: 'The OAuth hand-off. A step, not a page.',
  },
  {
    path: '/salir',
    reason: 'Signing out. Same.',
  },
  {
    path: '/invitacion/',
    reason:
      'A team invitation is addressed to ONE person and carries an id in the URL. ' +
      'It is public because whoever receives it has no account yet, which is not ' +
      'the same as being for everybody.',
  },
  {
    path: '/lista-de-espera/baja',
    reason:
      'And `/avisos/baja`, below: unsubscribe addresses reached from a mail, ' +
      'signed per recipient. A crawler that fetched one would be unsubscribing ' +
      'somebody.',
  },
  {
    path: '/avisos/baja',
    reason: 'See above.',
  },
  {
    path: '/dev/',
    reason: 'The token and map sandboxes. Ours, not a document.',
  },
];

/**
 * `/p/<slug>` and `/u/<handle>` are DELIBERATELY NOT on that list, and the
 * reason is the one thing about this file that is a product decision rather than
 * a technical one.
 *
 * A tenant's portfolio is their shop window — the product's own pitch is that
 * they get a public address for free — so keeping crawlers out of it would be
 * withholding the thing we sell. Measured before deciding, on the seeded
 * portfolio and on a community profile: what those pages contain is a studio
 * name, its pieces and their captions, all of it written by the tenant to be
 * seen. Nothing on either page comes from the private side.
 *
 * They are not in the SITEMAP either, and that is the other half: a sitemap is a
 * claim that we publish these addresses, and a tenant who takes their portfolio
 * down would leave us claiming it. Crawlable, not advertised.
 */
export const CRAWLABLE_TENANT_SURFACES = ['/p/', '/u/'] as const;

/**
 * The name of the crawler behind a `User-Agent`, or `null` for a person.
 *
 * ## Longest token first, and it is not cosmetic
 *
 * `Applebot-Extended` contains `Applebot`, and `MistralAI-Index` shares its
 * prefix with `MistralAI-User`. Matching in declaration order would report the
 * shorter name for a hit from the longer one, and the log would then be quietly
 * wrong in exactly the rows this wave is trying to measure. Sorting by length
 * makes the answer independent of how the table above is arranged.
 *
 * `directiveOnly` rows are skipped: they cannot produce a hit, and a pattern
 * waiting for one that cannot arrive is a pattern that looks live and is dead.
 *
 * Substring and case-insensitive, because a real user-agent wraps the token in
 * a whole browser-shaped sentence: `Mozilla/5.0 AppleWebKit/537.36 (KHTML, like
 * Gecko; compatible; ClaudeBot/1.0; +claudebot@anthropic.com)`.
 *
 * **It is a NAME and never an identity.** Anybody can send any header, so this
 * answers «what does this request claim to be», which is all a log needs and
 * all this is used for. Nothing branches on it: the response is byte for byte
 * the same whoever asks, which is what stops this from being cloaking.
 */
const MATCHABLE: readonly Crawler[] = [...AI_CRAWLERS]
  .filter((c) => c.directiveOnly !== true)
  .sort((a, b) => b.token.length - a.token.length);

export function crawlerFrom(userAgent: string | null | undefined): string | null {
  if (!userAgent) return null;
  const ua = userAgent.toLowerCase();
  for (const crawler of MATCHABLE) {
    if (ua.includes(crawler.token.toLowerCase())) return crawler.token;
  }
  return null;
}

/**
 * WHERE THE MCP SERVER LIVES — the one line of this file lane 83c fills in.
 *
 * It is declared here, as `null`, on purpose. The tool an assistant should
 * actually call is `apps/mcp` (ADR-056, lane 83c): a `robots.txt` and a
 * `/llms.txt` get us quoted, and an MCP tool gets the question answered against
 * the live catalogue instead of against whatever was crawled in March. The two
 * halves ship in the same wave and they must not ship as two copies of one
 * address — so this side owns the constant and 83c owns its value, and neither
 * lane edits the other's file.
 *
 * Filled on 2026-09-13, the day the owner published the server in production
 * (`infra/kustomize/overlays/pro/httproute-mcp.yaml`). `null` is served as an
 * absence and never as a placeholder URL: `/llms.txt` omits the whole section
 * while this is null. A documented address that answers
 * nothing is worse than no address — an assistant that fails once on a
 * published endpoint does not come back.
 */
export const MCP_SERVER_URL: string | null = 'https://mcp.aerset.com/mcp';

/**
 * The PUBLIC api surface, as an agent should be told about it.
 *
 * Written here rather than in the `llms.txt` template because it is a fact
 * about the product and not copy: these are the addresses that carry no
 * principal and answer to anybody, and they are the honest answer to «is there
 * an API?» — which for every other route is «yes, and it needs your session».
 */
export const PUBLIC_API: readonly { path: string; what: string }[] = [
  {
    path: '/v1/public/rules',
    what: 'El catálogo de trámites GLOBAL, con `source_url` y `reviewed_at` por regla.',
  },
  {
    path: '/v1/public/rules.json',
    what: 'El mismo catálogo como conjunto de datos, con su licencia declarada en la respuesta.',
  },
  {
    path: '/v1/public/stats',
    what: 'Cuántas reglas, aeródromos, áreas protegidas y spots hay hoy.',
  },
  {
    path: '/v1/public/spots',
    what: 'Los spots publicados por la comunidad, filtrables por `near=lat,lon` y `radius_km`.',
  },
];
