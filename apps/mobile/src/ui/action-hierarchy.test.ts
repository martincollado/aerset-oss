// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The guard of the ACTION HIERARCHY, read off the sources.
 *
 * `DESIGN.md` «Jerarquía de acciones» is a rule about COMPOSITION, and the only
 * thing that can hold a rule about composition across forty-five screens is
 * something that reads all forty-five. `scripts/action_inventory.mjs` counts;
 * this fails.
 *
 * It is deliberately TEXTUAL and deliberately CONSERVATIVE, for the reason the
 * web's own `--check` gives in its header: a list of false accusations is a list
 * somebody ends up silencing, and what would be silenced here is the control of
 * a rule the owner has marked as running through everything. So it accuses three
 * shapes and no more, and every one of them is a mechanical fact about a source
 * file rather than a judgement about a screen:
 *
 *   1. **a glyph inside a catalogue string.** `es.ts` used to carry «Cómo llegar
 *      ↗», which a screen reader spells out at the end of the button. Rule (f):
 *      the glyph is `StudioButton`'s `glyph`, and the caps are `textTransform`.
 *   2. **an action that GOES somewhere wearing the quiet level.** A
 *      `StudioButton` with a `glyph` of `go`, `out` or `down` and
 *      `variant="quiet"` is exactly the defect this wave exists to remove: the
 *      weakest level on the thing that has to stand out most. `back` is not
 *      accused — a way back is a «no» answer and the quiet level is where rule
 *      (c) puts it.
 *   3. **more than one filled action inside one section block.** A block runs
 *      from a `<SectionHeader>` to the next; whatever comes before the first one
 *      is the screen's own. Rule (a).
 *   4. **a `Pressable` whose whole body is `Text`.** An action wearing the
 *      clothes of prose. With no button role on it, it is invisible to a screen
 *      reader as well; with one, only to the person looking at the screen — so
 *      wave 75 split it in two and accuses both, because a role fixes exactly
 *      half of what the owner complained about.
 *   5. **a `quiet` whose label is not a «no» answer.** Rule (c) reserves the
 *      bare level for «cancelar, descartar, retirar y las respuestas “no”», and
 *      until wave 75 nothing checked it: a disclosure toggle on the replay
 *      screen had already leaked into it.
 *
 * ## The bug wave 75 found in signal 4, which is the reason it now has a probe
 *
 * The check was `/<[A-Z]/` over the body, to mean «this mounts a component and
 * is therefore not prose» — and `<Text` IS a capital T, so every text-only
 * `Pressable` in the app was forgiven and the signal had never accused anything
 * since the day it was written. Its probe did not catch that: it asserted the
 * two halves that worked (no role, body has text) and never the one that did
 * not. Every probe in this file now feeds its signal BOTH the defect AND the
 * near-miss it must let through, which is the only shape that can tell «green
 * because there is nothing» from «green because it cannot see».
 *
 * ## What it does NOT accuse, on purpose
 *
 * A framed action with no glyph. Half of the framed ones on a phone go nowhere
 * — a retry, a disclosure, «marcar todo como leído» — and demanding a glyph
 * would demand a lie about a destination.
 *
 * ## The exceptions, and the rule about the list
 *
 * `MULTI_PRIMARY_EXCEPTIONS` and `PROSE_EXCEPTIONS` may only ever SHRINK. Every entry names a file
 * whose two filled actions are drawn in branches that cannot both be on screen
 * — «abrir el formulario» and «enviarlo», «empezar» and «reanudar» — which a
 * textual scanner cannot see and a person can. An entry that stops being true
 * is a test that goes red, because the guard also checks that each exception is
 * still needed: a stale exception is how a list stops shrinking.
 */

import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';

const ROOT = join(__dirname, '..', '..');
const APP = join(ROOT, 'app');
const SRC = join(ROOT, 'src');

/**
 * Files whose two filled actions live in branches that cannot both be drawn.
 *
 * MAY ONLY SHRINK. Each line says WHY, and the last test in this file fails if
 * one of them stops being needed.
 */
