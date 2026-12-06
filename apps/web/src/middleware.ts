// SPDX-License-Identifier: AGPL-3.0-or-later
import { defineMiddleware } from 'astro:middleware';
import type { APIContext, MiddlewareNext } from 'astro';
import { crawlerFrom } from '@/lib/agents';
import { api } from '@/lib/api';
import { APP_HOST_SPLIT, LEGACY_HOST_REDIRECTS, PLATFORM_URL } from '@/lib/config';
import {
  apexRedirectFor,
  carriesBearer,
  classifyHost,
  isRetiredAdminHost,
  isStudioHost,
  isStudioHostPath,
  legacyHostRedirectFor,
  sharedCookieDomainFor,
  studioHostRedirectFor,
} from '@/lib/hosts';
import { chosenLocale, DEFAULT_LOCALE, LOCALE_COOKIE, localeTargetFor } from '@/lib/i18n';
import { loadingFor } from '@/lib/i18n/messages';
import { isInvited } from '@/lib/invites';
import { islandRefusal } from '@/lib/island-refusal';
import { jobBoardIsHidden } from '@/lib/job-board';
import { mediaLibraryIsHidden } from '@/lib/media-library-switch';
import { applySecurityHeaders } from '@/lib/security';
import { extensionTokenFrom, getExtensionSession, getSession } from '@/lib/session';

/** Where a tenant request is rewritten. `_domain` tells the page to resolve the
 * tenant by Host; a subdomain already knows its slug and passes it directly. */
const DOMAIN_SENTINEL = '_domain';

/** Prefixes that stay reachable on a tenant host. Everything else is refused
 * there so the platform's marketing never renders under a tenant's brand.
 * `/p/` is included because it is where the rewrite lands: Astro re-runs this
 * middleware on the rewritten path, and without it the rewrite 404s itself. */
const ALLOWED_ON_TENANT_HOST = ['/api', '/_', '/p/', '/favicon', '/brand'];

/**
 * Paths that only exist on the PLATFORM origin, and are bounced there.
 *
 * **`/studio` can never work on a tenant host**, and used to be listed as
 * allowed anyway. The session cookie is issued for the platform origin and is
 * host-only, so `<slug>.lowlevel.studio` and a customer's own domain never
 * receive it — the gate below therefore always found no session, redirected to
 * `/login`, and `/login` was not on the allowed list. The result was a **404 on
 * the way to a login page**, which reads as a broken product rather than as a
 * host that was never meant to serve it.
 *
 * So instead of widening the allow-list to include `/login`, these go to where
 * they actually live. Widening it would have put the platform's sign-in page
 * under a customer's brand — and rendered it on an origin whose Google callback
 * is not registered, so it could not have completed a sign-in either.
 */
const PLATFORM_ONLY = [
  '/studio',
  // A kit label's short QR (issue #371): it opens a piece in the STUDIO, so on a
  // tenant's host it goes where the studio lives, like `/studio` itself.
  '/q/',
  '/login',
  '/signup',
  '/entrar',
  // The team invitation (issue #60). It is public —whoever receives it has no
  // account yet— but it belongs to the PLATFORM: the session cookie is issued
  // for this origin and is host-only, so served under a customer's domain it
  // could neither read the session nor complete signup with Google. It is the
  // same reason `/login` is on this list and not on the allowed one.
  '/invitacion',
  '/precios',
  '/extension',
  '/producto',
  '/spots',
  // The public permit catalogue (wave 83). It is the PLATFORM's editorial work —
  // a catalogue maintained by Aerset, cited as Aerset — so served from
  // `academia.lowlevel.studio` it would read as that customer's own regulatory
  // advice, which is the one claim this product may never let anybody make on its
  // behalf. Same reasoning as the blog and `/precios`, one row down.
  //
  // The AGENT surfaces are deliberately NOT here and they are not on the allowed
  // list either, so on a tenant host they 404: `/robots.txt`, the sitemaps and
  // `/llms.txt` are statements about a SITE, and ours redirected onto a tenant's
  // hostname would tell a crawler that the platform's sitemap governs their
  // portfolio. A 404 reads as «no restrictions», which is the correct thing to say
  // about a page that is the tenant's to publish.
  '/normativa',
  // The blog is the PLATFORM's, not a tenant's: `academia.lowlevel.studio/blog`
  // would show our articles under a customer's brand. It is redirected to the
  // platform domain, just like the pricing page.
  '/blog',
  // The community's public profiles. They go with the rest because an author
  // belongs to no tenant: they sign spots, which are the community's and not an
  // organization's. Served from a customer's domain, `/u/alguien` would read as
  // if that person were part of their team.
  '/u',
];

