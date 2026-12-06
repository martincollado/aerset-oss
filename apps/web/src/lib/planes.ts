// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, formatNumber } from '@numbers';
import type {
  PlanCalculado,
  Question,
  QuestionOption,
} from '@/components/sections/pricing/calculadora';
import type { Tier } from '@/components/sections/pricing/ledger';
import { api, type PlanOption } from '@/lib/api';
import { PRIVATE_PREVIEW } from '@/lib/config';
import { DEFAULT_LOCALE, type Locale, pathIn } from '@/lib/i18n';
import { copyFor } from '@/lib/i18n/messages';

/**
 * Los planes, en un solo sitio.
 *
 * Vive aquí y no dentro de una página porque LO USAN DOS: la portada enseña los
 * tickets y `/precios` enseña los tickets más la tabla de límites. Duplicarlo
 * significaría que un día la portada anuncia «5 miembros» y la página de precios
 * «2», y nadie lo vería hasta que lo viera un cliente.
 *
 * Fuente de los límites:
 *   packages/shared-domain/src/aerset_domain/entitlements.py
 *
 * LOS PRECIOS NO ESTÁN AQUÍ. Salen de `/v1/billing/plans`, que los lee de
 * Stripe: esta capa no puede ser capaz de anunciar 29 € después de que alguien
 * reprecie Estudio en el panel. Con la facturación apagada la API responde con el
 * catálogo en código, que no lleva identificadores de precio, así que la página
 * se pinta igual y simplemente no puede vender nada.
 */

/**
 * El valor CANÓNICO de una celda sin tope. Coincide con su forma castellana.
 *
 * Es a la vez dato y palabra, y esa doble vida es lo que hay que entender antes
 * de tocarlo: `capOf` y `incluye` lo comparan como CENTINELA, y hasta la fase de
 * páginas de la #226 también era lo que se imprimía. Sigue siendo el centinela y
 * ya no es lo que se imprime: eso lo decide `printLimit` con el idioma delante.
 * Se deja en castellano a propósito, porque cambiarlo a un token neutro movería
 * la copia castellana de una tabla de precios sin que ningún test lo pidiera.
 */
export const UNLIMITED = 'Ilimitado';
/** Lo que NO trae el plan. Un guion largo, no un «no». Igual en los dos idiomas. */
export const NO = '—';
/** El sufijo con el que la tabla escribe lo que se cuenta por mes natural. */
export const PER_MONTH = '/mes';

