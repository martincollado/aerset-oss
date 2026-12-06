// SPDX-License-Identifier: AGPL-3.0-or-later
import { PLAN_GATES_ENFORCED } from '@/lib/config';
import type { Locale } from '@/lib/i18n';
import { gateCloses, isDeferredGate } from '@/lib/plan-gates';
import { incluye, type LimitKey, PLANES, type Plan as PlanDelCatalogo } from '@/lib/planes';

/**
 * What is paid for inside the studio, and which plan opens each thing.
 *
 * ## This file does NOT know what goes into each plan
 *
 * And that is the whole idea. It READS it from `PLANES` (`planes.ts`), which is
 * the TypeScript mirror of `entitlements.py` and is tied to it row by row by
 * `packages/shared-domain/tests/test_plan_limits_web.py`. Only the NAMES live
 * here —what each capability is called on screen and what sentence is shown
 * when it is closed—, never the limits.
 *
 * The alternative was already written in the tree and is the failure this exists
 * to remove: `/studio/normativa` decided by comparing the plan with a literal
 * —its own copy of what is paid for— **and it was wrong**, because
 * `custom_permit_rules` does not go into Basic either. A Basic was painted the
 * whole «nueva regla propia» form only to be answered with a 402 on saving. A
 * copy of a plan table does not fall out of step the day somebody changes it: it
 * is born out of step and nobody says so.
 *
 * ## And it does not know what it costs
 *
 * On purpose. The price is set by Stripe (`/v1/billing/plans`), and an amount
 * written here would be the same failure with money on top. What is said is
 * WHICH PLAN opens it —that does come out of the table— and it links to
 * `/precios`, which reads the real amounts.
 *
 * ## What is not known is not alleged
 *
 * Every function that answers «¿está cerrada?» takes the plan as
 * `null | undefined` and answers **no** when it does not know. `/v1/tenant` may
 * fail and the studio is painted all the same; what cannot happen is for an
 * EXPERT to have half the navigation marked as not included because one call
 * gave a 502. It is the same rule `membership.ts` applies on the other side
 * —there is no row there and it answers 503 instead of assuming FREE— and the
 * same one `/studio/documentos` already used.
 */

export type PlanKey = PlanDelCatalogo['key'];

interface Capacidad {
  /** What it is called in the `/precios` table and in the settings list. */
  nombre: string;
  /** That table's tagline, for when the name alone is not enough. */
  nota?: string;
  /**
   * What cannot be done without it, in the infinitive: the sentence completes
   * itself with «Para … necesitas el plan Pro». Infinitive and not a noun so
   * that the verb does not have to agree with anything.
   */
  accion: string;
}

/**
 * The capabilities a plan may NOT include.
 *
 * `satisfies Partial<Record<LimitKey, …>>` is not decoration: the key is the
 * `planes.ts` column that decides whether it is open, so a key with a typo would
 * stop finding the cell and everything would read as included —the silent
 * fallback this repository hunts down—. Written this way, it does not compile.
 *
 * What goes in here is not decided by taste: it is every boolean column of
 * `entitlements.Limits` that is `False` in some plan, and
 * `test_plan_capabilities_web.py` checks it in both directions. Adding a paid
 * feature to `entitlements.py` without naming it here leaves the suite red,
 * which is exactly what did not happen with the member cap for months.
 */
