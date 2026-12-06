// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import type { Locale } from '@/i18n';
import type { ChipTone } from '@/ui';

export type Occurrence = components['schemas']['OccurrenceOut'];
export type OccurrenceIn = components['schemas']['OccurrenceIn'];
export type Vocabulary = components['schemas']['VocabularyOut'];
export type Term = components['schemas']['VocabularyTermOut'];

/**
 * THE OCCURRENCE REPORTS, read and written from the field.
 *
 * ## The vocabularies are NOT in this file and must never be
 *
 * `GET /v1/occurrences/vocabulary` serves the nine lists in the reader's
 * language, and `routes/occurrences.py` says why in its own docstring: a list of
 * statuses written into a screen is a second authority on what the route accepts,
 * and the day the two disagree the refusal lands on somebody writing up a bad
 * day. The web holds no table of its own and neither does the phone. What lives
 * here is what a LIST needs and a vocabulary cannot give: which chip tone a value
 * wears, and how the form's fields become a request body.
 *
 * ## Why the tones are a table and not «severe means red»
 *
 * `Chip` carries its tone as INK and a hairline, never a fill, and its own header
 * writes down the reason: `destructive` means one concrete thing — this stops you
 * flying — and a wall of coloured pills is how that stops being read. So only the
 * two classes the regulation escalates get `bad`; the middle of the scale is
 * `warn`, `NO_SAFETY_EFFECT` is `ok` because it IS the good outcome, and
 * «sin determinar» is neutral because it is the honest default the API itself
 * puts on a new report.
 */
export function occurrenceClassTone(value: string | null): ChipTone {
  switch (value) {
    case 'ACCIDENT':
    case 'SERIOUS_INCIDENT':
      return 'bad';
    case 'MAJOR_INCIDENT':
    case 'SIGNIFICANT_INCIDENT':
    case 'INCIDENT':
      return 'warn';
    case 'NO_SAFETY_EFFECT':
      return 'ok';
    default:
      return 'neutral';
  }
}

/**
 * The status chip. A DRAFT is neutral — nothing is wrong with a report somebody
 * has not sent yet — and a CLOSED one is `ok`, which is operational state and not
 * praise: it means the studio has finished with it. Nothing here is `bad`,
 * because a status is a place in a process and never a verdict on a flight.
 */
export function occurrenceStatusTone(value: string | null): ChipTone {
  switch (value) {
    case 'OPEN':
    case 'UNDER_REVIEW':
      return 'info';
    case 'CLOSED':
      return 'ok';
    default:
      return 'neutral';
  }
}

/**
 * One value's label out of a served vocabulary, with the RAW value as the last
 * resort and never a blank.
 *
 * It is the phone's `termLabel` of `incidencias/index.astro`, and the fallback is
 * the same decision: a section this build does not recognise is a list that grew,
 * not a hole, and showing `AIR_OPS` is what somebody transcribes when they come to
 * ask about it. `null` in, `null` out — the screen prints its own dash, because
 * «the API sent nothing» and «the API sent something we do not know» are two
 * different facts.
 */
export function termLabel(terms: Term[] | undefined, value: string | null): string | null {
  if (!value) return null;
  return terms?.find((term) => term.value === value)?.label ?? value;
}

/**
 * A timestamptz as «31 may 2026 · 18:20», in the reader's language.
 *
 * Wrapped like every other formatter of this app and for the same measured
 * reason: `Intl` without ICU turns figures into rubbish with NO error at all (the
 * `/v1/public/stats` lesson), so the fallback is the ISO value — worse-looking,
 * never wrong. The clock is the DEVICE's zone, which is the one a pilot reads,
 * and it is the same zone the form wrote the instant in.
 */
export function formatInstant(iso: string, locale: Locale): string {
  try {
    const when = new Date(iso);
    if (Number.isNaN(when.getTime())) return iso;
    const tag = locale === 'es' ? 'es-ES' : 'en-GB';
    const day = new Intl.DateTimeFormat(tag, {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
    }).format(when);
    const clock = new Intl.DateTimeFormat(tag, {
      hour: '2-digit',
      minute: '2-digit',
    }).format(when);
    return `${day} · ${clock}`;
  } catch {
    return iso;
  }
}

