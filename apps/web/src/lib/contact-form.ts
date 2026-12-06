// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AstroGlobal } from 'astro';
import { api } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { type Locale, localizedPath } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';
import { type ContactPolicy, callerIp, type Outcome, tooMany } from '@/lib/public-forms';
import { policyFor } from '@/lib/public-policy';

/**
 * What `/contacto` and `/contacto/validar` DO, for both of their addresses.
 *
 * Issue #216 for the behaviour, #226 for there being two addresses. The shared
 * plumbing and the reason there is one module per form are in
 * `lib/public-forms.ts`.
 *
 * **There is no cap written in this file and there must not be.** Unlike the
 * waiting list, the contact form's per-IP number comes from the POLICY: it is
 * the same one the API applies, and asking for it is what avoids one more entry
 * in `aerset_domain/rate_limits.py`, whose list of mirrors may only shrink.
 * `test_rate_limits.py` reads this file to check both halves of that — that the
 * number is not copied here, and that it is asked for and USED, because with no
 * number at all the first check would pass by vacuity.
 *
 * With no policy there is no cap either, which is the second reason the form is
 * not painted then — and it fails on the right side.
 */

/** What the contact form keeps on screen when the submit fails. */
export interface ContactTyped {
  name: string;
  email: string;
  message: string;
}

/** `/contacto` and `/en/contacto`. */
export async function runContact(
  astro: AstroGlobal,
  locale: Locale,
): Promise<Outcome<ContactPolicy> & { typed: ContactTyped }> {
  const t = copyFor(locale, 'contact');
  const here = '/contacto';
  const policy = await policyFor<ContactPolicy>(
    (query) => api.get<ContactPolicy>(`/v1/public/contacto${query}`),
    locale,
  );

  let error: string | null = null;
  const typed: ContactTyped = { name: '', email: '', message: '' };

  if (astro.request.method === 'POST' && policy) {
    const form = await astro.request.formData();
    typed.name = String(form.get('name') ?? '');
    typed.email = String(form.get('email') ?? '');
    typed.message = String(form.get('message') ?? '');
    if (
      await tooMany(`contacto:ip:${callerIp(astro)}`, policy.limite_ip_hora, policy.ventana_ip_s)
    ) {
      error = t.errorTooMany;
    } else {
      try {
        await api.post('/v1/public/contacto', {
          name: typed.name,
          email: typed.email,
          message: typed.message,
          source: String(form.get('source') ?? 'contacto').slice(0, 60),
          recaptcha_token: String(form.get('recaptcha_token') ?? '').slice(0, 8192),
          // See the waiting list: the language of the sentence that was shown.
          locale,
        });
        return {
          redirect: astro.redirect(`${localizedPath(locale, here)}?hecho=1`, 303),
          policy,
          error: null,
          typed,
          done: false,
        };
      } catch (e) {
        error = errorMessage(e, locale, t.errorGeneric);
      }
    }
  }

  return {
    policy,
    error,
    typed,
    done: astro.url.searchParams.get('hecho') === '1',
  };
}

/**
 * `/contacto/validar` and `/en/contacto/validar`.
 *
 * **The `GET` does not validate: it shows a button.** Many corporate mailboxes
 * run a scanner that opens every link of an incoming mail, and a validation a
 * robot can give proves neither of the two things this round exists to prove —
 * that the mailbox belongs to whoever it says, and that there is a person
 * behind it.
 *
 * **In a `POST` the token is ruled by the BODY and never by the URL**, and that
 * is no nicety: the `ClientRouter` rewrites the address when it intercepts the
 * submit and can drop the query on the way, so a re-render reading `?t=` would
 * paint an empty token into the next form and answer «invalido» to somebody who
 * had just clicked right. The query only feeds the initial `GET`, which is the
 * one moment with no body to read from.
 */
export async function runContactValidate(
  astro: AstroGlobal,
): Promise<{ state: string | null; failure: boolean; token: string }> {
  let token = (astro.url.searchParams.get('t') ?? '').trim();
  if (astro.request.method !== 'POST') return { state: null, failure: false, token };

  const form = await astro.request.formData();
  const sent = String(form.get('token') ?? '').trim();
  if (sent) token = sent;
  try {
    const r = await api.post<{ estado: string }>('/v1/public/contacto/validar', { token: sent });
    return { state: r.estado, failure: false, token };
  } catch {
    // The verdict is dropped on purpose: an `ApiError` here is our side
    // failing, not a token being refused, and the page has to offer a retry
    // rather than a verdict it did not receive.
    return { state: null, failure: true, token };
  }
}