export interface Plan {
  key: 'FREE' | 'BASIC' | 'PRO' | 'EXPERT';
  /**
   * El nombre de cara al público, y **no se traduce en ningún idioma**.
   *
   * Sale de `PLAN_INFO[plan]['name']` en `entitlements.py` y está atado nombre a
   * nombre por `test_plan_limits_web.py`. Es lo que llaman a este plan el 402
   * del estudio, la factura de Stripe y el correo de fin de prueba, en el idioma
   * que sea; un nombre traducido en la página de precios sería una palabra que
   * el cliente no vuelve a encontrarse en ninguna otra parte.
   */
  name: string;
  /*
   * `tagline` e `includes` vivían aquí y se fueron al catálogo de mensajes en la
   * fase de páginas de la #226 (`lib/i18n/messages.ts` → `pricing.plans`). Son
   * COPIA y no datos: no los compara ningún test contra `entitlements.py`, los
   * lee una pantalla, y dejar una copia castellana aquí y otra allí es la
   * segunda verdad que este repositorio persigue en todas partes.
   */
  destacado?: boolean;
  limits: {
    projects: string;
    locations: string;
    equipment: string;
    portfolio_pieces: string;
    /** La cartera de clientes (issue #46). Tope de volumen, no cupo mensual. */
    clients: string;
    members: string;
    /**
     * `custom_domain` estaba aquí y se retiró el 2026-08-12 (issue #157, de la
     * #102): la oferta de traer tu propio dominio no se puede entregar hoy —el
     * saludo TLS se corta con un SNI desconocido y detrás esperaría un 404 de
     * Envoy—, así que sale de la tabla en vez de anunciarse. El subdominio
     * `<slug>.lowlevel.studio` sigue siendo gratis para todos (ADR-011) y no se
     * toca. El plan de reactivación está en el capítulo «Dominio propio» del
     * panel.
     */
    custom_permit_rules: boolean;
    document_ocr: string;
    agent: string;
    storyboards: string;
    /**
     * Las viñetas salen sin la marca de agua Aerset (issue #66). Lo decide
     * `entitlements.Limits.unbranded_storyboards` — aquí solo se refleja.
     *
     * Desde el reprecio del 2026-08-13 (#63) la palanca es **Piloto y Estudio
     * marcadas / Productora limpia**: Piloto empezó a dibujar, así que esta
     * columna dejó de separar solo a los dos peldaños de arriba.
     */
    unbranded_storyboards: boolean;
    /**
     * La previsión ampliada (issue #98): dieciséis días de exploración y todo
     * el detalle por horas que sirva el proveedor, contra los siete días y las
     * cuarenta y ocho horas de la base. **No es una puerta a la meteorología**:
     * el veredicto de la ventana de un rodaje y el día que se consulta llegan
     * enteros en los cuatro planes. Ver la cabecera de `entitlements.py`.
     */
    extended_forecast: boolean;
    /**
     * Publicar en la bolsa de empleo de la comunidad (issue #231). Lo decide
     * `entitlements.Limits.job_postings` — aquí solo se refleja.
     *
     * **POSTULARSE es gratis en los cuatro planes**, incluido Gratis, y es la
     * mitad que hay que leer con esta fila: lo que se abre con el plan es
     * PUBLICAR, no participar. La puerta no es de margen —un anuncio no cuesta
     * dinero por llamada— sino de quién publica: quien lo hace ha pagado y está
     * identificado.
     */
    job_postings: boolean;
    /*
     * The September split (issue #306). Five doors decided by
     * `entitlements.Limits`, mirrored here and nothing else — and printed on
     * `/precios` as the plan table says, while the beta keeps them OPEN on every
     * plan: whether a door is actually shut today is `capacidades.ts`'s
     * question, which asks `lib/plan-gates.ts` and the switch. This table is
     * what they will be; it is never what a screen closes on its own.
     */
    /** Choosing the model and reading the air at height hour by hour (#287). */
    advanced_weather: boolean;
    /** The recorded flight in 3D inside the analysis (#303). */
    flight_3d: boolean;
    /** The GNSS satellites with the terrain that hides them (#288). */
    gnss_terrain: boolean;
    /** The Catastro's building heights in the two 3D views (#303). */
    cadastre_heights: boolean;
    /** The fleet's printable QR label sheet (#281). From Estudio. */
    equipment_labels: boolean;
    /**
     * «Rodando», the live view of the shoot's day (#341). **NOT a column of
     * `entitlements.Limits`, on purpose**: it is in every plan and its door is a
     * per-ACCOUNT switch the owner turns on from the panel while it is in trials
     * (`user_features`, migration 0149). It is printed so `/precios` says what is
     * true — every plan, in trials, by invitation — and `test_plan_limits_web.py`
     * pins it `true` on the four.
     */
    live_view: boolean;
    /**
     * Minutes of PREMIUM voice a month in «Rodando» (#341, wave D), mirrored from
     * `entitlements.Limits.premium_voice_minutes_per_month`. The system voice is
     * free on every plan; this is the ElevenLabs one, and «—» means none.
     */
    premium_voice: string;
    /*
     * The media library (ADR-060, epic #383): photo and video ORIGINALS by plan.
     * Mirrored from `entitlements.Limits.media_storage_bytes` /
     * `media_download_bytes_per_month` and from `MEDIA_FILE_LIMITS`, written in
     * decimal units (`1 GB` = 10⁹ bytes, like every screen) and crossed cell by
     * cell by `test_plan_limits_web.py`. Printed on `/precios` only while
     * `MEDIA_LIBRARY_ENABLED` is on, and never asked by the calculator.
     */
    /** What the studio may hold. Plus the storage add-on, sold apart. */
    media_storage: string;
    /** Original downloads a month. The add-on adds capacity, never downloads. */
    media_downloads: string;
    /** The largest photo one upload may be. */
    media_photo_max: string;
    /** The largest video one upload may be. */
    media_video_max: string;
  };
}

