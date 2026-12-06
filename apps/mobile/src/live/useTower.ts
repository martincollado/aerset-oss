// SPDX-License-Identifier: AGPL-3.0-or-later
import { createAudioPlayer } from 'expo-audio';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import type { AersetClient } from '@/api/client';
import {
  applyTranscript,
  lastId,
  mergeMessages,
  nextNote,
  transcriptState,
  unreadCount,
} from './core';
import type { SocketTowerPush, TowerMessage, TowerMessageIn, TowerPresence } from './model';
import { type Microphone, phoneMicrophone } from './recording';
import {
  fallbackPauseMs,
  markPresence,
  noteFile,
  readChannel,
  runTowerPoller,
  sendTowerMessage,
  shareAnswer,
  stopsTheChannel,
  type TowerConnection,
  uploadVoiceNote,
} from './tower';
import { prepareAudioSession } from './voice';

/**
 * «Rodando»'s TOWER (#372) on the phone: the crew channel's whole behaviour, with
 * no pixel in it. `TowerPanel.tsx` paints it; `useRodando.ts` reads its crew calls
 * into the alert queue.
 *
 * - **Only while the session is OPEN and the app is in front.** The channel is the
 *   session's; before it starts there is nothing to join, and with the app in the
 *   background iOS suspends it anyway — so the stream is closed, the person is
 *   marked as LEFT (others see who will not hear them), and on the way back the
 *   log is read again from where it stopped. A locked phone receives nothing: the
 *   panel says so, always.
 * - **The log is the server's**, folded by id (`mergeMessages`): the live socket's
 *   pushes (ADR-059, `fromSocket`), the polling fallback while the socket is down and
 *   my own sends land in one list, in the API's order, each message once. While the
 *   socket is up nothing polls.
 * - **What arrived LIVE is not what was in the history.** A crew call or a voice
 *   note from somebody else that arrives while the screen is open buzzes (the
 *   caller decides how, `onCall`) and, for a note, PLAYS by itself — one at a time,
 *   never over the voice that is speaking an alert, never while muted
 *   (`nextNote`). What the first read brings is shown, not played at somebody who
 *   just opened the screen.
 * - **Push-to-talk** records like «Preguntar» (`recording.ts`: mono 22 kHz AAC), stops
 *   by itself at the API's ceiling (`max_voice_note_ms`, 20 s), and a slide off the
 *   button cancels it. Every voice is silenced first, the countdown starts when the
 *   microphone is REALLY recording (`ready`), and a microphone that does not answer is
 *   an error on screen (`mic_unavailable`) — never a frozen «Grabando» (build 6).
 */

/** A pause that a closing screen cuts short. */
function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) return resolve();
    const timer = setTimeout(done, ms);
    function done() {
      clearTimeout(timer);
      signal.removeEventListener('abort', done);
      resolve();
    }
    signal.addEventListener('abort', done);
  });
}

/** A hold shorter than this is a tap, not a note. */
export const SHORTEST_NOTE_MS = 600;
/** How often the note queue looks for a gap in the voice. */
const PUMP_EVERY_MS = 700;

export type TowerFixture = {
  messages: TowerMessage[];
  presence: TowerPresence[];
  transcribes: boolean;
  reason: string | null;
  connection: TowerConnection;
  arrivedAt?: Record<string, number>;
  seenUpTo?: string | null;
};

export type TalkPhase =
  | { kind: 'idle' }
  /** `ready` = the microphone is recording; until then it is still opening. */
  | { kind: 'recording'; since: number; outside: boolean; ready: boolean }
  | { kind: 'sending' }
  | {
      kind: 'error';
      reason: 'too_short' | 'no_microphone' | 'mic_unavailable' | 'offline' | 'failed';
      detail: string | null;
    };

export type SendOutcome =
  | { ok: true }
  | { ok: false; reason: 'offline' | 'refused'; detail: string | null };

export type TowerLimits = {
  text: number;
  custom: number;
  noteMs: number;
  retentionDays: number;
};

/** The API's own numbers (`ChannelOut`), until the first read brings them. */
export const DEFAULT_LIMITS: TowerLimits = {
  text: 500,
  custom: 80,
  noteMs: 20_000,
  retentionDays: 30,
};

