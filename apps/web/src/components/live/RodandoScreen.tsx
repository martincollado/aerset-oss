// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): the command post for the day of the shoot. The island.
 *
 * The day's situational awareness, the aviation way: the map with the visible
 * traffic and the zones on one side, and on the other a column ordered by URGENCY
 * — the active alert, the wind against the aircraft's limit, the light, the
 * frequencies, the next checklist step and the age of every datum. Design:
 * `design/rodando/SPEC.md` and its PNGs, with the coordinator's two corrections
 * (no 2D/3D switch; frequencies keep their DOT).
 *
 * ## It ADVISES and never authorises (#223)
 *
 * Every figure says whose it is and how old; nothing says the sky is clear. An
 * empty queue is «Ningún aviso activo» followed by what the engine keeps watching
 * and «No todo el tráfico emite su posición»; never green, never «libre».
 *
 * ## Real time first (ADR-059), and the loops only while it is down
 *
 * - ONE live WebSocket (`useLiveSocket`): the session started or ended on ANOTHER
 *   device, the checklist, the tower, the pre-flight videos, who is watching, and
 *   `/live` and `/traffic` — which the SERVER refreshes and pushes — all arrive on
 *   it. While it is connected NOTHING polls; its every `hello` is a full resync.
 * - While it is down or reconnecting, and only then, the old loops come back as the
 *   FALLBACK, with a growing pause on failures: `/live` every `refresh_s`, `/traffic`
 *   every ten seconds, and the session and the checklist every fifteen — all only
 *   while the tab is VISIBLE (`visibilitychange`). The bar says which of the two is
 *   running: «en directo» or «respaldo».
 * - A second-long tick for the session's clock and the ages.
 * - The alert queue (`lib/live-alerts.ts`) is reconciled on every answer and every
 *   five seconds, which is what lets a still-present alert repeat on its policy.
 *
 * ## Offline degrades, never breaks
 *
 * No answer for 25 s (or the browser says it is offline) and the screen says
 * «Sin datos desde las HH:MM»: the traffic is switched OFF and removed from the
 * map, the Kp and new NOTAM are off, and what stays (light, checklist, forecast)
 * keeps its age. Marks and alerts made in the meantime are queued in the package
 * and sent with their own time when the signal returns. The loss of data is
 * decided HERE: a server that cannot be reached cannot say so.
 */

import { Check, Crosshair, RadioTower, ScanLine, WifiOff, X } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import AlertCard from '@/components/live/AlertCard';
import AnswerPanel, { type AnswerShare } from '@/components/live/AnswerPanel';
import AskButton from '@/components/live/AskButton';
import BriefCard, { BRIEF_CARD_MS } from '@/components/live/BriefCard';
import KitScanner, { type KitScannerProps, type TickResult } from '@/components/live/KitScanner';
import {
  checklistDone,
  checklistItem,
  PreflightVideoBar,
  PreflightVideoCard,
  type PreflightVideoFixture,
  usePreflightVideo,
} from '@/components/live/PreflightVideo';
import TowerPanel from '@/components/live/TowerPanel';
import { useLiveSocket } from '@/components/live/useLiveSocket';
import { type Tower, type TowerFixture, useTower } from '@/components/live/useTower';
import { type AskFixture, useVoiceAsk } from '@/components/live/useVoiceAsk';
import VoiceIndicator from '@/components/live/VoiceIndicator';
import VoiceSettings, { SAMPLE_FACTS, SAMPLE_REASON } from '@/components/live/VoiceSettings';
import type { TrafficAircraft } from '@/lib/api';
import { browserEarcons, type EarconPlayer } from '@/lib/earcons';
import type {
  LiveMessages,
  LiveTowerMessages,
  LiveVoiceMessages,
  PreflightVideoMessages,
} from '@/lib/i18n/messages';
import {
  type AlertSeverity,
  type LiveAlert,
  type LiveChecklist,
  type LiveChecklistItem,
  type LivePhase,
  type LiveTraffic,
  type LiveWatcher,
  liveClient,
  type SessionEventIn,
  type ShootLive,
  type ShootSession,
  type SocketFeedPush,
} from '@/lib/live';
import {
  byQueueOrder,
  CONNECTION_LOST_KEY,
  DEFAULT_POLICY,
  emptyFacts,
  type Memories,
  mergeAlerts,
  type QueueEntry,
  reconcile,
} from '@/lib/live-alerts';
import { announcerFor, compose, reportAlert, reportFacts } from '@/lib/live-announcer';
import {
  ageShort,
  clockOf,
  countdown,
  countdownText,
  liveFrequency,
  serverOffset,
  sessionClock,
  sizeShort,
  windFigure,
  windScale,
} from '@/lib/live-format';
import type { LiveMapHandle } from '@/lib/live-map';
import {
  type LivePackage,
  loadPackage,
  PACKAGE_VERSION,
  type PackedZone,
  pack,
  savePackage,
} from '@/lib/live-package';
import { kitLinesOf } from '@/lib/live-scan';
import { BRIEF_EVERY_MIN, minutesToBrief, nextBriefAt, voiceState } from '@/lib/live-speech';
import {
  type Announcer,
  createSpeaker,
  type Speaker,
  type SpokenAlert,
  systemVoice,
} from '@/lib/live-voice';
import {
  type PremiumVoice,
  premiumVoice,
  VOICE_STATUS_URL,
  type VoicePreferences,
  type VoiceStatus,
} from '@/lib/voice-premium';
import { briefRows, indicatorState, voiceSource } from '@/lib/voice-ui';
import {
  crewAlertsOf,
  lastId,
  sharedAnswerOf,
  speaks,
} from '../../../../../packages/live-core/crew.ts';

/** Past this with no answer, the screen is offline. Two traffic polls and a half. */
const OFFLINE_AFTER_MS = 25_000;
const TRAFFIC_EVERY_MS = 10_000;
/** The fallback's pace for the session and the checklist (only while the socket is down). */
const SESSION_EVERY_MS = 15_000;
/** A failing fallback backs off to at most this. */
const FALLBACK_CAP_MS = 120_000;
const RECONCILE_EVERY_MS = 5_000;
const MUTED_KEY = 'aerset.rodando.muted';
const PHASES: LivePhase[] = ['before_takeoff', 'in_flight', 'after_landing'];
/**
 * While the pilot is ASKING (holding «Preguntar» or hearing the answer), only these
 * interrupt; the others wait and are said, the most urgent first, when it ends
 * (#341, wave D: «los avisos críticos interrumpen y los demás esperan»).
 */
const CRITICAL_WHILE_ASKING = new Set(['crew', 'traffic', 'wind', 'data']);

export interface RodandoShoot {
  id: string;
  /** «Campaña de verano · Costa de Santander». */
  title: string;
  /** «Costa de Santander», what the phone's header fits. */
  place: string;
  /** The meta line's place, «Magdalena · Santander». */
  meta: string;
  lat: number | null;
  lon: number | null;
  maxHeightM: number | null;
  /** When the shoot is not today, the date as the page wrote it. */
  notToday: string | null;
}

export interface RodandoProps {
  shoot: RodandoShoot;
  initial: {
    live: ShootLive | null;
    checklist: LiveChecklist | null;
    session: ShootSession | null;
    traffic: LiveTraffic | null;
    zones: PackedZone[];
  };
  copy: LiveMessages;
  /** The premium voice and «Preguntar» (#341, wave D). */
  voiceCopy: LiveVoiceMessages;
  /** The pre-flight video of the site (#370). */
  videoCopy: PreflightVideoMessages;
  /** The tower: the crew's channel of the session (#372). */
  towerCopy: LiveTowerMessages;
  locale: 'es' | 'en';
  links: { sheet: string; site: string; checklists: string; logbook: string };
  /**
   * DEVELOPMENT ONLY (`import.meta.env.DEV` in the page, `null` in any build):
   * a frozen state for screenshots — no polling, the clock stopped at `now`.
   */
  fixture?: {
    state: 'before' | 'flying' | 'traffic' | 'offline';
    now: number;
    lastOkAt: number;
    /** `?voz=` — a frozen voice state for screenshots (wave D). */
    voice?: VoiceFixture | null;
    /** `&video=` — a frozen state of the pre-flight video (#370). */
    video?: PreflightVideoFixture | null;
    /** `?escaneo=` — the kit scanner open, frozen in a state (#371). */
    scan?: KitScannerProps['fixture'];
    /** `?torre=` — a frozen tower for screenshots (#372). */
    tower?: (TowerFixture & { tab?: boolean; sheet?: boolean }) | null;
  } | null;
}

/** DEVELOPMENT ONLY: what `?voz=` freezes (see `rodando.astro`). */
export interface VoiceFixture {
  status: VoiceStatus;
  ask?: AskFixture | null;
  settings?: boolean;
  brief?: boolean;
  muted?: boolean;
  offline?: boolean;
}

function readMuted(): boolean {
  try {
    return localStorage.getItem(MUTED_KEY) === '1';
  } catch {
    return false;
  }
}

function writeMuted(muted: boolean) {
  try {
    localStorage.setItem(MUTED_KEY, muted ? '1' : '0');
  } catch {
    /* a private window keeps it for the page only */
  }
}

/** The tower's cursor for the live socket's `auth`: the last message this screen holds. */
function lastTowerId(messages: readonly { id: string }[] | undefined): string | null {
  return messages?.length ? lastId(messages as Parameters<typeof lastId>[0]) : null;
}

/** The aircraft the traffic alert is about: the nearest one at its distance and bearing. */
function alertedAircraft(
  traffic: LiveTraffic | null,
  alert: LiveAlert | null,
): TrafficAircraft | null {
  if (!traffic || !alert) return null;
  const d = Number(alert.facts.distance_km);
  const b = Number(alert.facts.bearing_deg);
  return (
    traffic.aircraft.find(
      (a) => Math.abs(a.distance_km - d) < 0.11 && Math.abs(a.bearing_deg - b) < 1.5,
    ) ??
    traffic.aircraft[0] ??
    null
  );
}

// --- small pieces ----------------------------------------------------------------------

function Numeral({
  n,
  label,
  right,
  strong,
}: {
  n: string;
  label: string;
  right?: string | null;
  strong?: boolean;
}) {
  return (
    <div className="flex items-baseline justify-between gap-3 font-mono text-xs tracking-[0.16em] uppercase">
      <p className="text-muted-foreground">
        {'//'} {n} · {label}
      </p>
      {right && <p className={strong ? 'text-foreground' : 'text-muted-foreground'}>{right}</p>}
    </div>
  );
}

function Chip({
  running,
  ended,
  copy,
  clock,
}: {
  running: boolean;
  ended: boolean;
  copy: LiveMessages;
  clock: string;
}) {
  if (running) {
    // The time the session has been running, BIG (#369): read at arm's length in full
    // sun, so ink on paper, mono and tabular (the digits do not shift as they change)
    // and nothing that moves — a second ticking IS the only change.
    return (
      // Wraps under the chip when the bar is narrow (a phone beside «Terminar»): a
      // clock clipped to «00:12:4» is a different time (ADR-058: wrap, never cut).
      <span className="inline-flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
        <span className="bg-foreground text-background inline-flex items-center rounded-full px-3 py-1 font-mono text-xs tracking-[0.14em] whitespace-nowrap uppercase lg:px-4 lg:py-1 lg:text-[13px] lg:tracking-[0.16em]">
          {copy.chipRunning}
        </span>
        <span
          role="timer"
          aria-label={copy.sessionElapsed}
          data-session-clock
          className="text-foreground font-mono text-[28px] leading-none font-semibold tracking-[0.04em] whitespace-nowrap tabular-nums lg:text-[34px]"
        >
          {clock}
        </span>
      </span>
    );
  }
  return (
    <span className="border-control-border text-foreground inline-flex items-center rounded-full border px-3 py-1 font-mono text-xs tracking-[0.14em] whitespace-nowrap uppercase lg:px-4 lg:py-1 lg:text-[13px] lg:tracking-[0.16em]">
      {ended ? copy.chipEnded : copy.chipNotStarted}
    </span>
  );
}

