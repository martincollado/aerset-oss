// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * «Rodando» (#371): what a scanned label means for the shoot's checklist. The
 * decision is shared with the phone in `packages/live-core/scan.ts`.
 */
export {
  CODE_ALPHABET,
  CODE_LENGTH,
  kitLinesOf,
  lineFor,
  normalizeCode,
  readScan,
  SAME_SCAN_WINDOW_MS,
  type ScanLine,
  type ScannedRef,
  type ScanOutcome,
  SHORT_PATH,
  scanGate,
  scanOutcome,
} from '../../../../packages/live-core/scan.ts';