// Los NOMBRES nombran el trabajo, no el escalón: Gratis · Piloto · Estudio ·
// Productora (issue #175, de la decisión de #63). Son solo de cara al público —
// los valores internos (`key`) no se tocan: viven en la base, en el metadata de
// Stripe y en el webhook. La fuente es `PLAN_INFO` en `entitlements.py`;
// `test_plan_limits_web.py` cruza los dos ficheros nombre a nombre, así que un
// renombrado futuro es una línea aquí y otra allí.
export const PLANES: Plan[] = [
  {
    key: 'FREE',
    name: 'Gratis',
    limits: {
      projects: '1',
      locations: '10',
      equipment: '25',
      portfolio_pieces: '3',
      clients: '3',
      members: '1',
      custom_permit_rules: false,
      document_ocr: NO,
      agent: '9/mes',
      storyboards: NO,
      unbranded_storyboards: false,
      extended_forecast: false,
      job_postings: false,
      advanced_weather: false,
      flight_3d: false,
      gnss_terrain: false,
      cadastre_heights: false,
      equipment_labels: false,
      live_view: true,
      premium_voice: NO,
      media_storage: '1 GB',
      media_downloads: '500 MB/mes',
      media_photo_max: '100 MB',
      media_video_max: '500 MB',
    },
  },
  {
    key: 'BASIC',
    name: 'Piloto',
    limits: {
      projects: '15',
      locations: UNLIMITED,
      equipment: UNLIMITED,
      portfolio_pieces: '15',
      clients: '50',
      // UNA persona: Piloto es «el entusiasta en solitario» desde el reprecio
      // del 2026-08-13 (#63). Era 2. Bajar este número no echa a nadie —
      // `membership.ts` rechaza la invitación SIGUIENTE, nunca borra un
      // miembro—, y es la frontera que le da identidad a Estudio.
      members: '1',
      custom_permit_rules: false,
      document_ocr: '20/mes',
      agent: '50/mes',
      // Piloto dibuja desde el 2026-08-13 (#63): cinco bocetos, que son 0,20 €
      // al mes de la capacidad más cara del catálogo. Salen CON marca de agua.
      storyboards: '5/mes',
      unbranded_storyboards: false,
      extended_forecast: true,
      job_postings: false,
      advanced_weather: true,
      flight_3d: true,
      gnss_terrain: true,
      cadastre_heights: true,
      equipment_labels: false,
      live_view: true,
      premium_voice: '15/mes',
      media_storage: '25 GB',
      media_downloads: '10 GB/mes',
      media_photo_max: '200 MB',
      media_video_max: '4 GB',
    },
  },
  {
    key: 'PRO',
    name: 'Estudio',
    destacado: true,
    limits: {
      projects: UNLIMITED,
      locations: UNLIMITED,
      equipment: UNLIMITED,
      portfolio_pieces: '50',
      clients: UNLIMITED,
      members: '5',
      custom_permit_rules: true,
      document_ocr: '200/mes',
      agent: '100/mes',
      storyboards: '40/mes',
      unbranded_storyboards: false,
      extended_forecast: true,
      job_postings: true,
      advanced_weather: true,
      flight_3d: true,
      gnss_terrain: true,
      cadastre_heights: true,
      equipment_labels: true,
      live_view: true,
      premium_voice: '60/mes',
      media_storage: '150 GB',
      media_downloads: '30 GB/mes',
      media_photo_max: '200 MB',
      media_video_max: '4 GB',
    },
  },
  {
    key: 'EXPERT',
    name: 'Productora',
    limits: {
      projects: UNLIMITED,
      locations: UNLIMITED,
      equipment: UNLIMITED,
      portfolio_pieces: UNLIMITED,
      clients: UNLIMITED,
      members: '15',
      custom_permit_rules: true,
      // Eran `UNLIMITED` los dos hasta la issue #118, y no porque nadie lo
      // decidiera. Ahora son «sin límite en la práctica» con su número escrito:
      // 50x y 10x los cupos de Pro, y una décima parte del punto en el que el
      // plan dejaría de ganar dinero. El porqué de cada cifra está en
      // `entitlements.py`, que es la autoridad; esto es su reflejo.
      document_ocr: '1000/mes',
      agent: '600/mes',
      storyboards: '100/mes',
      unbranded_storyboards: true,
      extended_forecast: true,
      job_postings: true,
      advanced_weather: true,
      flight_3d: true,
      gnss_terrain: true,
      cadastre_heights: true,
      equipment_labels: true,
      live_view: true,
      premium_voice: '120/mes',
      media_storage: '250 GB',
      media_downloads: '40 GB/mes',
      media_photo_max: '200 MB',
      media_video_max: '4 GB',
    },
  },
];

/* ────────────────────────────────────────────────────────────────────────────
   Leer una celda de la tabla

   Las celdas de arriba son el DATO: cadenas («15», «Ilimitado», «20/mes», «—»)
   y booleanos. Quien necesite COMPARARLAS —la calculadora de `/precios` (#104)
   y el tope de miembros de `membership.ts` (#142)— tiene que interpretarlas, y
   esa interpretación vive aquí, pegada a los valores que interpreta, por el
   mismo motivo por el que `capacidades.ts` no lleva ni un límite: dos sitios
   leyendo «20/mes» acaban leyéndolo de dos maneras, y la que se equivoque no
   dará ningún error — dirá que un plan cabe cuando no cabe.

   **Y desde la fase de páginas de la #226 el dato y lo IMPRESO son dos cosas.**
   La celda no se mueve —sigue siendo `'20/mes'` y la sigue leyendo un
   `parseInt`—; lo que cambia es que imprimirla pasa por `printLimit`, que
   traduce las tres formas que puede tomar. Al revés no valía: si la celda
   cambiara con el idioma, `capOf` tendría que aprender un vocabulario por
   lengua y `memberCap` reventaría al leer «Unlimited» donde espera un entero.
   La celda es castellano canónico y el castellano no la traduce, así que la
   página castellana imprime exactamente lo que imprimía.

   Lo que NO se hace aquí es escribir ningún número nuevo. Todo sale de `PLANES`,
   que sale de `entitlements.py` y está atado a él fila a fila por
   `packages/shared-domain/tests/test_plan_limits_web.py`.
   ──────────────────────────────────────────────────────────────────────────── */

