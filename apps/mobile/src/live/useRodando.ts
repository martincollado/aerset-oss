// SPDX-License-Identifier: AGPL-3.0-or-later
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as Haptics from 'expo-haptics';
import { activateKeepAwakeAsync, deactivateKeepAwake } from 'expo-keep-awake';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AppState } from 'react-native';
import type { AersetClient } from '@/api/client';
import type { Locale } from '@/i18n';
import {
  activeSession,
  endSession,
  ensureKit,
  pieceByCode,
  readChecklist,
  readLive,
  readSession,
  readTraffic,
  readVoice,
  readZones,
  saveVoicePreferences,
  sendEvent,
  startSession,
  tickItem,
} from './api';
import { type Ask, type AskPhase, useAsk } from './ask';
import {
  type AlertPolicy,
  type AnnouncerStyle,
  announcerFor,
  BRIEF_EVERY_MIN,
  byQueueOrder,
  CONNECTION_LOST_KEY,
  compose,
  createSpeaker,
  DEFAULT_POLICY,
  type Memories,
  mergeAlerts,
  nextBriefAt,
  PACKAGE_VERSION,
  type PackedZone,
  type QueueEntry,
  reconcile,
  reportAlert,
  reportFacts,
  SAMPLE_FACTS,
  SAMPLE_REASON,
  type Speaker,
  type SpokenAlert,
  serverOffset,
  speaks,
  type VoiceState,
  voiceState,
} from './core';
import { phoneEarcons } from './earcons';
import {
  buzzes,
  CRITICAL_TYPES,
  connectionAlert,
  crewQueue,
  type LiveAlert,
  type LiveChecklist,
  type LiveChecklistItem,
  type LivePhase,
  type LiveTraffic,
  type PendingEvent,
  packedZones,
  type ScannedPiece,
  type ScreenAlert,
  type SessionEventIn,
  type ShootLive,
  type ShootSession,
  type SocketFeedPush,
  type TowerMessage,
  URGENT_CALLS,
  type VoiceStatus,
  withMark,
} from './model';
import { type LivePackage, loadPackage, savePackage } from './package';
import { type LiveSocketStatus, useLiveSocket } from './useLiveSocket';
import { type Tower, type TowerFixture, useTower } from './useTower';
import { type PremiumVoice, premiumVoice, prepareAudioSession, systemVoice } from './voice';

/**
 * «Rodando» (#341): the command post's whole BEHAVIOUR, with no pixel in it — the
 * port of `apps/web/src/components/live/RodandoScreen.tsx` to the phone, so the two
 * screens poll, queue, decide and speak by the same rules (`packages/live-core`).
 *
 * What the phone adds, and why:
 *
 * - **The screen stays on** while the session runs (`expo-keep-awake`): it is the
 *   only reliable way the phone keeps polling. iOS suspends an app that is not
 *   playing sound, so a phone in a pocket hears nothing new until it is opened
 *   again; a silent audio loop to cheat that is what App Review 2.5.4 rejects.
 * - **Coming back from the background is SAID**: how long it was away, and that no
 *   alert reached it meanwhile — then everything is read again at once.
 * - **Haptics** on the alerts the hand has to feel (traffic, wind), with the voice
 *   muted too. An iPad has no vibration motor; the call is then a no-op.
 * - **The offline package lives on disk** (`AsyncStorage`): it survives the app
 *   being killed, which a browser tab does not promise.
 * - **The tower** (#372, `useTower.ts`): other people's crew calls join the queue at
 *   its top (`crewQueue`), are SAID in any phase unless muted (`speaks`), buzz on
 *   arrival even when muted, and are NOT written as session events — the tower's
 *   log already holds them.
 * - **Real time first** (ADR-059, `useLiveSocket.ts`): ONE WebSocket per screen. The
 *   session started or ended on another device, the checklist, the tower, the
 *   pre-flight videos, who is watching, and `/live` + `/traffic` — refreshed by the
 *   SERVER — all arrive pushed on it, and while it is connected NOTHING polls. Only
 *   while it is down or reconnecting do the old loops come back as the fallback, with
 *   a growing pause on failures, and the next `hello` (a full resync) stops them.
 */

const OFFLINE_AFTER_MS = 25_000;
const TRAFFIC_EVERY_MS = 10_000;
/** The fallback's pace for the session and the checklist (only while the socket is down). */
const SESSION_EVERY_MS = 15_000;
/** A failing fallback backs off to at most this. */
const FALLBACK_CAP_MS = 120_000;
const RECONCILE_EVERY_MS = 5_000;
const MUTED_KEY = 'aerset.rodando.muted';
const QUIET_TOWER: TowerFixture = {
  messages: [],
  presence: [],
  transcribes: false,
  reason: null,
  connection: 'off',
};

