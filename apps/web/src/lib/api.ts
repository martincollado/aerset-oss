// SPDX-License-Identifier: AGPL-3.0-or-later
import { API_URL, devAuthBypassActive } from '@/lib/config';
import type { ConnectivityNeed, CoverageObserved } from '@/lib/mobile-coverage';
// Type-only, so it is erased at build: the history export's REQUEST vocabulary
// lives beside its reader in `replay/share.ts`, which imports nothing at all.
import type { HistoryExportAsk } from '@/lib/replay/share';
import { type ValidationIssue, validationIssues } from '@/lib/validation-issues';

/**
 * Server-side API client. The browser never talks to the API directly:
 * every studio page calls this from its frontmatter, forwarding the caller's
 * Better Auth session token.
 */

export const DEV_BYPASS_TOKEN = 'dev-bypass-token';

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
    /**
     * Only the 402 carries it: is there a plan above that lifts this limit?
     *
     * The API publishes it (`main.py`, from `QuotaExceeded.upgradable`) so that
     * whoever paints the message does not have to deduce it — and `undefined` is
     * read as `true`, which is how everything behaved before it existed. Without
     * it, a screen offers «mejora de plan» to an EXPERT, who is already at the
     * very top: a deliberate cap turns into a dead end and reads like a broken
     * product. See `AgentPanel.tsx` and `tenancy.enforce_agent_query`.
     */
    readonly upgradable?: boolean,
    /**
     * Only FastAPI's own 422 carries it: the FIELD of each item of its `detail`
     * list. `detail` keeps Pydantic's joined English for the logs; what a
     * person reads is composed from these by `errorMessage` (`lib/forms.ts`),
     * in their language — never the raw text (production, 2026-10-02).
     */
    readonly issues?: ValidationIssue[] | null,
  ) {
    super(`API ${status}: ${detail}`);
  }
}

type Options = { method?: string; body?: unknown; token?: string | null };

