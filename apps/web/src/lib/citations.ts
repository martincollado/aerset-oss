// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The shape of a corpus citation inside a line of the assistant's answer
 * (issue #163, from the #160/#163 sweep). NO imports on purpose: `node --test`
 * runs it without a bundler, exactly like `internal-path.ts` — a `.tsx` island
 * cannot be imported that way, so the tokenizer lives here and `AgentPanel.tsx`
 * builds its inline grammar from `CITATION_SOURCE`.
 *
 * ## What was broken
 *
 * The prompt asks the model for `[1]`. Measured in a real answer, it wrote
 * `[1 (AESA, Ed.02)]` — three times in the same reply. The old tokenizer only
 * accepted `[n]` and `[n, m]`, so that form matched NO alternative of the
 * inline grammar and fell through to the plain-text branch: no chip, no link,
 * not even the grey "source unknown" bracket, while "Fuentes del corpus"
 * underneath listed four entries that no sentence pointed at. It persisted on
 * reopening a conversation too, because the history renders through the same
 * tokenizer — the citations were stored fine, painting them was the bug.
 *
 * ## What happens to the parenthesis: it is DROPPED, and that is the decision
 *
 * The attribution shown beside a citation is OURS. It comes from
 * `corpus_documents` and travels in the `Cite` record (title · source ·
 * vintage), which is what the chip's tooltip and the sources list already
 * print. What the model puts between parentheses is its own claim about which
 * document it just read, and this panel already refuses to trust that class of
 * thing: a link written by the model is shown but never made clickable,
 * because it can be invented (`DESIGN.md`). An attribution is the same claim
 * with more at stake — printing "(AESA, Ed.02)" beside chip 1 would publish an
 * edition number nobody verified, right next to one we did, on a compliance
 * product whose whole credibility rule is that a claim names its source and
 * its vintage.
 *
 * So the number resolves against our own list and the prose goes. Nothing is
 * lost that we can vouch for; what is lost is a duplicate of data we hold
 * authoritatively.
 *
 * ## The recognition is deliberately TIGHT
 *
 * Only a parenthesised tail, never arbitrary text. `[1 y el artículo 43 dice…]`
 * stays plain text instead of being silently swallowed: dropping what a model
 * wrote is only acceptable where what it wrote duplicates something we already
 * know, and a free-text tail is not that.
 */

/**
 * The un-anchored source, and the ONLY place this shape is written.
 *
 * Every group is non-capturing, and that is load-bearing: `String.split` with a
 * regex emits EVERY captured group, so an inner group here would inject stray
 * entries into the panel's token list.
 */
export const CITATION_SOURCE = String.raw`\[\s*\d+(?:\s*,\s*\d+)*(?:\s*\([^()\n]*\))?\s*\]`;

/** The same shape, anchored. Derived, never a second copy. */
const RE_WHOLE_CITATION = new RegExp(`^${CITATION_SOURCE}$`);

/**
 * The numbers of a citation, or `null` when that run is not one.
 *
 * The digits are read from the head — everything before the optional
 * parenthesis — because the parenthesis is the model's prose and nothing
 * inside it is interpreted. It cannot itself contain a `(`, so `indexOf` is
 * enough to find where the head ends.
 */
export function citationNumbers(part: string): number[] | null {
  if (!RE_WHOLE_CITATION.test(part)) return null;
  const paren = part.indexOf('(');
  const head = part.slice(1, paren === -1 ? part.length - 1 : paren);
  return head.split(',').map((n) => Number(n.trim()));
}
/**
 * Whether a source's address can actually be OPENED from the panel.
 *
 * `corpus_documents.url` is an IDENTITY before it is a link: `manifest.py`
 * synthesises `file://<path>` for every entry that ships as a PDF, because that
 * string is the upsert key of `(source, url)`. Measured on the local corpus:
 * **24 of 26 documents carry `file://` and only 2 an `http(s)` address.**
 *
 * The panel used to hand that straight to an `<a href>`, and a browser refuses
 * to navigate from an https page to `file:` — so the ONE clickable thing in a
 * normative answer did nothing at all when pressed, printed an internal storage
 * path into the DOM, and gave no clue why. This panel already refuses to make a
 * link the model wrote clickable, on the grounds that a link that cannot be
 * trusted is worse shown as a link; one that cannot be followed is the same
 * rule with the failure on our side.
 *
 * What is lost is nothing: the title, the publisher and the vintage — which are
 * OURS, out of `corpus_documents` — are printed either way, and they are what
 * the promise «una afirmación normativa dice de dónde sale» is made of. What
 * closes this for good is giving those entries a public `url` in the manifest,
 * which is a corpus decision and a re-ingest, not a rendering one.
 */
export function isFollowable(url: string | null | undefined): boolean {
  if (!url) return false;
  const scheme = url.slice(0, url.indexOf(':') + 1).toLowerCase();
  return scheme === 'http:' || scheme === 'https:';
}
