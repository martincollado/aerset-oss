// SPDX-License-Identifier: AGPL-3.0-or-later
import createClient, { type Middleware } from 'openapi-fetch';
import { copyFor, refusalLocale } from '@/i18n';
import type { paths } from './schema';

/**
 * The typed client. Nothing in this app types a request or a response by hand —
 * `schema.ts` is generated from the contract and this file only adds the two
 * things a generator cannot know: which address to call and which credential to
 * present.
 *
 * ## The address
 *
 * `EXPO_PUBLIC_API_URL`, with the local API as the default, and **still no
 * production default** — that half has not changed and is not an omission.
 *
 * What changed on 2026-09-09 (issue #87) is that there is now an address to give
 * it for a build that is not local: **`https://api.lowlevel.now` for a staging
 * build**, published by `infra/kustomize/overlays/stg/httproute-api.yaml`. It is
 * passed at BUILD time (`EXPO_PUBLIC_*` is inlined by the bundler) and it is not
 * written here as a fallback, because a fallback is a default: a build that forgot
 * to say where it points must fail against `localhost` rather than reach a real
 * studio's data quietly.
 *
 * Two things to know before pointing a device at it. It resolves **only from the
 * LAN or the VPN** — the `*.lowlevel.now` wildcard is not published publicly
 * (measured: `dig +short @<public-resolver>api.lowlevel.now` → nothing), so a phone on
 * mobile data does not reach it yet. And `https://api.lowlevel.studio` still does
 * not answer, on purpose: production has no route, which is the one thing keeping
 * that API off the internet. `docs/MOBILE.md` and
 * `docs/adr/ADR-055-la-api-en-su-dominio.md` carry the rest.
 *
 * ## The 401
 *
 * A device credential dies in three ways —revoked from the studio, idle past
 * `EXTENSION_TOKEN_IDLE_DAYS`, or its owner removed from the studio (#184)— and
 * the API answers all three with a 401. The app cannot tell them apart and does
 * not try to: it drops the credential and asks to link again, which is the only
 * action that helps in the three cases.
 *
 * ## The RENEWAL, and why a 401 is no longer a verdict on its own
 *
 * Carril **B6** of `docs/decisiones/acceso-movil-dossier.md`. Since carril B the
 * bearer may be a five-minute `aea_`, so a 401 has a FOURTH cause that none of
 * the three above shares: the access token simply ran out, and the phone holds a
 * refresh token that fixes it. Dropping the credential there would unlink a
 * perfectly good phone every five minutes.
 *
 * So the middleware does two things and no more:
 *
 * 1. **Before the request**, if the deadline is close it awaits the renewal.
 *    ONE flight for everybody (`src/auth/renew.ts`), because a screen fires three
 *    or four calls at once and a refresh token is single-use — two rotations of
 *    the same secret is what the server reads as a COPIED credential.
 * 2. **On a 401**, it asks for one FORCED renewal and only unlinks when that
 *    renewal is itself refused. Clock skew, a deadline lost in a half-written
 *    keychain, a rotation that raced a request: all of them come out as one extra
 *    round trip instead of a logout. **The request is not replayed** — the screen
 *    gets its 401 and asks again, which every screen already does — because
 *    replaying needs the body of a request `fetch` has already consumed, and a
 *    stashed clone of every request is a copy of every payload this app sends.
 *
 * **Everything else keeps §2.13's rule byte for byte**: a transport failure, a
 * 5xx or a timeout is not a verdict, so `renew()` answering `network` leaves the
 * credential exactly where it is and the request goes out with the token it had.
 */
const DEFAULT_BASE_URL = 'http://localhost:8000';

export function apiBaseUrl(): string {
  const declared = process.env.EXPO_PUBLIC_API_URL;
  return declared?.trim() ? declared.trim().replace(/\/+$/, '') : DEFAULT_BASE_URL;
}

export type UnauthorisedHandler = () => void;

export type AersetClient = ReturnType<typeof createClient<paths>>;