export type Tower = {
  /** A session is open: the tower can be used. */
  open: boolean;
  messages: TowerMessage[];
  presence: TowerPresence[];
  connection: TowerConnection;
  transcribes: boolean;
  transcriptionReason: string | null;
  limits: TowerLimits;
  /** When each LIVE arrival reached this screen (ms) — what holds a crew call in the queue. */
  arrivedAt: Record<string, number>;
  unread: number;
  /** The person is looking at the tower: everything up to now is read. */
  markSeen(): void;
  send(body: TowerMessageIn): Promise<SendOutcome>;
  /**
   * Share ONE «Preguntar» answer of mine with the crew (migration 0160). The row lands
   * in the log at once; sharing it again is the same row. Never spoken, never buzzes.
   */
  share(answerMessageId: string): Promise<SendOutcome>;
  talk: TalkPhase;
  beginTalk(): void;
  /** Released ON the button: send. */
  endTalk(): void;
  /** Released OFF the button: drop it. */
  cancelTalk(): void;
  /** The finger left (or came back to) the button while recording. */
  setTalkOutside(outside: boolean): void;
  clearTalkError(): void;
  /** The note playing now, by id. */
  playing: string | null;
  play(id: string): void;
  stopPlaying(): void;
  noteErrors: Record<string, 'expired' | 'failed'>;
  /** A `tower` push of the live socket: a page (history) or the news since the last. */
  fromSocket(push: SocketTowerPush): void;
};

/**
 * Where a POLL reads from: the log's last id, or just before the oldest note still
 * transcribing — its transcript arrives as an update of a message the poll has
 * already seen, and `mergeMessages` keeps the later copy.
 */
export function pollCursor(log: readonly TowerMessage[], now: number): string | null {
  const at = log.findIndex((m) => m.kind === 'voice' && transcriptState(m, now) === 'pending');
  if (at < 0) return lastId(log);
  return at === 0 ? null : (log[at - 1]?.id ?? null);
}

