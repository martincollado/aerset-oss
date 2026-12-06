// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen } from '@testing-library/react-native';
import { en } from '@/i18n/en';
import { es } from '@/i18n/es';
import { AnswerPanel } from './parts';

/**
 * «Preguntar» with the month's questions spent (build 5, 2026-10-01).
 *
 * A cap is SAID, never sold: App Store 3.1.1 and Google Play's payments policy
 * forbid a door to a plan from an app. So the panel says «Has llegado al tope
 * de tu plan este mes» and offers NO plans button — support only at the very
 * top, where there is no plan above.
 */
async function paint(upgradable: boolean, words = es.live) {
  const onSupport = jest.fn();
  await render(
    <AnswerPanel
      phase={{ kind: 'no_quota' }}
      words={words}
      upgradable={upgradable}
      onClose={jest.fn()}
      onSubmit={jest.fn()}
      onReplay={jest.fn()}
      onSupport={onSupport}
    />,
  );
  return onSupport;
}

describe('the no-quota answer', () => {
  it('says the cap and offers nothing to buy while there is a plan above', async () => {
    await paint(true);
    expect(screen.getByText(/Has llegado al tope de tu plan este mes/)).toBeTruthy();
    expect(screen.queryByText(/planes/i)).toBeNull();
    expect(screen.queryByText(es.live.answer.support)).toBeNull();
    // The only control left is closing the panel.
    expect(screen.getAllByRole('button')).toHaveLength(1);
    expect(screen.getByText(es.live.answer.close)).toBeTruthy();
  });

  it('offers support, and only support, at the very top', async () => {
    await paint(false);
    expect(screen.getByText(/Has llegado al tope de tu plan este mes/)).toBeTruthy();
    expect(screen.getByText(es.live.answer.support)).toBeTruthy();
    expect(screen.queryByText(/planes/i)).toBeNull();
  });

  it('says the same in English', async () => {
    await paint(true, en.live);
    expect(screen.getByText(/reached your plan’s limit for this month/)).toBeTruthy();
    expect(screen.queryByText(/plans/i)).toBeNull();
  });
});

// ---- «Compartir con la tripulación» (migration 0160) ------------------------------------

describe('sharing the answer with the crew', () => {
  const answer = {
    question: '¿Qué viento hay a 120 metros?',
    answer: 'Unos 9 metros por segundo del noroeste según Open-Meteo.',
    conversation_id: 'c-1',
    message_id: 'turn-1',
    truncated: false,
    audio_b64: null,
    audio_mime: null,
    voice_reason: null,
    seconds_remaining: 600,
  };
  async function paintAnswer(
    share: {
      status: 'idle' | 'sending' | 'shared';
      problem: string | null;
      onShare(): void;
    } | null,
    words = es.live,
  ) {
    await render(
      <AnswerPanel
        phase={{ kind: 'answer', answer, interrupted: null }}
        words={words}
        upgradable
        onClose={jest.fn()}
        onSubmit={jest.fn()}
        onReplay={jest.fn()}
        onSupport={jest.fn()}
        share={share}
      />,
    );
  }

  it('offers the share, says what it does, and shares on a tap', async () => {
    const onShare = jest.fn();
    await paintAnswer({ status: 'idle', problem: null, onShare });
    expect(screen.getByText(es.live.answer.shareHint)).toBeTruthy();
    fireEvent.press(screen.getByText(es.live.answer.share));
    expect(onShare).toHaveBeenCalledTimes(1);
  });

  it('once shared, says so and cannot be pressed again', async () => {
    const onShare = jest.fn();
    await paintAnswer({ status: 'shared', problem: null, onShare });
    fireEvent.press(screen.getByText(es.live.answer.shared));
    expect(onShare).not.toHaveBeenCalled();
    expect(screen.queryByText(es.live.answer.shareHint)).toBeNull();
  });

  it('says why it could not be shared, in place of the hint', async () => {
    await paintAnswer({
      status: 'idle',
      problem: 'Demasiadas respuestas compartidas.',
      onShare: jest.fn(),
    });
    expect(screen.getByText('Demasiadas respuestas compartidas.')).toBeTruthy();
    expect(screen.queryByText(es.live.answer.shareHint)).toBeNull();
  });

  it('has no share without a session (no tower) — and says it in English when there is', async () => {
    await paintAnswer(null);
    expect(screen.queryByText(es.live.answer.share)).toBeNull();
    await paintAnswer({ status: 'idle', problem: null, onShare: jest.fn() }, en.live);
    expect(screen.getByText(en.live.answer.share)).toBeTruthy();
  });
});
