// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  apexRedirectFor,
  canonicalTenantUrl,
  carriesBearer,
  classifyHost,
  customDomainOf,
  extraPlatformHosts,
  isRetiredAdminHost,
  isStudioHost,
  isStudioHostPath,
  legacyHostRedirectFor,
  PLATFORM_HOSTS,
  STUDIO_HOST_ZONES,
  sharedCookieDomainFor,
  studioHostRedirectFor,
} from './hosts.ts';

/**
 * The address a portfolio PUBLISHES about itself.
 *
 * Issue #165, findings 1 and 8. The middleware rewrites `/` to `/p/<slug>` and
 * to `/p/_domain` on a custom domain, so `Astro.url.pathname` stops being the
 * address anybody asked for — and `SocialMeta` composed it with that. Measured
 * against the compose on 2026-08-14, with the `agencia.localhost` `seed.py`
 * gives the development tenant precisely so this path does not rot:
 *
 *   before  <link rel="canonical" href="http://agencia.localhost/p/_domain">
 *   before  <link rel="canonical" href="http://aerset.lowlevel.now/p/aerset">
 *   now     http://agencia.localhost/  ·  http://aerset.lowlevel.now/
 *
 * The FUNCTION is tested and not the render because that is where the decision
 * lives; that the two pages call it and that the tag honours it is watched by
 * `packages/shared-domain/tests/test_platform_hosts.py`.
 */

test('un dominio propio se anuncia en su raíz, nunca con el centinela', () => {
  const url = new URL('http://agencia.localhost/p/_domain');
  assert.equal(canonicalTenantUrl(url, 'aerset'), 'http://agencia.localhost/');
  assert.equal(
    canonicalTenantUrl(url, 'aerset', 'costa-quebrada'),
    'http://agencia.localhost/trabajo/costa-quebrada',
  );
});

test('el centinela no aparece en ninguna dirección compuesta', () => {
  // It is the issue's check as written: it is passed the slug the page has in
  // front of it on that path, which IS the sentinel, and it cannot get out.
  for (const piece of [undefined, 'costa-quebrada']) {
    const composed = canonicalTenantUrl(
      new URL('http://agencia.localhost/p/_domain'),
      '_domain',
      piece,
    );
    assert.ok(!composed.includes('_domain'), composed);
  }
});

test('un subdominio se anuncia en su raíz y no en la ruta de plataforma', () => {
  const url = new URL('http://aerset.lowlevel.now/p/aerset');
  assert.equal(canonicalTenantUrl(url, 'aerset'), 'http://aerset.lowlevel.now/');
  assert.equal(
    canonicalTenantUrl(url, 'aerset', 'costa-quebrada'),
    'http://aerset.lowlevel.now/trabajo/costa-quebrada',
  );
});

test('el subdominio se reconstruye desde el slug de HOY, no desde el que llegó', () => {
  // A released name keeps resolving (issue #101): what is announced as the
  // canonical is today's address, not the one that was asked for.
  const url = new URL('http://rep165-agl.lowlevel.now/p/rep165-agl');
  assert.equal(canonicalTenantUrl(url, 'aerset'), 'http://aerset.lowlevel.now/');
});

test('en la plataforma la dirección sigue siendo /p/<slug>', () => {
  const url = new URL('http://localhost:3000/p/aerset');
  assert.equal(canonicalTenantUrl(url, 'aerset'), '/p/aerset');
  assert.equal(canonicalTenantUrl(url, 'aerset', 'costa-quebrada'), '/p/aerset/costa-quebrada');
});

test('la query se conserva y el puerto también', () => {
  const url = new URL('http://aerset.lowlevel.now:3000/p/aerset?utm_source=x');
  assert.equal(canonicalTenantUrl(url, 'aerset'), 'http://aerset.lowlevel.now:3000/?utm_source=x');
  assert.equal(
    canonicalTenantUrl(new URL('http://agencia.localhost:3000/p/_domain?a=1'), 'aerset'),
    'http://agencia.localhost:3000/?a=1',
  );
});

