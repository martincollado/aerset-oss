// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE CAPTURE TIME AND THE GPS OF A DRONE PHOTO, read in the browser (2026-10-01).
 *
 * A JPEG or a DNG off a DJI card is read HERE, on the person's machine, and only
 * what the match needs leaves it: the moment, maybe the position, and later a
 * thumbnail. The original is never uploaded — the owner's rule.
 *
 * ## Why our own reader, and not a library
 *
 * What is needed is four tags out of a TIFF structure: `DateTimeOriginal`
 * (0x9003), `SubSecTimeOriginal` (0x9291), `OffsetTimeOriginal` (0x9011) and the
 * GPS block (0x8825), plus DJI's XMP (`drone-dji:GpsLatitude`, and its old
 * `GpsLongtitude` typo), plus — for a DNG — where its embedded JPEG preview sits.
 * That is ~200 lines. `exifr` (MIT) does it and much more at ~40 KB minified in
 * its smallest build; `exif-js` is unmaintained. Two hundred lines we test are
 * cheaper than a dependency we would have to audit for a feature that reads four
 * tags.
 *
 * ## What is read, and from where
 *
 * - **JPEG**: the markers up to the first scan; `APP1` «Exif» is a TIFF, and
 *   `APP1` «http://ns.adobe.com/xap/1.0/» is the XMP packet.
 * - **DNG**: the file IS a TIFF. Its IFD0 carries the XMP (0x02BC); the preview
 *   is the IFD (IFD0 or a SubIFD, 0x014A) whose compression is JPEG (6 or 7) and
 *   whose `NewSubfileType` says «reduced»: its strip is a whole JPEG.
 *
 * ## The clock has no zone, and that is not a bug here
 *
 * `DateTimeOriginal` is the camera's WALL clock; DJI sets it from the phone.
 * `OffsetTimeOriginal` is read when present and only reported: the match does
 * not need the zone, because it is calibrated against the record's own photo
 * marks (`match.ts`) and any constant offset — a zone included — falls out of
 * the median.
 *
 * Pure (a `Uint8Array` in, numbers out) and import-free, so `node --test` reads it.
 */

/** A naive wall-clock moment: milliseconds as if the camera's local time were UTC. */
export type WallMs = number;

export interface PhotoMeta {
  /** `DateTimeOriginal` (+ sub-seconds), as a naive wall clock, or `null`. */
  capturedMs: WallMs | null;
  /** `OffsetTimeOriginal` as written (`+02:00`), when present. Reported only. */
  offset: string | null;
  lat: number | null;
  lon: number | null;
  /** Where the position came from inside the file. */
  gpsFrom: 'exif' | 'xmp' | null;
  /** A DNG's embedded JPEG preview, as a byte range of the file. */
  preview: { offset: number; length: number } | null;
}

const EMPTY: PhotoMeta = {
  capturedMs: null,
  offset: null,
  lat: null,
  lon: null,
  gpsFrom: null,
  preview: null,
};

/** `2026:09:30 18:33:12` (+ `.345`) → naive milliseconds, or `null`. */
export function wallClock(stamp: string | null, subsec: string | null = null): WallMs | null {
  if (!stamp) return null;
  const m = /^(\d{4})[:-](\d{2})[:-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})/.exec(stamp.trim());
  if (!m) return null;
  const [y, mo, d, h, mi, s] = m.slice(1).map(Number);
  if (y < 1990 || mo < 1 || mo > 12 || d < 1 || d > 31 || h > 23 || mi > 59 || s > 60) return null;
  const digits = (subsec ?? '').trim().replace(/\D/g, '');
  const fraction = digits ? Number(`0.${digits}`) : 0;
  return Date.UTC(y, mo - 1, d, h, mi, s) + Math.round(fraction * 1000);
}

