// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Helpers for the SSR form flow (POST → API → redirect).
 *
 * **It ALWAYS runs on the server** (hence the `import` of `lib/api`, which
 * reads `astro:env/server`). No React island imports this file, and if one did
 * the build would fail out loud, which is the good side.
 */

import { type NumberSpec, readNumber, UnreadableNumber } from '@numbers';
import { ApiError } from '@/lib/api';
import type { Locale } from '@/lib/i18n';
import { formErrorsFor } from '@/lib/i18n/messages';
import { validationSentence } from '@/lib/validation-issues';

export {
  fieldChecked,
  fieldCheckedIn,
  fieldValue,
  type Submitted,
  submittedValues,
} from '@/lib/submitted';
/**
 * What somebody TYPED, re-exported so a screen has ONE door (issue #255).
 *
 * The implementation lives in `lib/submitted.ts` and imports nothing, which is
 * what lets `node --test` run it: this file cannot be imported by plain node —
 * `@numbers` is a `tsconfig` alias and `lib/api` reads `astro:env/server`. Same
 * split as `num()` delegating to `packages/numbers`, and the header of that file
 * carries the measurement.
 */
export { keepCurrentOption, keepIfBlank } from '@/lib/validation-issues';

export const str = (fd: FormData, key: string): string => String(fd.get(key) ?? '').trim();

export const optStr = (fd: FormData, key: string): string | null => str(fd, key) || null;

export const bool = (fd: FormData, key: string): boolean => fd.get(key) != null;

/**
 * A number typed by a person. `null` is «lo dejó en blanco».
 *
 * **It does not parse: it delegates to `packages/numbers`, the only place in the
 * repository where a number is read** (issue #178). This used to do
 * `Number(raw)`, so `12,5` was `NaN` and ended up as `null` saying nothing — and
 * `12,5` is how a decimal is written in this product's language. What cannot be
 * read now raises `UnreadableNumber`; what paints it is `errorMessage`.
 *
 * The `formato` is not decoration: the label is what gets read in the error
 * message, and `entero`/`min`/`max` are the constraints that USED to live in the
 * HTML `type="number"`/`min`/`max` attributes, where they blocked the submission
 * of the whole form (rule of `DESIGN.md`).
 */
export const num = (fd: FormData, key: string, formato: NumberSpec): number | null =>
  readNumber(str(fd, key), formato);

/**
 * The sentence somebody is shown when their POST does not go through.
 *
 * Three origins and a single place where they are decided: what we could not
 * read here (with the field named), what the API rejected (its `detail`, in
 * Spanish) and everything else. Copying it into every screen is how an
 * `UnreadableNumber` ends up painted as «Error inesperado» in the tenth one.
 */
/**
 * The one sentence this file composes, in each language (issue #226).
 *
 * The other two branches are NOT translated here and each absence is a
 * decision, and the two reasons are different ones:
 *
 *   - `ApiError.detail` is composed by the SERVER and is printed as it arrives.
 *     A page that re-words a server sentence is a second authority on what
 *     happened. Since #226 that sentence comes out of the Python catalogue in
 *     the reader's own language, so there is nothing left to re-word.
 *   - `UnreadableNumber.message` is written by `@numbers`, and **it is
 *     translated THERE** — the four sentences have their own per-language table
 *     beside the numeric conventions, because that module imports nothing and
 *     that is what keeps it runnable with `node --test` and shareable by path
 *     between the two webs. It already receives the locale through
 *     `NumberSpec.locale`, which every studio call names.
 */
const UNEXPECTED: Record<Locale, string> = {
  es: 'Error inesperado',
  en: 'Unexpected error',
};

/**
 * **FastAPI's own 422 is the exception to «printed as it arrives»** (production,
 * 2026-10-02): its `detail` is not a sentence the server composed but a list of
 * Pydantic's English (`Input should be a valid UUID, … found 0`). `ApiError`
 * keeps the FIELD of each item, and the sentence comes from the catalogue
 * (`formErrors`), per field, in the reader's language — never the raw text.
 *
 * `fallback` is the screen's own words for «something else went wrong», for the
 * screens that had their own (`copy.unexpectedError`) before they came here.
 */
export function errorMessage(e: unknown, locale: Locale = 'es', fallback?: string): string {
  if (e instanceof UnreadableNumber) return e.message;
  if (e instanceof ApiError) {
    if (e.issues && e.issues.length > 0) return validationSentence(e.issues, formErrorsFor(locale));
    return e.detail;
  }
  return fallback ?? UNEXPECTED[locale];
}