test('el dominio propio se lee del Host y solo cuando lo es', () => {
  // The `local` the middleware wrote did not survive its own rewrite, and that
  // is why the page resolved through `slug=_domain` and answered 404 with the
  // portfolio perfectly alive behind it.
  assert.equal(customDomainOf(new URL('http://agencia.localhost/p/_domain')), 'agencia.localhost');
  assert.equal(customDomainOf(new URL('http://aerset.lowlevel.now/p/aerset')), null);
  assert.equal(customDomainOf(new URL('http://localhost:3000/p/aerset')), null);
  // And it is still the SAME classification the middleware makes.
  assert.equal(classifyHost('agencia.localhost').kind, 'custom-domain');
});

/**
 * `www` → apex, with a 301 (Search Console, measured in pro on 2026-08-20).
 *
 * Both addresses served the whole site and neither redirected to the other, so
 * to a search engine they were the same page duplicated. The FUNCTION is tested
 * because that is where the decision lives; that the middleware CALLS it and
 * that no `www` sits in `PLATFORM_HOSTS` without its apex beside it is watched
 * by `packages/shared-domain/tests/test_platform_hosts.py`.
 */

test('el www de una zona de plataforma se va al ápex con la ruta entera', () => {
  assert.equal(
    apexRedirectFor(new URL('https://www.lowlevel.studio/precios?utm_source=x')),
    'https://lowlevel.studio/precios?utm_source=x',
  );
  assert.equal(
    apexRedirectFor(new URL('https://www.lowlevel.now/blog/algo')),
    'https://lowlevel.now/blog/algo',
  );
  // The root too: it is the most shared address and the one that duplicates most.
  assert.equal(
    apexRedirectFor(new URL('https://www.lowlevel.studio/')),
    'https://lowlevel.studio/',
  );
  // And the port is kept, which is the only thing that makes this testable locally.
  assert.equal(
    apexRedirectFor(new URL('http://www.lowlevel.studio:3000/a')),
    'http://lowlevel.studio:3000/a',
  );
});

test('lo que NO se redirige, que es la mitad que puede romper algo', () => {
  // The apex, or it would be a loop.
  assert.equal(apexRedirectFor(new URL('https://lowlevel.studio/precios')), null);
  // A tenant subdomain. `www` is a reserved slug, but any other one is not and
  // this function cannot go looking at the name of a client's brand.
  assert.equal(apexRedirectFor(new URL('https://agl-films.lowlevel.studio/')), null);
  // A tenant's custom domain, and the development one that exercises that path.
  assert.equal(apexRedirectFor(new URL('http://agencia.localhost/')), null);
  assert.equal(apexRedirectFor(new URL('http://localhost:3000/studio')), null);
  // A `www.` of a zone this file does not know: it fails CLOSED. Inventing its
  // apex would be sending somebody to a place we do not know exists.
  assert.equal(apexRedirectFor(new URL('https://www.cliente.com/')), null);
  // And `www.www.…`, which is the apex of nothing.
  assert.equal(apexRedirectFor(new URL('https://www.www.lowlevel.studio/')), null);
});

test('todo www declarado como plataforma tiene salida, y su ápex también lo es', () => {
  // The probe over the set: if somebody adds `www.zone` to `PLATFORM_HOSTS` and
  // not the apex, this function would return `null` and that address would be
  // left serving the duplicated site again, in silence.
  for (const host of PLATFORM_HOSTS) {
    if (!host.startsWith('www.')) continue;
    const target = apexRedirectFor(new URL(`https://${host}/x`));
    assert.equal(target, `https://${host.slice(4)}/x`, host);
  }
});

test('la redirección no puede cambiar de origen por una ruta hostil', () => {
  // A `//evil.com` in the path is what turns a redirect into an open
  // redirector. `URL` normalises it already and the destination is composed
  // piece by piece, never with `new URL(path, base)`.
  const target = apexRedirectFor(new URL('https://www.lowlevel.studio//evil.com/x'));
  assert.equal(new URL(target ?? '').hostname, 'lowlevel.studio');
});