async function request<T>(path: string, { method = 'GET', body, token }: Options = {}): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  const bearer = token ?? (devAuthBypassActive ? DEV_BYPASS_TOKEN : null);
  if (bearer) headers.Authorization = `Bearer ${bearer}`;

  const res = await fetch(`${API_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });

  if (!res.ok) {
    let detail = res.statusText;
    let upgradable: boolean | undefined;
    let issues: ValidationIssue[] | null = null;
    try {
      const problem = await res.json();
      detail = problemDetail(problem, detail);
      upgradable = problem.upgradable;
      issues = validationIssues(problem.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail, upgradable, issues);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Multipart upload. The JSON client cannot carry a file, and the browser must
 *  set its own multipart boundary — so no Content-Type header here on purpose. */
/**
 * The human line of an RFC 7807 body. FastAPI's own 422 puts a LIST of
 * `{loc, msg, type}` in `detail` (the product's refusals put a string), and a
 * list rendered as text reads «[object Object]» on every screen with a form
 * (found by wave 61d while provoking errors). The messages are joined; the
 * `loc` is left out because a field path means nothing to whoever is typing.
 */
function problemDetail(problem: { detail?: unknown; title?: unknown }, fallback: string): string {
  const { detail, title } = problem;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) {
    const lines = detail
      .map((item) => (item && typeof item === 'object' && 'msg' in item ? String(item.msg) : ''))
      .filter(Boolean);
    if (lines.length > 0) return lines.join(' · ');
  }
  return typeof title === 'string' && title ? title : fallback;
}

export async function upload<T>(path: string, form: FormData, token?: string | null): Promise<T> {
  const bearer = token ?? (devAuthBypassActive ? DEV_BYPASS_TOKEN : null);
  const res = await fetch(`${API_URL}${path}`, {
    method: 'POST',
    headers: bearer ? { Authorization: `Bearer ${bearer}` } : {},
    body: form,
  });
  if (!res.ok) {
    let detail = res.statusText;
    let issues: ValidationIssue[] | null = null;
    try {
      const problem = await res.json();
      detail = problemDetail(problem, detail);
      issues = validationIssues(problem.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail, undefined, issues);
  }
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string, token?: string | null) => request<T>(path, { token }),
  post: <T>(path: string, body: unknown, token?: string | null) =>
    request<T>(path, { method: 'POST', body, token }),
  patch: <T>(path: string, body: unknown, token?: string | null) =>
    request<T>(path, { method: 'PATCH', body, token }),
  put: <T>(path: string, body: unknown, token?: string | null) =>
    request<T>(path, { method: 'PUT', body, token }),
  del: (path: string, token?: string | null) => request<void>(path, { method: 'DELETE', token }),
  /**
   * The untouched response, for whatever is not JSON.
   *
   * `request` assumes JSON and parses it; an image would break there. This
   * returns it as a stream so an Astro route can forward it without loading it
   * whole into memory.
   */
  raw: (path: string, token?: string | null) => {
    const bearer = token ?? (devAuthBypassActive ? DEV_BYPASS_TOKEN : null);
    return fetch(`${API_URL}${path}`, {
      headers: bearer ? { Authorization: `Bearer ${bearer}` } : {},
    });
  },
};

// --- Domain types (mirror of the API's Pydantic schemas) ----------------------

export type ProjectStatus = 'IDEA' | 'PREPRO' | 'SHOOT' | 'POST' | 'DELIVERED' | 'PUBLISHED';
export type Environment = 'URBAN' | 'RURAL' | 'COASTAL' | 'INDUSTRIAL' | 'PROTECTED_NATURAL';
export type EquipmentCategory =
  | 'DRONE_FPV'
  | 'DRONE_STAB'
  // Radio controller. Carries its own serial, which paperwork asks for.
  | 'REMOTE'
  | 'CAMERA'
  | 'LENS'
  | 'GIMBAL'
  | 'BATTERY'
  | 'FILTER'
  | 'ACCESSORY';
export type EquipmentStatus = 'OPERATIONAL' | 'MAINTENANCE' | 'RETIRED';
/** Provenance of the two aircraft specs the permit engine reads. */
export type SpecSource = 'CATALOG' | 'USER' | 'UNKNOWN';
/** Aircraft facts a verdict may rest on. Mirrors `permits.engine.FACT_LABELS`. */
export type SpecFact = 'weight' | 'class_marking';
export type ShootStatus = 'PLANNED' | 'PERMITS_PENDING' | 'READY' | 'DONE' | 'CANCELLED';
export type PermitStatus = 'PENDING' | 'SUBMITTED' | 'APPROVED' | 'REJECTED' | 'NOT_REQUIRED';
export type ChecklistSection = 'PERMITS' | 'GEAR' | 'PREFLIGHT';
export type ChecklistState = 'TODO' | 'DONE' | 'N_A';

export type Plan = 'FREE' | 'BASIC' | 'PRO' | 'EXPERT';
export type MemberRole = 'owner' | 'admin' | 'member';

export interface UsageItem {
  used: number;
  limit: number | null;
}

/** Operator identity + default pilot for the MIR communication. */
export interface OperatorSettings {
  op_doc_type: string | null;
  op_doc_number: string | null;
  op_legal_name: string | null;
  op_first_surname: string | null;
  op_second_surname: string | null;
  op_address: string | null;
  op_province: string | null;
  op_city: string | null;
  op_postal_code: string | null;
  op_phone: string | null;
  op_registration_number: string | null;
  pil_doc_type: string | null;
  pil_doc_number: string | null;
  pil_first_name: string | null;
  pil_first_surname: string | null;
  pil_second_surname: string | null;
  /** The pilot's province. No town: on the MIR it cascades — migration 0053. */
  pil_province: string | null;
  pil_phone: string | null;
  pil_email: string | null;
  pil_competency_cert: string | null;
  pil_training_accreditation: string | null;
  pil_insurance_policy: string | null;
  pil_insurer: string | null;
  pil_insurance_valid_until: string | null;
}

export interface OperatorWarning {
  /** The column's name, which is also the field's `id` in `/studio/mir`. */
  campo: string;
  mensaje: string;
}

export interface Tenant {
  tenant_id: string;
  name: string;
  slug: string;
  role: MemberRole;
  plan: Plan;
  plan_name: string;
  subscription_status: 'NONE' | 'TRIALING' | 'ACTIVE' | 'PAST_DUE' | 'CANCELED';
  public_enabled: boolean;
  /**
   * `custom_domain` was here and went out on 2026-08-12 with the offer and with
   * its route (issue #157, from #102). The only thing that read it was the
   * `/studio/ajustes` form. The platform panel does still show the column
   * (`backoffice-web/src/lib/api.ts`), which is where it is needed while a
   * domain can only be set out of band.
   */
  headline: string | null;
  bio_md: string | null;
  contact_email: string | null;
  location_label: string | null;
  operator: OperatorSettings;
  /**
   * What the API objects to in the identity data, at most one per field.
   *
   * **It is not a validation error.** It travels inside the 200, including the
   * `PUT` that has just written that datum: saving always works. A check digit
   * says something does not add up, never WHAT, and whoever has the document in
   * front of them decides. See `aerset_domain/identity.py`.
   */
  operator_warnings: OperatorWarning[];
  usage: Record<string, UsageItem>;
  members: number;
}

export interface Member {
  /** The id of the `member` ROW: it is what identifies a membership, and what
   *  `removeMember` asks for in order to take somebody out (issue #184). */
  member_id: string;
  user_id: string;
  email: string;
  name: string;
  role: string;
}

export interface PermitRule {
  id: string;
  code: string;
  title: string;
  authority: string;
  description_md: string | null;
  lead_time_days: number | null;
  conditions: Record<string, unknown>;
  checklist_label: string;
  active: boolean;
  country: string;
  source_url: string | null;
  reviewed_at: string | null;
  // Whether the LEAD TIME was checked against `source_url`, and what was found.
  // Read-only: the API derives them and refuses them on the way in (issue #35).
  lead_time_verified: boolean;
  lead_time_note: string | null;
  is_global: boolean;
  disabled_by_tenant: boolean;
}

export interface ProtectedAreaHit {
  source: string;
  name: string;
  designation: string | null;
  designation_code: string | null;
  authority: string | null;
  region: string | null;
}

/** `available: false` means the lookup failed. It is NOT "not protected". */
export interface ProtectedAreaLookup {
  available: boolean;
  lat: number;
  lon: number;
  areas: ProtectedAreaHit[];
  attribution: string;
  dataset_vintage: string | null;
}

export interface ForecastDay {
  date: string;
  weather_code: number | null;
  temp_min: number | null;
  temp_max: number | null;
  precipitation_mm: number | null;
  precipitation_probability: number | null;
  wind_max_ms: number | null;
  wind_gusts_ms: number | null;
  sunrise: string | null;
  sunset: string | null;
}

/** One hour of the forecast, already judged by the API. `worst` comes from the
 *  same deterministic assessment the shoot window uses — never re-derive it in
 *  the browser, or the grid and the shoot verdict drift apart. */
export interface ForecastHour {
  time: string;
  date: string;
  hour: string;
  wind_ms: number | null;
  gusts_ms: number | null;
  precipitation_probability: number | null;
  visibility_m: number | null;
  temperature_c: number | null;
  /** The wind at `WeatherForecast.aloft.height_m`, and how much stronger it is
   *  than at 10 m (issue #287). `null` without a ceiling or without that column. */
  wind_aloft_ms: number | null;
  shear_ms: number | null;
  /** Metres. Information only: nothing is judged on it. */
  density_altitude_m: number | null;
  worst: 'INFO' | 'CAUTION' | 'STOP' | null;
  daylight: boolean | null;
  /** What the hourly timeline draws (#312): WMO 4677 sky code, where the wind
   *  blows FROM, and which factors crossed a threshold this hour. */
  weather_code: number | null;
  wind_direction_deg: number | null;
  factors: WeatherFactor[];
  /** The subset of `factors` that reached the STOP threshold. */
  stop_factors: WeatherFactor[];
}

/** WHICH of the six things a concern is about — `flight_conditions.Factor`.
 *
 *  It is a JOIN KEY and not a caption: `WeatherIcon` looks a glyph up by it and
 *  the two shoot screens look a heading up by it in the message catalogue. It
 *  used to be the Spanish word itself, which is why it is written out as a union
 *  here rather than as a `string` — a sixth value arriving from the engine with
 *  no glyph and no label is an icon and a heading gone missing with nothing
 *  going red, and this is the half of that a compiler can see. */
export type WeatherFactor =
  | 'WIND'
  | 'GUSTS'
  | 'RAIN'
  | 'VISIBILITY'
  | 'COLD'
  | 'HEAT'
  // Issue #287: the wind at the shoot's height, and the shear.
  | 'WIND_ALOFT'
  | 'SHEAR';

export interface WeatherConcern {
  factor: WeatherFactor;
  severity: 'INFO' | 'CAUTION' | 'STOP';
  message: string;
}

/** Verdict for the shoot's own hours. An empty `concerns` means nothing crossed
 *  a generic threshold — it never means the flight is safe. */
export interface WeatherWindow {
  date: string;
  start: string | null;
  end: string | null;
  worst: 'INFO' | 'CAUTION' | 'STOP' | null;
  concerns: WeatherConcern[];
  sunrise: string | null;
  sunset: string | null;
  after_sunset: boolean;
  /** The worst hour of the window at the shoot's height (issue #287). */
  wind_aloft_max_ms: number | null;
  shear_max_ms: number | null;
  density_altitude_max_m: number | null;
  /** Factors whose column the forecast did not carry for these hours: NOT
   *  judged, and never to be read as calm. */
  unjudged: WeatherFactor[];
}

/** One model `?model=` may ask for, as the API's catalogue measured it (#287). */
export interface ForecastModel {
  key: string;
  name: string;
  resolution_km: number | null;
  horizon_days: number;
  aloft_levels_m: number[];
  unpublished: WeatherFactor[];
  attribution: string;
}

/** The published height that stands for the asked ceiling (`aloft.level_for`). */
export interface AloftLevel {
  asked_m: number;
  height_m: number;
  below_ceiling: boolean;
}

/**
 * The nearest AEMET station, now, beside the forecast's own hour (issue #287).
 * `available: false` carries a `reason` key the page words; it DISPLAYS and
 * never corrects a forecast figure.
 */
export interface Nowcast {
  available: boolean;
  /** `plan` since #306: the station is part of the extended weather and this
   *  plan does not open it — the screen shows the plan's notice instead. */
  reason:
    | 'not_configured'
    | 'key_expired'
    | 'unavailable'
    | 'rate_limited'
    | 'no_station'
    | 'plan'
    | null;
  station: string | null;
  station_id: string | null;
  distance_km: number | null;
  station_altitude_m: number | null;
  observed_at: string | null;
  minutes_ago: number | null;
  wind_ms: number | null;
  gusts_ms: number | null;
  temperature_c: number | null;
  humidity_pct: number | null;
  pressure_hpa: number | null;
  visibility_km: number | null;
  forecast_wind_ms: number | null;
  forecast_gusts_ms: number | null;
  forecast_temperature_c: number | null;
  attribution: string;
  source_url: string;
}

/** `available: false` means the forecast could not be fetched — never render it as good weather. */
/**
 * Geomagnetic activity, for the PLANET, riding inside a per-coordinate answer.
 * Mirrors `aerset_api.geomagnetic.PlanetaryKp` (issue #240).
 *
 * `scope` is a constant and travels anyway: every other figure in
 * `WeatherForecast` is about one point, so a reader has no reason to suspect
 * this one is not. There is deliberately no severity and no verdict here —
 * the threshold at which Kp degrades consumer GNSS at Spanish latitudes is not
 * measured, so the number, its scale and what that rung means are shown and
 * nothing is concluded from them.
 */
export interface PlanetaryKp {
  /** `false` means the reading could not be obtained. NEVER a quiet field. */
  available: boolean;
  scope: 'planetary';
  /** The published index, 0-9. `null` whenever `available` is false. */
  kp: number | null;
  /** NOAA's own G rung, or `null` when the reading is below where that scale
   *  begins — a fact about the scale, not a verdict about the flight. */
  scale: 'G1' | 'G2' | 'G3' | 'G4' | 'G5' | null;
  /** Start of the three-hour interval NOAA stamped on the reading, ISO. */
  observed_at: string | null;
  attribution: string;
  source_url: string;
}

export interface WeatherForecast {
  available: boolean;
  lat: number;
  lon: number;
  days: ForecastDay[];
  /** Hour-by-hour detail. Open-Meteo only serves it for the first days, so this
   *  is shorter than `days`: never assume every day in `days` has hours. */
  hours: ForecastHour[];
  window: WeatherWindow | null;
  attribution: string;
  /** How far the BROWSING reaches on this plan, in days (issue #98). */
  horizon_days: number;
  /**
   * The plan has cropped something out of this response. **Never the verdict nor
   * the day being queried**: both arrive whole on all four plans, so this only
   * marks that there are more days or more hours to browse on a higher plan.
   * Which plan opens it is answered by `capacidades.ts`, where the ladder lives.
   */
  limited_by_plan: boolean;
  /** Geomagnetic activity, for the PLANET — the one figure in this envelope
   *  that is not a function of `lat`/`lon`. It carries its own `available`, so
   *  a NOAA outage costs this field and nothing else. */
  planetary_kp: PlanetaryKp;
  /** The model it was asked from and the catalogue to choose from (issue #287). */
  model: string;
  models: ForecastModel[];
  /** What the chosen model does not publish, measured. Said on screen. */
  unpublished: WeatherFactor[];
  elevation_m: number | null;
  aloft: AloftLevel | null;
  nowcast: Nowcast;
  /**
   * This is the FREE weather and not the extended one of #287 (issue #306):
   * the default model, and no air at height, density altitude or station.
   * **Never the verdict**: the window and each hour's `worst` count the wind at
   * the shoot's height on every plan. Always `false` during the closed beta.
   */
  advanced_limited_by_plan: boolean;
}

/**
 * The light of a day at a point (issue #279) — `GET /v1/geo/light`, mirroring
 * `geo.DayLightOut`. Arithmetic on the API (NOAA's method), never a provider, so
 * it has no horizon: any date, however far ahead.
 *
 * `available: false` means the point could not be placed in a civil time (the
 * product knows Spain's two zones and guesses no other). It is «we cannot say at
 * what time», never «no light». Hours are local HH:MM in `timezone`.
 */
export interface SunSample {
  time: string;
  /** Apparent elevation, refraction-corrected, degrees. */
  elevation_deg: number;
  /** Degrees clockwise from TRUE north. */
  azimuth_deg: number;
  /** Shadow length over object height; `null` with the sun down. */
  shadow_ratio: number | null;
  shadow_azimuth_deg: number | null;
}

export interface LightInterval {
  start: string;
  end: string;
  /** Which half of the day. An interval with a missing end is omitted, so the
   *  position in the list does not say it. */
  part: 'morning' | 'evening';
}

/** The light inside the shoot's slot. It INFORMS; whether a flight is a night
 *  operation is `is_night`, set by a person, and nothing here decides it. */
export interface ShootLightWindow {
  start: string;
  end: string;
  samples: SunSample[];
  starts_before_sunrise: boolean;
  ends_after_sunset: boolean;
  starts_before_civil_dawn: boolean;
  ends_after_civil_dusk: boolean;
  golden_overlap: boolean;
  blue_overlap: boolean;
}

export interface DayLight {
  available: boolean;
  lat: number;
  lon: number;
  date: string;
  timezone: string | null;
  sunrise: string | null;
  sunset: string | null;
  solar_noon: string | null;
  noon_elevation_deg: number | null;
  civil_dawn: string | null;
  civil_dusk: string | null;
  /** Morning first, evening second; an interval with a missing end is omitted. */
  golden_hours: LightInterval[];
  blue_hours: LightInterval[];
  samples: SunSample[];
  window: ShootLightWindow | null;
  /** The conventions, served so no screen keeps a copy of them. */
  golden_low_deg: number;
  golden_high_deg: number;
  blue_low_deg: number;
  source: string;
  source_url: string;
}

/**
 * A client of the production company (issue #46). Mirrors `ClientOut`.
 *
 * `project_count` and `warnings` are DERIVED: the API computes them and they are
 * never sent in a body. The CIF/NIF warning travels inside the 200 — saving
 * always works, see `aerset_domain/identity.py`.
 */
export interface Client {
  id: string;
  name: string;
  tax_id: string | null;
  contact_name: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  address: string | null;
  notes: string | null;
  /** Half the permission to name them on `/p/<slug>`. The other half is the project's. */
  show_in_portfolio: boolean;
  project_count: number;
  warnings: { campo: string; mensaje: string }[];
  created_at: string;
  updated_at: string;
}

// --- Crew and operators (issue #114) ------------------------------------------
// A commercial shoot breaks the «una persona» assumption: two pilots, an
// observer, and sometimes an operator who is not the account holder.

export type CrewRole = 'PILOT' | 'OBSERVER';

/**
 * A person one shoots with. **It is a record, not an account**: a freelance who
 * flies for one afternoon has no account and forcing them to create one is how
 * you end up with fake accounts. `user_id` ties it to an account when there is one.
 */
export interface CrewMember {
  id: string;
  first_name: string;
  first_surname: string | null;
  second_surname: string | null;
  /** Name and surnames already joined, computed on the server so the paper, the
   *  screen and the MIR payload write exactly the same thing. */
  display_name: string;
  doc_type: string | null;
  doc_number: string | null;
  province: string | null;
  phone: string | null;
  email: string | null;
  competency_cert: string | null;
  training_accreditation: string | null;
  insurance_policy: string | null;
  insurer: string | null;
  insurance_valid_until: string | null;
  user_id: string | null;
  notes: string | null;
  shoot_count: number;
  document_count: number;
  /** How many repairs are recorded as done by this person (issue #113). */
  repair_count: number;
  warnings: { campo: string; mensaje: string }[];
  created_at: string;
  updated_at: string;
}

/** AN OUTSIDE operator under whose registration number one sometimes flies. */
export interface FlightOperator {
  id: string;
  legal_name: string;
  doc_type: string | null;
  doc_number: string | null;
  registration_number: string | null;
  address: string | null;
  province: string | null;
  city: string | null;
  postal_code: string | null;
  phone: string | null;
  notes: string | null;
  warnings: { campo: string; mensaje: string }[];
  created_at: string;
  updated_at: string;
}

/** Who does what on one particular shoot. */
export interface ShootCrew {
  id: string;
  crew_member_id: string;
  /** Name and surnames already joined, for painting. */
  name: string;
  /**
   * And the surnames SEPARATELY, because the Ministry's form has three boxes:
   * putting «Ana Ruiz» into the name one and leaving the others empty fills the
   * filing in wrongly.
   */
  first_name: string;
  first_surname: string | null;
  second_surname: string | null;
  role: CrewRole;
  /** Whoever files the prior communication. At most one per shoot. */
  signs: boolean;
  doc_type: string | null;
  doc_number: string | null;
  province: string | null;
  phone: string | null;
  email: string | null;
  competency_cert: string | null;
  training_accreditation: string | null;
  insurance_policy: string | null;
  insurer: string | null;
  insurance_valid_until: string | null;
  notes: string | null;
}

/** Just enough to paint a client's list of jobs and link it. */
export interface ClientProject {
  id: string;
  title: string;
  slug: string;
  status: ProjectStatus;
  client_confidential: boolean;
  created_at: string;
}

export interface Project {
  id: string;
  slug: string;
  title: string;
  status: ProjectStatus;
  /**
   * The client as FREE TEXT from before migration 0065. Read-only: no route
   * writes it any more. The project page shows it and offers to turn it into a
   * client record (`POST /v1/projects/{id}/adopt-client`), and on adoption it
   * becomes `null`. Measured on 2026-08-12: zero rows with a value in local, stg
   * and production.
   */
  client: string | null;
  /** The client's record, or nothing. Optional on purpose. */
  client_id: string | null;
  /** This job is under NDA: the client is not named on the public page. */
  client_confidential: boolean;
  /** The name of the associated client, resolved by the API. Derived. */
  client_name: string | null;
  logline: string | null;
  storyline_md: string | null;
  created_at: string;
  updated_at: string;
}

export interface Location {
  id: string;
  name: string;
  lat: number | null;
  lon: number | null;
  environment: Environment;
  in_ctr: boolean;
  near_aerodrome: boolean;
  in_protected_area: boolean;
  /** Autonomous community (CC.AA.) for the MIR communication. */
  region: string | null;
  /** Floor of each aeronautical zone in metres AGL (ENAIRE). null = unknown. */
  ctr_floor_m: number | null;
  aerodrome_floor_m: number | null;
  notes: string | null;
  /**
   * Where the three boxes above come from (issue #260, migration 0115).
   *
   * On the way OUT and never on the way IN: it asserts something about OUR
   * measurement and not about the place, so a request body may not claim it —
   * the rule `equipment.specs_source` already carries.
   */
  conditions_source: ConditionsSource;
  /** Required by the database whenever the source is `OVERRIDE`, and forbidden
   *  otherwise: contradicting a measurement without saying why is exactly what
   *  nobody will be able to explain a year from now. */
  override_reason: string | null;
}

/** Where a location's three boxes come from. Mirrors the domain's enum. */
export type ConditionsSource = 'MANUAL' | 'MEASURED' | 'OVERRIDE';

/** What somebody drew. Declared in `lib/areas.ts`, which imports nothing and can
 *  therefore be read by the editor island as well; re-exported here so the wire
 *  types read whole. */
import type { AreaKind } from '@/lib/areas';

export type { AreaKind };

/** One area of a location's zone of operation. */
export interface LocationArea {
  id: string;
  name: string;
  kind: AreaKind;
  centre_lat: number | null;
  centre_lon: number | null;
  radius_m: number | null;
  /** `GENERATED ALWAYS AS (ST_Area(geom))`, in SQUARE metres because the column
   *  is `geography`. Never written by anybody. */
  area_m2: number;
  /** `[[lon, lat], …]`, closed. **LON FIRST**, which is what GeoJSON expects and
   *  the opposite of what a mapping library wants for a point. */
  ring: number[][];
}

/** How much of an AREA a published zone covers, and its band. */
export interface ZoneOverlap {
  name: string | null;
  identifier: string | null;
  kind: string | null;
  reasons: string | null;
  message: string | null;
  authority: string | null;
  lower_limit: string | null;
  upper_limit: string | null;
  updated_at: string | null;
  /** 0.0 … 1.0 of the AREA's surface, not of the zone's. Zero is a real answer:
   *  the query said the polygons meet, so the zone's edge runs through it. */
  coverage: number;
  band: 'edge' | 'partial' | 'whole';
}

export interface ProtectedOverlap {
  source: string | null;
  name: string | null;
  designation: string | null;
  designation_code: string | null;
  authority: string | null;
  region: string | null;
  coverage: number;
  band: 'edge' | 'partial' | 'whole';
}

/** The hardest thing that applies anywhere over the area. Never a verdict. */
export interface AreaWorstCase {
  limit_m: number;
  limit_basis: 'CATALOGUE' | 'ZONE';
  limit_zone: string | null;
  zones: number;
  worst_coverage: number;
  most_covering: string | null;
}

export interface AreaAssessment {
  id: string;
  name: string;
  area_m2: number;
  zones: ZoneOverlap[];
  protected_areas: ProtectedOverlap[];
  worst_case: AreaWorstCase;
}

/** The three boxes: what is STORED, what was MEASURED, and whether they differ. */
export interface LocationConditions {
  stored: Record<string, boolean>;
  source: ConditionsSource;
  override_reason: string | null;
  /** `null` when there was nothing to measure — no areas, or ENAIRE was dark.
   *  A section that could not be consulted must never clear a box. */
  measured: Record<string, boolean> | null;
  differs: boolean;
}

/**
 * `GET /v1/locations/{id}/assessment`.
 *
 * `available: false` means the crossing could not be performed; it is never to
 * be rendered as «no zone is on record here». `reason_key` is a KEY of
 * `AreaReason` and the words are composed at the edge, in the language of
 * whoever is reading (#226).
 */
export interface LocationAssessment {
  contract: string;
  location_id: string;
  available: boolean;
  reason_key: string | null;
  areas: AreaAssessment[];
  zones: ZoneOverlap[];
  protected_areas: ProtectedOverlap[];
  worst_case: AreaWorstCase;
  conditions: LocationConditions;
  attribution: string;
  protected_attribution: string;
  viewer_url: string;
  zones_as_of: string | null;
  protected_as_of: string | null;
}

/**
 * A place this studio already flies from that is not on any map yet (#249).
 *
 * `GET /v1/spots/suggestions`, computed live over the studio's own take-off
 * points — never a stored row, so a spot created a minute ago removes its
 * suggestion on the next load.
 *
 * **Every field here is a COUNT of the studio's own logbook.** There is no
 * verdict, no zone and no adjective about the place, and none may be added: the
 * airspace is classified when — and only when — somebody actually creates the
 * spot. See `aerset_domain/spot_suggestions.py`.
 */
export interface SpotSuggestion {
  /** The notice's `dedupe_key`, and the address of the dismiss route. */
  key: string;
  lat: number;
  lon: number;
  flights: number;
  days: number;
  first_flown_on: string;
  last_flown_on: string;
  /** Above the TAKE-OFF point, not above sea level. null = none on record. */
  max_altitude_m: number | null;
  /** «Municipio (Provincia)» from IGN. null is normal, never an error. */
  place: string | null;
  /** The weekly sweep already put this on the bell, so there is a row to silence. */
  announced: boolean;
}

/**
 * One row of «gente que has bloqueado» (App Review guideline 1.2, 0121).
 *
 * **It lives HERE and not inside `/studio/cuenta` on purpose**: a type written
 * inside the page it serves is a type `test_wire_field_names.py` cannot read,
 * which is exactly how the `/modelos` incident happened — a hand-written type
 * agreeing with whoever edited it last instead of with the wire.
 *
 * `id` is the BLOCK's id and never a user id: this API publishes none, and that
 * is what lets somebody with their public profile switched off be unblocked.
 */
export interface Block {
  id: string;
  /** Their public address, and only if the page really exists. */
  handle: string | null;
  /** How they sign, falling back to the account name — what the blocker saw. */
  name: string | null;
  created_at: string;
}

/** What «no sugerir» did, and why it could. See `SpotSuggestionDismissed`. */
export interface SpotSuggestionDismissed {
  dismissed: boolean;
  announced: boolean;
}

export type OperationType = 'VLOS' | 'EVLOS' | 'BVLOS';

/** Deterministic open-category profile for a drone (city vs countryside + needs). */
export interface OpenCategory {
  summary: string;
  subcategories: string[];
  city: string;
  field: string;
  requirements: string[];
}

/** Reference catalog: mirrors EquipmentModelOut in routes/catalog.py. Not tenant data. */
export interface EquipmentModel {
  /** Wind RESISTANCE in m/s (not top speed). null = the maker publishes none. */
  max_wind_ms: number | null;
  temp_min_c: number | null;
  temp_max_c: number | null;
  ip_rating: string | null;
  id: string;
  brand: string;
  model: string;
  category: EquipmentCategory;
  weight_g: number;
  eas_class: string | null;
  has_camera: boolean;
  source_url: string | null;
  reviewed_at: string | null;
  /** For the card, not for the engine. null = not recorded. */
  max_speed_ms: number | null;
  year_released: number | null;
  flight_time_min: number | null;
  /** Whether /v1/equipment-models/<id>/image will answer. */
  has_image: boolean;
  /** Whether /v1/equipment-models/<id>/model will answer, with the credit the
   *  licence requires beside it (issue #273). The three are null unless it does. */
  has_model: boolean;
  /** The served derivative's token — goes in the model URL as `?v=`, because
   *  the proxy serves it `immutable` and the bytes change with the key. */
  model_version: string | null;
  model_author: string | null;
  model_licence: string | null;
  model_source_url: string | null;
  /** The quarter turn the file needs so its nose points to +Z: 0, 90, 180 or 270. */
  model_yaw_deg: number;
  /** Only for drones; null for cameras/gimbals. */
  open_category: OpenCategory | null;
}

/**
 * One PAGE of the catalogue — `GET /v1/equipment-models/page` (issue #298).
 *
 * `total` counts every row matching ALL the filters (the «N resultados · página
 * X de Y» line); `shelf_counts` counts per shelf with the shelf filter LEFT OUT,
 * so each chip says what pressing it would show, and a shelf with none is absent;
 * `brands` is every brand of the whole catalogue, for the picker. Crossed with
 * `EquipmentModelsPageOut` by `test_wire_field_names.py`.
 */
export interface EquipmentModelsPage {
  items: EquipmentModel[];
  total: number;
  limit: number;
  offset: number;
  shelf_counts: Partial<Record<EquipmentCategory, number>>;
  brands: string[];
}

export interface Equipment {
  /** Manufacturer limits. null = not recorded, NEVER "no limit". */
  max_wind_ms: number | null;
  temp_min_c: number | null;
  temp_max_c: number | null;
  ip_rating: string | null;
  id: string;
  category: EquipmentCategory;
  brand: string | null;
  model: string;
  serial: string | null;
  /** The day its owner says it was bought, `YYYY-MM-DD` (issue #276). `null` =
   *  not recorded — never «bought when it was registered». */
  purchased_on: string | null;
  weight_g: number | null;
  /** The drone this belongs to: a controller, a battery, a bag. */
  parent_id: string | null;
  /** EASA class marking: C0..C6, or 'LEGACY' when it has none. */
  eas_class: string | null;
  /** The catalog row this unit was recognised as, if any. */
  catalog_model_id: string | null;
  /**
   * When its owner confirmed that THIS unit carries the physical class label
   * (issue #232). `null` = nobody has answered, and then a real `eas_class` is a
   * class inherited from the catalogue that has to be asked about again.
   *
   * The marking belongs to the aircraft and not to the model: the same reference
   * was sold before and after certification, so the catalogue can say which
   * class exists for current production and never whether your unit carries it.
   */
  class_label_confirmed_at: string | null;
  /**
   * Where `weight_g` and `eas_class` came from — the two specs the permit
   * engine reads. Derived by the API, never sent by a form: CATALOG only while
   * they are still the catalog's, USER when the operator put them there,
   * UNKNOWN for rows written before migration 0055 and for a class marking
   * inherited from the catalogue that nobody has confirmed (migration 0090).
   */
  specs_source: SpecSource;
  status: EquipmentStatus;
  /**
   * DERIVED: how many faults it has open right now (issue #113). The API counts
   * it and it is never sent in a body. It does not replace `status` nor the other
   * way round: that one is the operator's declaration, and a unit can be at the
   * workshop for its scheduled service with no fault at all.
   */
  open_repairs: number;
  /**
   * The SHORT code its label's QR carries, `<origin>/q/<code>` (issue #371). Drawn by
   * the database; seven characters of Crockford's base32.
   */
  code: string;
  /** The side of the square label its owner chose, in mm; `null` = automatic. */
  label_size_mm: number | null;
  notes: string | null;
  // UAS technical fields for the MIR communication (drones).
  registration: string | null;
  autonomy_min: number | null;
  autopilot: string | null;
  radio_band: string | null;
  color: string | null;
  lights: string | null;
  payload: string | null;
  vhf: string | null;
  transponder_s: string | null;
  emergency_equipment: string | null;
  forward_vision: string | null;
}

/**
 * `GET /v1/equipment/by-code/{code}` (issue #371): the piece a label's short code
 * names. An unknown code and another studio's code are the same 404.
 */
export interface ScannedEquipment {
  id: string;
  code: string;
  category: EquipmentCategory;
  brand: string | null;
  model: string;
  serial: string | null;
}

/**
 * What the policies ON FILE say about a unit (issue #281, migration 0142).
 *
 * The state of the BEST policy that names it; `NONE` is «ninguna póliza
 * registrada nombra esta pieza», never «no está asegurada» (#223): the product
 * knows what was filed, not what exists in a drawer. The rule is
 * `aerset_domain.insurance_coverage`, which the API applies; this screen only
 * paints it.
 */
export type CoverageState = 'VALID' | 'EXPIRING_SOON' | 'UNDATED' | 'EXPIRED' | 'NONE';

/** One `INSURANCE` paper that names the unit, copied from the document. */
export interface CoveringPolicy {
  document_id: string;
  title: string;
  /** The insurer: `documents.issuer`. */
  issuer: string | null;
  /** The policy number: `documents.doc_number`. */
  doc_number: string | null;
  expires_on: string | null;
  /** `false` while the expiry is the machine's suggestion nobody confirmed. */
  confirmed: boolean;
  /** This policy on its own against `as_of`. Never `NONE`. */
  state: CoverageState;
}

export interface InsuranceCoverage {
  state: CoverageState;
  /** The day the states were computed against, `YYYY-MM-DD` (Madrid). */
  as_of: string;
  /** Best first, then the latest expiry. Empty for `NONE`. */
  policies: CoveringPolicy[];
}

/**
 * A row of `GET /v1/equipment`: the unit plus its coverage. A separate type
 * because a SHOOT carries `Equipment` without it (`routes/shoots.py`).
 */
export interface InventoryEquipment extends Equipment {
  coverage: InsuranceCoverage;
}

/**
 * ONE label on a flight, and WHO put it there (wave 58, issue #245).
 *
 * `kind` is the whole of why this is an object and not a string: an automatic
 * label is a reading — the record said the speed was high, the sun was down, the
 * aircraft came home on its own — and a manual one is somebody's word. Flattened
 * into a list of strings the two would be indistinguishable, and the first screen
 * that offered a `×` on every chip would let a pilot delete a measurement.
 *
 * `tag` is an English KEY and never a sentence: `high_speed`, `night`,
 * `rth_battery`, and the place as `region:<code>`. The words a person reads come
 * out of the catalogue (`flightTags` in `lib/i18n`), which is what keeps a label
 * from being frozen in the language of whichever worker wrote the row. A key this
 * screen does not recognise is painted as it arrived rather than hidden: a label
 * the API added and the screen swallowed is the quiet half of every drift this
 * repository writes down.
 */
export interface FlightTag {
  tag: string;
  kind: 'auto' | 'manual';
}

export interface Flight {
  id: string;
  equipment_id: string;
  shoot_id: string | null;
  location_id: string | null;
  flown_on: string;
  place: string | null;
  start_time: string | null;
  end_time: string | null;
  duration_min: number;
  activity: string | null;
  pilot_name: string | null;
  notes: string | null;
  created_at: string;
  /**
   * What an imported log brought (issue #133). `null` across the whole block
   * means «esta fila se tecleó», which is a normal state and not a half-finished
   * import. `max_altitude_m` is above the TAKE-OFF point, never above sea
   * level.
   */
  log_source: 'LITCHI' | 'AIRDATA' | null;
  log_filename: string | null;
  track_polyline: string | null;
  track_points: number | null;
  max_altitude_m: number | null;
  max_distance_m: number | null;
  /** True once the black box holds this flight's telemetry (wave 55, #243).
   *  Published by the API next to the row; the replay link hangs off it. */
  has_telemetry?: boolean;
  /**
   * What a person called this flight and the colour they gave it (wave 56,
   * migration 0106). **`null` in both is the NORMAL state** — most rows have
   * never been renamed, and a row somebody typed by hand never will be — so
   * whoever paints them paints nothing when they are absent: the date is already
   * the name of a flight, and a placeholder where a name is not is worse than
   * the date. Read them through `flightLabel` below, which is also where the
   * colour is checked before it reaches a `style` attribute.
   */
  display_name?: string | null;
  color?: string | null;
  /**
   * The labels this flight carries (wave 58, issue #245). Absent is the normal
   * state for a row somebody typed, and an empty list is the normal state for one
   * that came out of a record the readings did not trip.
   */
  tags?: FlightTag[];
  /**
   * The battery the record named, and the inventory unit it was matched to.
   *
   * **Two fields and not one, because they answer different questions**: the
   * serial is what the black box read and it is always the truth about the
   * flight; the id is whether that serial is a unit somebody has written down in
   * Equipo. A serial with no id is the normal state of a battery nobody has
   * catalogued yet, and the row says so — collapsing them would make an
   * uncatalogued battery look like a flight with no battery at all.
   */
  battery_id?: string | null;
  battery_sn?: string | null;
}

/**
 * What a Litchi or Airdata CSV says. It is a PROPOSAL: the API has written
 * nothing, and the flight is still created by the pilot with the usual form. The
 * log says when and where; it does not say with which aircraft nor for which
 * shoot.
 */
export interface FlightImport {
  source: 'LITCHI' | 'AIRDATA';
  source_name: string;
  filename: string | null;
  flown_on: string | null;
  start_time: string | null;
  end_time: string | null;
  duration_min: number | null;
  /** The FILE carried UTC only. It describes the file and no longer the two
   *  fields above: since #254 the times are moved to the zone of the take-off
   *  point when there is one to move them to, and `times_zone` says which. */
  times_are_utc: boolean;
  /** The IANA zone `start_time` and `end_time` are expressed in, or `null` when
   *  they were left as the file wrote them (issue #254). */
  times_zone: string | null;
  max_altitude_m: number | null;
  max_distance_m: number | null;
  travelled_m: number | null;
  max_speed_kmh: number | null;
  sample_count: number;
  track_points: number;
  polyline: string | null;
  /** What the file did not carry, in Spanish and ready to show. */
  no_leido: string[];
}

/* --- The DJI record (issue #242) -------------------------------------------
 *
 * A Litchi or Airdata CSV is read INSIDE the request: `csv` is in the standard
 * library and the answer is the proposal. A DJI `.txt` cannot be, and the reason
 * is not performance — the file is AES encrypted and its keychain is asked of
 * DJI, so reading one means a call to a third party that may be slow, may be
 * rate limited and may one day be revoked. That is why the same endpoint answers
 * **202 with a job** for a DJI record and **200 with the proposal** for a CSV,
 * and why the screen polls instead of holding a request open.
 *
 * These three functions are the whole of the client contract, and they run on
 * the SERVER: the browser reaches them through the four proxies under
 * `pages/studio/vuelos/importar/`, exactly like every other studio island.
 */

/** Which reader produced the proposal. `DJI` is the one that needed a keychain. */
export type FlightImportSource = 'LITCHI' | 'AIRDATA' | 'DJI';

/** A photo the record carried embedded, as the job exposes it. */
export interface FlightImportPhoto {
  /** Served through the proxy when the bytes are not public. */
  id?: string;
  /** An already-public address, when the job publishes one. */
  url?: string;
  t_ms?: number | null;
  lat?: number | null;
  lon?: number | null;
}

/**
 * The proposal of a DJI record: everything a CSV proposes, plus what only a
 * black box knows — which aircraft it was (by SERIAL, matched against the
 * inventory), which battery, and how many photos and videos it took.
 *
 * Every field beyond the CSV's is OPTIONAL and the screen paints only what
 * arrives. That is deliberate: this type is written against the contract agreed
 * with the API before the API exists, and a screen that assumes a field lands
 * blank instead of degrading.
 */
export interface DjiFlightImport extends Omit<FlightImport, 'source'> {
  source: FlightImportSource;
  /** The aircraft of the inventory whose serial matches the record's. */
  equipment_id?: string | null;
  aircraft_sn?: string | null;
  battery_sn?: string | null;
  /** The battery of the inventory whose serial matches the record's (wave 58).
   *  Same shape as `equipment_id` one line up and for the same reason: the match
   *  is the API's to make, because the inventory is what it can read. */
  battery_id?: string | null;
  /** Battery spent over the flight, in percentage points. */
  battery_used_pct?: number | null;
  photo_count?: number | null;
  video_seconds?: number | null;
  photos?: FlightImportPhoto[];
  /**
   * Where the flight took off, PROPOSED for the form and not measured (#254):
   * the studio's own Location nearest the take-off point, or the municipality
   * IGN's CartoCiudad answers for it. Editable like every other prefilled
   * field.
   *
   * It rides on the DJI half only, and that asymmetry is deliberate: resolving
   * it needs a query, and `test_flight_log_import.py` passes `None` for the
   * session to prove the CSV half touches no database at all.
   */
  place?: string | null;
  /** Which of the two answered — `location` (a saved point of this studio) or
   *  `cartociudad` (IGN, CC BY 4.0 `scne.es`, whose credit is a licence
   *  condition and is shown beside the field). */
  place_source?: 'location' | 'cartociudad' | null;
}

/**
 * The states a read walks. `confirmed` says a flight already came out of this
 * record, which is what makes confirming twice a refusal instead of a second row
 * in somebody's logbook (`routes/logbook.py`, migration 0105).
 *
 * `duplicate` is wave 56's (#242, migration 0106): the same file hashes to a
 * record this studio already imported. It is a STATUS and not a failure, and the
 * difference is the whole of how the screen paints it — the flight exists and it
 * is theirs.
 */
export type ImportJobStatus = 'queued' | 'running' | 'done' | 'failed' | 'confirmed' | 'duplicate';

/**
 * The job that reads a DJI record.
 *
 * `error_code` is the part that matters on screen: `dji.unavailable` is DJI not
 * answering — the revocation case issue #242 made a design constraint — and it
 * gets its own sentence, because «no se pudo» tells a pilot nothing about
 * whether trying again is worth it.
 */
export interface FlightImportJob {
  job_id: string;
  status: ImportJobStatus;
  proposal?: DjiFlightImport | null;
  error_code?: string | null;
  error_message?: string | null;
  /**
   * Which flight this import became (migration 0106). Filled on `confirmed`, and
   * on a `duplicate` of a record that had ALREADY become a flight — which is what
   * lets the screen offer the logbook entry instead of a dead end.
   */
  flight_id?: string | null;
  /** The battery of the record, matched by serial to the inventory (wave 58a). */
  battery_id?: string | null;
  battery_in_inventory?: boolean;
  /**
   * On a `duplicate`, the EARLIER JOB this one repeats — never a flight. The two
   * are not interchangeable and the screen says something different for each: with
   * `flight_id` the record is already a flight and there is somewhere to go; with
   * only this, the first import is still a proposal waiting to be confirmed, and
   * sending somebody to a flight that does not exist yet would be the dead end
   * this field exists to avoid.
   */
  duplicate_of?: string | null;
}

/**
 * What became of ONE file of a batch. Three shapes, and `kind` says which — the
 * mirror of `logbook.py::FlightImportBatchItem`, field for field.
 *
 * `refused` is per FILE and that is the point of the whole route: nine good
 * records and one corrupt CSV must not come back as one refusal, because then
 * the pilot re-uploads all ten and DJI is asked nine more times for what already
 * worked.
 */
export interface FlightImportBatchItem {
  /**
   * Echoed back by the API. The screen does NOT match on it and keeps its own:
   * the order of `results` is the order of the request, and two files can
   * legitimately be called `DJIFlightRecord.txt` — dropping two cards in is
   * exactly when that happens — so matching by name would paint one record's
   * verdict onto the other's row.
   */
  filename: string | null;
  kind: 'queued' | 'proposal' | 'refused';
  job?: FlightImportJob | null;
  proposal?: DjiFlightImport | null;
  error_code?: string | null;
  error_message?: string | null;
}

/** The batch's answer: a verdict per file, plus the three counts it derives. */
export interface FlightImportBatch {
  results: FlightImportBatchItem[];
  queued: number;
  proposals: number;
  refused: number;
}

/**
 * Hand SEVERAL records to the API, in one request.
 *
 * `POST /v1/flights/import/batch` (wave 56): partial success is the normal case
 * here, so it answers **200 with a verdict per file** rather than one status for
 * all of them. The single-file route is untouched and still serves the logbook's
 * no-JavaScript CSV form (`upload<FlightImport>('/v1/flights/import')`), which is
 * why both exist.
 *
 * **Nothing is asked before the files.** This used to carry a `consent` field
 * covering the DJI records of the request; the owner retired it on 2026-09-09
 * (ADR-026's amendment 3) — you upload and we read, and the notice about what
 * the reading does lives in `/legal/privacidad`.
 *
 * **No cap is written here.** How many files fit is the API's number and it
 * arrives inside its refusal (`flight_log.too_many_files`, which names it); a
 * copy on this side is a copy that drifts, and the screen already has to paint
 * that refusal anyway.
 */
export async function importFlightLogs(
  files: File[],
  token?: string | null,
): Promise<FlightImportBatch> {
  const form = new FormData();
  for (const file of files) form.append('files', file);
  const bearer = token ?? (devAuthBypassActive ? DEV_BYPASS_TOKEN : null);
  const res = await fetch(`${API_URL}/v1/flights/import/batch`, {
    method: 'POST',
    headers: bearer ? { Authorization: `Bearer ${bearer}` } : {},
    body: form,
  });
  if (!res.ok) {
    let detail = res.statusText;
    let issues: ValidationIssue[] | null = null;
    try {
      const problem = await res.json();
      detail = problemDetail(problem, detail);
      issues = validationIssues(problem.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail, undefined, issues);
  }
  const body = (await res.json()) as FlightImportBatch;
  // A 200 with no verdicts is a refusal with no refusal in it. It throws rather
  // than leaving every row painted «propuesta lista» over nothing, which is the
  // quiet half this whole flow exists to avoid.
  if (!Array.isArray(body?.results)) throw new ApiError(res.status, res.statusText);
  return body;
}

/** How the read is going. Polled; it writes nothing. */
export function getImportJob(jobId: string, token?: string | null): Promise<FlightImportJob> {
  return api.get<FlightImportJob>(`/v1/flights/import/${jobId}`, token);
}

/** What `GET /v1/flights/import?jobs=…` answers: the jobs it FOUND, in no
 *  promised order. An id that names nothing is absent rather than an error —
 *  see the route, and see `importQueue.ts`, which matches by `job_id`. */
export interface FlightImportJobs {
  jobs: FlightImportJob[];
}

/**
 * How SEVERAL reads are going, in ONE request (wave 64, #248).
 *
 * The importer polls once a second while a card is being read, and with one
 * address per job a card of thirty-five records was thirty-five requests a
 * second — each opening a session and setting the RLS context to read one row.
 * This is the same rows, the same shape and one round trip.
 *
 * The ids travel as a REPEATED parameter (`?jobs=a&jobs=b`) because that is what
 * FastAPI parses and validates as a list: a garbled id is a 422 naming the
 * parameter instead of a split this side would have to invent.
 */
export function getImportJobs(jobIds: string[], token?: string | null): Promise<FlightImportJobs> {
  const query = jobIds.map((id) => `jobs=${encodeURIComponent(id)}`).join('&');
  return api.get<FlightImportJobs>(`/v1/flights/import?${query}`, token);
}

/** What this studio already knows about one digest. `blocked` is the API's own
 *  verdict — the file was refused for what it CONTAINS — and never this side's:
 *  which failures are the file's fault is decided in `logbook.py`, once. */
export interface FlightImportKnownItem {
  sha256: string;
  job_id: string;
  status: 'queued' | 'running' | 'done' | 'failed' | 'confirmed' | 'duplicate';
  blocked: boolean;
  error_code: string | null;
  error_message: string | null;
  flight_id: string | null;
  original_filename: string | null;
}

/** The digests this studio has seen. A file it has not seen is ABSENT. */
export interface FlightImportKnown {
  known: FlightImportKnownItem[];
}

/**
 * Which of these files have we already been sent? **Asked before the upload.**
 *
 * The digests and never the bytes: that is what saves a pilot re-uploading half
 * a card to be told `duplicate` twenty times. The hashes are computed in the
 * browser with `crypto.subtle` and are the same `sha256` the API stores on the
 * job, so the two sides compare the same number.
 */
export function knownFlightImports(
  hashes: string[],
  token?: string | null,
): Promise<FlightImportKnown> {
  return api.post<FlightImportKnown>('/v1/flights/import/known', { hashes }, token);
}

/**
 * Create the flight from a job that finished.
 *
 * The body is the same `FlightIn` the logbook form has always sent: the record
 * says when and where, it does not say for which shoot nor under which
 * commission, so a person still confirms it. What this adds over
 * `POST /v1/flights` is that the API can attach the telemetry it parked with the
 * job — which is the whole reason confirming goes through the job.
 */
export function confirmImportJob(
  jobId: string,
  body: unknown,
  token?: string | null,
): Promise<Flight> {
  return api.post<Flight>(`/v1/flights/import/${jobId}/confirm`, body, token);
}

/**
 * Does this flight have telemetry to replay?
 *
 * Written as a function over a widened type instead of a field on `Flight`
 * because `has_telemetry` is published by the API half of the black box (#243)
 * and this screen ships alongside it, not after it. When the field lands the
 * function keeps its meaning; until then it answers `false` and the logbook
 * simply offers no replay link, which is the honest degradation.
 */
export function hasTelemetry(flight: Flight): boolean {
  return flight.has_telemetry === true;
}

/**
 * The flight's own name and colour, ready to paint (wave 56, migration 0106).
 *
 * A function and not two field reads, for the same reason `hasTelemetry` is one:
 * the ABSENCE is the common case, and answering it in one place is what keeps
 * every screen from inventing its own idea of what an empty name is. An empty
 * string and a string of spaces are `null` here, because a name nobody can see
 * is not a name — and painting it would put an empty label under a date.
 */
export function flightLabel(flight: Flight): { name: string | null; color: string | null } {
  const name = typeof flight.display_name === 'string' ? flight.display_name.trim() : '';
  const color = typeof flight.color === 'string' ? flight.color.trim() : '';
  return {
    name: name || null,
    // A HEX and nothing else, because this value ends up inside a `style`
    // attribute. Astro escapes the attribute, so nothing can break OUT of it —
    // what a looser shape would allow is a second CSS property smuggled in after
    // a semicolon (`#fff; background-image: url(…)`), which is a request to a
    // third party from a studio screen. A colour we do not recognise is `null`,
    // and then the row simply carries no mark.
    color: /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(color) ? color : null,
  };
}