const MULTI_PRIMARY_EXCEPTIONS: Readonly<Record<string, string>> = {
  // «Escribirnos» opens the composer and «Enviar» sends it: `writing` decides,
  // and only one of the two is ever mounted.
  'app/(app)/studio/soporte.tsx': 'the composer opens where the button that opened it was',
  // «Registrar una incidencia» opens the form and «Enviar» submits it, on
  // `formOpen`.
  'app/(app)/studio/equipo/[id].tsx': 'the report form replaces the button that opens it',
  // «Empezar» and «Reanudar» are the same act in two states of one walk
  // (`!walk` against `paused`), and «Subir» is the next section.
  'app/(app)/studio/spots/[slug]/grabar.tsx': 'start and resume are two states of one walk',
  // The thread's composer and the conversation list's «Nueva conversación» are
  // two VIEWS of one screen, chosen by `view`.
  'app/(app)/studio/asistente.tsx': 'the thread and the list are two views of one screen',
  // The bench exists to draw every level at once. It is the one file where two
  // filled buttons side by side is the point.
  'app/dev/tokens.tsx': 'the bench draws the whole hierarchy on purpose',
};

/**
 * Text-only pressables that are NOT an action written as prose.
 *
 * MAY ONLY SHRINK, and the last test of this file fails when one stops being
 * needed. Each entry names the FILE and says what the control actually is.
 */
const PROSE_EXCEPTIONS: Readonly<Record<string, string>> = {
  // `TermChip` and the assistant's tappable conversation title. The chip is a
  // CHOICE (a pill with its own frame, its own `accessibilityState.selected` and
  // the `×`/`·` glyph `TabBar` uses for the active tab), not an action; the
  // title is a bonus target sitting above an explicit «Abrir la conversación →»
  // that says out loud what the row does.
  'src/spots/form/SpotForm.tsx':
    'a chip is a choice, with its own frame and its own selected state',
  'app/(app)/studio/asistente.tsx': 'the title is a second target over an explicit row action',
};

/**
 * What rule (c) leaves the bare level to, as STEMS matched against the LEAF of a
 * label's key — the copy of this app lives in `src/i18n` and never in the
 * markup, so `label={words.cancel}` is what a scanner gets and `cancel` is what
 * it can resolve.
 *
 * The same list, for the same reason, is in `scripts/action_inventory.mjs`, and
 * the last test of this file crosses the two so they cannot drift.
 *
 * Its blind spot, written down: a stem is a SUBSTRING, so `feedback` would pass
 * on `back`. That is the direction to be wrong in — a guard that accuses falsely
 * is a guard somebody silences, and what would be silenced here is the control
 * of a rule the owner has now named twice.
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

/** Sources that are not screens: the kit itself, and the tests. */
function sources(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === 'node_modules') continue;
      out.push(...sources(full));
    } else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
}

const SCREENS = [...sources(APP), ...sources(SRC)].filter(
  (path) => !path.startsWith(join(SRC, 'ui')),
);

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

/** The end of an opening tag, counting braces so `style={{…}}` does not end it. */
function endOfOpenTag(src: string, start: number): number {
  let depth = 0;
  let quote: string | null = null;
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
  return src.length - 1;
}

type Element = { at: number; attrs: string; selfClosing: boolean; openEnd: number };

function elements(src: string, name: string): Element[] {
  const found: Element[] = [];
  const re = new RegExp(`<${name}(?=[\\s/>])`, 'g');
  let m = re.exec(src);
  while (m) {
    const end = endOfOpenTag(src, m.index);
    found.push({
      at: m.index,
      attrs: src.slice(m.index + name.length + 1, end).replace(/\/$/, ''),
      selfClosing: src[end - 1] === '/',
      openEnd: end,
    });
    m = re.exec(src);
  }
  return found;
}

function bodyOf(src: string, name: string, el: Element): string {
  if (el.selfClosing) return '';
  const close = src.indexOf(`</${name}>`, el.openEnd);
  return close === -1 ? '' : src.slice(el.openEnd + 1, close);
}

function rel(path: string): string {
  return relative(ROOT, path);
}