/** «—» cuando no se puede afirmar un importe. Nunca un número de reserva. */
const NO_PRICE = '—';

/**
 * Cómo escribe cada idioma las cuatro formas que puede tomar una celda.
 *
 * Vive aquí y NO en el catálogo de mensajes, a propósito y por la misma regla
 * que deja los `href` en `constants.ts`: esto lo lee CÓDIGO —`printLimit`— y
 * tiene que estar donde están los valores que describe. Ponerlo en el catálogo
 * dejaría el sentinela («Ilimitado») en un fichero y su traducción en otro, que
 * es exactamente la separación que este fichero existe para no tener.
 *
 * Es un `Record<Locale, …>`, así que **un idioma nuevo no compila hasta que
 * alguien decide sus cuatro formas**. Un `Partial` con vuelta al castellano
 * habría dejado media tabla de precios en otro idioma sin dar ningún error.
 */
export interface LimitForms {
  /** Sin tope. */
  unlimited: string;
  /** No incluido. */
  no: string;
  /** Incluido, cuando la celda es un booleano. */
  yes: string;
  /** El sufijo de un cupo mensual, con su barra. */
  perMonth: string;
}

export const LIMIT_FORMS: Record<Locale, LimitForms> = {
  es: { unlimited: UNLIMITED, no: NO, yes: 'Sí', perMonth: PER_MONTH },
  en: { unlimited: 'Unlimited', no: NO, yes: 'Yes', perMonth: '/mo' },
};

/**
 * Una celda, escrita en un idioma. La ÚNICA puerta por la que se imprime.
 *
 * No formatea el número: `'2000/mes'` sale `'2000/mo'` y no `'2,000/mo'`. La
 * cifra viaja dentro de la celda tal y como la escribe la tabla, que es la misma
 * que compara `test_plan_limits_web.py` contra `entitlements.py`; separarla para
 * volver a pegarla sería inventar un segundo sitio donde un tope puede cambiar
 * de valor al pintarse.
 */
export function printLimit(celda: string | boolean, locale: Locale): string {
  const forms = LIMIT_FORMS[locale];
  if (typeof celda === 'boolean') return celda ? forms.yes : forms.no;
  if (celda === UNLIMITED) return forms.unlimited;
  if (celda === NO) return forms.no;
  if (celda.endsWith(PER_MONTH)) {
    return `${celda.slice(0, -PER_MONTH.length)}${forms.perMonth}`;
  }
  return celda;
}

/** ¿Esta celda es un cupo que se reinicia el día 1? */
function isPerMonth(celda: string | boolean): boolean {
  return typeof celda === 'string' && celda.includes(PER_MONTH);
}

/**
 * ¿Este plan trae esta columna, sea puerta pura o puerta con cupo?
 *
 * Las dos formas de escribir «no» que tiene la tabla son `false` y `NO`, y esta
 * es la única función del árbol que lo sabe: `capacidades.incluida` delega aquí.
 */
export function incluye(plan: Plan, key: LimitKey): boolean {
  const celda = plan.limits[key];
  return typeof celda === 'boolean' ? celda : celda !== NO;
}

/**
 * El tope de volumen de una celda. `null` es «sin tope», nunca `Infinity`.
 *
 * El infinito no sobrevive a la serialización de las propiedades de una isla, y
 * un `Infinity` que llega como `null` al otro lado es la clase de conversión que
 * nadie decidió. Se decide aquí.
 *
 * **Revienta ante una celda que no sabe leer, y eso es deliberado.** Las dos
 * alternativas mienten: un `NaN` hace fallar toda comparación, así que empujaría
 * hacia el plan de arriba —o sea vendería de más—, y un `0` recomendaría el de
 * abajo. Es el mismo criterio que `capacidades.fila()`: un fallo de programación
 * se ve en el primer render, no seis meses después en la factura de alguien.
 */
export function capOf(plan: Plan, key: LimitKey): number | null {
  const celda = plan.limits[key];
  if (typeof celda === 'boolean') return celda ? null : 0;
  if (celda === UNLIMITED) return null;
  if (celda === NO) return 0;
  const digits = celda.match(/^\d+/);
  if (!digits) {
    throw new Error(
      `No se puede leer como tope la celda «${celda}» de ${key} en el plan ${plan.key} ` +
        '(planes.ts). Toda celda numérica empieza por su cifra.',
    );
  }
  return Number.parseInt(digits[0], 10);
}

/** Las tres formas que tiene una columna de separar los planes. */
export type ColumnKind = 'puerta' | 'cupo' | 'volumen';