/**
 * Write the MANUAL labels of a flight (wave 58, issue #245).
 *
 * `PUT` and a whole list, which is the API's contract: what travels is every
 * manual label the flight is to end up with, so removing one is sending the list
 * without it. **The automatic ones are not in the body and cannot be**: they are
 * readings of the record, the API keeps them whatever this call says, and a route
 * that accepted them would be a route through which a measurement can be edited.
 *
 * What comes back is the flight's WHOLE tag list, automatic ones included, and
 * that is what the screen paints — the answer, never the request. A studio that
 * repaints its own optimism is a studio that shows a label the server refused.
 */
export function saveFlightTags(id: string, tags: string[], token?: string | null): Promise<Flight> {
  return api.put<Flight>(`/v1/flights/${id}/tags`, { tags }, token);
}

/**
 * How much one person has actually flown, off the logbook (wave 58, issue #245).
 *
 * The three windows are the shape a currency question takes — «¿ha volado en los
 * últimos noventa días?» — and they are MINUTES and not hours: an hour with a
 * remainder is a rounding decision, and the screen that paints it is where that
 * decision belongs, not the wire.
 *
 * `crew_member_id` is `null` when the name on the flights matches no record in
 * Tripulación. That is a normal state and not a gap to be filled in: the pilot of
 * a flight is a NAME somebody typed, and the product does not get to decide that
 * two spellings are one person.
 */
