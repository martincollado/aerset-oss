// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The Node half of the unsubscribe token, against vectors MINTED BY PYTHON.
 *
 * Issue **#262**. The signer is the worker and the verifier is this app, so the
 * one failure that matters cannot be seen from either side alone: two
 * implementations that each agree with themselves and not with each other. The
 * tokens below were produced by
 * `aerset_domain.notices.sign_notice_unsubscribe` with the secret and the
 * clock written beside them, and pasted here — the shape `test_brand.py` uses
 * for Tailwind's published hexadecimals, and for the same reason: a value that
 * does not come from this repository is the only thing that can prove the two
 * copies meet.
 *
 * `packages/shared-domain/tests/test_notice_mail.py` holds the other half.
 */

import assert from 'node:assert/strict';
import { test } from 'node:test';

import { readNoticeToken } from './notice-token.ts';

/** The secret both pods are given in the bench of `test_notice_mail.py`. */
const SECRET = 'the-secret-both-pods-are-given';

/** The clock those tokens were signed at, in seconds, plus the thirty days. */
const SIGNED_AT_MS = 1_800_000_000 * 1000;
const EXPIRES_AT_MS = 1_802_592_000 * 1000;

/** Minted by Python on 2026-09-09 with the secret and the clock above. */
const FROM_PYTHON = 'v1.YW5hLTEyMzQ.1802592000.aJE1ECYbNZRpBdhxx8w8ZKWc_b7QNgBY8lUPBd-IROw';
/** The same, for an id with the separator inside it. */
const WITH_DOTS = 'v1.dS4xLjIuMw.1802592000.G8RZuV9D5EvbzGU1TH_g8-AjmAQG9o8Vr7LDml0IWB8';

test('a token the WORKER signed names the person it was signed for', () => {
  assert.equal(readNoticeToken(FROM_PYTHON, SECRET, SIGNED_AT_MS), 'ana-1234');
});

test('an id with dots in it survives, because the payload is base64', () => {
  // A Better Auth id is opaque text. Written raw into `v1.<id>.<exp>` a dot
  // inside it would shift every field along by one and the token would name
  // somebody else, or nobody.
  assert.equal(readNoticeToken(WITH_DOTS, SECRET, SIGNED_AT_MS), 'u.1.2.3');
});

test('the deadline is honoured from both sides', () => {
  assert.equal(readNoticeToken(FROM_PYTHON, SECRET, EXPIRES_AT_MS - 1000), 'ana-1234');
  assert.equal(readNoticeToken(FROM_PYTHON, SECRET, EXPIRES_AT_MS), null);
});

test('another secret reads nothing, and NO secret reads nothing either', () => {
  assert.equal(readNoticeToken(FROM_PYTHON, 'another-key', SIGNED_AT_MS), null);
  // The branch that matters: a verifier that trusted an empty key would switch
  // the preference off for whoever opened the address.
  assert.equal(readNoticeToken(FROM_PYTHON, '', SIGNED_AT_MS), null);
});

test('neither the person nor the deadline can be moved', () => {
  const [version, who, , signature] = FROM_PYTHON.split('.');
  assert.equal(
    readNoticeToken(`${version}.${who}.9999999999.${signature}`, SECRET, SIGNED_AT_MS),
    null,
  );
  const other = WITH_DOTS.split('.')[1];
  assert.equal(
    readNoticeToken(`${version}.${other}.1802592000.${signature}`, SECRET, SIGNED_AT_MS),
    null,
  );
});

test('everything that is not a token answers the same nothing', () => {
  // One answer for the four ways of failing, on purpose: the page says «this
  // link is no longer valid», and telling them apart would say which of them it
  // was to whoever is trying strings.
  for (const rubbish of ['', 'not-a-token', 'v1.a.b', 'v1.a.b.c.d', 'v2.dQ.1.x', 'v1.!!!.1.x']) {
    assert.equal(readNoticeToken(rubbish, SECRET, SIGNED_AT_MS), null);
  }
  assert.equal(readNoticeToken(null, SECRET, SIGNED_AT_MS), null);
});

test('a SHORT signature is refused and does not throw', () => {
  // `timingSafeEqual` throws on a length mismatch rather than returning false,
  // so the length check in front of it is what stops a truncated link becoming
  // a 500 on a public page.
  const [version, who, expires] = FROM_PYTHON.split('.');
  assert.equal(readNoticeToken(`${version}.${who}.${expires}.short`, SECRET, SIGNED_AT_MS), null);
});
