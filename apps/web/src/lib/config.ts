// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  ANALYTICS_ID as RAW_ANALYTICS_ID,
  API_URL as RAW_API_URL,
  APP_HOST_SPLIT as RAW_APP_HOST_SPLIT,
  APPLE_CLIENT_ID as RAW_APPLE_CLIENT_ID,
  APPLE_CLIENT_SECRET as RAW_APPLE_CLIENT_SECRET,
  BETTER_AUTH_URL as RAW_BETTER_AUTH_URL,
  DEV_AUTH_BYPASS as RAW_DEV_AUTH_BYPASS,
  ENVIRONMENT as RAW_ENVIRONMENT,
  EXTENSION_URL as RAW_EXTENSION_URL,
  GOOGLE_CLIENT_ID as RAW_GOOGLE_CLIENT_ID,
  GOOGLE_CLIENT_SECRET as RAW_GOOGLE_CLIENT_SECRET,
  GOOGLE_GEOCODING_API_KEY as RAW_GOOGLE_GEOCODING_API_KEY,
  INDEXNOW_KEY as RAW_INDEXNOW_KEY,
  JOB_BOARD_UI as RAW_JOB_BOARD_UI,
  LEGACY_HOST_REDIRECTS as RAW_LEGACY_HOST_REDIRECTS,
  LEGAL_EN_REVISION as RAW_LEGAL_EN_REVISION,
  LEGAL_HOLDER_ADDRESS as RAW_LEGAL_HOLDER_ADDRESS,
  LEGAL_HOLDER_EMAIL as RAW_LEGAL_HOLDER_EMAIL,
  LEGAL_HOLDER_NAME as RAW_LEGAL_HOLDER_NAME,
  LEGAL_HOLDER_REGIME as RAW_LEGAL_HOLDER_REGIME,
  LEGAL_HOLDER_TAX_ID as RAW_LEGAL_HOLDER_TAX_ID,
  LEGAL_HOLDER_WEB as RAW_LEGAL_HOLDER_WEB,
  MEDIA_LIBRARY_ENABLED as RAW_MEDIA_LIBRARY_ENABLED,
  META_CLIENT_ID as RAW_META_CLIENT_ID,
  META_CLIENT_SECRET as RAW_META_CLIENT_SECRET,
  NOTICE_LINK_SECRET as RAW_NOTICE_LINK_SECRET,
  OWNER_EMAIL as RAW_OWNER_EMAIL,
  PLAN_GATES_ENFORCED as RAW_PLAN_GATES_ENFORCED,
  PRIVATE_PREVIEW as RAW_PRIVATE_PREVIEW,
  PUBLIC_API_URL as RAW_PUBLIC_API_URL,
  SANITY_DATASET as RAW_SANITY_DATASET,
  SANITY_PROJECT_ID as RAW_SANITY_PROJECT_ID,
  SANITY_TOKEN as RAW_SANITY_TOKEN,
  STORAGE_ADDON_ENABLED as RAW_STORAGE_ADDON_ENABLED,
  STUDIO_ALLOWED_EMAILS as RAW_STUDIO_ALLOWED_EMAILS,
} from 'astro:env/server';

import { CONTACT_EMAIL } from '@/lib/constants';

/**
 * Runtime configuration.
 *
 * These are declared as `access: 'secret'` in astro.config.ts on purpose: in
 * astro:env, `access: 'public'` server variables are INLINED AT BUILD TIME, so
 * one image would carry whatever values the build machine happened to have and
 * ignore the container's environment entirely. Reading them here keeps a single
 * image valid for every environment.
 *
 * Defaults live here rather than in the schema because a schema `default` is
 * also applied at build time.
 */
export const API_URL = RAW_API_URL ?? 'http://localhost:8000';
/**
 * The API's PUBLIC host, the one a BROWSER reaches (ADR-059): «Rodando»'s live
 * WebSocket opens on `api.<zone>` directly, because the web's server cannot proxy a
 * WebSocket and the BFF only signs the ticket. In a laptop the API answers on
 * `localhost:8000` and the browser reaches it as is.
 */
export const PUBLIC_API_URL = RAW_PUBLIC_API_URL ?? 'http://localhost:8000';
/**
 * The mailbox of whoever is responsible for the platform.
 *
 * **The default value used to be `owner@example.com`**, the address of
 * ANOTHER brand. A wrong default here does not fail: if the environment
 * variable does not arrive, the web keeps painting itself and simply publishes
 * somebody else's email, which is the quietest way to lose the messages of
 * whoever writes in. It now falls back to `CONTACT_EMAIL`, which is Aerset's
 * address and lives in a single file.
 *
 * Careful: this is NOT the contact shown on the public pages. That one is
 * `CONTACT_EMAIL` directly, without going through an environment variable — see
 * `/precios` and `/acceso-limitado`.
 */