/**
 * Where the live connection stands (ADR-059) and who else is watching. «En directo»:
 * the WebSocket is up and everything is pushed. «Respaldo»: it is down and the screen
 * polls until it is back. Offline altogether is the band under the bar, not this. Ink
 * and a warning tone, never green: a connection is not a verdict on the sky (#223).
 */
function ConnectionPill({
  state,
  online,
  watchers,
  copy,
}: {
  state: 'connecting' | 'open' | 'reconnecting' | 'closed';
  online: boolean;
  watchers: LiveWatcher[];
  copy: LiveMessages['connection'];
}) {
  if (!online) return null;
  const live = state === 'open';
  const label = live ? copy.live : state === 'connecting' ? copy.connecting : copy.fallback;
  const names = watchers.map((w) => {
    const who = w.me ? copy.you : (w.user_name ?? '—');
    const device = copy.devices[w.device as keyof typeof copy.devices] ?? w.device;
    return `${who} · ${device}${w.visible ? '' : ` (${copy.hidden})`}`;
  });
  const count =
    live && watchers.length > 1
      ? copy.watching.replace('{n}', String(watchers.length))
      : live && watchers.length === 1
        ? copy.watchingOne
        : null;
  return (
    <span
      data-live-connection={live ? 'live' : state}
      className="inline-flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 font-mono text-[11px] tracking-[0.14em] uppercase"
      title={live ? copy.liveTitle : copy.fallbackTitle}
    >
      <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
        <span
          aria-hidden="true"
          className={`inline-block size-2 rounded-full ${live ? 'bg-foreground' : 'bg-warn'}`}
        />
        <span className={live ? 'text-foreground' : 'text-warn'}>{label}</span>
      </span>
      {count && (
        <span className="text-muted-foreground whitespace-nowrap" aria-hidden="true">
          · {count}
        </span>
      )}
      {live && names.length > 0 && (
        <span className="sr-only">
          {copy.watchersLabel}: {names.join(', ')}
        </span>
      )}
      {live && names.length > 1 && (
        <span
          className="text-muted-foreground hidden min-w-0 break-words normal-case tracking-normal lg:inline"
          aria-hidden="true"
        >
          ({names.join(' · ')})
        </span>
      )}
    </span>
  );
}

const BTN =
  'inline-flex items-center justify-center gap-2 rounded-lg font-mono tracking-[0.1em] uppercase transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-foreground disabled:opacity-60';
const BTN_PRIMARY = `${BTN} bg-foreground text-background hover:bg-foreground/90`;
const BTN_OUTLINE = `${BTN} border border-control-border bg-muted text-foreground hover:bg-accent`;

// --- the screen --------------------------------------------------------------------------

