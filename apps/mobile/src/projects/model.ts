// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';
import { type Shoot, splitDiary } from '@/shoots/model';
import type { ChipTone } from '@/ui';

/**
 * PROYECTOS, as a phone reads them: the work, its shoots and its storyboard.
 *
 * ## What is the studio's and what is this module's
 *
 * The VOCABULARY is the studio's — the six states of `PROJECT_STATUSES` in
 * `apps/web/src/lib/forms.ts`, which mirror `enums.py` — and the words live in
 * the catalogue keyed by the GENERATED type, so a seventh state is a compile
 * error and never a card wearing `PRE_PRODUCTION` raw.
 *
 * What this module adds is the two joins the API leaves to the caller, and both
 * are the SAME join the web already does by hand:
 *
 * - **A project's shoots** are `GET /v1/shoots` filtered by `project_id`
 *   (`proyectos/[id].astro`, line for line). There is no
 *   `GET /v1/projects/{id}/shoots`, checked in `routes/projects.py` before
 *   writing this.
 * A client's projects used to be the second of those joins, and they no longer
 * are: `GET /v1/clients/{id}/projects` answers `ClientProjectOut` since contract
 * 1.9.0, so `clientes/[id].tsx` asks the route instead of filtering the studio's
 * whole register here. `projectsOfClient` went with it — a join nobody makes any
 * more is a join that ages.
 *
 * `shootsOfProject` is a pure function and takes «today» as an argument for the reason
 * `@/shoots/model` writes down: `scheduled_date` is a calendar date with no zone,
 * so the comparison has to be made in the calendar the reader is standing in.
 */
export type Project = components['schemas']['ProjectOut'];
export type ProjectStatus = components['schemas']['ProjectStatus'];
export type Frame = components['schemas']['FrameOut'];
export type Storyboard = components['schemas']['StoryboardOut'];

/**
 * The status chip, and its tone is NEUTRAL for all six states.
 *
 * The studio's own decision, not an omission: `/studio/proyectos` paints
 * `<Tag label={…} />` with no tone at all. `DESIGN.md` is the reason — `ok` is an
 * OPERATIONAL state, so painting `DELIVERED` green would read as a clearance of
 * some kind, and `IDEA` is not a warning. The sheet's header on the web wears
 * `tone="accent"`, which has no counterpart in this kit; `@/shoots/model` made
 * the same call for the same reason, so the two sheets stay consistent with each
 * other rather than each inventing a colour.
 */
export function statusTone(): ChipTone {
  return 'neutral';
}

/**
 * The shoots of one project, in the order this screen paints them.
 *
 * `splitDiary` is reused whole — «Próximos» soonest first, «Pasados» most recent
 * first, today filed under the first — and then FLATTENED, because a project's
 * sheet is not the diary: it is one block of one record, and two sub-headings
 * inside it would compete with the sheet's own numbered sections. What survives
 * the flattening is the direction, which is the part somebody actually reads: the
 * next shoot of this project is the first card.
 *
 * The alternative was sorting here by date descending. It was rejected because it
 * would be a SECOND ordering of shoots in this app, and the day the diary's rule
 * changes the two screens would disagree about which of two shoots on one morning
 * is «the first».
 */
export function shootsOfProject(shoots: Shoot[], projectId: string, today: string): Shoot[] {
  const mine = shoots.filter((shoot) => shoot.project_id === projectId);
  const { upcoming, past } = splitDiary(mine, today);
  return [...upcoming, ...past];
}

/**
 * Who the client is on a row, and WHICH of the three answers it is.
 *
 * Three and not two, which is the whole point: `record` is a client with a ficha
 * and an id to open; `text` is the free text from before migration 0065, shown as
 * it is with a `sin ficha` tag beside it — the web's own decision, because
 * printing it plain would make one believe that client is already grouped; and
 * `none` is no client at all, which is a legitimate state and not an oversight.
 *
 * Measured on 2026-08-12 by the migration's own author: zero rows with a value in
 * local, stg and production. So `text` is almost never painted — it is here so
 * that whatever gets typed between two deployments does not stay invisible.
 */
export type ClientOnProject =
  | { kind: 'record'; id: string; name: string }
  | { kind: 'text'; name: string }
  | { kind: 'none' };

export function clientOnProject(project: Project): ClientOnProject {
  if (project.client_id && project.client_name) {
    return { kind: 'record', id: project.client_id, name: project.client_name };
  }
  if (project.client) return { kind: 'text', name: project.client };
  return { kind: 'none' };
}

/**
 * The meta line of a frame: where it is shot from, what with, how high, when.
 *
 * The labels come off the WIRE (`StoryboardOut.vocabularies`) and never from the
 * catalogue, exactly as `components/storyboard/Board.tsx` reads them — the API
 * serves the vocabulary beside the frames so the screen shows what the API
 * accepts, from one list. A slug with no entry paints ITSELF rather than
 * disappearing: a frame stored with a term that has since been retired is a frame
 * whose point of view somebody still needs to read.
 *
 * The altitude is appended as `120 m` through the caller's own formatter, because
 * it is a quantity somebody reads and not a code they transcribe.
 */
export function frameMeta(
  frame: Frame,
  vocabularies: Storyboard['vocabularies'],
  altitude: (metres: number) => string,
): string[] {
  const parts: string[] = [];
  const label = (field: string, slug: string | null): string | null =>
    slug ? (vocabularies[field]?.[slug] ?? slug) : null;

  const ordered = [
    label('shot_sources', frame.shot_source),
    label('shot_types', frame.shot_type),
    label('camera_moves', frame.camera_move),
    frame.altitude_m != null ? altitude(frame.altitude_m) : null,
    label('times_of_day', frame.time_of_day),
  ];
  for (const part of ordered) if (part) parts.push(part);
  return parts;
}

/**
 * The CALENDAR DAY of a timestamp, so `@/format.formatDate` can read it.
 *
 * Measured on the simulator on 2026-09-10, and it is why this function exists at
 * all: `ProjectOut.created_at` is a `datetime` (`2026-07-24T08:31:01.991383Z`)
 * and `formatDate` splits on `-` and turns the three pieces into numbers, so the
 * third comes out `NaN`, the guard fires and the card printed **the raw ISO
 * instant**. No error, no warning — the fallback did exactly what its header
 * promises («worse-looking, never wrong») and the result was a machine timestamp
 * in the middle of a card.
 *
 * The cut is TEXTUAL and never through a `Date`: building one out of an instant
 * and reading its local day is how the boundary silently moves by a day west of
 * UTC — the rule `@/shoots/model.splitDiary` already writes down. What that
 * costs is said out loud: a project created at 23:40 in Madrid carries a UTC
 * stamp of the next day and this prints the next day. For «cuándo se abrió esto»
 * that is a rounding; for anything that decides something it would not be, and
 * nothing here decides anything.
 *
 * A value that is already a calendar date passes through untouched, so the same
 * function serves a `created_at` and a `scheduled_date`.
 */
export function calendarDay(iso: string): string {
  const day = /^\d{4}-\d{2}-\d{2}/.exec(iso);
  return day ? day[0] : iso;
}

/**
 * `01`, `02`, … — a frame's numeral, taken from its stored `position`.
 *
 * From the POSITION and never from the array index: the position is the
 * storyboard's own identity for that shot — it is what `PUT …/storyboard/order`
 * writes and what the studio prints beside the sketch — so a strip that numbered
 * by index would relabel every frame the day a read comes back short. Two digits,
 * the same shape `@/shoots/model.numeral` gives a section.
 */
export function frameNumeral(position: number): string {
  return `${position}`.padStart(2, '0');
}