/**
 * THE PATHS A LANGUAGE CHOICE MAY NEVER MOVE (wave 81).
 *
 * The `ae_lang` cookie exists because somebody pressed «English», and that choice
 * is allowed to redirect — see `lib/i18n::LOCALE_COOKIE` for why a choice may and
 * `Accept-Language` may not. What it may redirect is MARKETING and nothing else,
 * and this is the fence.
 *
 * **It is not a hand-written list: the first two thirds are the lists two guards
 * already fix**, so a fourth private area or a sixth allowed prefix comes in here
 * with them instead of being remembered:
 *
 *  - the session area (`zonaPrivada` below, crossed against `security.ts`'s
 *    `PRIVATE_AREA` by `test_i18n_routing_boundaries.py`) — the studio's language
 *    is the account's, and `/en/studio` is the very address that file exists to
 *    make impossible;
 *  - `ALLOWED_ON_TENANT_HOST`, **spread in below** — `/p/` is a tenant's page and
 *    its language is their commercial decision, `/api` is the proxy and the auth
 *    callbacks, `/_` is Astro's own assets, and none of the three is a document
 *    anybody reads. `test_platform_hosts.py` is what keeps `/p/` on it.
 *
 * What is left is named one by one with its reason, and `test_i18n_routing_boundaries.py`
 * checks the derivation in both directions. A tenant host is not on this list
 * because it is not a path: the redirect runs only on the platform origin, which
 * is the `host.kind` check at the call site.
 */
const NEVER_MOVED_BY_CHOICE = [
  // The spread IS the derivation: `/p/`, `/api`, `/_`, `/favicon` and `/brand`
  // arrive from the list above and cannot fall out of this one by being forgotten.
  ...ALLOWED_ON_TENANT_HOST,
  // Served in the language of the ACCOUNT, from the row of migration 0096 — the
  // reclassification the closure of #226 built. A prefix here would be a second
  // answer to a question the row already answers.
  '/invitacion',
  // The community's public profiles. `pages/en/u/` does not exist and the
  // exclusions table says why (a MEASURE that expires on its own), so a choice
  // acted on here would send somebody to a 404 rather than to a translation.
  '/u/',
  // The OAuth hand-off and signing out: two addresses that are a STEP and not a
  // page. A 302 inserted in front of either turns a POST into a GET or loses the
  // `state` on the way to a provider.
  '/entrar',
  '/salir',
  // The endpoint that WRITES the choice. Without it, choosing would redirect the
  // request that was about to record the choice.
  '/idioma',
];

/**
 * The same path, on the platform origin. `null` if there is no origin
 * configured.
 *
 * The target is built by assigning `pathname` onto the platform URL, NEVER with
 * `new URL(path, base)`: a path starting with `//` is protocol-relative and
 * `new URL('//evil.com', base)` returns `https://evil.com`. Assigning the
 * property cannot change the origin, and that is exactly what is wanted from
 * something ending in a redirect.
 */
function platformUrlFor(path: string, search: string): string | null {
  if (!PLATFORM_URL) return null;
  try {
    const target = new URL(PLATFORM_URL);
    // With the studio on its own host `PLATFORM_URL` (it is `BETTER_AUTH_URL`)
    // is `app.`, which keeps only the studio paths: the marketing ones go to the
    // apex straight away instead of through a second 301.
    if (APP_HOST_SPLIT && !isStudioHostPath(path) && isStudioHost(target.hostname)) {
      target.hostname = target.hostname.slice('app.'.length);
    }
    target.pathname = path;
    target.search = search;
    return target.toString();
  } catch {
    return null;
  }
}