export const OWNER_EMAIL = RAW_OWNER_EMAIL ?? CONTACT_EMAIL;
/**
 * Which environment this process is running in: `local` | `stg` | `pro`.
 *
 * Defaults to `local`, exactly like `apps/api/config.py`: the safe assumption
 * is a developer, not production. Both values are read from the SAME key of the
 * SAME ConfigMap, so the two processes cannot disagree about where they are.
 */
export const ENVIRONMENT = RAW_ENVIRONMENT ?? 'local';

/**
 * The IndexNow ownership key, or `''` where this site has no IndexNow identity.
 *
 * It has TWO readers and they are the two halves of one proof: the route
 * `pages/[indexnowKey].txt.ts`, whose ADDRESS is this value, and
 * `scripts/indexnow_ping.py`, which reads the same variable from the environment
 * and checks that route answers before submitting anything. One value, so a
 * rotation is one ConfigMap key and never a file somebody has to remember to
 * replace.
 *
 * Empty is a legitimate state and degrades in the honest direction: the proof file
 * 404s and nothing can be submitted. The opposite — a key here and a stale file —
 * is what makes Bing mark a key invalid for every host that uses it.
 *
 * **Never on `argv`.** The script takes it from the environment for the reason
 * this repository has already paid for: `subprocess(capture_output=True)` dumps the
 * whole `argv` into a task's output and into a transcript.
 */
export const INDEXNOW_KEY = RAW_INDEXNOW_KEY ?? '';

/** The raw flag. Not exported: everything reads `devAuthBypassActive`. */
const DEV_AUTH_BYPASS = RAW_DEV_AUTH_BYPASS ?? false;

/**
 * Whether the development shortcut is REALLY on. **Read this, never the raw
 * flag** — which is why the raw one is not exported.
 *
 * The twin of `settings.dev_auth_bypass_active` in `apps/api/config.py`, and it
 * exists for the same reason. On its own the flag makes `getSession` synthesize
 * an OWNER session carrying a FIXED, PUBLISHED token (`DEV_BYPASS_TOKEN`, in
 * this repository) for every visitor — the whole of authentication, off. It is
 * `false` in both overlays and CI renders each overlay to check it, but every
 * one of those guards lives OUTSIDE this process: a ConfigMap edited by hand, a
 * `kubectl set env`, an overlay copied from the wrong one, or a fifth
 * environment nobody adds to the CI list all arrive here with nothing left in
 * the way.
 *
 * Audit #94 built exactly this on the Python side and it never crossed the
 * border between two applications of the same repository: this file read the
 * raw variable in ~16 places and `astro.config.ts` did not even declare
 * `ENVIRONMENT`, so the AND was not merely missing, it was impossible. What
 * contained the damage was the guard on the OTHER side — the API rejects that
 * token outside `local`, so the studio broke instead of opening.
 *
 * The condition is `=== 'local'` and NOT `!== 'stg' && !== 'pro'`: the second
 * form fails OPEN the day a `sbx`, a demo or an ephemeral preview exists, which
 * is precisely the hole these things come through. An environment nobody taught
 * this code about is treated as production.
 */
export const devAuthBypassActive = DEV_AUTH_BYPASS && ENVIRONMENT === 'local';

// The shortcut ASKED FOR outside a laptop. It no longer does anything — the AND
// above turned it off — and that is exactly why it has to be said out loud: a
// shortcut disabled in silence is somebody who believes they have an open door,
// and above all it is the signal that something wrote that value in an
// environment where nobody should have.
//
// This runs once, when the module is first imported, which is the closest thing
// an Astro SSR server has to `main.py`'s startup hook. `console.error` is the
// idiom of this tree (`lib/sanity.ts`, `lib/invites.ts`, `lib/miembros.ts`);
// the web does not go through `observability.py`.
if (DEV_AUTH_BYPASS && !devAuthBypassActive) {
  console.error(
    'dev_auth_bypass_pedido_fuera_de_local',
    `environment=${ENVIRONMENT}`,
    'DEV_AUTH_BYPASS=true ignorado; quítalo del ConfigMap de este entorno',
  );
}

export const GOOGLE_GEOCODING_API_KEY = RAW_GOOGLE_GEOCODING_API_KEY ?? '';

