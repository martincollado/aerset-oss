// SPDX-License-Identifier: AGPL-3.0-or-later
import { strict as assert } from 'node:assert';
import { describe, test } from 'node:test';
import { readPhotoMeta, wallClock, xmpPosition } from './exif.ts';
import { readVideoMeta } from './mp4.ts';

/**
 * The card readers against SYNTHETIC files built here, byte by byte.
 *
 * No photo of the owner's is in this repository and none is needed: what is
 * pinned is the STRUCTURE the readers walk — a JPEG's APP1 «Exif» TIFF with its
 * Exif and GPS IFDs, its XMP packet, a DNG's IFD0 with a JPEG preview strip, an
 * MP4 whose `moov` sits after a large `mdat` (DJI writes it at the end), and the
 * 64-bit `mvhd` of version 1. Each builder is a few lines and says what it lays
 * down, so a reader that drifts from the format fails on a named field.
 */

// --- A tiny TIFF writer (little endian) ----------------------------------------

type Entry = { tag: number; type: number; count: number; data: number[] | Uint8Array };

function tiff(
  ifds: Entry[][],
  links: { from: number; tag: number; to: number }[] = [],
): Uint8Array {
  // Layout: header (8) | each IFD with its out-of-line data right after it.
  const out: number[] = [0x49, 0x49, 42, 0, 8, 0, 0, 0];
  const at: number[] = [];
  const patches: { pos: number; ifd: number }[] = [];
  const u16 = (v: number) => [v & 0xff, (v >> 8) & 0xff];
  const u32 = (v: number) => [v & 0xff, (v >> 8) & 0xff, (v >> 16) & 0xff, (v >>> 24) & 0xff];
  ifds.forEach((entries, i) => {
    at[i] = out.length;
    const sorted = [...entries].sort((a, b) => a.tag - b.tag);
    out.push(...u16(sorted.length));
    const dataStart = out.length + sorted.length * 12 + 4;
    const extra: number[] = [];
    for (const e of sorted) {
      out.push(...u16(e.tag), ...u16(e.type), ...u32(e.count));
      const bytes = Array.from(e.data);
      const link = links.find((l) => l.from === i && l.tag === e.tag);
      if (link) {
        patches.push({ pos: out.length, ifd: link.to });
        out.push(0, 0, 0, 0);
      } else if (bytes.length <= 4) {
        out.push(...bytes, ...new Array(4 - bytes.length).fill(0));
      } else {
        out.push(...u32(dataStart + extra.length));
        extra.push(...bytes);
        if (extra.length % 2) extra.push(0);
      }
    }
    out.push(0, 0, 0, 0);
    out.push(...extra);
  });
  for (const p of patches) out.splice(p.pos, 4, ...u32(at[p.ifd]));
  return Uint8Array.from(out);
}

const ascii = (s: string) => [...s].map((c) => c.charCodeAt(0)).concat(0);
const rational = (...pairs: [number, number][]) =>
  pairs.flatMap(([n, d]) => [
    n & 0xff,
    (n >> 8) & 0xff,
    (n >> 16) & 0xff,
    (n >>> 24) & 0xff,
    d & 0xff,
    (d >> 8) & 0xff,
    (d >> 16) & 0xff,
    (d >>> 24) & 0xff,
  ]);
const long = (v: number) => [v & 0xff, (v >> 8) & 0xff, (v >> 16) & 0xff, (v >>> 24) & 0xff];

/** A DJI-shaped EXIF: IFD0 → Exif IFD (time) and GPS IFD (43°27'30" N, 3°48'36" W). */
function djiExif(): Uint8Array {
  return tiff(
    [
      [
        { tag: 0x8769, type: 4, count: 1, data: [0, 0, 0, 0] },
        { tag: 0x8825, type: 4, count: 1, data: [0, 0, 0, 0] },
      ],
      [
        { tag: 0x9003, type: 2, count: 20, data: ascii('2026:09:30 18:33:12') },
        { tag: 0x9011, type: 2, count: 7, data: ascii('+02:00') },
        { tag: 0x9291, type: 2, count: 4, data: ascii('345') },
      ],
      [
        { tag: 1, type: 2, count: 2, data: ascii('N') },
        { tag: 2, type: 5, count: 3, data: rational([43, 1], [27, 1], [3000, 100]) },
        { tag: 3, type: 2, count: 2, data: ascii('W') },
        { tag: 4, type: 5, count: 3, data: rational([3, 1], [48, 1], [36, 1]) },
      ],
    ],
    [
      { from: 0, tag: 0x8769, to: 1 },
      { from: 0, tag: 0x8825, to: 2 },
    ],
  );
}