export const CAPACIDADES = {
  // `custom_domain` was withdrawn on 2026-08-12 (issue #157, from #102) and it
  // does NOT stay here as a closed door: a marked capability is an offered
  // capability —the navigation row labels it, `PlanNotice` explains it and
  // `cerradasDe` lists it in Settings— so leaving it would keep selling what
  // cannot be delivered. It goes out with its `entitlements.Limits` column,
  // which is what `test_plan_capabilities_web.py` crosses in both directions.
  custom_permit_rules: {
    nombre: 'Reglas de permisos propias',
    nota: 'además de las reglas base',
    accion: 'añadir reglas de permiso tuyas',
  },
  document_ocr: {
    nombre: 'Lectura automática de documentos',
    nota: 'la IA extrae la caducidad',
    accion: 'que leamos la caducidad de un documento por ti',
  },
  storyboards: {
    nombre: 'Storyboards con IA',
    nota: 'generación de bocetos',
    accion: 'dibujar los bocetos de un storyboard',
  },
  // Issue #66. The watermark is not announced as a punishment but as what the
  // plan above opens: the notice is painted right by the board, where the marked
  // frame can be seen, and not on a plans screen somebody has to go to.
  //
  // Since the 2026-08-13 repricing (#63) that notice is seen by **whoever is
  // really looking at a marked frame**: Piloto started drawing, so the rung is
  // «Piloto y Estudio marcadas / Productora limpia». A Gratis still gets BOTH
  // storyboard capabilities listed —drawing, and drawing without the mark— and
  // that stays cosmetic for as long as it does not draw.
  unbranded_storyboards: {
    nombre: 'Storyboards sin marca de agua',
    nota: 'las viñetas salen limpias',
    accion: 'descargar las viñetas sin la marca Aerset',
  },
  // Issue #98. **It names the DEPTH, never the weather**: whoever reads this
  // cannot come away with the impression that their plan does not tell them
  // whether they can fly. The verdict for their window and the day they query
  // arrive whole on all four plans; what opens is browsing more days and hours.
  extended_forecast: {
    nombre: 'Previsión ampliada',
    nota: '16 días y todo el detalle por horas',
    accion: 'planificar con dieciséis días de previsión y todas sus horas',
  },
  // Issue #231. **It names POSTING, never the board**: whoever reads this cannot
  // come away with the impression that their plan leaves them off the board.
  // Applying to any advert is free on all four plans —it is the community's
  // thesis— and what the plan opens is the other side of the counter.
  //
  // Same discipline as the extended forecast, which had to stop saying «la
  // meteorología» for the same reason. And the tagline says it out loud, because
  // the marked navigation row is all a Gratis is going to read about this.
  job_postings: {
    nombre: 'Publicar en la bolsa',
    nota: 'postularse es gratis en todos los planes',
    accion: 'publicar que un rodaje tuyo busca piloto',
  },
  // THE SEPTEMBER SPLIT (issue #306). Five doors that the plan table closes and
  // that stay OPEN while the closed beta lasts: `cerrada` below asks
  // `lib/plan-gates.ts` and the switch before marking any of them, so with
  // `PLAN_GATES_ENFORCED` off no row, notice or Settings line names them. Their
  // names are written now because `/precios` prints them today, with their plans.
  //
  // `advanced_weather` is the model choice, the density altitude and the AEMET
  // station. The wind at the shoot's height and the shear are NOT in it: they
  // are shown on every plan, because hiding them beside the 10 m wind is the cut
  // #98 refused for safety (the lead reverted the first version at merge).
  advanced_weather: {
    nombre: 'Meteo ampliada',
    nota: 'elegir el modelo, altitud de densidad y AEMET',
    accion: 'elegir el modelo y ver la altitud de densidad y la estación de AEMET',
  },
  flight_3d: {
    nombre: 'Vuelo en 3D en el análisis',
    nota: 'la trayectoria sobre el relieve y las zonas',
    accion: 'ver el vuelo en 3D dentro del análisis',
  },
  gnss_terrain: {
    nombre: 'GNSS con relieve',
    nota: 'los satélites que tapa el terreno',
    accion: 'contar los satélites teniendo en cuenta el relieve que los tapa',
  },
  cadastre_heights: {
    nombre: 'Alturas del Catastro en 3D',
    nota: 'las plantas de cada edificio en las vistas 3D',
    accion: 'ver las alturas de los edificios del Catastro en las vistas 3D',
  },
  equipment_labels: {
    nombre: 'Etiquetas QR de la flota',
    nota: 'una hoja imprimible con una etiqueta por pieza',
    accion: 'imprimir la hoja de etiquetas QR de tu equipo',
  },
} satisfies Partial<Record<LimitKey, Capacidad>>;

