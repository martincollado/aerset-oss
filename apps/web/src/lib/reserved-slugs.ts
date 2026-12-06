// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Which names an organization may NOT take, and why.
 *
 * A slug is a public hostname: whoever holds `admin` holds
 * `admin.lowlevel.studio`, and whoever holds `api` can receive on their
 * subdomain requests people believed were going to us. This is a security
 * frontier, not a list of ugly names.
 *
 * ## Why a model does NOT decide it
 *
 * It was raised and deliberately dropped (2026-08-06):
 *
 * - **It is not deterministic.** The same name could be accepted today and
 *   refused tomorrow. A frontier that changes its mind is not a frontier.
 * - **It sits in the signup path.** If the model is slow or goes down you have
 *   to choose between blocking signups or letting through — and «letting
 *   through» means somebody takes `api` on the very day the vendor has an
 *   incident.
 * - **It is not auditable.** Nobody can review in a PR why something was let
 *   through.
 *
 * What the model was going to contribute —explaining to the person why it does
 * not work— is achieved by returning a REASON with every refusal, which is what
 * `check()` does.
 *
 * ## Three layers, and the first is the one that really prevents the failure
 *
 * 1. **Derived from the real routes.** The recurring failure CLAUDE.md warns
 *    about —«añadir una ruta de plataforma es añadir su slug»— gets forgotten,
 *    because it depends on somebody remembering. Here the files of
 *    `src/pages/` are read at compile time: a new route is reserved BY ITSELF.
 * 2. **Patterns**, which cover whole families without enumerating them.
 * 3. **A curated list**, for what is neither route nor pattern: DNS
 *    conventions, mailboxes people expect to be ours, and the words a phishing
 *    page would want.
 * 4. **Tokens** (issue #101): the curated list only covers the BARE name, and
 *    impersonation is hardly ever bare. See below.
 */

import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';

/**
 * The first segments of every route on the site.
 *
 * `import.meta.glob` is resolved by Vite at build time, so this costs nothing
 * at runtime and cannot drift: if tomorrow somebody creates
 * `src/pages/facturas/index.astro`, `facturas` is reserved without touching
 * this file. It is the only layer that does not depend on anybody's memory.
 */
const SITE_ROUTES: ReadonlySet<string> = new Set(
  Object.keys(import.meta.glob('../pages/**/*.{astro,ts,js}'))
    .map((ruta) => {
      // '../pages/studio/spots/mapa.astro' -> 'studio'
      const resto = ruta.replace('../pages/', '');
      const firstSegment = resto.split('/')[0].replace(/\.(astro|ts|js)$/, '');
      return firstSegment;
    })
    // The dynamic ones (`[slug].astro`) are not a name anybody can ask for.
    .filter((s) => s && !s.startsWith('[') && s !== 'index' && s !== '404'),
);

/** Platform routes, present and foreseen. */
const PLATFORM = [
  'studio',
  'api',
  // `mcp.lowlevel.now` is the public MCP server (ADR-056). The web's route also
  // serves `*.lowlevel.now` and Gateway API resolves the more specific hostname
  // first, so without this reservation a tenant registering the slug `mcp` would
  // be handed that name. `test_platform_hosts.py` requires it.
  'mcp',
  'app',
  'panel',
  'admin',
  'dashboard',
  'blog',
  'cms',
  'docs',
  'doc',
  'documentacion',
  'ayuda',
  'help',
  'soporte',
  'support',
  'precios',
  'pricing',
  'producto',
  'product',
  'spots',
  'mapa',
  'map',
  'colaboracion',
  'colaboradores',
  'partners',
  'afiliados',
  'affiliates',
  'cuenta',
  'account',
  'accounts',
  'ajustes',
  'settings',
  'config',
  'perfil',
  'profile',
  'login',
  'signin',
  'signup',
  'registro',
  'register',
  'entrar',
  'salir',
  'logout',
  'signout',
  'acceso',
  'verify',
  'verificar',
  'reset',
  'recuperar',
  'onboarding',
  'bienvenida',
  'welcome',
  'legal',
  'privacidad',
  'privacy',
  'terminos',
  'terms',
  'cookies',
  'aviso-legal',
  'rgpd',
  'gdpr',
  'extension',
  'descargas',
  'downloads',
  'formacion',
  'academia',
  'cursos',
  'comunidad',
  'community',
  'foro',
  'forum',
  'eventos',
  'events',
  'prensa',
  'press',
  'about',
  'sobre',
  'contacto',
  'contact',
  'empleo',
  'jobs',
  'careers',
  'u',
  'p',
];

/** Names that on any domain are taken to be infrastructure. */
const INFRAESTRUCTURA = [
  'www',
  'www2',
  'mail',
  'email',
  'correo',
  'smtp',
  'imap',
  'pop',
  'pop3',
  'webmail',
  'autodiscover',
  'autoconfig',
  'mx',
  'mx1',
  'mx2',
  'ns',
  'ns1',
  'ns2',
  'ns3',
  'ns4',
  'dns',
  'cdn',
  'static',
  'assets',
  'media',
  'img',
  'images',
  'imagenes',
  'files',
  'archivos',
  'uploads',
  'download',
  'ftp',
  'sftp',
  'ssh',
  'vpn',
  'proxy',
  'gateway',
  'edge',
  'origin',
  'lb',
];

/** Observability and deployment: the services that usually hang off the domain. */
const OPERACION = [
  'analytics',
  'analitica',
  'metrics',
  'metricas',
  'stats',
  'estadisticas',
  'telemetry',
  'logs',
  'logging',
  'monitor',
  'monitoring',
  'monitoreo',
  'status',
  'estado',
  'health',
  'healthcheck',
  'uptime',
  'grafana',
  'kibana',
  'prometheus',
  'sentry',
  'datadog',
  'ci',
  'cd',
  'build',
  'builds',
  'deploy',
  'deploys',
  'registry',
  'docker',
  'k8s',
  'kubernetes',
  'argo',
  'argocd',
  'vault',
  'terraform',
  'backup',
  'backups',
  'db',
  'database',
  'redis',
  'cache',
  'queue',
  'worker',
  'workers',
  'cron',
  'jobs',
  'git',
  'gitlab',
  'github',
];

/**
 * Identity and money: exactly what a phishing page would want.
 *
 * A mail saying «entra en billing.lowlevel.studio para actualizar tu tarjeta»
 * is credible precisely because the domain is ours.
 */
const TRUST = [
  'auth',
  'oauth',
  'sso',
  'id',
  'identity',
  'idp',
  'keycloak',
  'token',
  'tokens',
  'secure',
  'security',
  'seguridad',
  'password',
  'passwords',
  'contrasena',
  'credentials',
  'session',
  'sesion',
  'billing',
  'facturacion',
  'invoice',
  'invoices',
  'factura',
  'facturas',
  'pago',
  'pagos',
  'pay',
  'payment',
  'payments',
  'checkout',
  'cobro',
  'cobros',
  'stripe',
  'paypal',
  'banco',
  'bank',
  'wallet',
  'suscripcion',
  'subscription',
  'plan',
  'planes',
  'upgrade',
];

/** Mailboxes expected on any domain (RFC 2142 and custom). */
const BUZONES = [
  'postmaster',
  'hostmaster',
  'webmaster',
  'abuse',
  'noc',
  'root',
  'sysadmin',
  'administrator',
  'operator',
  'noreply',
  'no-reply',
  'donotreply',
  'info',
  'hello',
  'hola',
  'team',
  'equipo',
  'ventas',
  'sales',
  'marketing',
  'rrhh',
];

/** Brand and authorities: impersonating any of these is the objective. */
const IDENTIDAD = [
  'oficial',
  'official',
  'aesa',
  'enaire',
  'easa',
  'faa',
  'aemet',
  'miteco',
  'ministerio',
  'gobierno',
  'dgt',
];

/**
 * The ISO 639-1 codes of the EU's official languages (issue #226).
 *
 * ## Why they are a platform name and not just any name
 *
 * A language code is what this site may end up putting in front of a route
 * (`/de/precios`) or in front of the domain (`de.lowlevel.studio`). Today
 * Spanish goes with no prefix and English lives in `src/pages/en/`, so **`en`
 * is already reserved by layer 1** —it is derived from the routes, without
 * anybody writing it— and the other twenty-three are not, because their folder
 * does not exist yet. That layer cannot cover them: what it reserves are routes
 * that are already there, and what is needed here is reserving the one that is
 * going to be created.
 *
 * And if one day the strategy is by subdomain (Astro's `domains`), the clash is
 * direct: `classifyHost('de.lowlevel.studio')` returns TODAY
 * `{kind:'tenant-subdomain', slug:'de'}`, so the German site and the tenant
 * `de`'s portfolio would fight over the same hostname and who wins would be
 * decided by `classifyHost`'s order. It is the header's rule —«un slug es un
 * hostname público»— applied to a new case.
 *
 * ## WHAT WAS MEASURED, which is what has to be known before touching this
 *
 * **All twenty-four are TODAY unregistrable, and by a rule that says nothing
 * about languages**: every ISO 639-1 code has two letters and `MIN_SLUG` is
 * three, so `check('de')` answers `corto`. That is, this list **does not change
 * a single one of today's refusals** (checked: zero regressions) and is
 * deliberately DORMANT.
 *
 * It is written anyway because a guard depending on a constant that talks about
 * something else is not a guard: the day somebody drops `MIN_SLUG` to 2 —a
 * perfectly reasonable product decision, «AG Films» would want `ag`— the
 * twenty-four codes become free **in that same commit and without anything
 * saying so**. It is the failure shape this repository hunts.
 *
 * ## EXACT match, never by tokens
 *
 * Unlike `TOKENS_SUPLANTACION`, this is not split on hyphens. `de`, `it` and
 * `pl` are fragments of ordinary words, so by tokens `de-films`, `it-drones` or
 * `pl-aereo` would fall, and those are real company names: the false positive
 * `TOKENS_SUPLANTACION`'s header explains, multiplied by twenty-four. What
 * collides with a language is the BARE name, because that is the only thing
 * that can be a route prefix or a DNS label.
 *
 * ## And it does NOT enter the community handle's frontier, on purpose
 *
 * `aerset_domain/spots.py` protects a SIGNATURE under `/u/`, where there is
 * no language prefix to clash with and where nobody passes for anybody by
 * calling themselves `de`. They are two different frontiers —
 * `test_slug_impersonation.py` says so in its header— and this one is of the
 * first. That is why the list lives in `CURADOS` and not in the two
 * vocabularies that test crosses.
 */
const LANGUAGE_CODES = [
  'bg',
  'cs',
  'da',
  'de',
  'el',
  'en',
  'es',
  'et',
  'fi',
  'fr',
  'ga',
  'hr',
  'hu',
  'it',
  'lt',
  'lv',
  'mt',
  'nl',
  'pl',
  'pt',
  'ro',
  'sk',
  'sl',
  'sv',
];

/** Environments and filler words that confuse whoever reads a URL. */
const GENERICOS = [
  'test',
  'tests',
  'testing',
  'demo',
  'ejemplo',
  'example',
  'sample',
  'prueba',
  'pruebas',
  'dev',
  'develop',
  'development',
  'desarrollo',
  'stg',
  'staging',
  'pre',
  'preprod',
  'prod',
  'produccion',
  'production',
  'sandbox',
  'beta',
  'alpha',
  'preview',
  'canary',
  'next',
  'new',
  'nuevo',
  'edit',
  'editar',
  'delete',
  'borrar',
  'create',
  'crear',
  'null',
  'undefined',
  'none',
  'system',
  'sistema',
  'platform',
  'plataforma',
  'core',
  'main',
  'master',
  'default',
  'internal',
  'private',
];

/**
 * Words that, WHEREVER THEY APPEAR, make the hostname read as an official
 * body's.
 *
 * The curated list above is exact-match, so `aesa` was taken and
 * **`aesa-oficial` was free** — and that is precisely the one whoever wants to
 * be believed would ask for. It is the same hole the community closed in
 * `aerset_domain/spots.py` for the `/u/` handles, and here it is dearer for
 * two reasons: `aesa-oficial.lowlevel.studio` is a HOSTNAME with our domain
 * behind it, and since issue #101 the slug is typed into a box instead of being
 * derived from the Google account's name. While it came out of the name, asking
 * for this meant renaming the Google account; now it is typing it.
 *
 * The two vocabularies are compared in
 * `packages/shared-domain/tests/test_slug_impersonation.py`: they are two
 * different frontiers on purpose —one protects a hostname, the other a
 * signature— but a body somebody adds on one side and not on the other leaves
 * half of it open.
 */
const TOKENS_SUPLANTACION = [
  'aesa',
  'enaire',
  'easa',
  'aemet',
  'miteco',
  'iepnb',
  'mitma',
  'fomento',
  'guardiacivil',
  'policia',
  'seprona',
  'dgt',
];

/**
 * Words that name nobody: they say WHAT the one behind the subdomain IS.
 *
 * `soporte-drones.lowlevel.studio` claims to be our support service, and that
 * post is not one you can give yourself. It weighs more here than in a handle:
 * a subdomain of the platform is exactly what would make a mail asking for a
 * password credible.
 */
const TOKENS_ROL = [
  'oficial',
  'official',
  'verificado',
  'verified',
  'admin',
  'administrador',
  'moderador',
  'moderadora',
  'moderacion',
  'staff',
  'equipo',
  'soporte',
  'support',
  'ayuda',
  'atencion',
];

const CURADOS: ReadonlyMap<string, string> = new Map([
  ...PLATFORM.map((s) => [s, 'plataforma'] as const),
  ...INFRAESTRUCTURA.map((s) => [s, 'infraestructura'] as const),
  ...OPERACION.map((s) => [s, 'operacion'] as const),
  ...TRUST.map((s) => [s, 'confianza'] as const),
  ...BUZONES.map((s) => [s, 'buzon'] as const),
  ...IDENTIDAD.map((s) => [s, 'identidad'] as const),
  ...LANGUAGE_CODES.map((s) => [s, 'idioma'] as const),
  ...GENERICOS.map((s) => [s, 'generico'] as const),
]);

/**
 * The maximum width, which is the same one `slugify()` in `auth.ts` produces.
 *
 * It is not DNS's (63 per label): it is the one signup already imposes, and the
 * two doors have to accept the same thing — a name you cannot have on
 * registering cannot be asked for afterwards either.
 */
export const MAX_SLUG = 40;
export const MIN_SLUG = 3;

/** Lowercase, digits and hyphens in between. What fits in a hostname. */
const VALID_SHAPE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

/**
 * What a person is told, by category, lives in the catalogue (`studioRefusals.
 * address.reasons`, keyed by the same ids this module reports): never a bare «no
 * válido», and in the language of whoever is refused. The ids are this module's
 * contract and stay what they were; `{n}` carries the two bounds above.
 */

export interface SlugCheck {
  ok: boolean;
  /** The category's key, for logging and measuring. */
  reason?: string;
  /** What is shown to the person, in their language. */
  message?: string;
}

/**
 * Whether this slug can be handed out, and if not, why.
 *
 * It is normalised to lowercase before looking at anything: hostnames are
 * case-insensitive, so `Admin` and `admin` are the same name and reserving only
 * one would be reserving neither.
 */
export function check(raw: string, locale: Locale = DEFAULT_LOCALE): SlugCheck {
  const slug = String(raw ?? '')
    .trim()
    .toLowerCase();

  const t = copyFor(locale, 'studioRefusals').address;
  const no = (reason: string): SlugCheck => ({
    ok: false,
    reason,
    message: (
      (t.reasons as Record<string, string | undefined>)[reason] ?? t.nameNotAvailable
    ).replace('{n}', String(reason === 'corto' ? MIN_SLUG : MAX_SLUG)),
  });

  if (slug.length < MIN_SLUG) return no('corto');
  if (slug.length > MAX_SLUG) return no('largo');
  if (/^\d+$/.test(slug)) return no('numerico');
  // Punycode prefix: it allows registering a name the browser paints in
  // another alphabet, which is the basis of a homograph attack.
  if (slug.startsWith('xn--')) return no('punycode');
  if (slug.startsWith('-') || slug.endsWith('-') || slug.includes('--')) return no('forma');
  // The shape is checked HERE since issue #101. Before it was not needed: the
  // only caller was `uniqueSlug()`, that is, `slugify()`'s output, which already
  // guaranteed the character set. Now what somebody types comes in, and a
  // `check()` that took it as good would let a dot or a slash —that is, another
  // DNS label or a path— reach the database.
  if (!VALID_SHAPE.test(slug)) return no('caracteres');
  // The brand, with the hyphens folded: `low-level` and the old brand glued are the same
  // claim written two ways. It is the only one looked at by substring.
  // Both names of the product: the new one (#317) and the one it was called
  // until 2026-09, which still points at us for a year of redirects.
  const glued = slug.replace(/-/g, '');
  if (glued.includes('aerset') || glued.includes('lowlevel')) return no('marca'); // rename_aerset: keep (old brand)

  // Numbered variants of an infrastructure name: `api2`, `cdn3`, `ns7`.
  if (/^(api|cdn|ns|mx|smtp|www|mail|db|app)\d+$/.test(slug)) return no('infraestructura');

  if (SITE_ROUTES.has(slug)) return no('ruta');

  const category = CURADOS.get(slug);
  if (category) return no(category);

  // By TOKENS and not by substring, like the community's handles: `aesa` as a
  // whole word is never part of a real name, but a substring rule would refuse
  // somebody called `travesaesa`. A false positive here is not an annoyance:
  // it is a real company that cannot sign up.
  const parts = new Set(slug.split('-'));
  if (TOKENS_SUPLANTACION.some((t) => parts.has(t))) return no('organismo');
  if (TOKENS_ROL.some((t) => parts.has(t))) return no('rol');

  return { ok: true };
}

/** A shortcut for whoever only needs the boolean. */
export function isReserved(slug: string): boolean {
  return !check(slug).ok;
}

/** How many there are, in case a screen wants to say so. Useful for debugging. */
export const RESERVED_COUNT = CURADOS.size + SITE_ROUTES.size;
