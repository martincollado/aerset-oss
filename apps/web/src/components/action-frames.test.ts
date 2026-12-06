// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { after, test } from 'node:test';

import { servedHtml, stopServedPages } from '../lib/test/built-pages.ts';

/**
 * Every action of the public pages arrives at the browser WITH ITS FRAME, and as
 * ONE element.
 *
 * Run with the runner this repository already has, AFTER a build:
 *
 *     cd apps/web && pnpm build && pnpm test
 *
 * ## Why this reads the output and not the source
 *
 * `scripts/action_inventory.py --check` already reads the source, and it stayed
 * green through the whole failure this file exists for. Wave 75 framed the
 * un-chosen half of the billing switcher with `className="border-control-border"`
 * and wave 77 framed the funnel's two CTAs — both correct in the source, and
 * neither reached the screen:
 *
 *   - `<Button asChild variant="ghost">` takes the branch that mounts radix's
 *     `Slot.Root`. Children arriving from an `.astro` are not React elements, so
 *     `Slot` has nobody to clone the class onto and the server ships a BARE
 *     `<a>`. `client:visible` does not save it either — the server render is
 *     un-hydrated by definition, and after hydration the child is still not a
 *     React element. `/precios` served «Anual · 2 meses gratis» and `/` served
 *     «Ver precios» as body text.
 *   - `<Button asChild variant="default|secondary">` took the Meridian branch,
 *     which ignored `asChild` and rendered its own `<button>` around the link:
 *     `<button><span><a href>…</a></span></button>`. Framed, but an interactive
 *     element inside another one — invalid HTML, two tab stops for one action,
 *     and a `<button>` half that does nothing when clicked.
 *
 * Both are invisible in the source and obvious in the served HTML. Hence this.
 *
 * ## What wave 79 changed here
 *
 * The second failure is gone at the root: `MeridianButton` honours `asChild`
 * (see the divergence header of `ui/button.tsx`), so the anchor IS the pill. The
 * numbers this file used to pin as debt — 7/4/4/4/2/2 anchors swallowed inside a
 * kit `<button>`, 23 in all — did not disappear: they moved to the other side of
 * the ledger, and `KIT_LINK_PILLS` below pins the same 23 as anchors that ARE
 * the action. The swallowed count is pinned at ZERO, which is the assertion that
 * goes red the day the vendored kit comes back through `shadcn add`.
 */

/** The public pages measured, every one of them served from `dist/`. */
const PAGES = ['/', '/producto', '/precios', '/en/producto', '/extension', '/blog'] as const;

/**
 * The framed link pills each page serves: a kit action whose element is an `<a>`.
 *
 * These are the TEN call sites of wave 79, counted where the build serves them.
 * Eight live in a `.tsx` and are fixed by the kit alone — `sections/home/hero`,
 * `layout/footer`, `sections/home/Boletin`, `sections/producto/Superficies`,
 * `sections/pricing/ledger`, `sections/pricing/calculadora`,
 * `sections/blog/magazine` and `layout/banner`. The other two live in an
 * `.astro` and the kit's fix cannot reach them, because `@astrojs/react` hands
 * the island a `StaticHtml` wrapper instead of the anchor: `sections/home/CtaFinal`
 * (its primary) and `sections/home/Comunidad` go through
 * `components/MeridianAction.tsx`, which builds the anchor inside React from a
 * `href` and a `label` PROP.
 *
 * `sections/blog/magazine`'s pill is the one call site these numbers do NOT
 * cover, and it is written down rather than left to be noticed: it hangs off the
 * featured entry, and `built-pages.ts` boots the build with NO environment, so
 * there is no Sanity content and `/blog` serves the magazine island without it.
 * Deliberate — the alternative is a guard whose numbers depend on whoever has
 * credentials. The kit fixes that call site the same way it fixes the other
 * seven; what is missing is the measurement, not the fix.
 *
 * The count is EXACT and not a ceiling: it is the inventory of the framed
 * navigation these six pages serve, and a call site appearing or disappearing is
 * something to write down here on purpose.
 *
 * `/` went from 7 to 6 on 2026-09-12 (`8b942e8`, hours after this pin was
 * written): `sections/home/MobileApp` moved its two actions to
 * `components/MeridianAction.astro`, whose ring is the wrapper's own padding
 * and NOT a canvas — by design, see its header — so its waitlist secondary is
 * framed and served as one anchor, but it is not a «kit pill» by the
 * definition above (`kitPills` counts the canvas). Nobody moved this number
 * because CI was red for another reason (the runner's npm, 2026-09-12 →
 * 09-16) and the drift only showed when it went green again. Written down on
 * 2026-09-16, as the paragraph above asks.
 *
 * **And the count is measured with the API UNREACHABLE, since 2026-09-17.**
 * `built-pages.ts` boots the server with `API_URL` on a dead port: with a
 * developer's API up on 8000, `/` served SEVEN — `sections/home/Comunidad` only
 * renders when the API answers with five spots or more — and this pin broke on a
 * change that touched nothing in `apps/web`. Six is the inventory CI sees, and
 * the one anybody sees now, whatever is running on their laptop.
 */