export type CapabilityKey = keyof typeof CAPACIDADES;

/** A capability's label in a pricing table: its name and its tagline. */
export interface CapabilityLabel {
  nombre: string;
  nota?: string;
}

/**
 * The labels in the languages that are NOT the source one (issue #226).
 *
 * ## Why this lives here and not in the message catalogue
 *
 * Because a capability's name has to be ONE per language, and the other reader
 * is not a marketing page: it is the notice a customer sees inside the studio
 * the day they hit that door (`PlanNotice`, the navigation row, the Settings
 * list). Splitting it across two files —the Spanish here, the English over
 * there— is literally how you end up selling «lectura automática de
 * documentos» and denying «lectura de caducidades», which is the lesson of #65
 * that this constant exists in order not to repeat.
 *
 * ## `accion` IS translated now, and what asked for it is what said it would
 *
 * Phase 1 left the infinitive of «Para … necesitas el plan Estudio» in Spanish
 * only, and wrote down the condition for that to change: «it goes with those
 * five screens, and `PlanNotice` gaining a `locale` is what will ask for it».
 * Phase 2 is that day — the component takes a locale and its five screens
 * (storyboards, the project board, documentos, normativa and meteo) read from
 * the catalogue — so the infinitives live in `ACTIONS_BY_LOCALE` below, beside
 * the names they are the verb of.
 *
 * ## There is no falling back to Spanish
 *
 * It is a `Record<Exclude<Locale, 'es'>, …>`: a new language **does not
 * compile** until somebody writes its eleven labels. A `Partial` with a silent
 * fallback would leave half the pricing table in Spanish with no error at all,
 * which is the failure this repository hunts down everywhere.
 */
const LABELS_BY_LOCALE: Record<Exclude<Locale, 'es'>, Record<CapabilityKey, CapabilityLabel>> = {
  en: {
    custom_permit_rules: {
      nombre: 'Permit rules of your own',
      nota: 'on top of the base rules',
    },
    document_ocr: {
      nombre: 'Automatic document reading',
      nota: 'the AI pulls out the expiry date',
    },
    storyboards: {
      nombre: 'AI storyboards',
      nota: 'sketch generation',
    },
    unbranded_storyboards: {
      nombre: 'Storyboards without a watermark',
      nota: 'the frames come out clean',
    },
    extended_forecast: {
      nombre: 'Extended forecast',
      nota: '16 days and every hour of detail',
    },
    job_postings: {
      nombre: 'Posting on the job board',
      nota: 'applying is free on every plan',
    },
    advanced_weather: {
      nombre: 'Extended weather',
      nota: 'model choice, density altitude and AEMET',
    },
    flight_3d: {
      nombre: 'Flight in 3D in the analysis',
      nota: 'the track over the terrain and the zones',
    },
    gnss_terrain: {
      nombre: 'GNSS with terrain',
      nota: 'the satellites the terrain hides',
    },
    cadastre_heights: {
      nombre: 'Catastro heights in 3D',
      nota: 'the floors of every building in the 3D views',
    },
    equipment_labels: {
      nombre: 'Fleet QR labels',
      nota: 'a printable sheet with one label per item',
    },
  },
};

/**
 * The INFINITIVE of each capability, in the languages that are not the source
 * one (issue #226, the studio's phase 2).
 *
 * It is a map of its own and not a third field of `LABELS_BY_LOCALE` because
 * `CapabilityLabel` is what `/precios` reads, and a pricing table has no use
 * for a verb — widening that type would hand every caller a field only one
 * component may print. Same `Record<Exclude<Locale, 'es'>, …>` and same reason:
 * a new language does not compile until somebody writes its eleven verbs.
 *
 * **They are the verb of the name beside them, not a second wording of it.**
 * «AI storyboards» / «draw a storyboard's sketches» is one capability said two
 * ways on purpose — the row names it, the notice says what cannot be done — and
 * both come out of this file so they cannot drift into naming two things.
 */