/**
 * The product's new name (#317): aerset.com in production and aerset.app in
 * staging are served beside the old zones until those become 301s. `app.` is
 * the studio's host from the cutover on, so it can never read as a tenant —
 * a studio called «app» would otherwise get the platform's own address.
 */
test('the Aerset zones are the platform, and their subdomains are tenants', () => {
  for (const host of [
    'aerset.com',
    'www.aerset.com',
    'app.aerset.com',
    'aerset.app',
    'app.aerset.app',
  ]) {
    assert.deepEqual(classifyHost(host), { kind: 'platform' }, host);
  }
  assert.deepEqual(classifyHost('acme.aerset.com'), { kind: 'tenant-subdomain', slug: 'acme' });
  assert.deepEqual(classifyHost('acme.aerset.app'), { kind: 'tenant-subdomain', slug: 'acme' });
  assert.equal(
    apexRedirectFor(new URL('https://www.aerset.com/precios?x=1')),
    'https://aerset.com/precios?x=1',
  );
});

test('the old names move to the new ones with a 301, path and query intact (#317)', () => {
  assert.equal(
    legacyHostRedirectFor(new URL('https://lowlevel.studio/precios?utm_source=x')),
    'https://aerset.com/precios?utm_source=x',
  );
  assert.equal(
    legacyHostRedirectFor(new URL('https://www.lowlevel.studio/blog/algo')),
    'https://aerset.com/blog/algo',
  );
  assert.equal(
    legacyHostRedirectFor(new URL('https://agl-films.lowlevel.studio/p/x')),
    'https://agl-films.aerset.com/p/x',
  );
  assert.equal(
    legacyHostRedirectFor(new URL('https://api.lowlevel.now/login')),
    'https://api.aerset.app/login',
  );
  assert.equal(legacyHostRedirectFor(new URL('https://lowlevel.now/')), 'https://aerset.app/');
});

test('the retired admin hosts are not moved to another admin host', () => {
  assert.equal(legacyHostRedirectFor(new URL('https://admin.lowlevel.now/login')), null);
  assert.equal(legacyHostRedirectFor(new URL('https://admin.lowlevel.studio/login')), null);
});

test('a new name, a look-alike or a laptop is left alone', () => {
  assert.equal(legacyHostRedirectFor(new URL('https://aerset.com/precios')), null);
  assert.equal(legacyHostRedirectFor(new URL('https://notlowlevel.studio/')), null);
  assert.equal(legacyHostRedirectFor(new URL('https://lowlevel.studio.evil.example/')), null);
  assert.equal(legacyHostRedirectFor(new URL('http://localhost:3000/')), null);
});

// ---------------------------------------------------------------------------
// The studio on its own host (APP_HOST_SPLIT): marketing on the apex, the
// studio on `app.`. The switch lives in the middleware; the decision is here.
// ---------------------------------------------------------------------------

const move = (href: string, method = 'GET') => studioHostRedirectFor(new URL(href), method);

test('apex: what reads or writes the session goes to app., path and query intact', () => {
  assert.deepEqual(move('https://aerset.com/studio/rodajes/42?tab=papeles'), {
    location: 'https://app.aerset.com/studio/rodajes/42?tab=papeles',
    status: 301,
  });
  for (const path of [
    '/studio',
    '/colaboracion',
    '/login?next=%2Fstudio%2Fajustes',
    '/signup?ref=abc',
    '/en/login',
    '/en/signup',
    '/invitacion/019f-abc',
    '/acceso-limitado',
    '/api/auth/callback/google?code=x&state=y',
  ]) {
    assert.deepEqual(move(`https://aerset.app${path}`), {
      location: `https://app.aerset.app${path}`,
      status: 301,
    });
  }
  // HEAD is a GET without a body, and moves the same way.
  assert.equal(move('https://aerset.com/login', 'HEAD')?.status, 301);
});

