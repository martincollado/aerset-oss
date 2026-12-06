// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The QR on a piece of kit's label: its address in the studio and NOTHING else.
 *
 * ## Why this module exists (issue #281)
 *
 * A printed label is stuck on a drone case and scanned in a car park. Whoever
 * scans it lands on `/studio/equipo?pieza=<id>`, the inventory opens on that
 * unit, and the session does the rest: without an account of that studio the
 * middleware sends them to `/login?next=…` (it carries the QUERY, so the unit is
 * still named after signing in), and with one the API's RLS answers only that
 * studio's row. The symbol is a door number, never the room.
 *
 * ## What it deliberately does NOT carry
 *
 * The serial, the model, the insurer, the policy number, the tenant's slug —
 * anything that would tell a stranger holding the case what is inside or whose
 * it is. The name and the serial ARE printed on the label, beside the symbol, and
 * that is the owner's choice when they print it; the symbol itself says only the
 * address. `equipmentLink` takes an origin and an id and nothing else, so no
 * caller can pass more into it, and `equipment-qr.test.ts` pins the exact bytes.
 *
 * ## Why the id travels in the QUERY and not in the `#eq-<id>` anchor
 *
 * The inventory rows already carry `id="eq-<id>"`, and a fragment is never sent
 * to the server: through the login redirect it is lost, so a scan by somebody
 * signed out would land on the top of a long list. The query survives
 * (`middleware.ts` keeps `context.url.search` in `next`), and the page itself
 * links down to the anchor.
 *
 * ## Why it is drawn with `qr.ts` and not a dependency
 *
 * `lib/qr.ts` already encodes on the SERVER (Astro renders the `<svg>`, no island,
 * no script) and is crossed module by module against the `qrcode` reference
 * implementation in `qr.test.ts`. Its ceiling —version 6 at level L, 134 bytes—
 * is two and a half times this payload on production's origin, and the test
 * below measures the longest origin this product serves.
 */
import { CODE_LENGTH, normalizeCode, SHORT_PATH } from '../../../../packages/live-core/scan.ts';
import { LABEL_QR_LEVEL } from './label-size.ts';
import { qrSvg } from './qr.ts';

export { CODE_LENGTH, normalizeCode, SHORT_PATH };

/** The screen a label opens. One constant, read by the page that answers it. */
export const EQUIPMENT_PATH = '/studio/equipo';

/** The query parameter that names the unit. A public slug of the URL, so Spanish. */
export const EQUIPMENT_PARAM = 'pieza';

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Is this a unit id at all? The page asks before it looks the unit up. */
export function isEquipmentId(value: string | null | undefined): value is string {
  return typeof value === 'string' && UUID.test(value);
}

/**
 * The absolute address a label encodes.
 *
 * The origin must be exactly an origin — scheme, host and port. A path, a query,
 * a fragment or credentials are REFUSED rather than stripped: stripping would
 * hide a caller passing the wrong value (a full `Astro.url`, say), and that
 * caller would then print labels carrying whatever else it had.
 */
export function equipmentLink(origin: string, id: string): string {
  const base = originOf(origin);
  if (!isEquipmentId(id)) throw new Error(`not a unit id: ${id}`);
  return `${base}${EQUIPMENT_PATH}?${EQUIPMENT_PARAM}=${id.toLowerCase()}`;
}

/**
 * The SHORT address a label encodes since #371: `<origin>/q/<code>` — 32 bytes on
 * production against the 79 of the long one, so a version-3 symbol (29 × 29 modules)
 * at level M instead of a version 5 (37 × 37). `/q/<code>` redirects, through the
 * session, to the same `?pieza=<id>` the long label opens; a label printed before
 * #371 keeps working because the long address never stopped answering.
 */
export function shortLink(origin: string, code: string): string {
  const base = originOf(origin);
  const folded = normalizeCode(code);
  if (!folded) throw new Error(`not a short code: ${code}`);
  return `${base}${SHORT_PATH}${folded}`;
}

/** The label's symbol for a short link, at the label's level (M). */
export function shortQrSvg(origin: string, code: string, label: string): string {
  return qrSvg(shortLink(origin, code), { label, level: LABEL_QR_LEVEL });
}

/** An origin, or a refusal: no path, query, fragment or credentials (see `equipmentLink`). */
function originOf(origin: string): string {
  let url: URL;
  try {
    url = new URL(origin);
  } catch {
    throw new Error(`not an origin: ${origin}`);
  }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') {
    throw new Error(`a label only opens http(s): ${url.protocol}`);
  }
  if (
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    (url.pathname !== '/' && url.pathname !== '')
  ) {
    throw new Error(`an origin carries no path, query, fragment or credentials: ${origin}`);
  }
  return url.origin;
}

/** The label's symbol, as the `<svg>` an `.astro` prints with `set:html`. */
export function equipmentQrSvg(origin: string, id: string, label: string): string {
  return qrSvg(equipmentLink(origin, id), { label });
}
