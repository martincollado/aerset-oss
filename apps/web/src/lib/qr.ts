// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * A QR code, drawn on the server, with no dependency at all.
 *
 * ## Why this exists (issue #261)
 *
 * «Enlazar la app» has to move a credential from a laptop to a phone, and the
 * two are different devices: the link is on one screen and the camera is on the
 * other. A QR is the only path that does not go through somebody typing a
 * 47-character token.
 *
 * A library was the obvious alternative and it is one this web does not take:
 * `apps/web` avoids dependencies on purpose (`packages/numbers` has no imports
 * at all, `apps/web/src/lib/i18n` is an object lookup and not an i18n runtime),
 * and every dependency added here is one more thing `minimumReleaseAge` and
 * Dependabot have to watch for a feature that is three hundred lines of
 * arithmetic.
 *
 * ## What it does and, above all, what it deliberately does NOT
 *
 * Byte mode, **error correction level L or M** (M since #371: a label stuck on a
 * drone gets scuffed, and M recovers 15 % of the symbol where L recovers 7 %),
 * **versions 1 to 6**, and it REFUSES
 * anything longer instead of silently producing something unscannable. The
 * ceiling is not laziness, it is where a real frontier sits: from version 7 the
 * symbol carries an extra 18-bit version block with its own BCH code, i.e. a
 * second table and a second code path for capacity nobody here needs. The
 * payload this exists for is
 *
 *     aerset://link?token=aex_<43>&id=<uuid>   →  107 bytes
 *
 * and version 6-L holds 134. The margin is a third of the symbol, and the
 * refusal above it is what turns «somebody made the payload longer» into an
 * error at build time rather than a code that half the phones cannot read.
 *
 * ## How it is known to be right
 *
 * `qr.test.ts` checks the two ends: the structural invariants (the three finder
 * patterns, the timing lines, the dark module, the size per version) and, more
 * to the point, **the modules of a real symbol against the `qrcode` package**,
 * whose output was captured once into that file rather than left as a
 * dependency. A hand-rolled encoder that nobody crossed against a reference
 * implementation is a nice-looking square.
 */

/** The two error correction levels this encoder speaks. */
export type QrLevel = 'L' | 'M';

/**
 * Per level: its two format bits, the data codewords and the number of blocks, by
 * version (1-based, index 0 unused). From ISO/IEC 18004 table 9; at these versions
 * every block of a level has the same size, which is what `finalCodewords` assumes.
 */
const LEVELS: Record<QrLevel, { bits: number; data: number[]; blocks: number[] }> = {
  L: { bits: 0b01, data: [0, 19, 34, 55, 80, 108, 136], blocks: [0, 1, 1, 1, 1, 1, 2] },
  M: { bits: 0b00, data: [0, 16, 28, 44, 64, 86, 108], blocks: [0, 1, 1, 1, 2, 2, 4] },
};

/** Total codewords of the symbol, by version — the same for every level. */
const TOTAL_CODEWORDS = [0, 26, 44, 70, 100, 134, 172];

/** Centres of the alignment patterns, by version. Version 1 carries none. */
const ALIGNMENT: number[][] = [[], [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34]];

export const MAX_VERSION = 6;

export type QrMatrix = {
  version: number;
  size: number;
  /** `true` is a dark module. Row-major, `size × size`. */
  modules: boolean[][];
};

export class PayloadTooLong extends Error {
  constructor(length: number, level: QrLevel = 'L') {
    super(
      `El QR de este proyecto llega a la versión ${MAX_VERSION} (${capacityOf(MAX_VERSION, level)} bytes en nivel ${level}) y se le han pedido ${length}.`,
    );
    this.name = 'PayloadTooLong';
  }
}

/** How many payload BYTES fit a version at a level: 4 bits of mode + 8 of length. */
export function capacityOf(version: number, level: QrLevel = 'L'): number {
  return Math.floor(((LEVELS[level].data[version] as number) * 8 - 12) / 8);
}