test('apex: the marketing and the public pages stay where they are', () => {
  for (const path of [
    '/',
    '/precios',
    '/blog/algo',
    '/normativa',
    '/spots',
    '/u/alguien',
    '/p/agl-films',
    '/legal/privacidad',
    '/en/precios',
    '/avisos/baja?t=x',
    '/extension',
    '/api/spots',
    '/api/geocode?q=x',
    '/_astro/index.abc123.js',
    '/robots.txt',
    // A segment match, never a raw prefix: these are not the studio.
    '/loginx',
    '/studios',
    '/signup-empresas',
  ]) {
    assert.equal(move(`https://aerset.com${path}`), null, path);
  }
});

test('app.: the root is the studio, with a 302', () => {
  assert.deepEqual(move('https://app.aerset.com/'), {
    location: 'https://app.aerset.com/studio',
    status: 302,
  });
  assert.deepEqual(move('https://app.aerset.app/?ref=abc'), {
    location: 'https://app.aerset.app/studio?ref=abc',
    status: 302,
  });
});

test('app.: the marketing goes back to the apex', () => {
  assert.deepEqual(move('https://app.aerset.com/precios?utm_source=x'), {
    location: 'https://aerset.com/precios?utm_source=x',
    status: 301,
  });
  assert.deepEqual(move('https://app.aerset.app/u/alguien'), {
    location: 'https://aerset.app/u/alguien',
    status: 301,
  });
  assert.deepEqual(move('https://app.aerset.com/p/agl-films'), {
    location: 'https://aerset.com/p/agl-films',
    status: 301,
  });
  assert.equal(
    move('https://app.aerset.com/sitemap.xml')?.location,
    'https://aerset.com/sitemap.xml',
  );
});

test('app.: the studio and what a studio page loads are NEVER redirected', () => {
  for (const path of [
    '/studio',
    '/studio/ajustes',
    '/colaboracion',
    '/login',
    '/en/signup',
    '/invitacion/019f-abc',
    '/acceso-limitado',
    '/api/auth/callback/apple',
    '/api/auth/get-session',
    // What a studio page actually fetches from its own origin.
    '/_astro/Studio.astro_astro_type_script_index_0_lang.abc123.js',
    '/_astro/fonts/space-grotesk.woff2',
    '/_image?href=%2F_astro%2Fx.png&w=320',
    '/_server-islands/ShootSkyIsland?e=default&p=x',
    '/_actions/x',
    '/api/cuenta',
    '/api/storyboard/019f/frame/1',
    '/api/zonas?bbox=1,2,3,4',
    '/favicon.svg',
    '/brand/logo-mark-square.svg',
    '/og.jpg',
    '/.well-known/apple-developer-domain-association.txt',
    '/robots.txt',
    '/idioma/en?next=%2Flogin',
  ]) {
    assert.equal(move(`https://app.aerset.com${path}`), null, path);
  }
});

test('only GET and HEAD move: a POST is served where it arrives', () => {
  for (const method of ['POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS']) {
    assert.equal(move('https://aerset.com/entrar/google', method), null, method);
    assert.equal(move('https://aerset.com/studio/proyectos', method), null, method);
    assert.equal(move('https://app.aerset.com/contacto', method), null, method);
  }
  // Apple's `form_post` lands on app.'s `/api/auth`, which is never moved anyway.
  assert.equal(move('https://app.aerset.com/api/auth/callback/apple', 'POST'), null);
  // The method is compared without caring about its case.
  assert.equal(move('https://aerset.com/login', 'get')?.status, 301);
});

test('a tenant subdomain, a custom domain, www, an old name or a laptop is left alone', () => {
  for (const href of [
    'https://agl-films.aerset.com/studio',
    'https://agl-films.aerset.com/',
    'https://agl-films.aerset.app/login',
    'https://admin.aerset.com/login',
    'https://api.aerset.com/studio',
    'https://www.aerset.com/studio',
    'https://estudio-ejemplo.es/studio',
    'https://lowlevel.studio/studio',
    'https://app.lowlevel.studio/precios',
    'https://app.aerset.com.evil.example/precios',
    'https://aerset.com.evil.example/studio',
    'http://localhost:4321/studio',
    'http://localhost:4321/',
  ]) {
    assert.equal(move(href), null, href);
  }
});

