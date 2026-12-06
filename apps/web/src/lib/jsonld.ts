// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Structured data (schema.org), as PURE builders.
 *
 * Wave 83. Measured against `https://lowlevel.studio` on 2026-09-13, before a
 * line of this existed: **zero** `application/ld+json` on `/`, `/producto`,
 * `/precios` and `/blog`. The whole `<head>` was a `description`, a `canonical`
 * and the `og:*` set — enough for a link preview in a chat app and nothing at
 * all for the thing this wave is about. `og:*` says how to draw a card;
 * `ld+json` says what the page IS, which is what a search engine's entity graph
 * and an assistant's retrieval both read.
 *
 * ## It imports nothing, like `lib/seo.ts` and for the same reason
 *
 * `pnpm test` is plain `node --test`, where `@/` does not resolve. Everything
 * arrives as an argument, so the shapes that could be wrong are the part with a
 * test around them.
 *
 * ## The rule that governs every builder here: NO SECOND COPY OF A FACT
 *
 * This file composes nothing it was not given. In particular it writes **no
 * amount**: `softwareApplication` takes the offers already read from
 * `/v1/billing/plans` — the live Stripe catalogue that `/precios` itself paints
 * from (`planes.ts::planCatalogue`) — and when that read comes back empty it
 * emits **no `offers` at all**. A JSON-LD price is the most quotable number on a
 * site: an assistant will repeat it months later, and a hardcoded `29` here
 * would be the product announcing a price Stripe stopped charging, in the one
 * place nobody looks. The same discipline `lib/capacidades.ts` already states:
 * «an amount … is set by Stripe».
 *
 * ## What is DELIBERATELY NOT emitted
 *
 *  - **`WebSite.potentialAction` / `SearchAction`.** There is no search on this
 *    site. Declaring a sitelinks search box that resolves to nothing is a claim
 *    about a feature we do not have, and Google's own guidance is that the
 *    target must be a working search URL.
 *  - **`AggregateRating` and `Review` anywhere.** We have no reviews. This is
 *    the single most-abused structured-data type and the product it would be
 *    rating is a compliance tool: inventing stars for it is the shape of lie
 *    this repository exists not to tell.
 *  - **`FAQPage`.** Tempting on `/producto` and wrong here: an FAQ about
 *    regulation is a page of questions whose answers are verdicts, which is
 *    exactly what #223 forbids the product from writing. The honest shape for a
 *    regulatory answer is the rule page with its source and its date, which is
 *    what `legislation()` below is for.
 *  - **`Organization.aggregateRating`, `founder`, `numberOfEmployees`.** Facts
 *    about a company of one that nothing else in the repository states.
 */

/** A JSON-LD node. `unknown` values are pruned when `null`/`undefined`. */
export type JsonLd = Record<string, unknown>;

/**
 * Drop every empty value, recursively.
 *
 * It exists because the alternative is conditional spreads at every call site,
 * and the failure mode of forgetting one is a `"datePublished": null` in the
 * output — which Google reports as an invalid value for the field rather than as
 * an absent one, i.e. the page loses the whole node over a field it never
 * needed. An ABSENT field is a fact nobody claimed; a null field is a claim that
 * the fact is nothing.
 *
 * Empty strings go too, for the same reason: `permit_rules.authority` defaults
 * to `''` and `'—'` where the catalogue names no organism, so `"author": ""`
 * would be a name of no length presented as a name.
 */
export function prune<T>(value: T): T {
  if (Array.isArray(value)) {
    const items = value.map(prune).filter((v) => v !== undefined);
    return items as unknown as T;
  }
  if (value !== null && typeof value === 'object') {
    const out: Record<string, unknown> = {};
    for (const [key, raw] of Object.entries(value as Record<string, unknown>)) {
      const pruned = prune(raw);
      if (pruned === undefined || pruned === null || pruned === '') continue;
      if (Array.isArray(pruned) && pruned.length === 0) continue;
      out[key] = pruned;
    }
    return out as T;
  }
  return value;
}