// ── Galois field GF(256), the arithmetic Reed-Solomon runs on ────────────────

const EXP = new Uint8Array(512);
const LOG = new Uint8Array(256);
{
  let x = 1;
  for (let i = 0; i < 255; i += 1) {
    EXP[i] = x;
    LOG[x] = i;
    x <<= 1;
    // The field's primitive polynomial, 0x11d. Everything else here is ordinary
    // polynomial arithmetic; this constant is what makes it a FIELD.
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i += 1) EXP[i] = EXP[i - 255] as number;
}

function multiply(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  return EXP[((LOG[a] as number) + (LOG[b] as number)) % 255] as number;
}

/** The generator polynomial for `degree` error-correction codewords. */
function generator(degree: number): number[] {
  let poly = [1];
  for (let i = 0; i < degree; i += 1) {
    const next = new Array<number>(poly.length + 1).fill(0);
    for (let j = 0; j < poly.length; j += 1) {
      next[j] = (next[j] as number) ^ multiply(poly[j] as number, 1);
      next[j + 1] = (next[j + 1] as number) ^ multiply(poly[j] as number, EXP[i] as number);
    }
    poly = next;
  }
  return poly;
}

function errorCodewords(data: number[], count: number): number[] {
  const poly = generator(count);
  const remainder = new Array<number>(count).fill(0);
  for (const byte of data) {
    const factor = byte ^ (remainder.shift() as number);
    remainder.push(0);
    for (let i = 0; i < count; i += 1) {
      remainder[i] = (remainder[i] as number) ^ multiply(poly[i + 1] as number, factor);
    }
  }
  return remainder;
}

// ── The data stream ──────────────────────────────────────────────────────────

function smallestVersion(length: number, level: QrLevel): number {
  for (let version = 1; version <= MAX_VERSION; version += 1) {
    // 4 bits of mode + 8 of length + the payload, in codewords.
    if (Math.ceil((4 + 8 + length * 8) / 8) <= (LEVELS[level].data[version] as number)) {
      return version;
    }
  }
  throw new PayloadTooLong(length, level);
}

/**
 * The version a text needs at a level, and its side in modules, WITHOUT drawing it —
 * what the label sheet sizes a label from (`label-size.ts`).
 */
export function qrVersionOf(text: string, level: QrLevel = 'L'): { version: number; size: number } {
  const version = smallestVersion(new TextEncoder().encode(text).length, level);
  return { version, size: 17 + version * 4 };
}

function dataCodewords(bytes: number[], version: number, level: QrLevel): number[] {
  const dataByVersion = LEVELS[level].data;
  const bits: number[] = [];
  const push = (value: number, width: number) => {
    for (let i = width - 1; i >= 0; i -= 1) bits.push((value >> i) & 1);
  };

  push(0b0100, 4); // byte mode
  push(bytes.length, 8); // the count is 8 bits up to version 9
  for (const byte of bytes) push(byte, 8);

  const capacity = (dataByVersion[version] as number) * 8;
  push(0, Math.min(4, capacity - bits.length)); // terminator
  while (bits.length % 8 !== 0) bits.push(0);

  const codewords: number[] = [];
  for (let i = 0; i < bits.length; i += 8) {
    let byte = 0;
    for (let j = 0; j < 8; j += 1) byte = (byte << 1) | (bits[i + j] as number);
    codewords.push(byte);
  }
  // The two pad bytes the standard names, alternating until the block is full.
  const padding = [0xec, 0x11];
  while (codewords.length < (dataByVersion[version] as number)) {
    codewords.push(padding[(codewords.length - Math.ceil(bits.length / 8)) % 2] as number);
  }
  return codewords;
}

