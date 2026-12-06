// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * How an incoming Host maps to what gets served.
 *
 * Three cases, in order:
 *   1. Platform      — the marketing site and /studio.
 *   2. Tenant subdomain — <slug>.<zone>, what every tenant gets for free. The
 *                      first label IS the organization slug.
 *   3. Custom domain — anything else: a paying tenant pointing its own domain.
 *
 * Zones per environment:
 *   prod  lowlevel.studio   (Cloudflare, public. Served from GKE)
 *   stg   lowlevel.now      (Cloudflare, public. Served from the on-prem RKE
 *                            cluster, whose ingress is MetalLB — a second
 *                            listener there costs nothing)
 *
 * Both get a DNS-01 wildcard certificate, which is what makes the free tenant
 * subdomain work at all: `<slug>.lowlevel.studio` cannot be an HTTP-01 name
 * because the slug does not exist until someone signs up.
 *
 * `*.operator.example.com` stays valid while the migration finishes, and
 * `lowlevel.design` is kept for the same reason — a host removed from this set
 * stops being the platform and starts being read as a tenant, so they go only
 * once nothing points at them.
 *
 * This file is load-bearing. A platform hostname missing from PLATFORM_HOSTS is
 * read as a tenant, so the whole site would be served as a portfolio that does
 * not exist. Keep it in sync with the HTTPRoute hostnames in infra/kustomize.
 */

/** Exact hosts that serve the platform itself. */
export const PLATFORM_HOSTS = new Set([
  'localhost',
  '127.0.0.1',
  // prod (GKE). `aerset.com` is the name the product moves to (#317); the two
  // are served side by side until lowlevel.studio becomes a 301. `app.` is the
  // studio's host from the cutover on, so it is the platform, never a tenant.
  'aerset.com',
  'www.aerset.com',
  'app.aerset.com',
  'lowlevel.studio',
  'www.lowlevel.studio',
  // stg (RKE on-prem): aerset.app is its new name (#317).
  'aerset.app',
  'www.aerset.app',
  'app.aerset.app',
  'lowlevel.now',
  'www.lowlevel.now',
  // stg, previous zone. Kept until DNS stops resolving it.
  'lowlevel.design',
  'www.lowlevel.design',
  // legacy, still routed
  'lowlevel.operator.example.com',
  'lowlevel-stg.operator.example.com',
]);

/**
 * Hostnames an operator declares as the platform itself, from the runtime variable
 * `PLATFORM_HOSTS_EXTRA` (comma separated, no scheme, no port): `aerset.example.org`.
 *
 * It exists for the self-hosted Community edition (`deploy/compose.yml`): its hostname is not one of
 * the names above, so without this every request would be read as a tenant's custom domain and the
 * whole site would be served as a portfolio that does not exist. It is ADDITIVE and unset in the
 * cluster, where the set above stays exactly what it was. It does not touch the studio host split,
 * the tenant zones or `allowedDomains` (which the Community build opens, see `astro.config.ts`).
 */
export function extraPlatformHosts(raw: string | undefined): string[] {
  return (raw ?? '')
    .split(',')
    .map((h) => h.trim().toLowerCase().split(':')[0])
    .filter((h) => /^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$/.test(h));
}

for (const host of extraPlatformHosts(process.env.PLATFORM_HOSTS_EXTRA)) PLATFORM_HOSTS.add(host);

/**
 * Suffixes under which a subdomain identifies a tenant. The apex and `www` of
 * each zone are caught by PLATFORM_HOSTS above.
 */
export const TENANT_SUBDOMAIN_SUFFIXES = [
  '.aerset.com',
  '.aerset.app',
  '.lowlevel.studio',
  '.lowlevel.now',
  '.lowlevel.design',
];

/** Suffixes that are always the platform and never a tenant. */
export const PLATFORM_SUFFIXES = ['.operator.example.com'];

/**
 * `admin.<platform zone>`: names the operator console used to answer on and no
 * longer does (it lives on `backoffice.operator.example.com` only). They must NOT
 * be read as a tenant (`admin` is in RESERVED_SLUGS) nor sent to a login or
 * another host: the web answers a bare 404. Matched on the zone suffixes, so a
 * deeper name (`x.admin.aerset.com`) and a custom domain are not affected.
 */
export function isRetiredAdminHost(host: string): boolean {
  const h = host.toLowerCase().split(':')[0];
  return TENANT_SUBDOMAIN_SUFFIXES.some((suffix) => h === `admin${suffix}`);
}

