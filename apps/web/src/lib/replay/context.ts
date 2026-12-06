// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * WHAT THE PLATFORM KNOWS ABOUT A FLIGHT IT DID NOT MEASURE (issue #244).
 *
 * `replay.v1` is what the aircraft recorded. This module is the other half: what
 * the catalogue, ENAIRE, MITECO, the NOTAM feed, the archive of the weather and
 * the studio's own paperwork say about that same flight, **at the hour it
 * happened**. Two reads answer it — `GET /v1/flights/{id}/context` and
 * `GET /v1/flights/{id}/papers` — and this file is their only reader in the
 * browser.
 *
 * ## The contract lives in the MIGRATION, and this file is named there
 *
 * `alembic/versions/0107_the_context_of_a_flight_is_computed_once.py` writes the
 * `payload` schema out in full and says so out loud: «`apps/web/src/lib/replay/
 * context.ts` lo normaliza y la hoja de vuelo v2 lee esta columna, y ninguno de
 * los dos importa el modelo Pydantic». `ContextOut.sections` is a bare `dict` on
 * the API side for the same reason. So the shapes below are not a mirror of a
 * Pydantic model — there is none to mirror — they are a NORMALISER, exactly like
 * `view.ts::readView` is for a stored document.
 *
 * ## Everything here is READ and nothing is trusted
 *
 * Every field is taken through a check, an unknown value degrades to «no consta»,
 * and a section that arrives as something other than an object becomes a section
 * that says it could not be consulted. That is what makes a field rename upstream
 * cost ONE file instead of eight components — and what keeps a contract that moved
 * from painting an empty panel that looks like an answer.
 *
 * ## THE THREE STATES OF A SECTION, and they are not two
 *
 * A reader of this panel has to be able to tell apart:
 *
 * 1. **`ready`** — it was consulted and here is what was found. An empty list
 *    inside a ready section is a real answer and says «no consta ninguna», never
 *    «no hay ninguna»: our sources are not the world (`test_no_promises.py`).
 * 2. **`unavailable`** — it could NOT be consulted, and `reason` says why. This is
 *    the state the whole design exists for: reporting «no zones» because a query
 *    broke is the one answer this screen must never give, and `geo.py` says the
 *    same thing about the same data.
 * 3. **`pending`** — nobody has computed it yet. The API answers **404** for that,
 *    which arrives here as «nothing readable at all», and the panel offers the
 *    button rather than an apology.
 *
 * `available` alone cannot carry three states, which is why `sectionState` reads
 * the ENVELOPE too: no envelope is `pending`.
 *
 * ## `reason` IS PRINTED WHEN A SECTION IS AVAILABLE TOO, and that is the contract
 *
 * The 0107 docstring makes this a numbered point: «Una sección DISPONIBLE puede
 * llevar `reason_key`. `zones` lo lleva siempre», because ENAIRE publishes no
 * per-zone temporal validity — measured, empty in all 1.678 rows of the layer — so
 * what can be answered is «the zones published today» and not «the ones in force
 * at the hour of the flight». A section that did not say which of the two it is
 * would be answering a different question. So the sentence travels on every state
 * and the panel prints it on every state. The API composes it in the reader's
 * language (the column holds a KEY, the response holds the sentence): ours is the
 * fallback for a refusal that arrived with none, never a paraphrase of theirs.
 *
 * ## The stretch above the limit is computed HERE and not asked for
 *
 * The height section brings a limit in metres. Which stretches of the flight went
 * over it is a function of that number and of the height column this screen
 * already holds at full rate, so `aboveLimit` works it out locally: no wire field
 * to agree on, no second opinion to drift from the chart the reader is looking at.
 * What it produces is a MEASUREMENT — from second 41 to second 68 the flown height
 * was above X — and never a verdict about the flight (#223).
 */

/* This module imports NOTHING on purpose. `context.test.ts` runs under
   `node --test` with no bundler, like `geo.test.ts` and `view.test.ts`, and the
   moment a `@/` alias appears here that stops being possible. The columns it
   reads travel in as plain typed arrays. */

// ---------------------------------------------------------------------------
// 1 · The three states, and the envelope every section shares
// ---------------------------------------------------------------------------

/** Which of the three things a section is. See the header. */
export type SectionState = 'ready' | 'unavailable' | 'pending';

/** Where a figure came from, and when it was true. Never a bare name: a source
 *  without its date is an assertion, and this product does not make those. */
export interface ContextSource {
  name: string;
  /** Absolute, or `null` when the source publishes no addressable page. */
  url: string | null;
  /** ISO date or timestamp, as the API sends it. `null` when it sent none. */
  asOf: string | null;
}

/** What every section and every paperwork block carries, whatever else it holds. */
export interface SectionEnvelope {
  state: SectionState;
  /**
   * The API's own sentence about this block, already in the reader's language.
   *
   * It travels on an available section too — see the header — so it is printed on
   * every state and not only on a refusal.
   */
  reason: string | null;
  sources: ContextSource[];
}

/** The nine sections of the context, in the order the panel shows them.
 *
 *  `window` and `track` come FIRST because they say what was evaluated: a
 *  crossing whose window and sampling are further down the page is a crossing
 *  whose reader has already read four answers without knowing what they answer
 *  about. */
export const CONTEXT_SECTIONS = [
  'window',
  'track',
  'zones',
  'notam',
  'protected_areas',
  'height',
  'terrain',
  'weather',
  'kp',
] as const;
export type ContextSectionId = (typeof CONTEXT_SECTIONS)[number];

// ---------------------------------------------------------------------------
// 2 · What each section holds
// ---------------------------------------------------------------------------

/** The window the crossing was evaluated over — the FLIGHT's own hours, which is
 *  the whole point of this panel. */
export interface ContextWindow {
  date: string | null;
  start: string | null;
  end: string | null;
  durationMin: number | null;
  timezone: string | null;
}

/** What was crossed: which geometry, how many points and how finely sampled. It
 *  is provenance about our own work rather than about a third party's, and it is
 *  a section for exactly that reason. */
export interface ContextTrack {
  /** `telemetry` (the black box) or `polyline` (what a CSV import left). Printed
   *  through the catalogue; anything else prints raw. */
  source: string | null;
  pointCount: number | null;
  /** How many of those points were actually sent to the providers. */
  sampled: number | null;
  stepM: number | null;
  lengthM: number | null;
}

/** When a zone or a protected space covered part of the track: WHICH part. */
export interface ContextSegment {
  fromMs: number | null;
  toMs: number | null;
}

/**
 * One UAS zone the track crossed.
 *
 * The two limits arrive ASSEMBLED and legible («0 m AGL»), the way
 * `geo.py::ZonePolygon` already serves them: three loose fields recomposed in the
 * browser is a recomposition that goes wrong sooner or later, and it went wrong
 * once already by reading a NOTAM's feet as metres.
 *
 * `rings` is `[lon, lat]`, which is what ArcGIS emits, what GeoJSON expects and
 * the opposite of what a mapping library wants for a point. Written down because
 * the same swap once returned zero rows from MITECO with no error. **Each ring is
 * its own polygon and never a hole**: a zone publishes several enclosures, and
 * folding them into one GeoJSON polygon turns the second into a hole in the first
 * — a drawing that says there is no zone there.
 */
export interface ContextZone {
  name: string | null;
  identifier: string | null;
  /** `REQ_AUTHORIZATION`, `PROHIBITED`, `REQ_NOTIFICATION`, `INFORMATION`… A word
   *  out of the catalogue, and it decides NO colour: see `ContextPanel`. */
  kind: string | null;
  lowerLimit: string | null;
  upperLimit: string | null;
  message: string | null;
  /** ENAIRE's own date for the zone, not ours. */
  updatedAt: string | null;
  rings: number[][][];
  segments: ContextSegment[];
}

/** One NOTAM that was in force over the flight's own window. */
export interface ContextNotam {
  notamId: string | null;
  validFrom: string | null;
  validTo: string | null;
  /** Items F and G verbatim, with their unit and their vertical reference. The
   *  Q-line's feet are deliberately not read: as metres they inflate a ceiling by
   *  three, which `geo.py` writes down. */
  lowerText: string | null;
  upperText: string | null;
  text: string | null;
  /** The engine's own notes, finished sentences in the reader's language. */
  notes: string[];
}

/** One protected space the track crossed, and WHO manages it — which is the
 *  useful output: RD 1180/2018 art. 19.2 asks for that manager's authorisation. */
export interface ContextProtectedArea {
  name: string;
  designation: string | null;
  authority: string | null;
  region: string | null;
  rings: number[][][];
  segments: ContextSegment[];
}

/**
 * The two halves of the height question, side by side, and a third figure.
 *
 * - `limitM` is what OUR CATALOGUE says applied at this point: 120 m, or a zone's
 *   own ceiling where a zone publishes one.
 * - `flownMaxM` is what the log measured, above the TAKE-OFF point (ADR-026).
 * - `loggedAllowedM` is what the AIRCRAFT had configured as its own ceiling
 *   (`max_allowed_height`). **It is `null` for every row we hold**, and the 0107
 *   docstring says why: the field is in DJI's record and is not among the columns
 *   `djilog._SERIES` stores. It is read and shown as a dash rather than dropped,
 *   because the label saying «lo que la aeronave creía» over a blank is the honest
 *   shape and a 120 under it would be a measurement we invented.
 */
export interface ContextHeight {
  limitM: number | null;
  /** `catalogue` (the general limit) or `zone` (a UAS zone's ceiling). Anything
   *  else degrades to `null`, and the sentence then names no basis rather than
   *  inventing one. */
  limitBasis: 'catalogue' | 'zone' | null;
  limitZone: string | null;
  flownMaxM: number | null;
  loggedAllowedM: number | null;
}

/** One surveyed obstacle under or beside the flight. */
export interface ContextObstacle {
  kind: string | null;
  name: string | null;
  /** Its top, in the survey's own reference. */
  topM: number | null;
  heightM: number | null;
}

/** The obstacle survey, which is its own availability inside the terrain: an
 *  empty list is NOT a clear sky, the survey only covers aerodrome surroundings,
 *  and `geo.py::Obstacles` says so about the same data. */
export interface ContextObstacles extends SectionEnvelope {
  bufferM: number | null;
  total: number | null;
  obstacles: ContextObstacle[];
}

/** The ground under the flight, which is what makes an AMSL floor decidable. */
export interface ContextTerrain {
  elevationM: number | null;
  obstacles: ContextObstacles;
}

/**
 * What the weather WAS, not what it will be.
 *
 * The figures are the ones the archive actually publishes. Visibility and the
 * chance of rain are deliberately absent: 0107 measured them at `null` for 24 of
 * 24 hours with the unit reported as `undefined`, so a label for either would be
 * a permanent dash pretending to be a reading.
 *
 * **`windMsAloft` is at `aloftM` and that height is 100, never 80** (#262). ERA5
 * publishes wind at 10 m and at 100 m and has no 80 m level — measured, it comes
 * back with unit `undefined` and no hours — and 100 m is the better of the two
 * anyway: it is the level a drone at the top of the open category is actually in.
 * The height travels in the payload rather than being spelled into a label,
 * because a number written in two pieces of copy gets corrected in one of them.
 */
export interface ContextWeather {
  windMs: number | null;
  gustsMs: number | null;
  /** Degrees the wind came FROM, which is the convention every service publishes
   *  and the opposite of what an arrow suggests. */
  windDirectionDeg: number | null;
  temperatureC: number | null;
  precipitationMm: number | null;
  cloudCoverPct: number | null;
  /** At the take-off point, which is what a barometric altimeter drifts with. The
   *  sea-level reduction is a different quantity and is deliberately not served. */
  pressureHpa: number | null;
  windMsAloft: number | null;
  windDirectionDegAloft: number | null;
  /** Metres. See the note above: 100, and it comes from the payload. */
  aloftM: number | null;
  /** `YYYY-MM-DDTHH:00` in UTC — the hour every scalar above belongs to. */
  at: string | null;
}

/**
 * A bearing → which of the sixteen points of the compass it falls in, as an INDEX
 * and never as a letter.
 *
 * **The arithmetic is here and the letters are copy, and that split is the point.**
 * The rose is not the same in two languages — west is `O` in Spanish and `W` in
 * English — so a function that returned `'ONO'` would be a piece of Spanish
 * hard-coded into a module that no catalogue can reach. The index is language-free,
 * `copy.context.compassPoints[i]` is what a reader sees, and adding a language
 * costs a row in the catalogue instead of a branch here.
 *
 * `null` for anything that is not a finite number, which is the same «we do not
 * know» every other reading in this file degrades to. A negative bearing or one
 * past 360 is folded rather than refused: it is still a direction, and the modulo
 * is the honest reading of it.
 */
export function compassIndex(deg: number | null): number | null {
  if (deg === null || !Number.isFinite(deg)) return null;
  // +11,25 shifts the boundaries so that each point owns the 22,5° CENTRED on it:
  // without it, N would run from 0° to 22,5° and a wind at 350° — plainly north —
  // would be read as NNO.
  return Math.floor((((deg % 360) + 360 + 11.25) % 360) / 22.5) % 16;
}

/** Planetary geomagnetic activity for the hour of the flight. */
export interface ContextKp {
  value: number | null;
  /** `HH:MM` of the three-hour bin the figure belongs to. */
  at: string | null;
  /** `G1`… when the figure reaches NOAA's storm scale. */
  scale: string | null;
}

export interface ContextSection<T> extends SectionEnvelope {
  data: T;
}

export interface FlightContext {
  /** When the crossing was made. The row is the record OF A CONSULTATION and not
   *  a cache (0107), so this is a fact and not an implementation detail. */
  computedAt: string | null;
  /** The document's contract string. */
  version: string | null;
  /** The version of the CALCULATION, which is the other question — see 0107. */
  calculation: number | null;
  window: ContextSection<ContextWindow>;
  track: ContextSection<ContextTrack>;
  zones: ContextSection<ContextZone[]>;
  notam: ContextSection<ContextNotam[]>;
  protectedAreas: ContextSection<ContextProtectedArea[]>;
  height: ContextSection<ContextHeight>;
  terrain: ContextSection<ContextTerrain>;
  weather: ContextSection<ContextWeather>;
  kp: ContextSection<ContextKp>;
}

// ---------------------------------------------------------------------------
// 3 · The papers
// ---------------------------------------------------------------------------

/**
 * Whether a document was in force ON THE DAY OF THE FLIGHT.
 *
 * The wire carries `valid_on_flight_date` as `true | false | null`, and **`null`
 * is «no consta» and never «no valía»** — the API's own words about its own
 * field. A document whose expiry was read by OCR and never confirmed is `null`
 * too, which is why this is a tri-state rather than a boolean: turning a missing
 * date into an accusation is the one thing this block must not do.
 */
export type DocumentStanding = 'valid' | 'expired' | 'unknown';

export interface PaperOnTheDate {
  id: string | null;
  category: string | null;
  kind: string;
  /** What somebody typed in `/studio/documentos`. Printed as it arrives — the same
   *  line `event.message` draws in the timeline. */
  title: string;
  holder: string | null;
  issuer: string | null;
  expiresOn: string | null;
  /** `false` = the expiry was read by OCR and nobody has confirmed it. The API's
   *  own note says so; this travels so the row can be marked. */
  confirmed: boolean;
  standing: DocumentStanding;
  /**
   * The API's finished sentence about this document, WITH its date («consta
   * vigente hasta el 18 de abril de 2027»). It is what turns the three words above
   * into facts instead of claims about today, and it is printed as it arrives.
   */
  note: string | null;
}

export interface PaperBlock extends SectionEnvelope {
  papers: PaperOnTheDate[];
}

/** The pilot of the flight, and whether a crew file matched the typed name. */
export interface PaperPilot extends PaperBlock {
  /** As the flight row carries it, verbatim: it is what was typed, and it is
   *  printed whether or not it matched anything. */
  nameOnTheFlight: string | null;
  crewMemberId: string | null;
  crewMemberName: string | null;
  /** Only when the name matched more than one file. The API does not choose one,
   *  and neither does this screen. */
  candidates: { id: string; name: string }[];
  competencyCert: string | null;
  insuranceValidUntil: string | null;
  insuranceNote: string | null;
}

export interface PaperOperator extends PaperBlock {
  name: string | null;
  isTheAccountHolder: boolean;
  registrationNumber: string | null;
  insuranceValidUntil: string | null;
  insuranceNote: string | null;
}

export interface PaperAircraft extends PaperBlock {
  equipmentId: string | null;
  name: string | null;
  /** What the INVENTORY holds. */
  serial: string | null;
  registration: string | null;
  /** What the RECORD carried. Two fields because they are two facts, and the
   *  whole point of the block below is what happens when they differ. */
  serialInTheRecord: string | null;
  /** `true`, `false`, or `null` when there is nothing to compare. */
  serialMatches: boolean | null;
  /**
   * The API's sentence for a discrepancy, or `null` when there is none.
   *
   * It is the one thing this panel volunteers, and the API words it as a fact
   * about our two records plus what to do — «puede ser otra aeronave o un dato del
   * inventario sin actualizar: compruébalo tú, nosotros solo lo enseñamos» — never
   * as an accusation. Printed as it arrives.
   */
  discrepancy: string | null;
}

export interface PaperStoryboard extends SectionEnvelope {
  projectId: string | null;
  frames: number | null;
  framesForThisShoot: number | null;
}

/** The shoot the flight hangs off, and through it the project and the client. */
export interface PaperShoot extends SectionEnvelope {
  shootId: string | null;
  scheduledDate: string | null;
  projectId: string | null;
  projectTitle: string | null;
  clientId: string | null;
  clientName: string | null;
  storyboard: PaperStoryboard | null;
}

/** One requirement the permit engine computes for that shoot, with the documents
 *  that back it and what is missing. */
export interface PaperRequirement {
  code: string;
  title: string;
  authority: string | null;
  proofs: string[];
  papers: PaperOnTheDate[];
  gaps: string[];
}

export interface PaperPermits extends SectionEnvelope {
  requirements: PaperRequirement[];
}

export interface FlightPapers {
  flownOn: string | null;
  generatedAt: string | null;
  /**
   * The API's sentence saying every judgement below is made against `flownOn`.
   *
   * It goes at the top of the block for the reason the API puts it at the top of
   * the body: it is the one thing a reader has to know before reading a single
   * date. Ours is a fallback for when it did not arrive.
   */
  asOf: string | null;
  pilot: PaperPilot;
  operator: PaperOperator;
  aircraft: PaperAircraft;
  shoot: PaperShoot;
  permits: PaperPermits;
}

// ---------------------------------------------------------------------------
// 4 · Reading, field by field
// ---------------------------------------------------------------------------

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() !== '' ? value : null;
}