/** Data and error codewords, split into blocks and interleaved as the spec asks. */
function finalCodewords(bytes: number[], version: number, level: QrLevel): number[] {
  const dataByVersion = LEVELS[level].data;
  const blocks = LEVELS[level].blocks[version] as number;
  const data = dataCodewords(bytes, version, level);
  const ecPerBlock =
    ((TOTAL_CODEWORDS[version] as number) - (dataByVersion[version] as number)) / blocks;

  const perBlock = Math.floor(data.length / blocks);
  const dataBlocks: number[][] = [];
  const ecBlocks: number[][] = [];
  for (let i = 0; i < blocks; i += 1) {
    const block = data.slice(i * perBlock, (i + 1) * perBlock);
    dataBlocks.push(block);
    ecBlocks.push(errorCodewords(block, ecPerBlock));
  }

  const out: number[] = [];
  for (let i = 0; i < perBlock; i += 1)
    for (const block of dataBlocks) out.push(block[i] as number);
  for (let i = 0; i < ecPerBlock; i += 1)
    for (const block of ecBlocks) out.push(block[i] as number);
  return out;
}

// ── The symbol ───────────────────────────────────────────────────────────────

type Grid = { modules: (boolean | null)[][]; reserved: boolean[][]; size: number };

function emptyGrid(size: number): Grid {
  return {
    size,
    modules: Array.from({ length: size }, () => new Array<boolean | null>(size).fill(null)),
    reserved: Array.from({ length: size }, () => new Array<boolean>(size).fill(false)),
  };
}

function place(grid: Grid, row: number, column: number, dark: boolean): void {
  (grid.modules[row] as (boolean | null)[])[column] = dark;
  (grid.reserved[row] as boolean[])[column] = true;
}

function drawFinder(grid: Grid, row: number, column: number): void {
  for (let r = -1; r <= 7; r += 1) {
    for (let c = -1; c <= 7; c += 1) {
      const y = row + r;
      const x = column + c;
      if (y < 0 || y >= grid.size || x < 0 || x >= grid.size) continue;
      const inRing =
        (r >= 0 && r <= 6 && (c === 0 || c === 6)) || (c >= 0 && c <= 6 && (r === 0 || r === 6));
      const inCore = r >= 2 && r <= 4 && c >= 2 && c <= 4;
      place(grid, y, x, inRing || inCore);
    }
  }
}

function drawFunctionPatterns(grid: Grid, version: number): void {
  drawFinder(grid, 0, 0);
  drawFinder(grid, 0, grid.size - 7);
  drawFinder(grid, grid.size - 7, 0);

  for (let i = 8; i < grid.size - 8; i += 1) {
    place(grid, 6, i, i % 2 === 0);
    place(grid, i, 6, i % 2 === 0);
  }

  const centres = ALIGNMENT[version] as number[];
  for (const row of centres) {
    for (const column of centres) {
      // Not over a finder: the three corners are already spoken for.
      const nearFinder =
        (row <= 8 && column <= 8) ||
        (row <= 8 && column >= grid.size - 9) ||
        (row >= grid.size - 9 && column <= 8);
      if (nearFinder) continue;
      for (let r = -2; r <= 2; r += 1) {
        for (let c = -2; c <= 2; c += 1) {
          place(grid, row + r, column + c, Math.max(Math.abs(r), Math.abs(c)) !== 1);
        }
      }
    }
  }

  // The dark module, which is always there and is not part of the format bits.
  place(grid, grid.size - 8, 8, true);

  // The two format areas, reserved so the data walk skips them.
  for (let i = 0; i < 9; i += 1) {
    if (!(grid.reserved[8] as boolean[])[i]) place(grid, 8, i, false);
    if (!(grid.reserved[i] as boolean[])[8]) place(grid, i, 8, false);
  }
  for (let i = 0; i < 8; i += 1) {
    if (!(grid.reserved[8] as boolean[])[grid.size - 1 - i])
      place(grid, 8, grid.size - 1 - i, false);
    if (!(grid.reserved[grid.size - 1 - i] as boolean[])[8])
      place(grid, grid.size - 1 - i, 8, false);
  }
}