test('the redirect cannot change origin by a hostile path', () => {
  assert.equal(move('https://aerset.com//evil.example/studio'), null);
  const onApp = move('https://app.aerset.com//evil.example/x');
  assert.equal(onApp?.location, 'https://aerset.com//evil.example/x');
  assert.equal(new URL(onApp?.location ?? '').hostname, 'aerset.com');
  const toApp = move('https://aerset.com/studio//evil.example');
  assert.equal(new URL(toApp?.location ?? '').hostname, 'app.aerset.com');
});

test('the studio host is app. of each zone, and those are platform hosts', () => {
  for (const zone of STUDIO_HOST_ZONES) {
    assert.ok(isStudioHost(`app.${zone}`));
    assert.ok(!isStudioHost(zone));
    assert.ok(PLATFORM_HOSTS.has(zone), `${zone} is not a platform host`);
    assert.ok(PLATFORM_HOSTS.has(`app.${zone}`), `app.${zone} is not a platform host`);
    assert.equal(classifyHost(`app.${zone}`).kind, 'platform');
  }
  assert.ok(isStudioHost('APP.AERSET.COM'));
  assert.ok(!isStudioHost('app.lowlevel.studio'));
  assert.ok(isStudioHostPath('/api/auth/sign-out'));
  assert.ok(!isStudioHostPath('/api/authx'));
});

test('the partner cookie is shared between the apex and app., and only there', () => {
  assert.equal(sharedCookieDomainFor('aerset.com'), 'aerset.com');
  assert.equal(sharedCookieDomainFor('app.aerset.com'), 'aerset.com');
  assert.equal(sharedCookieDomainFor('app.aerset.app'), 'aerset.app');
  assert.equal(sharedCookieDomainFor('agl-films.aerset.com'), undefined);
  assert.equal(sharedCookieDomainFor('lowlevel.studio'), undefined);
  assert.equal(sharedCookieDomainFor('localhost'), undefined);
});

test('a bearer-token client is recognised, a browser is not', () => {
  // The Chrome extension asks the web with `Authorization: Bearer`; a redirect
  // across origins would strip it, so the middleware answers it in place.
  assert.ok(carriesBearer(new Headers({ authorization: 'Bearer abc' })));
  assert.ok(carriesBearer(new Headers({ Authorization: 'bearer abc' })));
  assert.ok(!carriesBearer(new Headers()));
  assert.ok(!carriesBearer(new Headers({ authorization: 'Basic abc' })));
  assert.ok(!carriesBearer(new Headers({ authorization: 'Bearerabc' })));
});

test('admin.<platform zone> is a retired host, and nothing else is', () => {
  for (const zone of ['aerset.com', 'lowlevel.studio', 'aerset.app', 'lowlevel.now']) {
    assert.equal(isRetiredAdminHost(`admin.${zone}`), true, zone);
    assert.equal(isRetiredAdminHost(`ADMIN.${zone}:443`), true, zone);
  }
  for (const host of [
    'aerset.com',
    'administrador.aerset.com',
    'x.admin.aerset.com',
    'admin.aerset.com.evil.example',
    'admin.example.es',
    'backoffice.operator.example.com',
  ]) {
    assert.equal(isRetiredAdminHost(host), false, host);
  }
});

test('PLATFORM_HOSTS_EXTRA: an operator hostname is the platform, junk is ignored', () => {
  assert.deepEqual(extraPlatformHosts(undefined), []);
  assert.deepEqual(extraPlatformHosts(''), []);
  assert.deepEqual(
    extraPlatformHosts(' Aerset.Example.org , studio.example.org:8443 ,,bad host,-x'),
    ['aerset.example.org', 'studio.example.org'],
  );
  // Unset in this process: nothing was added to the set the cluster relies on.
  assert.equal(PLATFORM_HOSTS.has('aerset.example.org'), false);
  assert.equal(classifyHost('aerset.example.org').kind, 'custom-domain');
});