/**
 * The stable `@id` of the publisher, so every node points at ONE entity.
 *
 * This is the part of structured data that is worth more than the individual
 * nodes: with `@id` the `Organization` on the home page, the `publisher` of a
 * `BlogPosting` and the `provider` of the `SoftwareApplication` are the same
 * thing rather than three organisations that happen to share a name. Without
 * it, a knowledge graph gets three weak entities instead of one.
 *
 * A fragment on the origin and not a UUID: it has to be readable, and it has to
 * be derivable from the request so that the staging deployment does not claim
 * production's identity.
 */
export function orgId(origin: string): string {
  return `${origin}/#organization`;
}

export function siteId(origin: string): string {
  return `${origin}/#website`;
}

/**
 * Who publishes this site.
 *
 * `Organization` and not `LocalBusiness`: there is no address anybody visits and
 * no opening hours, and inventing a `PostalAddress` to satisfy a richer type is
 * how structured data turns into fiction. `email` is the one contact point that
 * is real, and it comes from `lib/constants.ts::CONTACT_EMAIL` through the
 * caller — the file that already owns it, once.
 *
 * `sameAs` takes whatever profiles exist and is ABSENT when there are none.
 * `constants.ts::SOCIAL` is deliberately empty («a footer full of links to
 * nowhere reads as a template»), so today this is absent, and the day the owner
 * opens an account it arrives from that same constant rather than from here.
 */
export function organization(input: {
  origin: string;
  name: string;
  description: string;
  email: string;
  logoPath: string;
  sameAs?: readonly string[];
}): JsonLd {
  return prune({
    '@type': 'Organization',
    '@id': orgId(input.origin),
    name: input.name,
    url: `${input.origin}/`,
    description: input.description,
    email: input.email,
    logo: { '@type': 'ImageObject', url: `${input.origin}${input.logoPath}` },
    sameAs: input.sameAs ?? [],
    // Where the product operates, and it is a real constraint rather than
    // marketing: the catalogue is Spanish regulation and the airspace data is
    // ENAIRE's and the IGN's. An assistant deciding whether this site answers a
    // question about Bavaria should be able to read that it does not.
    areaServed: { '@type': 'Country', name: 'España' },
  });
}

/**
 * The site itself, in the language it is being served in.
 *
 * `inLanguage` comes from the page's locale, which comes from the address —
 * that is the whole of route-based localisation (`lib/i18n`), and it is the one
 * thing that lets a crawler tell `/precios` from `/en/precios` apart as two
 * documents instead of duplicate content.
 */
export function website(input: {
  origin: string;
  name: string;
  description: string;
  locale: string;
}): JsonLd {
  return prune({
    '@type': 'WebSite',
    '@id': siteId(input.origin),
    name: input.name,
    url: `${input.origin}/`,
    description: input.description,
    inLanguage: input.locale,
    publisher: { '@id': orgId(input.origin) },
  });
}

/** One plan, as an `Offer`. `cents` is `null` when Stripe could not be read. */
export interface PlanOffer {
  readonly name: string;
  readonly cents: number | null;
  readonly url: string;
}

/**
 * The product, with its price list read from Stripe or with no price list.
 *
 * ## `SoftwareApplication` and the category, decided rather than guessed
 *
 * `applicationCategory: 'BusinessApplication'` is one of schema.org's
 * enumerated values; `'DroneComplianceSoftware'` would be a string nobody
 * resolves. `operatingSystem: 'Web'` because that is what it is — the mobile app
 * exists but this node describes the thing at this URL.
 *
 * ## The offers
 *
 * `offers` is an `AggregateOffer` when there is more than one price, because
 * that is the type that carries `lowPrice`/`highPrice` and a list. Every amount
 * comes from `cents` and is divided by 100 here — ONE division, in the one place
 * that emits the number, rather than a `price` field somebody formats twice.
 *
 * **A plan whose `cents` is `null` is dropped**, not emitted as free. Null means
 * «Stripe has no price for that interval, or could not be read», and the honest
 * answer to that in a machine-readable price list is silence. Publishing `0`
 * would announce a paid plan as free, which is the worst direction for this
 * particular lie to run.
 *
 * The FREE plan is the one amount written here as a literal `0`, and it is not a
 * second copy of a Stripe amount: Stripe has no price object for it because
 * there is nothing to charge. `entitlements.py` is what says the plan exists and
 * `PLANES` is what names it; that it costs nothing is its definition.
 *
 * `priceValidUntil` is NOT emitted. Google treats a past one as an expired
 * offer and drops the whole thing, and there is no date on which these prices
 * stop being true — they change when somebody reprices in Stripe, which is not a
 * date anybody can write down in advance. An absent field is honest; a guessed
 * one silently deletes the price list a year from now.
 */