/**
 * Apple's and Meta's credentials (issue #228).
 *
 * **Empty means «este proveedor no existe»**, and that is a product decision
 * and not a lazy default value: with no credentials the provider is not
 * registered in Better Auth and its button is NOT painted. The rule is the one
 * in `DESIGN.md` — «un CTA a una puerta cerrada es peor que decir que la puerta
 * está cerrada» — applied to the one screen where somebody cannot retry by
 * another route. See `lib/providers.ts`, which is what decides it, and which
 * also SAYS it at startup.
 *
 * `APPLE_CLIENT_ID` is the **Services ID** (reverse-domain format,
 * `studio.lowlevel.web`), not the App ID. `APPLE_CLIENT_SECRET` is an **already
 * signed ES256 JWT**: it is generated outside, with the `.p8` key, and it
 * **expires** — Apple rejects any one older than 15.777.000 s (six months)
 * (better-auth.com/docs/authentication/apple). It is not signed here on
 * purpose: it would require `jose` as a direct dependency of this application
 * —today it only arrives as a transitive one of better-auth— and a new
 * dependency is a decision with its own conversation. What is done is not
 * letting it expire in silence: `providers.ts` reads its `exp` and shouts.
 *
 * Meta's are the App ID and the App Secret of the Meta app. The secret is ALSO
 * read by `apps/api` —from its own Secret— to verify the signature of the data
 * deletion callback; they are the same credential and that is why the key is
 * named the same on both sides.
 */
export const GOOGLE_CLIENT_ID = RAW_GOOGLE_CLIENT_ID ?? '';
export const GOOGLE_CLIENT_SECRET = RAW_GOOGLE_CLIENT_SECRET ?? '';
export const APPLE_CLIENT_ID = RAW_APPLE_CLIENT_ID ?? '';
export const APPLE_CLIENT_SECRET = RAW_APPLE_CLIENT_SECRET ?? '';
export const META_CLIENT_ID = RAW_META_CLIENT_ID ?? '';
export const META_CLIENT_SECRET = RAW_META_CLIENT_SECRET ?? '';

/**
 * `true` while the legal texts are still drafts: paints the draft notice on the
 * four legal pages. **Read it from `lib/legal.ts`, not from here** — that file
 * owns the holder's identity and everything legal imports from it.
 *
 * Runtime and not a `const` since issue #96: turning it off is a business
 * decision ("when Martín, or a lawyer, signs them off") and it used to cost a
 * web image build plus a deploy of both clusters. Defaults to ON, which is the
 * harmless direction: a deployment that forgets the key keeps saying the texts
 * are provisional, and the failure in the other direction is claiming a legal
 * text has been reviewed when nobody reviewed it.
 */
export const LEGAL_EN_REVISION = RAW_LEGAL_EN_REVISION ?? true;

/**
 * The holder of the service the legal pages name: the OPERATOR of this deployment, read from its
 * configuration (`LEGAL_HOLDER_*`, a ConfigMap key in the official deployment, `.env` when
 * self-hosting). Never written in the code: the public core is run by other people, and a holder
 * baked into it would put one person's tax id and home address in everybody's legal notice.
 * Empty fields stay empty; `lib/legal.ts` says on the page that they are missing.
 */
export const LEGAL_HOLDER = {
  nombre: RAW_LEGAL_HOLDER_NAME?.trim() ?? '',
  regimen: RAW_LEGAL_HOLDER_REGIME?.trim() ?? '',
  nif: RAW_LEGAL_HOLDER_TAX_ID?.trim() ?? '',
  domicilio: RAW_LEGAL_HOLDER_ADDRESS?.trim() ?? '',
  email: RAW_LEGAL_HOLDER_EMAIL?.trim() ?? '',
  web: RAW_LEGAL_HOLDER_WEB?.trim() ?? '',
} as const;

/**
 * The PLATFORM's origin: where `/studio` and the login live.
 *
 * It comes from `BETTER_AUTH_URL` because that is, by definition, the origin
 * Better Auth issues its session cookie for — and therefore the only one where
 * a session is good for anything. Deriving it from another variable would open
 * the door to the two drifting apart, and the symptom would be a redirect loop.
 *
 * Empty when it is not configured, and whoever uses it has to allow for that:
 * not redirecting is preferable to inventing a destination.
 */
export const PLATFORM_URL = RAW_BETTER_AUTH_URL ?? '';

