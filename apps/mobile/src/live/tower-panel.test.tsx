// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import * as Haptics from 'expo-haptics';
import { en } from '@/i18n/en';
import { es } from '@/i18n/es';
import { PALETTES } from '@/theme/tokens';
import { CREW_HOLD_MS, DEFAULT_POLICY, mergeAlerts, reconcile, speaks, voiceState } from './core';
import { CREW_CALLS, crewQueue, type ScreenAlert, type TowerMessage } from './model';
import { AlertCard } from './parts';
import { callLook, TowerButton, TowerPanel } from './TowerPanel';
import { DEFAULT_LIMITS, type SendOutcome, type Tower } from './useTower';
import { voiceFacts } from './voice';

jest.mock('expo-audio', () => ({
  createAudioPlayer: jest.fn(),
  setAudioModeAsync: jest.fn(async () => undefined),
  useAudioRecorder: () => ({}),
  RecordingPresets: { HIGH_QUALITY: {} },
}));
jest.mock('expo-file-system', () => ({ Directory: jest.fn(), File: jest.fn(), Paths: {} }));
jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
jest.mock('expo-haptics', () => ({
  impactAsync: jest.fn(async () => undefined),
  notificationAsync: jest.fn(async () => undefined),
  ImpactFeedbackStyle: { Medium: 'medium' },
  NotificationFeedbackType: { Success: 'success', Error: 'error', Warning: 'warning' },
}));

/**
 * The tower panel (#372) in the states a person meets it — before the session, live
 * with a log, polling — and a crew call from somebody else: on top of the queue,
 * shown BIG, and said even when nobody is flying.
 */

const NOW = Date.parse('2026-10-01T17:05:00Z');

const MSG = (id: string, over: Partial<TowerMessage> = {}): TowerMessage => ({
  id,
  session_id: 's-1',
  kind: 'text',
  created_at: '2026-10-01T17:04:30Z',
  by_me: false,
  sender_name: 'Lucía Ortega',
  crew_role: 'observer',
  audio_available: false,
  ...over,
});

function aTower(over: Partial<Tower> = {}): Tower {
  return {
    open: true,
    messages: [],
    presence: [
      { user_name: 'Martín', crew_role: 'pilot', me: true, since: '2026-10-01T16:00:00Z' },
      {
        user_name: 'Lucía Ortega',
        crew_role: 'observer',
        me: false,
        since: '2026-10-01T16:01:00Z',
      },
    ],
    connection: 'live',
    transcribes: false,
    transcriptionReason: 'not_in_plan',
    limits: DEFAULT_LIMITS,
    arrivedAt: {},
    unread: 0,
    markSeen: jest.fn(),
    send: jest.fn(async () => ({ ok: true as const })),
    share: jest.fn(async () => ({ ok: true as const })),
    fromSocket: jest.fn(),
    talk: { kind: 'idle' },
    beginTalk: jest.fn(),
    endTalk: jest.fn(),
    cancelTalk: jest.fn(),
    setTalkOutside: jest.fn(),
    clearTalkError: jest.fn(),
    playing: null,
    play: jest.fn(),
    stopPlaying: jest.fn(),
    noteErrors: {},
    ...over,
  };
}

const t = es.live.tower;

