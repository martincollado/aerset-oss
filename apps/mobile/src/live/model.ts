// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import { type ChannelMessage, CONNECTION_LOST_KEY, crewAlertsOf, type PackedZone } from './core';

/**
 * «Rodando» (#341) on the phone: the WIRE, and the small arithmetic the screen does
 * over it. Pure, so `model.test.ts` pins it without rendering anything.
 *
 * Every type is the generated client's (`src/api/schema.ts`), never retyped: the
 * guard `apps/api/tests/test_mobile_openapi_client.py` crosses the operations of
 * `operations.ts` against the live contract, so a renamed field is a red test in
 * the `python` job rather than a blank tile in a field.
 */
type Schemas = components['schemas'];

export type ShootLive = Schemas['ShootLiveOut'];
export type LiveAlert = Schemas['LiveAlertOut'];
export type LiveTraffic = Schemas['ShootTrafficOut'];
export type TrafficAircraft = Schemas['aerset_api__routes__traffic__AircraftOut'];
export type LiveChecklist = Schemas['LiveChecklistOut'];
export type LiveChecklistItem = Schemas['LiveChecklistItemOut'];
export type ShootSession = Schemas['ShootSessionOut'];
export type SessionEventIn = Schemas['SessionEventIn'];
export type VoiceStatus = Schemas['VoiceStatusOut'];
export type VoicePreferences = Schemas['VoicePreferencesOut'];
export type VoiceAnswer = Schemas['AskOut'];
export type AirspaceLookup = Schemas['AirspaceLookup'];
export type ScannedPiece = Schemas['ScannedEquipmentOut'];

// ---- the tower (#372) ---------------------------------------------------------------
export type TowerMessage = Schemas['SessionMessageOut'];
export type TowerChannel = Schemas['ChannelOut'];
export type TowerPresence = Schemas['PresenceOut'];
/**
 * A transcript that finished (`TranscriptOut` in `routes/live_channel.py`). It travels
 * inside the live socket's `tower` push (ADR-059), which OpenAPI cannot type, so it is
 * written here field for field.
 */
export type TowerTranscript = {
  id: string;
  transcript_status: string;
  transcript?: string | null;
};
export type TowerMessageIn = Schemas['aerset_api__routes__live_channel__MessageIn'];
/** The seven calls of the grid, in the order the grid draws them (`ChannelOut.alert_types`). */
export const CREW_CALLS = [
  'stop',
  'land',
  'hold',
  'traffic',
  'people',
  'battery',
  'custom',
] as const;
export type CrewCallType = (typeof CREW_CALLS)[number];
/** The eight winds a traffic call names (`ChannelOut.sectors`), clockwise from north. */
export const SECTORS = ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'] as const;
export type Sector = (typeof SECTORS)[number];
/** The calls that ask the hand on the sticks to act NOW: an `Error` haptic, not a `Warning`. */
export const URGENT_CALLS: ReadonlySet<string> = new Set(['stop', 'land']);

/** Who sent a crew call, for the alert card's source line («TORRE · Ana · Observadora · 17:42»). */
export type CrewCall = {
  messageId: string;
  alertType: string | null;
  senderName: string | null;
  crewRole: string;
  createdAt: string;
};

/**
 * An alert as the SCREEN queues it: the API's `LiveAlertOut`, or a crew call shaped
 * like one with its sender beside it. The queue, the voice and the card read the
 * same fields for both; only the card looks at `crew`.
 */
export type ScreenAlert = LiveAlert & { crew?: CrewCall };

/** The phases the column shows as tabs, in the order a flight goes through them. */
export type LivePhase = 'before_takeoff' | 'in_flight' | 'after_landing' | 'other';
export const FLIGHT_PHASES: readonly LivePhase[] = ['before_takeoff', 'in_flight', 'after_landing'];

/** What every queued offline event looks like in the package. */
export type PendingEvent = { session: string; event: SessionEventIn };

/**
 * The alert types that CUT a «Preguntar» answer. The rest wait for the answer to
 * end — the web's rule (`RodandoScreen.tsx::CRITICAL_WHILE_ASKING`), plus a crew call
 * (#372): a person on the field calling «para» does not wait for an answer to end.
 */
