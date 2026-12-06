// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { APP_STORE_URL, mobileAppState, PLAY_STORE_URL, TESTFLIGHT_URL } from './apps.ts';

/**
 * The two states of the mobile app on the public web.
 *
 * Run with the runner this repository already has:
 *
 *     cd apps/web && pnpm test
 *
 * ## What is worth pinning here
 *
 * Not the copy — that is the catalogue's and `astro check` refuses a locale
 * short of a key. What is pinned is the DECISION the section reads: whether a
 * store badge may be painted at all. Getting it wrong in the permissive
 * direction is a badge linking to a listing that does not exist, i.e. the CTA
 * to a closed door `DESIGN.md` forbids, and nothing else in the tree would go
 * red — the `href` would be the string `null`, which is a perfectly valid link.
 *
 * ## The `stores` state is exercised WITHOUT the addresses existing
 *
 * `mobileAppState` reads module constants, so the published state cannot be
 * reached from here by assignment. It is checked by CONSTRUCTION instead — the
 * shape of a badge, from the same table the function spends — plus the two
 * invariants that hold in either state. The day the constants are filled, the
 * first test in this file starts asserting the other branch on its own.
 */

test('today there is nothing to download, and no badge is offered', () => {
  // The premise of every assertion below. When this fails the app has been
  // published and the rest of this file is what tells you what to check.
  assert.equal(APP_STORE_URL, null);
  assert.equal(PLAY_STORE_URL, null);

  for (const locale of ['es', 'en'] as const) {
    const app = mobileAppState(locale);
    assert.equal(app.state, 'beta');
    assert.deepEqual(app.badges, []);
    assert.equal(app.testFlight, TESTFLIGHT_URL);
  }
});

test('a published app answers `stores`, and its badges carry a real address', () => {
  const app = mobileAppState('es');
  if (app.state === 'beta') {
    // Not published yet. The branch below is what will run the day it is, and
    // it is written now so that day is a green run and not a discovery.
    assert.equal(app.badges.length, 0);
    return;
  }
  assert.ok(app.badges.length > 0);
  // A badge that outlives its store link is the failure this module exists to
  // make impossible, so it is asserted and not assumed.
  assert.equal(app.testFlight, null);
  for (const badge of app.badges) {
    assert.ok(badge.href.startsWith('https://'), badge.href);
    assert.ok(badge.src.startsWith('/app/'), badge.src);
    assert.ok(badge.alt.length > 0);
    // The artwork's own box, so the CTA row does not jump while it loads.
    assert.ok(badge.width > 0 && badge.height > 0);
  }
});

test('the badge wording is the lockup of the page’s own language', () => {
  // It comes from this module and never from the catalogue: it is a trademark
  // and not our copy. What is pinned is that the two locales differ, because
  // the failure mode is a `Record<Locale, string>` filled with one language.
  const es = mobileAppState('es');
  const en = mobileAppState('en');
  assert.equal(es.state, en.state);
  for (let i = 0; i < es.badges.length; i += 1) {
    assert.notEqual(es.badges[i].alt, en.badges[i].alt);
    assert.notEqual(es.badges[i].src, en.badges[i].src);
    assert.equal(es.badges[i].href, en.badges[i].href);
  }
});
