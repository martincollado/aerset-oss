// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Location, Shoot, Tenant } from '@/lib/api';
import type { Locale } from '@/lib/i18n';
import type { MirFieldCopy, MirFieldKey } from '@/lib/i18n/messages';

/**
 * The MIR communication payload: the canonical shape Aerset emits and the
 * browser extension injects into the Ministerio del Interior drones form. Built
 * from a shoot plus the tenant's operator/pilot settings — one place, reused by
 * the shoot page and the extension-facing endpoint.
 */

export const MIR_FORM_URL =
  'https://drones.ses.mir.es/drones-web/formulario?enNombrePropio=true&accion=INSERTAR';

export function toDMS(value: number, isLat: boolean): string {
  const hemi = isLat ? (value >= 0 ? 'N' : 'S') : value >= 0 ? 'E' : 'O';
  const abs = Math.abs(value);
  const d = Math.floor(abs);
  const mFloat = (abs - d) * 60;
  const m = Math.floor(mFloat);
  const s = ((mFloat - m) * 60).toFixed(1);
  return `${d}°${m}'${s}"${hemi}`;
}

/**
 * The pilot who goes in the Actividad tab, and the rest.
 *
 * **The shoot's crew rules and, within it, whoever SIGNS.** With no crew it
 * falls back to the settings' `pil_*` block, which is the behaviour of always
 * and that of the solo operator. With two pilots and none marked, the first one
 * is taken and it is said in `avisos`: silently picking one of the two would be
 * declaring as responsible somebody nobody has designated.
 */
function mainPilot(shoot: Shoot) {
  const pilots = shoot.crew.filter((c) => c.role === 'PILOT');
  return pilots.find((c) => c.signs) ?? pilots[0] ?? null;
}

