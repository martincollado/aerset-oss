// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * What a FastAPI 422 says, turned into a sentence somebody can act on — and the
 * two helpers that keep a form from sending the empty value that causes one.
 *
 * ## Why this exists (2026-10-02, production)
 *
 * The owner moved a shoot from «Mover el rodaje» and read, in a red box:
 * «Input should be a valid UUID, invalid length: expected length 32 for simple
 * format, found 0 · Input should be a valid UUID, …». Two things were wrong at
 * once, and this file answers both:
 *
 *   1. The panel had been opened WITHOUT a server render (the `ActionPanel`
 *      script unhides it in place) and its two `<select>`s had no options, so
 *      the form posted `project_id=""` and `location_id=""`, and the handler
 *      spread them over the shoot's current values. `keepIfBlank` is the rule
 *      that stops that: an empty field in an UPDATE means «unchanged».
 *   2. FastAPI's own 422 puts a LIST of `{loc, msg, type}` in `detail`, and the
 *      web joined the `msg`s — Pydantic's English, word for word, in front of a
 *      Spanish reader. `validationIssues` keeps the FIELD of each item, and
 *      `validationSentence` says, per field, what to do («Elige un proyecto.»),
 *      or one generic sentence, and never the raw text.
 *
 * ## Why it imports NOTHING
 *
 * Same reason as `lib/submitted.ts`: `node --test` cannot import `lib/forms.ts`
 * (it reads `astro:env/server` and the `@numbers` alias). The copy comes in as
 * an argument, from the catalogue (`formErrorsFor`), so this file holds no
 * sentence in any language.
 */

/** One item of a FastAPI validation error: the field and Pydantic's error type. */
export interface ValidationIssue {
  /** The last NAME in `loc` (`["body", "project_id"]` → `project_id`), or `''`. */
  field: string;
  /** Pydantic's `type` (`uuid_parsing`, `missing`, `date_from_datetime_parsing`…). */
  type: string;
}

/**
 * The issues of a FastAPI 422 body's `detail`, or `null` when `detail` is not
 * that shape (a product refusal carries a STRING, already in the reader's
 * language, and is left alone).
 */
export function validationIssues(detail: unknown): ValidationIssue[] | null {
  if (!Array.isArray(detail) || detail.length === 0) return null;
  const issues: ValidationIssue[] = [];
  for (const item of detail) {
    if (!item || typeof item !== 'object') return null;
    const { loc, type } = item as { loc?: unknown; type?: unknown };
    const names = Array.isArray(loc) ? loc.filter((p): p is string => typeof p === 'string') : [];
    // `body`/`query`/`path` are WHERE, not WHAT: a 422 on the body as a whole
    // (`loc: ["body"]`) names no field.
    const field = names.length > 1 ? names[names.length - 1] : '';
    issues.push({ field, type: typeof type === 'string' ? type : '' });
  }
  return issues;
}

/** The copy `validationSentence` speaks with — `FormErrorMessages` in the catalogue. */
export interface ValidationCopy {
  /** One whole sentence per field this product knows, keyed by the API's field name. */
  fields: Readonly<Record<string, string>>;
  /** For a field it does not know, said ONCE however many there are. */
  generic: string;
}

/**
 * The sentence for a list of issues: the known fields' sentences, each once and
 * in the order the API listed them, plus the generic one if anything else was
 * wrong. Never Pydantic's text, which is English and speaks of «simple format».
 */
export function validationSentence(
  issues: readonly ValidationIssue[],
  copy: ValidationCopy,
): string {
  const said = new Set<string>();
  const parts: string[] = [];
  let unknown = false;
  for (const { field } of issues) {
    const sentence = Object.hasOwn(copy.fields, field) ? copy.fields[field] : undefined;
    if (!sentence) {
      unknown = true;
      continue;
    }
    if (said.has(sentence)) continue;
    said.add(sentence);
    parts.push(sentence);
  }
  if (unknown || parts.length === 0) parts.push(copy.generic);
  return parts.join(' ');
}

/**
 * What an UPDATE sends for a field the form may have left empty: what was typed,
 * or the stored value when nothing was. For required references (a shoot's
 * project and location, which have no «ninguno») and dates: an empty select or
 * box is a form that did not load, never a decision to clear the field.
 */
export function keepIfBlank(sent: string, current: string): string {
  const typed = sent.trim();
  return typed === '' ? current : typed;
}

/**
 * The options of a `<select>` over a list the page FETCHED, with the stored
 * value always among them. If the list failed (or the row is not in it), the
 * select would otherwise open on another row —the browser preselects the first
 * option— and saving would change it without anybody choosing to. Same courtesy
 * as `kindOptions` in `lib/forms.ts`, for references.
 */
export function keepCurrentOption(
  pairs: readonly (readonly [string, string])[],
  current: string | null | undefined,
  currentLabel: string,
): (readonly [string, string])[] {
  if (!current || pairs.some(([value]) => value === current)) return [...pairs];
  return [[current, currentLabel], ...pairs];
}