export type HostKind =
  | { kind: 'platform' }
  | { kind: 'tenant-subdomain'; slug: string }
  | { kind: 'custom-domain'; domain: string };

export function classifyHost(host: string): HostKind {
  const h = host.toLowerCase().split(':')[0];

  if (PLATFORM_HOSTS.has(h)) return { kind: 'platform' };

  for (const suffix of TENANT_SUBDOMAIN_SUFFIXES) {
    if (h.endsWith(suffix)) {
      const label = h.slice(0, -suffix.length);
      // Only a single label is a tenant: deeper nesting is not something we
      // issue, so treat it as the platform rather than guessing a slug.
      if (label && !label.includes('.')) return { kind: 'tenant-subdomain', slug: label };
      return { kind: 'platform' };
    }
  }

  if (PLATFORM_SUFFIXES.some((suffix) => h.endsWith(suffix))) return { kind: 'platform' };

  return { kind: 'custom-domain', domain: h };
}

export function isPlatformHost(host: string): boolean {
  return classifyHost(host).kind === 'platform';
}

/**
 * The zones the product answered on before it was called Aerset (#317), and
 * where each one moved. Order is irrelevant: a host belongs to at most one.
 */
export const LEGACY_ZONES: ReadonlyArray<readonly [string, string]> = [
  ['lowlevel.studio', 'aerset.com'],
  ['lowlevel.now', 'aerset.app'],
];

/**
 * Where a request on an old name has to go, or `null` when it is not on one.
 *
 * A 301 with the path and the query intact, because that is what carries search
 * ranking and every link ever shared over to the new name
 * (`docs/decisiones/aerset-migracion.md` §3). The zone is swapped and nothing
 * else: `<slug>.lowlevel.studio` lands on `<slug>.aerset.com`;
 * `www.` is dropped on the way, so the redirect is one hop and not two.
 *
 * `admin.` is NOT moved: the operator console no longer lives on any
 * `admin.<zone>` host (it is only on `backoffice.operator.example.com` and
 * `backoffice.stg.operator.example.com`), so there is no destination to send it to.
 *
 * Only the WEB answers with this. The API and the MCP keep serving both names
 * (their HTTPRoutes carry both), because a 301 on a POST is not something every
 * client follows, and installed clients cannot all be updated at once.
 */
export function legacyHostRedirectFor(url: URL): string | null {
  const host = url.hostname.toLowerCase();
  for (const [old, now] of LEGACY_ZONES) {
    if (host !== old && !host.endsWith(`.${old}`)) continue;
    let prefix = host.slice(0, host.length - old.length);
    if (prefix === 'admin.') return null;
    if (prefix === 'www.') prefix = '';
    const port = url.port ? `:${url.port}` : '';
    return `${url.protocol}//${prefix}${now}${port}${url.pathname}${url.search}`;
  }
  return null;
}

/**
 * Whether a request authenticates with a bearer token instead of a cookie.
 *
 * Such a request is never moved to another host. The Fetch standard drops
 * `Authorization` when a redirect crosses origins, so a 301 would deliver the
 * request anonymously and the client would read "signed out". The client that
 * does this today is the Chrome extension, which up to v1.5.2 asks
 * `https://lowlevel.studio/studio/api/mir/*` with its token; it was answered
 * with a 301 to aerset.com from the #317 cutover until this check. v1.6.0 asks
 * `https://app.aerset.com` directly, but an install that has not updated keeps
 * the old host. A browser navigation never carries a bearer token, so pages
 * still move.
 */
export function carriesBearer(headers: Headers): boolean {
  return /^bearer\s/i.test(headers.get('authorization') ?? '');
}

/**
 * The zones whose studio lives on its OWN host, `app.<zone>` (APP_HOST_SPLIT).
 *
 * Only the Aerset names: the marketing stays on the apex and the studio moves
 * to `app.`. The old names are not here on purpose — they answer with a 301 to
 * these (`legacyHostRedirectFor`), and a tenant subdomain, a custom domain or a
 * laptop never enter this split at all.
 */
export const STUDIO_HOST_ZONES = ['aerset.com', 'aerset.app'] as const;

/**
 * What lives on the studio host, with the reason for each one.
 *
 * **The rule is the session cookie.** Better Auth issues it for the origin of
 * `BETTER_AUTH_URL` and it is host-only (no `crossSubDomainCookies` in
 * `lib/auth.ts`), so from the cutover on only `app.<zone>` ever holds it. A
 * path that READS the session, WRITES it, or starts the OAuth flow whose
 * `state` cookie the callback has to find again, has to be served there — on
 * the apex it would always see nobody signed in, or set a cookie the studio
 * never receives.
 *
 * Matched by whole SEGMENT (`/login` and `/login/…`, never `/login-algo`).
 */