class Tiff {
  readonly little: boolean;
  readonly bytes: Uint8Array;
  /** Where the TIFF header starts inside `bytes` (an APP1 payload has it at 6). */
  readonly base: number;
  constructor(bytes: Uint8Array, base: number) {
    this.bytes = bytes;
    this.base = base;
    this.little = bytes[base] === 0x49;
  }
  u16(at: number): number {
    const p = this.base + at;
    if (p + 2 > this.bytes.length) return 0;
    return this.little
      ? this.bytes[p] | (this.bytes[p + 1] << 8)
      : (this.bytes[p] << 8) | this.bytes[p + 1];
  }
  u32(at: number): number {
    const p = this.base + at;
    if (p + 4 > this.bytes.length) return 0;
    const b = this.bytes;
    return this.little
      ? (b[p] | (b[p + 1] << 8) | (b[p + 2] << 16) | (b[p + 3] << 24)) >>> 0
      : ((b[p] << 24) | (b[p + 1] << 16) | (b[p + 2] << 8) | b[p + 3]) >>> 0;
  }
  /** The entries of the IFD at `at`: tag → [type, count, value-or-offset field]. */
  ifd(at: number): Map<number, { type: number; count: number; field: number }> {
    const out = new Map<number, { type: number; count: number; field: number }>();
    if (at <= 0 || this.base + at + 2 > this.bytes.length) return out;
    const n = this.u16(at);
    if (n > 512) return out;
    for (let i = 0; i < n; i++) {
      const e = at + 2 + i * 12;
      out.set(this.u16(e), { type: this.u16(e + 2), count: this.u32(e + 4), field: e + 8 });
    }
    return out;
  }
  nextIfd(at: number): number {
    return this.u32(at + 2 + this.u16(at) * 12);
  }
  /** The byte position of an entry's data (inline when it fits in four bytes). */
  dataAt(entry: { type: number; count: number; field: number }): number {
    const size = ({ 1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8 } as Record<number, number>)[
      entry.type
    ];
    return (size ?? 1) * entry.count <= 4 ? entry.field : this.u32(entry.field);
  }
  ascii(entry: { type: number; count: number; field: number } | undefined): string | null {
    if (!entry || (entry.type !== 2 && entry.type !== 7)) return null;
    const p = this.base + this.dataAt(entry);
    const end = Math.min(this.bytes.length, p + entry.count);
    let s = '';
    for (let i = p; i < end && this.bytes[i] !== 0; i++) s += String.fromCharCode(this.bytes[i]);
    return s || null;
  }
  num(entry: { type: number; count: number; field: number } | undefined): number | null {
    if (!entry) return null;
    if (entry.type === 3) return this.u16(this.dataAt(entry));
    if (entry.type === 4) return this.u32(this.dataAt(entry));
    return null;
  }
  rationals(entry: { type: number; count: number; field: number } | undefined): number[] {
    if (!entry || entry.type !== 5) return [];
    const p = this.dataAt(entry);
    const out: number[] = [];
    for (let i = 0; i < entry.count; i++) {
      const den = this.u32(p + i * 8 + 4);
      out.push(den ? this.u32(p + i * 8) / den : Number.NaN);
    }
    return out;
  }
  bytesOf(entry: { type: number; count: number; field: number } | undefined): Uint8Array | null {
    if (!entry) return null;
    const p = this.base + this.dataAt(entry);
    if (p + entry.count > this.bytes.length) return null;
    return this.bytes.subarray(p, p + entry.count);
  }
}

const TAG = {
  newSubfileType: 0x00fe,
  compression: 0x0103,
  stripOffsets: 0x0111,
  stripByteCounts: 0x0117,
  dateTime: 0x0132,
  subIfds: 0x014a,
  jpegFrom: 0x0201,
  jpegLength: 0x0202,
  xmp: 0x02bc,
  exifIfd: 0x8769,
  gpsIfd: 0x8825,
  dateTimeOriginal: 0x9003,
  offsetTimeOriginal: 0x9011,
  subSecTimeOriginal: 0x9291,
} as const;

function degrees(parts: number[], ref: string | null): number | null {
  if (parts.length < 3 || parts.some((p) => !Number.isFinite(p))) return null;
  const value = parts[0] + parts[1] / 60 + parts[2] / 3600;
  return ref === 'S' || ref === 'W' ? -value : value;
}

/** A coordinate pair that is a place: in range, and never the (0, 0) of no fix. */
function place(lat: number | null, lon: number | null): [number, number] | null {
  if (lat === null || lon === null || !Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180 || (lat === 0 && lon === 0)) return null;
  return [lat, lon];
}

/** DJI's XMP position, attribute or element form, with the old `Longtitude` typo. */
export function xmpPosition(xmp: string): [number, number] | null {
  const read = (names: string[]) => {
    for (const name of names) {
      const m =
        new RegExp(`drone-dji:${name}="\\s*([-+]?[\\d.]+)`).exec(xmp) ??
        new RegExp(`<drone-dji:${name}>\\s*([-+]?[\\d.]+)`).exec(xmp);
      if (m) return Number(m[1]);
    }
    return null;
  };
  return place(
    read(['GpsLatitude', 'Latitude']),
    read(['GpsLongitude', 'GpsLongtitude', 'Longitude']),
  );
}