export default function RodandoScreen({
  shoot,
  initial,
  copy,
  voiceCopy,
  videoCopy,
  towerCopy,
  locale,
  links,
  fixture = null,
}: RodandoProps) {
  const client = useMemo(() => liveClient(shoot.id), [shoot.id]);
  const [live, setLive] = useState<ShootLive | null>(initial.live);
  const [liveAt, setLiveAt] = useState<number>(() => fixture?.lastOkAt ?? Date.now());
  const [traffic, setTraffic] = useState<LiveTraffic | null>(initial.traffic);
  const [trafficAt, setTrafficAt] = useState<number>(() => fixture?.lastOkAt ?? Date.now());
  const [checklist, setChecklist] = useState<LiveChecklist | null>(initial.checklist);
  const [session, setSession] = useState<ShootSession | null>(
    initial.session?.open ? initial.session : null,
  );
  const [ended, setEnded] = useState<ShootSession | null>(null);
  const [now, setNow] = useState<number>(() => fixture?.now ?? Date.now());
  /** Server clock minus this device's, kept across replies so it counts offline too. */
  const skew = useRef(0);
  const [online, setOnline] = useState<boolean>(fixture?.state !== 'offline');
  const [lastOkAt, setLastOkAt] = useState<number>(() => fixture?.lastOkAt ?? Date.now());
  const [queue, setQueue] = useState<QueueEntry[]>([]);
  const [lastSaid, setLastSaid] = useState<{ alert: LiveAlert; at: number } | null>(null);
  const [muted, setMuted] = useState(false);
  const [phase, setPhase] = useState<LivePhase | null>(null);
  const [askEnd, setAskEnd] = useState(false);
  const [scanOpen, setScanOpen] = useState(Boolean(fixture?.scan));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [notEnabled, setNotEnabled] = useState<string | null>(null);
  const [wake, setWake] = useState<'idle' | 'on' | 'unavailable'>('idle');
  const [voiceOk, setVoiceOk] = useState(true);
  const [battery, setBattery] = useState<number | null>(null);
  const [outOfFrame, setOutOfFrame] = useState(0);
  const [packageBytes, setPackageBytes] = useState<number | null>(null);
  /** The tablet's column: the day's status, or the tower (#372). */
  const [panel, setPanel] = useState<'status' | 'tower'>(fixture?.tower?.tab ? 'tower' : 'status');
  /** The phone's sheet with the tower. */
  const [towerOpen, setTowerOpen] = useState(Boolean(fixture?.tower?.sheet));

  const memories = useRef<Memories>({});
  const pending = useRef<LivePackage['pending']>([]);
  const speaker = useRef<Speaker | null>(null);
  // The premium voice (#341, wave D): what this person hears, and the provider.
  const [voiceStatus, setVoiceStatus] = useState<VoiceStatus | null>(
    fixture?.voice?.status ?? null,
  );
  const voiceStatusRef = useRef<VoiceStatus | null>(null);
  voiceStatusRef.current = voiceStatus;
  const premium = useRef<PremiumVoice<SpokenAlert> | null>(null);
  /** The earcon before each phrase (`lib/earcons.ts`), silent while muted. */
  const earcons = useRef<EarconPlayer | null>(null);
  /** The last premium phrase FAILED: the indicator says «la voz premium no responde». */
  const [premiumFailed, setPremiumFailed] = useState(false);
  /** `GET /v1/live/voice` could not be read: the system voice, with «error». */
  const [voiceStatusFailed, setVoiceStatusFailed] = useState(false);
  const [voiceReady, setVoiceReady] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(Boolean(fixture?.voice?.settings));
  /** The parte card: shown while the parte is said, gathered after `BRIEF_CARD_MS`. */
  const [brief, setBrief] = useState<{ facts: Record<string, unknown>; at: number } | null>(null);
  const systemRef = useRef<ReturnType<typeof systemVoice> | null>(null);
  const askRef = useRef<{ interrupt(type: string): void } | null>(null);
  const asking = useRef(false);
  const held = useRef<LiveAlert[]>([]);
  const styleNow = useCallback(() => voiceStatusRef.current?.preferences.style ?? 'natural', []);
  const reportEvery = voiceStatus?.preferences.report_every_min ?? BRIEF_EVERY_MIN;
  // Read inside the clock's callbacks through a ref: a change of cadence must not
  // re-run the take-off effect (that would say a second parte at once).
  const reportEveryRef = useRef(reportEvery);
  reportEveryRef.current = reportEvery;
  /** What this person hears now (`GET /v1/live/voice`); a failure leaves the system voice. */
  const refreshVoice = useCallback(async () => {
    try {
      const res = await fetch(VOICE_STATUS_URL);
      if (res.ok) {
        setVoiceStatus((await res.json()) as VoiceStatus);
        setVoiceStatusFailed(false);
      } else setVoiceStatusFailed(true);
    } catch {
      // The system voice speaks — and the indicator says why.
      setVoiceStatusFailed(true);
    }
  }, []);
  const mapNode = useRef<HTMLDivElement | null>(null);
  const mapHandle = useRef<LiveMapHandle | null>(null);
  const wakeLock = useRef<{ release: () => Promise<void> } | null>(null);
  const state = useRef({
    session,
    online,
    muted,
    live,
    traffic,
    lastOkAt,
    voice: 'idle' as string,
  });
  state.current = { ...state.current, session, online, muted, live, traffic, lastOkAt };

  const running = session?.open === true;

  // --- the live socket (ADR-059) -------------------------------------------------------------
  // Created before the tower and the videos, which read whether it is up; it reaches
  // them through refs, filled a few lines below.
  const towerRef = useRef<Tower | null>(null);
  const preflightRef = useRef<ReturnType<typeof usePreflightVideo> | null>(null);
  const device = useMemo<'web' | 'phone' | 'tablet'>(() => {
    if (typeof window === 'undefined' || !window.matchMedia?.('(pointer: coarse)').matches) {
      return 'web';
    }
    return Math.min(window.screen.width, window.screen.height) >= 600 ? 'tablet' : 'phone';
  }, []);
  const socket = useLiveSocket({
    shootId: shoot.id,
    device,
    enabled: !fixture && notEnabled === null,
    // The session this screen holds (so an end it missed comes back as `ended`) and the
    // tower's cursor (so the notes sent while it was away are played, not shown as history).
    auth: () => ({
      session_id: state.current.session?.id ?? null,
      tower_after: lastTowerId(towerRef.current?.messages),
    }),
    on: {
      hello: (h) => {
        applySession(h.session, h.ended);
        setChecklist(h.checklist);
        towerRef.current?.ingest(h.tower);
        preflightRef.current?.ingest(h.videos);
        if (h.live) applyFeed(h.live);
        if (h.traffic) applyFeed(h.traffic);
        markOk();
      },
      session: (m) => {
        applySession(m.session, m.ended);
        markOk();
      },
      checklist: (m) => {
        setChecklist(m.checklist);
        markOk();
      },
      tower: (m) => towerRef.current?.ingest(m),
      videos: (m) => preflightRef.current?.ingest(m),
      feed: (m) => applyFeed(m),
      presence: () => markOk(),
    },
    onAlive: () => markOk(),
  });
  const socketLive = socket.covering;

  const preflight = usePreflightVideo({
    shootId: shoot.id,
    sessionId:
      session?.id ?? (ended?.logbook_proposal?.preflight_video_ids?.length ? ended.id : null),
    live: running,
    copy: videoCopy,
    socketLive,
    fixture: fixture?.video,
  });
  preflightRef.current = preflight;
  const videoMark = (id: string) => {
    const item = checklistItem(checklist, id);
    if (item?.state === 'TODO') void tickItem(item);
  };
  const videoDone = (id: string) => checklistDone(checklist, id);
  const located = shoot.lat !== null && shoot.lon !== null;

  // --- mount: voice, mute, package, battery ---------------------------------------------
  // biome-ignore lint/correctness/useExhaustiveDependencies: mount only.
  useEffect(() => {
    setMuted(fixture?.voice?.muted ?? readMuted());
    // Queue → announcer → voice (see `live-voice.ts`): wave D adds a premium voice
    // in FRONT of the system one, and a styled announcer in place of this one.
    const system = systemVoice();
    systemRef.current = system;
    // The earcon of each intent sounds first, whichever voice speaks; never while muted.
    earcons.current = browserEarcons(() => state.current.muted);
    premium.current = premiumVoice<SpokenAlert>({
      fallback: system,
      status: () => voiceStatusRef.current,
      style: styleNow,
      onSpent: (s) => setVoiceStatus((v) => (v ? { ...v, seconds_remaining: s } : v)),
      onClosed: () => setVoiceStatus((v) => (v ? { ...v, premium: false } : v)),
      onOutcome: (played) => setPremiumFailed(!played),
      earcons: earcons.current,
    });
    // The announcer composes from `reason` + `facts` in the pilot's style; the API's
    // sentence is its fallback for a reason it does not know.
    const styled: Announcer = {
      id: 'announcer',
      // How it SOUNDS: the client's own «connection lost» is the system speaking.
      intent: (a) =>
        a.key === CONNECTION_LOST_KEY
          ? 'data'
          : announcerFor(styleNow()).intent({
              reason: a.reason,
              facts: a.facts as unknown as Record<string, unknown>,
              message: a.message,
            }),
      compose: (a, l) =>
        // The client's own alert carries the clock the data stopped at: say it as built.
        a.key === CONNECTION_LOST_KEY
          ? a.message
          : announcerFor(styleNow()).compose(
              {
                reason: a.reason,
                facts: a.facts as unknown as Record<string, unknown>,
                message: a.message,
              },
              l,
            ),
    };
    speaker.current = createSpeaker(styled, [premium.current, system], earcons.current);
    setVoiceOk(speaker.current.canSpeak());
    setVoiceReady(true);
    if (!fixture) void refreshVoice();
    // With no first answer from the server, the package is the screen.
    const stored = loadPackage(shoot.id);
    if (stored) {
      pending.current = stored.pending;
      setPackageBytes(pack(stored).bytes);
      if (!initial.live && !fixture) {
        setLive(stored.live);
        setChecklist((c) => c ?? stored.checklist);
        setLiveAt(stored.savedAt);
        setLastOkAt(stored.savedAt);
        setOnline(false);
      }
    }
    const nav = navigator as Navigator & { getBattery?: () => Promise<{ level: number }> };
    nav
      .getBattery?.()
      .then((b) => setBattery(Math.round(b.level * 100)))
      .catch(() => undefined);
  }, []);

  // --- the clock ---------------------------------------------------------------------------
  useEffect(() => {
    if (fixture) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [fixture]);

  // --- the map (2D only) --------------------------------------------------------------------
  // biome-ignore lint/correctness/useExhaustiveDependencies: built once per shoot.
  useEffect(() => {
    if (!located || !mapNode.current) return;
    let cancelled = false;
    const compact = window.matchMedia('(max-width: 1023px)').matches;
    import('@/lib/live-map').then(async ({ createLiveMap }) => {
      if (cancelled || !mapNode.current) return;
      const handle = await createLiveMap({
        container: mapNode.current,
        lat: shoot.lat as number,
        lon: shoot.lon as number,
        maxHeightM: shoot.maxHeightM,
        zones: initial.zones,
        locale,
        compact,
        copy: copy.map,
        onOutOfFrame: setOutOfFrame,
      });
      if (cancelled) {
        handle?.destroy();
        return;
      }
      mapHandle.current = handle;
      paintTraffic();
    });
    return () => {
      cancelled = true;
      mapHandle.current?.destroy();
      mapHandle.current = null;
    };
  }, [located]);

  // --- saving the package ----------------------------------------------------------------------
  const persist = useCallback(
    (over: Partial<LivePackage> = {}) => {
      if (fixture) return;
      const bytes = savePackage({
        version: PACKAGE_VERSION,
        shootId: shoot.id,
        savedAt: Date.now(),
        live: state.current.live,
        checklist,
        zones: initial.zones,
        session: state.current.session,
        pending: pending.current,
        ...over,
      });
      if (bytes !== null) setPackageBytes(bytes);
    },
    [checklist, fixture, initial.zones, shoot.id],
  );

  // --- the loops ---------------------------------------------------------------------------------
  const markFailure = useCallback(() => {
    const offline =
      (typeof navigator !== 'undefined' && navigator.onLine === false) ||
      Date.now() - state.current.lastOkAt > OFFLINE_AFTER_MS;
    if (offline) setOnline(false);
  }, []);

  const flushPending = useCallback(async () => {
    const queued = [...pending.current];
    if (queued.length === 0) return;
    const kept: LivePackage['pending'] = [];
    for (const item of queued) {
      const r = await client.event(item.session, item.event);
      // A network failure keeps it; a refusal (out of window, ended) drops it — a
      // mark that the API will never take must not loop for ever.
      if (!r.ok && r.network) kept.push(item);
    }
    pending.current = kept;
  }, [client]);

  const markOk = useCallback(() => {
    const wasOffline = !state.current.online;
    setLastOkAt(Date.now());
    setOnline(true);
    if (wasOffline) void flushPending();
  }, [flushPending]);

  const pollLive = useCallback(async () => {
    const r = await client.live();
    if (r.ok) {
      setLive(r.body);
      setLiveAt(Date.now());
      // The server's clock, learnt from its own stamp: the session counts on it (#369).
      skew.current = serverOffset(r.body.generated_at, Date.now(), skew.current);
      markOk();
    } else if (r.status === 403) {
      setNotEnabled(r.detail);
    } else if (r.network) {
      markFailure();
    }
    return r.ok ? r.body.refresh_s : null;
  }, [client, markFailure, markOk]);

  const pollTraffic = useCallback(async (): Promise<boolean> => {
    const r = await client.traffic();
    if (r.ok) {
      setTraffic(r.body);
      setTrafficAt(Date.now());
      markOk();
    } else if (r.network) {
      markFailure();
    }
    return r.ok;
  }, [client, markFailure, markOk]);

  /** A session the server says is open now (or none), and the one that just ended. */
  const applySession = useCallback(
    (open: ShootSession | null, endedNow: ShootSession | null) => {
      const held = state.current.session;
      if (open?.open) {
        if (!held || held.id !== open.id) memories.current = {};
        state.current.session = open;
        setSession(open);
        setEnded(null);
        persist({ session: open });
        return;
      }
      if (held?.open) {
        // Ended on another device: the voice stops here too.
        speaker.current?.cancel();
        state.current.session = null;
        setSession(null);
        persist({ session: null });
      }
      if (endedNow) setEnded(endedNow);
    },
    [persist],
  );

  /** A `/live` or `/traffic` the server's feeder computed and pushed. */
  const applyFeed = useCallback((m: SocketFeedPush) => {
    // Its age counts from when the SERVER computed it, on this device's clock.
    const at = Math.min(Date.now(), Date.parse(m.generated_at) - skew.current);
    if (m.type === 'live') {
      const body = m.body as ShootLive;
      setLive(body);
      setLiveAt(Number.isFinite(at) ? at : Date.now());
    } else {
      setTraffic(m.body as LiveTraffic);
      setTrafficAt(Number.isFinite(at) ? at : Date.now());
    }
  }, []);

  // The FALLBACK (ADR-059): only while the live socket is down — the moment it says
  // `hello` this effect is torn down and the server pushes `/live` and `/traffic`.
  useEffect(() => {
    if (fixture || !located || socketLive) return;
    let liveTimer = 0;
    let trafficTimer = 0;
    let stopped = false;
    let liveFailures = 0;
    let trafficFailures = 0;
    const liveLoop = async () => {
      const answered = await pollLive();
      liveFailures = answered === null ? liveFailures + 1 : 0;
      const refresh = answered ?? state.current.live?.refresh_s ?? 45;
      // Between 30 and 60 s whatever the server says, as agreed for the view — and
      // further apart while it fails, so a dead API is not hammered.
      const ms = Math.min(
        FALLBACK_CAP_MS,
        Math.min(60, Math.max(30, refresh)) * 1000 * 2 ** Math.min(liveFailures, 2),
      );
      if (!stopped) liveTimer = window.setTimeout(liveLoop, ms);
    };
    const trafficLoop = async () => {
      trafficFailures = (await pollTraffic()) ? 0 : trafficFailures + 1;
      const ms = Math.min(FALLBACK_CAP_MS, TRAFFIC_EVERY_MS * 2 ** Math.min(trafficFailures, 3));
      if (!stopped) trafficTimer = window.setTimeout(trafficLoop, ms);
    };
    const start = () => {
      stopped = false;
      window.clearTimeout(liveTimer);
      window.clearTimeout(trafficTimer);
      void liveLoop();
      void trafficLoop();
    };
    const stop = () => {
      stopped = true;
      window.clearTimeout(liveTimer);
      window.clearTimeout(trafficTimer);
    };
    const onVisibility = () => (document.visibilityState === 'visible' ? start() : stop());
    const onOffline = () => setOnline(false);
    // Two stale answers from the server-side render are refreshed at once.
    if (document.visibilityState === 'visible') start();
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('offline', onOffline);
    window.addEventListener('online', start);
    return () => {
      stop();
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('offline', onOffline);
      window.removeEventListener('online', start);
    };
  }, [fixture, located, socketLive, pollLive, pollTraffic]);

  // Read through a ref by the fallback below, so a new checklist (which `persist` closes
  // over) does not restart its fifteen-second clock.
  const applySessionRef = useRef(applySession);
  applySessionRef.current = applySession;

  // The session and the checklist, ALSO only while the socket is down: a session started
  // or ended on another device, and the marks made there, reach this screen within
  // fifteen seconds instead of never (before ADR-059 they were read once, on entry).
  useEffect(() => {
    if (fixture || socketLive || notEnabled !== null) return;
    let timer = 0;
    let stopped = false;
    let failures = 0;
    const loop = async () => {
      const [open, list] = await Promise.all([client.activeSession(), client.checklist()]);
      if (stopped) return;
      if (open.ok) {
        const held = state.current.session;
        let endedNow: ShootSession | null = null;
        if (held?.open && open.body.session?.id !== held.id) {
          const read = await client.session(held.id);
          if (read.ok && !read.body.open) endedNow = read.body;
        }
        if (!stopped) applySessionRef.current(open.body.session, endedNow);
      }
      if (list.ok && pending.current.length === 0) setChecklist(list.body);
      failures = open.ok ? 0 : failures + 1;
      const ms = Math.min(FALLBACK_CAP_MS, SESSION_EVERY_MS * 2 ** Math.min(failures, 3));
      if (!stopped) timer = window.setTimeout(loop, ms);
    };
    const start = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(loop, SESSION_EVERY_MS);
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') start();
      else window.clearTimeout(timer);
    };
    if (document.visibilityState === 'visible') start();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [client, fixture, socketLive, notEnabled]);

  // --- the package while running -------------------------------------------------------------
  useEffect(() => {
    if (running && online && live) persist();
  }, [running, online, live, persist]);

  // --- wake lock ---------------------------------------------------------------------------------
  useEffect(() => {
    if (!running || fixture) return;
    const nav = navigator as Navigator & {
      wakeLock?: { request: (t: 'screen') => Promise<{ release: () => Promise<void> }> };
    };
    if (!nav.wakeLock) {
      setWake('unavailable');
      return;
    }
    const acquire = () => {
      nav.wakeLock
        ?.request('screen')
        .then((lock) => {
          wakeLock.current = lock;
          setWake('on');
        })
        .catch(() => setWake('unavailable'));
    };
    acquire();
    // A lock is released by the browser when the tab is hidden: ask again on return.
    const onVisibility = () => document.visibilityState === 'visible' && acquire();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      document.removeEventListener('visibilitychange', onVisibility);
      void wakeLock.current?.release().catch(() => undefined);
      wakeLock.current = null;
      setWake('idle');
    };
  }, [running, fixture]);

  // --- the alerts ----------------------------------------------------------------------------------
  const offlineClock = clockOf(lastOkAt);
  const connectionAlert = useMemo<LiveAlert>(() => {
    const served = live?.client_alerts.find((a) => a.key === CONNECTION_LOST_KEY);
    return (
      served ?? {
        key: CONNECTION_LOST_KEY,
        type: 'data',
        priority: 6,
        severity: 'caution',
        source: 'device',
        message: `${copy.offline.titleBefore}${offlineClock}${copy.offline.titleAfter} ${copy.offline.body}`,
        reason: 'live.data.connection_lost',
        facts: emptyFacts(),
      }
    );
  }, [live, copy, offlineClock]);

  // The TOWER (#372): the crew's channel of the open session. Its calls go to the TOP
  // of the same queue (`crew.ts`), so they command the alert card like any alert.
  const tower = useTower({
    shootId: shoot.id,
    sessionId: running && session ? session.id : null,
    socketLive,
    copy: towerCopy,
    muted: () => state.current.muted,
    speaking: () =>
      Boolean(premium.current?.isSpeaking()) ||
      (typeof speechSynthesis !== 'undefined' && speechSynthesis.speaking),
    // A person calling buzzes the phone, muted or not (a tablet does not vibrate).
    onCall: () => {
      try {
        navigator.vibrate?.([220, 120, 220]);
      } catch {
        /* no vibration on this device */
      }
    },
    fixture: fixture?.tower ?? null,
  });
  towerRef.current = tower;
  /** The share the asker just pressed: which answer, in flight, and what went wrong. */
  const [shareTry, setShareTry] = useState<{
    id: string;
    sending: boolean;
    problem: string | null;
  } | null>(null);
  // Recomputed when a message arrives and every ten seconds (a call leaves the queue
  // after `CREW_HOLD_MS`), not on every second of the clock.
  const crewBucket = Math.floor(now / 10_000);
  // biome-ignore lint/correctness/useExhaustiveDependencies: the bucket, not the second.
  const crewCalls = useMemo<LiveAlert[]>(
    () =>
      running
        ? crewAlertsOf(tower.messages, fixture?.now ?? Date.now(), tower.arrivedAt).map(
            (a) =>
              ({
                key: a.key,
                type: a.type,
                priority: a.priority,
                severity: a.severity,
                source: a.source,
                message: a.message,
                reason: a.reason,
                facts: a.facts,
              }) as unknown as LiveAlert,
          )
        : [],
    [running, tower.messages, tower.arrivedAt, crewBucket],
  );

  const present = useMemo(
    () =>
      mergeAlerts(
        crewCalls,
        live?.alerts,
        online ? traffic?.alerts : [],
        online ? [] : [connectionAlert],
      ),
    [crewCalls, live, traffic, online, connectionAlert],
  );

  const recordAlert = useCallback(
    async (alert: LiveAlert) => {
      const open = state.current.session;
      if (!open?.open) return;
      // A crew call is already in the tower's log (#372); writing it twice would count
      // it twice in the logbook proposal.
      if (alert.type === 'crew') return;
      const event: SessionEventIn = {
        kind: 'alert',
        occurred_at: new Date().toISOString(),
        alert_key: alert.key,
        severity: alert.severity as AlertSeverity,
      };
      if (!state.current.online) {
        pending.current.push({ session: open.id, event });
        persist();
        return;
      }
      const r = await client.event(open.id, event);
      if (!r.ok && r.network) {
        pending.current.push({ session: open.id, event });
        persist();
      }
    },
    [client, persist],
  );

  // --- the voice: only in flight (the owner's rule, `lib/live-speech.ts`) -------------
  const voice = voiceState(running, checklist);
  const [flyingSince, setFlyingSince] = useState<number | null>(null);
  const briefDue = useRef<number | null>(null);
  /** The parte's words, refreshed every render from what the column shows. */
  const briefFacts = useRef<() => Record<string, unknown>>(() => ({}));
  state.current.voice = voice;

  const speakBrief = useCallback(() => {
    // The parte is composed by the ANNOUNCER (light left, wind against the limit,
    // visible traffic) in the pilot's style, so the premium voice can say it too;
    // the provider falls back to the system voice with the same words.
    if (voiceStatusRef.current?.preferences.report_every_min === 0) return;
    const report = reportAlert(briefFacts.current(), locale, styleNow());
    setBrief({ facts: report.facts, at: Date.now() });
    // Not an engine alert, so not a `SpokenAlert` by type: the speaker reads only
    // `key`, `reason`, `facts` and `message`, which the report carries — and through
    // it the report gets its earcon («Parte de las 17:45.»).
    const alert = { ...report, type: 'data', severity: 'advisory' } as unknown as SpokenAlert;
    speaker.current?.say(alert, locale);
  }, [locale, styleNow]);

  // Take-off (the pre-flight list completed): the first parte, and the clock of the
  // next ones. Landing (or leaving the session) resets both.
  useEffect(() => {
    if (voice !== 'flying') {
      setFlyingSince(null);
      briefDue.current = null;
      return;
    }
    const at = fixture?.now ?? Date.now();
    // A frozen fixture shows a flight four minutes old, so the indicator has a figure.
    const since = fixture ? at - 4 * 60_000 : at;
    setFlyingSince((held) => held ?? since);
    briefDue.current ??= nextBriefAt(since, at, reportEveryRef.current);
    if (!fixture && !state.current.muted) speakBrief();
  }, [voice, fixture, speakBrief]);

  /** `force` is the pilot ASKING: it speaks in any state, muted or not. */
  const say = useCallback(
    (alert: LiveAlert, force = false) => {
      // The owner's rule (#372): a crew call is said in ANY phase unless muted; the
      // rest only in flight (`crew.ts::speaks`).
      if (
        !force &&
        !speaks(alert, { muted: state.current.muted, voice: state.current.voice as string })
      )
        return;
      if (!force && asking.current && !CRITICAL_WHILE_ASKING.has(alert.type)) {
        held.current.push(alert);
        return;
      }
      // A critical alert cuts an answer being read: the panel keeps it as
      // «interrumpida por un aviso» with «Repetir la respuesta».
      if (asking.current) askRef.current?.interrupt(alert.type);
      // The client's own alert carries the TIME the data stopped, which the served
      // sentence cannot know; every other alert is said as the API composed it.
      const said =
        alert.key === CONNECTION_LOST_KEY
          ? {
              ...alert,
              message: `${copy.offline.titleBefore}${offlineClock}${copy.offline.titleAfter}`,
            }
          : alert;
      speaker.current?.say(said, locale);
    },
    [copy, locale, offlineClock],
  );

  /** «Preguntar» held or answering: hold the non-critical alerts; say the most urgent after. */
  const onAsking = useCallback(
    (busy: boolean) => {
      asking.current = busy;
      if (busy) return;
      const waiting = held.current.sort(byQueueOrder);
      held.current = [];
      if (waiting[0]) say(waiting[0]);
    },
    [say],
  );

  // «Preguntar» (#341, wave D): ONE question for the tablet's voice bar and the
  // phone's action bar. It works on every plan, in any voice state (`useVoiceAsk`).
  const ask = useVoiceAsk({
    shootId: shoot.id,
    sessionId: running && session ? session.id : null,
    locale,
    voice: voiceReady ? premium.current : null,
    status: voiceStatus,
    online,
    copy: voiceCopy,
    onBusy: onAsking,
    onSpent: () => void refreshVoice(),
    fixture: fixture?.voice?.ask ?? null,
  });
  askRef.current = ask;

  // The parte card stays while the parte is said and gathers itself after 20 s.
  useEffect(() => {
    if (!brief || fixture) return;
    const id = window.setTimeout(() => setBrief(null), BRIEF_CARD_MS);
    return () => window.clearTimeout(id);
  }, [brief, fixture]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: a frozen fixture, once.
  useEffect(() => {
    if (fixture?.voice?.brief) setBrief({ facts: briefFacts.current(), at: fixture.now });
  }, []);

  /** «Probar la voz»: the sheet's sample alert, in the chosen style and voice. */
  const testVoice = useCallback(
    (prefs: VoicePreferences) => {
      const current = voiceStatusRef.current;
      if (current) voiceStatusRef.current = { ...current, preferences: prefs };
      const text = compose(SAMPLE_REASON, SAMPLE_FACTS, locale, prefs.style);
      const sample = {
        key: 'voice.sample',
        type: 'traffic',
        severity: 'advisory',
        reason: SAMPLE_REASON,
        facts: SAMPLE_FACTS,
        message: text,
      } as unknown as SpokenAlert;
      // With its earcon, as it would sound in flight; the gender just chosen travels
      // in the status, so the sample is the voice the pilot picked.
      premium.current?.cancel();
      systemRef.current?.cancel();
      const after = earcons.current?.play('critical');
      if (prefs.premium && premium.current) premium.current.speak(text, locale, sample, after);
      else systemRef.current?.speak(text, locale, sample, after);
    },
    [locale],
  );

  const tick = useCallback(() => {
    const at = fixture?.now ?? Date.now();
    const r = reconcile(
      present,
      memories.current,
      live?.alert_policy ?? DEFAULT_POLICY,
      at,
      running,
    );
    memories.current = r.memories;
    setQueue(r.queue);
    for (const alert of r.announce) {
      void recordAlert(alert);
    }
    const first = r.announce[0];
    if (first) {
      say(first);
      setLastSaid({ alert: first, at });
    }
    // The parte, when due; an alert said this same tick goes first and the parte
    // waits one tick rather than talking over it.
    if (state.current.voice === 'flying' && briefDue.current !== null && at >= briefDue.current) {
      if (!first && !state.current.muted) speakBrief();
      if (!first) briefDue.current = nextBriefAt(flyingSince ?? at, at, reportEveryRef.current);
    }
  }, [present, live, running, fixture, recordAlert, say, speakBrief, flyingSince]);

  useEffect(() => {
    tick();
    if (fixture) return;
    const id = window.setInterval(tick, RECONCILE_EVERY_MS);
    return () => window.clearInterval(id);
  }, [tick, fixture]);

  // --- the traffic on the map -----------------------------------------------------------------------
  const active = queue[0] ?? null;
  const trafficAlert = present.find((a) => a.type === 'traffic') ?? null;
  const trafficAge = Math.round((now - trafficAt) / 1000);
  const ageLabel = useCallback(
    (s: number | null) => {
      const age = ageShort(s === null ? null : s + trafficAge, copy.units);
      return age ? age.toUpperCase() : '';
    },
    [copy.units, trafficAge],
  );
  function paintTraffic() {
    const handle = mapHandle.current;
    if (!handle) return;
    const t = state.current.online ? state.current.traffic : null;
    handle.setTraffic(t?.aircraft ?? [], alertedAircraft(t, trafficAlert), ageLabel);
    // The outer ring is the TRAFFIC's: its radius as the API serves it.
    const radius = state.current.traffic?.radius_km;
    if (radius) handle.setScope(radius);
  }
  // biome-ignore lint/correctness/useExhaustiveDependencies: repaint when these move.
  useEffect(paintTraffic, [traffic, online, trafficAlert]);

  // --- actions -------------------------------------------------------------------------------------
  async function start() {
    setBusy(true);
    setNotice(null);
    let r = await client.start();
    if (!r.ok && r.status === 409) {
      const active = await client.activeSession();
      if (active.ok && active.body.session) r = { ok: true, body: active.body.session };
    }
    setBusy(false);
    if (!r.ok) {
      if (r.status === 403) setNotEnabled(r.detail);
      else setNotice(r.detail ?? copy.startFailed);
      return;
    }
    memories.current = {};
    setSession(r.body);
    setEnded(null);
    persist({ session: r.body });
  }

  async function end() {
    if (!session) return;
    setBusy(true);
    const r = await client.end(session.id);
    setBusy(false);
    setAskEnd(false);
    if (!r.ok) {
      setNotice(r.detail ?? copy.endFailed);
      return;
    }
    speaker.current?.cancel();
    setEnded(r.body);
    setSession(null);
    persist({ session: null });
  }

  /** «Preguntar»: the active alert, or the parte when none — in ANY state, even muted. */
  function repeat() {
    const target = active?.alert;
    if (target) say(target, true);
    else speakBrief();
  }

  function toggleMute() {
    const next = !muted;
    setMuted(next);
    writeMuted(next);
    if (next) speaker.current?.cancel();
  }

  async function tickItem(item: LiveChecklistItem): Promise<TickResult> {
    const occurred = new Date().toISOString();
    const set = (s: LiveChecklistItem['state']) =>
      setChecklist((c) =>
        c
          ? {
              ...c,
              phases: c.phases.map((p) => {
                const items = p.items.map((i) => (i.id === item.id ? { ...i, state: s } : i));
                return { ...p, items, ticked: items.filter((i) => i.state === 'DONE').length };
              }),
            }
          : c,
      );
    set('DONE');
    setNotice(null);
    if (running && session) {
      const event: SessionEventIn = {
        kind: 'checklist',
        occurred_at: occurred,
        checklist_item_id: item.id,
        state: 'DONE',
      };
      if (!online) {
        pending.current.push({ session: session.id, event });
        persist();
        setNotice(copy.checklist.markQueued);
        return 'queued';
      }
      const r = await client.event(session.id, event);
      if (!r.ok) {
        if (r.network) {
          pending.current.push({ session: session.id, event });
          persist();
          setNotice(copy.checklist.markQueued);
          return 'queued';
        }
        set(item.state);
        setNotice(r.detail ?? copy.checklist.markFailed);
        return 'failed';
      }
      return 'sent';
    }
    const r = await client.tick(item.id, 'DONE');
    if (!r.ok) {
      set(item.state);
      setNotice(r.detail ?? copy.checklist.markFailed);
      return 'failed';
    }
    return 'sent';
  }

  /** «Escanear equipo» (#371): refresh the kit lines when there is a signal, then open. */
  async function openScanner() {
    setScanOpen(true);
    if (fixture || !online) return;
    const r = await client.kit();
    if (r.ok) setChecklist(r.body);
  }

  async function lookupPiece(code: string) {
    const r = await client.piece(code);
    return r.ok ? r.body : null;
  }

  // --- what the column reads ----------------------------------------------------------------------------
  const units = copy.units;
  const ago = (s: number | null) => {
    const a = ageShort(s, units);
    return a ? `${copy.agoBefore}${a}${copy.agoAfter}` : null;
  };
  const liveAge = (served: number | null | undefined) =>
    served === null || served === undefined ? null : served + Math.round((now - liveAt) / 1000);

  const wind = live?.wind ?? null;
  const windLimit = wind?.gust_limit_ms ?? wind?.wind_limit_ms ?? null;
  const gusts = wind?.now?.gusts_ms ?? null;
  const bar = windScale(gusts, windLimit);
  const lightInfo = live?.light ?? null;
  const sinceLive = Math.round((now - liveAt) / 1000);
  const sunsetIn = lightInfo?.sunset ? countdown(lightInfo.sunset.in_s - sinceLive) : null;
  briefFacts.current = () => {
    const seen = traffic?.aircraft ?? null;
    const nearest = seen?.length
      ? seen.reduce((a, b) => (b.distance_km < a.distance_km ? b : a))
      : null;
    return reportFacts({
      sunsetInS: lightInfo?.sunset ? lightInfo.sunset.in_s - sinceLive : null,
      civilDuskInS: lightInfo?.civil_dusk ? lightInfo.civil_dusk.in_s - sinceLive : null,
      windMs: wind?.now?.wind_ms ?? null,
      gustsMs: gusts,
      limitMs: windLimit,
      trafficCount: seen ? seen.length : null,
      nearestKm: nearest?.distance_km ?? null,
      nearestCategory: nearest?.category ?? null,
      nearestBearingDeg: nearest?.bearing_deg ?? null,
      nearestAltitudeFt: nearest?.altitude_ft ?? null,
      // «Parte de las 17:45»: the opening says when it was given.
      clock: clockOf(now),
    });
  };
  // The voice indicator (wave D): the in-flight rule first, then the provider.
  const voiceIndicator = indicatorState({ voice, muted, briefing: brief !== null });
  // WHO speaks, always, and why the system voice when it is (the coordinator's rule).
  const whoSpeaks = voiceSource({
    status: voiceStatus,
    online,
    premiumFailed,
    statusFailed: voiceStatusFailed,
  });
  const vi = voiceCopy.indicator;
  const voiceDetail =
    reportEvery === 0
      ? vi.briefOff
      : flyingSince === null
        ? ''
        : voiceIndicator === 'briefing'
          ? vi.nextAt.replace('{clock}', clockOf(nextBriefAt(flyingSince, now, reportEvery)))
          : vi.nextIn.replace('{n}', String(minutesToBrief(flyingSince, now, reportEvery)));
  const aerodrome = live?.frequencies?.aerodromes[0] ?? null;
  const pick = (service: string) =>
    aerodrome?.frequencies.find((f) => f.service === service) ?? null;
  const twr = pick('TWR') ?? pick('AFIS') ?? pick('CTAF') ?? aerodrome?.frequencies[0] ?? null;
  const freqRows = [
    ['TWR', twr],
    ['ATIS', pick('ATIS')],
    ['APP', pick('APP')],
  ] as const;
  const volmet = live?.frequencies?.volmet?.nearest ?? null;

  const phases = checklist?.phases ?? [];
  const autoPhase =
    PHASES.find((p) => phases.find((x) => x.phase === p)?.items.some((i) => i.state === 'TODO')) ??
    (running ? 'after_landing' : 'before_takeoff');
  const currentPhase: LivePhase = phase ?? (running ? autoPhase : 'before_takeoff');
  const phaseItems = phases.find((p) => p.phase === currentPhase)?.items ?? [];
  const nextItem = phaseItems.find((i) => i.state === 'TODO') ?? null;
  const phaseTicked = phaseItems.filter((i) => i.state === 'DONE').length;
  const nextPhase = PHASES[PHASES.indexOf(currentPhase) + 1] ?? null;
  const others = phases.find((p) => p.phase === 'other');
  // The kit lines (#371): one per assigned piece, ticked by a scan or a tap.
  const kitLines = kitLinesOf(phases);
  const kitHere = kitLines.filter((l) => l.state === 'DONE').length;
  // Offered while there is kit to count or the crew is on «antes de despegar»; once
  // every piece is here and the day has moved on, it gives the row back.
  const scanOffered =
    kitLines.length > 0 && (kitHere < kitLines.length || currentPhase === 'before_takeoff');
  const scanButton = (className: string, short = false) =>
    scanOffered ? (
      <button
        type="button"
        className={`${BTN_OUTLINE} ${className}`}
        onClick={openScanner}
        aria-label={short ? copy.scan.open : undefined}
      >
        <ScanLine className="size-4" aria-hidden="true" />
        {short ? copy.scan.openShort : copy.scan.open}
        <span className="text-muted-foreground tabular-nums">
          {kitHere}/{kitLines.length}
        </span>
      </button>
    ) : null;

  const sourceAge = (name: string) => live?.sources.find((s) => s.source === name) ?? null;
  const dataCell = (label: string, value: string | null) => (
    <p>
      <span className="text-muted-foreground">{label}</span>{' '}
      <span className="text-foreground">{value ?? copy.data.unavailable.toUpperCase()}</span>
    </p>
  );
  const ageOf = (name: string) => {
    const s = sourceAge(name);
    if (!s?.available) return null;
    return ageShort(liveAge(s.age_s), units)?.toUpperCase() ?? null;
  };
  const trafficCell = online
    ? (ageShort(
        traffic?.sources.length
          ? Math.max(...traffic.sources.map((s) => s.age_s ?? 0)) + trafficAge
          : null,
        units,
      )?.toUpperCase() ?? null)
    : copy.data.off.toUpperCase();
  const kpCell = online ? ageOf('kp') : copy.data.off.toUpperCase();
  const connection = online ? copy.data.online : copy.data.offline;
  const deviceLine = [connection, battery !== null ? `${copy.data.device} ${battery} %` : null]
    .filter(Boolean)
    .join(' · ');

  /** The tower message a crew call came from (its key is `crew.<id>`). */
  const callOf = (a: LiveAlert) =>
    a.type === 'crew' ? (tower.messages.find((m) => `crew.${m.id}` === a.key) ?? null) : null;

  function sourceLineOf(entry: QueueEntry): string {
    const a = entry.alert;
    const call = callOf(a);
    if (call) {
      const role = towerCopy.roles[call.crew_role as keyof typeof towerCopy.roles] ?? '';
      return [
        towerCopy.source,
        call.sender_name ?? towerCopy.deletedAccount,
        role,
        clockOf(Date.parse(call.created_at)),
        alertAge(entry),
      ]
        .filter(Boolean)
        .join(' · ');
    }
    if (a.key === CONNECTION_LOST_KEY) {
      return `${copy.sources.device} · ${clockOf(now)}`;
    }
    return [copy.sources[a.source] ?? a.source, clockOf(entry.seenAt), alertAge(entry)]
      .filter(Boolean)
      .join(' · ');
  }
  /** The age of an alert's datum: the source's own when it gives one, else since it appeared. */
  function alertAge(entry: QueueEntry): string | null {
    const served = entry.alert.facts.age_s;
    return typeof served === 'number' ? ago(served) : ago(Math.round((now - entry.seenAt) / 1000));
  }
  const override = (a: LiveAlert) => {
    const call = callOf(a);
    if (call) {
      // The call's word big («PARA»), and the sentence that says who calls it; a custom
      // call's title is its own text.
      return call.alert_type === 'custom'
        ? { title: call.text ?? towerCopy.alertWords.custom, body: call.message ?? '' }
        : {
            title: call.alert_type ? towerCopy.alertWords[call.alert_type] : a.message,
            body: call.message ?? '',
          };
    }
    return a.key === CONNECTION_LOST_KEY
      ? {
          title: `${copy.offline.titleBefore}${offlineClock}${copy.offline.titleAfter}`,
          body: copy.offline.body,
        }
      : null;
  };

  if (notEnabled !== null) {
    return (
      <div className="mx-auto max-w-2xl px-6 py-16">
        <p className="text-meta text-muted-foreground">{copy.notEnabled.kicker}</p>
        <p className="font-display mt-3 text-2xl font-semibold">{copy.notEnabled.title}</p>
        <p className="text-muted-foreground mt-3">{notEnabled || copy.notEnabled.body}</p>
        <a href="/studio/soporte" className={`${BTN_OUTLINE} mt-6 h-12 px-5 text-sm`}>
          {copy.notEnabled.support} →
        </a>
      </div>
    );
  }

  // The session's time, on the SERVER's clock (#369): big in the top bar, and only
  // while a session is open.
  const elapsedClock =
    running && session ? sessionClock(session.started_at, now, skew.current) : '';
  const headerMeta = [shoot.meta, clockOf(now)].filter(Boolean).join(' · ');
  const queueRest = Math.max(0, queue.length - 1);

  // --- the pieces both layouts use --------------------------------------------------------------------
  const alertBlock = (size: 'tablet' | 'phone') =>
    active ? (
      <>
        <AlertCard
          alert={active.alert}
          copy={copy}
          override={override(active.alert)}
          sourceLine={sourceLineOf(active)}
          size={size}
        />
        {queueRest > 0 && (
          <p className="text-muted-foreground mt-2 font-mono text-[11px] tracking-[0.14em] uppercase">
            {copy.queueBefore}
            {queueRest}
            {queueRest === 1 ? copy.queueAfterOne : copy.queueAfterMany}
          </p>
        )}
      </>
    ) : (
      <div>
        <p
          className={`font-display font-semibold ${size === 'phone' ? 'text-[21px]' : 'text-2xl'}`}
        >
          {copy.noAlertTitle}
        </p>
        <p
          className={`text-muted-foreground mt-2 ${size === 'phone' ? 'text-[15px]' : 'text-base'}`}
        >
          {copy.noAlertBody}
        </p>
        {lastSaid && (
          <p className="text-muted-foreground mt-2 font-mono text-[11px] tracking-[0.14em] uppercase">
            {copy.lastAlert} · {clockOf(lastSaid.at)} · {lastSaid.alert.message}
          </p>
        )}
      </div>
    );

  const beforeBlock = (size: 'tablet' | 'phone') => (
    <div>
      <p
        className={`font-display font-semibold ${size === 'phone' ? 'text-[20px]' : 'text-[23px]'}`}
      >
        {copy.packageTitle}
      </p>
      <p className={`text-muted-foreground mt-2 ${size === 'phone' ? 'text-[15px]' : 'text-base'}`}>
        {copy.packageBody}
      </p>
      {notice && <p className="text-destructive mt-3 text-sm">{notice}</p>}
      {size === 'tablet' && (
        <button
          type="button"
          className={`${BTN_PRIMARY} mt-3 h-14 w-full text-base`}
          onClick={start}
          disabled={busy || !located}
        >
          {busy ? copy.starting : copy.start}
        </button>
      )}
    </div>
  );

  const endedBlock = ended && (
    <div>
      <p className="font-display text-2xl font-semibold">{copy.ended.title}</p>
      <p className="text-muted-foreground mt-2 font-mono text-xs tracking-[0.14em] uppercase">
        {ended.alerts}
        {copy.ended.alertsAfter} · {ended.checklist_marks}
        {copy.ended.marksAfter}
      </p>
      {ended.logbook_proposal && (
        <p className="text-muted-foreground mt-2 text-sm">{ended.logbook_proposal.proposal}</p>
      )}
      <a href={links.logbook} className={`${BTN_OUTLINE} mt-4 h-12 px-5 text-sm`}>
        {copy.ended.logbook} →
      </a>
    </div>
  );

  const firstBlock = (size: 'tablet' | 'phone') =>
    ended && !running ? endedBlock : running ? alertBlock(size) : beforeBlock(size);

  const endConfirm = askEnd && (
    <div className="border-border bg-card flex flex-wrap items-center gap-3 rounded-lg border p-3">
      <p className="text-sm">{copy.endQuestion}</p>
      <button
        type="button"
        className={`${BTN_OUTLINE} h-11 px-4 text-xs`}
        onClick={() => setAskEnd(false)}
      >
        {copy.endCancel}
      </button>
      <button
        type="button"
        className={`${BTN_PRIMARY} h-11 px-4 text-xs`}
        onClick={end}
        disabled={busy}
      >
        {copy.endConfirm}
      </button>
    </div>
  );

  const windUnit = <span className="text-muted-foreground ml-1.5 text-sm">{copy.wind.unit}</span>;
  const lightRows = [
    [copy.light.golden, lightInfo?.golden_hour_start?.clock ?? null],
    [copy.light.sunset, lightInfo?.sunset?.clock ?? null],
    [copy.light.civilDusk, lightInfo?.civil_dusk?.clock ?? null],
  ] as const;

  const trafficOffPill = !online && (
    <p className="bg-foreground text-background absolute top-3 left-1/2 z-20 -translate-x-1/2 rounded-md px-4 py-2 font-mono text-xs lg:top-auto lg:bottom-12 lg:text-sm tracking-[0.14em] whitespace-nowrap uppercase">
      {copy.offline.trafficOffBefore}
      {offlineClock}
    </p>
  );

  // No aircraft seen: SAID, never silent — and never «no hay tráfico» (#223). The
  // radius is the API's (`radius_km`), so the line and the outer ring cannot disagree.
  const trafficNone =
    online && traffic?.available && traffic.aircraft.length === 0
      ? copy.map.noneVisible.replace('{km}', String(traffic.radius_km))
      : null;

  // --- the voice (wave D): the parte card, the answer, the settings ---------------------
  const briefFor = (phone: boolean) =>
    brief ? (
      <BriefCard
        rows={briefRows(brief.facts, voiceCopy.brief, locale)}
        clock={clockOf(brief.at)}
        copy={voiceCopy}
        phone={phone}
      />
    ) : null;
  const weatherAge = liveAge(sourceAge('weather')?.age_s);
  const dataAge = weatherAge === null ? null : (ago(weatherAge) ?? null);
  // «Compartir con la tripulación» (migration 0160): only the asker's card, only with the
  // tower open (a session), only for an answer the API named. `shared` is read from the
  // LOG, so the share made from my other device shows here too; nothing is spoken.
  const answerId = ask.answer?.message_id || null;
  const answerShare: AnswerShare | null =
    tower.active && answerId
      ? {
          status: sharedAnswerOf(tower.messages, answerId)
            ? 'shared'
            : shareTry?.id === answerId && shareTry.sending
              ? 'sending'
              : 'idle',
          problem: shareTry?.id === answerId ? shareTry.problem : null,
          onShare: () => {
            setShareTry({ id: answerId, sending: true, problem: null });
            void tower
              .share(answerId)
              .then((problem) => setShareTry({ id: answerId, sending: false, problem }));
          },
        }
      : null;
  const answerFor = (phone: boolean) => (
    <AnswerPanel
      ask={ask}
      copy={voiceCopy}
      locale={locale}
      dataAge={dataAge}
      phone={phone}
      share={answerShare}
    />
  );
  const settingsFor = (phone: boolean) => (
    <VoiceSettings
      status={voiceStatus}
      copy={voiceCopy}
      locale={locale}
      muted={muted}
      onToggleMute={toggleMute}
      onSaved={(prefs) => {
        setVoiceStatus((v) => (v ? { ...v, preferences: prefs } : v));
        void refreshVoice();
      }}
      onTest={testVoice}
      onClose={() => setSettingsOpen(false)}
      phone={phone}
    />
  );
  const askOpen = ask.phase !== 'idle';

  return (
    <div className="flex min-h-full flex-col lg:absolute lg:inset-0 lg:grid lg:grid-cols-[minmax(0,1fr)_480px] lg:grid-rows-[auto_minmax(0,1fr)]">
      {/* ── the top bar ───────────────────────────────────────────────────────── */}
      <header className="border-border flex items-start justify-between gap-4 border-b px-4 py-3 lg:col-span-2 lg:items-center lg:px-6 lg:py-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <Chip running={running} ended={Boolean(ended)} copy={copy} clock={elapsedClock} />
            <p className="text-muted-foreground hidden font-mono text-xs tracking-[0.18em] uppercase lg:block">
              {headerMeta}
            </p>
            {!fixture && (
              <ConnectionPill
                state={socket.state}
                online={online}
                watchers={socket.watchers}
                copy={copy.connection}
              />
            )}
          </div>
          {/* The shoot's NAME wraps, never «…» (ADR-058): «Campaña de verano ·
              Costa d…» is a different shoot to whoever reads it at arm's length. */}
          <p className="font-display mt-1.5 text-[15px] font-semibold break-words text-pretty lg:mt-1 lg:text-[19px]">
            <span className="lg:hidden">{shoot.place}</span>
            <span className="hidden lg:inline">{shoot.title}</span>
          </p>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1.5">
          <div className="flex items-center gap-3">
            {/* The tower (#372) on the tablet and the desktop: a toggle in the bar and
                not a tab row in the column, because the column is a FIXED screen and a
                tab row is the 41 px that made it scroll (measured by the sweep). */}
            <button
              type="button"
              className={`${panel === 'tower' ? BTN_PRIMARY : BTN_OUTLINE} relative hidden h-11 px-3 text-[13px] lg:inline-flex`}
              onClick={() => setPanel(panel === 'tower' ? 'status' : 'tower')}
              aria-pressed={panel === 'tower'}
              aria-label={panel === 'tower' ? towerCopy.tabStatus : towerCopy.tabTower}
              title={panel === 'tower' ? towerCopy.tabStatus : towerCopy.tabTower}
            >
              <RadioTower aria-hidden="true" className="size-4" />
              <span className="hidden xl:inline">{towerCopy.tabTower}</span>
              {tower.unread > 0 && panel !== 'tower' && (
                <span className="bg-warn text-background rounded-full px-1.5 text-[11px] tracking-normal">
                  {tower.unread}
                </span>
              )}
            </button>
            {running && (
              <div className="hidden items-center gap-3 lg:flex">
                <button
                  type="button"
                  className={`${BTN_OUTLINE} h-11 px-4 text-[13px]`}
                  onClick={repeat}
                  title={copy.voice.ask}
                >
                  {copy.repeat}
                </button>
                <button
                  type="button"
                  className={`${BTN_OUTLINE} h-11 px-4 text-[13px]`}
                  onClick={toggleMute}
                  aria-pressed={muted}
                >
                  {muted ? copy.unmute : copy.mute}
                </button>
                <span aria-hidden="true" className="bg-border h-10 w-px" />
              </div>
            )}
            {running ? (
              <button
                type="button"
                className={`${BTN_OUTLINE} h-11 px-4 text-sm lg:text-[13px]`}
                onClick={() => setAskEnd(true)}
              >
                {copy.end} →
              </button>
            ) : (
              <a href={links.sheet} className={`${BTN_OUTLINE} h-11 px-4 text-sm lg:text-[13px]`}>
                <span className="lg:hidden">{copy.sheetShort}</span>
                <span className="hidden lg:inline">{copy.sheetLink}</span> →
              </a>
            )}
          </div>
        </div>
      </header>

      {/* ── the map, with the offline band over it ─────────────────────────── */}
      <div className="relative flex flex-col lg:min-h-0">
        {!online && (
          <div className="bg-foreground text-background flex items-center gap-4 px-4 py-2.5 lg:px-6">
            <WifiOff aria-hidden="true" className="size-6 shrink-0" />
            <p className="font-mono text-base tracking-[0.14em] whitespace-nowrap uppercase lg:text-lg">
              {copy.offline.bandBefore}
              {offlineClock}
            </p>
            <p className="hidden text-sm leading-snug lg:block">{copy.offline.bandAfter}</p>
          </div>
        )}
        <div
          className={`relative ${online ? 'h-[216px]' : 'h-[190px]'} lg:h-auto lg:flex-1 ${askOpen ? 'lg:[&_.maplibregl-ctrl-scale]:hidden' : ''}`}
        >
          {located ? (
            <div className="bg-muted absolute inset-0">
              {/* Two divs, on purpose: MapLibre gives its container
                  `.maplibregl-map { position: relative }`, which beats an
                  `absolute inset-0` on the same node and collapses the map. */}
              <div ref={mapNode} data-map-loading aria-busy="true" className="h-full w-full" />
            </div>
          ) : (
            <div className="bg-muted text-muted-foreground absolute inset-0 grid place-items-center p-6 text-center text-sm">
              <p>
                {copy.map.noCoords}{' '}
                <a className="text-foreground underline" href={links.site}>
                  {copy.toSite}
                </a>
              </p>
            </div>
          )}
          {trafficOffPill}
          {/* Legend, tablet */}
          <div className="bg-card/95 border-border absolute top-3 left-3 z-10 hidden max-w-[280px] rounded-lg border px-3.5 py-3 lg:block">
            <p className="text-muted-foreground font-mono text-[10px] tracking-[0.12em] whitespace-nowrap uppercase">
              {copy.map.legendTitle} · adsb.lol + OGN
            </p>
            <ul className="mt-2 space-y-1 text-[13px]">
              <li className="flex items-center gap-2.5">
                <svg viewBox="0 0 24 24" className="text-info size-5" aria-hidden="true">
                  <path d="M12 2 L20 21 L12 16.5 L4 21 Z" fill="currentColor" />
                </svg>
                {copy.map.legendAdsb}
              </li>
              <li className="flex items-center gap-2.5">
                <svg viewBox="0 0 24 24" className="text-info size-5" aria-hidden="true">
                  <path
                    d="M12 2 L20 21 L12 16.5 L4 21 Z"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinejoin="round"
                  />
                </svg>
                {copy.map.legendOgn}
              </li>
              <li className="flex items-center gap-2.5">
                <span aria-hidden="true" className="bg-warn h-[3px] w-5 rounded" />
                {copy.map.legendZone}
              </li>
              {initial.zones.some((z) => z.applies_at_height === false) && (
                <li className="flex items-center gap-2.5">
                  <span
                    aria-hidden="true"
                    className="border-muted-foreground h-0 w-5 border-t-2 border-dashed"
                  />
                  {copy.map.legendZoneAbove}
                </li>
              )}
              <li className="flex items-center gap-2.5">
                <span
                  aria-hidden="true"
                  className="border-foreground size-5 rounded-full border-2"
                />
                {copy.map.legendPoint}
              </li>
            </ul>
            {trafficNone && (
              <p data-traffic-none className="mt-2 text-[13px] leading-snug font-medium">
                {trafficNone}
              </p>
            )}
            <p className="text-muted-foreground mt-2 text-[13px] leading-snug">
              {/* The API's disclaimer when it served one (it says the decision is
                  the pilot's), next to the traffic it is about; ours otherwise.
                  With the «none visible» line above, its first half is already said. */}
              {live?.disclaimer
                ? trafficNone
                  ? live.disclaimer
                  : `${copy.map.caveatShort}. ${live.disclaimer}`
                : trafficNone
                  ? null
                  : copy.map.caveat}
            </p>
          </div>
          {/* Phone: out-of-frame count and the short caveat */}
          {outOfFrame > 0 && online && (
            <p className="border-info bg-card absolute top-2 left-2 z-10 rounded-md border px-2 py-1 font-mono text-[10px] tracking-[0.12em] uppercase lg:hidden">
              {copy.map.outOfFrameBefore}
              {outOfFrame}
              {outOfFrame === 1 ? copy.map.outOfFrameOne : copy.map.outOfFrameMany}
            </p>
          )}
          <p className="border-border bg-card absolute bottom-2 left-2 z-10 rounded-md border px-2 py-1 font-mono text-[10px] tracking-[0.12em] uppercase lg:hidden">
            {copy.map.caveatShort}
          </p>
          {located && (
            <button
              type="button"
              onClick={() => mapHandle.current?.recenter()}
              aria-label={copy.map.recenter}
              title={copy.map.recenter}
              className={`${BTN_OUTLINE} absolute top-2 right-2 z-10 size-11 lg:top-3 lg:right-3 lg:size-[56px]`}
            >
              <Crosshair aria-hidden="true" className="size-6" />
            </button>
          )}
          {/* The parte (bottom left) and the answer (bottom right), over the map. */}
          {brief && (
            <div className="absolute bottom-4 left-4 z-20 hidden w-[380px] max-w-[calc(100%-2rem)] lg:block">
              {briefFor(false)}
            </div>
          )}
          {askOpen && (
            <div className="absolute right-4 bottom-4 z-20 hidden w-[440px] max-w-[calc(100%-2rem)] lg:block">
              {answerFor(false)}
            </div>
          )}
        </div>
        {preflight.visible && (
          <PreflightVideoBar video={preflight} onMark={videoMark} isDone={videoDone} />
        )}
        {/* The voice bar (tablet): the indicator opens the settings; «Preguntar». */}
        {/* The width decides, not a guess: in a narrow map column (1194 px with the
            studio rail open leaves ~460 px) the two controls stack, each the full
            width, so their words wrap instead of ending in «…»; from 36rem they sit
            side by side again. */}
        <div className="border-border @container hidden shrink-0 border-t px-4 py-3 lg:block">
          <div className="flex flex-col gap-3 @[36rem]:flex-row @[36rem]:items-center">
            <VoiceIndicator
              state={voiceIndicator}
              source={whoSpeaks}
              detail={voiceDetail}
              copy={voiceCopy}
              onOpen={() => setSettingsOpen(true)}
              className="min-w-0 @[36rem]:flex-1"
            />
            <AskButton
              ask={ask}
              copy={voiceCopy}
              className="w-full min-w-0 @[36rem]:w-[280px] @[36rem]:shrink-0"
            />
          </div>
        </div>
        {settingsOpen && (
          <div className="absolute inset-0 z-30 hidden lg:block">{settingsFor(false)}</div>
        )}
      </div>

      {/* ── the column (tablet) ─────────────────────────────────────────────── */}
      <aside
        className={`border-border hidden min-h-0 flex-col border-l lg:flex ${panel === 'tower' ? 'overflow-hidden' : 'overflow-y-auto'}`}
      >
        {shoot.notToday && (
          <p className="border-info text-muted-foreground border-b border-l-4 px-5 py-2 text-sm">
            {copy.notTodayBefore}
            {shoot.notToday}
            {copy.notTodayAfter}
          </p>
        )}
        <section className="border-border border-b px-5 py-2">
          <Numeral
            n="01"
            label={
              running ? (active ? copy.sections.alert : copy.sections.alerts) : copy.sections.before
            }
            right={
              running
                ? active
                  ? active.alert.key === CONNECTION_LOST_KEY
                    ? `${copy.sources.device} · ${clockOf(now)}`
                    : [copy.sources[active.alert.source] ?? active.alert.source, alertAge(active)]
                        .filter(Boolean)
                        .join(' · ')
                  : copy.engineWatching
                : packageBytes !== null
                  ? `${copy.packageLabel} · ${sizeShort(packageBytes, locale)}`
                  : null
            }
          />
          <div className="mt-1.5">{firstBlock('tablet')}</div>
          {endConfirm && <div className="mt-3">{endConfirm}</div>}
          {notice && running && <p className="text-destructive mt-2 text-sm">{notice}</p>}
        </section>

        {/* The tower (#372): under the alert that commands the screen — a call received
            is ALWAYS on top, whatever the column shows. */}
        {panel === 'tower' ? (
          <section className="flex min-h-0 flex-1 flex-col px-5 py-3">
            {tower.active ? (
              <TowerPanel tower={tower} copy={towerCopy} locale={locale} now={now} muted={muted} />
            ) : (
              <div className="space-y-3">
                <p className="text-base">{towerCopy.closed}</p>
                <div className="border-info border-l-4 pl-3 text-[13px] leading-snug">
                  <p className="font-medium">{towerCopy.radio}</p>
                  <p className="text-muted-foreground">{towerCopy.appOpen}</p>
                </div>
              </div>
            )}
          </section>
        ) : (
          <>
            <section className="border-border border-b px-5 py-2">
              <Numeral
                n="02"
                label={copy.sections.wind}
                right={
                  wind?.available
                    ? online
                      ? [copy.sources.open_meteo, ago(liveAge(wind.age_s))]
                          .filter(Boolean)
                          .join(' · ')
                      : `${copy.wind.stored} ${clockOf(liveAt)}`
                    : null
                }
              />
              {wind?.available && wind.now ? (
                <>
                  <div className="mt-1 grid grid-cols-3 gap-3">
                    {(
                      [
                        [copy.wind.mean, wind.now.wind_ms],
                        [copy.wind.gusts, wind.now.gusts_ms],
                        [
                          wind.aloft_height_m
                            ? `${copy.wind.aloftBefore}${wind.aloft_height_m}${copy.wind.aloftAfter}`
                            : copy.wind.aloftBefore.trim(),
                          wind.now.wind_aloft_ms,
                        ],
                      ] as const
                    ).map(([label, value]) => (
                      <div key={label}>
                        <p className="text-muted-foreground font-mono text-xs tracking-[0.16em] uppercase">
                          {label}
                        </p>
                        <p className="mt-0.5 font-mono text-[34px] leading-none font-medium tabular-nums">
                          {windFigure(value, locale)}
                          {windUnit}
                        </p>
                      </div>
                    ))}
                  </div>
                  <div
                    className="relative mt-3 h-3 rounded-full border border-control-border bg-muted"
                    aria-hidden="true"
                  >
                    {bar.valueAt !== null && (
                      <span
                        className="bg-foreground absolute inset-y-0 left-0 rounded-full"
                        style={{ width: `${bar.valueAt * 100}%` }}
                      />
                    )}
                    {bar.limitAt !== null && (
                      <span
                        className="bg-foreground absolute -top-2 -bottom-2 w-[3px]"
                        style={{ left: `${bar.limitAt * 100}%` }}
                      />
                    )}
                  </div>
                  <div className="mt-2 flex items-baseline justify-between gap-3 font-mono text-xs tracking-[0.16em] uppercase">
                    <p>
                      {windLimit !== null
                        ? `${wind.own_limit ? copy.wind.limitOwn : copy.wind.limitGeneric} · ${windFigure(windLimit, locale)}`
                        : copy.wind.noLimit}
                    </p>
                    <p className="text-muted-foreground">
                      {copy.wind.nextHour}{' '}
                      {windFigure(
                        wind.next_hour?.gusts_ms ?? wind.next_hour?.wind_ms ?? null,
                        locale,
                      )}
                    </p>
                  </div>
                </>
              ) : (
                <p className="text-muted-foreground mt-2 text-sm">{copy.wind.unavailable}</p>
              )}
            </section>

            <div className="border-border grid grid-cols-2 border-b">
              <section className="border-border border-r px-5 py-2">
                <Numeral n="03" label={copy.sections.light} />
                {lightInfo?.available ? (
                  <>
                    {/* The source rides on this line: in a half-width cell the kicker
                    has no room for it on the right. */}
                    <p className="text-muted-foreground mt-2 font-mono text-[11px] tracking-[0.1em] uppercase">
                      {sunsetIn
                        ? copy.light.sunsetIn
                        : lightInfo.after_civil_dusk
                          ? copy.light.afterDusk
                          : copy.light.sunsetPassed}{' '}
                      · {copy.light.source}
                    </p>
                    {sunsetIn && (
                      <p className="font-mono text-[26px] leading-tight font-medium tabular-nums">
                        {countdownText(sunsetIn, units)}
                      </p>
                    )}
                    <dl className="mt-1 space-y-0">
                      {lightRows.map(([label, value]) => (
                        <div key={label} className="flex items-baseline justify-between gap-2">
                          <dt className="text-muted-foreground font-mono text-xs tracking-[0.14em] uppercase">
                            {label}
                          </dt>
                          <dd className="font-mono text-[15px] leading-snug tabular-nums">
                            {value ?? '—'}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  </>
                ) : (
                  <p className="text-muted-foreground mt-2 text-sm">{copy.light.unavailable}</p>
                )}
              </section>
              <section className="px-5 py-2">
                <Numeral n="04" label={copy.sections.frequencies} />
                {aerodrome ? (
                  <>
                    <p className="mt-1.5 text-sm">
                      {[
                        aerodrome.icao,
                        aerodrome.city ?? aerodrome.name,
                        `${aerodrome.distance_km.toFixed(0)} km`,
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                    </p>
                    <dl className="mt-0.5 space-y-0">
                      {freqRows.map(([label, f]) =>
                        f ? (
                          <div key={label} className="flex items-baseline justify-between gap-2">
                            <dt className="text-muted-foreground font-mono text-xs tracking-[0.14em] uppercase">
                              {label}
                            </dt>
                            {/* The DOT stays: see `liveFrequency`. */}
                            <dd className="font-mono text-[15px] leading-snug tabular-nums">
                              {liveFrequency(f.value)}
                            </dd>
                          </div>
                        ) : null,
                      )}
                      {volmet && (
                        <div className="flex items-baseline justify-between gap-2">
                          <dt className="text-muted-foreground font-mono text-xs tracking-[0.14em] uppercase">
                            {copy.frequencies.volmet}
                          </dt>
                          <dd className="font-mono text-[15px] leading-snug tabular-nums">
                            {liveFrequency(volmet.value)}
                          </dd>
                        </div>
                      )}
                    </dl>
                  </>
                ) : (
                  <p className="text-muted-foreground mt-2 text-sm">{copy.frequencies.none}</p>
                )}
                <p className="mt-1 font-mono text-[10px] tracking-[0.04em] whitespace-nowrap uppercase">
                  {copy.frequencies.provenance}
                </p>
              </section>
            </div>

            <section className="border-border border-b px-5 py-2">
              <Numeral
                n="05"
                label={copy.sections.checklist}
                right={
                  checklist
                    ? `${copy.checklist.doneBefore}${phaseTicked}${copy.checklist.doneMiddle}${phaseItems.length}${copy.checklist.doneAfter}`
                    : null
                }
              />
              {checklist && checklist.total > 0 ? (
                <>
                  <div
                    role="tablist"
                    className="border-control-border mt-2 flex overflow-hidden rounded-lg border"
                  >
                    {[...PHASES, ...(others?.items.length ? (['other'] as LivePhase[]) : [])].map(
                      (p) => (
                        <button
                          key={p}
                          type="button"
                          role="tab"
                          aria-selected={p === currentPhase}
                          onClick={() => setPhase(p)}
                          className={`flex-1 px-1.5 py-1.5 font-mono text-[11px] tracking-[0.1em] uppercase ${p === currentPhase ? 'bg-foreground text-background' : 'bg-muted text-foreground'}`}
                        >
                          {copy.checklist.phases[p]}
                        </button>
                      ),
                    )}
                  </div>
                  {/* The scan sits BESIDE the step, not under it: the command post is a
                      fixed screen at 1194×834 and a row more makes it scroll. */}
                  <div className="flex items-center gap-3">
                    <div className="min-w-0 flex-1">
                      <ChecklistStep
                        item={nextItem}
                        phaseEmpty={phaseItems.length === 0}
                        nextPhase={nextPhase ? copy.checklist.phases[nextPhase] : null}
                        copy={copy}
                        onTick={tickItem}
                      />
                    </div>
                    {scanButton('mt-1.5 h-11 shrink-0 gap-2 px-3 text-xs', true)}
                  </div>
                </>
              ) : (
                <p className="text-muted-foreground mt-2 text-sm">
                  {copy.checklist.none}{' '}
                  <a className="text-foreground underline" href={links.checklists}>
                    {copy.checklist.open}
                  </a>
                </p>
              )}
              {notice && !running && checklist && (
                <p className="text-destructive mt-2 text-sm">{notice}</p>
              )}
            </section>

            <section className="border-border border-b px-5 py-2">
              <Numeral
                n="06"
                label={copy.sections.data}
                right={deviceLine.toUpperCase()}
                strong={!online}
              />
              <div className="mt-1.5 grid grid-cols-3 gap-x-4 gap-y-0.5 font-mono text-xs tracking-[0.14em] uppercase">
                {dataCell(copy.data.traffic, trafficCell)}
                {dataCell(copy.data.weather, ageOf('weather'))}
                {dataCell(
                  copy.data.notam,
                  online
                    ? ageOf('notam')
                    : (ageShort(liveAge(sourceAge('notam')?.age_s), units)?.toUpperCase() ?? null),
                )}
                {dataCell(copy.data.kp, kpCell)}
                {dataCell(copy.data.light, copy.data.local.toUpperCase())}
                {dataCell(copy.data.map, copy.data.browserCache.toUpperCase())}
              </div>
              {wake === 'unavailable' && (
                <p className="text-muted-foreground mt-2 text-xs">{copy.wake.unavailable}</p>
              )}
              {!voiceOk && (
                <p className="text-muted-foreground mt-1 text-xs">{copy.voice.unavailable}</p>
              )}
            </section>
          </>
        )}
      </aside>

      {/* ── the phone ──────────────────────────────────────────────────────── */}
      <div className="flex flex-1 flex-col lg:hidden">
        <div className="space-y-2.5 px-4 pt-3 pb-4">
          {shoot.notToday && (
            <p className="border-info text-muted-foreground border-l-4 pl-3 text-sm">
              {copy.notTodayBefore}
              {shoot.notToday}
              {copy.notTodayAfter}
            </p>
          )}
          {askOpen ? answerFor(true) : briefFor(true)}
          {firstBlock('phone')}
          {running && (
            <button
              type="button"
              className={`${BTN_OUTLINE} h-14 w-full justify-between px-4 text-sm`}
              onClick={() => setTowerOpen(true)}
              aria-haspopup="dialog"
            >
              <span className="flex items-center gap-2">
                <RadioTower aria-hidden="true" className="size-5" />
                {towerCopy.open}
              </span>
              <span className="text-muted-foreground text-xs tracking-[0.1em]">
                {[
                  tower.unread > 0
                    ? `${tower.unread}${tower.unread === 1 ? towerCopy.unreadOne : towerCopy.unreadMany}`
                    : null,
                  towerCopy.connection[tower.connection],
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </span>
            </button>
          )}
          {!running && !ended && packageBytes !== null && (
            <p className="text-muted-foreground font-mono text-[11px] tracking-[0.14em] uppercase">
              {copy.packageLabel} · {sizeShort(packageBytes, locale)}
            </p>
          )}
          {endConfirm}
          {notice && <p className="text-destructive text-sm">{notice}</p>}
          <div className="grid grid-cols-2 gap-2.5">
            <Tile
              top={`${copy.sections.wind} · ${online ? copy.wind.gusts : copy.wind.stored}`}
              big={windFigure(gusts, locale)}
              unit={copy.wind.unit}
              bottom={
                windLimit !== null
                  ? `${copy.wind.limitShort} ${windFigure(windLimit, locale)}`
                  : copy.wind.noLimit
              }
            />
            <Tile
              top={`${copy.sections.light} · ${copy.light.sunsetIn}`}
              big={
                sunsetIn ? countdownText(sunsetIn, { hours: units.hours, minutes: '' }).trim() : '—'
              }
              bottom={`${copy.light.civilDuskShort} ${lightInfo?.civil_dusk?.clock ?? '—'}`}
            />
            <Tile
              top={`${aerodrome?.icao ?? copy.sections.frequencies} · ${twr?.service ?? 'TWR'}`}
              big={twr ? liveFrequency(twr.value) : '—'}
              unit={twr ? copy.frequencies.unit : undefined}
              bottom={copy.frequencies.verifyShort}
              strongBottom
            />
            <Tile
              top={`${copy.sections.checklist} · ${copy.checklist.phases[currentPhase]}`}
              big={`${phaseTicked}/${phaseItems.length}`}
              bottom={nextItem ? nextItem.label : copy.checklist.phaseDone}
            />
          </div>
          {trafficNone && (
            <p
              data-traffic-none
              className="border-info border-l-4 pl-3 text-sm leading-snug lg:hidden"
            >
              {trafficNone}
            </p>
          )}
          {checklist && checklist.total > 0 && (running || nextItem) && (
            <ChecklistStep
              item={nextItem}
              phaseEmpty={phaseItems.length === 0}
              nextPhase={nextPhase ? copy.checklist.phases[nextPhase] : null}
              copy={copy}
              onTick={tickItem}
            />
          )}
          {scanButton('h-12 w-full gap-2 text-sm')}
          {preflight.visible && (
            <PreflightVideoCard video={preflight} onMark={videoMark} isDone={videoDone} />
          )}
          <p className="text-muted-foreground font-mono text-[11px] tracking-[0.14em] uppercase">
            {online
              ? [
                  `${copy.data.traffic} ${trafficCell ?? '—'}`,
                  `${copy.data.weather} ${ageOf('weather') ?? '—'}`,
                  `${copy.data.notam} ${ageOf('notam') ?? '—'}`,
                ].join(' · ')
              : [
                  copy.data.offline,
                  copy.offline.shortSummary,
                  `${copy.data.weather} ${ageShort(liveAge(sourceAge('weather')?.age_s), units) ?? '—'}`,
                ].join(' · ')}
          </p>
          {wake === 'unavailable' && (
            <p className="text-muted-foreground text-xs">{copy.wake.unavailable}</p>
          )}
          {!voiceOk && <p className="text-muted-foreground text-xs">{copy.voice.unavailable}</p>}
        </div>
        <div className="border-border bg-background sticky bottom-0 mt-auto space-y-3 border-t px-4 pt-3 pb-6">
          {running ? (
            <>
              {/* The voice bar: the indicator opens the settings; mute beside it. */}
              <div className="flex gap-3">
                <VoiceIndicator
                  state={voiceIndicator}
                  source={whoSpeaks}
                  detail={voiceDetail}
                  copy={voiceCopy}
                  phone
                  onOpen={() => setSettingsOpen(true)}
                  className="flex-1"
                />
                <button
                  type="button"
                  className={`${BTN_OUTLINE} min-h-14 w-[104px] shrink-0 text-xs`}
                  onClick={toggleMute}
                  aria-pressed={muted}
                >
                  {muted ? copy.unmuteShort : copy.muteShort}
                </button>
              </div>
              {/* The action bar: «Preguntar» full width; held, it takes the row. */}
              <div className="flex gap-3">
                <AskButton ask={ask} copy={voiceCopy} className="min-w-0 flex-1" />
                {ask.phase !== 'listening' && (
                  <button
                    type="button"
                    className={`${BTN_OUTLINE} h-16 w-[104px] shrink-0 text-xs`}
                    onClick={repeat}
                    title={copy.voice.ask}
                  >
                    {voiceCopy.ask.repeat}
                  </button>
                )}
              </div>
            </>
          ) : (
            <>
              <AskButton ask={ask} copy={voiceCopy} />
              <button
                type="button"
                className={`${BTN_PRIMARY} h-14 w-full text-base`}
                onClick={start}
                disabled={busy || !located}
              >
                {busy ? copy.starting : copy.start}
              </button>
            </>
          )}
        </div>
        {settingsOpen && (
          <div className="fixed inset-0 z-50 flex flex-col bg-black/30 pt-12 lg:hidden">
            <div className="mt-auto max-h-full min-h-0 overflow-y-auto">{settingsFor(true)}</div>
          </div>
        )}
        {towerOpen && (
          <div
            role="dialog"
            aria-modal="true"
            aria-label={towerCopy.title}
            className="bg-background fixed inset-0 z-50 flex flex-col lg:hidden"
          >
            <div className="border-border flex items-center justify-between gap-3 border-b px-4 py-2.5">
              <p className="font-display flex items-center gap-2 text-lg font-semibold">
                <RadioTower aria-hidden="true" className="size-5" />
                {towerCopy.title}
              </p>
              <button
                type="button"
                className={`${BTN_OUTLINE} size-11`}
                onClick={() => setTowerOpen(false)}
                aria-label={towerCopy.close}
              >
                <X aria-hidden="true" className="size-5" />
              </button>
            </div>
            <div className="flex min-h-0 flex-1 flex-col px-4 py-3">
              {tower.active ? (
                <TowerPanel
                  tower={tower}
                  copy={towerCopy}
                  locale={locale}
                  now={now}
                  muted={muted}
                  phone
                />
              ) : (
                <p className="text-base">{towerCopy.closed}</p>
              )}
            </div>
          </div>
        )}
      </div>
      {scanOpen && (
        <KitScanner
          lines={kitLines}
          copy={copy}
          online={online}
          onTick={tickItem}
          lookup={lookupPiece}
          onClose={() => setScanOpen(false)}
          fixture={fixture?.scan ?? null}
        />
      )}
    </div>
  );
}

function ChecklistStep({
  item,
  phaseEmpty,
  nextPhase,
  copy,
  onTick,
}: {
  item: LiveChecklistItem | null;
  phaseEmpty: boolean;
  nextPhase: string | null;
  copy: LiveMessages;
  onTick: (item: LiveChecklistItem) => void;
}) {
  if (phaseEmpty)
    return <p className="text-muted-foreground mt-3 text-sm">{copy.checklist.phaseEmpty}</p>;
  if (!item) {
    return (
      <p className="mt-1.5 flex items-center gap-3 text-base">
        <span
          aria-hidden="true"
          className="bg-ok text-background grid size-11 place-items-center rounded-lg"
        >
          <Check className="size-6" />
        </span>
        {copy.checklist.phaseDone} ·{' '}
        {nextPhase
          ? `${copy.checklist.nextPhaseBefore}${nextPhase.toLowerCase()}`
          : copy.checklist.lastPhase}
      </p>
    );
  }
  return (
    <label className="text-foreground mt-1.5 flex cursor-pointer items-center gap-3 font-sans text-base tracking-normal normal-case lg:text-lg">
      <input
        type="checkbox"
        className="border-control-border accent-ok size-11 shrink-0 rounded-lg"
        checked={false}
        onChange={() => onTick(item)}
        aria-label={`${copy.checklist.tickLabel}: ${item.label}`}
      />
      <span>{item.label}</span>
    </label>
  );
}

function Tile({
  top,
  big,
  unit,
  bottom,
  strongBottom,
}: {
  top: string;
  big: string;
  unit?: string;
  bottom: string;
  strongBottom?: boolean;
}) {
  const body = (
    <>
      <p className="text-muted-foreground font-mono text-[11px] leading-snug tracking-[0.08em] break-words uppercase">
        {top}
      </p>
      <p className="mt-1 font-mono text-[28px] leading-none font-medium tabular-nums">
        {big}
        {unit && <span className="text-muted-foreground ml-1 text-xs">{unit}</span>}
      </p>
      <p
        className={`mt-1.5 font-mono text-[10px] leading-snug tracking-[0.1em] break-words uppercase ${strongBottom ? 'text-foreground' : 'text-muted-foreground'}`}
      >
        {bottom}
      </p>
    </>
  );
  return <div className="border-border bg-card rounded-xl border p-3">{body}</div>;
}