function placeData(grid: Grid, codewords: number[]): void {
  let bit = 0;
  let upward = true;
  for (let right = grid.size - 1; right > 0; right -= 2) {
    // Column 6 is the vertical timing line; the walk steps over it.
    if (right === 6) right = 5;
    for (let step = 0; step < grid.size; step += 1) {
      const row = upward ? grid.size - 1 - step : step;
      for (const column of [right, right - 1]) {
        if ((grid.reserved[row] as boolean[])[column]) continue;
        const byte = codewords[bit >> 3];
        const dark = byte === undefined ? false : ((byte >> (7 - (bit & 7))) & 1) === 1;
        (grid.modules[row] as (boolean | null)[])[column] = dark;
        bit += 1;
      }
    }
    upward = !upward;
  }
}

function maskAt(mask: number, row: number, column: number): boolean {
  switch (mask) {
    case 0:
      return (row + column) % 2 === 0;
    case 1:
      return row % 2 === 0;
    case 2:
      return column % 3 === 0;
    case 3:
      return (row + column) % 3 === 0;
    case 4:
      return (Math.floor(row / 2) + Math.floor(column / 3)) % 2 === 0;
    case 5:
      return ((row * column) % 2) + ((row * column) % 3) === 0;
    case 6:
      return (((row * column) % 2) + ((row * column) % 3)) % 2 === 0;
    default:
      return (((row + column) % 2) + ((row * column) % 3)) % 2 === 0;
  }
}

/** The 15-bit format string: level, mask, BCH remainder and the fixed XOR. */
function formatBits(mask: number, level: QrLevel): number {
  const value = (LEVELS[level].bits << 3) | mask;
  let remainder = value << 10;
  for (let i = 4; i >= 0; i -= 1) {
    if (remainder & (1 << (i + 10))) remainder ^= 0x537 << i;
  }
  return ((value << 10) | remainder) ^ 0x5412;
}

/**
 * The fifteen format modules, in their two copies.
 *
 * **The first copy runs DOWN column 8 and then LEFT along row 8**, and not the
 * other way round. Getting that backwards produces a symbol whose data area is
 * byte-for-byte correct and which no reader will open, because the format block
 * is what says the mask — it is the one mistake here that cannot be seen by
 * looking at the picture, and it is what the cross-check against a reference
 * implementation in `qr.test.ts` caught.
 */
function writeFormat(modules: boolean[][], size: number, mask: number, level: QrLevel): void {
  const bits = formatBits(mask, level);
  const bit = (i: number) => ((bits >> i) & 1) === 1;
  const set = (row: number, column: number, dark: boolean) => {
    (modules[row] as boolean[])[column] = dark;
  };

  for (let i = 0; i <= 5; i += 1) set(i, 8, bit(i));
  set(7, 8, bit(6));
  set(8, 8, bit(7));
  set(8, 7, bit(8));
  for (let i = 9; i <= 14; i += 1) set(8, 14 - i, bit(i));

  for (let i = 0; i <= 7; i += 1) set(8, size - 1 - i, bit(i));
  for (let i = 8; i <= 14; i += 1) set(size - 15 + i, 8, bit(i));
}

