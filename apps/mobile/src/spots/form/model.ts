// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { LngLatPoint } from '@/map';

/**
 * THE PURE HALF OF PUBLISHING AND CORRECTING A SPOT.
 *
 * `SpotForm.tsx` next door wires this to the client and paints; everything that
 * can be wrong on its own lives here, with a test. The rule that shapes the
 * whole file, and it is the one `src/fly/point.ts` already writes down for the
 * airspace: **nothing in it judges the point.** The verdict is the API's
 * (`classify_point`, run at the moment of saving), the controlled lists are the
 * API's, and what these functions do is hold what somebody typed and turn it
 * into the body the route accepts.
 *
 * ## The names are the API's, field for field
 *
 * Not tidiness. `src/occurrences/model.ts` records that the web's first report
 * form invented its own — `occurred_on`, `category` — and was a guaranteed 422
 * with nothing anywhere going red. What is spelt differently here is only what
 * a form holds and a body does not: the two figures somebody types as text
 * (`accessMinutes`) and the two points, which travel as a pair on this side
 * because a map hands over a pair.
 */
export type SpotIn = components['schemas']['SpotIn'];
export type SpotDetail = components['schemas']['SpotDetail'];
export type Vocabulary = components['schemas']['Vocabulary'];

/** A point, in the order the map kit uses. */
export type Point = LngLatPoint;

/**
 * The seven controlled lists, in the order the two screens paint them.
 *
 * It is the web's own order —`drone_types`, `environment`, `obstacles`,
 * `cautions`, `best_time` under their numerals, with `access_modes` inside the
 * access block— plus `takeoff_flags`, which the web's forms do not paint at all
 * and this one does, beside the take-off point it belongs to.
 *
 * The names are the KEYS of `Vocabulary`, so a list renamed in
 * `aerset_domain/spots.py` is a compile error here and not a group of
 * checkboxes that silently stops being painted.
 */
export const VOCABULARY_FIELDS = [
  'drone_types',
  'environment',
  'obstacles',
  'cautions',
  'best_time',
  'access_modes',
  'takeoff_flags',
] as const satisfies readonly (keyof Vocabulary)[];

export type VocabularyField = (typeof VOCABULARY_FIELDS)[number];

/** What the form holds. Everything a person can type is a STRING while they type. */
export type SpotDraft = {
  name: string;
  description: string;
  notes: string;
  takeoffNotes: string;
  accessNotes: string;
  /** Text, so `12,5` survives the keyboard that offered the comma. See `readNumber`. */
  accessMinutes: string;
  /** 1–5, chosen from the five rungs. `null` is «not declared», which is legal. */
  accessDifficulty: number | null;
  /** The link exactly as it is copied from the browser bar. See `videoUrl`. */
  video: string;
  /** Where the spot IS. Without it the airspace cannot be checked at all. */
  point: Point | null;
  /** Where you take off from, when it is not the same place. Optional. */
  takeoff: Point | null;
  terms: Record<VocabularyField, string[]>;
};

/** The empty seven lists. A fresh object every time: a draft owns its arrays. */
function noTerms(): Record<VocabularyField, string[]> {
  return {
    drone_types: [],
    environment: [],
    obstacles: [],
    cautions: [],
    best_time: [],
    access_modes: [],
    takeoff_flags: [],
  };
}

/**
 * A blank form, optionally with the pin already dropped.
 *
 * The point arrives from the phone's own fix or from a suggestion's coordinate
 * (`/studio/spots/nuevo?lat=…&lon=…`), which is the shape `?desde=` has on the
 * web: it PREFILLS and nothing else — the person still types the name and still
 * presses «Publicar», and that press is the opt-in.
 */
export function emptyDraft(point: Point | null = null): SpotDraft {
  return {
    name: '',
    description: '',
    notes: '',
    takeoffNotes: '',
    accessNotes: '',
    accessMinutes: '',
    accessDifficulty: null,
    video: '',
    point,
    takeoff: null,
    terms: noTerms(),
  };
}

/**
 * A video's canonical URL, or `null` when the spot carries none.
 *
 * **The bare id is never enough, and that is measured.** `parse_video` derives
 * the provider from the SHAPE of the id — eleven characters is YouTube, digits
 * only is Vimeo — so a YouTube id that happens to be eleven digits would be
 * stored as Vimeo the moment it is sent back. With the whole URL the provider
 * travels written down. It is the same rule `[slug]/editar.astro` carries, and
 * the same two addresses.
 */
export function videoUrl(
  provider: string | null | undefined,
  id: string | null | undefined,
): string | null {
  if (!id) return null;
  if (provider === 'vimeo') return `https://vimeo.com/${id}`;
  return `https://www.youtube.com/watch?v=${id}`;
}