export interface FlightPilotHours {
  pilot_name: string;
  crew_member_id: string | null;
  /** Three FIXED windows ending at the range's `to` (wave 58b), never the range
   *  asked for — so the currency figure is the same on every screen. */
  flights_30: number;
  minutes_30: number;
  flights_90: number;
  minutes_90: number;
  flights_365: number;
  minutes_365: number;
}

/**
 * The `by_pilot` half of `GET /v1/flights/stats` (wave 58, issue #245).
 *
 * **Only that half, and no `FlightStats` interface here on purpose.** The panel
 * reads the same endpoint whole through `components/panel/flight-stats.ts`, which
 * is a NORMALISER for every figure it draws; a second full mirror of the payload
 * in this module would be two descriptions of one shape, and the day the API
 * renames a field only one of them would follow. So this reads the one branch the
 * training screen needs and leaves the rest alone.
 *
 * A payload with no `by_pilot` comes back as an EMPTY LIST and not as a throw:
 * the section that paints it says «no hay horas que contar», which is the honest
 * sentence while 58b's half of this wave is not deployed. What is NOT swallowed is
 * a request that failed — that throws, and the screen says so with a different
 * sentence, because «no pudimos leerlo» and «no hay nada» are two facts.
 */
export async function getPilotHours(token?: string | null): Promise<FlightPilotHours[]> {
  const body = await api.get<{ by_pilot?: FlightPilotHours[] }>('/v1/flights/stats', token);
  return Array.isArray(body?.by_pilot) ? body.by_pilot : [];
}

export interface MaintenanceLog {
  id: string;
  equipment_id: string;
  performed_on: string;
  kind: string | null;
  total_minutes_at: number | null;
  tasks: string | null;
  next_due_date: string | null;
  next_due_minutes: number | null;
  performed_by: string | null;
  released_by: string | null;
  notes: string | null;
  /**
   * Which fault this service came out of. `null` is the normal case: a scheduled
   * service comes out of none. It is the ONLY bridge between the fault log and
   * the next service threshold, and what moves it is still this row.
   */
  repair_id: string | null;
}

/** Accumulated airborne time for one aircraft, and whether a service is due. */
/** One firmware version an aircraft was seen with in its imported records (wave 58a). */
export interface FirmwareSighting {
  firmware: string;
  first_seen_on: string;
  last_seen_on: string;
  flights: number;
}

export interface AircraftHours {
  equipment_id: string;
  total_minutes: number;
  flights: number;
  next_due_date: string | null;
  next_due_minutes: number | null;
  service_due: boolean;
  /** The split the black box makes possible: minutes read from a record vs typed by hand. */
  from_log_min: number;
  typed_min: number;
  from_log_flights: number;
  firmware_seen: FirmwareSighting[];
}

/**
 * ONE flight of one pack, as `battery_health.py` publishes it.
 *
 * Every measured field is optional and they go missing INDEPENDENTLY — a record
 * whose raw half did not arrive carries the spread and the temperature and no
 * cycles at all (measured: 1 of the owner's 35 records has no `SmartBatteryStatic`).
 * Volts, because the stored column is `numeric(4,3)`; the screen reads millivolts
 * and `components/equipment/battery-health.ts` is the only place that converts.
 */
export interface BatteryFlightPoint {
  flight_id: string;
  flown_on: string;
  display_name: string | null;
  duration_min: number;
  cycles: number | null;
  full_capacity_mah: number | null;
  designed_capacity_mah: number | null;
  /** DERIVED by the API, never stored: `full / designed`. `null` and never 0. */
  health_pct: number | null;
  max_cell_deviation_v: number | null;
  max_temperature_c: number | null;
}

/**
 * How one pack is ageing — `GET /v1/equipment/{id}/battery-health`.
 *
 * **Declared here on purpose, and this is why.** For a whole wave the only
 * description of this payload was the normaliser in
 * `components/equipment/battery-health.ts`, which had been written before the route
 * existed and read a `summary` object and millivolt field names that the API never
 * sent. Nothing went red: a normaliser returns its own interfaces, so `astro check`
 * was content, and the block simply printed «todavía no consta nada» over every
 * battery in every studio. Declaring the wire HERE is what puts it inside
 * `packages/shared-domain/tests/test_wire_field_names.py`, which crosses these
 * names against the Pydantic model field by field.
 *
 * It joins on `flights.battery_id` — the stored claim — so a pack registered AFTER
 * its records were imported answers zero flights. That is by design and the list
 * below is where the difference is visible.
 */
export interface BatteryHealthReading {
  equipment_id: string;
  /** As the INVENTORY has it typed, not as the record wrote it. */
  serial: string | null;
  brand: string | null;
  model: string;
  flights: number;
  total_minutes: number;
  cycles: number | null;
  full_capacity_mah: number | null;
  designed_capacity_mah: number | null;
  health_pct: number | null;
  cell_deviation_first_v: number | null;
  cell_deviation_last_v: number | null;
  cell_deviation_trend_v: number | null;
  cell_deviation_worst_v: number | null;
  max_temperature_c: number | null;
  cell_deviation_alert: boolean;
  health_alert: boolean;
  /** The two thresholds TRAVEL, so no screen carries a fourth copy of a number
   *  this product measured once over thirty-five real records. */
  cell_deviation_threshold_v: number;
  health_threshold_pct: number;
  series: BatteryFlightPoint[];
}

/**
 * One pack the flight records name, registered or not.
 *
 * The two identifiers are kept apart: `battery_sn` is what the aircraft wrote down
 * — a measurement, always there — and `equipment_id` is the inventory row whose
 * typed serial folds equal to it RIGHT NOW, which is a claim and is `null` for a
 * pack that flew a hundred times and nobody ever registered.
 */
export interface BatterySeen {
  battery_sn: string;
  /** `null` is «vista en los registros, no en el inventario»: a normal state, and
   *  the screen offers to add it rather than creating anything (#78, #134). */
  equipment_id: string | null;
  name: string | null;
  flights: number;
  total_minutes: number;
  first_flown_on: string;
  last_flown_on: string;
  /**
   * How many of those flights carry the STORED link. Equal to `flights` for a pack
   * registered before its records were confirmed and 0 for one registered after —
   * nothing rewrites `flights.battery_id`. When the two differ, that difference is
   * exactly what `GET /equipment/{id}/battery-health` cannot see.
   */
  linked_flights: number;
  cycles: number | null;
  full_capacity_mah: number | null;
  designed_capacity_mah: number | null;
  health_pct: number | null;
  cell_deviation_first_v: number | null;
  cell_deviation_last_v: number | null;
  /** `last - first`, and only with at least TWO measurements. */
  cell_deviation_trend_v: number | null;
  cell_deviation_worst_v: number | null;
  max_temperature_c: number | null;
  cell_deviation_alert: boolean;
  health_alert: boolean;
}

/** `GET /v1/equipment/batteries` — newest flight first. */
export interface BatteriesSeen {
  batteries: BatterySeen[];
  /** Packs beyond the cap, published rather than dropped quietly. */
  omitted: number;
  /** How many of `batteries` are not in the inventory, counted by the API so two
   *  screens cannot count «not registered» two ways. */
  not_in_inventory: number;
  cell_deviation_threshold_v: number;
  health_threshold_pct: number;
}

export type RepairedBy = 'OPERATOR' | 'CREW' | 'WORKSHOP';

/** A part that went into a repair. */
export interface RepairPart {
  id: string;
  description: string;
  /** The part when it is inventory with its own record. `null` is the norm. */
  part_equipment_id: string | null;
  serial: string | null;
  /** DERIVED: the name of that record, resolved by the API. */
  part_equipment_name: string | null;
}

/**
 * A fault and what was done about it (issue #113). It is NOT a maintenance
 * entry: that is planned, this happens. And it moves no threshold on its own —
 * the case of the workshop that takes the chance to do the service is recorded
 * as a service, with `MaintenanceLog.repair_id` saying where it came from.
 */
export interface Repair {
  id: string;
  equipment_id: string;
  reported_on: string;
  /** `null` = open, and that is all the state that is needed. */
  closed_on: string | null;
  failure: string;
  work_done: string | null;
  repaired_by: RepairedBy;
  crew_member_id: string | null;
  workshop: string | null;
  /** In euro CENTS. */
  cost_cents: number | null;
  invoice_ref: string | null;
  /**
   * «Esta reparación cambió el peso o el marcado de clase declarados.» It does
   * NOT write them: the permit engine reads them and they have a single writer,
   * which also derives `specs_source`. This sends you to fix them where they
   * are fixed.
   */
  affects_specs: boolean;
  notes: string | null;
  created_at: string;
  updated_at: string;
  parts: RepairPart[];
  /** DERIVED: the API computes them and they are never sent in a body. */
  open: boolean;
  equipment_name: string | null;
  crew_member_name: string | null;
}