describe('the tower panel', () => {
  it('before the session says when it opens, and the two lines that always stand', async () => {
    await render(
      <TowerPanel tower={aTower({ open: false })} words={es.live} now={NOW} layout="inline" />,
    );
    expect(screen.getByText(t.closedBody)).toBeTruthy();
    expect(screen.getByText(t.notRadio)).toBeTruthy();
    expect(screen.getByText(t.foregroundOnly)).toBeTruthy();
    expect(screen.queryByTestId('tower-call-stop')).toBeNull();
  });

  it('live: who is here, the seven calls and the log with each kind of message', async () => {
    const tower = aTower({
      messages: [
        MSG('m1', { text: 'Estoy en el espigón' }),
        MSG('m2', {
          kind: 'alert',
          alert_type: 'stop',
          reason: 'crew.stop',
          message: 'Aviso de la tripulación. El observador pide parar.',
        }),
        MSG('m3', {
          kind: 'voice',
          audio_available: true,
          audio_ms: 7400,
          transcript_status: 'done',
          transcript: 'subo a sesenta',
        }),
        MSG('m4', {
          kind: 'voice',
          audio_available: true,
          audio_ms: 4000,
          created_at: '2026-10-01T17:04:50Z',
          transcript_status: 'pending',
        }),
        MSG('m5', {
          kind: 'voice',
          audio_available: true,
          audio_ms: 2000,
          transcript_status: 'none',
        }),
        MSG('m6', {
          kind: 'voice',
          audio_available: false,
          audio_ms: 3000,
          transcript_status: 'none',
        }),
      ],
    });
    await render(<TowerPanel tower={tower} words={es.live} now={NOW} layout="inline" />);
    expect(screen.getByText(t.connection.live as string)).toBeTruthy();
    expect(screen.getByText('Lucía Ortega · Observador')).toBeTruthy();
    expect(screen.getByText('Martín · Piloto · tú')).toBeTruthy();
    for (const call of ['stop', 'land', 'hold', 'traffic', 'people', 'battery', 'custom']) {
      expect(screen.getByTestId(`tower-call-${call}`)).toBeTruthy();
    }
    expect(screen.getByText('Estoy en el espigón')).toBeTruthy();
    expect(screen.getByText('PARA')).toBeTruthy();
    expect(screen.getByTestId('tower-transcript-m3').props.children).toBe('«subo a sesenta»');
    expect(screen.getByTestId('tower-transcript-m4').props.children).toBe(t.note.pending);
    expect(screen.getByTestId('tower-transcript-m5').props.children).toBe(t.note.none.not_in_plan);
    expect(screen.getByText('Audio borrado a los 30 días')).toBeTruthy();
    expect(screen.queryByTestId('tower-play-m6')).toBeNull();
    await fireEvent.press(screen.getByTestId('tower-play-m3'));
    expect(tower.play).toHaveBeenCalledWith('m3');
    expect(screen.getByText(t.talk.idle)).toBeTruthy();
  });

  it('polling is said, with what it means', async () => {
    await render(
      <TowerPanel
        tower={aTower({ connection: 'polling' })}
        words={en.live}
        now={NOW}
        layout="inline"
      />,
    );
    expect(screen.getByText(en.live.tower.connection.polling as string)).toBeTruthy();
    expect(screen.getByText(en.live.tower.connectionHint.polling as string)).toBeTruthy();
  });

  it('a call goes out at once; traffic asks for its sector first', async () => {
    const tower = aTower();
    await render(<TowerPanel tower={tower} words={es.live} now={NOW} layout="inline" />);
    await fireEvent.press(screen.getByTestId('tower-call-stop'));
    expect(tower.send).toHaveBeenCalledWith({ kind: 'alert', alert_type: 'stop' });
    await fireEvent.press(screen.getByTestId('tower-call-traffic'));
    await fireEvent.press(screen.getByTestId('tower-sector-ne'));
    expect(tower.send).toHaveBeenLastCalledWith({
      kind: 'alert',
      alert_type: 'traffic',
      sector: 'ne',
    });
  });

  it('ONE tap marks ONE call: the others stay live and unmarked while it sends (build 7)', async () => {
    let answer: (o: SendOutcome) => void = () => undefined;
    const send = jest.fn(
      (body: { alert_type?: string }) =>
        new Promise<SendOutcome>((resolve) => {
          if (body.alert_type === 'hold') answer = resolve;
          else resolve({ ok: true });
        }),
    );
    const tower = aTower({ send: send as unknown as Tower['send'] });
    await render(<TowerPanel tower={tower} words={es.live} now={NOW} layout="inline" />);

    await fireEvent.press(screen.getByTestId('tower-call-hold'));
    // The tapped call says it is sending, refuses a second tap — and it is the only one.
    expect(screen.getByTestId('tower-call-hold-sending')).toBeTruthy();
    expect(screen.getByTestId('tower-call-hold')).toBeDisabled();
    expect(Haptics.impactAsync).toHaveBeenCalled();
    for (const other of CREW_CALLS.filter((c) => c !== 'hold')) {
      const button = screen.getByTestId(`tower-call-${other}`);
      expect(button).toBeEnabled();
      expect(button).not.toBeBusy();
      expect(screen.queryByTestId(`tower-call-${other}-sending`)).toBeNull();
      // Nothing dims the rest of the grid any more.
      expect(button).not.toHaveStyle({ opacity: 0.5 });
    }
    // «Para» right after «Espera» does not wait for the network.
    await fireEvent.press(screen.getByTestId('tower-call-stop'));
    expect(send).toHaveBeenLastCalledWith({ kind: 'alert', alert_type: 'stop' });

    await act(async () => answer({ ok: true }));
    expect(screen.getByTestId('tower-call-hold-sent')).toBeTruthy();
    // «Espera» and «Para» were both sent; nothing else says so.
    expect(screen.getAllByText(t.callSent)).toHaveLength(2);
    for (const other of CREW_CALLS.filter((c) => c !== 'hold' && c !== 'stop')) {
      expect(screen.queryByTestId(`tower-call-${other}-sent`)).toBeNull();
    }
    expect(Haptics.notificationAsync).toHaveBeenCalledWith('success');
  });

  it('a refused call goes back to rest and says why, never «sent»', async () => {
    const tower = aTower({
      send: jest.fn(async () => ({ ok: false as const, reason: 'offline' as const, detail: null })),
    });
    await render(<TowerPanel tower={tower} words={es.live} now={NOW} layout="inline" />);
    await fireEvent.press(screen.getByTestId('tower-call-battery'));
    expect(screen.queryByTestId('tower-call-battery-sent')).toBeNull();
    expect(screen.queryByTestId('tower-call-battery-sending')).toBeNull();
    expect(screen.getByText(t.sendOffline)).toBeTruthy();
    expect(screen.getByTestId('tower-call-battery')).toBeEnabled();
  });

  it('the thumb changes the call it is on, in both palettes', () => {
    for (const palette of [PALETTES.light, PALETTES.dark]) {
      for (const call of CREW_CALLS) {
        const look = callLook(call, palette);
        expect(look.pressedFill).not.toBe(look.fill);
      }
    }
  });

  it('the phone button carries the unread count', async () => {
    await render(<TowerButton unread={3} words={es.live} onPress={jest.fn()} />);
    expect(screen.getByTestId('tower-unread')).toBeTruthy();
    expect(screen.getByText('3')).toBeTruthy();
  });
});