/**
 * Does this body mount a COMPONENT, i.e. anything that is not text?
 *
 * `<Text>` is deliberately taken OUT of the test, and that is the bug fix this
 * file's header describes: `/<[A-Z]/` over the whole body matches `<Text`, so
 * the signal it feeds forgave every text-only pressable in the app.
 */
function mountsAComponent(body: string): boolean {
  return /<[A-Z]/.test(body.replace(/<\/?Text\b[^>]*>/g, ''));
}

/** Every text-only pressable of a source, with the role it does or does not carry. */
function textOnlyPressables(src: string): { roled: boolean }[] {
  const found: { roled: boolean }[] = [];
  for (const tag of ['Pressable', 'TouchableOpacity']) {
    for (const el of elements(src, tag)) {
      const body = bodyOf(src, tag, el);
      if (!/<Text[\s>]/.test(body) || mountsAComponent(body)) continue;
      found.push({ roled: /accessibilityRole=\{?['"]button/.test(el.attrs) });
    }
  }
  return found;
}

/**
 * The LEAVES of a label expression: `{copy.share.revoke}` → `['revoke']`,
 * `{busy ? words.saving : words.save}` → both. A bare string literal yields
 * nothing, so it is accused rather than matched against Spanish — the copy is
 * not in the markup and a scanner that pretends otherwise is right by accident.
 */
function labelLeaves(attrs: string): string[] {
  const m = attrs.match(/\blabel=\{([\s\S]*)/);
  if (!m?.[1]) return [];
  let depth = 1;
  let i = 0;
  for (; i < m[1].length && depth > 0; i += 1) {
    if (m[1][i] === '{') depth += 1;
    else if (m[1][i] === '}') depth -= 1;
  }
  return [...m[1].slice(0, Math.max(0, i - 1)).matchAll(/\.([A-Za-z_$][\w$]*)/g)].map((h) =>
    String(h[1]),
  );
}

/** Is this `quiet` button's label inside the vocabulary rule (c) reserves? */
function quietLabelIsReserved(attrs: string): boolean {
  const leaves = labelLeaves(attrs);
  if (leaves.length === 0) return false;
  return leaves.some((leaf) => QUIET_VOCABULARY.some((stem) => leaf.toLowerCase().includes(stem)));
}

/** The files whose text-only pressables are not excused. */
function proseOffenders(): string[] {
  const out: string[] = [];
  for (const path of SCREENS) {
    const src = stripComments(readFileSync(path, 'utf8'));
    if (textOnlyPressables(src).length > 0) out.push(rel(path));
  }
  return [...new Set(out)];
}

describe('the glyph never lives in the catalogue', () => {
  // Rule (f). A `↗` inside `es.ts` travels to the screen reader, which
  // pronounces it at the end of every button. The catalogue holds SENTENCES.
  it.each(['es', 'en'])('keeps «→ ↗ ↓ ←» out of every %s label', (locale) => {
    const src = readFileSync(join(SRC, 'i18n', `${locale}.ts`), 'utf8');
    const guilty: string[] = [];
    for (const [index, line] of src.split('\n').entries()) {
      // Only a LABEL, i.e. a `key: '…'` line: a glyph inside a paragraph is a
      // path somebody reads («Ajustes → Enlazar la app») and is not a control.
      const m = line.match(/^\s*[A-Za-z0-9_'"[\]. ]+:\s*'([^']*)',?\s*$/);
      if (!m?.[1]) continue;
      const text = m[1];
      if (!/[→↗↓←⤓]/.test(text)) continue;
      // A glyph in the MIDDLE of a string is a path somebody reads — «Ajustes →
      // Enlazar la app», the route through the studio's own menus — and a path
      // is prose. A glyph at either END is a control wearing its destination,
      // which is the thing that has to be markup. It is the same frontier
      // `DESIGN.md` draws between a CITATION and an ACTION: the citation is
      // inside a sentence, the action stands alone.
      if (!/^[→↗↓←⤓]|[→↗↓←⤓]$/.test(text.trim())) continue;
      guilty.push(`${locale}.ts:${index + 1}  ${text}`);
    }
    expect(guilty).toEqual([]);
  });
});

describe('an action that goes somewhere is never the quiet level', () => {
  // Rule (b) against rule (c). `back` is left out: a way back is a «no» answer.
  it('finds no `quiet` button wearing `go`, `out` or `down`', () => {
    const guilty: string[] = [];
    for (const path of SCREENS) {
      const src = stripComments(readFileSync(path, 'utf8'));
      for (const el of elements(src, 'StudioButton')) {
        const attrs = el.attrs.replace(/\s+/g, ' ');
        const glyph = attrs.match(/glyph="(go|out|down)"/);
        if (!glyph) continue;
        if (/variant="quiet"/.test(attrs)) {
          guilty.push(`${rel(path)}  glyph=${glyph[1]} on variant="quiet"`);
        }
      }
    }
    expect(guilty).toEqual([]);
  });
});

/** The filled actions of one file, counted per section block. */
function primariesPerBlock(src: string): number[] {
  const marks = elements(src, 'SectionHeader').map((e) => e.at);
  const bounds = [0, ...marks, src.length];
  const counts: number[] = [];
  for (let i = 0; i < bounds.length - 1; i += 1) {
    const block = src.slice(bounds[i], bounds[i + 1]);
    let filled = 0;
    for (const el of elements(block, 'StudioButton')) {
      const attrs = el.attrs.replace(/\s+/g, ' ');
      if (!/variant=/.test(attrs) || /variant="default"/.test(attrs)) filled += 1;
    }
    counts.push(filled);
  }
  return counts;
}

function offenders(): string[] {
  const out: string[] = [];
  for (const path of SCREENS) {
    const src = stripComments(readFileSync(path, 'utf8'));
    const worst = Math.max(0, ...primariesPerBlock(src));
    if (worst > 1) out.push(rel(path));
  }
  return out;
}

describe('one filled action per section', () => {
  // Rule (a). «Dos rellenos uno al lado del otro es una pantalla que no ha
  // decidido», and the exceptions are the screens where the two are drawn in
  // branches that cannot both be mounted.
  it('finds no unexcused section with two of them', () => {
    expect(offenders().filter((p) => !(p in MULTI_PRIMARY_EXCEPTIONS))).toEqual([]);
  });

  it('keeps the list of exceptions HONEST: every one is still needed', () => {
    // The half that makes a list that may only shrink actually shrink. An
    // exception nobody removed after fixing the screen is how a guard rots.
    const still = new Set(offenders());
    const stale = Object.keys(MULTI_PRIMARY_EXCEPTIONS).filter((p) => !still.has(p));
    expect(stale).toEqual([]);
  });
});

describe('a control is never a bare word', () => {
  // The antipattern in its rawest form: a `Pressable` whose whole body is text,
  // so it looks like the prose around it. Without a role it is also invisible to
  // a screen reader; with one it is invisible only to the person looking — which
  // is the half the owner complained about, so both are accused.
  it('finds no text-only pressable that is not excused', () => {
    expect(proseOffenders().filter((p) => !(p in PROSE_EXCEPTIONS))).toEqual([]);
  });

  it('finds no text-only pressable WITHOUT a role, excused or not', () => {
    // The unroled half takes no exceptions at all: whatever the control is, a
    // target the platform cannot announce is a defect on its own.
    const guilty: string[] = [];
    for (const path of SCREENS) {
      const src = stripComments(readFileSync(path, 'utf8'));
      if (textOnlyPressables(src).some((p) => !p.roled)) guilty.push(rel(path));
    }
    expect(guilty).toEqual([]);
  });

  it('keeps PROSE_EXCEPTIONS honest: every one is still needed', () => {
    const still = new Set(proseOffenders());
    expect(Object.keys(PROSE_EXCEPTIONS).filter((p) => !still.has(p))).toEqual([]);
  });
});

describe('the quiet level is a RESERVATION', () => {
  // Rule (c). It is the one level wave 75 did not repaint, and the only reason
  // it can stay bare is that nothing which DOES something is allowed to wear it.
  it('finds no `quiet` whose label is not a «no» answer', () => {
    const guilty: string[] = [];
    for (const path of SCREENS) {
      const src = stripComments(readFileSync(path, 'utf8'));
      for (const el of elements(src, 'StudioButton')) {
        const attrs = el.attrs.replace(/\s+/g, ' ');
        if (!/variant="quiet"/.test(attrs)) continue;
        if (!quietLabelIsReserved(attrs)) guilty.push(`${rel(path)}  ${attrs.slice(0, 80)}`);
      }
    }
    expect(guilty).toEqual([]);
  });

  it('holds the same vocabulary as the inventory, so the two cannot drift', () => {
    // `scripts/action_inventory.mjs` COUNTS this and this FAILS on it. Two lists
    // of the same words in two files is one list that quietly becomes two.
    const script = readFileSync(join(ROOT, 'scripts', 'action_inventory.mjs'), 'utf8');
    const block = script.match(/const QUIET_VOCABULARY = \[([^\]]*)\]/);
    expect(block).not.toBeNull();
    const theirs = [...String((block as RegExpMatchArray)[1]).matchAll(/'([a-z]+)'/g)].map((m) =>
      String(m[1]),
    );
    expect(theirs).toEqual(QUIET_VOCABULARY);
  });
});

describe('the probe: the three signals fire on purpose', () => {
  // Written because a guard that has never gone red is a guard nobody knows is
  // wired up. Each of these is the exact shape the corresponding test scans
  // for, fed to the same scanner as a string.
  it('accuses a glyph living inside a label', () => {
    const line = "    howToGet: 'Cómo llegar ↗',";
    const m = line.match(/^\s*[A-Za-z0-9_'"[\]. ]+:\s*'([^']*)',?\s*$/);
    expect(m).not.toBeNull();
    expect(/[→↗↓←⤓]$/.test(String((m as RegExpMatchArray)[1]).trim())).toBe(true);
  });

  it('forgives a glyph in the MIDDLE of a string, which is a path and not a control', () => {
    const line = "    where: 'Ajustes → Enlazar la app',";
    const m = line.match(/^\s*[A-Za-z0-9_'"[\]. ]+:\s*'([^']*)',?\s*$/) as RegExpMatchArray;
    expect(/^[→↗↓←⤓]|[→↗↓←⤓]$/.test(String(m[1]).trim())).toBe(false);
  });

  it('accuses a quiet button carrying a destination glyph', () => {
    const src = '<StudioButton label={x} glyph="out" variant="quiet" onPress={f} />';
    const [el] = elements(src, 'StudioButton');
    const attrs = (el as Element).attrs.replace(/\s+/g, ' ');
    expect(/glyph="(go|out|down)"/.test(attrs)).toBe(true);
    expect(/variant="quiet"/.test(attrs)).toBe(true);
  });

  it('leaves `back` alone, which is the one glyph the quiet level may wear', () => {
    const src = '<StudioButton label={x} glyph="back" variant="quiet" onPress={f} />';
    const attrs = (elements(src, 'StudioButton')[0] as Element).attrs.replace(/\s+/g, ' ');
    expect(/glyph="(go|out|down)"/.test(attrs)).toBe(false);
  });

  it('accuses two filled actions in one section, and forgives them in two', () => {
    const one = '<StudioButton label={a} onPress={f} /><StudioButton label={b} onPress={g} />';
    expect(Math.max(...primariesPerBlock(one))).toBe(2);
    const two = `<StudioButton label={a} onPress={f} /><SectionHeader n="02" label={l} /><StudioButton label={b} onPress={g} />`;
    expect(Math.max(...primariesPerBlock(two))).toBe(1);
  });

  it('accuses a text-only Pressable, WITH the role and without it', () => {
    // The shape that was silently forgiven for a month, in both spellings. The
    // old probe stopped at «it has no role» and «its body has text», which are
    // the two halves that worked.
    expect(
      textOnlyPressables('<Pressable onPress={f}><Text>Cómo llegar</Text></Pressable>'),
    ).toEqual([{ roled: false }]);
    expect(
      textOnlyPressables(
        '<Pressable accessibilityRole="button" onPress={f}><Text>Ir</Text></Pressable>',
      ),
    ).toEqual([{ roled: true }]);
  });

  it('forgives a Pressable that mounts a COMPONENT, which is a band or a card', () => {
    // The near-miss. Without it the signal is one careless `<Text` away from
    // accusing the whole app, and an accusing guard is a silenced guard.
    expect(
      textOnlyPressables('<Pressable accessibilityRole="button"><Notice title={t} /></Pressable>'),
    ).toEqual([]);
    expect(textOnlyPressables('<Pressable><View><Text>{n}</Text></View></Pressable>')).toEqual([]);
  });

  it('accuses a `quiet` whose label goes somewhere, and forgives a «no» answer', () => {
    expect(quietLabelIsReserved('label={copy.share.listHeading} variant="quiet"')).toBe(false);
    expect(quietLabelIsReserved('label={words.cancel} variant="quiet"')).toBe(true);
    expect(quietLabelIsReserved('label={words.takeoffClear} variant="quiet"')).toBe(true);
    expect(quietLabelIsReserved('label={session.copy.common.back} variant="quiet"')).toBe(true);
    // One act in two states: the busy label does not have to repeat the stem.
    expect(quietLabelIsReserved('label={busy ? words.clearing : words.clear}')).toBe(true);
    // A template literal offers every leaf it interpolates.
    // biome-ignore lint/suspicious/noTemplateCurlyInString: this IS the source text a screen writes.
    expect(labelLeaves('label={`${copy.share.listHeading} · ${live.length}`}')).toContain(
      'listHeading',
    );
    // A bare string resolves to nothing, so it is accused rather than guessed at.
    expect(labelLeaves('label="Cancelar"')).toEqual([]);
  });
});

describe('the inventory keeps its UNRESOLVED exceptions honest', () => {
  // Wave 87. `scripts/action_inventory.mjs` closed the `unresolved` column by
  // teaching the scanner two shapes it could already have read — a ternary
  // between two literal levels, and the default of a kit component's own prop —
  // and by writing down the ONE file where a computed variant is the point.
  //
  // That last list is a decision somebody took, so it needs what every other
  // list in this file has: a test that empties it when it stops protecting
  // anything. The scanner cannot hold this itself — it reports the exception, it
  // does not fail on a stale one — so it lives here, crossing the script's own
  // source, the way the `QUIET_VOCABULARY` check already does.
  function unresolvedExceptions(): string[] {
    const script = readFileSync(join(ROOT, 'scripts', 'action_inventory.mjs'), 'utf8');
    const block = script.match(/const UNRESOLVED_EXCEPTIONS = new Map\(\[([\s\S]*?)\n\]\);/);
    expect(block).not.toBeNull();
    return [...String((block as RegExpMatchArray)[1]).matchAll(/^\s*'([^']+\.tsx?)',$/gm)].map(
      (m) => String(m[1]),
    );
  }

  /** Does this file still draw a `StudioButton` whose variant is computed? */
  function hasAComputedVariant(path: string): boolean {
    const src = stripComments(readFileSync(join(ROOT, path), 'utf8'));
    return elements(src, 'StudioButton').some((el) => {
      const attrs = el.attrs.replace(/\s+/g, ' ');
      if (!/\bvariant=/.test(attrs)) return false;
      if (/\bvariant=(?:"[a-zA-Z]+"|\{'[a-zA-Z]+'\})/.test(attrs)) return false;
      // A ternary between two literals is READ now, so it is not computed any more.
      return !/\bvariant=\{[^{}]*\?\s*'[A-Za-z]+'\s*:\s*'[A-Za-z]+'\s*\}/.test(attrs);
    });
  }

  it('names files that exist and still draw a computed variant', () => {
    const stale = unresolvedExceptions().filter((path) => !hasAComputedVariant(path));
    expect(stale).toEqual([]);
  });

  it('is the bench and nothing else', () => {
    // It may only SHRINK. A screen added here is a screen somebody chose not to
    // resolve, and the reason has to be defensible on the line beside it.
    expect(unresolvedExceptions()).toEqual(['app/dev/tokens.tsx']);
  });
});
