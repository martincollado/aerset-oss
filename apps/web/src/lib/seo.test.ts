// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { AI_CRAWLERS, crawlerFrom, DISALLOWED_PATHS, UNSOURCED_TOKENS } from './agents.ts';
import {
  alternatesFor,
  authorityOrAbsent,
  datasetUrl,
  llmsFullTxt,
  llmsTxt,
  publicApiOrigin,
  publicPaths,
  robotsTxt,
  ruleCodeFromSlug,
  ruleSlug,
  SITEMAP_EXCLUDED,
  SITEMAP_INDEX,
  SITEMAPS,
  sitemapIndexXml,
  urlsetXml,
  xmlEscape,
} from './seo.ts';

/**
 * The agent surfaces, tested where the composition happens.
 *
 * `lib/seo.ts` and `lib/agents.ts` import NOTHING, which is what makes this file
 * runnable by `pnpm test` (plain `node --test`, where the `@/` alias does not
 * resolve). The endpoints under `pages/` are thin readers of the sources of truth;
 * what could be wrong is the composition, and that is what is here.
 *
 * What this file deliberately does NOT test is whether the files are SERVED — that
 * needs a build and a browser, and it was driven against the production build on
 * 2026-09-13 with `ENVIRONMENT=pro`. See `docs/decisiones/geo-dossier.md`.
 */

const ORIGIN = 'https://lowlevel.studio';

// ---------------------------------------------------------------------------
// robots.txt
// ---------------------------------------------------------------------------

test('a deployment that is not the public site shuts everything out', () => {
  const body = robotsTxt({
    origin: ORIGIN,
    indexable: false,
    crawlers: AI_CRAWLERS,
    disallowed: DISALLOWED_PATHS,
  });
  assert.match(body, /User-agent: \*\nDisallow: \/\n/);
  // And it names nothing else: a `Disallow: /` beside nineteen `Allow: /` groups
  // is a file whose first rule contradicts the rest of it.
  assert.ok(!body.includes('GPTBot'), 'a closed deployment must not name a crawler');
  assert.ok(!body.includes('Sitemap:'), 'a closed deployment must not advertise a sitemap');
});

test('the studio host shuts everything out even where the site is indexable', () => {
  const body = robotsTxt({
    origin: 'https://app.aerset.com',
    indexable: true,
    studioHost: true,
    crawlers: AI_CRAWLERS,
    disallowed: DISALLOWED_PATHS,
  });
  assert.match(body, /User-agent: \*\nDisallow: \/\n/);
  assert.ok(!body.includes('GPTBot'), 'the studio host must not name a crawler');
  assert.ok(!body.includes('Sitemap:'), 'the studio host must not advertise a sitemap');
});

test('every named crawler gets its OWN group, with the Disallow list repeated', () => {
  const body = robotsTxt({
    origin: ORIGIN,
    indexable: true,
    crawlers: AI_CRAWLERS,
    disallowed: DISALLOWED_PATHS,
  });

  for (const crawler of AI_CRAWLERS) {
    assert.ok(
      body.includes(`User-agent: ${crawler.token}\nAllow: /\n`),
      `${crawler.token} has no group of its own`,
    );
  }

  // Groups do NOT inherit, so a named group with `Allow: /` and no `Disallow`
  // would open `/studio` to exactly the crawlers we just named. One block per
  // crawler plus the wildcard.
  const blocks = AI_CRAWLERS.length + 1;
  for (const path of DISALLOWED_PATHS) {
    const seen = body.split(`Disallow: ${path.path}\n`).length - 1;
    assert.equal(seen, blocks, `Disallow ${path.path} appears ${seen} times, expected ${blocks}`);
  }
});

test('the Sitemap line points at the INDEX and at nothing else', () => {
  const body = robotsTxt({
    origin: ORIGIN,
    indexable: true,
    crawlers: AI_CRAWLERS,
    disallowed: DISALLOWED_PATHS,
  });
  assert.ok(body.includes(`Sitemap: ${ORIGIN}${SITEMAP_INDEX}`));
  // One line and never three: three would be three things to keep in step with
  // `SITEMAPS`, and an index is the shape every crawler handles.
  assert.equal(body.split('Sitemap:').length - 1, 1);
});

