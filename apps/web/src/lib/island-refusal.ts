// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * What a deferred section (a server island, issue #297) shows when its request
 * is REFUSED, written by the middleware in place of the island.
 *
 * ## Why this exists, and why it lives on the server
 *
 * Astro's replacer swaps an island in only when the response is a 200 of
 * `text/html`; anything else leaves the fallback on screen FOR EVER. Its script
 * has no hook — `replaceServerIsland` is a global function the router
 * redefines on every swap, so wrapping it would race the island's own fetch.
 * What IS deterministic is the answer itself: the middleware sees every
 * `/_server-islands/*` response before it leaves, so any refusal — no session,
 * props encrypted by another release (Astro's 400), a crash inside the island
 * (500) — is turned into a 200 carrying this sentence and a reload link, and the
 * placeholder is replaced at once instead of pulsing until the 40-second «still
 * waiting» line (`PendingSection.astro`), which stays as the backstop for the
 * one case no answer reaches: the network.
 *
 * The real status travels in `X-Island-Refused`, so a log or a probe can still
 * tell a refusal from a section.
 *
 * `href=""` reloads the document the island was inserted INTO — the middleware
 * does not know which page that is, and does not need to.
 *
 * ## The SECOND place an island fills
 *
 * `ShootSkyIsland` paints three panels, two of them into slots elsewhere on the
 * page (weather and GNSS, `data-island-slot`). A refused island never reaches that slot, so its
 * placeholder would go on pulsing below a sentence that already says the
 * section failed. The inline script copies the sentence into every placeholder
 * still waiting inside such a slot. It runs when Astro inserts the HTML (a
 * script from `createContextualFragment` executes), and the public web sends no
 * `script-src` (`lib/security.ts`). Measured in Chrome with a page of one build
 * and the island answered by another.
 */
export function islandRefusal(sentence: string, reload: string, status: number): Response {
  const html =
    `<p role="alert" class="my-4 border-l-2 border-destructive py-1 pl-3 text-sm text-foreground">` +
    `${escapeHtml(sentence)} ` +
    `<a href="" data-astro-reload class="underline underline-offset-4">${escapeHtml(reload)}</a></p>` +
    `<script>(function(s){var p=s&&s.previousElementSibling;if(!p)return;` +
    `document.querySelectorAll('[data-island-slot] [data-pending]').forEach(function(n){n.replaceWith(p.cloneNode(true));});` +
    `s.remove();})(document.currentScript);</script>`;
  return new Response(html, {
    status: 200,
    headers: {
      'Content-Type': 'text/html; charset=utf-8',
      'X-Island-Refused': String(status),
    },
  });
}

function escapeHtml(text: string): string {
  return text
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}