/**
 * Qué clase de columna es, leído de los valores y NO de una lista a mano.
 *
 * Es lo que decide qué se le puede preguntar a una persona:
 *
 * - **puerta** — algún plan no la trae, así que la pregunta es «¿la quieres?».
 *   Aquí caen las booleanas y también las que además llevan cupo, como la
 *   lectura de documentos: lo que separa los planes es el «—» de Gratis.
 * - **cupo** — todos la traen y lo que cambia es la cifra mensual. **No se
 *   pregunta**: nadie que aún no ha usado el producto sabe cuántas consultas al
 *   asistente va a hacer al mes, así que preguntarlo sería fabricar la
 *   respuesta. Se imprime la del plan recomendado.
 * - **volumen** — cosas que ya se tienen y se pueden contar: personas,
 *   proyectos, clientes.
 *
 * Escrito así, una columna nueva en `entitlements.py` entra sola en la
 * calculadora y con la pregunta de la clase que le toca.
 */
export function columnKind(key: LimitKey): ColumnKind {
  if (PLANES.some((plan) => !incluye(plan, key))) return 'puerta';
  if (PLANES.some((plan) => isPerMonth(plan.limits[key]))) return 'cupo';
  return 'volumen';
}

/**
 * Los topes de una columna en el orden de la escalera, comprobando que lo es.
 *
 * Un tope que BAJA al subir de plan, o un plan con tope detrás de uno sin él,
 * rompen la única regla en la que se apoya la calculadora —«el primero que cabe
 * es el más barato»— y no producirían ningún error: producirían una
 * recomendación equivocada. Se comprueba en vez de suponerse.
 */
function columnCaps(key: LimitKey): (number | null)[] {
  const caps = PLANES.map((plan) => capOf(plan, key));
  let uncapped = false;
  let previo = 0;
  for (const [i, valor] of caps.entries()) {
    if (valor === null) {
      uncapped = true;
      continue;
    }
    if (uncapped) {
      throw new Error(
        `La columna «${key}» de planes.ts vuelve a tener tope en ${PLANES[i].key} después ` +
          'de no tenerlo: la escalera deja de ser una escalera.',
      );
    }
    if (valor < previo) {
      throw new Error(
        `La columna «${key}» de planes.ts baja de ${previo} a ${valor} en ${PLANES[i].key}: ` +
          'la escalera deja de ser una escalera.',
      );
    }
    previo = valor;
  }
  return caps;
}

/**
 * «1», «hasta 10», «6–15». La primera cota se dice «hasta», no «1–10».
 *
 * Las DOS palabras llegan por parámetro desde el catálogo (#226) y no están
 * escritas aquí: son copia, y en inglés son «up to» y «more than». Lo que sí se
 * queda es la aritmética de los tramos y el guion que los une, que es igual en
 * todos los idiomas.
 *
 * **El NÚMERO tampoco lleva idioma, y no por olvido: no puede llevarlo.**
 * `capOf` devuelve un `Number.parseInt`, o sea siempre un entero, y
 * `formatNumber` no pone separador de millares (la regla de `packages/numbers`),
 * así que `String(n)` no contiene un punto que traducir. Comprobado el
 * 2026-08-21 sobre los trece topes que hoy tiene la tabla —1, 3, 5, 10, 15, 20,
 * 25, 40, 50, 100, 200, 2000 y 5000—: los tres idiomas devuelven el mismo texto.
 * Pasar el locale aquí sería escribir un parámetro que no puede cambiar nada.
 */
function bandLabel(previo: number, cota: number, upTo: string): string {
  if (cota === previo + 1) return formatNumber(cota);
  if (previo === 0) return `${upTo} ${formatNumber(cota)}`;
  return `${formatNumber(previo + 1)}–${formatNumber(cota)}`;
}

/**
 * Los tramos de una pregunta de volumen, DERIVADOS de los topes de la columna.
 *
 * Esta es la parte que impide que la calculadora envejezca: los cortes de
 * «¿cuántas personas?» son 1, 5 y 15 porque ésos son los topes de miembros que
 * hay escritos arriba, no porque alguien eligiera esos números. El día que #63
 * vuelva a mover un tope, la pregunta se mueve con él y no hay nada que
 * acordarse de cambiar.
 *
 * El último tramo vale `null` («más de lo que hay en la tabla») y solo lo
 * satisface un plan sin tope. Cuando ninguno lo tiene —los miembros, hoy— no lo
 * satisface nadie, que es la respuesta correcta: por encima de 15 personas no
 * hay peldaño y lo que toca es escribirnos.
 */
