// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The locale question, answered from a path and from a header.
 *
 * Issue **#226**. Run with the runner this repository already has:
 *
 *     cd apps/web && pnpm test
 *
 * ## What decides whether a module of `src/lib` can be tested here at all
 *
 * `pnpm test` is plain `node --test`, so **the `@/` alias does not resolve**:
 * a module that imports `@/lib/anything` cannot be executed by this runner, and
 * that is exactly what the three files already here have in common
 * (`hosts.ts`, `citations.ts`, `internal-path.ts` import nothing of ours) and
 * what `lib/i18n/index.ts` has too — it imports NOTHING, which is what makes it
 * shareable, cheap and executable on its own.
 *
 * That is also why `suggestedLocale` was put in that module rather than next to
 * the database code that calls it: everything in `account-language.ts` needs a
 * connection to mean anything, and a header parser needs a string. Testability
 * is not the only argument — it is the same question that module already
 * answers twice, «which locale is this?» — but it is the one that made the
 * difference.
 *
 * ## What is worth testing here and what is not
 *
 * `localizedPath` and `localeFromPath` are pinned because they decide URLs, and
 * a URL that changes is an outage the product causes itself (#101).
 * `suggestedLocale` is pinned because it is the only piece of real parsing in
 * the whole locale layer: the header is a RANKED list written by somebody
 * else's browser, and reading it wrong hands a person the language of their
 * operating system instead of the one they asked for.
 *
 * ## And since wave 81, the two answers that MOVE somebody
 *
 * `localeTargetFor` is what the middleware redirects on and `localeOfferFor` is
 * what a layout paints a band from, and the whole of rule A6 is that those are two
 * different questions: a CHOICE may redirect and a HEADER may only offer. They are
 * pure here so both can be fired without a server — and so the sharpest case of
 * each is pinned, which in both is the same one: **a page that does not exist in
 * the other language must produce neither a redirect nor an offer**, or the product
 * either ping-pongs somebody between two addresses or invites them to press
 * something that lands them back where they started.
 */

import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';

import {
  answersIn,
  askedLocale,
  chosenLocale,
  chromeLocaleFor,
  DEFAULT_LOCALE,
  isLocale,
  LOCALE_NAMES,
  LOCALES,
  localeFromPath,
  localeOfferFor,
  localeTargetFor,
  localizedPath,
  offeredLocale,
  suggestedLocale,
} from './index.ts';

describe('the vocabulary', () => {
  test('the default locale is one we serve', () => {
    assert.ok(LOCALES.includes(DEFAULT_LOCALE));
  });

  test('every locale calls itself something', () => {
    // A picker with an empty option is a picker somebody cannot use, and it is
    // the shape a language added without its endonym would take.
    for (const code of LOCALES) assert.ok(LOCALE_NAMES[code].trim().length > 0);
  });

  test('a two-letter word is not a locale just because it is two letters', () => {
    assert.ok(isLocale('es'));
    assert.equal(isLocale('de'), false);
    assert.equal(isLocale('ES'), false, 'the codes are lowercase and compared exactly');
  });
});

describe('the locale of a path', () => {
  test('Spanish has no prefix, so anything unprefixed is Spanish', () => {
    for (const path of ['/', '/precios', '/extension', '/studio/ajustes', '/p/agl-films']) {
      assert.equal(localeFromPath(path), 'es');
    }
  });

  test('a prefix we serve is the locale', () => {
    assert.equal(localeFromPath('/en/extension'), 'en');
    assert.equal(localeFromPath('/en'), 'en');
  });

  test('a prefix we do NOT serve is not read as one', () => {
    // `/de/...` is a 404 today, and it must not become «German» just because it
    // is shaped like a locale: the chrome would go looking for a catalogue that
    // does not exist.
    assert.equal(localeFromPath('/de/precios'), 'es');
    // And a real page whose first segment happens to be two letters.
    assert.equal(localeFromPath('/u/ana'), 'es');
  });

  test('the Spanish prefix is not a thing either', () => {
    // `prefixDefaultLocale: false` means `/es/precios` is a 404, not a synonym.
    assert.equal(localeFromPath('/es/precios'), 'es');
  });
});

describe('the same page in another locale', () => {
  test('to Spanish is to strip the prefix', () => {
    assert.equal(localizedPath('es', '/en/extension'), '/extension');
    assert.equal(localizedPath('es', '/extension'), '/extension');
    assert.equal(localizedPath('es', '/en'), '/');
  });

  test('to another locale is to add it', () => {
    assert.equal(localizedPath('en', '/extension'), '/en/extension');
    assert.equal(localizedPath('en', '/'), '/en');
    assert.equal(localizedPath('en', '/en/extension'), '/en/extension');
  });

  test('it never returns a protocol-relative path', () => {
    // A value starting with `//` is another ORIGIN once it reaches an `href`,
    // which is why this is built by segments and never with `new URL`.
    for (const code of LOCALES) {
      for (const path of ['/', '/extension', '/en/extension', '']) {
        assert.equal(localizedPath(code, path).startsWith('//'), false);
      }
    }
  });
});

describe('what an Accept-Language header asks for', () => {
  test('nothing to honour answers null, and null means «write nothing»', () => {
    // The column stays NULL, which is «nobody has chosen» — true, and not the
    // same as having chosen Spanish.
    assert.equal(suggestedLocale(null), null);
    assert.equal(suggestedLocale(''), null);
    assert.equal(suggestedLocale('de-DE,de;q=0.9'), null);
    assert.equal(suggestedLocale('*'), null, 'a wildcard is not a request for a language');
  });

  test('the region is dropped: we serve one English and one Spanish', () => {
    assert.equal(suggestedLocale('en-GB'), 'en');
    assert.equal(suggestedLocale('en-US,en;q=0.9'), 'en');
    assert.equal(suggestedLocale('es-419'), 'es');
  });

  test('THE RANKING DECIDES, and this is the whole reason it is parsed', () => {
    // A browser set to German with English as a fallback, on a machine whose OS
    // is Spanish. Taking the first entry we recognise would answer Spanish;
    // what the person asked for is English.
    assert.equal(suggestedLocale('de-DE,de;q=0.9,en;q=0.8,es;q=0.5'), 'en');
    // And the other way round, to prove it is not just «the last one».
    assert.equal(suggestedLocale('de;q=0.9,es;q=0.8,en;q=0.5'), 'es');
  });

  test('a missing q is 1, which is what the header means', () => {
    assert.equal(suggestedLocale('es,en;q=0.9'), 'es');
    assert.equal(suggestedLocale('en,es;q=0.9'), 'en');
  });

  test('q=0 is a REFUSAL and is not honoured', () => {
    assert.equal(suggestedLocale('en;q=0'), null);
    assert.equal(suggestedLocale('en;q=0,es;q=0.5'), 'es');
  });

  test('equal weights keep the order the header wrote them in', () => {
    assert.equal(suggestedLocale('en;q=0.5,es;q=0.5'), 'en');
    assert.equal(suggestedLocale('es;q=0.5,en;q=0.5'), 'es');
  });

  test('rubbish answers null instead of throwing', () => {
    // This value comes from outside and is read inside the hook that creates an
    // account. Its worst case has to be «we did not guess».
    for (const header of [';;;', 'en;q=', 'en;q=abc', ',,,', '   ', 'q=1']) {
      assert.doesNotThrow(() => suggestedLocale(header));
    }
    assert.equal(suggestedLocale('en;q=abc'), null, 'an unreadable weight is not a preference');
  });
});

describe('answersIn — the server said which language it answered in', () => {
  // The rule this pins is not about strings: the two public forms paint a
  // consent sentence the server hands them and the row FREEZES it, so a locale
  // that goes out and is not honoured would record consent to a text the person
  // could not read, with nothing going red. See the function's own header.

  test('the language asked for is the language answered', () => {
    assert.equal(answersIn('en', 'en'), true);
    assert.equal(answersIn('es', 'es'), true);
  });

  test('ANOTHER language is a no, which is the whole point', () => {
    // This is the shape of the failure: the server folds an unknown locale to
    // Spanish in silence (`route_locale`), so the English page has to notice.
    assert.equal(answersIn('es', 'en'), false);
    assert.equal(answersIn('en', 'es'), false);
  });

  test('SILENCE is a yes only for the default locale', () => {
    // Spanish is what these endpoints have answered since #155, so an answer
    // with no locale in it is a Spanish answer — which is what keeps the
    // Spanish pages byte for byte what they were while the cable is being laid.
    for (const nothing of [undefined, null, '']) {
      assert.equal(answersIn(nothing, DEFAULT_LOCALE), true);
      assert.equal(answersIn(nothing, 'en'), false, 'silence may not pass for English');
    }
  });

  test('a locale we do not serve is not an answer either', () => {
    // It cannot arrive from our own API, but this value crosses a wire and the
    // page must not paint a sentence on the strength of it.
    assert.equal(answersIn('de', 'en'), false);
    assert.equal(answersIn('EN', 'en'), false, 'the comparison is exact, not lenient');
  });
});

describe('a choice, read off the cookie', () => {
  test('a locale we serve is a choice', () => {
    assert.equal(chosenLocale('en'), 'en');
  });

  test('nothing, or something we do not serve, is NOT a choice', () => {
    // `null` and not the default, and the difference is what the offer band lives
    // on: «nobody has chosen» has to stay tellable from «chose Spanish», because
    // the first is what raises a band and the second is what silences it.
    assert.equal(chosenLocale(undefined), null);
    assert.equal(chosenLocale(null), null);
    assert.equal(chosenLocale(''), null);
    assert.equal(chosenLocale('de'), null);
    assert.equal(chosenLocale('en-GB'), null);
  });
});

describe('where a CHOICE sends somebody', () => {
  test('a translated page in the other language is a redirect', () => {
    assert.equal(localeTargetFor('en', '/precios'), '/en/precios');
    assert.equal(localeTargetFor('es', '/en/precios'), '/precios');
  });

  test('the home page of each language, which has no path to keep', () => {
    assert.equal(localeTargetFor('en', '/'), '/en');
    assert.equal(localeTargetFor('es', '/en'), '/');
  });

  test('the page already being served is NOT a redirect', () => {
    // `null` and never the same address: a middleware that answered a 302 to
    // where the request already is would be an infinite loop.
    assert.equal(localeTargetFor('en', '/en/precios'), null);
    assert.equal(localeTargetFor('es', '/precios'), null);
  });

  test('a page that does NOT exist in the chosen language is left alone', () => {
    // `/blog` is a DECISION with a review date (the exclusions table of #226) and
    // `/legal/*` is one too. Redirecting there would be a 404 chosen on somebody's
    // behalf, which is worse than reading a page in the other language.
    assert.equal(localeTargetFor('en', '/blog'), null);
    assert.equal(localeTargetFor('en', '/legal/privacidad'), null);
    assert.equal(localeTargetFor('en', '/u/alguien'), null);
  });
});

describe('the language an endpoint is asked to answer in', () => {
  test('a language we serve is honoured, anything else is the default', () => {
    assert.equal(askedLocale('en'), 'en');
    assert.equal(askedLocale('es'), 'es');
    assert.equal(askedLocale('de'), DEFAULT_LOCALE);
    assert.equal(askedLocale('EN'), DEFAULT_LOCALE);
    assert.equal(askedLocale(''), DEFAULT_LOCALE);
    assert.equal(askedLocale(null), DEFAULT_LOCALE);
    assert.equal(askedLocale(undefined), DEFAULT_LOCALE);
  });
});

describe('what is OFFERED, and never redirected to', () => {
  test('a header asking for a language we serve, on a page that exists in it', () => {
    assert.deepEqual(localeOfferFor('en-GB,en;q=0.9', '/precios'), {
      locale: 'en',
      href: '/en/precios',
    });
    assert.deepEqual(localeOfferFor('es-ES,es;q=0.9', '/en/precios'), {
      locale: 'es',
      href: '/precios',
    });
  });

  test('nothing to offer when the page is already in that language', () => {
    assert.equal(localeOfferFor('en', '/en/precios'), null);
    assert.equal(localeOfferFor('es-ES', '/precios'), null);
  });

  test('nothing to offer when we cannot honour the header at all', () => {
    // A German speaker gets no band, and gets no redirect either: this is the
    // whole of A6 — what we do not serve we do not pretend to.
    assert.equal(localeOfferFor('de-DE,de;q=0.9', '/precios'), null);
    assert.equal(localeOfferFor(null, '/precios'), null);
    assert.equal(localeOfferFor('*', '/precios'), null);
  });

  test('NOTHING to offer on a page with no translation, however the header reads', () => {
    // The case that makes the band honest. Without it, every untranslated page
    // would invite an English reader to press something that lands them exactly
    // where they are.
    assert.equal(localeOfferFor('en-GB,en;q=0.9', '/blog'), null);
    assert.equal(localeOfferFor('en', '/legal/cookies'), null);
  });

  test('the offer answers a LANGUAGE and the choice answers an ADDRESS', () => {
    // Not a tautology: it is why the two cannot be confused at a call site. A
    // header can only ever produce something to put in a band.
    assert.equal(offeredLocale('en-GB,en;q=0.9', 'es'), 'en');
    assert.equal(offeredLocale('en', 'en'), null);
    assert.equal(offeredLocale('de', 'es'), null);
  });
});

describe('the chrome of a page that exists only in Spanish', () => {
  test('follows an English choice, and says the body does not', () => {
    for (const path of ['/blog', '/blog/algo', '/normativa', '/normativa/aesa-operator']) {
      assert.deepEqual(chromeLocaleFor(path, 'en'), { locale: 'en', spanishOnly: true }, path);
    }
    for (const path of ['/legal/aviso', '/legal/cookies', '/extension/privacidad']) {
      assert.deepEqual(chromeLocaleFor(path, 'en'), { locale: 'en', spanishOnly: true }, path);
    }
  });

  test('is unchanged with no choice, or the choice already being Spanish', () => {
    // `Accept-Language` never reaches this function: it takes a CHOICE, and the
    // layout reads it from the `ae_lang` cookie only (rule A6).
    assert.deepEqual(chromeLocaleFor('/blog', null), { locale: 'es', spanishOnly: false });
    assert.deepEqual(chromeLocaleFor('/blog', 'es'), { locale: 'es', spanishOnly: false });
  });

  test('a page with an English twin is not "only in Spanish"', () => {
    // The middleware sends an English chooser to the twin; if this is ever
    // reached anyway the chrome must not be half-translated.
    assert.deepEqual(chromeLocaleFor('/precios', 'en'), { locale: 'es', spanishOnly: false });
    assert.deepEqual(chromeLocaleFor('/', 'en'), { locale: 'es', spanishOnly: false });
  });

  test('an English-path page is never this feature', () => {
    assert.deepEqual(chromeLocaleFor('/en/precios', 'es'), { locale: 'en', spanishOnly: false });
    assert.deepEqual(chromeLocaleFor('/en/precios', 'en'), { locale: 'en', spanishOnly: false });
  });

  test('the community profiles keep their own chrome, on purpose', () => {
    assert.deepEqual(chromeLocaleFor('/u/alguien', 'en'), { locale: 'es', spanishOnly: false });
  });
});
