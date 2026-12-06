// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The structured-data graph of a MARKETING page, composed once for both locales.
 *
 * `lib/jsonld.ts` holds the node builders and imports nothing, which is what makes
 * them unit-testable. This file is the layer above: it knows which nodes a
 * marketing page publishes and where the product's own facts come from
 * (`CONTACT_EMAIL`, the chrome's description), so `pages/precios.astro` and
 * `pages/en/precios.astro` cannot drift into publishing two different graphs for
 * the same document.
 *
 * That pairing is the whole reason it exists: every translated page in this tree
 * is TWO files, and a graph written inline in each is a graph that gets fixed in
 * one of them.
 */

import { CONTACT_EMAIL } from '@/lib/constants';
import type { Locale } from '@/lib/i18n';
import { chromeFor } from '@/lib/i18n/messages';
import {
  breadcrumbs,
  type JsonLd,
  organization,
  type PlanOffer,
  softwareApplication,
  website,
} from '@/lib/jsonld';

/**
 * The two nodes EVERY marketing page carries, plus the breadcrumb of this one.
 *
 * `Organization` and `WebSite` are repeated on every page ON PURPOSE, and that is
 * not duplication: they carry a stable `@id`, so a consumer that fetched three
 * pages resolves them to ONE entity rather than to three organisations that happen
 * to share a name. What would be duplication is two different descriptions of the
 * same `@id`, which is why the text comes from the chrome catalogue
 * (`chrome.siteDescription`) and not from each page's own prose.
 *
 * `breadcrumbs` is omitted for the home page: a trail of one item whose only entry
 * is the page you are on says nothing, and Google drops a single-element
 * `BreadcrumbList` anyway.
 */
export function marketingGraph(input: {
  origin: string;
  locale: Locale;
  /** The page's own address, absolute. Composed by the caller from `Astro.url`. */
  url: string;
  /** `[]` on the home page. Each entry is `{ name, url }`, root first. */
  trail?: readonly { readonly name: string; readonly url: string }[];
}): JsonLd[] {
  const chrome = chromeFor(input.locale);
  const description = chrome.siteDescription;

  const nodes: JsonLd[] = [
    organization({
      origin: input.origin,
      name: 'Aerset',
      description,
      email: CONTACT_EMAIL,
      logoPath: '/og.jpg',
    }),
    website({ origin: input.origin, name: 'Aerset', description, locale: input.locale }),
  ];

  if (input.trail && input.trail.length > 1) nodes.push(breadcrumbs(input.trail));
  return nodes;
}

/**
 * `/precios`, which is the only page that publishes a PRICE.
 *
 * The offers come from the catalogue the page already read — `PlanOption[]` out of
 * `/v1/billing/plans`, i.e. out of Stripe — and they are handed in rather than read
 * here, so the amount in the JSON-LD is the same photo as the amount on the
 * tickets. `planes.ts` already wrote that sentence for the tickets and the
 * calculator; this is its third reader.
 *
 * ## The monthly amount and not the annual one, decided
 *
 * A plan has two prices and `offers` has one slot per `Offer`. The page defaults
 * to monthly (`?anual` opts in), so monthly is what a result would quote — and a
 * structured-data price that did not match the number on the page is worse than
 * none. Emitting both would need two `Offer`s per plan distinguished by a
 * `priceSpecification.billingDuration`, which nothing that reads this consumes
 * today; it is written down here rather than done, so the next person decides it
 * with the same facts.
 *
 * ## FREE is the one literal amount, and it is not a Stripe amount
 *
 * Stripe has no Price object for it because there is nothing to charge, so `0` is
 * the plan's definition and not a transcription. `entitlements.py` says the plan
 * exists and `PLANES` names it.
 *
 * A plan whose `month_cents` is `null` is DROPPED and never emitted as free: null
 * means «Stripe has no price for that interval, or could not be read», and
 * announcing a paid plan as free is the worst direction for this particular lie.
 */
export function pricingGraph(input: {
  origin: string;
  locale: Locale;
  url: string;
  /** `{ key, name }` from `PLANES`, and the cents Stripe charges monthly. */
  plans: readonly { readonly key: string; readonly name: string; readonly cents: number | null }[];
}): JsonLd[] {
  const nodes = marketingGraph({
    origin: input.origin,
    locale: input.locale,
    url: input.url,
    trail: [
      { name: 'Aerset', url: `${input.origin}/` },
      { name: 'Precios', url: input.url },
    ],
  });

  const offers: PlanOffer[] = input.plans.map((plan) => ({
    name: plan.name,
    cents: plan.key === 'FREE' ? 0 : plan.cents,
    url: input.url,
  }));

  nodes.push(
    softwareApplication({
      origin: input.origin,
      name: 'Aerset',
      description: chromeFor(input.locale).siteDescription,
      offers,
      currency: 'EUR',
    }),
  );
  return nodes;
}
