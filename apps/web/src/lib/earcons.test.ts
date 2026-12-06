// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The earcon before each phrase (#341, voice intents): `packages/live-core/earcons.ts`
 * and its joint with the speaker. Pure — the sound is a fake that records.
 */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { earconOf, earconPlayer } from './earcons.ts';
import { INTENT_SOUNDS, INTENTS } from './live-announcer.ts';
import { createSpeaker, type SpokenAlert, type VoiceProvider } from './live-voice.ts';

function fake(muted = false) {
  const events: string[] = [];
  const player = earconPlayer({
    muted: () => muted,
    wait: async (ms) => {
      events.push(`gap ${ms}`);
    },
    halt: () => events.push('halt'),
    sound: async (name) => {
      events.push(`sound ${name}`);
    },
  });
  return { player, events };
}

test('every intent has an earcon file the browser can fetch, and its gap', () => {
  for (const intent of INTENTS) {
    const { name, gapMs } = earconOf(intent);
    assert.equal(name, INTENT_SOUNDS[intent].earcon);
    assert.ok(gapMs >= 0 && gapMs <= 500);
    const file = new URL(`../../public/audio/earcons/${name}.mp3`, import.meta.url);
    assert.ok(readFileSync(file).byteLength > 0, `${name}.mp3 is missing`);
  }
});

test('the earcon sounds, then its gap; muted, nothing sounds and nothing waits', async () => {
  const on = fake();
  await on.player.play('critical');
  assert.deepEqual(on.events, ['halt', 'sound critical', 'gap 120']);
  const off = fake(true);
  await off.player.play('critical');
  assert.deepEqual(off.events, []);
});

test('an earcon that cannot play holds nothing back', async () => {
  const player = earconPlayer({
    muted: () => false,
    wait: async () => assert.fail('no gap after a failed earcon'),
    halt: () => {},
    sound: async () => {
      throw new Error('blocked');
    },
  });
  await player.play('report');
});

test('the speaker rings the INTENT of the alert before the voice speaks', async () => {
  const rung: string[] = [];
  const spoken: { text: string; after: Promise<void> | undefined }[] = [];
  const voice: VoiceProvider = {
    id: 'system',
    available: () => true,
    speak: (text, _l, _a, after) => {
      spoken.push({ text, after });
    },
    cancel: () => {},
  };
  const speaker = createSpeaker(
    { id: 't', compose: (a) => a.message, intent: () => 'caution' },
    [voice],
    { play: async (i) => void rung.push(i), stop: () => {} },
  );
  const alert = {
    key: 'notam.soon',
    type: 'notam',
    severity: 'caution',
    reason: 'live.notam.soon',
    facts: {},
    message: 'Precaución. Nótam.',
  } as SpokenAlert;
  speaker.say(alert, 'es');
  assert.deepEqual(rung, ['caution']);
  assert.equal(spoken[0]?.text, 'Precaución. Nótam.');
  assert.ok(spoken[0]?.after instanceof Promise, 'the voice was not told to wait');
});
