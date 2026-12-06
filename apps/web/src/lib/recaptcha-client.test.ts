// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const FORMS = ['WaitlistPage.astro', 'ContactPage.astro'];

for (const page of FORMS) {
  test(`${page}: the form posts natively, so Google's client never survives a swap`, () => {
    const source = readFileSync(new URL(`../components/public/${page}`, import.meta.url), 'utf8');
    const form = source.match(/<form\b[^>]*data-recaptcha-key[^>]*>/s)?.[0];
    assert.ok(form, 'no form with data-recaptcha-key');
    // Without this attribute the second form of a visit refuses a real person with
    // `no_token`, and nothing else in the build or the tests goes red.
    assert.match(form, /\bdata-astro-reload\b/);
  });
}