/** Deadline urgency for a permit request, used to pick the tag tone. */
export function deadlineTone(
  deadline: string | null,
  today = new Date(),
): 'warn' | 'accent' | 'default' {
  if (!deadline) return 'default';
  const days = Math.ceil((new Date(deadline).getTime() - today.getTime()) / 86_400_000);
  if (days < 0) return 'warn';
  if (days <= 7) return 'accent';
  return 'default';
}

export function daysUntil(date: string, today = new Date()): number {
  return Math.ceil((new Date(date).getTime() - today.getTime()) / 86_400_000);
}

export const ENVIRONMENTS = [
  ['URBAN', 'Urbano'],
  ['RURAL', 'Rural'],
  ['COASTAL', 'Costa'],
  ['INDUSTRIAL', 'Industrial'],
  ['PROTECTED_NATURAL', 'Espacio natural'],
] as const;

export const PROJECT_STATUSES = [
  ['IDEA', 'Idea'],
  ['PREPRO', 'Preproducción'],
  ['SHOOT', 'Rodaje'],
  ['POST', 'Postproducción'],
  ['DELIVERED', 'Entregado'],
  ['PUBLISHED', 'Publicado'],
] as const;

export const SHOOT_STATUSES = [
  ['PLANNED', 'Planificado'],
  ['PERMITS_PENDING', 'Permisos pendientes'],
  ['READY', 'Listo'],
  ['DONE', 'Rodado'],
  ['CANCELLED', 'Cancelado'],
] as const;

export const EQUIPMENT_CATEGORIES = [
  ['DRONE_FPV', 'Dron FPV'],
  ['DRONE_STAB', 'Dron estabilizado'],
  ['REMOTE', 'Mando / radio control'],
  ['CAMERA', 'Cámara'],
  ['LENS', 'Óptica'],
  ['GIMBAL', 'Gimbal'],
  ['BATTERY', 'Batería'],
  ['FILTER', 'Filtro'],
  ['ACCESSORY', 'Accesorio'],
] as const;

export const EQUIPMENT_STATUSES = [
  ['OPERATIONAL', 'Operativo'],
  ['MAINTENANCE', 'Mantenimiento'],
  ['RETIRED', 'Retirado'],
] as const;

export const PERMIT_STATUSES = [
  ['PENDING', 'Pendiente'],
  ['SUBMITTED', 'Presentado'],
  ['APPROVED', 'Aprobado'],
  ['REJECTED', 'Denegado'],
  ['NOT_REQUIRED', 'No aplica'],
] as const;

/**
 * A person's two roles ON A SHOOT (issue #114).
 *
 * Mirror of `CrewRole` in `packages/shared-domain/enums.py`, and
 * `test_crew_roles.py` crosses the two files and fails if they drift apart —
 * same discipline as `DOCUMENT_KINDS`, and for the same reason: the role decides
 * what paperwork is demanded of whom.
 */
export const CREW_ROLES = [
  ['PILOT', 'Piloto'],
  ['OBSERVER', 'Observador'],
] as const;

/**
 * Who did a repair (issue #113).
 *
 * Mirror of `RepairedBy` in `packages/shared-domain/enums.py` and of migration
 * 0072's `CHECK`; `test_repairs_vocabulary.py` crosses the three copies, same
 * discipline as `CREW_ROLES` and `DOCUMENT_KINDS`.
 */
export const REPAIRED_BY = [
  ['OPERATOR', 'El propio operador'],
  ['CREW', 'Alguien del reparto'],
  ['WORKSHOP', 'Un taller externo'],
] as const;

export const OPERATION_TYPES = [
  ['VLOS', 'VLOS — en visual directa'],
  ['EVLOS', 'EVLOS — visual con observadores'],
  ['BVLOS', 'BVLOS — más allá del alcance visual'],
] as const;

// Autonomous communities in the official INE long form, so the value matches the
// MIR form's own CC.AA. option text (e.g. "Asturias, Principado de").
export const SPAIN_REGIONS = [
  'Andalucía',
  'Aragón',
  'Asturias, Principado de',
  'Balears, Illes',
  'Canarias',
  'Cantabria',
  'Castilla y León',
  'Castilla - La Mancha',
  'Cataluña',
  'Comunitat Valenciana',
  'Extremadura',
  'Galicia',
  'Madrid, Comunidad de',
  'Murcia, Región de',
  'Navarra, Comunidad Foral de',
  'País Vasco',
  'Rioja, La',
  'Ceuta',
  'Melilla',
] as const;

