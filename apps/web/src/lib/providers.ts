// SPDX-License-Identifier: AGPL-3.0-or-later
import {
  APPLE_CLIENT_ID,
  APPLE_CLIENT_SECRET,
  GOOGLE_CLIENT_ID,
  GOOGLE_CLIENT_SECRET,
  META_CLIENT_ID,
  META_CLIENT_SECRET,
} from '@/lib/config';

/**
 * What you sign in to Aerset with, in ONE place (issue #228).
 *
 * Three readers and none of them carries its own copy: `lib/auth.ts` registers
 * in Better Auth exactly the ones that are configured,
 * `pages/entrar/[provider].ts` accepts exactly those identifiers, and the three
 * sign-in screens paint exactly those buttons. With the list written three
 * times, the failure is not a compile error: it is a button leading to a
 * provider the server does not know, or —worse— a registered provider nobody
 * can click.
 *
 * ## With no credentials the provider DOES NOT EXIST, and that is the decision
 *
 * `DESIGN.md`: «un CTA a una puerta cerrada es peor que decir que la puerta
 * está cerrada». On a sign-in screen that is not aesthetics — whoever clicks an
 * Apple button with no Services ID configured gets a
 * `CLIENT_ID_AND_SECRET_REQUIRED` from Better Auth down the error path, and in
 * closed beta that path ends at `/acceso-limitado`, that is, on a page telling
 * them **their account** may not be invited. A configuration failure of ours
 * told as a problem of that person's.
 *
 * So it is decided once, here, by looking at whether the credential is there.
 * And **the absence is said out loud** (`proveedor_sin_configurar`, on loading
 * the module, which is the closest thing to a startup an Astro server has): a
 * provider that is not painted is indistinguishable from a provider nobody has
 * added, and that is exactly the class of silence this repository hunts.
 *
 * ## The identifier is BETTER AUTH's and not the trade name
 *
 * `facebook` and not `meta`: it is the `providerId` the plugin writes into the
 * `account."providerId"` column and the one that composes the return URL
 * (`/api/auth/callback/facebook`). Changing it for the brand name would force
 * translating it in Meta's console, in the entry route, in the data-deletion
 * callback of `apps/api` and in any future query over that table. The label
 * that gets read does say «Meta».
 */

/** The identifiers Better Auth knows, exactly as it writes them in `account`. */
export const PROVIDERS = ['google', 'apple', 'facebook'] as const;

export type ProviderId = (typeof PROVIDERS)[number];

export interface Provider {
  id: ProviderId;
  /** What is read on the button, with the TRADE name. */
  label: string;
  /** Whether there are credentials to register it. */
  configured: boolean;
}

/**
 * An expired Apple JWT gives no error at all until somebody clicks.
 *
 * Apple rejects the `client_secret` once its `exp` has passed, and what shows
 * up is a generic `invalid_code` in the callback: a failure that looks like
 * Apple's and is entirely a deadline of ours that went by. The `exp` travels in
 * the clear inside the JWT —it is base64url, not encrypted— so it can be read
 * with no dependency and without verifying the signature, which is not needed
 * here: nothing is being authenticated, a date of our own is being looked at.
 *
 * Returns `null` when it cannot be read. **Unreadable is not expired**: a
 * format we do not understand is logged differently and does NOT switch the
 * provider off, for the same reason `capacidades.ts` answers «no está cerrada»
 * when it does not know — switching the sign-in button off over a suspicion is
 * worse than the failure it is trying to avoid.
 */
export function appleClientSecretExpiry(jwt: string): Date | null {
  const parts = jwt.split('.');
  if (parts.length !== 3) return null;
  try {
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const payload = JSON.parse(atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, '='))) as {
      exp?: unknown;
    };
    if (typeof payload.exp !== 'number') return null;
    return new Date(payload.exp * 1000);
  } catch {
    return null;
  }
}

const CREDENTIALS: Record<ProviderId, { clientId: string; clientSecret: string }> = {
  google: { clientId: GOOGLE_CLIENT_ID, clientSecret: GOOGLE_CLIENT_SECRET },
  apple: { clientId: APPLE_CLIENT_ID, clientSecret: APPLE_CLIENT_SECRET },
  facebook: { clientId: META_CLIENT_ID, clientSecret: META_CLIENT_SECRET },
};

/**
 * A provider's credentials, for whoever has to register them.
 *
 * It is exported so that `lib/auth.ts` does not read `astro:env/server` again
 * on its own: with two readers, «configurado» and «registrado» can disagree,
 * and the shape of that disagreement is a button painted over a provider Better
 * Auth does not know — that is, a 404 from the plugin itself.
 */
export function credentialsFor(id: ProviderId): { clientId: string; clientSecret: string } {
  return CREDENTIALS[id];
}

const DISPLAY_NAMES: Record<ProviderId, string> = {
  google: 'Google',
  apple: 'Apple',
  facebook: 'Meta',
};

/** Whether both of the provider's values are set. */
export function isConfigured(id: ProviderId): boolean {
  const { clientId, clientSecret } = CREDENTIALS[id];
  return clientId.trim().length > 0 && clientSecret.trim().length > 0;
}

/** The providers that can really be used, in the order they are painted. */
export function availableProviders(): Provider[] {
  return PROVIDERS.filter(isConfigured).map((id) => ({
    id,
    label: DISPLAY_NAMES[id],
    configured: true,
  }));
}

/** The identifier arriving in the URL, or `null` if it is not one of ours. */
export function validProvider(value: string | undefined): ProviderId | null {
  const id = PROVIDERS.find((p) => p === value);
  if (!id) return null;
  return isConfigured(id) ? id : null;
}

// ── What is missing, said out loud ──────────────────────────────────────────
//
// Runs once, when the module is imported. It switches nothing off and it
// cannot: it is a log line so that «el botón de Apple no está» has a searchable
// cause instead of being a screen with one button fewer.
for (const id of PROVIDERS) {
  if (!isConfigured(id)) {
    console.error(
      'proveedor_sin_configurar',
      `provider=${id}`,
      'faltan las credenciales; su botón no se pinta y Better Auth no lo registra',
    );
  }
}

// Apple's deadline, looked at on startup and not the day somebody cannot get in.
if (isConfigured('apple')) {
  const expiry = appleClientSecretExpiry(APPLE_CLIENT_SECRET);
  if (expiry === null) {
    console.error(
      'apple_client_secret_ilegible',
      'no se ha podido leer el `exp` del JWT; el proveedor sigue encendido',
    );
  } else if (expiry.getTime() <= Date.now()) {
    console.error(
      'apple_client_secret_caducado',
      `exp=${expiry.toISOString()}`,
      'Apple rechazará el intercambio: hay que volver a firmar el JWT con la clave .p8',
    );
  }
}