const ACTIONS_BY_LOCALE: Record<Exclude<Locale, 'es'>, Record<CapabilityKey, string>> = {
  en: {
    custom_permit_rules: 'add permit rules of your own',
    document_ocr: 'have us read a document’s expiry date for you',
    storyboards: 'draw a storyboard’s sketches',
    unbranded_storyboards: 'download the frames without the Aerset watermark',
    extended_forecast: 'plan with sixteen days of forecast and every hour of them',
    job_postings: 'post that a shoot of yours is looking for a pilot',
    advanced_weather: 'choose the model and see the density altitude and the AEMET station',
    flight_3d: 'see the flight in 3D inside the analysis',
    gnss_terrain: 'count the satellites with the terrain that hides them',
    cadastre_heights: 'see the Catastro’s building heights in the 3D views',
    equipment_labels: 'print the QR label sheet of your equipment',
  },
};

/**
 * What a capability is called in a language. The ONLY door to that name.
 *
 * `/precios` uses it for the rows it shares with the studio, and since the
 * studio's phase 1 (#226) the studio uses it too — the navigation row's badge
 * and the Settings list. That was the point of putting the names here rather
 * than in the message catalogue: they are ONE per language, read by the pricing
 * page and by the notice somebody meets the day they hit that door.
 */
export function capabilityLabel(clave: CapabilityKey, locale: Locale): CapabilityLabel {
  const source = locale === 'es' ? CAPACIDADES[clave] : LABELS_BY_LOCALE[locale][clave];
  return source.nota ? { nombre: source.nombre, nota: source.nota } : { nombre: source.nombre };
}

/**
 * The SENTENCES this file composes, by language.
 *
 * They live here and not in the message catalogue for the same reason the names
 * do: they are built from a capability and a plan, by code, right where the
 * table that decides what is closed is read. A screen that received the pieces
 * and glued them itself would be a second place composing «no incluido en tu
 * plan X», i.e. the split this file exists to prevent.
 *
 * **The plan's NAME is never in here.** It comes from `PLAN_INFO` through
 * `planes.ts`, and it is what the 402, the invoice and the trial-end mail call
 * the plan (#65 with a passport).
 *
 * A `Record<Locale, …>` and not a `Partial`: a language with no phrases does
 * not compile, instead of shipping half a navigation row in Spanish with no
 * error anywhere.
 */
interface GatePhrases {
  /** What is painted when there is no rung above. Short: it goes in the row. */
  notIncluded: string;
  /**
   * «no incluido en tu plan Piloto[, se abre con Estudio]», split by POSITION.
   *
   * The three pieces are what let the two languages put the plan's name where
   * their grammar wants it: Spanish closes with the name («tu plan Piloto») and
   * English wraps it («your Piloto plan»), so `helpAfter` is empty in one and a
   * word in the other. Composing the sentence from a name and one suffix would
   * have forced one of the two to read wrong.
   */
  helpBefore: string;
  helpAfter: string;
  helpOpensWith: string;
  /**
   * `PlanNotice`'s heading: «No incluido en tu plan Piloto».
   *
   * It is the SAME sentence as `helpBefore`/`helpAfter` with a capital, and it
   * is written once here instead of being typed into the component, which is
   * where it used to live. Two files writing «no incluido en tu plan X» is #65
   * in miniature: the row and the notice would answer the same question with
   * two wordings, and one of them would be the one that stopped being updated.
   */
  noticeLabelBefore: string;
  noticeLabelAfter: string;
  /** «Para <verbo> necesitas el plan <Estudio>.», split by POSITION. */
  needBefore: string;
  needMiddle: string;
  needAfter: string;
  /** «Tu plan no incluye <verbo>.» — when there is no rung above. */
  lacksBefore: string;
  lacksAfter: string;
  /** The two doors of that notice: the plans page, or Support. */
  seePlans: string;
  writeToUs: string;
}

