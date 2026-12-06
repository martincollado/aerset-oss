// SPDX-License-Identifier: AGPL-3.0-or-later
import { pool } from '@/lib/auth';
import type { ServedPolicy } from '@/lib/public-policy';

/**
 * The plumbing the two public forms share. Issue #226.
 *
 * `/lista-de-espera` and `/contacto` each exist at two addresses now —the
 * unprefixed Spanish one and `/en/…`— and their four route files are a few
 * lines each, which is the whole shape of adding a language to a page in this
 * repository (`lib/i18n/messages.ts`, step 4). The work behind them lives in
 * `waitlist-form.ts` and `contact-form.ts`, one module per form, and what is
 * here is only what BOTH need.
 *
 * ## Why one form per module, and it is not tidiness
 *
 * `aerset_domain/rate_limits.py` is the registry of every cap in the product
 * and `test_rate_limits.py` reads the FILES it names, textually: it crosses the
 * waiting list's five-an-hour against the constant, and it checks that the
 * contact form carries no cap written into it at all, because that number is
 * served by the API. Both forms in one module would put the waiting list's
 * `const PER_IP_HOUR = 5` inside the file the second guard scans — and a guard
 * that has to be loosened to stop accusing the right thing is a guard on its way
 * to seeing nothing.
 *
 * ## And why the work is not in a component
 *
 * Because a component cannot do the one thing these pages have to do:
 * `Astro.redirect` has to be RETURNED by the route, so the PRG that every
 * mutation in this repository uses only works from the page itself. The routes
 * keep the two lines they must own — calling their runner and returning its
 * `redirect` — and everything else lives once.
 *
 * ## Nothing about the language is decided in any of the three
 *
 * The locale arrives already resolved from the ROUTE and is passed on: to the
 * policy request (see `lib/public-policy.ts`), to the `POST` that writes the
 * row, and to the address the redirect lands on. A public form's language has
 * to be the one in its address, because that is the one on the screen.
 */

/**
 * The per-IP brake, on the traffic light that already exists (`app_rate_hit`,
 * migration 0036).
 *
 * It lives on the WEB and not in the API for a mechanical reason: the API sees
 * the IP of the web's pod, not that of whoever fills in the form (ADR-007). The
 * header is set by the ingress.
 *
 * **If the database does not answer it lets through**, as in `/api/geocode`:
 * this traffic light protects somebody else's mailbox, and the real door —the
 * double confirmation and the per-address cooldown— is in the very statement
 * that writes the row, which also writes nothing if the database is down.
 */
export async function tooMany(bucket: string, limit: number, windowS: number): Promise<boolean> {
  try {
    const { rows } = await pool.query<{ app_rate_hit: number }>('SELECT app_rate_hit($1, $2)', [
      bucket,
      windowS,
    ]);
    return rows[0].app_rate_hit > limit;
  } catch {
    return false;
  }
}

/**
 * Whoever is in front of the form, as far as we can honestly tell.
 *
 * Re-exported and not implemented here since 2026-08-25: the derivation moved to
 * `lib/client-ip.ts`, which is the ONE place that decides which header may be
 * believed and why — this file used to carry one copy of the one-liner and
 * `/api/geocode` the other, so the same spoofable reading was written twice.
 * The two callers of the brake keep importing it from here, because what they
 * ask for is «the caller», not «which header».
 */
export { callerIp } from '@/lib/client-ip';

/** The waiting list's policy: the served sentence plus the three deadlines. */
export type WaitlistPolicy = ServedPolicy & {
  confirmacion_horas: number;
  conservacion_sin_confirmar_dias: number;
  conservacion_confirmados_dias: number;
  open?: boolean;
  recaptcha_site_key?: string;
};

/** The contact form's: the served sentence, the caps and the four deadlines. */
export type ContactPolicy = ServedPolicy & {
  nombre_max: number;
  mensaje_max: number;
  validacion_horas: number;
  conservacion_sin_validar_dias: number;
  conservacion_validados_sin_contestar_dias: number;
  conservacion_contestados_dias: number;
  limite_ip_hora: number;
  ventana_ip_s: number;
  recaptcha_site_key?: string;
};

/**
 * What a route needs in order to paint one of these forms.
 *
 * `redirect` is the PRG and has to be returned by the page — see the header.
 * `policy` being `null` is not an error state: it is the state in which the
 * form is not painted at all, and both pages say why.
 */
export interface Outcome<P> {
  redirect?: Response;
  policy: P | null;
  error: string | null;
  done: boolean;
}
