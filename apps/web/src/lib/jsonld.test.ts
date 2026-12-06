// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  blogPosting,
  breadcrumbs,
  dataset,
  graph,
  organization,
  orgId,
  prune,
  ruleArticle,
  ruleIndex,
  serialize,
  siteId,
  softwareApplication,
  website,
} from './jsonld.ts';

/**
 * Structured data, tested where it is composed.
 *
 * `lib/jsonld.ts` imports nothing, which is what lets `pnpm test` run it. What is
 * asserted here is the three things a JSON-LD bug is made of and none of which a
 * type can see: a node that publishes a claim we cannot make, a node whose
 * `@context` or `@id` is missing so nothing resolves, and the ESCAPING — which is
 * the only security property in the file.
 */

const ORIGIN = 'https://lowlevel.studio';
const ORG = {
  origin: ORIGIN,
  name: 'LOWLEVEL',
  description: 'Rodaje con dron.',
  email: 'info@example.com',
  logoPath: '/og.jpg',
};

// ---------------------------------------------------------------------------
// The escaping, which is the only thing here that can be exploited
// ---------------------------------------------------------------------------

test('`</script>` inside a value cannot close the tag', () => {
  // MEASURED, not assumed: `JSON.stringify({a:'</script>'})` is `{"a":"</script>"}`
  // — Node prints the angle brackets raw. So a rule's `description_md`, a blog
  // headline or a tenant-written string carrying that sequence would end the block
  // and everything after it would be parsed as markup.
  const raw = JSON.stringify({ a: '</script>' });
  assert.ok(raw.includes('</script>'), 'the premise changed: stringify now escapes `<`');

  const out = serialize([{ headline: 'x</script><img onerror=alert(1)>' }]);
  assert.ok(!out.includes('</script>'), out);
  assert.ok(!out.includes('<'), 'no raw `<` may survive');
  assert.ok(!out.includes('>'), 'no raw `>` may survive');
  // And it is still valid JSON that parses back to the SAME string: escaping that
  // corrupted the value would be a different bug.
  assert.equal(JSON.parse(out).headline, 'x</script><img onerror=alert(1)>');
});

test('the ampersand is escaped so an HTML parser cannot resolve an entity', () => {
  const out = serialize([{ name: 'A & B &lt;' }]);
  assert.ok(!out.includes('&'), out);
  assert.equal(JSON.parse(out).name, 'A & B &lt;');
});

test('the line separators go, because a consumer that evals would break on them', () => {
  // Written as escapes and not as raw characters: a bare U+2028 in a source file is
  // a line terminator to some tooling, so the test would be about the file's
  // encoding instead of about the function.
  const sample = 'x\u2028y\u2029z';
  const out = serialize([{ a: sample }]);
  assert.ok(!out.includes('\u2028') && !out.includes('\u2029'));
  assert.equal(JSON.parse(out).a, sample);
});

test('one node serialises bare and several as an array', () => {
  assert.equal(serialize([{ '@type': 'Thing' }]), '{"@type":"Thing"}');
  assert.equal(serialize([{ a: 1 }, { b: 2 }]), '[{"a":1},{"b":2}]');
});

// ---------------------------------------------------------------------------
// `@context` and `@id`
// ---------------------------------------------------------------------------

test('graph() is what adds the @context, and without it nothing resolves', () => {
  // A block with no context parses as JSON and means NOTHING to a consumer,
  // because no term resolves. Measured by driving the build on 2026-09-13: five
  // nodes, zero `@context`, and no error anywhere.
  const g = graph([{ '@type': 'Organization' }, { '@type': 'WebSite' }]);
  assert.equal(g['@context'], 'https://schema.org');
  assert.equal((g['@graph'] as unknown[]).length, 2);
});

test('every node that names the publisher points at ONE @id', () => {
  // This is worth more than the individual nodes: without it a knowledge graph
  // gets three weak entities instead of one.
  const id = orgId(ORIGIN);
  assert.equal(organization(ORG)['@id'], id);
  assert.deepEqual(
    website({ origin: ORIGIN, name: 'x', description: 'y', locale: 'es' }).publisher,
    {
      '@id': id,
    },
  );
  assert.deepEqual(
    softwareApplication({
      origin: ORIGIN,
      name: 'x',
      description: 'y',
      offers: [],
      currency: 'EUR',
    }).provider,
    { '@id': id },
  );
  assert.deepEqual(
    blogPosting({
      origin: ORIGIN,
      url: `${ORIGIN}/blog/x`,
      headline: 'x',
      description: null,
      datePublished: '2026-01-01',
      locale: 'es',
    }).publisher,
    { '@id': id },
  );
  assert.equal(siteId(ORIGIN), `${ORIGIN}/#website`);
});

// ---------------------------------------------------------------------------
// Pruning: an ABSENT field is honest, a null one is a claim that the fact is nothing
// ---------------------------------------------------------------------------