export const STUDIO_HOST_PATHS = [
  // The product itself: every screen is behind the session gate.
  '/studio',
  // The partner product (`session.kind === 'partner'`): the same gate, and the
  // other half of `PRIVATE_AREA` in `security.ts`.
  '/colaboracion',
  // The sign-in and sign-up screens. They post to `/entrar/<provider>`, which
  // has to run on the host the provider comes back to.
  '/login',
  '/signup',
  '/en/login',
  '/en/signup',
  // The OAuth hand-off (POST only): it sets the `state`/PKCE cookie that the
  // callback reads, so it has to start on the host of `BETTER_AUTH_URL`.
  '/entrar',
  // Signing out (POST only): it clears the session cookie, which only exists
  // on the studio host.
  '/salir',
  // Better Auth: the provider callbacks (Apple's `form_post` included), the
  // session and the organization endpoints. They set and read the cookie.
  '/api/auth',
  // The team invitation (issue #60): it reads the session to know who accepts,
  // and ends in a signup when there is none.
  '/invitacion',
  // The closed-beta refusal: it reads the session to name the account and
  // carries a sign-out form.
  '/acceso-limitado',
  // A kit label's short QR (`/q/<code>`, issue #371). It is printed with the
  // origin of the studio host, and it hands over to `/studio/q/<code>`, which
  // reads the session: served from the apex it would bounce for no reason.
  '/q',
] as const;

/**
 * What the studio host serves as it is and NEVER sends to the apex.
 *
 * A studio page loads these from its own origin, so a 301 here would either
 * cost a hop per asset or break outright: a `fetch` redirected to another
 * origin is a CORS failure, and a server island is fetched by a script.
 * Matched by raw prefix, like `ALLOWED_ON_TENANT_HOST` in the middleware.
 */
export const SERVED_ON_BOTH_HOSTS = [
  // Astro's own: `/_astro/` (scripts, styles and the fonts the build emits),
  // `/_image`, `/_server-islands/` and `/_actions/`.
  '/_',
  // The same-origin proxies the studio calls with `fetch` (`/api/cuenta`,
  // `/api/storyboard`, `/api/zonas`…). `/api/spots` and `/api/geocode` are ALSO
  // called by the public map on the apex, which is why no `/api` path moves
  // except `/api/auth` (listed above).
  '/api/',
  // `public/`: the favicon, the brand files and the social image.
  '/favicon',
  '/brand/',
  '/og.jpg',
  // Apple verifies the domain of the Return URL by fetching a file here, and
  // that domain is the studio host now.
  '/.well-known/',
  // The studio host answers its own robots.txt: `Disallow: /` (see the route).
  '/robots.txt',
  // Writing the language choice is a STEP, not a page: it redirects to `next`
  // on the host it was called from.
  '/idioma',
] as const;

/** Whole-segment prefix match: `/login` covers `/login` and `/login/x`, not `/logins`. */
function underSegment(path: string, prefix: string): boolean {
  return path === prefix || path.startsWith(`${prefix}/`);
}

/** Whether `path` belongs on the studio host (`STUDIO_HOST_PATHS`). */
export function isStudioHostPath(path: string): boolean {
  return STUDIO_HOST_PATHS.some((prefix) => underSegment(path, prefix));
}

/** The zone of `app.<zone>`, or `null` when the host is not a studio host. */
function studioZoneOf(hostname: string): string | null {
  const host = hostname.toLowerCase();
  return STUDIO_HOST_ZONES.find((zone) => host === `app.${zone}`) ?? null;
}

/** Whether this host is `app.aerset.com` / `app.aerset.app`. */
export function isStudioHost(hostname: string): boolean {
  return studioZoneOf(hostname) !== null;
}

/**
 * The `Domain` a cookie has to carry to be read on BOTH the apex and `app.`, or
 * `undefined` (host-only) anywhere else.
 *
 * For the partner code (`?ref=`): it arrives on a marketing page of the apex
 * and is redeemed by the session gate of the studio host, so a host-only
 * cookie would be written on one and looked for on the other.
 */
export function sharedCookieDomainFor(hostname: string): string | undefined {
  const host = hostname.toLowerCase();
  return STUDIO_HOST_ZONES.find((zone) => host === zone || host === `app.${zone}`);
}

export interface HostMove {
  readonly location: string;
  readonly status: 301 | 302;
}