/**
 * Two responsibilities:
 *
 *  1. Host routing. Every tenant gets <slug>.lowlevel.studio for free and can
 *     point its own domain on a paid plan; both are rewritten to the portfolio
 *     route, which stays reachable at /p/<slug> as a permanent alias.
 *  2. The studio gate. Everything under /studio needs a session.
 */
/**
 * The cookie where a partner's code waits between somebody arriving and
 * somebody signing up.
 *
 * `SameSite=Lax` and not `Strict`, and it is not a detail: whoever arrives by
 * `?ref=` leaves the site to authenticate with Google and comes back through
 * another URL, so the parameter is lost. `Lax` travels on a top-level
 * navigation — which is exactly what the OAuth return is — and `Strict` would
 * have blocked it right there, at the one moment it is needed.
 *
 * `httpOnly` because nothing in the browser needs it: what redeems it is the
 * server. 30 days is the attribution window.
 */
const REF_COOKIE = 'ae_ref';
const REF_DAYS = 30;

/**
 * The ONLY routes that accept the extension's credential (`aex_`).
 *
 * An exact list and not a prefix: the token lives on the machine of whoever
 * grants it and travels to the Ministry of the Interior's domain, so what it
 * opens has to be exactly what the extension needs to fill the form in —
 * reading the shoots and reading one. It does not open the whole of `/studio`:
 * nobody can delete a project or touch billing with it.
 */
const EXTENSION_PATHS = ['/studio/api/mir/shoots', '/studio/api/mir/payload'];

/**
 * A «no» the extension can read.
 *
 * JSON and NEVER a redirect to the login: `background.js` treats «no es JSON»
 * as «no autenticado» and would show «vuelve a conectar» for anything at all,
 * including a problem reconnecting does not fix. With a JSON body there is a
 * message that can actually be put on the panel.
 */
function negar(status: number, error: string): Response {
  return Response.json({ error }, { status });
}

/**
 * Host routing and the studio gate. Split out so the security headers below
 * wrap every one of its exits — the rewrite to a portfolio, the 302 to the
 * platform origin, the 404 on a tenant host and the JSON `negar()` the
 * extension reads — and not just the happy path.
 */
