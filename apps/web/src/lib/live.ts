// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#341): the wire of the live view, and the one place the browser asks it.
 *
 * ## Why these types are here and not in `api.ts`
 *
 * `api.ts` opens with `astro:env/server`, so a browser island cannot import it,
 * and the live view is an island that polls. Its reader therefore lives beside it,
 * the way `replay/types.ts` and `occurrences/model.ts` do. Everything here is a
 * mirror of `apps/api/src/aerset_api/routes/live.py` (wave B, the backend lane):
 * `ShootLiveOut`, `LiveChecklistOut`, `ShootSessionOut`… — **when that lane lands,
 * these interfaces get their pairs in `test_wire_field_names.py`** (a `WEB_LIVE`
 * reader path, like `WEB_REPLAY`). Until then the names are the ones read off the
 * backend branch on 2026-10-01, and this module is the ONLY file that spells them,
 * so a rename there is a rename here and nowhere else.
 *
 * It imports TYPES only (erased at build), which is the rule `packages/numbers`
 * follows: the island takes it without pulling the server client in.
 *
 * ## The doors
 *
 * The browser holds no bearer, so every call goes to OUR route `/studio/api/rodando`
 * (see `pages/studio/api/rodando.ts`), which reads the session and asks the API. The
 * traffic keeps its own door, `/studio/api/trafico`.
 *
 * Since ADR-059 those calls are the FALLBACK and the actions: what changes arrives on
 * the live WebSocket (`components/live/useLiveSocket.ts`), opened on the API's own
 * host with a one-minute ticket the same route signs; the frames are typed at the
 * bottom of this file (`Socket*`), mirrors of `routes/live_socket.py`.
 */

import type { LiveAlert, LiveAlertFacts, PlanetaryKp, ShootTraffic, VolmetLookup } from '@/lib/api';
import type { SocketVideosPush } from '@/lib/preflight-video';
import type { SocketTowerPush } from '@/lib/tower';

// --- GET /v1/shoots/{id}/live -------------------------------------------------------

export interface LiveHour {
  time: string;
  hour: string;
  wind_ms: number | null;
  gusts_ms: number | null;
  wind_aloft_ms: number | null;
  /** The hour's worst verdict — never painted as «go». */
  worst: string | null;
  factors: string[];
  stop_factors: string[];
}

export interface LiveWind {
  available: boolean;
  /** `no_coordinates` | `outside_spain` | `rate_limited` | `upstream_unavailable` | `no_hour`. */
  reason: string | null;
  stale: boolean;
  fetched_at: string | null;
  age_s: number | null;
  aircraft: string | null;
  own_limit: boolean;
  wind_limit_ms: number | null;
  gust_limit_ms: number | null;
  aloft_height_m: number | null;
  now: LiveHour | null;
  next_hour: LiveHour | null;
  source: string;
  attribution: string;
}

export interface LightMoment {
  at: string;
  /** Local clock, `19:52`. */
  clock: string;
  /** Seconds from the answer's `generated_at`; negative once passed. */
  in_s: number;
}

export interface LiveLight {
  available: boolean;
  timezone: string | null;
  sunset: LightMoment | null;
  golden_hour_start: LightMoment | null;
  golden_hour_end: LightMoment | null;
  civil_dusk: LightMoment | null;
  after_civil_dusk: boolean;
  source: string;
  source_url: string;
}

export interface LiveNotam {
  notam_id: string | null;
  key: string;
  aerodrome: string | null;
  text: string | null;
  lower_text: string | null;
  upper_text: string | null;
  valid_from: string | null;
  valid_to: string | null;
  daily_schedule: string | null;
  schedule_known: boolean;
  activates_at: string | null;
  in_s: number | null;
}

export interface LiveNotams {
  available: boolean;
  reason: string | null;
  stale: boolean;
  fetched_at: string | null;
  age_s: number | null;
  ceiling_m: number | null;
  active: LiveNotam[];
  next: LiveNotam | null;
  set_aside: number;
  lookahead_h: number;
  attribution: string;
  viewer_url: string;
}

export interface ServiceFrequency {
  /** TWR · APP · AFIS · ATIS · GND · CTAF · OTHER (folded by the API). */
  service: string;
  /** The source's own label, verbatim. */
  kind: string;
  description: string | null;
  /** As published: `118.705`. Rendered VERBATIM — see `liveFrequency`. */
  value: string;
  notation: string | null;
}

export interface AerodromeFrequencies {
  icao: string | null;
  name: string;
  kind: string;
  city: string | null;
  lat: number;
  lon: number;
  distance_km: number;
  frequencies: ServiceFrequency[];
}

export interface Frequencies {
  lat: number;
  lon: number;
  radius_km: number;
  aerodromes: AerodromeFrequencies[];
  source: string;
  attribution: string;
  licence: string;
  source_url: string;
  data_page_url: string;
  dataset_vintage: string | null;
  imported_at: string | null;
  /** «Frecuencias de OurAirports… verifica cada una en el AIP», in the reader's language. */
  verify_note: string;
  aip_url: string;
  volmet: VolmetLookup;
}