/**
 * Where a request has to go now that the studio has its own host, or `null`.
 *
 * Three rules, and only on the apex and the `app.` of `STUDIO_HOST_ZONES` —
 * never on a tenant subdomain (`<slug>.aerset.com`), a custom domain, `www.`
 * (which `apexRedirectFor` sends to the apex first) or a laptop:
 *
 *  1. **Apex, a studio path** (`STUDIO_HOST_PATHS`) → 301 to `app.<apex>`, path
 *     and query intact. Everything else on the apex (marketing, `/u/<handle>`,
 *     `/p/<slug>`, the blog, the catalogue, the legal pages) stays.
 *  2. **`app.`, the root** → 302 to `/studio`. A 302 and not a 301 because it is
 *     the host's front door and not a page that moved: a partner is sent on to
 *     `/colaboracion` by the gate, and a browser caches a 301 for ever.
 *  3. **`app.`, anything else** → 301 to the apex, EXCEPT the studio paths and
 *     `SERVED_ON_BOTH_HOSTS`, which a studio page loads from its own origin.
 *
 * ## Only GET and HEAD are ever moved
 *
 * A 301/302 turns a POST into a GET without its body, and a 307/308 across
 * origins arrives with `Origin: null`, which our own origin check
 * (`middleware.ts::isForbiddenCrossOrigin`) refuses with a 403 — so no redirect
 * can carry a form from one host to the other. Any other method is served where
 * it arrives. Two things make that safe:
 *
 *  - **No third party posts to the web on the apex.** Apple's `form_post`
 *    goes to `BETTER_AUTH_URL`'s host, i.e. `app.`, where `/api/auth` is never
 *    redirected; Stripe's webhook and Meta's deletion callback are `Exact`
 *    matches on the API's `HTTPRoute` (`httproute-webhook.yaml`) and never
 *    reach this pod.
 *  - **A stale form on the apex degrades once and recovers.** A `/studio`
 *    POST finds no session there and is sent to `/login`, which the next GET
 *    moves to `app.`; a `/salir` clears nothing and goes home. The one that
 *    fails is `/entrar/<provider>` from a login page left open across the
 *    cutover: its `state` cookie lands on the apex, the provider returns to
 *    `app.` and Better Auth answers `state_mismatch`. The next attempt starts on
 *    `app.` and works.
 *
 * The destination is composed piece by piece, never with `new URL(x, base)`,
 * for the reason `apexRedirectFor` gives.
 */
export function studioHostRedirectFor(url: URL, method: string): HostMove | null {
  const verb = method.toUpperCase();
  if (verb !== 'GET' && verb !== 'HEAD') return null;

  const host = url.hostname.toLowerCase();
  const path = url.pathname;
  const port = url.port ? `:${url.port}` : '';

  const apex = STUDIO_HOST_ZONES.find((zone) => zone === host);
  if (apex) {
    if (!isStudioHostPath(path)) return null;
    return {
      location: `${url.protocol}//app.${apex}${port}${path}${url.search}`,
      status: 301,
    };
  }

  const zone = studioZoneOf(host);
  if (!zone) return null;
  if (path === '/') {
    return { location: `${url.protocol}//${host}${port}/studio${url.search}`, status: 302 };
  }
  if (isStudioHostPath(path)) return null;
  if (SERVED_ON_BOTH_HOSTS.some((prefix) => path.startsWith(prefix))) return null;
  return { location: `${url.protocol}//${zone}${port}${path}${url.search}`, status: 301 };
}

/**
 * The SAME address without the `www.`, or `null` if nothing is to be redirected.
 *
 * **Both hostnames serve the whole site and neither redirects to the other**,
 * measured in pro on 2026-08-20: `www.lowlevel.studio` is in the `HTTPRoute`,
 * in `PLATFORM_HOSTS` and covered by the `**.lowlevel.studio` of
 * `allowedDomains`, so it reaches this far as the platform and is served as it
 * is. For Search Console that is the same page at two addresses: it picks a
 * canonical itself, splits the authority and may index the one nobody points at.
 *
 * It is the BELT of the Cloudflare rule the owner still has pending: a click in
 * a third party's panel is a setting that is not in this repository, is not
 * reviewed in a diff and does not travel with the deployment. This function
 * does it anyway, and with that rule in place it never runs.
 *
 * **301 and not 302, the other way round from a released slug (issue #101)**,
 * and the difference is whether the destination can move again: there a studio
 * can RECLAIM its previous name, so a permanent one would sit in the browser's
 * cache pointing at an address that no longer exists. Not here: `www` is a
 * reserved slug (`reserved-slugs.ts`), the apex is the platform's canonical
 * address and the two serving the same thing is not a decision anybody is going
 * to revert. A 302 would tell Search Console «vuelve a preguntar mañana», which
 * is exactly what does not fix the duplicate.
 *
 * **It fails CLOSED on both sides**: the incoming host has to be declared as
 * the platform **and** so does its apex. A `www.` of a zone this file does not
 * know is not redirected anywhere — inventing its apex would be sending
 * somebody to a place we do not know exists.
 *
 * The destination is composed piece by piece and never with `new URL(x, base)`:
 * what comes in is a request's Host, and a path starting with `//` would turn a
 * redirect of ours into an open redirector. `pathname` and `search` arrive
 * already normalised by `URL`.
 */
