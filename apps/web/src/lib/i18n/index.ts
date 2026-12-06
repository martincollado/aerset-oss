// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The locale skeleton of issue #226 — routing, and where a message comes from.
 *
 * ## What this is, and what it deliberately is NOT
 *
 * It is the PROOF that the architecture holds, over exactly one marketing page
 * (`/extension`). It is not the migration: 3.148 Spanish strings still live
 * inline in `apps/web/src`, and moving them is the phased work the dossier
 * costs out (`docs/decisiones/i18n-dossier.md`).
 *
 * ## Spanish has NO prefix, and that is the load-bearing decision
 *
 * `astro.config.ts` declares `defaultLocale: 'es'` with
 * `routing.prefixDefaultLocale: false`, so `/precios` is still `/precios` and
 * every link, every bookmark and every indexed URL survives untouched. A
 * migration that renamed the live URLs would be an outage the product caused
 * itself, which is the argument issue #101 already wrote down for the slug.
 *
 * ## Why a catalogue of our own and not a library
 *
 * Three properties this file buys that a runtime i18n library does not:
 *
 * 1. **A missing translation is a BUILD error, not a fallback at runtime.**
 *    `Messages` is an interface and `CATALOGUE` is a `Record<Locale, Messages>`,
 *    so `astro check` refuses a locale that is short a key. A library that
 *    loads JSON at runtime can only answer with the key name or with the
 *    default language, on the page, in front of somebody.
 * 2. **No dependency.** The two webs already avoid them, and here the whole
 *    mechanism is an object lookup.
 * 3. **It composes with `astro:env`.** Nothing has to be fetched or
 *    initialised, so a message is available in the frontmatter of a page the
 *    same way a constant is.
 *
 * ## The frontier this file does NOT cross
 *
 * The locale of a MARKETING page comes from the address (SEO); the locale of
 * the studio and of a mail comes from the PERSON. This module only answers the
 * first question, and it still holds no account preference — that lives in
 * `@/lib/account-language`, next to `organizaciones.ts` and `miembros.ts`,
 * because it is a WRITE into a Better Auth table and this family of files is
 * where those live. What crosses back is the vocabulary and nothing else:
 * `LOCALES` is the authority, and `account-language.ts`, `aerset_domain
 * .language` and the `CHECK` of migration 0096 are its three readers.
 *
 * That the two questions are two mechanisms is the answer and not a compromise:
 * a public address has to carry the language inside it so a third party can link
 * it, and a session must NOT, or every studio screen gains one URL per language
 * with nobody looking for it — and, as the dossier measured, keeping `/studio`
 * out of the prefix is also what stops the session gate and the CSP being chosen
 * by a path prefix that recognises no locale.
 */

/** Every locale the site can serve. Spanish is the source language. */
export const LOCALES = ['es', 'en'] as const;

export type Locale = (typeof LOCALES)[number];

/**
 * The language the product is written in. Its pages carry NO prefix, which is
 * what keeps every existing URL working.
 */
export const DEFAULT_LOCALE: Locale = 'es';

/**
 * Locales whose copy is a courtesy translation and has not been reviewed by a
 * native speaker or by the owner.
 *
 * It is served with a visible marker rather than hidden behind a flag: a draft
 * nobody can look at is a draft nobody corrects. The same reasoning as the
 * Sanity draft banner — what is visible must be RENDERED as a draft, or a
 * reviewer approves text believing it is already live.
 *
 * **EMPTY since 2026-09-22, and that is the owner's decision, not an oversight**:
 * «de cara a prod… no podemos tener english draft, ya tiene que estar todo
 * perfecto en cuanto a idiomas». English left the list after a full review of
 * `en.ts` against `es.ts`, key by key. The list stays — a third language starts
 * here — and `test_i18n_skeleton.py` pins who took English out and when.
 */
export const DRAFT_LOCALES: readonly Locale[] = [];

export function isDraftLocale(locale: Locale): boolean {
  return DRAFT_LOCALES.includes(locale);
}

/**
 * What each language calls ITSELF.
 *
 * Endonyms, and never «Inglés» / «Spanish»: a language picker is the one place
 * in a product where the names do not follow the language of the page, because
 * whoever needs it is by definition somebody who cannot read the current one.
 * Somebody looking for English finds «English» and not a Spanish word for it.
 *
 * It lives here and NOT in the message catalogue for the reason written in
 * `messages.ts`: a value that is identical in every locale, duplicated per
 * locale, is a value that drifts per locale.
 */
