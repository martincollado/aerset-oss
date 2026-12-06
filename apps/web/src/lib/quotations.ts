// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The passages the marketing pages QUOTE, in the language their authority
 * published them. Issue #226, pages phase, second batch.
 *
 * ## Why this file exists at all
 *
 * `/producto` shows the assistant answering three questions, and one of the
 * three answers is a normative passage. The first batch of the pages phase
 * stopped there and said so: a quotation cannot go into the message catalogue,
 * and `test_i18n_frontier.py` refuses one — a string that names a norm, or that
 * reproduces the text of one, fails that sweep on purpose.
 *
 * **The owner decided on 2026-08-20 that the quotation stays in Spanish**, with
 * the English prose around it saying so. That is the #218 precedent applied
 * where it bites: the corpus is already bilingual because *a passage is quoted
 * in the language its authority published it in* — Spanish sources in Spanish,
 * EASA's specific-category material in English, because EASA publishes nothing
 * else and translating it ourselves would be inventing a source. Translating
 * this one into English would produce a readable sentence that no regulator ever
 * wrote, sitting under a heading that says «citing source and vintage».
 *
 * ## So the guard is not an obstacle here — it is the reason for this shape
 *
 * The frontier refuses the quotation in `es.ts` and in `en.ts`, which is exactly
 * right: it belongs to neither language's interface copy. It lives here, named
 * for what it is, and reaches the island by IMPORT and not as a property — a
 * property would put it in the same bag as the copy, which is the confusion this
 * file exists to prevent. The module imports nothing, so an island can take it
 * without dragging a catalogue into the browser bundle.
 *
 * ## What the English page adds, and what it must never do
 *
 * `product.assistant.assistantAsPublished` says, in English, why one answer on
 * that page is in Spanish. It is EMPTY in the Spanish catalogue, where there is
 * nothing to explain. What must never happen is the other repair: paraphrasing
 * the passage into English «so the page reads consistently». A passage with a
 * comma of ours in it has stopped being a quotation, and a passage in another
 * language stopped being one earlier than that.
 */

/** A quoted passage, with the references the figure beside it names. */
export interface Quotation {
  /** The passage, verbatim, in the language of its authority. */
  text: string;
  /**
   * What it rests on, written the way the publisher writes it.
   *
   * These are references and not interface labels, which is why they are here
   * and not in the catalogue: «RD 1036/2017» is the name of a decree, and a
   * translated decree number names nothing.
   */
  sources: readonly string[];
}

/**
 * The publications the home page's core section attributes its catalogue to.
 *
 * Names of gazettes and authorities, written as they write themselves. They are
 * here and not in the message catalogue because `test_i18n_frontier.py` refuses
 * a catalogue string that names the BOE — correctly: what a rule rests on is not
 * interface copy, and a translated «BOE» names nothing. The clause that follows
 * them («, con fuente y vigencia») IS copy and lives in the catalogue;
 * `Nucleo.astro` joins the two.
 */
export const CORE_SOURCES = 'AESA · BOE';

/**
 * The height ceiling of the open category, as the assistant answers it on
 * `/producto`. Transcribed on 2026-08-05 with the page it serves and unchanged
 * since; it is the same passage `regime.py` carries for the engine.
 */
export const OPEN_CATEGORY_CEILING: Quotation = {
  text: 'Según el Reglamento (UE) 2019/947, 120 m sobre el terreno y sin sobrevolar a personas ajenas',
  sources: ['Reglamento UE 2019/947', 'Guía AESA', 'RD 1036/2017'],
};
