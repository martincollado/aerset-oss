// SPDX-License-Identifier: AGPL-3.0-or-later
import type { AskPhase } from './ask';
import type {
  LiveChecklist,
  LiveTraffic,
  ShootLive,
  ShootSession,
  TowerMessage,
  VoiceStatus,
} from './model';
import type { PreflightVideo } from './preflight-video';
import type { RodandoFixture } from './useRodando';
import type { TowerFixture } from './useTower';

/**
 * DEVELOPMENT ONLY — the frozen states of «Rodando» for the design captures
 * (`?fixture=before|flying|traffic|offline|asking|working|tower|off`), the phone's twin of the web's
 * `?fixture=`. The data is `apps/web/src/fixtures/rodando-sample.json`, copied:
 * SAMPLE data, not verified — frequencies, times and traffic are made up.
 *
 * `video-analyzing|video-reading|video-failed` (#370) are «before take-off» with the
 * session open and a site video in that state. Their sentences are SYNTHETIC and
 * stand in for the API's: nothing here was read from a real clip.
 *
 * The route only `require`s this file inside `if (__DEV__)`, which Metro folds away
 * in a release build before it collects dependencies: neither this module nor its
 * JSON reach the App Store binary.
 */
export const FIXTURE_STATES = [
  'before',
  'flying',
  'traffic',
  'offline',
  'asking',
  'working',
  'tower',
  'off',
  'video-analyzing',
  'video-reading',
  'video-failed',
] as const;
export type FixtureState = (typeof FIXTURE_STATES)[number];

const VIDEO_STATES = ['video-analyzing', 'video-reading', 'video-failed'] as const;
type VideoState = (typeof VIDEO_STATES)[number];

function isVideoState(name: string): name is VideoState {
  return (VIDEO_STATES as readonly string[]).includes(name);
}

// biome-ignore lint/suspicious/noExplicitAny: a development sample read from JSON.
type Sample = any;

const VOICE: VoiceStatus = {
  premium: true,
  reason: null,
  plan: 'PRO',
  minutes_limit: 60,
  minutes_used: 12,
  seconds_remaining: 2880,
  alerts_model: 'eleven_flash_v2_5',
  answers_model: 'eleven_flash_v2_5',
  transcription_model: 'scribe_v2',
  preferences: { style: 'natural', report_every_min: 15, premium: true, voice_gender: 'm' },
  styles: ['natural', 'aeronautical'],
  report_every_options: [0, 10, 15, 30],
  genders: ['m', 'f'],
  reasons: [],
  plan_minutes: [0, 15, 60, 120],
  renews_on: '2026-11-01',
  assistant_left: 140,
  assistant_upgradable: true,
};

const ANSWER: AskPhase = {
  kind: 'answer',
  interrupted: null,
  answer: {
    question: '¿Qué viento hay a 120 metros?',
    answer:
      'A 120 metros la previsión de Open-Meteo para esta hora da **8,6 m/s** de viento medio. ' +
      'En superficie, rachas de 7,5 m/s frente al límite de 10,6 m/s de tu aeronave. ' +
      'Para la próxima hora suben a 9,4 m/s: queda poco margen.',
    conversation_id: '00000000-0000-4000-8000-000000000901',
    message_id: '00000000-0000-4000-8000-000000000902',
    truncated: false,
    audio_b64: null,
    audio_mime: null,
    voice_reason: null,
    seconds_remaining: 2880,
  },
};

/** «Preguntar» streamed: seven seconds in, the corpus searched, the sky being read. */
function working(): AskPhase {
  return {
    kind: 'thinking',
    progress: {
      startedAt: Date.now() - 7_000,
      transcribing: 'done',
      heard: '¿Qué viento hay a 120 metros?',
      steps: [
        { id: 'c1', name: 'search_regulation', state: 'done', ms: 640 },
        { id: 'c2', name: 'flight_requirements', state: 'running', ms: 0 },
      ],
      answer: null,
      synthesising: null,
    },
  };
}

/**
 * The tower (#372) a minute into a call: the observer has just called «para» (so it is
 * on top of the queue), a chat line, my own note transcribed and another person's
 * still transcribing. SAMPLE people and words, made up.
 */