export const LOCALE_NAMES: Record<Locale, string> = {
  es: 'Español',
  en: 'English',
};

/** Type guard, so a path segment can never widen into a `Locale` by accident. */
export function isLocale(value: string): value is Locale {
  return (LOCALES as readonly string[]).includes(value);
}

/**
 * The locale a request is being served in, read from the FIRST path segment.
 *
 * Astro's own `Astro.currentLocale` answers this too, and it is not used here
 * on purpose: it is `undefined` outside an i18n-routed page, so a component
 * shared with a page that has not been migrated yet would silently lose its
 * language. Reading the segment gives the same answer everywhere and can be
 * unit-tested without a request.
 */
export function localeFromPath(pathname: string): Locale {
  const first = pathname.split('/').filter(Boolean)[0] ?? '';
  return isLocale(first) && first !== DEFAULT_LOCALE ? first : DEFAULT_LOCALE;
}

/**
 * The same page in another locale.
 *
 * Built by assigning path segments and never with `new URL(path, base)`: a
 * path starting with `//` is protocol-relative, and this value ends up in an
 * `<a href>` and in `<link rel="alternate">`. Same rule as
 * `middleware.ts::platformUrlFor`.
 */
export function localizedPath(locale: Locale, pathname: string): string {
  const stripped = pathname.replace(/^\/(?:[a-z]{2})(?=\/|$)/, (match) =>
    isLocale(match.slice(1)) ? '' : match,
  );
  const clean = stripped === '' ? '/' : stripped;
  return locale === DEFAULT_LOCALE ? clean : `/${locale}${clean === '/' ? '' : clean}`;
}

/**
 * The paths that EXIST in a locale other than the default, as a set.
 *
 * ## Why a list and not just `localizedPath` on every link
 *
 * Because the migration is phased, and a navigation that prefixed everything
 * would hand an English reader `/en/producto`, which is a 404. The foundations
 * wave wrote that the fix «is one `localizedPath` call, not a list» — and that
 * is true the day every page is translated, which is exactly when this constant
 * becomes empty of decisions and can go. Until then the honest options are a
 * 404, a link that silently drops the reader into Spanish, or this: a link that
 * stays English where an English page exists and falls back to the Spanish page
 * where it does not, which is what already happens today anyway.
 *
 * ## It is a `Record<Exclude<Locale, 'es'>, …>` and that is the guard
 *
 * A language added to `LOCALES` with no entry here does not compile. A `Partial`
 * would mean the third language shipped with a navigation that never links to
 * its own pages — working, indexable, and pointing everywhere but at itself.
 *
 * ## What is NOT here
 *
 * The addresses themselves: those live in `lib/constants.ts`, once. This holds
 * the paths as that file writes them, so a page whose address moves stops
 * matching and falls back to Spanish rather than pointing at a 404 — the same
 * direction of failure as everything else in this module.
 */
export const TRANSLATED_PATHS: Record<Exclude<Locale, 'es'>, readonly string[]> = {
  // The two access pages joined the four marketing ones in the third batch of
  // the pages phase. They are the reason this list is read by the chrome and
  // not only by the pages: the navbar's «Sign in» and two footer links were
  // pointing at the Spanish sign-in from every English page.
  en: [
    '/',
    '/producto',
    '/extension',
    '/precios',
    '/login',
    '/signup',
    // The two public forms and the two second rounds, from the batch that
    // followed the owner signing an English consent sentence (2026-08-21).
    // `/lista-de-espera` is the one that closes the English funnel while the
    // beta is closed — and since the 49c review, every sign-up CTA reaches it
    // through `pathIn`, so an English page lands on `/en/lista-de-espera` and
    // its SIGNED consent. It used to land on the Spanish form (finding F1).
    '/lista-de-espera',
    '/lista-de-espera/baja',
    // The confirmation joined them the same day, on the owner's OTHER ruling:
    // it is served in English with the Van Westendorp study of #176 left in
    // Spanish and labelled, because those seventeen strings are a research
    // instrument crossed word for word against the domain and against migration
    // 0073, and translating an instrument changes what it measures. So what is
    // translated here is the page and not the study — the reason it was out of
    // this list until that ruling, and the reason it is in it now.
    //
    // This entry has a THIRD copy, and it does not live in this tree:
    // `aerset_domain/public_links.py` decides whether the confirmation link of
    // a mail may carry a prefix, and `test_public_link_paths.py` crosses the two
    // in both directions and against `pages/en/`. The three move together or the
    // cross goes red.
    '/lista-de-espera/confirmar',
    '/contacto',
    '/contacto/validar',
    // The notice mail's unsubscribe (issue #262). It is the first address in
    // this list that is reached by somebody who HAS an account, and it is here
    // for the same reason the other three are: a mail composes it, in the
    // reader's language, and `aerset_domain.public_links` is crossed against
    // this list in both directions.
    '/avisos/baja',
  ],
};