async function enrutar(context: APIContext, next: MiddlewareNext): Promise<Response> {
  const host = classifyHost(context.url.hostname);
  const path = context.url.pathname;

  // ── The retired operator-console names: a clean 404 ─────────────────────────
  // FIRST, before any redirect or tenant logic: `admin.<platform zone>` is not a
  // tenant, not a login and not a name to move somewhere else. Nothing answers it.
  if (isRetiredAdminHost(context.url.hostname)) return new Response('Not found', { status: 404 });

  // ── `www` is not a second address: it is the same one, said with a 301 ──────
  //
  // It goes FIRST, before even storing the `?ref=`. A cookie written on
  // `www.lowlevel.studio` is host-only, so the apex would not read it and the
  // attribution would be lost anyway; redirecting first, the `?ref=` travels
  // inside the query and is stored on arrival. The whole reason, and why 301
  // here and 302 on a released slug, is in `apexRedirectFor`.
  //
  // It reaches EVERY route, `/api` and `/_astro` included: a duplicated address
  // is duplicated whole. The edge to know about is that a browser turns a POST
  // redirected with 301 into a GET — and it does not bite because no third
  // party posts to `www`: `BETTER_AUTH_URL` is the apex, and Apple's callback
  // and Stripe's webhook have that same address registered.
  // ── The old names, moved to the new ones (#317) ──────────────────────────
  // Before `www` so an old `www.` address is one hop and not two, and behind
  // its switch so an environment moves when its overlay says so.
  // A bearer-token client is answered where it asked: see `carriesBearer`.
  const tokenClient = carriesBearer(context.request.headers);
  if (LEGACY_HOST_REDIRECTS && !tokenClient) {
    const moved = legacyHostRedirectFor(context.url);
    if (moved) return context.redirect(moved, 301);
  }

  // ── The studio on its own host (APP_HOST_SPLIT) ─────────────────────────────
  // The apex keeps the marketing and `app.` serves the studio: the session
  // cookie only exists on `app.`, so whatever reads or writes it is sent there,
  // and `app.` sends the marketing back. GET and HEAD only, and why is in
  // `studioHostRedirectFor`. Before `www` because neither of its hosts is one.
  if (APP_HOST_SPLIT && !tokenClient) {
    const move = studioHostRedirectFor(context.url, context.request.method);
    if (move) return context.redirect(move.location, move.status);
  }

  const withoutWww = apexRedirectFor(context.url);
  if (withoutWww) return context.redirect(withoutWww, 301);

  // It is stored BEFORE any redirect or rewrite: a `?ref=` reaching a tenant
  // subdomain and ending up redirected to the platform would be lost if this
  // lived further down.
  //
  // With the studio on its own host the cookie is written for the whole zone:
  // it arrives on the apex's marketing and is redeemed by the session gate on
  // `app.`, and a host-only cookie would be looked for where it is not.
  const refDomain = APP_HOST_SPLIT ? sharedCookieDomainFor(context.url.hostname) : undefined;
  const ref = context.url.searchParams.get('ref');
  if (ref && ref.length <= 32) {
    context.cookies.set(REF_COOKIE, ref, {
      path: '/',
      domain: refDomain,
      httpOnly: true,
      sameSite: 'lax',
      secure: context.url.protocol === 'https:',
      maxAge: REF_DAYS * 24 * 60 * 60,
    });
  }

  if (host.kind !== 'platform') {
    const slug = host.kind === 'tenant-subdomain' ? host.slug : DOMAIN_SENTINEL;
    // The ONLY thing that crosses the rewrite is the path. This also used to
    // write `context.locals.customDomain`, and that value **did not reach the
    // page**: measured against the compose on 2026-08-14, `/` on
    // `agencia.localhost` answered 404 «Portfolio no disponible» while a bare
    // `/p/_domain` answered 200, because the page ended up asking for
    // `slug=_domain`. The domain is read off the Host by the page with
    // `customDomainOf`, which is the same classification made just above.

    if (path === '/') return context.rewrite(`/p/${slug}`);
    if (path.startsWith('/trabajo/')) {
      return context.rewrite(`/p/${slug}/${path.slice('/trabajo/'.length)}`);
    }
    if (PLATFORM_ONLY.some((prefix) => path.startsWith(prefix))) {
      const target = platformUrlFor(path, context.url.search);
      // With no origin configured nothing is redirected: the usual 404 is
      // preferable to sending somebody to a made-up address.
      if (target) return context.redirect(target, 302);
    }
    if (!ALLOWED_ON_TENANT_HOST.some((prefix) => path.startsWith(prefix))) {
      return new Response('Not found', { status: 404 });
    }
  }

  // `/_server-islands/` is the address Astro fetches a deferred section from
  // (`server:defer`, issue #297). Every island of this product is a piece of a
  // STUDIO screen and reads the session, so the address is behind the same gate
  // — and gets the same `no-store` and `frame-ancestors 'none'` from
  // `security.ts`, whose `PRIVATE_AREA` has to say the same (a test crosses them).
  // Without it the island would run with no `locals.session` at all.
  const island = path.startsWith('/_server-islands');
  const zonaPrivada =
    path.startsWith('/studio') ||
    path.startsWith('/colaboracion') ||
    path.startsWith('/_server-islands');

  // ── THE LANGUAGE SOMEBODY CHOSE, honoured (wave 81) ─────────────────────────
  //
  // A cookie, and never a header. The header may OFFER a language and may never
  // pick an address — rule A6 of the dossier, and the sweep that enforces it is a
  // file-level one, so this file does not read that header anywhere and the module
  // that does (`lib/i18n`) redirects nowhere. The offer itself is painted by the
  // layouts, which is where it can be dismissed.
  //
  // It runs AFTER the host routing, so a tenant host never reaches it, and BEFORE
  // the session gate, because it must not move anything behind that gate — which
  // is the fence `NEVER_MOVED_BY_CHOICE` draws, `zonaPrivada` included.
  //
  // GET and HEAD only: a 302 in front of a POST is how a form submission arrives
  // at its destination as a GET with no body.
  if (
    host.kind === 'platform' &&
    (context.request.method === 'GET' || context.request.method === 'HEAD') &&
    !zonaPrivada &&
    !NEVER_MOVED_BY_CHOICE.some((prefix) => path.startsWith(prefix))
  ) {
    const chosen = chosenLocale(context.cookies.get(LOCALE_COOKIE)?.value);
    const target = chosen === null ? null : localeTargetFor(chosen, path);
    // The query travels: a choice must not swallow a `?plan=`, a `?next=` or the
    // `?ref=` that was just stored. 302 and never 301 — a choice changes, and a
    // browser caches a 301.
    if (target !== null) return context.redirect(target + context.url.search, 302);
  }

  if (!zonaPrivada) return next();

  // ── The job board, dark where it has not been cleared (issue #231, F2) ──────
  //
  // With `JOB_BOARD_UI` off, `/studio/bolsa/**` DOES NOT EXIST here: the code
  // ships in the image and the screens answer 404. The rule is legal and it is
  // the owner's — F1 and F2 reach staging whole and stay dark in production
  // until the gestoría answers (dossier §7.1, §8).
  //
  // It goes BEFORE the session gate on purpose. Below it, somebody without a
  // session would be redirected to `/login?next=/studio/bolsa`, sign in, and
  // only then collect the 404 — a round trip to a door that was never there.
  // Above it there is nothing to leak either: what is answered is the same 404
  // to everyone, which is the only honest thing a hidden feature can say.
  if (jobBoardIsHidden(path)) return new Response('Not found', { status: 404 });
  // The media library (ADR-060, #383): off, its screen and its doors do not exist.
  if (mediaLibraryIsHidden(path)) return new Response('Not found', { status: 404 });

  // ── The browser extension ───────────────────────────────────────────────────
  //
  // It has no cookie and cannot have one: the session cookie is `SameSite=Lax`
  // and does not travel from drones.ses.mir.es. It brings its own `aex_`
  // credential, which the API knows how to resolve.
  //
  // **This was broken from the day it was written.** The two ends contradicted
  // each other: the extension sent `Authorization: Bearer aex_…` and these
  // routes said in a comment that it called them «con las cookies del
  // usuario». Nobody looked at the header, so in production the request ended
  // in a 302 to the login —identical with the header and without it— and the
  // panel could not load a single shoot. It was invisible locally because
  // `DEV_AUTH_BYPASS` makes up a session for any request.
  //
  // It is checked BEFORE the cookie, and before the development shortcut:
  // whoever brings an explicit credential is saying who they are, and deserves
  // to be answered by it and not by a shortcut. That way this path is exercised
  // locally exactly as it is in production.
  //
  // What applies to it, decided by hand and not by omission:
  //   - The closed beta DOES. A credential granted before leaving the list
  //     would still be alive, and a guest is withdrawn by email address:
  //     without this check the `aex_` would be the beta's back door.
  //   - Routing by `kind` becomes a 403 instead of a redirect to
  //     `/colaboracion`: a redirect to HTML is no use to a `fetch`, and a
  //     partner has no shoots to file.
  //   - Redeeming the `?ref=` does NOT: it lives in a cookie, no cookies here.
  //   - The redirect to `/login` NEVER. See `negar()`.
  const tokenExtension = extensionTokenFrom(context.request);
  if (tokenExtension) {
    if (!EXTENSION_PATHS.includes(path)) {
      return negar(403, 'Esta credencial solo sirve para la extensión del navegador.');
    }
    const auth = await getExtensionSession(tokenExtension);
    if (!auth.ok) {
      // Both close the door; only one is fixed by reconnecting, and saying
      // otherwise sends somebody to repeat something that cannot work.
      return auth.reason === 'invalid'
        ? negar(401, 'La credencial no vale: vuelve a conectar la extensión desde Aerset.')
        : negar(503, 'Aerset no está disponible ahora mismo. Inténtalo en un rato.');
    }
    const { session: sesion } = auth;
    if (!(await isInvited(sesion.email))) {
      return negar(403, 'Esta cuenta no tiene acceso a la beta de Aerset.');
    }
    if (sesion.kind === 'partner') {
      return negar(403, 'Una cuenta de colaboración no tiene rodajes que comunicar.');
    }
    context.locals.session = sesion;
    return next();
  }

  const session = await getSession(context);
  // An island is fetched by a script, never navigated to, and Astro's replacer
  // swaps its HTML in on a 200 of `text/html` and on nothing else. A REDIRECT is
  // followed by `fetch`, so the 302s below would come back as the login page (or
  // `/acceso-limitado`, or `/invitacion`) with a 200 and be pasted INTO the
  // screen. So on this path every «you cannot be here» is a SENTENCE in place of
  // the section (`lib/island-refusal.ts`): the placeholder is replaced by it and
  // by a reload, which is what takes the person to the real door. The real
  // status (401) rides in `X-Island-Refused`.
  if (island && (!session || !session.orgId || !(await isInvited(session.email)))) {
    const locale =
      session?.locale ?? chosenLocale(context.cookies.get(LOCALE_COOKIE)?.value) ?? DEFAULT_LOCALE;
    const words = loadingFor(locale);
    return islandRefusal(session ? words.failed : words.sessionExpired, words.reload, 401);
  }
  if (!session) {
    // WITH THE QUERY, not just the path. Dropping it silently breaks any deep
    // link carrying parameters, and it broke an important one: the extension
    // opens `/studio/extension?redirect_uri=https://<id>.chromiumapp.org/`
    // inside the `chrome.identity.launchWebAuthFlow` window, which does NOT
    // share the browser's session. There you always go through the login, you
    // came back to a bare `/studio/extension`, and with no `redirect_uri` the
    // page showed the token to copy instead of handing it back. The window
    // never reached chromiumapp.org and Chrome ended up saying «The user did
    // not approve access» — a message pointing at the user, and it was ours.
    //
    // `next` is still validated at the destination (`login.astro` and
    // `entrar/[provider].ts` demand it starts with `/` and not with `//`), so this
    // does not open a redirector.
    const target = path + context.url.search;
    return context.redirect(`/login?next=${encodeURIComponent(target)}`);
  }

  // Private beta. The signup hook already refuses to CREATE an uninvited
  // account, but a hook that runs once cannot be the only guard: accounts that
  // existed before the guest list, and anyone removed from it later, still
  // carry a valid cookie. Checking here — on every request — is what makes the
  // list revocable instead of merely a signup filter.
  if (!(await isInvited(session.email))) {
    return context.redirect('/acceso-limitado', 302);
  }

  // An account with NO active organization has a single origin and it is not a
  // failure: it arrived through a team invitation it has not accepted yet, so
  // no studio of its own was created for it (issue #60,
  // `auth.ts::getsOwnStudio`). Without this diversion, every studio screen
  // would ask `/v1/tenant` and get the 409 «The account has no organization
  // yet», which is exactly the dead end `ensureOrganizationOf` exists to avoid.
  // It is sent to the screen that DOES have something to do.
  if (!session.orgId) {
    return context.redirect('/invitacion', 302);
  }

  // The role decides WHICH product each one sees, resolved here once instead of
  // on every screen. An academy has no projects and no shoots: showing it the
  // empty studio would be worse than not letting it in, it would look broken.
  //
  // It REDIRECTS instead of answering 404: whoever reaches the wrong door has
  // almost always clicked an old link, and sending them where they belong is
  // more useful than telling them it does not exist.
  if (session.kind === 'partner' && path.startsWith('/studio')) {
    return context.redirect('/colaboracion', 302);
  }
  if (session.kind !== 'partner' && path.startsWith('/colaboracion')) {
    return context.redirect('/studio', 302);
  }

  context.locals.session = session;

  // The redemption: here the session and the cookie exist at once, which is
  // what Better Auth's signup hook has not — it gets the user, not the request.
  //
  // It fails silently on purpose. Losing an attribution is a business problem;
  // stopping somebody entering the studio because the partners service had a
  // bad second is a product problem, and that is worse.
  const pending = context.cookies.get(REF_COOKIE)?.value;
  if (pending) {
    try {
      const r = await api.post<{ done: boolean }>(
        '/v1/partners/attribution',
        { code: pending },
        session.token,
      );
      // It is deleted as soon as the result is final, even if it did NOT
      // attribute: a made-up code is not going to improve by retrying, and a
      // cookie retried on every request is one database query per request.
      if (r.done) {
        context.cookies.delete(REF_COOKIE, { path: '/', domain: refDomain });
      }
    } catch {
      /* retried on the next request */
    }
  }

  // Whatever the island itself answers that is not a 200 — Astro's 400 for props
  // encrypted by ANOTHER build (a release between the page and its island), a
  // 500 from inside the component — would leave its placeholder on screen for
  // ever. It is replaced here by the sentence that says so. See
  // `lib/island-refusal.ts` for why this cannot be done in the browser.
  if (island) {
    const answer = await next();
    if (answer.status === 200) return answer;
    const words = loadingFor(session.locale);
    return islandRefusal(words.failed, words.reload, answer.status);
  }

  return next();
}