/**
 * THE SHEET, AS A DRAFT — and this is what stops an edit erasing what it is not
 * looking at.
 *
 * `PUT /v1/spots/{id}` REPLACES the row: `SpotIn` is the whole body and not a
 * patch, so a field that is not sent is not preserved, it is set to null. The
 * web's edit screen answers that by reading the video and the take-off point off
 * the spot and sending them back unshown; this screen SHOWS them, so the answer
 * here is that the draft is SEEDED from the sheet — every field of `SpotIn` has
 * somewhere to come from, and `spotBody` sends all of them.
 *
 * The two are the same rule and it is worth saying which: **what an edit must
 * never do is rewrite a field nobody looked at.** Hiding it and resending it, or
 * showing it filled in, are two ways of not rewriting it; what is forbidden is a
 * form that starts empty over a row that is not.
 */
export function draftFromSpot(spot: SpotDetail): SpotDraft {
  return {
    name: spot.name,
    description: spot.description ?? '',
    notes: spot.notes ?? '',
    takeoffNotes: spot.takeoff_notes ?? '',
    accessNotes: spot.access_notes ?? '',
    accessMinutes:
      spot.access_minutes === null || spot.access_minutes === undefined
        ? ''
        : String(spot.access_minutes),
    accessDifficulty: spot.access_difficulty ?? null,
    video: videoUrl(spot.video_provider, spot.video_id) ?? '',
    point: { lat: spot.lat, lon: spot.lon },
    takeoff:
      spot.takeoff_lat === null ||
      spot.takeoff_lat === undefined ||
      spot.takeoff_lon === null ||
      spot.takeoff_lon === undefined
        ? null
        : { lat: spot.takeoff_lat, lon: spot.takeoff_lon },
    terms: {
      drone_types: [...spot.drone_types],
      environment: [...spot.environment],
      obstacles: [...spot.obstacles],
      cautions: [...spot.cautions],
      best_time: [...spot.best_time],
      access_modes: [...spot.access_modes],
      takeoff_flags: [...spot.takeoff_flags],
    },
  };
}

/** One term ticked or un-ticked. A new array, so React sees the change. */
export function toggleTerm(draft: SpotDraft, field: VocabularyField, value: string): SpotDraft {
  const current = draft.terms[field];
  const next = current.includes(value)
    ? current.filter((term) => term !== value)
    : [...current, value];
  return { ...draft, terms: { ...draft.terms, [field]: next } };
}

/** What a typed figure turned out to be. Blank is not unreadable. */
export type Reading =
  | { kind: 'blank' }
  | { kind: 'number'; value: number }
  | { kind: 'unreadable' };

/**
 * A number somebody typed, with the COMMA accepted.
 *
 * `Number('12,5')` is `NaN`, and a Spanish keyboard offers the comma on the
 * number pad — the whole of issue #178 on the web, where a decimal written the
 * way this product's audience writes it disappeared with the form saying it had
 * saved. The web answers that with `packages/numbers`, which cannot be imported
 * here: it lives outside this workspace and this app resolves nothing across
 * that boundary. What travels is the RULE and not the file.
 *
 * What it does NOT do is the millares half of `readNumber`. The two fields on
 * this screen are minutes on foot (0–600) and a difficulty rung (1–5): there is
 * no figure here big enough for a thousands separator to be ambiguous, and
 * folding `1.184` into 1184 is exactly the direction `packages/numbers` refuses
 * to take for Spanish because it changes the meaning of a stored value.
 *
 * **Blank is not unreadable**, which is the distinction the web had to write
 * down twice: an empty optional field is a legitimate answer and says nothing,
 * while `abc` is a value the screen has to hand back.
 */
export function readNumber(raw: string): Reading {
  const text = raw.trim();
  if (!text) return { kind: 'blank' };
  const value = Number(text.replace(',', '.'));
  if (!Number.isFinite(value)) return { kind: 'unreadable' };
  return { kind: 'number', value };
}

/**
 * What is wrong with a draft, named by what the screen has to say.
 *
 * Keys and not sentences: the words live in the catalogue, in both languages,
 * and a model that carried them would be a second place where copy is written.
 */
export const SPOT_PROBLEMS = [
  'nameTooShort',
  'nameTooLong',
  'pointRequired',
  'pointOutOfRange',
  'takeoffOutOfRange',
  'minutesUnreadable',
  'minutesOutOfRange',
  'difficultyOutOfRange',
] as const;

export type SpotProblem = (typeof SPOT_PROBLEMS)[number];

/** `SpotIn`'s own bounds, written once. Widening one here without widening it in
 * `routes/spots.py` turns a named refusal into a 422 that names no field. */
export const NAME_MIN = 3;
export const NAME_MAX = 120;
export const ACCESS_MINUTES_MAX = 600;
export const DIFFICULTY_MIN = 1;
export const DIFFICULTY_MAX = 5;

function inRange(point: Point): boolean {
  return point.lat >= -90 && point.lat <= 90 && point.lon >= -180 && point.lon <= 180;
}

