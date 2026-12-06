// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * What an occurrence report IS on the wire, and the readers that turn the API's
 * `unknown` into something these screens may paint (issue #239, F1 and F2).
 *
 * ## Why the reading happens here and not in `lib/api.ts`
 *
 * The same reason `lib/replay/context.ts` exists and the module that fetches it
 * refuses to type it: a hand-written `Promise<Occurrence>` in the API client
 * would be this web BLESSING a shape nobody has verified — the `/modelos`
 * incident, where a type asserted fields the API never served and the screen
 * painted blanks with no error anywhere.
 *
 * ## AND THAT IS EXACTLY WHAT HAPPENED HERE, so read this before trusting it
 *
 * F1's screens were written in the SAME wave as the endpoints and against a
 * shape that was still being argued about, so every field name below was a
 * guess — `occurred_on`, `category`, `severity`, a nested `flight` object — and
 * **not one of them is what `routes/occurrences.py` serves**. Nothing went red:
 * `astro check` was happy because the type agreed with the reader, and the API
 * was happy because it answers 200. The screens painted «—» in every column, the
 * de-identified chip never appeared, and creating a report was a guaranteed 422.
 *
 * So this file is now written against `OccurrenceOut` field by field, and the
 * pair is registered in `packages/shared-domain/tests/test_wire_field_names.py`,
 * which crosses the two declarations and fails when they drift. **A hand-written
 * type that copies the wire cannot check the wire** — what checks it is that
 * guard.
 *
 * ## THE PROJECTION, and the one field that says which one arrived
 *
 * Decision 1 of #239: the author and the designated handler read the whole
 * report; the rest of the team reads it WITHOUT what identifies anybody. The API
 * serves ONE shape for the two audiences and `identified` says which one you
 * got — so the signal is a boolean and never «is this key present», which is
 * what the first version of this file read. That absence-based reading was wrong
 * twice over: `narrative_private` is always present (Pydantic serialises it as
 * `null`), so `restrictedProjection` answered `false` for everybody, and an
 * author whose private account is empty would have been painted as a stranger.
 */

/** A `value` → `label` pair as the API publishes a vocabulary, already in the
 *  reader's language. The web holds no table of its own: a list of statuses
 *  written here would be a second authority on what the endpoint accepts. */
export interface OccurrenceTerm {
  value: string;
  label: string;
}

/**
 * The ten vocabularies the forms need, in one read
 * (`GET /v1/occurrences/vocabulary`).
 *
 * `null` in any of them is «this list could not be read», which the form says in
 * words and answers with a plain text field — never with an empty dropdown,
 * which is a control that looks broken and blames the reader.
 */
export interface OccurrenceVocabulary {
  section: OccurrenceTerm[] | null;
  occurrence_class: OccurrenceTerm[] | null;
  flight_phase: OccurrenceTerm[] | null;
  status: OccurrenceTerm[] | null;
  aircraft_damage: OccurrenceTerm[] | null;
  vlos: OccurrenceTerm[] | null;
  operation_category: OccurrenceTerm[] | null;
  reported_to_authority: OccurrenceTerm[] | null;
  probable_cause: OccurrenceTerm[] | null;
  flight_area: OccurrenceTerm[] | null;
  /** The lists that stay in the authority's language. Served so the screen can
   *  say why an English form carries three Spanish dropdowns, rather than
   *  looking half-finished. */
  untranslated: string[];
}

/** One heading of Annex VI, as `GET /v1/occurrences/annex-vi` serves it. */
export interface AnnexEntry {
  code: string;
  section: string;
  subsection: string | null;
  subsection_label: string | null;
  text: string;
  phases: string[];
}

/** The annex WITH its provenance. The two never travel apart: a screen that
 *  painted 74 official sentences without saying which regulation they are from
 *  would be this product presenting a pruned official list as the official one. */
export interface Annex {
  source_url: string;
  vintage: string;
  reviewed_at: string;
  remark_2: string;
  count: number;
  full_count: number;
  pruned_subsection: string;
  pruned_subsection_label: string;
  pruned_count: number;
  entries: AnnexEntry[];
}

/**
 * One act on one report, as the detail route serves it.
 *
 * **Who and when, and no narrative.** There is no free-text field and there must
 * not be one: the conclusion a handler writes lives in `follow_up`, behind the
 * projection, and a copy of it inside a timeline would be a second place for the
 * same words. `actor_name` is a courtesy — an account deleted since leaves the
 * act with its two states and its instant, and no name.
 */
export interface OccurrenceTransition {
  id: string;
  act: string;
  from_status: string;
  to_status: string;
  actor: string | null;
  actor_name: string | null;
  at: string | null;
}

export interface Occurrence {
  id: string;
  /** Whether THIS reader was served the identifying half. */
  identified: boolean;

  // --- the de-identified half: everybody in the studio --------------------
  /** The instant, as an ISO timestamp. It is `occurred_at` on the wire and it
   *  carries the clock — there is no separate day field. */
  occurred_at: string | null;
  place: string | null;
  section: string | null;
  /** The annex's own heading for that section, served rather than held here. */
  section_label: string | null;
  occurrence_code: string | null;
  /** The official sentence of that heading, out of the transcribed annex. */
  occurrence_code_text: string | null;
  occurrence_class: string | null;
  flight_phase: string | null;
  flight_area: string | null;
  probable_cause: string | null;
  aircraft_damage: string | null;
  weather_relevant: boolean | null;
  vlos: string | null;
  operation_category: string | null;
  status: string | null;
  narrative_public: string | null;
  /** The linked flight WITHOUT its ficha (decision (ii) of #239): the date and
   *  the place travel to the whole studio, the pilot and the aircraft do not. */
  flight_date: string | null;
  flight_place: string | null;
  created_at: string | null;
  updated_at: string | null;
  /** What this reader may do to it right now, out of the API's own transition
   *  table. Empty is the ordinary answer for a colleague and for a closed
   *  report — the screen paints no buttons rather than three that refuse. */
  available_acts: string[];
  /** Who moved this report and when (migration 0117). **Only the detail route
   *  fills it**: the list would need one query per row for a timeline no list
   *  paints, so an empty array here is the ordinary answer on a listing. It is
   *  also what a colleague reads on the detail: the row policy is the projection
   *  of the report itself. */
  transitions: OccurrenceTransition[];

  // --- the identifying half: `null` for everybody else --------------------
  title: string | null;
  created_by: string | null;
  handler_user_id: string | null;
  narrative_private: string | null;
  follow_up: string | null;
  flight_id: string | null;
  equipment_id: string | null;
  pilot_name: string | null;
  lat: number | null;
  lon: number | null;
  weather_notes: string | null;
  airspace_class: string | null;
  uspace_sector: string | null;
  injuries_fatal: number | null;
  injuries_serious: number | null;
  injuries_minor: number | null;
  other_aircraft_involved: boolean | null;
  reported_to_authority: string | null;
  reported_at: string | null;
}

/** Who the studio has named to manage its reports, as `GET …/handler` serves it. */
export interface OccurrenceHandler {
  handler_user_id: string | null;
  /** True while nobody has been named and the fallback is whoever owns the
   *  studio. It is said on screen: a default nobody chose is not a decision. */
  is_default: boolean;
}

/** The files kept with one report, and whether they can exist at all. */
export interface OccurrenceAttachment {
  id: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  created_at: string | null;
}

export interface OccurrenceAttachments {
  /** `false` while this build cannot keep files yet. It is a field and not a
   *  status code because the two states are different facts and the screen
   *  paints them differently — see `AttachmentsOut` in the API. */
  available: boolean;
  items: OccurrenceAttachment[];
  max_bytes: number;
  accepted: string[];
}

// --- The readers -------------------------------------------------------------

function record(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function text(value: unknown): string | null {
  if (typeof value !== 'string') return null;
  const trimmed = value.trim();
  return trimmed === '' ? null : trimmed;
}

function requiredText(value: unknown): string | null {
  return typeof value === 'string' && value.trim() !== '' ? value.trim() : null;
}

function bool(value: unknown): boolean | null {
  return typeof value === 'boolean' ? value : null;
}

function num(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function strings(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((entry): entry is string => typeof entry === 'string' && entry !== '');
}

/**
 * The timeline, dropping anything that is not one act.
 *
 * A row with no `act` is not a gap worth painting — a timeline entry that says
 * nothing about what happened reads as a bug — so it is skipped rather than
 * rendered as «—». An absent list is an empty one: that is what a listing serves.
 */
function readTransitions(value: unknown): OccurrenceTransition[] {
  if (!Array.isArray(value)) return [];
  const out: OccurrenceTransition[] = [];
  for (const entry of value) {
    const raw = record(entry);
    if (!raw) continue;
    const id = requiredText(raw.id);
    const act = requiredText(raw.act);
    if (!id || !act) continue;
    out.push({
      id,
      act,
      from_status: requiredText(raw.from_status) ?? '',
      to_status: requiredText(raw.to_status) ?? '',
      actor: text(raw.actor),
      actor_name: text(raw.actor_name),
      at: text(raw.at),
    });
  }
  return out;
}

/**
 * One report, or `null` when what arrived is not one.
 *
 * `id` is the only field whose absence makes the row unusable: everything else
 * has a legitimate empty state, and a report with, say, no place is one somebody
 * has not finished writing rather than a broken payload.
 */
export function readOccurrence(value: unknown): Occurrence | null {
  const raw = record(value);
  if (!raw) return null;
  const id = requiredText(raw.id);
  if (!id) return null;
  return {
    id,
    identified: raw.identified === true,
    occurred_at: text(raw.occurred_at),
    place: text(raw.place),
    section: text(raw.section),
    section_label: text(raw.section_label),
    occurrence_code: text(raw.occurrence_code),
    occurrence_code_text: text(raw.occurrence_code_text),
    occurrence_class: text(raw.occurrence_class),
    flight_phase: text(raw.flight_phase),
    flight_area: text(raw.flight_area),
    probable_cause: text(raw.probable_cause),
    aircraft_damage: text(raw.aircraft_damage),
    weather_relevant: bool(raw.weather_relevant),
    vlos: text(raw.vlos),
    operation_category: text(raw.operation_category),
    status: text(raw.status),
    narrative_public: text(raw.narrative_public),
    flight_date: text(raw.flight_date),
    flight_place: text(raw.flight_place),
    created_at: text(raw.created_at),
    updated_at: text(raw.updated_at),
    available_acts: strings(raw.available_acts),
    transitions: readTransitions(raw.transitions),
    title: text(raw.title),
    created_by: text(raw.created_by),
    handler_user_id: text(raw.handler_user_id),
    narrative_private: text(raw.narrative_private),
    follow_up: text(raw.follow_up),
    flight_id: text(raw.flight_id),
    equipment_id: text(raw.equipment_id),
    pilot_name: text(raw.pilot_name),
    lat: num(raw.lat),
    lon: num(raw.lon),
    weather_notes: text(raw.weather_notes),
    airspace_class: text(raw.airspace_class),
    uspace_sector: text(raw.uspace_sector),
    injuries_fatal: num(raw.injuries_fatal),
    injuries_serious: num(raw.injuries_serious),
    injuries_minor: num(raw.injuries_minor),
    other_aircraft_involved: bool(raw.other_aircraft_involved),
    reported_to_authority: text(raw.reported_to_authority),
    reported_at: text(raw.reported_at),
  };
}

/** A list of reports. Anything that is not one is dropped rather than served as
 *  a hole: a row nobody can identify cannot be opened either. */
export function readOccurrences(value: unknown): Occurrence[] {
  if (!Array.isArray(value)) return [];
  return value.map(readOccurrence).filter((row): row is Occurrence => row !== null);
}

/**
 * Is this the SHORT projection — the one served to whoever is neither the author
 * nor the designated handler?
 *
 * It reads the API's own `identified`, which is a field of the ROW and not a
 * property of the response: a list holding reports this person authored and
 * reports they did not is the ordinary result, and it is exactly what article
 * 16(2) describes.
 */
export function restrictedProjection(row: Occurrence): boolean {
  return !row.identified;
}

function readTerms(value: unknown): OccurrenceTerm[] | null {
  if (!Array.isArray(value)) return null;
  const terms = value
    .map((entry) => {
      const raw = record(entry);
      if (!raw) return null;
      const key = requiredText(raw.value);
      if (!key) return null;
      return { value: key, label: requiredText(raw.label) ?? key };
    })
    .filter((term): term is OccurrenceTerm => term !== null);
  return terms.length > 0 ? terms : null;
}

/** The ten vocabularies. Every one of them is independently `null`-able: a class
 *  list that moved must not take the sections down with it. */
export function readVocabulary(value: unknown): OccurrenceVocabulary {
  const raw = record(value) ?? {};
  return {
    section: readTerms(raw.section),
    occurrence_class: readTerms(raw.occurrence_class),
    flight_phase: readTerms(raw.flight_phase),
    status: readTerms(raw.status),
    aircraft_damage: readTerms(raw.aircraft_damage),
    vlos: readTerms(raw.vlos),
    operation_category: readTerms(raw.operation_category),
    reported_to_authority: readTerms(raw.reported_to_authority),
    probable_cause: readTerms(raw.probable_cause),
    flight_area: readTerms(raw.flight_area),
    untranslated: strings(raw.untranslated),
  };
}

/** What a vocabulary calls a stored value. An unknown one is printed RAW and
 *  never dropped: a value the API added and the screen swallowed is the quiet
 *  half of every drift this repository writes down. */
export function termLabel(terms: OccurrenceTerm[] | null, value: string | null): string | null {
  if (!value) return null;
  return terms?.find((term) => term.value === value)?.label ?? value;
}

export function readHandler(value: unknown): OccurrenceHandler | null {
  const raw = record(value);
  if (!raw) return null;
  return {
    handler_user_id: text(raw.handler_user_id),
    is_default: raw.is_default === true,
  };
}

export function readAnnex(value: unknown): Annex | null {
  const raw = record(value);
  if (!raw) return null;
  const entries = Array.isArray(raw.entries)
    ? raw.entries
        .map((entry) => {
          const item = record(entry);
          if (!item) return null;
          const code = requiredText(item.code);
          const body = requiredText(item.text);
          if (!code || !body) return null;
          return {
            code,
            section: text(item.section) ?? '',
            subsection: text(item.subsection),
            subsection_label: text(item.subsection_label),
            text: body,
            phases: strings(item.phases),
          };
        })
        .filter((entry): entry is AnnexEntry => entry !== null)
    : [];
  if (entries.length === 0) return null;
  return {
    source_url: text(raw.source_url) ?? '',
    vintage: text(raw.vintage) ?? '',
    reviewed_at: text(raw.reviewed_at) ?? '',
    remark_2: text(raw.remark_2) ?? '',
    count: num(raw.count) ?? entries.length,
    full_count: num(raw.full_count) ?? entries.length,
    pruned_subsection: text(raw.pruned_subsection) ?? '',
    pruned_subsection_label: text(raw.pruned_subsection_label) ?? '',
    pruned_count: num(raw.pruned_count) ?? 0,
    entries,
  };
}

export function readAttachments(value: unknown): OccurrenceAttachments | null {
  const raw = record(value);
  if (!raw) return null;
  const items = Array.isArray(raw.items)
    ? raw.items
        .map((entry) => {
          const item = record(entry);
          if (!item) return null;
          const id = requiredText(item.id);
          if (!id) return null;
          return {
            id,
            filename: requiredText(item.filename) ?? id,
            content_type: text(item.content_type) ?? 'application/octet-stream',
            size_bytes: num(item.size_bytes) ?? 0,
            created_at: text(item.created_at),
          };
        })
        .filter((item): item is OccurrenceAttachment => item !== null)
    : [];
  return {
    available: raw.available === true,
    items,
    max_bytes: num(raw.max_bytes) ?? 0,
    accepted: strings(raw.accepted),
  };
}

/**
 * The facts a draft carries out of an event of the black box (#249's hook).
 *
 * **The narrative is NOT here and cannot be.** What we can fill in is what the
 * record measured — when, where, which flight, which heading the event suggests
 * — and the account of what happened is written by the person who was there.
 * Composing it ourselves would be this product writing somebody else's report.
 */
export interface OccurrenceDraft {
  occurred_at: string | null;
  place: string | null;
  lat: number | null;
  lon: number | null;
  flight_phase: string | null;
  flight_id: string | null;
  suggested_code: string | null;
  suggested_code_text: string | null;
  event_kind: string | null;
  event_code: string | null;
  flight_mode: string | null;
}

export function readDraft(value: unknown): OccurrenceDraft | null {
  const raw = record(value);
  if (!raw) return null;
  return {
    occurred_at: text(raw.occurred_at),
    place: text(raw.place),
    lat: num(raw.lat),
    lon: num(raw.lon),
    flight_phase: text(raw.flight_phase),
    flight_id: text(raw.flight_id),
    suggested_code: text(raw.suggested_code),
    suggested_code_text: text(raw.suggested_code_text),
    event_kind: text(raw.event_kind),
    event_code: text(raw.event_code),
    flight_mode: text(raw.flight_mode),
  };
}