// ── THE ORIGIN CHECK, HERE AND NOT IN `astro.config.ts` (issue #228) ─────────
//
// `security.checkOrigin` is `false` and this takes its place, **with the same
// rule and a written exception list**. The whole reason is in
// `astro.config.ts`; in one line: Apple demands `response_mode=form_post` as
// soon as any scope is requested, so the login result arrives as an
// `application/x-www-form-urlencoded` POST from `appleid.apple.com` — and
// Astro's check answers it with **403 «Cross-site POST form submissions are
// forbidden»**, measured against the compose on 2026-08-20. There is no
// per-route exemption: Astro mounts it with `unshift` AHEAD of this `onRequest`.

/**
 * Routes a THIRD PARTY has to be able to post to, with their reason.
 *
 * **It may only shrink.** Every entry is a POST that does not come from a tab
 * of this site and therefore cannot carry our `Origin`.
 *
 * Neither of the two is an open door: both authenticate by SIGNATURE and not
 * by origin —Apple by the `state` and the PKCE Better Auth issued on the way
 * out, Meta by the HMAC of the app secret— which is exactly the argument with
 * which Stripe's webhook lives outside any session.
 */
const THIRD_PARTY_POSTS: Record<string, string> = {
  '/api/auth/callback/apple':
    'Apple devuelve el login por `form_post` (obligatorio si se pide algún scope, y ' +
    'pedimos `email`). Lo autentica el `state` + PKCE de la ida, no el origen.',
};