/**
 * The two folders, and **the vocabulary the documents screen groups by**.
 *
 * Mirror of `DocumentCategory` in `packages/shared-domain/enums.py`, and
 * `test_document_categories.py` reads THIS file and fails if the two drift —
 * same discipline as `DOCUMENT_KINDS` right below, and for a harder reason: a
 * folder the screen does not know about is a folder whose papers cannot be
 * seen, downloaded or deleted from anywhere in the product. That is issue #65's
 * rule applied to a vocabulary instead of to a plan: a screen does not decide on
 * its own, the chain is one.
 */
export const DOCUMENT_CATEGORIES = [
  ['PILOT', 'Documentos del piloto'],
  ['FLIGHT_PERMIT', 'Permisos de vuelo'],
] as const;

/**
 * What the sector actually files, split by folder.
 *
 * **It mirrors `DocumentKind` in `packages/shared-domain/enums.py`**, and
 * `test_document_kinds.py` reads THIS file and fails if the two drift apart —
 * same discipline as `test_plan_limits_web.py` with the plans, and for the same
 * reason: a kind that does not exist here is a paper nobody can file properly,
 * and the filing decides which requirement the flight manual records as backed.
 *
 * The order is the folder's, not alphabetical: first what is permanent
 * (registration, qualifications), then what expires, and the drawers last.
 */
export const DOCUMENT_KINDS = {
  PILOT: [
    ['OPERATOR_REGISTRATION', 'Registro de operador'],
    ['PILOT_TRAINING_A1_A3', 'Formación A1/A3'],
    ['PILOT_COMPETENCE_A2', 'Competencia A2'],
    ['RADIO_OPERATOR', 'Certificado de radiofonista'],
    ['QUALIFICATION', 'Titulación (varias o sin especificar)'],
    ['INSURANCE', 'Seguro'],
    ['OPERATIONS_MANUAL', 'Manual de operaciones'],
    ['SAFETY_STUDY', 'Estudio aeronáutico de seguridad'],
    ['JUST_CULTURE_POLICY', 'Reglamento interno de cultura justa'],
    ['OTHER', 'Otros'],
    ['UNCLASSIFIED', 'Sin clasificar'],
  ],
  FLIGHT_PERMIT: [
    ['STS_ES_01', 'Declaración STS-ES-01'],
    ['STS_ES_02', 'Declaración STS-ES-02'],
    ['STS_EU_01', 'Declaración STS-EU-01'],
    ['STS_EU_02', 'Declaración STS-EU-02'],
    ['STS_DECLARATION', 'Declaración STS (escenario sin especificar)'],
    ['MIR_REQUEST', 'Solicitudes M.I.'],
    ['EARO', 'EAROs'],
    ['OTHER', 'Otros'],
    ['UNCLASSIFIED', 'Sin clasificar'],
  ],
} as const;

/** A `[value, label]` list, which is the shape every `<select>` here is built from. */
export type LabelledPairs = readonly (readonly [string, string])[];

/**
 * Every kind, once, in folder order — for a row filed OUTSIDE the vocabulary.
 *
 * `documents.category` is a bare `varchar(30)` with no `CHECK` (migration 0012;
 * 0066 only constrained `kind`), so a row written straight to the database can
 * carry a folder this product does not know. `_validate_slot` closes the front
 * door, and this list is what lets the screen still show what got in some other
 * way: without a folder there is no per-folder list of kinds, and the whole
 * vocabulary is the only honest answer.
 *
 * It is DERIVED and never written out: a hand-written third copy is the one that
 * falls behind. Deduplicated because `OTHER` and `UNCLASSIFIED` live in both
 * folders.
 */
export const ALL_DOCUMENT_KINDS: LabelledPairs = [
  ...new Map(
    (Object.values(DOCUMENT_KINDS).flat() as LabelledPairs).map((pair) => [pair[0], pair]),
  ).values(),
];

/**
 * The kinds offered for a folder — the whole vocabulary when the folder is not
 * one of ours. Never `undefined`, which is what `DOCUMENT_KINDS[x]` returns for
 * an unknown key and what made `labelOf` throw on the row it was meant to draw.
 */