/** The four penalty rules of the standard, added up. Lower is better. */
function penalty(modules: boolean[][], size: number): number {
  let score = 0;

  const line = (get: (a: number, b: number) => boolean) => {
    for (let a = 0; a < size; a += 1) {
      let run = 1;
      for (let b = 1; b < size; b += 1) {
        if (get(a, b) === get(a, b - 1)) {
          run += 1;
          if (run === 5) score += 3;
          else if (run > 5) score += 1;
        } else run = 1;
      }
    }
  };
  line((row, column) => (modules[row] as boolean[])[column] as boolean);
  line((column, row) => (modules[row] as boolean[])[column] as boolean);

  for (let row = 0; row < size - 1; row += 1) {
    for (let column = 0; column < size - 1; column += 1) {
      const first = (modules[row] as boolean[])[column];
      if (
        first === (modules[row] as boolean[])[column + 1] &&
        first === (modules[row + 1] as boolean[])[column] &&
        first === (modules[row + 1] as boolean[])[column + 1]
      ) {
        score += 3;
      }
    }
  }

  const pattern = [true, false, true, true, true, false, true, false, false, false, false];
  const reversed = [...pattern].reverse();
  const matches = (values: boolean[], at: number, wanted: boolean[]) =>
    wanted.every((want, i) => values[at + i] === want);
  for (let a = 0; a < size; a += 1) {
    const row: boolean[] = [];
    const column: boolean[] = [];
    for (let b = 0; b < size; b += 1) {
      row.push((modules[a] as boolean[])[b] as boolean);
      column.push((modules[b] as boolean[])[a] as boolean);
    }
    for (let at = 0; at + 11 <= size; at += 1) {
      if (matches(row, at, pattern) || matches(row, at, reversed)) score += 40;
      if (matches(column, at, pattern) || matches(column, at, reversed)) score += 40;
    }
  }

  let dark = 0;
  for (let row = 0; row < size; row += 1) {
    for (let column = 0; column < size; column += 1)
      if ((modules[row] as boolean[])[column]) dark += 1;
  }
  score += Math.floor(Math.abs((dark * 100) / (size * size) - 50) / 5) * 10;
  return score;
}

/** The encoded symbol: the mask with the lowest penalty, as the standard asks. */
export function encodeQr(text: string, level: QrLevel = 'L'): QrMatrix {
  const bytes = [...new TextEncoder().encode(text)];
  const version = smallestVersion(bytes.length, level);
  const size = 17 + version * 4;
  const codewords = finalCodewords(bytes, version, level);

  const grid = emptyGrid(size);
  drawFunctionPatterns(grid, version);
  placeData(grid, codewords);

  let best: boolean[][] | null = null;
  let bestScore = Number.POSITIVE_INFINITY;
  for (let mask = 0; mask < 8; mask += 1) {
    const candidate = grid.modules.map((row, r) =>
      row.map((value, c) => {
        const dark = value === true;
        return (grid.reserved[r] as boolean[])[c] ? dark : dark !== maskAt(mask, r, c);
      }),
    );
    writeFormat(candidate, size, mask, level);
    const score = penalty(candidate, size);
    if (score < bestScore) {
      bestScore = score;
      best = candidate;
    }
  }

  return { version, size, modules: best as boolean[][] };
}

/**
 * The symbol as an `<svg>`, ready to be printed in an `.astro`.
 *
 * A single `<path>` and not one rectangle per module: a version 6 symbol is 41 ×
 * 41, and 1 681 elements is a page the browser has to lay out. `currentColor` so
 * the code follows the theme without this function knowing anything about it,
 * and the four-module quiet zone the standard asks for, which is what most
 * hand-made QRs forget and what makes them fail to scan on a busy background.
 */
export function qrSvg(
  text: string,
  { label, level = 'L' }: { label: string; level?: QrLevel },
): string {
  const { size, modules } = encodeQr(text, level);
  const quiet = 4;
  const side = size + quiet * 2;

  let path = '';
  for (let row = 0; row < size; row += 1) {
    for (let column = 0; column < size; column += 1) {
      if ((modules[row] as boolean[])[column]) path += `M${column + quiet} ${row + quiet}h1v1h-1z`;
    }
  }

  return (
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${side} ${side}" ` +
    `role="img" aria-label="${label.replace(/"/g, '&quot;')}" shape-rendering="crispEdges">` +
    `<rect width="${side}" height="${side}" fill="#ffffff"/>` +
    `<path d="${path}" fill="#000000"/>` +
    `</svg>`
  );
}