export function apexRedirectFor(url: URL): string | null {
  const host = url.hostname.toLowerCase();
  if (!host.startsWith('www.')) return null;
  const apex = host.slice('www.'.length);
  if (!PLATFORM_HOSTS.has(host) || !PLATFORM_HOSTS.has(apex)) return null;
  const port = url.port ? `:${url.port}` : '';
  return `${url.protocol}//${apex}${port}${url.pathname}${url.search}`;
}

/**
 * The custom domain this request arrived on, or `null`.
 *
 * The URL is asked and not `Astro.locals.customDomain`, and that is a
 * MEASUREMENT and not a preference. The middleware writes that `local` and
 * immediately rewrites `/` to `/p/_domain`; that value **does not reach the
 * page**. Measured against the compose on 2026-08-14 with
 * `Host: agencia.localhost` —the domain `seed.py` gives the development tenant
 * on purpose, because it is the only thing that exercises this path on a
 * laptop—: `/p/_domain` asked for directly answers 200, and the SAME portfolio
 * through `/` answers **404 «Portfolio no disponible»**, because the page ended
 * up asking the API for `slug=_domain`, which is a tenant that does not exist.
 *
 * The Host is not something a visitor writes: `allowedDomains` in
 * `astro.config.ts` decides which hostnames get this far and replaces with
 * `localhost` anything not on the list.
 */
export function customDomainOf(url: URL): string | null {
  const host = classifyHost(url.hostname);
  return host.kind === 'custom-domain' ? host.domain : null;
}

/**
 * The same page at the tenant's address of TODAY (issue #101).
 *
 * A tenant can change its slug, and the one it gives up keeps resolving for
 * ever — nobody else can ever take it, so redirecting costs nothing and a link
 * printed on a card in 2026 still arrives. This builds where it arrives.
 *
 * Two shapes because the visitor is on one of two addresses, and the path is
 * NOT read back from the request: the middleware rewrites `/` to `/p/<slug>`
 * before the page runs, so reusing the incoming pathname would either leak the
 * `/p/` form onto a subdomain or depend on whether a rewrite kept the original
 * URL. What the page knows is which of the two pages it is, and that is enough.
 *
 * The host is built from the current slug and a suffix from the list above, so
 * nothing a visitor typed reaches it.
 *
 * **And it is also the canonical**, because they are the same question: «¿en qué
 * dirección se sirve esta página?». `SocialMeta` composed it with
 * `Astro.url.pathname`, which by then is already the REWRITTEN path, so a
 * portfolio on its own domain declared
 * `<link rel="canonical" href="http://agencia.localhost/p/_domain">` — the
 * middleware's internal sentinel published as the good address (issue #165,
 * finding 1) — and on the subdomain it declared `…/p/<slug>`, i.e. a THIRD
 * address that also serves the same thing and that nobody points at (finding 8).
 */
export function canonicalTenantUrl(url: URL, slug: string, piece?: string): string {
  const host = classifyHost(url.hostname);
  const path = piece ? `/trabajo/${piece}` : '/';
  if (host.kind === 'tenant-subdomain') {
    const suffix = TENANT_SUBDOMAIN_SUFFIXES.find((s) => url.hostname.toLowerCase().endsWith(s));
    if (suffix) {
      const port = url.port ? `:${url.port}` : '';
      return `${url.protocol}//${slug}${suffix}${port}${path}${url.search}`;
    }
  }
  // The custom domain serves the portfolio at its ROOT, like the subdomain.
  // Here the host cannot be rebuilt from the slug —the tenant chose it— so it
  // comes from the one that arrived, which is what `allowedDomains` bounds.
  if (host.kind === 'custom-domain') {
    return `${url.protocol}//${url.host}${path}${url.search}`;
  }
  return `/p/${slug}${piece ? `/${piece}` : ''}${url.search}`;
}
