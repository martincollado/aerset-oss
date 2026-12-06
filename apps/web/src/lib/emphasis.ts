// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The ONE Markdown construction the rule catalogue writes, split for painting.
 *
 * NO imports on purpose: `node --test` runs it without a bundler, exactly like
 * `citations.ts` and `internal-path.ts`.
 *
 * ## Why this exists, and why it is only bold
 *
 * `permit_rules.description_md` says what it is in its own name, and
 * `/studio/normativa` — the only screen that reads it — printed it as plain
 * text. So the screen that explains to a customer which paperwork applies to
 * them showed **68 raw asterisks** (measured over the ten global rules, wave
 * 66): «El dron asignado consta **sin marcado de clase**». Nothing was broken;
 * it just read as if it were.
 *
 * The scope is measured rather than assumed. Over the whole catalogue —5.484
 * characters— there are 34 bold pairs and **zero** lists, links, headings and
 * code spans. So bold is not a first slice of a Markdown renderer that will
 * grow: it is the whole vocabulary that is actually written, and anything else
 * a rule may carry tomorrow comes out as the literal text it is, which is what
 * this screen already did with everything.
 *
 * ## What it does NOT do, and that is the point
 *
 * It returns SEGMENTS, never markup. The caller builds nodes, so the text is
 * escaped by the renderer — the same rule `AgentPanel` writes down for the
 * corpus it prints: never through `innerHTML`, because part of what travels
 * here is a rule a TENANT typed into their own catalogue (`custom_permit_rules`).
 *
 * An unclosed `**` is not bold and is left exactly as it was typed: half a
 * sentence turning bold because somebody forgot two characters is a worse
 * answer than the asterisks they can see and fix.
 */

/** A run of text, and whether it was written between double asterisks. */
export interface Segment {
  text: string;
  bold: boolean;
}

/**
 * Split on `**` pairs. Empty runs are dropped so a caller never paints an empty
 * `<strong>`, and a lone trailing `**` stays in the text it belongs to.
 */
export function boldSegments(input: string): Segment[] {
  const out: Segment[] = [];
  let rest = input;
  while (rest.length > 0) {
    const open = rest.indexOf('**');
    if (open === -1) break;
    const close = rest.indexOf('**', open + 2);
    // No closing pair: everything from here on is plain text, asterisks included.
    if (close === -1) break;
    const inner = rest.slice(open + 2, close);
    // `****` carries nothing. Dropping the empty run keeps this from emitting a
    // `<strong>` with no text in it, which is a node a screen reader announces.
    if (inner.length === 0) {
      if (open > 0) out.push({ text: rest.slice(0, open), bold: false });
      rest = rest.slice(close + 2);
      continue;
    }
    if (open > 0) out.push({ text: rest.slice(0, open), bold: false });
    out.push({ text: inner, bold: true });
    rest = rest.slice(close + 2);
  }
  if (rest.length > 0) out.push({ text: rest, bold: false });
  return out;
}