/**
 * A link's address, in the locale of the page that is painting it.
 *
 * Falls back to the default locale's address when the target has not been
 * translated, which is a link to a Spanish page and not a broken one.
 */
export function pathIn(locale: Locale, pathname: string): string {
  // Widened to read, never to WRITE: the declaration above stays
  // `Record<Exclude<Locale, 'es'>, …>` so a new language cannot be added without
  // its list. What this cast buys is only that the default locale — which has no
  // entry, because its pages are the unprefixed ones — can be looked up without
  // a branch that TypeScript cannot narrow through a `Locale`-typed constant.
  const translated = (TRANSLATED_PATHS as Partial<Record<Locale, readonly string[]>>)[locale];
  return translated?.includes(pathname) ? localizedPath(locale, pathname) : pathname;
}

/**
 * Is an answer from the server written in the language we asked it for?
 *
 * ## Why this exists at all, and why it is HERE
 *
 * The two public forms paint a consent sentence the server hands them and the
 * database then FREEZES it with the row (`consent_text`, migrations 0067 and
 * 0085). So those pages ask for the policy in the language of their route — and
 * a locale that goes out and is not honoured is invisible: the endpoint answers
 * 200 with the Spanish sentence, the English page paints it, and the row records
 * consent to a text the person could not read. Nothing goes red anywhere. That
 * is the frontier appendix E2 found, seen from the client's side.
 *
 * The server folds an unknown locale to Spanish **in silence**, deliberately
 * (`aerset_domain.language.route_locale`: what arrives there is
 * attacker-controllable and logging it at ERROR would be a knob for filling the
 * log). This is the other half of that decision: silence is right on the server
 * and would be wrong on the page, so the page checks.
 *
 * It lives in this module, which **imports nothing**, for the reason its header
 * gives: that is what makes it executable by `pnpm test` — plain `node --test`,
 * where the `@/` alias does not resolve. It takes the locale STRING and not the
 * policy object for the same reason: a shape from `lib/public-policy.ts` would
 * drag an import in with it.
 *
 * ## The default locale is the one case where SILENCE is a yes
 *
 * Not a courtesy: Spanish is what these endpoints have answered since #155, so
 * an answer with no locale in it is a Spanish answer, and treating it as one is
 * what keeps the Spanish pages byte for byte what they were. Any other language
 * has to say so out loud — silence there means the request reached something
 * that does not know about languages.
 */
export function answersIn(served: string | null | undefined, want: Locale): boolean {
  if (served === undefined || served === null || served === '') return want === DEFAULT_LOCALE;
  return served === want;
}

/**
 * WHERE A PERSON'S OWN CHOICE IS KEPT, on the public web (wave 81).
 *
 * ## Why a cookie at all, when the language is already in the URL
 *
 * Because the URL answers «what language is THIS page in» and cannot answer «what
 * language does this person read». Somebody who lands on `/precios`, presses
 * «English» and comes back tomorrow through a Spanish link, a bookmark or a
 * search result would be served Spanish again, for ever, and would have to press
 * it every time. The address stays the authority on what a page IS — that is what
 * keeps it indexable and linkable — and this is the authority on where somebody
 * gets SENT when both versions exist.
 *
 * ## And it is the CHOICE, which is what makes redirecting on it legitimate
 *
 * Rule A6 of the dossier stands and this does not dent it: **`Accept-Language`
 * may never choose an address.** That header says how somebody configured a
 * browser years ago, so acting on it stops a German speaker in Spain from reading
 * the Spanish page even when they want to — and it is a recognised SEO mistake
 * besides (§2.5). A cookie is the opposite kind of fact: it exists only because
 * somebody pressed something. So the header OFFERS (`localeOfferFor` below) and
 * the choice REDIRECTS (`localeTargetFor`), and the two mechanisms are kept in
 * files that cannot be confused for one another — the middleware reads the cookie
 * and never the header, which is what `test_account_language_web.py` sweeps for.
 *
 * `SameSite=Lax` because that is what survives arriving from a search engine or
 * from the OAuth return, which is exactly when it has to be read. A year, because
 * a reading language is not a session. Not `httpOnly` for no reason: what reads it
 * is the server, so it is written `httpOnly` — nothing in the browser needs it,
 * and the one way to set it is the endpoint that also navigates.
 *
 * **It is not the account preference and must not grow into it.** For anybody
 * signed in, `user."preferredLanguage"` (migration 0096) is what governs the
 * studio and the mails; this governs only which of two public addresses somebody
 * lands on. Two facts, two stores, and the studio never reads this one — which is
 * also why its name is not `locale`: a cookie called that would be read as the
 * answer to a question it cannot answer.
 *
 * `ae_lang` since 2026-10-02; the name before the rename stopped being read on
 * 2026-11-02.
 */