const GATE_PHRASES: Record<Locale, GatePhrases> = {
  es: {
    notIncluded: 'No incluido',
    helpBefore: 'no incluido en tu plan ',
    helpAfter: '',
    helpOpensWith: ', se abre con ',
    noticeLabelBefore: 'No incluido en tu plan ',
    noticeLabelAfter: '',
    needBefore: 'Para ',
    needMiddle: ' necesitas el plan ',
    needAfter: '.',
    lacksBefore: 'Tu plan no incluye ',
    lacksAfter: '.',
    seePlans: 'Ver planes',
    writeToUs: 'Escríbenos',
  },
  en: {
    notIncluded: 'Not included',
    helpBefore: 'not included in your ',
    helpAfter: ' plan',
    helpOpensWith: ' plan, it opens with ',
    noticeLabelBefore: 'Not included in your ',
    noticeLabelAfter: ' plan',
    needBefore: 'To ',
    needMiddle: ' you need the ',
    needAfter: ' plan.',
    lacksBefore: 'Your plan does not include ',
    lacksAfter: '.',
    seePlans: 'See plans',
    writeToUs: 'Write to us',
  },
};

/** What a capability's INFINITIVE is in a language. The only door to that verb. */
export function capabilityAction(clave: CapabilityKey, locale: Locale): string {
  return locale === 'es' ? CAPACIDADES[clave].accion : ACTIONS_BY_LOCALE[locale][clave];
}

/** Everything `PlanNotice.astro` paints, already composed and already in one language. */
export interface PlanNoticeCopy {
  /** «No incluido en tu plan Piloto». The plan's NAME is not translated. */
  label: string;
  /** The whole sentence, verb included. */
  sentence: string;
  /** The label of the one link, which is the only ink in the notice. */
  linkLabel: string;
  /**
   * WHICH door, never the address. `plans` offers the rung above; `support` is
   * what is left when there is none — the same pair the API's 402 makes with
   * `upgradable`. The `href`s stay in the component, like the navbar's.
   */
  link: 'plans' | 'support';
}

/**
 * The notice for a closed capability, or `null` when there is nothing to say.
 *
 * The component asks and prints; it composes nothing. That is the same rule
 * `badge()` already followed and the reason `GatePhrases` exists: a screen that
 * received `accion`, a plan name and a couple of connectors and glued them
 * itself would be a second author of «no incluido en tu plan X», and the two
 * would drift with no error anywhere — the failure `capacidades.ts` was written
 * to remove.
 *
 * `null` covers the two cases the notice must stay quiet for, and they are not
 * the same case: the capability is open, or **the plan could not be read**. See
 * the header — what is not known is not alleged.
 */
export function planNotice(
  plan: PlanKey | null | undefined,
  clave: CapabilityKey,
  locale: Locale = 'es',
): PlanNoticeCopy | null {
  if (!plan || !cerrada(plan, clave)) return null;
  const words = GATE_PHRASES[locale];
  const verb = capabilityAction(clave, locale);
  const superior = openedBy(plan, clave);
  return {
    label: `${words.noticeLabelBefore}${row(plan).name}${words.noticeLabelAfter}`,
    sentence: superior
      ? `${words.needBefore}${verb}${words.needMiddle}${superior.nombre}${words.needAfter}`
      : `${words.lacksBefore}${verb}${words.lacksAfter}`,
    linkLabel: superior ? words.seePlans : words.writeToUs,
    link: superior ? 'plans' : 'support',
  };
}

/**
 * The absolute counters shown in Settings, with their label.
 *
 * They live here and not in the template so that a new cap in `entitlements.py`
 * cannot end up without a counter: `test_plan_capabilities_web.py` crosses the
 * two maps below with the numeric columns of `Limits` and fails if one is
 * missing. A quota with no counter is, literally, issue #65 — the first news of
 * the cap ends up being the 402.
 */