function tramosDe(key: LimitKey, words: { upTo: string; moreThan: string }): QuestionOption[] {
  const finitos = [
    ...new Set(columnCaps(key).filter((valor): valor is number => valor !== null)),
  ].sort((a, b) => a - b);

  const options: QuestionOption[] = [];
  let previo = 0;
  for (const cota of finitos) {
    options.push({ etiqueta: bandLabel(previo, cota, words.upTo), valor: cota });
    previo = cota;
  }
  options.push({ etiqueta: `${words.moreThan} ${formatNumber(previo)}`, valor: null });
  return options;
}

/** El estado de la oferta de fundadores, tal y como lo publica la API. */
export interface FoundersOffer {
  activa: boolean;
  total: number | null;
  quedan: number | null;
}

/**
 * La oferta de fundadores (issue #175): los primeros 25, 50% para siempre.
 *
 * Las plazas las cuenta STRIPE (`times_redeemed` del promotion code); la API
 * las cachea ~5 minutos y esta capa solo pinta lo que recibe. Los tres estados
 * que puede devolver la API se pintan distinto en `/precios`: con contador,
 * sin contador (Stripe no se pudo leer — nunca un número inventado) y ausente
 * (agotada o sin configurar). `null` aquí es un cuarto caso: la propia API no
 * contestó, y sin saber si queda alguna plaza la oferta no se pinta.
 */
export async function foundersOffer(): Promise<FoundersOffer | null> {
  return api.get<FoundersOffer>('/v1/billing/founders').catch(() => null);
}

/**
 * Los planes con la forma de «ticket» del template Meridian.
 *
 * Se construyen AQUÍ, en el servidor, y no dentro del componente: el precio lo
 * pone Stripe (`/v1/billing/plans`) y esta página no puede ser capaz de
 * anunciar 29 € después de que alguien reprecie Estudio en el panel. El componente
 * solo pinta lo que recibe.
 */
export type LimitKey = keyof Plan['limits'];

/*
 * `INCLUYE` vivía aquí y se fue al catálogo (#226): `pricing.plans[key].includes`
 * en `lib/i18n/{es,en}.ts`, con la copia castellana movida palabra por palabra.
 * Lo que se dijo de ella cuando estaba aquí sigue siendo verdad y por eso viaja
 * con ella: son cinco o seis líneas escritas a mano, **NO las mira ningún test**
 * (`test_plan_limits_web.py` lo dice en su cabecera) y se reescriben en el mismo
 * cambio que la tabla de arriba. Lo único que cambia es que ahora hay que
 * reescribirlas en todos los idiomas, y hasta que estén el proyecto no compila.
 */

// La inclinación de los billetes de los extremos, que es lo que hace que la
// fila parezca un montón de tickets y no cuatro tarjetas.
const LEAN: Partial<Record<Plan['key'], string>> = {
  FREE: 'md:-rotate-[0.6deg]',
  EXPERT: 'md:rotate-[0.6deg]',
};

/**
 * Lo que Stripe cobra hoy, en UNA lectura.
 *
 * Existe como función propia desde la #104 porque la página pasó a necesitar el
 * mismo catálogo dos veces —los billetes y la calculadora—, y dos llamadas serían
 * dos fotos: la API lo cachea unos minutos (`CATALOG_TTL`), así que casi siempre
 * coincidirían, y el día que no coincidieran la página enseñaría dos precios del
 * mismo plan sin que nada fallara. Se lee una vez y se reparte.
 *
 * Una página de precios que devuelve 500 no vende nada, así que un fallo degrada
 * a lista vacía —o sea a «—» en todos los importes— en vez de tumbar la página.
 */
export async function planCatalogue(): Promise<PlanOption[]> {
  return api.get<PlanOption[]>('/v1/billing/plans').catch(() => [] as PlanOption[]);
}

/** Los céntimos que Stripe cobra por ese plan y ese intervalo, o `null`. */
function centsDe(
  catalogo: PlanOption[],
  key: Plan['key'],
  interval: 'month' | 'year',
): number | null {
  return catalogo.find((o) => o.plan === key)?.[`${interval}_cents`] ?? null;
}