export function documentKindsOf(category: string): LabelledPairs {
  return DOCUMENT_KINDS[category as keyof typeof DOCUMENT_KINDS] ?? ALL_DOCUMENT_KINDS;
}

/**
 * The options of a kind `<select>`, with the STORED value guaranteed to be among
 * them.
 *
 * Without this, a row whose kind does not belong to its folder renders a select
 * where nothing is selected, the browser picks the first option, and saving the
 * form rewrites the kind to something nobody chose — silently, in the screen
 * that decides which requirement the flight manual considers backed. `labelOf` already
 * falls back to the raw value; this is the same courtesy for the control.
 */
export function kindOptions(kinds: LabelledPairs, current: string): LabelledPairs {
  return kinds.some(([value]) => value === current) ? kinds : [...kinds, [current, current]];
}

/**
 * The dropdown value that means «detéctalo tú».
 *
 * It is the EMPTY string, not a sentinel value: that way an untouched `<select>`
 * sends an empty field and the API reads it as the absence of a choice. An
 * `AUTO` would have had to exist in `DocumentKind` too, that is, a value of the
 * vocabulary that can never be stored.
 */
export const DOCUMENT_KIND_AUTO = '';

export function labelOf(pairs: readonly (readonly [string, string])[], value: string): string {
  return pairs.find(([k]) => k === value)?.[1] ?? value;
}

/* ── The vocabularies in a second language (issue #226, the studio's phase 2) ──
   ## Why the translation sits BESIDE the lists and never inside them

   Every constant above is a mirror of an `enums.py` vocabulary, and four tests
   —`test_document_kinds`, `test_document_categories`, `test_crew_roles`,
   `test_repairs_vocabulary`— read THIS file with a regex anchored on
   `export const X = [ ['VALUE', 'Label'] … ] as const;`. Nesting a locale inside
   those lists would make each of those parsers read `en` as a vocabulary value:
   a guard that stops seeing, which is the same decision `capacidades.ts` took
   for `RECUENTOS` and `CUPOS_MENSUALES`. So the Spanish keeps the exact shape it
   had, and the other languages are a map to the side.

   ## Why they are keyed by VOCABULARY and not flattened by value

   Because `PILOT` is two different things: a crew role («Piloto») and a document
   folder («Documentos del piloto»). One flat table would silently pick whichever
   was written last, and the wrong one is a label that is not wrong enough to be
   noticed.

   ## What is NOT here, and it is a decision

   `SPAIN_REGIONS`. Those are the INE's own long forms and they have to match the
   MIR form's option text character for character — a translated «Balears, Illes»
   names no autonomous community and would stop matching the form this product
   fills in. Same rule as a plan's name: it is a value, not a label.
   ─────────────────────────────────────────────────────────────────────────── */

/** The name of a vocabulary, i.e. of one of the lists above. */
export type VocabularyName =
  | 'environments'
  | 'projectStatuses'
  | 'shootStatuses'
  | 'equipmentCategories'
  | 'equipmentStatuses'
  | 'permitStatuses'
  | 'crewRoles'
  | 'repairedBy'
  | 'operationTypes'
  | 'documentCategories'
  | 'documentKinds';

/** The source list behind each name. Derived, so a list cannot be forgotten. */
const SOURCE: Record<VocabularyName, LabelledPairs> = {
  environments: ENVIRONMENTS,
  projectStatuses: PROJECT_STATUSES,
  shootStatuses: SHOOT_STATUSES,
  equipmentCategories: EQUIPMENT_CATEGORIES,
  equipmentStatuses: EQUIPMENT_STATUSES,
  permitStatuses: PERMIT_STATUSES,
  crewRoles: CREW_ROLES,
  repairedBy: REPAIRED_BY,
  operationTypes: OPERATION_TYPES,
  documentCategories: DOCUMENT_CATEGORIES,
  documentKinds: ALL_DOCUMENT_KINDS,
};

/**
 * `Record<Exclude<Locale, 'es'>, …>` and every name required: a new language
 * does not compile until somebody has written all eleven vocabularies. A
 * `Partial` with a silent fall back to Spanish would leave half a dropdown in
 * the source language with no error at all.
 *
 * **The class markings, the STS scenarios and the sight modes keep their
 * names** — `A1/A3`, `STS-ES-01`, `VLOS` — because they are what EASA and AESA
 * call them, and an acronym translated names nothing. What moves is the prose
 * around them.
 */