export const RECUENTOS: Record<string, string> = {
  projects: 'Proyectos',
  locations: 'Localizaciones',
  equipment: 'Equipo',
  portfolio_pieces: 'Piezas de portfolio',
  // The client book (issue #46). It is a VOLUME cap like the ones above, not a
  // monthly quota: it does not reset on the 1st and it costs no money per call.
  // See `entitlements.Limits.clients` for why it is capped while being commerce
  // and not compliance.
  clients: 'Clientes',
  // The media library's capacity (ADR-060, #383), in BYTES: the grid formats a
  // `*_bytes` counter as GB (`lib/media-bytes.ts`). It travels only while
  // `MEDIA_LIBRARY_ENABLED` is on, so with it off the card is simply absent.
  media_storage_bytes: 'Almacenamiento de fotos y vídeos',
};

/** What is counted per calendar month and resets on the 1st. */
export const CUPOS_MENSUALES: Record<string, string> = {
  shoots_per_month: 'Rodajes este mes',
  agent_queries_per_month: 'Asistente este mes',
  drone_briefings_per_month: 'Briefings por clave de API este mes',
  document_ocr_per_month: 'Documentos leídos este mes',
  storyboard_generations_per_month: 'Bocetos este mes',
  // The premium voice of «Rodando» (#341, wave D), in minutes heard.
  premium_voice_minutes_per_month: 'Minutos de voz premium este mes',
  // Downloads of ORIGINALS this month (ADR-060, #383), in bytes like the above.
  media_download_bytes_per_month: 'Descargas de originales este mes',
};

/**
 * The two maps above, in the languages that are NOT the source one (#226).
 *
 * ## Why they are a THIRD map and not a locale dimension inside those two
 *
 * Because `RECUENTOS` and `CUPOS_MENSUALES` are read by a TEST as well as by a
 * screen: `test_plan_capabilities_web.py` parses them to check that every
 * numeric column of `entitlements.Limits` has a counter and that a monthly quota
 * is not filed under the absolute ones. Nesting them per locale would have made
 * that parser read the language codes as capability keys — a guard that stops
 * seeing, which is the failure mode this repository chases everywhere. The
 * Spanish map stays exactly the shape it had; the translation sits beside it.
 *
 * `Record<Exclude<Locale, 'es'>, …>` again: a new language does not compile
 * until somebody writes its nine labels.
 */
const COUNTER_LABELS_BY_LOCALE: Record<Exclude<Locale, 'es'>, Record<string, string>> = {
  en: {
    projects: 'Projects',
    locations: 'Locations',
    equipment: 'Equipment',
    portfolio_pieces: 'Portfolio pieces',
    clients: 'Clients',
    shoots_per_month: 'Shoots this month',
    agent_queries_per_month: 'Assistant this month',
    drone_briefings_per_month: 'Briefings by API key this month',
    document_ocr_per_month: 'Documents read this month',
    storyboard_generations_per_month: 'Sketches this month',
    premium_voice_minutes_per_month: 'Premium voice minutes this month',
    media_storage_bytes: 'Photo and video storage',
    media_download_bytes_per_month: 'Original downloads this month',
  },
};

/**
 * What a counter is called in a language. The ONLY door to that label.
 *
 * An unknown key answers with the key itself, which is what the screen already
 * did with a cap the API measures and this file has not been told about — and
 * it is louder than nothing: `test_plan_capabilities_web.py` turns red the same
 * day, because a quota with no label is issue #65 again.
 */
/**
 * The order the counters are painted in: the volume caps and then what resets
 * on the 1st, exactly as the two maps above write them.
 *
 * It is exported so the screen never has to import the two maps just to walk
 * them — which is how it would end up printing a Spanish label by reaching into
 * `RECUENTOS` directly. Order here, wording in `counterLabel`.
 */
export function counterOrder(): string[] {
  return Object.keys({ ...RECUENTOS, ...CUPOS_MENSUALES });
}

export function counterLabel(clave: string, locale: Locale): string {
  const source =
    locale === 'es'
      ? { ...RECUENTOS, ...CUPOS_MENSUALES }
      : { ...RECUENTOS, ...CUPOS_MENSUALES, ...COUNTER_LABELS_BY_LOCALE[locale] };
  return source[clave] ?? clave;
}

