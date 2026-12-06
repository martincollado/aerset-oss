// SPDX-License-Identifier: AGPL-3.0-or-later
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { CATALOGUE, copyFor, DEFAULT_LOCALE, LOCALES, type Locale } from './index';

/**
 * The THREE halves this catalogue can get wrong, and none of them raises an error
 * on its own: a key that exists in one language and not in the other, a list of
 * languages that has parted from the product's, and — since wave 82b — a key no
 * screen reads.
 *
 * That third one is §6.9 of `docs/decisiones/borrado-dossier.md`:
 * `spotSheet.deleteAction` was a sentence in two languages that nothing on the
 * phone had asked for since the sheet started confirming its deletions in two
 * steps. `tsc` cannot see it (`Record<Locale, Messages>` only makes a key that is
 * READ a compile error), `biome` cannot see it, and nothing else looked. Measured
 * on 2026-09-13: **fifteen** of 1.841 leaves, `deleteAction` among them, all
 * removed in that wave.
 */
const WEB_I18N = join(__dirname, '../../../web/src/lib/i18n/index.ts');

/** Everything that can read a sentence: the screens and the modules behind them,
 *  with this directory left out — the catalogue naming its own keys is not a
 *  reader. Tests count as readers on purpose: a sentence a test pins is a
 *  sentence somebody decided about. */
const READERS = [join(__dirname, '..'), join(__dirname, '../../app')];

function keysOf(value: unknown, prefix = ''): string[] {
  if (value === null || typeof value !== 'object') return [prefix];
  return Object.entries(value as Record<string, unknown>).flatMap(([key, inner]) =>
    keysOf(inner, prefix ? `${prefix}.${key}` : key),
  );
}

/** Every leaf of the catalogue as `[path, sentence]`, however deep it lives. */
function sentencesOf(value: unknown, prefix = ''): Array<readonly [string, string]> {
  if (typeof value === 'string') return [[prefix, value] as const];
  if (value === null || typeof value !== 'object') return [];
  return Object.entries(value as Record<string, unknown>).flatMap(([key, inner]) =>
    sentencesOf(inner, prefix ? `${prefix}.${key}` : key),
  );
}

/**
 * Source with its comments taken out, character by character and quote-aware.
 *
 * The same walker `ui/action-hierarchy.test.ts` and `nav/stack.test.ts` use, for
 * the reason that file gives: a key named in a comment — «`deleteAction` is the
 * one the sheet used to use» — would excuse itself for ever, which is the exact
 * shape of the thing being looked for.
 */
function stripComments(src: string): string {
  let out = '';
  let i = 0;
  let quote: string | null = null;
  while (i < src.length) {
    const c = src[i];
    const next = src[i + 1];
    if (quote) {
      if (c === '\\') {
        out += c + (next ?? '');
        i += 2;
        continue;
      }
      if (c === quote) quote = null;
      out += c;
      i += 1;
      continue;
    }
    if (c === '"' || c === "'" || c === '`') {
      quote = c;
      out += c;
      i += 1;
      continue;
    }
    if (c === '/' && next === '/') {
      while (i < src.length && src[i] !== '\n') i += 1;
      continue;
    }
    if (c === '/' && next === '*') {
      i += 2;
      while (i < src.length && !(src[i] === '*' && src[i + 1] === '/')) i += 1;
      i += 2;
      continue;
    }
    out += c;
    i += 1;
  }
  return out;
}

function sourceFiles(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === 'node_modules' || full === __dirname) continue;
      out.push(...sourceFiles(full));
      continue;
    }
    if (/\.tsx?$/.test(entry)) out.push(full);
  }
  return out;
}

/** Everything the phone's own sources say, read once. */
const SOURCE = READERS.flatMap(sourceFiles)
  .map((path) => stripComments(readFileSync(path, 'utf8')))
  .join('\n');

/** Every identifier that appears anywhere, which is what «somebody names this
 *  key» comes down to once the comments are gone. */
const WORDS = new Set(SOURCE.match(/[A-Za-z_$][A-Za-z0-9_$]*/g) ?? []);

/** The blocks somebody indexes with a VALUE — `copy.tabs[tab.copy]`,
 *  `words.reasons[code]`, `labels.classNote[model.eas_class]`. Their leaves are
 *  never named one by one, so the block being indexed excuses all of them. */