/** A finite number, or nothing. `null`, `''`, `NaN` and `Infinity` all mean «we do
 *  not know», and a zero that came from one of them would be a measurement this
 *  screen invented. */
function figure(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function flag(value: unknown): boolean | null {
  return typeof value === 'boolean' ? value : null;
}

function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function sentences(value: unknown): string[] {
  return list(value)
    .map((entry) => text(entry))
    .filter((entry): entry is string => entry !== null);
}

/** A field under either the wire's snake_case or a camelCase spelling of it. Both
 *  are read because this reader outlives one naming pass on the other side. */
function either(raw: unknown, snake: string, camel: string): unknown {
  if (!isRecord(raw)) return undefined;
  return raw[snake] ?? raw[camel];
}

/**
 * `[[[lon, lat], …], …]`, with everything that is not a pair thrown away.
 *
 * A ring of fewer than three points cannot be a polygon and MapLibre draws it as
 * nothing at all, silently, so it is dropped here where the drop can be reasoned
 * about. The ring is NOT closed here: `FlightMap` closes it, because that is where
 * the drawing happens and ENAIRE does not always send it closed.
 */
function rings(value: unknown): number[][][] {
  const out: number[][][] = [];
  for (const ring of list(value)) {
    const points: number[][] = [];
    for (const point of list(ring)) {
      if (!Array.isArray(point) || point.length < 2) continue;
      const lon = figure(point[0]);
      const lat = figure(point[1]);
      if (lon === null || lat === null) continue;
      points.push([lon, lat]);
    }
    if (points.length >= 3) out.push(points);
  }
  return out;
}

function segments(value: unknown): ContextSegment[] {
  const out: ContextSegment[] = [];
  for (const entry of list(value)) {
    if (!isRecord(entry)) continue;
    out.push({
      fromMs: figure(either(entry, 'from_t_ms', 'fromMs')),
      toMs: figure(either(entry, 'to_t_ms', 'toMs')),
    });
  }
  return out;
}

function sources(value: unknown): ContextSource[] {
  const out: ContextSource[] = [];
  for (const entry of list(value)) {
    if (!isRecord(entry)) continue;
    const name = text(entry.name);
    if (name === null) continue;
    out.push({ name, url: text(entry.url), asOf: text(either(entry, 'as_of', 'asOf')) });
  }
  return out;
}

/**
 * The envelope, which is where the three states are decided.
 *
 * An absent section is `pending` and not `unavailable`: «nobody has computed this
 * yet» and «we tried and could not» send the reader to two different places, one
 * of them a button. `reason` is kept whatever the state, because an available
 * section carries one too (see the header).
 *
 * `reason_key` is deliberately NOT read. It is what the COLUMN holds — a key, so
 * that a sheet printed next year is not stuck in the language of whoever pressed
 * the button — and the route composes it into `reason`. Printing a key would be
 * showing the reader our internals in place of a sentence.
 */
export function sectionState(raw: unknown): SectionEnvelope {
  if (!isRecord(raw)) return { state: 'pending', reason: null, sources: [] };
  const available = flag(raw.available);
  return {
    state: available === true ? 'ready' : 'unavailable',
    reason: text(raw.reason),
    sources: sources(raw.sources),
  };
}

function zoneOf(raw: unknown): ContextZone | null {
  if (!isRecord(raw)) return null;
  return {
    name: text(raw.name),
    identifier: text(raw.identifier),
    kind: text(raw.kind),
    lowerLimit: text(either(raw, 'lower_limit', 'lowerLimit')),
    upperLimit: text(either(raw, 'upper_limit', 'upperLimit')),
    message: text(raw.message),
    updatedAt: text(either(raw, 'updated_at', 'updatedAt')),
    rings: rings(raw.rings),
    segments: segments(raw.segments),
  };
}

function notamOf(raw: unknown): ContextNotam | null {
  if (!isRecord(raw)) return null;
  return {
    notamId: text(either(raw, 'notam_id', 'notamId')),
    validFrom: text(either(raw, 'valid_from', 'validFrom')),
    validTo: text(either(raw, 'valid_to', 'validTo')),
    lowerText: text(either(raw, 'lower_text', 'lowerText')),
    upperText: text(either(raw, 'upper_text', 'upperText')),
    text: text(raw.text),
    notes: sentences(raw.notes),
  };
}

function areaOf(raw: unknown): ContextProtectedArea | null {
  if (!isRecord(raw)) return null;
  const name = text(raw.name);
  if (name === null) return null;
  return {
    name,
    designation: text(raw.designation),
    authority: text(raw.authority),
    region: text(raw.region),
    rings: rings(raw.rings),
    segments: segments(raw.segments),
  };
}

/** `catalogue` | `zone`, or nothing. Anything else is a basis this screen has no
 *  sentence for, and a sentence naming an unknown basis is worse than one naming
 *  none. */
function basisOf(raw: unknown): 'catalogue' | 'zone' | null {
  const value = text(raw)?.toUpperCase();
  if (value === 'CATALOGUE' || value === 'CATALOGUE_DEFAULT' || value === 'DEFAULT') {
    return 'catalogue';
  }
  if (value === 'ZONE' || value === 'UAS_ZONE') return 'zone';
  return null;
}

function collect<T>(raw: unknown, key: string, read: (entry: unknown) => T | null): T[] {
  const source = isRecord(raw) ? raw[key] : null;
  const out: T[] = [];
  for (const entry of list(source)) {
    const value = read(entry);
    if (value !== null) out.push(value);
  }
  return out;
}

function obstacleOf(raw: unknown): ContextObstacle | null {
  if (!isRecord(raw)) return null;
  return {
    kind: text(raw.kind),
    name: text(raw.name),
    topM: figure(either(raw, 'top_m', 'topM')),
    heightM: figure(either(raw, 'height_m', 'heightM')),
  };
}

/**
 * The whole context, or `null` when there is nothing to read at all.
 *
 * `null` and not «nine pending sections», because the two are different facts: no
 * document from the endpoint —which is a 404, the state the API chose for «nobody
 * has computed it»— is one sentence and one button, and nine pending sections
 * would be nine apologies for the same thing.
 */
export function readContext(raw: unknown): FlightContext | null {
  if (!isRecord(raw)) return null;
  const sections = isRecord(raw.sections) ? raw.sections : {};
  const at = (id: ContextSectionId): unknown => sections[id];
  const windowRaw = at('window');
  const trackRaw = at('track');
  const heightRaw = at('height');
  const terrainRaw = at('terrain');
  const weatherRaw = at('weather');
  const kpRaw = at('kp');
  const obstaclesRaw = isRecord(terrainRaw) ? terrainRaw.obstacles : null;

  return {
    computedAt: text(either(raw, 'computed_at', 'computedAt')),
    version: text(raw.version),
    calculation: figure(raw.calculation),
    window: {
      ...sectionState(windowRaw),
      data: {
        date: text(either(windowRaw, 'date', 'date')),
        start: text(either(windowRaw, 'start', 'start')),
        end: text(either(windowRaw, 'end', 'end')),
        durationMin: figure(either(windowRaw, 'duration_min', 'durationMin')),
        timezone: text(either(windowRaw, 'timezone', 'timezone')),
      },
    },
    track: {
      ...sectionState(trackRaw),
      data: {
        source: text(either(trackRaw, 'source', 'source')),
        pointCount: figure(either(trackRaw, 'point_count', 'pointCount')),
        sampled: figure(either(trackRaw, 'sampled', 'sampled')),
        stepM: figure(either(trackRaw, 'step_m', 'stepM')),
        lengthM: figure(either(trackRaw, 'length_m', 'lengthM')),
      },
    },
    zones: { ...sectionState(at('zones')), data: collect(at('zones'), 'zones', zoneOf) },
    notam: { ...sectionState(at('notam')), data: collect(at('notam'), 'notams', notamOf) },
    protectedAreas: {
      ...sectionState(at('protected_areas')),
      data: collect(at('protected_areas'), 'areas', areaOf),
    },
    height: {
      ...sectionState(heightRaw),
      data: {
        limitM: figure(either(heightRaw, 'limit_m', 'limitM')),
        limitBasis: basisOf(either(heightRaw, 'limit_basis', 'limitBasis')),
        limitZone: text(either(heightRaw, 'limit_zone', 'limitZone')),
        flownMaxM: figure(either(heightRaw, 'height_max_m', 'flownMaxM')),
        loggedAllowedM: figure(either(heightRaw, 'max_allowed_height_m', 'loggedAllowedM')),
      },
    },
    terrain: {
      ...sectionState(terrainRaw),
      data: {
        elevationM: figure(either(terrainRaw, 'elevation_m', 'elevationM')),
        obstacles: {
          ...sectionState(obstaclesRaw),
          bufferM: figure(either(obstaclesRaw, 'buffer_m', 'bufferM')),
          total: figure(either(obstaclesRaw, 'total', 'total')),
          obstacles: collect(obstaclesRaw, 'obstacles', obstacleOf),
        },
      },
    },
    weather: {
      ...sectionState(weatherRaw),
      data: {
        windMs: figure(either(weatherRaw, 'wind_ms', 'windMs')),
        gustsMs: figure(either(weatherRaw, 'gusts_ms', 'gustsMs')),
        windDirectionDeg: figure(either(weatherRaw, 'wind_direction_deg', 'windDirectionDeg')),
        temperatureC: figure(either(weatherRaw, 'temperature_c', 'temperatureC')),
        precipitationMm: figure(either(weatherRaw, 'precipitation_mm', 'precipitationMm')),
        cloudCoverPct: figure(either(weatherRaw, 'cloud_cover_pct', 'cloudCoverPct')),
        pressureHpa: figure(either(weatherRaw, 'pressure_hpa', 'pressureHpa')),
        windMsAloft: figure(either(weatherRaw, 'wind_ms_aloft', 'windMsAloft')),
        windDirectionDegAloft: figure(
          either(weatherRaw, 'wind_direction_deg_aloft', 'windDirectionDegAloft'),
        ),
        aloftM: figure(either(weatherRaw, 'aloft_m', 'aloftM')),
        at: text(either(weatherRaw, 'at', 'at')),
      },
    },
    kp: {
      ...sectionState(kpRaw),
      data: {
        value: figure(either(kpRaw, 'kp', 'value')),
        at: text(either(kpRaw, 'at', 'at')),
        scale: text(either(kpRaw, 'scale', 'scale')),
      },
    },
  };
}

/**
 * `valid` | `expired` | `unknown`, from `valid_on_flight_date`.
 *
 * `null` — which is what the API sends for a document whose date nobody has
 * confirmed — lands on `unknown` and never on `expired`. Anything unrecognised
 * lands there too: it is the honest reading of a value we cannot interpret, and it
 * is also the only one of the three that accuses nobody.
 */
function standingOf(raw: unknown): DocumentStanding {
  if (raw === true) return 'valid';
  if (raw === false) return 'expired';
  const value = text(raw)?.toUpperCase();
  if (value === 'VALID' || value === 'IN_FORCE') return 'valid';
  if (value === 'EXPIRED' || value === 'LAPSED') return 'expired';
  return 'unknown';
}

function paperOf(raw: unknown): PaperOnTheDate | null {
  if (!isRecord(raw)) return null;
  const kind = text(raw.kind);
  const title = text(raw.title) ?? text(raw.label);
  // No title and no kind is a row with nothing to print it by, and a blank line in
  // a list of documents is a document nobody sees is missing.
  if (kind === null && title === null) return null;
  return {
    id: text(raw.id),
    category: text(raw.category),
    kind: kind ?? '',
    title: title ?? (kind as string),
    holder: text(raw.holder),
    issuer: text(raw.issuer),
    expiresOn: text(either(raw, 'expires_on', 'expiresOn')),
    // Absent means «not said», and the row is then not marked as unconfirmed: an
    // OCR warning on a document nobody said anything about would be our own doubt
    // printed as the API's.
    confirmed: flag(raw.confirmed) !== false,
    standing: standingOf(either(raw, 'valid_on_flight_date', 'validOnFlightDate')),
    note: text(raw.note),
  };
}

function papersOf(raw: unknown): PaperOnTheDate[] {
  return collect(raw, 'papers', paperOf);
}

function candidatesOf(raw: unknown): { id: string; name: string }[] {
  const out: { id: string; name: string }[] = [];
  for (const entry of list(isRecord(raw) ? raw.candidates : null)) {
    if (!isRecord(entry)) continue;
    const id = text(entry.id);
    const name = text(entry.name);
    if (id === null || name === null) continue;
    out.push({ id, name });
  }
  return out;
}

function requirementOf(raw: unknown): PaperRequirement | null {
  if (!isRecord(raw)) return null;
  const title = text(raw.title);
  const code = text(raw.code);
  if (title === null && code === null) return null;
  return {
    code: code ?? '',
    title: title ?? (code as string),
    authority: text(raw.authority),
    proofs: sentences(raw.proofs),
    papers: papersOf(raw),
    gaps: sentences(raw.gaps),
  };
}

/** The papers, or `null` when there is nothing to read. Same reasoning as
 *  `readContext`: no document is one sentence, not five empty blocks. */
export function readPapers(raw: unknown): FlightPapers | null {
  if (!isRecord(raw)) return null;
  const pilotRaw = raw.pilot;
  const operatorRaw = raw.operator;
  const aircraftRaw = raw.aircraft;
  const shootRaw = raw.shoot;
  const storyboardRaw = isRecord(shootRaw) ? shootRaw.storyboard : null;

  return {
    flownOn: text(either(raw, 'flown_on', 'flownOn')),
    generatedAt: text(either(raw, 'generated_at', 'generatedAt')),
    asOf: text(either(raw, 'as_of', 'asOf')),
    pilot: {
      ...sectionState(pilotRaw),
      papers: papersOf(pilotRaw),
      nameOnTheFlight: text(either(pilotRaw, 'name_on_the_flight', 'nameOnTheFlight')),
      crewMemberId: text(either(pilotRaw, 'crew_member_id', 'crewMemberId')),
      crewMemberName: text(either(pilotRaw, 'crew_member_name', 'crewMemberName')),
      candidates: candidatesOf(pilotRaw),
      competencyCert: text(either(pilotRaw, 'competency_cert', 'competencyCert')),
      insuranceValidUntil: text(either(pilotRaw, 'insurance_valid_until', 'insuranceValidUntil')),
      insuranceNote: text(either(pilotRaw, 'insurance_note', 'insuranceNote')),
    },
    operator: {
      ...sectionState(operatorRaw),
      papers: papersOf(operatorRaw),
      name: text(either(operatorRaw, 'name', 'name')),
      // `=== true`: «we could not tell» has to fall on the side that claims
      // nothing, and the copy of that side names our settings rather than a person.
      isTheAccountHolder:
        flag(either(operatorRaw, 'is_the_account_holder', 'isTheAccountHolder')) === true,
      registrationNumber: text(either(operatorRaw, 'registration_number', 'registrationNumber')),
      insuranceValidUntil: text(
        either(operatorRaw, 'insurance_valid_until', 'insuranceValidUntil'),
      ),
      insuranceNote: text(either(operatorRaw, 'insurance_note', 'insuranceNote')),
    },
    aircraft: {
      ...sectionState(aircraftRaw),
      papers: papersOf(aircraftRaw),
      equipmentId: text(either(aircraftRaw, 'equipment_id', 'equipmentId')),
      name: text(either(aircraftRaw, 'name', 'name')),
      serial: text(either(aircraftRaw, 'serial', 'serial')),
      registration: text(either(aircraftRaw, 'registration', 'registration')),
      serialInTheRecord: text(either(aircraftRaw, 'serial_in_the_record', 'serialInTheRecord')),
      serialMatches: flag(either(aircraftRaw, 'serial_matches', 'serialMatches')),
      discrepancy: text(either(aircraftRaw, 'discrepancy', 'discrepancy')),
    },
    shoot: {
      ...sectionState(shootRaw),
      shootId: text(either(shootRaw, 'shoot_id', 'shootId')),
      scheduledDate: text(either(shootRaw, 'scheduled_date', 'scheduledDate')),
      projectId: text(either(shootRaw, 'project_id', 'projectId')),
      projectTitle: text(either(shootRaw, 'project_title', 'projectTitle')),
      clientId: text(either(shootRaw, 'client_id', 'clientId')),
      clientName: text(either(shootRaw, 'client_name', 'clientName')),
      // `null` and not an empty block: the storyboard hangs off the shoot, so a
      // flight with no shoot has no storyboard SECTION rather than a storyboard
      // that could not be consulted.
      storyboard: isRecord(storyboardRaw)
        ? {
            ...sectionState(storyboardRaw),
            projectId: text(either(storyboardRaw, 'project_id', 'projectId')),
            frames: figure(storyboardRaw.frames),
            framesForThisShoot: figure(
              either(storyboardRaw, 'frames_for_this_shoot', 'framesForThisShoot'),
            ),
          }
        : null,
    },
    permits: {
      ...sectionState(raw.permits),
      requirements: collect(raw.permits, 'requirements', requirementOf),
    },
  };
}

// ---------------------------------------------------------------------------
// 5 · The stretch above the limit
// ---------------------------------------------------------------------------

/** One stretch of the flight whose flown height was above the limit. */
export interface AboveLimitSpan {
  fromMs: number;
  toMs: number;
  /** The highest reading inside this stretch. */
  peakM: number;
}

/** What the whole flight did against a limit. */
export interface AboveLimit {
  limitM: number;
  spans: AboveLimitSpan[];
  /** The highest reading of the whole flight, above the limit or not. */
  peakM: number;
  /** How long the flight spent above it, in seconds. */
  seconds: number;
}

/**
 * Where the flown height went above a limit, out of the column this screen
 * already holds.
 *
 * `NaN` is a HOLE and never a low reading (`model.ts`), so a gap ENDS the stretch
 * it falls in rather than being counted as «came back under»: joining across a
 * hole would report one continuous stretch where the record says it does not know.
 * Same rule the charts follow with `spanGaps` left false, one floor down.
 *
 * A sample exactly AT the limit is not above it. That is not a rounding choice:
 * the limit is a ceiling the catalogue describes, and 120 m is a height it
 * describes, so calling 120,0 an excess would be this function deciding something
 * the source does not say.
 */
export function aboveLimit(
  tMs: Int32Array | number[],
  height: Float32Array | number[],
  limitM: number | null,
): AboveLimit | null {
  if (limitM === null || !Number.isFinite(limitM)) return null;
  const n = Math.min(tMs.length, height.length);
  if (n === 0) return null;

  const spans: AboveLimitSpan[] = [];
  let peak = Number.NEGATIVE_INFINITY;
  let open: AboveLimitSpan | null = null;

  for (let i = 0; i < n; i++) {
    const value = height[i];
    const known = Number.isFinite(value);
    if (known && value > peak) peak = value;
    if (known && value > limitM) {
      if (open === null) open = { fromMs: tMs[i], toMs: tMs[i], peakM: value };
      else {
        open.toMs = tMs[i];
        if (value > open.peakM) open.peakM = value;
      }
      continue;
    }
    if (open !== null) {
      spans.push(open);
      open = null;
    }
  }
  if (open !== null) spans.push(open);

  const seconds = spans.reduce((total, span) => total + (span.toMs - span.fromMs) / 1000, 0);
  return {
    limitM,
    spans,
    peakM: Number.isFinite(peak) ? peak : Number.NaN,
    seconds,
  };
}