function towerFixture(sessionId: string, now: number): TowerFixture {
  const at = (minutesAgo: number) => new Date(now - minutesAgo * 60_000).toISOString();
  const base = { session_id: sessionId, audio_available: false } as const;
  const messages: TowerMessage[] = [
    {
      ...base,
      id: '00000000-0000-4000-8000-000000000a01',
      kind: 'text',
      created_at: at(9),
      by_me: false,
      sender_name: 'Lucía Ortega',
      crew_role: 'observer',
      text: 'Estoy en el espigón, veo bien el faro.',
    },
    {
      ...base,
      id: '00000000-0000-4000-8000-000000000a02',
      kind: 'voice',
      created_at: at(6),
      by_me: true,
      sender_name: 'Martín',
      crew_role: 'pilot',
      audio_ms: 7400,
      audio_mime: 'audio/mp4',
      audio_available: true,
      transcript_status: 'done',
      transcript: 'Subo a sesenta metros y giro hacia el norte.',
    },
    {
      ...base,
      id: '00000000-0000-4000-8000-000000000a03',
      kind: 'voice',
      created_at: at(2),
      by_me: false,
      sender_name: 'Iker Sanz',
      crew_role: 'crew',
      audio_ms: 4100,
      audio_mime: 'audio/mp4',
      audio_available: true,
      transcript_status: 'pending',
    },
    {
      ...base,
      id: '00000000-0000-4000-8000-000000000a04',
      kind: 'alert',
      created_at: at(0.5),
      by_me: false,
      sender_name: 'Lucía Ortega',
      crew_role: 'observer',
      alert_type: 'stop',
      severity: 'warning',
      reason: 'crew.stop',
      facts: { crew_role: 'observer' },
      message: 'Aviso de la tripulación. El observador pide parar.',
    },
  ];
  return {
    messages,
    presence: [
      { user_name: 'Martín', crew_role: 'pilot', me: true, since: at(20) },
      { user_name: 'Lucía Ortega', crew_role: 'observer', me: false, since: at(18) },
      { user_name: 'Iker Sanz', crew_role: 'crew', me: false, since: at(15) },
    ],
    transcribes: true,
    reason: null,
    connection: 'live',
    arrivedAt: { '00000000-0000-4000-8000-000000000a04': now - 30_000 },
    seenUpTo: '00000000-0000-4000-8000-000000000a02',
  };
}

export function liveFixture(name: string | undefined): RodandoFixture | null {
  if (!name || !(FIXTURE_STATES as readonly string[]).includes(name)) return null;
  // A video state is «before take-off» with the session OPEN: a clip needs one.
  const video = isVideoState(name);
  const state = video ? 'before' : (name as Exclude<FixtureState, VideoState>);
  const sample: Sample = require('./fixture-sample.json');
  const clockKey =
    state === 'asking' || state === 'working' || state === 'off' || state === 'tower'
      ? 'flying'
      : state;
  const now = Date.parse(sample.clock[clockKey]);
  const lastOkAt = Date.parse(
    state === 'offline' ? sample.clock.offlineLastOk : sample.clock[clockKey],
  );
  const traffic: LiveTraffic =
    state === 'traffic' ? { ...sample.traffic, alerts: [sample.trafficAlert] } : sample.traffic;
  const checklist: LiveChecklist =
    state === 'before'
      ? sample.checklists.before
      : state === 'offline'
        ? sample.checklists.offline
        : sample.checklists.flying;
  const session: ShootSession | null = state === 'before' && !video ? null : sample.session;
  return {
    state: state === 'asking' || state === 'working' || state === 'tower' ? 'flying' : state,
    now,
    lastOkAt,
    live: sample.live as ShootLive,
    checklist,
    session,
    traffic,
    zones: sample.zones,
    voice: VOICE,
    ask: state === 'asking' ? ANSWER : state === 'working' ? working() : null,
    tower: state === 'tower' && session ? towerFixture(session.id, now) : null,
  };
}

export const FIXTURE_SHOOT = {
  title: 'Campaña de verano',
  place: 'Costa de Santander',
  meta: 'Magdalena · Santander',
};