/**
 * Astro's rule, copied from `astro/dist/core/app/origin-check.js` (7.1.6), and
 * KEPT against the 7.4 one on purpose.
 *
 * Copied and not imported on purpose: that file is internal to the package and
 * is not in its `exports`, so importing it would tie this startup to a private
 * path a minor version can move — and the symptom would be the server not
 * starting. Copied, what can happen is that Astro changes its rule and ours
 * stays as it was: `test_login_providers_web.py` crosses the two and fails.
 *
 * ORIGIN-CHECK REVIEWED AGAINST astro 7.4.13 (2026-11-21; `origin-check.js` is
 * byte-identical to 7.4.4). The 7.4.4 release changed
 * the rule and this copy did not follow it. Case by case, for every request a
 * browser can send (a cross-origin POST carries both `Origin` and
 * `Sec-Fetch-Site`, and `same-site` is always a different origin), this copy
 * refuses everything 7.4 refuses. The one real difference is a form POST with
 * NO `Origin`: 7.4 lets it through, this copy answers 403, as 7.1.6 did and as
 * the #228 measurement recorded. Following 7.4 there is a decision about what
 * the web accepts, not part of a dependency bump, so it waits for the owner.
 *
 * ORIGIN-CHECK DIVERGENCE (sec-fetch-site): 7.4 decides on `Sec-Fetch-Site`
 * first and only falls back to `Origin` when the header is absent. This copy
 * reads `Origin` alone. For a browser the verdict is the same or stricter here;
 * a non-browser client controls both headers, so neither one stops it.
 */