export const LOCALE_COOKIE = 'ae_lang';

/** A year. A reading language outlives any session anybody has here. */
export const LOCALE_COOKIE_DAYS = 365;

/**
 * The choice this request carries, if it carries one we serve.
 *
 * Fails to `null` and never to the default: «nobody has chosen» has to stay
 * tellable from «chose Spanish», because the first is what the offer band exists
 * for and the second is what silences it.
 */
export function chosenLocale(value: string | null | undefined): Locale | null {
  return value !== undefined && value !== null && isLocale(value) ? value : null;
}

/**
 * The language a CLIENT asked an endpoint to answer in (`?locale=`), narrowed.
 *
 * For the JSON proxies outside `/studio` (`/api/geocode`, `/api/lugares`,
 * `/api/zonas`), where `locals.session` is empty and the island already knows its
 * language. It answers a `Locale` and never `null`: an endpoint has to say
 * SOMETHING, and what it falls back to is the default — the direction every
 * language lookup in this module fails in. Narrowing, rather than forwarding the
 * raw value, is also what keeps anything it feeds into (a `Cache-Control`, a URL)
 * bounded to the languages we serve.
 */
export function askedLocale(value: string | null | undefined): Locale {
  return value !== undefined && value !== null && isLocale(value) ? value : DEFAULT_LOCALE;
}

/**
 * The address a CHOICE sends this request to, or `null` to leave it alone.
 *
 * Pure, and that is what makes it checkable without a server: the middleware owns
 * the list of paths this may not touch and this owns the arithmetic.
 *
 * `null` in the two cases that matter and they are different: the page is already
 * in the chosen language, or **it does not exist in it** — `pathIn` answers the
 * unprefixed address for anything outside `TRANSLATED_PATHS`, so an English
 * reader on `/blog` is left exactly where they are instead of being bounced to a
 * 404 or, worse, ping-ponged between two addresses.
 */
export function localeTargetFor(chosen: Locale, pathname: string): string | null {
  const target = pathIn(chosen, localizedPath(DEFAULT_LOCALE, pathname));
  return target === pathname ? null : target;
}

/**
 * The locale to OFFER, given what the browser asked for. Never an address.
 *
 * The distinction from `localeTargetFor` is the whole of rule A6: this returns a
 * language to put in a band, and the caller cannot mistake it for somewhere to
 * send anybody, because it answers a locale and not a path.
 */
export function offeredLocale(header: string | null | undefined, current: Locale): Locale | null {
  const wanted = suggestedLocale(header);
  return wanted === null || wanted === current ? null : wanted;
}

/**
 * The offer for a MARKETING page: a language and the address it lives at.
 *
 * `null` unless all three hold — the browser asked for a language we serve, it is
 * not the one being served, and **this page exists in it**. That last one is what
 * stops the band from being an offer to go nowhere: without it, every Spanish page
 * with no translation would invite an English reader to press something that
 * lands them back on the Spanish page.
 */
export function localeOfferFor(
  header: string | null | undefined,
  pathname: string,
): { locale: Locale; href: string } | null {
  const current = localeFromPath(pathname);
  const wanted = offeredLocale(header, current);
  if (wanted === null) return null;
  const href = pathIn(wanted, localizedPath(DEFAULT_LOCALE, pathname));
  return href === pathname ? null : { locale: wanted, href };
}

