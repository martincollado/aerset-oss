// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Rodando's TOWER (#372): the state of the crew's channel for one open session.
 *
 * Takes the log and its news from «Rodando»'s live socket (ADR-059: a `tower` push,
 * handed in through `ingest`) and, only while that socket is down, polls the same log
 * (`lib/tower.ts::openTowerPoller`); sends calls, chat lines and push-to-talk notes; and
 * PLAYS the notes other people send while the screen is open — one at a time, never
 * over another voice and never while muted (`packages/live-core/crew.ts::nextNote`).
 * Only what arrives LIVE is queued: somebody opening the screen is not played the
 * day's history.
 *
 * What it does NOT decide: whether a crew CALL is said and how it ranks in the alert
 * queue — the screen does that with the same queue as every other alert
 * (`RodandoScreen.tsx`, `crew.ts::crewAlertsOf`/`speaks`). This hook only hands it the
 * messages and when each one arrived.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { LiveTowerMessages } from '@/lib/i18n/messages';
import {
  fallbackPauseMs,
  openTowerPoller,
  type SocketTowerPush,
  stopsTheChannel,
  type TowerConnection,
  type TowerMessage,
  type TowerMessageIn,
  type TowerPresence,
  towerClient,
} from '@/lib/tower';
import { NOTE_TYPES, type Recorder, startRecording } from '@/lib/voice-ask';
import {
  applyTranscript,
  lastId,
  mergeMessages,
  nextNote,
  unreadCount,
} from '../../../../../packages/live-core/crew.ts';

/** THE SAME ceiling as `session_channel.MAX_VOICE_NOTE_MS` (the API refuses past it). */
export const MAX_NOTE_MS = 20_000;
/** A press shorter than this is a slip of the finger, not a note. */
const MIN_NOTE_MS = 400;

export type PttPhase = 'idle' | 'recording' | 'sending' | 'error';

export interface TowerFixture {
  messages: TowerMessage[];
  presence: TowerPresence[];
  connection: TowerConnection;
  transcribes: boolean;
  transcriptionReason: string | null;
  ptt?: PttPhase;
  pttStartedAt?: number;
  playing?: string | null;
  unread?: number;
}

export interface Tower {
  /** A session is open and the tower follows it. */
  active: boolean;
  messages: TowerMessage[];
  presence: TowerPresence[];
  connection: TowerConnection;
  transcribes: boolean;
  transcriptionReason: string | null;
  /** When each message ARRIVED on this screen (ms), for the ones that came live. */
  arrivedAt: Record<string, number>;
  unread: number;
  markSeen(): void;
  send(input: TowerMessageIn): Promise<string | null>;
  /**
   * Share ONE «Preguntar» answer of mine with the crew (`AskOut.message_id`); `null` on
   * success, else the sentence to show. The row lands in the log at once (and the API
   * answers the same row if it was already shared). Never spoken.
   */
  share(answerMessageId: string): Promise<string | null>;
  sending: boolean;
  feedback: string | null;
  ptt: {
    phase: PttPhase;
    startedAt: number | null;
    level: number | null;
    problem: string | null;
    press(): void;
    release(): void;
    cancel(): void;
  };
  playing: string | null;
  play(id: string): void;
  stopPlaying(): void;
  /** A `tower` push of the live socket: a page (history) or the news since the last. */
  ingest(push: SocketTowerPush): void;
}

interface Options {
  shootId: string;
  /** The OPEN session, or null: no session, no tower. */
  sessionId: string | null;
  copy: LiveTowerMessages;
  muted: () => boolean;
  /** Another voice is speaking now (an alert, the parte, an answer): notes wait. */
  speaking: () => boolean;
  /** A call by SOMEBODY ELSE arrived live: the screen buzzes the phone. */
  onCall?: (m: TowerMessage) => void;
  /** The live socket is connected: the news arrives by `ingest`, and nothing polls. */
  socketLive: boolean;
  fixture?: TowerFixture | null;
}