/** Where the synthetic clip lives: the sample shoot and session of `fixture-sample.json`. */
const SAMPLE_SHOOT = '00000000-0000-4000-8000-000000000341';
const SAMPLE_SESSION = '00000000-0000-4000-8000-000000000999';
const SAMPLE_VIDEO = '00000000-0000-4000-8000-000000000370';

/**
 * The site video of a `video-*` state, or `null` for every other state. The frames
 * carry no address (the card draws their placeholder with the second); the
 * proposals point at the sample's «antes de despegar» lines — one already done, so
 * its «Marcar» is hidden, and one still to do.
 */
export function videoFixture(name: string | undefined): PreflightVideo[] | null {
  if (!name || !isVideoState(name)) return null;
  const base: PreflightVideo = {
    id: SAMPLE_VIDEO,
    session_id: SAMPLE_SESSION,
    shoot_id: SAMPLE_SHOOT,
    flight_id: null,
    status: 'queued',
    status_label: 'Subido · en cola para analizar',
    error: null,
    error_code: null,
    created_at: '2026-10-01T15:21:00Z',
    by_me: true,
    duration_ms: 24_000,
    video_bytes: 17_800_000,
    video_available: true,
    video_expires_at: '2026-10-08T15:21:00Z',
    video_deleted_at: null,
    retention_note:
      'Datos de ejemplo: el vídeo se borra a los 7 días; los fotogramas y la lectura se quedan con el rodaje.',
    frames: [3000, 9000, 15000, 21000].map((t, i) => ({
      id: `00000000-0000-4000-8000-00000000037${i + 1}`,
      t_ms: t,
      url: '',
    })),
    reading: null,
  };
  if (name === 'video-analyzing') {
    return [{ ...base, status: 'running', status_label: 'Analizando el vídeo…' }];
  }
  if (name === 'video-failed') {
    return [
      {
        ...base,
        status: 'failed',
        status_label: 'No se ha podido leer',
        error: 'Datos de ejemplo: el vídeo no se ha podido leer. Graba otro con más luz.',
        error_code: 'preflight_video.unreadable',
        frames: [],
      },
    ];
  }
  return [
    {
      ...base,
      status: 'done',
      status_label: 'Lectura del vídeo',
      reading: {
        observations: [
          {
            category: 'wires',
            category_label: 'Cables',
            seen: 'En el vídeo se ve un tendido eléctrico que cruza de izquierda a derecha.',
            where: 'Al norte del punto de despegue, a media altura',
            at_s: 9,
            confidence: 'medium',
            confidence_label: 'Confianza media',
          },
          {
            category: 'people',
            category_label: 'Personas',
            seen: 'En el vídeo se ven dos personas caminando por el paseo.',
            where: 'Al este, junto a la barandilla',
            at_s: 15,
            confidence: 'high',
            confidence_label: 'Confianza alta',
          },
        ],
        proposals: [
          {
            ref: 'preflight.site.people',
            checklist_item_id: '00000000-0000-4000-8000-000000000101',
            label: 'Zona despejada de personas ajenas',
            state: 'DONE',
            reason: 'En el vídeo se ven personas en el paseo: compruébalo en el sitio.',
          },
          {
            ref: 'preflight.site.takeoff',
            checklist_item_id: '00000000-0000-4000-8000-000000000103',
            label: 'Punto de despegue fijado',
            state: 'TODO',
            reason: 'El vídeo enseña el punto de despegue: compruébalo tú en el sitio.',
          },
        ],
        withheld: 1,
        withheld_note: 'Datos de ejemplo: una observación se ha omitido por baja confianza.',
        nothing_flagged_note: null,
        disclaimer:
          'Datos de ejemplo. Describe lo que se ve en el vídeo, no todo lo que hay en el sitio: no autoriza ningún vuelo y la decisión es del piloto.',
        proposals_title: 'Puntos de la checklist que el vídeo puede ayudarte a revisar',
        proposals_hint: 'Propuestos: márcalos tú si los has comprobado.',
        read_at: '2026-10-01T15:21:40Z',
      },
    },
  ];
}