describe('a crew call from somebody else', () => {
  const call = MSG('c1', {
    kind: 'alert',
    alert_type: 'stop',
    severity: 'warning',
    reason: 'crew.stop',
    facts: { crew_role: 'observer', sector: null, text: null },
    message: 'Aviso de la tripulación. El observador pide parar.',
  });

  it('goes to the TOP of the queue and is announced, even before take-off', () => {
    const crew = crewQueue([call, MSG('c2', { kind: 'alert', by_me: true })], NOW, { c1: NOW });
    expect(crew.map((a) => a.key)).toEqual(['crew.c1']);
    const traffic: ScreenAlert = {
      key: 'traffic.nearest',
      type: 'traffic',
      priority: 1,
      severity: 'warning',
      source: 'adsblol_ogn',
      reason: 'live.traffic.approaching',
      facts: {},
      message: 'Tráfico.',
    };
    const present = mergeAlerts<ScreenAlert>(crew, [traffic]);
    const r = reconcile(present, {}, DEFAULT_POLICY, NOW, true);
    expect(r.queue[0]?.alert.key).toBe('crew.c1');
    expect(r.announce[0]?.key).toBe('crew.c1');
    // The checklist «before take-off» is not done: the voice WAITS — and still says it.
    const voice = voiceState(true, {
      phases: [{ phase: 'before_takeoff', items: [{ state: 'TODO' }] }],
    } as never);
    expect(voice).toBe('waiting');
    expect(speaks(r.announce[0] as ScreenAlert, { muted: false, voice })).toBe(true);
    expect(speaks(traffic, { muted: false, voice })).toBe(false);
    expect(speaks(r.announce[0] as ScreenAlert, { muted: true, voice: 'flying' })).toBe(false);
    // Said once: the next tick does not repeat it.
    const again = reconcile(present, r.memories, DEFAULT_POLICY, NOW + 30_000, true);
    expect(again.announce.map((a) => a.key)).not.toContain('crew.c1');
    // And it leaves the queue after its hold.
    expect(crewQueue([call], NOW + CREW_HOLD_MS + 1, { c1: NOW })).toEqual([]);
  });

  it('is shown BIG with who called it', async () => {
    const [alert] = crewQueue([call], NOW, { c1: NOW });
    await render(
      <AlertCard
        queue={[{ alert: alert as ScreenAlert, seenAt: NOW }]}
        words={es.live}
        locale="es"
        apiLocale="es"
      />,
    );
    expect(screen.getByText('PARA')).toBeTruthy();
    expect(screen.getByText('Aviso de la tripulación. El observador pide parar.')).toBeTruthy();
    expect(screen.getByTestId('live-alert-crew-source').props.children).toMatch(
      /^TORRE · Lucía Ortega · Observador · \d\d:\d\d$/,
    );
  });

  it('goes to the premium voice with its role and sector only, never a text', () => {
    expect(voiceFacts('crew.stop', { crew_role: 'observer', sector: null, text: null })).toEqual({
      crew_role: 'observer',
    });
    expect(voiceFacts('crew.traffic', { crew_role: 'crew', sector: 'ne', text: 'x' })).toEqual({
      crew_role: 'crew',
      sector: 'ne',
    });
    const facts = { distance_km: 3 };
    expect(voiceFacts('live.traffic.approaching', facts)).toBe(facts);
  });
});