export function useTower(options: {
  client: AersetClient;
  shootId: string;
  /** The OPEN session's id; `null` before it starts or after it ends. */
  sessionId: string | null;
  muted: boolean;
  /** Whether an alert or an answer is being SAID now: a note waits for it. */
  voiceBusy(): boolean;
  /** Silence every voice (alerts, answer, earcon): recording starts on a quiet session. */
  stopVoice?(): void;
  /**
   * The screen's own verdict on the network (`useRodando`). When it comes BACK the
   * channel starts again at once instead of waiting out its longest pause.
   */
  online?: boolean;
  /** A crew call from somebody else arrived LIVE (the caller buzzes). */
  onCall?(message: TowerMessage): void;
  /** The session ended (somebody ended it from another device). */
  onEnded?(): void;
  /** The live socket is connected (ADR-059): the news arrives by `fromSocket`, nothing polls. */
  socketLive?: boolean;
  fixture?: TowerFixture | null;
  /** The tests' microphone; the app's is `phoneMicrophone()`. */
  microphone?: Microphone;
}): Tower {
  const { client, shootId, sessionId } = options;
  const fixture = options.fixture ?? null;
  const opts = useRef(options);
  opts.current = options;

  const messagesRef = useRef<TowerMessage[]>(fixture?.messages ?? []);
  const [messages, setMessages] = useState<TowerMessage[]>(messagesRef.current);
  const [presence, setPresence] = useState<TowerPresence[]>(fixture?.presence ?? []);
  const [connection, setConnection] = useState<TowerConnection>(fixture?.connection ?? 'off');
  const [info, setInfo] = useState({
    transcribes: fixture?.transcribes ?? false,
    reason: fixture?.reason ?? null,
    limits: DEFAULT_LIMITS,
  });
  const limitsRef = useRef(info.limits);
  limitsRef.current = info.limits;
  const [arrivedAt, setArrivedAt] = useState<Record<string, number>>(fixture?.arrivedAt ?? {});
  const [seenUpTo, setSeenUpTo] = useState<string | null>(
    fixture ? (fixture.seenUpTo ?? null) : null,
  );
  const seenInitialised = useRef(fixture !== null);
  const [foreground, setForeground] = useState(AppState.currentState !== 'background');
  const sessionRef = useRef(sessionId);
  sessionRef.current = sessionId;

  const commit = useCallback((next: TowerMessage[]) => {
    messagesRef.current = next;
    setMessages(next);
  }, []);

  // ---- a new session is a new log ------------------------------------------------------
  const logOf = useRef<string | null>(sessionId);
  /** A push for a session this hook has not switched to yet (the screen is a render behind). */
  const waiting = useRef<SocketTowerPush | null>(null);
  const applyRef = useRef<(push: SocketTowerPush) => void>(() => undefined);
  useEffect(() => {
    if (fixture || sessionId === null || logOf.current === sessionId) return;
    logOf.current = sessionId;
    commit([]);
    setArrivedAt({});
    setSeenUpTo(null);
    seenInitialised.current = false;
    const held = waiting.current;
    if (held && held.session_id === sessionId) {
      waiting.current = null;
      applyRef.current(held);
    }
  }, [commit, fixture, sessionId]);

  // ---- the notes that play by themselves ----------------------------------------------
  const queued = useRef<string[]>([]);
  const played = useRef(new Set<string>());
  const playerRef = useRef<ReturnType<typeof createAudioPlayer> | null>(null);
  const playingRef = useRef<string | null>(null);
  const talkingRef = useRef(false);
  const [playing, setPlayingState] = useState<string | null>(null);
  const [noteErrors, setNoteErrors] = useState<Record<string, 'expired' | 'failed'>>({});
  const setPlaying = useCallback((id: string | null) => {
    playingRef.current = id;
    setPlayingState(id);
  }, []);

  const stopPlaying = useCallback(() => {
    const p = playerRef.current;
    playerRef.current = null;
    if (p) {
      try {
        p.pause();
        p.remove();
      } catch {
        /* already gone */
      }
    }
    setPlaying(null);
  }, [setPlaying]);

  const play = useCallback(
    (id: string) => {
      stopPlaying();
      played.current.add(id);
      const message = messagesRef.current.find((m) => m.id === id);
      const sid = sessionRef.current ?? logOf.current;
      if (!message || !sid || fixture) return;
      setPlaying(id);
      void (async () => {
        const r = await noteFile(opts.current.client, opts.current.shootId, sid, message);
        if (playingRef.current !== id) return;
        if (!r.ok) {
          const expired = r.status === 410;
          setNoteErrors((e) => ({ ...e, [id]: expired ? 'expired' : 'failed' }));
          if (expired) {
            commit(
              messagesRef.current.map((m) => (m.id === id ? { ...m, audio_available: false } : m)),
            );
          }
          setPlaying(null);
          return;
        }
        try {
          await prepareAudioSession(false);
          if (playingRef.current !== id) return;
          const p = createAudioPlayer(r.uri);
          playerRef.current = p;
          p.addListener('playbackStatusUpdate', (status) => {
            if (!status.didJustFinish || playerRef.current !== p) return;
            playerRef.current = null;
            p.remove();
            setPlaying(null);
          });
          p.play();
        } catch {
          setNoteErrors((e) => ({ ...e, [id]: 'failed' }));
          setPlaying(null);
        }
      })();
    },
    [commit, fixture, setPlaying, stopPlaying],
  );

  const pump = useCallback(() => {
    if (playingRef.current || talkingRef.current) return;
    const next = nextNote(queued.current, played.current, {
      muted: opts.current.muted,
      busy: opts.current.voiceBusy(),
    });
    if (next) play(next);
  }, [play]);

  useEffect(() => {
    if (fixture) return;
    const id = setInterval(pump, PUMP_EVERY_MS);
    return () => clearInterval(id);
  }, [fixture, pump]);

  // ---- what arrives ----------------------------------------------------------------------
  const ingest = useCallback(
    (list: readonly TowerMessage[], live: boolean) => {
      if (list.length === 0) return;
      const known = new Set(messagesRef.current.map((m) => m.id));
      const fresh = list.filter((m) => !known.has(m.id));
      commit(mergeMessages(messagesRef.current, list));
      if (!live) return;
      const at = Date.now();
      const arrivals: Record<string, number> = {};
      for (const m of fresh) {
        if (m.by_me) continue;
        arrivals[m.id] = at;
        if (m.kind === 'alert') opts.current.onCall?.(m);
        if (m.kind === 'voice' && m.audio_available) queued.current.push(m.id);
      }
      if (Object.keys(arrivals).length > 0) setArrivedAt((a) => ({ ...a, ...arrivals }));
      if (queued.current.length > 0) pump();
    },
    [commit, pump],
  );

  const applyPush = useCallback(
    (push: SocketTowerPush) => {
      if (push.transcribes !== null) {
        setInfo((i) => ({
          ...i,
          transcribes: push.transcribes ?? false,
          reason: push.transcription_reason ?? null,
        }));
      }
      setPresence(push.presence);
      ingest(push.messages, push.live);
      if (!push.live && !seenInitialised.current) {
        // What was said before this screen opened is the history, not news.
        seenInitialised.current = true;
        setSeenUpTo(lastId(messagesRef.current));
      }
      for (const t of push.transcripts) {
        commit(
          applyTranscript(messagesRef.current, {
            id: t.id,
            transcript_status: t.transcript_status,
            transcript: t.transcript ?? null,
          }),
        );
      }
      setConnection(push.open ? 'live' : 'off');
      if (!push.open) opts.current.onEnded?.();
    },
    [commit, ingest],
  );
  applyRef.current = applyPush;

  const fromSocket = useCallback(
    (push: SocketTowerPush) => {
      if (fixture || !push.session_id) return;
      if (push.session_id !== sessionRef.current) {
        waiting.current = push;
        return;
      }
      applyPush(push);
    },
    [applyPush, fixture],
  );

  // ---- in front or not -------------------------------------------------------------------
  useEffect(() => {
    if (fixture) return;
    const sub = AppState.addEventListener('change', (next) => setForeground(next !== 'background'));
    return () => sub.remove();
  }, [fixture]);

  // ---- the connection ----------------------------------------------------------------------
  const active = !fixture && sessionId !== null && foreground;
  const socketLive = options.socketLive ?? false;
  // The network came back: start over now (the backoff may be waiting up to 30 s).
  const [wake, setWake] = useState(0);
  const wasOnline = useRef(options.online ?? true);
  useEffect(() => {
    const online = options.online ?? true;
    if (online && !wasOnline.current) setWake((w) => w + 1);
    wasOnline.current = online;
  }, [options.online]);

  // Closed, in the background or over: the others see I will not hear them.
  useEffect(() => {
    if (!active || sessionId === null) {
      if (!fixture) setConnection('off');
      return;
    }
    return () => {
      void markPresence(client, shootId, sessionId, 'left');
    };
  }, [active, client, fixture, sessionId, shootId]);

  // The FALLBACK (ADR-059): only while the live socket is down. The first read of an
  // empty log is the HISTORY (shown, never played, never buzzed) and is retried until it
  // answers instead of letting the poller deliver it as news. A refusal that asking
  // again cannot change stops; anything else — no line, a 5xx, a 404 while the API
  // deploys (build 6) — waits a little longer each time (≤ 30 s). Then the poller,
  // until the socket says `hello` again.
  useEffect(() => {
    void wake; // a dependency on purpose: a new value restarts the fallback
    if (!active || sessionId === null || socketLive) return;
    let alive = true;
    let runner: { stop(): void } | null = null;
    const wait = new AbortController();
    setConnection('reconnecting');
    void (async () => {
      if (messagesRef.current.length === 0) {
        let r = await readChannel(client, shootId, sessionId, null);
        for (let failures = 1; alive && !r.ok; failures += 1) {
          if (r.status !== null && stopsTheChannel(r.status)) {
            setConnection('off');
            if (r.status === 409 || r.status === 410) opts.current.onEnded?.();
            return;
          }
          await pause(fallbackPauseMs(failures), wait.signal);
          if (!alive) return;
          r = await readChannel(client, shootId, sessionId, null);
        }
        if (!alive || !r.ok) return;
        setInfo({
          transcribes: r.data.transcribes,
          reason: r.data.transcription_reason ?? null,
          limits: {
            text: r.data.max_text_chars,
            custom: r.data.max_custom_alert_chars,
            noteMs: r.data.max_voice_note_ms,
            retentionDays: r.data.voice_note_retention_days,
          },
        });
        setPresence(r.data.presence);
        ingest(r.data.messages, false);
        if (!seenInitialised.current) {
          seenInitialised.current = true;
          setSeenUpTo(lastId(messagesRef.current));
        }
        if (!r.data.open) {
          setConnection('off');
          opts.current.onEnded?.();
          return;
        }
      }
      if (!alive) return;
      runner = runTowerPoller({
        poll: (after) => readChannel(client, shootId, sessionId, after),
        here: () => markPresence(client, shootId, sessionId, 'here'),
        pollAfter: () => pollCursor(messagesRef.current, Date.now()),
        onMessages: (list) => {
          if (alive) ingest(list, true);
        },
        onPresence: (p) => {
          if (alive) setPresence(p);
        },
        onEnded: () => {
          if (alive) opts.current.onEnded?.();
        },
        onConnection: (c) => {
          if (alive) setConnection(c);
        },
        onRefused: (status) => {
          // The session ended elsewhere while the channel was open: read who is right.
          if (alive && (status === 409 || status === 410)) opts.current.onEnded?.();
        },
      });
    })();
    return () => {
      alive = false;
      wait.abort();
      runner?.stop();
    };
  }, [active, client, ingest, sessionId, shootId, socketLive, wake]);

  // Playback stops with the session and with the screen.
  useEffect(() => {
    if (!active) stopPlaying();
  }, [active, stopPlaying]);
  useEffect(() => () => stopPlaying(), [stopPlaying]);

  // ---- push-to-talk ----------------------------------------------------------------------
  const micRef = useRef<Microphone | null>(null);
  const mic = useCallback((): Microphone => {
    micRef.current ??= opts.current.microphone ?? phoneMicrophone();
    return micRef.current;
  }, []);
  const [talk, setTalk] = useState<TalkPhase>({ kind: 'idle' });
  /** The take in progress (a counter, so a late answer of an old take is recognised). */
  const started = useRef<number | null>(null);
  const takes = useRef(0);
  /** When the microphone REALLY started recording; `null` while it is still opening. */
  const recordingSince = useRef<number | null>(null);
  const autoStop = useRef<ReturnType<typeof setTimeout> | null>(null);

  const finish = useCallback(
    async (send: boolean) => {
      const take = started.current;
      if (take === null) return;
      started.current = null;
      talkingRef.current = false;
      if (autoStop.current) clearTimeout(autoStop.current);
      autoStop.current = null;
      const since = recordingSince.current;
      recordingSince.current = null;
      // Never a native getter here (`isRecording`, `uri`): `recording.ts` keeps its own
      // state and reads the file only after `stop()` answered. A finger lifted while the
      // microphone is still opening cancels the take; `beginTalk` sees it and cleans up.
      if (!send) {
        setTalk({ kind: 'idle' });
        mic().cancel();
        return;
      }
      const r = await mic().finish();
      const sid = sessionRef.current;
      if (!sid) {
        setTalk({ kind: 'idle' });
        return;
      }
      if (since === null) {
        setTalk({ kind: 'error', reason: 'too_short', detail: null });
        return;
      }
      if (!r.ok) {
        setTalk({
          kind: 'error',
          reason: r.reason === 'none' ? 'too_short' : 'mic_unavailable',
          detail: null,
        });
        return;
      }
      const held = Math.min(Date.now() - since, limitsRef.current.noteMs);
      if (held < SHORTEST_NOTE_MS) {
        setTalk({ kind: 'error', reason: 'too_short', detail: null });
        return;
      }
      setTalk({ kind: 'sending' });
      const sent = await uploadVoiceNote(opts.current.client, opts.current.shootId, sid, {
        uri: r.uri,
        durationMs: held,
      });
      if (sent.ok) {
        ingest([sent.data], false);
        setTalk({ kind: 'idle' });
      } else {
        setTalk({
          kind: 'error',
          reason: sent.status === null ? 'offline' : 'failed',
          detail: sent.detail,
        });
      }
    },
    [ingest, mic],
  );

  const beginTalk = useCallback(() => {
    if (!sessionRef.current || started.current !== null || fixture) return;
    // A quiet session: no note, no alert and no answer playing while the microphone opens.
    stopPlaying();
    opts.current.stopVoice?.();
    talkingRef.current = true;
    takes.current += 1;
    const take = takes.current;
    started.current = take;
    recordingSince.current = null;
    setTalk({ kind: 'recording', since: Date.now(), outside: false, ready: false });
    void (async () => {
      const r = await mic().start();
      if (started.current !== take) {
        // Released while opening. If the microphone did not answer, that is what to say —
        // «too short» would send the person to hold longer at a microphone that is stuck.
        if (!r.ok && r.reason === 'mic_unavailable') {
          setTalk((t) =>
            t.kind === 'recording' || t.kind === 'sending'
              ? t
              : { kind: 'error', reason: 'mic_unavailable', detail: null },
          );
        }
        return;
      }
      if (!r.ok) {
        started.current = null;
        talkingRef.current = false;
        setTalk({
          kind: 'error',
          reason: r.reason === 'no_microphone' ? 'no_microphone' : 'mic_unavailable',
          detail: null,
        });
        return;
      }
      const since = Date.now();
      recordingSince.current = since;
      setTalk((t) =>
        t.kind === 'recording'
          ? { ...t, since, ready: true }
          : { kind: 'recording', since, outside: false, ready: true },
      );
      autoStop.current = setTimeout(() => void finish(true), limitsRef.current.noteMs);
    })();
  }, [finish, fixture, mic, stopPlaying]);

  // Leaving the screen (or the session) with the button held releases the microphone.
  useEffect(
    () => () => {
      if (autoStop.current) clearTimeout(autoStop.current);
      if (started.current !== null) {
        started.current = null;
        micRef.current?.cancel();
      }
    },
    [],
  );

  // ---- sending -----------------------------------------------------------------------------
  const send = useCallback(
    async (body: TowerMessageIn): Promise<SendOutcome> => {
      const sid = sessionRef.current;
      if (!sid) return { ok: false, reason: 'refused', detail: null };
      if (opts.current.fixture) return { ok: true };
      const r = await sendTowerMessage(opts.current.client, opts.current.shootId, sid, body);
      if (r.ok) {
        ingest([r.data], false);
        return { ok: true };
      }
      return { ok: false, reason: r.status === null ? 'offline' : 'refused', detail: r.detail };
    },
    [ingest],
  );

  const share = useCallback(
    async (answerMessageId: string): Promise<SendOutcome> => {
      const sid = sessionRef.current;
      if (!sid) return { ok: false, reason: 'refused', detail: null };
      if (opts.current.fixture) return { ok: true };
      const r = await shareAnswer(opts.current.client, opts.current.shootId, sid, answerMessageId);
      if (r.ok) {
        ingest([r.data], false);
        return { ok: true };
      }
      return { ok: false, reason: r.status === null ? 'offline' : 'refused', detail: r.detail };
    },
    [ingest],
  );

  const markSeen = useCallback(() => {
    const last = lastId(messagesRef.current);
    setSeenUpTo((was) => (was === last ? was : last));
  }, []);

  return {
    open: sessionId !== null,
    messages,
    presence,
    connection,
    transcribes: info.transcribes,
    transcriptionReason: info.reason,
    limits: info.limits,
    arrivedAt,
    unread: unreadCount(messages, seenUpTo),
    markSeen,
    send,
    share,
    talk,
    beginTalk,
    endTalk: () => void finish(true),
    cancelTalk: () => void finish(false),
    setTalkOutside: (outside) =>
      setTalk((t) => (t.kind === 'recording' && t.outside !== outside ? { ...t, outside } : t)),
    clearTalkError: () => setTalk((t) => (t.kind === 'error' ? { kind: 'idle' } : t)),
    playing,
    play,
    stopPlaying,
    noteErrors,
    fromSocket,
  };
}
