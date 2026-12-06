// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Fills a public form's `recaptcha_token` on pressing its button.
 *
 * Google's script loads on that press and not with the page, so nobody who only
 * reads `/lista-de-espera` or `/contacto` talks to Google. If the script is
 * blocked or does not answer, the form goes out with an empty token: the API
 * refuses it and the page says where to write instead, with what was typed kept.
 *
 * The listener sits on `document` in the capture phase because the `ClientRouter`
 * swaps the page without re-running module scripts, and because it has to run
 * before the router's own `submit` listener.
 *
 * Both forms carry `data-astro-reload`, and that is what keeps this working: Google's
 * client cannot survive a `ClientRouter` swap in the same document. `execute()` stops
 * answering and throws `reCAPTCHA Timeout`, and removing its script and globals does
 * not reset it, because its timers and listeners stay alive (measured in stg). With a
 * native POST every press ends in a new document, so a document loads it only once.
 */
const ANSWER_LIMIT_MS = 8000;

interface Enterprise {
  ready(callback: () => void): void;
  execute(key: string, options: { action: string }): Promise<string>;
}

declare global {
  interface Window {
    grecaptcha?: { enterprise?: Enterprise };
  }
}

function loadClient(key: string): Promise<Enterprise> {
  return new Promise<Enterprise>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = `https://www.google.com/recaptcha/enterprise.js?render=${encodeURIComponent(key)}`;
    script.onload = () => {
      const enterprise = window.grecaptcha?.enterprise;
      if (enterprise) enterprise.ready(() => resolve(enterprise));
      else reject(new Error('recaptcha: no enterprise API'));
    };
    script.onerror = () => reject(new Error('recaptcha: script blocked'));
    document.head.append(script);
  });
}

function tokenFor(key: string, action: string): Promise<string> {
  const asked = loadClient(key).then((enterprise) => enterprise.execute(key, { action }));
  const late = new Promise<string>((_, reject) => {
    setTimeout(() => reject(new Error('recaptcha: no answer')), ANSWER_LIMIT_MS);
  });
  return Promise.race([asked, late]).catch(() => '');
}

export function watchRecaptchaForms(): void {
  document.addEventListener(
    'submit',
    (event) => {
      const form = event.target;
      if (!(form instanceof HTMLFormElement)) return;
      const { recaptchaKey: key, recaptchaAction: action, recaptchaDone: done } = form.dataset;
      const field = form.elements.namedItem('recaptcha_token');
      if (!key || !action || done || !(field instanceof HTMLInputElement)) return;

      event.preventDefault();
      event.stopImmediatePropagation();
      const button = form.querySelector<HTMLButtonElement>('button[type="submit"]');
      if (button) button.disabled = true;

      void tokenFor(key, action).then((token) => {
        field.value = token;
        form.dataset.recaptchaDone = '1';
        if (button) button.disabled = false;
        form.requestSubmit();
        // A token works once: a form still on screen has to ask for another.
        delete form.dataset.recaptchaDone;
        field.value = '';
      });
    },
    { capture: true },
  );
}