function row(plan: PlanKey): PlanDelCatalogo {
  const encontrada = PLANES.find((p) => p.key === plan);
  // Like `memberCap`: blow up and do not degrade. Both exits —treating a
  // capability of a plan that does not exist as open or as closed— are a lie, and
  // this is a programming error that has to be seen at the first startup.
  if (!encontrada) throw new Error(`Plan desconocido en planes.ts: ${plan}`);
  return encontrada;
}

/**
 * Does this capability go into that plan?
 *
 * `planes.ts` has answered it since #104, and that is the only thing that
 * changed here. The rule —two ways of writing «no» in the table, the boolean
 * `false` and the `NO` of the ones that also carry a quota— was needed by
 * `/precios`'s calculator too, so it lives where the cells it interprets live.
 * This file still does not know what goes into each plan: now it does not even
 * know how it is written.
 */
export function incluida(plan: PlanKey, clave: CapabilityKey): boolean {
  return incluye(row(plan), clave);
}

/**
 * Is it closed for this studio? **With no plan, never.** See the header.
 *
 * **And a September gate is never closed while the beta lasts** (issue #306):
 * the plan table says what it will be, `PLAN_GATES_ENFORCED` says whether that
 * applies yet. `incluida` above stays the TABLE's answer — `/precios` and «which
 * plan opens it» need the split as it is — and this is the answer about TODAY.
 */
export function cerrada(plan: PlanKey | null | undefined, clave: CapabilityKey): boolean {
  return plan ? !incluida(plan, clave) && gateCloses(clave, PLAN_GATES_ENFORCED) : false;
}

/**
 * Whether the September gates are still WAITING for the end of the beta (#306).
 *
 * The only other question anybody may ask about the switch, and it is not
 * about a door: `/precios` prints the plan split as it will be, and while this
 * is `true` it says out loud that during the beta those features are open on
 * every plan — and its calculator does not ask about doors that are not shut.
 */
export function gatesWaitForBeta(): boolean {
  return !PLAN_GATES_ENFORCED;
}

/** Whether this capability is one of the September gates (#306). */
export function waitsForBeta(clave: string): boolean {
  return isDeferredGate(clave);
}

/**
 * The first plan above the current one that opens that capability, or `null`.
 *
 * `null` means «no hay a dónde subir», and whoever receives it may NOT offer an
 * upgrade: it is the same decision the API takes in the 402
 * (`QuotaExceeded.upgradable`, `tenancy.enforce_agent_query`). Offering a better
 * plan to somebody who is already at the very top turns a deliberate limit into
 * a dead end, and a limit that reads as a failure reads as a broken product.
 *
 * The order is that of `PLANES`, which is the ladder. That this order is the
 * same as `entitlements.PLAN_INFO['order']` is checked by the test: here and in
 * `nextMemberRung` the list is walked exactly as it is.
 */
export function openedBy(
  plan: PlanKey,
  clave: CapabilityKey,
): { plan: PlanKey; nombre: string } | null {
  const from = PLANES.findIndex((p) => p.key === plan);
  if (from < 0) return null;
  for (const candidato of PLANES.slice(from + 1)) {
    if (incluida(candidato.key, clave)) return { plan: candidato.key, nombre: candidato.name };
  }
  return null;
}

/** The navigation badge: the plan that is needed, and what is read out loud. */
export interface Badge {
  /** What gets painted: the name of the plan that opens it. Short on purpose. */
  etiqueta: string;
  /** What somebody who cannot see the badge hears. A whole sentence, with the current plan in it. */
  ayuda: string;
}

/**
 * A closed section's badge, or `null` if it is open or the plan is unknown.
 *
 * The visible label is the plan's name and NOTHING else —it has to fit in a
 * navigation row that is already tight— and the whole sentence travels in an
 * `sr-only` inside the link itself, so somebody navigating with a screen reader
 * learns the same thing in the same place, not in a `title` nobody announces.
 */