export type RodandoFixture = {
  state: 'before' | 'flying' | 'traffic' | 'offline' | 'asking' | 'off';
  now: number;
  lastOkAt: number;
  live: ShootLive;
  checklist: LiveChecklist;
  session: ShootSession | null;
  traffic: LiveTraffic;
  zones: PackedZone[];
  voice: VoiceStatus;
  ask: AskPhase | null;
  /** The tower's frozen state (`?fixture=tower`); `null` = the tower is closed. */
  tower?: TowerFixture | null;
};

export type Rodando = {
  ready: boolean;
  notEnabled: boolean;
  live: ShootLive | null;
  liveAt: number;
  traffic: LiveTraffic | null;
  trafficAt: number;
  checklist: LiveChecklist | null;
  zones: PackedZone[];
  session: ShootSession | null;
  ended: ShootSession | null;
  running: boolean;
  now: number;
  /** Server clock minus this device's, learnt from `/live` and kept offline (#369). */
  skewMs: number;
  online: boolean;
  lastOkAt: number;
  /** The background gap just closed, in ms — `null` once acknowledged. */
  backFromBackground: number | null;
  ackBackground(): void;
  queue: QueueEntry<ScreenAlert>[];
  present: ScreenAlert[];
  muted: boolean;
  toggleMute(): void;
  voice: VoiceState;
  voiceStatus: VoiceStatus | null;
  /** The last premium phrase FAILED (the voice line says «la voz premium no responde»). */
  premiumFailed: boolean;
  /** `GET /v1/live/voice` could not be read. */
  voiceStatusFailed: boolean;
  /** «Voz: masculina / femenina», saved as the person's preference; `true` when saved. */
  saveGender(gender: 'm' | 'f'): Promise<boolean>;
  /** «Probar la voz»: the sample alert, with its earcon, in the chosen voice. */
  testVoice(): void;
  flyingSince: number | null;
  reportEvery: number;
  brief: { facts: Record<string, unknown>; at: number } | null;
  phase: LivePhase | null;
  setPhase(p: LivePhase): void;
  busy: boolean;
  notice: string | null;
  packageBytes: number | null;
  start(): Promise<void>;
  end(): Promise<void>;
  repeat(): void;
  tick(item: LiveChecklistItem): Promise<void>;
  /** #371: a scanned label marks its kit line DONE — the same write as a tap. */
  markHere(item: LiveChecklistItem): Promise<TickResult>;
  /** #371: re-read the kit lines (they mirror the shoot's assigned kit). */
  refreshKit(): Promise<void>;
  /** #371: the piece a code names, or `null` (unknown, foreign or no line). */
  lookupPiece(code: string): Promise<ScannedPiece | null>;
  ask: Ask;
  tower: Tower;
  /** The live socket (ADR-059): connected, reconnecting… and who else is watching. */
  socket: LiveSocketStatus;
  /** The last `videos` push, for the pre-flight video card (`null` before any). */
  socketVideos: import('./model').SocketVideosPush | null;
};

/** What happened to a mark: written, queued in the package, or refused. */
export type TickResult = 'sent' | 'queued' | 'failed';