/**
 * The pages that exist in Spanish only and still wear the reader's chrome
 * (owner decision, 2026-10-31).
 *
 * The blog, the regulation pages, the five legal pages and the extension's
 * privacy page are served in Spanish and nowhere else, and for the first of them
 * a reader who had CHOSEN English met a Spanish navbar, banner and footer. The
 * decision: the chrome follows the choice, plus one line saying the body does
 * not. **No `/en/normativa` and no translated body come with it** — the
 * frontier of `test_i18n_frontier.py` is about what the product affirms, and a
 * page of regulation is exactly that.
 *
 * ## It is DERIVED from `TRANSLATED_PATHS`, and the exceptions are named
 *
 * A page is Spanish-only when it has no entry there, so a page that gains its
 * English twin stops being listed without anybody remembering to. What is NOT
 * derived is the short list below, and each entry carries its reason:
 *
 *  - `/u/` — the community's public profiles. The audit filed them as settled
 *    (`pages/en/u/` does not exist by a MEASURE that expires on its own, and
 *    `middleware.ts::NEVER_MOVED_BY_CHOICE` fences them for the same reason), and
 *    "this page is only in Spanish" would be false of a page whose body is
 *    whatever its author wrote.
 */
export const KEEPS_ITS_OWN_CHROME: readonly string[] = ['/u/'];

/**
 * What a Spanish-path page paints its chrome in, given the choice the request
 * carries (the `ae_lang` cookie, never `Accept-Language`).
 *
 * `spanishOnly` is true exactly when the chrome and the body differ because the
 * body has no translation, which is when the layout owes the reader the one
 * line. Otherwise the answer is the page's own locale, as it has always been:
 * a translated page in the chosen language is already served at its prefixed
 * address by the middleware, and a page in the other language than the choice
 * that DOES have a twin is left alone here rather than half-translated.
 */
export function chromeLocaleFor(
  pathname: string,
  chosen: Locale | null,
): { locale: Locale; spanishOnly: boolean } {
  const page = localeFromPath(pathname);
  if (chosen === null || chosen === page) return { locale: page, spanishOnly: false };
  if (KEEPS_ITS_OWN_CHROME.some((prefix) => pathname.startsWith(prefix))) {
    return { locale: page, spanishOnly: false };
  }
  // Only a page in the DEFAULT locale can be "only in Spanish". An English-path
  // page whose choice is Spanish is the opposite case and is not this feature.
  if (page !== DEFAULT_LOCALE) return { locale: page, spanishOnly: false };
  const exists = pathIn(chosen, localizedPath(DEFAULT_LOCALE, pathname)) !== pathname;
  return exists ? { locale: page, spanishOnly: false } : { locale: chosen, spanishOnly: true };
}

/**
 * The locale an `Accept-Language` header asks for, **if we serve it**.
 *
 * `null` means «nothing we can honour», and the caller writes nothing at all —
 * which leaves the column NULL, i.e. «nobody has chosen», which is true. Filling
 * it with Spanish would record a choice the person never made and would make
 * «has this account been asked?» unanswerable afterwards.
 *
 * Parsed rather than pattern-matched because the header is a ranked list
 * (`de-DE,de;q=0.9,en;q=0.8`) and taking the first entry would hand somebody the
 * language of their operating system over the one they asked for. Only the
 * PRIMARY subtag is compared: `en-GB` and `en-US` are both `en` to us, and a
 * product that serves one English has no business telling them apart.
 *
 * Anything malformed answers `null`. This value comes from outside and its
 * worst case has to be «we did not guess», never an exception inside the hook
 * that creates an account.
 */
export function suggestedLocale(header: string | null | undefined): Locale | null {
  if (!header) return null;
  const ranked = header
    .split(',')
    .map((part) => {
      const [tag, ...params] = part.trim().split(';');
      const q = params
        .map((p) => p.trim())
        .find((p) => p.startsWith('q='))
        ?.slice(2);
      const weight = q === undefined ? 1 : Number.parseFloat(q);
      return { tag: tag.trim().toLowerCase(), weight: Number.isFinite(weight) ? weight : 0 };
    })
    .filter((entry) => entry.tag !== '' && entry.weight > 0)
    // Stable by construction: `sort` in V8 is stable, so equal weights keep the
    // order the header wrote them in, which is what the header means.
    .sort((a, b) => b.weight - a.weight);

  for (const { tag } of ranked) {
    // `*` means «anything», which is not a request for a language.
    if (tag === '*') continue;
    const primary = tag.split('-')[0];
    if (isLocale(primary)) return primary;
  }
  return null;
}