export function softwareApplication(input: {
  origin: string;
  name: string;
  description: string;
  offers: readonly PlanOffer[];
  currency: string;
}): JsonLd {
  const priced = input.offers
    .filter((o) => o.cents !== null)
    .map((o) => ({
      '@type': 'Offer',
      name: o.name,
      price: ((o.cents as number) / 100).toFixed(2),
      priceCurrency: input.currency,
      url: o.url,
    }));

  const amounts = priced.map((o) => Number(o.price));
  const offers =
    priced.length === 0
      ? undefined
      : priced.length === 1
        ? priced[0]
        : {
            '@type': 'AggregateOffer',
            priceCurrency: input.currency,
            lowPrice: Math.min(...amounts).toFixed(2),
            highPrice: Math.max(...amounts).toFixed(2),
            offerCount: priced.length,
            offers: priced,
          };

  return prune({
    '@type': 'SoftwareApplication',
    '@id': `${input.origin}/#product`,
    name: input.name,
    description: input.description,
    url: `${input.origin}/`,
    applicationCategory: 'BusinessApplication',
    operatingSystem: 'Web',
    inLanguage: 'es',
    provider: { '@id': orgId(input.origin) },
    offers,
  });
}

/**
 * A blog post.
 *
 * `BlogPosting` and not `Article`: it is the narrower type and it is true.
 * `author` falls back to the organisation when Sanity has no author on the post,
 * and it falls back rather than being absent because `author` is one of the two
 * fields Google requires on this type — an absent one loses the node.
 *
 * `dateModified` is emitted only when Sanity has one DIFFERENT from the
 * published date. Repeating `datePublished` there is what makes every post on a
 * site look freshly edited, which is the cheapest way to stop the field meaning
 * anything.
 */
export function blogPosting(input: {
  origin: string;
  url: string;
  headline: string;
  description: string | null;
  datePublished: string;
  dateModified?: string | null;
  imageUrl?: string | null;
  authorName?: string | null;
  locale: string;
  sectionNames?: readonly string[];
}): JsonLd {
  const modified =
    input.dateModified && input.dateModified !== input.datePublished ? input.dateModified : null;
  return prune({
    '@type': 'BlogPosting',
    '@id': `${input.url}#post`,
    // `mainEntityOfPage` is what stops this node being read as a post that
    // merely APPEARS on the page: it says the page is about exactly this.
    mainEntityOfPage: { '@type': 'WebPage', '@id': input.url },
    headline: input.headline,
    description: input.description,
    url: input.url,
    datePublished: input.datePublished,
    dateModified: modified,
    image: input.imageUrl,
    inLanguage: input.locale,
    author: input.authorName
      ? { '@type': 'Person', name: input.authorName }
      : { '@id': orgId(input.origin) },
    publisher: { '@id': orgId(input.origin) },
    articleSection: input.sectionNames ?? [],
    isPartOf: { '@id': siteId(input.origin) },
  });
}

/**
 * The trail of links above the page.
 *
 * It is the cheapest node on this list and the one an assistant uses most: it is
 * how `/normativa/urban_interior` is understood as a leaf of `/normativa` rather
 * than as an orphan URL. `position` is 1-based, which the spec requires and
 * which is the off-by-one this shape is usually shipped with.
 */
