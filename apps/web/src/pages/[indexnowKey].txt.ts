// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * `/<key>.txt` — how IndexNow proves we own this host. Wave 83.
 *
 * IndexNow's ownership proof is a file at the root whose NAME is the key and whose
 * BODY is the key. It is served here rather than dropped into `public/` for the
 * reason every surface of this wave is an endpoint: the value differs per
 * environment and lives in a ConfigMap, so a static file would be one key baked
 * into one image for three clusters — and rotating it would cost an image build
 * instead of one ConfigMap key.
 *
 * ## A DYNAMIC route and not a literal, which is what makes rotation free
 *
 * The file name IS the secret, so a literal route would mean the route's own path
 * changes when the key does — i.e. a code change for a rotation. With
 * `[indexnowKey].txt` the address follows the variable, and there is exactly ONE
 * place the value lives: `INDEXNOW_KEY`. `scripts/indexnow_ping.py` reads the same
 * variable and checks this file answers before it submits anything.
 *
 * ## It answers ONE address and 404s everything else, in constant time
 *
 * Without `INDEXNOW_KEY` there is nothing to prove and every request is a 404 —
 * which is the honest answer, because until the owner mints a key this site has no
 * IndexNow identity. With the key set, only the exact name answers.
 *
 * The comparison is TIMING-SAFE, and that deserves its reason rather than being
 * taken as ceremony: this route is a public oracle over a secret, and a naive
 * `===` on strings of different lengths returns on the first differing byte. The
 * key is low-value — whoever holds it can ask Bing to re-crawl OUR pages and
 * nothing else — so this is not the difference between safe and unsafe; it is that
 * an oracle we publish on purpose should not also be a cheap one. Node's
 * `timingSafeEqual` **throws on a length mismatch** (the trap `lib/notice-token.ts`
 * already documents), so the lengths are compared first and the answer for a wrong
 * length is the same 404.
 *
 * ## It is NOT in the sitemap and NOT in robots.txt
 *
 * A sitemap entry is a request to index, and this is a proof file for one
 * consumer. It is not `Disallow`ed either: hiding it would be pointless — the
 * whole design is that a third party can fetch it — and a `Disallow` naming the
 * key would publish the key in the one file everybody reads.
 */

import { timingSafeEqual } from 'node:crypto';
import type { APIRoute } from 'astro';
import { INDEXNOW_KEY } from '@/lib/config';

export const prerender = false;

/** The same 404 for every miss, so the route says only «that is not the name». */
const notFound = () =>
  new Response('Not found', {
    status: 404,
    headers: { 'Content-Type': 'text/plain; charset=utf-8' },
  });

export const GET: APIRoute = ({ params }) => {
  const key = INDEXNOW_KEY;
  // No key configured is not an error state: this site simply has no IndexNow
  // identity yet, and saying so with a 404 is what a verifier expects.
  if (!key) return notFound();

  const asked = params.indexnowKey ?? '';
  const a = Buffer.from(asked, 'utf8');
  const b = Buffer.from(key, 'utf8');
  // Lengths first: `timingSafeEqual` throws when they differ, and a throw here
  // would be a 500 that tells a prober the length was wrong.
  if (a.length !== b.length || !timingSafeEqual(a, b)) return notFound();

  return new Response(key, {
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      // No caching. The file exists so a verifier can confirm ownership NOW, and a
      // cached copy of a rotated key is the one way this proof can go stale.
      'Cache-Control': 'no-store',
    },
  });
};
