// SPDX-License-Identifier: AGPL-3.0-or-later
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { CATALOGUE, LOCALES } from './index';

/**
 * NOTHING IN THIS APP SELLS — a text guard over both catalogues (build 5).
 *
 * Version 0.4.0 was rejected under App Store guideline 3.1.1: the plan screen
 * listed the plans above with their price in euros, the founders' offer and
 * «Cambiar de plan», and said the plan was changed «desde el ordenador». An app
 * may not show prices, offers or any call to action — a button, a link, or a
 * sentence saying where or how — for a digital subscription bought outside the
 * store's own purchase, and Google Play's payments policy says the same. The
 * owner's answer was «quita precios», on iOS AND Android.
 *
 * A screen test holds the plan screen; this holds the WORDS, every string of
 * every locale, so the next sentence that brings a price or a «mejora de plan»
 * back fails here and not in App Review.
 *
 * ## The exceptions, written down
 *
 * Each one is a key path and the reason it may carry a banned word. Adding one
 * is a decision: write the reason or do not add it.
 */
const EXCEPTIONS: Record<string, string> = {
  // Deleting the account must say what it ends, and a live subscription is one
  // of those things (App Store 5.1.1(v) asks for exactly this honesty). It
  // names no price, no plan and no way to pay.
  'account.previewSubscription': 'the account deletion preview',
  // The label of a notice KIND. Billing notices are no longer drawn on the
  // phone (`isBillingNotice`), but the label table is typed against every kind.
  'notices.kinds.subscription': 'a notice kind label that is never drawn',
};

/** What may not appear in any string of the app's copy, in any language. */
const BANNED: { pattern: RegExp; why: string }[] = [
  { pattern: /€|\bEUR\b|\beuros?\b/i, why: 'a price' },
  { pattern: /\/precios|\/pricing/i, why: 'a link to the pricing page' },
  { pattern: /\bprecios?\b|\bprices?\b|\bpricing\b/i, why: 'talk of prices' },
  { pattern: /cambiar de plan|change (your )?plan/i, why: 'an invitation to change plan' },
  { pattern: /mejora(r)? (de|tu|el) plan|sube de plan|subir de plan/i, why: 'an upsell' },
  {
    pattern: /\bupgrade\b|higher plan|plan above|planes? (por encima|superior)/i,
    why: 'an upsell',
  },
  { pattern: /ver (los )?planes|see (the )?plans/i, why: 'a door to the plans' },
  { pattern: /fundador|founder/i, why: 'the founders offer' },
  { pattern: /stripe|checkout/i, why: 'the payment provider' },
  { pattern: /\bfacturaci[oó]n\b|\bbilling\b/i, why: 'billing' },
  { pattern: /contratar|suscr[ií]bete|\bsubscribe\b|\bbuy\b|\bcomprar\b/i, why: 'a purchase verb' },
  { pattern: /suscripci[oó]n|subscription/i, why: 'the subscription itself' },
  {
    pattern:
      /(gestiona|cambia|paga)[^.]*(ordenador|web)|(managed|changed|paid)[^.]*(computer|web)/i,
    why: 'where to pay',
  },
];

/** Every string of a catalogue with its dotted key path. */
function strings(node: unknown, path: string[] = []): { key: string; text: string }[] {
  if (typeof node === 'string') return [{ key: path.join('.'), text: node }];
  if (node && typeof node === 'object') {
    return Object.entries(node as Record<string, unknown>).flatMap(([key, value]) =>
      strings(value, [...path, key]),
    );
  }
  return [];
}

describe('no sale in the copy (App Store 3.1.1, Google Play payments)', () => {
  for (const locale of LOCALES) {
    it(`${locale}: no string carries a price, another plan or a way to pay`, () => {
      const offenders = strings(CATALOGUE[locale])
        .filter(({ key }) => !(key in EXCEPTIONS))
        .flatMap(({ key, text }) =>
          BANNED.filter(({ pattern }) => pattern.test(text)).map(
            ({ why }) => `${locale}.${key} (${why}): ${text}`,
          ),
        );
      expect(offenders).toEqual([]);
    });
  }

  it('finds strings at all, because a walker that finds none always passes', () => {
    expect(strings(CATALOGUE.es).length).toBeGreaterThan(1000);
    expect(strings(CATALOGUE.en).length).toBeGreaterThan(1000);
  });

  it('every exception names a key that exists, so a stale one cannot hide a new string', () => {
    const keys = new Set(strings(CATALOGUE.es).map(({ key }) => key));
    for (const key of Object.keys(EXCEPTIONS)) expect(keys.has(key)).toBe(true);
  });
});

/**
 * And no SOURCE file leads to the pricing page or to the payment provider:
 * a link built in code (`${webBaseUrl()}/precios`) never passes through the
 * catalogue. Tests are left out — they name these addresses to forbid them.
 */
/** The code without its comments, which are where the reasons name these roads. */
function withoutComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
}

describe('no road to a purchase in the code', () => {
  const root = join(__dirname, '..', '..');
  const files: string[] = [];
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      if (name === 'node_modules' || name.startsWith('.')) continue;
      const full = join(dir, name);
      if (statSync(full).isDirectory()) walk(full);
      else if (/\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name)) files.push(full);
    }
  };
  walk(join(root, 'app'));
  walk(join(root, 'src'));

  it('reads the source tree at all', () => {
    expect(files.length).toBeGreaterThan(100);
  });

  it('builds no address to /precios, /pricing, Stripe or /v1/billing', () => {
    const offenders = files
      // The generated client lists every route of the API, billing included;
      // what this app CALLS is guarded by `operations.test.ts`.
      .filter((file) => !file.endsWith(join('src', 'api', 'schema.ts')))
      .filter((file) =>
        /['"`][^'"`\n]*(\/precios|\/pricing|stripe\.com|\/v1\/billing)/.test(
          withoutComments(readFileSync(file, 'utf8')),
        ),
      )
      .map((file) => relative(root, file));
    expect(offenders).toEqual([]);
  });
});