function readTiff(tiff: Tiff, meta: PhotoMeta, xmpFallback: string | null): PhotoMeta {
  if (tiff.u16(2) !== 42) return meta;
  const first = tiff.u32(4);
  const ifd0 = tiff.ifd(first);
  const exifAt = tiff.num(ifd0.get(TAG.exifIfd));
  const exif = exifAt ? tiff.ifd(exifAt) : new Map();
  const stamp =
    tiff.ascii(exif.get(TAG.dateTimeOriginal)) ?? tiff.ascii(ifd0.get(TAG.dateTime)) ?? null;
  const out: PhotoMeta = {
    ...meta,
    capturedMs: wallClock(stamp, tiff.ascii(exif.get(TAG.subSecTimeOriginal))),
    offset: tiff.ascii(exif.get(TAG.offsetTimeOriginal)),
  };

  const gpsAt = tiff.num(ifd0.get(TAG.gpsIfd));
  if (gpsAt) {
    const gps = tiff.ifd(gpsAt);
    const found = place(
      degrees(tiff.rationals(gps.get(2)), tiff.ascii(gps.get(1))),
      degrees(tiff.rationals(gps.get(4)), tiff.ascii(gps.get(3))),
    );
    if (found) {
      out.lat = found[0];
      out.lon = found[1];
      out.gpsFrom = 'exif';
    }
  }

  const xmpBytes = tiff.bytesOf(ifd0.get(TAG.xmp));
  const xmp = xmpBytes ? new TextDecoder().decode(xmpBytes) : xmpFallback;
  if (out.gpsFrom === null && xmp) {
    const found = xmpPosition(xmp);
    if (found) {
      out.lat = found[0];
      out.lon = found[1];
      out.gpsFrom = 'xmp';
    }
  }

  // The DNG preview: the largest JPEG among IFD0, its chain and its SubIFDs.
  const candidates = [first];
  for (let at = tiff.nextIfd(first), hops = 0; at && hops < 4; at = tiff.nextIfd(at), hops++) {
    candidates.push(at);
  }
  const sub = ifd0.get(TAG.subIfds);
  if (sub) {
    const p = tiff.dataAt(sub);
    for (let i = 0; i < Math.min(sub.count, 8); i++) {
      candidates.push(tiff.u32(p + i * 4));
    }
  }
  let best: { offset: number; length: number } | null = null;
  for (const at of candidates) {
    const ifd = tiff.ifd(at);
    const compression = tiff.num(ifd.get(TAG.compression));
    let offset = tiff.num(ifd.get(TAG.jpegFrom));
    let length = tiff.num(ifd.get(TAG.jpegLength));
    if ((offset === null || length === null) && (compression === 6 || compression === 7)) {
      const strips = ifd.get(TAG.stripOffsets);
      const counts = ifd.get(TAG.stripByteCounts);
      if (strips && counts && strips.count === 1) {
        offset = tiff.num(strips);
        length = tiff.num(counts);
      }
    }
    if (offset && length && (!best || length > best.length)) best = { offset, length };
  }
  out.preview = best ? { offset: best.offset + tiff.base, length: best.length } : null;
  return out;
}

/** Is this the start of a TIFF (and so possibly a DNG)? */
export function isTiff(head: Uint8Array): boolean {
  return (
    (head[0] === 0x49 && head[1] === 0x49 && head[2] === 0x2a && head[3] === 0) ||
    (head[0] === 0x4d && head[1] === 0x4d && head[2] === 0 && head[3] === 0x2a)
  );
}

/**
 * The metadata of a photo, from the first bytes of its file.
 *
 * `head` must hold the JPEG's markers up to the first scan (the EXIF and XMP of
 * a DJI JPEG fit in the first 128 KB) or a DNG's IFDs (the first 1 MB). Anything
 * that does not parse is `EMPTY` — a file we cannot date is told so on screen,
 * never guessed.
 */
export function readPhotoMeta(head: Uint8Array): PhotoMeta {
  if (isTiff(head)) return readTiff(new Tiff(head, 0), { ...EMPTY }, null);
  if (head[0] !== 0xff || head[1] !== 0xd8) return { ...EMPTY };
  let at = 2;
  let tiff: Tiff | null = null;
  let xmp: string | null = null;
  const ascii = (from: number, n: number) =>
    String.fromCharCode(...head.subarray(from, Math.min(head.length, from + n)));
  while (at + 4 <= head.length) {
    if (head[at] !== 0xff) break;
    const marker = head[at + 1];
    if (marker === 0xd8 || (marker >= 0xd0 && marker <= 0xd7) || marker === 0x01) {
      at += 2;
      continue;
    }
    if (marker === 0xda || marker === 0xd9) break;
    const length = (head[at + 2] << 8) | head[at + 3];
    const payload = at + 4;
    if (marker === 0xe1) {
      if (ascii(payload, 6) === 'Exif\0\0') {
        tiff = new Tiff(head.subarray(0, Math.min(head.length, payload + length - 2)), payload + 6);
      } else if (ascii(payload, 29) === 'http://ns.adobe.com/xap/1.0/\0') {
        xmp = new TextDecoder().decode(head.subarray(payload + 29, payload + length - 2));
      }
    }
    at += 2 + length;
  }
  if (tiff) return readTiff(tiff, { ...EMPTY }, xmp);
  const found = xmp ? xmpPosition(xmp) : null;
  return found ? { ...EMPTY, lat: found[0], lon: found[1], gpsFrom: 'xmp' } : { ...EMPTY };
}