test('null, undefined, empty strings and empty arrays are dropped recursively', () => {
  assert.deepEqual(prune({ a: 1, b: null, c: undefined, d: '', e: [], f: { g: null, h: 2 } }), {
    a: 1,
    f: { h: 2 },
  });
  // `0` and `false` are VALUES and must survive: a free plan's price is zero.
  assert.deepEqual(prune({ price: 0, blocking: false }), { price: 0, blocking: false });
});

test('an organisation with no social profiles emits NO sameAs', () => {
  // `constants.ts::SOCIAL` is deliberately empty. `"sameAs": []` would be a claim
  // that we looked and found nothing, which is a different statement.
  assert.ok(!('sameAs' in organization(ORG)));
  assert.deepEqual(organization({ ...ORG, sameAs: ['https://example.test/x'] }).sameAs, [
    'https://example.test/x',
  ]);
});

// ---------------------------------------------------------------------------
// The claims this file refuses to publish
// ---------------------------------------------------------------------------

test('no node ever carries a rating or a review', () => {
  // We have no reviews, and the product that would be rated is a compliance tool.
  const nodes = [
    organization(ORG),
    website({ origin: ORIGIN, name: 'x', description: 'y', locale: 'es' }),
    softwareApplication({
      origin: ORIGIN,
      name: 'x',
      description: 'y',
      offers: [{ name: 'Piloto', cents: 600, url: `${ORIGIN}/precios` }],
      currency: 'EUR',
    }),
  ];
  const text = serialize(nodes);
  for (const forbidden of ['aggregateRating', 'ratingValue', '"Review"', 'reviewBody']) {
    assert.ok(!text.includes(forbidden), `${forbidden} must never be emitted`);
  }
});

test('WebSite declares no SearchAction, because there is no search', () => {
  // Google's own guidance is that the target must be a working search URL.
  const site = website({ origin: ORIGIN, name: 'x', description: 'y', locale: 'es' });
  assert.ok(!('potentialAction' in site));
});

// ---------------------------------------------------------------------------
// Prices: no second copy of an amount, ever
// ---------------------------------------------------------------------------

test('an unreadable Stripe catalogue emits NO offers at all', () => {
  // Not a zero, not a guess: a JSON-LD price is the most quotable number on a site,
  // and an assistant repeats it for months.
  const app = softwareApplication({
    origin: ORIGIN,
    name: 'x',
    description: 'y',
    offers: [{ name: 'Piloto', cents: null, url: `${ORIGIN}/precios` }],
    currency: 'EUR',
  });
  assert.ok(!('offers' in app), 'a paid plan with no readable price must not be announced');
});

test('several prices become an AggregateOffer with its real low and high', () => {
  const app = softwareApplication({
    origin: ORIGIN,
    name: 'x',
    description: 'y',
    offers: [
      { name: 'Gratis', cents: 0, url: `${ORIGIN}/precios` },
      { name: 'Piloto', cents: 600, url: `${ORIGIN}/precios` },
      { name: 'Productora', cents: 9900, url: `${ORIGIN}/precios` },
    ],
    currency: 'EUR',
  });
  const offers = app.offers as Record<string, unknown>;
  assert.equal(offers['@type'], 'AggregateOffer');
  assert.equal(offers.lowPrice, '0.00');
  assert.equal(offers.highPrice, '99.00');
  assert.equal(offers.offerCount, 3);
  assert.deepEqual(
    (offers.offers as Record<string, unknown>[]).map((o) => o.price),
    ['0.00', '6.00', '99.00'],
  );
});

test('no priceValidUntil is emitted', () => {
  // Google treats a past one as an expired offer and drops the whole price list, and
  // there is no date on which these prices stop being true.
  const app = softwareApplication({
    origin: ORIGIN,
    name: 'x',
    description: 'y',
    offers: [{ name: 'Piloto', cents: 600, url: `${ORIGIN}/precios` }],
    currency: 'EUR',
  });
  assert.ok(!serialize([app]).includes('priceValidUntil'));
});

// ---------------------------------------------------------------------------
// A rule page: `Article` and never `Legislation`
// ---------------------------------------------------------------------------

const RULE_INPUT = {
  origin: ORIGIN,
  url: `${ORIGIN}/normativa/urban-interior`,
  code: 'URBAN_INTERIOR',
  title: 'Comunicación previa de vuelo en entorno urbano',
  description: 'Aplica en entorno urbano.',
  sourceUrl: 'https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377',
  reviewedAt: '2026-08-12',
  authority: 'Ministerio del Interior',
};