const INDEXED = new Set(
  [...SOURCE.matchAll(/([A-Za-z_$][A-Za-z0-9_$]*)\s*\[/g)].map((hit) => hit[1]),
);

/**
 * The leaves of a catalogue that NOTHING in the phone's sources reads.
 *
 * Three ways a leaf counts as read, and every one of them errs towards excusing:
 *
 * 1. **its own key is an identifier somebody writes.** A SUBSTRING-free word
 *    match, so a key called `open` is excused by any `open` in the tree — a
 *    guard that accuses falsely is a guard somebody silences, and what would be
 *    silenced here is the only check on 1.800 sentences.
 * 2. **its key appears verbatim in the source**, which covers the dotted ones:
 *    `words.reasons['location_areas.zones.unreachable']` is not an identifier.
 * 3. **its PARENT block is indexed with a value** (see `INDEXED`): the five Kp
 *    scales, the star ratings, the class notes and the airspace reasons are read
 *    by key and no source names `G3`.
 *
 * So it finds one thing only: a leaf whose name nobody writes, inside a block
 * somebody reads by name. That is what a dead key looks like.
 */
function deadLeaves(value: unknown, path: readonly string[] = []): string[] {
  if (typeof value !== 'object' || value === null) {
    // The path is an ARRAY and not a dotted string, because the keys themselves
    // carry dots: `reasons['location_areas.not_located']` is ONE key, and a
    // dotted path would split it into two names that do not exist.
    const key = path[path.length - 1] ?? '';
    const parent = path[path.length - 2] ?? '';
    if (WORDS.has(key) || SOURCE.includes(key)) return [];
    if (parent !== '' && INDEXED.has(parent)) return [];
    return [path.join('.')];
  }
  return Object.entries(value as Record<string, unknown>).flatMap(([key, inner]) =>
    deadLeaves(inner, [...path, key]),
  );
}

describe('the catalogue', () => {
  it('has the SAME keys in every language', () => {
    const reference = keysOf(CATALOGUE[DEFAULT_LOCALE]).sort();
    expect(reference.length).toBeGreaterThan(20);
    for (const locale of LOCALES) {
      expect({ locale, keys: keysOf(CATALOGUE[locale]).sort() }).toEqual({
        locale,
        keys: reference,
      });
    }
  });

  it('leaves no sentence empty, at whatever depth it lives', () => {
    // It walks the tree with the SAME recursion `keysOf` uses, and that is the
    // fix rather than a nicety: it used to flatten exactly one level, so every
    // nested block — the Kp block of `fly`, the three tables of `studio`, the
    // labels of `papers` — was invisible to it, and the first non-string it met
    // made it throw instead of report. A guard that stops looking is the vacuity
    // this repository keeps paying for.
    for (const locale of LOCALES) {
      const empty = sentencesOf(CATALOGUE[locale]).filter(([, text]) => !text.trim());
      expect({ locale, empty }).toEqual({ locale, empty: [] });
    }
  });

  it('serves exactly the languages the web serves', () => {
    // Read from `apps/web/src/lib/i18n/index.ts`, which is the authority: the
    // day a third language is added there, this goes red instead of the phone
    // quietly offering two.
    const source = readFileSync(WEB_I18N, 'utf8');
    const declaration = /export const LOCALES = \[([^\]]*)\] as const;/.exec(source);
    expect(declaration).not.toBeNull();
    const web = [...(declaration?.[1] ?? '').matchAll(/'([a-z-]+)'/g)].map((m) => m[1]);
    expect(web.length).toBeGreaterThan(0);
    expect([...LOCALES].sort()).toEqual([...web].sort());
  });

  it('holds no sentence that NO source file reads', () => {
    // §6.9. Read against the source language only: the other one is pinned to it
    // key for key by the first test of this file, so a dead key is dead in both.
    expect(deadLeaves(CATALOGUE[DEFAULT_LOCALE])).toEqual([]);
  });

  it('and that guard can go RED, which is what makes the empty list mean something', () => {
    // The probe is the very key wave 82b removed. Without this, «no dead keys»
    // would be indistinguishable from a walker that returns nothing — the
    // vacuity this repository has paid for more than once.
    expect(deadLeaves({ spotSheet: { deleteAction: 'Borrar' } })).toEqual([
      'spotSheet.deleteAction',
    ]);
    // …and a key inside a block somebody indexes by value is NOT accused.
    expect(deadLeaves({ tabs: { zzUnnamedTab: 'x' } })).toEqual([]);
  });

  it('falls back to the source language and never to a missing key', () => {
    expect(copyFor('de')).toBe(CATALOGUE[DEFAULT_LOCALE]);
    expect(copyFor(null)).toBe(CATALOGUE[DEFAULT_LOCALE]);
    expect(copyFor('en')).toBe(CATALOGUE.en as (typeof CATALOGUE)[Locale]);
  });
});