export function breadcrumbs(
  items: readonly { readonly name: string; readonly url: string }[],
): JsonLd {
  return prune({
    '@type': 'BreadcrumbList',
    itemListElement: items.map((item, index) => ({
      '@type': 'ListItem',
      position: index + 1,
      name: item.name,
      item: item.url,
    })),
  });
}

/**
 * ONE RULE OF THE CATALOGUE, and this is the node the whole wave is for.
 *
 * ## Why `Article` with `isBasedOn`, and NOT `Legislation`
 *
 * `Legislation` (a schema.org pending type) describes a piece of legislation.
 * **This page is not a piece of legislation.** It is our description of what a
 * rule demands, with a pointer to the official text and the date somebody last
 * checked it — and typing it as `Legislation` would publish, in
 * machine-readable form, exactly the claim #223 forbids: that what we wrote IS
 * the norm. An assistant that retrieved it would quote us as the legislator.
 *
 * So the node is an `Article` — our text about something else — and the
 * relationship to the norm is carried by two fields that say it precisely:
 *
 *  - **`isBasedOn`**: the `source_url`, typed as `Legislation`. That node IS
 *    legislation, it lives at the BOE's or EUR-Lex's address, and it is
 *    referenced rather than reproduced. Referencing is the whole licence
 *    argument of `/v1/public/rules.json`: the catalogue is ours, the sources are
 *    not, so we cite and never republish.
 *  - **`dateModified`**: the `reviewed_at`. Not «when we edited the HTML» but
 *    «when a human last checked this row against that source», which is the only
 *    freshness that means anything about a regulatory claim and the discipline
 *    `permit_rules` has carried since migration 0064.
 *
 * `about` names the rule as a `Thing` with its code, so the catalogue's own
 * identifier survives into the graph and two pages describing the same rule in
 * two places would resolve to one subject.
 *
 * **`isBasedOn` is omitted when there is no `source_url`**, and that absence is
 * the loudest thing on the page: a rule with nothing behind it must not be
 * published with a fabricated provenance to make the node validate.
 */
export function ruleArticle(input: {
  origin: string;
  url: string;
  code: string;
  title: string;
  description: string;
  sourceUrl: string | null;
  reviewedAt: string | null;
  authority: string;
}): JsonLd {
  return prune({
    '@type': 'Article',
    '@id': `${input.url}#rule`,
    mainEntityOfPage: { '@type': 'WebPage', '@id': input.url },
    headline: input.title,
    description: input.description,
    url: input.url,
    inLanguage: 'es',
    // The date a human checked the row, and nothing else claims to be a
    // publication date: we did not publish the regulation.
    dateModified: input.reviewedAt,
    author: { '@id': orgId(input.origin) },
    publisher: { '@id': orgId(input.origin) },
    isPartOf: { '@id': siteId(input.origin) },
    about: prune({
      '@type': 'Thing',
      name: input.title,
      identifier: input.code,
      // The organism that demands it. `'—'` is what the catalogue stores where
      // it names none (`INSURANCE_RC`), and it is dropped rather than published
      // as the name of an authority called «—».
      ...(input.authority && input.authority !== '—'
        ? { sponsor: { '@type': 'GovernmentOrganization', name: input.authority } }
        : {}),
    }),
    isBasedOn: input.sourceUrl
      ? { '@type': 'Legislation', url: input.sourceUrl, legislationJurisdiction: 'ES' }
      : undefined,
  });
}

/**
 * The rule INDEX, as a list.
 *
 * `CollectionPage` + `ItemList` rather than a `Dataset`, and the distinction is
 * worth the two lines: the DATASET is `/v1/public/rules.json`, with its licence
 * in the body, and `dataset()` below describes that. This describes the HTML
 * page a person lands on. Typing the page as the dataset is how somebody ends up
 * scraping the page instead of fetching the JSON that was built for them.
 */