export interface PermitRequest {
  id: string;
  rule_code: string;
  title: string;
  authority: string;
  status: PermitStatus;
  deadline: string | null;
  submitted_at: string | null;
  reference: string | null;
  notes: string | null;
  /**
   * Aircraft facts THIS requirement rested on that Aerset did not verify.
   * Frozen when the requirement was computed, so a procedure already filed
   * keeps the caveat it was filed under.
   */
  unverified_inputs: SpecFact[];
}

/** `GET /v1/locations/probe` (#309): the point, read before it is saved. */
export interface LocationProbe {
  lat: number;
  lon: number;
  place: {
    name: string | null;
    municipality: string | null;
    province: string | null;
    region_code: string | null;
  } | null;
  environment_hint: string | null;
  available: boolean;
  measured: { in_ctr: boolean; near_aerodrome: boolean; in_protected_area: boolean } | null;
  ctr_floor_m: number | null;
  aerodrome_floor_m: number | null;
  zones: {
    name: string | null;
    lower_limit: string | null;
    upper_limit: string | null;
    kind: string | null;
  }[];
  protected_areas: { name: string | null; designation: string | null; authority: string | null }[];
  zones_attribution: string;
  protected_attribution: string;
}

/**
 * The filings whose letter (or portal text) the API can write (#313). Mirrors
 * `authority_mail.DRAFTABLE_RULES`; `test_permit_draft_route.py` crosses them.
 */
export const DRAFTABLE_RULES: ReadonlySet<string> = new Set([
  'PROTECTED_AREA_AUTH',
  'AERODROME_PROXIMITY',
  'CTR_COORDINATION',
]);

/** `GET /v1/shoots/{id}/permits/{request_id}/draft` (#313). */
export interface PermitDraft {
  request_id: string;
  rule_code: string;
  channel: 'email' | 'portal';
  to: string | null;
  to_name: string | null;
  portal_url: string | null;
  form_url: string | null;
  subject: string;
  body: string;
  missing: string[];
  missing_labels: string[];
  sources: { label: string; url: string }[];
}

export interface ChecklistItem {
  id: string;
  label: string;
  section: ChecklistSection;
  state: ChecklistState;
  sort: number;
}

export interface Shoot {
  id: string;
  project_id: string;
  location_id: string;
  scheduled_date: string;
  is_night: boolean;
  status: ShootStatus;
  notes: string | null;
  /** Operation details for the MIR communication. */
  start_time: string | null;
  end_time: string | null;
  max_height_m: number | null;
  operation_type: OperationType | null;
  /** Which operator it flies under. `null` = the account holder, which is the
   *  usual thing and almost everybody's case. */
  operator_id: string | null;
  operator_name: string | null;
  operator_registration: string | null;
  project_title: string;
  location_name: string;
  equipment: Equipment[];
  /** Who does what. Empty = no crew, and then the default pilot from the MIR
   *  settings applies. */
  crew: ShootCrew[];
  permit_requests: PermitRequest[];
  checklist_items: ChecklistItem[];
  /**
   * Every tracked aircraft fact of this shoot that Aerset did not verify,
   * whether or not a rule fired on it — a hand-typed class marking can keep a
   * BLOCKING rule from firing at all, and then no request would carry it.
   */
  unverified_specs: SpecFact[];
  /**
   * The assigned units that are broken or retired today, already worded by the
   * API (issue #113). It WARNS, it does not block: fixing something that same
   * morning and not having closed the report yet is normal, and a product that
   * stops people working is a product that gets filled in badly.
   */
  equipment_warnings: string[];
  /**
   * What is published over the AREAS of this shoot's location (wave 65c) — the
   * location's own assessment, served by the shoot so this page does not have to
   * ask a second time and get a second answer.
   *
   * **Only `GET /v1/shoots/{id}` fills it**, because it crosses polygons and
   * asks ENAIRE: `null` on a listing means «not asked», and on the detail it
   * means the crossing could not be made. Neither is «nothing is published» —
   * that is what the assessment's own `available` and its empty lists say.
   */
  zone_of_operation: LocationAssessment | null;
  /** Where the shoot's location is, in decimal degrees (wave 70); `null` when it
   *  was never pinned. Read since #305 to print the take-off point beside the
   *  coverage map. */
  location_lat: number | null;
  location_lon: number | null;
  /**
   * What the crew needs a mobile network FOR at the pilot's point (issue #305).
   * Empty = not said. It only changes what the shoot REMINDS the pilot of: never
   * an engine input, never a traffic-light layer. Written through
   * `PUT /v1/shoots/{id}/connectivity`, never through the shoot's PATCH.
   */
  connectivity_needs: ConnectivityNeed[];
  /** After the shoot, what the pilot found, and their private note. */
  mobile_coverage_observed: CoverageObserved | null;
  mobile_coverage_note: string | null;
  /** The ministry's official map, centred on the point when there is one. */
  mobile_coverage_map: CoverageMap;
}

// --- Mobile coverage, phase 1 (issue #305) -----------------------------------
// Mirrors `CoverageMapOut` in apps/api/.../routes/shoots.py. A LINK to the
// ministry's map and the facts to cite it — never coverage data of ours.

/** One page of the ministry's map (`5G` or `4G`) and its address. */
export interface CoverageMapLink {
  technology: string;
  url: string;
}

export interface CoverageMap {
  links: CoverageMapLink[];
  /** `false` = the location has no coordinates: the links open the national view. */
  centred: boolean;
  /** The map's name as the ministry prints it — a proper noun, not translated. */
  name: string;
  publisher: string;
  /** ISO date the operators' declarations refer to. */
  data_as_of: string;
  source_page: string;
  /** ISO date the centred address was last checked in a browser. */
  measured_on: string;
}

// --- Viability (issue #278) -------------------------------------------------
// Mirrors `ShootViabilityOut` in apps/api/.../routes/shoots.py. ADVICE, never a
// permission: `NOTHING_FLAGGED` is a statement about eight sources at their dates.

/** The five states, worst first. The labels are the interface's (`studioShoot.viability`). */
export type ViabilityState =
  | 'BLOCKED_BY_SOURCES'
  | 'PAPERWORK_PENDING'
  | 'CONDITIONS'
  | 'UNKNOWN'
  | 'NOTHING_FLAGGED';

export type ViabilityLayerKey =
  | 'paperwork'
  | 'airspace'
  | 'infrastructure'
  | 'protected_areas'
  | 'a3_areas'
  | 'notam'
  | 'weather'
  | 'geomagnetic'
  | 'gnss';

export type ViabilitySource =
  | 'aerset_catalogue'
  | 'enaire_zones'
  | 'miteco_iepnb'
  | 'enaire_notam'
  | 'open_meteo'
  | 'noaa_swpc'
  | 'celestrak'
  | 'enaire_infrastructure'
  | 'catastro_inspire';

export interface ViabilityLayer {
  layer: ViabilityLayerKey;
  state: ViabilityState;
  /** `false` = the source could not be consulted; the state is then UNKNOWN. */
  available: boolean;
  reason_key: string;
  /** Already composed by the API in the reader's language. */
  reason: string;
  source: ViabilitySource;
  /** When WE asked. */
  checked_at: string | null;
  /** The source's own date for what it answered (ENAIRE edit, MITECO vintage…). */
  published: string | null;
}

export interface ShootViability {
  contract: string;
  shoot_id: string;
  scheduled_date: string;
  state: ViabilityState;
  /** The layers that could not speak — never hidden behind the overall state. */
  unknown_layers: ViabilityLayerKey[];
  layers: ViabilityLayer[];
  checked_at: string;
  /**
   * The forecast the weather row was judged on, served whole so the page paints
   * its hour-by-hour panel from it instead of asking Open-Meteo a second time.
   * `null` when there was no forecast to ask for or the provider was braked.
   */
  forecast: WeatherForecast | null;
  /**
   * The GNSS sky the seventh row was judged on (issue #288), served whole for the
   * same reason as `forecast`: the page paints its GNSS section from it, so one
   * render is one computation and at most one terrain call. `null` without
   * coordinates.
   */
  gnss: GnssLookup | null;
}

// --- GNSS: satellites in view and DOP (issue #288) ---------------------------
// Mirrors `GnssLookup` and its parts in apps/api/.../routes/geo.py. NOTHING is
// computed on this side: the orbits are propagated on the API.

export type GnssConstellation = 'GPS' | 'GALILEO' | 'GLONASS' | 'BEIDOU';

export interface GnssHour {
  /** HH:MM in the civil time of the point. */
  time: string;
  /** Above the mask and not hidden by the terrain, per constellation. */
  counts: Record<GnssConstellation, number>;
  total: number;
  hidden_by_terrain: number;
  /** `null` = no fix (fewer than four satellites or a degenerate geometry). */
  pdop: number | null;
  hdop: number | null;
  vdop: number | null;
}

export interface GnssSatellite {
  constellation: GnssConstellation;
  norad_id: number;
  /** As CelesTrak publishes it: data, never translated. */
  name: string;
  azimuth_deg: number;
  elevation_deg: number;
  hidden_by_terrain: boolean;
}

export interface GnssSkyPlot {
  time: string;
  satellites: GnssSatellite[];
}

export interface GnssTerrain {
  /** `plan` (#306): asked for, and the terrain is not in this plan — open sky. */
  status: 'applied' | 'off' | 'rate_limited' | 'unavailable' | 'plan';
  horizon_deg: number[];
  azimuth_step_deg: number;
  distances_m: number[];
  resolution_m: number;
  source: string;
}

export interface GnssLookup {
  available: boolean;
  reason: 'ok' | 'no_elements' | 'stale' | 'beyond_horizon' | 'no_zone';
  lat: number;
  lon: number;
  date: string;
  timezone: string | null;
  mask_deg: number;
  constellations: GnssConstellation[];
  hours: GnssHour[];
  sky: GnssSkyPlot | null;
  worst_time: string | null;
  worst_pdop: number | null;
  no_fix_time: string | null;
  fewest: number | null;
  terrain: GnssTerrain;
  fetched_at: string | null;
  orbits_epoch: string | null;
  /** OURS, never a norm's — printed next to the figures. */
  pdop_threshold: number;
  min_satellites: number;
  horizon_days: number;
  source: string;
  source_url: string;
}

// --- Agent briefing (F6) ------------------------------------------------------
// Mirrors BriefingResponse in apps/api/.../routes/agent.py. The deterministic
// engine decides WHAT paperwork a flight needs; this only explains and cites.

export interface Citation {
  n: number;
  source: string;
  title: string;
  url: string | null;
  doc_type: string | null;
  vintage: string | null;
}

export interface Briefing {
  answer: string;
  backend: string;
  citations: Citation[];
  context: Record<string, unknown>;
  disclaimer: string;
}

export interface PortfolioPiece {
  id: string;
  slug: string;
  title: string;
  summary: string | null;
  video_provider: 'YOUTUBE' | 'VIMEO';
  video_id: string;
  thumbnail_url: string | null;
  credits_md: string | null;
  project_id: string | null;
  published: boolean;
  sort: number;
  /**
   * What `thumbnail_url` weighs and when it was weighed (issue #140).
   *
   * `null` is **not measured**, and not «está bien»: there are servers that do
   * not give a `Content-Length` and refuse `Range`, and every row written before
   * the frontier existed is born like that. It comes out of the API and is not
   * accepted in a request body — it is a claim about what WE measured.
   */
  thumbnail_bytes: number | null;
  thumbnail_checked_at: string | null;
  /**
   * The name of the client the piece was made for, **only if both switches
   * allow it** (the client's record and the project). `null` is «no se nombra»,
   * which is the default state of the whole product.
   *
   * The API computes it with the SAME function for the studio and for the public
   * page, so what is seen here is literally what goes out.
   */
  client_name: string | null;
}

/**
 * The weight of a tenant's showcase, according to `/v1/studio/thumbnails`.
 *
 * It only counts the OWN thumbnails: the ones deduced from the provider are not
 * stored in any row and are the good case (82 KB on average, measured over 12
 * real videos). `max_bytes` is stated by the server so that there is no copy of
 * the cap here that could drift from the one that really rejects — same rule as
 * `image_limits` in the catalogue, and for the same reason: this warns, it does
 * not validate.
 */
export interface ThumbnailReport {
  max_bytes: number;
  own: number;
  measured: number;
  over_cap: number;
  unmeasured: number;
  /** The sum of what was measured; with `unmeasured > 0` it is a floor. */
  total_bytes: number;
}

/** The weight as it is written in Spanish. Mirrors `thumbnails.human_bytes` in the API. */
export function humanWeight(n: number): string {
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1).replace('.', ',')} MB`;
  return `${Math.round(n / 1024)} KB`;
}

// --- Public portfolio (no auth) ----------------------------------------------
// Mirrors PieceOut / PublicProfile in apps/api/.../routes/portfolio.py.

export interface PublicPiece extends PortfolioPiece {
  created_at: string;
  updated_at: string;
}

export interface PublicProfile {
  tenant_id: string;
  name: string;
  slug: string;
  headline: string | null;
  bio_md: string | null;
  contact_email: string | null;
  location_label: string | null;
  pieces: PublicPiece[];
}

/**
 * Provider thumbnail fallback. ADR-004: thumbnails come from the provider.
 *
 * `maxresdefault` is 1280x720 — natively 16:9, which is the frame the grid
 * uses. `hqdefault` is 480x360, so it is 4:3 and gets cropped: every card was
 * throwing away the top and bottom of the shot. Not every upload has a
 * maxres derivative, hence `pieceThumbnailFallback` for the onerror path;
 * `mqdefault` always exists and is also 16:9, just smaller.
 */
export function pieceThumbnail(piece: PortfolioPiece): string | null {
  if (piece.thumbnail_url) return piece.thumbnail_url;
  if (piece.video_provider === 'YOUTUBE' && piece.video_id) {
    return `https://i.ytimg.com/vi/${encodeURIComponent(piece.video_id)}/maxresdefault.jpg`;
  }
  return null;
}

/**
 * 16:9 and always present, for when maxresdefault is missing.
 *
 * Missing is not a clean 404 in the browser: i.ytimg.com answers with a 120x90
 * grey placeholder that loads successfully, so `onerror` never fires. The
 * consumer detects it by size on `load` instead — anything 120px wide or less
 * is the placeholder, never a real frame.
 */
export function pieceThumbnailFallback(piece: PortfolioPiece): string | null {
  if (piece.thumbnail_url) return null;
  if (piece.video_provider === 'YOUTUBE' && piece.video_id) {
    return `https://i.ytimg.com/vi/${encodeURIComponent(piece.video_id)}/mqdefault.jpg`;
  }
  return null;
}

// --- Operational checklists ---------------------------------------------------
// Distinct from the permit checklist: that one is DERIVED by the engine and must
// not be edited, this one is a template the operator runs in the field. The
// `origin` discriminator is what stops evaluate_shoot from deleting these.

export type ChecklistOrigin = 'ENGINE' | 'OPERATIONAL';
export type ChecklistKind = 'PREFLIGHT' | 'POSTFLIGHT' | 'PRESHOOT';

/**
 * What backs one checklist line (issue #229).
 *
 * `OPERATIONAL` is an operating criterion — ours or the tenant's — and is shown
 * as one. `SOURCED` promises a published text and then always travels with its
 * `source_url` and the `reviewed_at` we read it on, the discipline of
 * `permit_rules`. The three house checklists are `OPERATIONAL` end to end.
 */
export type ChecklistBacking = 'OPERATIONAL' | 'SOURCED';

export interface ChecklistTemplateItem {
  /** Stable identifier of the line — what the tenant's switch keys on. */
  key: string;
  section: string;
  label: string;
  sort: number;
  backing: ChecklistBacking;
  source_url: string | null;
  reviewed_at: string | null;
  /** This tenant has switched this house line off. Computed per request. */
  disabled_by_tenant: boolean;
}

export interface ChecklistTemplate {
  id: string;
  kind: ChecklistKind;
  title: string;
  description: string | null;
  /** Platform-provided templates are global; a tenant may add its own. */
  is_global: boolean;
  items: ChecklistTemplateItem[];
}