export interface LiveSource {
  /** `weather` | `notam` | `kp` | `traffic` … */
  source: string;
  available: boolean;
  stale: boolean;
  fetched_at: string | null;
  age_s: number | null;
  max_age_s: number | null;
}

/** `traffic` | `wind` | `notam` | `light` | `kp` | `data` — the owner's order. */
export type AlertType = 'traffic' | 'wind' | 'notam' | 'light' | 'kp' | 'data';
/** There is no «all clear» rung, on purpose (#223). */
export type AlertSeverity = 'advisory' | 'caution' | 'warning';

/**
 * One alert. Its type lives in `api.ts` (`LiveAlert` / `LiveAlertFacts`, paired
 * with `LiveAlertOut` there by the backend lane) and is re-exported here so the
 * live view keeps one import. `type` and `severity` arrive as strings; the two
 * unions above are the values they take.
 */
export type { LiveAlert, LiveAlertFacts };

export interface AlertPolicy {
  type: AlertType;
  priority: number;
  /** Seconds before a still-present key may be announced again; `null` = once per session. */
  repeat_after_s: number | null;
}

export interface ShootLive {
  contract: string;
  shoot_id: string;
  generated_at: string;
  refresh_s: number;
  experimental: boolean;
  located: boolean;
  lat: number | null;
  lon: number | null;
  max_height_m: number | null;
  disclaimer: string;
  wind: LiveWind;
  light: LiveLight;
  notams: LiveNotams;
  kp: PlanetaryKp;
  frequencies: Frequencies | null;
  enaire_frequencies: {
    ident: string | null;
    name: string | null;
    service: string | null;
    value: string;
    notation: string | null;
  }[];
  sources: LiveSource[];
  /** Types 2-6. The traffic alert rides on `/traffic` (per-process cache, see the API). */
  alerts: LiveAlert[];
  alert_policy: AlertPolicy[];
  /** Alerts the CLIENT raises (`data.connection_lost`), with their sentence served ahead. */
  client_alerts: LiveAlert[];
}

/** `/traffic`, whose `alerts` wave B added. Empty for accounts without the switch. */
export type LiveTraffic = ShootTraffic;

// --- GET /v1/shoots/{id}/live/checklist --------------------------------------------

export type LivePhase = 'before_takeoff' | 'in_flight' | 'after_landing' | 'other';
export type ChecklistState = 'TODO' | 'DONE' | 'N_A';

export interface LiveChecklistItem {
  id: string;
  label: string;
  section: string;
  state: ChecklistState;
  sort: number;
  origin: string;
  backing: string | null;
  source_url: string | null;
  reviewed_at: string | null;
  item_key: string | null;
  moment: string | null;
  phase: LivePhase;
  /**
   * A KIT line (#371) names a piece: its id, the short code its label carries and its
   * category, so a scan resolves on the device — offline too. `null` on every other
   * line (and absent from a package stored before #371).
   */
  equipment_id?: string | null;
  equipment_code?: string | null;
  equipment_category?: string | null;
}

export interface LiveChecklistPhase {
  phase: LivePhase;
  items: LiveChecklistItem[];
  ticked: number;
  total: number;
}

export interface LiveChecklist {
  phases: LiveChecklistPhase[];
  /** The one sentence a checklist may say (#223), served. */
  sentence: string;
  total: number;
  ticked: number;
}

// --- The session ----------------------------------------------------------------------

export interface SessionEvent {
  id: string;
  kind: 'alert' | 'checklist';
  occurred_at: string;
  recorded_at: string;
  alert_key: string | null;
  severity: string | null;
  checklist_item_id: string | null;
  phase: string | null;
  state: string | null;
  by_me: boolean;
}

export interface LogbookProposal {
  flown_on: string;
  shoot_id: string;
  location_id: string | null;
  place: string | null;
  start_time: string;
  end_time: string | null;
  duration_min: number | null;
  aircraft: { equipment_id: string; name: string }[];
  notes: string;
  proposal: string;
  /** The session's pre-flight videos (#370), read through `lib/preflight-video.ts`. */
  preflight_video_ids: string[];
}

export interface ShootSession {
  id: string;
  shoot_id: string;
  started_at: string;
  ended_at: string | null;
  open: boolean;
  started_by_me: boolean;
  alerts: number;
  checklist_marks: number;
  events: SessionEvent[];
  logbook_proposal: LogbookProposal | null;
}

export interface SessionEventIn {
  kind: 'alert' | 'checklist';
  /** The DEVICE's clock: an alert raised offline is sent later with its real time. */
  occurred_at: string;
  alert_key?: string;
  severity?: AlertSeverity;
  checklist_item_id?: string;
  state?: ChecklistState;
}