export function ruleIndex(input: {
  origin: string;
  url: string;
  name: string;
  description: string;
  items: readonly { readonly name: string; readonly url: string }[];
  datasetId: string;
}): JsonLd {
  return prune({
    '@type': 'CollectionPage',
    '@id': `${input.url}#index`,
    url: input.url,
    name: input.name,
    description: input.description,
    inLanguage: 'es',
    isPartOf: { '@id': siteId(input.origin) },
    publisher: { '@id': orgId(input.origin) },
    mainEntity: {
      '@type': 'ItemList',
      numberOfItems: input.items.length,
      itemListElement: input.items.map((item, index) => ({
        '@type': 'ListItem',
        position: index + 1,
        name: item.name,
        url: item.url,
      })),
    },
    // The machine-readable twin of this page, pointed at from the page. It is
    // the one line that turns «a site with a table on it» into «a site with an
    // API», for a reader that cannot ask.
    significantLink: input.datasetId,
  });
}

/**
 * The catalogue as a `Dataset`, with its licence.
 *
 * This is the node that makes the openly-licensed half real. A licence written
 * only in a JSON body is a licence a crawler has to fetch to find; here it is in
 * the HTML of the page anybody lands on, in the field Google's dataset search
 * and every retrieval pipeline read.
 *
 * `license` is the CC BY URL and `creator` is us, both handed in from
 * `/v1/public/rules` — the SAME answer the page's table is built from, so the
 * page cannot claim one licence while the endpoint serves another.
 */
export function dataset(input: {
  origin: string;
  url: string;
  name: string;
  description: string;
  licenceUrl: string;
  distributionUrl: string;
  modified: string | null;
}): JsonLd {
  return prune({
    '@type': 'Dataset',
    '@id': `${input.origin}/#dataset-normativa`,
    name: input.name,
    description: input.description,
    url: input.url,
    license: input.licenceUrl,
    creator: { '@id': orgId(input.origin) },
    isAccessibleForFree: true,
    inLanguage: 'es',
    dateModified: input.modified,
    spatialCoverage: { '@type': 'Country', name: 'España' },
    distribution: {
      '@type': 'DataDownload',
      encodingFormat: 'application/json',
      contentUrl: input.distributionUrl,
    },
  });
}

/**
 * Wrap the nodes of a page into ONE `@graph`.
 *
 * One `<script>` and not four, and it is not about bytes: nodes in a single
 * graph can reference each other by `@id` and be resolved without the consumer
 * having to join separate scripts. It is also the shape that makes the page's
 * whole claim reviewable in one place — which is the only reason anybody will
 * ever look at it again.
 */
export function graph(nodes: readonly JsonLd[]): JsonLd {
  return { '@context': 'https://schema.org', '@graph': nodes.filter((n) => n !== undefined) };
}

/**
 * The graph as the bytes that go inside `<script type="application/ld+json">`.
 *
 * **`JSON.stringify` does NOT escape `<`, and that was measured rather than
 * assumed** (`node -e "JSON.stringify({a:'</script>'})"` → `{"a":"</script>"}`).
 * So a rule's `description_md`, a blog headline or a tenant-written string
 * containing `</script>` would close this tag and everything after it would be
 * parsed as markup — an HTML injection through the one element on the page whose
 * whole content is data we did not write.
 *
 * Three characters are escaped as their `\uXXXX` form, which is valid JSON and
 * parses back to the same string: `<` (closes the tag), `>` (for symmetry, so
 * neither half of a tag can be composed) and `&` (which an HTML parser would
 * otherwise resolve as an entity reference inside the block).
 *
 * `U+2028`/`U+2029` go too: they are legal in JSON strings and illegal raw in a
 * JavaScript source position, and a consumer that `eval`s this block — several
 * do — would break on them.
 *
 * It lives here and not in the layout so the escaping cannot be forgotten by the
 * second caller: the layout receives nodes and asks this module for bytes.
 */
export function serialize(nodes: readonly JsonLd[]): string {
  const value = nodes.length === 1 ? nodes[0] : nodes;
  return JSON.stringify(value)
    .replace(/</g, '\\u003c')
    .replace(/>/g, '\\u003e')
    .replace(/&/g, '\\u0026')
    .replace(/\u2028/g, '\\u2028')
    .replace(/\u2029/g, '\\u2029');
}