function isForbiddenCrossOrigin(request: Request, url: URL): boolean {
  if (['GET', 'HEAD', 'OPTIONS'].includes(request.method)) return false;
  const sameOrigin = request.headers.get('origin') === url.origin;
  const contentType = request.headers.get('content-type');
  if (contentType !== null) {
    const looksLikeAForm = [
      'application/x-www-form-urlencoded',
      'multipart/form-data',
      'text/plain',
    ].some((tipo) => contentType.toLowerCase().includes(tipo));
    return looksLikeAForm && !sameOrigin;
  }
  return !sameOrigin;
}

/**
 * ONE JSON LINE PER CRAWLER HIT, and the reason this exists at all.
 *
 * **The web has no request log, on purpose** (ADR-019: only the Python pods write
 * one), so before this wave there was no way to answer the owner's question —
 * «¿está llegando tráfico de agentes?» — by any means other than guessing. A
 * surface built to be read by machines with no way to see whether a machine read
 * it is a surface nobody can argue about in six months.
 *
 * ## What it does NOT log, and each absence is the reason it can exist
 *
 * This process deliberately writes nothing per request, so this line has to be
 * narrow enough that turning it on is not turning on a request log by the back
 * door. Four rules, and they are the same ones `observability.py` already argues
 * for the Python side:
 *
 *  - **NO IP.** Never, in any form. The ADR-007 boundary and the #216 decision both
 *    say the same thing, and a crawler's address adds nothing a name does not.
 *  - **NO full `User-Agent`.** What is written is the TOKEN the table matched
 *    (`ClaudeBot`), never the vendor's whole sentence. The token is a value from
 *    `agents.ts`; the header is text somebody else controls, and a header logged
 *    raw is an injection vector into the log store.
 *  - **NO query string, NO headers, NO body.** Same rule, same file.
 *  - **NOTHING for a person.** `crawlerFrom` answers `null` for every human, so a
 *    visitor produces exactly zero lines. That is what makes this a crawler log
 *    and not a request log: the volume is bounded by how often the bots come, not
 *    by how many people visit.
 *
 * ## It is a CLAIM and never an identity, and nothing branches on it
 *
 * Anybody can send any `User-Agent`, so what this records is «what did this
 * request claim to be». The response is byte for byte the same whoever asks —
 * there is no branch anywhere on `crawlerFrom`'s answer, which is what stops this
 * from being cloaking, the one SEO practice that gets a site removed rather than
 * demoted. The table is read here and in `robots.txt` and in nothing else.
 *
 * ## After the response, and it cannot change one
 *
 * It runs once `enrutar` has resolved, so the status is the real one — a crawler
 * spending its budget on 302s and 404s is exactly what the `Disallow` list exists
 * to stop, and this is how that can be seen. It is also why it cannot make a
 * request fail: there is nothing left to fail.
 *
 * How to read it is in `docs/decisiones/geo-dossier.md`, with the LogsQL query.
 */
