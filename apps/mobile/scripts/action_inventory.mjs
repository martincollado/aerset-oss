#!/usr/bin/env node
// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Inventory of the ACTION HIERARCHY of `apps/mobile` — the phone's mirror of
 * `scripts/action_inventory.py`, which does the same for `apps/web`.
 *
 * Written for wave 69m, from the owner's verdict: «los botones o acciones se
 * confunden muchas veces con el mismo texto: "cómo llegar", "editar en…" son
 * acciones que tendrían que ir más destacadas … hay que revisar absolutamente
 * todo». It is a TOOL for the next audit and not a one-off note: run it BEFORE
 * touching a screen and AFTER, and paste the two tables. Without the «before»
 * there is no way to claim anything improved.
 *
 *     node scripts/action_inventory.mjs            # the table
 *     node scripts/action_inventory.mjs --json     # machine-readable
 *     node scripts/action_inventory.mjs --flags    # only the flagged screens
 *     node scripts/action_inventory.mjs --probe    # the signals, fed their own defect
 *
 * No dependencies, on purpose: it has to run from a bare checkout, the way the
 * web's runs under `uv` with nothing installed.
 *
 * WHAT IT COUNTS, per SCREEN (a route file under `app/`, plus every module of
 * `src/` it mounts, resolved transitively through the `@/` import graph and
 * skipping the kit itself — `src/ui/*` is chrome shared by all 45 screens and
 * counting it once per screen would drown the table):
 *
 *     primary   `<StudioButton>` with no variant, or `variant="default"` — the
 *               filled action the screen exists for. DESIGN.md rule (a).
 *     outline   `variant="outline"` — the framed secondary. Rule (b).
 *     row       `variant="row"` — the quieter per-row action inside a list.
 *     danger    `variant="danger"` + `variant="rowDanger"` — destructive.
 *     quiet     `variant="quiet"` — text only. Reserved by rule (c) for
 *               cancel / discard / retire / «no» answers.
 *     bare      a `Pressable` or `TouchableOpacity` whose whole body is `Text`
 *               and which publishes no `accessibilityRole="button"` — an action
 *               wearing the clothes of prose, which is THE antipattern this
 *               wave exists to remove.
 *     prose     the SAME shape with the role on it. Wave 75's addition, and it
 *               came from a real miss: the assistant's conversation list made
 *               its titles tappable, so every row passed `bare` (the role is
 *               there, the screen reader is happy) while the screen still showed
 *               a list of sentences and no control at all. A role fixes the
 *               accessibility half of the antipattern and NOTHING of the half
 *               the owner complained about — «parece todo texto plano sin
 *               acciones» — so it gets its own column instead of being forgiven.
 *     textlink  a `<Link>` (expo-router) or a `<Text onPress=…>` used as a
 *               control — the same antipattern with a different spelling.
 *     quietOff  a `variant="quiet"` whose LABEL is outside the vocabulary rule
 *               (c) reserves that level for. Wave 75's second addition. See
 *               «The quiet level is a reservation» below.
 *
 * The kit components that MOUNT an action are counted at the level they draw
 * it, resolved from `src/ui/*` at read time rather than hard-coded, so this
 * script does not go stale the day `SectionHeader` changes level:
 * `<SectionHeader actionLabel=…>`, `<Notice actionLabel=…>` and
 * `<EmptyState actionLabel=…>` each add one to whatever variant their own
 * source passes to `StudioButton`.
 *
 * ## The quiet level is a RESERVATION, and this is what enforces it
 *
 * Rule (c) leaves the bare level to «cancelar, descartar, retirar y las
 * respuestas “no”». Wave 69m narrowed it by hand and wave 75 found that the
 * narrowing had already leaked once — a disclosure toggle on the replay screen
 * («Enlaces vivos · 3») wearing it — which is what a rule with no signal behind
 * it does over a few waves.
 *
 * The check is a STEM match against the leaf of the label's key, because copy
 * on a phone lives in `src/i18n` and never in the markup: `label={words.cancel}`
 * resolves to `cancel`, `label={copy.import.clear}` to `clear`. A ternary offers
 * two leaves and one of them in the vocabulary is enough — «Borrar» / «Borrando…»
 * is one act in two states.
 *
 * Its blind spot, written down: a stem is a SUBSTRING, so `feedback` would pass
 * on `back`. That is the direction to be wrong in. A false accusation is what
 * gets a guard silenced, and what would be silenced here is the control of a
 * rule the owner has now named twice.
 *
 * FLAGS (the two shapes DESIGN.md «Jerarquía de acciones» calls out):
 *
 *     MULTI-PRIMARY   more than one `primary` inside one section block. A
 *                     section block runs from a `<SectionHeader>` to the next
 *                     one; text before the first one is the screen's own block.
 *     NO-PRIMARY      a screen with actions and not one filled action. Not
 *                     always a defect — a pure index has nothing to press — so
 *                     it is a flag to LOOK at and never a failure.
 *     DELETE-UNGATED  a screen with a DANGER control that deletes and no
 *                     confirmation apparatus anywhere in it. Wave 80's addition;
 *                     see «A deletion that fires on the first press» below.
 *
 * ## A deletion that fires on the first press (wave 80)
 *
 * The web's twin grew a sixth signal in this wave — a danger control whose
 * handler calls `api.del()` with no second step around it — and this is the
 * phone's half of it (`borrado-dossier.md` §6.3, `CLAUDE.md` «El borrado,
 * medido»). **It is measured PER SCREEN and not per control, and that is a
 * decision with a reason rather than a shortcut**: on the web the destructive
 * form and its `Cancelar` sit inside one row, so the pair is a structural fact a
 * scanner can see; on a phone they do not. The photograph's «Sí, borrarla» opens
 * in a `<View>` of its OWN, underneath the picture, while the `Cancelar` that
 * replaced «Borrar» is in the strip above — which is the right design (the
 * second tap of somebody in a hurry must not land on the destructive button) and
 * makes «the cancel sibling» un-findable without guessing at character
 * distances. A guard that guesses is a guard that accuses a correct screen, and
 * an accusation on a correct screen is how a guard gets switched off.
 *
 * So what is measured is exactly what can be seen:
 *
 *   * a function of the file whose body calls `client.DELETE(` — found by
 *     matching braces from its declaration, so a nested call counts and a
 *     sibling function's does not;
 *   * plus, one hop, any `on…={…}` prop of that same file bound to one of them.
 *     Without this the assistant's list is invisible: its `rowDanger` button
 *     calls `onDelete(row.id)` and the screen binds `onDelete` to `remove`;
 *   * a `StudioButton` at `danger` or `rowDanger` whose `onPress` calls one of
 *     those names;
 *   * and the GATE: a setter matching `set…Confirm…` / `set…Withdraw…` called
 *     with something other than `null`/`false` (somebody asked for the step), or
 *     an `Alert.alert(` (the native confirmation — `DESIGN.md` argues against it
 *     and it IS a step; the argument about HOW belongs to the levels).
 *
 * Measured on the tree of wave 80: two screens reach a deleting call from a
 * danger control — `src/spots/SpotSheet.tsx` (three: the spot, its photograph,
 * its route) and `app/(app)/studio/asistente.tsx` (the conversation) — and both
 * are gated. Five more files delete and none of them does it from a danger
 * control, so the flag leaves them alone: `push.ts` and `share/api.ts` are
 * transports, `SessionProvider.tsx` revokes a credential, `cuenta.tsx` deletes
 * the whole account behind an `Alert.alert`, and `blocked.tsx` unblocks — which
 * is a deletion of a block and is reversible by blocking again.
 *
 * **Its blind spot, written down: per screen means a file with two deletions,
 * one of them confirmed, passes whole.** `SpotSheet.tsx` is exactly such a file
 * with three, so the flag proves that screen has a confirmation habit and not
 * that each of the three uses it. What catches the other half is the `danger`
 * column of the table beside a pair of eyes.
 *
 * BLIND SPOTS, written down because a guard that hides them is a guard nobody
 * trusts:
 *
 *   * this is a textual scanner, not a parser. A variant computed at runtime
 *     (`variant={x ? 'danger' : 'row'}`) is counted as UNRESOLVED and shows in
 *     its own column instead of being guessed;
 *   * copy is resolved nowhere — the phone's labels come from `src/i18n`, and
 *     unlike the web this script never needs the text, because on a phone
 *     every control is a component and the component says its own level;
 *   * a component mounted through a prop (`action={<StudioButton …>}`) is
 *     counted in the file where the JSX literal is, which is the right file
 *     here because `PageHeader` takes a node and not a label;
 *   * the import graph follows `@/…` only. A relative import inside `src/`
 *     is followed too; `node_modules` never is.
 */

import { readdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const SRC = join(ROOT, 'src');
const APP = join(ROOT, 'app');

const LEVELS = ['primary', 'outline', 'row', 'danger', 'quiet', 'unresolved'];
const EXTRA = ['bare', 'prose', 'textlink', 'quietOff'];
/**
 * `excused` is counted and never printed as a column: it is the number of
 * controls whose variant is computed AND excused by name below. It travels in
 * the footer of the table with its reason, because a number with no reason
 * beside it is an exception nobody can audit.
 */
const COUNTED = [...LEVELS, ...EXTRA, 'excused'];

/**
 * What rule (c) leaves the bare level to, as STEMS matched case-insensitively
 * against the leaf of a label's key.
 *
 * It may only ever GROW by a word that is genuinely a «no» answer, and every
 * entry here is one: nothing in this list goes anywhere, starts anything or
 * writes anything.
 */
const QUIET_VOCABULARY = [
  'cancel',
  'discard',
  'dismiss',
  'clear',
  'back',
  'later',
  'notnow',
  'close',
  'skip',
  'undo',
  'nothanks',
];

/**
 * Screens whose `quiet` labels are outside that vocabulary and are NOT defects,
 * one line each saying why.
 *
 * **It is EMPTY, and that is the finding of this wave rather than an omission.**
 * Wave 69m narrowed the level by hand and the app has exactly one place where
 * the narrowing had leaked since — a disclosure toggle on the replay screen —
 * which wave 75 moved up to `outline` instead of excusing. Nothing else in
 * forty-five screens needed a line here.
 *
 * MAY ONLY SHRINK, which for an empty list means it may only stay empty: a name
 * added here is a screen someone decided not to fix, and it has to be defended
 * in writing on the line beside it.
 */
const QUIET_EXCEPTIONS = new Set([]);

/**
 * Files whose `variant` is computed from something this scanner cannot read AND
 * where that is the POINT of the file, one line each saying why.
 *
 * It exists because wave 87 closed the `unresolved` column and had to decide, per
 * case, at WHICH level to close it. Three answers were possible and only one of
 * them is a lie:
 *
 *   1. teach the scanner the shape — a ternary between two literal levels, and
 *      the kit's own default — which is what `variantOf` and `kitLevels` now do;
 *   2. rewrite the screen so a regex is happy, which is the tail wagging the dog
 *      and was refused;
 *   3. write the file down HERE with the reason, which is this list.
 *
 * MAY ONLY SHRINK, like every other list in this file, and
 * `src/ui/action-hierarchy.test.ts` fails when one of these stops being needed —
 * a stale exception is how a list stops shrinking.
 */
const UNRESOLVED_EXCEPTIONS = new Map([
  [
    'app/dev/tokens.tsx',
    'the bench DRAWS the hierarchy: `variant={variant}` over a list of every level is the exhibit itself',
  ],
]);

/**
 * A setter that OPENS a confirmation: `setConfirmingPhoto(photo.id)`,
 * `setWithdrawing(true)`, `setConfirming(row.id)`. Closing one —`(null)`,
 * `(false)`— is not asking, which is why those are excluded: every deleting
 * handler in the app closes the gate on its way out, so accepting a close would
 * make the gate its own evidence.
 */
const OPENS_A_GATE = /\bset[A-Za-z_$]*(?:Confirm|Withdraw)[A-Za-z_$]*\(\s*(?!null\b|false\b)/;

/** The phone's other confirmation, the native one. See the header. */
const NATIVE_CONFIRM = /\bAlert\.alert\(/;

/** Files of the kit: chrome every screen mounts, counted in none of them. */
function isChrome(path) {
  return path.startsWith(join(SRC, 'ui'));
}

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === 'node_modules' || entry === '__snapshots__') continue;
      walk(full, out);
    } else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
}