/**
 * The closed-beta BREAKGLASS: addresses that reach the studio no matter what
 * the `studio_invite` table says.
 *
 * The working guest list lives in that table and is managed from the back
 * office — see migration 0028 and `lib/invites.ts`. This variable holds one
 * address so that emptying the table cannot lock you out of the panel that
 * manages the table.
 *
 * **It is also the on/off switch: empty means the beta is OFF and signup is
 * open**, which is the opposite of `BACKOFFICE_ALLOWED_EMAILS`, where empty
 * admits nobody. That one guards every tenant's numbers and must fail loudly
 * when a deployment forgets it; this is a commercial gate, and failing closed
 * on an unset variable would lock out every existing account the moment this
 * code shipped ahead of its config. Do not "fix" the asymmetry.
 *
 * Normalised, because a list that trips over capitalisation is a list that gets
 * widened by whoever is locked out at 2am.
 */
export const STUDIO_ALLOWED_EMAILS: ReadonlySet<string> = new Set(
  (RAW_STUDIO_ALLOWED_EMAILS ?? '')
    .split(',')
    .map((e) => e.trim().toLowerCase())
    .filter(Boolean),
);

/**
 * Private preview: the product is shown but not sold.
 *
 * **The same `PRIVATE_PREVIEW` key the API reads**, and both containers mount the
 * same ConfigMap — so the page and `/v1/billing/checkout` cannot drift apart and
 * start disagreeing about whether you can buy. Hiding the button is the cosmetic
 * half; the endpoint refusing is the real gate.
 *
 * Defaults to ON when unset, matching the API. A deployment that forgets this
 * variable fails towards "cannot buy", which is the harmless direction.
 */
export const PRIVATE_PREVIEW = RAW_PRIVATE_PREVIEW ?? true;

/**
 * Whether the job board's SCREENS exist in this environment (issue #231, F2).
 *
 * **Read it through `lib/job-board.ts`, never from here**, for the same reason
 * `devAuthBypassActive` is the only thing exported for the shortcut: the prefix
 * it guards has to be written ONCE, and a screen that checks the flag itself is
 * the screen somebody forgets to add the check to.
 *
 * ## Why it exists, and it is not a feature toggle
 *
 * The owner's rule of 2026-08-25 is legal: F1 and F2 go to staging whole and
 * stay DARK in production until the gestoría answers the two questions of the
 * dossier's §7.1 — whether a board like this is an agencia de colocación, and
 * what we are as a data processor when an offerer receives a candidate's
 * details. So the code ships in the image and the screens do not exist where
 * this is off: `/studio/bolsa/**` answers 404 in the middleware and the
 * navigation row does not name it.
 *
 * ## Defaults to OFF, which is the direction that cannot hurt
 *
 * The opposite default would mean a deployment that forgets the key publishes a
 * feature whose legal footing has not been established. This one means a
 * deployment that forgets it hides a feature — recoverable by editing one
 * ConfigMap key, which is exactly the trade `LEGAL_EN_REVISION` already makes.
 *
 * ## And it is ALL OR NOTHING per environment
 *
 * The same key is read by the WORKER (`apps/worker/settings.py`) out of the
 * same ConfigMap both pods mount, and it stops `job_alert_sweep`. Half of it —
 * the screens dark and the sweep alive — is the shape of dead end this product
 * refuses: the alert's `href` is `/studio/bolsa/{id}` (`job_board.py`), so a
 * bell would fill with links that 404, and the mail that goes with it would
 * leave the product entirely announcing an offer nobody can open. See
 * `lib/job-board.ts` for the whole reasoning and the measurement.
 */
export const JOB_BOARD_UI = RAW_JOB_BOARD_UI ?? false;

/**
 * Whether the September plan gates CLOSE (issue #306). Off until the beta ends.
 *
 * The owner's decision of 2026-09-23: the features built in September get
 * their plan, printed on `/precios`, and none of those doors closes during the
 * closed beta. This is the ONE switch, and it touches only the five gates of
 * `lib/plan-gates.ts` — the gates that were already enforced do not read it.
 *
 * ## Defaults to OFF, which is the direction that cannot hurt
 *
 * A deployment that forgets the key leaves those features open to a Gratis,
 * recoverable by editing one ConfigMap key; the opposite default would close,
 * the day somebody forgot it, a screen people were already using.
 *
 * ## It is the API's key too, out of the same ConfigMap
 *
 * `apps/api/config.py::plan_gates_enforced` reads `PLAN_GATES_ENFORCED` from the
 * `aerset-config` both pods mount, so the notice on a screen and the answer of
 * a route cannot disagree. Read it through `capacidades.ts`, never here directly
 * from a screen: a page that asked this on its own would be deciding what is
 * paid by itself.
 */
export const PLAN_GATES_ENFORCED = RAW_PLAN_GATES_ENFORCED ?? false;