function segment(marker: number, payload: Uint8Array): number[] {
  const len = payload.length + 2;
  return [0xff, marker, (len >> 8) & 0xff, len & 0xff, ...payload];
}

function jpeg(...segments: number[][]): Uint8Array {
  // SOI, the segments, a start of scan and two bytes of «image».
  return Uint8Array.from([
    0xff,
    0xd8,
    ...segments.flat(),
    0xff,
    0xda,
    0,
    2,
    0xaa,
    0xbb,
    0xff,
    0xd9,
  ]);
}

const enc = new TextEncoder();
const XMP_HEADER = enc.encode('http://ns.adobe.com/xap/1.0/\0');

function xmpSegment(body: string): number[] {
  return segment(0xe1, Uint8Array.from([...XMP_HEADER, ...enc.encode(body)]));
}

describe('readPhotoMeta · JPEG', () => {
  test('DateTimeOriginal with its sub-seconds, the zone reported, and the EXIF GPS', () => {
    const exif = Uint8Array.from([...enc.encode('Exif\0\0'), ...djiExif()]);
    const meta = readPhotoMeta(jpeg(segment(0xe1, exif)));
    assert.equal(meta.capturedMs, Date.UTC(2026, 8, 30, 18, 33, 12, 345));
    assert.equal(meta.offset, '+02:00');
    assert.equal(meta.gpsFrom, 'exif');
    assert.ok(Math.abs((meta.lat ?? 0) - (43 + 27 / 60 + 30 / 3600)) < 1e-9);
    assert.ok(Math.abs((meta.lon ?? 0) + (3 + 48 / 60 + 36 / 3600)) < 1e-9);
    assert.equal(meta.preview, null);
  });

  test('DJI’s XMP gives the position when the EXIF has no GPS block', () => {
    const noGps = tiff(
      [
        [{ tag: 0x8769, type: 4, count: 1, data: [0, 0, 0, 0] }],
        [{ tag: 0x9003, type: 2, count: 20, data: ascii('2026:09:30 18:33:12') }],
      ],
      [{ from: 0, tag: 0x8769, to: 1 }],
    );
    const meta = readPhotoMeta(
      jpeg(
        segment(0xe1, Uint8Array.from([...enc.encode('Exif\0\0'), ...noGps])),
        xmpSegment(
          '<x:xmpmeta drone-dji:GpsLatitude="43.4625" drone-dji:GpsLongtitude="-3.8102"/>',
        ),
      ),
    );
    assert.equal(meta.gpsFrom, 'xmp');
    assert.equal(meta.lat, 43.4625);
    assert.equal(meta.lon, -3.8102);
  });

  test('a file that is not a JPEG or a TIFF is read as nothing, never guessed', () => {
    const meta = readPhotoMeta(enc.encode('GIF89a not a photo'));
    assert.equal(meta.capturedMs, null);
    assert.equal(meta.lat, null);
  });

  test('a (0, 0) fix is not a place', () => {
    assert.equal(xmpPosition('drone-dji:GpsLatitude="0" drone-dji:GpsLongitude="0"'), null);
    assert.deepEqual(
      xmpPosition(
        '<drone-dji:GpsLatitude>43.1</drone-dji:GpsLatitude><drone-dji:GpsLongitude>-3.2</drone-dji:GpsLongitude>',
      ),
      [43.1, -3.2],
    );
  });
});