const KIT_LINK_PILLS: Record<(typeof PAGES)[number], number> = {
  '/': 6,
  '/producto': 4,
  '/precios': 4,
  '/en/producto': 4,
  '/extension': 2,
  '/blog': 2,
};

/** Opening `<a …>` tags, with the offset where each one starts. */
function anchors(html: string): { tag: string; at: number }[] {
  return [...html.matchAll(/<a\s[^>]*>/g)].map((m) => ({ tag: m[0], at: m.index }));
}

/**
 * Every opening tag served with an element of `outer` still open above it.
 *
 * A depth scan and not a `lastIndexOf`: two sibling `<button>`s before an
 * anchor are indistinguishable from one that encloses it otherwise.
 */
function nestedInside(html: string, outer: 'button' | 'a', inner: 'a' | 'button'): string[] {
  const tags = new RegExp(`<(/?)(${outer}|${inner})\\b[^>]*>`, 'gi');
  const found: string[] = [];
  let depth = 0;
  for (const m of html.matchAll(tags)) {
    const closing = m[1] === '/';
    const name = m[2].toLowerCase();
    if (name === outer) depth = closing ? Math.max(0, depth - 1) : depth + 1;
    else if (name === inner && !closing && depth > 0) found.push(m[0]);
  }
  return found;
}

/**
 * The kit's framed pills: the element that follows the shader canvas.
 *
 * That canvas is the kit's own, written by `MeridianButton` and by nothing else,
 * so the tag right after it is the element the action IS — `<a>` when the call
 * site passed `asChild`, `<button>` when the action really is a button.
 */
function kitPills(html: string): { tag: string; element: string }[] {
  const after =
    /<canvas aria-hidden="true" class="pointer-events-none absolute inset-0 h-full w-full rounded-full"><\/canvas>\s*<(a|button)\b[^>]*>/gi;
  return [...html.matchAll(after)].map((m) => ({ tag: m[0], element: m[1].toLowerCase() }));
}