export const CRITICAL_TYPES: ReadonlySet<string> = new Set(['crew', 'traffic', 'wind', 'data']);

/** Traffic and wind are what the hand on the sticks has to FEEL even with the voice muted. */
export function buzzes(alert: Pick<LiveAlert, 'type' | 'severity'>): boolean {
  return alert.type === 'traffic' || (alert.type === 'wind' && alert.severity !== 'advisory');
}

/**
 * The phase the column opens on: the first of the flight's three that still has
 * something to do, or the one the pilot chose. Before the session the pre-flight.
 */
export function currentPhase(
  checklist: LiveChecklist | null,
  running: boolean,
  chosen: LivePhase | null,
): LivePhase {
  if (chosen) return chosen;
  if (!running) return 'before_takeoff';
  const phases = checklist?.phases ?? [];
  return (
    FLIGHT_PHASES.find((p) =>
      phases.find((x) => x.phase === p)?.items.some((i) => i.state === 'TODO'),
    ) ?? 'after_landing'
  );
}

export type PhaseView = {
  items: LiveChecklistItem[];
  ticked: number;
  next: LiveChecklistItem | null;
  /** The phase that follows this one in a flight, or null after landing. */
  following: LivePhase | null;
};

export function phaseView(checklist: LiveChecklist | null, phase: LivePhase): PhaseView {
  const items = checklist?.phases.find((p) => p.phase === phase)?.items ?? [];
  const at = FLIGHT_PHASES.indexOf(phase);
  return {
    items,
    ticked: items.filter((i) => i.state === 'DONE').length,
    next: items.find((i) => i.state === 'TODO') ?? null,
    following: at >= 0 ? (FLIGHT_PHASES[at + 1] ?? null) : null,
  };
}

/** The tabs to draw: the flight's three, plus «Otras» only when it holds something. */
export function phaseTabs(checklist: LiveChecklist | null): LivePhase[] {
  const other = checklist?.phases.find((p) => p.phase === 'other');
  return other?.items.length ? [...FLIGHT_PHASES, 'other'] : [...FLIGHT_PHASES];
}

/** One line marked, everywhere it is counted: the phase's `ticked` moves with it. */
export function withMark(
  checklist: LiveChecklist | null,
  itemId: string,
  state: LiveChecklistItem['state'],
): LiveChecklist | null {
  if (!checklist) return checklist;
  return {
    ...checklist,
    phases: checklist.phases.map((p) => {
      const items = p.items.map((i) => (i.id === itemId ? { ...i, state } : i));
      return { ...p, items, ticked: items.filter((i) => i.state === 'DONE').length };
    }),
  };
}

export type FrequencyRow = { label: string; value: string };

export type FrequencyView = {
  /** «LEXJ · Santander · 6 km». */
  aerodrome: string | null;
  icao: string | null;
  /** The tower, or what stands for one (AFIS, CTAF, the first published). */
  tower: { service: string; value: string } | null;
  rows: FrequencyRow[];
};

/** The nearest aerodrome's TWR/ATIS/APP and the VOLMET, as the column prints them. */
export function frequencyView(live: ShootLive | null): FrequencyView {
  const aerodrome = live?.frequencies?.aerodromes[0] ?? null;
  const pick = (service: string) =>
    aerodrome?.frequencies.find((f) => f.service === service) ?? null;
  const tower = pick('TWR') ?? pick('AFIS') ?? pick('CTAF') ?? aerodrome?.frequencies[0] ?? null;
  const rows: FrequencyRow[] = [];
  if (tower) rows.push({ label: tower.service, value: tower.value });
  for (const service of ['ATIS', 'APP']) {
    const f = pick(service);
    if (f) rows.push({ label: service, value: f.value });
  }
  const volmet = live?.frequencies?.volmet?.nearest ?? null;
  if (volmet) rows.push({ label: 'VOLMET', value: volmet.value });
  return {
    aerodrome: aerodrome
      ? [aerodrome.icao, aerodrome.city ?? aerodrome.name, `${aerodrome.distance_km.toFixed(0)} km`]
          .filter(Boolean)
          .join(' · ')
      : null,
    icao: aerodrome?.icao ?? null,
    tower: tower ? { service: tower.service, value: tower.value } : null,
    rows,
  };
}