/**
 * The studio's photo and video library (ADR-060, epic #383), while it is in
 * trials: TRUE in stg, FALSE in pro until the storage add-on is verified.
 *
 * The SAME key of the SAME ConfigMap as `apps/api/config.py::media_library_enabled`,
 * so the screen, the navigation row and the pricing rows cannot disagree with the
 * routes, which answer 404 while it is off. Off by default: a forgotten key hides
 * a screen in trials, which is recoverable; the opposite would publish it.
 */
export const MEDIA_LIBRARY_ENABLED = RAW_MEDIA_LIBRARY_ENABLED ?? false;

/**
 * The storage ADD-ON's section in Ajustes (packs of 50 GB, F3 of #383): TRUE in
 * stg, FALSE in pro until the owner creates the live Stripe objects. The SAME key
 * as `apps/api/config.py::storage_addon_enabled`; the API also answers 404 to the
 * add-on routes while it is off, so a stale screen cannot buy anything.
 */
export const STORAGE_ADDON_ENABLED = RAW_STORAGE_ADDON_ENABLED ?? false;

/**
 * Whether the old names (`lowlevel.studio`, `lowlevel.now`) answer with a 301 to
 * the new ones (#317). Off unless an overlay says so, so a laptop and an
 * environment that has not moved yet keep serving where they are.
 */
export const LEGACY_HOST_REDIRECTS = RAW_LEGACY_HOST_REDIRECTS ?? false;

/**
 * Whether the studio lives on its own host: marketing on the apex (`aerset.com`,
 * `aerset.app`) and the studio on `app.` (`app.aerset.com`, `app.aerset.app`).
 * The redirects themselves are `hosts.ts::studioHostRedirectFor`.
 *
 * Off unless an overlay says so, like `LEGACY_HOST_REDIRECTS`. It only makes
 * sense together with `BETTER_AUTH_URL` on the `app.` host: the session cookie
 * is issued for that origin, and the studio has to be served where it is.
 */
export const APP_HOST_SPLIT = RAW_APP_HOST_SPLIT ?? false;

/**
 * The GA4 measurement (`G-…`). **Empty = nothing is measured, nothing asked.**
 *
 * Only the `pro` overlay sets it. Local and stg are not measured on purpose:
 * they are us, and putting our own tinkering into the property turns every
 * chart into a mixture of real usage and testing that cannot be pulled apart.
 *
 * That empty also turns the banner off is the important part: asking for a
 * cookie nobody will write teaches people to accept without reading, and that
 * is the very habit that makes consent useless the day it does matter.
 */
export const ANALYTICS_ID = RAW_ANALYTICS_ID ?? '';

/**
 * Sanity: where the blog comes from.
 *
 * With no `SANITY_PROJECT_ID` the blog behaves as if there were no articles —
 * empty list, no blowing up. It is deliberate: the rest of the public web
 * cannot fall over because the CMS is not configured yet, and during local
 * development not having it is the normal case.
 */
export const SANITY_PROJECT_ID = RAW_SANITY_PROJECT_ID ?? '';
export const SANITY_DATASET = RAW_SANITY_DATASET ?? 'production';
export const SANITY_TOKEN = RAW_SANITY_TOKEN ?? '';

/**
 * The extension's URL in the Chrome Web Store.
 *
 * **Published on 2026-08-06**, so the identifier already travels as the
 * schema's default value (`astro.config.ts`) and `/extension` shows the install
 * button in the three environments. What is here is only the last net: empty
 * means «la ficha no está disponible» and returns the page to the state that
 * explains installing it by hand, because a button that leads to a 404 says
 * «esto está roto», not «esto no se puede instalar ahora mismo».
 */
export const EXTENSION_URL = RAW_EXTENSION_URL ?? '';

/**
 * The key the notice mail's unsubscribe link is signed with (issue #262).
 *
 * **The signer is the WORKER and the verifier is this process**, so the same
 * string has to reach two pods under the same name — the shape
 * `META_CLIENT_SECRET` already has between this app and the API, and for the
 * same reason: two names for one secret is how one gets rotated and the other
 * does not.
 *
 * Empty is a legitimate state and it degrades in BOTH halves rather than
 * failing in either: with no secret the worker composes no link at all, and
 * this page answers «this link is no longer valid», which is what a link that
 * cannot be checked is. What it must never do is verify nothing and switch the
 * preference off on whoever opens the address — `readNoticeToken` refuses an
 * empty secret before it looks at the token.
 */
export const NOTICE_LINK_SECRET = RAW_NOTICE_LINK_SECRET ?? '';
