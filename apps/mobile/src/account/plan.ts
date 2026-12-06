// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';

/**
 * THE PLAN, as the studio prints it — and NOT a fourth copy of what is paid for.
 *
 * Mirrors section `03` of `apps/web/src/pages/studio/ajustes/index.astro`.
 *
 * ## Why this file holds no table of capabilities
 *
 * `DESIGN.md` («Lo que el plan no incluye se dice en GRIS, y se dice antes»)
 * closes with the rule: nothing on a screen decides what is paid for. The web
 * reads `lib/capacidades.ts` → `planes.ts` → `entitlements.py`, tied row by row
 * by `test_plan_limits_web.py`. That chain has one property this app cannot
 * borrow: a test that crosses it. A table copied here would not fall out of step
 * one day — it would be born out of step and nothing would say so, which is
 * literally the failure `capacidades.ts` exists to remove (`/studio/normativa`
 * painted a Basic the whole «regla propia» form and answered it with a 402).
 *
 * So the phone reads ONLY what `/v1/tenant` itself reports: the plan's name and
 * its counters. A counter whose cap is **0** is the API's own «no incluido»,
 * computed from `limits_for(plan)` at serving time — and since build 5 the
 * phone does not draw it at all (see `included()` below): the app says what the
 * studio HAS, never what it could buy.
 *
 * **What that leaves out, said out loud**: the boolean capabilities with no
 * counter behind them — publishing on the board, reading a document's expiry by
 * OCR, the unbranded storyboard — travel on no route at all. Where one is hit
 * the API answers 402, and the phone paints ITS OWN sentence for it
 * (`refusalText` in `src/api/client.ts`) rather than the API's, which names the
 * plans that open the door — a sales line the stores do not allow in an app.
 */
export type Tenant = components['schemas']['TenantOut'];
export type UsageItem = components['schemas']['UsageItem'];

/**
 * The counters, in the order the studio paints them: the volume caps first and
 * then what resets on the 1st. It mirrors `capacidades.ts::counterOrder()`.
 *
 * **`members` is in this list and is not in the web's**, and that is a deviation
 * with a reason: the studio prints the member cap inside its «Equipo» section,
 * which this app has no counterpart for at all. Left out here it would be the
 * only plan cap in the product that no screen on a phone says out loud, and «la
 * primera noticia del tope es el 402» is the failure issue #65 is about.
 *
 * A key the API answers with and this list does not know is NOT dropped: it is
 * appended at the end by `counters()`, wearing its raw key. Louder than silence,
 * and the same choice `counterLabel` makes for a label it has not been told
 * about.
 */
export const COUNTER_ORDER: readonly string[] = [
  'projects',
  'locations',
  'equipment',
  'portfolio_pieces',
  'clients',
  'members',
  'shoots_per_month',
  'agent_queries_per_month',
  'document_ocr_per_month',
  'storyboard_generations_per_month',
];

export type Counter = {
  key: string;
  used: number;
  limit: number | null;
  /**
   * A cap of **0** is «this is not in the plan», which is not «llevas 0».
   * Painting it as «4/0» reads as a bug — and that 4 does exist: they are reads
   * from when the plan did include it.
   */
  notIncluded: boolean;
};

/** Every counter the API answered with, in the studio's order. */
export function counters(tenant: Tenant): Counter[] {
  const usage = tenant.usage as Record<string, UsageItem>;
  const known = COUNTER_ORDER.filter((key) => usage[key] !== undefined);
  const unknown = Object.keys(usage).filter((key) => !COUNTER_ORDER.includes(key));
  const rows: Counter[] = [];
  for (const key of [...known, ...unknown]) {
    const item = usage[key];
    // `known` was filtered on presence and `unknown` came out of the same
    // object, so this cannot be missing — the check is what `noUncheckedIndexed
    // Access` asks for and it costs nothing.
    if (!item) continue;
    rows.push({ key, used: item.used, limit: item.limit, notIncluded: item.limit === 0 });
  }
  return rows;
}

/**
 * What the plan INCLUDES: every counter whose cap is not 0.
 *
 * Since build 5 (2026-10-01) the phone says what the studio HAS and nothing
 * about what it lacks. App Store guideline 3.1.1 and Google Play's payments
 * policy forbid an app from steering towards a digital subscription bought
 * outside the store, and a list of «what your plan does not include» is that
 * steer with the price taken off. A capped-at-0 counter is simply not drawn.
 */
export function included(tenant: Tenant): Counter[] {
  return counters(tenant).filter((counter) => !counter.notIncluded);
}
