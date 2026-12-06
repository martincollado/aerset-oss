// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#371): what a scanned label MEANS for the shoot's checklist — the same
 * decision on the phone and in the browser.
 *
 * A label's QR carries `<origin>/q/<code>` (or, on a label printed before #371, the
 * long `<origin>/studio/equipo?pieza=<id>`). The camera hands over that TEXT; this
 * file reads it, finds the KIT line of the shoot that names that piece (one per
 * assigned piece, `aerset_domain/kit_checklist.py`) and says what to do:
 *
 * - `tick` — the line is there and unticked: mark it, as a normal checklist event
 *   with its own `occurred_at` (queued in the offline package like any tap);
 * - `already` — it is already ticked: say so, write nothing;
 * - `not_assigned` — a code of OURS that no line of this shoot names: say so, offer
 *   nothing that writes (assigning kit is the shoot's page, not a scan);
 * - `unreadable` — not one of our labels (a menu, a Wi-Fi code): say so.
 *
 * It resolves from the CHECKLIST the device already holds (each kit line carries its
 * piece's code), so it works with no signal. It never decides more than «the piece
 * is here»: no line it ticks is an ENGINE line (kit lines are operational by
 * construction, and only lines that name a piece are looked at), and nothing it says
 * is «ready to fly» (#223 — the words live in each client's catalogue).
 *
 * Pure, no imports: the alphabet and the folding are the server's
 * (`aerset_domain/equipment_code.py`), and `fixtures/equipment_codes.json` is run by
 * both test suites so the two cannot disagree about a code.
 */

/** Crockford's base32 — no I, L, O or U. */
export const CODE_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
export const CODE_LENGTH = 7;
/** The path a label opens: `<origin>/q/<code>`. */
export const SHORT_PATH = '/q/';

const CODE = new RegExp(`^[${CODE_ALPHABET}]{${CODE_LENGTH}}$`);
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** A code as it is stored, from what somebody typed or scanned, or `null`. */
export function normalizeCode(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const folded = raw
    .replace(/[\s-]+/g, '')
    .toUpperCase()
    .replace(/[IL]/g, '1')
    .replace(/O/g, '0');
  return CODE.test(folded) ? folded : null;
}

export type ScannedRef = { kind: 'code'; code: string } | { kind: 'id'; id: string };

/**
 * Which piece a scanned TEXT names, or `null` when it is not one of our labels.
 *
 * Any origin is accepted on purpose: a label printed from staging still names a piece
 * by its code, and the code is looked up in THIS shoot's lines, never trusted. The
 * scheme and host of a URL are case-insensitive, so `/Q/` reads like `/q/`.
 */
export function readScan(text: string | null | undefined): ScannedRef | null {
  const raw = (text ?? '').trim();
  if (!raw) return null;
  if (/^https?:\/\//i.test(raw)) {
    let url: URL;
    try {
      url = new URL(raw);
    } catch {
      return null;
    }
    const path = url.pathname.replace(/\/+$/, '');
    const short = /^(?:\/studio)?\/q\/([^/]+)$/i.exec(path);
    if (short) {
      const code = normalizeCode(decodeURIComponent(short[1] as string));
      return code ? { kind: 'code', code } : null;
    }
    if (/^\/studio\/equipo$/i.test(path)) {
      const id = url.searchParams.get('pieza') ?? '';
      return UUID.test(id) ? { kind: 'id', id: id.toLowerCase() } : null;
    }
    return null;
  }
  const code = normalizeCode(raw);
  return code ? { kind: 'code', code } : null;
}

/** What a scan needs to know of a checklist line. */
export interface ScanLine {
  id: string;
  state: 'TODO' | 'DONE' | 'N_A';
  label: string;
  equipment_id?: string | null;
  equipment_code?: string | null;
}

export type ScanOutcome<L extends ScanLine = ScanLine> =
  | { kind: 'tick'; line: L }
  | { kind: 'already'; line: L }
  | { kind: 'not_assigned'; ref: ScannedRef }
  | { kind: 'unreadable' };

/** The kit line a reference names, among the lines the device holds. */
export function lineFor<L extends ScanLine>(lines: readonly L[], ref: ScannedRef): L | null {
  for (const line of lines) {
    if (ref.kind === 'code' && line.equipment_code && line.equipment_code === ref.code) {
      return line;
    }
    if (ref.kind === 'id' && line.equipment_id && line.equipment_id.toLowerCase() === ref.id) {
      return line;
    }
  }
  return null;
}

/** What a scanned text means for this shoot's lines. */
export function scanOutcome<L extends ScanLine>(
  lines: readonly L[],
  text: string | null | undefined,
): ScanOutcome<L> {
  const ref = readScan(text);
  if (!ref) return { kind: 'unreadable' };
  const line = lineFor(lines, ref);
  if (!line) return { kind: 'not_assigned', ref };
  // `N_A` said «does not apply»; a scan proves it is HERE, so it becomes DONE.
  return line.state === 'DONE' ? { kind: 'already', line } : { kind: 'tick', line };
}

/** The kit lines among a checklist's phases (lines that name a piece). */
export function kitLinesOf<L extends ScanLine>(phases: readonly { items: readonly L[] }[]): L[] {
  return phases.flatMap((p) => p.items.filter((i) => Boolean(i.equipment_code || i.equipment_id)));
}

/**
 * The same text twice within this window is the camera seeing the same label again,
 * not a second scan: a viewfinder fires on every frame the code is in view.
 */
export const SAME_SCAN_WINDOW_MS = 2500;

/** A gate that lets one scan of a text through per window. */
export function scanGate(windowMs = SAME_SCAN_WINDOW_MS): (text: string, now: number) => boolean {
  let last: { text: string; at: number } | null = null;
  return (text, now) => {
    if (last && last.text === text && now - last.at < windowMs) return false;
    last = { text, at: now };
    return true;
  };
}