const VOCABULARY_BY_LOCALE: Record<
  Exclude<Locale, 'es'>,
  Record<VocabularyName, Record<string, string>>
> = {
  en: {
    environments: {
      URBAN: 'Urban',
      RURAL: 'Rural',
      COASTAL: 'Coast',
      INDUSTRIAL: 'Industrial',
      PROTECTED_NATURAL: 'Natural area',
    },
    projectStatuses: {
      IDEA: 'Idea',
      PREPRO: 'Pre-production',
      SHOOT: 'Shoot',
      POST: 'Post-production',
      DELIVERED: 'Delivered',
      PUBLISHED: 'Published',
    },
    shootStatuses: {
      PLANNED: 'Planned',
      PERMITS_PENDING: 'Permits pending',
      READY: 'Ready',
      DONE: 'Shot',
      CANCELLED: 'Cancelled',
    },
    equipmentCategories: {
      DRONE_FPV: 'FPV drone',
      DRONE_STAB: 'Stabilised drone',
      REMOTE: 'Controller / radio',
      CAMERA: 'Camera',
      LENS: 'Lens',
      GIMBAL: 'Gimbal',
      BATTERY: 'Battery',
      FILTER: 'Filter',
      ACCESSORY: 'Accessory',
    },
    equipmentStatuses: {
      OPERATIONAL: 'Operational',
      MAINTENANCE: 'Maintenance',
      RETIRED: 'Retired',
    },
    permitStatuses: {
      PENDING: 'Pending',
      SUBMITTED: 'Filed',
      APPROVED: 'Approved',
      REJECTED: 'Refused',
      NOT_REQUIRED: 'Does not apply',
    },
    crewRoles: { PILOT: 'Pilot', OBSERVER: 'Observer' },
    repairedBy: {
      OPERATOR: 'The operator themselves',
      CREW: 'Somebody on the crew',
      WORKSHOP: 'An outside workshop',
    },
    operationTypes: {
      VLOS: 'VLOS — in direct sight',
      EVLOS: 'EVLOS — sight kept by observers',
      BVLOS: 'BVLOS — beyond visual line of sight',
    },
    documentCategories: { PILOT: 'Pilot paperwork', FLIGHT_PERMIT: 'Flight permits' },
    documentKinds: {
      OPERATOR_REGISTRATION: 'Operator registration',
      PILOT_TRAINING_A1_A3: 'A1/A3 training',
      PILOT_COMPETENCE_A2: 'A2 competence',
      RADIO_OPERATOR: 'Radio operator certificate',
      QUALIFICATION: 'Qualification (several or unspecified)',
      INSURANCE: 'Insurance',
      OPERATIONS_MANUAL: 'Operations manual',
      SAFETY_STUDY: 'Aeronautical safety study',
      JUST_CULTURE_POLICY: 'Just-culture policy',
      OTHER: 'Other',
      UNCLASSIFIED: 'Unclassified',
      STS_ES_01: 'STS-ES-01 declaration',
      STS_ES_02: 'STS-ES-02 declaration',
      STS_EU_01: 'STS-EU-01 declaration',
      STS_EU_02: 'STS-EU-02 declaration',
      STS_DECLARATION: 'STS declaration (scenario unspecified)',
      MIR_REQUEST: 'M.I. requests',
      EARO: 'EAROs',
    },
  },
};

/**
 * One vocabulary as `[value, label]` pairs in one language — what a `<select>`
 * is built from, and the ONLY door to these labels outside Spanish.
 *
 * The ORDER is always the source list's: the folders sort by what is permanent
 * first, the statuses by the shape of the work, and re-sorting a dropdown per
 * language would move the option somebody's muscle memory reaches for.
 */
export function optionsIn(name: VocabularyName, locale: Locale): LabelledPairs {
  const pairs = SOURCE[name];
  if (locale === 'es') return pairs;
  const table = VOCABULARY_BY_LOCALE[locale][name];
  return pairs.map(([value, label]) => [value, table[value] ?? label] as const);
}

/**
 * One value's label in one language, with the raw value as the last resort.
 *
 * Answering with the value itself is what `labelOf` already did for a kind
 * stored outside its folder's list, and it is louder than a blank: the screen
 * shows `OPERATOR` rather than an empty tag, which is what somebody transcribes
 * when they come to ask about it.
 */
export function labelIn(name: VocabularyName, value: string, locale: Locale): string {
  return labelOf(optionsIn(name, locale), value);
}
