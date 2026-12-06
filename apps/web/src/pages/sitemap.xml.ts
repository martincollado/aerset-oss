// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * `/sitemap.xml` → 301 to `/sitemap-index.xml`.
 *
 * It exists because that is the address people and tools type. Search Console
 * and Bing Webmaster Tools both prefill it, and so does everybody who has ever
 * submitted a sitemap by hand — so leaving it a 404 means the owner's first
 * attempt at the one manual step this wave asks of them fails, for no reason.
 *
 * A 301 and not a copy of the index: two addresses serving the same XML is the
 * same duplicate the `www` redirect exists to avoid (`lib/hosts.ts`), and a
 * sitemap that exists at two addresses is one a crawler may fetch twice and
 * report as two submissions. 301 because this will not move again — the index is
 * what `robots.txt` names, and that is the canonical address.
 */

import type { APIRoute } from 'astro';
import { SITEMAP_INDEX } from '@/lib/seo';

export const prerender = false;

export const GET: APIRoute = ({ redirect }) => redirect(SITEMAP_INDEX, 301);
