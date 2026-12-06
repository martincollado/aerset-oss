// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The public site's response headers.
 *
 * ## Where these live, and why not all of them live here
 *
 * `Strict-Transport-Security` and `X-Content-Type-Options` are set on the
 * Gateway route (`infra/kustomize/base/httproute.yaml`), not here. The reason
 * is not tidiness: HSTS is a promise about a HOSTNAME rather than about a page,
 * and it has to arrive on responses this process never writes — Envoy's own 503
 * while the pod restarts, and every asset under `/_astro/` that the Node
 * adapter serves before Astro middleware runs. A header that only rides on
 * pages leaves the browser unpinned exactly when the app is down.
 *
 * What is about the DOCUMENT is set here, because it differs per route and is
 * visible to whoever reads this repository.
 *
 * ## The CSP is deliberately PARTIAL, and that is the finding, not a shortcut
 *
 * Every origin the browser reaches for was enumerated from this tree before
 * writing a line of policy. The result is that the three directives that
 * actually stop an XSS — `script-src`, `style-src`, `img-src` — cannot be
 * written today in a form that would stop one:
 *
 *  - **Google Maps requires `'unsafe-eval'`** plus `https://*.googleapis.com`,
 *    `https://*.gstatic.com`, `https://*.google.com`, `https://*.ggpht.com`,
 *    `https://*.googleusercontent.com` and `blob:` in `script-src` (Google's own
 *    published policy). The map is a safety function — it is how an operator
 *    sees whether a point falls in a UAS zone — so it does not get to degrade.
 *
 *    **Amendment 2026-08-13 (issue #212, ADR-045): this reason no longer
 *    exists.** The product's maps are MapLibre over OpenFreeMap, with the IGN's
 *    PNOA orthophotos for satellite, so neither `'unsafe-eval'` nor Google's
 *    five wildcards are justified by the map. **The list above has NOT been
 *    rewritten on purpose**: what MapLibre asks for —`worker-src`, `blob:`, and
 *    the tile host in `connect-src`— has not been enumerated against this tree,
 *    and changing a directive from an enumeration done from memory is exactly
 *    what this block exists in order not to do. The five reasons that follow
 *    below are intact, so the public CSP is still partial because of them. The
 *    enumeration is redone whole, with the browser in front of you.
 *  - **Astro hydrates React islands with INLINE `<script>` and no nonce**
 *    (`astro/dist/runtime/server/scripts.js`), on every page that carries a
 *    `client:*` directive, i.e. every marketing page. Astro 7 does ship a
 *    `security.csp` option that hashes them, but it emits a `<meta>` element:
 *    `frame-ancestors` is ignored in `<meta>`, so it cannot deliver the one
 *    thing this issue exists for, and it is not active in `dev`.
 *  - **`Analytics.astro` uses `define:vars`**, which is inline JS by
 *    construction, and Astro's compiler drops every other attribute of a script
 *    that carries it — so it cannot be nonced either (measured on the build in
 *    the back office, where the same trap was hit and worked around).
 *  - **14 inline event-handler attributes** (`onclick="return confirm(…)"` on
 *    the studio's delete buttons, `onerror`/`onload` on the public portfolio
 *    thumbnails) need `'unsafe-hashes'` or a refactor. The `confirm()` guards
 *    fail OPEN: the row is deleted with no prompt.
 *  - **`<Font>` emits `<style set:html>`** and Astro inlines 70 component
 *    stylesheets by default, so `style-src 'self'` silently drops all three
 *    brand typefaces and most of the studio's CSS.
 *  - **A portfolio thumbnail is a URL the tenant typed**, checked only for
 *    `https://` and weighed (`thumbnails.py`). There is no host list, so
 *    `img-src` on `/p/<slug>` can only ever be `https:`.
 *
 * A `script-src` reading `'self' 'unsafe-inline' 'unsafe-eval' https://*.google.com`
 * stops nothing while looking like it does, and this repository has a name for
 * that: a fallback that can activate unnoticed is worse than no fallback. So
 * the resource directives are LEFT OUT rather than written weak, and what ships
 * is only what is enforceable and true today. `Report-Only` is not shipped
 * either, for the same reason: with no collector behind `report-to`, the report
 * goes to each visitor's console, which is nobody's.
 *
 * The way out is written above and is a piece of work with its own issue, not a
 * line in this file: `build.inlineStylesheets: 'never'`, the inline handlers
 * off the attributes, and then Astro's `security.csp` for the islands.
 *
 * ## `form-action` is out too, and for a different reason worth keeping
 *
 * Several form POSTs here are answered with a SERVER-SIDE redirect to somebody
 * else: `/entrar/<provider>` → `accounts.google.com`, `appleid.apple.com` or
 * `www.facebook.com` (issue #228 — the list grew, and it grows again with every
 * provider), and the `checkout` and `portal` intents in `/studio/ajustes` →
 * `checkout.stripe.com` / `billing.stripe.com`. Chrome applies `form-action`
 * across a redirect chain, so a host missing from that list stops somebody from
 * signing in or from paying, with a console message they will never read.
 *
 * That growth is itself an argument for the ordering below: a directive whose
 * host list has to be kept in step with a provider registry is one more place
 * to forget, and it buys nothing while the resource directives are missing.
 *
 * And what the directive buys is conditional on a `script-src` this site cannot
 * have yet: it exists to stop an injected script from posting data out, which
 * is moot while an injected script can simply `fetch`. It goes in the day the
 * resource directives do — together, not before, and with those three hosts.
 * The back office has it already, because there the condition holds.
 */

/**
 * The session area. Everything under these prefixes can spend money, publish,
 * or delete an account with one click.
 *
 * Kept in step with the middleware's own `zonaPrivada`, but written apart on
 * purpose: that one decides who gets in, this one decides who may frame it.
 *
 * `/_server-islands` is the address a deferred section of a studio screen is
 * fetched from (issue #297): it carries that screen's data, so it is never
 * stored and never framed, exactly like the screen.
 */
const PRIVATE_AREA = ['/studio', '/colaboracion', '/_server-islands'];

/** Whether a path belongs to the part of the site that holds a session. */
export function isPrivateArea(pathname: string): boolean {
  return PRIVATE_AREA.some((prefix) => pathname.startsWith(prefix));
}

/**
 * The site's Content-Security-Policy: only the directives that can be enforced
 * today without breaking something measured. See the header of this file.
 *
 * There is no `default-src`, and that is deliberate rather than an omission: a
 * `default-src` would make every directive not listed here fail closed, which
 * is exactly the silent breakage the enumeration above found.
 */
export function contentSecurityPolicy(pathname: string): string {
  return [
    // The studio is where a click costs money or data, so it is refused
    // outright. Everything else — marketing, the blog, and a tenant's
    // portfolio — is a page whose job is to be linked and shared, and this
    // repository has no way of knowing today whether a tenant embeds their own
    // `/p/<slug>` somewhere. `'self'` is the conservative answer in both
    // directions; `'none'` there would be a feature removal decided by a
    // security header.
    `frame-ancestors ${isPrivateArea(pathname) ? "'none'" : "'self'"}`,
    // Nothing in this tree renders `<object>` or `<embed>`. Said out loud so a
    // future one is a decision instead of an inheritance.
    "object-src 'none'",
    // A `<base>` injected into a page re-points every relative URL on it,
    // including the form that changes a plan. Nothing here uses one.
    "base-uri 'none'",
  ].join('; ');
}

/**
 * `Cache-Control: no-store` + `Pragma: no-cache`, for the whole private area.
 *
 * ## Why it exists: one of these pages IS a credential
 *
 * `/studio/ajustes` prints the plaintext of a device token three ways — a QR, a
 * `aerset://link?token=…` and the string itself — and `/studio/mir` prints the
 * extension's, plus its `data-token` attribute. There is no second chance: the
 * API hands the plaintext back in exactly one response, so those screens answer
 * a POST without redirecting on purpose. A screenshot of either one is the
 * credential (dossier §2.4, carril A3).
 *
 * What softened it was that the plaintext only ever appears in the answer to a
 * **POST**, which no browser puts in the HTTP cache. What was never covered is
 * the bfcache and a tab restored on the next boot, and `no-store` is the one
 * header that takes both away.
 *
 * ## Why the WHOLE private area and not those two routes
 *
 * A per-route list would have to be kept in step with whichever screen mints a
 * credential next, and the failure mode of forgetting is silent — the page works
 * perfectly and the browser keeps a copy. Everything under `/studio` and
 * `/colaboracion` is a personalised SSR render behind a session; none of it may
 * be stored by a shared cache and none of it gains anything from being stored by
 * a private one. So the rule is a property of the AREA, exactly like
 * `frame-ancestors 'none'` two fields down, and a new screen inherits it.
 *
 * **What it costs, said out loud**: `no-store` on a main resource makes a page
 * ineligible for Chrome's bfcache, so going Back inside the studio re-renders
 * instead of restoring instantly. That is not a side effect to regret — it is
 * half of what this header was added for.
 *
 * `Pragma` is HTTP/1.0 and is only ever a request header in the spec. It is sent
 * because intermediaries in the field read it on responses too, and it costs
 * eleven bytes.
 *
 * Routes that serve a file already set their own `Cache-Control` (the CSV
 * exports, the PDFs, `vuelos/importar/foto.ts` with its `private, max-age=60`),
 * and the loop below never overwrites a header that is already there — so a
 * route with a reason to differ still wins.
 */
const NO_STORE: Record<string, string> = {
  'Cache-Control': 'no-store',
  Pragma: 'no-cache',
};

/**
 * Writes the headers onto a response.
 *
 * Applied to EVERY response the middleware returns — the rewrite to a tenant
 * portfolio, the 302 to `/login`, the 404 for a platform path on a tenant host
 * — because a header that only rides on 200s misses the anonymous request,
 * which is most of them.
 *
 * Nothing is overwritten if it is already set, so a route with a reason to
 * differ can say so and win.
 */
export function applySecurityHeaders(headers: Headers, pathname: string): void {
  const values: Record<string, string> = {
    ...(isPrivateArea(pathname) ? NO_STORE : {}),
    'Content-Security-Policy': contentSecurityPolicy(pathname),
    // Superseded by `frame-ancestors` wherever both are read, kept for the
    // browsers that only read this one. `SAMEORIGIN` is as close as this header
    // gets to the `frame-ancestors 'self'` above — it has no `'none'`/`'self'`
    // distinction beyond these two words.
    'X-Frame-Options': isPrivateArea(pathname) ? 'DENY' : 'SAMEORIGIN',
    // Also set on the Gateway route, and cheap enough to say twice: there it
    // covers the assets this middleware never sees, here it covers the HTML.
    'X-Content-Type-Options': 'nosniff',
    // The browser default, written down so it is a decision rather than an
    // inheritance. A stricter value was considered and refused: a tenant
    // portfolio loads thumbnails from hosts the tenant typed, and a request
    // with no `Referer` at all is what some hotlink protections refuse — which
    // would break a published portfolio with nothing on screen to say why. The
    // origin is what the browser already sends today.
    'Referrer-Policy': 'strict-origin-when-cross-origin',
  };

  for (const [name, value] of Object.entries(values)) {
    if (!headers.has(name)) headers.set(name, value);
  }
}