// --- The browser's side: one route of our own --------------------------------------

/** The refusal code of an account without the switch (`live.not_enabled`, 403). */
export const NOT_ENABLED = 'live.not_enabled';

/** What a call came back with. `network` is «no answer at all», the offline signal. */
export type Answer<T> =
  | { ok: true; body: T }
  | { ok: false; status: number; detail: string | null; code: string | null; network: boolean };

const ROUTE = '/studio/api/rodando';

async function call<T>(input: string, init?: RequestInit): Promise<Answer<T>> {
  let res: Response;
  try {
    res = await fetch(input, { credentials: 'same-origin', cache: 'no-store', ...init });
  } catch {
    return { ok: false, status: 0, detail: null, code: null, network: true };
  }
  if (res.ok) {
    if (res.status === 204) return { ok: true, body: undefined as T };
    try {
      return { ok: true, body: (await res.json()) as T };
    } catch {
      return { ok: false, status: res.status, detail: null, code: null, network: false };
    }
  }
  // Only a failure has a body worth reading, and not always (a 502 has none).
  const problem = (await res.json().catch(() => null)) as {
    detail?: unknown;
    code?: string;
  } | null;
  return {
    ok: false,
    status: res.status,
    // A sentence or nothing: FastAPI's 422 puts a LIST here (2026-10-02 sweep).
    detail: typeof problem?.detail === 'string' ? problem.detail : null,
    code: problem?.code ?? null,
    // A 502 from our route means the API did not answer: offline for the screen.
    network: res.status === 502 || res.status === 504,
  };
}

function post<T>(body: Record<string, unknown>): Promise<Answer<T>> {
  return call<T>(ROUTE, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
}

/** The live view's calls for ONE shoot. */
export function liveClient(shootId: string) {
  const q = (what: string) => `${ROUTE}?shoot=${encodeURIComponent(shootId)}&what=${what}`;
  return {
    live: () => call<ShootLive>(q('live')),
    checklist: () => call<LiveChecklist>(q('checklist')),
    activeSession: () => call<{ session: ShootSession | null }>(q('session')),
    /** One session by id: the proposal of one that ended while the socket was down. */
    session: (id: string) => call<ShootSession>(`${q('read')}&session=${encodeURIComponent(id)}`),
    traffic: () => call<LiveTraffic>(`/studio/api/trafico?shoot=${encodeURIComponent(shootId)}`),
    start: () => post<ShootSession>({ action: 'start', shoot: shootId }),
    event: (session: string, event: SessionEventIn) =>
      post<SessionEvent>({ action: 'event', shoot: shootId, session, event }),
    end: (session: string) => post<ShootSession>({ action: 'end', shoot: shootId, session }),
    /** A tick with no session open: the checklist screen's own door. */
    tick: (item: string, state: ChecklistState) =>
      post<LiveChecklistItem>({ action: 'tick', shoot: shootId, item, state }),
    /** #371: one «está aquí» line per assigned piece (idempotent), and the checklist. */
    kit: () => post<LiveChecklist>({ action: 'kit', shoot: shootId }),
    /** #371: the piece a scanned code names, or a 404 (unknown and foreign alike). */
    piece: (code: string) => call<ScannedPiece>(`${q('piece')}&code=${encodeURIComponent(code)}`),
  };
}

export type LiveClient = ReturnType<typeof liveClient>;

/**
 * `GET /v1/equipment/by-code/{code}` as the scanner reads it: only to NAME a piece
 * that is not assigned to the shoot. The full shape is `api.ts::ScannedEquipment`.
 */
export interface ScannedPiece {
  id: string;
  brand: string | null;
  model: string;
}

// --- The live socket (ADR-059): what `routes/live_socket.py` pushes -----------------------

/** Somebody with «Rodando» open on this shoot (`WatcherOut`). */
export interface LiveWatcher {
  user_name: string | null;
  device: 'web' | 'phone' | 'tablet' | string;
  crew_role: string;
  /** The same person as the reader (this device or another). */
  me: boolean;
  /** This very socket. */
  this_device: boolean;
  visible: boolean;
  since: string;
}

export interface SocketSessionPush {
  type: 'session';
  session: ShootSession | null;
  /** The session that has just ended, with its proposal, or `null`. */
  ended: ShootSession | null;
}

export interface SocketChecklistPush {
  type: 'checklist';
  checklist: LiveChecklist;
}

/** A `/live` or `/traffic` answer the shoot's feeder stored (`FeedPushOut`). */
export interface SocketFeedPush {
  type: 'live' | 'traffic';
  body: ShootLive | LiveTraffic;
  generated_at: string;
}

export interface SocketPresencePush {
  type: 'presence';
  watchers: LiveWatcher[];
}

/** The first frame of every connection: the WHOLE state (`HelloOut`). */
export interface SocketHello {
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
}