/**
 * An instantiated operational item. Its `section` is free text — the operator's
 * own block name — which is why it cannot reuse `ChecklistItem.section`: that
 * one is the engine's fixed `ChecklistSection` enum and could never hold
 * "Revisiones de seguridad".
 */
export interface OperationalChecklistItem {
  id: string;
  label: string;
  section: string;
  state: ChecklistState;
  sort: number;
  origin: ChecklistOrigin;
  /**
   * Frozen on the row when the template was copied, so a list ticked in the
   * field keeps saying what backed it on the day it was run. `null` only on
   * engine rows, whose provenance lives on the permit rule they came from.
   */
  backing: ChecklistBacking | null;
  source_url: string | null;
  reviewed_at: string | null;
  /**
   * The template line this was copied from; `null` when it was typed into this
   * shoot by hand. Namespaced by moment (`preflight.`, `postflight.`,
   * `preshoot.`), which is how a screen tells the three apart without the row
   * carrying the template's kind.
   */
  item_key: string | null;
}

// --- ENAIRE airspace ----------------------------------------------------------
// `available: false` means ENAIRE could not be reached — never "no zones".
// `applies_at_height: null` means undecidable (an AMSL floor needs terrain
// elevation we do not have) and must be shown as "check", never as "clear".

/**
 * Who to coordinate with for one zone, as ENAIRE publishes it (ED-318
 * `Authority`). Most zones publish nothing — measured coverage is phone on 488
 * and email on 564 of 1679 aeronautical zones — so **absence is the normal
 * state** and the UI shows a blank rather than treating it as a problem.
 */
export interface ZoneContact {
  authority: string | null;
  service: string | null;
  /** Already split: ENAIRE packs several into one `;`-separated field. */
  phones: string[];
  emails: string[];
  url: string | null;
}

/**
 * ENAIRE's live contact frequency for an airspace — ONE per CTR, and often not
 * the one an operator monitors (Santander publishes TWR here while the useful
 * one is APP). The full table lives on {@link Aerodrome.frequencies}.
 *
 * `notation` is null when it could not be stated. Render the bare number then;
 * a wrong label on a frequency is worse than no label.
 */
export interface RadioFrequency {
  ident: string | null;
  name: string | null;
  service: string | null;
  value: string;
  /** 'MHZ' | 'CHANNEL' | null. A CHANNEL is an 8.33 kHz designator, NOT the
   *  carrier: channel 118.105 transmits on 118.100 MHz. Label it as such. */
  notation: string | null;
  airspace: string;
}

/** One surveyed obstacle: mast, crane, chimney, tall building, even a tree. */
export interface Obstacle {
  /** Building · Antenna · Crane · Chimney · Tree · Pole · Transmission Line … */
  kind: string | null;
  name: string | null;
  /** Elevation of its TOP above sea level, metres, same datum as AMSL floors. */
  top_m: number | null;
  /** The structure's own height above its base, metres. */
  height_m: number | null;
  distance_m: number | null;
  lighted: boolean | null;
  marked: boolean | null;
  /**
   * Metres its top stands ABOVE the flight ceiling. Positive = you cannot
   * overfly it; negative = your clearance over it. null when there is no
   * planned height or no terrain figure. Deliberately a number, not a flag.
   */
  above_ceiling_m: number | null;
}

/**
 * **AN EMPTY LIST IS NOT A CLEAR SKY, and the UI must never say it is.** ENAIRE
 * surveys obstacles around aerodromes plus a thin scatter of named structures:
 * 379 within 2 km of central Bilbao, exactly 1 in rural León. There is no way to
 * tell "surveyed and clear" from "never surveyed".
 */
export interface Obstacles {
  available: boolean;
  radius_m: number;
  /** True count inside the radius. `obstacles.length < total` = truncated. */
  total: number;
  obstacles: Obstacle[];
}

export interface AirspaceZone {
  name: string | null;
  identifier: string | null;
  kind: string | null;
  reasons: string | null;
  message: string | null;
  lower: number | null;
  lower_reference: string | null;
  upper: number | null;
  upper_reference: string | null;
  contact: ZoneContact | null;
  updated: string | null;
  applies_at_height: boolean | null;
  /**
   * Zone outline as `[[[lon, lat], ...], ...]` — one entry per ring, holes
   * included. **Longitude first**, which is what ENAIRE and GeoJSON use and the
   * reverse of what a mapping library wants for a point; swapping them plots
   * Spain into the Indian Ocean without raising anything.
   *
   * Only present when the request asked for `geometry=true`; null otherwise, so
   * the common "does this apply to me" call stays small.
   */
  rings: number[][][] | null;
}

/** APPLIES / OUTSIDE / UNKNOWN. UNKNOWN is not a third state to round down:
 *  it means we could not decide, and it must be shown like APPLIES. */
export type NotamVerdict = 'APPLIES' | 'OUTSIDE' | 'UNKNOWN';

export interface NotamArea {
  notam_id: string | null;
  aerodrome: string | null;
  valid_from: string | null;
  valid_to: string | null;
  /** Item D verbatim, UTC. `0800-2100`, but also `SR-SS` or a day list. */
  daily_schedule: string | null;
  text: string | null;
  /** Items F and G verbatim: `GND`, `SFC`, `00120M AGL`, `FL065`. These carry
   *  the unit and the vertical reference, so these are what gets shown. */
  lower_text: string | null;
  upper_text: string | null;
  /** Q-line limits in FEET, rounded outward — item G `00100M AGL` arrives as
   *  400. Never render them as metres. */
  lower_ft: number | null;
  upper_ft: number | null;
  /** False only when the published period, schedule or floor puts this NOTAM
   *  out of reach of the planned flight. Undecidable stays true. */
  applies: boolean;
  period: NotamVerdict;
  schedule: NotamVerdict;
  height: NotamVerdict;
  /** Why it was kept, or why it was set aside — already composed, in the
   *  language of whoever asked (issue #226). The engine answers with facts and
   *  a key; the API turns them into these sentences. */
  notes: string[];
}

export interface AirspaceLookup {
  available: boolean;
  lat: number;
  lon: number;
  zones: AirspaceZone[];
  notams: NotamArea[];
  /**
   * Empty is the common case — only 20 of the 48 published CTRs carry a
   * frequency — and it is also what an unreachable source returns. Neither is
   * something the operator can act on, so both render as "not published".
   */
  frequencies: RadioFrequency[];
  /**
   * Ground elevation used to resolve AMSL floors, metres. null means it could
   * not be fetched and those zones stay undecidable. It is a 90 m-grid estimate
   * (Copernicus DEM GLO-90), so show it — the operator must be able to see the
   * figure the verdict rests on and overrule it.
   */
  terrain_elevation_m: number | null;
  terrain_attribution: string;
  obstacles: Obstacles;
  attribution: string;
  viewer_url: string;
}

// --- Documents ----------------------------------------------------------------

export type DocumentCategory = 'PILOT' | 'FLIGHT_PERMIT';

export interface OperatorDocument {
  id: string;
  category: DocumentCategory;
  kind: string;
  title: string;
  /** Whose paper this is (issue #114). `null` = the operator's or unassigned.
   *  A PERSONAL qualification without this backs no pilot of a shoot that has a
   *  crew: see `aerset_domain/dossier.py`. */
  crew_member_id: string | null;
  holder: string | null;
  /** Who issues it: the company on an insurance, the authority on the rest. */
  issuer: string | null;
  doc_number: string | null;
  issued_on: string | null;
  expires_on: string | null;
  filename: string;
  content_type: string | null;
  size_bytes: number | null;
  /** PENDING | DONE | FAILED | SKIPPED. A failure never blocks an upload. */
  ocr_status: string;
  ocr_extracted: Record<string, unknown> | null;
  /** Until true, the dates are a machine suggestion and must be shown as such. */
  confirmed: boolean;
  notes: string | null;
  created_at: string;
  /**
   * The pieces of kit this paper NAMES (issue #281). Only an `INSURANCE` carries
   * any; set with `PUT /v1/documents/{id}/equipment`, never with the PATCH.
   */
  covered_equipment_ids: string[];
}

/** The body and the answer of `PUT /v1/documents/{id}/equipment`: the WHOLE set. */
export interface CoveredEquipment {
  equipment_ids: string[];
}

export interface ExpiringDocument {
  id: string;
  title: string;
  kind: string;
  expires_on: string;
  days_left: number;
  confirmed: boolean;
  /** The first upcoming shoot this document does NOT cover. */
  blocks_shoot_on: string | null;
}

// --- Notifications ------------------------------------------------------------
// Written by the scheduled jobs, read here. Nothing auto-dismisses: a warning
// that vanishes on sight was never delivered.

export interface AppNotification {
  id: string;
  kind: string;
  severity: 'INFO' | 'WARN' | 'CRITICAL';
  title: string;
  body: string | null;
  href: string | null;
  created_at: string;
  read_at: string | null;
}

/** Counted by the API, not by the caller: the nav badge renders on pages that
 *  never load the list, and the list itself is capped. */
export interface NotificationSummary {
  unread: number;
  total: number;
}

/** What offers a PERSON asks the job board to alert them about (#231, F3). Empty
 *  arrays mean «all of them»; both flags born off. Read and written at
 *  `/v1/bolsa/alertas`. */
export interface JobAlertPrefs {
  active: boolean;
  email_channel: boolean;
  regions: string[];
  operation_types: OperationType[];
  include_night: boolean;
  min_notice_days: number | null;
}

/** What would reach this person TODAY with the criteria they have saved
 *  (#231, F3), from `GET /v1/bolsa/alertas/coincidencias`. `active` travels
 *  beside the count because they answer different questions: how many FIT and
 *  whether any would ARRIVE. `scanned === limit` means the count is a floor. */
export interface JobAlertMatches {
  active: boolean;
  count: number;
  scanned: number;
  limit: number;
  postings: JobPosting[];
}

/** Why THIS advert would reach this person, or why it would not (#231, F3),
 *  from `GET /v1/bolsa/tablon/{id}/aviso`. The sentences are composed by the API
 *  in the READER's language and restate a criterion they wrote and a fact the
 *  advert published — never a verdict about anybody's flight (#223). */
export interface JobAlertReason {
  active: boolean;
  matched: boolean;
  reasons: string[];
}

// --- Job board (issue #231, F2) ----------------------------------------------
// The community job board: a studio publishes that a shoot needs a pilot, pilots
// apply, and accepting reveals both sides' contacts and the exact detail. The
// whole policy is `aerset_domain/job_board.py`; these are the wire shapes the
// screens read from `/v1/bolsa/*`. DARK-LAUNCHED behind `JOB_BOARD_UI`.

/** draft → published → closed | filled | expired. */
export type PostingStatus = 'draft' | 'published' | 'closed' | 'filled' | 'expired';

/** A posting, by COPY. Born WITHOUT the pin and WITHOUT the exact schedule: the
 *  zone is the autonomous community and nothing finer, and the workload is a
 *  summary («trabajo de X horas»). The exact detail travels only in the reveal. */
export interface JobPosting {
  id: string;
  status: PostingStatus;
  flight_date: string;
  /** The WORKLOAD as a summary, never a calendar. */
  work_hours: number | null;
  at_night: boolean;
  operation_type: OperationType | null;
  max_height_m: number | null;
  /** The zone: an autonomous community. There is no coordinate to leak. */
  region: string;
  environment: string | null;
  /** The requested slots, as `CATEGORY:KIND` strings. */
  required_slots: string[];
  /** Their Spanish names, so no screen writes a second table of them. */
  required_labels: string[];
  /** 'PRODUCTORA' | 'PILOTO' — who answers to the authority. */
  operated_by: string;
  description: string | null;
  published_at: string | null;
  closed_at: string | null;
  expires_on: string | null;
  created_at: string;
  /** How many people applied. Only served to the offering studio. */
  applications: number | null;
  /** The shoot it was copied from — a TRACE, with no foreign key behind it, and
   *  served ONLY to the offering studio, like the count above. It is what lets
   *  the accept form prefill the reveal instead of asking for a point the studio
   *  already has. */
  source_shoot_id: string | null;
}

/** One archived paper described in a candidate's projection. Describes a file,
 *  never judges it (#223): the sentence says «tiene archivado…», never «cumple». */
export interface ProjectionSlot {
  slot: string;
  label: string;
  present: boolean;
  expires_on: string | null;
  provenance: string | null;
  /** The sentence that is printed. */
  sentence: string;
}

/** Exactly what applying would copy, with the consent sentence underneath. This
 *  IS the opt-in: the consent is the sending, with the content in front. */
export interface JobProjection {
  display_name: string;
  credentials: ProjectionSlot[];
  /** The declared BAND, labelled as declared and not verified, or null. */
  declared_hours: string | null;
  consent_text: string;
}

export type ApplicationState = 'sent' | 'seen' | 'accepted' | 'rejected' | 'withdrawn';

/** An application, served to both sides. `revealed` is empty until accepting and
 *  empty again ninety days later; `reveal_purged` is a different fact from «there
 *  was nothing to reveal». */
export interface JobApplication {
  id: string;
  posting_id: string;
  state: ApplicationState;
  created_at: string;
  message: string | null;
  /** The frozen snapshot the candidate sent.
   *
   *  The FACTS are frozen; the WORDS are not. `sentence` and `label` are written
   *  again by the API every time this is served, in the READER's language, out of
   *  the frozen slot/date/provenance — so an English studio reads in English what
   *  a Spanish candidate has on file. Nothing is re-read from anybody's
   *  documents: changing a document after applying still does not change what
   *  was sent. */
  profile: {
    display_name?: string;
    credentials?: ProjectionSlot[];
    declared_hours?: string | null;
  };
  /** The ADVERT's public facts, frozen the day this was sent (migration 0104).
   *
   *  **`null` is a fact and not a hole**: the row predates the freeze, and the
   *  migration deliberately invents no snapshot for it (rule 0066). The screen
   *  keeps saying «este anuncio ya no está publicado» for those.
   *
   *  It carries exactly what a board card shows and not one field more — the
   *  `CHECK` of 0104 is what makes that true of rows rather than of intentions —
   *  so there is no point, no place name and no time window in here, and no
   *  `source_shoot_id`. `flight_date` is an ISO string because the column is
   *  `jsonb` and `jsonb` has no date type. */
  posting_facts: {
    flight_date?: string;
    region?: string;
    work_hours?: number | null;
    at_night?: boolean;
    operation_type?: string | null;
    max_height_m?: number | null;
    description?: string | null;
    required_slots?: string[];
  } | null;
  /** What was handed over on accepting, only to the two sides. */
  revealed: {
    lat?: number;
    lon?: number;
    place_name?: string;
    access_notes?: string;
    start_time?: string;
    end_time?: string;
    contact_name?: string;
    contact_email?: string;
    contact_phone?: string;
    note?: string;
    /** Added INSIDE the definer (`app_job_application_accept` reads it from
     *  `user`): the one key no screen ever wrote, and what makes the exchange
     *  mutual. It keeps the database's own spelling — a wire key is copy for a
     *  screen, and only moves when the screen does (the seam of #222). */
    candidate_email?: string;
  };
  reveal_purged: boolean;
}

/** What of themselves a candidate lets an application carry. Born switched off. */
export interface JobCandidatePrefs {
  share_credentials: boolean;
  share_declared_hours: boolean;
  /** The declared band code (MENOS_50 | DE_50_A_200 | DE_200_A_500 | MAS_500). */
  declared_hours: string | null;
}

/** The sentence the offerer's screen prints before the irreversible accept. */
export interface JobBoardNotice {
  notice: string;
}

/** An airfield near a point. Reference data (public domain), so an empty list
 *  really does mean "none nearby" — unlike the ENAIRE lookups, where an empty
 *  result has to be told apart from a failed query. */
/**
 * One row of an airfield's published communications table.
 *
 * NOT the same thing as {@link RadioFrequency}: that is ENAIRE's live contact
 * frequency for an airspace, this is a stored row from a public-domain dataset.
 * The UI must not merge them — provenance and freshness differ.
 */