export function buildMirPayload(opts: {
  shoot: Shoot;
  location: Location | null;
  tenant: Tenant | null;
  sessionEmail: string;
}) {
  const { shoot, location, tenant, sessionEmail } = opts;
  const o = tenant?.operator ?? null;
  const principal = mainPilot(shoot);

  const coords =
    location != null && location.lat != null && location.lon != null
      ? { lat: location.lat, lon: location.lon }
      : null;
  const dms = coords ? `${toDMS(coords.lat, true)} ${toDMS(coords.lon, false)}` : null;

  const drone = shoot.equipment
    .filter((e) => e.category === 'DRONE_FPV' || e.category === 'DRONE_STAB')
    .sort((a, b) => (b.weight_g ?? 0) - (a.weight_g ?? 0))[0];

  return {
    version: 1,
    // **The operator may not be the account holder** (issue #114). When the
    // shoot declares another one, it is THEIR registration number that goes in
    // the filing: presenting ours would be declaring as responsible somebody
    // who is not. What we do not have of theirs —address, town— travels as null
    // instead of being filled with the holder's, which would be worse than a gap.
    operador: shoot.operator_id
      ? {
          doc_type: null,
          doc_number: null,
          nombre_razon: shoot.operator_name,
          apellido1: null,
          apellido2: null,
          direccion: null,
          provincia: null,
          localidad: null,
          cp: null,
          telefono: null,
          email: null,
          n_registro: shoot.operator_registration,
          ajeno: true,
        }
      : o && {
          doc_type: o.op_doc_type,
          doc_number: o.op_doc_number,
          nombre_razon: o.op_legal_name,
          apellido1: o.op_first_surname,
          apellido2: o.op_second_surname,
          direccion: o.op_address,
          provincia: o.op_province,
          localidad: o.op_city,
          cp: o.op_postal_code,
          telefono: o.op_phone,
          email: tenant?.contact_email ?? null,
          n_registro: o.op_registration_number,
          ajeno: false,
        },
    operacion: {
      fecha: shoot.scheduled_date,
      nocturno: shoot.is_night,
      lat: location?.lat ?? null,
      lon: location?.lon ?? null,
      coordenadas_dms: dms,
      lugar: shoot.location_name,
      hora_inicio: shoot.start_time, // "HH:MM:SS" or null
      hora_fin: shoot.end_time,
      altura_m: shoot.max_height_m,
      tipo: shoot.operation_type,
      ccaa: location?.region ?? null,
    },
    // The form's `Pilact1` block: one only, and it is the one that SIGNS. With
    // a crew assigned the crew rules; without it, the usual settings.
    piloto: principal
      ? {
          doc_type: principal.doc_type,
          doc_number: principal.doc_number,
          // The form's three boxes, separate. `name` is for painting.
          nombre: principal.first_name,
          apellido1: principal.first_surname,
          apellido2: principal.second_surname,
          provincia: principal.province,
          telefono: principal.phone,
          email: principal.email ?? sessionEmail,
          cert_competencia: principal.competency_cert,
          cert_formacion: principal.training_accreditation,
          poliza_seguro: principal.insurance_policy,
          entidad_seguro: principal.insurer,
          validez_seguro: principal.insurance_valid_until,
        }
      : o && {
          doc_type: o.pil_doc_type,
          doc_number: o.pil_doc_number,
          nombre: o.pil_first_name,
          apellido1: o.pil_first_surname,
          apellido2: o.pil_second_surname,
          provincia: o.pil_province,
          telefono: o.pil_phone,
          email: o.pil_email ?? sessionEmail,
          cert_competencia: o.pil_competency_cert,
          cert_formacion: o.pil_training_accreditation,
          poliza_seguro: o.pil_insurance_policy,
          entidad_seguro: o.pil_insurer,
          validez_seguro: o.pil_insurance_valid_until,
        },
    // **The observers, who until now had nowhere to come from**: the section of
    // the Ministry's form stayed at «No se encontraron registros» while the rest
    // filled itself in. They travel with name and document, which is what that
    // block asks of each of them.
    //
    // The published extension DOES NOT WRITE THEM YET, and that is deliberate:
    // their identifiers in the DOM have to be measured against the live form the
    // way those of `FIELD-MAP.md` were measured, and this branch has not opened
    // that form. Inventing an `id` is the exact way for the block to fall silent
    // again, this time believing it is solved.
    observadores: shoot.crew
      .filter((c) => c.role === 'OBSERVER')
      .map((c) => ({
        nombre: c.first_name,
        apellido1: c.first_surname,
        apellido2: c.second_surname,
        doc_type: c.doc_type,
        doc_number: c.doc_number,
      })),
    // The other pilots. One communication can carry several activities
    // (`ccAas_act2_input` exists in the DOM), and without this list there was
    // nothing to fill the second one with. Same state as above: the data travels
    // already, the extension only touches `_act1`.
    pilotos: shoot.crew
      .filter((c) => c.role === 'PILOT')
      .map((c) => ({
        nombre: c.first_name,
        apellido1: c.first_surname,
        apellido2: c.second_surname,
        doc_type: c.doc_type,
        doc_number: c.doc_number,
        cert_competencia: c.competency_cert,
        cert_formacion: c.training_accreditation,
        firma: c.signs,
      })),
    uas: drone
      ? {
          fabricante: drone.brand,
          modelo: drone.model,
          numero_serie: drone.serial,
          mtom_gramos: drone.weight_g,
          matricula: drone.registration,
          autonomia_min: drone.autonomy_min,
          autopiloto: drone.autopilot,
          banda: drone.radio_band,
          color: drone.color,
          luces: drone.lights,
          carga: drone.payload,
          vhf: drone.vhf,
          modo_s: drone.transponder_s,
          eq_emergencia: drone.emergency_equipment,
          vision_adelante: drone.forward_vision,
        }
      : null,
  };
}

// ─────────────────────────────── what is still to be filled in ──

/** A datum the filing needs and the organization does not have yet. */
export interface MissingField {
  /** Where it is filled in, with the field's `id` in `/studio/mir`. */
  campo: MirFieldKey;
  /**
   * What it is called on the Ministry's form, in Spanish and verbatim.
   *
   * **This is a constant of the FORM and not copy, and it must not be
   * translated.** It is what the filing is made against: the person looking for
   * the box on the Ministry's page needs exactly this text, and whatever else
   * reads these names — the dossier, the authority mails, the extension's notes
   * — reads them in Spanish by design. The English reader gets an English label
   * AND this wording beside it (`mirFieldLabel`), never instead of it.
   *
   * What the datum is for («why») left this file for the catalogue, keyed by
   * `campo`: that is our prose and it is translated.
   */
  etiqueta: string;
}