/**
 * The alert the CLIENT raises when the API stops answering — with the sentence the
 * API served ahead of time (`client_alerts`) when there is one, so the card and the
 * voice say the server's words; ours otherwise.
 */
export function connectionAlert(live: ShootLive | null, fallbackMessage: string): LiveAlert {
  return (
    live?.client_alerts.find((a) => a.key === CONNECTION_LOST_KEY) ?? {
      key: CONNECTION_LOST_KEY,
      type: 'data',
      priority: 6,
      severity: 'caution',
      source: 'device',
      message: fallbackMessage,
      reason: 'live.data.connection_lost',
      facts: {},
    }
  );
}

/** The aircraft the traffic alert is about: the one at its distance and bearing. */
export function alertedAircraft(
  traffic: LiveTraffic | null,
  alert: LiveAlert | null,
): TrafficAircraft | null {
  if (!traffic || !alert || alert.type !== 'traffic') return null;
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

/** How many aircraft fall outside a frame of `radiusKm` around the point. */
export function outsideFrame(traffic: LiveTraffic | null, radiusKm: number): number {
  return traffic?.aircraft.filter((a) => a.distance_km > radiusKm).length ?? 0;
}

/** The zones of `/v1/geo/airspace?geometry=true`, in the package's shape. */
export function packedZones(lookup: AirspaceLookup | null): PackedZone[] {
  if (!lookup?.zones) return [];
  return lookup.zones
    .filter((z) => (z.rings ?? []).length > 0)
    .map((z) => ({
      name: z.name,
      identifier: z.identifier,
      kind: z.kind,
      lower: z.lower,
      lower_reference: z.lower_reference,
      upper: z.upper,
      upper_reference: z.upper_reference,
      applies_at_height: z.applies_at_height ?? null,
      rings: z.rings ?? [],
    }));
}

const EARTH_RADIUS_KM = 6371.0088;

/**
 * A ring of `km` around a point, as a closed GeoJSON polygon ring `[lon, lat]`.
 * Spherical arithmetic, 64 sides: at 5 km the error against the ellipsoid is metres,
 * and the ring is a reading aid, never a boundary anybody is judged against.
 */
export function ringAround(lat: number, lon: number, km: number, sides = 64): number[][] {
  const phi1 = (lat * Math.PI) / 180;
  const lambda1 = (lon * Math.PI) / 180;
  const delta = km / EARTH_RADIUS_KM;
  const ring: number[][] = [];
  for (let i = 0; i <= sides; i++) {
    const theta = (2 * Math.PI * i) / sides;
    const phi2 = Math.asin(
      Math.sin(phi1) * Math.cos(delta) + Math.cos(phi1) * Math.sin(delta) * Math.cos(theta),
    );
    const lambda2 =
      lambda1 +
      Math.atan2(
        Math.sin(theta) * Math.sin(delta) * Math.cos(phi1),
        Math.cos(delta) - Math.sin(phi1) * Math.sin(phi2),
      );
    ring.push([(lambda2 * 180) / Math.PI, (phi2 * 180) / Math.PI]);
  }
  return ring;
}

/**
 * A plain sentence out of an assistant answer that may arrive with Markdown — the
 * phone prints TEXT and reads it aloud, and a voice saying «asterisco asterisco» is
 * worse than no voice. Bold, italics, headings, list bullets, inline code and links
 * are reduced to their words; line breaks between paragraphs are kept.
 */
export function plainAnswer(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, '')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/^[ \t]{0,3}#{1,6}[ \t]+/gm, '')
    .replace(/^[ \t]*[-*+][ \t]+/gm, '· ')
    .replace(/(\*\*|__)(.+?)\1/g, '$2')
    .replace(/(^|[^\w*])[*_]([^*_\n]+)[*_](?=[^\w*]|$)/g, '$1$2')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

/** The seconds an answer from a source has aged since the screen received it. */
export function agedBy(servedAgeS: number | null | undefined, receivedAt: number, now: number) {
  if (servedAgeS === null || servedAgeS === undefined) return null;
  return servedAgeS + Math.max(0, Math.round((now - receivedAt) / 1000));
}

/**
 * Other people's crew calls still on top of the queue, shaped as alerts
 * (`packages/live-core/crew.ts::crewAlertsOf` decides which and for how long).
 * The facts travel WHOLE — the system voice composes a custom call from its text —
 * and `voice.ts::voiceFacts` strips them to role and sector before `/speak`.
 */
export function crewQueue(
  messages: readonly TowerMessage[],
  now: number,
  arrivedAt: Readonly<Record<string, number>> = {},
): ScreenAlert[] {
  const byId = new Map(messages.map((m) => [m.id, m]));
  return crewAlertsOf(messages as readonly ChannelMessage[], now, arrivedAt).map((a) => {
    const m = byId.get(a.messageId);
    return {
      key: a.key,
      type: a.type,
      priority: a.priority,
      severity: a.severity,
      source: a.source,
      reason: a.reason ?? '',
      facts: a.facts as LiveAlert['facts'],
      message: a.message,
      crew: {
        messageId: a.messageId,
        alertType: m?.alert_type ?? null,
        senderName: m?.sender_name ?? null,
        crewRole: m?.crew_role ?? 'crew',
        createdAt: m?.created_at ?? new Date(now).toISOString(),
      },
    };
  });
}

// ---- the live socket (ADR-059) ----------------------------------------------------------
//
// The frames of `WS /v1/live/socket` (`routes/live_socket.py`). A WebSocket has no
// response model, so OpenAPI does not carry them: they are composed here from the
// generated shapes they nest, and `test_live_socket_vocabulary.py` crosses the names
// written by hand (`LiveWatcher`, the push envelopes) with the server's models.

/** Somebody with «Rodando» open on this shoot (`WatcherOut`). */
export type LiveWatcher = {
  user_name: string | null;
  device: 'web' | 'phone' | 'tablet' | string;
  crew_role: string;
  /** The same person as the reader (this device or another). */
  me: boolean;
  /** This very socket. */
  this_device: boolean;
  visible: boolean;
  since: string;
};

export type SocketSessionPush = {
  type: 'session';
  session: ShootSession | null;
  /** The session that has just ended, with its proposal, or `null`. */
  ended: ShootSession | null;
};

export type SocketChecklistPush = { type: 'checklist'; checklist: LiveChecklist };

/** The tower's news since the last push, or a page (`TowerPushOut`). */
export type SocketTowerPush = {
  type: 'tower';
  /** The OPEN session the tower follows; `null` = no session. */
  session_id: string | null;
  open: boolean;
  /** `true`: arrived while connected (play, buzz); `false`: history. */
  live: boolean;
  messages: TowerMessage[];
  transcripts: TowerTranscript[];
  presence: TowerPresence[];
  /** Only on a page; `null` on news. */
  transcribes: boolean | null;
  transcription_reason: string | null;
};

export type SocketVideosPush = {
  type: 'videos';
  session_id: string | null;
  videos: Schemas['PreflightVideoOut'][];
};

/** A `/live` or `/traffic` answer the shoot's feeder stored (`FeedPushOut`). */
export type SocketFeedPush = {
  type: 'live' | 'traffic';
  body: ShootLive | LiveTraffic;
  generated_at: string;
};

export type SocketPresencePush = { type: 'presence'; watchers: LiveWatcher[] };

/** The first frame of every connection: the WHOLE state (`HelloOut`). */
export type SocketHello = {
  type: 'hello';
  protocol: string;
  connection_id: string;
  shoot_id: string;
  server_time: string;
  heartbeat_s: number;
  session: ShootSession | null;
  ended: ShootSession | null;
  checklist: LiveChecklist;
  tower: SocketTowerPush;
  videos: SocketVideosPush;
  live: SocketFeedPush | null;
  traffic: SocketFeedPush | null;
  watchers: LiveWatcher[];
};