export function useRodando(options: {
  client: AersetClient;
  shootId: string;
  locale: Locale;
  enabled: boolean;
  /** What the presence line says this device is (the screen's form factor). */
  device?: 'phone' | 'tablet';
  fixture: RodandoFixture | null;
  words: {
    startFailed: string;
    endFailed: string;
    markQueued: string;
    markFailed: string;
    offlineTitle(clock: string): string;
  };
}): Rodando {
  const { client, shootId, locale, fixture } = options;
  const words = useRef(options.words);
  words.current = options.words;

  const [ready, setReady] = useState(fixture !== null);
  const [notEnabled, setNotEnabled] = useState(!options.enabled || fixture?.state === 'off');
  const [live, setLive] = useState<ShootLive | null>(fixture?.live ?? null);
  const [liveAt, setLiveAt] = useState(() => fixture?.lastOkAt ?? Date.now());
  const [traffic, setTraffic] = useState<LiveTraffic | null>(fixture?.traffic ?? null);
  const [trafficAt, setTrafficAt] = useState(() => fixture?.lastOkAt ?? Date.now());
  const [checklist, setChecklist] = useState<LiveChecklist | null>(fixture?.checklist ?? null);
  const [zones, setZones] = useState<PackedZone[]>(fixture?.zones ?? []);
  const [session, setSession] = useState<ShootSession | null>(fixture?.session ?? null);
  const [ended, setEnded] = useState<ShootSession | null>(null);
  const [now, setNow] = useState(() => fixture?.now ?? Date.now());
  const skew = useRef(0);
  const [online, setOnline] = useState(fixture?.state !== 'offline');
  const [lastOkAt, setLastOkAt] = useState(() => fixture?.lastOkAt ?? Date.now());
  const [backFromBackground, setBack] = useState<number | null>(null);
  const [queue, setQueue] = useState<QueueEntry<ScreenAlert>[]>([]);
  const [muted, setMuted] = useState(false);
  const [phase, setPhase] = useState<LivePhase | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [packageBytes, setPackageBytes] = useState<number | null>(null);
  const [voiceStatus, setVoiceStatus] = useState<VoiceStatus | null>(fixture?.voice ?? null);
  /** The last premium phrase FAILED: the voice line says «la voz premium no responde». */
  const [premiumFailed, setPremiumFailed] = useState(false);
  /** `GET /v1/live/voice` could not be read: the system voice, with «error». */
  const [voiceStatusFailed, setVoiceStatusFailed] = useState(false);
  const [brief, setBrief] = useState<{ facts: Record<string, unknown>; at: number } | null>(null);
  const [flyingSince, setFlyingSince] = useState<number | null>(null);

  const memories = useRef<Memories>({});
  const pending = useRef<PendingEvent[]>([]);
  // The socket's frames arrive through these: they are filled where their functions
  // are defined, below the socket that calls them.
  const markOkRef = useRef<() => void>(() => undefined);
  const applySessionRef = useRef<(open: ShootSession | null, ended: ShootSession | null) => void>(
    () => undefined,
  );
  /** A `/live` or `/traffic` the server's feeder computed and pushed. */
  const applyFeed = useCallback((m: SocketFeedPush) => {
    // Its age counts from when the SERVER computed it, on this device's clock.
    const at = Math.min(Date.now(), Date.parse(m.generated_at) - skew.current);
    const when = Number.isFinite(at) ? at : Date.now();
    if (m.type === 'live') {
      setLive(m.body as ShootLive);
      setLiveAt(when);
    } else {
      setTraffic(m.body as LiveTraffic);
      setTrafficAt(when);
    }
  }, []);
  const voiceRef = useRef<VoiceStatus | null>(voiceStatus);
  voiceRef.current = voiceStatus;
  const asking = useRef(false);
  const held = useRef<ScreenAlert[]>([]);
  const briefDue = useRef<number | null>(null);
  const briefFacts = useRef<() => Record<string, unknown>>(() => ({}));
  const backgroundAt = useRef<number | null>(null);
  const state = useRef({
    session,
    online,
    muted,
    live,
    traffic,
    lastOkAt,
    voice: 'idle' as VoiceState,
  });
  state.current = { ...state.current, session, online, muted, live, traffic, lastOkAt };

  const running = session?.open === true;
  const styleNow = useCallback(
    (): AnnouncerStyle => (voiceRef.current?.preferences.style as AnnouncerStyle) ?? 'natural',
    [],
  );
  const reportEvery = voiceStatus?.preferences.report_every_min ?? BRIEF_EVERY_MIN;
  const reportEveryRef = useRef(reportEvery);
  reportEveryRef.current = reportEvery;

  // ---- the two voices, built once -------------------------------------------------
  const voices = useMemo(() => {
    const system = systemVoice();
    // The earcon of each intent sounds first, whichever voice speaks; never while muted.
    const earcons = phoneEarcons(() => state.current.muted);
    const premium: PremiumVoice = premiumVoice({
      client,
      fallback: system,
      status: () => voiceRef.current,
      style: styleNow,
      online: () => state.current.online,
      onSpent: (s) => setVoiceStatus((v) => (v ? { ...v, seconds_remaining: s } : v)),
      onClosed: () => setVoiceStatus((v) => (v ? { ...v, premium: false } : v)),
      onOutcome: (played) => setPremiumFailed(!played),
      earcons,
    });
    const asAnnounced = (a: SpokenAlert) => ({
      reason: a.reason,
      facts: a.facts as Record<string, unknown>,
      message: a.message,
    });
    const speaker: Speaker = createSpeaker(
      {
        id: 'announcer',
        // How it SOUNDS: the client's own «connection lost» is the system speaking.
        intent: (a) =>
          a.key === CONNECTION_LOST_KEY ? 'data' : announcerFor(styleNow()).intent(asAnnounced(a)),
        compose: (a, l) =>
          a.key === CONNECTION_LOST_KEY
            ? a.message
            : announcerFor(styleNow()).compose(asAnnounced(a), l),
      },
      [premium, system],
      earcons,
    );
    return { system, premium, speaker, earcons };
  }, [client, styleNow]);

  // ---- the live socket (ADR-059) -------------------------------------------------------
  // Before the tower, which reads whether it is up; the frames reach the tower through
  // a ref filled a few lines below.
  const towerRef = useRef<Tower | null>(null);
  const [socketVideos, setSocketVideos] = useState<import('./model').SocketVideosPush | null>(null);
  const socket = useLiveSocket({
    client,
    shootId,
    device: options.device ?? 'phone',
    enabled: !fixture && ready && !notEnabled,
    auth: () => ({
      session_id: state.current.session?.id ?? null,
      tower_after: towerRef.current?.messages.length
        ? (towerRef.current.messages[towerRef.current.messages.length - 1]?.id ?? null)
        : null,
    }),
    on: {
      hello: (h) => {
        applySessionRef.current(h.session, h.ended);
        setChecklist(h.checklist);
        towerRef.current?.fromSocket(h.tower);
        setSocketVideos(h.videos);
        if (h.live) applyFeed(h.live);
        if (h.traffic) applyFeed(h.traffic);
        markOkRef.current();
      },
      session: (m) => {
        applySessionRef.current(m.session, m.ended);
        markOkRef.current();
      },
      checklist: (m) => {
        setChecklist(m.checklist);
        markOkRef.current();
      },
      tower: (m) => towerRef.current?.fromSocket(m),
      videos: (m) => setSocketVideos(m),
      feed: (m) => applyFeed(m),
      presence: () => markOkRef.current(),
    },
    onAlive: () => markOkRef.current(),
  });
  const socketLive = socket.covering;

  // ---- the tower (#372) -------------------------------------------------------------
  const tower = useTower({
    client,
    shootId,
    sessionId: running && session ? session.id : null,
    muted,
    online,
    // A note waits for the voice: an alert being said, or an answer of «Preguntar».
    voiceBusy: () => asking.current || voices.premium.isSpeaking(),
    // The microphone opens on a quiet session: no alert, answer or earcon playing.
    stopVoice: () => voices.speaker.cancel(),
    onCall: (m: TowerMessage) => {
      if (fixture) return;
      // Felt even with the voice muted: «para» and «aterriza» as an error, the rest a warning.
      const kind = URGENT_CALLS.has(m.alert_type ?? '')
        ? Haptics.NotificationFeedbackType.Error
        : Haptics.NotificationFeedbackType.Warning;
      Haptics.notificationAsync(kind).catch(() => undefined);
    },
    onEnded: () => {
      // Somebody ended the session from another device: read who is right.
      void activeSession(client, shootId).then((r) => {
        if (r.ok && !r.data?.open) {
          voices.speaker.cancel();
          setSession(null);
        }
      });
    },
    socketLive,
    // A frozen screen never opens a channel: without a tower state of its own the
    // tower is frozen EMPTY, never live against whatever API is configured.
    fixture: fixture ? (fixture.tower ?? QUIET_TOWER) : null,
  });
  towerRef.current = tower;

  // ---- boot: the package first, then the API ---------------------------------------
  useEffect(() => {
    void prepareAudioSession(false);
    AsyncStorage.getItem(MUTED_KEY)
      .then((v) => setMuted(v === '1'))
      .catch(() => undefined);
    return () => {
      voices.speaker.cancel();
      void deactivateKeepAwake('rodando');
    };
  }, [voices]);

  const persist = useCallback(
    async (over: Partial<LivePackage> = {}) => {
      if (fixture) return;
      const bytes = await savePackage({
        version: PACKAGE_VERSION,
        shootId,
        savedAt: Date.now(),
        live: state.current.live,
        checklist,
        zones,
        session: state.current.session,
        pending: pending.current,
        ...over,
      });
      if (bytes !== null) setPackageBytes(bytes);
    },
    [checklist, fixture, shootId, zones],
  );

  useEffect(() => {
    if (fixture || !options.enabled) {
      setReady(true);
      return;
    }
    let alive = true;
    void (async () => {
      const stored = await loadPackage(shootId);
      if (!alive) return;
      if (stored) {
        pending.current = stored.pending;
        setZones(stored.zones);
      }
      const [first, list, open, voice] = await Promise.all([
        readLive(client, shootId),
        // The checklist WITH its kit lines (#371); an API without the route falls
        // back to the plain read.
        ensureKit(client, shootId).then((r) =>
          r.ok || r.status === null || r.code === 'live.not_enabled'
            ? r
            : readChecklist(client, shootId),
        ),
        activeSession(client, shootId),
        readVoice(client),
      ]);
      if (!alive) return;
      if (!first.ok && first.code === 'live.not_enabled') {
        setNotEnabled(true);
        setReady(true);
        return;
      }
      if (first.ok) {
        setLive(first.data);
        setLiveAt(Date.now());
        skew.current = serverOffset(first.data.generated_at, Date.now(), skew.current);
        setLastOkAt(Date.now());
      } else if (stored?.live) {
        setLive(stored.live);
        setLiveAt(stored.savedAt);
        setLastOkAt(stored.savedAt);
        setOnline(false);
      }
      if (list.ok) setChecklist(list.data);
      else if (stored?.checklist) setChecklist(stored.checklist);
      if (open.ok) setSession(open.data?.open ? open.data : null);
      else if (stored?.session?.open) setSession(stored.session);
      if (voice.ok) setVoiceStatus(voice.data);
      setVoiceStatusFailed(!voice.ok);
      setReady(true);
      const at = first.ok ? first.data : null;
      if (at?.lat != null && at.lon != null) {
        const z = await readZones(client, {
          lat: at.lat,
          lon: at.lon,
          heightM: at.max_height_m ?? null,
          date: null,
        });
        if (alive && z.ok) setZones(packedZones(z.data));
      }
    })();
    return () => {
      alive = false;
    };
  }, [client, fixture, options.enabled, shootId]);

  // ---- the clock ------------------------------------------------------------------
  useEffect(() => {
    if (fixture) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [fixture]);

  // ---- online / offline -----------------------------------------------------------
  const markFailure = useCallback(() => {
    if (Date.now() - state.current.lastOkAt > OFFLINE_AFTER_MS) setOnline(false);
  }, []);

  const flushPending = useCallback(async () => {
    const queued = [...pending.current];
    if (queued.length === 0) return;
    const kept: PendingEvent[] = [];
    for (const item of queued) {
      const r = await sendEvent(client, shootId, item.session, item.event);
      if (!r.ok && r.status === null) kept.push(item);
    }
    pending.current = kept;
  }, [client, shootId]);

  const markOk = useCallback(() => {
    const wasOffline = !state.current.online;
    setLastOkAt(Date.now());
    setOnline(true);
    if (wasOffline) void flushPending();
  }, [flushPending]);
  markOkRef.current = markOk;

  /** A session the server says is open now (or none), and the one that just ended. */
  const applySession = useCallback(
    (open: ShootSession | null, endedNow: ShootSession | null) => {
      const held = state.current.session;
      if (open?.open) {
        if (!held || held.id !== open.id) memories.current = {};
        state.current.session = open;
        setSession(open);
        setEnded(null);
        void persist({ session: open });
        return;
      }
      if (held?.open) {
        // Ended on another device: the voice stops here too.
        voices.speaker.cancel();
        state.current.session = null;
        setSession(null);
        void persist({ session: null });
      }
      if (endedNow) setEnded(endedNow);
    },
    [persist, voices],
  );
  applySessionRef.current = applySession;

  const pollLive = useCallback(async () => {
    const r = await readLive(client, shootId);
    if (r.ok) {
      setLive(r.data);
      setLiveAt(Date.now());
      // The server's clock, learnt from its own stamp: the session counts on it (#369).
      skew.current = serverOffset(r.data.generated_at, Date.now(), skew.current);
      markOk();
      return r.data.refresh_s;
    }
    if (r.code === 'live.not_enabled') setNotEnabled(true);
    else if (r.status === null) markFailure();
    return null;
  }, [client, markFailure, markOk, shootId]);

  const pollTraffic = useCallback(async (): Promise<boolean> => {
    const r = await readTraffic(client, shootId);
    if (r.ok) {
      setTraffic(r.data);
      setTrafficAt(Date.now());
      markOk();
    } else if (r.status === null) markFailure();
    return r.ok;
  }, [client, markFailure, markOk, shootId]);

  const located = live?.lat != null && live?.lon != null;
  // The FALLBACK (ADR-059): only while the live socket is down — the moment it says
  // `hello` this effect is torn down and the server pushes `/live` and `/traffic`.
  useEffect(() => {
    if (fixture || notEnabled || !ready || !located || socketLive) return;
    let liveTimer: ReturnType<typeof setTimeout> | undefined;
    let trafficTimer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    let liveFailures = 0;
    let trafficFailures = 0;
    const liveLoop = async () => {
      const answered = await pollLive();
      liveFailures = answered === null ? liveFailures + 1 : 0;
      const refresh = answered ?? state.current.live?.refresh_s ?? 45;
      const ms = Math.min(
        FALLBACK_CAP_MS,
        Math.min(60, Math.max(30, refresh)) * 1000 * 2 ** Math.min(liveFailures, 2),
      );
      if (!stopped) liveTimer = setTimeout(liveLoop, ms);
    };
    const trafficLoop = async () => {
      trafficFailures = (await pollTraffic()) ? 0 : trafficFailures + 1;
      const ms = Math.min(FALLBACK_CAP_MS, TRAFFIC_EVERY_MS * 2 ** Math.min(trafficFailures, 3));
      if (!stopped) trafficTimer = setTimeout(trafficLoop, ms);
    };
    const begin = () => {
      stopped = false;
      clearTimeout(liveTimer);
      clearTimeout(trafficTimer);
      void trafficLoop();
      liveTimer = setTimeout(liveLoop, 1000);
    };
    const stop = () => {
      stopped = true;
      clearTimeout(liveTimer);
      clearTimeout(trafficTimer);
    };
    begin();
    const sub = AppState.addEventListener('change', (next) => {
      if (next === 'active') {
        const away = backgroundAt.current;
        backgroundAt.current = null;
        if (away !== null && state.current.session?.open) setBack(Date.now() - away);
        begin();
      } else if (next === 'background') {
        backgroundAt.current = Date.now();
        stop();
      }
    });
    return () => {
      stop();
      sub.remove();
    };
  }, [fixture, located, notEnabled, pollLive, pollTraffic, ready, socketLive]);

  // The session and the checklist, ALSO only while the socket is down: a session started
  // or ended on another device reaches this screen within fifteen seconds instead of
  // never (before ADR-059 they were read once, when the screen opened).
  useEffect(() => {
    if (fixture || notEnabled || !ready || socketLive) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    let failures = 0;
    const loop = async () => {
      const [open, list] = await Promise.all([
        activeSession(client, shootId),
        readChecklist(client, shootId),
      ]);
      if (stopped) return;
      if (open.ok) {
        const held = state.current.session;
        let endedNow: ShootSession | null = null;
        if (held?.open && open.data?.id !== held.id) {
          const read = await readSession(client, shootId, held.id);
          if (read.ok && !read.data.open) endedNow = read.data;
        }
        if (!stopped) applySessionRef.current(open.data?.open ? open.data : null, endedNow);
      }
      if (list.ok && pending.current.length === 0) setChecklist(list.data);
      failures = open.ok ? 0 : failures + 1;
      const ms = Math.min(FALLBACK_CAP_MS, SESSION_EVERY_MS * 2 ** Math.min(failures, 3));
      if (!stopped) timer = setTimeout(loop, ms);
    };
    timer = setTimeout(loop, SESSION_EVERY_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [client, fixture, notEnabled, ready, shootId, socketLive]);

  useEffect(() => {
    if (running && online && live) void persist();
  }, [running, online, live, persist]);

  // ---- the screen stays on while the session runs ---------------------------------
  useEffect(() => {
    if (!running || fixture) return;
    activateKeepAwakeAsync('rodando').catch(() => undefined);
    return () => {
      void deactivateKeepAwake('rodando');
    };
  }, [running, fixture]);

  // ---- the queue ------------------------------------------------------------------
  const offlineAlert = useMemo(
    () => connectionAlert(live, words.current.offlineTitle(clock(lastOkAt))),
    [live, lastOkAt],
  );
  // Crew calls leave the queue after `CREW_HOLD_MS`: the clock they are read against
  // moves in steps of 5 s, so the queue is not rebuilt on every tick of the second.
  const crewClock = fixture ? fixture.now : Math.floor(now / 5000) * 5000;
  const crew = useMemo(
    () => crewQueue(tower.messages, crewClock, tower.arrivedAt),
    [tower.messages, tower.arrivedAt, crewClock],
  );
  const present = useMemo(
    () =>
      mergeAlerts<ScreenAlert>(
        crew,
        live?.alerts,
        online ? traffic?.alerts : [],
        online ? [] : [offlineAlert],
      ),
    [crew, live, traffic, online, offlineAlert],
  );

  const recordAlert = useCallback(
    async (alert: LiveAlert) => {
      const open = state.current.session;
      if (!open?.open) return;
      const event: SessionEventIn = {
        kind: 'alert',
        occurred_at: new Date().toISOString(),
        alert_key: alert.key,
        severity: alert.severity as SessionEventIn['severity'],
      };
      if (!state.current.online) {
        pending.current.push({ session: open.id, event });
        void persist();
        return;
      }
      const r = await sendEvent(client, shootId, open.id, event);
      if (!r.ok && r.status === null) {
        pending.current.push({ session: open.id, event });
        void persist();
      }
    },
    [client, persist, shootId],
  );

  const voice = voiceState(running, checklist);
  state.current.voice = voice;

  const speakBrief = useCallback(() => {
    if (voiceRef.current?.preferences.report_every_min === 0) return;
    const report = reportAlert(briefFacts.current(), locale, styleNow());
    setBrief({ facts: report.facts, at: Date.now() });
    const alert: SpokenAlert = { ...report, type: 'data', severity: 'advisory' };
    // Through the speaker, so the report rings its earcon («Parte de las 17:45.»).
    voices.speaker.say(alert, locale);
  }, [locale, styleNow, voices]);

  useEffect(() => {
    if (voice !== 'flying') {
      setFlyingSince(null);
      briefDue.current = null;
      return;
    }
    const at = fixture?.now ?? Date.now();
    const since = fixture ? at - 4 * 60_000 : at;
    setFlyingSince((h) => h ?? since);
    briefDue.current ??= nextBriefAt(since, at, reportEveryRef.current);
    if (!fixture && !state.current.muted) speakBrief();
  }, [voice, fixture, speakBrief]);

  useEffect(() => {
    if (!brief || fixture) return;
    const id = setTimeout(() => setBrief(null), 12_000);
    return () => clearTimeout(id);
  }, [brief, fixture]);

  const askRef = useRef<Ask | null>(null);
  const say = useCallback(
    (alert: ScreenAlert, force = false) => {
      // The owner's rule (`crew.ts::speaks`): a crew call in any phase, the rest in flight.
      if (!force && !speaks(alert, { muted: state.current.muted, voice: state.current.voice }))
        return;
      if (!force && asking.current && !CRITICAL_TYPES.has(alert.type)) {
        held.current.push(alert);
        return;
      }
      if (asking.current) askRef.current?.interrupt(alert.type);
      voices.speaker.say(alert, locale);
    },
    [locale, voices],
  );

  const onBusy = useCallback(
    (on: boolean) => {
      asking.current = on;
      if (on) return;
      const waiting = held.current.sort(byQueueOrder);
      held.current = [];
      if (waiting[0]) say(waiting[0]);
    },
    [say],
  );

  const refreshVoice = useCallback(async () => {
    const r = await readVoice(client);
    if (r.ok) setVoiceStatus(r.data);
    setVoiceStatusFailed(!r.ok);
  }, [client]);

  /**
   * «Voz: masculina / femenina» — the pilot's only choice of voice (the owner's
   * decision): saved as the PERSON's preference with the rest unchanged.
   */
  const saveGender = useCallback(
    async (gender: 'm' | 'f'): Promise<boolean> => {
      const current = voiceRef.current;
      if (!current) return false;
      const prefs = { ...current.preferences, voice_gender: gender };
      setVoiceStatus((v) => (v ? { ...v, preferences: prefs } : v));
      if (fixture) return true;
      const r = await saveVoicePreferences(client, prefs);
      if (r.ok) setVoiceStatus((v) => (v ? { ...v, preferences: r.data } : v));
      return r.ok;
    },
    [client, fixture],
  );

  /** «Probar la voz»: the sample traffic alert, with its earcon, in the chosen voice. */
  const testVoice = useCallback(() => {
    const text = compose(SAMPLE_REASON, SAMPLE_FACTS, locale, styleNow());
    const sample: SpokenAlert = {
      key: 'voice.sample',
      type: 'traffic',
      severity: 'advisory',
      reason: SAMPLE_REASON,
      facts: SAMPLE_FACTS,
      message: text,
    };
    voices.speaker.cancel();
    const after = voices.earcons.play('critical');
    if (voiceRef.current?.premium && voiceRef.current.preferences.premium) {
      voices.premium.speak(text, locale, sample, after);
    } else voices.system.speak(text, locale, sample, after);
  }, [locale, styleNow, voices]);

  const ask = useAsk({
    client,
    shootId,
    sessionId: running && session ? session.id : null,
    status: voiceStatus,
    online,
    playAnswer: (answer) => voices.premium.playAnswer(answer, locale),
    stopVoice: () => voices.speaker.cancel(),
    onBusy,
    onSpent: () => void refreshVoice(),
    locale,
    initial: fixture?.ask ?? null,
  });
  askRef.current = ask;

  const reconcileNow = useCallback(() => {
    const at = fixture?.now ?? Date.now();
    const r = reconcile<ScreenAlert>(
      present,
      memories.current,
      (live?.alert_policy as AlertPolicy[] | undefined) ?? DEFAULT_POLICY,
      at,
      running,
    );
    memories.current = r.memories;
    setQueue(r.queue);
    // A crew call is already in the tower's log: it is not a session event.
    for (const alert of r.announce) if (!alert.crew) void recordAlert(alert);
    const first = r.announce[0];
    if (first) {
      if (!fixture && buzzes(first)) {
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning).catch(() => undefined);
      }
      say(first);
    }
    if (state.current.voice === 'flying' && briefDue.current !== null && at >= briefDue.current) {
      if (!first && !state.current.muted) speakBrief();
      if (!first) briefDue.current = nextBriefAt(flyingSince ?? at, at, reportEveryRef.current);
    }
  }, [fixture, flyingSince, live, present, recordAlert, running, say, speakBrief]);

  useEffect(() => {
    reconcileNow();
    if (fixture) return;
    const id = setInterval(reconcileNow, RECONCILE_EVERY_MS);
    return () => clearInterval(id);
  }, [fixture, reconcileNow]);

  // ---- what the parte says --------------------------------------------------------
  const sinceLive = Math.round((now - liveAt) / 1000);
  briefFacts.current = () => {
    const seen = state.current.online ? (traffic?.aircraft ?? null) : null;
    const nearest = seen?.length
      ? seen.reduce((a, b) => (b.distance_km < a.distance_km ? b : a))
      : null;
    const wind = live?.wind ?? null;
    const light = live?.light ?? null;
    return reportFacts({
      sunsetInS: light?.sunset ? light.sunset.in_s - sinceLive : null,
      civilDuskInS: light?.civil_dusk ? light.civil_dusk.in_s - sinceLive : null,
      windMs: wind?.now?.wind_ms ?? null,
      gustsMs: wind?.now?.gusts_ms ?? null,
      limitMs: wind?.gust_limit_ms ?? wind?.wind_limit_ms ?? null,
      trafficCount: seen ? seen.length : null,
      nearestKm: nearest?.distance_km ?? null,
      nearestCategory: nearest?.category ?? null,
      nearestBearingDeg: nearest?.bearing_deg ?? null,
      nearestAltitudeFt: nearest?.altitude_ft ?? null,
      // «Parte de las 17:45»: the opening says when it was given.
      clock: clock(now),
    });
  };

  // ---- actions --------------------------------------------------------------------
  const start = useCallback(async () => {
    if (fixture) return;
    setBusy(true);
    setNotice(null);
    let r = await startSession(client, shootId);
    if (!r.ok && r.status === 409) {
      const open = await activeSession(client, shootId);
      if (open.ok && open.data) r = { ok: true, data: open.data };
    }
    setBusy(false);
    if (!r.ok) {
      if (r.code === 'live.not_enabled') setNotEnabled(true);
      else setNotice(r.detail ?? words.current.startFailed);
      return;
    }
    memories.current = {};
    setSession(r.data);
    setEnded(null);
    void persist({ session: r.data });
  }, [client, fixture, persist, shootId]);

  const end = useCallback(async () => {
    if (!session || fixture) return;
    setBusy(true);
    const r = await endSession(client, shootId, session.id);
    setBusy(false);
    if (!r.ok) {
      setNotice(r.detail ?? words.current.endFailed);
      return;
    }
    voices.speaker.cancel();
    setEnded(r.data);
    setSession(null);
    void persist({ session: null });
  }, [client, fixture, persist, session, shootId, voices]);

  const repeat = useCallback(() => {
    const target = queue[0]?.alert;
    if (target) say(target, true);
    else speakBrief();
  }, [queue, say, speakBrief]);

  const toggleMute = useCallback(() => {
    setMuted((was) => {
      const next = !was;
      AsyncStorage.setItem(MUTED_KEY, next ? '1' : '0').catch(() => undefined);
      if (next) voices.speaker.cancel();
      return next;
    });
  }, [voices]);

  const markAs = useCallback(
    async (item: LiveChecklistItem, nextState: LiveChecklistItem['state']): Promise<TickResult> => {
      const set = (s: LiveChecklistItem['state']) => setChecklist((c) => withMark(c, item.id, s));
      set(nextState);
      setNotice(null);
      if (fixture) return 'sent';
      if (running && session) {
        const event: SessionEventIn = {
          kind: 'checklist',
          occurred_at: new Date().toISOString(),
          checklist_item_id: item.id,
          state: nextState,
        };
        if (!online) {
          pending.current.push({ session: session.id, event });
          void persist();
          setNotice(words.current.markQueued);
          return 'queued';
        }
        const r = await sendEvent(client, shootId, session.id, event);
        if (!r.ok) {
          if (r.status === null) {
            pending.current.push({ session: session.id, event });
            void persist();
            setNotice(words.current.markQueued);
            return 'queued';
          }
          set(item.state);
          setNotice(r.detail ?? words.current.markFailed);
          return 'failed';
        }
        return 'sent';
      }
      const r = await tickItem(client, shootId, item.id, nextState);
      if (!r.ok) {
        set(item.state);
        setNotice(r.detail ?? words.current.markFailed);
        return 'failed';
      }
      return 'sent';
    },
    [client, fixture, online, persist, running, session, shootId],
  );

  const tick = useCallback(
    async (item: LiveChecklistItem) => {
      await markAs(item, item.state === 'DONE' ? 'TODO' : 'DONE');
    },
    [markAs],
  );

  const markHere = useCallback((item: LiveChecklistItem) => markAs(item, 'DONE'), [markAs]);

  const refreshKit = useCallback(async () => {
    if (fixture || !online) return;
    const r = await ensureKit(client, shootId);
    if (r.ok) setChecklist(r.data);
  }, [client, fixture, online, shootId]);

  const lookupPiece = useCallback(
    async (code: string) => {
      if (fixture || !online) return null;
      const r = await pieceByCode(client, code);
      return r.ok ? r.data : null;
    },
    [client, fixture, online],
  );

  return {
    ready,
    notEnabled,
    skewMs: skew.current,
    live,
    liveAt,
    traffic: online ? traffic : null,
    trafficAt,
    checklist,
    zones,
    session,
    ended,
    running,
    now,
    online,
    lastOkAt,
    backFromBackground,
    ackBackground: () => setBack(null),
    queue,
    present,
    muted,
    toggleMute,
    voice,
    voiceStatus,
    premiumFailed,
    voiceStatusFailed,
    saveGender,
    testVoice,
    flyingSince,
    reportEvery,
    brief,
    phase,
    setPhase,
    busy,
    notice,
    packageBytes,
    start,
    end,
    repeat,
    tick,
    markHere,
    refreshKit,
    lookupPiece,
    ask,
    tower,
    socket,
    socketVideos,
  };
}

/** HH:MM in Madrid — the clock the whole live screen reads. */
export function clock(at: number): string {
  try {
    return new Intl.DateTimeFormat('es-ES', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: 'Europe/Madrid',
    }).format(new Date(at));
  } catch {
    return '—';
  }
}