/**
 * Un importe en céntimos, escrito como lo escribe este país.
 *
 * Vive aquí y lo usan los billetes y la calculadora, que es lo que impide que la
 * misma página escriba «7 €» arriba y «6,50 €» abajo. Antes de la #104 los
 * billetes redondeaban con `Math.round`, así que una tarifa con céntimos se
 * habría anunciado por un importe que Stripe no cobra; hoy los seis Prices son
 * enteros y no cambia nada en pantalla, pero deja de depender de que lo sigan
 * siendo.
 *
 * **Nunca con `toLocaleString('es-ES')`**: un importe lo escribe `@numbers`, que
 * es la única puerta de pintar cantidades en las dos webs y la que fija los
 * decimales.
 *
 * **Enmienda del 2026-08-20 (issue #226, decisión del dueño).** La premisa que
 * esta regla citaba —«el contenedor no lleva ICU completo»— está MEDIDA y es
 * falsa: `node:26-alpine` trae ICU 78.3 en las dos arquitecturas y en el
 * contenedor que corre ahora mismo, así que `Intl` sirve para fechas **y** para
 * números (dossier de i18n §2.1, medido contra la imagen de las dos webs). **La
 * regla se queda y lo que cambia es su motivo**, que es el bueno y sigue siendo
 * cierto: se pinta a mano para que el formato no dependa de la versión del
 * runtime, y porque una columna necesita los decimales FIJOS, que una biblioteca
 * no promete entre versiones. Esto es una enmienda de la REGLA y no una licencia
 * para reescribir: aquí no se ha movido una línea de código.
 *
 * `null` es «no lo sé», y se escribe con la raya. No hay importe de reserva: la
 * autoridad sobre el dinero es Stripe, así que cuando no se puede leer lo que se
 * dice es que no se sabe.
 *
 * **NO toma `locale`, y es la misma decisión que ya tomó el correo** (#226, el
 * catálogo de mensajes): un importe se escribe a la española en todos los
 * idiomas, porque es el número que esa persona va a comparar contra su factura
 * de Stripe y moverle los separadores lo convierte en otro número. Y lo que hoy
 * se pinta es demostrablemente el mismo texto en cualquier caso: las cuatro
 * tarifas vivas son enteras —0, 6, 29 y 99 €— y `formatNumber` no pone separador
 * de millares, así que el caso ambiguo no llega a darse. Medido el 2026-08-21.
 * El día que haya una Price con céntimos, lo que hay que releer es esta frase y
 * no la del correo: las dos dicen lo mismo a propósito.
 */
export function euros(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return NO_PRICE;
  const amount = cents / 100;
  return `${Number.isInteger(amount) ? formatNumber(amount) : formatDecimals(amount, 2)} €`;
}

/**
 * Los planes con la forma de «ticket» del template, con el precio ya resuelto.
 *
 * Una página de precios que devuelve 500 no vende nada, así que si la consulta
 * falla se degrada a «—» en el importe en vez de tumbar la página.
 *
 * `locale` decide la PROSA del billete y nada más: los importes son de Stripe y
 * los topes son los de la tabla, así que un billete inglés y uno castellano
 * dicen el mismo número. Su defecto es el castellano, que es lo que deja a la
 * portada llamando a esta función sin argumentos exactamente como antes.
 */
export async function planTiers({
  annual = false,
  catalogo,
  locale = DEFAULT_LOCALE,
}: {
  annual?: boolean;
  catalogo?: PlanOption[];
  locale?: Locale;
} = {}): Promise<Tier[]> {
  const interval: 'month' | 'year' = annual ? 'year' : 'month';
  const prices = catalogo ?? (await planCatalogue());
  const t = copyFor(locale, 'pricing');

  return PLANES.map((plan) => {
    const free = plan.key === 'FREE';
    const price = euros(free ? 0 : centsDe(prices, plan.key, interval));
    return {
      id: plan.key,
      name: plan.name,
      auth: `LL-${plan.key}-2026`,
      tagline: t.plans[plan.key].tagline,
      cta: {
        // Durante la vista previa esto decía «Próximamente» sin enlace — un CTA
        // hacia una puerta cerrada es peor que decir que está cerrada—, pero
        // desde la #155 la lista de espera ES una puerta abierta de verdad, y
        // desde la #63 el clic por plan es un instrumento del estudio de
        // precios: el evento `select_plan` (ledger.tsx) viaja con el plan del
        // billete pulsado, así que la intención por plan se mide sin construir
        // nada nuevo.
        ...(PRIVATE_PREVIEW
          ? { label: t.lines.waitlistCta, href: pathIn(locale, '/lista-de-espera') }
          : {
              label: free ? t.lines.startFreeCta : t.lines.trialCta,
              href: free
                ? pathIn(locale, '/signup')
                : `${pathIn(locale, '/signup')}?plan=${plan.key}`,
            }),
        variant: plan.destacado ? ('default' as const) : ('ghost' as const),
      },
      includes: t.plans[plan.key].includes,
      // Líneas honestas: lo que NO cobramos.
      //
      // Aquí NO se desglosa el IVA, y eso NO es porque los importes sean
      // finales: `routes/billing.py` crea los precios con
      // `tax_behavior: exclusive`, o sea que Stripe SUMA el impuesto encima.
      // Lo que se cobra no es este número. Por eso el pie de la tabla dice
      // «precios sin IVA» — en la portada y en `/precios`, las dos. Si algún
      // día se pasa a `inclusive`, hay que cambiar las dos coletillas Y este
      // comentario.
      totals: [
        { label: t.lines.subscription, value: price },
        { label: t.lines.perMember, value: '0 €' },
        { label: t.lines.setup, value: '0 €' },
        { label: t.lines.lockIn, value: t.lines.lockInValue },
      ],
      totalDue: {
        value: price,
        suffix: free ? undefined : annual ? t.lines.perYearSuffix : t.lines.perMonthSuffix,
      },
      featured: Boolean(plan.destacado),
      ...(LEAN[plan.key] ? { lean: LEAN[plan.key] } : {}),
    };
  });
}