export interface AerodromeFrequency {
  /** TWR · APP · GND · ATIS · AFIS · CTAF · RADIO */
  kind: string;
  /** Call sign where it differs from `kind` ("Santander Information"). */
  description: string | null;
  value: string;
  /** 'MHZ' | 'CHANNEL' — an 8.33 kHz channel designator is not the carrier. */
  notation: string | null;
}

export interface Aerodrome {
  icao: string | null;
  iata: string | null;
  name: string;
  /** AD (aeródromo/aeropuerto) · HP (helipuerto) · LS · ABANDONED */
  kind: string;
  city: string | null;
  lat: number;
  lon: number;
  elevation_m: number | null;
  distance_km: number;
  /** Empty on most airfields (96 of 582 publish any), which is not an error. */
  frequencies: AerodromeFrequency[];
}

export interface AerodromeLookup {
  lat: number;
  lon: number;
  radius_km: number;
  aerodromes: Aerodrome[];
  attribution: string;
  dataset_vintage: string | null;
}

/**
 * One station of the VOLMET service, the continuous aeronautical weather
 * broadcast (METAR of the main airports, plus QNH and TREND).
 *
 * A THIRD provenance, and its own type for the same reason
 * {@link AerodromeFrequency} and {@link RadioFrequency} are two: this is a
 * national EN-ROUTE broadcast transcribed by hand from the AIP, not an airfield's
 * stored table and not ENAIRE's live contact frequency for an airspace. Nobody
 * answers on it — it is information, never a contact.
 */
export interface VolmetStation {
  /** The station's name as the AIP prints it, in capitals. */
  name: string;
  /** The broadcast's call sign, e.g. «Madrid VOLMET A3E». */
  call_sign: string;
  value: string;
  /** 'MHZ' | 'CHANNEL' — an 8.33 kHz channel designator is not the carrier. */
  notation: string;
  schedule: string;
  broadcast: string;
  /** What goes out on it, as printed: «Informe MET, QNH y TREND». */
  content: string;
  /** The aerodromes whose report it carries, with the AIP's own spelling —
   *  names, never location indicators. */
  aerodromes_broadcast: string[];
  /** DERIVED BY US: the indicator of the aerodrome the station is named after,
   *  which is what the distance is measured against. The AIP publishes no
   *  indicator in that table at all. */
  icao: string;
  /** Great circle to THAT AERODROME, never a coverage radius. */
  distance_km: number;
}

/**
 * The nearest VOLMET station to a point, and the other five.
 *
 * All six travel on purpose: VHF coverage is line of sight from a transmitter
 * whose position the AIP does not publish, so a station that is not the nearest
 * is not a wrong answer, and showing only the first would present a distance as
 * if it were reception. The screen says that next to the figure.
 *
 * The provenance rides with the data — hand-transcribed figures carry the
 * document, the AIRAC amendment and the day somebody contrasted them, the way a
 * permit rule carries its own.
 */
export interface VolmetLookup {
  lat: number;
  lon: number;
  nearest: VolmetStation;
  /** The other five, next-nearest first. */
  others: VolmetStation[];
  source_url: string;
  vintage: string;
  /** ISO date. */
  reviewed_at: string;
  /** Where the coordinates the distance is measured against come from — a
   *  different source from the frequencies, so it is named separately. */
  aerodrome_attribution: string;
  aerodrome_vintage: string;
}

// --- Buildings of RD 517/2024 art. 40 (#280) ----------------------------------

/** GeoJSON geometry, `[lon, lat]`, as PostGIS and MapLibre read it. */
export interface GeoJsonGeometry {
  type: string;
  coordinates: unknown;
}

/** One building footprint the Catastro publishes within the radius. */
export interface Building {
  reference: string;
  /** INSPIRE `currentUse` code (`1_residential`…). */
  current_use: string | null;
  /** INSPIRE `conditionOfConstruction` (`functional`, `ruin`…). */
  condition: string | null;
  /** Metres from the shoot's point, on the ellipsoid. 0 when inside. */
  distance_m: number;
  contains_point: boolean;
  geometry: GeoJsonGeometry;
}

/** What section 3.b sets for ONE aircraft of the shoot. */
export interface AircraftDistance {
  equipment_id: string;
  name: string;
  weight_g: number | null;
  eas_class: string | null;
  marking_confirmed: boolean;
  /** `aerset_domain.buildings.DistanceRule`. */
  rule: string;
  distance_m: number | null;
  reducible_to_m: number | null;
  /** Only with `marking_not_confirmed`: what it WOULD be once confirmed. */
  if_confirmed_m: number | null;
  /** `aerset_domain.buildings.A3Rule` (#286): whether A3's 150 m reaches it here. */
  a3_rule: string;
  /** The permit engine's subcategories here, an unconfirmed class read as unmarked. */
  subcategories: string[];
}

/** A literal fragment of RD 517/2024, in Spanish in every language. */
export interface LegalQuote {
  reference: string;
  text: string;
  source_url: string;
  vintage: string;
  /** ISO date. */
  reviewed_at: string;
}

/** One use found by the A3 estimate, and how many buildings carry it (#286). */
export interface A3Use {
  /** `aerset_domain.buildings.AreaUse`. */
  use: string;
  count: number;
  /** Counts as one of the four areas of the 150 m rule. */
  counted: boolean;
}

/** A footprint of the WIDER A3 box, beyond the 100 m list and within 150 m. */
export interface A3Building {
  reference: string;
  current_use: string | null;
  use: string;
  distance_m: number;
  geometry: GeoJsonGeometry;
}

/**
 * A3's 150 m (#286), ESTIMATED from the Catastro's use codes. `available: false`
 * is never «no areas»; an unsettled answer is open, never «none».
 */
export interface A3Areas {
  available: boolean;
  /** `not_applicable` | `no_coordinates` | `no_cadastre_coverage` |
   *  `cadastre_unavailable` | `rate_limited` | `could_not_measure` |
   *  `incomplete`, or null. */
  reason: string | null;
  distance_m: number;
  /** 100 or 150: the radius the buildings were complete to. */
  searched_m: number | null;
  settled: boolean;
  nearest_m: number | null;
  nearest_use: string | null;
  uses: A3Use[];
  buildings: A3Building[];
  quotes: LegalQuote[];
  consulted_at: string | null;
}

/** One infrastructure zone ENAIRE publishes near the point (RD 517/2024 arts. 38-39). */
export interface InfrastructureZone {
  identifier: string | null;
  name: string | null;
  /** `railway` | `facility`. */
  family: string;
  /** ED-318 `type` as published (`REQ_AUTHORIZATION`, `CONDITIONAL`). */
  kind: string | null;
  purpose: string | null;
  holder: string | null;
  site_url: string | null;
  lower: number | null;
  lower_reference: string | null;
  upper: number | null;
  upper_reference: string | null;
  uom: string | null;
  /** ENAIRE's own edit date. */
  updated: string | null;
  distance_m: number;
  contains_point: boolean;
  geometry: GeoJsonGeometry;
}

/** What ENAIRE publishes of the infrastructure zones. An empty list is never «none there». */
export interface Infrastructure {
  available: boolean;
  /** `no_coordinates` | `enaire_unavailable` | `could_not_measure`, or null. */
  reason: string | null;
  radius_m: number;
  zones: InfrastructureZone[];
  linear_m: number;
  non_linear_m: number;
  above_the_top_m: number;
  quotes: LegalQuote[];
  attribution: string;
  viewer_url: string;
  consulted_at: string | null;
}

/** `GET /v1/shoots/{id}/buildings`. `available: false` is NEVER «no buildings». */
export interface ShootBuildings {
  available: boolean;
  /** `no_coordinates` | `no_cadastre_coverage` | `cadastre_unavailable` |
   *  `rate_limited` | `could_not_measure`, or null. */
  reason: string | null;
  location_name: string;
  lat: number | null;
  lon: number | null;
  environment: string;
  /** `urban` | `not_urban`. */
  scope: string;
  radius_m: number;
  buildings: Building[];
  total: number;
  within_5m: number;
  within_30m: number;
  nearest_m: number | null;
  point_inside_building: boolean;
  buffer_5m: GeoJsonGeometry | null;
  buffer_30m: GeoJsonGeometry | null;
  aircraft: AircraftDistance[];
  quotes: LegalQuote[];
  attribution: string;
  licence: string;
  licence_url: string;
  source_url: string;
  /** ISO datetime of the Catastro read, or null when it was not read. */
  consulted_at: string | null;
  /** Issue #286. */
  a3: A3Areas;
  infrastructure: Infrastructure;
}

// --- Visible air traffic (adsb.lol, EXPERIMENTAL) ------------------------------

/**
 * One aircraft near the shoot (#296). **There is no registration, no callsign
 * and no ICAO address**, and there is nowhere to put one: the API builds this
 * from an allow-list (`aerset_domain.air_traffic.Sighting`).
 */
export interface TrafficAircraft {
  /** The network that reported it (#304). An aircraft both heard comes once, as `adsb`. */
  source: 'adsb' | 'ogn';
  lat: number;
  lon: number;
  distance_km: number;
  /** From the shoot's point, degrees from true north. */
  bearing_deg: number;
  /** Feet. Which altitude it is says `altitude_kind`; never a height above ground. */
  altitude_ft: number | null;
  /** `pressure` (over 1013,25 hPa) | `geometric` (GNSS) | null. */
  altitude_kind: string | null;
  /** Track over the ground, degrees from true north: what the icon turns by. */
  track_deg: number | null;
  ground_speed_kt: number | null;
  vertical_rate_fpm: number | null;
  /** ICAO type designator (`PA28`), a model and not an identity. */
  type_code: string | null;
  /**
   * ADS-B emitter category (`A1` light, `A7` rotorcraft, `B1` glider, `B4` hang
   * glider / paraglider…). For OGN, the category of the type its device announces.
   */
  category: string | null;
  /** Seconds since this position was received, as of the answer being served. */
  age_s: number | null;
}

/** How ONE network answered (#304). The answer always carries both, `adsb` then `ogn`. */
export interface TrafficSource {
  source: 'adsb' | 'ogn';
  available: boolean;
  /**
   * `rate_limited` | `upstream_busy` | `upstream_unavailable` | `privacy_unverified`
   * (OGN: some devices could not be checked, so they were left out), or null.
   */
  reason: string | null;
  /** The last known answer, served because a brake is on or the source failed. */
  stale: boolean;
  fetched_at: string | null;
  age_s: number | null;
  retry_after_s: number | null;
  attribution: string;
  licence: string;
  licence_url: string;
  source_url: string;
}

/**
 * `GET /v1/shoots/{id}/traffic`. **An empty `aircraft` is never «no hay
 * tráfico»**: it is «no nos llega ninguna aeronave que emita», and
 * `available: false` is «no hemos podido consultarlo».
 */
export interface ShootTraffic {
  /** At least one source answered. */
  available: boolean;
  /** `no_coordinates` | `all_sources_unavailable`, or null. */
  reason: string | null;
  /** Some source's answer is the last known one. */
  stale: boolean;
  experimental: boolean;
  lat: number | null;
  lon: number | null;
  radius_km: number;
  ceiling_ft: number;
  /** How often to ask, served so the screen carries no copy of the number. */
  refresh_s: number;
  /** Both networks merged, nearest first. */
  aircraft: TrafficAircraft[];
  sources: TrafficSource[];
  /** The traffic alert of «Rodando» (#341); empty unless the account has it on. */
  alerts: LiveAlert[];
}

// --- «Rodando»: one alert of the live view (issue #341) -----------------------
// Mirrors `LiveAlertOut` / `LiveAlertFactsOut` in apps/api/.../routes/live.py. A
// voice composes its own phrase (natural or ICAO phraseology) from `reason` +
// `facts`; `message` is the product's sentence. No identity field exists (#296).

/** The facts an alert was decided on; each reason fills its own subset. */
export interface LiveAlertFacts {
  distance_km: number | null;
  /** From the shoot's point to the aircraft, true north. */
  bearing_deg: number | null;
  /** `n` `ne` `e` `se` `s` `sw` `w` `nw`. */
  sector: string | null;
  /** `true` = closing; `null` = cannot tell. Never `false`. */
  closing: boolean | null;
  track_deg: number | null;
  ground_speed_kt: number | null;
  altitude_ft: number | null;
  /** `pressure` | `geometric` | null. */
  altitude_kind: string | null;
  category: string | null;
  count: number | null;
  band_from_ground: boolean | null;
  /** `WIND` | `GUSTS` | `WIND_ALOFT`. */
  factor: string | null;
  factors: string[] | null;
  measured_ms: number | null;
  limit_ms: number | null;
  hour: string | null;
  own_limit: boolean | null;
  aircraft: string | null;
  height_m: number | null;
  notam_id: string | null;
  floor_text: string | null;
  schedule_known: boolean | null;
  activates_at: string | null;
  /** `sunset` | `civil_dusk`. */
  event: string | null;
  threshold_min: number | null;
  minutes: number | null;
  clock: string | null;
  kp: number | null;
  scale: string | null;
  /** `traffic` | `weather` | `notam` | `kp`. */
  source: string | null;
  age_s: number | null;
}

export interface LiveAlert {
  /** Stable: the client merges and de-duplicates by it. */
  key: string;
  /** `traffic` | `wind` | `notam` | `light` | `kp` | `data`. */
  type: string;
  /** The `AlertReason` (`live.traffic.approaching`, `live.wind.now`…). */
  reason: string;
  priority: number;
  /** `advisory` | `caution` | `warning`. */
  severity: string;
  source: string;
  message: string;
  facts: LiveAlertFacts;
}

// --- The shoot in 3D (issue #292) ---------------------------------------------
// Mirrors `ShootSceneOut` in apps/api/.../routes/scene.py. One answer for two
// screens: the desktop/tablet view extrudes it, the phone prints it. It never says
// whether the flight is inside a zone — that is `/v1/geo/airspace`'s verdict.

/** A literal fragment of a norm, served in Spanish whatever the account's language. */
export interface SceneQuote {
  reference: string;
  text: string;
  source_url: string;
  provenance: string;
}

export interface SceneBox {
  west: number;
  south: number;
  east: number;
  north: number;
}

export interface SceneTerrain {
  available: boolean;
  /** `rate_limited` | `unavailable`, or null. */
  reason: string | null;
  /** Metres above sea level at the take-off point (Copernicus GLO-90). */
  takeoff_m: number | null;
  attribution: string;
}

/** One published UAS zone of the square, with its band turned into metres over the
 *  terrain when that is honest (`aerset_domain.scene3d.volume`). */
export interface SceneZone {
  identifier: string | null;
  name: string | null;
  /** ED-318 `type` (`REQ_AUTHORIZATION`, `PROHIBITED`…): the colour. */
  type: string | null;
  /** ENAIRE's `extendedProperties` («CTR», «ATZ», «RVF»…). */
  family: string | null;
  /** As ENAIRE publishes them: «3000 FT AGL». */
  lower_text: string | null;
  upper_text: string | null;
  /** Metres over their OWN reference; null for a flight level. */
  lower_m: number | null;
  lower_reference: string | null;
  upper_m: number | null;
  upper_reference: string | null;
  drawn: boolean;
  /** Metres over the terrain. */
  base_m: number | null;
  top_m: number | null;
  /** An AMSL limit was placed with a terrain figure. */
  approximate: boolean;
  /** The real top is above the display ceiling. */
  capped: boolean;
  /** Why it is not drawn: `flight_level` | `unknown_reference` | `unknown_unit` |
   *  `no_limits` | `needs_terrain` | `above_display` | `below_terrain`. */
  reason: string | null;
  terrain_m: number | null;
  /** Whether the take-off point falls inside the published outline. */
  over_point: boolean;
  updated_at: string | null;
  /** Clipped to the scene's square. `[[[lon, lat], …], …]`, LON FIRST. */
  rings: number[][][];
}

export interface SceneZones {
  available: boolean;
  /** `rate_limited` | `enaire_unavailable`, or null. */
  reason: string | null;
  stale: boolean;
  truncated: boolean;
  items: SceneZone[];
  attribution: string;
  viewer_url: string;
}

