// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '@/api/schema';

export type EquipmentModel = components['schemas']['EquipmentModelOut'];
export type OpenCategory = components['schemas']['OpenCategoryOut'];

/**
 * THE AIRCRAFT CATALOGUE, and what makes it worth a screen.
 *
 * Not the maker's figures, which are on any web page: it is the block underneath —
 * what that aircraft demands in a city (A1) and out in the field (A3) — computed by
 * the permit engine from the weight and the class marking. That block arrives
 * COMPOSED (`open_category.summary`, `.city`, `.field`, `.requirements`) and is
 * painted as it arrives; the frontier is not this app's to cross.
 *
 * ## Aircraft only, and the reason is that block
 *
 * `/v1/equipment-models` also carries cameras, lenses, gimbals, batteries and
 * cases. `open_category` only exists for a drone, so the rest of the catalogue
 * would come out as a name and a weight — which is the autofill of the inventory
 * form and not a screen to be looked at. Same filter the web applies, by the same
 * two categories.
 *
 * ## The search filters LOCALLY, and the route has no query parameter
 *
 * `GET /v1/equipment-models` takes none — it is reference data, the same for every
 * studio, ordered by the API — so the filter is over the list already in hand. That
 * is also what makes it honest on a phone: a filter applied AFTER a limit would
 * show three matches out of a page of fifty and hide the rest without saying so,
 * and here there is no limit to be after.
 */

/** The two categories the open-category profile exists for. */
export const AIRCRAFT_CATEGORIES = ['DRONE_STAB', 'DRONE_FPV'] as const;

export function onlyAircraft(models: EquipmentModel[]): EquipmentModel[] {
  const wanted: readonly string[] = AIRCRAFT_CATEGORIES;
  return models.filter((model) => wanted.includes(model.category));
}

/**
 * Make and model, folded, against what somebody typed.
 *
 * Folded on BOTH sides and never only on the query: «dji» has to find `DJI`, and
 * `Mavic` has to be found by `mavic`. Accents are deliberately not stripped — no
 * make or model in this catalogue carries one, so a folding nobody exercises is a
 * folding nobody can trust.
 */
export function matches(model: EquipmentModel, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return `${model.brand} ${model.model}`.toLowerCase().includes(needle);
}

export function search(models: EquipmentModel[], query: string): EquipmentModel[] {
  return models.filter((model) => matches(model, query));
}

/**
 * One row of the ficha, or nothing.
 *
 * `null` is what makes the card able to leave a line OUT instead of drawing a dash:
 * a datum the maker does not publish is said, never filled in by eye — the
 * catalogue carries its own source and its review date for exactly that, and
 * neither of the two is copy. So a spec that is absent produces no row at all, and
 * the disclaimer at the bottom is what says where the figures come from.
 */
export type Spec = { label: string; value: string };

export type SpecLabels = {
  year: string;
  weight: string;
  classMarking: string;
  unmarked: string;
  endurance: string;
  topSpeed: string;
  windLimit: string;
  temperature: string;
  temperatureJoin: string;
  ingress: string;
  classNote: Record<string, string>;
};

/**
 * The specs the web shows, in the web's order.
 *
 * The class marking is the one row that is drawn even when it is absent, and that
 * is the decision: «sin marcado» is a REGIME (the transitional one of article 20)
 * and not a missing figure, so leaving the line out would hide the fact that
 * decides which subcategory this aircraft flies in. Everything else is omitted when
 * the maker does not publish it.
 *
 * `max_wind_ms` arrives as a NUMBER because `routes/catalog.py` serialises the
 * `Decimal` on purpose — see `wind_as_number`. It is painted with one decimal
 * through the caller's own formatter, because a wind limit is a quantity somebody
 * reads and not a code they transcribe.
 */
export function specsOf(
  model: EquipmentModel,
  labels: SpecLabels,
  decimal: (value: number) => string,
): Spec[] {
  const rows: Spec[] = [];
  if (model.year_released) rows.push({ label: labels.year, value: String(model.year_released) });
  rows.push({ label: labels.weight, value: `${model.weight_g} g` });
  rows.push({ label: labels.classMarking, value: classMarkingOf(model, labels) });
  if (model.flight_time_min) {
    rows.push({ label: labels.endurance, value: `${model.flight_time_min} min` });
  }
  if (model.max_speed_ms) {
    rows.push({ label: labels.topSpeed, value: `${model.max_speed_ms} m/s` });
  }
  if (model.max_wind_ms !== null && model.max_wind_ms !== undefined) {
    rows.push({ label: labels.windLimit, value: `${decimal(model.max_wind_ms)} m/s` });
  }
  if (model.temp_min_c !== null || model.temp_max_c !== null) {
    const low = model.temp_min_c ?? '?';
    const high = model.temp_max_c ?? '?';
    rows.push({
      label: labels.temperature,
      value: `${low} ${labels.temperatureJoin} ${high} °C`,
    });
  }
  if (model.ip_rating) rows.push({ label: labels.ingress, value: model.ip_rating });
  return rows;
}

/**
 * `C1 · menos de 900 g`, or the word for an aircraft that carries no label.
 *
 * The KEYS of the note table are EASA's and do not translate; the four words beside
 * each one do. A marking we have no note for comes out on its own rather than
 * blank — the note explains a marking, it does not authorise it.
 */
export function classMarkingOf(model: EquipmentModel, labels: SpecLabels): string {
  if (!model.eas_class) return labels.unmarked;
  const note = labels.classNote[model.eas_class];
  return note ? `${model.eas_class} · ${note}` : model.eas_class;
}
