// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The message catalogue of the skeleton (issue #226), and its SHAPE.
 *
 * ## The interface is the guard, and that is the whole point of doing it in
 * TypeScript instead of in JSON
 *
 * `CATALOGUE` is a `Record<Locale, Messages>`, so a locale that is short a key
 * does not compile and `pnpm run check` says which key and which locale. A
 * runtime library reading JSON cannot do that: the earliest it can notice is
 * while rendering, in front of somebody, and its only answers are the key name
 * or a silent fall back to the source language. This repository has paid for
 * "degrades in silence" enough times to want the loud version.
 *
 * ## Why the copy is SPLIT the way it is
 *
 * A message is a whole sentence whenever it can be. It is split only where the
 * markup genuinely interrupts it — an accent `<span>` inside the headline, a
 * link inside a paragraph — and then the halves are named for their POSITION
 * (`connectBefore` / `connectLinkLabel` / `connectAfter`), because a translator
 * who receives three fragments needs to know how they join. Splitting a
 * sentence per word is how a translation ends up with Spanish word order in
 * another language.
 *
 * ## HOW A PAGE IS ADDED — the four steps, and none of them is optional
 *
 * The catalogue is shaped as `Messages extends Pages` precisely so this is
 * mechanical rather than a convention somebody remembers:
 *
 *   1. Write a `<Page>Messages` interface here, one field per SENTENCE. Split
 *      only where the markup interrupts the sentence, and name the halves by
 *      POSITION (`…Before` / `…LinkLabel` / `…After`).
 *   2. Add ONE line to `Pages`. That is what makes the key part of `PageKey`,
 *      so nothing else has to be told the page exists.
 *   3. Add the block to `es.ts` — copied from the live page WITHOUT editing a
 *      word — and to every other locale file. **Until every locale has it, the
 *      project does not compile**: `CATALOGUE` is a `Record<Locale, Messages>`
 *      and `pnpm run check` names the key and the language.
 *   4. Make the page read it with `copyFor(locale, '<page>')` and delete its
 *      inline copy. A second route of four lines under `pages/<locale>/` is the
 *      whole of serving it in another language.
 *
 * What must NOT be done at step 3 is improve the copy while extracting it: the
 * diff would stop answering «is this the same page?». The check on step 4 is
 * `test_i18n_skeleton.py::test_a_migrated_surface_carries_no_inline_copy`,
 * which fails when a sentence is written back into a file that has already been
 * ported — the quiet failure, because such a page still renders, in Spanish,
 * and every other locale silently loses the line.
 *
 * ## What is NOT in here
 *
 * The URL of the Chrome Web Store, the contact address and the class lists.
 * They are the same in every language, and a value duplicated per locale is a
 * value that drifts per locale.
 *
 * And **nothing the product AFFIRMS about the regulation**: not a rule of the
 * permit catalogue, not a corpus citation, not a constant of `regime.py`. German
 * regulation is OTHER regulation, not a translation of this one. That frontier
 * is not a convention here — it is checked by
 * `packages/shared-domain/tests/test_i18n_frontier.py`.
 */

import { EN } from './en';
import { ES } from './es';
import type { Locale } from './index';

/** The copy of `/extension`, the one page the skeleton serves in two locales. */
export interface ExtensionMessages {
  /** `<title>`, and the social card title. */
  title: string;
  description: string;
  /** The kicker. The `// NN` numeral is identity and does not translate. */
  kicker: string;
  headingLead: string;
  /** The chrome-coloured word inside the headline. */
  headingAccent: string;
  lead: string;
  installCta: string;
  /** Screen-reader-only warning that the link opens a new tab. */
  newTabNote: string;
  storeNote: string;
  unavailableTitle: string;
  unavailableBody: string;
  unavailableCta: string;
  /** Subject line of the fallback mail, already URL-encoded. */
  mailSubject: string;
  fillsTitle: string;
  fills: readonly string[];
  notTitle: string;
  not: readonly string[];
  connectTitle: string;
  connectBefore: string;
  connectLinkLabel: string;
  connectAfter: string;
  privacyLink: string;
  /** «Esto no es asesoramiento legal…». Never dropped in any locale. */
  disclaimer: string;
}

/**
 * The MARKETING CHROME: the banner, the navigation and the footer.
 *
 * ## Why the chrome came before the pages, and it is not a preference
 *
 * Measured on the served HTML of `/en/extension` while it was the only
 * translated page (dossier §5.2d): **64 visible text segments, 22 of them —
 * 34% — still in Spanish, and every single one of them was chrome**. A page
 * translated on top of a Spanish banner, a Spanish navbar and a Spanish footer
 * reads as a broken page, not as a translated one. The chrome is a one-off cost
 * paid once for every page that comes after it.
 *
 * ## What is NOT in here, and each absence is a decision
 *
 * - **The `href`s.** They live in `lib/constants.ts` and are the same in every
 *   language, so they are named by KEY here and the address is written once. A
 *   value duplicated per locale is a value that drifts per locale.
 * - **The wordmark and `2026.08`.** They are identity, like the `// NN`
 *   numeral: `DESIGN.md` treats the transmission marker and the Aerset
 *   lockup as part of the system's handwriting, and a translator who receives
 *   them as strings will eventually edit one.
 * - **`SOCIAL`**, which is empty on purpose and has nothing to translate.
 *
 * ## The links ARE localised now, and the shape of that is worth reading
 *
 * The foundations wave left them pointing at the Spanish pages, because
 * `/extension` was the only page in a second language and prefixing everything
 * would have produced 404s. It said the fix would be «one `localizedPath` call,
 * not a list», and that turned out to be true only for the end state: while the
 * migration is phased, some pages exist in English and some do not, so the call
 * needs to know which — `i18n::pathIn`, over `TRANSLATED_PATHS`. A link to a
 * page that has not been translated still goes to the Spanish one, which is
 * what already happened; what has stopped happening is an English reader being
 * sent to the Spanish pricing page while an English one exists. The list empties
 * itself of decisions as the pages land, and then it can go.
 */
export interface BannerMessages {
  /** Split around the `<strong>` and named by POSITION — see the header. */
  noticeBefore: string;
  noticeStrong: string;
  noticeAfter: string;
  cta: string;
  /** `aria-label` of the dismiss button. Never dropped: it is the only name it has. */
  dismiss: string;
}

/** The key of a navigation entry. `lib/constants.ts` writes its `href`. */
export type NavKey = 'home' | 'product' | 'pricing' | 'blog' | 'extension';

export interface NavMessages {
  items: Record<NavKey, string>;
  signIn: string;
  /**
   * The wordmark's accessible name, and the only thing about the wordmark that
   * IS copy — the lockup itself is identity and never travels as a string.
   *
   * It is here because it was hard-coded Spanish in `brand-logo.tsx`, which
   * nobody noticed while `/en/extension` was the only English page: a screen
   * reader on an English page announced the home link in Spanish, and the link
   * went to the Spanish home even after an English one existed.
   */
  homeLabel: string;
  /** `aria-label`s of the mobile menu toggle, which swap on open. */
  openMenu: string;
  closeMenu: string;
}

/** A column of the footer. The key is the column; the label is translated. */
export type FooterGroupKey = 'product' | 'account' | 'legal';

export type FooterLinkKey =
  | 'product'
  | 'pricing'
  /** The mobile app's section on the home page. An ANCHOR, not a page of its
   *  own: there is nothing to index that `/` does not already say. */
  | 'app'
  | 'extension'
  | 'blog'
  | 'signIn'
  | 'signUp'
  | 'legalNotice'
  | 'privacy'
  | 'cookies'
  | 'terms'
  | 'extensionPrivacy';

export interface FooterMessages {
  /** The meta line above the wordmark. */
  transmissionEnd: string;
  /** «Planifica. Legaliza. Rueda.» — purpose marketing, never a verdict (#223). */
  motto: string;
  tagline: string;
  primaryCta: string;
  secondaryCta: string;
  groups: Record<FooterGroupKey, string>;
  links: Record<FooterLinkKey, string>;
  contact: string;
}

/**
 * The wording of the SIGN-UP button, by the key `lib/alta.ts` chooses.
 *
 * That module owns the DECISION — while the beta is closed every sign-up CTA
 * goes to the waiting list instead of to `/signup`, decided once so seven
 * copies of one condition cannot drift — and it owns the `href`. What it no
 * longer owns is the wording, for the reason the chrome already wrote down for
 * `constants.ts`: an address is the same in every language and a label is not.
 * `alta.ts` names the label by KEY and this is where the three keys are worded.
 */
export type SignupCtaKey = 'waitlist' | 'startFree' | 'joinAndShare';

/**
 * THE LANGUAGE SELECTOR, in the navbar and in the footer (wave 81).
 *
 * ## The language NAMES are not here, and that is the rule of this block
 *
 * They are `LOCALE_NAMES` in `lib/i18n`, endonyms, identical in every catalogue:
 * whoever is looking for their language is by definition whoever cannot read the
 * current page, so «Inglés» on a Spanish page helps precisely nobody. What lives
 * here is the wording AROUND them — which is the same split the chrome already
 * made between `constants.ts` and this file, applied to a name instead of an
 * `href`.
 *
 * ## One block for both surfaces, and not one each
 *
 * The navbar and the footer paint the same selector, and a sentence duplicated
 * per surface is a sentence that drifts per surface — the argument this file makes
 * for `siteDescription` and for the `href`s. `Marketing.astro` hands the same
 * slice to both islands.
 */
export interface LanguageSwitchMessages {
  /** `aria-label` of the group of links: announced once on entering it. */
  label: string;
  /** Before the language's own name, on each option's accessible name. */
  switchTo: string;
  /**
   * What a DRAFT locale wears in a navigation bar, appended to its endonym.
   *
   * It is SHORT and it is not `/studio/cuenta`'s «— traducción parcial»: that one
   * sits under a `<select>` on a settings page with room for a sentence, and this
   * one sits in a pill next to five other items. What it may not be is absent —
   * `DRAFT_LOCALES` says the English has not been reviewed by a native speaker,
   * and the mark is how that is served visibly rather than hidden behind a flag.
   */
  draftMark: string;
  /** The sentence the mark cannot fit, as its `title`. */
  draftHint: string;
}

/**
 * THE OFFER BAND: «this page is also in English →» (wave 81).
 *
 * ## It is written in the language being OFFERED, and that is the whole point
 *
 * Every sentence of this block is read out of the catalogue of the locale being
 * offered and never out of the page's. A band in Spanish telling somebody their
 * language is available is a band addressed to whoever does not need it; the
 * reader it exists for is the one who cannot read the page it is sitting on.
 * `LOCALE_NAMES` are endonyms for the same reason, one layer down.
 *
 * ## Four keys, three of them PREFIXES, because a language name follows each
 *
 * The same shape as every other split sentence in this catalogue: the name comes
 * from `LOCALE_NAMES` and is interpolated by the component, so no locale's block
 * can spell another locale's name — which is how «Castellano» would end up
 * translated in one file and not in the other.
 *
 * ## What the band may NEVER become
 *
 * A redirect. `Accept-Language` is what raises it, and by that header a language
 * is OFFERED and never redirected to (rule A6 of the dossier, §2.5): acting on it
 * stops a German speaker in Spain from reading the Spanish page even when they
 * want to. What redirects is the cookie the band's own buttons write, because that
 * one exists only because somebody pressed something.
 */
export interface LocaleOfferMessages {
  /** `aria-label` of the band, so it is announced as what it is and skippable. */
  label: string;
  /** Before the offered language's name: «Esta página también está en ». */
  lead: string;
  /** The accept, before that same name: «Verla en ». */
  accept: string;
  /** The dismiss, before the CURRENT language's name: «Seguir en ». */
  keep: string;
}

/** What a public form says about reCAPTCHA under its button. */
export interface BotCheckMessages {
  before: string;
  privacy: string;
  between: string;
  terms: string;
  after: string;
}

export interface ChromeMessages {
  banner: BannerMessages;
  nav: NavMessages;
  footer: FooterMessages;
  /** The selector, painted by the navbar and by the footer alike. */
  language: LanguageSwitchMessages;
  /**
   * The band `Accept-Language` raises on a marketing page. It is READ OUT OF THE
   * OFFERED locale's catalogue, which is what the interface's header argues.
   */
  localeOffer: LocaleOfferMessages;
  /**
   * The `<meta name="description">` a marketing page falls back to.
   *
   * Chrome and not a page: it is what ~19 pages that pass nothing get, and it
   * is the sentence a search engine prints under the site's name. A page that
   * has something better to say still passes its own.
   */
  siteDescription: string;
  /**
   * The `<meta name="description">` **`Base.astro`** falls back to.
   *
   * A SECOND sentence and not `siteDescription`, which is deliberate: that one
   * is the marketing pitch and this one describes the back office, which is
   * what `Base.astro` serves (the studio, `/colaboracion`, the dev benches).
   * The Spanish is the sentence that layout carried hard-coded, byte for byte,
   * so nothing moves in Spanish; what it gains is the other language.
   *
   * It lives in chrome and not in a page for the same reason `siteDescription`
   * does: no page passes it, and every studio screen gets it.
   */
  appDescription: string;
  /**
   * The alt text of the social card (`og:image:alt`) every layout falls back to.
   *
   * Chrome and not a page for the same reason as the two descriptions above: no
   * page passes it, and it describes OUR image in the language of the page that
   * shares it.
   */
  socialCardAlt: string;
  /**
   * The ONE line a page that exists only in Spanish prints under an English
   * chrome (owner decision of 2026-10-31).
   *
   * The blog, the regulation pages, the legal pages and the extension's privacy
   * page are served in Spanish only: the owner decided their navigation, banner
   * and footer follow the reader's choice anyway, and this sentence says why the
   * body underneath does not. Nothing else about those pages changes.
   */
  spanishOnlyNotice: string;
  /** The sign-up button's wording. Chrome, because four pages paint it. */
  signupCta: Record<SignupCtaKey, string>;
  /** The cookie banner. Its English wording is the owner's to sign. */
  botCheck: BotCheckMessages;
  consent: ConsentMessages;
}

/**
 * THE COOKIE BANNER (`ConsentBanner.astro`).
 *
 * ## The English half is NOT live until the owner signs it
 *
 * Consent text is the one copy in the product that cannot be «a courtesy
 * translation»: the owner signed the English consent sentences of the two public
 * forms word by word (2026-09-21, appendix E5), and this is the same kind of
 * sentence. It ships in its own PR for that reason and the PR body carries the
 * exact English.
 *
 * ## The sentence is split around the link, and the link says what it opens
 *
 * `before` / `linkLabel` / `after`, by position. The cookie policy exists only in
 * Spanish, so the English link label says so instead of promising a page the
 * reader cannot read.
 */
export interface ConsentMessages {
  /** `aria-label` of the dialog: the only name it has for a screen reader. */
  label: string;
  /**
   * The sentence is COMPOSED (`lib/consent-copy.ts`), so it never claims what the
   * page does not do: `analytics` only when there is a Google Analytics id, and
   * one of the two prompt sentences only when One Tap is offered. Joined with a
   * space, then `promise`, then `details` + link + `after`.
   */
  analytics: string;
  /** The prompt, when Analytics is also in the sentence («also»). */
  oneTapAlso: string;
  /** The prompt, when it is the only thing the banner asks about. */
  oneTapOnly: string;
  promise: string;
  /** Ends where the link starts. */
  details: string;
  linkLabel: string;
  after: string;
  /** Both buttons carry the same weight on purpose (AEPD: refusing is as easy as accepting). */
  reject: string;
  accept: string;
}

/* ────────────────────────────────────────────────────────────────────────────
   `/precios`

   The first page of the PAGES phase, and the one with a rule of its own: the
   NUMBERS are not here and cannot be. Every cap on that page comes from
   `lib/planes.ts`, which mirrors `entitlements.py` row by row
   (`test_plan_limits_web.py`), and every amount comes from Stripe. What lives
   here is the prose around them and the three FORMS a limits cell takes when it
   is printed — «Ilimitado», «—», «20/mes» — which are Spanish words wearing the
   costume of data. Those forms are declared per locale in `planes.ts` next to
   the table they print, not here, for the same reason the `href`s are in
   `constants.ts`: they are read by code, and code needs them where the values
   they describe are.

   **The plan NAMES are not translated and are not in this catalogue.** «Gratis»,
   «Piloto», «Estudio» and «Productora» are the display names of `PLAN_INFO` in
   `entitlements.py`, and they are what a 402 inside the studio, the end-of-trial
   mail and the Stripe invoice call the plan. A translated name on the pricing
   page would be a name the customer never sees again anywhere else — issue #65
   with a passport.
   ──────────────────────────────────────────────────────────────────────────── */

/** The prose of ONE ticket. Its caps and its price come from elsewhere. */
export interface PlanTicketMessages {
  tagline: string;
  /** The five or six lines the ticket prints. Never the ten limits. */
  includes: readonly string[];
}

/** The four line items every ticket prints, plus the two CTA wordings. */
export interface PlanLineMessages {
  subscription: string;
  perMember: string;
  setup: string;
  lockIn: string;
  /** The VALUE of the `lockIn` line — «ninguna». */
  lockInValue: string;
  /** Suffixes of the big total. They carry their leading slash and space. */
  perYearSuffix: string;
  perMonthSuffix: string;
  waitlistCta: string;
  startFreeCta: string;
  trialCta: string;
}

/** The ticket wall (`sections/pricing/ledger.tsx`). */
export interface LedgerMessages {
  kicker: string;
  headingLead: string;
  /** The emphasised second line of the heading. */
  headingEm: string;
  includesLabel: string;
  /** The dotted-leader word at the end of every included line. */
  includedShort: string;
  total: string;
  holder: string;
  /** The rotated stamp on the featured ticket. */
  recommended: string;
}

/** «¿Qué plan me toca?» (`sections/pricing/calculadora.tsx`). */
export interface CalculatorMessages {
  /** Follows the `// 02 · ` numeral, which is identity and stays in the island. */
  kicker: string;
  heading: string;
  lead: string;
  sourceNote: string;
  /** Split around the mono reference to the table below — see the header. */
  noscriptBefore: string;
  noscriptAfter: string;
  /** The two answers of a gate question. «No» comes first: it is the cheapest. */
  no: string;
  yes: string;
  /** «hasta 10» / «6–15» / «más de 15» — the bands of a volume question. */
  bandUpTo: string;
  bandMoreThan: string;
  resultKicker: string;
  perMonth: string;
  perYear: string;
  annualSaving: string;
  monthlyAllowance: string;
  finePrint: string;
  noStepHeading: string;
  noStepBefore: string;
  /** Joined as `<before>: <plan name> <highestAfter>. <after>`. */
  noStepHighestAfter: string;
  noStepAfter: string;
  offerBefore: string;
  offerSeatsBefore: string;
  offerSeatsMiddle: string;
  offerSeatsAfter: string;
}

/**
 * The names of the two rows the pricing table does NOT take from
 * `capacidades.ts`, plus the six volume rows.
 *
 * The five capability rows are deliberately absent: their label is
 * `capacidades.ts`'s, in every language, because it is the SAME word the studio
 * prints in the notice somebody reads the day they hit that wall. Two
 * vocabularies for one column is how «lectura automática de documentos» gets
 * sold and «lectura de caducidades» gets refused (issue #65).
 */
export interface LimitRowMessages {
  projects: string;
  locations: string;
  equipment: string;
  portfolioPieces: string;
  clients: string;
  members: string;
  agent: string;
  agentNote: string;
  /** «Rodando» (#341): every plan, in trials, opened by invitation. */
  liveView: string;
  liveViewNote: string;
  /** Its premium voice: minutes a month by plan (0 / 15 / 60 / 240). */
  premiumVoice: string;
  premiumVoiceNote: string;
  /** The media library (ADR-060, #383): capacity, downloads and file sizes. */
  mediaStorage: string;
  mediaStorageNote: string;
  mediaDownloads: string;
  mediaDownloadsNote: string;
  mediaPhotoMax: string;
  mediaVideoMax: string;
}

export interface PricingMessages {
  title: string;
  description: string;
  kicker: string;
  headingLead: string;
  headingAccent: string;
  /** Split around the example subdomain, which is the middle of the sentence. */
  leadBefore: string;
  /**
   * The example subdomain, in mono.
   *
   * It IS translated, and it is the one address in this catalogue that is —
   * because the part that changes is a PLACEHOLDER standing in for the reader's
   * own slug («tu-slug» / «your-slug») and not a name. The half that is a real
   * address, `lowlevel.studio`, is the same in every language and moves with it
   * only because splitting one short string into two would be worse to
   * translate than to leave whole.
   */
  leadSlugExample: string;
  leadAfter: string;
  monthlyTab: string;
  annualTab: string;
  trialNote: string;
  foundersKicker: string;
  foundersStrong: string;
  foundersRest: string;
  foundersSeatsBefore: string;
  foundersSeatsMiddle: string;
  foundersSeatsAfter: string;
  previewKicker: string;
  previewBody: string;
  previewAskBefore: string;
  previewAskLinkLabel: string;
  previewAskMiddle: string;
  previewAskAfter: string;
  footerMonthly: string;
  footerAnnual: string;
  seeMonthly: string;
  seeAnnual: string;
  tableKicker: string;
  tableHeading: string;
  tableLimitHeader: string;
  tableNote: string;
  /** Bajo el cupo del asistente en Gratis: la prueba única (`entitlements.FREE_TRIAL_TURNS`). */
  freeTrialNote: string;
  noticeKicker: string;
  noticeBody: string;
  rows: LimitRowMessages;
  plans: Record<'FREE' | 'BASIC' | 'PRO' | 'EXPERT', PlanTicketMessages>;
  lines: PlanLineMessages;
  ledger: LedgerMessages;
  calculator: CalculatorMessages;
}

/* ────────────────────────────────────────────────────────────────────────────
   The MOCK-UPS, and the owner's decision that made `/` and `/producto` possible

   The first batch of the pages phase stopped at exactly two obstacles and said
   so: the home page mounts `mockups/dashboard.tsx` in its hero, and a mock-up
   looked like a PHOTOGRAPH of a Spanish product — translating it would advertise
   a screen that does not exist.

   **The owner decided on 2026-08-20 that it is not a photograph: it is
   marketing FICTION.** Nothing in `dashboard.tsx` is a capture of the studio —
   the shoots, the filings, the provinces and the wind are all invented, and no
   pixel of it comes from a running screen. What is a real capture is the six
   images of `Capacidades`, and those are exactly what is NOT translated: the
   `.webp` files stay as they are and only their labels move. So the mock-up's
   copy translates, **and it travels as a PROPERTY**, like the chrome — an island
   that imports the catalogue drags `es.ts` and `en.ts` into the browser bundle,
   page copy included, and object properties do not tree-shake.

   ## What travels and what stays with the drawing

   A row whose every column is a word travels WHOLE — splitting a filing between
   the component and the catalogue hands a translator a column with no row. A
   chart's NUMBERS stay with the drawing and only its axis labels travel: the
   twelve bars, the twenty-four wind readings and the six province shares are the
   shape of a picture, not sentences, and a translator who receives them will
   eventually flatten one.

   ## The status of a row is a KEY and never a word

   `status: 'approved'` is what picks the amber or the red; a translated
   «Aprobado» would silently stop matching and every badge would come out grey.
   So the catalogue carries the key, the union type refuses a fourth value, and
   the WORD for it is `statuses` below.
   ──────────────────────────────────────────────────────────────────────────── */

/** A filing in the mock-up's table. `status` is a key — see above. */
export interface MockFiling {
  /** `OPS-014`. Identity, and the same in every language. */
  id: string;
  shoot: string;
  status: 'approved' | 'filed' | 'expired';
  authority: string;
  margin: string;
  due: string;
}

export interface MockMetric {
  label: string;
  /** «36,5» — the decimal separator is copy, so the value travels too. */
  value: string;
  change: string;
}

export interface MockShoot {
  name: string;
  /** «amanecer · A1» — what kind of shoot it is, plus its open-category class. */
  kind: string;
  day: string;
}

export interface MockActivityEntry {
  /** The initials of the avatar are derived from this, never written. */
  who: string;
  what: string;
  when: string;
}

export interface MockZone {
  name: string;
  hits: string;
  requirement: string;
  ceiling: string;
}

/**
 * The studio mock-up (`mockups/dashboard.tsx`), which BOTH marketing pages
 * mount: the home hero and the `/producto` diorama.
 *
 * It lives in `shared` and not inside `home`, for the same reason the chrome
 * does: a block two pages paint, duplicated per page, is a block that drifts per
 * page — and the day somebody rewrites a column it would be rewritten on one
 * page and not on the other, with nothing failing.
 */
export interface DashboardMessages {
  /** The five tabs across the top of the fake window. */
  tabs: readonly string[];
  /** The five entries of the fake sidebar. Their glyphs stay in the component. */
  sidebar: readonly string[];
  planLabel: string;
  /** «· 14d de prueba». The plan NAME («Pro») is not translated in any locale. */
  planTrial: string;
  metrics: readonly MockMetric[];
  /** «respecto al mes pasado», printed under every metric. */
  metricChangeNote: string;
  chartLabel: string;
  chartValue: string;
  chartChange: string;
  chartRangeMonthly: string;
  chartRangeWeekly: string;
  /** The twelve axis labels. The bar HEIGHTS stay with the drawing. */
  chartMonths: readonly string[];
  shootsLabel: string;
  /** «today», printed after the count of upcoming shoots. */
  shootsCountNote: string;
  shoots: readonly MockShoot[];
  windLabel: string;
  windValue: string;
  windGust: string;
  windRanges: readonly string[];
  provincesLabel: string;
  /** The six province labels. Their percentages stay with the drawing. */
  provinces: readonly string[];
  zonesLabel: string;
  zonesRange: string;
  zonesColumns: readonly [string, string, string, string];
  zones: readonly MockZone[];
  filingsLabel: string;
  /** «en curso», printed after the number of open filings. */
  filingsCountNote: string;
  filingsColumns: readonly [string, string, string, string, string, string];
  /** The WORD for each status key. The key is what picks the colour. */
  statuses: Record<MockFiling['status'], string>;
  filings: readonly MockFiling[];
  activityLabel: string;
  activity: readonly MockActivityEntry[];
  conversionLabel: string;
  conversionValue: string;
  conversionChange: string;
  /** The seven weekday initials. Never derived: `X` for miércoles is Spanish. */
  weekdayInitials: readonly [string, string, string, string, string, string, string];
  windowLabel: string;
  windowValue: string;
  windowNote: string;
  windowFrom: string;
  windowTo: string;
}

/** The engine trace mock-up (`mockups/log-stream.tsx`). */
export interface LogLine {
  time: string;
  message: string;
  level: 'info' | 'warn' | 'ok' | 'alert';
}

export interface LogStreamMessages {
  header: string;
  live: string;
  lines: readonly LogLine[];
}

/** The expiry alert on a watch face (`mockups/watch-alert.tsx`). */
export interface WatchAlertMessages {
  badge: string;
  title: string;
  subtitle: string;
  daysUnit: string;
  note: string;
  primaryAction: string;
  secondaryAction: string;
}

/**
 * The closing block (`sections/home/CtaFinal.astro`), signed by both pages.
 *
 * Its `// NN` numeral is NOT here: it already travels as a property because the
 * two pages number their sections differently, and it is identity besides.
 */
export interface ClosingMessages {
  kicker: string;
  headingLead: string;
  headingAccent: string;
  lead: string;
  primaryCta: string;
  secondaryCta: string;
}

/**
 * The ACCESS shell: everything `layouts/Access.astro` and the provider buttons
 * paint around whatever the page puts in the slot.
 *
 * ## Why it is shared and not a page
 *
 * Four routes mount that layout — `/login`, `/signup`, `/acceso-limitado` and
 * the two `/invitacion` screens — and only the first two are translated today.
 * A shared slice is what lets the layout read one locale while the pages that
 * have not been ported keep passing nothing and getting Spanish, exactly as
 * `chrome` does for the twenty-odd marketing pages that pass no `lang`.
 *
 * ## What is NOT here, and each absence is a decision
 *
 * - **`© 2026`, `2026 / v1` and the wordmark.** Identity and a date, like the
 *   `// NN` numeral: a translator who receives them as strings edits one.
 * - **The `//` that opens the kicker and the scene lead.** It is the
 *   transmission marker of `DESIGN.md`, so it stays in the markup and only the
 *   words after it travel — the same split the marketing kickers already use.
 * - **The provider NAMES** («Google», «Apple», «Facebook»). They come from
 *   `lib/providers.ts`, they are proper nouns, and that module is the single
 *   list from which Better Auth registers and these buttons paint.
 */
export interface AccessMessages {
  /** The `<meta name="description">` an access page falls back to. */
  description: string;
  /** The right-hand strap of the scene header. */
  strap: string;
  /** The kicker under the scene. The `//` is markup; these are the words. */
  kicker: string;
  /** Three lines, broken by `<br>` in the markup, the third one in accent. */
  headingA: string;
  headingB: string;
  headingAccent: string;
  /** The meta line under the headline. Also opened by a `//` in the markup. */
  lead: string;
  /** «no es asesoramiento legal», said at the door and not in a legal footer. */
  notLegalAdvice: string;
  /** The label of the aside's own header, again after a `//`. */
  asideLabel: string;
  /** The badge beside it. */
  asideBadge: string;
  /** The aside's footer note about how one gets in. */
  asideFooter: string;
  /** Shown when NO provider is configured. A failure of ours, said as one. */
  providersUnavailable: string;
  /** What the button says once it has been pressed (progressive enhancement). */
  signingIn: string;
}

/** One of the three things the app is for. Its image is a real CAPTURE. */
export interface MobileAppClaim {
  title: string;
  text: string;
  /**
   * What the screenshot beside it IS — never a paraphrase of the claim.
   *
   * The three files in `public/app/` are the same captures `docs/MOBILE.md`
   * publishes, scaled and not redrawn, so the `alt` can name the screen and be
   * true. A mock-up of a screen that does not exist would need an `alt` that
   * describes a fiction, which is how «honestidad es parte de la marca» fails
   * in the one place nobody looks.
   */
  imageAlt: string;
}

/**
 * «Aerset en el teléfono y en el iPad» — the section `/` and `/producto`
 * paint, in the ONE state `lib/apps.ts` says the app is in.
 *
 * ## Why the copy of both states is in the catalogue at once
 *
 * The app is not published (see `lib/apps.ts`), so today the section paints the
 * closed-beta half and no badge. The published half is written anyway, in both
 * languages, because the alternative is that the day the store addresses arrive
 * somebody also has to write four sentences in two languages — and a state that
 * has never compiled is a state that ships broken. `astro check` covers both
 * halves from the moment they exist.
 *
 * ## What is NOT here, and each absence is a decision
 *
 * - **The store addresses.** They are `null` today and inventing one is the
 *   forbidden move; they live in `lib/apps.ts`, once, like every other `href`.
 * - **The badge wording** («Descárgalo en el App Store»). It is a trademark
 *   lockup delivered as artwork by Apple and by Google, not our copy — the same
 *   frontier as the provider names in `lib/providers.ts`.
 * - **The `→` between «Ajustes» and «Enlazar la app».** It is a graphic mark
 *   and never part of a label (`DESIGN.md`): inside the string a screen reader
 *   spells it out, so it lives in the markup, hidden from the accessibility
 *   tree, and the two halves of the path travel as the two labels they are.
 */
export interface MobileAppMessages {
  kicker: string;
  heading: string;
  lead: string;
  claims: readonly [MobileAppClaim, MobileAppClaim, MobileAppClaim];
  /** The state while there is nothing to download. See `lib/apps.ts`. */
  betaTitle: string;
  betaBody: string;
  /** «Si ya tienes estudio, <entra> y enlaza el teléfono desde …» */
  linkedBefore: string;
  linkedLinkLabel: string;
  linkedMiddle: string;
  /** The two halves of «Ajustes → Enlazar la app». The arrow is markup. */
  settingsSection: string;
  settingsItem: string;
  linkedAfter: string;
  /** The way in for somebody who has no studio yet. */
  waitlistCta: string;
  /** Painted only when there IS a TestFlight invitation to hand out. */
  testFlightCta: string;
  /** The published state: the line the two official badges sit under. */
  storesTitle: string;
  storesBody: string;
}

/** What more than one page paints. Not a page, for the reason `chrome` is not. */
export interface SharedMessages {
  dashboard: DashboardMessages;
  closing: ClosingMessages;
  access: AccessMessages;
  /**
   * The mobile app's section. Shared because `/` and `/producto` both paint it
   * and a second Spanish copy on one of them is the second truth this whole
   * catalogue exists to remove — the day the store badges replace the
   * closed-beta line, they have to replace it on both pages at once.
   */
  mobileApp: MobileAppMessages;
  /**
   * The shell of the two public forms and their second rounds. Shared for the
   * same reason `access` is: five routes mount it and not all five are
   * translated, so the layout reads one locale while the page that has not been
   * ported keeps passing nothing and getting Spanish.
   */
  publicShell: PublicShellMessages;
  /**
   * The support vocabulary. Shared because the LIST and the THREAD both print
   * a ticket's state and its kind, and two copies of «En curso» are two places
   * where the same ticket can be described differently on two screens.
   */
  support: SupportVocabularyMessages;
  /**
   * The job board's vocabulary (issue #231, F2). Shared for the same reason as
   * `support`, and here it is sharper: the SAME posting is read on the board,
   * on its offer page and on the offering studio's own screen, and the SAME
   * reveal is printed to the two sides of an acceptance. Two copies of «Trabajo
   * de 6 horas» are two screens that can end up describing one advert
   * differently; two copies of the reveal are the two halves of an exchange
   * that can end up disagreeing about what was handed over.
   */
  jobBoard: JobBoardVocabularyMessages;
}

/**
 * What every screen of the board prints about a posting and about a reveal.
 *
 * ## What is NOT here, and each absence is a decision
 *
 * - **The state labels** (`draft`, `published`, `sent`, `accepted`…). They live
 *   in `lib/job-board.ts`, beside the table that also decides which tone a tag
 *   takes and which actions a row offers — a label read by CODE goes next to the
 *   code that reads it, which is what `capacidades.ts` and `forms.ts` already do
 *   and write down.
 * - **The region, the operation type and the environment.** They are `forms.ts`
 *   vocabularies already mirrored from `enums.py` and already bilingual, and the
 *   regions in particular are the INE's own long forms, which are VALUES and not
 *   labels — a translated «Balears, Illes» names no autonomous community.
 * - **The consent sentence and the acceptance notice.** They are SERVED by the
 *   API (`/tablon/{id}/proyeccion`, `/aviso-de-aceptacion`) because the first is
 *   stored with the row byte for byte and the second is what the decision itself
 *   says. A copy here would let the database record that somebody agreed to a
 *   text the screen never showed them.
 */
export interface JobBoardVocabularyMessages {
  /** The labels of a posting's facts. The VALUES come from the API. */
  facts: {
    date: string;
    /** «Trabajo de» + N + «horas»: the WORKLOAD, never a calendar (decision 2). */
    workBefore: string;
    workAfter: string;
    workUnknown: string;
    night: string;
    day: string;
    operationType: string;
    height: string;
    region: string;
    environment: string;
    operatedBy: string;
    operatedByCompany: string;
    operatedByPilot: string;
    published: string;
    expires: string;
    /** Where the exact point and the exact window are, and are not. */
    zoneNote: string;
  };
  /** What a posting ASKS FOR. The verb is the offerer's, never the norm's. */
  requires: string;
  requiresNone: string;
  /** The reveal, printed to BOTH sides once somebody is accepted. */
  reveal: {
    kicker: string;
    heading: string;
    /** Said to both, because what it describes happened to both. */
    lead: string;
    point: string;
    place: string;
    access: string;
    window: string;
    contact: string;
    phone: string;
    email: string;
    note: string;
    candidateEmail: string;
    /** The reveal was emptied by retention. A different fact from «nothing». */
    purged: string;
    /** Accepted, and nothing was handed over. Also a legitimate answer. */
    nothing: string;
    mapLink: string;
  };
}

/* ────────────────────────────────────────────────────────────────────────────
   `/` — the home page

   Ten sections, of which two are shared (the mock-up above and the closing
   block) and one is borrowed whole from `/precios`: `Ledger` is the SAME island
   that paints the pricing wall, so its copy stays in `pricing.ledger` and this
   page only owns the foot underneath it.

   **The community map is a live MapLibre island and its copy is here too**,
   which was measured rather than assumed: everything a person reads on it is
   six short strings — three cooperative-gesture messages, the failure notice and
   the pin counter — and not one of them needs `lib/maplibre-comun`, whose style
   derivation the island still carries its own copy of. What is NOT translated is
   the map's own labels: `name:es` first, so a place in Spain is named the way it
   is named there.
   ──────────────────────────────────────────────────────────────────────────── */

export interface HomeHeroMessages {
  /** Split around the chrome-coloured word. The spaces live INSIDE the halves. */
  headingBefore: string;
  headingAccent: string;
  headingAfter: string;
  lead: string;
  secondaryCta: string;
  /** The 3D stage (issue #275): what Aerset keeps about each part it points at. */
  stage: HomeHeroStageMessages;
}

/**
 * The callouts of the hero's aircraft. Each names a THING THE PRODUCT DOES and
 * points it at the part of the airframe it is about — no figure and no regime,
 * so nothing here can go stale or read as a permission (#223).
 */
export interface HomeHeroStageMessages {
  battery: { title: string; body: string };
  camera: { title: string; body: string };
  arm: { title: string; body: string };
  sky: { title: string; body: string };
  /** «3D model» — the rest of the credit is the WORK's (title, author, licence) and is not copy. */
  modelBy: string;
  /** Between the work's title and its author: «de» / «by». */
  by: string;
  /**
   * CC BY 4.0 §3(a)(1)(B): say that the work was CHANGED. It was — optimised
   * and stripped of a stray two-metre ring the file carried — so the credit
   * says «adapted» next to the licence.
   */
  adapted: string;
}

/** The four counters of the bulletin. Their VALUES come from the API. */
export interface HomeFigureMessages {
  aerodromes: string;
  protectedAreas: string;
  regions: string;
  spots: string;
}

export interface HomePathsMessages {
  kicker: string;
  headingBefore: string;
  headingAccent: string;
  hobbyKicker: string;
  hobbyHeading: string;
  hobbyLead: string;
  hobbyItems: readonly string[];
  hobbyFoot: string;
  proKicker: string;
  proHeading: string;
  proLead: string;
  proItems: readonly string[];
  proFoot: string;
  /** The two badges an item can wear. Both lists are empty of them today. */
  building: string;
  onTheWay: string;
}

/** One row of the capability table. Its image is not copy and does not move. */
export interface HomeCapabilityRow {
  label: string;
  value: string;
  detail: string;
}

export interface HomeCapabilitiesMessages {
  headingLead: string;
  headingEm: string;
  figcaption: string;
  hoverHint: string;
  /** `alt` reads «<label> — <this>». */
  imageAltSuffix: string;
  stamp: { issued: string; scale: string; sheet: string };
  where: HomeCapabilityRow;
  /** `value` is the wording used when the API did not answer. */
  airspace: HomeCapabilityRow;
  /** With figures: «<n>» + this + «<n>» + the next one. */
  airspaceCountMiddle: string;
  airspaceCountEnd: string;
  filings: HomeCapabilityRow;
  alerts: HomeCapabilityRow;
  production: HomeCapabilityRow;
  /** `detail` is the wording used when the API did not answer. */
  assistant: HomeCapabilityRow;
  /** Prefixed to the assistant detail as «<n>» + this. */
  assistantDocsPrefix: string;
}

export interface HomeNoticeItem {
  label: string;
  value: string;
}

export interface HomeNoticesMessages {
  kicker: string;
  headingLead: string;
  headingEm: string;
  asideKicker: string;
  asideHeadingFour: string;
  asideHeadingMiddle: string;
  asideHeadingOne: string;
  asideHeadingEnd: string;
  live: string;
  note: string;
  items: Record<'permit' | 'weather' | 'airspace' | 'expiry', HomeNoticeItem>;
  /** The phone face. `9:41` and `100%` are the prop's identity and stay. */
  phoneDate: string;
  phoneNow: string;
  phoneBody: string;
  /** The four expanded island states. The permit one is the lead time plus a
   *  drawn bar, no second field: with a fraction too the island did not fit. */
  permitDays: string;
  weatherGust: string;
  weatherUnit: string;
  airspaceZone: string;
  airspaceTag: string;
  expiryWhat: string;
  expiryLeft: string;
}

export interface HomeBulletinMessages {
  topLabel: string;
  topSources: string;
  topNote: string;
  kicker: string;
  headingLead: string;
  headingEm: string;
  body: string;
  footLead: string;
  footEm: string;
  secondaryCta: string;
}

export interface ComparisonRow {
  topic: string;
  us: string;
  them: string;
}

export interface HomeComparisonMessages {
  metaLeft: string;
  metaMiddle: string;
  metaRight: string;
  withUs: string;
  withoutUs: string;
  /** «Así.» — printed twice, once struck through. */
  thisWay: string;
  rows: readonly ComparisonRow[];
}

export interface HomeCorePiece {
  title: string;
  text: string;
  /** Where the data comes from. Attribution, never a citation. */
  source: string;
}

export interface HomeCoreMessages {
  kicker: string;
  heading: string;
  lead: string;
  engine: HomeCorePiece;
  airspace: HomeCorePiece;
  /**
   * Its attribution is the one on this page that names PUBLICATIONS, and the
   * frontier refuses those in a catalogue — «AESA · BOE» matched the BOE shape
   * of `test_i18n_frontier.py` the first time this block was written.
   *
   * That is the guard working, not an obstacle: the names of the gazettes a
   * catalogue rests on are not interface copy, and translating «BOE» would name
   * nothing. So they live in `lib/quotations.ts` beside the quotation, and what
   * stays here is the clause that IS copy — «Reglamentos UE, con fuente y
   * vigencia». `Nucleo.astro` joins the two, and the served line is unchanged.
   */
  assistant: HomeCorePiece;
}

export interface HomeCommunityMessages {
  /** The search that leads into «Volar» (#314); the studio asks to sign in. */
  flyLabel: string;
  flyPlaceholder: string;
  flySearch: string;
  flyLead: string;
  /** Where the search lands, said before pressing: the studio, invitation-only in beta. */
  flyDoor: string;
  flyWaitlist: string;
  kicker: string;
  headingBefore: string;
  headingAccent: string;
  lead: string;
  /** «<n>» + this + «<n>» + the next. Printed only when the week is not empty. */
  activityMiddle: string;
  activityEnd: string;
  note: string;
  /** The map island's own slice, handed to it whole. See the section header. */
  map: HomeMapMessages;
}

/**
 * Everything a person reads on the community map island — measured, and it is
 * six strings.
 *
 * It is a slice of its own rather than a flat prefix so the island receives what
 * it paints and nothing else, the same shape the chrome hands its three
 * components. What is NOT here is the map's own labels: the style asks for
 * `name:es` first, because a place in Spain is called what it is called there.
 */
export interface HomeMapMessages {
  unavailable: string;
  /** «Más de » — printed only when the map route says it hit its ceiling (#299). */
  moreThan: string;
  /** The participle agrees, so the singular is a string and not a slice. */
  one: string;
  many: string;
  tail: string;
  zoomWindows: string;
  zoomMac: string;
  pan: string;
  /** After a cluster's count, as the hover title of its circle (issue #299). */
  clusterHint: string;
}

export interface HomeMessages {
  title: string;
  hero: HomeHeroMessages;
  figures: HomeFigureMessages;
  paths: HomePathsMessages;
  capabilities: HomeCapabilitiesMessages;
  notices: HomeNoticesMessages;
  bulletin: HomeBulletinMessages;
  comparison: HomeComparisonMessages;
  core: HomeCoreMessages;
  community: HomeCommunityMessages;
  /** The foot under the borrowed pricing wall. The wall's copy is `pricing`. */
  ledgerFootText: string;
  ledgerFootLink: string;
  /** «Antes de despegar» (issue #307). Its own block, see `HomePreflightMessages`. */
  preflight: HomePreflightMessages;
  /** «Rodando» (#341), in trials and by invitation. See `HomeRodandoMessages`. */
  rodando: HomeRodandoMessages;
}

/* ────────────────────────────────────────────────────────────────────────────
   `/` · «Antes de despegar» (issue #307)

   What the studio checks about a shoot before take-off, built in September 2026:
   one tab per capability, each with a REAL screen of the studio, what it does,
   what it does NOT do and which plan it belongs to. Kept as one block at the end
   of `home` so a parallel change to the rest of the page merges without touching
   it.

   **No plan NAME lives here.** The names («Gratis», «Piloto») are not translated
   in any language and come from `planes.ts`; this block only carries the word
   that precedes a paid plan («Desde» / «From»). Which plan each capability is in
   is not copy either: it is derived from `capacidades.ts` in the section component.

   **Nothing here names a norm** (`test_i18n_frontier.py`): «the distances the
   Spanish rules set» is interface; the article and its number live in
   `aerset_domain/buildings.py` with their source, served by the API.
   ──────────────────────────────────────────────────────────────────────────── */

/** One tab of the section, and one card on a phone. */
export interface HomePreflightItem {
  /** The tab's title and, on a phone, the card's heading. */
  title: string;
  /** One line under the title in the tab list. */
  summary: string;
  /** Present only on the experimental layer. Empty elsewhere and not painted. */
  badge: string;
  /** What it does, in one paragraph. */
  does: string;
  /** What it does NOT do, said out loud (#223). */
  doesNot: string;
  /** Where its data comes from, as a meta line. */
  sources: string;
  /** Describes the REAL screen in the picture, not the feature in general. */
  imageAlt: string;
}

/** The capabilities that carry a plan. The keys are the component's constant's. */
export interface HomePreflightCapabilities {
  trafficLight: string;
  permitDraft: string;
  buildingDistances: string;
  notam: string;
  shoot3d: string;
  flight3d: string;
  cadastreHeights: string;
  traffic: string;
  baseForecast: string;
  weatherExtended: string;
  light: string;
  gnssOpenSky: string;
  gnssRelief: string;
  coverageLink: string;
}

export interface HomePreflightMessages {
  kicker: string;
  heading: string;
  lead: string;
  /** During the closed beta no door is closed (#306); said once, above the tabs. */
  betaNote: string;
  /** Accessible name of the list of tabs. */
  tabsLabel: string;
  doesLabel: string;
  doesNotLabel: string;
  sourcesLabel: string;
  plansLabel: string;
  /** «Desde» before a paid plan's name, which is not translated. */
  fromPlan: string;
  /** What the pictures are: real screens over demo shoots, in Spanish. */
  capturesNote: string;
  pricingCta: string;
  items: {
    trafficLight: HomePreflightItem;
    permitDraft: HomePreflightItem;
    scene3d: HomePreflightItem;
    traffic: HomePreflightItem;
    weather: HomePreflightItem;
    light: HomePreflightItem;
    gnss: HomePreflightItem;
    coverage: HomePreflightItem;
  };
  capabilities: HomePreflightCapabilities;
}

/* ────────────────────────────────────────────────────────────────────────────
   `/` · «Rodando» (issue #341)

   The live view of the shoot's day, told on the home page while it is IN TRIALS
   and opened account by account. Same shape as «Antes de despegar» (the tabs are
   `FeatureTabs.astro`); what is its own is the access block: who can ask for it
   and where — Support for a studio that exists, the waiting list for one that
   does not, and the contact address. No form of its own.

   **No plan NAME and no NUMBER lives here.** The names come from `planes.ts`
   and are not translated; the minutes and the assistant's queries are the cells
   of `planes.ts`, printed by the section. This block only carries the words
   around them («min al mes», «Todos los planes»).
   ──────────────────────────────────────────────────────────────────────────── */

/** One tab of «Rodando». The plan rows are composed by the section. */
export interface HomeRodandoItem {
  title: string;
  summary: string;
  does: string;
  /** What it does NOT do, said out loud (#223). */
  doesNot: string;
  sources: string;
  /** Describes the REAL screen in the picture, with its sample data. */
  imageAlt: string;
}

export interface HomeRodandoMessages {
  kicker: string;
  heading: string;
  lead: string;
  /** The badge of the section and of the access block: «En pruebas · por invitación». */
  badge: string;
  accessTitle: string;
  accessBody: string;
  /** «O escríbenos a» before the contact address. */
  accessEmailBefore: string;
  supportCta: string;
  tabsLabel: string;
  doesLabel: string;
  doesNotLabel: string;
  sourcesLabel: string;
  plansLabel: string;
  /** What the pictures are: real screens with SAMPLE data. */
  capturesNote: string;
  pricingCta: string;
  plans: {
    /** The label of the row that says Rodando itself is in every plan. */
    rodando: string;
    allPlans: string;
    systemVoice: string;
    premiumVoice: string;
    /** «Desde» before a paid plan's name, which is not translated. */
    fromPlan: string;
    /** «min al mes», after a plan's minutes. */
    minutesPerMonth: string;
    /** The pill of a plan with no premium minutes: it still speaks, with the system voice. */
    systemVoiceOnly: string;
    ask: string;
    /** «consultas al mes», after a plan's assistant queries. */
    queriesPerMonth: string;
  };
  items: {
    command: HomeRodandoItem;
    traffic: HomeRodandoItem;
    voice: HomeRodandoItem;
    ask: HomeRodandoItem;
    premium: HomeRodandoItem;
    offline: HomeRodandoItem;
    phone: HomeRodandoItem;
  };
}

/* ────────────────────────────────────────────────────────────────────────────
   `/producto`

   The other page the first batch could not ship, and the other decision the
   owner took on 2026-08-20: **the normative passage the assistant quotes stays
   in SPANISH, with the English prose around it saying so.** That is the #218
   precedent applied where it bites — a passage is quoted in the language its
   authority published it in, and a translated quotation has stopped being one.

   So the quotation is not in this catalogue and cannot be: `test_i18n_frontier`
   refuses a string that names a norm, which is the guard working rather than an
   obstacle. It lives in `lib/quotations.ts`, named for what it is, and it
   reaches the island as a property exactly like the copy does. What IS here is
   `assistantAsPublished`: the line the English page prints to say why one answer
   is in another language. It is EMPTY in Spanish, where there is nothing to
   explain — the same shape as `draftNotice`.
   ──────────────────────────────────────────────────────────────────────────── */

/** One of the three cards, and later one of the three briefs, of the diorama. */
export interface ProductSurfaceCard {
  title: string;
  role: string;
  caption: string;
}

export interface ProductSpecimen {
  role: string;
  headlineLead: string;
  headlineTail: string;
  body: string;
  bullets: readonly string[];
  metricValue: string;
  metricLabel: string;
}

export interface ProductSurfacesMessages {
  metaLive: string;
  metaMiddle: string;
  metaRight: string;
  headingLead: string;
  headingEm: string;
  lead: string;
  seeAllCta: string;
  detailMetaLive: string;
  detailMetaMiddle: string;
  detailMetaRight: string;
  detailHeadingLead: string;
  detailHeadingEm: string;
  /** Three lines, broken by `<br>` in the markup. */
  figLines: readonly [string, string, string];
  cards: readonly [ProductSurfaceCard, ProductSurfaceCard, ProductSurfaceCard];
  specimens: readonly [ProductSpecimen, ProductSpecimen, ProductSpecimen];
  /** The engine brief's metric when the catalogue size IS known: «<n>» + this. */
  engineMetricSuffix: string;
  engineMetricLabelCounted: string;
}

export interface ProductStep {
  title: string;
  text: string;
  source: string;
}

export interface ProductJourneyMessages {
  kicker: string;
  headingBefore: string;
  headingAccent: string;
  lead: string;
  steps: readonly [ProductStep, ProductStep, ProductStep, ProductStep];
  extensionCta: string;
}

/** One bar of an exchange's little chart. Its number is the drawing. */
export interface ExchangeBar {
  label: string;
  value: number;
  bad: boolean;
}

export interface ProductExchange {
  prompt: string;
  plan: string;
  answer: string;
  bars: readonly ExchangeBar[];
}

export interface ProductAssistantMessages {
  metaLive: string;
  metaMiddle: string;
  metaRight: string;
  headingLead: string;
  headingEm: string;
  footnote: string;
  /** «Consulta 0» — the index is appended. */
  queryPrefix: string;
  windowNote: string;
  phaseTyping: string;
  phaseAsking: string;
  phaseAnswering: string;
  phaseDone: string;
  phaseQueued: string;
  planLabel: string;
  answerLabel: string;
  /** The first and third exchanges, which hold no quotation. */
  askWhatIsNeeded: ProductExchange;
  askWhatExpires: ProductExchange;
  /** The second one, whose ANSWER and sources come from `lib/quotations.ts`. */
  askHowHigh: { prompt: string; plan: string };
  /** With the indexed size: «CORPUS · <n>» + this. */
  sourcesPlanCounted: string;
  /**
   * Why one answer on this page is in another language. EMPTY in Spanish.
   *
   * The key deliberately avoids saying «quote»: `test_i18n_frontier` refuses
   * that word in a catalogue key, and it is right to — a key called
   * `answerQuote` is somebody starting to put the passage itself in here.
   */
  assistantAsPublished: string;
}

/**
 * One layer of the GIS funnel: what it answers about the point, and whose data.
 *
 * `note` is what is NOT done on this page and why — empty on the one layer that
 * IS asked live, the same shape as `assistantAsPublished`: a field that says
 * nothing where there is nothing to say beats a second interface.
 */
export interface ProductFunnelLayer {
  name: string;
  /** What this layer answers about the point, written as the question. */
  asks: string;
  /** Who publishes it, carrying the attribution its licence asks for. */
  source: string;
  note: string;
}

/**
 * The GIS funnel of `/producto` (issue #106): one point, five layers, an
 * orientation.
 *
 * Two things about the KEYS, because both were decided by a guard rather than by
 * taste. There is no `verdict` here and there cannot be: `test_i18n_frontier.py`
 * refuses that segment in a catalogue key, and it is right to — this section
 * hands out an ORIENTATION, which is the whole of #223. And the counted
 * sentences are split `Before`/`After` rather than interpolated, the same way
 * `sourcesPlanCounted` and `engineMetricSuffix` are: a number that comes from a
 * live answer cannot sit inside a translated string.
 */
export interface ProductFunnelMessages {
  kicker: string;
  /**
   * One line, and deliberately WITHOUT a chromed word.
   *
   * `DESIGN.md` allows one `.text-chrome` word per screen at most, and
   * `/producto` already spends four (the diorama, the journey, «Para quién» and
   * the closing). A fifth would not emphasise anything; it would confirm that
   * the page has stopped emphasising. So this heading is a heading.
   */
  heading: string;
  lead: string;

  pointLabel: string;
  pointName: string;
  /** In mono: coordinates are what somebody transcribes. */
  pointCoords: string;
  boxNote: string;
  noMapNote: string;

  /** The two states a layer can be in ON THIS PAGE, and nothing else. */
  liveBadge: string;
  notCheckedBadge: string;

  layers: readonly [
    ProductFunnelLayer,
    ProductFunnelLayer,
    ProductFunnelLayer,
    ProductFunnelLayer,
    ProductFunnelLayer,
  ];

  /** The live layer's own labels. */
  bandLabel: string;
  updatedLabel: string;
  /** In the «no consta» form, with the source named. Never «no hay». */
  zonesNone: string;
  /** `available: false`, which is «hoy no lo sabemos» and never «no hay». */
  zonesUnknown: string;
  /** The price of asking for a BOX and not for the coordinate, said out loud. */
  boxNotPointNote: string;

  /** The live figures two of the static layers borrow from `/v1/public/stats`. */
  loadedAreasSuffix: string;
  loadedAerodromesSuffix: string;

  orientationLabel: string;
  /** «<before><n><after>» when ENAIRE answered with polygons. */
  orientationCountedBefore: string;
  orientationCountedAfter: string;
  orientationNone: string;
  orientationUnknown: string;
  /** What the other four layers would have added, in all three branches. */
  orientationTail: string;

  /** Into the studio, so the glyph is `→`. */
  pointCta: string;
  /** Out of the product, so the glyph is `↗`. */
  viewerCta: string;
  /** The door is behind an account and the page says so, rather than pretending. */
  doorNote: string;
}

export interface AudiencePoint {
  title: string;
  text: string;
}

export interface ProductAudience {
  kicker: string;
  title: string;
  lead: string;
  points: readonly AudiencePoint[];
  foot: string;
}

export interface ProductAudiencesMessages {
  kicker: string;
  headingBefore: string;
  headingAccent: string;
  hobby: ProductAudience;
  pro: ProductAudience;
  /** The professional column's button. The hobby one is the sign-up CTA. */
  plansCta: string;
}

export interface ProductFigureMessages {
  catalogueRows: string;
  aerodromes: string;
  protectedAreas: string;
  documents: string;
}

export interface ProductMessages {
  title: string;
  description: string;
  figures: ProductFigureMessages;
  surfaces: ProductSurfacesMessages;
  journey: ProductJourneyMessages;
  funnel: ProductFunnelMessages;
  assistant: ProductAssistantMessages;
  audiences: ProductAudiencesMessages;
  logStream: LogStreamMessages;
  watchAlert: WatchAlertMessages;
}

/* ────────────────────────────────────────────────────────────────────────────
   `/login` and `/signup` — the two ACCESS pages

   The pages phase, third batch. They are not marketing and they are not the
   studio either: they are public, they carry no session, and they are what the
   English chrome has been linking to in Spanish from every English page since
   the chrome landed — the navbar's «Sign in» and two of the footer's links.

   **What is NOT translated on them, and each absence is a decision:**

   - **The provider names**, for the reason written above `AccessMessages`.
   - **`DEV_AUTH_BYPASS`**, which is the name of an environment variable and is
     read by whoever set it.
   - **The Better Auth error CODE**, printed verbatim after `Error:` — it is an
     identifier to search for, and a translated one names nothing.
   - **The API's own answers.** Neither page has any: what they show is either
     a code from the provider detour or copy from here. The pages that DO print
     a server sentence — the two public forms and the three mail landings — are
     the ones this batch could not take, because that sentence is composed in
     Python and there is no message catalogue there yet.
   ──────────────────────────────────────────────────────────────────────────── */

export interface LoginMessages {
  title: string;
  /** The `// NN / …` step. The numeral is identity; the words are copy. */
  step: string;
  headA: string;
  headB: string;
  lead: string;
  /** Prefix of the verbatim provider code. Never the code itself. */
  errorPrefix: string;
  /** The dev bypass notice. The variable's NAME stays in the markup. */
  bypassNotice: string;
  bypassCta: string;
  /** The verb the provider buttons wear on THIS screen. */
  providersVerb: string;
  noAccountBefore: string;
  noAccountCta: string;
}

export interface SignupMessages {
  title: string;
  description: string;
  step: string;
  headA: string;
  headB: string;
  /** Split around the `<strong>` and around the link — named by POSITION. */
  betaBefore: string;
  betaStrong: string;
  betaMiddle: string;
  betaLinkLabel: string;
  betaAfter: string;
  lead: string;
  /** What the free account includes. Prose, never a cap from `planes.ts`. */
  included: readonly string[];
  bypassNotice: string;
  bypassCta: string;
  providersVerb: string;
  haveAccountBefore: string;
  haveAccountCta: string;
}

/* ────────────────────────────────────────────────────────────────────────────
   THE TWO PUBLIC FORMS, and the sentence that is not ours to translate

   `/lista-de-espera` and `/contacto` are the end of the funnel: while the beta
   is closed, `lib/alta.ts` sends every sign-up call to action at the waiting
   list, so until these two existed in English the English funnel died at its
   last step. They were held back for three phases by something appendix E2
   found and had no way to fix from here:

   **A CONSENT SENTENCE DOES NOT TRANSLATE ITSELF.** Both pages ask the API for
   the sentence and paint it verbatim, because it is the string the row FREEZES
   (`consent_text`, migrations 0067 and 0085) — what has to be provable years
   later is what that person said yes to that day. Translating the page around
   it leaves an English reader ticking a box beside a Spanish paragraph;
   translating the sentence HERE would be worse, because the database would then
   record consent to a text different from the one that was shown, and nothing
   anywhere would go red. So the sentence is **not in this file and never will
   be**: it lives in `aerset_domain/messages`, signed by the owner on
   2026-08-21, and it reaches the page the only way it can — served, in the
   language of the ROUTE.

   Which is why these two pages, alone among the marketing pages, hand the API a
   locale. Everything in this block is the copy AROUND that sentence.

   ## Why the second rounds are only two of the three

   `/lista-de-espera/baja` and `/contacto/validar` are here. `…/confirmar` is
   NOT, and the reason is not cost: below its confirmation copy it paints the
   Van Westendorp study of #176, whose seventeen strings are crossed word for
   word against `aerset_domain/waitlist_survey.py` and the CHECK of migration
   0073 by `test_van_westendorp_survey.py`. That is a research INSTRUMENT and
   not interface copy — the same thing the one-click question of #177 is, and
   translating it changes what is being measured. See the report of this wave.
   ──────────────────────────────────────────────────────────────────────────── */

/**
 * The PUBLIC shell: the header and footer of `layouts/Public.astro`.
 *
 * ## Why this shell is in the catalogue and `Base.astro` still is not
 *
 * It is exactly the line the access batch drew for `Access.astro`: a shell
 * painted around a PUBLIC address may carry the language inside that address,
 * and `Base` may not, because it also serves `/p/<slug>` and the studio — whose
 * languages are the tenant's and the person's.
 *
 * And it is a shell of its own rather than the marketing chrome: measured, the
 * five files that mount `Public.astro` are exactly the five of this block and
 * nothing else. It is a second, older and much smaller chrome — three links and
 * a footer line — and merging it into `Marketing.astro` would be a redesign
 * inside a translation diff, which is the thing appendix E3 forbade for
 * «cuenta de google».
 *
 * ## What is NOT here
 *
 * - **The wordmark**, which is identity: the footer line reads
 *   `Aerset — <tagline>` and only the tagline travels.
 * - **The `href`s**, which live in the layout. They are the same in every
 *   language and are localised by `pathIn`, not by being written twice —
 *   except `/studio`, which must never take a prefix because the studio is
 *   served in the language of the ACCOUNT.
 */
export interface PublicShellMessages {
  /** The three nav labels. `navProduct` points at `/`, as it already did. */
  navProduct: string;
  navPricing: string;
  navSignIn: string;
  /** The footer line, after the wordmark and its em dash. */
  footerTagline: string;
  footerPricing: string;
  footerSignIn: string;
  footerContact: string;
  /** Only painted when there is an analytics id, i.e. something to consent to. */
  footerCookies: string;
}

/** `/lista-de-espera`. The form, its receipt, and the small print underneath. */
export interface WaitlistMessages {
  title: string;
  description: string;
  /** The kicker. The `// ` is markup; these are the words after the numeral. */
  kicker: string;
  /** The receipt after the PRG redirect. Split around the accent `<span>`. */
  doneHeadingLead: string;
  doneHeadingAccent: string;
  doneBody: string;
  /** «¿No llega? …» — split around the mail link, named by POSITION. */
  doneMissingBefore: string;
  doneMissingAfter: string;
  /** The form's headline. Two lines in the markup, the second one accented. */
  headingLead: string;
  headingAccent: string;
  lead: string;
  /**
   * What is said INSTEAD of the form when the policy cannot be fetched.
   *
   * The absence of the form is deliberate — nobody can be asked to consent to a
   * text we cannot show them — and so is saying why: a box that is not going to
   * work is worse than no box.
   */
  unavailableBefore: string;
  unavailableAfter: string;
  /** The per-IP brake, applied by the page itself. */
  errorTooMany: string;
  /** The fallback when the API fails with something that is not a `detail`. */
  errorGeneric: string;
  emailLabel: string;
  emailPlaceholder: string;
  submit: string;
  /** «02 · Qué hacemos con tu dirección». */
  smallPrintKicker: string;
  /**
   * The five bullets. Each one is a bold TERM plus a sentence, and the
   * sentences that carry a served number or the mail address are split by
   * position around it — never around a word.
   */
  purposeTerm: string;
  purposeBefore: string;
  purposeAfter: string;
  consentTerm: string;
  consentBody: string;
  retentionTerm: string;
  retentionBefore: string;
  retentionMiddle: string;
  retentionAfter: string;
  leaveTerm: string;
  leaveBefore: string;
  leaveAfter: string;
  controllerTerm: string;
  controllerBefore: string;
  controllerAfter: string;
}

/** `/lista-de-espera/baja`. One click, and one outcome per state of 0067. */
export interface WaitlistUnsubscribeMessages {
  title: string;
  description: string;
  kicker: string;
  /**
   * One heading and one body per verdict of `app_waitlist_unsubscribe`.
   *
   * **The KEYS are the database's vocabulary and are not translated**: `ok`,
   * `ya_estaba` and `invalido` are values of migration 0067, i.e. data. What is
   * translated is what each one says. A `Record` of the three, so a verdict
   * that gains a state does not compile until it has words in every language.
   */
  states: Record<UnsubscribeState, { heading: string; accent: string; body: string }>;
  /** The failure headline, two lines in the markup. */
  failureHeadingA: string;
  failureHeadingB: string;
  /** Which half of the failure it is: ours, or a link that arrived gutted. */
  failureOurs: string;
  failureNoToken: string;
  /** The rest of that paragraph, split around the mail link. */
  failureBefore: string;
  failureAfter: string;
}

/** The verdicts `app_waitlist_unsubscribe` can answer. Data, not copy. */
export type UnsubscribeState = 'ok' | 'ya_estaba' | 'invalido';

/**
 * `/avisos/baja` — the notice mail's unsubscribe (issue **#262**).
 *
 * Its own block and not a reuse of `waitlistUnsubscribe`, although the two
 * pages look alike and share their three verdicts: what they SAY is different
 * in the half that matters. The waiting list promises never to write again and
 * keeps the address as its own suppression list; this one switches a copy off
 * and says where the switch is to turn it back on, because whoever reads it has
 * an account and the bell is still there. One block with two meanings is how a
 * sentence about a suppression list ends up on a page about a preference.
 */
export interface NoticeUnsubscribeMessages {
  title: string;
  description: string;
  kicker: string;
  states: Record<UnsubscribeState, { heading: string; accent: string; body: string }>;
  /** Where the switch lives, said on every verdict including the failures. */
  backBefore: string;
  backLinkLabel: string;
  backAfter: string;
  failureHeadingA: string;
  failureHeadingB: string;
  failureOurs: string;
  failureNoToken: string;
  failureBefore: string;
  failureAfter: string;
}

/** `/contacto`. Same shape as the waiting list, and deliberately so. */
export interface ContactMessages {
  title: string;
  description: string;
  kicker: string;
  doneHeadingLead: string;
  doneHeadingAccent: string;
  doneBody: string;
  doneMissingBefore: string;
  doneMissingAfter: string;
  headingLead: string;
  headingAccent: string;
  lead: string;
  unavailableBefore: string;
  unavailableAfter: string;
  errorTooMany: string;
  errorGeneric: string;
  nameLabel: string;
  namePlaceholder: string;
  emailLabel: string;
  emailPlaceholder: string;
  messageLabel: string;
  messagePlaceholder: string;
  submit: string;
  smallPrintKicker: string;
  purposeTerm: string;
  purposeBefore: string;
  purposeAfter: string;
  validationTerm: string;
  validationBefore: string;
  validationAfter: string;
  retentionTerm: string;
  retentionBefore: string;
  retentionMiddle: string;
  retentionThen: string;
  retentionAfter: string;
  eraseTerm: string;
  eraseBefore: string;
  eraseAfter: string;
  controllerTerm: string;
  controllerBefore: string;
  /** The label of the link to the privacy page, which is NOT localised: a legal
   *  page is signed by whoever would sign its translation (§1.6, #223). */
  controllerLinkLabel: string;
  controllerAfter: string;
}

/**
 * `/acceso-limitado` — the one page whose language is CHOSEN and not routed.
 *
 * ## Why it is neither a marketing page nor a studio one
 *
 * Every other page in this catalogue answers «where does the locale come from?»
 * one of two ways: a public page reads it off its own address, and a studio
 * screen reads it off the session. This page can do neither, and appendix I7
 * measured why: it is reached by REDIRECTION and by nothing else. Better Auth's
 * `onAPIError.errorURL` is the fixed string `'/acceso-limitado'` in
 * `lib/auth.ts` — global configuration, so it cannot carry the language of the
 * page somebody started from — and the middleware sends a live session here on
 * every `/studio` request.
 *
 * So there are three arrivals and two answers:
 *
 * - **With a session** there IS a language and it is the account's
 *   (`session.locale`, migration 0096). That branch does not depend on
 *   `errorURL` at all.
 * - **With no session** —a refused sign-up, or any other Better Auth failure—
 *   the only thing that says anything about this reader is `Accept-Language`.
 *   **It is used to CHOOSE WHAT IS SHOWN and never to redirect**, which is rule
 *   A6 verbatim and the exit appendix E5 wrote as option (b): a redirect would
 *   invent an address (`/en/acceso-limitado`) that `middleware.ts` does not
 *   recognise, since it decides by raw path prefix, and would move somebody who
 *   is already stuck.
 *
 * ## What this does NOT change
 *
 * The three FACTS the page is allowed to know — `gateRefusesThem`, the Apple
 * relay domain and whether there is a session — are asked exactly as they were.
 * They are measurements about this visitor, and a measurement does not have a
 * language.
 */
export interface AccessLimitedMessages {
  title: string;
  /** The `// NN` step of the aside. Its numeral is markup; these are the words. */
  step: string;
  /** One headline per branch, in two halves: the second goes in accent. */
  appleHeadA: string;
  appleHeadB: string;
  gateHeadA: string;
  gateHeadB: string;
  failureHeadA: string;
  failureHeadB: string;
  /** The Apple relay branch: two paragraphs, each split around one `<strong>`. */
  appleBodyBefore: string;
  appleBodyStrong: string;
  appleBodyAfter: string;
  appleWayOutBefore: string;
  appleWayOutStrong: string;
  appleWayOutAfter: string;
  /** The gate answered «no» about this session. Never a verdict, always «puede». */
  gateBody: string;
  /** Neither of the above: with the beta on, the two causes cannot be told apart. */
  failureBetaBody: string;
  failureBody: string;
  /** The way out, always offered. Split around the two links. */
  retryLinkLabel: string;
  retryMiddle: string;
  contactLinkLabel: string;
  retryAfter: string;
  /** Only while there are no places: the waiting list. */
  waitlistBefore: string;
  waitlistLinkLabel: string;
  waitlistAfter: string;
  /** Better Auth's own code, printed verbatim after this label. */
  errorCodeLabel: string;
  signOut: string;
  publicSite: string;
}

/** The verdicts `app_waitlist_confirm` can answer. Data, not copy. */
export type WaitlistConfirmState = 'ok' | 'ya_estaba' | 'caducado' | 'de_baja' | 'invalido';

/** The verdicts `app_waitlist_survey_submit` can answer. Data, not copy. */
export type WaitlistSurveyState = 'ok' | 'ya_contestada' | 'sin_confirmar' | 'de_baja' | 'invalido';

/**
 * `/lista-de-espera/confirmar` — the chrome around the Van Westendorp study.
 *
 * ## This block is the page MINUS its instrument, and that subtraction is the
 * owner's decision of 2026-08-21
 *
 * Below the confirmation the page paints the pricing study of #176: a product
 * description, four price questions, three segment questions and nine option
 * labels — seventeen strings that `test_van_westendorp_survey.py` crosses word
 * for word against `aerset_domain/waitlist_survey.py` and against the `CHECK`
 * of migration 0073. That is a research INSTRUMENT, the same kind of thing the
 * one-click question of #177 is, and **translating it changes what is being
 * measured** — the precedent appendix G already applied by leaving the #177
 * question in Spanish inside an English `/studio/ajustes`.
 *
 * So the owner's ruling is served literally: the page comes out in English and
 * the instrument stays Spanish, **labelled**. None of those seventeen strings
 * are here, `WaitlistSurveyForm.astro` is not touched, and the only thing this
 * block adds is `instrumentNotice` — the line that tells an English reader why
 * the questions below are in another language.
 */
export interface WaitlistConfirmMessages {
  title: string;
  description: string;
  kicker: string;
  /** One outcome per verdict of migration 0067. Keys are data; see above. */
  states: Record<WaitlistConfirmState, { heading: string; accent: string; body: string }>;
  /** Offered only on the two verdicts a fresh sign-up can repair. */
  signUpAgain: string;
  /**
   * The line that RULES the instrument, in the reader's language.
   *
   * **Empty in the language the instrument is written in**, which is the shape
   * `product.assistant.assistantAsPublished` already uses for the regulation
   * quotation: in Spanish there is nothing to explain, and a sentence saying
   * «these questions are in Spanish» on a Spanish page is noise. The component
   * paints nothing at all for an empty string rather than an empty paragraph,
   * so the Spanish page keeps coming out byte for byte what it was.
   */
  instrumentNotice: string;
  /** One outcome per verdict of migration 0073. */
  surveyStates: Record<WaitlistSurveyState, { heading: string; accent: string; body: string }>;
  /** The survey could not be saved. Two lines in the markup, as the headline is. */
  surveyErrorHeadingA: string;
  surveyErrorHeadingB: string;
  surveyErrorBody: string;
  /**
   * What is shown when the refusal did not come from the API.
   *
   * An `ApiError` carries its own `detail` and is printed exactly as it arrives
   * — those 422s are the ~122 strings appendix F5 measured as still having no
   * stable key, so they are Spanish in every language for now and this
   * catalogue must not pretend otherwise.
   */
  surveyErrorGeneric: string;
  /** The confirmation itself failed on our side. */
  failureHeadingA: string;
  failureHeadingB: string;
  failureBody: string;
  failureAfter: string;
  retry: string;
  /** The initial state: the button, before anything has been pressed. */
  askHeadingLead: string;
  askHeadingAccent: string;
  askBody: string;
  askSubmit: string;
  /** When the link arrived with no `?t=` at all. Split around the link back. */
  noTokenBefore: string;
  noTokenLinkLabel: string;
  noTokenAfter: string;
}

/** The verdicts `app_contact_validate` can answer. Data, not copy. */
export type ContactValidateState = 'ok' | 'ya_estaba' | 'caducado' | 'invalido';

/** `/contacto/validar`. The button the mail's link leads to. */
export interface ContactValidateMessages {
  title: string;
  description: string;
  kicker: string;
  /** One outcome per verdict of migration 0085. Keys are data; see above. */
  states: Record<ContactValidateState, { heading: string; accent: string; body: string }>;
  /** Offered only on the two verdicts that can be retried by writing again. */
  writeAgain: string;
  failureHeadingA: string;
  failureHeadingB: string;
  failureBefore: string;
  failureAfter: string;
  retry: string;
  /** The initial state: the button, before anything has been pressed. */
  askHeadingLead: string;
  askHeadingAccent: string;
  askBody: string;
  askSubmit: string;
  /** When the link arrived with no `?t=` at all. Split around the link back. */
  noTokenBefore: string;
  noTokenLinkLabel: string;
  noTokenAfter: string;
}

/* ────────────────────────────────────────────────────────────────────────────
   `/studio` — THE CHROME, and the two screens of phase 1

   The studio is where the account language of migration 0096 stops being a
   `<html lang>` and starts being what somebody reads. Four things about this
   block are decisions and not shape, and each one is written where it bites.

   **1 · The locale comes from the SESSION, never from the address.** `/studio`
   carries no locale prefix and must never carry one: `middleware.ts` decides by
   raw path prefix, so `/en/studio` would be a screen with no session gate and
   with `frame-ancestors 'self'`. That frontier is not a convention — it is
   fixed by `test_i18n_routing_boundaries.py`, which enumerates the only two
   doors Astro has for minting such a route. `Studio.astro` already resolves
   `session.locale`; the screens receive it.

   **2 · It lives in THIS catalogue and not in a studio file of its own, and
   the bundle is what decided it.** Measured on the production build of
   2026-08-21, before touching anything: the whole catalogue compiles to ONE
   server chunk of 85.588 bytes (`dist/server/chunks/messages_*.mjs`) and **zero
   bytes of it reach `dist/client`**. It cannot, because the studio is SSR and
   because no island imports it — the islands take `import type` only, which is
   erased. So a second file would move nothing off the browser's side of the
   line; what it would add is a second place to look for «where does copy live»
   and a second `Record<Locale, …>` to keep in step. The thing that WOULD cost
   bytes is an island importing the catalogue (measured in the chrome wave: it
   drags `es.ts` and `en.ts`, page copy included, into the client bundle, and
   property lookups do not tree-shake), and that is prevented by handing every
   island its SLICE as a property — `AccountMenu` is 3.579 B of client JS and
   `SelectorDeEstudio` 1.916 B, and neither moves.

   **3 · A studio page has NO second route.** Step 4 of this file's header ends
   with «a second route of four lines under `pages/<locale>/`», and that is true
   of a marketing page and false here: there is no `/en/studio/cuenta` and there
   must not be. The three steps that DO apply are the first three.

   **4 · What is NOT here, and each absence is a decision.**

   - **The plan names.** «Gratis», «Piloto», «Estudio», «Productora» come from
     `PLAN_INFO` and are what the 402, the invoice and the trial-end mail call
     the plan (#65 with a passport). Same rule as `/precios`.
   - **The capability names and the counter labels.** They live in
     `capacidades.ts`, next to the table that decides what is closed, and they
     are read by CODE. Splitting them — the Spanish there, the English here — is
     literally how you end up selling «lectura automática de documentos» and
     denying «lectura de caducidades».
   - **What the API answers.** A 402, a `ConflictError` and Better Auth's own
     rejections are composed on the server, reach far more surfaces than these
     two screens, and arrive in Spanish until the Python catalogue exists. The
     screen prints what it is handed and translates nothing on the fly: a page
     that re-words a server sentence is a second authority on what happened.
   - **The one-click question of issue #177.** Its wording, its options and
     their stored values are crossed against migration 0084 in both directions
     by `test_one_click_questions.py`. It is a research INSTRUMENT, not
     interface copy: translating the question changes what is being measured,
     and it is what the panel counts next to the Van Westendorp answers.
   ──────────────────────────────────────────────────────────────────────────── */

/**
 * The groups of the studio's sidebar (#301). `panel` is a group of one — the
 * home, painted as a link with no heading — and `community` became a group of
 * its own when the rail replaced the row of four (see `studio-nav.ts`).
 */
export type StudioGroupKey = 'panel' | 'production' | 'operations' | 'compliance' | 'community';

/**
 * A section of the row, keyed by the screen it opens.
 *
 * The keys mirror the route segment, with ONE deliberate exception:
 * `/studio/normativa` is `lawCatalogue` and not `regulations`. That is not
 * taste — `test_i18n_frontier.py` refuses a catalogue key whose segments name a
 * normative surface (`normativa`, `rule`, `regulation`, `article`, `plazo`…),
 * because the i18n translates a rule's LABEL and never its text, its article or
 * its lead time. The guard is mechanical and cannot tell a nav label from a
 * rule, so the key is named for what the screen HOLDS —the catalogue of law
 * that applies to you, plus your own additions— and the label stays ordinary
 * interface copy that translates like any other.
 */
export type StudioSectionKey =
  | 'panel'
  /**
   * `/studio/spots/mapa`. It was `community` while the map carried the area's
   * name in the old row; under a sidebar group called «Comunidad» a row with the
   * same word would name nothing, so it is the map («Mapa») since #301.
   */
  | 'map'
  | 'contributions'
  | 'fly'
  | 'projects'
  | 'clients'
  | 'shoots'
  | 'storyboard'
  | 'portfolio'
  | 'flights'
  | 'equipment'
  | 'crew'
  | 'catalogue'
  | 'locations'
  | 'documents'
  | 'mir'
  | 'lawCatalogue'
  | 'training'
  /** `/studio/bolsa` (#231, F2). Only painted where `JOB_BOARD_UI` is on. */
  | 'jobBoard'
  /** `/studio/biblioteca` (ADR-060, #383). Only painted where `MEDIA_LIBRARY_ENABLED` is on. */
  | 'library'
  /**
   * `/studio/incidencias` (#239, F1). It goes in **Operación, beside Vuelos**
   * (decision 4): a report hangs off a flight, and whoever opens it is coming
   * from the logbook and not from the filing cabinet.
   */
  | 'occurrences';

/**
 * The screens of ONE shoot (#338), nested under «Rodajes» in the rail while a
 * shoot is open. Keyed by what each screen holds; the routes live in
 * `studio-nav.ts::SHOOT_SCREENS`.
 */
export type StudioShootScreenKey =
  | 'summary'
  | 'site'
  | 'sky'
  | 'filings'
  | 'crew'
  | 'checklists'
  | 'onAir';

export interface StudioNavMessages {
  /** `aria-label` of the sidebar's `<nav>`: «Secciones del estudio». */
  groupsLabel: string;
  /**
   * `aria-label` of the breadcrumb of `components/PageHeader.astro`. It is named
   * by what it ANSWERS —«dónde estás»— and not by what it is, because that label
   * is what somebody using a reader hears before the trail itself.
   */
  trailLabel: string;
  groups: Record<StudioGroupKey, string>;
  sections: Record<StudioSectionKey, string>;
  /** The screens of the open shoot, nested under «Rodajes» (#338). */
  shootScreens: Record<StudioShootScreenKey, string>;
  /** `aria-label` of that nested list. */
  shootScreensLabel: string;
}

/**
 * The account menu behind the face, and the studio selector beside the wordmark.
 *
 * The ADDRESSES stay in `AccountMenu.tsx`, which owns the three-groups-of-two
 * cap in its type; what travels is the wording, named by key. Same split the
 * marketing navbar already made with `lib/constants.ts`.
 */
export interface AccountMenuMessages {
  /** `aria-label` of the trigger — the only name the face has. */
  trigger: string;
  /**
   * The language switch inside the menu (wave 81).
   *
   * **Two lines, and the second one is not decoration**: the group's name says
   * WHAT it is and the hint says HOW FAR it reaches — the studio's screens, the
   * mails and what the API answers — because a language switch in a chrome menu
   * looks like a per-page toggle and is not one. It writes the account.
   *
   * It does not touch the three-groups-of-two cap this file's rule holds: that cap
   * is about DESTINATIONS, and this is a setting acted on in place, like the plan
   * line above it and like signing out, which is also a form and not a link.
   */
  language: {
    /** The group's name: «Idioma». */
    label: string;
    /** How far the choice reaches, on the second line. */
    hint: string;
    /**
     * The second line INSTEAD, with `DEV_AUTH_BYPASS` on.
     *
     * With the shortcut there is no `user` row to write, so the options are inert
     * — and an inert control with no reason is the «CTA a una puerta cerrada»
     * `DESIGN.md` refuses. `/studio/cuenta` §04 says the same thing at length; this
     * is the one line that fits in a menu.
     */
    bypassHint: string;
    /** Appended to a draft locale's endonym, as in the marketing selector. */
    draftMark: string;
  };
  /** Prefix of the plan line: «Plan Estudio». The plan's NAME is not copy. */
  planPrefix: string;
  groups: { you: string; organisation: string };
  entries: {
    account: string;
    profile: string;
    settings: string;
    support: string;
    publicSite: string;
    signOut: string;
  };
}

export interface StudioPickerMessages {
  /** Split around the studio's name: «Estudio activo: X. Cambiar de estudio». */
  triggerBefore: string;
  triggerAfter: string;
  heading: string;
  /** The role IN that studio. Vocabulary shared with the invite dropdown. */
  roles: { owner: string; admin: string; member: string };
}

/**
 * The studio's sidebar (#301): every word it says that is not a section's or a
 * group's name. Handed down by `Studio.astro` as a slice, never imported by the
 * island (an island that imports the catalogue drags `es.ts` and `en.ts` into the
 * browser, marketing copy included).
 */
export interface StudioSidebarMessages {
  /** `aria-label` of the brand link: «Aerset Studio, ir al panel». */
  home: string;
  /** The collapse control, with its shortcut: «Plegar o desplegar el menú (⌘/Ctrl + B)». */
  toggle: string;
  /** The phone's menu button, which opens the drawer. */
  openMenu: string;
  /** The drawer's close button. */
  closeMenu: string;
  /** The drawer's accessible title and description (Radix requires both). */
  drawerTitle: string;
  drawerDescription: string;
  /** The filter at the top of the rail: its label, its placeholder and its empty answer. */
  searchLabel: string;
  searchPlaceholder: string;
  nothingMatches: string;
  /** The theme switch in the footer. */
  theme: string;
  /**
   * The first stop of the keyboard: straight to the page, past twenty-odd rows
   * of rail that would otherwise stand between Tab and the content on every screen.
   */
  skipToContent: string;
}

export interface StudioChromeMessages {
  /** «Studio», the breadcrumb between the wordmark and the studio's name. */
  productName: string;
  /**
   * The band the studio raises for an account that has NEVER been asked.
   *
   * The same shape as the marketing one and a different sentence, because what it
   * offers is not the same act: out there it moves one address and here it writes
   * `user."preferredLanguage"` — the studio, the mails and the API's refusals, for
   * good. The sentences say which. It is read out of the OFFERED locale's
   * catalogue, exactly as the marketing one is.
   */
  localeOffer: LocaleOfferMessages;
  nav: StudioNavMessages;
  sidebar: StudioSidebarMessages;
  notices: {
    label: string;
    /** Split around the count: «Avisos: 3 sin leer». */
    unreadBefore: string;
    unreadAfter: string;
  };
  accountMenu: AccountMenuMessages;
  picker: StudioPickerMessages;
}

/* ── `/studio/cuenta` ─────────────────────────────────────────────────────────
   What is YOURS and not your organisation's. It is where the language picker
   lives, so it is the one screen that has to be legible in the language somebody
   is trying to LEAVE — which is why `LOCALE_NAMES` are endonyms and are not in
   this catalogue at all.
   ─────────────────────────────────────────────────────────────────────────── */

export interface AccountPageMessages {
  title: string;
  kicker: string;
  savedNotice: string;
  saveError: string;
  identity: {
    label: string;
    emailVerified: string;
    /** Split around the date: «Cuenta creada el 6 de agosto de 2026». */
    createdOnBefore: string;
    nameLabel: string;
    /** Split around the link to the profile. */
    nameHintBefore: string;
    nameHintLinkLabel: string;
    nameHintAfter: string;
    emailLabel: string;
    emailHint: string;
    save: string;
    bypassNotice: string;
  };
  access: {
    label: string;
    /** Split around the date: «vinculada el …». */
    linkedOn: string;
    /** When the linked accounts could NOT be read. It is not a provider name:
     *  the branch that names one is the branch that knows one. */
    unknownProvider: string;
    noPassword: string;
  };
  language: {
    label: string;
    lead: string;
    fieldLabel: string;
    /** What a draft locale wears in the dropdown, appended to its endonym. */
    draftSuffix: string;
    save: string;
    bypassNotice: string;
    notALocale: string;
    saveFailed: string;
    /** What is translated TODAY, said whole. Rewritten every phase. */
    stateOfPlay: string;
  };
  /**
   * The second channel (issue #262). It is on THIS page and not in Ajustes for
   * the reason the language block above already argues: Ajustes belongs to the
   * organisation and this belongs to the person — a studio that could switch a
   * member's mail on would be an organisation deciding what reaches a personal
   * inbox.
   */
  notices: {
    label: string;
    lead: string;
    fieldLabel: string;
    hint: string;
    save: string;
    saveFailed: string;
    bypassNotice: string;
  };
  /** Who you have blocked (App Review guideline 1.2, migration 0121). On this
   *  page and not in `/studio/spots` for the same reason the language and the
   *  notice sections are here: a block is a decision of a PERSON. */
  blocked: {
    label: string;
    lead: string;
    /** Nobody blocked. Deliberately a different sentence from `couldNotAsk`. */
    none: string;
    /** The list could not be read. Never painted as «you have blocked nobody». */
    couldNotAsk: string;
    /** The fallback when neither a signature nor an account name came back. */
    someone: string;
    since: string;
    undo: string;
    /**
     * The confirmation of an unblocking (wave 80, `borrado-dossier.md` §6.4).
     *
     * The handler already redirected with `?ok=unblocked` and **this screen
     * mounts no `<Flash>`**, so the key landed on a page that reads three
     * others by hand and not that one: the row vanished and nothing said
     * whether the server had agreed. It says what CHANGED and not «hecho»,
     * because the visible consequence — their spots coming back into the
     * map — is the thing somebody would otherwise wonder about.
     */
    undone: string;
  };
  whereThingsAre: {
    label: string;
    yours: string;
    yourOrganisations: string;
    profileTitle: string;
    profileBody: string;
    mirBody: string;
    settingsTitle: string;
    settingsBody: string;
  };
  leaving: { label: string };
}

/**
 * The delete-account island. Its own slice because it is a `client:visible`
 * island: it gets the words as a property and imports nothing from here.
 */
export interface DeleteAccountMessages {
  title: string;
  lead: string;
  open: string;
  previewFailed: string;
  /** Split around the number of documents. */
  documentsBefore: string;
  documentsAfter: string;
  subscriptionCancelled: string;
  /** Split around the number of spots, twice. */
  spotsBefore: string;
  spotsMiddle: string;
  spotsStay: string;
  spotsAfter: string;
  blocked: string;
  /** Split around the address somebody has to type. */
  confirmBefore: string;
  confirmAfter: string;
  deleteFailed: string;
  deleting: string;
  confirm: string;
  cancel: string;
}

/* ── `/studio/ajustes` ────────────────────────────────────────────────────────
   The ORGANISATION's screen. The numbers on it —every cap, every counter, every
   amount— come from `/v1/tenant`, from `capacidades.ts` and from Stripe, and
   not one of them is in this catalogue. What is here is the prose around them.
   ─────────────────────────────────────────────────────────────────────────── */

export interface SettingsPlanMessages {
  label: string;
  action: string;
  /** The subscription's state, by the value `/v1/tenant` answers. */
  status: { none: string; trialing: string; active: string; pastDue: string; cancelled: string };
  managePortal: string;
  pastDueKicker: string;
  pastDueTitle: string;
  pastDueBody: string;
  foundersKicker: string;
  foundersLeadStrong: string;
  foundersLead: string;
  /** Split around the two numbers: «Quedan 7 de 25 plazas». */
  foundersSeatsBefore: string;
  foundersSeatsMiddle: string;
  foundersSeatsAfter: string;
  foundersDecline: string;
  changePlan: string;
  tryFree: string;
  monthly: string;
  annual: string;
  perYear: string;
  perMonth: string;
  currentPlan: string;
  comingSoon: string;
  change: string;
  tryIt: string;
  previewNote: string;
  paymentNote: string;
  /** The «no incluido» panel. Its rows come from `capacidades.ts`. */
  notIncludedPrefix: string;
  /** What a usage tile says when its cap is ZERO, i.e. the plan does not bring
   *  the capability at all. NOT the pricing table's em dash: a dash on a tile
   *  of its own reads as «no lo sabemos». */
  usageNotIncluded: string;
  nothingMissing: string;
  /** Split before the plan that opens a capability. */
  openedWith: string;
  writeToUs: string;
}

export interface SettingsPublicMessages {
  label: string;
  lead: string;
  enabled: string;
  headline: string;
  headlinePlaceholder: string;
  coverage: string;
  coveragePlaceholder: string;
  contactEmail: string;
  description: string;
  save: string;
}

export interface SettingsAddressMessages {
  label: string;
  /** Split around the two addresses. */
  servedAtBefore: string;
  servedAtMiddle: string;
  servedAtAfter: string;
  beforeChanging: string;
  keepsWorkingStrong: string;
  keepsWorking: string;
  reservedStrong: string;
  reserved: string;
  goingBack: string;
  /** Split around the number of changes a year. */
  capBefore: string;
  capAfterStrong: string;
  capAfter: string;
  oneLeft: string;
  /** Split around the count: «Te quedan 2.» */
  someLeftBefore: string;
  someLeftAfter: string;
  fieldLabel: string;
  fieldHint: string;
  submit: string;
  /** Split around the role, which is API data. */
  ownerOnlyBefore: string;
  ownerOnlyAfter: string;
  /** The refusal this page composes when a non-owner posts the form anyway. */
  ownerOnlyError: string;
  previousHeading: string;
  /** Split around the date. */
  redirectsHere: string;
  /** The banner after a successful rename. */
  nowAtBefore: string;
  nowAtAfter: string;
}

export interface SettingsMembersMessages {
  /** Split around the count: «Miembros (3/5)». */
  labelBefore: string;
  labelAfter: string;
  remove: string;
  removeConfirm: string;
  cancel: string;
  /** «Tu plan X incluye N miembros.» — the plan name and the count are data. */
  planIncludesBefore: string;
  planIncludesAfter: string;
  noCap: string;
  oneSeatLeft: string;
  /** Split around the count. */
  seatsLeftBefore: string;
  seatsLeftAfter: string;
  overCap: string;
  noSeatsLeft: string;
  /** Split around the next rung's name and its member count. */
  nextRungBefore: string;
  nextRungMiddle: string;
  nextRungAfter: string;
  writeToUs: string;
  removalNote: string;
  inviteHeading: string;
  emailLabel: string;
  emailPlaceholder: string;
  roleLabel: string;
  invite: string;
  /** Split around the address the invitation went to. */
  sentBefore: string;
  sentAfter: string;
  notSentBefore: string;
  notSentAfter: string;
  pendingHeading: string;
  pendingUnreadable: string;
  pendingNone: string;
  /** Split around the date and the sender. */
  expiresOn: string;
  sentBy: string;
  resend: string;
  revoke: string;
  badRole: string;
}

export interface SettingsLeaveMessages {
  label: string;
  bypassNotice: string;
  onlyMemberKicker: string;
  /** Split around the studio's name. */
  onlyMemberBefore: string;
  onlyMemberAfter: string;
  onlyMemberWayOutBefore: string;
  onlyMemberWayOutLinkLabel: string;
  onlyMemberWayOutAfter: string;
  beforeLeaving: string;
  /** Split around the studio's name. */
  losesAccessBefore: string;
  losesAccessAfter: string;
  workStaysStrong: string;
  workStays: string;
  /** Split around the studio you land in, and around the count of the rest. */
  landsInBefore: string;
  landsInOneMore: string;
  landsInSomeMoreBefore: string;
  landsInSomeMoreAfter: string;
  onlyStudioBefore: string;
  onlyStudioStrong: string;
  onlyStudioAfter: string;
  betaDoorBefore: string;
  betaDoorStrong: string;
  betaDoorAfter: string;
  /** Split around the studio's name. */
  confirmBefore: string;
  cancel: string;
  start: string;
}

/**
 * The mobile app's credential, minted on this screen (issue #261).
 *
 * The app asks for no username and no password —the house rule— so the only way
 * in is a credential somebody already authenticated creates on a computer. What
 * is printed is the same `aex_` token the extension uses, wrapped in a
 * `aerset://link` the phone knows how to open, plus a QR of that same string
 * for the usual case: the link is on the laptop and the camera is on the phone.
 *
 * `issuedOnce` is not decoration. The plaintext exists in ONE response, the one
 * that creates it (`routes/extension.py`), and saying so on the screen is what
 * stops somebody closing the page expecting to come back for it.
 */
export interface SettingsLinkAppMessages {
  label: string;
  /** The NAME the credential is stored under, frozen on the row when minted. */
  credentialName: string;
  intro: string;
  create: string;
  panelTitle: string;
  panelIntro: string;
  issuedTitle: string;
  issuedOnce: string;
  scanHint: string;
  linkLabel: string;
  tokenLabel: string;
  qrAlt: string;
  /** Split around the link to `/studio/mir`, where credentials are revoked. */
  manageBefore: string;
  manageLinkLabel: string;
  manageAfter: string;
  failed: string;
  /**
   * WHERE the app comes from, in the state `lib/apps.ts` says it is in.
   *
   * One line and two wordings, read through the same helper the marketing
   * section reads: whoever is looking at this QR is about to go and find the
   * app, and a studio that says «beta cerrada» while the home page shows two
   * store badges is a product disagreeing with itself in the same session.
   */
  whereBeta: string;
  whereStores: string;
}

/** The storage add-on in Ajustes (packs of 50 GB, F3 of #383). `{n}`, `{gb}`,
 *  `{from}`, `{to}`, `{amount}`, `{per}` and `{max}` are replaced by the page. */
export interface SettingsStorageAddonMessages {
  /** «1 paquete» / «{n} paquetes»: `{packs}` in the sentences below is one of these. */
  packOne: string;
  packMany: string;
  kicker: string;
  title: string;
  held: string;
  none: string;
  pending: string;
  requested: string;
  fieldLabel: string;
  submit: string;
  pricesLabel: string;
  range: string;
  rangeOpen: string;
  perMonth: string;
  perYear: string;
  vat: string;
  total: string;
  proration: string;
  noDelete: string;
  invalid: string;
  reasons: {
    plan: string;
    no_subscription: string;
    trial: string;
    discounted: string;
    not_published: string;
    status: string;
  };
}

/**
 * The codes of Better Auth's organisation plugin this studio can meet from the
 * five routes its screens use (`lib/invitaciones.ts`). The plugin answers each in
 * English and that is its final message, so it is translated BY CODE; a code that
 * is not in this union falls to the screen's generic and goes to the log.
 */
export type AuthRefusalCode =
  | 'USER_IS_ALREADY_A_MEMBER_OF_THIS_ORGANIZATION'
  | 'USER_IS_ALREADY_INVITED_TO_THIS_ORGANIZATION'
  | 'INVALID_EMAIL'
  | 'YOU_ARE_NOT_ALLOWED_TO_INVITE_USERS_TO_THIS_ORGANIZATION'
  | 'YOU_ARE_NOT_ALLOWED_TO_INVITE_USER_WITH_THIS_ROLE'
  | 'YOU_ARE_NOT_ALLOWED_TO_CANCEL_THIS_INVITATION'
  | 'INVITATION_NOT_FOUND'
  | 'YOU_ARE_NOT_THE_RECIPIENT_OF_THE_INVITATION'
  | 'INVITER_IS_NO_LONGER_A_MEMBER_OF_THE_ORGANIZATION'
  | 'EMAIL_VERIFICATION_REQUIRED_BEFORE_ACCEPTING_OR_REJECTING_INVITATION'
  | 'EMAIL_VERIFICATION_REQUIRED_FOR_INVITATION'
  | 'ORGANIZATION_MEMBERSHIP_LIMIT_REACHED'
  | 'INVITATION_LIMIT_REACHED'
  | 'MEMBER_NOT_FOUND'
  | 'YOU_ARE_NOT_ALLOWED_TO_DELETE_THIS_MEMBER'
  | 'YOU_CANNOT_LEAVE_THE_ORGANIZATION_AS_THE_ONLY_OWNER'
  | 'NO_ACTIVE_ORGANIZATION'
  | 'ORGANIZATION_NOT_FOUND';

/**
 * The reason a studio's address is refused, as `lib/reserved-slugs.ts::check`
 * names it. The ids are the module's contract (they are logged, measured and read
 * by two guards), so they stay what they were and the catalogue is keyed by them.
 */
export type AddressReasonKey =
  | 'ruta'
  | 'plataforma'
  | 'infraestructura'
  | 'operacion'
  | 'confianza'
  | 'buzon'
  | 'identidad'
  | 'idioma'
  | 'generico'
  | 'corto'
  | 'numerico'
  | 'punycode'
  | 'forma'
  | 'marca'
  | 'organismo'
  | 'rol'
  | 'caracteres'
  | 'largo';

/**
 * THE STUDIO'S OWN REFUSALS, in both languages (issue #520).
 *
 * ## What changed, and the rule it lifts
 *
 * Chapter 048 kept these Spanish on purpose, and the reason was sound: the same
 * plan-cap error reaches the invitee's screen AND the API's 402, so translating
 * half of them put two languages in one error box. The owner's decision of
 * 2026-10-31 lifts it, and what makes it safe is that the translation is **whole**
 * and has ONE reader each time:
 *
 *  - the throw sites that run inside a Better Auth hook resolve the language of
 *    the person who triggered the hook (`accountLocale`), so the inviter's cap
 *    sentence is in the inviter's language and the invitee's in the invitee's;
 *  - the screens re-compose from the error's CODE and FACTS in their own session
 *    language (`reasonFor(err, generic, locale)`), so the one hook that cannot
 *    know the reader (removing somebody: the hook is handed the person BEING
 *    removed, not the administrator) still ends up in the right language on the
 *    right screen;
 *  - the API's own 402s and `ConflictError`s were already worded in the
 *    principal's language before this (`QuotaMessages`, `InvitationConflict`,
 *    `AccountConflict`, since #226), so there is no Python half to wait for; the
 *    wording here uses the same vocabulary («studio», «owner», «invite»).
 *
 * What stays as it was: the PLAN NAMES (Gratis, Piloto, Estudio, Productora) —
 * the 402, the invoice and the trial-end mail all print them — and the nouns of
 * the navigation the sentences point at, which are the English ones the screens
 * show («Settings → Plan and usage»).
 */
export interface StudioRefusalMessages {
  /** Better Auth's rejections, by its own code. */
  auth: Record<AuthRefusalCode, string>;
  team: {
    /** The plan could not be read, so the door is closed saying so. */
    planUnavailable: string;
    /** Removing the only administrator. */
    lastAdministration: string;
    /** The count of who else administers could not be read (removing). */
    administrationUnavailableRemoving: string;
    /** The count of who else is left could not be read (leaving). */
    administrationUnavailableLeaving: string;
    /** Leaving a studio while being the only person inside. */
    lastMember: string;
    /** To the INVITEE: the studio is full. The plan is not named: not theirs to know. */
    joinFull: string;
    /** To whoever INVITES: `{plan}` `{cap}` `{taken}` `{because}`. */
    capSituation: string;
    /** Appended inside `capSituation` when the studio is already over its cap. */
    capBecause: string;
    /** `{next}` `{nextCap}`. */
    capNextRung: string;
    /** Nothing above this plan to suggest. */
    capTopOfLadder: string;
    memberOne: string;
    memberMany: string;
    noCap: string;
    pendingOne: string;
    pendingMany: string;
    /** Joins the two halves of «2 members and 1 unaccepted invitation». */
    and: string;
    /** `POST /organization/update` with a slug: the address is changed from Settings. */
    addressOnlyFromSettings: string;
  };
  address: {
    unchanged: string;
    taken: string;
    /** `{n}` is the number of changes allowed per window. */
    limit: string;
    unknown: string;
    notValid: string;
    /** The generic for the address refused at signup or by a plugin route. */
    notAvailable: string;
    /** The generic for a NAME, when a category has no sentence. */
    nameNotAvailable: string;
    /** `{n}` in `corto` and `largo` is the bound. */
    reasons: Record<AddressReasonKey, string>;
  };
  accountName: {
    /** `{n}` is the bound. */
    tooShort: string;
    tooLong: string;
    noLinks: string;
  };
  /** What each sign-in provider is called where a person reads it. */
  providers: { credential: string };
}

export interface SettingsPageMessages {
  title: string;
  notSavedKicker: string;
  saved: string;
  thanks: string;
  plan: SettingsPlanMessages;
  storageAddon: SettingsStorageAddonMessages;
  public: SettingsPublicMessages;
  address: SettingsAddressMessages;
  members: SettingsMembersMessages;
  organisation: { label: string; yourRole: string };
  mirPointer: {
    label: string;
    /** Split around the link to `/studio/mir`. */
    bodyBefore: string;
    bodyLinkLabel: string;
    bodyAfter: string;
  };
  /** «Enlazar la app» — the credential the phone reads (issue #261). */
  linkApp: SettingsLinkAppMessages;
  leave: SettingsLeaveMessages;
  /** Failures composed HERE, never re-worded ones that arrive from a server. */
  errors: { leaving: string; removing: string; invitation: string; unexpected: string };
}

/* ── THE STUDIO, PHASE 2 ──────────────────────────────────────────────────────
   The screens where the WORK is, as opposed to phase 1's two, which were the
   person's. Everything the studio block above says still holds — one catalogue,
   no second route under a locale prefix, the language out of the session — and
   three things are worth reading before adding to this half.

   **1 · `PlanNotice` was the dependency, and it is paid.** Phase 1 left
   `capacidades.ts::accion` untranslated with the condition written down: «it
   goes with those five screens, and `PlanNotice` gaining a `locale` is what will
   ask for it». That component now takes a locale and composes its sentence in
   `capacidades.ts::planNotice`, so the five screens that mount it —storyboards,
   the project's board, documentos, normativa and meteo— had to land together.
   They did.

   **2 · The vocabularies did NOT move into this catalogue.** A shoot's status, a
   permit's status, a document's kind, a crew role, a repairer: they mirror an
   `enums.py` vocabulary and four tests read `lib/forms.ts` with a regex to keep
   the two sides honest. Their translation sits BESIDE the source lists in that
   file, behind `labelIn`/`optionsIn`, for the same reason `RECUENTOS` and
   `CUPOS_MENSUALES` did not get nested per locale: a guard that starts reading
   `en` as a vocabulary value is a guard that stops seeing.

   **3 · What a verdict SAYS is not interface copy.** These screens paint the
   permit engine's output, the weather assessment's concerns and the API's
   errors. The engine's factor names, a rule's title, its authority, its detail
   and its own note arrive written and are printed as they arrive — the frontier
   of `test_i18n_frontier.py` is not a convention here, it is why several of the
   obvious key names below are not the obvious ones.
   ─────────────────────────────────────────────────────────────────────────── */

/** `/studio/storyboards` — the list, one card per project. */
/** `/studio/ajustes/integraciones` — the studio's key to its Lightwake space (issue #616). */
export interface StudioLightwakeMessages {
  title: string;
  kicker: string;
  lead: string;
  adminOnly: string;
  loadError: string;
  notEnabled: string;
  notConfigured: string;
  howTitle: string;
  howBody: string;
  connectionTitle: string;
  noConnection: string;
  workspaceLabel: string;
  masked: string;
  statusValid: string;
  statusInvalid: string;
  statusUnchecked: string;
  checkedAt: string;
  quotaLabel: string;
  quotaOf: string;
  test: string;
  tested: string;
  remove: string;
  removeConfirm: string;
  removeNote: string;
  keyTitle: string;
  keyLabel: string;
  keyPlaceholder: string;
  save: string;
  replace: string;
  saved: string;
  removed: string;
  errorSave: string;
  errorRemove: string;
  errorTest: string;
  invalidNote: string;
  settingsRowTitle: string;
  settingsRowBody: string;
  settingsRowCta: string;
}

/** `/studio/ajustes/ia` — the studio's own AI provider keys (issue #612). */
export interface StudioAiMessages {
  title: string;
  kicker: string;
  lead: string;
  adminOnly: string;
  loadError: string;
  notConfigured: string;
  howTitle: string;
  howBody: string;
  providerGemini: string;
  providerOpenai: string;
  servesGemini: string;
  servesOpenai: string;
  statusValid: string;
  statusInvalid: string;
  statusUnchecked: string;
  noKey: string;
  masked: string;
  checkedAt: string;
  replace: string;
  remove: string;
  removeConfirm: string;
  save: string;
  keyLabel: string;
  keyPlaceholderGemini: string;
  keyPlaceholderOpenai: string;
  modelsTitle: string;
  modelsBody: string;
  saved: string;
  removed: string;
  errorSave: string;
  errorRemove: string;
  settingsRowTitle: string;
  settingsRowBody: string;
  settingsRowCta: string;
}

/** `/studio/ajustes/claves` — the studio's read-only API keys (issue #585). */
export interface StudioApiKeysMessages {
  title: string;
  kicker: string;
  lead: string;
  /** «2 de 5 claves vivas», split around the two counts. */
  liveCountBefore: string;
  liveCountMiddle: string;
  liveCountAfter: string;
  whatTitle: string;
  whatBody: string;
  listTitle: string;
  colKey: string;
  colLastUsed: string;
  colState: string;
  neverUsed: string;
  createdBy: string;
  stateLive: string;
  stateRevoked: string;
  revoke: string;
  revokeConfirm: string;
  revokeNote: string;
  empty: string;
  createTitle: string;
  nameLabel: string;
  namePlaceholder: string;
  create: string;
  createHelp: string;
  ceilingReached: string;
  createdTitle: string;
  /** «"{name}" está lista…» — `{name}` is replaced. */
  createdLead: string;
  copyKey: string;
  copied: string;
  createdUse: string;
  done: string;
  quotaTitle: string;
  quotaUnlimited: string;
  quotaBody: string;
  whoTitle: string;
  whoBody: string;
  adminOnly: string;
  loadError: string;
  revoked: string;
  errorCreate: string;
  errorRevoke: string;
  /** The row in `/studio/ajustes` that leads here. */
  settingsRowTitle: string;
  settingsRowBody: string;
  settingsRowCta: string;
}

export interface StudioStoryboardsMessages {
  /** The tab title and the `<h1>`. One word, one string. */
  title: string;
  kicker: string;
  lead: string;
  /** Inside `PlanNotice`: what the plan does NOT close. */
  noticeBody: string;
  loadError: string;
  emptyTitle: string;
  emptyBody: string;
  emptyCta: string;
  /** A project whose board has no frames yet. */
  notStarted: string;
  /** «3 viñetas · 2 con boceto», split around the two counts. */
  frameOne: string;
  frameMany: string;
  withSketch: string;
  lastEdited: string;
  disclaimer: string;
  /** The row's two actions and the banner (#311). */
  start: string;
  open: string;
  bannerCta: string;
  bannerRedo: string;
  bannerCost: string;
  bannerAlt: string;
  bannerNone: string;
  bannerNeedsFrames: string;
  seePlans: string;
}

/** `/studio/proyectos/[id]/storyboard` — the board itself. */
export interface StudioProjectStoryboardMessages {
  /** Also the first half of the tab title; the project's own title is data. */
  title: string;
  kicker: string;
  lead: string;
  /** The two notices, in the order the screen mounts them. */
  drawingNoticeBody: string;
  watermarkNoticeBody: string;
}

/** `/studio/documentos` — the operator's and the pilot's paperwork. */
export interface StudioDocumentsMessages {
  title: string;
  kicker: string;
  /**
   * What an insurance NAMES (issue #281): the owner's word about the paper,
   * never a claim of ours that those units are covered.
   */
  coverage: {
    label: string;
    none: string;
    pick: string;
    help: string;
    aircraft: string;
    otherKit: string;
    emptyInventory: string;
    inventoryLink: string;
    save: string;
  };
  /**
   * The standfirst changes with the plan because otherwise it LIES, and there
   * are THREE branches and not two: `unknownPlan` is «no se pudo comprobar»,
   * which is a different claim from «tu plan no lo incluye».
   */
  lead: { unknownPlan: string; reads: string; doesNotRead: string };
  expiring: {
    kicker: string;
    title: string;
    /** «caducado hace 3 días» / «en 12 días», split around the count. */
    expiredBefore: string;
    expiredAfter: string;
    inDaysBefore: string;
    inDaysAfter: string;
    /** «No cubre el rodaje del <fecha>». The date is data. */
    blocksShootBefore: string;
    unconfirmed: string;
  };
  /** A row filed under a folder this product does not have. See the screen. */
  unfiled: { label: string; storedFolder: string; body: string };
  /**
   * A folder with nothing in it. TWO strings and not one: a bare «Sin
   * documentos en esta carpeta» says what is missing and neither why it
   * matters nor what to do about it, which is half of what an empty state is
   * for (`components/EmptyState.astro`). The body is the one that earns its
   * keep here, because the folder is not a drawer: what is filed in it is what
   * the flight manual crosses against each requirement.
   */
  emptyFolder: string;
  emptyFolderBody: string;
  /** The tag beside a document. */
  expiresPrefix: string;
  unconfirmedTag: string;
  noExpiryTag: string;
  confirm: {
    kind: string;
    expires: string;
    submit: string;
    /**
     * Why this document did not come with its expiry read. FIVE sentences and
     * not one: «no se pudo leer» said to somebody whose plan never attempted it
     * turns an honest limit into an apparently broken product.
     */
    notRead: {
      failed: string;
      pending: string;
      unknownPlan: string;
      noQuotaLeft: string;
      planDoesNotRead: string;
    };
    /** «leído como «X»» — the kind's own label comes from `lib/forms.ts`. */
    readAsBefore: string;
    readAsAfter: string;
    unknownKind: string;
    /** «leídas 12 de 40 páginas · …», split around the two counts. */
    pagesBefore: string;
    pagesMiddle: string;
    pagesAfter: string;
  };
  edit: {
    summary: string;
    title: string;
    kind: string;
    person: string;
    personNone: string;
    /** The assigned person when the crew list could not be read (2026-10-02 sweep). */
    personAssigned: string;
    holder: string;
    issuer: string;
    number: string;
    issued: string;
    expires: string;
    notes: string;
    verified: string;
    submit: string;
  };
  remove: {
    /** «Se borra la ficha <título> y también el fichero subido…». */
    before: string;
    after: string;
    confirm: string;
    cancel: string;
    view: string;
    label: string;
  };
  upload: {
    label: string;
    errorKicker: string;
    noticeBody: string;
    unknownPlanLabel: string;
    unknownPlanBody: string;
    folder: string;
    kind: string;
    autoDetect: string;
    title: string;
    titlePlaceholder: string;
    file: string;
    fileHint: string;
    submit: string;
  };
  /** Composed HERE. What the API answers is printed as it arrives. */
  errors: { noFile: string };
}

/**
 * `/studio/normativa`.
 *
 * The key is `studioLawCatalogue` and NOT `studioRegulations`, for the reason
 * written beside `StudioSectionKey`: `test_i18n_frontier.py` refuses a catalogue
 * key whose segments name a normative surface, and the guard is mechanical — it
 * cannot tell a screen's name from a rule. The screen's own LABELS are interface
 * and translate; what it shows OF each entry — its title, its authority, its
 * detail, its own note about the deadline, its source — arrives from the API and
 * is printed as it arrives.
 */
export interface StudioLawCatalogueMessages {
  title: string;
  kicker: string;
  introBefore: string;
  introStrong: string;
  introAfter: string;
  /** How the screen spells out the conditions an entry carries. */
  conditions: {
    always: string;
    environment: string;
    inCtr: string;
    nearAerodrome: string;
    inProtectedArea: string;
    isNight: string;
    minWeight: string;
    /**
     * The SEVENTH condition key the engine knows, and the one this screen could
     * not name (wave 66): `describe()` fell back to the raw key, so the only
     * screen that explains to a customer what applies to them printed
     * «Entorno: URBAN · unmarked_drone_over_250g» — an English identifier and a
     * bare enum value, side by side, in a compliance product.
     */
    unmarkedOver250g: string;
    /**
     * The EIGHTH key (wave 92): the subcategories the OPERATION may fall under,
     * which is what lets the insurance rule say what RD 517/2024 art. 8 says
     * instead of firing on every flight. Its values `A1`/`A2`/`A3` travel as the
     * regulation writes them; the two below are the engine's words for «outside
     * the open category» and need a sentence.
     */
    subcategory: string;
    subcategorySpecific: string;
    subcategoryCertified: string;
  };
  house: {
    label: string;
    disabledTag: string;
    /** «5 días antes» — the figure is the API's. */
    daysBefore: string;
    /** What is put in by eye may not be painted like what was checked (#35). */
    unverifiedTag: string;
    /**
     * A deadline VERIFIED AS NON-EXISTENT, which is not the same thing as one
     * nobody has looked at (wave 66).
     *
     * `NIGHT_OPS` carries `lead_time_days = NULL` with `lead_time_verified =
     * true`: migration 0064 searched the consolidated RD 517/2024 and found the
     * word «nocturno» in no article, so the absence is a finding and not a gap.
     * On the row it looked exactly like the four rules that simply have no
     * deadline and no check — the difference lived only inside a collapsed
     * `<details>`. Verifying an ABSENCE is verifying, and this is the tag that
     * says so where the other tags are.
     */
    noDeadlineTag: string;
    activate: string;
    deactivate: string;
    reviewed: string;
    detail: string;
    source: string;
  };
  own: { label: string; empty: string; remove: string; removeConfirm: string };
  create: {
    label: string;
    noticeBody: string;
    code: string;
    entryTitle: string;
    authority: string;
    daysAhead: string;
    whenItApplies: string;
    anyEnvironment: string;
    minWeight: string;
    checklistLabel: string;
    detail: string;
    submit: string;
  };
  checklists: {
    kicker: string;
    heading: string;
    /** Split around the `<strong>` that says these are not procedures. */
    bodyBefore: string;
    bodyStrong: string;
    bodyAfter: string;
    points: string;
    disabledSuffix: string;
    sourcedTag: string;
    source: string;
    reviewed: string;
    ownLabel: string;
    ownEmpty: string;
    remove: string;
    removeConfirm: string;
    newLabel: string;
    /** The «Bloque | punto» help, split around the mono fragment. */
    newHelpBefore: string;
    newHelpFormat: string;
    newHelpAfter: string;
    name: string;
    moment: string;
    /** Keyed by `ChecklistKind`, which is the API's vocabulary. */
    kinds: { PRESHOOT: string; PREFLIGHT: string; POSTFLIGHT: string };
    description: string;
    items: string;
    itemsPlaceholder: string;
    submit: string;
  };
}

/**
 * The weather, in the two places that say it, and the one MERGE of this phase.
 *
 * `/studio/rodajes/[id]` paints `ShootWeatherPanel`, `/studio/rodajes/[id]/meteo`
 * paints the whole day, and `ForecastHoursTable` paints an hour a row. The three
 * files each carried their own copy of the same sentences — the window's three
 * outcomes, the failed lookup, the rate limit, the ceiling on what any of it may
 * claim. Everywhere else this migration copies and never merges; here it merges,
 * because two authors of one sentence about one assessment is #65 exactly, and
 * because nothing served changes: the strings are identical today, which is what
 * makes it safe.
 *
 * **Nothing here judges anything.** The window's `worst`, each hour's `worst` and
 * every concern arrive computed by the API. What the concern NAMES — «Viento»,
 * «Rachas» — is the engine's own vocabulary and stays as it arrives.
 */
export interface WeatherMessages {
  label: string;
  /**
   * Keyed by the engine's `worst` for the window. `clear` is «nada cruzó un
   * umbral genérico» and never «se puede volar»: the sentence is the ceiling.
   */
  /** `partial` (#287): nothing raised, but the forecast did not carry every
   *  column, so «nothing crosses» would read as calm. */
  window: { stop: string; caution: string; clear: string; partial: string };
  /** One hour's state, keyed by its `worst`. Also its screen-reader text. */
  hour: { stop: string; caution: string; info: string };
  /** The hourly timeline and its one sentence (#312). */
  timeline: {
    label: string;
    summaryClear: string;
    aboveLimit: string;
    toWatch: string;
    at: string;
    from: string;
    to: string;
    gustsShort: string;
    windUpTo: string;
    gustsWord: string;
    rainChance: string;
    night: string;
    legendStop: string;
    legendCaution: string;
    legendNone: string;
    legendWind: string;
    numbers: string;
  };
  rateLimitLabel: string;
  failedLabel: string;
  /** The thresholds are generic and are not this operator's aircraft. */
  ceiling: string;
  /** What `ShootWeatherPanel` says on its own. */
  panel: {
    noCoords: string;
    failedBody: string;
    beyondLabel: string;
    beyondBodyBefore: string;
    beyondBodyHorizon: string;
    beyondBodyAfter: string;
    noWindowAssessment: string;
    allDay: string;
    noConcerns: string;
    wholeDay: string;
    windMax: string;
    gustsMax: string;
    rain: string;
    temp: string;
    sunrise: string;
    sunset: string;
    /** The strip's header: «Tu franja 09:00–13:00» or the daylight fallback. */
    windowStripBefore: string;
    daylightStrip: string;
    /** «4 h sin umbral cruzado» / «2 h fuera de margen» / «1 h a vigilar». */
    hoursClear: string;
    hoursStop: string;
    hoursCaution: string;
    noHoursYetBefore: string;
    noHoursYetAfter: string;
    noHoursInWindow: string;
    columns: { hour: string; wind: string; gusts: string; rain: string; visibility: string };
    night: string;
    legend: string;
    legendNoWindow: string;
    endsAtNightLabel: string;
    endsAtNightBody: string;
    hourlyLink: string;
    /** Whose sunrise the two tiles print, next to «La luz del día»'s own (#279). */
    sunSource: string;
  };
  /** What `/studio/rodajes/[id]/meteo` says on its own. */
  page: {
    title: string;
    leadBefore: string;
    leadWindow: string;
    leadAfter: string;
    noCoordsLabel: string;
    noCoordsBodyBefore: string;
    noCoordsLinkLabel: string;
    failedBody: string;
    outOfHorizonLabel: string;
    outOfHorizonBefore: string;
    outOfHorizonHorizon: string;
    outOfHorizonAfter: string;
    windowLabel: string;
    allDay: string;
    daysLabel: string;
    hourlyUntil: string;
    noHourlyDetail: string;
    planNoticeBefore: string;
    planNoticeAfter: string;
    shootChip: string;
    windChip: string;
    gustsChip: string;
    rainChip: string;
    noHoursChip: string;
    hourByHour: string;
    outOfMarginTag: string;
    watchTag: string;
    legend: string;
    sunriseInline: string;
    sunsetInline: string;
    /** The page says one sentence more than the panel does. It is the ceiling. */
    ceilingExtra: string;
    back2: string;
  };
  /** What `ForecastHoursTable` says on its own. */
  hoursTable: {
    emptyLabel: string;
    emptyBodyBefore: string;
    emptyBodyAfter: string;
    columns: {
      hour: string;
      wind: string;
      gusts: string;
      rain: string;
      visibility: string;
      temp: string;
      assessment: string;
    };
    night: string;
    shoot: string;
    noThresholdCrossed: string;
  };
  /**
   * WHICH factor a concern is about, keyed by `flight_conditions.Factor`.
   *
   * These six words were the engine's own VALUES until 2026-08-24: `factor` was
   * the string «Viento», and the same word was the caption on screen, the
   * heading of a concern and the key `FACTOR_GLYPH` joins a glyph on. That is
   * why they are here and the `worst` verdicts are not — a verdict is the
   * engine's and stays in the colour and in the sentence beside it; the name of
   * a factor is interface.
   *
   * **The Spanish is the engine's old values, byte for byte**, so the screen
   * paints exactly what it painted before. `test_weather_factor_glyphs.py`
   * crosses these six against the enum in both directions and holds the Spanish
   * against a baseline.
   */
  factors: {
    WIND: string;
    GUSTS: string;
    RAIN: string;
    VISIBILITY: string;
    COLD: string;
    HEAT: string;
    /** Issue #287: the wind at the shoot's height, and the shear. */
    WIND_ALOFT: string;
    SHEAR: string;
  };
  /**
   * Which numerical model the forecast comes from (issue #287). The catalogue
   * of models is SERVED by the API (`WeatherForecast.models`); these are only
   * the words around it. `blendName` names `best_match`, the one model whose
   * name is a description and not a product.
   */
  models: {
    label: string;
    blendName: string;
    resolutionBefore: string;
    resolutionAfter: string;
    daysAfter: string;
    unpublishedBefore: string;
    compareLink: string;
    chooserLabel: string;
    trafficLightNote: string;
    unjudgedBefore: string;
  };
  /** The air at the shoot's height (issue #287): wind aloft, shear, density altitude. */
  air: {
    label: string;
    windAloftBefore: string;
    windAloftAfter: string;
    belowCeilingBefore: string;
    belowCeilingAfter: string;
    noHeight: string;
    shear: string;
    shearNote: string;
    density: string;
    densityNote: string;
    elevationBefore: string;
    elevationAfter: string;
    densityColumn: string;
    columnAloftBefore: string;
    columnAloftAfter: string;
  };
  /**
   * The nearest AEMET station, now (issue #287). `reasons` words the API's
   * `nowcast.reason` keys; none of them may read as calm.
   */
  nowcast: {
    label: string;
    stationBefore: string;
    distanceBefore: string;
    distanceAfter: string;
    agoBefore: string;
    agoAfter: string;
    observed: string;
    forecast: string;
    wind: string;
    gusts: string;
    temp: string;
    displayOnly: string;
    reasons: {
      not_configured: string;
      key_expired: string;
      unavailable: string;
      rate_limited: string;
      no_station: string;
    };
  };
  /**
   * The planetary Kp index (issue #240), read on the conditions screen.
   *
   * It is a block of its own and not a row of `factors` for the reason the
   * whole feature exists: **Kp is PLANETARY**, so it is not another layer of
   * this coordinate's weather, and **no verdict is derived from it** — it is
   * not an input of the engine, so it has no `worst` and no tone. What the
   * copy carries is the number, the rung of NOAA's published scale it falls on
   * and what that rung means; never a go/no-go.
   */
  kp: {
    label: string;
    /** The one-line explanation of what the index measures. */
    explanation: string;
    /** That it describes the whole planet and not this point. */
    planetary: string;
    scaleLabel: string;
    /** Below where NOAA's storm scale starts. A fact about the SCALE. */
    quiet: string;
    /** NOAA's own G rungs, keyed by the value the API serves. */
    scales: { G1: string; G2: string; G3: string; G4: string; G5: string };
    observedBefore: string;
    observedAfter: string;
    /** The lookup broke. Never rendered as a quiet magnetic field. */
    unavailableLabel: string;
    unavailableBody: string;
    /**
     * Why there is no traffic light here. It is the ceiling of this block.
     *
     * **Its name is not the obvious one**, and that is `lawCatalogue`'s lesson
     * one floor down: `test_i18n_frontier.py` refuses a catalogue key whose
     * segments name a normative surface, and `verdict` is one of them. The
     * guard is mechanical and cannot tell a rule's ruling from a sentence
     * explaining that we do not publish one, so the KEY takes the house word
     * for this shape — the same `ceiling` the block above already uses.
     */
    ceiling: string;
  };
  /** The sky states `WeatherIcon` writes beside its glyph. */
  sky: {
    clear: string;
    partly: string;
    cloud: string;
    fog: string;
    drizzle: string;
    rain: string;
    snow: string;
    storm: string;
    wind: string;
    frost: string;
    night: string;
  };
}

/** `/studio/rodajes/[id]` — the shoot's record. */
export interface StudioShootMessages {
  /** The one next thing to do (#310). */
  next: {
    label: string;
    onePending: string;
    manyPending: string;
    draftMail: string;
    preparePortal: string;
    openFilings: string;
    checklistBefore: string;
    checklistBody: string;
    checklistCta: string;
    manualTitle: string;
    manualBody: string;
    manualCta: string;
  };
  /** «Rodaje <fecha>» in the tab; the date is data. */
  title: string;
  night: string;
  /** «Faltan 4 días» / «Hace 2 días», split around the count. */
  daysToBefore: string;
  daysToAfter: string;
  daysAgoBefore: string;
  daysAgoAfter: string;
  changeStatus: string;
  /**
   * The header bar (#315 follow-up): the shoot's changeable FACTS, each showing
   * its current value, then the verbs, then «Más» with the destructive one.
   */
  facts: {
    status: string;
    operator: string;
    /** When the shoot flies under the account holder's own registration. */
    ownOperator: string;
    whenWhere: string;
    /** Screen-reader tail on a fact: «Operador: Mi registro, cambiar». */
    change: string;
    crew: string;
    more: string;
    moreLabel: string;
  };
  notSavedKicker: string;
  /** The door to Operaciones, summarised worst datum first. */
  operations: {
    kicker: string;
    open: string;
    blocked: string;
    overdueOne: string;
    overdueManyBefore: string;
    overdueManyAfter: string;
    openOne: string;
    openManyBefore: string;
    openManyAfter: string;
    inFlightBefore: string;
    inFlightAfter: string;
    allUnderWay: string;
    none: string;
  };
  manual: { kicker: string; body: string; download: string; note: string };
  checklist: {
    kicker: string;
    sections: { GEAR: string; PREFLIGHT: string };
    /** With no items the section painted a 0/0 over an empty box. The list is
     *  DERIVED from evaluating the shoot, so the empty state says where it
     *  comes from and points at Operaciones, where «recalcular» lives. */
    emptyTitle: string;
    emptyBody: string;
    emptyCta: string;
    done: string;
    mark: string;
  };
  location: {
    kicker: string;
    noCoordsBefore: string;
    noCoordsLinkLabel: string;
    /** What the shoot INHERITS from its location: the zones its areas cross,
     *  with how much of the operating area each one covers (wave 65c). */
    zonesLabel: string;
    /** The crossing could not be made — never «nothing is published». */
    zonesUnavailable: string;
    /** The location has no areas drawn, so it is assessed by its point. */
    zonesNoAreas: string;
    /** Areas drawn and nothing published over them. Still not a permission. */
    zonesNone: string;
    /** «X % del área», around the number. */
    zonesCoverageAfter: string;
    zonesEdge: string;
    zonesPartial: string;
    zonesWhole: string;
    zonesUnnamed: string;
    zonesNote: string;
    /** The link to the shoot's 3D view (#292), under the map. */
    view3d: string;
  };
  gear: {
    kicker: string;
    /**
     * The header BUTTON, which is not the panel's title (issue #255).
     *
     * «Equipo asignado» names a section you are reading; a button names the
     * act, and a row of five of them has no room for a sentence.
     */
    action: string;
    weightNote: string;
    warningsLabel: string;
    warningsLinkLabel: string;
    warningsAfter: string;
    emptyBefore: string;
    emptyLinkLabel: string;
    save: string;
  };
  crew: {
    kicker: string;
    /** The header BUTTON. See `gear.action`. */
    action: string;
    emptyBefore: string;
    emptyLinkLabel: string;
    emptyAfter: string;
    signs: string;
    noCompetency: string;
    remove: string;
    /** The two steps of removing an assignment (wave 80): what it really
     *  deletes, the destructive label and the cancel that takes its slot. */
    removeBody: string;
    removeConfirm: string;
    cancel: string;
    /** «Hay 2 pilotos y ninguno marcado…», split around the count. */
    noSignerBefore: string;
    noSignerAfter: string;
    rosterEmpty: string;
    allAssigned: string;
    addSomeone: string;
    person: string;
    role: string;
    signsHelp: string;
    assign: string;
  };
  operator: {
    kicker: string;
    /** «Este rodaje vuela bajo <nombre>, que no eres tú. …» */
    underBefore: string;
    underAfter: string;
    own: string;
    registerAnother: string;
    fliesUnder: string;
    ownRegistration: string;
    save: string;
  };
  move: {
    kicker: string;
    summary: string;
    date: string;
    project: string;
    location: string;
    isNight: string;
    notes: string;
    note: string;
    save: string;
    /** The studio's projects or locations could not be read: the save is off. */
    listsFailed: string;
  };
  fieldChecklist: { kicker: string; body: string; open: string };
  /**
   * Mobile coverage at the pilot's point, phase 1 (issue #305, dossier #291).
   *
   * A LINK to the ministry's official map plus what that map is: the coverage
   * the operators DECLARE, at ground level, not a guarantee and nothing about
   * altitude. Informational and never a gate: it is not a row of the traffic
   * light (#278), and a lack of signal decides nothing about the flight. The
   * map's name and publisher are proper nouns served by the API, not copy.
   */
  connectivity: {
    kicker: string;
    lead: string;
    /** «Mapa oficial» + the technology the API names (5G, 4G). */
    openMap: string;
    coordsLabel: string;
    coordsNote: string;
    /** The location has no coordinates: the links open the national view. */
    noCoords: string;
    honesty: string;
    sourceLabel: string;
    /** «cobertura declarada a <fecha>»: the date follows. */
    asOfBefore: string;
    needsLabel: string;
    needsNone: string;
    /** Said under the needs when there are any: the check is on site. */
    reminder: string;
    needs: {
      network_rtk: string;
      live_stream: string;
      telemetry: string;
      field_downloads: string;
    };
    reportLabel: string;
    reportNone: string;
    observed: { present: string; intermittent: string; absent: string };
    /** The note is the studio's: never shared nor added to anybody's. */
    reportPrivate: string;
    /** The button that opens the panel, and the panel's title. */
    action: string;
    panelTitle: string;
    needsLegend: string;
    needsHelp: string;
    observedLegend: string;
    observedUnset: string;
    noteLabel: string;
    noteHelp: string;
    save: string;
  };
  danger: {
    kicker: string;
    confirmBefore: string;
    confirmAfter: string;
    remove: string;
    cancel: string;
    warning: string;
  };
  /**
   * The shoot's viability panel (issue #278): one advisory state over six
   * layers, each with its source and its date. ADVICE — the labels name what
   * our sources say and never that the flight may go (#223). The per-layer
   * REASON is composed by the API in the reader's language; what lives here is
   * the interface around it.
   */
  viability: {
    kicker: string;
    lead: string;
    /** The five states, by the API's key. */
    states: {
      BLOCKED_BY_SOURCES: string;
      PAPERWORK_PENDING: string;
      CONDITIONS: string;
      UNKNOWN: string;
      NOTHING_FLAGGED: string;
    };
    /**
     * The same five, SHORT, for a layer's own row. «No hemos podido comprobarlo
     * todo» is true of the panel and wrong of one row, which is either checked
     * or not.
     */
    rowStates: {
      BLOCKED_BY_SOURCES: string;
      PAPERWORK_PENDING: string;
      CONDITIONS: string;
      UNKNOWN: string;
      NOTHING_FLAGGED: string;
    };
    /** The nine layers, by the API's key. */
    layers: {
      paperwork: string;
      airspace: string;
      infrastructure: string;
      protected_areas: string;
      a3_areas: string;
      notam: string;
      weather: string;
      geomagnetic: string;
      gnss: string;
    };
    /** The nine sources, by the API's key. Proper nouns stay as their owners write them. */
    sources: {
      aerset_catalogue: string;
      enaire_zones: string;
      miteco_iepnb: string;
      enaire_notam: string;
      open_meteo: string;
      noaa_swpc: string;
      celestrak: string;
      enaire_infrastructure: string;
      catastro_inspire: string;
    };
    /** «consultado 23/09/2026 10:02», before the date. */
    checked: string;
    /** «datos del 8 jun 2026», before the source's own date (an ENAIRE edit, a
     *  MITECO vintage, a catalogue review, a NOAA interval). */
    published: string;
    /** «Sin comprobar: meteorología, Kp», before the list of layers. */
    unknownBefore: string;
    /** The panel itself could not be composed — never read as a clean result. */
    unavailable: string;
    /** The row's way out, by where it fixes. */
    toOperations: string;
    toWeather: string;
    toLocation: string;
    /** The GNSS row's way out: the section further down this same page. */
    toGnss: string;
    /** To `/studio/rodajes/<id>/edificios`, which is where the Catastro is ASKED (#286). */
    toBuildings: string;
    /** To «Sitio y espacio aéreo», where the zones and the NOTAM are read (#338). */
    toSite: string;
    note: string;
  };
  /**
   * The shoot's header, ONE component on every screen of the shoot (#338): the
   * shoot's name as the title, one mono line of facts, ONE action by the
   * shoot's moment and the rest in a menu. The words it shares with the record
   * (statuses, the countdown halves, «Más») are read from the blocks above.
   */
  header: {
    /** `aria-label` of the line of facts. */
    metaLabel: string;
    noWindow: string;
    noPoint: string;
    today: string;
    tomorrow: string;
    yesterday: string;
    /** The one action on the day and after it. Before it, the next step's. */
    actions: { onAir: string; markShot: string; logFlight: string };
    menu: {
      statusLabel: string;
      /** Beside the status the shoot already has. */
      current: string;
      move: string;
      operator: string;
      gear: string;
      crew: string;
      manual: string;
      remove: string;
    };
  };
  /** The summary (#338): what is next, the traffic light, and what is pending. */
  summary: {
    pendingKicker: string;
    pendingLead: string;
    /** «Ir a Trámites»: the row's way out, before the screen's name. */
    goTo: string;
    gearNone: string;
    /** «2 piezas asignadas», split around the count. */
    gearCountBefore: string;
    gearCountAfter: string;
    gearWarnings: string;
    crewNone: string;
    crewCountBefore: string;
    crewCountAfter: string;
    crewNoSigner: string;
    crewNoCertificate: string;
    productionDone: string;
    productionEmpty: string;
    skyWindowBefore: string;
    skyNoWindow: string;
    skyNight: string;
    siteNoCoords: string;
    /** «2 zonas sobre el área», split around the count. */
    siteZonesBefore: string;
    siteZonesAfter: string;
    manualBody: string;
  };
  /** «Sitio y espacio aéreo» (#338): what is only here, not moved from Operaciones. */
  site: {
    lead: string;
    buildingsKicker: string;
    buildingsBody: string;
    buildingsCta: string;
    view3dKicker: string;
    view3dBody: string;
    view3dCta: string;
  };
  /** «Rodando» (#338): the day's screen, which the record's «Rodaje» mode was. */
  onAir: {
    lead: string;
    /** Not the day: split around the shoot's date. */
    notTodayBefore: string;
    notTodayAfter: string;
    manualKicker: string;
  };
  /** «Equipo y tripulación» (#338). */
  crewScreen: { lead: string };
}

/** `/studio/equipo/reparaciones` — what broke, who fixed it, what went in. */
export interface StudioRepairsMessages {
  title: string;
  kicker: string;
  /** «3 sin cerrar · 11 en total», split around the two counts. */
  openBefore: string;
  openMiddle: string;
  openAfter: string;
  noCap: string;
  leadBefore: string;
  leadLinkLabel: string;
  leadMiddle: string;
  leadStrong: string;
  leadAfter: string;
  emptyTitle: string;
  emptyBody: string;
  columns: { equipment: string; failure: string; who: string; cost: string; status: string };
  /** Who did it, when the row carries no name of its own. */
  whoFallback: { crew: string; workshop: string; operator: string };
  affectsSpecsBefore: string;
  affectsSpecsLinkLabel: string;
  affectsSpecsAfter: string;
  fromInventory: string;
  removePart: string;
  removePartBody: string;
  removePartConfirm: string;
  openTag: string;
  closedTag: string;
  edit: string;
  remove: string;
  removeBody: string;
  cancel: string;
  closeDateLabel: string;
  close: string;
  addPart: string;
  partWhat: string;
  partWhatPlaceholder: string;
  partFromInventory: string;
  partFromInventoryNone: string;
  partFromInventoryHelp: string;
  partSerial: string;
  grounded: {
    label: string;
    kicker: string;
    titleOne: string;
    titleManyBefore: string;
    titleManyAfter: string;
    body: string;
    since: string;
  };
  form: {
    label: string;
    editingLabel: string;
    /** With an empty inventory the panel has no form to paint: a repair hangs
     *  off a piece of equipment, so the first action is the inventory. */
    noGearTitle: string;
    noGearBody: string;
    noGearCta: string;
    equipment: string;
    equipmentHelp: string;
    reportedOn: string;
    closedOn: string;
    closedOnHelp: string;
    failure: string;
    workDone: string;
    repairedBy: string;
    crewMember: string;
    crewMemberHelpBefore: string;
    crewMemberLinkLabel: string;
    crewMemberHelpAfter: string;
    workshop: string;
    cost: string;
    invoiceRef: string;
    invoiceRefHelp: string;
    affectsSpecs: string;
    notes: string;
    save: string;
    create: string;
    cancel: string;
  };
  privacyNote: string;
}

/* ── `/studio/spots/[slug]` ───────────────────────────────────────────────────
   A spot's card: the community's screen, and the one with most airspace on it.

   **The section that paints the airspace answer is `airspace` and not
   `verdict`.** That is not taste — `test_i18n_frontier.py` refuses a catalogue
   key whose segments name a normative surface, and `verdict` is on the list by
   name. So the key says what the section HOLDS —which zones sit over the point,
   which protected areas, which aerodrome, and the DATE of the query— exactly the
   way `/studio/normativa` became `lawCatalogue` in phase 1.

   **What is NOT here, and each absence is a decision:**

   - **The verdict's own two sentences.** `tone.label` and `tone.hint` come from
     `components/spots/difficulty.ts`, which is ONE copy shared by four surfaces
     (this card, `/studio/volar`, the community map's legend and an author's
     public page) and is crossed by `test_proven_verdict.py`. Translating it from
     one of its four readers is how a fifth copy starts.
   - **Everything the spot's author wrote**: its name, its description, its
     notes, the notes on getting there, and every review's text and signature.
   - **The vocabulary of the tags.** `Ideal para`'s items come from
     `/v1/public/spots/vocabulary`, served by `aerset_domain.spots`. The BLOCK
     TITLES are ours and are here; the words inside them are the API's.
   - **The confirmations of `Flash.astro`** and the sentence a 402 or a
     `ConflictError` arrives with. Composed elsewhere, printed as they arrive.
   ─────────────────────────────────────────────────────────────────────────── */

/** One rung of the access scale: what it is called, and what it means. */
export interface SpotAccessRung {
  name: string;
  detail: string;
}

export interface SpotPageMessages {
  /** The body of the 404, when the slug names no spot of this community. */
  notFound: string;
  openInMaps: string;
  edit: string;
  withdraw: string;
  cancel: string;
  /** One word for two controls: a photo's and a route's. */
  deleteAction: string;
  /** The placeholder of the two free-text boxes. */
  optional: string;
  /** Heading of the section that prints what the author wrote. */
  placeLabel: string;
  /** The two refusals this page composes ITSELF before calling the API. */
  errors: {
    pickAGpx: string;
    pickAnImage: string;
  };
  /** Withdrawing the spot: what goes, counted with what is on the screen. */
  removal: {
    confirm: string;
    kicker: string;
    cardGone: string;
    /** Split around the count, in both numbers. See the header of this file. */
    photosOneBefore: string;
    photosOneAfter: string;
    photosManyBefore: string;
    photosManyAfter: string;
    tracksOneBefore: string;
    tracksOneAfter: string;
    tracksManyBefore: string;
    tracksManyAfter: string;
    ratingsOneBefore: string;
    ratingsOneAfter: string;
    ratingsManyBefore: string;
    ratingsManyAfter: string;
    pointsStay: string;
  };
  /**
   * What our two sources hold over this point, with the date of the query.
   * Never `verdict`: see the header. The verdict's own words are
   * `difficulty.ts`'s and are not translated from here.
   */
  airspace: {
    label: string;
    zonesLabel: string;
    /** Split around the floor, which is a figure the query answered. */
    zoneFloorBefore: string;
    zoneOutOfReach: string;
    protectedLabel: string;
    aerodromeLabel: string;
    /** Split around the date. A classification with no date is a claim. */
    checkedOnBefore: string;
    /** Split around the height in metres. */
    heightBefore: string;
    heightAfter: string;
    notChecked: string;
    notLegalAdvice: string;
    recheck: string;
    recheckNote: string;
  };
  access: {
    label: string;
    /** The same words as the heading, on the `<dt>` of the list. */
    modesLabel: string;
    walkLabel: string;
    parkAtThePoint: string;
    /** The five rungs, named. The NUMBER 1–5 is stored data and stays in code. */
    scale: {
      effortless: SpotAccessRung;
      easy: SpotAccessRung;
      moderate: SpotAccessRung;
      demanding: SpotAccessRung;
      hard: SpotAccessRung;
    };
  };
  photos: {
    label: string;
    /** Split before the spot's name, for the `alt` of a photo with no caption. */
    altBefore: string;
    cover: string;
    /** Split before the ordinal: «Foto 2». */
    numberBefore: string;
    uploadCover: string;
    uploadAnother: string;
    dropHint: string;
    firstPhotoPoints: string;
    /** The two steps of deleting a photograph (wave 80). **The SAME rule as
     *  the phone's**, which is the whole point of it: until this wave the web
     *  deleted on the first press and `SpotSheet.tsx` asked twice, over the
     *  same object (`borrado-dossier.md` §6.2). The sentences are the phone's
     *  own, word for word. */
    removeAsk: string;
    removeConfirm: string;
  };
  track: {
    label: string;
    /** The unit, appended to the figure. The SI symbols stay in the page:
     *  «km», «m» and «min» are the same in every language. */
    pointsAfter: string;
    download: string;
    empty: string;
    /** Split around the `<strong>` that carries the points. */
    uploadBefore: string;
    uploadStrong: string;
    uploadAfter: string;
    /**
     * Split around the two app names, which are NOT copy: they are what those
     * two things are called in every language, like the wordmark.
     */
    howToBefore: string;
    howToMiddle: string;
    dropTitle: string;
    dropHint: string;
    /** The two steps of deleting a route (wave 80). **The SAME rule as
     *  the phone's**, which is the whole point of it: until this wave the web
     *  deleted on the first press and `SpotSheet.tsx` asked twice, over the
     *  same object (`borrado-dossier.md` §6.2). The sentences are the phone's
     *  own, word for word. */
    removeAsk: string;
    removeConfirm: string;
  };
  rating: {
    /** The heading and the notice on YOUR OWN spot, where there is no form. */
    mineLabel: string;
    mineNotice: string;
    label: string;
    /** The field's name, as `errorMessage` reads it back. */
    fieldName: string;
    howWas: string;
    /** The five options. Their stored VALUES, 1–5, are not copy. */
    options: {
      five: string;
      four: string;
      three: string;
      two: string;
      one: string;
    };
    whenLabel: string;
    commentLabel: string;
    submit: string;
  };
  reviews: {
    label: string;
    empty: string;
    /**
     * Appended to the empty state for anybody who is not the author. It named a
     * POSITION until #255 —«lo de arriba es el sitio para contarlo»— and the
     * rating form it pointed at moves into a panel of its own, so what is left
     * is the reason to write one.
     */
    emptyInvite: string;
    /** Split around the count: «de 5 · 12 valoraciones». */
    averageBefore: string;
    averageOneAfter: string;
    averageManyAfter: string;
    /** The screen-reader reading of the stars: «4 de 5». */
    srOutOfFive: string;
    /** Split before the date somebody flew on. */
    flewOnBefore: string;
    noComment: string;
    /** Somebody with their public page off. Not missing data: a choice. */
    anonymous: string;
    mine: string;
    previousPage: string;
    nextPage: string;
    /** Split between the range and the total: «1–20 de 34». */
    rangeOf: string;
  };
  sidebar: {
    label: string;
    statusLabel: string;
    unverified: string;
    verified: string;
    ratingLabel: string;
    uploadedBy: string;
    /** The five block titles. What is INSIDE them is the API's vocabulary. */
    goodFor: string;
    environment: string;
    obstacles: string;
    cautions: string;
    bestTime: string;
  };
  /** Blocking the AUTHOR of this spot (App Review guideline 1.2, migration
   *  0121). It sits beside the report action because they are the two halves of
   *  the same moment, and it is worded so that neither half promises anything:
   *  what it says is what stops being VISIBLE TO YOU. */
  block: {
    summary: string;
    /** What disappears, and it is «for you» and never «from the map». */
    whatGoes: string;
    /** That the other person is not notified. Said out loud, because the value
     *  of the feature for whoever needs it is that using it is not an
     *  announcement. */
    notTold: string;
    reversible: string;
    confirm: string;
  };
  report: {
    summary: string;
    reasonLabel: string;
    /** The six reasons. Their stored values are not copy. */
    reasons: {
      dangerous: string;
      illegal: string;
      inaccurate: string;
      duplicate: string;
      spam: string;
      other: string;
    };
    detailLabel: string;
    submit: string;
  };
}

/* ── `/studio/proyectos/[id]/storyboard` ──────────────────────────────────────
   The island, and only the island: the page's own heading, its kicker and its
   `PlanNotice` are phase 2 and are not in here.
   ─────────────────────────────────────────────────────────────────────────── */

/**
 * A frame's card: its sketch, its buttons and the two arrows that reorder it.
 *
 * Its own type because `Vineta` receives THIS and not the whole board — a card
 * cannot paint a form's label, and the narrow slice is what says so.
 */
export interface BoardFrameMessages {
  /** Prefix of the sketch's `alt`. What follows is the frame's own description,
   *  which is what a person typed and is never translated. */
  sketchAltPrefix: string;
  noSketch: string;
  /** The hint that the card can be dragged. Fine pointers only: on touch the
   *  gesture is not there, so announcing it would be lying. */
  dragHint: string;
  /** The three states of one button: drawing, redrawing, drawing for the first
   *  time. One sketch at a time, on purpose. */
  drawing: string;
  regenerate: string;
  generateSketch: string;
  edit: string;
  /** `aria-label`s of the two arrows, whose faces are `↑` and `↓`. */
  moveUp: string;
  moveDown: string;
  remove: string;
  /** The two steps of deleting a frame (wave 80): what it really takes with
   *  it —the sketch, which costs money to redraw— the destructive label, and
   *  the `Cancelar` that takes the slot the bin was in. */
  removeAsk: string;
  removeConfirm: string;
  cancel: string;
}

/**
 * What went wrong, composed HERE.
 *
 * What the API answers is printed as it comes and is not in this catalogue: an
 * error `detail`, and above all the sentence a 402 carries with how many
 * sketches are left. Each of these is the fallback for when there is no such
 * sentence.
 */
export interface BoardErrorMessages {
  load: string;
  save: string;
  remove: string;
  reorder: string;
  sketch: string;
}

export interface BoardFormMessages {
  /** Split around the frame's position: «Editando la viñeta 3». */
  editingBefore: string;
  newFrame: string;
  descriptionLabel: string;
  descriptionPlaceholder: string;
  /** The four dropdowns. Their OPTIONS are not here: they come from the
   *  vocabularies of `GET /api/storyboard/{id}`, already worded. */
  fields: { shotSource: string; shotType: string; cameraMove: string; timeOfDay: string };
  /**
   * Only the drone flies, so this field is only painted for a drone.
   *
   * It is NOT what `readNumber` is called with: `@numbers` composes its refusal
   * in Spanish whatever `locale` says, so the label it receives stays Spanish in
   * `Board.tsx` with the reason written beside it. One error box, one language.
   */
  altitudeLabel: string;
  shootLabel: string;
  /** The empty option AND the trigger's placeholder: one wording for one fact. */
  shootNone: string;
  shootHint: string;
  equipmentLabel: string;
  equipmentNone: string;
  equipmentHint: string;
  notesLabel: string;
  notesPlaceholder: string;
  saving: string;
  saveChanges: string;
  addFrame: string;
  cancel: string;
}

/* ── The light of a shoot day ──────────────────────────────────────────────────
   `components/ShootLightPanel.astro` on the shoot's record, and a line of it in
   the storyboard (issue #279). Not a page: two screens paint it.

   What is NOT in here, and each absence is a decision: every HOUR and every
   ANGLE (they come from `GET /v1/geo/light`, arithmetic on the API), the
   golden- and blue-hour thresholds (served with the numbers, so a screen never
   keeps a copy of a convention), and the method's own attribution (`source`,
   written once in `aerset_domain.solar`).
   ─────────────────────────────────────────────────────────────────────────── */

/* ────────────────────────────────────────────────────────────────────────────
   LOADING — the words of a wait (issues #297 and #300)

   Painted by the navigation indicator `Base.astro` mounts on every screen that
   has the client router, and by the placeholders of the sections that arrive
   later (`components/loading/`). A slice of its own and not the studio chrome:
   `Base.astro` also serves the portfolio and the public forms, which have no
   studio chrome to borrow from.

   Every sentence says WHAT is being waited for, never that something is fine:
   a placeholder is not a result, and «still waiting» is not «nothing found».
   ─────────────────────────────────────────────────────────────────────────── */

export interface LoadingMessages {
  /** The name of the navigation indicator, announced by its `role="status"`. */
  navigating: string;
  /** The generic accessible name of a placeholder. */
  loading: string;
  /**
   * Revealed under a placeholder that has been waiting far longer than its
   * source ever takes. Worded as «still waiting» on purpose: the section may
   * still arrive, and it may also never do (an expired session, a release in
   * between), and the sentence has to be true in both cases.
   */
  slow: string;
  /** The link beside `slow`. */
  reload: string;
  /** What a deferred section says when JavaScript is off and it never arrives. */
  noScript: string;
  /** The viability panel (#278) while its six sources are asked. */
  viability: string;
  /** The weather panel, which arrives with the viability answer. */
  weather: string;
  /** The GNSS section (#288), which arrives with the same answer. */
  gnss: string;
  /** A map while its style and first tiles arrive. */
  map: string;
  /**
   * What replaces a deferred section whose request came back refused (a 5xx, or
   * the 400 of props encrypted by another release). Painted by the middleware
   * INSTEAD of the island, so it cannot name the section: it says the request
   * failed and offers the reload, never «there is nothing here».
   */
  failed: string;
  /** The same, when the session behind the request has expired. */
  sessionExpired: string;
}

export interface LightMessages {
  label: string;
  noCoords: string;
  /** The request itself failed: said, never painted as an empty day. */
  failedBody: string;
  /** The point could not be placed in a civil time: «we cannot say at what
   *  time», never «no light». */
  unavailableLabel: string;
  unavailableBody: string;
  sunrise: string;
  sunset: string;
  solarNoon: string;
  civilDawn: string;
  civilDusk: string;
  /** «sol a 45°» after the noon hour. */
  noonElevation: string;
  goldenHour: string;
  blueHour: string;
  morning: string;
  evening: string;
  /** Heading of the slot's table: «El sol en tu franja 19:30–21:00». */
  windowBefore: string;
  /** No slot recorded: the table falls back to the lit hours, on the hour. */
  daylightFallback: string;
  columns: { time: string; elevation: string; azimuth: string; shadow: string };
  /** «bajo el horizonte» in the shadow column. */
  belowHorizon: string;
  /** «× la altura», after the ratio. */
  timesHeight: string;
  /** Eight compass points, clockwise from north: N, NE, E, SE, S, SW, W, NW. */
  points: [string, string, string, string, string, string, string, string];
  compass: {
    /** Accessible name of the drawing. */
    label: string;
    /** Legend: the day's arc, the slot, the shadow at the slot's middle. */
    arc: string;
    slot: string;
    shadow: string;
  };
  /** The slot ends after civil dusk: a fact about the sky, never a verdict. */
  afterDuskLabel: string;
  afterDuskBefore: string;
  afterDuskAfter: string;
  beforeDawnLabel: string;
  beforeDawnBefore: string;
  beforeDawnAfter: string;
  /** Whether the slot touches the golden or the blue hour. */
  slotTouchesGolden: string;
  slotTouchesBlue: string;
  /** The conventions, with the degrees the API serves in between. */
  goldenConvention: string;
  blueConvention: string;
  degreesTo: string;
  zoneBefore: string;
  azimuthNote: string;
  /** Which sunrise this is, next to the weather panel's. */
  horizonNote: string;
  /** The bar of the day (#338): its name and the words of its legend. */
  bar: { label: string; night: string; day: string; golden: string; blue: string; slot: string };
  /**
   * The three sentences under the bar (#338), split around the served figures.
   * They SAY the sky; nothing here decides anything about the flight (#223).
   */
  says: {
    descendsBefore: string;
    risesBefore: string;
    /** «° a » between the two elevations of a rising or descending sun. */
    between: string;
    degreesAfter: string;
    steadyBefore: string;
    setsBefore: string;
    setsMiddle: string;
    comesUpBefore: string;
    comesUpMiddle: string;
    below: string;
    noonBefore: string;
    noonMiddle: string;
    shadowsBefore: string;
    shadowsMiddle: string;
    shadowsAfter: string;
    shadowOneBefore: string;
    shadowNone: string;
    noonShadowBefore: string;
    goldenEveningBefore: string;
    goldenEveningMiddle: string;
    goldenMorningBefore: string;
    goldenMiddle: string;
    goldenNone: string;
    end: string;
  };
  /** The summary of the fold holding the compass and the table. */
  details: string;
}

/* ── GNSS: satellites in view and DOP (issue #288) ──────────────────────────
   `ShootGnssPanel.astro`, painted from the `gnss` the viability answer serves.
   The figures, the mask, the threshold and the terrain's resolution come from
   the API; only the words around them are here. Satellite names are CelesTrak's
   and are never translated.
   ─────────────────────────────────────────────────────────────────────────── */

export interface GnssMessages {
  label: string;
  /** One line under the kicker: what the section answers. */
  lead: string;
  noCoords: string;
  /** The viability answer (which carries this section) could not be composed. */
  failedBody: string;
  /** Why there is no sky, by the API's `reason`. Never an empty table. */
  unavailable: {
    no_elements: string;
    stale: string;
    beyond_horizon: string;
    no_zone: string;
  };
  /** The four constellations, by the API's key. Proper nouns. */
  constellations: { GPS: string; GALILEO: string; GLONASS: string; BEIDOU: string };
  columns: {
    time: string;
    total: string;
    hidden: string;
    pdop: string;
    hdop: string;
    vdop: string;
  };
  /** «sin fijo» in a DOP cell: fewer than four satellites. */
  noFix: string;
  /** Summary: «Peor geometría: PDOP 1,8 a las 12:00». */
  worstBefore: string;
  worstAt: string;
  /** «Mínimo en la franja: 20 satélites». */
  fewestBefore: string;
  fewestAfter: string;
  /** «A las 07:00 quedarían menos de 4 satélites a la vista». */
  noFixBefore: string;
  noFixAfter: string;
  /** Our threshold, said as ours: «Umbral propio (no normativo): PDOP». */
  thresholdBefore: string;
  maskBefore: string;
  /** The terrain line, by `terrain.status`. */
  terrainApplied: string;
  /** «Celdas de 90 m, muestreadas cada 15° a 300, 700, 1.500 y 3.500 m…»: the
   *  figures are SERVED (`terrain`), only the words around them are here. */
  terrainCellsBefore: string;
  terrainStepBefore: string;
  terrainDistancesBefore: string;
  terrainAfter: string;
  terrainMissing: string;
  terrainOff: string;
  sky: {
    /** Accessible name of the drawing. */
    label: string;
    /** «Cielo a las 12:00, la hora de peor geometría de la franja». */
    captionBefore: string;
    captionAfter: string;
    visible: string;
    hidden: string;
    horizon: string;
    mask: string;
  };
  /** The limits, said once and plainly. */
  healthNote: string;
  pdopNote: string;
  scopeNote: string;
  /** «Órbitas descargadas el …, época mediana …». */
  orbitsBefore: string;
  epochBefore: string;
  points: [string, string, string, string, string, string, string, string];
}

/**
 * The storyboard island of `/studio/proyectos/[id]/storyboard`.
 *
 * Its own slice and a PROPERTY, like `deleteAccount`: it is a `client:load`
 * island, so importing the catalogue would drag `es.ts` AND `en.ts` — marketing
 * page copy included — into the browser bundle, because property lookups do not
 * tree-shake. The page resolves it with the account's locale and hands it down.
 */
export interface BoardMessages {
  /** While the frames are being fetched. */
  loading: string;
  frame: BoardFrameMessages;
  errors: BoardErrorMessages;
  /**
   * The way out beside a plan cap, in grey and never in `destructive`.
   *
   * WHICH of the two is said by the API and not by this screen: `upgradable`
   * travels in the 402 and is `false` when there is no plan above.
   */
  exits: { pricing: string; support: string };
  empty: { title: string; body: string };
  /** The sketch is a PROPOSAL OF WORK, and the notice is always in view. */
  sketchNotice: string;
  form: BoardFormMessages;
  /**
   * The light of the frame's shoot day (issue #279), one line under the frame.
   * The hours come from the API; only the words around them are here.
   */
  light: {
    label: string;
    golden: string;
    blue: string;
    sunrise: string;
    sunset: string;
    civilDusk: string;
    and: string;
  };
}

/* ── The assistant island ─────────────────────────────────────────────────────
   `components/agent/AgentPanel.tsx`, mounted by `Studio.astro` and therefore
   painted by all 38 screens. It is the sharpest case of the frontier this
   catalogue has: almost everything the panel SHOWS is written elsewhere, and
   only the furniture around it is copy.

   Four things are deliberately NOT in here, and each absence is a decision:

     1. **What the API answers.** The 402's `detail` — with the counter written
        by the very function that refuses — and any `error`/`message` the stream
        carries. They arrive already in the reader's language and are printed as
        they arrive. What IS here is the fallback the island writes when the
        body carried no sentence at all, and the label and the door around it.
     2. **The assistant's ANSWER.** It is Markdown from the model and is painted,
        never rewritten.
     3. **The sources.** A title, a publisher and a vintage come from
        `corpus_documents`; a passage is quoted in the language its authority
        published it in (#218). Only the section's own heading is copy — and its
        key is `sources`, not `corpusCitations`, because `test_i18n_frontier.py`
        refuses a key that names a normative surface.
     4. **The name of a tool as the API sends it.** `search_regulation` and its
        seven siblings are ids and stay in the island's own table; what travels
        here is what each one is CALLED while it is being consulted, keyed the
        way the navigation already keys the same row — `lawCatalogue`, for the
        reason written in `StudioSectionKey`.
   ─────────────────────────────────────────────────────────────────────────── */

export interface AgentPanelMessages {
  /** What the assistant is called: the closed launcher and the open header. */
  title: string;
  /** `aria-label` of the launcher — the verb, which the label does not carry. */
  open: string;
  /** `aria-label` of the dialog. The wordmark inside it is not a word. */
  dialogLabel: string;
  header: {
    /** The header while the history is open, in place of `title`. */
    historyTitle: string;
    /** Title AND accessible name: the same three words answer both. */
    newConversation: string;
    history: string;
    historyLabel: string;
    /** Title and accessible name of the same button; `restore` has two. */
    maximise: string;
    restore: string;
    restoreLabel: string;
    minimise: string;
    minimiseLabel: string;
  };
  /** The empty conversation, which is the only place that says what to ask. */
  empty: {
    lead: string;
    /** Two example questions on one line. `A1` is a category, not a word. */
    examples: string;
  };
  /** The state line while the turn is being answered, with nothing to show yet. */
  thinking: string;
  /** Prefix of «consultando rodajes». The tool's name follows it. */
  consultingPrefix: string;
  /**
   * What each tool is called while it is consulted, and afterwards on its chip.
   *
   * The KEYS are ours and the API's names are not: `search_regulation` may not
   * be a catalogue key (`test_i18n_frontier.py` refuses the segment), so the
   * island keeps the id→key table and this holds only the wording. Lower case
   * on purpose: they are read inside a sentence and inside a mono chip.
   */
  toolLabels: {
    projects: string;
    shoots: string;
    equipment: string;
    documents: string;
    flightLog: string;
    /** The regulation row, named as the navigation names it. See above. */
    lawCatalogue: string;
    aerodromes: string;
    droneCatalogue: string;
  };
  /**
   * Said BESIDE the answer when the model ran out of steps mid-turn — never
   * appended to it.
   *
   * It used to be concatenated into the bubble's text (`content + '\n\n' +
   * notice`), so a sentence the model never wrote read as part of its answer,
   * in brackets, at the end. It is chrome: it describes the TURN and not the
   * subject, and the reader has to be able to tell the two apart.
   */
  truncatedNotice: string;
  /** The live activity block, while the turn is being worked on. */
  activity: {
    /** Rótulo once there is at least one consultation under way. */
    working: string;
    /** Name of the running clock, for whoever cannot see the rotor turn. */
    busyLabel: string;
    /** Said of a consultation that could not be made at all. */
    failed: string;
    /**
     * The word «consultation», singular and plural, for the folded line that
     * stays under a finished answer («3 consultas · 4,1 s»).
     *
     * TWO STRINGS AND NEVER A FUNCTION. This catalogue travels as a PROP of an
     * Astro island, so it is serialised to JSON and a function does not survive
     * — measured in a browser on 2026-09-17: `copy.summary is not a function` on
     * hydration, and the island stops mounting, which takes the assistant's
     * launcher off the screen with nothing but a console line to say why. The
     * plural stays in the CATALOGUE, which is what the function was buying: the
     * grammar of a language is not decided in a component.
     */
    calls: { one: string; many: string };
  };
  /** Under the chips of a question the assistant asked (the `ask` event). */
  ask: {
    /** The options are the whole vocabulary. */
    pick: string;
    /** …and a typed answer is fine too (`free_text`). */
    pickOrType: string;
  };
  /**
   * The 402, which is a closed door and not a breakdown.
   *
   * Only the LABEL over it and the door under it are here. The sentence itself
   * — «Has usado las N consultas…» — is written by whoever refuses and travels
   * inside `detail`: a second copy of that figure is a number that drifts from
   * the one that says no.
   */
  planCapLabel: string;
  /** Offered only while there is a rung above; `QuotaExceeded.upgradable`. */
  planCapUpgrade: string;
  /** And at the top of the ladder, where the only door left is Soporte. */
  planCapSupport: string;
  /** Said only when the refusal carried no sentence of its own. */
  unavailable: string;
  /** Same, for a stream that reported an error with no message. */
  unfinished: string;
  /** The one failure with no server on the other end to write it. */
  connectionLost: string;
  input: {
    placeholder: string;
    label: string;
    send: string;
  };
  /** Under the box, on every turn. Not legal advice, said whole. */
  disclaimer: string;
  sources: {
    label: string;
    /** A source with neither a title of its own nor an address to show. */
    untitled: string;
  };
  /** The thumbs and the optional «por qué» (issue #103). */
  feedback: {
    question: string;
    usefulLabel: string;
    useful: string;
    notUsefulLabel: string;
    notUseful: string;
    reasonPlaceholder: string;
    reasonLabel: string;
    sendLabel: string;
    send: string;
    thanks: string;
  };
  /** The list of conversations and the three actions on a row (#139, #197). */
  history: {
    empty: string;
    /** The list is being read: said, so an empty list is never shown meanwhile. */
    loading: string;
    /**
     * The list could not be read. A different sentence from `empty` on purpose:
     * «no conversations» and «could not read them» are two different facts.
     */
    loadFailed: string;
    /** The promise, written where the list is read. */
    privacy: string;
    nameLabel: string;
    nameHint: string;
    /** The badge on your own thread once it is shared, and on somebody else's. */
    shared: string;
    readOnly: string;
    /** The three confirmations, which are also the three button titles. */
    share: string;
    cancel: string;
    delete: string;
    rename: string;
    /** Split around the conversation's title: «Renombrar «X»». */
    renameBefore: string;
    renameAfter: string;
    deleteBefore: string;
    deleteAfter: string;
    shareBefore: string;
    shareAfter: string;
    unshareBefore: string;
    unshareAfter: string;
    shareTitle: string;
    unshareTitle: string;
    /**
     * The one sentence this list did not have: a deletion that DID NOT happen
     * (wave 80, `borrado-dossier.md` §6.5).
     *
     * The panel checked the status and returned in silence, so the row came
     * back on the next `loadSessions()` and nothing said why — which reads
     * exactly like a deletion that worked and then undid itself. The refusal's
     * own `detail` is preferred over this one when the route sends it; this is
     * what is left when there is no server on the other end to write one, the
     * same division `connectionLost` already makes for the chat.
     */
    deleteFailed: string;
  };
}

/* ── `/studio/rodajes/[id]/operaciones` ───────────────────────────────────────
   The screen that legalises a flight, and the biggest single block of copy in
   the studio. Four things about it are decisions and not shape.

   **1 · Everything a SERVER hands it stays as it arrives.** A permit's `title`
   and its `authority`, a rule code, an error's `detail`, a NOTAM's text and its
   `notes`, ENAIRE's `attribution`, a location's or a person's name, a checklist
   item's `label`, the assistant's answer, its citations and its disclaimer.
   None of them is here. The screen prints what it is handed and re-words
   nothing: a page that translates a server sentence is a second authority on
   what happened, and on THIS screen the sentence is what somebody files.

   **2 · What the AUTHORITIES call a thing keeps its name.** `NOTAM`, `UAS`,
   `AMSL`, `AGL`, `CTR`, `UTC`, `WGS-84`, `AIP`, `AD 2.18`, `ENAIRE`, `MIR`,
   `A1/A3`, `VLOS/EVLOS/BVLOS`. An acronym translated names nothing, and the
   sight modes travel through `optionsIn('operationTypes', …)` in `forms.ts`,
   which is where that decision is written down.

   **3 · `obstacleKinds` is the one table whose ENGLISH is the source.** ENAIRE
   publishes obstacle types in English (`Building`, `Crane`, `Grain Elevator`)
   and the Spanish side is OUR translation of them, so `en` repeats the value
   the API sent. It reads like a redundancy and it is the opposite: the day
   ENAIRE renames a type, the untranslated fall-through in the page shows the
   new name and this table is what has to catch up.

   **4 · What is NOT here.** The four plan names, the `// NN` numeral, the
   wordmark, the unit symbols (`m`, `km`, `g`, `MHz`, `kHz`), the ENAIRE Drones
   brand and the `NOTAM` heading — a value duplicated per locale is a value that
   drifts per locale.
   ─────────────────────────────────────────────────────────────────────────── */

/** The two facts an operator may have typed in, named inside a sentence. */
export interface OperationsFactMessages {
  weight: string;
  class_marking: string;
}

/** The pinned strip: the verdict, summed up from what the cards already say. */
export interface OperationsStripMessages {
  /** Counted noun after the figure: «3 impedimentos». */
  impedimentOne: string;
  impedimentMany: string;
  overdueOne: string;
  overdueMany: string;
  /** After the figure, the three states of the filings. */
  toFile: string;
  inProgress: string;
  nothingComputed: string;
  /** After the figure. With no height set, the zones are only counted. */
  zonesSetHeight: string;
  zonesReach: string;
  /** «No consta» and never «no hay»: it is what ENAIRE answered, not the sky. */
  noZoneAtYourHeight: string;
  zonesToCheck: string;
  /** The denominator of «2 de 7 NOTAM», so a 0 is not read as «no hay». */
  outOf: string;
  /** The height and the window everything above was filtered with. */
  noHeight: string;
  noWindow: string;
}

/**
 * The impediments, apart and above everything.
 *
 * «Requisitos que no cumple» and NOT «no es legal»: what the engine checks are
 * rules against this date, this place, this height and this aircraft, and that
 * can be stated whole. The ruling on legality is not ours to give.
 */
export interface OperationsBlockerMessages {
  title: string;
  /** Split around the facts the impediment leans on. */
  leansOnBefore: string;
  leansOnAfter: string;
  notPaperwork: string;
}

export interface OperationsMapMessages {
  label: string;
  /** The way to the buildings page (#280), a `.btn-line` under the map. */
  buildingsLink: string;
  /** Split around the link to the locations screen. */
  noCoordinates: string;
  noCoordinatesLinkLabel: string;
  addCoordinates: string;
  /** Split around the `<strong>` that stops the first half reading as permission. */
  noneOnRecordBefore: string;
  noneOnRecordStrong: string;
  noneOnRecordAfter: string;
  /** The three verdicts of a zone, plus the undecidable one. */
  setTheHeight: string;
  reachesYouAt: string;
  doesNotReachYouAt: string;
  amslCheckIt: string;
  /** The label of a zone's own conditions page, when it publishes one. */
  conditions: string;
  /** Split around the estimated elevation. */
  terrainBefore: string;
  terrainAfter: string;
  openEnaire: string;
}

/** The four fields that bound every verdict on the screen, and the MIR door. */
export interface OperationsFormMessages {
  label: string;
  lead: string;
  startTimeLabel: string;
  endTimeLabel: string;
  /** Read twice: as the field's label and as the name in the number's refusal. */
  maxHeightLabel: string;
  kindLabel: string;
  /** Split around the community, which is data. */
  regionLabel: string;
  regionLinkLabel: string;
  save: string;
  interiorLabel: string;
  /** Split around the link to the law catalogue, which is where the source is. */
  interiorBefore: string;
  interiorLinkLabel: string;
  interiorAfter: string;
  coordinatesLabel: string;
  openMirForm: string;
}

export interface OperationsNotamMessages {
  /** «2 de 7 pueden alcanzar este vuelo», split around both figures. */
  outOf: string;
  canReach: string;
  lead: string;
  /** Appended to the lead when a bound is missing. Both start with a space. */
  noTimes: string;
  noHeight: string;
  noneInside: string;
  /** After the figure, in the `<summary>` of what was set aside. */
  setAside: string;
  /** Split around the clause that only appears when something could not be bounded. */
  footnoteBefore: string;
  footnoteUnbounded: string;
  footnoteAfter: string;
}

export interface OperationsObstacleMessages {
  label: string;
  /** Split around the `<strong>`: an empty survey is not a clear sky. */
  noneSurveyedBefore: string;
  noneSurveyedStrong: string;
  noneSurveyedAfter: string;
  /** An obstacle ENAIRE sent with no type at all. */
  unnamed: string;
  /** The row's figures: «12 m alto · cima 340 m · a 1,2 km · balizado». */
  tall: string;
  top: string;
  atDistance: string;
  lighted: string;
  /** Split around the metres: the number that decides over it or around it. */
  sticksUpBefore: string;
  sticksUpAfter: string;
  youFlyOverItBy: string;
  /** Split around the two counts: «Los 5 más altos de 40 censados». */
  tallestBefore: string;
  tallestMiddle: string;
  tallestAfter: string;
  /** Split around the `<strong>`. */
  footnoteBefore: string;
  footnoteStrong: string;
  footnoteAfter: string;
}

export interface OperationsPermitMessages {
  label: string;
  recalculate: string;
  /** Split around the `<strong>` disclaimer and the link to ENAIRE Drones. */
  leadBefore: string;
  leadStrong: string;
  leadMiddle: string;
  leadAfter: string;
  /** Why the paperwork got heavier: with no aircraft the weight is unknown. */
  noDroneTitle: string;
  noDroneBefore: string;
  noDroneLinkLabel: string;
  noDroneAfter: string;
  /** Where the figures a verdict leans on came from. Attribution, not adjective. */
  dataOriginLabel: string;
  dataOriginBefore: string;
  dataOriginAfter: string;
  /** The gaps of one aircraft's row, each said rather than left blank. */
  noWeight: string;
  noClassRecorded: string;
  ownFigures: string;
  originNotRecorded: string;
  reviewGearLinkLabel: string;
  reviewGearAfter: string;
  noneApplicable: string;
  /** Split around the facts THIS filing leans on. */
  leansOnBefore: string;
  leansOnAfter: string;
  /** Before the date, on the tag. */
  expiredOn: string;
  dueBy: string;
  markFiled: string;
  markApproved: string;
  /** Link to the written letter or portal text (#313). */
  draftEmail: string;
  draftPortal: string;
  /** Before the file number the operator was given. */
  referencePrefix: string;
  detailSummary: string;
  statusLabel: string;
  referenceLabel: string;
  notesLabel: string;
  save: string;
}

/** The crew, on the screen the prior notice is filed from (issue #114). */
export interface OperationsCrewMessages {
  label: string;
  /** Split around the link to the MIR record. */
  noCastBefore: string;
  noCastLinkLabel: string;
  noCastAfter: string;
  signs: string;
  noCertificate: string;
  /** Split around the number of pilots. */
  noSignerBefore: string;
  noSignerAfter: string;
  /** Split around the operator's name, which is data. */
  operatorBefore: string;
  operatorAfter: string;
  ownRegistration: string;
  fixTheCast: string;
  changeTheCast: string;
}

export interface OperationsAerodromeMessages {
  label: string;
  heliport: string;
  aerodrome: string;
  /** The 8.33 kHz designator, appended to the figure. `MHz` is a unit symbol. */
  channelSuffix: string;
  /** Split around the link to the AIP, which is the authority here. */
  aipBefore: string;
  aipLinkLabel: string;
  aipAfter: string;
  /** Before the dataset's vintage. */
  datasetPrefix: string;
  nearbyNote: string;
  enaireFrequencyLabel: string;
  channelNote: string;
}

/**
 * VOLMET: where the aeronautical weather bulletin is on the air.
 *
 * The THIRD frequency provenance of this screen, and its copy is separate from
 * `OperationsAerodromeMessages` for the same reason the types are separate: that
 * one answers «¿a quién llamo?» and this one answers «¿dónde escucho el
 * informe?». Nobody answers on a VOLMET — it is a continuous broadcast — so not
 * one of these sentences may read as a contact.
 *
 * **`channelSuffix` and `channelNote` are NOT repeated here.** The 8.33 kHz
 * designator is one fact and it already has one redaction, in the block above;
 * a second copy of it is two sentences that drift the day somebody improves one.
 * The template reads them from there, with a comment at the seam.
 */
export interface OperationsVolmetMessages {
  label: string;
  /** What the service IS, said before any figure appears. */
  lead: string;
  /** Above the nearest station's figure. */
  nearestLabel: string;
  /** Before «H24 · CNS», the hours and the broadcast period as the AIP prints them. */
  serviceLabel: string;
  /** Before the list of aerodromes whose report goes out on that frequency. */
  broadcastsLabel: string;
  /**
   * THE CAVEAT, and it goes beside the figure rather than in a footnote.
   *
   * Two things it has to say and both are measured facts: the distance is to the
   * AIRPORT THAT NAMES the station and not to the transmitter, whose position
   * the AIP does not publish; and VHF coverage is line of sight, so it is not a
   * radius around that airport and the nearest station is where to start
   * listening rather than what will be heard.
   */
  coverage: string;
  /** After the count, on the `<summary>` that keeps the other five reachable. */
  othersSummary: string;
  /** Split around the link to the AIP, which is the authority for every figure. */
  sourceBefore: string;
  sourceAfter: string;
  /** Before the day the six rows were contrasted against that document. */
  reviewedPrefix: string;
  /** Before the source of the COORDINATES, which is a different dataset from
   *  the frequencies and is therefore named on its own line. */
  coordinatesPrefix: string;
}

/**
 * The assistant. It explains, it does not decide.
 *
 * The last five are written by the BROWSER, and they reach it as `data-`
 * attributes rather than through an import: a client module that imports the
 * catalogue drags both locales into the bundle, page copy included.
 */
export interface OperationsAssistantMessages {
  label: string;
  /** Split around the `<strong>` disclaimer. */
  leadBefore: string;
  leadStrong: string;
  leadAfter: string;
  cta: string;
  preliminary: string;
  sources: string;
  generating: string;
  failed: string;
  unexpected: string;
}

export interface OperationsPageMessages {
  /** The document's title, before the shoot's date. */
  title: string;
  /** The `<h1>`, which this screen writes in capitals. */
  heading: string;
  /** Split around the link to the shoot's record. */
  leadBefore: string;
  leadLinkLabel: string;
  leadAfter: string;
  /** Fail-closed: ENAIRE not answering is not «aquí no hay nada». */
  airspaceUnavailable: string;
  factLabels: OperationsFactMessages;
  /** How the facts are joined when there is more than one. */
  factsAnd: string;
  /** ENAIRE's obstacle types. See point 3 of the block above. */
  obstacleKinds: Record<string, string>;
  strip: OperationsStripMessages;
  blockers: OperationsBlockerMessages;
  /** Split around the count, in the banner above the grid. */
  overdueBanner: { one: string; manyAfter: string };
  map: OperationsMapMessages;
  operation: OperationsFormMessages;
  notam: OperationsNotamMessages;
  obstacles: OperationsObstacleMessages;
  permits: OperationsPermitMessages;
  /** `emptyTitle`/`emptyBody`/`emptyCta`: with no filings there is nothing to
   *  tick, and this section used to paint a 0/0 over an empty list. The CTA is
   *  the same `intent="evaluate"` POST `// 06` carries. */
  checklist: {
    label: string;
    emptyTitle: string;
    emptyBody: string;
    emptyCta: string;
    done: string;
    mark: string;
  };
  flightManual: { label: string; lead: string; download: string };
  crew: OperationsCrewMessages;
  aerodromes: OperationsAerodromeMessages;
  volmet: OperationsVolmetMessages;
  assistant: OperationsAssistantMessages;
}

// And ONE line in `Pages`:
//   studioOperations: OperationsPageMessages;

/**
 * The confirmation after a POST-redirect-GET, keyed by the `?ok=` value.
 *
 * ## Why it is a block of its own and not one per screen
 *
 * Twenty studio screens redirect into `Flash.astro`, and they share these
 * fifteen sentences precisely so that «Guardado» reads the same everywhere. One
 * copy per screen is the split #65 is about, and it would be fifteen sentences
 * times twenty.
 *
 * ## The keys are the URL's values, and that is deliberate

 * `?ok=recomprobado` is what the handler redirects to, so the key is that word
 * and not a translation of it: a key that drifted from the redirect would show
 * nothing at all, which is the quiet failure — the action worked and the page
 * simply reappears, which is the very thing this component exists to prevent.
 */
/**
 * The PAGER of the studio's server-rendered lists (issue #298): a `<nav>` of
 * links, first on the catalogue. Not a page — every list that paginates paints
 * it — so it is a shared block, resolved once by the screen and handed to
 * `components/Pagination.astro`.
 *
 * «página 2 de 3» is two strings and two figures, never a function: the
 * catalogue is data (`test_catalogue_is_data.py`).
 */
/** The confirmation a row delete asks IN THE ROW (`RowDelete.astro`), never a
 *  browser `confirm()`: `DESIGN.md` forbids it because Enter walks through it
 *  unread. The QUESTION is each screen's own (it names what goes); these are the
 *  two controls every row shares. */
export interface RowDeleteMessages {
  confirm: string;
  cancel: string;
  /** Closes a refusal shown in the row. */
  understood: string;
}

export interface PaginationMessages {
  /** The `<nav>`'s accessible name: which control this is, not what it does. */
  navLabel: string;
  previous: string;
  next: string;
  /** «página » + 2 + « de » + 3, after the result count. Lower case: it follows a «·». */
  pageBefore: string;
  pageOf: string;
  /** A number's accessible name: «Página » + 3. The visible text is the bare figure. */
  goToPageBefore: string;
  /** What a screen reader says for «…», the numbers the window leaves out. */
  gap: string;
}

export interface FlashMessages {
  saved: string;
  created: string;
  updated: string;
  deleted: string;
  permit: string;
  checklist: string;
  equipment: string;
  evaluated: string;
  published: string;
  read: string;
  track: string;
  photo: string;
  weighed: string;
  proposed: string;
  createdProposed: string;
  ticket: string;
  message: string;
  rechecked: string;
  /** A block landed. It says the EFFECT and not «done»: the card the person
   *  was looking at has just stopped existing for them, so the redirect lands
   *  somewhere else and the sentence has to explain why. */
  blocked: string;
  unblocked: string;
}

/* ══════════════════════════════════════════════════════════════════════════
   THE STUDIO, phase 3 · batch A: the fifteen screens where the WORK is kept
   ══════════════════════════════════════════════════════════════════════════

   Same rule as phases 1 and 2 and it is worth reading once for all fifteen:
   these are pages in every sense `Pages` cares about — they own copy and they
   are looked up by name — and in exactly one sense they are not, because there
   is no second route under a locale prefix and there must not be. The studio's
   language is the ACCOUNT's, resolved once per render from the session.

   ## What is NOT in these blocks, and each absence is a decision

   - **The vocabularies of `lib/forms.ts`.** A project's status, a shoot's, an
     equipment category, a permit's status, a crew role, a document kind: they
     mirror `enums.py` and four tests read that file with a regex anchored on
     its list shape, so their translations sit BESIDE the source lists behind
     `labelIn`/`optionsIn`. Nesting a locale inside them is a guard that stops
     seeing.
   - **`SPAIN_REGIONS`.** The INE's own long forms, which have to match the
     ministry form's option text character for character. A value, not a label.
   - **Anything the API answers.** The open-category summary of a catalogue
     record, the engine's verdicts and its requirement lines, a rule's title and
     its organism, a checklist item's own text, an operator warning's sentence:
     they arrive composed and are painted as they arrive. That frontier is
     `test_i18n_frontier.py`'s and it reaches the NAME of a key, which is why
     nothing here is called `regime`, `verdict` or `plazo`.
   - **The acronyms.** MIR, A1/A2/A3, STS, C0–C4, VLOS/EVLOS/BVLOS, ENAIRE,
     AESA. They are what the authority calls them and a translated acronym names
     nothing.
   ══════════════════════════════════════════════════════════════════════════ */

/** `/studio/clientes` — the client book (issue #46). */
/** The media library (ADR-060, epic #383): the studio's photo and video originals. */
export interface StudioLibraryUploaderMessages {
  choose: string;
  hint: string;
  preparing: string;
  uploading: string;
  finishing: string;
  done: string;
  failed: string;
  cancel: string;
  cancelled: string;
  seePlans: string;
  typeNotTaken: string;
  tooBigBefore: string;
  tooBigAfter: string;
  network: string;
}

export interface StudioLibraryMessages {
  title: string;
  kicker: string;
  countersLabel: string;
  storageLabel: string;
  reservedBefore: string;
  reservedAfter: string;
  downloadsLabel: string;
  downloadsNote: string;
  fullKicker: string;
  fullTitle: string;
  fullBody: string;
  fullAction: string;
  uploadButton: string;
  limitsBefore: string;
  limitsMiddle: string;
  limitsAfter: string;
  privacyNote: string;
  filtersLabel: string;
  filterAll: string;
  filterPhotos: string;
  filterVideos: string;
  emptyTitle: string;
  emptyBody: string;
  kindPhoto: string;
  kindVideo: string;
  play: string;
  view: string;
  download: string;
  remove: string;
  removeQuestion: string;
  cannotPlay: string;
  uploader: StudioLibraryUploaderMessages;
}

export interface StudioClientsMessages {
  title: string;
  kicker: string;
  /** The counter reads `3/10 clientes`, so only the noun is copy. */
  countSuffix: string;
  nameableOne: string;
  nameableManyBefore: string;
  nameableManyAfter: string;
  limitKicker: string;
  limitTitleBefore: string;
  limitTitleAfter: string;
  limitBody: string;
  limitAction: string;
  emptyTitle: string;
  emptyBody: string;
  /** Why the list is being shown instead of a record. See `lib/clients.ts`. */
  openFailedNotFound: string;
  openFailedOther: string;
  columns: {
    client: string;
    taxId: string;
    projects: string;
    portfolio: string;
  };
  named: string;
  notNamed: string;
  open: string;
  form: {
    label: string;
    name: string;
    nameHelp: string;
    taxId: string;
    contactName: string;
    email: string;
    phone: string;
    address: string;
    notes: string;
    portfolioCheck: string;
    submit: string;
  };
}

/** `/studio/clientes/<id>` — one client's record. */
export interface StudioClientMessages {
  kicker: string;
  namedTag: string;
  notNamedTag: string;
  saved: string;
  /** The kicker of the CIF/NIF advisory. Its sentence is the API's. */
  warningKicker: string;
  name: string;
  taxId: string;
  contactName: string;
  email: string;
  phone: string;
  address: string;
  notes: string;
  portfolioLabel: string;
  portfolioCheck: string;
  portfolioBody: string;
  /** «Hoy se nombra en <strong>su único proyecto</strong>.» */
  namedInAllBefore: string;
  namedInAllOne: string;
  namedInAllManyBefore: string;
  namedInAllManyAfter: string;
  namedInAllAfter: string;
  /** «Hoy se nombra en <strong>2 de 5</strong> proyectos suyos; …» */
  namedInSomeBefore: string;
  namedInSomeMiddle: string;
  namedInSomeAfter: string;
  save: string;
  workLabelBefore: string;
  workLabelAfter: string;
  workEmpty: string;
  confidential: string;
  dangerLabel: string;
  dangerBody: string;
  dangerCta: string;
  deleteNoProjects: string;
  /** «<strong>3 proyectos</strong> quedarán sin cliente. …» */
  deleteSomeStrongOne: string;
  deleteSomeStrongManyBefore: string;
  deleteSomeStrongManyAfter: string;
  deleteSomeOne: string;
  deleteSomeMany: string;
  deleteConfirm: string;
  deleteConfirmUnlink: string;
  cancel: string;
}

/** `/studio/proyectos` — the project list. */
export interface StudioProjectsMessages {
  title: string;
  kicker: string;
  countSuffix: string;
  clientsLink: string;
  limitKicker: string;
  limitTitleBeforeOne: string;
  limitTitleAfterOne: string;
  limitTitleBeforeMany: string;
  limitTitleAfterMany: string;
  limitBody: string;
  limitAction: string;
  /** «2 proyectos tienen el cliente escrito a mano…» */
  handTypedOne: string;
  handTypedManyBefore: string;
  handTypedManyAfter: string;
  emptyTitle: string;
  emptyBody: string;
  /** Why the list is being shown instead of a project. See `lib/projects.ts`. */
  openFailedNotFound: string;
  openFailedOther: string;
  columns: { title: string; status: string; client: string };
  noRecordTag: string;
  addShoot: string;
  storyboard: string;
  open: string;
  form: {
    label: string;
    title: string;
    status: string;
    client: string;
    noClient: string;
    searchPlaceholder: string;
    emptyText: string;
    optional: string;
    createRecord: string;
    confidential: string;
    logline: string;
    submit: string;
  };
}

/** `/studio/proyectos/<id>` — one project's record. */
/** Issue #615: «Pensar ideas en Lightwake», the brief that opens a Lightwake project. */
export interface LightwakeIdeasMessages {
  kicker: string;
  titleShoot: string;
  titleProject: string;
  bodyShoot: string;
  bodyProject: string;
  button: string;
  note: string;
  failed: string;
}

export interface StudioProjectMessages {
  kickerPrefix: string;
  storyboard: string;
  saved: string;
  handTypedKicker: string;
  handTypedTitleBefore: string;
  handTypedTitleAfter: string;
  handTypedBody: string;
  handTypedCta: string;
  title: string;
  status: string;
  client: string;
  noClient: string;
  searchPlaceholder: string;
  emptyText: string;
  portfolioLabel: string;
  confidential: string;
  /** The four states of «se nombra o no, y por qué». */
  noClientNoName: string;
  namedBefore: string;
  namedAfter: string;
  confidentialSaid: string;
  clientDoesNotAllow: string;
  openClientRecord: string;
  logline: string;
  storyline: string;
  save: string;
  shootsLabel: string;
  /**
   * The gap, in two parts since #255: the whole sentence was going in as the
   * `EmptyState`'s TITLE, which is a paragraph in the place of a headline. What
   * is missing goes in the title and why it matters in the body, and the next
   * step is `planShoot` — as a button, which is what it always was.
   */
  shootsEmpty: string;
  shootsEmptyBody: string;
  /**
   * Planning a shoot for this project. **In plain Spanish**: it was typed
   * «PLANIFICAR RODAJE» and painted by a `text-transform: uppercase` on top,
   * so a screen reader was given the caps and the design got them twice. Same
   * defect `PageHeader.astro` writes down for the titles.
   */
  planShoot: string;
  dangerLabel: string;
  dangerBody: string;
  /** How many shoots go with it: «Se borran » + N + « rodajes: » + their dates. */
  dangerShootsBefore: string;
  dangerShootsOne: string;
  dangerShootsMany: string;
  /** Flights keep existing (`flights.shoot_id` is `SET NULL`), and it is said. */
  dangerFlightsKept: string;
  dangerConfirm: string;
  dangerCta: string;
  /** The way out of the deletion panel. It is a `<a>` back to the card. */
  cancel: string;
}

/** `/studio/catalogo` — the aircraft catalogue, read-only. */
export interface StudioCatalogueMessages {
  title: string;
  kicker: string;
  heading: string;
  searchPlaceholder: string;
  searchLabel: string;
  search: string;
  clearFilter: string;
  noMatchBefore: string;
  noMatchAfter: string;
  /** No row matches a brand or a shelf, with no search typed. */
  noMatchFilters: string;
  empty: string;
  /** The API did not answer: said apart from «empty», which would be a lie. */
  unavailable: string;
  modelsNav: string;
  pickModel: string;
  noPhoto: string;
  /** The turntable, where the catalogue has a 3D model of the airframe. */
  model3d: Model3DMessages;
  /** The record's labels. The FIGURES and their units are data. */
  fields: {
    year: string;
    weight: string;
    classMarking: string;
    unmarked: string;
    endurance: string;
    topSpeed: string;
    windLimit: string;
    temperature: string;
    /** The word between the two temperatures: «-10 a 40 °C». */
    temperatureJoin: string;
    ingress: string;
  };
  /** What each class marking bounds. Four words, no article, no source. */
  classNote: { C0: string; C1: string; C2: string; C3: string; C4: string };
  /** The gap, said above the summary the API composes (issue #223). */
  derivedGap: string;
  openCategory: string;
  cityHeading: string;
  fieldHeading: string;
  requirements: string;
  disclaimer: string;
  officialSheet: string;
  reviewed: string;
  /**
   * The grid (issue #276): one chip per shelf, in `lib/catalogue.ts::SHELVES`
   * order. Plural and short — they sit side by side on a phone.
   */
  shelves: {
    all: string;
    DRONE_STAB: string;
    DRONE_FPV: string;
    CAMERA: string;
    BATTERY: string;
    REMOTE: string;
    GIMBAL: string;
    LENS: string;
    FILTER: string;
    ACCESSORY: string;
  };
  shelvesLabel: string;
  brandLabel: string;
  allBrands: string;
  /** «1 modelo» / «12 modelos»: two strings, never a function (the catalogue is data). */
  resultsOne: string;
  resultsManyAfter: string;
  /** The tag on a card whose row has a 3D model. */
  has3d: string;
  /** «En tu equipo · 2» — the count is a figure, appended by the page. */
  owned: string;
  addToKit: string;
  addAnother: string;
  viewSheet: string;
  /** The way out when the model is not in the catalogue at all. */
  notThereBefore: string;
  notThereByHand: string;
  notTherePropose: string;
  /** The model page's line about the units already in the studio. */
  ownedBefore: string;
  ownedAfterOne: string;
  ownedAfterMany: string;
  viewInKit: string;
  /** What flies with an aircraft: a SUGGESTION, and the hint says so. */
  goesWith: string;
  goesWithHint: string;
  allComponents: string;
  /** `/studio/catalogo/<id>/anadir` — adding a catalogue row to the studio's kit. */
  add: {
    title: string;
    kicker: string;
    fromSheet: string;
    fromSheetHint: string;
    yours: string;
    serial: string;
    serialHint: string;
    registration: string;
    registrationHint: string;
    purchasedOn: string;
    status: string;
    notes: string;
    /** «Mi unidad lleva la etiqueta física de clase » + the marking. */
    labelCheckBefore: string;
    labelCheckHint: string;
    parent: string;
    parentNone: string;
    parentHint: string;
    laterHint: string;
    submit: string;
    cancel: string;
    doneTitle: string;
    doneBody: string;
    addComponents: string;
    addComponentsHint: string;
    addSameAgain: string;
    forAircraftBefore: string;
  };
}

/** `/studio/rodajes` — the shoot list and the form that plans one. */
export interface StudioShootsMessages {
  title: string;
  kicker: string;
  emptyTitle: string;
  emptyBody: string;
  columns: {
    date: string;
    project: string;
    location: string;
    status: string;
    permits: string;
  };
  /** Short enough for a table cell and next to the date. Not an acronym of ours. */
  night: string;
  /** Why the list is being shown instead of a shoot. See `lib/shoots.ts`. */
  openFailedNotFound: string;
  openFailedOther: string;
  overdueBefore: string;
  /** Singular and plural: the tag counts, and «1 VENCIDOS» was measured. */
  overdueAfterOne: string;
  overdueAfter: string;
  pendingBefore: string;
  pendingAfterOne: string;
  pendingAfter: string;
  upToDate: string;
  open: string;
  form: {
    label: string;
    errorKicker: string;
    forProjectBefore: string;
    needBefore: string;
    needProject: string;
    needMiddle: string;
    needLocation: string;
    project: string;
    location: string;
    /** Create the place without leaving the shoot being planned (#310). */
    newLocation: string;
    date: string;
    startTime: string;
    endTime: string;
    maxHeight: string;
    operationType: string;
    night: string;
    notes: string;
    submit: string;
    submitNote: string;
  };
}

/** `/studio/rodajes/<id>/checklists` — the three moments of a shoot. */
/**
 * `/studio/rodajes/[id]/edificios` (issue #280): the buildings the Catastro
 * publishes around the shoot's point and what RD 517/2024 article 40 says about
 * them. **The article itself is NOT here, nor is its name**: it is served by the
 * API in Spanish in every language (a legal text is not interface, and
 * `test_i18n_frontier.py` refuses a norm named in the catalogue), and this page
 * explains around it. The `readings` keys are
 * `aerset_domain.buildings.DistanceRule` and never move; the `reasons` keys are the API's `reason` values.
 */

/** `/studio/rodajes/[id]/correo` — the letter a filing needs, written (#313).
 *  The LETTER itself is Spanish (it goes to a Spanish public body); this is the
 *  chrome around it. */
export interface StudioPermitDraftMessages {
  title: string;
  kicker: string;
  /** One line per channel, above the text. */
  emailLead: string;
  portalLead: string;
  toLabel: string;
  toUnknown: string;
  /** The body takes filings only through its e-office. */
  toFormOnly: string;
  subjectLabel: string;
  bodyLabel: string;
  copyAddress: string;
  copySubject: string;
  copyBody: string;
  copied: string;
  openMail: string;
  openPortal: string;
  openForm: string;
  /** ENAIRE publishes no aerodrome/controlled zone over the point. */
  notInEnaireTitle: string;
  notInEnaireBody: string;
  openEnaire: string;
  missingTitle: string;
  missingBody: string;
  missingCta: string;
  editHint: string;
  sources: string;
  advisory: string;
  back: string;
  markFiled: string;
  unavailable: string;
}

export interface StudioBuildingsMessages {
  title: string;
  kicker: string;
  /** Split around the radius, which comes from the API. */
  leadBefore: string;
  leadAfter: string;
  advisory: string;
  /** The placeholder while the Catastro answers (issue #297). */
  loading: string;
  /** How long that can take, measured: said so a long wait is not read as a hang. */
  loadingHint: string;
  /**
   * The request itself failed (a timeout, a 5xx). Never «no buildings»: what
   * failed is the question, not the answer.
   */
  loadFailed: string;
  aircraftLabel: string;
  mapLabel: string;
  lawLabel: string;
  exemptionLabel: string;
  scopeUrban: string;
  /** Split around the annotated environment's name. */
  scopeNotUrbanBefore: string;
  scopeNotUrbanAfter: string;
  environments: Record<string, string>;
  overflight: string;
  noAircraft: string;
  noAircraftLinkLabel: string;
  unmarked: string;
  confirmed: string;
  unconfirmed: string;
  noWeight: string;
  distanceLabel: string;
  noDistance: string;
  /** Split around the C2 low-speed floor. */
  reducibleBefore: string;
  reducibleAfter: string;
  /** Split around the distance an unconfirmed C1/C2 WOULD carry. */
  ifConfirmedBefore: string;
  ifConfirmedAfter: string;
  readings: {
    c1_five_metres: string;
    c2_thirty_metres: string;
    no_distance_for_this_aircraft: string;
    marking_not_confirmed: string;
    no_weight: string;
    outside_open_category: string;
  };
  reasons: {
    no_coordinates: string;
    no_cadastre_coverage: string;
    cadastre_unavailable: string;
    rate_limited: string;
    could_not_measure: string;
  };
  noCoordinatesLinkLabel: string;
  /** Split around the radius, when the Catastro covers the box and published none. */
  noneBefore: string;
  noneAfter: string;
  countTotalBefore: string;
  countTotalAfter: string;
  countWithin5: string;
  countWithin30: string;
  nearest: string;
  insideBuilding: string;
  footprintGap: string;
  legendPoint: string;
  legendBuilding: string;
  legend5: string;
  legend30: string;
  legendRadius: string;
  tableReference: string;
  tableUse: string;
  tableDistance: string;
  uses: Record<string, string>;
  unknownUse: string;
  ruin: string;
  consulted: string;
  licence: string;
  /** Said once above the Spanish quotes to a reader of another language. */
  quotedAsPublished: string;
  sourceLink: string;
  reviewed: string;
  exemptionBody: string;
  backToOperations: string;

  // --- #286: A3's 150 m, estimated from the Catastro's use codes ---------------
  a3Label: string;
  /** Lead of the A3 section. Must not reproduce the regulation (the quote does). */
  a3Lead: string;
  /** What the estimate is and what it counts. Said every time. */
  a3Estimate: string;
  /** Parks, beaches and sports grounds without a building are not in the layer. */
  a3RecreationalGap: string;
  /** Per aircraft, by `aerset_domain.buildings.A3Rule`. The KEYS never move. */
  a3Readings: {
    a3_only: string;
    a3_or_a2: string;
    not_a3: string;
    outside_open_category: string;
    no_weight: string;
  };
  a3SubcategoriesLabel: string;
  /** By the `a3.reason` value. */
  a3Reasons: {
    not_applicable: string;
    no_coordinates: string;
    no_cadastre_coverage: string;
    cadastre_unavailable: string;
    rate_limited: string;
    could_not_measure: string;
    incomplete: string;
  };
  a3NearestLabel: string;
  /** Split around the searched radius. */
  a3SearchedBefore: string;
  a3SearchedAfter: string;
  /** Split around the 150 m, when the whole disc was searched and nothing counted. */
  a3NoneBefore: string;
  a3NoneAfter: string;
  a3UsesLabel: string;
  /** By `aerset_domain.buildings.AreaUse`. */
  a3Uses: Record<string, string>;
  a3NotCounted: string;
  legend150: string;
  legendWideBuilding: string;
  legendInfra: string;

  // --- #286: the infrastructure zones ENAIRE publishes -----------------------
  infraLabel: string;
  /** Split around the radius served by the API. */
  infraLeadBefore: string;
  infraLeadAfter: string;
  /** Split around the three distances the API serves (25, 10, 50). */
  infraDistancesLinear: string;
  infraDistancesNonLinear: string;
  infraDistancesAbove: string;
  infraDistancesAfter: string;
  /** What ENAIRE does NOT publish. Said every time, whatever came back. */
  infraGap: string;
  infraReasons: {
    no_coordinates: string;
    enaire_unavailable: string;
    could_not_measure: string;
  };
  /** Split around the radius, when ENAIRE publishes none. */
  infraNoneBefore: string;
  infraNoneAfter: string;
  /** By `aerset_domain.infrastructure.ZoneFamily`. */
  infraFamilies: Record<string, string>;
  /** By ENAIRE's ED-318 `type`; an unknown one is printed as ENAIRE wrote it. */
  infraKinds: Record<string, string>;
  infraInside: string;
  infraTableZone: string;
  infraTableKind: string;
  infraTableCeiling: string;
  infraTableDistance: string;
  infraUpTo: string;
  infraUpdated: string;
  infraSiteLink: string;
  infraViewerLink: string;
  infraLawLabel: string;
}

export interface StudioChecklistsMessages {
  title: string;
  kicker: string;
  /** The three moments. The KEYS are the enum's and never move. */
  moments: { PRESHOOT: string; PREFLIGHT: string; POSTFLIGHT: string };
  leadBefore: string;
  leadStrong: string;
  leadAfter: string;
  noneSourced: string;
  someSourcedBefore: string;
  someSourcedMiddle: string;
  someSourcedAfter: string;
  /**
   * The gap, in two parts since #255. It was one sentence that ended «añade una
   * de las tres desde la columna de al lado», and the column is what that issue
   * removes: the next step is the panel's own button now, and what is left here
   * is what is missing and what happens when you fix it.
   */
  empty: string;
  emptyBody: string;
  progressBefore: string;
  progressMiddle: string;
  progressAfter: string;
  sourcedTag: string;
  sourceLink: string;
  reviewed: string;
  done: string;
  tick: string;
  remove: string;
  removeBody: string;
  removeConfirm: string;
  cancel: string;
  logbookBefore: string;
  logbookLinkLabel: string;
  logbookAfter: string;
  ownItemLabel: string;
  ownItemBody: string;
  section: string;
  sectionPlaceholder: string;
  item: string;
  add: string;
  addListLabel: string;
  addListBody: string;
  houseTag: string;
  ownTag: string;
  itemsBefore: string;
  itemsAfter: string;
  addToShoot: string;
  editedBefore: string;
  editedLinkLabel: string;
  editedAfter: string;
}

/** `/studio/tripulacion` — the people and the operators of a shoot (issue #114). */
export interface StudioCrewMessages {
  title: string;
  kicker: string;
  countOne: string;
  countManyBefore: string;
  countManyAfter: string;
  noCap: string;
  emptyTitle: string;
  emptyBody: string;
  columns: {
    person: string;
    document: string;
    competence: string;
    shoots: string;
  };
  withAccount: string;
  docsShort: string;
  repairsShort: string;
  edit: string;
  remove: string;
  /** The three brakes, hardest first. */
  blockedByDocuments: string;
  blockedByShoots: string;
  blockedByRepairs: string;
  nothingHanging: string;
  cancel: string;
  removeRecord: string;
  withoutCompetencyOne: string;
  withoutCompetencyManyBefore: string;
  withoutCompetencyManyAfter: string;
  withoutCompetencyTail: string;
  operatorsLabel: string;
  operatorsLeadBefore: string;
  operatorsLinkLabel: string;
  operatorsLeadAfter: string;
  operatorsEmpty: string;
  operatorColumns: { operator: string; registration: string };
  operatorRemove: string;
  operatorRemoveBody: string;
  operatorRemoveConfirm: string;
  /** The two document-type dropdowns. The CODES are the ministry's. */
  docTypes: { passport: string; other: string };
  person: {
    label: string;
    firstName: string;
    firstSurname: string;
    secondSurname: string;
    docType: string;
    docNumber: string;
    competency: string;
    competencyHelp: string;
    training: string;
    phone: string;
    province: string;
    email: string;
    policy: string;
    insurer: string;
    insuranceUntil: string;
    notes: string;
    privacyNote: string;
    submit: string;
  };
  operator: {
    label: string;
    legalName: string;
    registration: string;
    registrationHelp: string;
    docType: string;
    docNumber: string;
    address: string;
    city: string;
    province: string;
    postalCode: string;
    phone: string;
    notes: string;
    submit: string;
  };
}

/** `/studio/tripulacion/<id>` — correcting one crew record (issue #211). */
export interface StudioCrewMemberMessages {
  kicker: string;
  withAccount: string;
  saved: string;
  warningKicker: string;
  firstName: string;
  firstSurname: string;
  secondSurname: string;
  docType: string;
  docNumber: string;
  docTypes: { passport: string; other: string };
  competency: string;
  competencyHelp: string;
  training: string;
  phone: string;
  province: string;
  email: string;
  policy: string;
  insurer: string;
  insuranceUntil: string;
  notes: string;
  privacyNote: string;
  save: string;
  cancel: string;
  whereLabel: string;
  whereEmpty: string;
  shootOne: string;
  shootMany: string;
  documentOne: string;
  documentMany: string;
  documentsIn: string;
  documentsLinkLabel: string;
  repairOne: string;
  repairMany: string;
  repairsIn: string;
  repairsLinkLabel: string;
  fullStop: string;
  correctionBefore: string;
  correctionStrong: string;
  correctionAfter: string;
  removeLabel: string;
  removeBlocked: string;
  removeFromList: string;
  goToList: string;
}

/** The pin-and-name form of a location (#309), handed to its island as a prop. */
export interface LocationPickerMessages {
  coordinates: string;
  coordinatesPlaceholder: string;
  coordinatesHelp: string;
  paste: string;
  unreadable: string;
  swapped: string;
  clipboardOffer: string;
  useIt: string;
  mapUnavailable: string;
  search: string;
  searchFailed: string;
  satellite: string;
  vector: string;
  mapHint: string;
  knownTitle: string;
  checking: string;
  checkFailed: string;
  inControlled: string;
  notControlled: string;
  nearAerodrome: string;
  notAerodrome: string;
  inProtected: string;
  notProtected: string;
  /** `{m}` is replaced with the metres. */
  fromFloor: string;
  managedBy: string;
  measuredNote: string;
  name: string;
  suggestedByIgn: string;
  region: string;
  environment: string;
  environmentSuggested: string;
  environmentHelp: string;
}

/** `/studio/localizaciones` — where one flies. */
export interface StudioLocationsMessages {
  picker: LocationPickerMessages;
  /** Edit form: where the measured boxes are corrected, with a reason. */
  correctMeasurement: string;
  title: string;
  kicker: string;
  lead: string;
  /** Same parts as `StudioFlightsMessages`, and for the same reason. */
  emptyTitle: string;
  emptyBody: string;
  columns: {
    name: string;
    environment: string;
    conditions: string;
    coords: string;
  };
  ctrTag: string;
  aerodromeTag: string;
  protectedTag: string;
  /** The way into the zone of operation (issue #260), and the badge that says
   *  the three tags beside it were MEASURED over its areas rather than ticked. */
  zone: string;
  measuredTag: string;
  areasCount: string;
  lookupFailed: string;
  /** The DISCREPANCY between what MITECO answers and what was ticked. */
  dataSaysProtected: string;
  dataSaysNotProtected: string;
  authorityPrefix: string;
  edit: string;
  remove: string;
  removeConfirm: string;
  form: {
    label: string;
    editingLabel: string;
    name: string;
    latitude: string;
    longitude: string;
    environment: string;
    region: string;
    regionHelp: string;
    conditions: string;
    inCtr: string;
    nearAerodrome: string;
    inProtectedArea: string;
    ctrFloor: string;
    aerodromeFloor: string;
    floorsHelp: string;
    notes: string;
    save: string;
    create: string;
    cancel: string;
  };
  attributionPrefix: string;
  vintagePrefix: string;
  enaireBefore: string;
  enaireOpen: string;
  enaireNewTab: string;
}

/**
 * What an imported record adds to an AIRCRAFT's card (issue #245, phase 4 «Flota»).
 *
 * Three things, and each one is a distinction the maintenance log could not make
 * before the black box existed: the hours that came out of a REGISTER against the
 * ones somebody typed, the firmware versions the records saw, and the batteries
 * hanging off this aircraft with their health summarised.
 *
 * `hoursNote` is the sentence that makes the pair readable: the log stopped being
 * typed (that is the issue's own words) but the typed hours do not disappear — a
 * studio that flew for two years before importing anything has both, and adding
 * them up in silence would move the date of a service.
 */
export interface StudioEquipmentFleetMessages {
  hoursLabel: string;
  fromLog: string;
  typed: string;
  hoursNote: string;
  firmwareLabel: string;
  firmwareNone: string;
  firmwareLast: string;
  firmwareSeen: string;
  batteriesLabel: string;
  batteriesNone: string;
  batteryHealthBefore: string;
  batteryNoHealth: string;
  serialLabel: string;
}

/**
 * The «Salud» block on a BATTERY's card (issue #245, phase 4 «Flota»).
 *
 * ## Every sentence here is framed, and that is the design and not politeness
 *
 * This is arithmetic over what somebody's flight logs happened to record. It is
 * not a manufacturer's verdict, not a test bench and not a reason to fly or not to
 * fly, so `advisory` frames the block («según los registros importados…») and
 * `thresholdBody` says what was measured and who decides. `test_no_promises.py`
 * holds that line for a flight; the same criterion applies to a cell.
 *
 * ## The THRESHOLD is a figure and travels as data
 *
 * `thresholdTitle*` are the halves around the two numbers the API sends — the
 * spread measured and the line it crossed. The line itself is never written here:
 * a screen carrying its own copy of it would be a second opinion, drifting from
 * the one that raises the notice.
 */
/**
 * «Baterías vistas en los registros» — the packs the logs name and the inventory
 * does not hold (issue #245, phase 4).
 *
 * Its FIGURE labels are not here: they are `StudioBatteryMessages`'s, reused, so
 * the same number is called the same thing twice on the same screen. What this
 * block owns is the framing and the one action.
 */
export interface StudioBatteriesSeenMessages {
  label: string;
  lead: string;
  /** Every pack the records name IS in the inventory — good news, said out loud. */
  emptyTitle: string;
  emptyBody: string;
  /** «Vista en los registros, no en el inventario». */
  badge: string;
  serialLabel: string;
  firstSeen: string;
  lastSeen: string;
  /** The one-tap. It GOES somewhere, so it is a framed secondary (DESIGN.md). */
  add: string;
  addHint: string;
  /**
   * The gap between what this list counts and what the pack's own health block
   * can see. Split around the figure because Spanish agrees the noun with the
   * number inside the sentence.
   */
  gapTitle: string;
  gapBodyBefore: string;
  gapBodyAfter: string;
  omittedBefore: string;
  omittedAfter: string;
  advisory: string;
}

export interface StudioBatteryMessages {
  label: string;
  lead: string;
  emptyTitle: string;
  emptyBody: string;
  noHealthTitle: string;
  noHealthBody: string;
  health: string;
  cycles: string;
  capacity: string;
  capacityDesignBefore: string;
  spread: string;
  /** «sube», «estable», «baja» — the trend in one word, beside its figure. */
  trendRising: string;
  trendFlat: string;
  trendFalling: string;
  spreadUnit: string;
  trendUnit: string;
  temperature: string;
  flights: string;
  time: string;
  chartLabel: string;
  chartEmpty: string;
  thresholdKicker: string;
  thresholdTitleBefore: string;
  thresholdTitleMiddle: string;
  thresholdTitleAfter: string;
  thresholdBody: string;
  advisory: string;
  pairedBefore: string;
  pairedNone: string;
  asOfBefore: string;
  unknownValue: string;
}

/** `/studio/equipo` — the inventory and the maintenance log. */
/**
 * What the policies ON FILE say about a unit (issue #281, migration 0142).
 *
 * The voice of #223, and it is the whole reason this block exists as its own
 * shape: the product knows which policies were FILED and which units the owner
 * said they name. `none` is «ninguna póliza registrada…», never «no está
 * asegurada» — `test_insurance_coverage.py` reads both catalogues for that.
 */
export interface StudioCoverageMessages {
  /** The chip, one per `CoverageState`. */
  chips: {
    valid: string;
    expiringSoon: string;
    undated: string;
    expired: string;
    none: string;
  };
  /** One policy's line: «Aseguradora · nº 123 · hasta el 12 abr 2027». */
  numberBefore: string;
  untilBefore: string;
  expiredBefore: string;
  undated: string;
  unconfirmed: string;
  /** Under an aircraft that nothing on file names. */
  noneAircraft: string;
  /** Where a policy is told what it names. */
  manageLink: string;
}

/** A unit reached through the QR on its label (issue #281). */
export interface StudioScannedUnitMessages {
  kicker: string;
  serialBefore: string;
  noSerial: string;
  goToRow: string;
  unknownTitle: string;
  unknownBody: string;
}

/** `/studio/equipo/etiquetas` — the printable QR labels (issue #281). */
export interface StudioEquipmentLabelsMessages {
  title: string;
  kicker: string;
  /** Crumb and way back. */
  back: string;
  /** What the symbol carries and what it does not. */
  lead: string;
  printHint: string;
  print: string;
  all: string;
  aircraftOnly: string;
  emptyTitle: string;
  emptyBody: string;
  unknownTitle: string;
  unknownBody: string;
  /** The accessible name of each symbol, before the unit's name. */
  qrAltBefore: string;
  noSerial: string;
  serialBefore: string;
  /** The count after a format: «1 etiqueta». (#371) */
  countOne: string;
  countMany: string;
  /** Before a product the format is sold as. (#371) */
  referenceBefore: string;
  /** A format with no product reference checked. (#371) */
  genericFormat: string;
  /** Why this size: the scan distance decided it (cm in between). (#371) */
  whyDistanceBefore: string;
  whyDistanceAfter: string;
  /** Why this size: the module count decided it. (#371) */
  whyModuleBefore: string;
  whyModuleMiddle: string;
  whyModuleAfter: string;
  /** How far it reads by the 10:1 rule, and its module. (#371) */
  readsBefore: string;
  readsMiddle: string;
  readsAfter: string;
  /** It reads from less than the planned distance. (#371) */
  warnShortBefore: string;
  warnShortAfter: string;
  /** Modules under the printable minimum. (#371) */
  warnModule: string;
  /** The per-piece size choice. (#371) */
  sizeLabel: string;
  sizeAuto: string;
  saveSizes: string;
  saveFailed: string;
  /** The section that explains the rule. (#371) */
  howTitle: string;
  howModulesTitle: string;
  howModulesBefore: string;
  howModulesMiddle: string;
  howModulesAfter: string;
  howDistanceTitle: string;
  howDistanceBefore: string;
  howDistanceAfter: string;
  howModuleTitle: string;
  howModuleBefore: string;
  howModuleAfter: string;
}

export interface StudioEquipmentMessages {
  title: string;
  kicker: string;
  /** What the policies on file say about each row (issue #281). */
  coverage: StudioCoverageMessages;
  /** The unit a scanned label opened (issue #281). */
  scanned: StudioScannedUnitMessages;
  /** The row action that prints this unit's label, and the sheet of all. */
  label: string;
  labelsLink: string;
  halfSavedKicker: string;
  halfSavedTitle: string;
  leadWeight: string;
  ownStrong: string;
  ownMiddle: string;
  ownDataStrong: string;
  ownAfter: string;
  emptyTitle: string;
  emptyBody: string;
  columns: { model: string; serial: string; weight: string; status: string };
  belongsToBefore: string;
  belongsToUnknown: string;
  carriesBefore: string;
  /** The row's purchase date, before the formatted day (issue #276). */
  purchasedOnBefore: string;
  inheritedClassBefore: string;
  inheritedClassLinkLabel: string;
  inheritedClassAfter: string;
  openRepairOne: string;
  openRepairManyBefore: string;
  openRepairManyAfter: string;
  deleteWarning: string;
  remove: string;
  cancel: string;
  edit: string;
  breakdown: string;
  /** Where the weight and the class of a row came from. */
  specSources: { catalog: string; user: string; unknown: string };
  /** The three states of the class marking (issue #232). */
  classMarking: {
    unrecorded: string;
    legacy: string;
    confirmedBefore: string;
    confirmedAfter: string;
    unconfirmedBefore: string;
    unconfirmedAfter: string;
  };
  form: {
    label: string;
    editingLabel: string;
    proposeAction: string;
    errorKicker: string;
    catalogue: string;
    cataloguePlaceholder: string;
    catalogueEmpty: string;
    picker: string;
    pickerManual: string;
    pickerHint: string;
    notThereBefore: string;
    notThereStrong: string;
    notThereAfter: string;
    category: string;
    parent: string;
    parentLoose: string;
    parentHelp: string;
    brand: string;
    model: string;
    serial: string;
    /** The optional purchase date (issue #276) and the line under it. */
    purchasedOn: string;
    purchasedOnHelp: string;
    weight: string;
    classMarking: string;
    classUnrecorded: string;
    classLegacy: string;
    classConfirm: string;
    classHelp: string;
    ownLabel: string;
    ownBody: string;
    ownDataStrong: string;
    ownAfter: string;
    propose: string;
    whereRead: string;
    hasCamera: string;
    proposeHelpBefore: string;
    proposeHelpLinkLabel: string;
    maxWind: string;
    maxWindHelp: string;
    ipRating: string;
    tempMin: string;
    tempMax: string;
    status: string;
    notes: string;
    mirDetails: string;
    registration: string;
    autonomy: string;
    autopilot: string;
    radioBand: string;
    colour: string;
    lights: string;
    payload: string;
    vhf: string;
    transponder: string;
    emergency: string;
    forwardVision: string;
    /** Example values shown inside the MIR fields. Copy, not data. */
    yes: string;
    camera: string;
    forwardVisionExample: string;
    save: string;
    create: string;
    cancel: string;
  };
  /** The words the browser writes when the catalogue autofill runs. */
  picker: {
    openCategory: string;
    city: string;
    field: string;
    needs: string;
    advisory: string;
    certifiedBefore: string;
    noClass: string;
    hintTail: string;
  };
  maintenance: {
    label: string;
    repairsLink: string;
    leadBefore: string;
    leadLinkLabel: string;
    leadAfter: string;
    /**
     * With no aircraft there is no maintenance book, and the title alone did
     * not say why: the hours are not typed, they are added up by the logbook,
     * so what unlocks this screen is registering the aircraft and then flying
     * it. Same three-part shape as every other gap in the studio.
     */
    emptyTitle: string;
    emptyBody: string;
    /** Singular and plural: «1 VUELOS» was measured in the maintenance book. */
    flightsSuffixOne: string;
    flightsSuffix: string;
    hoursUnavailable: string;
    dueKicker: string;
    dueAtHoursBefore: string;
    dueOnDateBefore: string;
    duePerPlan: string;
    beforeRepeating: string;
    repairAfterBefore: string;
    repairAfterAfter: string;
    historyBefore: string;
    entryOne: string;
    entryMany: string;
    lastEntry: string;
    columns: {
      date: string;
      kind: string;
      hours: string;
      tasks: string;
      next: string;
      released: string;
    };
    deleteEntryBefore: string;
    remove: string;
    cancel: string;
    edit: string;
    editEntry: string;
    addEntry: string;
    date: string;
    kind: string;
    kindPlaceholder: string;
    tasks: string;
    nextDate: string;
    nextMinutes: string;
    performedBy: string;
    releasedBy: string;
    fromRepair: string;
    fromRepairNone: string;
    /** The linked repair when the repairs could not be read (2026-10-02 sweep). */
    fromRepairLinked: string;
    fromRepairHelp: string;
    save: string;
    create: string;
  };
  /** `X h YY min`, the one shape the hours are printed in. */
  hourUnit: string;
  minuteUnit: string;
  /** What a record adds to an aircraft (issue #245). */
  fleet: StudioEquipmentFleetMessages;
  /** What a record says about a battery (issue #245). */
  battery: StudioBatteryMessages;
  batteriesSeen: StudioBatteriesSeenMessages;
}

/** `/studio/equipo/proponer` — proposing a model to the shared catalogue. */
export interface StudioProposeModelMessages {
  title: string;
  kicker: string;
  leadBefore: string;
  leadStrong: string;
  leadAfter: string;
  reviewBody: string;
  yoursLabel: string;
  /** The gap, in two parts since #255: it used to end «el formulario está al
      lado», and the form no longer is. */
  empty: string;
  emptyBody: string;
  columns: { model: string; weight: string; status: string };
  /** The API's own status values, said in words. */
  states: { pending: string; approved: string; rejected: string; duplicate: string };
  /**
   * The category list of THIS screen.
   *
   * It is a SECOND copy of the inventory's vocabulary and predates this
   * migration: its order and one of its labels («Emisora») differ from
   * `EQUIPMENT_CATEGORIES`. It is not merged here because merging would change
   * what the Spanish screen serves, and this wave copies rather than improves.
   */
  categories: {
    DRONE_STAB: string;
    DRONE_FPV: string;
    REMOTE: string;
    CAMERA: string;
    LENS: string;
    GIMBAL: string;
    BATTERY: string;
    FILTER: string;
    ACCESSORY: string;
  };
  noClassMarking: string;
  form: {
    label: string;
    brand: string;
    model: string;
    category: string;
    weight: string;
    weightField: string;
    easClass: string;
    whereRead: string;
    maxSpeed: string;
    endurance: string;
    year: string;
    notes: string;
    hasCamera: string;
    submit: string;
  };
}

/** `/studio/piezas` — the public portfolio's pieces. */
export interface StudioPortfolioMessages {
  title: string;
  kicker: string;
  countSuffix: string;
  publicPage: string;
  publicPageOff: string;
  thumbsLabel: string;
  thumbsBefore: string;
  thumbsMiddle: string;
  thumbsAtLeast: string;
  thumbsCapBefore: string;
  thumbsCapAfter: string;
  thumbsNoneBefore: string;
  thumbsNoneMiddle: string;
  unmeasuredBefore: string;
  unmeasuredAfter: string;
  overCapBefore: string;
  overCapAfter: string;
  weighAgain: string;
  /**
   * The gap, in two parts since #255. It was ONE sentence carrying both halves
   * —«Tu portfolio público está vacío. Una pieza es un vídeo ya publicado…»—
   * inside a hand-painted solid box, which is the shape `EmptyState` exists to
   * replace: what is missing goes in the title, why it matters in the body, and
   * the next step is the panel's own button.
   */
  emptyTitle: string;
  emptyBody: string;
  published: string;
  draft: string;
  noThumbBefore: string;
  noThumbLinkLabel: string;
  ownThumbUnmeasured: string;
  overCapRowBefore: string;
  overCapRowAfter: string;
  overCapRowLinkLabel: string;
  ownThumbPrefix: string;
  edit: string;
  publish: string;
  unpublish: string;
  remove: string;
  removeConfirm: string;
  /**
   * The delete confirmation, IN THE ROW (wave 66).
   *
   * It was a native `confirm()`, which `DESIGN.md` forbids because it gets
   * walked through with Enter without being read — and what it takes down is a
   * piece of somebody's public shop window. The two halves wrap the piece's
   * TITLE, which is what makes the question about the row somebody meant rather
   * than about a row. Same shape as `/studio/documentos`.
   */
  removeBefore: string;
  removeAfter: string;
  removeCta: string;
  removeCancel: string;
  form: {
    label: string;
    editingLabel: string;
    /** Never rendered: it names the `sort` field inside a read error. */
    /**
     * «Orden», and its help. It is the ONLY field of this form whose label
     * existed with no input to carry it (wave 66): `num(fd, 'sort', …)` read a
     * field the form never painted, so every piece was written with a zero and
     * the shop window could only be ordered by date. The API has taken and
     * ordered by this column since the first day (`ORDER BY sort, created_at
     * DESC`); what was missing was the box.
     */
    sortField: string;
    sortHelp: string;
    atLimitBefore: string;
    atLimitLinkLabel: string;
    title: string;
    summary: string;
    provider: string;
    videoId: string;
    thumbnail: string;
    thumbnailHelpBefore: string;
    thumbnailHelpMiddle: string;
    thumbnailHelpAfter: string;
    project: string;
    projectNone: string;
    credits: string;
    publishNow: string;
    published: string;
    save: string;
    create: string;
    cancel: string;
  };
}

/** `/studio/vuelos` — the flight logbook and the CSV import (issue #133). */
export interface StudioFlightsMessages {
  title: string;
  kicker: string;
  lead: string;
  pickAFile: string;
  /**
   * The gap: what is missing and why it matters. It used to be ONE string —a
   * body that carried both halves inside a SOLID box— and the box was the bug:
   * a solid border says «there is something here», which is the opposite of
   * what a gap says. See `components/EmptyState.astro`.
   */
  emptyTitle: string;
  emptyBody: string;
  countBefore: string;
  countMiddle: string;
  countAfter: string;
  columns: {
    date: string;
    aircraft: string;
    place: string;
    duration: string;
    activity: string;
  };
  samplesSuffix: string;
  shootPrefix: string;
  /**
   * The order of the list (issue #245). Three LINKS and not a `<select>`: the
   * order is a query parameter, so it survives a reload and needs no JavaScript
   * — the same decision as the telemetry filter, written at the page.
   *
   * There is no ascending twin of any of them: every one of these three questions
   * is asked from the top. See `components/flights/sorting.ts`.
   */
  sort: {
    label: string;
    date: string;
    duration: string;
    distance: string;
  };
  /**
   * The battery the black box named, in the row (issue #245).
   *
   * Two sentences because there are two facts. `matched` is the unit as Equipo
   * holds it; `unknownSerial` is a serial the record read and the inventory does
   * not have — a normal state, said out loud so nobody reads it as «this flight
   * had no battery», and with the way into Equipo so it can be written down.
   */
  batteryRow: {
    label: string;
    unknownSerial: string;
    /** The way into Equipo. A control of its own and never a word buried in the
     *  sentence: a link in `text-foreground` with no underline reads as the end
     *  of the sentence, which is the mistake `EmptyState` already writes down. */
    unknownLinkLabel: string;
  };
  edit: string;
  /**
   * The row action that downloads that one flight as a PDF (issue #241). It is
   * a LINK and not a form: the browser is meant to treat it as a download.
   */
  sheet: string;
  remove: string;
  removeConfirm: string;
  /**
   * Taking the whole book away, in two parts: the button and the sentence under
   * it. The sentence exists because the offer is the point — everything, every
   * column, no plan gate — and a bare «CSV» does not say any of that.
   */
  exportLabel: string;
  exportHint: string;
  importLabel: string;
  importBefore: string;
  importAnd: string;
  importAfter: string;
  importNothingStrong: string;
  importTail: string;
  fileLabel: string;
  readFile: string;
  editLabel: string;
  addLabel: string;
  readFromPrefix: string;
  readFields: {
    duration: string;
    maxAltitude: string;
    maxDistance: string;
    travelled: string;
    maxSpeed: string;
    samples: string;
  };
  heightNote: string;
  utcKicker: string;
  utcBefore: string;
  utcStrong: string;
  utcAfter: string;
  notReadBefore: string;
  notReadAfter: string;
  needDroneBefore: string;
  needDroneLinkLabel: string;
  form: {
    aircraft: string;
    date: string;
    shoot: string;
    shootNone: string;
    place: string;
    startTime: string;
    endTime: string;
    duration: string;
    durationHelp: string;
    durationField: string;
    trackPointsField: string;
    maxAltitudeField: string;
    maxDistanceField: string;
    activity: string;
    pilot: string;
    notes: string;
    save: string;
    create: string;
    cancel: string;
  };
  hourUnit: string;
  minuteUnit: string;
  /**
   * WHAT JUST HAPPENED TO THE BOOK, for whoever is not looking at it (#257).
   *
   * The table on `/studio/vuelos` is swapped in place when a flight is created,
   * so the change is silent by construction: no navigation, no page title, no
   * heading read out. These are the sentences the `aria-live` region under the
   * table is filled with — and they are here, in the catalogue, because the
   * script that writes them reads them off the markup's `data-` attributes and
   * carries no copy of its own (`test_i18n_skeleton.py`).
   *
   * `added` is the one flight case and `addedMany*` wraps the count: a batch of
   * twelve announced twelve times is a screen reader nobody can listen to.
   * `updated` is for the re-read that follows an import which created NOTHING —
   * a record that turned out to be a duplicate, or one that failed — where
   * «vuelo añadido» would be a lie.
   */
  live: {
    added: string;
    addedManyBefore: string;
    addedManyAfter: string;
    updated: string;
    /** The re-read failed. It says the flight EXISTS, because it does: it was
     *  created before this call. A bare «no se pudo» would read as a save that
     *  went wrong. */
    refreshFailed: string;
  };
}

/** `/studio/mir` — the ministry filing data and the browser extension. */
/**
 * The key of a datum the filing needs, as `lib/mir.ts` names it (`campo`).
 *
 * It is the column of `tenant_settings.operator` the datum lives in, which is
 * also the `id` of its input in `/studio/mir`, so the «lo que falta» list can
 * link to it. A union and not a `string` so a field added to `mir.ts` without
 * its copy does not compile in either language.
 */
export type MirFieldKey =
  | 'op_registration_number'
  | 'pil_doc_number'
  | 'pil_first_name'
  | 'pil_competency_cert'
  | 'pil_training_accreditation'
  | 'op_province'
  | 'op_city'
  | 'op_address'
  | 'op_postal_code'
  | 'op_phone'
  | 'pil_province'
  | 'pil_phone'
  | 'pil_insurance_policy'
  | 'pil_insurer'
  | 'pil_insurance_valid_until';

/**
 * One field of the Ministry's form, as the «what is still missing» lists say it.
 *
 * ## `label` is OUR name for the field, and the Ministry's own wording is NOT here
 *
 * The form is Spanish, so an English reader has to find «Nº de registro de
 * operador» on it. The display is therefore the English `label` with the form's
 * wording alongside — «Operator registration no. (Nº de registro de operador)»,
 * the owner's decision of 2026-10-31 — and that Spanish half is composed at
 * render time from `lib/mir.ts::etiqueta`, the one place it is written. The
 * Spanish catalogue's `label` is that same wording (`test_mir_field_labels.py`
 * crosses the two), so a Spanish reader sees it once and not twice.
 *
 * `why` is OUR prose after the dash and it is translated whole.
 */
export interface MirFieldCopy {
  label: string;
  why: string;
}

/**
 * The refusals of the place-search proxies.
 *
 * The language is **asked for, never guessed**: the island sends `&locale=` (the
 * way `VolarMap` already does for `/api/zonas`) and the proxy narrows it with
 * `isLocale`. These routes live outside `/studio`, so `locals.session` is empty
 * there and a cookie or a header would be a second authority on a question the
 * island already answers.
 */
export interface PlaceSearchMessages {
  /** 429: the per-address hourly cap. */
  tooMany: string;
  /** 401: past the day's anonymous quota the search asks for an account. */
  dailyLimit: string;
  /** 400: an empty query. */
  writeAPlace: string;
  /** 503: no geocoding key configured. */
  unavailable: string;
  /** 404: the geocoder knew no such place. */
  notFound: string;
  /** 502: the geocoder did not answer. */
  failedNow: string;
  /** 502: the chosen suggestion could not be resolved to a point. */
  couldNotResolve: string;
  /** 401 on the two routes that need a session. */
  needAccount: string;
  /** The zones route when the API behind it refuses. */
  notAvailable: string;
}

/** `/colaboracion`, one block: the page is small and nothing else reads it. */
export interface PartnerAreaMessages {
  /** The `<title>` suffix, after the partner's name. */
  titleSuffix: string;
  /** The heading and the title when the account has no agreement to name. */
  fallbackName: string;
  kicker: string;
  noAgreementBefore: string;
  noAgreementAfter: string;
  /** The two directions of an agreement. */
  outbound: string;
  inbound: string;
  yourLink: string;
  attribution: string;
  inactiveBefore: string;
  inactiveAfter: string;
  /** The agreement's status words, by the API's own status. */
  state: { pending: string; active: string; paused: string; ended: string };
  joined: string;
  pendingCollect: string;
  pendingPay: string;
  settled: string;
  offerMayAppear: string;
  /** The surfaces an offer can appear on, by the API's own key. */
  surfaces: Record<'formacion' | 'comunidad' | 'home' | 'boletin', string>;
  whenPaid: string;
  sessionOf: string;
  signOut: string;
}

export interface StudioMirMessages {
  /** The fifteen data of the «what is still missing» lists, by `campo`. */
  fields: Record<MirFieldKey, MirFieldCopy>;
  title: string;
  kicker: string;
  heading: string;
  leadBefore: string;
  leadStrong: string;
  leadAfter: string;
  failed: string;
  missingOne: string;
  missingManyBefore: string;
  missingManyAfter: string;
  missingBody: string;
  recommendedBefore: string;
  recommendedAfter: string;
  recommendedBody: string;
  completeWord: string;
  completeTail: string;
  oneAdvisory: string;
  someAdvisoryBefore: string;
  someAdvisoryAfter: string;
  saved: string;
  dataLabel: string;
  dataLead: string;
  operatorHeading: string;
  pilotHeading: string;
  docType: string;
  operator: {
    docNumber: string;
    registration: string;
    legalName: string;
    firstSurname: string;
    secondSurname: string;
    address: string;
    province: string;
    city: string;
    postalCode: string;
    phone: string;
  };
  pilot: {
    docNumber: string;
    email: string;
    firstName: string;
    firstSurname: string;
    secondSurname: string;
    province: string;
    provinceHelp: string;
    phone: string;
    competency: string;
    training: string;
    policy: string;
    insurer: string;
    insuranceUntil: string;
  };
  save: string;
  /**
   * The name a NEW credential is granted under. It is frozen on the row and
   * shown back on the list, so one granted earlier keeps the name it was
   * granted with — which is what a stored value does.
   */
  extensionCredentialName: string;
  extensionLabel: string;
  extensionLead: string;
  notInstalledBefore: string;
  installLinkLabel: string;
  newTabNote: string;
  fullStop: string;
  handingOver: string;
  showCode: string;
  waiting: string;
  authorise: string;
  credentialsLabel: string;
  revokedOn: string;
  lastUsedOn: string;
  grantedOnBefore: string;
  grantedOnAfter: string;
  revoke: string;
  idleBefore: string;
  idleAfter: string;
  noCredentials: string;
  /** The App Review demo link (migration 0148) and the phones it gave a credential to. */
  reviewDemo: string;
  reviewDemoNote: string;
  bornFromDemo: string;
  /** What the browser writes after trying to hand the token over. */
  handover: { copy: string; connected: string };
}

/**
 * One field per PAGE. Adding a page is one line here and nothing else — see
 * step 2 of the header.
 *
 * `/` and `/producto` landed on 2026-08-20 with the two decisions their entries
 * were waiting on: a mock-up is marketing fiction and its copy translates, and a
 * normative passage is quoted as its authority published it. Both are written
 * where they bite — the first above `DashboardMessages`, the second above
 * `ProductMessages`.
 *
 * The two `studio*` entries are pages in every sense this type cares about —
 * they own copy and they are looked up by name — and in exactly one sense they
 * are not: they have no second route under a locale prefix, and must not. See
 * the studio block above.
 */

/* ── `/invitacion` ────────────────────────────────────────────────────────────
   Where somebody holding a team invitation and inside no studio yet lands.

   **Its language is the ACCOUNT's and it never carries a prefix**, which is the
   reclassification of 2026-08-21 (appendix I5 of the dossier). It reads as one
   of the five «second round» pages and it is not: nobody arrives here from a
   mail link. What sends people here is a redirect in `middleware.ts` for an
   account WITH a session and NO organization, and the address is in
   `PLATFORM_ONLY` — so `/en/invitacion` is exactly what
   `test_i18n_routing_boundaries.py` exists to make impossible, and the locale is
   resolved from `user."preferredLanguage"` (migration 0096) like the studio's.

   **`/invitacion/<id>` is a different question and stays out**, with its own
   reason: whoever opens it may have no account at all, so there is no row of
   0096 to read and no answer to «who chose this language». It is in the wave's
   exclusion table with that measurement.

   ## What is NOT here, and each absence is a decision

   - **The two ROLE names.** `lib/invitaciones.ts::invitableRoles(locale)` is the
     one door to those two labels — the same words the invite dropdown paints —
     and splitting them into the catalogue would be the #65 failure with a
     passport: one role, two names, depending on which screen you read.
   - **The provider names**, which come from `lib/providers.ts` for the reason
     `/login` already wrote: proper nouns, and the single list Better Auth
     registers from.
   - **`DEV_AUTH_BYPASS`**, the name of a variable, and `/studio`, an address.
   ─────────────────────────────────────────────────────────────────────────── */

/** `/invitacion` — the invitations waiting for you, and the way out of the
 *  dead end when none of them is still alive. */
export interface InvitationsPageMessages {
  title: string;
  description: string;
  step: string;
  headA: string;
  headB: string;
  /** Signed out. Split around the `<strong>`; see the header of this file. */
  signInBefore: string;
  signInStrong: string;
  signInAfter: string;
  /** The development shortcut cannot resolve an invitation, and says so. */
  bypassNotice: string;
  /** The verb `SignInProviders` puts in front of each provider's name. */
  signInVerb: string;
  /** With invitations. Split around the address, which is DATA. */
  pendingBefore: string;
  pendingAfter: string;
  /** «· caduca el 14 de agosto» — the separator and the noun, not the date. */
  expiresOn: string;
  /** With none. Split around the address for the same reason. */
  noneBefore: string;
  noneAfter: string;
  /** Only for somebody with no studio at all: the button that ends the dead end. */
  ownStudioLead: string;
  createStudio: string;
  createFailed: string;
  /** For somebody who already has one: where it is. `/studio` is an address. */
  alreadyHaveBefore: string;
  alreadyHaveAfter: string;
  writeToUs: string;
}

/**
 * `/invitacion/<id>` — a single team invitation, seen by whoever received it.
 *
 * Sibling of `invitations` (`/invitacion`), and its language is resolved the
 * SAME way: from the account's `preferredLanguage` when there is a session,
 * falling to the default when there is not (`account-language.ts::accountLocale`
 * ?? `DEFAULT_LOCALE`). The signed-out branch — the normal first case here — has
 * no row to read and stays Spanish, which is why states 2 and 3 (a session is
 * present) are the ones this block moves. It NEVER carries a prefix and cannot:
 * the address is in `PLATFORM_ONLY`, matched by raw path, so a `/en/…` twin is
 * what `test_i18n_routing_boundaries.py` exists to forbid.
 *
 * Not translated, and each is DATA rather than copy: the studio's name
 * (`invitation.estudio`), the address the session belongs to, and the role's
 * name and note — those come from `invitableRoles(locale)`, already localized in
 * `lib/invitaciones.ts`, which is where the role vocabulary lives.
 */
export interface InvitationTokenMessages {
  /** `Access` props: the tab title, meta description and kicker. */
  title: string;
  description: string;
  step: string;
  /** headA with an invitation to show; headB is then the studio's name (DATA). */
  headInvited: string;
  /** headA/headB with none — «Invitación» / «de equipo». */
  headFallbackA: string;
  headFallbackB: string;
  /** The plugin refused: a generic fallback when the throw carries no message. */
  errorGeneric: string;
  /** After a rejection. */
  rejected: string;
  goToAerset: string;
  /** Signed out. Split around the `<strong>`; see the header of this file. */
  signInBefore: string;
  signInStrong: string;
  signInAfter: string;
  /** The development shortcut resolves no invitation, and says so. */
  bypassNotice: string;
  /** The verb `SignInProviders` puts before each provider's name. */
  signInVerb: string;
  /** With a valid invitation. Split around the role name (DATA) and its note. */
  roleBefore: string;
  whatsInside: string;
  /** The accept button. Split before the studio's name (DATA). */
  enterStudio: string;
  noThanks: string;
  /** Not this person's. Split around the address (DATA). */
  invalidBefore: string;
  invalidAfter: string;
  tryAnother: string;
  signOut: string;
  writeToUs: string;
}

/**
 * The studio's API handlers (`pages/studio/**` that answer JSON or a stream).
 *
 * NOT a page: nothing here is rendered by a template. These are the same-origin
 * proxies the browser talks to so the session token never leaves the server, and
 * the few strings they OWN — a bad-request notice, a «could not» fallback when
 * the API is unreachable — were the last Spanish copy under `/studio` that the
 * screens phase did not reach, because a handler paints no HTML.
 *
 * It reads the language the same way every studio screen does: from the SESSION,
 * `context.locals.session.locale`, which the middleware resolves once (and which
 * is populated even on the extension's `aex_` path, from the account behind the
 * credential — see `session.ts::getExtensionSession`). A handler that answers
 * `{ error }` in the account's language is the JSON half of what `Studio.astro`
 * already does for the markup.
 *
 * What is NOT here, and each absence is a decision:
 *   - **What the API forwards** (`e.detail`). It already arrives translated
 *     through the F5 cable (`Principal.locale`), so re-wrapping it would be a
 *     second translation of one sentence. Only the handler's OWN fallback — the
 *     one it composes when the throw is not an `ApiError` — comes from here.
 *   - **`'missing shoot'` in `mir/payload.ts`.** It is a technical 400 for a
 *     missing query parameter, already English, and identical in both languages;
 *     routing it through the catalogue would add a key for no reader.
 */
/**
 * What a person reads when the API refuses a form for its SHAPE — FastAPI's own
 * 422, whose `detail` is a list of `{loc, msg, type}` in Pydantic's English.
 *
 * Production, 2026-10-02: «Input should be a valid UUID, invalid length:
 * expected length 32 for simple format, found 0», twice, in a red box on a
 * Spanish screen. `errorMessage` (`lib/forms.ts`) now composes the sentence from
 * the FIELD of each item (`lib/validation-issues.ts`): one sentence per field
 * named here, the generic one for anything else, never the raw text. Keys are
 * the API's field names, so a new form field needs no code, only a line here.
 * Each value is a WHOLE sentence: they are joined with a space.
 */
export interface FormErrorMessages {
  fields: Record<string, string>;
  generic: string;
}

export interface StudioApiMessages {
  /** The body did not parse as JSON. `chat`, `feedback`, `sessions`, `stream`. */
  badRequest: string;
  /** No `session_id` on the query. `messages`, `sessions`. */
  missingSessionId: string;
  /** No `message_id` on the query. `feedback`. */
  missingMessageId: string;
  /** No `lat`/`lon` on the query. `spots/classify`. */
  missingCoordinates: string;
  /** An empty question was sent to the assistant. `chat`. */
  emptyMessage: string;
  /** The vote is not a boolean. `feedback`. */
  missingVote: string;
  /** The assistant could not be reached (not an `ApiError`). `chat`. */
  chatFailed: string;
  /** The streamed turn could not even open. `stream`. */
  streamUnavailable: string;
  /** The rating could not be sent. `feedback`. */
  feedbackFailed: string;
  /** The transcript could not be read. `messages`. */
  openConversationFailed: string;
  /** Renaming a conversation failed. `sessions` PATCH. */
  renameFailed: string;
  /** Changing who sees a conversation failed. `sessions` PUT. */
  shareFailed: string;
  /** Deleting a conversation failed. `sessions` DELETE. */
  deleteConversationFailed: string;
  /** The MIR payload could not be built. `mir/payload`. */
  payloadFailed: string;
  /** The shoots could not be read for the extension picker. `mir/shoots`. */
  shootsFailed: string;
  /** The regulatory briefing could not be generated. `rodajes/[id]/briefing`. */
  briefingFailed: string;
  /** A streamed document/track upstream failed. `documentos/[id]`, `spots/track/[id]`. */
  fileUnavailable: string;
  /** The flight manual PDF could not be generated, as text/plain. `rodajes/[id]/dossier`. */
  manualFailed: string;
  /** The one-flight sheet could not be generated. `vuelos/[id]/hoja`. */
  flightSheetFailed: string;
  /** The whole logbook could not be exported. `vuelos/libro.csv`. */
  logbookExportFailed: string;
  /**
   * The download filename the manual falls back to when the API sets no
   * `Content-Disposition`. It is the ONE localized value here that is not an
   * error: the document is «manual de vuelo» / «flight manual» (#235), so the
   * file lands named in the reader's language.
   */
  manualFilename: string;
  /**
   * The two download names the export paths fall back to when the API sets no
   * `Content-Disposition`. Localized for the same reason `manualFilename` is:
   * the file lands in somebody's downloads folder named in their language.
   */
  flightSheetFilename: string;
  logbookExportFilename: string;

  /**
   * The two doors of the occurrence reports (#239, F3), and the reason they are
   * HERE and not in `OccurrenceMessages`: these are the sentences a DOWNLOAD
   * answers with — a plain-text body and a fallback file name — and this block
   * is where every one of those already lives. The screens' own copy stays where
   * a screen can read it.
   */
  occurrenceReportFailed: string;
  occurrenceHistoryFailed: string;
  occurrenceReportFilename: string;
  occurrenceHistoryFilename: string;
}

/**
 * `/studio/vuelos/importar` — reading a flight record, DJI's included (#242).
 *
 * ## Why this is a block of its own and not more keys under `studioFlights`
 *
 * The logbook screen offers the CSV import as an aside and can keep doing it
 * with no JavaScript at all: one POST, one proposal, one form. A DJI record
 * cannot be read that way — the keychain is asked of a third party and the job
 * is answered by polling — so the flow is a SCREEN, with its own address, its
 * own island and therefore its own block.
 *
 * ## This block USED to carry the DJI consent, and it does not any more
 *
 * Until 2026-09-09 it held a notice, a checkbox and a step for the refusal the
 * API raised without one. ADR-026's amendment 3 retired all of it: the owner
 * decided that an upload asks for nothing. The claim those sentences made —
 * what reaches DJI is the encrypted key material the record carries, and the
 * record is decrypted on our server and does not leave it — is not lost; it is
 * a line of `/legal/privacidad`, which is where a notice belongs.
 */
export interface FlightImportMessages {
  /** The row name of a job resumed from the bell — its filename stayed on the server. */
  resumed: string;
  title: string;
  kicker: string;
  heading: string;
  lead: string;
  /** Back to the logbook. The flow is a detour, not a section. */
  /** What the picker takes. Said on screen because a refusal after the upload
   *  is a refusal that cost somebody a wait. */
  accepts: string;
  fileLabel: string;
  pickAFile: string;
  /** The file is neither a DJI record nor one of the two CSVs. */
  unsupportedFile: string;
  readFile: string;
  /**
   * The one entrance, whatever the record is (issue #254, wave 60).
   *
   * The owner met the old one on stg and could not see it: an
   * `<input type="file">` with the browser's own «Choose file» beside a drop
   * zone written in muted grey. What a picker owes is a heading, the formats it
   * takes and a control that looks like a control — and no `accept`, because the
   * one it carried greyed his `.txt` records out in the macOS dialog.
   */
  picker: {
    title: string;
    /** Between the button and the drop hint. One word, and it is a word rather
     *  than a slash because it is read out loud by a screen reader. */
    or: string;
  };
  /**
   * Where each prefilled value came from (issue #254).
   *
   * A field that arrives filled in and does not say why is a field somebody
   * checks twice. Three provenances and they are not the same claim: the record
   * MEASURED the times, a location of the studio is a name somebody chose, and
   * the municipality is a third party's answer — which for CartoCiudad carries a
   * credit that is a licence condition (CC BY 4.0, `scne.es`) and not decoration.
   */
  prefill: {
    fromRecord: string;
    fromLocation: string;
    fromGeocoder: string;
    /** IGN's credit. Shown wherever `fromGeocoder` is. */
    credit: string;
    /** The times were moved to the zone of the take-off point. It replaces the
     *  UTC warning, which was a warning about arithmetic nobody has to do now. */
    timesConvertedBefore: string;
    timesConvertedAfter: string;
    /** The fields no black box can answer, grouped and named so the eye goes
     *  straight to them: they are the only ones left to fill in. */
    byHandTitle: string;
    byHandBody: string;
  };
  /**
   * Several records at once (wave 56). Nobody flies once: a card comes back from
   * a shoot with a dozen `.txt` on it, so uploading them one at a time was the
   * screen asking a person to do the loop.
   *
   * One row per FILE, with its own state, its own way out and its own name — the
   * name the person recognises, never a job id. What the API answers is a job per
   * file (`{ jobs: [...] }`), and this block is the vocabulary of the list that
   * paints them.
   */
  batch: {
    /** The drop zone. Said out loud because a drop target nobody can see is a
     *  feature only its author knows about. */
    dropHint: string;
    dropActive: string;
    chooseLabel: string;
    /** «N ficheros elegidos», split by position like every count here. */
    chosenBefore: string;
    chosenAfter: string;
    /** One chosen file we cannot read. It is refused on its OWN row and does not
     *  stop the others: one bad file in twelve must not cost the other eleven. */
    unsupportedRow: string;
    removeLabel: string;
    clearLabel: string;
    readAll: string;
    /** The tally, while it runs and after. Positions, not interpolation. */
    progressReadBefore: string;
    progressReadMiddle: string;
    progressSavedBefore: string;
    progressFailedBefore: string;
    /** Confirm every proposal that is ready, in one go. The aircraft is the one
     *  matched by serial where the record carried one. */
    saveAllReady: string;
    savingAll: string;
    /**
     * The BAR and the words under it (issue #248, wave 64).
     *
     * A tally answers «how many of mine are through»; with thirty-five rows the
     * question that comes first is «is this moving at all», and that is a shape.
     * `label` is what a screen reader is given for the bar, since a bar has no
     * text of its own.
     *
     * The counts are split by POSITION like every other count in this block —
     * `Listos ` + the number — because a sentence with a hole in it is a sentence
     * a translator has to reassemble.
     */
    progress: {
      label: string;
      moving: string;
      ready: string;
      duplicate: string;
      /** The digests are being computed and asked about, and NOTHING has been
       *  uploaded yet. It says the second half out loud: what is happening is
       *  saving an upload, not delaying one. */
      checkingBefore: string;
      checkingAfter: string;
    };
    /**
     * The three sentences of a row whose verdict came out of its DIGEST, before
     * a byte went up (issue #248).
     *
     * They exist because the row would otherwise be indistinguishable from one
     * that was really uploaded and really refused — and the difference is what
     * makes the button under it make sense: nothing was tried, so «reintentar» is
     * the wrong word and «subir de todas formas» is the right one.
     */
    knownRejected: string;
    knownReading: string;
    knownDuplicate: string;
    /** The way past the memory. A file we remember refusing is not a file
     *  somebody is forbidden to send: they may know something we do not. */
    uploadAnyway: string;
    /** The finished rows fold away on a long list. The count rides in the label,
     *  so it is never «show more» over an unknown number. */
    foldedShowBefore: string;
    foldedShowAfter: string;
    foldedHide: string;
    /** Open or close one row's proposal. */
    openLabel: string;
    closeLabel: string;
    /** Read it again. Same file, same bytes: the browser still holds it. */
    retryLabel: string;
    /** The row is a flight now, with its way in. */
    goToFlight: string;
    /** The person can leave: the in-app notice brings them back (56a). */
    leaveHint: string;
    /** What each row says it is. A row never says only «cargando». */
    statuses: {
      queued: string;
      reading: string;
      ready: string;
      saving: string;
      saved: string;
      failed: string;
      duplicate: string;
    };
  };
  /**
   * The same record, twice. It is **not** a failure and is not painted as one:
   * the flight exists, it is theirs, and the way out is a link to it. Somebody
   * who dropped a whole card in has every reason to be re-importing half of it.
   */
  duplicate: {
    kicker: string;
    body: string;
    linkLabel: string;
    /**
     * The other duplicate, and it is a different fact: the first import of this
     * record is still a PROPOSAL waiting to be confirmed, so there is no flight
     * to link to yet (`FlightImportJob.duplicate_of`, migration 0106). Offering
     * «ver el vuelo» here would be a dead end, so what it says instead is where
     * that proposal is — in this same list.
     */
    pendingBody: string;
  };
  /** While the job runs. The record is being decrypted on OUR machine. */
  reading: {
    title: string;
    body: string;
    /**
     * Past twenty seconds. It changes what it PROMISES, not only its wording:
     * the person may go, and the in-app notice brings them back — which is why
     * this sentence can exist at all (wave 56, 56a).
     */
    slow: string;
    /** The poll gave up. It says what did NOT happen: nothing was lost. */
    tooLong: string;
  };
  /**
   * The named failures. Each one is a sentence of its own because a generic
   * «no se pudo» tells a pilot nothing about whether to try again.
   *
   * `unavailable` is the revocation case that issue #242's F0 made a design
   * constraint: DJI may withdraw the key at any time, and when it does the
   * screen says so and the CSV path keeps working.
   */
  errors: {
    unavailable: string;
    unsupportedVersion: string;
    generic: string;
    /**
     * `dji.storage_unavailable` (wave 56). **Ours, not DJI's**: the record could
     * not be parked or could not be read back, so blaming a third party would be
     * a lie with a consequence — the pilot would go and check DJI's status page
     * instead of trying again in a minute.
     */
    storageUnavailable: string;
    /** `dji.unreadable_output`: the reader answered something we cannot parse.
     *  Also ours, and worth retrying once before it is worth reporting. */
    unreadableOutput: string;
    /** The three actions a named failure earns. See `failureAction`. */
    retryLabel: string;
    byHandLabel: string;
    laterHint: string;
  };
  /** DJI is down and the screen says it out loud, with the way that still works. */
  djiOff: {
    kicker: string;
    title: string;
    body: string;
  };
  /** The proposal: what the record measured. Nothing is written yet. */
  proposal: {
    kicker: string;
    readFromPrefix: string;
    heightNote: string;
    fields: {
      duration: string;
      maxAltitude: string;
      maxDistance: string;
      travelled: string;
      maxSpeed: string;
      samples: string;
      battery: string;
      photos: string;
      videos: string;
    };
    /** The aircraft came out of the record's serial number and is preselected. */
    aircraftMatched: string;
    aircraftUnknownBefore: string;
    aircraftUnknownLinkLabel: string;
    aircraftUnknownAfter: string;
    /**
     * The BATTERY, matched the same way and said the same way (issue #245).
     *
     * It is shown and never chosen: the aircraft is a `<select>` because a record
     * says which airframe flew and not which of your two identical ones, but a
     * battery serial either is a unit in Equipo or it is not, and offering a
     * dropdown would invite somebody to attribute a flight's cycle to the wrong
     * cell pack — which is the number a battery's health is read from.
     */
    batteryMatched: string;
    batteryUnknownBefore: string;
    batteryUnknownLinkLabel: string;
    batteryUnknownAfter: string;
    photosTitle: string;
    photosNote: string;
    /** The times the file carried are UTC. Same warning as the CSV import. */
    utcKicker: string;
    utcBefore: string;
    utcStrong: string;
    utcAfter: string;
    notReadBefore: string;
    notReadAfter: string;
    save: string;
    saving: string;
    discard: string;
  };
  /** After the flight exists. The list is re-read; the page is not reloaded. */
  saved: {
    kicker: string;
    title: string;
    body: string;
    importAnother: string;
    goToLogbook: string;
  };
  /** The form the record fills in. Same fields as the logbook's, prefilled. */
  form: {
    aircraft: string;
    date: string;
    shoot: string;
    shootNone: string;
    place: string;
    startTime: string;
    endTime: string;
    duration: string;
    durationHelp: string;
    activity: string;
    pilot: string;
    notes: string;
  };
  /** The freshly re-read logbook, newest first. */
  list: {
    title: string;
    empty: string;
    /** The row carries telemetry, so it can be replayed. */
    telemetryTag: string;
    replayLink: string;
    refreshFailed: string;
    /**
     * The logbook's own filter over that same tag (`/studio/vuelos`, wave 56).
     * It lives in THIS block and not in `studioFlights` for the reason the tag
     * and the replay link already do: it is the black box's vocabulary, and a
     * sentence written twice is a sentence corrected once.
     *
     * It is a LINK and not an island: the filter is a query parameter and the
     * screen re-renders on the server, so it works with no JavaScript and can be
     * shared, bookmarked and gone back from.
     */
    filterAll: string;
    filterTelemetry: string;
    /** The filter left nothing. It says what to do: take the filter off. */
    filterEmpty: string;
  };
  /** The link out of the logbook screen into this one. */
  entry: {
    label: string;
    body: string;
  };
  /**
   * The logbook screen's fallback, for a browser running no JavaScript (#254).
   *
   * Since wave 60 the importer island IS the way in on both screens, so the plain
   * `<form>` that used to sit in «02 Importar» lives inside a `<noscript>`. It
   * takes a CSV and says so: a DJI record answers 202 with a job that has to be
   * polled, and a form cannot poll. Saying which half still works beats offering
   * a control that cannot finish.
   */
  noscript: {
    title: string;
    body: string;
  };
  /**
   * What the four proxy handlers under `vuelos/importar/` answer with when the
   * throw is not an `ApiError`. Same rule as `StudioApiMessages`: what the API
   * itself said travels already translated and is printed as it arrives.
   */
  api: {
    notAFile: string;
    missingJob: string;
    uploadFailed: string;
    statusFailed: string;
    confirmFailed: string;
    listFailed: string;
  };
}

/**
 * The labels of a flight — `flightTags` (issue **#245**, wave 58).
 *
 * ## Two kinds of label and the copy says which, on every chip
 *
 * An AUTOMATIC label is a reading: the record said the speed was high, the sun
 * was down, the aircraft brought itself home on the battery, the flight happened
 * in this region. A MANUAL one is somebody's word. They cannot be told apart by
 * their text, so they are told apart by the screen — a discreet style for the
 * readings and a `×` on nothing but the manual ones — and this block is where the
 * two sentences that explain the difference live.
 *
 * **The keys are English and are not in here.** `high_speed`, `night`,
 * `rth_battery` and `region:<code>` are facts about what was measured and are
 * identical in every language; `components/flights/tags.ts` holds them and
 * `tags.test.ts` crosses them against every locale, so a reading cannot ship
 * without its word. Same split as `replay.*` and `lib/replay/dji.ts`.
 *
 * ## `region` is a WORD and never a table of regions
 *
 * The code the API sends is painted raw beside this word. A table here mapping
 * codes to names would be a mapping this screen invented — the product's own
 * region vocabulary is nineteen INE long-form names and a country is not in it at
 * all — and a wrong region written on a flight is worse than a code somebody has
 * to look up, because it would be wrong in silence.
 */
export interface FlightTagsMessages {
  /** The meta label over the chips of a row. */
  legend: string;
  /** What the two kinds ARE, said once above the list and not on every chip. */
  autoNote: string;
  /** The readings, one sentence each. Keyed by the API's own key. */
  auto: {
    high_speed: string;
    night: string;
    rth_battery: string;
  };
  /** The word before a `region:<code>` code. See the block above. */
  region: string;
  /** The filter bar: a row of LINKS, so it needs no JavaScript and can be
   *  shared. Same decision as «con telemetría», written at the page. */
  filterLabel: string;
  filterAll: string;
  /** The label left nothing on screen. It says what to do — take it off — the
   *  way the telemetry filter's empty state already does. */
  filterEmpty: string;
  /** The editor, per row. A `<details>` and not a modal: it is server-rendered,
   *  it opens with no JavaScript and it closes without losing the page. */
  editLabel: string;
  fieldLabel: string;
  /** Why the readings are not in the field. Said where the field is, because
   *  that is where somebody wonders why they cannot delete «noche». */
  fieldHelp: string;
  save: string;
  saving: string;
  /** After a save that landed with no reload (`feedback_responsive_ux`). */
  saved: string;
  /** The save did not land. The field keeps what was typed. */
  failed: string;
  /** The two refusals, each naming its own limit. Refused and never truncated. */
  tooMany: string;
  tooLong: string;
  /** This flight carries no label of its own. Painted only inside the editor,
   *  never on the row: an empty chip list is the ordinary state of a logbook and
   *  labelling the ordinary is noise on every row. */
  none: string;
}

/**
 * The ZONE OF OPERATION of a location (issue #260).
 *
 * A location used to be a point and three hand-ticked boxes; a shoot happens
 * over hectares, so it is now one or several AREAS and the assessment is the
 * worst case over all of them.
 *
 * Two things about this block are not obvious. `reasons` is keyed by the
 * `AreaReason` values the API sends — the key travels and the words are composed
 * here, in the language of whoever is reading (#226), which is the rule
 * `flight_context` settled and the reason nothing normative is frozen into a
 * column. And `editor` is handed to the island as a PROPERTY: an island that
 * imported this catalogue would drag `es.ts` and `en.ts` into the browser
 * bundle, marketing copy included.
 */
export interface StudioLocationAreasMessages {
  title: string;
  kicker: string;
  lead: string;
  back: string;
  emptyTitle: string;
  emptyBody: string;
  areasTitle: string;
  columns: {
    name: string;
    kind: string;
    surface: string;
  };
  kinds: {
    circle: string;
    polygon: string;
  };
  edit: string;
  remove: string;
  removeConfirm: string;
  form: {
    label: string;
    editingLabel: string;
    name: string;
    kind: string;
    radius: string;
    radiusHelp: string;
    centre: string;
    save: string;
    create: string;
    cancel: string;
  };
  editor: LocationAreaEditorMessages;
  assessment: {
    title: string;
    /** The band beside a coverage. Never a rounded zero: a zone that DOES cross
     *  the area printed as 0 % is the one number this section must not print. */
    bands: {
      edge: string;
      partial: string;
      whole: string;
    };
    coveragePrefix: string;
    worstTitle: string;
    /** The general height of the open category, i.e. what applies where nothing
     *  over the area publishes a lower ceiling of its own. */
    limitCatalogue: string;
    limitZone: string;
    zonesTitle: string;
    zonesNone: string;
    protectedTitle: string;
    protectedNone: string;
    authorityPrefix: string;
    lowerPrefix: string;
    upperPrefix: string;
    updatedPrefix: string;
    openViewer: string;
    attributionPrefix: string;
    vintagePrefix: string;
  };
  conditions: {
    title: string;
    lead: string;
    sources: {
      MANUAL: string;
      MEASURED: string;
      OVERRIDE: string;
    };
    boxes: {
      in_ctr: string;
      near_aerodrome: string;
      in_protected_area: string;
    };
    measuredPrefix: string;
    storedPrefix: string;
    differs: string;
    overrideLabel: string;
    reason: string;
    reasonHelp: string;
    apply: string;
    withdraw: string;
  };
  /** Keyed by the `AreaReason` values of `aerset_domain.location_areas`. A key
   *  with no sentence behind it renders as nothing, and
   *  `test_location_areas.py` crosses the two lists in BOTH directions. */
  reasons: Record<string, string>;
}

/** The words the drawing island paints. Handed down as a property. */
export interface LocationAreaEditorMessages {
  drawPolygon: string;
  drawCircle: string;
  drawHelp: string;
  circleHelp: string;
  touchHelp: string;
  undo: string;
  clear: string;
  finish: string;
  cancel: string;
  radius: string;
  surface: string;
  satellite: string;
  refusals: Record<string, string>;
  mapFailed: string;
}

/**
 * The shoot in 3D (issue #292). ONE page with two faces, by the owner's rule of
 * 2026-09-23: on a computer or a tablet the area is drawn in 3D; on a phone
 * nothing is drawn and the same facts are printed. Both halves read the same
 * words, which is why they live in one block.
 */
export interface StudioScene3dMessages {
  title: string;
  kicker: string;
  lead: string;
  /** The #223 notice: a visual aid, its sources and where it stops. */
  advisory: string;
  noCoordsBefore: string;
  noCoordsLinkLabel: string;
  /** On a phone, above the summary: the 3D view exists and where. */
  phoneNote: string;
  noWebgl: string;
  loading: string;
  loadError: string;
  /** The controls. */
  controlsLabel: string;
  resetView: string;
  flat: string;
  layersLabel: string;
  layers: {
    terrain: string;
    buildings: string;
    zones: string;
    operation: string;
    ceiling: string;
    sun: string;
    aircraft: string;
    satellite: string;
  };
  aircraftLoading: string;
  aircraftNone: string;
  aircraftFailed: string;
  /** Before the model's credit, which a CC BY licence requires to be visible. */
  aircraftCredit: string;
  /** The model is drawn big so it can be seen; this says it. */
  aircraftScale: string;
  /** The legend beside the drawing. */
  legendLabel: string;
  legend: {
    prohibited: string;
    notice: string;
    info: string;
    other: string;
    operation: string;
    operationNoArea: string;
    ceiling: string;
    buildings: string;
    /** The Catastro's buildings inside its box (#303): floors × a constant. */
    buildingsCadastre: string;
    /** A zone's block (#308, 2026-09-25): what a solid edge is, and what a
     *  dashed one (the study area's cut, or the drawing's 600 m ceiling) is. */
    zoneEdge: string;
    zoneCut: string;
  };
  /**
   * The Catastro's heights (#303), asked after the view is up: while they come,
   * what they are once in, and each reason OpenStreetMap stays standing.
   */
  cadastre: {
    loading: string;
    readyBefore: string;
    readyAfter: string;
    noParts: string;
    noCoverage: string;
    unavailable: string;
    rateLimited: string;
    /** The heights are not in this plan (#306): OpenStreetMap stays, said so. */
    notInPlan: string;
  };
  /** The summary, which is the phone's whole page and the desktop's list. */
  summaryLabel: string;
  heightLabel: string;
  heightNone: string;
  /** «90 m» + this: how the planned height sits against the 120 m. */
  heightBelowCeiling: string;
  heightAboveCeiling: string;
  ceilingLabel: string;
  terrainLabel: string;
  terrainAfter: string;
  terrainUnavailable: string;
  terrainRateLimited: string;
  zonesLabel: string;
  zonesNone: string;
  zonesUnavailable: string;
  zonesRateLimited: string;
  zonesStale: string;
  zonesTruncated: string;
  zonesUnnamed: string;
  zonesPublished: string;
  zonesInMetres: string;
  zonesOverPoint: string;
  /** Split around the terrain figure. */
  zonesApproximateBefore: string;
  zonesApproximateAfter: string;
  zonesCapped: string;
  /** Under the canvas (#308), one line: the zones are clipped to the study area
   *  and what is dashed is the cut. The flight's view has its own. */
  studyNote: string;
  /** Before the take-off's zones, as chips: «Despegue dentro de». */
  takeoffInsideShort: string;
  /** Under a block's name: it covers the whole study area. */
  volumeCovers: string;
  /** Under a block's name: its top is the drawing's 600 m, not the zone's. */
  volumeCapped: string;
  /** Over the canvas too: the zones whose published outline holds the take-off point. */
  takeoffInside: string;
  /** Keyed by `scene3d.NotDrawn`. A key with no sentence renders nothing. */
  notDrawn: Record<string, string>;
  zonesOperationsNote: string;
  zonesOperationsLink: string;
  buildingsLabel: string;
  buildingsNoneBefore: string;
  buildingsNoneAfter: string;
  buildingsUnavailable: string;
  buildingsNote: string;
  buildingsNearest: string;
  buildingsInside: string;
  buildingsAt: string;
  sunLabel: string;
  sunAt: string;
  sunAzimuth: string;
  sunElevation: string;
  sunBelow: string;
  sunUnknown: string;
  sunNoHour: string;
  sunNote: string;
  /** Only where the view is drawn. */
  sunLightNote: string;
  /** The eight compass words, N first, clockwise. */
  compass: string[];
  lawLabel: string;
  /** Beside the Spanish quote in any other language. */
  quotedAsPublished: string;
  sourcesLabel: string;
  sources: {
    terrain: string;
    buildings: string;
    base: string;
    sun: string;
  };
}

export interface Pages {
  extension: ExtensionMessages;
  pricing: PricingMessages;
  home: HomeMessages;
  product: ProductMessages;
  login: LoginMessages;
  signup: SignupMessages;
  /**
   * The two public forms and the two second rounds that could come out whole.
   * They are the last step of the funnel and the first pages whose copy is not
   * all here: the consent sentence is SERVED, in the language of the route. See
   * the block above.
   */
  waitlist: WaitlistMessages;
  waitlistUnsubscribe: WaitlistUnsubscribeMessages;
  /** The notice mail's unsubscribe (issue #262). See the interface. */
  noticeUnsubscribe: NoticeUnsubscribeMessages;
  /**
   * The confirmation page, added once the owner ruled on its instrument
   * (2026-08-21): English chrome around a Spanish Van Westendorp, labelled.
   * See `WaitlistConfirmMessages` for what this block deliberately leaves out.
   */
  waitlistConfirm: WaitlistConfirmMessages;
  /**
   * The dead end behind the door. It has ONE address and no prefixed twin, and
   * it never will: its language is chosen rather than routed. See
   * `AccessLimitedMessages` for the two answers and for why neither is a
   * redirect.
   */
  accessLimited: AccessLimitedMessages;
  contact: ContactMessages;
  contactValidate: ContactValidateMessages;
  studioAccount: AccountPageMessages;
  studioSettings: SettingsPageMessages;
  /**
   * Everything the studio REFUSES in words of its own that is not a form's
   * validation: Better Auth's rejections, the plan sentences of the team cap, the
   * two removal brakes, a studio's address and an account's name.
   *
   * Written once per language and composed with the `locale` of the person who
   * will READ it. See the interface for why that changed in #520.
   */
  studioRefusals: StudioRefusalMessages;
  /**
   * Phase 2: the screens where the WORK is. Same rule as the two above — they
   * are pages in every sense this type cares about and have no second route
   * under a locale prefix.
   */
  studioStoryboards: StudioStoryboardsMessages;
  /** Issue #585: the read-only API keys a studio hands to a third party. */
  studioApiKeys: StudioApiKeysMessages;
  studioAi: StudioAiMessages;
  studioLightwake: StudioLightwakeMessages;
  studioProjectStoryboard: StudioProjectStoryboardMessages;
  studioDocuments: StudioDocumentsMessages;
  studioLawCatalogue: StudioLawCatalogueMessages;
  studioShoot: StudioShootMessages;
  /** Issue #615. */
  lightwakeIdeas: LightwakeIdeasMessages;
  studioRepairs: StudioRepairsMessages;
  studioSpot: SpotPageMessages;
  studioOperations: OperationsPageMessages;
  /** Phase 3, batch A. See the block above for what these fifteen leave out. */
  /** ADR-060, epic #383: the studio's photo and video library. */
  studioLibrary: StudioLibraryMessages;
  studioClients: StudioClientsMessages;
  studioClient: StudioClientMessages;
  studioProjects: StudioProjectsMessages;
  studioProject: StudioProjectMessages;
  studioCatalogue: StudioCatalogueMessages;
  studioShoots: StudioShootsMessages;
  studioChecklists: StudioChecklistsMessages;
  /** Issue #280: the buildings of RD 517/2024 art. 40 around a shoot. */
  studioBuildings: StudioBuildingsMessages;
  studioPermitDraft: StudioPermitDraftMessages;
  /** Issue #292: the shoot's area in 3D, and the same facts in text on a phone. */
  studioScene3d: StudioScene3dMessages;
  studioCrew: StudioCrewMessages;
  studioCrewMember: StudioCrewMemberMessages;
  studioLocations: StudioLocationsMessages;
  /** Wave 65, issue #260: a location is an area of operation, not a point. */
  studioLocationAreas: StudioLocationAreasMessages;
  studioEquipment: StudioEquipmentMessages;
  /** The printable QR labels of the inventory (issue #281), born bilingual. */
  studioEquipmentLabels: StudioEquipmentLabelsMessages;
  studioProposeModel: StudioProposeModelMessages;
  studioPortfolio: StudioPortfolioMessages;
  studioFlights: StudioFlightsMessages;
  studioMir: StudioMirMessages;
  /**
   * What the three place-search proxies (`/api/geocode`, `/api/lugares`,
   * `/api/zonas`) answer when they refuse, in the language the island asked for.
   * Not a page: they paint no HTML, and `LocationPicker` and two more islands
   * show `payload.error` as it comes.
   */
  placeSearch: PlaceSearchMessages;
  /** `/colaboracion`: the partner organisation's screen (an academy, a conference). */
  partnerArea: PartnerAreaMessages;
  /**
   * Phase 3, batch B: the community, the panel and what you tell us. NINE
   * entries for TWELVE screens — `/studio/perfil` and `/studio/extension` are
   * an `Astro.redirect` and nothing else, and the two spot forms share one
   * block because they are one form. See the block above.
   */
  studioPanel: StudioPanelMessages;
  studioContributions: StudioContributionsMessages;
  studioCommunityMap: StudioCommunityMapMessages;
  studioSpotForm: StudioSpotFormMessages;
  studioFly: StudioFlyMessages;
  studioTraining: StudioTrainingMessages;
  studioSupport: StudioSupportMessages;
  studioSupportThread: StudioSupportThreadMessages;
  studioNotifications: StudioNotificationsMessages;
  /**
   * THE JOB BOARD (#231, F2). Five screens, bilingual from birth rather than
   * ported afterwards — which is the whole point of the catalogue existing
   * before the feature did.
   *
   * They are the first screens of the studio behind a runtime flag: with
   * `JOB_BOARD_UI` off they do not exist in that environment at all. The copy
   * travels in the image either way, and that is not a contradiction — what the
   * flag hides is the screen, not the language it would have been served in.
   */
  studioJobBoard: StudioJobBoardMessages;
  studioJobOffer: StudioJobOfferMessages;
  studioJobApplications: StudioJobApplicationsMessages;
  studioJobPostings: StudioJobPostingsMessages;
  studioJobPosting: StudioJobPostingMessages;
  /**
   * `/invitacion`. A page in every sense this type cares about, and like the
   * studio's it has NO second route under a locale prefix — see the block
   * above for why its language is the account's rather than the address's.
   */
  invitations: InvitationsPageMessages;
  /**
   * `/invitacion/<id>`, the single-invitation accept/reject screen. Same
   * mechanism and same routing constraint as `invitations`: the account's
   * language when there is a session, Spanish when there is not, never a prefix.
   */
  invitationToken: InvitationTokenMessages;
  /**
   * `/studio/vuelos/importar`, the DJI record (#242). A page in every sense
   * this type cares about — its own address inside the studio, no locale-prefixed
   * twin — and the island it mounts takes its words as a PROPERTY, like every
   * other one: an island that imports this file drags both catalogues into the
   * browser bundle.
   */
  flightImport: FlightImportMessages;
  /**
   * The LABELS of a flight (#245, wave 58). A block of its own for the reason
   * `flightImport` is one: the chips are painted on the logbook, the filter bar
   * sits above it and the same words will be wanted by the panel — and a sentence
   * written twice is a sentence corrected once. See `FlightTagsMessages`.
   */
  flightTags: FlightTagsMessages;
  /**
   * `/studio/vuelos/<id>/reproducir`, the black box's replay (#243). Bilingual
   * from birth like the board and the import: the screen was written after the
   * catalogue existed, so there is no inline copy to port. Its island takes the
   * whole block as a PROPERTY for the reason above.
   */
  replay: ReplayMessages;
  /**
   * `/studio/incidencias/**`, the occurrence reports (#239, F1). Three screens
   * and a block of their own, born bilingual like the board and the import.
   */
  occurrence: OccurrenceMessages;
  /**
   * Sharing a replay with a caducable link (#248). A block and not a corner of
   * `replay`, because HALF of it is read on the public page at the other end of
   * the link — a page with no session, outside the studio, whose words cannot
   * live inside the studio screen's own block.
   */
  flightShare: FlightShareMessages;
  /** Taking a flight, or the whole logbook, out of the studio (#248). Its own
   *  block for the reason `flightTags` has one: the menu is painted on the
   *  replay and the history link on the logbook, and a sentence written twice is
   *  a sentence corrected once. */
  flightExport: FlightExportMessages;
  /**
   * The ANALYSIS view of a flight (#254). Its own block and not a corner of
   * `replay`, for the reason `flightExport` has one: half of it is painted on the
   * REPLAY screen — the link across and the strip of record-wide figures — and a
   * sentence written twice is a sentence corrected once.
   */
  flightAnalysis: FlightAnalysisMessages;
  /** The analysis screen's 3D view of a recorded flight (#303). */
  flightScene3d: FlightScene3dMessages;
  /**
   * The photos and the videos of a flight, read off the record's own marks and,
   * from the card, matched to the files themselves (2026-10-01). Its own block:
   * the analysis ruler, the scrubber and the 3D view all paint from it.
   */
  flightMedia: FlightMediaMessages;
  /**
   * The September plan split (#306). A block of its own and not a corner of
   * `pricing`: half of it is read by `/precios` and half by the studio screens
   * that served the free half of something, and a sentence written twice is a
   * sentence corrected once.
   */
  planGates: PlanGatesMessages;
}

/** The name of a page that has copy in the catalogue. Derived, never listed. */
export type PageKey = keyof Pages;

export interface Messages extends Pages {
  /** What a draft locale says about itself, above the fold. */
  draftNotice: string;
  /** The banner, the navigation and the footer. Not a page; see above. */
  chrome: ChromeMessages;
  /** What more than one page paints. Not a page either; see `SharedMessages`. */
  shared: SharedMessages;
  /** The studio's own chrome. Not a page: all 38 screens paint it. */
  studioChrome: StudioChromeMessages;
  /** The delete-account island, which `/studio/cuenta` hands down as a prop. */
  deleteAccount: DeleteAccountMessages;
  /**
   * The weather, which THREE surfaces paint and which therefore is not a page.
   * See `WeatherMessages` for why this is the one block that merged.
   */
  weather: WeatherMessages;
  /** The light of a shoot day (issue #279): the shoot's record and the storyboard. */
  light: LightMessages;
  /** The navigation satellites over a shoot (issue #288): the shoot's record. */
  gnss: GnssMessages;
  /** «Rodando» (#341): the live view, which its island takes as a slice. */
  live: LiveMessages;
  /** «Rodando»'s premium voice and «Preguntar» (#341, wave D). */
  liveVoice: LiveVoiceMessages;
  /** «Rodando»'s pre-flight video of the site (#370): the chrome around the reading. */
  preflightVideo: PreflightVideoMessages;
  /** «Rodando»'s TOWER: the crew's channel — calls, chat and voice notes (#372). */
  liveTower: LiveTowerMessages;
  /** The words of a wait: the navigation indicator and the placeholders. */
  loading: LoadingMessages;
  /** The PRG confirmation, which twenty studio screens share. */
  flash: FlashMessages;
  /** The pager of the studio's lists (issue #298). Not a page: see the interface. */
  pagination: PaginationMessages;
  rowDelete: RowDeleteMessages;
  /** The storyboard board island, which its page hands down as a prop. */
  storyboardBoard: BoardMessages;
  /** The assistant island, which `Studio.astro` hands down on all 38 screens. */
  agentPanel: AgentPanelMessages;
  /**
   * The shoot's airspace map, which the two `rodajes` screens paint. Not a
   * page, for the same reason `weather` is not one.
   */
  locationMap: LocationMapMessages;
  /**
   * The panel a studio list opens its form in. Not a page either: seventeen
   * screens mount it, and it reads the locale off the session like they do.
   */
  actionPanel: ActionPanelMessages;
  /**
   * The studio's API handlers. Not a page — they answer JSON, not markup — and
   * they read the locale from the session like every screen. See above.
   */
  studioApi: StudioApiMessages;
  /** FastAPI's 422, said per field and in the reader's language. See the interface. */
  formErrors: FormErrorMessages;
}

export const CATALOGUE: Record<Locale, Messages> = { es: ES, en: EN };

/**
 * The copy of one page in one locale.
 *
 * The indirection buys the thing a bare `CATALOGUE[locale].extension` does not:
 * the page name is checked against `PageKey`, so a typo is a compile error
 * rather than `undefined` reaching the markup and painting an empty section —
 * which is the silent half of every «degrades quietly» this repository has
 * paid for.
 */
export function copyFor<K extends PageKey>(locale: Locale, page: K): Pages[K] {
  return CATALOGUE[locale][page];
}

/**
 * The marketing chrome in one locale.
 *
 * It is resolved in `Marketing.astro` and handed to the three islands as
 * PROPS, and the alternative — each island importing this itself and taking a
 * two-character `locale` like `ExtensionPage.astro` does — was measured and
 * rejected: an island that imports the catalogue pulls `es.ts` and `en.ts` into
 * the CLIENT bundle, page copy included, so every marketing page would start
 * shipping the copy of `/extension` to a visitor who is not on it. Property
 * lookups do not tree-shake.
 *
 * Passing the slice keeps exactly one locale in the document, keeps the islands
 * free of any i18n import, and cannot be got wrong: the three slices have three
 * different types.
 */
export function chromeFor(locale: Locale): ChromeMessages {
  return CATALOGUE[locale].chrome;
}

/**
 * The blocks more than one page paints, in one locale.
 *
 * Same shape and same reason as `chromeFor`: the page resolves the slice and
 * hands it down as a PROPERTY, so no island imports the catalogue and no
 * marketing page ships the copy of a page nobody is on.
 */
export function sharedFor(locale: Locale): SharedMessages {
  return CATALOGUE[locale].shared;
}

/**
 * The studio's chrome in one locale.
 *
 * Same shape and same reason as `chromeFor`, with one difference worth reading:
 * the locale it is called with comes from the SESSION and not from the address.
 * `Studio.astro` resolves it once per render and hands each island its slice, so
 * the whole studio speaks one language per person and no island imports this
 * file. See the studio block above for what that measured.
 */
export function studioFor(locale: Locale): StudioChromeMessages {
  return CATALOGUE[locale].studioChrome;
}

/** The delete-account island's words. A slice, for the reason above. */
export function deleteAccountCopy(locale: Locale): DeleteAccountMessages {
  return CATALOGUE[locale].deleteAccount;
}

/**
 * The weather's words in one language, for the three surfaces that paint it.
 *
 * `ShootWeatherPanel`, `ForecastHoursTable` and `WeatherIcon` are `.astro`
 * components and could import this file with no cost to the browser — the studio
 * is SSR. They are handed the slice all the same, because the SCREEN has already
 * resolved the locale once per render and a component that resolves it again is
 * a second reader of the session inside one page.
 */
export function weatherFor(locale: Locale): WeatherMessages {
  return CATALOGUE[locale].weather;
}

/** The light of a shoot day in one language. Same reason as `weatherFor`. */
export function lightFor(locale: Locale): LightMessages {
  return CATALOGUE[locale].light;
}

/** The GNSS section in one language. Same reason as `weatherFor`. */
export function gnssFor(locale: Locale): GnssMessages {
  return CATALOGUE[locale].gnss;
}

/** «Rodando»'s words in one language, handed to its island as a slice. */
/** «Rodando»'s voice words in one language (#341, wave D). */
export function liveVoiceFor(locale: Locale): LiveVoiceMessages {
  return CATALOGUE[locale].liveVoice;
}

export function liveFor(locale: Locale): LiveMessages {
  return CATALOGUE[locale].live;
}

/** The pre-flight video's words in one language (#370), handed to its island. */
export function preflightVideoFor(locale: Locale): PreflightVideoMessages {
  return CATALOGUE[locale].preflightVideo;
}

/** «Rodando»'s tower words in one language (#372), handed to the island as a slice. */
export function liveTowerFor(locale: Locale): LiveTowerMessages {
  return CATALOGUE[locale].liveTower;
}

/**
 * The words of a wait in one language. Resolved by the layout (for the
 * navigation indicator) and by the screen (for its placeholders), and handed
 * down as a slice for the reason above.
 */
export function loadingFor(locale: Locale): LoadingMessages {
  return CATALOGUE[locale].loading;
}

/** The storyboard island's words. A slice, for the reason above. */
export function boardCopy(locale: Locale): BoardMessages {
  return CATALOGUE[locale].storyboardBoard;
}

/** The assistant island's words. A slice, for the reason above. */
export function agentPanelCopy(locale: Locale): AgentPanelMessages {
  return CATALOGUE[locale].agentPanel;
}

/**
 * The studio API handlers' words in one language.
 *
 * Called with the locale from `context.locals.session.locale`, which the
 * middleware has already resolved for the request. A slice, for the same reason
 * as the rest: one language, and the handler imports the catalogue on the SERVER
 * where the browser bundle does not carry it.
 */
export function studioApiFor(locale: Locale): StudioApiMessages {
  return CATALOGUE[locale].studioApi;
}

/** The sentences for a 422 of FastAPI's own, in one language. Read by `errorMessage`. */
export function formErrorsFor(locale: Locale): FormErrorMessages {
  return CATALOGUE[locale].formErrors;
}

/** The PRG confirmation in one language. The only door to those fifteen words. */
export function flashFor(locale: Locale): FlashMessages {
  return CATALOGUE[locale].flash;
}

/** The pager's words in one language (issue #298). A slice, for the reason above. */
export function paginationFor(locale: Locale): PaginationMessages {
  return CATALOGUE[locale].pagination;
}

export function rowDeleteFor(locale: Locale): RowDeleteMessages {
  return CATALOGUE[locale].rowDelete;
}

/* ════════════════════════════════════════════════════════════════════════════
   THE STUDIO, phase 3 · lot B — the COMMUNITY, the panel and what you tell us

   Twelve screens: `/studio`, the five of `spots/**`, `volar`, `formacion`, the
   two of `soporte/**`, `notificaciones` and `perfil`. Two of the twelve own no
   block and never will —`perfil` and `extension/index` are `Astro.redirect`
   and nothing else— which is written here because a reader counting entries
   will otherwise go looking for them.

   ## The islands take a SLICE of their page's block, and it is not tidiness

   Six React islands hang off these screens (`SpotsMap` → `SpotPanel`,
   `SpotPicker`, `VolarMap`, `CamposVolar`, `BuscadorLugar`). An island that
   imports this file drags `es.ts` AND `en.ts` into the BROWSER bundle, copy of
   the marketing pages included, because the properties of an object are not
   tree-shaken — measured in the chrome wave and true again here. So every one
   of them takes its words as a PROPERTY, nested under the block of the page
   that mounts it, which is also what keeps «where does this sentence live»
   answerable by looking at the screen.

   ## What is NOT in these blocks, and each absence is a decision

   - **The six verdict tones.** Label, explanation and colour live in
     `components/spots/difficulty.ts`, in both languages, and they may not move
     here: `test_proven_verdict.py` fails any web file that uses three or more
     of the six verdict values as object KEYS, and a block keyed `libre:`,
     `sencillo:`… would put that shape into `es.ts` and into `en.ts` at once —
     turning the single tone table the guard exists to protect into three, and
     being accused by it on the way. Same shape as `capacidades.ts`.
   - **The level names of the community** («Novato», «Explorador»…). The API
     serves `level_name` and the screen only reads the local ladder to say what
     the NEXT one is called: two names for one level is the #65 failure, and the
     one that arrives from the server is the one that wins.
   - **The MIR field labels** (`lib/mir.ts`). They name the boxes of the
     Ministry's own form, so the panel's warning translates and the list of what
     is missing does not — an English label there names a field nobody will find
     on that form. It is the same line the citation of `/producto` draws.
   - **MapLibre's own controls**, which are not copy of ours at all: the zoom
     buttons, the marker's title and the gesture hint are drawn by the library
     out of `lib/maplibre-comun.ts`. They gained their second language on
     2026-08-24 (phase 4) — `MAPLIBRE_LOCALE_EN` and `maplibreLocale`, added to
     BOTH twins and to `test_maplibre_twins.SHARED` in one step, because that
     module imports nothing and is therefore shared by PATH between the two
     webs. It cannot live here: this catalogue is what an island may not
     import.
   - **The example places of the search box** («Santander, Zamora, Sierra de
     Gredos…»). Proper nouns, and the engine covers Spain only, so an English
     reader searches exactly the same names. They stay in the component, the way
     the mock-up's proper nouns stayed in `/en`.
   - **Anything the API answers**: a spot's vocabulary, a points-ledger line, a
     sponsored placement's title and call to action, a notification's title and
     body, an award's note, a support message. They arrive composed and are
     painted as they arrive.
   ══════════════════════════════════════════════════════════════════════════ */

/**
 * `components/ActionPanel.astro`, the panel every studio list opens its form in.
 *
 * Not a page: seventeen screens paint it (issue #255). One single word, and it
 * is here rather than inline because the studio's language comes from the
 * person — a `Cerrar` written into the component would be Spanish shown to
 * somebody who chose English, which is the whole shape #226 exists to stop.
 */
export interface ActionPanelMessages {
  /** The close link. **In plain Spanish**: the caps come from the CSS. */
  close: string;
}

/**
 * The shoot's airspace map (`components/LocationMap.astro`).
 *
 * It is NOT a page: `rodajes/[id]` and `rodajes/[id]/operaciones` both paint it,
 * which is the same reason `weather` and `flash` are not pages either. Its
 * `locale` defaults to Spanish in the component, so a third screen that mounts
 * it tomorrow and passes nothing prints what it printed before.
 *
 * **Seven of these thirteen are read by a browser `<script>` and not by the
 * template**, so they travel in `data-` attributes and never through
 * `define:vars` — that directive makes Astro's compiler DROP every other
 * attribute of the tag, the `nonce` included, and the script is then thrown away
 * by the CSP with nothing said anywhere.
 */
export interface LocationMapMessages {
  /** Legend: the solid red outline. */
  legendAffects: string;
  /** Legend: the dashed outline. Only painted when some zone is out of reach. */
  legendAboveHeight: string;
  legendTap: string;
  expand: string;
  close: string;
  /** The line under the enlarged map. ENAIRE is a name and travels with it. */
  sourceNote: string;
  /** The zone card's heading when servAIS publishes no `kind`. */
  zoneKindFallback: string;
  /** The operational answer, which is the first thing on the card. */
  stateOut: string;
  /** An AMSL floor cannot be decided from here: it depends on the terrain. */
  stateUndecidable: string;
  stateIn: string;
  cardSource: string;
  /** Painted INSIDE the frame when the style does not come down. */
  loadError: string;
  /** The orthophoto toggle. Caps, like every `btn-row` of the studio. */
  satellite: string;
  /** The experimental layer of visible air traffic (#296). */
  traffic: TrafficLayerMessages;
}

/**
 * The words of the «Tráfico visible» layer on the shoot's map (#296, #304).
 *
 * **Three sentences here are not copy that can be shortened, and they travel
 * together**: what the layer is (`what`), what it does NOT show (`missing`) and
 * what its altitudes are (`altitude`). They are the study's §5 «obligatorio,
 * siempre visible», and the only thing that separates situational awareness from
 * a promise. Since #304 they name BOTH networks —adsb.lol (ADS-B) and the Open
 * Glider Network (FLARM, FANET)— and what each one does not see. None of them may
 * say «no hay tráfico»: the empty state is `empty`, which names what does not
 * reach US and says the other half out loud — `test_no_promises.py` bans the
 * other form in both languages.
 *
 * They are read by a browser `<script>`, so they travel as one JSON block beside
 * the map (the zones' own channel), never through `define:vars`.
 */
export interface TrafficLayerMessages {
  /** The toggle. The label carries «experimental»: the owner's decision. */
  toggle: string;
  what: string;
  missing: string;
  altitude: string;
  /** The legend: how a filled glyph (ADS-B) and an outlined one (OGN) read. */
  legendAdsb: string;
  legendOgn: string;
  /** «Radio de 15 km, por debajo de 10000 ft»: the numbers come from the API. */
  scopeBefore: string;
  scopeMiddle: string;
  scopeAfter: string;
  loading: string;
  /** «Actualizado hace 4 s» / «Updated 4 s ago». */
  updated: string;
  ageBefore: string;
  ageAfter: string;
  aircraftOne: string;
  aircraftMany: string;
  /** The empty state, whole. Never «no hay tráfico». */
  empty: string;
  /** The two networks' names, as the per-source sentences write them. */
  nameAdsb: string;
  nameOgn: string;
  /** The network in an aircraft's label, short: «ADS-B» / «OGN». */
  markerAdsb: string;
  markerOgn: string;
  /** «De {fuente} se muestra la última respuesta conocida, de hace N s: …». */
  staleBefore: string;
  staleMiddle: string;
  staleAfter: string;
  /** «Sin datos de {fuente} ahora mismo: …» — one source missing, the other drawing. */
  missingBefore: string;
  missingAfter: string;
  /** OGN devices left out because their privacy choice could not be checked. */
  privacyUnverified: string;
  /** No answer at all. Also never an empty sky. */
  unavailable: string;
  /** The shoot's location has no coordinates. */
  noCoordinates: string;
  altitudeUnknown: string;
  /** Unit suffixes, which say WHICH altitude the figure is. */
  pressureUnit: string;
  geometricUnit: string;
  /** The word for what it is, by category: rotorcraft, light, glider, hang glider /
   *  paraglider, lighter-than-air, parachutist, unmanned, anything else. */
  kindRotor: string;
  kindLight: string;
  kindGlider: string;
  kindWing: string;
  kindBalloon: string;
  kindParachute: string;
  kindDrone: string;
  kindOther: string;
}

/** What both support screens paint. The MAPPING to the API's values stays on
 *  the screen, the way `Flash.astro` keeps its `?ok=` keys: those left-hand
 *  values are the server's vocabulary and a key that drifted from one would
 *  paint the raw `in_progress` at whoever is waiting for an answer. */
export interface SupportVocabularyMessages {
  states: {
    new: string;
    inProgress: string;
    resolved: string;
  };
  kinds: {
    problem: string;
    missing: string;
    question: string;
  };
}

/** `/studio` — the panel: what you have to do and what is about to bite you. */
/**
 * The panel's «Vuelos» section (issue #245, phase 4 «Flota»).
 *
 * Parity with open-dronelog's `Overview`, over OUR data — the issue says that in
 * as many words, and it also says what is not copied: thresholds by «days» with no
 * aeronautical reason behind them. There are none here.
 *
 * ## Where a figure came from is COPY and not decoration
 *
 * `loggedOnly` and `loggedCount*` are the sentence that makes the maxima readable:
 * a height, a speed and a distance from home can only come from a flight that
 * carries a record, and a row somebody typed has a date, a duration and nothing
 * else. A maximum shown as if it were over every flight would be a measurement of
 * a set that never measured it.
 *
 * `heightNote` is the other half of the same care, and it is a rule of the house
 * (ADR-026, and CLAUDE.md writes it down): the height is over the TAKE-OFF point
 * and never above sea level. A figure that looks aeronautical without being one is
 * worse than not having it.
 *
 * ## The activity map's legend says «menos» and «más», never a number
 *
 * The five steps are computed over THIS studio's own year (see
 * `components/panel/ActivityMap.astro`), so a legend with figures on it would be
 * true for one studio and false for the next.
 *
 * `weekdays` starts on MONDAY and `months` in January. They are the one place in
 * this catalogue where a translator receives a list whose ORDER carries meaning,
 * which is why it is said here and not left to be inferred.
 */
export interface StudioPanelFleetMessages {
  label: string;
  lead: string;
  seeLogbook: string;
  asOfBefore: string;
  unavailableKicker: string;
  unavailableTitle: string;
  unavailableBody: string;
  emptyTitle: string;
  emptyBody: string;
  emptyCta: string;
  loggedOnly: string;
  loggedCountBefore: string;
  loggedCountAfter: string;
  totalsLabel: string;
  totalFlights: string;
  totalTime: string;
  totalDistance: string;
  totalPhotos: string;
  totalVideo: string;
  maximaLabel: string;
  maxHeight: string;
  maxSpeed: string;
  maxFromHome: string;
  heightNote: string;
  averagesLabel: string;
  averageDuration: string;
  averageDistance: string;
  averageSpeed: string;
  activityLabel: string;
  activityNote: string;
  activityLess: string;
  activityMore: string;
  /** Seven initials, MONDAY first. Order carries meaning here. */
  weekdays: readonly string[];
  /** Twelve short month names, January first. */
  months: readonly string[];
  flightOne: string;
  flightMany: string;
  noFlightsThatDay: string;
  chartsLabel: string;
  chartAircraft: string;
  chartBattery: string;
  chartDuration: string;
  chartHour: string;
  chartEmpty: string;
  chartUnit: string;
  /** A battery the record named by serial and the inventory does not hold. */
  unpaired: string;
  /** The open top band's prefix, and it says «desde» and not «más de» ON PURPOSE:
   *  the route's last band is `duration_min >= 20`, so a flight of exactly twenty
   *  minutes is in it and «more than 20 min» would be false about the bar it labels.
   *  The four bands were dead on the screen until wave 77 (see
   *  `components/panel/flight-stats.ts`), which is when the boundary became
   *  something a reader could be wrong about. */
  bandOpenBefore: string;
  bandUnit: string;
  hourSuffix: string;
  locationsLabel: string;
  locationsNote: string;
  locationsHeat: string;
  locationsPoints: string;
  locationsEmpty: string;
  locationsCell: string;
  topLabel: string;
  topLongest: string;
  topFurthest: string;
  topReplay: string;
  pilotsLabel: string;
  pilotsNote: string;
  pilotName: string;
  pilotFlights: string;
  pilotTime: string;
  hourUnit: string;
  minuteUnit: string;
  unknownValue: string;
}

export interface StudioPanelMessages {
  title: string;
  kicker: string;
  /** The studio selector's only rejection (issue #185). */
  leftStudioKicker: string;
  leftStudioTitle: string;
  leftStudioBody: string;
  /** After answering the one-click question. It promises we will not ask again. */
  thanks: string;
  mirKicker: string;
  mirTitleOne: string;
  mirTitleManyBefore: string;
  mirTitleManyAfter: string;
  mirAction: string;
  alertCritical: string;
  alertWarn: string;
  /** `INFO`. The word is the inbox's («Nota»): the panel used to call these
   *  «Aviso», which is what it calls a `WARN` one screen away. */
  alertInfo: string;
  alertAction: string;
  allNotices: string;
  /**
   * The start-up checklist, and its section kicker.
   *
   * The list existed and the FRAME did not: three rows floating between the
   * warnings and «// 02 Trámites con plazo», with no kicker and no numeral, so
   * on a brand-new studio they read as three more warnings — which is exactly
   * what they are not. Nothing here is broken or expiring; what is here is
   * onboarding, and a numeral is what says so (`DESIGN.md`: the numeral is
   * identity). Giving it one renumbered the whole column, which is the other
   * half of that rule.
   */
  setupLabel: string;
  setupEquipment: string;
  setupProject: string;
  setupShoot: string;
  setupCta: string;
  deadlinesLabel: string;
  overdueOne: string;
  overdueMany: string;
  openOne: string;
  openMany: string;
  noLiveShootsTitle: string;
  noLiveShootsBody: string;
  nothingDueTitle: string;
  nothingDueBody: string;
  /** The tag on a procedure's row: «venció hace 3 d» / «quedan 3 d». */
  dueOverdueBefore: string;
  dueOverdueAfter: string;
  dueToday: string;
  dueLeftBefore: string;
  dueLeftAfter: string;
  resolve: string;
  nextShootLabel: string;
  seeAll: string;
  noNextTitle: string;
  noNextBody: string;
  planOne: string;
  daysLeftBefore: string;
  daysLeftAfter: string;
  night: string;
  checklist: string;
  openShoot: string;
  gearOne: string;
  gearManyAfter: string;
  projectsLabel: string;
  noProjectsTitle: string;
  noProjectsBody: string;
  createOne: string;
  /** The «Vuelos» section (issue #245). */
  fleet: StudioPanelFleetMessages;
}

/**
 * «Sitios donde ya vuelas» (issue #249): the strip on `/studio/spots`.
 *
 * **Not one of these sentences may say anything about the PLACE.** What the API
 * serves is a count of the studio's own take-off points; the airspace is
 * classified when — and only when — somebody creates the spot, so a word like
 * «buen sitio» or «libre» here would be the product granting permission by
 * omission. `test_no_promises.py` sweeps this file like any other.
 */
export interface StudioSuggestionsMessages {
  label: string;
  lead: string;
  /** «4 despegues en 3 días» — the whole claim, said as a count. */
  countBefore: string;
  countMiddle: string;
  countAfter: string;
  /** «entre el 03/06/2026 y el 21/07/2026». */
  betweenBefore: string;
  betweenMiddle: string;
  /** «Hasta 118 m sobre el punto de despegue». */
  heightBefore: string;
  heightAfter: string;
  heightUnknown: string;
  /** When IGN could not name the municipality, the point names itself. */
  unnamedPlace: string;
  create: string;
  dismiss: string;
  dismissed: string;
  dismissError: string;
  emptyTitle: string;
  emptyBody: string;
}

/** `/studio/spots` — your signature, your points and where they came from. */
export interface StudioContributionsMessages {
  title: string;
  kicker: string;
  seeCommunity: string;
  uploadSpot: string;
  saveError: string;
  saved: string;
  signatureLabel: string;
  noName: string;
  isAccountName: string;
  memberSinceBefore: string;
  signedThisWay: string;
  visibleToAnyone: string;
  displayNameLabel: string;
  displayNamePlaceholder: string;
  displayNameHelp: string;
  bioLabel: string;
  bioPlaceholder: string;
  bioHelp: string;
  handleLabel: string;
  handlePlaceholder: string;
  handleHelp: string;
  publicPageLabel: string;
  /** Split around `<host>/u/…`, which is an address and does not move. */
  publicPageBefore: string;
  publicPageAfter: string;
  save: string;
  /**
   * The confirmation of a WITHDRAWN spot (wave 80, `borrado-dossier.md` §6.4).
   *
   * `/studio/spots/[slug]` has redirected here with `?ok=deleted` since the
   * community shipped and **this screen mounts no `<Flash>`** — it reads
   * `perfil` and `silenciado` by hand — so the card vanished, the map lost a
   * pin and the screen said nothing at all. It is worded as the redirect's own
   * reason: whoever withdraws a spot is sent HERE and not to the map so they
   * can see that the points it earned did not go with it.
   */
  withdrawn: string;
  sheetLabel: string;
  level: string;
  /** «12 puntos para Explorador»: the figure and the level's NAME are data. */
  pointsToNext: string;
  points: string;
  pointsNote: string;
  spots: string;
  spotsNote: string;
  ledgerLabel: string;
  columns: {
    when: string;
    what: string;
    where: string;
    points: string;
  };
  removedSpot: string;
  ledgerNoteBefore: string;
  ledgerNoteMiddle: string;
  ledgerNoteAfter: string;
  /**
   * The same note when the table is only the LAST page of the ledger (wave 66).
   *
   * The sentence above claims the rows add up to the total, which is the whole
   * point of a ledger — and it is false the moment somebody has more entries
   * than the page asks for. Measured with 27 entries: the table showed 480 and
   * the sentence said 530. So there are two sentences and the screen picks by
   * ADDING UP, never by trusting the page size.
   */
  ledgerPartialBefore: string;
  ledgerPartialMiddle: string;
  ledgerPartialAfter: string;
  awardsLabel: string;
  pointsSuffix: string;
  emptyTitle: string;
  emptyBody: string;
  emptyCta: string;
  /** The «Sitios donde ya vuelas» strip (#249). */
  suggestions: StudioSuggestionsMessages;
}

/** The floating map island of `/studio/spots/mapa`. A slice; see the header. */
export interface SpotsMapMessages {
  searchLabel: string;
  searchPlaceholder: string;
  searching: string;
  search: string;
  /** Fallback when the geocoder answers an error with no sentence of its own. */
  searchFailed: string;
  searchFailedNow: string;
  filterAll: string;
  loading: string;
  zoomInToSee: string;
  loadFailed: string;
  emptyHere: string;
  /**
   * «Más de 20000 spots a la vista» — printed only when the map route says it
   * stopped at its `MAP_CEILING` (issue #299), before the ceiling itself.
   */
  moreThan: string;
  spotOne: string;
  spotMany: string;
  zoomInForAll: string;
  /**
   * After a cluster's count, as the hover title of its circle (issue #299):
   * «12 spots agrupados aquí · pulsa para acercar».
   */
  clusterHint: string;
  /** The toggle of the keyboard's list of the spots in view, and its label. */
  listShow: string;
  listHide: string;
  listLabel: string;
  /** Beside the ceiling note: which pins are drawn when the box held more. */
  cappedShowing: string;
  /** «Se listan los 200 primeros por nombre · …», around the list's limit. */
  listMoreBefore: string;
  listMoreAfter: string;
}

/** The spot's side card, opened from the map. A slice of a slice: the page hands
 *  it to `SpotsMap` and `SpotsMap` hands it on. */
export interface SpotPanelMessages {
  unverified: string;
  verified: string;
  closeLabel: string;
  /** `aria-label`, `<iframe title>` and photo `alt`, each followed by the name. */
  sheetOfBefore: string;
  videoOfBefore: string;
  photoOfBefore: string;
  loading: string;
  whyLabel: string;
  aboveTitle: string;
  uasZones: string;
  protectedAreas: string;
  nearestAerodrome: string;
  /**
   * The SAME label as `nearestAerodrome`, spelled without its accents.
   *
   * It is two keys and not one on purpose. The Spanish file has said
   * «Aeródromo más cercano» in the block and «Aerodromo mas cercano» in the spec
   * sheet since before this migration, and merging them here would change the
   * served Spanish inside a diff whose whole property is that it does not.
   * In English the two are the same words, which is exactly how a translation
   * makes an inconsistency visible — the «cuenta de google» precedent.
   */
  nearestAerodromeSpec: string;
  judgedAt: string;
  metresAgl: string;
  accessTitle: string;
  /** Five rungs with their sentence. Index = the stored value minus one. */
  accessScale: readonly string[];
  accessMode: string;
  walkFromCar: string;
  parkAtPoint: string;
  minSuffix: string;
  placeTitle: string;
  environment: string;
  droneTypes: string;
  bestTime: string;
  takeoffPoint: string;
  beforeFlyingTitle: string;
  obstacles: string;
  cautions: string;
  /** «Ficha tecnica», with no accent, as it has been served. See above. */
  specsTitle: string;
  coordinates: string;
  uasZonesAbove: string;
  none: string;
  photos: string;
  gpxTracks: string;
  onMapSince: string;
  checkedOnBefore: string;
  checkedOnAfter: string;
  fullSheet: string;
  howToGet: string;
}

/** `/studio/spots/mapa` — the community's full map, full bleed. */
export interface StudioCommunityMapMessages {
  title: string;
  /** For whoever does not SEE the map. «Comunidad» alone names no map. */
  srHeading: string;
  footSourcesBefore: string;
  footNotLegal: string;
  footUpload: string;
  footOpen: string;
  footClose: string;
  /** The explainer, split where the emphasis and the link interrupt it. The
   *  source NAMES (ENAIRE, MITECO/IEPNB, ENAIRE Drones) stay in the page: they
   *  are the same in every language, like an `href`. */
  explainBefore: string;
  explainMid: string;
  explainAfterSources: string;
  explainOnlySpain: string;
  explainAfterSpain: string;
  explainNotLegal: string;
  explainBeforeLink: string;
  explainAfterLink: string;
  map: SpotsMapMessages;
  panel: SpotPanelMessages;
}

/** The point picker of the two spot forms. A slice; see the header. */
export interface SpotPickerMessages {
  /** The way out when the style does not come down: type the numbers. */
  mapUnavailable: string;
  lat: string;
  lon: string;
  searchPlaceholder: string;
  searchLabel: string;
  searching: string;
  search: string;
  satellite: string;
  vector: string;
  hint: string;
  checking: string;
  checkFailed: string;
  /**
   * The search box's two failures (wave 66).
   *
   * They were the only two sentences this island still had written into it in
   * Spanish, left behind when the box stopped geocoding in the browser: on an
   * English form the whole picker read English and mistyping a town answered
   * «No se pudo buscar». They are the same pair `SpotsMapMessages` already
   * carries for the community map's box, which is the same box.
   */
  searchFailed: string;
  searchFailedNow: string;
  judgedAtBefore: string;
  judgedAtAfter: string;
}

/**
 * `/studio/spots/nuevo` AND `/studio/spots/<slug>/editar`.
 *
 * ONE entry for two screens, which is a decision and not an oversight: they are
 * the same form —«the same fields, in the same order and with the same
 * numerals, because whoever corrects something looks for it where they wrote
 * it»— and the two carried the access scale and the five checkbox groups
 * written out twice already. Two blocks would be two places for that scale to
 * drift, in two languages instead of one.
 */
export interface StudioSpotFormMessages {
  newTitle: string;
  /**
   * The form arrived from a suggestion, so the point is already in it (#249).
   *
   * It says WHAT was filled in and nothing about the place: the verdict under
   * the map is computed by the picker against the real classifier, and this
   * line must never look like it anticipated the answer.
   */
  prefilledBefore: string;
  prefilledAfter: string;
  newKicker: string;
  newLead: string;
  /** `<title>` of the edit screen, followed by the spot's name. */
  editTitleBefore: string;
  editHeading: string;
  editLead: string;
  /** The 404 body of a spot that is not yours. Not markup: an HTTP response. */
  notFound: string;
  whereLabel: string;
  /**
   * Sending the form with no pin on the map (wave 66).
   *
   * A blank coordinate is `null` and not an unreadable number, so `num()` lets
   * it through —blank IS a legitimate answer for every other field— and the
   * refusal came from the API's model: «Input should be a valid number · Input
   * should be a valid number», in English, twice, naming no field. The pin is
   * what this screen is FOR, so the screen says so itself.
   */
  pointRequired: string;
  whatLabel: string;
  name: string;
  description: string;
  descriptionPlaceholder: string;
  takeoffNotes: string;
  optional: string;
  notes: string;
  accessLabel: string;
  /** The award reads the same in both screens and is written once. */
  accessPoints: string;
  accessNoteNewBefore: string;
  accessNoteNewAfter: string;
  accessNoteEditBefore: string;
  accessNoteEditAfter: string;
  walkMinutes: string;
  accessNotes: string;
  difficultyLabel: string;
  /** The calibrated scale: the rung's name and the sentence that calibrates it.
   *  Index = the stored value minus one. */
  scale: readonly { label: string; description: string }[];
  groups: {
    droneTypes: string;
    environment: string;
    obstacles: string;
    obstaclesHelp: string;
    cautions: string;
    bestTime: string;
  };
  unverifiedBefore: string;
  unverifiedWord: string;
  unverifiedAfter: string;
  publish: string;
  saveChanges: string;
  cancel: string;
  picker: SpotPickerMessages;
}

/** The zone island of `/studio/volar`. A slice; see the header. */
export interface FlyMapMessages {
  zoomIn: string;
  failed: string;
  querying: string;
  none: string;
  zoneOne: string;
  zoneMany: string;
  /** «ENAIRE · actualizado 2026-08-14 · la última palabra la tiene su visor». */
  updated: string;
  noDate: string;
  lastWordBefore: string;
  viewer: string;
  /** After a cluster's count, as the hover title of its circle (issue #299). */
  clusterHint: string;
}

/** The three dropdowns of `/studio/volar`, in ONE island because Radix's
 *  context does not cross the Astro→React boundary. */
export interface FlyFieldsMessages {
  radiusLabel: string;
  droneLabel: string;
  walkLabel: string;
  noResults: string;
  droneAny: string;
  droneStabilised: string;
  droneMicroFpv: string;
  droneLongRange: string;
  droneFreestyle: string;
  droneFixedWing: string;
  walkAny: string;
  walkParkNext: string;
  walk15: string;
  walk45: string;
}

/** The place box of `/studio/volar`. Its placeholder is proper nouns and stays
 *  in the component; see the header. */
export interface FlyPlaceMessages {
  label: string;
}

/** `/studio/volar` — «¿dónde quieres volar?», the hobbyist's door. */
export interface StudioFlyMessages {
  /** #314: searching from where you stand, planning from a result, and the
   *  block on the studio's home page. */
  nearYou: string;
  nearMe: string;
  nearMeFailed: string;
  planHere: string;
  home: {
    kicker: string;
    title: string;
    lead: string;
    search: string;
    placeholder: string;
    suggestionsBefore: string;
    more: string;
  };
  title: string;
  kicker: string;
  lead: string;
  geocodeError: string;
  searchError: string;
  errorKicker: string;
  includeRestricted: string;
  submit: string;
  siteOne: string;
  siteMany: string;
  near: string;
  nearCapitalised: string;
  emptyTitle: string;
  emptyBody: string;
  emptyMapCta: string;
  emptyUploadCta: string;
  bestOption: string;
  distanceBefore: string;
  distanceAfter: string;
  recheckHint: string;
  accessLabel: string;
  /** The five rungs, name only: the sentence belongs to the form. */
  accessScale: readonly string[];
  walkLabel: string;
  parkNext: string;
  minSuffix: string;
  routeLabel: string;
  withGpx: string;
  ratingLabel: string;
  unrated: string;
  openSheet: string;
  howToGet: string;
  footerBefore: string;
  footerMid: string;
  footerAfterSources: string;
  footerNotLegal: string;
  footerBeforeLink: string;
  footerAfterLink: string;
  map: FlyMapMessages;
  fields: FlyFieldsMessages;
  place: FlyPlaceMessages;
}

/** `/studio/formacion` — third-party courses, said to be advertising. */
export interface StudioTrainingMessages {
  title: string;
  kicker: string;
  heading: string;
  leadBefore: string;
  leadSponsored: string;
  leadAfter: string;
  empty: string;
  /** On every card and not only in the header: somebody may land here direct. */
  /**
   * The listing could not be READ, which is not the same fact as there being
   * nothing in it (wave 66).
   *
   * The `catch` around the placements was empty and the array stayed `[]`, so a
   * sponsorship endpoint that was down told whoever looked «todavía no hay
   * centros en esta sección» — a screen inventing a fact about the world. It is
   * the treatment `realHours.unavailable` two blocks below already had, applied
   * to the section above it.
   */
  unavailable: string;
  sponsored: string;
  disclaimer: string;
  /**
   * «Horas reales» — how much each person has actually flown (issue **#245**).
   *
   * ## Why it is on THIS screen and not in Tripulación
   *
   * Currency is the question training answers: whoever is looking at courses is
   * looking because somebody has not flown in a while. Tripulación is the register
   * of who exists and what papers they hold — a different question, kept apart on
   * purpose (`test_dossier_crew.py`) — and putting minutes there would put a
   * reading next to a declaration and invite the two to be read as one.
   *
   * ## It COUNTS and it does not JUDGE
   *
   * Three windows, a count of flights and the last date. No level, no signature,
   * no green tick, and above all **no verdict about whether anybody is current**:
   * the recency a given operation needs is a rule about that operation, and this
   * product advises, it does not affirm (issue #223). What the owner keeps by hand
   * today stays kept by hand; what changes is that the numbers under the decision
   * are now read off the logbook instead of counted on paper.
   *
   * ## The person is a NAME, and that is said out loud
   *
   * A flight's pilot is a name somebody typed into the logbook, so two spellings
   * of one person are two rows here, and a name that matches no record in
   * Tripulación is nobody's mistake. `matchNote` is that sentence, and it exists
   * because the alternative — quietly folding names together — would move minutes
   * between people.
   */
  realHours: {
    kicker: string;
    heading: string;
    lead: string;
    /** Where the figures come from, in one sentence. */
    sourceNote: string;
    /** Grouped by the name on each flight. See the block above. */
    matchNote: string;
    /** It is not a verdict on anybody's currency. Said under the table, always. */
    countedNotJudged: string;
    columns: {
      pilot: string;
      days30: string;
      days90: string;
      days365: string;
      flights: string;
      lastFlight: string;
    };
    /** Nothing to count yet, in the two parts `EmptyState` takes: what is
     *  missing, and why. It says exactly why — the logbook is empty of flights
     *  with a pilot on them — and never «no data». */
    emptyTitle: string;
    empty: string;
    /** The figures could not be read. The rest of the screen stands: a sponsored
     *  listing that is down cannot take a section of the product with it, and
     *  neither can a count. */
    unavailable: string;
    /** No flight inside that window. A dash would read as «not measured». */
    never: string;
    /** The way to that person's record, when the name matched one. */
    crewLinkLabel: string;
    /** It did not match one. A statement of fact and not a warning. */
    noCrewRecord: string;
  };
}

/** `/studio/soporte` — telling us something, and seeing what came of it. */
export interface StudioSupportMessages {
  title: string;
  kicker: string;
  sendError: string;
  lead: string;
  threadsLabel: string;
  /** The gap, in two parts since #255: it used to end «el formulario está al
      lado», and the form no longer is. */
  emptyThreads: string;
  emptyThreadsBody: string;
  messageOne: string;
  messageMany: string;
  lastActivity: string;
  answered: string;
  writeLabel: string;
  kindLabel: string;
  subjectLabel: string;
  subjectPlaceholder: string;
  bodyLabel: string;
  bodyPlaceholder: string;
  send: string;
  /** Two whole sentences and not one with a clause spliced in: a translator who
   *  receives half a sentence cannot put the clause where their language wants
   *  it. Which one is painted depends on `?desde=`. */
  attached: string;
  attachedWithPath: string;
}

/** `/studio/soporte/<id>` — one ticket's thread. */
export interface StudioSupportThreadMessages {
  backLabel: string;
  sendError: string;
  openedOnBefore: string;
  planBefore: string;
  fromBefore: string;
  /** Who is speaking. «Aerset» is the wordmark and is not in here. */
  you: string;
  addLabel: string;
  placeholderResolved: string;
  placeholderOpen: string;
  send: string;
  resolvedNote: string;
}

/** `/studio/notificaciones` — the inbox of what the scheduled jobs found. */
export interface StudioNotificationsMessages {
  title: string;
  kicker: string;
  heading: string;
  unexpectedError: string;
  lead: string;
  unreadSuffix: string;
  markAll: string;
  nothingUnread: string;
  review: string;
  markRead: string;
  readLabel: string;
  readOnBefore: string;
  /** The two families a notification can belong to. The MAP from the API's
   *  `kind` stays on the screen, next to the reason `PAYMENT_FAILED` is filed
   *  under the subscription one. */
  kinds: {
    documentation: string;
    subscription: string;
    /** A job-board alert (#231, F3): a PERSON's notice, not the studio's. */
    /** Un aviso escrito por la plataforma y difundido desde el panel. */
    platform: string;
    jobAlert: string;
    /** The seven the scheduled jobs write and this map had never named, so the
     *  inbox printed their wire value in English caps (wave 66, review #161).
     *  Each names the SECTION the notice is about, like the three above.
     *  `test_notice_kinds_are_named.py` fails if a job invents a twelfth. */
    logbook: string;
    export: string;
    training: string;
    equipment: string;
    batteries: string;
    community: string;
    occurrence: string;
  };
  /** Labels, not instructions: they sit beside warnings already handled, where
   *  «revisar» would be telling the operator to redo the work. */
  severities: {
    critical: string;
    warn: string;
    info: string;
  };
  /** The job-board alert form (#231, F3): what offers a PERSON wants to hear
   *  about. It announces an interest, never a verdict about a flight (#223). */
  alerts: {
    kicker: string;
    heading: string;
    lead: string;
    activeLabel: string;
    emailLabel: string;
    regionsLabel: string;
    typesLabel: string;
    nightLabel: string;
    noticeLabel: string;
    save: string;
    offHint: string;
    /**
     * WHAT WOULD REACH YOU TODAY (issue #231, F3).
     *
     * The preview under the criteria. An opt-in switch with no preview asks
     * somebody to guess whether they have just silenced themselves or subscribed
     * to everything, and the honest answer is a count of the board as it stands.
     * `previewNone` says so out loud instead of leaving a zero to be read as «no
     * hay trabajo»; `previewFloor` is what the screen says when the count is a
     * floor rather than a total.
     */
    previewKicker: string;
    previewNone: string;
    previewOne: string;
    previewBefore: string;
    previewAfter: string;
    previewFloor: string;
    previewOffHint: string;
    previewOpen: string;
  };
}

/* ────────────────────────────────────────────────────────────────────────────
   THE JOB BOARD (issue #231, F2) — five screens

   `/studio/bolsa` and everything under it. They are pages in every sense this
   type cares about and, like the rest of the studio, they have NO second route
   under a locale prefix: the studio's language is the ACCOUNT's.

   Two things these five blocks deliberately do not hold, beyond what
   `JobBoardVocabularyMessages` already lists:

   - **Anything the API composes.** The consent sentence, the acceptance notice
     and each credential's sentence («tiene archivado un documento en la ranura
     X que declara caducar el …») are SERVED. The first is stored with the row,
     the second is what the irreversible decision says, and the third describes
     an ARCHIVE without judging it — which is rule #223 in the one place it
     costs most, because the subject is a third party.
   - **Any sentence that grants permission or claims completeness.** A posting
     says what the offerer PIDE; a projection says what somebody HAS ARCHIVED.
     Neither says that anybody complies, is covered or may fly.
   ──────────────────────────────────────────────────────────────────────────── */

/** `/studio/bolsa` — the board itself, seen by whoever is looking for work. */
export interface StudioJobBoardMessages {
  title: string;
  kicker: string;
  lead: string;
  /** The two shortcuts in the header: one per side of the counter. */
  myApplications: string;
  myPostings: string;
  filters: {
    kicker: string;
    region: string;
    anyRegion: string;
    type: string;
    anyType: string;
    apply: string;
    clear: string;
  };
  listKicker: string;
  /** «12 ofertas publicadas». Split around the count. */
  countBefore: string;
  countAfter: string;
  countOne: string;
  emptyTitle: string;
  emptyBody: string;
  emptyFilteredTitle: string;
  emptyFilteredBody: string;
  open: string;
  /** The alert lives on `/studio/notificaciones`; this is the pointer to it. */
  alertsKicker: string;
  alertsBody: string;
  alertsLink: string;
  /** What this board is and is not. Never «aquí puedes contratar». */
  disclaimer: string;
}

/** `/studio/bolsa/{id}` — one offer, and applying to it. */
export interface StudioJobOfferMessages {
  title: string;
  kicker: string;
  back: string;
  unexpectedError: string;
  factsKicker: string;
  descriptionKicker: string;
  /**
   * «TE AVISAMOS PORQUE…» (issue #231, F3).
   *
   * The reasons themselves are SERVED (`/tablon/{id}/aviso`) and composed by the
   * API in the reader's language: they restate a criterion this person wrote and
   * a fact the advert published, so they cannot live here. What lives here is
   * the sentence that introduces them, and its OFF variant — an advert that fits
   * criteria whose alert is switched off is a different thing to be told.
   */
  alertKicker: string;
  alertLead: string;
  alertOffLead: string;
  alertLink: string;
  /**
   * The two words on the buttons that OPEN each panel (issue #255).
   *
   * They are not `sharesKicker` and `apply` reused: a kicker is a section's
   * name and reads long on a button —«Qué compartes al postularte»— and
   * `apply` is written in capitals because it is a submit. What a trigger
   * says is short and in plain Spanish; the caps come from the CSS.
   */
  applyAction: string;
  sharesAction: string;
  /** The candidate's own switches: what an application of theirs may carry. */
  sharesKicker: string;
  sharesLead: string;
  shareCredentials: string;
  shareCredentialsHelp: string;
  shareHours: string;
  hoursLabel: string;
  hoursNone: string;
  hoursHelp: string;
  saveShares: string;
  /** Your sharing choices could not be read: saving is off (2026-10-02 sweep). */
  sharesUnavailable: string;
  /** What sending would copy, field by field, with the button underneath. */
  projectionKicker: string;
  projectionLead: string;
  projectionName: string;
  projectionNameMissing: string;
  projectionNothing: string;
  projectionHours: string;
  messageLabel: string;
  messageHelp: string;
  apply: string;
  /** Already applied: the state, and the way out. */
  sentKicker: string;
  sentOn: string;
  withdraw: string;
  withdrawAsk: string;
  withdrawConfirm: string;
  withdrawCancel: string;
  seeApplications: string;
  /** The offer is this studio's own. Not an error: there is nobody to notify. */
  ownKicker: string;
  ownBody: string;
  ownLink: string;
  /** No longer taking applications, said where the button would be. */
  closedKicker: string;
  closedBody: string;
}

/** `/studio/bolsa/candidaturas` — what I sent, and where each one stands. */
export interface StudioJobApplicationsMessages {
  title: string;
  kicker: string;
  lead: string;
  backToBoard: string;
  emptyTitle: string;
  emptyBody: string;
  sentOn: string;
  /** What a row is called when its advert can no longer be read. It is NOT the
   *  page's own title: a row headed «Mis candidaturas» inside a list called «Mis
   *  candidaturas» names nothing. */
  untitledOffer: string;
  /** The posting is no longer published AND nothing was frozen — i.e. a row
   *  written before migration 0104. It is what this screen said for every row
   *  until the freeze existed, and it stays exactly as it was: 0104 invents no
   *  snapshot for a row that never took one (rule 0066). */
  offerGone: string;
  /** The honest label over the FROZEN facts: this is a copy of what the advert
   *  said the day you applied, not a live read of a row that is still there.
   *  Saying so is the whole difference between freezing and widening the read
   *  policy — see migration 0104. */
  frozenNotice: string;
  openOffer: string;
  yourMessage: string;
  sharedKicker: string;
  sharedNothing: string;
  withdraw: string;
  withdrawAsk: string;
  withdrawConfirm: string;
  withdrawCancel: string;
  unexpectedError: string;
}

/** `/studio/bolsa/anuncios` — the offering studio's own adverts. */
export interface StudioJobPostingsMessages {
  title: string;
  kicker: string;
  lead: string;
  backToBoard: string;
  listKicker: string;
  emptyTitle: string;
  emptyBody: string;
  applicationsBefore: string;
  applicationsAfter: string;
  /** The singular, because «1 candidaturas» is what a count with no singular
   *  reads like — and this one is a count of PEOPLE. */
  applicationsOne: string;
  applicationsNone: string;
  open: string;
  unexpectedError: string;
  /** Choosing the shoot to copy from, which is a GET and writes nothing. */
  pickKicker: string;
  pickLead: string;
  pickLabel: string;
  pickNone: string;
  pickSubmit: string;
  pickNoShoots: string;
  form: {
    label: string;
    copiedFrom: string;
    copiedNote: string;
    date: string;
    hours: string;
    hoursHelp: string;
    night: string;
    type: string;
    typeNone: string;
    height: string;
    region: string;
    regionHelp: string;
    environment: string;
    environmentNone: string;
    operatedBy: string;
    requires: string;
    requiresHelp: string;
    description: string;
    descriptionHelp: string;
    expires: string;
    expiresHelp: string;
    submit: string;
  };
}

/** `/studio/bolsa/anuncios/{id}` — one advert and the applications it got. */
export interface StudioJobPostingMessages {
  title: string;
  kicker: string;
  back: string;
  unexpectedError: string;
  factsKicker: string;
  editKicker: string;
  editLead: string;
  save: string;
  publishedNote: string;
  publish: string;
  publishAsk: string;
  publishConfirm: string;
  publishCancel: string;
  close: string;
  closeAsk: string;
  closeConfirm: string;
  closeCancel: string;
  applicationsKicker: string;
  applicationsEmptyTitle: string;
  applicationsEmptyBody: string;
  showWithdrawn: string;
  hideWithdrawn: string;
  sentOn: string;
  candidateNameMissing: string;
  candidateShares: string;
  candidateSharesNothing: string;
  markSeen: string;
  reject: string;
  rejectAsk: string;
  rejectConfirm: string;
  rejectCancel: string;
  /** Accepting: the form of what is handed over, with the notice above it. */
  acceptKicker: string;
  acceptOpen: string;
  acceptLat: string;
  acceptLon: string;
  acceptPlace: string;
  acceptAccess: string;
  acceptStart: string;
  acceptEnd: string;
  acceptContactName: string;
  acceptEmail: string;
  acceptPhone: string;
  acceptNote: string;
  acceptSubmit: string;
  acceptCancel: string;
  acceptPrefilled: string;
  notFilled: string;
}

/** The shoot map's words in one language. Handed down by the screen, like the
 *  weather's, because the page has already resolved the locale once. */
export function locationMapCopy(locale: Locale): LocationMapMessages {
  return CATALOGUE[locale].locationMap;
}

/** The action panel's one word. It resolves the locale itself, from the session:
 *  it is mounted by fourteen screens and passing one string down fourteen times
 *  is fourteen chances to pass the wrong one. Server-rendered `.astro`, so
 *  importing the catalogue here ships nothing to the browser. */
export function actionPanelCopy(locale: Locale): ActionPanelMessages {
  return CATALOGUE[locale].actionPanel;
}

/** The board's vocabulary in one language. A slice, for the reason above. */
export function jobBoardVocabulary(locale: Locale): JobBoardVocabularyMessages {
  return CATALOGUE[locale].shared.jobBoard;
}

/** The support vocabulary both `soporte` screens print. */
export function supportVocabulary(locale: Locale): SupportVocabularyMessages {
  return CATALOGUE[locale].shared.support;
}

/**
 * THE BLACK BOX'S REPLAY (#243) — `/studio/vuelos/<id>/reproducir`.
 *
 * ## Why the DJI dictionaries are three `Record<string, string>` and not three
 * unions
 *
 * The codes themselves —39 flight modes, 36 automatic actions, 8 phases of a
 * return— are a fact about a file format, they are identical in every language
 * and they live ONCE, in `lib/replay/dji.ts`. Writing them into this interface
 * as unions would put the same fact in three places (here, `es.ts`, `en.ts`) and
 * a fact in three places is a fact that drifts.
 *
 * What holds the catalogue to the list is `lib/replay/dji.test.ts`: it fails
 * when a locale is short a code or invents one. That is a stronger guard than
 * the type would be — a union checks the KEYS, the test also catches the entry
 * somebody left in English while translating the block.
 *
 * ## What is NOT here, and why
 *
 * - **The app's own warnings.** `event.message` is text the aircraft's app
 *   wrote, in whatever language the pilot's phone was in. It is printed as it
 *   arrives: translating somebody else's warning is rewriting the evidence.
 * - **Any sentence that affirms legality** (#223). This screen shows what
 *   happened. «Volaste a 118 m» is a measurement; «volaste legalmente» is a
 *   verdict, and it is not ours to give.
 * - **An altitude above sea level** (ADR-026). There is no key for it because
 *   there is no figure for it: every height on this screen is above the
 *   take-off point and every label says so.
 */
/**
 * THE CONTEXT PANEL of the replay (issue #244) — `replay.context.*`.
 *
 * What no log viewer can say: what OUR catalogue, ENAIRE, MITECO, the AIS, the
 * forecast archive and NOAA said about this flight **at the hour it happened**.
 * It is a nested block and not thirty more keys at the top level because it is
 * one panel, one component tree (`components/replay/ContextPanel.tsx`) and one
 * wave's worth of copy: the block is what makes «where does this sentence live»
 * answerable by looking at the screen.
 *
 * ## The three states of a section each have their OWN words
 *
 * `ready`, `unavailable` and `pending` are three answers and not two, and the
 * catalogue carries a sentence for each because the reader does something
 * different with each one:
 *
 * - **ready with nothing in it** is `zonesEmpty` and friends, and every one of
 *   them is written in the «no consta» form with the source named. Never «no
 *   hay»: our base is not the world, and `test_no_promises.py` is the control.
 * - **unavailable** prints the API's own `reason` — the sentence written by
 *   whoever knows why the AIS will not answer for a flight from 2022 — and
 *   `reasonMissing` is only the fallback for a refusal that carried none.
 * - **pending** is `pendingBody` plus the button that asks for the crossing.
 *
 * ## Two keys for one sentence, and it is not laziness
 *
 * `heightAdviceLead` and `heightAdviceThen` are the two halves of «según nuestro
 * catálogo, el límite en este punto era X; la altura volada llegó a Y», with the
 * two figures spliced between them by the component. This catalogue has no
 * placeholder convention — not one of its 1.500 strings carries one — and
 * inventing a templating system for one sentence would be a mechanism nobody
 * else uses. Two fragments keep both languages in charge of their own word order,
 * which is the only thing a placeholder would have bought.
 *
 * ## What is NOT here
 *
 * - **A verdict.** Not one key predicates permission, compliance or legality of
 *   this flight (#223). The height sentence names the catalogue and the
 *   measurement and stops; there is no word for «infracción» and no traffic
 *   light, because the product advises and does not rule.
 * - **The name and the limits of a zone, the designation of a protected space,
 *   the text of a NOTAM.** They arrive composed from the source and are printed
 *   as they arrive — translating ENAIRE's own wording would be rewriting the
 *   evidence, the same line `event.message` draws in the block above.
 * - **A word for a document's kind.** See `ReplayPapersMessages`.
 */
export interface ReplayContextMessages {
  /** The panel's heading, and the word on its tab in both layouts. */
  heading: string;
  /** The one line that fixes what this panel is: our sources at the flight's
   *  hour, each with its date, and not a ruling on the flight. */
  note: string;
  /** Beside the moment the crossing was made. */
  computedLabel: string;
  /** Asks for the crossing — the first time and every time after it. */
  recomputeCta: string;
  /** While it is being made. An honest wait says what is being waited for. */
  recomputing: string;
  recomputeFailed: string;
  /** Said when there is no crossing at all, which is the API's 404. */
  pendingTitle: string;
  pendingBody: string;
  /** The badge of a section that could not be consulted. */
  stateUnavailable: string;
  /** The badge of a section nobody has worked out. */
  statePending: string;
  /** Only for a refusal that arrived with no sentence of its own. */
  reasonMissing: string;
  sourcesLabel: string;
  /** Between a source and its date. A source with no date is an assertion. */
  asOfLabel: string;
  /** The flight sheet, which already exists (`/studio/vuelos/<id>/hoja`) and is
   *  reachable from here because this is where somebody wants it. */
  sheetCta: string;
  sheetNote: string;

  sectionWindow: string;
  sectionTrack: string;
  sectionZones: string;
  sectionNotam: string;
  sectionProtected: string;
  sectionHeight: string;
  sectionTerrain: string;
  sectionWeather: string;
  sectionKp: string;

  windowDateLabel: string;
  windowStartLabel: string;
  windowEndLabel: string;
  windowDurationLabel: string;
  windowTimezoneLabel: string;

  /** Which geometry was crossed, how many points it had and how finely it was
   *  sampled. Provenance about OUR work rather than a third party's. */
  trackSourceLabel: string;
  trackPointsLabel: string;
  trackSampledLabel: string;
  trackStepLabel: string;
  trackLengthLabel: string;
  /** `telemetry` | `polyline` → a word. An unknown value prints raw. */
  trackSources: Readonly<Record<string, string>>;

  /** In the «no consta» form, with the source named. Never «no hay». */
  zonesEmpty: string;
  zonesLimitsLabel: string;
  zonesUpdatedLabel: string;
  /** When part of the track was inside it, WHICH part — `mm:ss → mm:ss`. */
  zonesSegmentsLabel: string;
  /** `REQ_AUTHORIZATION`, `PROHIBITED`, `REQ_NOTIFICATION`, `INFORMATION`… → a
   *  word. A `Record` and not a union for the same reason the DJI dictionaries
   *  are: the codes are a fact about ENAIRE's service, and an unknown one is
   *  printed raw rather than dropped. */
  zoneKinds: Readonly<Record<string, string>>;
  notamEmpty: string;
  notamValidityLabel: string;
  /** Items F and G, which carry the unit AND the vertical reference. */
  notamLimitsLabel: string;
  protectedEmpty: string;
  protectedDesignationLabel: string;
  /** Who authorisation is asked of, which is the useful output. */
  protectedAuthorityLabel: string;
  /** What RD 1180/2018 art. 19.2 asks for, quoted rather than interpreted. */
  protectedNote: string;

  heightLimitLabel: string;
  heightFlownLabel: string;
  /** What the AIRCRAFT had configured as its own ceiling. It is `null` for every
   *  row we hold and the label still exists: see `ContextHeight`. */
  heightLoggedLabel: string;
  heightBasisCatalogue: string;
  heightBasisZone: string;
  /** The two halves of the adviser's sentence, spliced with the two figures. */
  heightAdviceLead: string;
  heightAdviceThen: string;
  heightAboveLabel: string;
  /** Said when the flown height stayed under the limit for the whole record. */
  heightAboveNone: string;
  /** Beside the highest reading inside one stretch. */
  heightPeakLabel: string;

  terrainElevationLabel: string;
  /** The obstacle survey, which carries its own availability inside the terrain. */
  obstaclesLabel: string;
  obstaclesEmpty: string;
  obstacleTopLabel: string;
  obstacleHeightLabel: string;

  weatherWindLabel: string;
  weatherGustsLabel: string;
  weatherTemperatureLabel: string;
  weatherPrecipitationLabel: string;
  weatherCloudLabel: string;
  weatherPressureLabel: string;
  /** The bearing at 10 m, and the one aloft. Two labels and not one, because
   *  wind veers with height and printing both under one name is how a figure
   *  gets compared with the wrong thing. */
  weatherDirectionLabel: string;
  weatherDirectionAloftLabel: string;
  /** The wind aloft. `{m}` is filled from the payload's own `aloft_m` — the height
   *  is a measured fact (ERA5 has 10 m and 100 m and no 80 m level) and it must not
   *  be spelled into two pieces of copy that can then be corrected in one. */
  weatherAloftLabel: string;
  /** What «from the north-west» means here, said once because it is the opposite of
   *  what an arrow suggests and a reader who assumes the other way reads every wind
   *  on this panel backwards. */
  weatherDirectionNote: string;
  /**
   * The sixteen points of the compass, in the order `compassIndex` returns.
   *
   * They are COPY and not arithmetic: west is `O` in Spanish and `W` in English, so
   * a rose baked into `context.ts` would be one language hard-coded where no
   * catalogue can reach it. `compassIndex` gives the index; this gives the word.
   */
  compassPoints: readonly string[];
  kpLabel: string;
  kpAtLabel: string;
  kpScaleLabel: string;

  /** The seventh switchable layer of the map: the zones and the protected spaces
   *  the crossing found. It lives HERE and not beside the other six because it is
   *  this panel's data. */
  layerLabel: string;
  /** What the outlines on the map are, said once under the switch. */
  layerNote: string;
}

/**
 * THE PAPERS of a flight (issue #244) — `replay.papers.*`.
 *
 * The pilot, the operator, the aircraft, the shoot the flight hangs off — and
 * through it the project, the client and the storyboard — and the requirements the
 * permit engine computes for it. Every document is judged **on the day of the
 * flight** and never today, which is the whole reason the block exists: a licence
 * that expired last week was in force for a flight in March.
 *
 * ## THE SENTENCES ARE THE API'S, and this block is mostly LABELS
 *
 * `routes/flight_papers.py` composes every sentence out of
 * `aerset_domain.messages` in the language of whoever asked, and stores a KEY
 * rather than a phrase so the flight sheet can word the same fact at its own
 * locale next year. That includes the ones that matter most: «el nombre anotado en
 * el vuelo no coincide con ninguna ficha de tripulación», «el número de serie que
 * trae el registro no es el que consta en el inventario… compruébalo tú, nosotros
 * solo lo enseñamos», and the note beside every single document with its date.
 *
 * So there is no key here for any of those, and that is a decision rather than a
 * gap: a second wording of the same fact on this side would be the #65 failure —
 * two sentences about one thing, free to disagree — and the one that arrives from
 * the server is the one that wins. What is here is what the API does NOT send:
 * the headings, the field labels, the three words of a standing, and the fallbacks
 * for a block that arrived with no sentence at all.
 *
 * ## Three words and one date, and the date is said out loud
 *
 * `standingValid`, `standingExpired` and `standingUnknown`, with
 * `onFlightDateLabel` beside them: a badge that says «vigente» with no date is a
 * claim about now. **`standingUnknown` is the floor**, never «caducado» — the wire
 * sends `null` for a document whose expiry nobody has confirmed, and turning that
 * into an accusation is the one thing this block must not do.
 *
 * ## There is no word for a document's KIND either
 *
 * A document arrives with the `title` a person typed in `/studio/documentos`. It is
 * printed as it comes and never translated, the same line `event.message` draws in
 * the timeline. A `Record` of kinds here would be a second copy of a vocabulary the
 * domain owns and `test_document_kinds.py` guards.
 */
export interface ReplayPapersMessages {
  heading: string;
  /** Only for a body that arrived with no `as_of` sentence of its own. */
  note: string;

  pilotHeading: string;
  /** The name as the flight row carries it, which is what was typed. */
  pilotNameLabel: string;
  /** The crew file it matched, when it matched one. */
  pilotCrewLabel: string;
  /** The files it matched when it matched more than one. The API does not choose,
   *  and neither does this screen. */
  pilotCandidatesLabel: string;
  pilotCompetencyLabel: string;
  operatorHeading: string;
  operatorRegistrationLabel: string;
  /** Said when the operator on record IS the account holder. */
  operatorIsAccountHolder: string;
  insuranceLabel: string;
  aircraftHeading: string;
  aircraftNameLabel: string;
  /** The serial the INVENTORY holds. */
  aircraftSerialLabel: string;
  /** The serial the RECORD carried. Two labels because they are two facts. */
  aircraftSerialInRecordLabel: string;
  aircraftRegistrationLabel: string;
  /** Said when there is nothing to compare the record's serial against. */
  aircraftSerialUnknown: string;

  /** A block that was consulted and holds no document. «No consta», never «no
   *  hay». */
  documentsEmpty: string;
  standingValid: string;
  standingExpired: string;
  standingUnknown: string;
  /** What the three words are about. Printed with the flight's own date. */
  onFlightDateLabel: string;
  /** Beside a document whose expiry was read by OCR and never confirmed. */
  unconfirmedLabel: string;

  shootHeading: string;
  shootDateLabel: string;
  projectLabel: string;
  clientLabel: string;
  storyboardLabel: string;
  storyboardFramesLabel: string;
  storyboardHereLabel: string;
  permitsHeading: string;
  permitAuthorityLabel: string;
  /** What proves a requirement, as the catalogue lists it. */
  permitProofsLabel: string;
  /** What is missing for it. A gap NAMED, which is the opposite of a verdict. */
  permitGapsLabel: string;
  permitsEmpty: string;
  /** The word on every link out of this panel. */
  openLink: string;
}

export interface ReplayMessages {
  /** `<title>`. */
  title: string;
  /** The heading only a screen reader meets: the page explains itself on sight. */
  srHeading: string;

  // --- The header, which is the flight in eight figures ------------------------
  aircraftLabel: string;
  dateLabel: string;
  timeLabel: string;
  durationLabel: string;
  travelledLabel: string;
  maxDistanceLabel: string;
  /** ALWAYS says «sobre el despegue». See the block above. */
  maxHeightLabel: string;
  maxSpeedLabel: string;
  photosLabel: string;
  videosLabel: string;
  /** What the pack had when the motors started and what was left at the end. ONE
   *  label for two figures on purpose: the pair is the reading, and «batería
   *  final: 31%» on its own says nothing about the flight. */
  batteryLabel: string;
  /** The one-line note under the figures that fixes what «altura» means here. */
  heightNote: string;
  unknownValue: string;

  // --- The time cursor ---------------------------------------------------------
  play: string;
  pause: string;
  restart: string;
  stepBack: string;
  stepForward: string;
  toStart: string;
  toEnd: string;
  rateLabel: string;
  scrubberLabel: string;
  /** The keyboard, said once, under the bar. */
  keysHint: string;
  /* --- The same seven controls, WITH their key --------------------------------
     The four fine steps are drawn as icons, so these are their accessible name's
     tooltip AND the only place the key is written per control (#256). Every one
     of them names its shortcut in words rather than with the glyph: a screen
     reader saying «flecha izquierda» is a sentence, and `←` is not. */
  playHint: string;
  pauseHint: string;
  restartHint: string;
  toStartHint: string;
  stepBackHint: string;
  stepForwardHint: string;
  toEndHint: string;
  /** What the `mm:ss / mm:ss` reading IS, for whoever cannot see it beside the
   *  button. The digits alone are two numbers with no question. */
  clockLabel: string;

  // --- The live figures beside the cursor -------------------------------------
  liveHeight: string;
  liveSpeed: string;
  liveBattery: string;
  liveMode: string;
  liveHomeDistance: string;
  /** The VLOS figure. Only drawn when the flight carries the pilot's series. */
  livePilotDistance: string;
  /** The sentence that says who can see that series. */
  pilotOnlyYou: string;

  /* --- THE TEN CHART PANELS, of which the reader picks the ones they want ------
   *
   * `lib/replay/charts.ts` groups the contract's thirty-one columns into ten
   * panels and names each one with a key from here; `lib/replay/view.ts`
   * remembers which of the ten this viewer keeps on screen. open-dronelog fixes
   * six panels for everybody — this screen does not, because the five somebody
   * checking battery health wants are not the five somebody checking framing
   * wants (issue #243's checklist, «nosotros elegimos»).
   *
   * Two labels are reused by two panels each, and it is deliberate rather than
   * economy: `seriesPitch`/`seriesRoll`/`seriesYaw` name the aircraft's attitude
   * AND the gimbal's, and they are the same three words about the same three
   * axes. Splitting them would be six keys to translate the same word twice and
   * a way for «cabeceo» and «inclinación» to end up on one screen.
   */
  chartsHeading: string;
  chartHeight: string;
  chartSpeed: string;
  chartBattery: string;
  /** The two cells and the gap between them. See `DerivedSeriesName`. */
  chartCells: string;
  chartCapacity: string;
  chartAttitude: string;
  chartGimbal: string;
  chartLink: string;
  chartSticks: string;
  /** Satellites and nothing else: `replay.v1` carries no GPS level, so there is
   *  no key for one. `charts.ts` writes down why. */
  chartSatellites: string;
  seriesHeight: string;
  seriesVps: string;
  seriesSpeed: string;
  seriesVerticalSpeed: string;
  seriesBattery: string;
  seriesTemperature: string;
  seriesCell1: string;
  seriesCell2: string;
  /** The DERIVED one: how far apart the two cells are. */
  seriesCellSpread: string;
  seriesCapacityFull: string;
  seriesCapacityLeft: string;
  seriesPitch: string;
  seriesRoll: string;
  seriesYaw: string;
  seriesUplink: string;
  seriesDownlink: string;
  seriesRcSignal: string;
  seriesAileron: string;
  seriesElevator: string;
  seriesThrottle: string;
  seriesRudder: string;
  seriesSatellites: string;
  /** Drawn in place of a chart whose columns the log did not carry. */
  seriesMissing: string;
  resetZoom: string;
  zoomHint: string;
  /** The button that opens the list of ten. */
  chartPickerLabel: string;
  /** Back to the five the screen ships with. */
  chartPickerReset: string;
  /** What the column says when the reader has closed every panel — which is a
   *  legitimate answer and is not corrected. */
  chartPickerEmpty: string;

  // --- The map -----------------------------------------------------------------
  mapHeading: string;
  layerOrthophoto: string;
  layerRelief: string;
  /* --- THE SIX SWITCHABLE LAYERS, and the three ways of colouring the track ----
   *
   * The relief and the orthophoto above are BASE MAPS and are not among the six:
   * they are what the flight is drawn over. These six are the flight itself, cut
   * into the things somebody turns off to see what is underneath.
   */
  layersHeading: string;
  layerTelemetry: string;
  layerAircraft: string;
  layerMedia: string;
  layerEvents: string;
  /** The pilot's own trace. Only offered on the flights that carry it, which is
   *  only to whoever the API served it to. */
  layerPilotTrack: string;
  layerSimplified: string;
  /** The vertical veil from the terrain up to the flight. It ships OFF, and the
   *  measurement that decided that lives in `lib/replay/view.ts`. */
  layerCurtain: string;
  /** The thin verticals that tie the ribbon to the ground every few seconds. */
  layerDrops: string;
  colorHeading: string;
  colorByTime: string;
  colorBySpeed: string;
  colorByHeight: string;
  /** Said when the chosen colouring names a series this log did not carry: the
   *  track goes back to start→end rather than being painted one flat colour,
   *  which would read as «this flight was all the same». */
  colorUnavailable: string;
  widthHeading: string;
  widthThin: string;
  widthNormal: string;
  widthThick: string;
  legendFlown: string;
  legendPending: string;
  legendHome: string;
  legendDrone: string;
  legendGimbal: string;
  legendPilot: string;
  /** The terrarium tiles' attribution, which is a licence condition and not a
   *  courtesy — like the PNOA one it sits beside. */
  terrainAttribution: string;
  /** What the camera cone is and, above all, what it is NOT. */
  gimbalNote: string;
  /** The words beside the neutral swatch of the legend. It is what a stretch of
   *  track with NO value for the active mode is painted in, which is a different
   *  fact from being at the low end of the ramp. */
  legendNoData: string;

  // --- The event timeline ------------------------------------------------------
  eventsHeading: string;
  eventsEmpty: string;
  eventsHint: string;
  /** `kind` → a word. An unknown kind falls back to the raw one. */
  kinds: Readonly<Record<string, string>>;
  severities: Readonly<Record<string, string>>;

  /* --- WHAT A PERSON WRITES ON A FLIGHT, and what a person can delete ----------
   *
   * The only part of this screen a human decides rather than an aircraft
   * measuring. A colour is a LABEL the reader chose and never a verdict about the
   * flight (#223): the five names are the five of `lib/replay/colors.ts` and they
   * are a closed vocabulary, so they live in a `Record` keyed by those names for
   * the same reason the DJI dictionaries do — the names are a fact about a
   * format, the words are copy.
   */
  nameLabel: string;
  /** What the header shows for a flight nobody has named. */
  namePlaceholder: string;
  colorLabel: string;
  /** The swatch that means «no colour», which is the default. */
  colorNone: string;
  colorNames: Readonly<Record<string, string>>;
  notesLabel: string;
  identityEdit: string;
  identitySave: string;
  identitySaving: string;
  identitySaved: string;
  identityCancel: string;
  /** The fallback when the API sent no sentence of its own. */
  identityFailed: string;
  /** A name or a note past its limit. Refused rather than truncated. */
  identityTooLong: string;

  /* The two deletions, each in TWO steps. The body of each one says what goes and
     what STAYS, because that is the sentence somebody needs before pressing it —
     and it does not pretend there is a bin, because there is not. */
  deleteTelemetryTitle: string;
  deleteTelemetryBody: string;
  deleteTelemetryConfirm: string;
  deletePilotTitle: string;
  deletePilotBody: string;
  deletePilotConfirm: string;
  /** Said in place of the button once the series is gone, with no reload. */
  deletePilotDone: string;
  /** The third deletion (wave 64b): the photos the record carried, all at once. */
  deletePhotosTitle: string;
  deletePhotosBody: string;
  deletePhotosConfirm: string;
  deletePhotosDone: string;
  deleteCancel: string;
  deleteFailed: string;

  // --- The three states that are not «here is your flight» ---------------------
  loading: string;
  noTelemetryTitle: string;
  noTelemetryBody: string;
  noTelemetryCta: string;
  unavailableTitle: string;
  unavailableBody: string;
  brokenTitle: string;
  brokenBody: string;
  /** Development only: the banner that says the screen is on the fixture. */
  fixtureNotice: string;

  // --- DJI's vocabulary --------------------------------------------------------
  /** `FlightMode` → a word. Checked against `lib/replay/dji.ts` by its test. */
  modes: Readonly<Record<string, string>>;
  /** `FlightAction` → a word. This is the one that makes an RTH readable. */
  actions: Readonly<Record<string, string>>;
  /** `GoHomeStatus` → a word. */
  goHome: Readonly<Record<string, string>>;

  /* --- THE CONTEXT AND THE PAPERS (issue #244), nested -------------------------
   *
   * Two blocks and not seventy more keys beside the ones above, because they are
   * two panels with two components and a wave of their own. See each interface
   * for what is in it and, above all, for what is deliberately not.
   */
  context: ReplayContextMessages;
  papers: ReplayPapersMessages;

  /* --- THE TWO VIRTUAL STICKS (issue #256), nested ----------------------------
   *
   * Its own block and not eleven more keys beside the chart labels, for the
   * reason `context` and `papers` are: it is one instrument with one component
   * and a wave of its own. It lives in `ReplayMessages` rather than in the
   * analysis screen's block because the SAME component is drawn on the cockpit,
   * on the analysis screen and on a shared link, and those three screens have
   * only this catalogue in common.
   *
   * The four CHANNEL names are not here: they are `seriesAileron`,
   * `seriesElevator`, `seriesThrottle` and `seriesRudder` one block up, which
   * the «Mandos» chart already prints. A second spelling of «Profundidad» on the
   * same screen is exactly the failure this catalogue exists to prevent.
   */
  sticks: ReplayStickMessages;

  /** The aircraft in 3D wearing the logged attitude, beside the sticks. */
  model3d: Model3DMessages;

  /* --- THE EMBEDDED PHOTOS (issue #246), nested -------------------------------
   *
   * Its own block for the reason `sticks` has one: it is ONE thing — a mark, a
   * strip and a viewer — drawn by three components, on the cockpit, on the
   * analysis screen and on a shared link, and those screens have only this
   * catalogue in common.
   *
   * The word «Fotos» itself is NOT in here: it is `photosLabel` in the map's
   * block above, which is the layer switch, and a second spelling of the same
   * word on the same screen is exactly what this catalogue exists to prevent.
   */
  photos: ReplayPhotoMessages;
}

/**
 * What the marks, the strip and the viewer say (issue #246).
 *
 * ## Two things are deliberately NOT here
 *
 * **A zoom.** The brief asked for «los datos de cámara que la fila tenga
 * (gimbal, zoom si están)», and the answer measured against migration 0105 is
 * that the row carries `slot`, `t_ms`, `lat`, `lon`, `storage_key` and
 * `size_bytes` — no camera settings at all — and `replay.v1` has no zoom column
 * either. So there is no zoom key: a label with a dash beside it would be this
 * product claiming to know a figure nobody serves.
 *
 * **An empty state.** The strip and the viewer do not exist on a flight with no
 * photos: they are not rendered, so there is nothing to write a sentence in. The
 * flights that carry none are almost all of them — the owner's Mini 3 Pro
 * embeds no JPEGs, measured in phase 2 of #243 — and a permanent «this flight
 * has no photos» box under the cursor would be a line on every screen for a
 * fact nobody is looking for.
 */
export interface ReplayPhotoMessages {
  /** The strip's own heading, under the cursor. */
  stripHeading: string;
  stripHint: string;
  /** The title of a mark on the map, and the name of the button that opens it. */
  markLabel: string;
  open: string;
  /** The badge on a pin that has more than one photo under it at this zoom. */
  groupBefore: string;
  groupAfter: string;

  // --- The viewer --------------------------------------------------------------
  /** The dialog's accessible name. */
  viewerLabel: string;
  close: string;
  previous: string;
  next: string;
  /** «Foto 2 de 3», composed. */
  counterBefore: string;
  counterBetween: string;
  /** The image's alternative text, with the clock after it. */
  altBefore: string;
  /** The alternative text of a photo the record placed at no moment. */
  altNoMoment: string;

  // --- What is printed beside the picture ---------------------------------------
  momentLabel: string;
  /** Said in place of the clock for a photo neither the row nor the `isPhoto`
   *  pulses could place in time. It is the NORMAL case on some records. */
  noMoment: string;
  positionLabel: string;
  noPosition: string;
  /** ALWAYS «sobre el despegue», like every other height this product prints. */
  heightLabel: string;
  gimbalPitchLabel: string;
  gimbalYawLabel: string;
  /**
   * The line that says where those three figures come from.
   *
   * They are read off the TELEMETRY at the photo's instant and they are not
   * stored on the photo's row, which is a difference a reader has to be able to
   * see: a hover of half a second either side is the same picture and a
   * different gimbal angle.
   */
  fromTelemetry: string;
  /** When the image itself does not load. The row is real and the bytes are not
   *  arriving, which is a different fact from «there is no photo». */
  imageFailed: string;

  // --- Deleting the ONE frame that is open (wave 82b, §6.7 of the dossier) ------
  /**
   * The finest cut the API offers, and until wave 82b it was an address nobody
   * could compose. It lives in the VIEWER and not in the strip because the frame
   * being deleted has to be the one on the screen: a 36-pixel thumbnail is not a
   * thing to aim a deletion at.
   *
   * Two steps, in the row, with the consequence written out — the same shape the
   * mobile sheet and wave 80b's five screens use, and never a native `confirm()`.
   * The other two sentences it needs are the ones the rest of this screen already
   * has (`deleteCancel`, `deleteFailed`): two wordings of one warning are two
   * products.
   */
  deleteOneAction: string;
  deleteOneBody: string;
  deleteOneConfirm: string;
}

/**
 * The instrument that draws where the pilot's thumbs were (issue #256).
 *
 * ## Why there is a MODE selector at all, and why it needs a sentence
 *
 * The log carries four channels and no layout: which thumb held which pair is a
 * setting of the transmitter and never reaches the file. So the reader is asked,
 * once, and it is remembered — and `modeNote` is what stops that from reading
 * like a preference we could have worked out and did not.
 *
 * ## `missing` is the whole point of the block
 *
 * The sticks of a hovering drone sit EXACTLY at the centre for most of a flight
 * (measured: 84–92 % of the reference record), so a log with no stick columns
 * drawn as a centred dot is indistinguishable from a real, correct and extremely
 * common reading. The instrument says it in words instead.
 */
/**
 * THE AIRCRAFT IN 3D (2026-09-18): one block, two screens.
 *
 * The replay's attitude panel and the catalogue's turntable draw the SAME
 * component underneath (`ModelCredit`) and say the same two things — whose
 * model it is, and that it is the community's and not the manufacturer's — so
 * the shape is one interface and each screen carries its own copy of it.
 */
export interface Model3DMessages {
  /** The switch in the map panel (replay) — unused by the catalogue. */
  layerLabel: string;
  /** The panel's own heading. */
  heading: string;
  /** «Drag to turn» — the catalogue's hint under the turntable. */
  hint: string;
  loading: string;
  failed: string;
  /** Precedes the author's name in the credit line: «Modelo 3D de ». */
  creditBefore: string;
  /** Said on hover of the credit: a community model represents, it does not
   *  certify. The #135 rule for a photo, applied to a mesh. */
  communityNote: string;
  /** Under a model with NO credit — the owner's own work: nothing to attribute,
   *  and the same statement that a mesh represents and certifies nothing. */
  ownNote: string;
  /** The label when a credited model names no licence: the work's page states it. */
  licenceUnknown: string;
}

export interface ReplayStickMessages {
  /** The switch in the map panel. */
  layerLabel: string;
  /** The instrument's own heading. */
  heading: string;
  leftLabel: string;
  rightLabel: string;
  /** The `<legend>` of the three chips. */
  modeLabel: string;
  modes: { mode1: string; mode2: string; mode3: string };
  /** Why the reader is being asked at all. See the header. */
  modeNote: string;
  /** Said in place of the two squares when the log carries no stick columns. */
  missing: string;
}

/* ════════════════════════════════════════════════════════════════════════════
   PARTES DE SUCESO · COMPARTIR · EXPORTAR — waves 59 (issues #239 F1 and #248)

   Three blocks born bilingual, like the board, the import and the replay: the
   screens were written after the catalogue existed, so there is no inline copy
   to port and none of the three ever shipped in one language.

   ## The voice, which here is not a style note

   #223 in its hardest place. A report screen may not say that an occurrence was
   or was not one somebody has to notify, and it may not say that the pilot did
   anything wrong. What it says is what is written, who reads it, and where the
   paperwork continues — «esto es tu parte; presentarlo es un trámite tuyo».
   `test_no_promises.py` sweeps this file in both languages.

   ## And it names no norm, which is a mechanical rule and not taste

   `test_i18n_frontier.py` refuses a catalogue string that quotes an article, a
   decree or an annex, and refuses a KEY that names one. So the sentence about
   the person who manages the reports says what that person DOES — the catalogue
   holds interface copy, and what quotes an article lives where it has a source
   and a date beside it.
   ──────────────────────────────────────────────────────────────────────────── */

/**
 * `/studio/incidencias`, its create form and one report's page (#239, F1).
 */
export interface OccurrenceMessages {
  /** `<title>` and the heading of the listing. */
  title: string;
  kicker: string;
  heading: string;
  lead: string;

  /**
   * WHAT THE REST OF THE TEAM SEES, said on the screen that shows it.
   *
   * Decision 1 of #239: two frontiers inside the studio. Whoever wrote a report
   * and whoever manages them read it whole; everybody else reads the row without
   * what identifies anybody. The listing says so out loud rather than letting
   * somebody discover it — a protection nobody can see is a protection nobody
   * trusts, and this is the screen where that decides whether anything gets
   * written down at all.
   */
  restrictedNote: string;

  countBefore: string;
  countAfter: string;
  newAction: string;
  emptyTitle: string;
  emptyBody: string;
  open: string;
  /** What is painted where a value is not there. */
  unknownValue: string;

  columns: {
    date: string;
    place: string;
    /** The annex's SECTION, which is the field the form demands. The exact
     *  heading is optional and 74 values are not a column. */
    kind: string;
    /** The CLASS of the occurrence (ECCAIRS attribute 431). It used to be called
     *  «severidad» here and that word is nobody's: the standard says class, and
     *  its default —«sin determinar»— is a legitimate value rather than a gap. */
    occurrenceClass: string;
    phase: string;
    flight: string;
    status: string;
  };

  /**
   * The four narrowings of the listing, which are the SAME four the CSV takes.
   * They are a form and not a set of links because a range is two fields.
   */
  filters: {
    heading: string;
    sinceLabel: string;
    untilLabel: string;
    statusLabel: string;
    sectionLabel: string;
    /** The «all of them» entry of the two dropdowns. */
    anyStatus: string;
    anySection: string;
    submit: string;
    clear: string;
    /** Said above the table when a filter is on, so a short list is never read
     *  as an empty studio. */
    activeNote: string;
  };

  /**
   * Getting a report OUT. Two doors and each one says what it carries.
   *
   * Neither is a job with an expiring link, and the screen does not pretend
   * otherwise: the file arrives in the same request. The reason is written in
   * `routes/occurrences.py` and the short version is that a composed file parked
   * in a bucket would be the studio's, and half of every line of these is read
   * by two people.
   */
  exports: {
    heading: string;
    pdf: string;
    pdfHint: string;
    csv: string;
    csvHint: string;
    /** What a de-identified reader gets, said before they press. */
    restrictedHint: string;
  };

  /**
   * THE HANDLER'S PROCEDURE: three acts and no fourth.
   *
   * The buttons are painted from what the API says this reader may do, never
   * from a second reading of the state machine here — a button that 422s on this
   * surface is somebody being told «no» about their own report.
   */
  flow: {
    heading: string;
    lead: string;
    SUBMIT: string;
    submitHelp: string;
    TAKE: string;
    takeHelp: string;
    CLOSE: string;
    closeHelp: string;
    conclusionLabel: string;
    conclusionHelp: string;
    /** No act is available to this reader right now. Two different sentences,
     *  because «ya está cerrado» and «esto lo mueve otra persona» send somebody
     *  to two different places. */
    closedNote: string;
    notYoursNote: string;
    /** Assigning the report to a person, which freezes it on the row. */
    assignHeading: string;
    assignLead: string;
    assignLabel: string;
    assignHelp: string;
    assignSubmit: string;
    assignNobody: string;
    assignUnavailable: string;
  };

  /**
   * Photographs and PDFs kept with the report.
   *
   * `unavailable` is a state and not an error: the table has not shipped yet
   * (see `ATTACHMENTS_SCHEMA`), and what a reader can do about it is nothing, so
   * the section says what is true and stops.
   */
  attachments: {
    heading: string;
    lead: string;
    unavailable: string;
    empty: string;
    fileLabel: string;
    fileHelp: string;
    submit: string;
    countBefore: string;
    countAfter: string;
  };

  /** The two halves of the account, NAMED FOR WHO READS EACH ONE. That is the
   *  whole reason there are two: a free text cannot be de-identified by anybody
   *  afterwards, so the split is made by the person writing it. */
  sharedNarrativeLabel: string;
  sharedNarrativeHelp: string;
  privateNarrativeLabel: string;
  privateNarrativeHelp: string;
  /** Where the shared half is empty. «No consta», never «no hay». */
  sharedNarrativeEmpty: string;
  /** Instead of the private half, to whoever may not read it. */
  privateHidden: string;
  /** The same fact as a chip on a listing ROW, where the whole sentence would
   *  bury the row it explains. The sentence travels in its `title`. */
  restrictedTag: string;

  /** Where this report goes and where it does not. Printed on the form. */
  filedNote: string;

  /** THE HOOK INTO THE BLACK BOX (#249): the button on a row of the event
   *  timeline, and the line under it. They live in THIS block and not in
   *  `replay`, because they are this screen's vocabulary and the timeline only
   *  borrows them — the rule `flightImport` already wrote down. */
  eventAction: string;
  eventHint: string;

  /** Naming the person who manages the reports. */
  handler: {
    heading: string;
    /** What that person does, in the product's own words. */
    lead: string;
    label: string;
    help: string;
    submit: string;
    /** Split around the name: «Ahora mismo lo gestiona X.» */
    currentBefore: string;
    currentAfter: string;
    /** Said while nobody has been named and the fallback is the studio's owner. */
    byDefault: string;
    /** No member list could be read. */
    unavailable: string;
    saved: string;
  };

  form: {
    kicker: string;
    heading: string;
    lead: string;
    dateLabel: string;
    timeLabel: string;
    timeHelp: string;
    placeLabel: string;
    placeHelp: string;
    categoryLabel: string;
    categoryHelp: string;
    categoryPlaceholder: string;
    categorySearch: string;
    categoryEmpty: string;
    /** The list could not be read: the field falls back to typing the code. */
    categoryUnavailable: string;
    /** The SECTION of the annex, which is the mandatory field. */
    sectionLabel: string;
    sectionHelp: string;
    /** What the report is about, in the author's own words. It is in the
     *  identifying half, so a colleague never reads it. */
    titleLabel: string;
    titleHelp: string;
    classLabel: string;
    classHelp: string;
    phaseLabel: string;
    phaseHelp: string;
    flightLabel: string;
    flightHelp: string;
    flightNone: string;
    /** What a flight option reads as, before its date and place. */
    flightUnavailable: string;
    submit: string;
    cancel: string;
    /** The draft that came out of an event of the replay. */
    fromEventNotice: string;
  };

  detail: {
    kicker: string;
    back: string;
    heading: string;
    statusLabel: string;
    writtenByLabel: string;
    writtenByUnknown: string;
    updatedLabel: string;
    /** The heading of the edit block. It is not «Guardar»: a section is named
     *  for what it holds, and the button underneath is the verb. */
    editHeading: string;
    save: string;
    saved: string;
    notFoundTitle: string;
    notFoundBody: string;
    /** The flight this report hangs off, and what is NOT shown of it. */
    flightHeading: string;
    flightNote: string;
    openFlight: string;
    /** The official heading and where it comes from. The two never travel
     *  apart: a sentence of a regulation printed without its act, its OJ
     *  reference and the day somebody read it is this product publishing a
     *  normative text as its own. */
    headingHeading: string;
    headingSource: string;
    /** The facts only the author and the handler are served. */
    detailHeading: string;
    injuriesLabel: string;
    injuriesNone: string;
    otherAircraftLabel: string;
    reportedLabel: string;
    positionLabel: string;
    followUpLabel: string;
    followUpEmpty: string;
    /** The timeline of acts: who moved the report and when. No narrative. */
    timelineHeading: string;
    timelineLead: string;
    /** Nobody has moved it yet — a draft that has not been submitted. */
    timelineEmpty: string;
    /** Who acted, when the account is gone or the name could not be read. */
    timelineUnknownActor: string;
    /** The three acts, in the past: this is a history and not a set of buttons. */
    timelineSubmitted: string;
    timelineTaken: string;
    timelineClosed: string;
    /** The two answers a boolean of this report paints. They are copy and not a
     *  literal in the page: `true` and `false` are the wire, «Sí» and «No» are
     *  the interface, and the page is the wrong place to decide that. */
    yes: string;
    no: string;
  };

  /** The listing could not be read at all. */
  unavailableTitle: string;
  unavailableBody: string;
}

/**
 * Sharing a replay with a caducable link, and the public page it opens (#248).
 */
export interface FlightShareMessages {
  /** The button on the replay. */
  action: string;
  heading: string;
  lead: string;
  daysLabel: string;
  daysHelp: string;
  /** The two switches, UNTICKED, each with the sentence that says what it adds. */
  pilotLabel: string;
  pilotHelp: string;
  photosLabel: string;
  photosHelp: string;
  submit: string;
  submitting: string;
  /** The link, shown once. */
  linkHeading: string;
  linkOnce: string;
  copy: string;
  copied: string;
  close: string;
  /** The live links. */
  listHeading: string;
  listEmpty: string;
  expiresBefore: string;
  expiresAfter: string;
  expiredLabel: string;
  includesPilot: string;
  includesPhotos: string;
  includesNothing: string;
  revoke: string;
  revoking: string;
  failed: string;
  loading: string;

  /** THE PUBLIC PAGE, which is the other end of the link. */
  public: {
    title: string;
    /** The sentence in the footer. It names no studio and no person on purpose:
     *  what the link carries is a flight, not an identity. */
    credit: string;
    /**
     * What is deliberately not on this page, said on it.
     *
     * A page that simply omitted the pilot and the paperwork would look like a
     * page that had them and lost them. This says the shape is the decision.
     */
    scopeNote: string;
    /** The link is no longer available. It never says it existed and expired:
     *  that answer tells a stranger something about a studio. */
    goneTitle: string;
    goneBody: string;
    brokenTitle: string;
    brokenBody: string;
  };
}

/**
 * READING A FLIGHT FOR AN INCIDENT (issue #254).
 *
 * `/studio/vuelos/{id}/analisis`: the same record as the cockpit, with the
 * graphs at full width, one shared cursor, one shared zoom, the events on the
 * same axis and every series as a number.
 *
 * ## Two screens read this block, which is why it is not inside `replay`
 *
 * The analysis view paints all of it; the replay screen paints the link across
 * (`openAction`) and the strip of record-wide figures. Those figures are the
 * answer to «¿no nos faltan métricas en el panel?» and they belong to one
 * component painted in two places, so their words belong to one block.
 *
 * ## The figures NAME THEIR SOURCE, and two of them are here because of what is
 * NOT in the list
 *
 * There is no «señal RC mínima» key and there must not be one:
 * `lib/replay/analysis.ts` measured that the record publishes the downlink about
 * once a second and reads 0 in between, so a minimum off that column is 0 % on a
 * flight whose link never faltered — ADR-026's rule («un número que suena
 * aeronáutico sin serlo es peor que ninguno») in the smallest possible place.
 * What IS here is `linkLosses`, counted from the events the parser wrote.
 *
 * Likewise `maxClimb`/`maxDescent` say «sobre la altura» rather than naming a
 * vertical speed: the log's own `zSpeed` is positive DOWNWARDS, so a figure
 * labelled «subida» taken straight off it would be upside down.
 *
 * ## And it rules on nothing (#223)
 *
 * Every string here names what the record recorded. None of them says the flight
 * was allowed, complete or in order.
 */
/**
 * The analysis screen's 3D view of a recorded flight (#303). Desktop and tablet
 * only (the owner's rule: nothing 3D on a phone); the zone tones, the layer names
 * shared with the shoot's view and its failure sentences are read from
 * `studioScene3d`, so a sentence about a zone is written once.
 */
export interface FlightScene3dMessages {
  /** The switch on the analysis screen's toolbar that opens and closes the view. */
  toggle: string;
  kicker: string;
  lead: string;
  /** The #223 notice: a visual reconstruction, its sources and where it stops. */
  advisory: string;
  loading: string;
  /** The record has samples and not one position. */
  noTrack: string;
  /** The scene could not be read (zones and terrain); the track is not drawn. */
  sceneFailed: string;
  cameraLabel: string;
  cameras: { follow: string; orbit: string; free: string };
  /** How to seek the shared clock from the scene. */
  seekHint: string;
  layers: { track: string };
  /** The two figures under the drawing, at the cursor. */
  readoutHeight: string;
  readoutOverGround: string;
  /** THE ALTITUDE REFERENCE, split around its figures. */
  referenceLabel: string;
  referenceLead: string;
  referenceDrawn: string;
  referenceApi: string;
  referenceNone: string;
  referenceOtherBefore: string;
  referenceOtherMiddle: string;
  referenceOtherAfter: string;
  /** Why the record's own `altitude` column is not used. */
  referenceAltitudeColumn: string;
  /** Under the canvas (#308): «Zonas recortadas al área del vuelo · …». */
  studyNote: string;
  /** The pole's marks: «54 m sobre el suelo (est.)» and «60 m · base de CTR …». */
  poleAircraft: string;
  poleFloorOf: string;
  /** «… · dentro de CTR SANTANDER»: the aircraft inside a zone's volume (estimated). */
  poleInside: string;
  /** The square the zones were read in, and when the track leaves it. */
  squareBefore: string;
  squareAfter: string;
  squareCapped: string;
  /** The zones are TODAY's publication, not the day of the flight. */
  zonesToday: string;
  legend: {
    flown: string;
    ahead: string;
    drop: string;
    /** The track coloured by the zone whose volume held the aircraft (#308). */
    trackInZone: string;
    takeoff: string;
    aircraftModel: string;
    aircraftFallback: string;
  };
  sourcesLabel: string;
  sources: {
    track: string;
    relief: string;
    buildings: string;
    zones: string;
    aircraft: string;
  };
  /**
   * THE VERTICAL PROFILE under the canvas (2026-09-24): the flight's height over
   * time with each zone's band behind it while the aircraft was inside the zone's
   * published outline, and the same facts as sentences beside it. Advisory
   * (#223): «inside the published outline», «below/above the band», never a
   * verdict.
   */
  profile: {
    label: string;
    lead: string;
    loading: string;
    /** The vertical axis, by reference. */
    axisGround: string;
    axisTakeoff: string;
    /** «120 m», the open category's ceiling, beside its line. */
    openCeiling: string;
    /** A band that starts above the axis, marked at its top: «TMA SANTANDER ↑ desde 305 M AGL». */
    aboveAxis: string;
    /** The grey stretches where the track left the square the zones were read in. */
    outsideSquare: string;
    legendHeightGround: string;
    legendHeightTakeoff: string;
    legendBand: string;
    /** How the height is estimated, split around the largest shift on this flight. */
    referenceGroundBefore: string;
    referenceGroundAfter: string;
    referenceTakeoff: string;
    bandsNote: string;
    summaryLabel: string;
    /** «Entre 04:12 y 05:03 la aeronave estuvo dentro del perímetro publicado de …» */
    between: string;
    and: string;
    wholeFlight: string;
    inside: string;
    below: string;
    above: string;
    belowAndAbove: string;
    withinBefore: string;
    withinAfter: string;
    maxBefore: string;
    maxWholeBefore: string;
    nearLimit: string;
    never: string;
    moreBefore: string;
    moreAfter: string;
    outsideSquareSentence: string;
    notPlotted: string;
    advisory: string;
  };
}

export interface FlightAnalysisMessages {
  /** `<title>`. */
  title: string;
  /** The heading only a screen reader meets. */
  srHeading: string;
  /** The button on the REPLAY screen that opens this one. */
  openAction: string;
  /** Back to the cockpit, from the analysis view. */
  backToReplay: string;
  /** What the heading shows for a flight nobody has named. */
  unnamedFlight: string;

  // --- The toolbar -------------------------------------------------------------
  /** The label before the stretch on screen. */
  rangeLabel: string;
  /** Takes the stretch on screen out as a CSV, built in the browser. */
  exportRange: string;
  /** The three graph sizes. */
  sizeLabel: string;
  sizes: { compact: string; normal: string; tall: string };
  /** Opens and closes the column of numbers. */
  readoutToggle: string;
  /** How to acote a stretch, said once. */
  zoomHint: string;

  // --- The events, on the graphs' own axis --------------------------------------
  rulerHeading: string;
  rulerHint: string;
  /** Said when the flight HAS events and none of them falls inside the stretch on
   *  screen — which is different from a flight that recorded none. */
  rulerEmptyRange: string;

  // --- The column of numbers at the cursor --------------------------------------
  readoutHeading: string;
  readoutSeries: string;
  readoutValue: string;
  /** The header of the delta column. The moment it counts from is appended to it
   *  by the component, because a delta whose origin is not on screen is a number
   *  nobody can check. */
  readoutDelta: string;
  /** Said when every graph is closed, so there is no series to read. */
  readoutEmpty: string;

  /* --- THE RECORD-WIDE FIGURES, painted on BOTH screens ------------------------
   *
   * Everything below is measured in the browser over the payload
   * (`lib/replay/analysis.ts`) except the last two, which come off the wire.
   */
  minSatellites: string;
  maxBatteryTemp: string;
  /** ALWAYS «sobre la altura»: see the block header. */
  maxClimb: string;
  maxDescent: string;
  linkLosses: string;
  /** Printed in place of a count of zero, because «0» beside a duration reads as
   *  a missing figure rather than as an answer. */
  linkLossNone: string;
  /** Appended when the record ends inside a loss, so the duration ran out with
   *  the file rather than with the loss. */
  linkLossUnfinished: string;
  seriousEvents: string;
  goHomeCount: string;
  goHomeNone: string;
  /** Only drawn when the record carried the pilot's own series. */
  maxPilotDistance: string;
  firmware: string;
  appVersion: string;
  /** The breakdown by flight mode, on the analysis screen only. */
  modeShare: string;
  /** One line under the strip: where these figures come from and which two are
   *  measured differently from what their name suggests. */
  figuresNote: string;
}

/**
 * The photos and the videos of a flight (2026-10-01).
 *
 * `{n}`, `{total}`, `{declared}` and `{counted}` are filled by the component with
 * the reader's number format; a catalogue that travels as an island property may
 * not carry a function (`test_catalogue_is_data.py`).
 */
export interface FlightMediaMessages {
  heading: string;
  /** One line under the heading: what a mark is and what pressing it does. */
  hint: string;
  photoOne: string;
  photoMany: string;
  videoOne: string;
  videoMany: string;
  /** The summary of a record that marked neither. */
  none: string;
  hours: string;
  minutes: string;
  seconds: string;
  /** «Foto {n} de {total}», the name of one mark. */
  photoLabel: string;
  /** «Vídeo {n} de {total}». */
  videoLabel: string;
  /** Appended to a clip with no stop mark. */
  openEnd: string;
  /** Appended to a clip that was already recording when the record began. */
  openStart: string;
  /** Under the summary, when some clips have no stop. `{n}` is how many. */
  openEndsOne: string;
  openEndsMany: string;
  openStartsOne: string;
  openStartsMany: string;
  /** The header's photo count and the events disagree. */
  photosDiffer: string;
  /** The header's seconds of video and the clips disagree. */
  videoDiffers: string;
  /** The stretch on screen has none of either. */
  emptyRange: string;
  /** The two words of the legend, beside their shapes. */
  legendPhoto: string;
  legendVideo: string;

  // --- The card's files, matched to the flight (0155) ---------------------------
  /** The lane of the files matched from the card. */
  cardHeading: string;
  /** The action that opens the file picker. */
  addFiles: string;
  /** What dropping does and what is kept. The owner’s rule: originals are not uploaded. */
  dropHint: string;
  /** While something is dragged over the zone. */
  dropActive: string;
  /** Progress of the reading, in the browser. */
  reading: string;
  /** The review list. */
  reviewHeading: string;
  /** Label of the offset line. */
  offsetLabel: string;
  /** «ajustado +3 s». */
  adjusted: string;
  /** How the offset was found. */
  measuredBy: string;
  /** Fallback. */
  byAnnotated: string;
  /** No basis at all. */
  byNothing: string;
  /** Photo and video clocks differ by whole quarter hours. */
  videoZone: string;
  /** The input. */
  manualLabel: string;
  /** Nudge back. */
  minusSecond: string;
  /** Nudge forward. */
  plusSecond: string;
  /** Back to the measured offset. */
  resetManual: string;
  /** A file that lands on the flight. */
  statusAt: string;
  /** Rejected: outside the record. */
  outsidePhoto: string;
  /** Rejected: outside the record. */
  outsideVideo: string;
  /** Rejected: no time. */
  undated: string;
  /** Rejected: kind. */
  notCard: string;
  /** Skipped: same name already saved. */
  already: string;
  /** Where the position came from. */
  positionCamera: string;
  /** Where the position came from. */
  positionTrack: string;
  /** A DNG with no preview, a codec the browser cannot play. */
  noThumb: string;
  /** The confirm button. */
  confirm: string;
  /** Cancel the review. */
  cancel: string;
  /** Nothing to confirm. */
  nothingToAdd: string;
  /** Upload progress. */
  saving: string;
  /** A failed upload. */
  addFailed: string;
  /** A failed removal. */
  removeFailed: string;
  /** The list of saved files. */
  savedHeading: string;
  /** Remove one. */
  remove: string;
  /** Unfold the saved list; `{n}` is how many. */
  showList: string;
  /** Fold it again. */
  hideList: string;
  /** Remove every matched file. */
  removeAll: string;
  /** Confirmation of remove all. */
  removeAllAsk: string;
  /** Confirm remove all. */
  removeAllConfirm: string;
  /** Viewer removal body. */
  removeOneBody: string;
  /** Viewer removal confirm. */
  removeOneConfirm: string;
  /** Accessible name of a card file’s mark. */
  fileLabel: string;
  /** Kind word in the viewer list. */
  videoFrom: string;
}

/** Taking a flight, or the whole logbook, out of the studio (#248). */
export interface FlightExportMessages {
  /** The menu on the replay. */
  action: string;
  heading: string;
  lead: string;
  formats: { csv: string; gpx: string; kml: string; geojson: string };
  /** What the file is for, one line each. */
  hints: { csv: string; gpx: string; kml: string; geojson: string };
  /** The pilot's own trace is not in any of the four. Said here, once. */
  pilotNote: string;
  failed: string;

  /** THE WHOLE LOGBOOK, which is a job. */
  history: {
    action: string;
    /** The panel the action opens, and the four narrowings inside it (#241).
     *  `panelLead` carries the «tus datos son tuyos, y esto no depende del plan»
     *  sentence that used to sit under the button on the logbook's own row: the
     *  action moved to the header (a panel's action lives there, wave 61) and a
     *  claim about the product with nowhere to be printed is a claim retired. */
    panelTitle: string;
    panelLead: string;
    formatLabel: string;
    formatZip: string;
    formatPdf: string;
    formatHint: string;
    fromLabel: string;
    toLabel: string;
    datesHint: string;
    pilotLabel: string;
    aircraftLabel: string;
    /** What a filter left untouched means. The same word on both selects. */
    everyone: string;
    submit: string;
    /** Asked for, and now being built. */
    startedTitle: string;
    startedBody: string;
    check: string;
    /** Asked for again while it is still being built. */
    waitingTitle: string;
    waitingBody: string;
    failedTitle: string;
    failedBody: string;
    /** The name a downloaded file falls back to. The API composes the real one
     *  from the span the export covers; these are what a reply with no
     *  `Content-Disposition` lands as. */
    filename: string;
    pdfFilename: string;
  };
}

/**
 * The September plan split (issue #306), in words.
 *
 * The plan table says WHICH plan opens each of the five; `capacidades.ts` names
 * them and composes the «no incluido en tu plan» notice. What lives here is the
 * rest: what `/precios` says about the beta and about the half that is free
 * for ever, and the one sentence each screen needs to say what it is showing
 * when the API served the free half — never a plan name, never a price.
 */
export interface PlanGatesMessages {
  /** `/precios`, while the switch is off: the five are open on every plan. */
  pricingBeta: string;
  /** `/precios`: the September surfaces that are free on every plan, for ever. */
  pricingAlwaysFree: string;
  /**
   * The weather screens, when the extended weather was withheld: the VERDICT
   * still counts the wind at the shoot's height, which is the half a reader
   * must not come away believing they lost.
   */
  weatherReadingKept: string;
  /** The GNSS panel, when the terrain was left out by the plan: open sky. */
  gnssOpenSky: string;
}

/**
 * The premium voice of «Rodando» (#341, wave D): the minutes counter, the pilot's
 * style and report cadence, and «Preguntar». Its own block and not inside `live`,
 * because its island ships apart from the screen and takes only this slice.
 */
export interface LiveVoiceMessages {
  /**
   * The voice indicator (`components/live/VoiceIndicator.tsx`): a state in mono and a
   * detail line. The voice speaks ONLY IN FLIGHT, so waiting comes first; the phone
   * prints the `…Short` state. `{n}` minutes, `{clock}` HH:MM.
   */
  indicator: {
    active: string;
    activeShort: string;
    nextIn: string;
    briefing: string;
    briefingShort: string;
    nextAt: string;
    briefOff: string;
    waiting: string;
    waitingDetail: string;
    landed: string;
    landedDetail: string;
    muted: string;
    mutedDetail: string;
    /** WHO speaks, always (`voice-ui.ts::voiceSource`): the premium or the system voice. */
    premiumVoice: string;
    systemVoice: string;
    /** `{voice}` · `{why}`: why the system voice speaks instead of the premium one. */
    sourceWhy: string;
    why: {
      no_minutes: string;
      offline: string;
      error: string;
      not_in_plan: string;
      declined: string;
      loading: string;
    };
    open: string;
  };
  /** «Preguntar», four states plus the two that are not voice (text, no quota). */
  ask: {
    idle: string;
    idleHint: string;
    listening: string;
    listeningHint: string;
    thinking: string;
    thinkingHint: string;
    again: string;
    typeHint: string;
    noQuotaHint: string;
    label: string;
    /** «Repetir»: the phone's short «repeat the last alert», beside «Preguntar». */
    repeat: string;
  };
  /** The answer panel (`AnswerPanel.tsx`), over the map on the tablet. */
  panel: {
    listening: string;
    speakNow: string;
    recording: string;
    listeningFoot: string;
    thinking: string;
    cancel: string;
    thinkingFoot: string;
    /**
     * What the card says while the answer is being made (`/v1/live/voice/ask/stream`):
     * Rodando's own steps and one line per tool of the assistant, keyed like
     * `packages/live-core/ask-progress.ts::STEP_KEYS`. Painted, never spoken.
     */
    steps: {
      transcribing: string;
      thinking: string;
      writing: string;
      voicing: string;
      projects: string;
      shoots: string;
      operator: string;
      equipment: string;
      documents: string;
      flightHours: string;
      flight: string;
      lawCatalogue: string;
      aerodromes: string;
      droneCatalogue: string;
      sky: string;
      lookup: string;
    };
    /** The stopwatch's accessible name. */
    elapsedLabel: string;
    /** Beside a step that could not be done. */
    stepFailed: string;
    answer: string;
    answerText: string;
    stop: string;
    close: string;
    source: string;
    advisory: string;
    truncated: string;
    /**
     * «Compartir con la tripulación» (migration 0160): the answer is the asker's until
     * they share it; sharing copies the question and the answer into this session's
     * tower. Shown only to the person who asked, and only with a session open.
     */
    share: string;
    sharing: string;
    shared: string;
    shareHint: string;
    interrupted: string;
    interruptedBody: string;
    repeatAnswer: string;
    alert: string;
    alertTypes: {
      traffic: string;
      wind: string;
      notam: string;
      light: string;
      kp: string;
      data: string;
    };
    typing: string;
    typingWhy: string;
    placeholder: string;
    send: string;
    noQuota: string;
    noQuotaBody: string;
    noQuotaTop: string;
    plans: string;
    support: string;
    noMicrophone: string;
    nothingHeard: string;
    failed: string;
    offline: string;
  };
  /** The parte card (`BriefCard.tsx`): the same facts the voice says. */
  brief: {
    title: string;
    playing: string;
    light: string;
    wind: string;
    traffic: string;
    caveat: string;
    hours: string;
    minutes: string;
    untilSunset: string;
    untilDusk: string;
    dark: string;
    noLight: string;
    gustsLimit: string;
    gustsOnly: string;
    meanOnly: string;
    unit: string;
    noWind: string;
    trafficUnknown: string;
    trafficNoneSeen: string;
    trafficOne: string;
    trafficMany: string;
    nearest: string;
    nearestAlt: string;
    feet: string;
    sectors: {
      n: string;
      ne: string;
      e: string;
      se: string;
      s: string;
      sw: string;
      w: string;
      nw: string;
    };
  };
  /** The settings sheet (`VoiceSettings.tsx`), saved as the PERSON's preference. */
  settings: {
    title: string;
    close: string;
    style: string;
    styles: { natural: string; aeronautical: string };
    byDefault: string;
    sameAlert: string;
    styleNote: string;
    brief: string;
    /** `{n}` minutes. */
    every: string;
    off: string;
    briefNote: string;
    /** The gender selector: the pilot chooses this and the language, nothing else. */
    gender: string;
    genders: { m: string; f: string };
    genderNote: string;
    /** Who speaks: the system voice or the premium one. */
    voice: string;
    system: string;
    systemNote: string;
    premium: string;
    premiumNote: string;
    /** `{n}` premium minutes used this month, beside the premium option. */
    badge: string;
    notInPlan: string;
    notConfigured: string;
    /** `{used}` `{limit}`. */
    used: string;
    /** `{date}`. */
    renews: string;
    /** `{ladder}` «0 · 15 · 60 · 240». */
    ladder: string;
    /** A phrase served from the cache spends no minutes (owner, 2026-10-01). */
    cacheNote: string;
    mute: string;
    muteNote: string;
    test: string;
    testNote: string;
    saved: string;
    saveFailed: string;
  };
}

/* ───────────────────────────────────────────────────────────────────────────
   «Rodando» (#341): the live view of the day of a shoot. The island
   (`components/live/RodandoScreen.tsx`) is handed this slice as a PROPERTY, like
   every island. The ALERTS' sentences are not here: the API composes them in the
   reader's language (`live_alert_notes.py`) so a voice and a card say the same
   words; only the frame around them is.
   ─────────────────────────────────────────────────────────────────────────── */

/**
 * «Rodando»'s TOWER (#372): the crew's channel of a session — the calls, the chat and
 * the push-to-talk notes. Two sentences are NOT optional anywhere it is drawn: it does
 * not replace the aeronautical radio nor the coordination with ATC, and it only works
 * with the app open and the screen on (no VoIP push; a locked phone receives nothing).
 */
export interface LiveTowerMessages {
  /** The two tabs of the tablet's column. */
  tabStatus: string;
  tabTower: string;
  title: string;
  /** The phone's door to the sheet: «Torre», with the count beside it. */
  open: string;
  close: string;
  /** Before the session starts: what the tower is and when it opens. */
  closed: string;
  radio: string;
  appOpen: string;
  /** Who is here. */
  here: string;
  you: string;
  alone: string;
  deletedAccount: string;
  roles: Record<'pilot' | 'observer' | 'crew', string>;
  connection: Record<'connecting' | 'live' | 'reconnecting' | 'polling' | 'off', string>;
  /** The call buttons and the words of each call. */
  alertsTitle: string;
  alerts: Record<'stop' | 'land' | 'hold' | 'traffic' | 'people' | 'battery' | 'custom', string>;
  /** «Para», big on the card of the person who receives it. */
  alertWords: Record<
    'stop' | 'land' | 'hold' | 'traffic' | 'people' | 'battery' | 'custom',
    string
  >;
  sectorTitle: string;
  sectors: Record<'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w' | 'nw', string>;
  sectorUnknown: string;
  cancel: string;
  customPlaceholder: string;
  customSend: string;
  /** On the call in flight, inside its button. */
  callSending: string;
  /** On the call just sent, inside its button, for a moment. */
  callSent: string;
  sent: string;
  sendFailed: string;
  /** The card's source line: «Torre · Ana · observador · 17:42». */
  source: string;
  /** The log. */
  logTitle: string;
  logEmpty: string;
  unreadOne: string;
  unreadMany: string;
  composerLabel: string;
  composerPlaceholder: string;
  send: string;
  /** The push-to-talk. `{s}` = seconds left. */
  pttIdle: string;
  /** The tablet's push-to-talk beside the chat line: one word. */
  pttShort: string;
  pttSendingShort: string;
  pttRecording: string;
  pttSending: string;
  pttLeft: string;
  pttNoMic: string;
  pttTooShort: string;
  pttFailed: string;
  /** A voice note in the log. */
  noteLabel: string;
  notePlay: string;
  notePlaying: string;
  noteSeconds: string;
  notePending: string;
  noteFailed: string;
  noteEmpty: string;
  noteExpired: string;
  /** Why a note is not transcribed, by the API's `transcription_reason`. */
  noteNone: Record<'not_configured' | 'not_in_plan' | 'quota_exhausted' | 'other', string>;
  /** Under the push-to-talk: whether what is said now will be transcribed. */
  transcribesYes: string;
  autoplayMuted: string;
  /** Sharing a «Preguntar» answer failed with no sentence from the server. */
  shareFailed: string;
  /**
   * A «Preguntar» answer SHARED in the log (migration 0160): who shared it, the
   * question, the assistant's words, what it consulted and when — and the assistant's
   * rule (#223), always. `{who}`, `{list}`, `{clock}`. Shown, never spoken.
   */
  sharedAnswer: {
    kicker: string;
    by: string;
    byYou: string;
    consulted: string;
    answeredAt: string;
    /**
     * What the assistant consulted, as NOUNS («Consultó: la normativa»), keyed like
     * `packages/live-core/ask-progress.ts::STEP_KEYS` — the streamed card's words are
     * verbs in progress and read wrong after «Consultó:».
     */
    sources: {
      projects: string;
      shoots: string;
      operator: string;
      equipment: string;
      documents: string;
      flightHours: string;
      flight: string;
      lawCatalogue: string;
      aerodromes: string;
      droneCatalogue: string;
      sky: string;
      lookup: string;
    };
    advisory: string;
  };
}

export interface LiveMessages {
  /** The chip at the top left, by state. */
  chipNotStarted: string;
  chipRunning: string;
  /** The big session clock's accessible name (#369). */
  sessionElapsed: string;
  chipEnded: string;
  experimental: string;
  /** «Ficha del rodaje →»: back to the shoot's summary. */
  sheetLink: string;
  sheetShort: string;
  start: string;
  starting: string;
  startFailed: string;
  repeat: string;
  repeatShort: string;
  mute: string;
  unmute: string;
  muteShort: string;
  unmuteShort: string;
  end: string;
  /** The end is confirmed where it was pressed, never with a native dialog. */
  endQuestion: string;
  endConfirm: string;
  endCancel: string;
  endFailed: string;
  /** The kickers of the column, without their numerals. */
  sections: {
    alert: string;
    alerts: string;
    before: string;
    wind: string;
    light: string;
    frequencies: string;
    checklist: string;
    data: string;
  };
  engineWatching: string;
  packageTitle: string;
  packageBody: string;
  packageLabel: string;
  noAlertTitle: string;
  noAlertBody: string;
  /** «Último · 17:36 · <sentence>». */
  lastAlert: string;
  /** «Y 2 avisos más en cola», split around the count. */
  queueBefore: string;
  queueAfterOne: string;
  queueAfterMany: string;
  alertWord: string;
  alertTypes: Record<'crew' | 'traffic' | 'wind' | 'notam' | 'light' | 'kp' | 'data', string>;
  /** Whose word each alert is, by the API's `source` key. `device` is this screen. */
  sources: Record<string, string>;
  /** «hace 4 s», split around the age. */
  agoBefore: string;
  agoAfter: string;
  units: { seconds: string; minutes: string; hours: string };
  wind: {
    mean: string;
    gusts: string;
    aloftBefore: string;
    aloftAfter: string;
    unit: string;
    limitOwn: string;
    limitGeneric: string;
    limitShort: string;
    noLimit: string;
    nextHour: string;
    unavailable: string;
    stored: string;
  };
  light: {
    sunsetIn: string;
    sunsetPassed: string;
    afterDusk: string;
    golden: string;
    sunset: string;
    civilDusk: string;
    civilDuskShort: string;
    source: string;
    unavailable: string;
  };
  frequencies: {
    /** «OurAirports · verifica en el AIP» — the one line of provenance. */
    provenance: string;
    volmet: string;
    none: string;
    unit: string;
    verifyShort: string;
  };
  checklist: {
    phases: Record<'before_takeoff' | 'in_flight' | 'after_landing' | 'other', string>;
    /** «2 de 3 hechos». */
    doneBefore: string;
    doneMiddle: string;
    doneAfter: string;
    phaseDone: string;
    nextPhaseBefore: string;
    lastPhase: string;
    phaseEmpty: string;
    none: string;
    open: string;
    markQueued: string;
    markFailed: string;
    tickLabel: string;
  };
  /** «Escanear equipo» (#371): a scanned label ticks its kit line. */
  scan: {
    open: string;
    /** The command post's compact button, beside the step. */
    openShort: string;
    title: string;
    countBefore: string;
    countMiddle: string;
    countAfter: string;
    pointHint: string;
    cameraStarting: string;
    cameraUnavailable: string;
    cameraDenied: string;
    codeLabel: string;
    codePlaceholder: string;
    submit: string;
    tickedAfter: string;
    queuedAfter: string;
    failedAfter: string;
    alreadyAfter: string;
    notAssignedNamedAfter: string;
    notAssigned: string;
    unreadable: string;
    noKit: string;
    scope: string;
    here: string;
    pending: string;
    close: string;
  };
  data: {
    traffic: string;
    weather: string;
    notam: string;
    kp: string;
    light: string;
    map: string;
    local: string;
    off: string;
    online: string;
    offline: string;
    browserCache: string;
    device: string;
    unavailable: string;
  };
  offline: {
    bandBefore: string;
    bandAfter: string;
    trafficOffBefore: string;
    titleBefore: string;
    titleAfter: string;
    body: string;
    shortSummary: string;
  };
  /**
   * The live socket's state in the bar (ADR-059): «en directo» while the WebSocket is
   * connected (everything pushed, nothing polled), «respaldo» while it is down and the
   * screen polls; the offline band above says «sin datos desde las HH:MM» when neither
   * answers. And who else has the screen open on this shoot.
   */
  connection: {
    live: string;
    liveTitle: string;
    fallback: string;
    fallbackTitle: string;
    connecting: string;
    /** «2 conectados», with `{n}`. */
    watching: string;
    watchingOne: string;
    you: string;
    hidden: string;
    devices: { web: string; phone: string; tablet: string };
    /** The list's accessible name. */
    watchersLabel: string;
  };
  map: {
    legendTitle: string;
    legendAdsb: string;
    legendOgn: string;
    legendZone: string;
    legendZoneAbove: string;
    legendPoint: string;
    caveat: string;
    caveatShort: string;
    recenter: string;
    outOfFrameBefore: string;
    outOfFrameOne: string;
    outOfFrameMany: string;
    point: string;
    maxHeight: string;
    zone: string;
    approaching: string;
    ringUnit: string;
    /** After the outer ring's «15 KM ·»: what that ring is the edge of. */
    trafficScope: string;
    /**
     * `{km}` from the API (`radius_km`): the line when no aircraft is seen — never
     * «no hay tráfico» (#223), always with its other half.
     */
    noneVisible: string;
    north: string;
    noCoords: string;
    feet: string;
  };
  wake: { unavailable: string };
  /**
   * The voice's state (it speaks only in flight — the owner's rule, see
   * `lib/live-speech.ts`) and the words of the PARTE it gives every 15 minutes.
   * The parte is SAID, so its units are words («metros por segundo»), not symbols.
   */
  voice: {
    unavailable: string;
    waiting: string;
    activeBefore: string;
    activeAfter: string;
    landed: string;
    ask: string;
    brief: {
      briefBefore: string;
      briefAfter: string;
      gustsBefore: string;
      gustsMiddle: string;
      gustsAfter: string;
      gustsNoLimit: string;
      sunsetBefore: string;
      sunsetAfter: string;
      hour: string;
      hours: string;
      minute: string;
      minutes: string;
      and: string;
      noAlert: string;
      alertBefore: string;
    };
  };
  /** An account without the switch: what it is, that it is in trials, who to ask. */
  notEnabled: {
    kicker: string;
    title: string;
    body: string;
    support: string;
    below: string;
  };
  ended: {
    title: string;
    alertsAfter: string;
    marksAfter: string;
    logbook: string;
  };
  noCoords: string;
  toSite: string;
  /** A day that is not today: said, never refused. */
  notTodayBefore: string;
  notTodayAfter: string;
}

/* ───────────────────────────────────────────────────────────────────────────
   «Rodando»: the pre-flight video of the site (#370). Only the CHROME lives here
   — titles, buttons, the recorder's progress and the browser's own failures.
   Everything about the reading (labels, the disclaimer, the notes, the status, a
   server refusal) is composed by the API in the account's language, so the
   catalogue never says a word about the place.
   ─────────────────────────────────────────────────────────────────────────── */

export interface PreflightVideoMessages {
  kicker: string;
  title: string;
  lead: string;
  /** What one reading costs, said where the button is. */
  costNote: string;
  record: string;
  recordAnother: string;
  upload: string;
  stop: string;
  cancel: string;
  /** Closes the overlay over the map (tablet and desktop). */
  close: string;
  openReading: string;
  /** The same door while the reading is on its way or failed. */
  openTake: string;
  previewLabel: string;
  askingCamera: string;
  /** «Grabando · quedan {s} s», in two halves around the number. */
  recordingBefore: string;
  recordingAfter: string;
  preparing: string;
  /** «Subiendo… {n} %». */
  uploadingBefore: string;
  uploadingAfter: string;
  noFrames: string;
  empty: string;
  emptyHint: string;
  limitReached: string;
  /** «Toma {n}». */
  takeBefore: string;
  /** « s» after a number of seconds. */
  secondsUnit: string;
  /** «segundo {n}» beside a frame or a thing seen. */
  secondBefore: string;
  frameAltBefore: string;
  framesTitle: string;
  observationsTitle: string;
  observationsOne: string;
  observationsMany: string;
  proposalsOne: string;
  proposalsMany: string;
  mark: string;
  marked: string;
  markLabelBefore: string;
  remove: string;
  removeQuestion: string;
  removeConfirm: string;
  removeFailed: string;
  uploadFailed: string;
  uploadOffline: string;
  listFailed: string;
  retry: string;
  noCamera: string;
  cameraDenied: string;
  noRecorder: string;
  tooBig: string;
  tooLong: string;
  unreadable: string;
  notAVideo: string;
  /** The ended session's record: the same reading, read-only. */
  recordTitle: string;
}