/** Una fila de la comparativa de `/precios`: la columna y cómo se llama. */
export interface LimitRow {
  key: LimitKey;
  label: string;
  note?: string;
}

/**
 * Lo que necesita la calculadora de `/precios` (issue #104), ya resuelto.
 *
 * Se construye AQUÍ, en el servidor, por el mismo motivo que los billetes: la
 * isla no puede importar este fichero —lee `astro:env/server`— y tampoco puede
 * pedir nada por su cuenta, porque la CSP de la web solo admite `connect-src
 * 'self'`. Así que baja todo como propiedades y al otro lado no queda ni un
 * número que interpretar.
 *
 * Las preguntas salen de las MISMAS filas que pinta la tabla y con el mismo
 * rótulo, que no es una comodidad: dos vocabularios para la misma columna es
 * como se acaba vendiendo «lectura automática de documentos» y negando «lectura
 * de caducidades», que suenan a funciones distintas (la lección de la #65).
 *
 * De qué clase es cada pregunta lo decide `columnKind` leyendo los valores,
 * así que una columna nueva en `entitlements.py` entra sola. Los cupos
 * mensuales no se preguntan: se imprimen en la ficha del plan recomendado, con
 * la cifra tal cual la escribe la tabla.
 */
export function planCalculator({
  catalogo,
  tiers,
  filas,
  locale = DEFAULT_LOCALE,
}: {
  catalogo: PlanOption[];
  tiers: readonly Tier[];
  filas: readonly LimitRow[];
  locale?: Locale;
}): { preguntas: Question[]; planes: PlanCalculado[] } {
  const t = copyFor(locale, 'pricing');
  const questions: Question[] = [];
  for (const row of filas) {
    const kind = columnKind(row.key);
    if (kind === 'cupo') continue;
    questions.push({
      clave: row.key,
      etiqueta: row.label,
      ...(row.note ? { nota: row.note } : {}),
      tipo: kind,
      opciones:
        kind === 'puerta'
          ? [
              // «No» primero: es lo que viene marcado, y lo que viene marcado
              // tiene que ser lo más barato.
              { etiqueta: t.calculator.no, valor: false },
              { etiqueta: t.calculator.yes, valor: true },
            ]
          : tramosDe(row.key, {
              upTo: t.calculator.bandUpTo,
              moreThan: t.calculator.bandMoreThan,
            }),
    });
  }

  const deVolumen = questions.filter((p) => p.tipo === 'volumen');
  const gateQuestions = questions.filter((p) => p.tipo === 'puerta');

  const planes = PLANES.map((plan): PlanCalculado => {
    const billete = tiers.find((t) => t.id === plan.key);
    const free = plan.key === 'FREE';
    const monthly = free ? 0 : centsDe(catalogo, plan.key, 'month');
    const anio = free ? 0 : centsDe(catalogo, plan.key, 'year');
    // El ahorro solo se puede afirmar con los DOS importes delante. Sin uno de
    // ellos no se estima: no se dice. Misma regla que el correo de fin de prueba
    // y que el contador de la oferta de fundadores.
    const ahorro =
      monthly !== null && anio !== null && monthly * 12 > anio ? monthly * 12 - anio : null;

    return {
      clave: plan.key,
      nombre: plan.name,
      tagline: t.plans[plan.key].tagline,
      topes: Object.fromEntries(deVolumen.map((p) => [p.clave, capOf(plan, p.clave as LimitKey)])),
      puertas: Object.fromEntries(
        gateQuestions.map((p) => [p.clave, incluye(plan, p.clave as LimitKey)]),
      ),
      precioMes: euros(monthly),
      precioAnio: euros(anio),
      ahorroAnual: ahorro === null ? null : euros(ahorro),
      cupos: filas
        .filter((row) => isPerMonth(plan.limits[row.key]))
        .map((row) => ({
          etiqueta: row.label,
          valor: printLimit(plan.limits[row.key], locale),
          // La prueba única de Gratis no es un cupo del mes, pero quien mira
          // «9/mes» tiene que verla: la misma nota que pinta la tabla.
          ...(free && row.key === 'agent' ? { nota: t.freeTrialNote } : {}),
        })),
      // Del billete se toman el rótulo y el destino, nunca la `variant`: allí
      // distingue el peldaño recomendado del resto y aquí solo hay uno.
      ...(billete ? { cta: { label: billete.cta.label, href: billete.cta.href } } : {}),
    };
  });

  return { preguntas: questions, planes };
}