/**
 * WHAT THE FORM HOLDS. Its names are the API's, field for field.
 *
 * That is not tidiness: `apps/web/src/pages/studio/incidencias/nuevo.astro`
 * records that the first version of that screen invented its own — `occurred_on`,
 * `category`, `severity` — and the form was a guaranteed 422 with nothing
 * anywhere going red. The phone adds two fields the web's form does not have
 * (`lat`/`lon`, which a computer cannot read off a GPS) and they are the API's
 * names too.
 */
export type ReportDraft = {
  /** ISO instant. Defaults to now, from the phone's clock — the screen says so. */
  occurredAt: string;
  place: string;
  title: string;
  section: string;
  occurrenceClass: string;
  narrativePrivate: string;
  narrativePublic: string;
  flightId: string | null;
  lat: number | null;
  lon: number | null;
};

/** A blank report, timed by the device. */
export function emptyDraft(now: Date): ReportDraft {
  return {
    occurredAt: now.toISOString(),
    place: '',
    title: '',
    section: '',
    occurrenceClass: 'NOT_DETERMINED',
    narrativePrivate: '',
    narrativePublic: '',
    flightId: null,
    lat: null,
    lon: null,
  };
}

/**
 * The four fields `OccurrenceIn` demands without a default: `place`, `title`,
 * `section` and `narrative_private`. Checked here so the button can say what is
 * missing BEFORE the round trip — the API's 422 is honest and arrives after
 * somebody has already pressed send with a story typed in a field.
 */
export function draftIsComplete(draft: ReportDraft): boolean {
  return (
    draft.place.trim() !== '' &&
    draft.title.trim() !== '' &&
    draft.section !== '' &&
    draft.narrativePrivate.trim() !== ''
  );
}

/**
 * The request body. **The public narrative is `null` when empty and not `''`**,
 * because those are two different statements: the API's own comment says an empty
 * shared narrative means the rest of the studio reads NO narrative, which is the
 * correct outcome and not a gap — nothing derives one half from the other,
 * because stripping names out of free text automatically is the promise this
 * repository does not make.
 *
 * `status` is left to the route's default (`DRAFT`): sending a report is a second
 * gesture with its own transition, and a phone that submitted straight to OPEN
 * would ring the handler's bell for something its author has not finished writing.
 */
export function reportBody(draft: ReportDraft): OccurrenceIn {
  return {
    occurred_at: draft.occurredAt,
    place: draft.place.trim(),
    title: draft.title.trim(),
    section: draft.section as OccurrenceIn['section'],
    occurrence_class: draft.occurrenceClass as OccurrenceIn['occurrence_class'],
    narrative_private: draft.narrativePrivate.trim(),
    narrative_public: draft.narrativePublic.trim() || null,
    ...(draft.flightId ? { flight_id: draft.flightId } : {}),
    ...(draft.lat !== null && draft.lon !== null ? { lat: draft.lat, lon: draft.lon } : {}),
    // The three the model declares with a default and `exclude_none=False` writes
    // as columns. They are sent explicitly because `OccurrenceIn` types them as
    // required, and inventing an injury count is not what «default» means here:
    // zero IS what a report with nobody hurt says.
    injuries_fatal: 0,
    injuries_serious: 0,
    injuries_minor: 0,
    other_aircraft_involved: false,
    status: 'DRAFT',
    reported_to_authority: 'NOT_REPORTED',
  };
}

/**
 * The linked flight, as the whole studio may read it: date and place, never the
 * pilot or the aircraft.
 *
 * `OccurrenceOut` publishes `flight_date`/`flight_place` in the de-identified half
 * and keeps `flight_id`, `pilot_name` and `equipment_id` in the other one — that
 * split is decision (ii) of the report's design and the row must not undo it by
 * joining anything of its own.
 */
export function linkedFlightLine(report: Occurrence, before: string): string | null {
  if (!report.flight_date) return null;
  return report.flight_place
    ? `${before}${report.flight_date} · ${report.flight_place}`
    : `${before}${report.flight_date}`;
}