describe('readPhotoMeta · DNG', () => {
  test('the time from IFD0, the XMP position from tag 0x02BC, and the JPEG preview strip', () => {
    const xmp = enc.encode('<rdf drone-dji:GpsLatitude="+43.5" drone-dji:GpsLongitude="-3.75"/>');
    const preview = [0xff, 0xd8, 1, 2, 3, 4, 5, 6, 0xff, 0xd9];
    // IFD0: the full raw (not a preview) plus a SubIFD that is the JPEG preview.
    const head = tiff(
      [
        [
          { tag: 0x00fe, type: 4, count: 1, data: long(0) },
          { tag: 0x0132, type: 2, count: 20, data: ascii('2026:09:30 18:40:01') },
          { tag: 0x014a, type: 4, count: 1, data: [0, 0, 0, 0] },
          { tag: 0x02bc, type: 1, count: xmp.length, data: xmp },
        ],
        [
          { tag: 0x00fe, type: 4, count: 1, data: long(1) },
          { tag: 0x0103, type: 3, count: 1, data: [7, 0] },
          { tag: 0x0111, type: 4, count: 1, data: long(0) },
          { tag: 0x0117, type: 4, count: 1, data: long(preview.length) },
        ],
      ],
      [{ from: 0, tag: 0x014a, to: 1 }],
    );
    // The preview goes after the IFDs; patch the strip offset to point at it.
    const file = Uint8Array.from([...head, ...preview]);
    const meta0 = readPhotoMeta(file);
    assert.equal(meta0.capturedMs, Date.UTC(2026, 8, 30, 18, 40, 1));
    assert.equal(meta0.gpsFrom, 'xmp');
    assert.equal(meta0.lat, 43.5);
    // The strip offset was written as 0; the reader reports what the file says.
    assert.deepEqual(meta0.preview, null);
    const patched = Uint8Array.from(file);
    // Find the StripOffsets entry (tag 0x0111) and point it at the preview.
    for (let i = 8; i < head.length - 12; i++) {
      if (patched[i] === 0x11 && patched[i + 1] === 0x01 && patched[i + 2] === 4) {
        patched.set(long(head.length), i + 8);
        break;
      }
    }
    const meta = readPhotoMeta(patched);
    const found = meta.preview;
    assert.deepEqual(found, { offset: head.length, length: preview.length });
    assert.ok(found);
    assert.deepEqual(
      Array.from(patched.subarray(found.offset, found.offset + found.length)),
      preview,
    );
  });
});

describe('wallClock', () => {
  test('both separators, and nonsense refused', () => {
    assert.equal(wallClock('2026-09-30T18:33:12'), Date.UTC(2026, 8, 30, 18, 33, 12));
    assert.equal(wallClock('0000:00:00 00:00:00'), null);
    assert.equal(wallClock('yesterday'), null);
  });
});

// --- MP4 -------------------------------------------------------------------------

function box(type: string, payload: number[] | Uint8Array): Uint8Array<ArrayBuffer> {
  const size = 8 + payload.length;
  return Uint8Array.from([
    (size >>> 24) & 0xff,
    (size >> 16) & 0xff,
    (size >> 8) & 0xff,
    size & 0xff,
    ...[...type].map((c) => c.charCodeAt(0)),
    ...payload,
  ]);
}

const be32 = (v: number) => [(v >>> 24) & 0xff, (v >> 16) & 0xff, (v >> 8) & 0xff, v & 0xff];
const be64 = (v: number) => [...be32(Math.floor(v / 2 ** 32)), ...be32(v >>> 0)];

/** Seconds since 1904-01-01 for a UTC moment. */
const mac = (ms: number) => Math.round((ms - Date.UTC(1904, 0, 1)) / 1000);

describe('readVideoMeta', () => {
  const created = Date.UTC(2026, 8, 30, 16, 35, 0);

  test('moov AFTER a large mdat, mvhd version 0: the start and the length', async () => {
    const mvhd = box('mvhd', [
      0,
      0,
      0,
      0,
      ...be32(mac(created)),
      ...be32(mac(created)),
      ...be32(1000),
      ...be32(83_500),
    ]);
    const file = new Blob([
      box('ftyp', enc.encode('isom\0\0\0\0isom')),
      box('mdat', new Uint8Array(200_000)),
      box('moov', [...box('mvhd', mvhd.subarray(8)), ...box('trak', [])]),
    ]);
    const meta = await readVideoMeta(file);
    assert.equal(meta.createdMs, created);
    assert.equal(meta.durationMs, 83_500);
  });

  test('mvhd version 1 (64-bit times) and a 64-bit box size', async () => {
    const payload = [
      1,
      0,
      0,
      0,
      ...be64(mac(created)),
      ...be64(mac(created)),
      ...be32(600),
      ...be64(600 * 42),
    ];
    const big = new Uint8Array(16 + 10);
    big.set([0, 0, 0, 1, ...enc.encode('free'), ...be64(26)]);
    const file = new Blob([big, box('moov', box('mvhd', payload))]);
    const meta = await readVideoMeta(file);
    assert.equal(meta.createdMs, created);
    assert.equal(meta.durationMs, 42_000);
  });

  test('not a container: nothing, and no throw', async () => {
    const meta = await readVideoMeta(new Blob([enc.encode('this is not a video at all')]));
    assert.deepEqual(meta, { createdMs: null, durationMs: null });
  });
});