/**
 * Strip block and line comments. Kept deliberately simple: the sources of this
 * app have no regex literals holding `//`, and the one risk that matters is a
 * doc comment naming a variant («was `.btn-line`»), which would otherwise be
 * counted as a control.
 */
function stripComments(src) {
  let out = '';
  let i = 0;
  let quote = null;
  while (i < src.length) {
    const c = src[i];
    const next = src[i + 1];
    if (quote) {
      if (c === '\\') {
        out += `${c}${next ?? ''}`;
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

/** The end of an opening tag, counting braces so `style={{…}}` does not end it. */
function endOfOpenTag(src, start) {
  let depth = 0;
  let quote = null;
  for (let i = start; i < src.length; i += 1) {
    const c = src[i];
    if (quote) {
      if (c === quote) quote = null;
      continue;
    }
    if (c === '"' || c === "'" || c === '`') {
      quote = c;
      continue;
    }
    if (c === '{') depth += 1;
    else if (c === '}') depth -= 1;
    else if (c === '>' && depth === 0) return i;
  }
  return -1;
}

/** Every `<Name …>` element in a source, with its attribute text and offset. */
function elements(src, name) {
  const found = [];
  const re = new RegExp(`<${name}(?=[\\s/>])`, 'g');
  let m = re.exec(src);
  while (m) {
    const end = endOfOpenTag(src, m.index);
    if (end > 0) {
      found.push({
        at: m.index,
        attrs: src.slice(m.index + name.length + 1, end).replace(/\/$/, ''),
        selfClosing: src[end - 1] === '/',
        openEnd: end,
      });
    }
    m = re.exec(src);
  }
  return found;
}

/**
 * Does this body mount a COMPONENT, i.e. something other than text?
 *
 * **`<Text>` had to be taken out of the test, and that is a BUG FIX and not a
 * refinement.** The check was `/<[A-Z]/` over the whole body — and `<Text` is a
 * capital T, so every text-only `Pressable` in the app answered «yes, it mounts
 * a component» and was forgiven. The `bare` column has therefore read 0 since
 * the day it was written, on an app the owner has now twice described as looking
 * like plain text. A guard that cannot accuse is worse than no guard: it is a
 * green tick beside the defect.
 *
 * The probe at the bottom of this file is what stops that coming back, and it is
 * why the probe now feeds each signal BOTH shapes — the defect and the
 * near-miss. The old one asserted the two halves that worked and never the one
 * that did not.
 */
function mountsAComponent(body) {
  return /<[A-Z]/.test(body.replace(/<\/?Text\b[^>]*>/g, ''));
}

/** The body of a non-self-closing element, by matching its closing tag. */
function bodyOf(src, name, el) {
  if (el.selfClosing) return '';
  let depth = 1;
  let i = el.openEnd + 1;
  const open = new RegExp(`<${name}(?=[\\s/>])`, 'g');
  const close = new RegExp(`</${name}>`, 'g');
  while (i < src.length) {
    open.lastIndex = i;
    close.lastIndex = i;
    const o = open.exec(src);
    const c = close.exec(src);
    if (!c) return src.slice(el.openEnd + 1);
    if (o && o.index < c.index) {
      depth += 1;
      i = o.index + 1;
      continue;
    }
    depth -= 1;
    if (depth === 0) return src.slice(el.openEnd + 1, c.index);
    i = c.index + 1;
  }
  return src.slice(el.openEnd + 1);
}

/**
 * The order in which two levels drawn by ONE control are resolved: the loudest
 * wins. Wave 87.
 *
 * A `variant={x ? 'outline' : 'row'}` is not a defect and never was — it is a
 * control that is framed when it is the chosen one and quiet when it is one of
 * ten rows, which is exactly what rule (b) asks for. What was wrong is that this
 * scanner called it UNRESOLVED and left four perfectly correct controls sitting
 * in a column that reads as «somebody has to look at these».
 *
 * It resolves to the LOUDEST of the two on purpose, and that is the conservative
 * direction: the flag this number feeds is MULTI-PRIMARY, so a ternary that can
 * be `default` has to count as a filled action — at the moment its condition is
 * true there really are two of them on the screen. Rounding the other way would
 * hide the only defect the resolution could reveal.
 *
 * `rowDanger` above `row` for the same reason: of the two things one control can
 * be, the one worth reporting is the destructive one.
 */
const VARIANT_LOUDNESS = ['default', 'danger', 'outline', 'rowDanger', 'row', 'quiet'];

/**
 * The two literal branches of `variant={cond ? 'a' : 'b'}`, or null.
 *
 * Both branches must be literals AND known variants. Anything else — a nested
 * ternary, a variable in one branch, a level this kit does not have — yields
 * null and stays UNRESOLVED, which is the direction to be wrong in: a scanner
 * that guesses at the shape of an expression is a scanner that reports a level
 * nobody wrote.
 */
function ternaryVariants(attrs) {
  const braced = attrs.match(/\bvariant=\{([^{}]*)\}/);
  if (!braced) return null;
  const t = braced[1].match(/\?\s*'([A-Za-z]+)'\s*:\s*'([A-Za-z]+)'\s*$/);
  if (!t) return null;
  if (!VARIANT_LOUDNESS.includes(t[1]) || !VARIANT_LOUDNESS.includes(t[2])) return null;
  return [t[1], t[2]];
}

function loudest(variants) {
  return [...variants].sort((a, b) => VARIANT_LOUDNESS.indexOf(a) - VARIANT_LOUDNESS.indexOf(b))[0];
}

function variantOf(attrs) {
  const literal = attrs.match(/\bvariant=(?:"([a-zA-Z]+)"|\{'([a-zA-Z]+)'\})/);
  if (literal) return literal[1] ?? literal[2];
  const branches = ternaryVariants(attrs);
  if (branches) return loudest(branches);
  if (/\bvariant=/.test(attrs)) return null; // computed
  return 'default';
}

/**
 * The LEAVES of a label expression: `{copy.share.revoke}` → `['revoke']`,
 * `{busy ? words.saving : words.save}` → `['saving', 'save']`, and a template
 * literal contributes every leaf it interpolates.
 *
 * A bare string literal (`label="Cancelar"`) yields nothing, so it falls to the
 * exception list rather than being matched against Spanish — the copy of this
 * product is not in the markup and a scanner that pretends otherwise is a
 * scanner that is right by accident.
 */
function labelLeaves(attrs) {
  const m = attrs.match(/\blabel=\{([\s\S]*)/);
  if (!m) return [];
  // From the opening brace to its match, counting depth.
  let depth = 1;
  let i = 0;
  const text = m[1];
  for (; i < text.length && depth > 0; i += 1) {
    if (text[i] === '{') depth += 1;
    else if (text[i] === '}') depth -= 1;
  }
  const expression = text.slice(0, Math.max(0, i - 1));
  const leaves = [];
  for (const hit of expression.matchAll(/\.([A-Za-z_$][\w$]*)/g)) leaves.push(hit[1]);
  return leaves;
}

/** Is this `quiet` button's label inside the vocabulary rule (c) reserves? */
function quietLabelIsReserved(attrs) {
  const leaves = labelLeaves(attrs);
  if (leaves.length === 0) return false;
  return leaves.some((leaf) => QUIET_VOCABULARY.some((stem) => leaf.toLowerCase().includes(stem)));
}

const LEVEL_OF = {
  default: 'primary',
  outline: 'outline',
  row: 'row',
  rowDanger: 'danger',
  danger: 'danger',
  quiet: 'quiet',
};

/**
 * The DEFAULT of a destructured prop, as written in the signature:
 * `actionVariant = 'outline'` → `outline`. Wave 87.
 *
 * A kit component that lets a screen override its level writes
 * `variant={actionVariant}`, which is a computed variant to a textual scanner —
 * and that is how ONE line of `EmptyState.tsx` made every mount of it anywhere
 * in the app `unresolved`, four of them on the table of wave 84. The level was
 * never missing: it is a literal in the signature, three lines above the JSX,
 * and it is the level the kit actually draws unless a screen says otherwise.
 * Reading it is reading the source, not guessing at it.
 */
function propDefault(src, name) {
  const m = src.match(new RegExp(`\\b${name}\\s*=\\s*'([A-Za-z]+)'`));
  return m ? m[1] : null;
}

/**
 * The level each kit component draws its action at, read from `src/ui` rather
 * than assumed, so the table follows the kit instead of describing a past one.
 */
function kitLevels() {
  const levels = {};
  for (const name of ['SectionHeader', 'Notice', 'EmptyState', 'PageHeader']) {
    let src;
    try {
      src = stripComments(readFileSync(join(SRC, 'ui', `${name}.tsx`), 'utf8'));
    } catch {
      continue;
    }
    const buttons = elements(src, 'StudioButton');
    if (buttons.length === 0) continue;
    let v = variantOf(buttons[0].attrs);
    if (v === null) {
      // `variant={actionVariant}`: the level is the prop's own default.
      const prop = buttons[0].attrs.match(/\bvariant=\{\s*([A-Za-z_$][\w$]*)\s*\}/);
      if (prop) v = propDefault(src, prop[1]);
    }
    levels[name] = LEVEL_OF[v ?? ''] ?? 'unresolved';
  }
  return levels;
}

function emptyCounts() {
  const c = {};
  for (const k of COUNTED) c[k] = 0;
  c.flags = [];
  return c;
}

/** Section blocks: from one `<SectionHeader>` to the next. */
function sectionBlocks(src) {
  const marks = elements(src, 'SectionHeader').map((e) => e.at);
  const bounds = [0, ...marks, src.length];
  const blocks = [];
  for (let i = 0; i < bounds.length - 1; i += 1) {
    if (bounds[i] === bounds[i + 1]) continue;
    blocks.push(src.slice(bounds[i], bounds[i + 1]));
  }
  return blocks;
}

const KIT = kitLevels();

function countFile(path) {
  const counts = emptyCounts();
  const src = stripComments(readFileSync(path, 'utf8'));

  const excused = UNRESOLVED_EXCEPTIONS.has(relative(ROOT, path));

  for (const el of elements(src, 'StudioButton')) {
    const v = variantOf(el.attrs);
    // An excused file's computed variants leave the `unresolved` column and are
    // counted apart, with the reason printed under the table. They are not
    // counted at a LEVEL either: nobody knows which one, and inventing one to
    // make a column add up is the lie this list exists to avoid.
    if (v === null && excused) counts.excused += 1;
    else counts[v === null ? 'unresolved' : (LEVEL_OF[v] ?? 'unresolved')] += 1;
    if (
      v === 'quiet' &&
      !quietLabelIsReserved(el.attrs) &&
      !QUIET_EXCEPTIONS.has(relative(ROOT, path))
    )
      counts.quietOff += 1;
  }

  for (const [name, level] of Object.entries(KIT)) {
    for (const el of elements(src, name)) {
      if (/\bactionLabel=/.test(el.attrs)) {
        const own = el.attrs.match(/\bactionVariant="([a-zA-Z]+)"/);
        counts[own ? (LEVEL_OF[own[1]] ?? 'unresolved') : level] += 1;
      }
    }
  }

  // A `Pressable` whose whole body is text. Without a role it is `bare` — prose
  // to the eye AND to a screen reader; with one it is `prose` — fixed for the
  // screen reader and still invisible to the person looking at the screen.
  for (const name of ['Pressable', 'TouchableOpacity']) {
    for (const el of elements(src, name)) {
      const body = bodyOf(src, name, el);
      const hasText = /<Text[\s>]/.test(body);
      const hasRole = /accessibilityRole=\{?['"]button/.test(el.attrs);
      if (!hasText || mountsAComponent(body)) continue;
      counts[hasRole ? 'prose' : 'bare'] += 1;
    }
  }

  // `<Link>` used as prose, and `<Text onPress=…>`.
  for (const el of elements(src, 'Link')) {
    if (!/asChild/.test(el.attrs)) counts.textlink += 1;
  }
  for (const el of elements(src, 'Text')) {
    if (/\bonPress=/.test(el.attrs)) counts.textlink += 1;
  }

  return counts;
}

/**
 * The names of this file that DELETE: a function whose body reaches
 * `client.DELETE(`, plus any `on…` prop the same file binds to one of them.
 *
 * The body is taken by matching braces from the declaration, so a call nested
 * inside an `act(…)` callback counts and the next function's does not. A
 * declaration this cannot resolve simply yields no name, which accuses nothing —
 * the direction to be wrong in.
 */
function deletingNames(src) {
  const names = new Set();
  const decl =
    /(?:async\s+function\s+([A-Za-z_$][\w$]*)\s*\(|const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:useCallback\(\s*)?(?:async\s*)?\()/g;
  let m = decl.exec(src);
  while (m) {
    const name = m[1] ?? m[2];
    const brace = src.indexOf('{', decl.lastIndex - 1);
    if (brace >= 0) {
      let depth = 0;
      let end = src.length;
      for (let i = brace; i < src.length; i += 1) {
        if (src[i] === '{') depth += 1;
        else if (src[i] === '}') {
          depth -= 1;
          if (depth === 0) {
            end = i;
            break;
          }
        }
      }
      if (/\.DELETE\(/.test(src.slice(brace, end))) names.add(name);
    }
    m = decl.exec(src);
  }
  // One hop through the props, WITHIN the same file: the assistant's list draws
  // the button and the screen above it says what the button does.
  for (const hit of src.matchAll(/\b(on[A-Z][\w$]*)=\{([^}]*)\}/g)) {
    const calls = [...hit[2].matchAll(/([A-Za-z_$][\w$]*)\s*\(/g)].map((c) => c[1]);
    if (calls.some((c) => names.has(c))) names.add(hit[1]);
  }
  return names;
}

/** Does a danger control of this file delete with nobody having been asked? */
function deletesUngated(src) {
  const deleting = deletingNames(src);
  if (deleting.size === 0) return false;
  const fires = elements(src, 'StudioButton').some((el) => {
    const v = variantOf(el.attrs);
    if (v !== 'danger' && v !== 'rowDanger') return false;
    return [...el.attrs.matchAll(/([A-Za-z_$][\w$]*)\s*\(/g)].some((c) => deleting.has(c[1]));
  });
  if (!fires) return false;
  return !(OPENS_A_GATE.test(src) || NATIVE_CONFIRM.test(src));
}

function flagsFor(path) {
  const flags = [];
  const src = stripComments(readFileSync(path, 'utf8'));
  for (const block of sectionBlocks(src)) {
    let primaries = 0;
    for (const el of elements(block, 'StudioButton')) {
      if (variantOf(el.attrs) === 'default') primaries += 1;
    }
    for (const [name, level] of Object.entries(KIT)) {
      if (level !== 'primary') continue;
      for (const el of elements(block, name)) {
        if (/\bactionLabel=/.test(el.attrs)) primaries += 1;
      }
    }
    if (primaries > 1) flags.push(`MULTI-PRIMARY(${primaries})`);
  }
  if (deletesUngated(src)) flags.push('DELETE-UNGATED');
  return flags;
}

/** `@/x/y` and `./y` → an absolute path inside `src`, or null. */
function resolveImport(spec, from) {
  let base;
  if (spec.startsWith('@/')) base = join(SRC, spec.slice(2));
  else if (spec.startsWith('.')) base = resolve(dirname(from), spec);
  else return null;
  for (const cand of [
    `${base}.tsx`,
    `${base}.ts`,
    join(base, 'index.tsx'),
    join(base, 'index.ts'),
  ]) {
    try {
      if (statSync(cand).isFile()) return cand;
    } catch {
      /* not this one */
    }
  }
  return null;
}

function importsOf(path) {
  const src = readFileSync(path, 'utf8');
  const out = [];
  const re = /from\s+['"]([^'"]+)['"]/g;
  let m = re.exec(src);
  while (m) {
    const r = resolveImport(m[1], path);
    if (r) out.push(r);
    m = re.exec(src);
  }
  return out;
}

/** The screen plus the modules it mounts, kit excluded, depth-limited. */
function graph(entry, limit = 6) {
  const seen = new Set([entry]);
  let frontier = [entry];
  for (let d = 0; d < limit && frontier.length; d += 1) {
    const next = [];
    for (const f of frontier) {
      for (const dep of importsOf(f)) {
        if (seen.has(dep) || isChrome(dep)) continue;
        seen.add(dep);
        next.push(dep);
      }
    }
    frontier = next;
  }
  return [...seen];
}

function inventory() {
  const screens = walk(APP).filter((p) => !/_layout\.tsx$/.test(p));
  const rows = new Map();
  for (const screen of screens) {
    const total = emptyCounts();
    const flags = new Set();
    for (const file of graph(screen)) {
      const c = countFile(file);
      for (const k of COUNTED) total[k] += c[k];
      for (const f of flagsFor(file)) flags.add(f);
    }
    // NO-PRIMARY is a property of the SCREEN and never of one of its files: a
    // detail pane with the fill in it and a header component beside it are one
    // screen, and flagging the header would be flagging the composition.
    const acted =
      LEVELS.reduce((n, k) => n + total[k], 0) + total.bare + total.prose + total.textlink;
    if (total.primary === 0 && acted > 0) flags.add('NO-PRIMARY');
    total.flags = [...flags];
    rows.set(relative(ROOT, screen), total);
  }
  return rows;
}

function table(rows, onlyFlagged) {
  const head = [
    'screen',
    'prim',
    'outl',
    'row',
    'dngr',
    'quiet',
    'q!',
    'bare',
    'prose',
    'link',
    'flags',
  ];
  const body = [];
  const sum = emptyCounts();
  for (const [name, c] of rows) {
    for (const k of COUNTED) sum[k] += c[k];
    if (onlyFlagged && c.flags.length === 0) continue;
    const total = LEVELS.reduce((n, k) => n + c[k], 0) + c.bare + c.prose + c.textlink;
    if (total === 0 && !onlyFlagged) continue;
    body.push([
      name,
      String(c.primary),
      String(c.outline),
      String(c.row),
      String(c.danger),
      String(c.quiet),
      String(c.quietOff),
      String(c.bare),
      String(c.prose),
      String(c.textlink),
      c.flags.join(' '),
    ]);
  }
  body.push([
    'TOTAL',
    String(sum.primary),
    String(sum.outline),
    String(sum.row),
    String(sum.danger),
    String(sum.quiet),
    String(sum.quietOff),
    String(sum.bare),
    String(sum.prose),
    String(sum.textlink),
    sum.unresolved ? `${sum.unresolved} unresolved` : '',
  ]);
  const widths = head.map((h, i) => Math.max(h.length, ...body.map((r) => r[i].length)));
  const line = (cells) =>
    cells
      .map((c, i) => c.padEnd(widths[i]))
      .join('  ')
      .trimEnd();
  const out = [line(head), line(widths.map((w) => '-'.repeat(w))), ...body.map(line)];
  // The excused computed variants, with their reason. A number with no reason
  // beside it is an exception nobody can audit, so the footer carries both.
  if (sum.excused > 0) {
    out.push('', `excused (variant computed on purpose): ${sum.excused}`);
    for (const [file, why] of UNRESOLVED_EXCEPTIONS) out.push(`  ${file}  —  ${why}`);
  }
  return out.join('\n');
}

/**
 * THE PROBE — «a guard that has never gone red is a guard nobody knows is wired
 * up», which is the sentence `src/ui/action-hierarchy.test.ts` already carries.
 *
 * Each case is the exact defect shape fed to the exact scanner that has to catch
 * it, plus the near-miss it must NOT catch. It exits non-zero on the first
 * signal that has stopped firing, so it can be run in a pipeline the way the
 * suite is.
 */
function probe() {
  const cases = [
    [
      'a quiet button whose label is not a «no» answer',
      () => !quietLabelIsReserved('label={copy.share.listHeading} variant="quiet"'),
    ],
    [
      'and forgives the ones that are, through the leaf of the key',
      () =>
        quietLabelIsReserved('label={words.cancel} variant="quiet"') &&
        quietLabelIsReserved('label={words.takeoffClear} variant="quiet"') &&
        quietLabelIsReserved('label={session.copy.common.back} variant="quiet"'),
    ],
    [
      'a ternary with one reserved leaf, which is one act in two states',
      () => quietLabelIsReserved('label={busy ? words.clearing : words.clear} variant="quiet"'),
    ],
    [
      'a template literal, reading every leaf it interpolates',
      () =>
        // biome-ignore lint/suspicious/noTemplateCurlyInString: this IS the source text a screen writes.
        labelLeaves('label={`${copy.share.listHeading} · ${live.length}`}').includes('listHeading'),
    ],
    [
      'a bare string literal resolves to NOTHING and falls to the exception list',
      () => labelLeaves('label="Cancelar"').length === 0,
    ],
    [
      'a ternary between two LITERAL levels resolves, loudest first',
      () =>
        variantOf(`label={x} variant={option === kind ? 'outline' : 'row'}`) === 'outline' &&
        variantOf(`label={x} variant={chosen ? 'row' : 'outline'}`) === 'outline',
    ],
    [
      'and it resolves to the FILLED one when a branch is primary — the MULTI-PRIMARY direction',
      () => variantOf(`label={x} variant={first ? 'default' : 'outline'}`) === 'default',
    ],
    [
      'of two row-sized levels the DESTRUCTIVE one is what gets reported',
      () => LEVEL_OF[variantOf(`label={x} variant={armed ? 'rowDanger' : 'row'}`)] === 'danger',
    ],
    [
      'a ternary this scanner cannot READ stays unresolved — it never guesses',
      () =>
        variantOf('label={x} variant={cond ? a : b}') === null &&
        variantOf(`label={x} variant={cond ? 'outline' : fallback}`) === null &&
        variantOf(`label={x} variant={cond ? 'outline' : 'inventado'}`) === null,
    ],
    [
      'a plain literal and a plain computed variant are untouched by any of that',
      () =>
        variantOf('label={x} variant="quiet"') === 'quiet' &&
        variantOf("label={x} variant={'row'}") === 'row' &&
        variantOf('label={x} variant={variant}') === null &&
        variantOf('label={x} onPress={f}') === 'default',
    ],
    [
      'a kit component resolves through the DEFAULT of its own prop',
      () =>
        propDefault(
          "function EmptyState({ actionLabel, actionVariant = 'outline' }) {",
          'actionVariant',
        ) === 'outline' && propDefault('function X({ actionVariant }) {', 'actionVariant') === null,
    ],
    [
      'and that is the level `EmptyState` draws today, so its mounts are not unresolved',
      () => KIT.EmptyState === 'outline',
    ],
    [
      'a text-only Pressable with a role is `prose`, not forgiven',
      () => {
        const src =
          '<Pressable accessibilityRole="button" onPress={f}><Text>{t}</Text></Pressable>';
        return classify(src).prose === 1;
      },
    ],
    [
      'and without the role it is still `bare`',
      () => classify('<Pressable onPress={f}><Text>{t}</Text></Pressable>').bare === 1,
    ],
    [
      'a Pressable mounting a COMPONENT is neither — it is a band, a card, a tick',
      () => {
        const src =
          '<Pressable accessibilityRole="button" onPress={f}><Notice title={t} /></Pressable>';
        const c = classify(src);
        return c.bare === 0 && c.prose === 0;
      },
    ],
    ['a danger control that deletes with nobody asked', () => deletesUngated(UNGATED_DELETE)],
    [
      'and forgives the same screen once a gate is opened for it',
      () => !deletesUngated(UNGATED_DELETE.replace('/* gate */', 'setConfirming(row.id);')),
    ],
    [
      'a native Alert is a step too — the argument about HOW is the levels\u2019',
      () => !deletesUngated(UNGATED_DELETE.replace('/* gate */', "Alert.alert('¿Seguro?');")),
    ],
    [
      'CLOSING a gate is not asking: every deleting handler closes one on its way out',
      () => deletesUngated(UNGATED_DELETE.replace('/* gate */', 'setConfirming(null);')),
    ],
    [
      'a danger control that does not delete is left alone',
      () =>
        !deletesUngated(
          UNGATED_DELETE.replace(
            'onPress={() => void wipe(row.id)}',
            'onPress={() => save(row.id)}',
          ),
        ),
    ],
    [
      'the prop hop: the list draws the button and the screen says what it does',
      () => deletesUngated(UNGATED_DELETE_THROUGH_A_PROP),
    ],
  ];
  let red = 0;
  for (const [what, fires] of cases) {
    const ok = fires();
    if (!ok) red += 1;
    console.log(`${ok ? 'fires ' : 'SILENT'}  ${what}`);
  }
  if (red > 0) {
    console.error(`\n${red} signal(s) no longer fire. A guard that cannot go red is not a guard.`);
    process.exitCode = 1;
  }
}

/**
 * The probes of the deletion signal. `/* gate *\/` is where a confirmation goes,
 * so the same source serves the defect and every forgiveness.
 */
const UNGATED_DELETE = `
async function wipe(id) {
  /* gate */
  await client.DELETE('/v1/things/{id}', { params: { path: { id } } });
}
const view = (
  <View>
    <StudioButton label={words.remove} variant="rowDanger" onPress={() => void wipe(row.id)} />
  </View>
);
`;

const UNGATED_DELETE_THROUGH_A_PROP = `
async function wipe(id) {
  await client.DELETE('/v1/things/{id}', { params: { path: { id } } });
}
const screen = <List onDelete={(id) => void wipe(id)} />;
function List({ onDelete }) {
  return (
    <View>
      <StudioButton label={words.remove} variant="rowDanger" onPress={() => onDelete(row.id)} />
    </View>
  );
}
`;

/** The bare/prose halves of `countFile`, over a source given as a STRING. */
function classify(source) {
  const counts = { bare: 0, prose: 0 };
  const src = stripComments(source);
  for (const name of ['Pressable', 'TouchableOpacity']) {
    for (const el of elements(src, name)) {
      const body = bodyOf(src, name, el);
      if (mountsAComponent(body) || !/<Text[\s>]/.test(body)) continue;
      counts[/accessibilityRole=\{?['"]button/.test(el.attrs) ? 'prose' : 'bare'] += 1;
    }
  }
  return counts;
}

const args = process.argv.slice(2);
if (args.includes('--probe')) {
  probe();
  process.exit(process.exitCode ?? 0);
}
const rows = inventory();
if (args.includes('--json')) {
  console.log(JSON.stringify(Object.fromEntries(rows), null, 2));
} else {
  console.log(table(rows, args.includes('--flags')));
}
