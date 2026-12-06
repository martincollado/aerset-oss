// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Who is in front of a public form or of the search box, as far as we can HONESTLY tell.
 *
 * Finding of the wave-50 security pass. Three per-IP caps of this product key
 * their bucket on an IP —`/api/geocode`, `/lista-de-espera` and `/contacto`—
 * and all three read it the same way, with the same one-liner written twice:
 *
 *     (headers.get('x-forwarded-for') ?? '').split(',')[0].trim()
 *
 * **The left-most entry of `X-Forwarded-For` is written by whoever is calling.**
 * Every proxy in the chain APPENDS the address it saw, so a client that sends
 * its own `X-Forwarded-For: 198.51.100.9` gets that value preserved on the left with
 * the real hops added after it. Rotating that string rotates the bucket key, so
 * a per-IP cap keyed on it is a cap on a value the caller chooses.
 *
 * ## What it costs, said in full, because the answer decided the shape of this
 *
 * It is the THIRD layer of three in every case, and the other two do not read a
 * header at all:
 *
 *  - the waiting list and the contact form enforce a per-address cooldown
 *    **inside the very statement that writes the row** and a global daily cap
 *    that CUTS (issues #155 and #216, migrations 0067 and 0085);
 *  - the geocoder has a global daily quota past which the public search asks for
 *    an account (`GLOBAL_PER_DAY`).
 *
 * So spoofing this defeats the layer that spreads the load, not the one that
 * bounds the harm. That is why it was filed as a finding and not as a blocker —
 * and also why the fix must not be bought at the price of making the cap
 * COARSER, which is the trap below.
 *
 * ## The trap: the safe-looking fix takes the product down
 *
 * The textbook answer is «read the chain from the right, skipping the proxies
 * you trust». It needs a NUMBER — how many hops are ours — and that number is
 * different per environment and cannot be guessed:
 *
 *  - too FEW hops skipped and the caller's own prefix is still in play, i.e.
 *    nothing changed;
 *  - too MANY and the bucket keys on our own load balancer, so every visitor
 *    shares one counter of thirty searches an hour. That is not a tightened
 *    limit, it is an outage — and for `/api/geocode` it is precisely the
 *    «off switch handed to the attacker» that `rate_limits.py` rejected in
 *    writing.
 *
 * **Measured on 2026-08-25, and the two environments are not the same shape:**
 *
 *     dig +short @<public-resolver>lowlevel.now      → 198.51.100.10, 198.51.100.11   (Cloudflare)
 *     dig +short @<public-resolver>lowlevel.studio   → 203.0.113.11                    (Google, direct)
 *     dig +short NS lowlevel.studio         → coen/pat.ns.cloudflare.com      (DNS only)
 *
 * So staging is behind Cloudflare (the tunnel of issue #237) and **production
 * is not**: Cloudflare is its DNS and nothing else, the record is not proxied,
 * and traffic goes straight to the Google front end in front of the borrowed
 * cluster.
 *
 * ## Hence: one header where it is guaranteed, and no guessing where it is not
 *
 * On a zone Cloudflare proxies, `CF-Connecting-IP` is written by the edge and
 * **a client-supplied one is discarded there**, so it cannot be forged from
 * outside. That is the whole reason it is preferred, and the same reason it is
 * trusted ONLY on the zones we have measured to be proxied: sent straight at an
 * unproxied origin it is just another header the caller controls, so trusting
 * it everywhere would ADD a spoofable input to production rather than remove
 * one.
 *
 * The zone is the discriminator and not `ENVIRONMENT`, because what is being
 * asserted is «this name is proxied», which is a fact about DNS. The day
 * `lowlevel.studio` goes behind the proxy, this list grows by one line and
 * production is fixed with it — and until then production keeps EXACTLY the
 * behaviour it has today, on purpose: an unmeasured change to a live cap is how
 * the search box dies for everybody.
 *
 * ## What is still open, with the command that answers it
 *
 * Production's per-IP buckets stay keyed on a caller-controlled string. Closing
 * it needs the hop count of the real chain, which cannot be read from a laptop
 * because nothing echoes the received headers (`observability.py` deliberately
 * logs neither headers nor the IP). Answering it is one measurement: expose the
 * chain once from inside the pod for a single request —
 *
 *     kubectl --context $CTX_PRO -n aerset debug ... # or a one-off echo route
 *
 * — count the entries that our own ingress appended, and only then write the
 * offset here. Two hops on paper (the Google front end, then Envoy) is a guess
 * and this file does not ship guesses.
 */

/**
 * Zones whose DNS records are PROXIED by Cloudflare, measured and dated above.
 * Production (`aerset.com`, `lowlevel.studio`) joined on the Cloudflare Tunnel cut of
 * 2026-11 (the edge plan of the deployment repo): the origin has no public
 * entry left (the cloud load balancer is retired), so `CF-Connecting-IP` there is written by
 * the edge. Ship this only AFTER that zone's records point at the tunnel.
 *
 * A suffix match, so `api.lowlevel.now` and every tenant subdomain of a
 * proxied zone are covered by one entry. Adding a zone here is a claim about
 * that zone's DNS: check it with `dig` before writing it, the way this list was
 * written.
 */
export const CLOUDFLARE_PROXIED_ZONES = [
  'lowlevel.now',
  'aerset.app',
  'aerset.com',
  'lowlevel.studio',
];

/** What every one of these buckets falls back to when there is no header at all. */
export const UNKNOWN_CALLER = 'desconocida';

/** Whether `host` sits inside a zone we have measured to be proxied by Cloudflare. */
export function isCloudflareProxied(host: string): boolean {
  const name = host.toLowerCase().split(':')[0];
  return CLOUDFLARE_PROXIED_ZONES.some((zone) => name === zone || name.endsWith(`.${zone}`));
}

/**
 * The value a per-IP bucket is keyed on.
 *
 * Takes the two things every Astro route already has rather than an
 * `AstroGlobal`, so the same function serves a page and an `APIContext` —
 * `/api/geocode` is the second one and it used to carry its own copy of the
 * one-liner. One decision, one place; `test_rate_limits.py` fails if a second
 * reader of the raw header appears.
 */
export function callerIp(ctx: { url: URL; request: Request }): string {
  if (isCloudflareProxied(ctx.url.hostname)) {
    const edge = (ctx.request.headers.get('cf-connecting-ip') ?? '').trim();
    // No `X-Forwarded-For` fallback INSIDE this branch on purpose: on a proxied
    // zone the header is always there, so its absence means the request did not
    // come through the edge — and falling back to the header the caller writes
    // would hand back exactly what this branch exists to take away.
    if (edge) return edge;
    // Proxied zone and NO edge header: the request did not come through Cloudflare (it
    // reached the origin directly), so the only address on offer is the one the caller
    // writes. One shared bucket for all of them, never the forged value (issue #543): an
    // attacker who bypasses the edge gets ONE counter of thirty searches an hour for the
    // whole bypass population, not a fresh bucket per forged `X-Forwarded-For`.
    return UNKNOWN_CALLER;
  }
  // Unproxied origins keep today's reading, spoofable and knowingly so. See the
  // header: the alternative needs a number nobody has measured yet, and getting
  // it wrong takes the search box down for everyone at once.
  return (ctx.request.headers.get('x-forwarded-for') ?? '').split(',')[0].trim() || UNKNOWN_CALLER;
}