/**
 * Everything the phone can refuse without asking, in the order it is read.
 *
 * It MIRRORS `SpotIn` and never replaces it: the API validates again, and it is
 * the API that decides. What this buys is that the refusal names the field in
 * the reader's own language instead of arriving as «Input should be a valid
 * number · Input should be a valid number» with neither field named, which is
 * what the web measured before it grew the same guard.
 */
export function validate(draft: SpotDraft): SpotProblem[] {
  const problems: SpotProblem[] = [];

  const name = draft.name.trim();
  if (name.length < NAME_MIN) problems.push('nameTooShort');
  else if (name.length > NAME_MAX) problems.push('nameTooLong');

  if (draft.point === null) problems.push('pointRequired');
  else if (!inRange(draft.point)) problems.push('pointOutOfRange');

  if (draft.takeoff !== null && !inRange(draft.takeoff)) problems.push('takeoffOutOfRange');

  const minutes = readNumber(draft.accessMinutes);
  if (minutes.kind === 'unreadable') problems.push('minutesUnreadable');
  else if (minutes.kind === 'number') {
    if (
      !Number.isInteger(minutes.value) ||
      minutes.value < 0 ||
      minutes.value > ACCESS_MINUTES_MAX
    ) {
      problems.push('minutesOutOfRange');
    }
  }

  if (
    draft.accessDifficulty !== null &&
    (draft.accessDifficulty < DIFFICULTY_MIN || draft.accessDifficulty > DIFFICULTY_MAX)
  ) {
    problems.push('difficultyOutOfRange');
  }

  return problems;
}

/** Trimmed, or `null` — never the empty string: the column is nullable and «» is not «nothing». */
function orNull(raw: string): string | null {
  const text = raw.trim();
  return text ? text : null;
}

/**
 * THE BODY, for the POST and for the PUT alike — and one function on purpose.
 *
 * `POST /v1/spots` and `PUT /v1/spots/{id}` take the SAME model, so two
 * composers would be two places for a field to go missing, and the one that
 * goes missing on the PUT is the one that gets nulled. Every key of `SpotIn` is
 * written here; `model.test.ts` crosses that against the generated client, so a
 * field added to the contract fails the suite instead of being quietly dropped
 * from every edit.
 *
 * Call it on a draft `validate` has cleared: the point is read as present.
 */
export function spotBody(draft: SpotDraft): SpotIn {
  const point = draft.point;
  if (point === null) throw new Error('spotBody: the point is required; validate first');
  const minutes = readNumber(draft.accessMinutes);

  return {
    name: draft.name.trim(),
    lat: point.lat,
    lon: point.lon,
    description: orNull(draft.description),
    notes: orNull(draft.notes),
    takeoff_lat: draft.takeoff?.lat ?? null,
    takeoff_lon: draft.takeoff?.lon ?? null,
    takeoff_notes: orNull(draft.takeoffNotes),
    access_minutes: minutes.kind === 'number' ? minutes.value : null,
    access_difficulty: draft.accessDifficulty,
    access_notes: orNull(draft.accessNotes),
    video: orNull(draft.video),
    drone_types: draft.terms.drone_types,
    environment: draft.terms.environment,
    obstacles: draft.terms.obstacles,
    cautions: draft.terms.cautions,
    best_time: draft.terms.best_time,
    access_modes: draft.terms.access_modes,
    takeoff_flags: draft.terms.takeoff_flags,
  };
}

/**
 * A refusal the phone must NOT offer to retry.
 *
 * `main.py` puts the stable key of every refusal on the wire since wave 69, and
 * `src/spots/recorder/api.ts` writes down what it is for: a dead line deserves
 * another attempt by definition, and a refusal about the BODY never does —
 * sending the same body again produces the same sentence for as long as
 * somebody keeps pressing.
 *
 * Here the families are `spot.*` (the vocabularies, the near/box door) and
 * `image.*` (the video link, which `parse_video` refuses by shape). A refusal
 * with NO key stays retryable: the screen only closes the door on what it can
 * name.
 */
export function isRetryable(code: string | null): boolean {
  if (!code) return true;
  return !(code.startsWith('spot.') || code.startsWith('image.'));
}

/**
 * The `code` of a problem+json, or `null`.
 *
 * There is a second copy of these four lines in `src/spots/recorder/api.ts`, and
 * that file explains why it is not in the shared client: branching on WHICH
 * refusal came back is a decision a screen has to justify, and a helper beside
 * `refusalText` would invite the next one to branch without reading why. This is
 * the second screen that has to. **The third one moves it to
 * `src/api/client.ts`** — two readers is a pattern, three is a rule, and by then
 * the invitation is worth less than the copy.
 */
export function refusalCode(error: unknown): string | null {
  if (error && typeof error === 'object' && 'code' in error) {
    const code = (error as { code?: unknown }).code;
    if (typeof code === 'string' && code) return code;
  }
  return null;
}