/**
 * What the client needs to know about renewing, and nothing else.
 *
 * It is OPTIONAL so a caller with a legacy credential —or a test— gets exactly
 * the behaviour that shipped before carril B: no pre-flight, and a 401 that
 * unlinks straight away. A legacy `aex_` does not expire, so a renewal hook there
 * would be a round trip that can never change the answer.
 */
export type Renewer = { renew(options?: { force?: boolean }): Promise<string> };

export function createApiClient(
  getToken: () => string | null,
  onUnauthorised: UnauthorisedHandler,
  renewer?: Renewer,
): AersetClient {
  const client = createClient<paths>({ baseUrl: apiBaseUrl() });

  const credential: Middleware = {
    async onRequest({ request }) {
      // The pre-flight. `renew()` decides whether anything is due — the clock
      // lives with the credential and not here — and shares ONE flight with
      // every other call this screen fires at the same time.
      if (renewer) await renewer.renew();
      const token = getToken();
      // `Bearer`, and no second scheme: `auth.py::current_principal` reads
      // `authorization` and refuses anything that does not start with
      // `Bearer `, then routes it to `_resolve_extension_token` by the `aex_`
      // prefix. Verified against that file, not assumed.
      if (token) request.headers.set('Authorization', `Bearer ${token}`);
      return request;
    },
    async onResponse({ response }) {
      if (response.status === 401) {
        // **A 401 is a QUESTION now and not a verdict.** Only a REFUSED renewal
        // unlinks; `network` and `renewed` leave the credential where it is, and
        // `nothing-to-renew` is a legacy credential, for which a 401 means
        // exactly what it always meant. With no renewer this is what this app
        // has always done.
        if (renewer) {
          const outcome = await renewer.renew({ force: true });
          if (outcome === 'unlinked' || outcome === 'nothing-to-renew') onUnauthorised();
        } else {
          onUnauthorised();
        }
      }
      // Nothing is returned ON PURPOSE. `openapi-fetch` 0.17 reads a returned
      // `Response` as «I replaced it» and, when it is the same object, throws
      // «onResponse: must return new Response() when modifying the response» —
      // which `fetch` then surfaces as a transport failure. Measured in the
      // simulator on 2026-09-10: every call, including the link itself, came
      // out as «No connection» with the API answering 200 on the wire. The
      // hook only LOOKS at the status; leaving it untouched is `undefined`.
    },
  };

  client.use(credential);
  return client;
}

/**
 * The human line of a refusal. The API answers RFC 7807 with the sentence in
 * `detail`, already in the reader's language (`principal.locale`), so the app
 * SHOWS it rather than writing its own — the same rule `apps/web/src/lib/api.ts`
 * follows, and the reason the refusal catalogue is a catalogue.
 *
 * **Except the 402** (build 5, 2026-10-01). The API's plan sentences end in
 * «Mejora de plan para…» or name the plans that open the door — written for
 * the web, where `/precios` is one click away. In an app that is the call to
 * action App Store guideline 3.1.1 and Google Play's payments policy forbid for
 * a subscription bought outside the store, so a 402 is said in the app's own
 * words (`common.planLimit`): what happened, never where or how to buy more.
 */
export function refusalText(error: unknown, fallback: string): string {
  if (isPlanLimit(error)) return copyFor(refusalLocale()).common.planLimit;
  if (error && typeof error === 'object' && 'detail' in error) {
    const detail = (error as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail) return detail;
    // A FastAPI 422 is a LIST of `{loc, msg, type}` whose `msg` is Pydantic's
    // English («Input should be a valid UUID…»): it is never shown, the
    // catalogue says it in the screen's language (2026-10-02 sweep).
    if (Array.isArray(detail)) return copyFor(refusalLocale()).common.invalidRequest;
  }
  return fallback;
}

/** A problem+json body whose `status` is 402: the plan's door, in any form. */
export function isPlanLimit(error: unknown): boolean {
  return !!error && typeof error === 'object' && (error as { status?: unknown }).status === 402;
}
