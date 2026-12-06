// SPDX-License-Identifier: AGPL-3.0-or-later
import { LEGAL_EN_REVISION as EN_REVISION, LEGAL_HOLDER } from '@/lib/config';

/**
 * The holder's identity, in ONE place (issue #210): the four legal pages import it from here, so
 * a change (the day Aerset becomes an S.L., the forecast of #189) reaches all four at once. Two
 * copies of an identity fact drift apart, and here a discrepancy is an infringement, not a bug.
 *
 * It comes from the deployment's configuration (`LEGAL_HOLDER_*`, see `lib/config.ts`), not from
 * the code: whoever runs this service is its holder. The official deployment sets the values in
 * its private ConfigMap.
 */
export const TITULAR = LEGAL_HOLDER;

/** Which identity fields the deployment did not set: the legal pages warn while any is missing. */
export const HOLDER_MISSING = (Object.keys(TITULAR) as (keyof typeof TITULAR)[]).filter(
  (k) => !TITULAR[k],
);

/**
 * The identity in ONE string, so it interpolates as ONE expression.
 *
 * Composing it in the template with several `{...}` in a row loses the spaces
 * between them — Astro's compiler trims the whitespace between expressions and
 * «Ortega,empresaria» came out on the page, seen by looking at it.
 */
export const OWNER_LINE =
  HOLDER_MISSING.length === 0
    ? `${TITULAR.nombre}, ${TITULAR.regimen}, NIF ${TITULAR.nif}, con domicilio en ${TITULAR.domicilio}`
    : '[titular sin configurar: el operador de este servicio debe definir LEGAL_HOLDER_*]';

/** The date the four pages print. It is touched when any of them is reviewed. */
export const LEGAL_ACTUALIZADO = '30 de septiembre de 2026';
/** The privacy policy's own date: it moves when THAT text moves (the OpenAI
 *  reserve of #272 did, on 2026-09-20) and the other three legal pages keep
 *  `LEGAL_ACTUALIZADO`, so a change to one does not stamp all four as revised. */
export const PRIVACY_UPDATED_ON = '20 de septiembre de 2026';

/**
 * `true` while the texts are still under review: paints the draft notice on the
 * four pages. It is turned off when Martin (or a lawyer) signs them off.
 *
 * **It used to be a `const = true` and since issue #96 it is a runtime
 * variable**, the only launch flag of the product that could not be thrown
 * without deploying: turning it off cost building the web image and deploying
 * both clusters, for a decision that is not technical. It is now a ConfigMap
 * key and Reloader restarts the pods when it changes.
 *
 * **It is read from `lib/config.ts` ONCE and re-exported here on purpose**:
 * this file is the one the legal pages own —the holder's identity, the date—
 * and the rest of the tree keeps importing it from here. Two doors to the same
 * value are two places where one of them can stop being looked at.
 */
export const LEGAL_EN_REVISION = EN_REVISION;
