// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * What somebody TYPED, so a POST that comes back with an error does not lose it
 * (issue #255, wave 63).
 *
 * Wave 61 gave the studio its `ActionPanel` and made a failed POST reopen the
 * right panel. What it did not do is put anything back in the fields: every one
 * of them is painted `value={editing?.x ?? ''}`, i.e. from the row being EDITED
 * and from nowhere else, so an error on a creation form comes back blank and an
 * error on an edit form comes back with the STORED values — quietly undoing
 * whatever was just typed, in front of the person who typed it. Reopening a
 * panel over a wiped form is worse than not reopening it: the screen says the
 * work is still there and it is not.
 *
 * ## Why this file imports NOTHING
 *
 * The obvious home is `lib/forms.ts`, which is the single door every studio
 * screen already goes through — and that file cannot be tested. It imports
 * `lib/api`, which reads `astro:env/server`, and it imports `@numbers` by alias:
 * measured on 2026-09-09, `node --test` on a file importing it dies with
 * `ERR_INVALID_MODULE_SPECIFIER: Invalid module "@numbers"`, because plain node
 * resolves neither Astro's virtual modules nor `tsconfig` paths.
 *
 * So the implementation lives here, with no imports at all, and `lib/forms.ts`
 * re-exports it — the same split `packages/numbers` already has with
 * `forms.ts::num`, and for the same reason: a module with no imports is a module
 * `node --test` can run. Screens keep importing from `@/lib/forms`; there is one
 * implementation and one door.
 *
 * ## The contract
 *
 * `submittedValues(fd)` is a flat snapshot of the submission **exactly as it
 * arrived** — no parsing, no trimming, no coercion. `12,5` comes back `12,5`,
 * `999` comes back `999`. That is the point: the value that was rejected is the
 * value that has to come back for somebody to correct it, and a field repainted
 * from a parsed number would rewrite what they wrote while telling them it is
 * wrong.
 *
 * `fieldValue` and `fieldChecked` then answer one question — «what does this
 * field carry now?» — with one order of priority: **what was typed in the failed
 * submission > the row being edited > empty**.
 */

/**
 * One submission, field name to raw value.
 *
 * **A repeated name comes back as a LIST**, which is not a nicety: a checkbox
 * group posts its name once per ticked box (`equipment_ids` on a shoot), and
 * keeping only the first would repopulate one aircraft out of six while looking
 * exactly like a correct answer. `fieldCheckedIn` is what reads that shape;
 * `fieldValue` is for the single-valued fields and takes the first.
 *
 * A `File` never travels back and that is deliberate, not an omission: a file
 * input cannot be repopulated by any server (browsers refuse to set `value` on
 * one), and the bytes somebody uploaded are not ours to hand out again in a
 * response. `submittedValues` drops them, so a form with an attachment comes
 * back with every OTHER field intact and the attachment to be picked again —
 * which is what the browser was going to do regardless.
 */
export type Submitted = Readonly<Record<string, string | readonly string[]>>;

/**
 * The submission as a plain object, read once at the top of a screen's POST
 * handler and never again.
 */
export function submittedValues(fd: FormData): Submitted {
  const out: Record<string, string | string[]> = {};
  for (const [key, value] of fd.entries()) {
    // Not `typeof value === 'string'` as a style choice: `FormDataEntryValue` is
    // `string | File`, and a `File` is what has to be dropped. See the type.
    if (typeof value !== 'string') continue;
    if (!Object.hasOwn(out, key)) {
      out[key] = value;
      continue;
    }
    const already = out[key];
    if (Array.isArray(already)) already.push(value);
    else out[key] = [already as string, value];
  }
  return out;
}

/** `Object.hasOwn` and never `in`: `in` walks the prototype, so a field called
 *  `toString` or `constructor` would read as submitted when nothing was. Same
 *  measurement `numberLocale()` wrote down in `lib/maplibre-comun.ts`. */
function typed(
  submitted: Submitted | null | undefined,
  key: string,
): string | readonly string[] | undefined {
  if (!submitted) return undefined;
  return Object.hasOwn(submitted, key) ? submitted[key] : undefined;
}

function stored(row: unknown, key: string): unknown {
  if (row == null || typeof row !== 'object') return undefined;
  return Object.hasOwn(row, key) ? (row as Record<string, unknown>)[key] : undefined;
}

/**
 * The `value` a text, number, date, time, textarea or `<select>` field carries.
 *
 * Priority: what was typed in the failed submission, then the row being edited,
 * then `fallback` (empty by default).
 *
 * **An empty string that was submitted WINS over the stored value**, and that is
 * not an edge case: clearing a field and getting an error back has to leave it
 * cleared. Only an absent key falls through — which is what happens to a field
 * that was not in the form that failed.
 *
 * **The stored value is stringified with `String()`, so a field whose painted
 * form is not `String(value)` passes `null` as `editing` and its painted form as
 * `fallback`.** That is the written exception and there is exactly one family of
 * it today: a number in the reader's own convention, where the row carries
 * `1184` and the field has to say `1.184`. Those callers write
 * `fieldValue(submitted, null, 'x', formatNumber(editing?.x, locale))`, which
 * also keeps the `formatNumber(…, locale)` call inside the screen where
 * `test_spanish_decimals.py` can see it — a separator decided inside this file
 * would be a separator that guard cannot check.
 */
export function fieldValue(
  submitted: Submitted | null | undefined,
  editing: unknown,
  key: string,
  fallback = '',
): string {
  const t = typed(submitted, key);
  // A list only reaches here from a checkbox group, and a group is not painted
  // with `value=`: `fieldCheckedIn` is its reader. The first one is answered
  // rather than the empty string so this can never silently blank a field.
  if (Array.isArray(t)) return t[0] ?? fallback;
  if (t !== undefined) return t as string;
  const s = stored(editing, key);
  if (s === undefined || s === null) return fallback;
  return String(s);
}

/**
 * Whether a checkbox comes back ticked.
 *
 * **An unticked checkbox is ABSENT from a submission** — `bool()` in
 * `lib/forms.ts` is literally `fd.get(key) != null` — so when there IS a
 * submission its presence is the whole answer and the row being edited is not
 * consulted at all. Falling back to the row here would tick a box somebody had
 * just unticked, on the screen that is telling them their save failed, and it
 * would do it silently: the form would then post the value they had explicitly
 * removed.
 */
export function fieldChecked(
  submitted: Submitted | null | undefined,
  editing: unknown,
  key: string,
  fallback = false,
): boolean {
  if (submitted) return Object.hasOwn(submitted, key);
  const s = stored(editing, key);
  if (s === undefined || s === null) return fallback;
  return Boolean(s);
}

/**
 * Whether ONE box of a checkbox GROUP comes back ticked — several inputs
 * sharing a `name`, each with its own `value` (`equipment_ids` on a shoot).
 *
 * The same rule as `fieldChecked` and for the same reason: when there is a
 * submission it is the only authority, because a box that was untied is absent
 * from the list and consulting what is stored would tie it again.
 */
export function fieldCheckedIn(
  submitted: Submitted | null | undefined,
  key: string,
  value: string,
  fallback = false,
): boolean {
  const t = typed(submitted, key);
  if (submitted) {
    if (t === undefined) return false;
    return Array.isArray(t) ? t.includes(value) : t === value;
  }
  return fallback;
}