export function badge(
  plan: PlanKey | null | undefined,
  clave: CapabilityKey,
  locale: Locale = 'es',
): Badge | null {
  if (!plan || !cerrada(plan, clave)) return null;
  const superior = openedBy(plan, clave);
  const actual = row(plan).name;
  const words = GATE_PHRASES[locale];
  return superior
    ? {
        etiqueta: superior.nombre,
        ayuda: `${words.helpBefore}${actual}${words.helpOpensWith}${superior.nombre}`,
      }
    : { etiqueta: words.notIncluded, ayuda: `${words.helpBefore}${actual}${words.helpAfter}` };
}

/**
 * Everything this plan does NOT include, in the order written above.
 *
 * The label comes back ALREADY in the locale, through `capabilityLabel`, so the
 * caller never sees `CAPACIDADES` and cannot end up printing the Spanish name
 * next to an English tagline. `accion` is still deliberately not returned, and
 * the reason has changed: it is translated now, but it is the verb of ONE
 * sentence and `planNotice` is the only thing allowed to build it. Handing it
 * out here is how a second screen ends up writing that sentence its own way.
 */
export function cerradasDe(
  plan: PlanKey | null | undefined,
  locale: Locale = 'es',
): { clave: CapabilityKey; capacidad: CapabilityLabel; superior: ReturnType<typeof openedBy> }[] {
  if (!plan) return [];
  return (
    (Object.keys(CAPACIDADES) as CapabilityKey[])
      // `cerrada` and not `!incluida`: during the beta a September gate is not
      // closed, so Settings must not list it as missing (#306).
      .filter((clave) => cerrada(plan, clave))
      .map((clave) => ({
        clave,
        capacidad: capabilityLabel(clave, locale),
        superior: openedBy(plan, clave),
      }))
  );
}

/**
 * What is NOT charged for on any plan, said out loud.
 *
 * It is the other half of issue #65 and not a marketing flourish: the product is
 * perceived as a paid app with doors everywhere when most of the core is free on
 * purpose. If nothing says so, nobody knows.
 *
 * **The sentence rests on `entitlements.py`'s docstring** («The compliance
 * core is free for everyone on purpose»), and the test checks that sentence is
 * still there. The day it is decided to charge for the permit engine, that
 * docstring changes, the test falls, and whoever changes it gets all the way
 * here — which is exactly what would not happen with a loose sentence in a
 * template.
 */
// The weather tagline changed with issue #98 and it is not a matter of style:
// since then the DEPTH of the forecast is tiered, so saying «la meteorología»
// flat would promise sixteen days to somebody who has seven. What is still free
// —and what has to be said— is the verdict: whether one can fly that day, at
// that hour, with that aircraft.
export const FREE_CORE =
  'El motor de permisos, la extensión del MIR, los libros de vuelo y mantenimiento, el ' +
  'veredicto meteorológico de cada rodaje, el espacio aéreo, la tripulación de cada rodaje y el ' +
  'manual de vuelo no se cobran en ningún plan.';

/**
 * The same promise in the other languages, and it is here and not in the
 * message catalogue for the reason the whole file is: this is the one sentence
 * that asserts something about what the PLAN TABLE does, and
 * `test_plan_capabilities_web.py` anchors it to the docstring of
 * `entitlements.py`. Two files would mean the anchor holds one of them.
 *
 * The English is a translation and NOT a re-wording: «manual de vuelo» is the
 * flight manual of issue #235 and «MIR» is the Spanish Ministry's form, which
 * keeps its name — a translated acronym names nothing.
 */
const FREE_CORE_BY_LOCALE: Record<Exclude<Locale, 'es'>, string> = {
  en:
    'The permit engine, the MIR extension, the flight and maintenance logs, the weather verdict ' +
    'of every shoot, the airspace, each shoot’s crew and the flight manual are not charged for ' +
    'on any plan.',
};

/** The free-core promise in one language. The only door to that sentence. */
export function freeCore(locale: Locale): string {
  return locale === 'es' ? FREE_CORE : FREE_CORE_BY_LOCALE[locale];
}