for (const page of PAGES) {
  test(`${page} serves no action stripped of its classes`, async () => {
    const html = await servedHtml(page);
    const all = anchors(html);

    // The premise: the page has links at all. A routing change that emptied it
    // would otherwise make everything below pass in silence.
    assert.ok(all.length > 10, `${page} barely has links: did it render?`);

    assert.deepEqual(
      all.filter(({ tag }) => !tag.includes('class=')).map(({ tag }) => tag),
      [],
      `${page} serves an action with NO class at all — the anti-pattern of wave 69 ` +
        'produced by the kit itself. `<Button asChild>` cannot frame a link that comes ' +
        'from an `.astro`: use `components/MeridianAction.astro`, or ' +
        '`components/MeridianAction.tsx` if the action has to keep its shader ring.',
    );
  });

  test(`${page} nests no interactive element inside another`, async () => {
    const html = await servedHtml(page);

    assert.deepEqual(
      nestedInside(html, 'button', 'a'),
      [],
      `${page} serves an <a> inside a <button>. That is invalid HTML and TWO tab ` +
        'stops for one action, with the focus ring on the half that does nothing. It is ' +
        'what the vendored kit did before wave 79 taught `MeridianButton` to honour ' +
        '`asChild`: if this went red after a `shadcn add`, re-read the divergence header ' +
        'of `ui/button.tsx` and put the `Shell`/`Slot.Slottable` branch back.',
    );

    assert.deepEqual(
      nestedInside(html, 'a', 'button'),
      [],
      `${page} serves a <button> inside an <a> — the same defect the other way round.`,
    );
  });

  test(`${page} serves each framed action as ONE anchor with the kit's skin`, async () => {
    const html = await servedHtml(page);
    const pills = kitPills(html);
    const links = pills.filter((p) => p.element === 'a');

    assert.equal(
      links.length,
      KIT_LINK_PILLS[page],
      `${page} serves ${links.length} framed link pills and this file pins ` +
        `${KIT_LINK_PILLS[page]}. If a call site was added or removed, say so here; if ` +
        'the number dropped to zero the kit stopped honouring `asChild` and the anchors ' +
        'are nested again.',
    );

    for (const { tag } of links) {
      assert.match(
        tag,
        /data-slot="button"/,
        "a framed pill is served without the kit's `data-slot`: the class landed on " +
          'something that is not the anchor.',
      );
      assert.match(
        tag,
        /meridian-[a-z-]*surface/,
        `${page} serves a framed pill with no Meridian surface class — the interior of ` +
          'the pill never reached the anchor.',
      );
    }
  });
}

test('no page swallows an anchor inside a kit <button> any more', async () => {
  // Same reasoning as `test_web_tokens.py`'s `PENDING`, and the reason the count
  // survives its own repair: pinned at zero it protects the other way round,
  // failing the day a reinstalled kit puts the nesting back on ANY page.
  const swallowed: string[] = [];
  for (const page of PAGES) {
    const html = await servedHtml(page);
    const nested = nestedInside(html, 'button', 'a');
    if (nested.length > 0) swallowed.push(`${page}: ${nested.length}`);
  }
  assert.deepEqual(
    swallowed,
    [],
    `these pages nest an <a> inside a <button> again: ${swallowed.join(', ')}. Before ` +
      'wave 79 the numbers were 7/4/4/4/2/2 — 23 in all — and they are pinned at zero ' +
      'on purpose: this list may not grow.',
  );
});

test('the framed actions of the funnel and the switcher carry their skin', async () => {
  // The three that were measured broken, named one by one: a count would go
  // green again the day one of them disappears.
  const product = await servedHtml('/producto');
  for (const href of ['/studio/volar', 'drones.enaire.es']) {
    const tag = anchors(product).find((a) => a.tag.includes(href))?.tag;
    assert.ok(tag, `/producto no longer links to ${href}: if it moved, move this assertion`);
    assert.match(
      tag,
      /meridian-default-surface-light/,
      `the funnel's CTA to ${href} lost its skin`,
    );
  }

  const pricing = await servedHtml('/precios');
  const tabs = anchors(pricing).filter(
    (a) => /href="\/precios(\?anual)?"/.test(a.tag) && a.tag.includes('data-slot="button"'),
  );
  assert.equal(tabs.length, 2, 'the billing switcher no longer serves its two halves');
  for (const { tag } of tabs) {
    assert.match(
      tag,
      /meridian-default-surface/,
      'a half of the billing switcher is served without a skin — that is the wave 75 bug again',
    );
  }
});

after(stopServedPages);