export function useTower(o: Options): Tower {
  const fx = o.fixture ?? null;
  const [messages, setMessages] = useState<TowerMessage[]>(fx?.messages ?? []);
  const [presence, setPresence] = useState<TowerPresence[]>(fx?.presence ?? []);
  const [connection, setConnection] = useState<TowerConnection>(fx?.connection ?? 'off');
  const [transcribes, setTranscribes] = useState(fx?.transcribes ?? false);
  const [transcriptionReason, setReason] = useState<string | null>(fx?.transcriptionReason ?? null);
  const [arrivedAt, setArrivedAt] = useState<Record<string, number>>({});
  const [seenUpTo, setSeenUpTo] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [pttPhase, setPttPhase] = useState<PttPhase>(fx?.ptt ?? 'idle');
  const [pttStartedAt, setPttStartedAt] = useState<number | null>(fx?.pttStartedAt ?? null);
  const [level, setLevel] = useState<number | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [playing, setPlaying] = useState<string | null>(fx?.playing ?? null);

  const opts = useRef(o);
  opts.current = o;
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  const known = useRef(new Set<string>());
  const queued = useRef<string[]>([]);
  const played = useRef(new Set<string>());
  const audio = useRef<HTMLAudioElement | null>(null);
  const audioUrl = useRef<string | null>(null);
  const recorder = useRef<Recorder | null>(null);
  const starting = useRef<Promise<void> | null>(null);
  const released = useRef(false);

  const client = useMemo(
    () => (o.sessionId ? towerClient(o.shootId, o.sessionId) : null),
    [o.shootId, o.sessionId],
  );

  const take = useCallback((incoming: TowerMessage[], live: boolean) => {
    if (incoming.length === 0) return;
    const fresh = incoming.filter((m) => !known.current.has(m.id));
    for (const m of incoming) known.current.add(m.id);
    if (live && fresh.length) {
      const at = Date.now();
      setArrivedAt((held) => {
        const next = { ...held };
        for (const m of fresh) next[m.id] = at;
        return next;
      });
      for (const m of fresh) {
        if (m.by_me) continue;
        if (m.kind === 'voice' && m.audio_available) queued.current.push(m.id);
        if (m.kind === 'alert') opts.current.onCall?.(m);
      }
    }
    setMessages((log) => mergeMessages(log, incoming));
  }, []);

  // --- the session's log: pushed by the live socket, polled only while it is down ------
  const sessionRef = useRef(o.sessionId);
  sessionRef.current = o.sessionId;
  /** A push for a session this hook has not switched to yet (the screen is a render behind). */
  const waiting = useRef<SocketTowerPush | null>(null);

  const apply = useCallback(
    (push: SocketTowerPush) => {
      take(push.messages, push.live);
      if (!push.live) setSeenUpTo(lastId(push.messages));
      for (const t of push.transcripts) setMessages((log) => applyTranscript(log, t));
      setPresence(push.presence);
      if (push.transcribes !== null) {
        setTranscribes(push.transcribes);
        setReason(push.transcription_reason);
      }
      setConnection(push.open ? 'live' : 'off');
    },
    [take],
  );

  const ingest = useCallback(
    (push: SocketTowerPush) => {
      if (fx || !push.session_id) return;
      if (push.session_id !== sessionRef.current) {
        waiting.current = push;
        return;
      }
      apply(push);
    },
    [apply, fx],
  );

  // A new session (or none): the log starts empty, and a push that arrived before the
  // screen switched to this session is applied now.
  useEffect(() => {
    if (fx || !client) {
      if (!fx) setConnection('off');
      return;
    }
    known.current = new Set();
    queued.current = [];
    setMessages([]);
    setConnection('connecting');
    const held = waiting.current;
    if (held && held.session_id === sessionRef.current) {
      waiting.current = null;
      apply(held);
    }
    const leave = () => client.leave();
    window.addEventListener('pagehide', leave);
    return () => {
      window.removeEventListener('pagehide', leave);
      void client.presence('left');
    };
  }, [client, fx, apply]);

  // The FALLBACK: only while the live socket is down. The first read of an empty log is
  // the HISTORY (shown, never played, never buzzed) and is retried until it answers — a
  // 404 while the API deploys, a 502, no line; only a refusal that asking again cannot
  // change stops it (`stopsTheChannel`). Then the poller, until the socket is back.
  useEffect(() => {
    if (fx || !client || o.socketLive) return;
    let stop: (() => void) | null = null;
    let cancelled = false;
    let retry = 0;
    const begin = async (failures: number) => {
      if (known.current.size === 0) {
        const r = await client.log();
        if (cancelled) return;
        if (!r.ok) {
          if (stopsTheChannel(r.status)) {
            setConnection('off');
            return;
          }
          setConnection('reconnecting');
          retry = window.setTimeout(() => void begin(failures + 1), fallbackPauseMs(failures + 1));
          return;
        }
        take(r.body.messages, false);
        setPresence(r.body.presence);
        setTranscribes(r.body.transcribes);
        setReason(r.body.transcription_reason);
        setSeenUpTo(lastId(r.body.messages));
        if (!r.body.open) {
          setConnection('off');
          return;
        }
      }
      if (cancelled) return;
      stop = openTowerPoller(client, () => lastId(messagesRef.current), {
        message: (m) => take([m], true),
        presence: setPresence,
        ended: () => setConnection('off'),
        connection: setConnection,
      });
    };
    void begin(0);
    return () => {
      cancelled = true;
      window.clearTimeout(retry);
      stop?.();
    };
  }, [client, fx, o.socketLive, take]);

  // --- playing the notes that arrive --------------------------------------------------
  const stopPlaying = useCallback(() => {
    audio.current?.pause();
    audio.current = null;
    if (audioUrl.current) URL.revokeObjectURL(audioUrl.current);
    audioUrl.current = null;
    setPlaying(null);
  }, []);

  const play = useCallback(
    (id: string) => {
      if (!client) return;
      played.current.add(id);
      stopPlaying();
      setPlaying(id);
      void fetch(client.audioUrl(id), { credentials: 'same-origin', cache: 'no-store' })
        .then(async (res) => {
          if (!res.ok) throw new Error(String(res.status));
          const url = URL.createObjectURL(await res.blob());
          audioUrl.current = url;
          const player = new Audio(url);
          audio.current = player;
          player.onended = () => {
            if (audio.current === player) stopPlaying();
          };
          await player.play();
        })
        .catch(() => stopPlaying());
    },
    [client, stopPlaying],
  );

  useEffect(() => {
    if (fx || !client) return;
    const id = window.setInterval(() => {
      if (opts.current.muted()) {
        if (audio.current) stopPlaying();
        return;
      }
      const next = nextNote(queued.current, played.current, {
        muted: false,
        busy: audio.current !== null || opts.current.speaking(),
      });
      if (next) play(next);
    }, 400);
    return () => window.clearInterval(id);
  }, [client, fx, play, stopPlaying]);

  useEffect(() => () => stopPlaying(), [stopPlaying]);

  // --- sending ----------------------------------------------------------------------------
  const send = useCallback(
    async (input: TowerMessageIn): Promise<string | null> => {
      if (!client) return opts.current.copy.sendFailed;
      setSending(true);
      setFeedback(null);
      const r = await client.send(input);
      setSending(false);
      if (!r.ok) return r.detail ?? opts.current.copy.sendFailed;
      take([r.body], false);
      if (input.kind === 'alert') setFeedback(opts.current.copy.sent);
      return null;
    },
    [client, take],
  );

  const share = useCallback(
    async (answerMessageId: string): Promise<string | null> => {
      if (!client) return opts.current.copy.shareFailed;
      const r = await client.share(answerMessageId);
      if (!r.ok) return r.detail ?? opts.current.copy.shareFailed;
      take([r.body], false);
      return null;
    },
    [client, take],
  );

  useEffect(() => {
    if (!feedback) return;
    const id = window.setTimeout(() => setFeedback(null), 4_000);
    return () => window.clearTimeout(id);
  }, [feedback]);

  // --- push-to-talk -----------------------------------------------------------------------
  const finish = useCallback(async () => {
    const held = recorder.current;
    recorder.current = null;
    setLevel(null);
    if (!held || !client) {
      setPttPhase('idle');
      return;
    }
    const recording = await held.stop();
    if (!recording || recording.durationMs < MIN_NOTE_MS) {
      setProblem(opts.current.copy.pttTooShort);
      setPttPhase('error');
      return;
    }
    setPttPhase('sending');
    const r = await client.note(recording.blob, Math.min(recording.durationMs, MAX_NOTE_MS));
    if (!r.ok) {
      setProblem(r.detail ?? opts.current.copy.pttFailed);
      setPttPhase('error');
      return;
    }
    take([r.body], false);
    setPttPhase('idle');
  }, [client, take]);

  const press = useCallback(() => {
    if (fx || !client || recorder.current || starting.current) return;
    released.current = false;
    setProblem(null);
    setPttPhase('recording');
    setPttStartedAt(Date.now());
    starting.current = startRecording((l) => setLevel(l), MAX_NOTE_MS, NOTE_TYPES).then((rec) => {
      starting.current = null;
      if (!rec) {
        setProblem(opts.current.copy.pttNoMic);
        setPttPhase('error');
        return;
      }
      recorder.current = rec;
      if (released.current) void finish();
    });
  }, [client, finish, fx]);

  const release = useCallback(() => {
    if (fx) return;
    released.current = true;
    if (recorder.current) void finish();
  }, [finish, fx]);

  const cancel = useCallback(() => {
    released.current = true;
    recorder.current?.cancel();
    recorder.current = null;
    setLevel(null);
    setPttPhase('idle');
  }, []);

  // The recorder stops itself at the ceiling: send what it has.
  useEffect(() => {
    if (pttPhase !== 'recording' || fx || pttStartedAt === null) return;
    const id = window.setTimeout(() => {
      released.current = true;
      if (recorder.current) void finish();
    }, MAX_NOTE_MS + 50);
    return () => window.clearTimeout(id);
  }, [pttPhase, pttStartedAt, finish, fx]);

  const markSeen = useCallback(() => setSeenUpTo(lastId(messagesRef.current)), []);

  return {
    active: Boolean(client) || Boolean(fx),
    messages,
    presence,
    connection,
    transcribes,
    transcriptionReason,
    arrivedAt,
    unread: fx?.unread ?? unreadCount(messages, seenUpTo),
    markSeen,
    send,
    share,
    sending,
    feedback,
    ptt: {
      phase: pttPhase,
      startedAt: pttStartedAt,
      level,
      problem,
      press,
      release,
      cancel,
    },
    playing,
    play,
    stopPlaying,
    ingest,
  };
}