/**
 * A field's label as it is painted, in the reader's language.
 *
 * Spanish: the Ministry's wording alone, which is what the catalogue's Spanish
 * `label` already is. Any other language: our label with the form's own wording
 * after it — «Operator registration no. (Nº de registro de operador)», the
 * owner's decision of 2026-10-31 — so a reader can both understand the datum and
 * find it on a form that is only in Spanish. `spanish` is the part to mark with
 * `lang="es"`, and it is `null` when there is nothing to put beside the label.
 */
export function mirFieldLabel(
  field: MissingField,
  copy: MirFieldCopy,
  locale: Locale,
): { label: string; spanish: string | null } {
  if (locale === 'es') return { label: copy.label, spanish: null };
  return { label: copy.label, spanish: field.etiqueta };
}

/** The same label as one plain string, for a place that cannot carry markup. */
export function mirFieldLabelText(field: MissingField, copy: MirFieldCopy, locale: Locale): string {
  const { label, spanish } = mirFieldLabel(field, copy, locale);
  return spanish === null ? label : `${label} (${spanish})`;
}

/**
 * The fields the MIR marks with (*) and we do not store yet.
 *
 * Verified against the live form (2026-08-10): they are the ones carrying an
 * asterisk and coming out of this screen. Without them the communication CANNOT
 * be signed — however well the extension fills it in.
 *
 * The UAS also has seventeen mandatory ones, but those are not stored here:
 * they come from the shoot's drone. That is why they do not appear in this list
 * and do appear in the extension's notice, which reads the assembled form.
 */
export const MIR_OBLIGATORIOS: readonly MissingField[] = [
  {
    campo: 'op_registration_number',
    etiqueta: 'Nº de registro de operador',
  },
  {
    campo: 'pil_doc_number',
    etiqueta: 'Documento del piloto',
  },
  {
    campo: 'pil_first_name',
    etiqueta: 'Nombre del piloto',
  },
  {
    campo: 'pil_competency_cert',
    etiqueta: 'Certificado de competencia del piloto',
  },
  {
    campo: 'pil_training_accreditation',
    etiqueta: 'Acreditación de formación autopráctica',
  },
] as const;

/**
 * The ones that are NOT mandatory and are still worth having.
 *
 * They are kept apart on purpose. Mixing them with the ones above would make a
 * «te faltan nueve datos» notice weigh the same as a «no vas a poder firmar»
 * one, and within two days nobody would look at either.
 */
export const MIR_RECOMENDADOS: readonly MissingField[] = [
  {
    campo: 'op_province',
    etiqueta: 'Provincia del operador',
  },
  {
    campo: 'op_city',
    etiqueta: 'Localidad del operador',
  },
  {
    campo: 'op_address',
    etiqueta: 'Dirección del operador',
  },
  {
    campo: 'op_postal_code',
    etiqueta: 'Código postal del operador',
  },
  {
    campo: 'op_phone',
    etiqueta: 'Teléfono del operador',
  },
  {
    campo: 'pil_province',
    etiqueta: 'Provincia del piloto',
  },
  {
    campo: 'pil_phone',
    etiqueta: 'Teléfono del piloto',
  },
  {
    campo: 'pil_insurance_policy',
    etiqueta: 'Póliza de seguro',
  },
  { campo: 'pil_insurer', etiqueta: 'Entidad aseguradora' },
  {
    campo: 'pil_insurance_valid_until',
    etiqueta: 'Validez del seguro',
  },
] as const;

/**
 * What is missing, split by whether it stops the signing or half-fills the form.
 *
 * A pure function over the settings: it queries nothing. The MIR screen uses it
 * for the detail and the studio panel for the notice, so the two tell the same
 * story — which is the problem duplicating the list in each place would have.
 */
export function missingFields(op: Tenant['operator'] | null | undefined): {
  obligatorios: MissingField[];
  recomendados: MissingField[];
} {
  const empty = (campo: string) => {
    const v = (op as Record<string, unknown> | null | undefined)?.[campo];
    return v == null || String(v).trim() === '';
  };
  return {
    obligatorios: MIR_OBLIGATORIOS.filter((d) => empty(d.campo)),
    recomendados: MIR_RECOMENDADOS.filter((d) => empty(d.campo)),
  };
}
