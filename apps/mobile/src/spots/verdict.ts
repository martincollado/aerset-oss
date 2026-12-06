// SPDX-License-Identifier: AGPL-3.0-or-later
import type { SpotsMessages } from '@/i18n/messages';
import type { ChipTone } from '@/ui';

/**
 * THE VERDICT OF A SPOT, on a phone. It ADVISES; it never grants permission.
 *
 * `DESIGN.md` («El veredicto de un spot ASESORA, jamás afirma», #221 and #223)
 * fixes the wording of the six tones, and the words here are
 * `apps/web/src/components/spots/difficulty.ts`'s **verbatim, in both languages**
 * — «Sin señales en contra» and never «Libre», every sentence naming ENAIRE and
 * MITECO and ending by handing the check back to whoever is going to fly.
 *
 * ## This is the FIFTH copy of that table, and the reason is an API gap
 *
 * `test_proven_verdict.py` exists precisely to stop a fifth tone table appearing,
 * and its scope is `apps/web/src` — so this file does not trip it, which is a
 * blind spot and not a permission. The reason it had to be written anyway:
 *
 * - **No route serves these words.** `GET /v1/public/spots/vocabulary` carries the
 *   seven controlled lists and the awards table (`access_modes`, `environment`,
 *   `drone_types`, `obstacles`, `cautions`, `best_time`, `takeoff_flags`) and NOT
 *   the six verdicts — checked in `routes/spots.py::vocabulary` and in the
 *   `Vocabulary` model, not assumed. `SpotPin.difficulty` is a bare `string`.
 * - **The web's copy is unreachable from here.** `apps/web` is the root of its own
 *   pnpm workspace, which is finding 1 of `src/i18n/messages.ts`'s header.
 *
 * The fix is one line of API surface — the six labels and hints alongside the
 * other seven vocabularies, in the reader's language, the way the occurrence
 * vocabulary already arrives — and until then the honest thing is a copy that says
 * out loud that it is one. Reported as a gap for #263.
 *
 * ## The colour: NEUTRAL, all six, and that is the decision
 *
 * The web's six hexadecimals are **not tokens** and `test_web_tokens.py::PENDING`
 * names that file as the outstanding debt, with the reason: three of the six
 * meanings — «sin señales en contra», «fuera de nuestras fuentes», «sin
 * comprobar» — have no token in the brand yet, and its instruction is explicit:
 * «Do not translate them into tokens one at a time». Choosing five kit tones here
 * would be this app deciding a brand question in a second place, and the phone
 * would be the surface that answered it first.
 *
 * So the verdict chip carries INK and a hairline in `neutral`, and the LABEL is
 * what says the verdict — which is the rule that governs every surface that paints
 * one anyway: «todo sitio que pinte un punto de color pinta también la etiqueta;
 * el color a solas es una adivinanza». Nothing is lost but the shortcut.
 */
export const VERDICT_TONE: ChipTone = 'neutral';

/**
 * The word and the sentence for a stored verdict, with «Sin comprobar» as the
 * answer to anything unrecognised.
 *
 * Never `undefined`, for `difficulty.ts`'s own reason: a missing tone would leave
 * a blank label beside a chip. And what arrives here is **already degraded** — a
 * permissive verdict stored without its three checks is served as `desconocido`
 * by `aerset_domain.spots.displayable_verdict` — so this table decides nothing
 * about that and must not try to.
 */
export function verdictOf(
  difficulty: string | null | undefined,
  words: SpotsMessages,
): { label: string; hint: string } {
  const fallback = words.verdicts.desconocido;
  if (!fallback) throw new Error('the catalogue has no `desconocido` verdict');
  if (!difficulty) return fallback;
  return words.verdicts[difficulty] ?? fallback;
}

/**
 * Whether the community has checked the spot on the ground, as a chip.
 *
 * `verification` is the ONE state on a pin that `ok` fits without inventing
 * anything: it is operational state — somebody went and confirmed it — which is
 * exactly what `DESIGN.md` reserves that token for. Unverified is `neutral` and
 * not `warn`: a spot is BORN unverified, and painting the ordinary case amber
 * would make the ordinary case look like a problem.
 */
export function verificationChip(
  verification: string,
  words: SpotsMessages,
): { label: string; tone: ChipTone } {
  return verification === 'verified'
    ? { label: words.verified, tone: 'ok' }
    : { label: words.unverified, tone: 'neutral' };
}
