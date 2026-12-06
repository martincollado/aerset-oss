// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ES } from './i18n/es.ts';
import { reportFacts } from './live-announcer.ts';
import type { VoiceStatus } from './voice-premium.ts';
import {
  askMode,
  briefRows,
  indicatorState,
  quotaShare,
  renewsLabel,
  sectorOf,
  shortDuration,
  voiceSource,
} from './voice-ui.ts';

function status(over: Partial<VoiceStatus> = {}): VoiceStatus {
  return {
    premium: true,
    reason: null,
    plan: 'PRO',
    minutes_limit: 60,
    minutes_used: 18,
    seconds_remaining: 42 * 60,
    alerts_model: 'eleven_v4',
    answers_model: 'eleven_v4',
    transcription_model: 'scribe_v2',
    preferences: { style: 'natural', report_every_min: 15, premium: true, voice_gender: 'm' },
    styles: ['natural', 'aeronautical'],
    report_every_options: [0, 10, 15, 30],
    genders: ['m', 'f'],
    reasons: [],
    plan_minutes: [0, 15, 60, 240],
    renews_on: '2026-11-01',
    assistant_left: 120,
    assistant_upgradable: true,
    ...over,
  };
}

const ALL = { record: true, recognise: true, micRefused: false };

test('«Preguntar» works on every plan: premium records, the rest uses the browser', () => {
  assert.equal(askMode(status(), ALL), 'premium');
  assert.equal(askMode(status({ premium: false, reason: 'not_in_plan' }), ALL), 'browser');
  assert.equal(askMode(status({ seconds_remaining: 0 }), ALL), 'browser');
  // Before the status arrives the browser's recogniser is the safe guess.
  assert.equal(askMode(null, ALL), 'browser');
});

test('no recogniser and no premium opens a text field; a refused microphone too', () => {
  const none = { record: false, recognise: false, micRefused: false };
  assert.equal(askMode(status({ premium: false }), none), 'text');
  assert.equal(askMode(status(), { ...ALL, micRefused: true }), 'text');
  // Premium without a recorder falls to the browser, not to the text field.
  assert.equal(askMode(status(), { ...ALL, record: false }), 'browser');
});

test("the ASSISTANT's quota at zero explains, whatever the voice could do", () => {
  assert.equal(askMode(status({ assistant_left: 0 }), ALL), 'no_quota');
  assert.equal(askMode(status({ assistant_left: null }), ALL), 'premium');
});

test('the indicator: muted, then the in-flight rule', () => {
  const base = { voice: 'flying' as const, muted: false, briefing: false };
  assert.equal(indicatorState(base), 'active');
  assert.equal(indicatorState({ ...base, briefing: true }), 'briefing');
  assert.equal(indicatorState({ ...base, muted: true }), 'muted');
  assert.equal(indicatorState({ ...base, voice: 'waiting' }), 'waiting');
  assert.equal(indicatorState({ ...base, voice: 'idle' }), 'waiting');
  assert.equal(indicatorState({ ...base, voice: 'landed' }), 'landed');
});

test('the indicator ALWAYS says who speaks, and why the system voice', () => {
  const on = { online: true, premiumFailed: false };
  assert.deepEqual(voiceSource({ ...on, status: status() }), { source: 'premium', why: null });
  const why = (over: Parameters<typeof voiceSource>[0]) => voiceSource(over).why;
  assert.equal(why({ ...on, online: false, status: status() }), 'offline');
  assert.equal(
    why({ ...on, status: status({ premium: false, reason: 'quota_exhausted' }) }),
    'no_minutes',
  );
  assert.equal(
    why({ ...on, status: status({ premium: false, reason: 'not_in_plan' }) }),
    'not_in_plan',
  );
  assert.equal(why({ ...on, status: status({ premium: false, reason: 'declined' }) }), 'declined');
  assert.equal(
    why({ ...on, status: status({ premium: false, reason: 'not_configured' }) }),
    'error',
  );
  // The last premium phrase failed (a 503, a timeout, audio that would not play).
  assert.equal(why({ ...on, premiumFailed: true, status: status() }), 'error');
  // A 402 mid-session turns `premium` off locally: no minutes left.
  assert.equal(why({ ...on, status: status({ premium: false }) }), 'no_minutes');
  assert.equal(why({ ...on, status: null }), 'loading');
  assert.equal(why({ ...on, status: null, statusFailed: true }), 'error');
  // Offline beats everything: nothing premium can arrive.
  assert.equal(why({ online: false, premiumFailed: false, status: null }), 'offline');
});

test('the parte card says what the voice says, from the same facts', () => {
  const facts = reportFacts({
    sunsetInS: 109 * 60,
    civilDuskInS: 140 * 60,
    windMs: 5,
    gustsMs: 7.5,
    limitMs: 10.5,
    trafficCount: 2,
    nearestKm: 4.63,
    nearestBearingDeg: 44,
    nearestAltitudeFt: 2790,
  });
  const rows = briefRows(facts, ES.liveVoice.brief, 'es');
  assert.equal(rows.light, '1 h 49 min hasta el ocaso');
  assert.equal(rows.wind, 'Rachas de 7,5 m/s; el límite es 10,5');
  assert.equal(
    rows.traffic,
    '2 aeronaves visibles; la más cercana, a 4,6 km al nordeste, 2.800 pies',
  );
});

test('the parte card never claims an empty sky', () => {
  const rows = briefRows(
    reportFacts({
      sunsetInS: null,
      civilDuskInS: -10,
      windMs: null,
      gustsMs: null,
      limitMs: null,
      trafficCount: 0,
      nearestKm: null,
    }),
    ES.liveVoice.brief,
    'es',
  );
  assert.equal(rows.light, ES.liveVoice.brief.dark);
  assert.doesNotMatch(rows.traffic, /no hay/i);
  const unknown = briefRows({ traffic_count: null }, ES.liveVoice.brief, 'es');
  assert.equal(unknown.traffic, ES.liveVoice.brief.trafficUnknown);
});

test('small helpers', () => {
  assert.equal(sectorOf(0), 'n');
  assert.equal(sectorOf(359), 'n');
  assert.equal(sectorOf(44), 'ne');
  assert.equal(sectorOf(225), 'sw');
  assert.equal(shortDuration(12, { hours: 'h', minutes: 'min' }), '12 min');
  assert.equal(shortDuration(120, { hours: 'h', minutes: 'min' }), '2 h');
  assert.equal(renewsLabel('2026-11-01', 'es'), '1 de noviembre');
  assert.equal(renewsLabel('2026-11-01', 'en'), '1 November');
  assert.equal(quotaShare(status()), 0.3);
  assert.equal(quotaShare(status({ minutes_limit: 0 })), 0);
});
