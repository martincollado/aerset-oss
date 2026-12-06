// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The storage add-on as Ajustes prints it (packs of 50 GB, F3 of #383).
 *
 * The AMOUNTS come from Stripe (`GET /v1/billing/storage-addon` reads the Price's
 * tiers): nothing here carries a price. What lives here is the arithmetic of a
 * VOLUME price — every pack at the tier of the total — and how a cent figure is
 * written, so the screen and `node --test` read the same function.
 *
 * NO imports, so an island and `node --test` can both take it.
 */

export interface StorageAddonTier {
  up_to: number | null;
  unit_cents: number;
}

export interface StorageAddon {
  available: boolean;
  reason: 'plan' | 'no_subscription' | 'trial' | 'discounted' | 'not_published' | 'status' | null;
  blocks: number;
  stripe_blocks: number | null;
  block_bytes: number;
  max_blocks: number;
  interval: 'month' | 'year' | null;
  tiers: StorageAddonTier[];
  currency: string;
  tax_behavior: string | null;
}

/** What `blocks` packs cost per interval under VOLUME pricing, in cents. */
export function addonCents(blocks: number, tiers: StorageAddonTier[]): number | null {
  if (blocks <= 0) return 0;
  for (const tier of tiers) {
    if (tier.up_to === null || blocks <= tier.up_to) return blocks * tier.unit_cents;
  }
  return null;
}

/** The tiers as ranges of packs: `1–3`, `4–19`, `20+`. */
export function tierRanges(
  tiers: StorageAddonTier[],
): { from: number; to: number | null; unitCents: number }[] {
  let from = 1;
  return tiers.map((tier) => {
    const range = { from, to: tier.up_to, unitCents: tier.unit_cents };
    if (tier.up_to !== null) from = tier.up_to + 1;
    return range;
  });
}

/** `12345` → `123,45 €` (es) / `€123.45` (en). Whole cents, never a float. */
export function euros(cents: number, locale: 'es' | 'en'): string {
  const whole = Math.floor(cents / 100);
  const frac = String(cents % 100).padStart(2, '0');
  return locale === 'es' ? `${whole},${frac} €` : `€${whole}.${frac}`;
}

/** The packs a form field asked for, or `null` when it is not a whole number in range. */
export function readBlocks(raw: string, max: number): number | null {
  const text = raw.trim();
  if (!/^\d{1,3}$/.test(text)) return null;
  const n = Number(text);
  return n >= 0 && n <= max ? n : null;
}
