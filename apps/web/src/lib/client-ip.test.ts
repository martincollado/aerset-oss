// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  CLOUDFLARE_PROXIED_ZONES,
  callerIp,
  isCloudflareProxied,
  UNKNOWN_CALLER,
} from './client-ip.ts';

/**
 * Which header a per-IP bucket may be keyed on (wave-50 finding, issue #237).
 *
 * The FUNCTION is tested and not a route, because the decision is here: what a
 * page does with the value is the same either way, and what can go wrong is
 * trusting a header the caller writes. `client-ip.ts` imports nothing, so this
 * runs under `node --test` with no bundler — the same property that lets
 * `packages/numbers` and `hosts.ts` be tested at all.
 *
 * Two failure directions and neither is the other's mirror:
 *
 *  - **believing `CF-Connecting-IP` where nothing overwrites it** ADDS a
 *    spoofable input to production, which is worse than the bug being fixed;
 *  - **not believing it where Cloudflare does write it** leaves staging keyed on
 *    the caller's own string, which is the bug.
 *
 * So the zone list is the whole of it, and both directions are asserted.
 */

function request(headers: Record<string, string>): Request {
  return new Request('https://example.invalid/', { headers });
}

function ask(host: string, headers: Record<string, string>): string {
  return callerIp({ url: new URL(`https://${host}/precios`), request: request(headers) });
}

test('on a proxied zone the edge header wins over anything the caller wrote', () => {
  assert.equal(
    ask('lowlevel.now', {
      'cf-connecting-ip': '203.0.113.7',
      'x-forwarded-for': '198.51.100.9, 203.0.113.7',
    }),
    '203.0.113.7',
  );
});

test('the zone match covers its subdomains, which is where the tenants live', () => {
  assert.ok(isCloudflareProxied('api.lowlevel.now'));
  assert.ok(isCloudflareProxied('un-estudio.lowlevel.now'));
  assert.ok(isCloudflareProxied('LOWLEVEL.NOW'), 'a Host header is not case-sensitive');
  assert.ok(isCloudflareProxied('lowlevel.now:8443'), 'a port is not part of the name');
});

test('and it does NOT cover a name that merely ends in the same letters', () => {
  // The suffix is matched with its dot on purpose: `notlowlevel.now` is a
  // different registrable name and nothing of ours proxies it.
  assert.equal(isCloudflareProxied('notlowlevel.now'), false);
  assert.equal(isCloudflareProxied('aerset.nowhere.test'), false);
});

test('production is proxied since the Cloudflare Tunnel cut (2026-11)', () => {
  // aerset.com and lowlevel.studio point at the tunnel and the public load balancer is gone,
  // so the edge header is the only way a request can carry it.
  assert.ok(isCloudflareProxied('aerset.com'));
  assert.ok(isCloudflareProxied('api.aerset.com'));
  assert.ok(isCloudflareProxied('lowlevel.studio'));
  assert.equal(
    ask('aerset.com', { 'cf-connecting-ip': '203.0.113.7', 'x-forwarded-for': '198.51.100.4' }),
    '203.0.113.7',
  );
});

test('an unproxied name still ignores the edge header', () => {
  // On a name Cloudflare does not proxy, `CF-Connecting-IP` was written by whoever sent it.
  assert.equal(isCloudflareProxied('aerset.example'), false);
  assert.equal(
    ask('aerset.example', {
      'cf-connecting-ip': '203.0.113.7',
      'x-forwarded-for': '198.51.100.4',
    }),
    '198.51.100.4',
    'the forged edge header must not win where nothing overwrites it',
  );
});

test('on a proxied zone WITHOUT the edge header it does not fall back to the caller', () => {
  // The absence means the request did not come through the edge (it reached the origin
  // directly), so `X-Forwarded-For` is whatever the caller wrote. Every such request shares
  // ONE bucket: rotating the forged value must not mint a fresh counter (issue #543).
  assert.equal(
    ask('lowlevel.now', { 'x-forwarded-for': '198.51.100.9, 10.0.0.1' }),
    UNKNOWN_CALLER,
  );
  assert.equal(ask('aerset.com', { 'x-forwarded-for': '198.51.100.4' }), UNKNOWN_CALLER);
  assert.equal(ask('aerset.com', { 'x-forwarded-for': '198.51.100.8' }), UNKNOWN_CALLER);
});

test('with no header at all there is a value, because a bucket needs a key', () => {
  assert.equal(ask('aerset.example', {}), UNKNOWN_CALLER);
  assert.equal(ask('lowlevel.now', { 'cf-connecting-ip': '   ' }), UNKNOWN_CALLER);
});

test('the zone list is a claim about DNS, so it is not empty by accident', () => {
  assert.ok(CLOUDFLARE_PROXIED_ZONES.includes('lowlevel.now'));
  assert.ok(CLOUDFLARE_PROXIED_ZONES.includes('aerset.com'));
  assert.ok(CLOUDFLARE_PROXIED_ZONES.includes('lowlevel.studio'));
});