// ---- a «Preguntar» answer shared with the crew (migration 0160) -------------------------

describe('a shared answer in the log', () => {
  const shared = (over: Partial<TowerMessage> = {}) =>
    MSG('a1', {
      kind: 'ask',
      question: '¿Qué viento hay a 120 metros?',
      answer: 'La previsión de Open-Meteo da unos 9 metros por segundo del noroeste a 120 metros.',
      answered_at: '2026-10-01T17:03:00Z',
      consulted: ['flight_requirements', 'search_regulation', 'flight_requirements'],
      answer_message_id: 'turn-1',
      text: 'línea para binarios viejos',
      ...over,
    });

  it('says who shared it, the question, the answer, what it consulted and the rule', async () => {
    await render(
      <TowerPanel
        tower={aTower({ messages: [shared()] })}
        words={es.live}
        now={NOW}
        layout="inline"
      />,
    );
    const s = t.sharedAnswer;
    expect(screen.getByText(new RegExp(`${s.kicker} · compartida por Lucía Ortega`))).toBeTruthy();
    expect(screen.getByText('¿Qué viento hay a 120 metros?')).toBeTruthy();
    expect(screen.getByText(/unos 9 metros por segundo del noroeste/)).toBeTruthy();
    // The tools as nouns, once each and in order — never the identifier.
    expect(
      screen.getByText(/Consultó: la meteo y el espacio aéreo · la normativa · Respondida a las/),
    ).toBeTruthy();
    expect(screen.queryByText(/flight_requirements/)).toBeNull();
    expect(screen.getByText(s.advisory)).toBeTruthy();
    // The one-line fallback is for OLDER binaries; this one paints the parts.
    expect(screen.queryByText('línea para binarios viejos')).toBeNull();
  });

  it('says «compartida por ti» on my own share, in English too', async () => {
    await render(
      <TowerPanel
        tower={aTower({ messages: [shared({ by_me: true })] })}
        words={en.live}
        now={NOW}
        layout="inline"
      />,
    );
    expect(screen.getByText(/Assistant answer · shared by you/)).toBeTruthy();
    expect(screen.getByText(en.live.tower.sharedAnswer.advisory)).toBeTruthy();
  });

  it('never buzzes nor joins the alert queue', async () => {
    (Haptics.notificationAsync as jest.Mock).mockClear();
    const queue = crewQueue([shared()], NOW, {});
    expect(queue).toEqual([]);
    expect(Haptics.notificationAsync).not.toHaveBeenCalled();
  });
});