test('a rule page is an Article ABOUT legislation, never legislation itself', () => {
  // Typing it `Legislation` would publish, machine-readably, the claim #223 forbids:
  // that what we wrote IS the norm. An assistant would quote us as the legislator.
  const node = ruleArticle(RULE_INPUT);
  assert.equal(node['@type'], 'Article');
  assert.equal((node.isBasedOn as Record<string, unknown>)['@type'], 'Legislation');
  assert.equal((node.isBasedOn as Record<string, unknown>).url, RULE_INPUT.sourceUrl);
});

test('dateModified is the REVIEW date and there is no datePublished', () => {
  // «When a human last checked this row against its source» is the only freshness
  // that means anything about a regulatory claim. We did not publish the regulation,
  // so nothing here claims a publication date.
  const node = ruleArticle(RULE_INPUT);
  assert.equal(node.dateModified, '2026-08-12');
  assert.ok(!('datePublished' in node));
});

test('a rule with NO source emits no isBasedOn rather than a fabricated one', () => {
  const node = ruleArticle({ ...RULE_INPUT, sourceUrl: null });
  assert.ok(!('isBasedOn' in node), 'provenance must not be invented to make a node validate');
});

test('the em-dash authority sentinel is not published as the name of a body', () => {
  const node = ruleArticle({ ...RULE_INPUT, authority: '—' });
  assert.ok(!serialize([node]).includes('GovernmentOrganization'));
  const named = ruleArticle(RULE_INPUT);
  assert.equal(
    ((named.about as Record<string, unknown>).sponsor as Record<string, unknown>).name,
    'Ministerio del Interior',
  );
});

// ---------------------------------------------------------------------------
// The index and the dataset are two different things on purpose
// ---------------------------------------------------------------------------

test('the HTML index is a CollectionPage and the JSON is the Dataset', () => {
  // Typing the page as the dataset is how somebody ends up scraping the page
  // instead of fetching the JSON that was built for them.
  const index = ruleIndex({
    origin: ORIGIN,
    url: `${ORIGIN}/normativa`,
    name: 'Catálogo',
    description: 'x',
    items: [{ name: 'A', url: `${ORIGIN}/normativa/a` }],
    datasetId: 'https://api.lowlevel.studio/v1/public/rules.json',
  });
  assert.equal(index['@type'], 'CollectionPage');
  assert.equal((index.mainEntity as Record<string, unknown>)['@type'], 'ItemList');
  assert.equal(index.significantLink, 'https://api.lowlevel.studio/v1/public/rules.json');

  const data = dataset({
    origin: ORIGIN,
    url: `${ORIGIN}/normativa`,
    name: 'Catálogo',
    description: 'x',
    licenceUrl: 'https://creativecommons.org/licenses/by/4.0/deed.es',
    distributionUrl: 'https://api.lowlevel.studio/v1/public/rules.json',
    modified: '2026-08-12',
  });
  assert.equal(data['@type'], 'Dataset');
  assert.equal(data.license, 'https://creativecommons.org/licenses/by/4.0/deed.es');
  assert.equal(data.isAccessibleForFree, true);
});

test('breadcrumb positions are 1-based', () => {
  const trail = breadcrumbs([
    { name: 'A', url: `${ORIGIN}/` },
    { name: 'B', url: `${ORIGIN}/b` },
  ]);
  assert.deepEqual(
    (trail.itemListElement as Record<string, unknown>[]).map((i) => i.position),
    [1, 2],
  );
});

// ---------------------------------------------------------------------------
// A post
// ---------------------------------------------------------------------------

test('dateModified is omitted when it equals the publication date', () => {
  // Repeating it is what makes every post on a site look freshly edited, which is
  // the cheapest way to stop the field meaning anything.
  const same = blogPosting({
    origin: ORIGIN,
    url: `${ORIGIN}/blog/x`,
    headline: 'x',
    description: 'd',
    datePublished: '2026-01-01',
    dateModified: '2026-01-01',
    locale: 'es',
  });
  assert.ok(!('dateModified' in same));

  const edited = blogPosting({
    origin: ORIGIN,
    url: `${ORIGIN}/blog/x`,
    headline: 'x',
    description: 'd',
    datePublished: '2026-01-01',
    dateModified: '2026-03-04',
    locale: 'es',
  });
  assert.equal(edited.dateModified, '2026-03-04');
});

test('a post with no author falls back to the ORGANISATION and not to a fake Person', () => {
  const node = blogPosting({
    origin: ORIGIN,
    url: `${ORIGIN}/blog/x`,
    headline: 'x',
    description: null,
    datePublished: '2026-01-01',
    authorName: null,
    locale: 'es',
  });
  assert.deepEqual(node.author, { '@id': orgId(ORIGIN) });
  const byPerson = blogPosting({
    origin: ORIGIN,
    url: `${ORIGIN}/blog/x`,
    headline: 'x',
    description: null,
    datePublished: '2026-01-01',
    authorName: 'Lucia Ortega',
    locale: 'es',
  });
  assert.deepEqual(byPerson.author, { '@type': 'Person', name: 'Lucia Ortega' });
});