function logCrawlerHit(context: APIContext, status: number): void {
  const bot = crawlerFrom(context.request.headers.get('user-agent'));
  if (bot === null) return;
  // `console.log` and a hand-built object, because this app has no structlog: the
  // collector picks up stdout and VictoriaLogs wants the message in `_msg` (the
  // #93 finding — with anything else the line arrives with the store's own
  // «field missing» warning in it, and a free-text search finds nothing).
  //
  // `context.url.pathname` and NOT the rewritten path: a `/` on a tenant host that
  // Astro rewrote to `/p/<slug>` is still `/` as far as the crawler that asked is
  // concerned, which is the same reasoning `applySecurityHeaders` already carries
  // two lines below.
  console.log(
    JSON.stringify({
      _msg: 'crawler_hit',
      level: 'info',
      bot,
      path: context.url.pathname,
      method: context.request.method,
      status,
      host: context.url.hostname,
    }),
  );
}

export const onRequest = defineMiddleware(async (context, next) => {
  if (
    !(context.url.pathname in THIRD_PARTY_POSTS) &&
    isForbiddenCrossOrigin(context.request, context.url)
  ) {
    // The same body and the same code Astro used to write, word for word:
    // there are people and tools that search for that text.
    const refused = new Response(
      `Cross-site ${context.request.method} form submissions are forbidden`,
      {
        status: 403,
      },
    );
    applySecurityHeaders(refused.headers, context.url.pathname);
    return refused;
  }
  const response = await enrutar(context, next);
  // The path is taken from `context.url` and NOT from wherever the request was
  // rewritten to: `frame-ancestors` is a property of the address the browser
  // holds, and a `/` on a tenant host that Astro rewrote to `/p/<slug>` is
  // still the portfolio as far as anyone framing it is concerned.
  applySecurityHeaders(response.headers, context.url.pathname);
  logCrawlerHit(context, response.status);
  return response;
});