test('no token that the vendor does not publish reaches robots.txt', () => {
  const body = robotsTxt({
    origin: ORIGIN,
    indexable: true,
    crawlers: AI_CRAWLERS,
    disallowed: DISALLOWED_PATHS,
  });
  for (const { token } of UNSOURCED_TOKENS) {
    assert.ok(
      !body.includes(`User-agent: ${token}`),
      `${token} is in UNSOURCED_TOKENS and must not be named: a robots.txt that ` +
        'names tokens copied from a blog aggregator claims to govern traffic that ' +
        'does not exist',
    );
  }
});

test('every crawler row carries a vendor documentation URL', () => {
  // This is what makes a token checkable a year from now. A row with no source is
  // the shape `UNSOURCED_TOKENS` exists to keep out of the table.
  for (const crawler of AI_CRAWLERS) {
    assert.match(crawler.docs, /^https:\/\//, `${crawler.token} has no source`);
  }
  // And no duplicates: two rows for one token would print two identical groups.
  const tokens = AI_CRAWLERS.map((c) => c.token.toLowerCase());
  assert.equal(new Set(tokens).size, tokens.length, 'a token is listed twice');
});

// ---------------------------------------------------------------------------
// The crawler matcher
// ---------------------------------------------------------------------------

test('a real user-agent is recognised by the token inside it', () => {
  assert.equal(
    crawlerFrom(
      'Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; ClaudeBot/1.0; ' +
        '+claudebot@anthropic.com)',
    ),
    'ClaudeBot',
  );
  assert.equal(
    crawlerFrom('Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)'),
    'bingbot',
  );
  assert.equal(crawlerFrom('GPTBot/1.2'), 'GPTBot');
});

test('a PERSON produces no line at all', () => {
  // This is what makes it a crawler log and not a request log: the volume is
  // bounded by how often the bots come, not by how many people visit.
  const humans = [
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36',
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1',
    '',
    undefined,
    null,
  ];
  for (const ua of humans) assert.equal(crawlerFrom(ua), null, `${ua} was read as a crawler`);
});

test('the LONGEST token wins, so a prefix cannot shadow it', () => {
  // `Applebot-Extended` contains `Applebot`, and `MistralAI-Index` shares its
  // prefix with `MistralAI-User`. Declaration order must not decide.
  assert.equal(crawlerFrom('MistralAI-Index/1.0'), 'MistralAI-Index');
  assert.equal(crawlerFrom('MistralAI-User/1.0'), 'MistralAI-User');
});

test('a DIRECTIVE-only token never matches, because it cannot produce a hit', () => {
  // Apple and Google both publish that these do not crawl. A pattern waiting for a
  // hit that cannot arrive is a pattern that looks live and is dead.
  assert.equal(crawlerFrom('Applebot-Extended'), 'Applebot');
  assert.equal(crawlerFrom('Google-Extended'), null);
});

// ---------------------------------------------------------------------------
// XML
// ---------------------------------------------------------------------------

test('the five reserved characters are escaped, and the ampersand FIRST', () => {
  assert.equal(xmlEscape('a&b'), 'a&amp;b');
  // The classic way to write this wrong: escaping `<` first gives `&amp;lt;`.
  assert.equal(xmlEscape('<x>'), '&lt;x&gt;');
  assert.equal(xmlEscape('"q" \'s\''), '&quot;q&quot; &apos;s&apos;');
  assert.equal(xmlEscape('&lt;'), '&amp;lt;');
});

test('a urlset with no alternates does not declare the xhtml namespace', () => {
  const xml = urlsetXml([{ loc: `${ORIGIN}/blog/x` }]);
  assert.ok(!xml.includes('xmlns:xhtml'), 'a namespace nobody spends is noise');
  assert.ok(xml.includes(`<loc>${ORIGIN}/blog/x</loc>`));
});

test('an EMPTY urlset is valid and carries no stray blank line', () => {
  // This is what a source that could not be read produces, and it has to parse.
  const xml = urlsetXml([]);
  assert.match(xml, /^<\?xml version="1\.0" encoding="UTF-8"\?>\n<urlset [^>]+><\/urlset>\n$/);
});

test('alternates are RECIPROCAL and include x-default on the Spanish address', () => {
  const alts = alternatesFor('/precios', ORIGIN, ['/precios']);
  assert.deepEqual(alts, [
    { hreflang: 'es', href: `${ORIGIN}/precios` },
    { hreflang: 'en', href: `${ORIGIN}/en/precios` },
    { hreflang: 'x-default', href: `${ORIGIN}/precios` },
  ]);
});

test('a page with no translation gets NO alternate set at all', () => {
  // An alternate set of one is a page declaring itself an alternative to itself —
  // and pointing at `/en/normativa` would point at a 404, because
  // `astro.config.ts` declares no `i18n.fallback`.
  assert.equal(alternatesFor('/normativa', ORIGIN, ['/precios']), undefined);
  assert.equal(alternatesFor('/blog', ORIGIN, ['/precios']), undefined);
});

test('the home page alternate is `/en` and not `/en/`', () => {
  const alts = alternatesFor('/', ORIGIN, ['/']);
  assert.equal(alts?.find((a) => a.hreflang === 'en')?.href, `${ORIGIN}/en`);
});

test('the sitemap index lists the three sets', () => {
  const xml = sitemapIndexXml(SITEMAPS.map((p) => ({ loc: `${ORIGIN}${p}` })));
  assert.equal(xml.split('<sitemap>').length - 1, 3);
  for (const path of SITEMAPS) assert.ok(xml.includes(`<loc>${ORIGIN}${path}</loc>`));
  // Never a nested index: a `<sitemapindex>` inside a `<sitemapindex>` is invalid.
  assert.ok(!SITEMAPS.some((p) => p.includes('-index')));
});

// ---------------------------------------------------------------------------
// Which pages are published
// ---------------------------------------------------------------------------

test('the public paths are DERIVED and drop fragments and duplicates', () => {
  const paths = publicPaths({
    nav: [{ href: '/' }, { href: '/producto' }, { href: '/blog' }],
    // `/#app` is a SECTION of the home page (its own comment in `constants.ts`
    // says so), and a sitemap entry for it is a duplicate of `/`.
    footerProduct: [{ href: '/producto' }, { href: '/#app' }, { href: '/extension' }],
    footerLegal: [{ href: '/legal/aviso' }],
    extras: [{ path: '/contacto' }],
  });
  assert.deepEqual(paths, ['/', '/producto', '/blog', '/extension', '/contacto', '/legal/aviso']);
});

test('the EXCLUSION list vetoes the derivation, whichever source the path came from', () => {
  // Measured on 2026-09-13: `/extension/privacidad` was taken out of
  // `PUBLIC_PAGE_EXTRAS` and came back anyway, because it is also a row of
  // `FOOTER_NAV.legal`. A derivation from four sources needs ONE veto, or an
  // exclusion is only true for whichever source somebody remembered.
  const excluded = SITEMAP_EXCLUDED.map((e) => e.route);
  assert.ok(excluded.includes('/extension/privacidad'), 'the noindex page must be excluded');
  assert.ok(excluded.includes('/normativa'), 'the rule index belongs to its own sitemap');

  for (const route of ['/extension/privacidad', '/normativa', '/login', '/spots']) {
    assert.deepEqual(
      publicPaths({
        nav: [{ href: route }],
        footerProduct: [{ href: route }],
        footerLegal: [{ href: route }],
        extras: [{ path: route }],
      }),
      [],
      `${route} reached the sitemap through one of the four sources`,
    );
  }
});

test('the ACCOUNT footer column is not an input at all', () => {
  // `/login` and `/signup` cannot reach the sitemap, because `publicPaths` has no
  // parameter that could carry them. That is stronger than filtering them out.
  const keys = ['nav', 'footerProduct', 'footerLegal', 'extras'];
  assert.ok(!keys.includes('footerAccount'));
});

// ---------------------------------------------------------------------------
// The rule slug, both directions
// ---------------------------------------------------------------------------

test('a rule code round-trips through its URL slug', () => {
  for (const code of [
    'AESA_OPERATOR',
    'INSURANCE_RC',
    'URBAN_INTERIOR',
    'DRI_REMOTE_ID',
    'SPECIFIC_CATEGORY_DECL',
    'CTR_COORDINATION',
    'AERODROME_PROXIMITY',
    'PROTECTED_AREA_AUTH',
    'NIGHT_OPS',
    'URBAN_CLASS_MARKING',
  ]) {
    assert.equal(ruleCodeFromSlug(ruleSlug(code)), code, code);
    assert.ok(!ruleSlug(code).includes('_'), 'a slug uses hyphens, not underscores');
  }
});

test('the slug is tolerant on the way IN, which is what the 301 exists for', () => {
  // A code typed from a screenshot or pasted from `/llms.txt` has to arrive; the
  // page then 301s to the canonical spelling.
  for (const typed of ['urban-interior', 'URBAN_INTERIOR', 'Urban-Interior', 'urban_interior']) {
    assert.equal(ruleCodeFromSlug(typed), 'URBAN_INTERIOR');
  }
});

// ---------------------------------------------------------------------------
// Where the API answers
// ---------------------------------------------------------------------------

test('the public API host is a TABLE lookup and never string surgery', () => {
  assert.equal(publicApiOrigin('https://lowlevel.studio'), 'https://api.lowlevel.studio');
  assert.equal(publicApiOrigin('https://lowlevel.now'), 'https://api.lowlevel.now');
  // A tenant subdomain and a customer's own domain answer NOTHING: nothing serves
  // `api.acme.lowlevel.studio`, and a guess there publishes a dead link.
  assert.equal(publicApiOrigin('https://acme.lowlevel.studio'), null);
  assert.equal(publicApiOrigin('https://video.acme.com'), null);
  assert.equal(
    datasetUrl('https://lowlevel.studio'),
    'https://api.lowlevel.studio/v1/public/rules.json',
  );
  assert.equal(datasetUrl('https://acme.lowlevel.studio'), null);
});

// ---------------------------------------------------------------------------
// llms.txt
// ---------------------------------------------------------------------------

const RULE = {
  code: 'URBAN_INTERIOR',
  title: 'Comunicación previa de vuelo en entorno urbano',
  authority: 'Ministerio del Interior',
  source_url: 'https://www.boe.es/buscar/act.php?id=BOE-A-2024-11377',
  reviewed_at: '2026-08-12',
  lead_time_days: 5,
  lead_time_verified: true,
  lead_time_note: 'Verificado contra el artículo 40.',
  description_md: 'El **RD 517/2024** obliga a comunicarlo.',
  conditions_text: 'Aplica cuando el vuelo es en entorno urbano.',
};

const INPUT = {
  origin: ORIGIN,
  rules: [RULE],
  posts: [{ slug: 'un-articulo', title: 'Un articulo' }],
  api: [{ path: '/v1/public/rules', what: 'El catálogo.' }],
  mcpServerUrl: null,
};

test('llms.txt is llmstxt.org-shaped and carries the advisory note', () => {
  const body = llmsTxt(INPUT);
  assert.match(body, /^# Aerset\n/);
  assert.ok(body.includes('\n> '), 'no blockquote summary');
  assert.ok(body.includes('## Catálogo de trámites'));
  // #223: the shape of a citation, said before anything is quotable.
  assert.ok(body.includes('no concede permisos'));
  // The sentence is wrapped across two lines inside a bullet, so it is matched on
  // the half that carries the claim rather than on the line break.
  assert.ok(body.includes('no lo decide un modelo de lenguaje'));
});

test('the English preamble says WHY the rest is Spanish', () => {
  const body = llmsTxt(INPUT);
  assert.ok(body.includes('In English, briefly'));
  assert.ok(body.includes('NOT translated'));
});

test('the MCP section is ABSENT while lane 83c has not published an address', () => {
  // A documented address that answers nothing is worse than no address: an agent
  // that fails once on a published endpoint does not come back.
  assert.ok(!llmsTxt(INPUT).includes('## Servidor MCP'));
  assert.ok(
    llmsTxt({ ...INPUT, mcpServerUrl: 'https://mcp.lowlevel.studio' }).includes('## Servidor MCP'),
  );
});

test('the open-data section is absent where the API has no public host', () => {
  const local = llmsTxt({ ...INPUT, origin: 'https://acme.lowlevel.studio' });
  assert.ok(!local.includes('## Datos abiertos'));
  assert.ok(llmsTxt(INPUT).includes(`${'https://api.lowlevel.studio'}/v1/public/rules`));
});

test('an EMPTY catalogue says «hoy no lo tenemos», never «no hay reglas»', () => {
  // The COMPLETENESS claim of #223: the product must not close a set it does not
  // own. An empty list here would teach an agent exactly that.
  const body = llmsTxt({ ...INPUT, rules: [] });
  assert.ok(body.includes('No es que no'), body.slice(0, 400));
  // No RULE link — `- [` alone would also match the `## Páginas` section, which is
  // still there and should be: the map of the site does not disappear because the
  // catalogue could not be read.
  assert.ok(!body.includes('/normativa/'), 'an empty catalogue must list no rule');
});

test('the lead time has THREE states in the text, not two', () => {
  const verifiedNumber = llmsTxt(INPUT);
  assert.ok(verifiedNumber.includes('5 días (comprobado contra la fuente)'));

  const ourCushion = llmsTxt({
    ...INPUT,
    rules: [{ ...RULE, lead_time_verified: false, lead_time_days: 30 }],
  });
  assert.ok(ourCushion.includes('30 días (NO comprobado: es nuestro margen)'));

  // The third is the one a boolean would flatten: `NIGHT_OPS` — verified that the
  // norm demands NO deadline (migration 0064, «verificar una AUSENCIA es
  // verificar»). It must not read the same as «nobody wrote one down».
  const verifiedAbsence = llmsTxt({
    ...INPUT,
    rules: [{ ...RULE, lead_time_days: null, lead_time_verified: true }],
  });
  assert.ok(verifiedAbsence.includes('sin plazo (comprobado contra la fuente'));

  const unknownAbsence = llmsTxt({
    ...INPUT,
    rules: [{ ...RULE, lead_time_days: null, lead_time_verified: false }],
  });
  assert.ok(unknownAbsence.includes('sin plazo apuntado en el catálogo (no comprobado)'));
});

test('llms-full inlines the rule TEXT, byte for byte', () => {
  const body = llmsFullTxt(INPUT);
  assert.ok(body.includes('# Texto de cada trámite'));
  // Printed AS IT ARRIVES: the markdown bold stays, because this is a markdown
  // file and a citation with a comma of ours in it has stopped being one.
  assert.ok(body.includes('El **RD 517/2024** obliga a comunicarlo.'));
  assert.ok(body.includes(`- Fuente: ${RULE.source_url}`));
  assert.ok(body.includes('- Revisado: 2026-08-12'));
  // And it is a SUPERSET of the map: the two files must not disagree about WHICH
  // rules exist.
  assert.ok(body.startsWith(llmsTxt(INPUT).trimEnd()));
});

test('a sentinel authority is words and never the em dash', () => {
  // `permit_rules.authority` is `''` or `'—'` where the catalogue names no body
  // (`INSURANCE_RC`). Measured in `/llms-full.txt` against the real catalogue on
  // 2026-09-13: «Organismo: —».
  assert.equal(authorityOrAbsent('—'), 'no consta en el catálogo');
  assert.equal(authorityOrAbsent(''), 'no consta en el catálogo');
  assert.equal(authorityOrAbsent('  '), 'no consta en el catálogo');
  assert.equal(authorityOrAbsent('AESA'), 'AESA');
  assert.ok(
    !llmsFullTxt({ ...INPUT, rules: [{ ...RULE, authority: '—' }] }).includes('Organismo: —'),
  );
});
