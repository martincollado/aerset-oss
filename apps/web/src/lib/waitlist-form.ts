// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AstroGlobal } from 'astro';
import { api } from '@/lib/api';
import { errorMessage } from '@/lib/forms';
import { type Locale, localizedPath } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';
import { callerIp, type Outcome, tooMany, type WaitlistPolicy } from '@/lib/public-forms';
import { policyFor } from '@/lib/public-policy';

/**
 * What `/lista-de-espera` and its second rounds DO, for both of their addresses.
 *
 * Issue #155 for the behaviour, #226 for there being two addresses. The shared
 * plumbing and the reason there is one module per form are in
 * `lib/public-forms.ts`.
 */

/**
 * The per-IP window and cap. **This file is the SOURCE**, and
 * `aerset_domain/rate_limits.py::WAITLIST_PER_IP` is a mirror of it that
 * `test_rate_limits.py` crosses textually — the same technique as
 * `test_plan_limits_web.py`, because `shared-domain` cannot import TypeScript.
 *
 * Five an hour: signing up is an act done once, and whoever tries it six times
 * in an hour has either made a lot of mistakes or is not signing up. It cuts off
 * dead, unlike the API's global cap — cutting off ONE address takes the form
 * away from nobody else.
 */
const PER_IP_HOUR = 5;
const HOUR_S = 3600;

/** `/lista-de-espera` and `/en/lista-de-espera`. */
export async function runWaitlist(
  astro: AstroGlobal,
  locale: Locale,
): Promise<Outcome<WaitlistPolicy> & { typed: string }> {
  const t = copyFor(locale, 'waitlist');
  const here = '/lista-de-espera';
  const served = await policyFor<WaitlistPolicy>(
    (query) => api.get<WaitlistPolicy>(`/v1/public/waitlist${query}`),
    locale,
  );
  // A closed list paints what a missing policy paints: no form, and how to reach
  // us instead. The API refuses by itself, because it is public.
  const policy = served?.open === false ? null : served;

  let error: string | null = null;
  let typed = '';

  if (astro.request.method === 'POST' && policy !== null) {
    const form = await astro.request.formData();
    typed = String(form.get('email') ?? '');
    if (await tooMany(`waitlist:ip:${callerIp(astro)}`, PER_IP_HOUR, HOUR_S)) {
      error = t.errorTooMany;
    } else {
      try {
        await api.post('/v1/public/waitlist', {
          email: typed,
          source: String(form.get('source') ?? 'lista-de-espera').slice(0, 60),
          consent: form.get('consent') === 'si',
          recaptcha_token: String(form.get('recaptcha_token') ?? '').slice(0, 8192),
          // The language the sentence was SHOWN in, so the row freezes that one
          // and the confirmation mail is written in it.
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
 * `/lista-de-espera/baja` and `/en/lista-de-espera/baja`.
 *
 * **Here the `GET` DOES act**, the opposite of what the confirmation page does,
 * and the asymmetry is the decision: a mailbox scanner's click here costs
 * somebody a mail they can get back by signing up again in thirty seconds,
 * while there it would cost putting on the list somebody who never said yes.
 * It also has to be one click, because that is what the mail's
 * `List-Unsubscribe` header promises about this very address.
 *
 * It carries no policy and therefore no consent sentence: there is nothing to
 * agree to on the way OUT. That is why this page could be served in English on
 * the same day as the form — it is the last screen of a chain that now speaks
 * English from the first page to the mail.
 */
/**
 * The fields of the Van Westendorp study, as the form names them.
 *
 * **Names and not questions.** These are the seven column names of migration
 * 0073 travelling in a payload, i.e. DATA — the questions themselves live in
 * `components/WaitlistSurveyForm.astro`, which is the file
 * `test_van_westendorp_survey.py` reads and crosses word for word against
 * `aerset_domain/waitlist_survey.py`. Nothing here is copy and nothing here is
 * translated; what this list does is keep what somebody typed on the screen when
 * the submit is refused, which is `/lista-de-espera`'s rule.
 */
const SURVEY_FIELDS = [
  'price_too_expensive',
  'price_expensive',
  'price_bargain',
  'price_too_cheap',
  'bills_with_drone',
  'crew_mode',
  'jobs_per_month',
] as const;

/**
 * `/lista-de-espera/confirmar` and `/en/lista-de-espera/confirmar`.
 *
 * ## Two POSTs share one address, and the discriminator is a hidden field
 *
 * The page confirms and, below the confirmation, offers the pricing study of
 * #176. Both submit here, so `action=encuesta` is what tells them apart — the
 * shape the page has had since #176 and which does not move with this migration.
 *
 * ## The token is ruled by THE BODY and never by the URL
 *
 * The `ClientRouter` rewrites the address when it intercepts the submit and can
 * drop the query along the way, so a re-render reading `?t=` would paint an
 * empty token into the next form and the retry would answer «invalido» to
 * whoever had just typed it right. It was seen sending the survey with an
 * unreadable price and retrying. The query only feeds the initial `GET`, which
 * is the one moment when there is no body to read from.
 *
 * There is no PRG either: a `redirect` would have to carry that token in the
 * URL to be able to repaint, and it is a credential — it would end up in the
 * history, in the `Referer` and in every access log on the way.
 *
 * ## The locale is only for OUR OWN refusal
 *
 * An `ApiError` carries a `detail` written by whoever refused and it is printed
 * exactly as it arrives: those 422s are the strings appendix F5 measured as
 * still having no stable key. The locale governs the one sentence this side
 * composes, which is the fallback when nothing came back at all.
 */
export async function runWaitlistConfirm(
  astro: AstroGlobal,
  locale: Locale,
): Promise<{
  token: string;
  state: string | null;
  failure: boolean;
  survey: string | null;
  surveyError: string | null;
  values: Record<string, string>;
}> {
  let token = (astro.url.searchParams.get('t') ?? '').trim();
  const idle = {
    token,
    state: null,
    failure: false,
    survey: null,
    surveyError: null,
    values: {} as Record<string, string>,
  };
  if (astro.request.method !== 'POST') return idle;

  const form = await astro.request.formData();
  const sent = String(form.get('token') ?? '').trim();
  if (sent) token = sent;

  if (String(form.get('action') ?? '') === 'encuesta') {
    const values = Object.fromEntries(SURVEY_FIELDS.map((c) => [c, String(form.get(c) ?? '')]));
    try {
      const r = await api.post<{ estado: string }>('/v1/public/waitlist/survey', {
        token: sent,
        ...values,
      });
      return { ...idle, token, survey: r.estado, values };
    } catch (e) {
      const t = copyFor(locale, 'waitlistConfirm');
      return {
        ...idle,
        token,
        values,
        surveyError: errorMessage(e, locale, t.surveyErrorGeneric),
      };
    }
  }

  try {
    const r = await api.post<{ estado: string }>('/v1/public/waitlist/confirm', { token: sent });
    return { ...idle, token, state: r.estado };
  } catch {
    // The verdict is dropped on purpose: a failure here is our side, not a token
    // being refused, and the page has to offer a retry rather than a verdict it
    // never received.
    return { ...idle, token, failure: true };
  }
}

export async function runUnsubscribe(
  astro: AstroGlobal,
): Promise<{ state: string | null; failure: boolean }> {
  const token = (astro.url.searchParams.get('t') ?? '').trim();
  if (!token) return { state: null, failure: false };
  try {
    const r = await api.post<{ estado: string }>('/v1/public/waitlist/unsubscribe', { token });
    return { state: r.estado, failure: false };
  } catch {
    return { state: null, failure: true };
  }
}