export interface SceneBuilding {
  /** OpenMapTiles' `render_height`: OSM height, else floors × 3,66 m, else 5 m. */
  height_m: number;
  min_height_m: number;
  distance_m: number;
  /** From the take-off point to the building's nearest point; null when inside. */
  bearing_deg: number | null;
  lat: number;
  lon: number;
}

export interface SceneBuildings {
  available: boolean;
  /** `tiles_unavailable`, or null. */
  reason: string | null;
  radius_m: number;
  total: number;
  nearest_m: number | null;
  tallest: SceneBuilding[];
  attribution: string;
  source_url: string;
}

export interface ShootScene {
  available: boolean;
  /** `no_coordinates`, or null. */
  reason: string | null;
  lat: number | null;
  lon: number | null;
  location_name: string;
  max_height_m: number | null;
  open_category_ceiling_m: number;
  open_category_quote: SceneQuote;
  display_ceiling_m: number;
  half_side_m: number;
  box: SceneBox | null;
  terrain: SceneTerrain;
  zones: SceneZones;
  buildings: SceneBuildings;
}

/**
 * The same reading hung from a RECORDED flight (#303), for the analysis screen's
 * 3D view. Mirrors `FlightSceneOut` in apps/api/.../routes/scene.py. The square is
 * centred on the take-off point and sized on the track; the track itself is not
 * here — the browser already holds the whole `replay.v1`.
 */
export interface FlightScene {
  available: boolean;
  /** `no_track` (samples and not one position), or null. */
  reason: string | null;
  /** The take-off point: the record's first sample with a position. */
  lat: number | null;
  lon: number | null;
  box: SceneBox | null;
  half_side_m: number;
  /** The furthest the track got from the take-off point, metres, flat. */
  track_extent_m: number | null;
  /** The track goes beyond the square: the zones stop at its edge. */
  capped: boolean;
  open_category_ceiling_m: number;
  open_category_quote: SceneQuote;
  display_ceiling_m: number;
  terrain: SceneTerrain;
  zones: SceneZones;
}

/** One Catastro building part (#303): its floors and the height the view extrudes. */
export interface SceneCadastrePart {
  floors: number | null;
  /** `floors × metres_per_floor`: an ESTIMATE; null for no count or zero floors. */
  height_m: number | null;
  /** `[[[lon, lat], …], …]` per polygon, LON FIRST. */
  polygons: number[][][][];
}

/**
 * The Catastro's building heights around the take-off point, for BOTH 3D views
 * (#303). Mirrors `SceneCadastreOut` in apps/api/.../routes/scene.py. Asked AFTER
 * the view is interactive; inside `box` the view swaps OpenStreetMap's buildings
 * for these. A failure is a `reason`, never an empty list read as «no buildings».
 */
export interface SceneCadastre {
  available: boolean;
  /** `no_coordinates` | `no_track` | `no_coverage` | `rate_limited` |
   *  `cadastre_unavailable` | `no_parts` | `plan` (#306: not in this plan, the
   *  view keeps OpenStreetMap's), or null. */
  reason: string | null;
  box: SceneBox | null;
  metres_per_floor: number;
  consulted_at: string | null;
  parts: SceneCadastrePart[];
  attribution: string;
  licence: string;
  licence_url: string;
}

// --- Billing ------------------------------------------------------------------

/**
 * One buyable plan, priced by Stripe rather than by us.
 *
 * `*_price_id` is null when billing is switched off or that interval has no
 * price in the account yet. **That null is what makes a plan unbuyable**: the
 * checkout resolves the price server-side and 503s without one, so a page that
 * renders a button from a null id gets an honest error instead of a broken
 * Checkout Session.
 */
export interface PlanOption {
  plan: 'BASIC' | 'PRO' | 'EXPERT';
  name: string;
  tagline: string;
  order: number;
  /** Cents. Null when Stripe has no price for that interval. */
  month_cents: number | null;
  year_cents: number | null;
  month_price_id: string | null;
  year_price_id: string | null;
}

// --- The black box (issue #243) ----------------------------------------------

/**
 * The three reads of the replay screen, and why they are three and not one.
 *
 * `replay.v1` (`lib/replay/types.ts`) already carries the events and the photos
 * inside the telemetry payload, so the screen makes ONE call. The other two
 * exist because the same facts answer other questions with a fraction of the
 * bytes: `flight_events` is a queryable table —one row per event— and the photo
 * list is what a future thumbnail strip reads without pulling 4.323 samples
 * down the wire. A screen that only needs the timeline must not have to
 * download the whole flight to draw it.
 *
 * **The types travel by `import(...)` on purpose.** This module is edited by
 * more than one hand at a time and its imports live 1.500 lines above; an
 * inline type import keeps the whole addition in one place and costs nothing at
 * runtime, because a type import is erased.
 *
 * The API compresses the telemetry (`Content-Encoding: gzip`) — 1,6 MB of JSON
 * is 38 KB as typed arrays plus gzip, measured in the issue. `fetch` inflates
 * it, so nothing here has to know.
 */
export function getFlightTelemetry(
  id: string,
  token?: string | null,
): Promise<import('@/lib/replay/types').ReplayPayload> {
  return api.get<import('@/lib/replay/types').ReplayPayload>(`/v1/flights/${id}/telemetry`, token);
}

/** The timeline on its own: modes, automatic actions, warnings with their
 *  severity, photos, videos and link drops. Ordered by `t_ms`. */
export function getFlightEvents(
  id: string,
  token?: string | null,
): Promise<import('@/lib/replay/types').ReplayEvent[]> {
  return api.get<import('@/lib/replay/types').ReplayEvent[]>(`/v1/flights/${id}/events`, token);
}

/** The thumbnails embedded in the log, already in the bucket, with the moment
 *  and the point each one was taken at. */
export function getFlightPhotos(
  id: string,
  token?: string | null,
): Promise<import('@/lib/replay/types').ReplayPhoto[]> {
  return api.get<import('@/lib/replay/types').ReplayPhoto[]>(`/v1/flights/${id}/photos`, token);
}

// --- The flight's CONTEXT and its PAPERS (issue #244) -------------------------

/**
 * The three reads and one write of the context panel, and why they return
 * `unknown`.
 *
 * These two endpoints are the crossing of a flight with what the platform knows —
 * the catalogue, ENAIRE, MITECO, the AIS, the weather archive, NOAA — and with the
 * paperwork the studio held on that date. **They are typed `unknown` on purpose,
 * which is the opposite of `getFlightTelemetry` above.** `replay.v1` is a contract
 * that shipped and that its own reader checks by its `contract` string; these two
 * are being written in the same wave as their only reader, so a hand-written
 * `Promise<FlightContext>` here would be this module BLESSING a shape nobody has
 * verified — the `/modelos` incident, where a type asserted fields the API never
 * served and the screen painted blanks with no error.
 *
 * What turns them into something typed is `lib/replay/context.ts::readContext` and
 * `readPapers`, which validate field by field and degrade a section that moved to
 * «no consultable» instead of to an empty answer. The page calls the reader
 * immediately; nothing else in the web sees the raw value.
 */
export function getFlightContext(id: string, token?: string | null): Promise<unknown> {
  return api.get<unknown>(`/v1/flights/${id}/context`, token);
}

/** The paperwork of a flight, judged at the flight's own date. `unknown` for the
 *  reason above. */
export function getFlightPapers(id: string, token?: string | null): Promise<unknown> {
  return api.get<unknown>(`/v1/flights/${id}/papers`, token);
}

/**
 * Ask for the crossing to be worked out again.
 *
 * It answers the fresh context, and the caller may ignore it: the page that calls
 * this redirects to itself afterwards (`reproducir.astro`), so what reaches the
 * screen is a plain GET like any other and not a body threaded through a POST.
 * That is what keeps a reload of the answer from re-submitting the computation.
 */
export function recomputeFlightContext(id: string, token?: string | null): Promise<unknown> {
  return api.post<unknown>(`/v1/flights/${id}/context/recompute`, {}, token);
}

// --- OCCURRENCE REPORTS (issue #239, F1) --------------------------------------

/**
 * The reports of the studio, and why every one of these answers `unknown`.
 *
 * Same rule as `getFlightContext` above and for the same measured reason: these
 * endpoints ship in the SAME wave as their only reader, so a hand-written return
 * type here would be this module blessing a shape nobody has verified. What
 * turns them into something typed is `components/occurrences/model.ts`, which
 * validates field by field and reads the SHORT projection as an absence rather
 * than as an empty value — the frontier of decision 1 of #239 lives there.
 *
 * **The paths are written once, here.** If the API lands them elsewhere, this
 * block is the whole of the change on the web's side.
 */
export interface OccurrenceFilters {
  /** Calendar day, `YYYY-MM-DD`, compared against the report's own day in UTC. */
  since?: string | null;
  until?: string | null;
  status?: string | null;
  section?: string | null;
}

/** The four narrowings as a query string, empty when nothing was asked. Written
 *  once because the listing and the CSV take the SAME four: two copies here
 *  would be two answers to «what am I looking at», and the one nobody checks is
 *  the file. */
export function occurrenceQuery(filters: OccurrenceFilters | null | undefined): string {
  if (!filters) return '';
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value) search.set(key, value);
  }
  const query = search.toString();
  return query ? `?${query}` : '';
}

export function listOccurrences(
  token?: string | null,
  filters?: OccurrenceFilters | null,
): Promise<unknown> {
  return api.get<unknown>(`/v1/occurrences${occurrenceQuery(filters)}`, token);
}

export function getOccurrence(id: string, token?: string | null): Promise<unknown> {
  return api.get<unknown>(`/v1/occurrences/${id}`, token);
}

export function createOccurrence(body: unknown, token?: string | null): Promise<unknown> {
  return api.post<unknown>('/v1/occurrences', body, token);
}

export function updateOccurrence(
  id: string,
  body: unknown,
  token?: string | null,
): Promise<unknown> {
  return api.patch<unknown>(`/v1/occurrences/${id}`, body, token);
}

/**
 * The vocabularies the two forms need, in ONE read: the official list of
 * occurrence types with its sections, and the severities, phases and statuses
 * the API accepts.
 *
 * It is a read of the API and not a table of ours on purpose. A list of
 * severities written into the web would be a second authority on what the API
 * takes, and the day the two disagree the form offers a value the endpoint
 * refuses — with the refusal landing on whoever is writing a report of a bad
 * day. The labels arrive already in the reader's language.
 */
export function getOccurrenceVocabulary(token?: string | null): Promise<unknown> {
  return api.get<unknown>('/v1/occurrences/vocabulary', token);
}

/** Who this studio has named to manage its reports, and who could be named. */
export function getOccurrenceHandler(token?: string | null): Promise<unknown> {
  return api.get<unknown>('/v1/occurrences/handler', token);
}

/** **The field is `handler_user_id` and not `user_id`.** `HandlerIn` has one
 *  field and it is optional, so the wrong name arrived as «nobody named» and
 *  quietly handed the reports back to the owner — a 200 that undid the choice
 *  somebody had just made. Found by crossing this file with `routes/occurrences.py`
 *  (`test_wire_field_names.py`), which is the guard that exists for it. */
export function setOccurrenceHandler(
  userId: string | null,
  token?: string | null,
): Promise<unknown> {
  return api.put<unknown>('/v1/occurrences/handler', { handler_user_id: userId }, token);
}

/**
 * Send it, take it or close it — the three acts of the handler's procedure.
 *
 * A `POST` of its own and not a field of the patch: this decides who may edit
 * the report, demands a conclusion and rings a bell, and folding that into a
 * form with twenty other fields is how a notification gets sent by somebody
 * fixing a typo.
 */
export function moveOccurrence(
  id: string,
  body: { act: string; conclusion?: string | null },
  token?: string | null,
): Promise<unknown> {
  return api.post<unknown>(`/v1/occurrences/${id}/transition`, body, token);
}

/** Freeze on the row who is handling THIS report. Separate from the studio-wide
 *  setting because it is a separate fact — see `assign_handler`. */
export function assignOccurrenceHandler(
  id: string,
  userId: string | null,
  token?: string | null,
): Promise<unknown> {
  return api.put<unknown>(`/v1/occurrences/${id}/handler`, { handler_user_id: userId }, token);
}

/** The files kept with one report, and whether they can exist in this build. */
export function listOccurrenceAttachments(id: string, token?: string | null): Promise<unknown> {
  return api.get<unknown>(`/v1/occurrences/${id}/attachments`, token);
}

/** The 74 headings WITH their provenance. The two never travel apart. */
export function getAnnexVi(token?: string | null): Promise<unknown> {
  return api.get<unknown>('/v1/occurrences/annex-vi', token);
}

/** The reports hanging off one flight. */
export function listFlightOccurrences(id: string, token?: string | null): Promise<unknown> {
  return api.get<unknown>(`/v1/flights/${id}/occurrences`, token);
}

/**
 * The facts a report would start from, out of one event of the black box (#249).
 *
 * It carries the moment and the event's own kind and code; what comes back is
 * when, where, which flight and which type that suggests — and never a
 * narrative, because the account of what happened is written by whoever was
 * there. See `OccurrenceDraft`.
 */
export function occurrenceDraftFromEvent(
  flightId: string,
  body: { t_ms: number; kind: string; code: string | null },
  token?: string | null,
): Promise<unknown> {
  return api.post<unknown>(`/v1/flights/${flightId}/occurrence-draft`, body, token);
}

// --- SHARING AND EXPORTING A FLIGHT (issue #248) ------------------------------

/**
 * A caducable link to one flight's replay.
 *
 * The two switches travel as they were ticked and NOT as defaults filled in
 * here: `includes_pilot` and `includes_photos` are the two things that leave the
 * studio only when somebody says so, and a client that supplied them itself
 * would be deciding that on the person's behalf. The dialog paints them
 * unticked and sends what it holds.
 */
export function createFlightShare(
  id: string,
  body: { expires_in_days: number; includes_pilot: boolean; includes_photos: boolean },
  token?: string | null,
): Promise<unknown> {
  return api.post<unknown>(`/v1/flights/${id}/share`, body, token);
}

/** The live links of a flight. The token is not among them — see `share.ts`. */
export function listFlightShares(id: string, token?: string | null): Promise<unknown> {
  return api.get<unknown>(`/v1/flights/${id}/shares`, token);
}

export function revokeFlightShare(
  id: string,
  shareId: string,
  token?: string | null,
): Promise<void> {
  return api.del(`/v1/flights/${id}/share/${shareId}`, token);
}

/**
 * One flight as a file. `raw` and not `get`: none of the four shapes is JSON,
 * and the proxy that serves it forwards the body as a stream.
 */
export function flightExport(id: string, format: string, token?: string | null): Promise<Response> {
  return api.raw(`/v1/flights/${id}/export.${format}`, token);
}

/**
 * The whole logbook, as a ZIP or as a PDF. A JOB: see `HistoryExportJob`.
 *
 * The body is the request and every field of it is optional, so an empty object
 * still means «everything, zipped» — which is what this function sent before the
 * filters existed (#241 phase 3).
 */
export function startHistoryExport(ask: HistoryExportAsk, token?: string | null): Promise<unknown> {
  return api.post<unknown>('/v1/flights/history-export', ask, token);
}

export function getHistoryExport(jobId: string, token?: string | null): Promise<unknown> {
  return api.get<unknown>(`/v1/flights/history-export/${jobId}`, token);
}

/** The replay behind a shared link. PUBLIC: no session, no token, and the API
 *  serves a REDUCED `replay.v1` — no pilot trace unless the link says so, no
 *  serial, no paperwork. */
export function getSharedReplay(shareToken: string): Promise<unknown> {
  return api.get<unknown>(`/v1/public/replay/${encodeURIComponent(shareToken)}`);
}

/**
 * `POST /v1/shoots/{id}/live/socket` (ADR-059): a one-minute ticket for «Rodando»'s
 * live WebSocket, and its path on the API's own host. Read by the BFF
 * (`pages/studio/api/rodando.ts`), which answers the browser with the full URL.
 */
export interface LiveSocketTicket {
  ticket: string;
  path: string;
  protocol: string;
  expires_in_s: number;
  heartbeat_s: number;
}
