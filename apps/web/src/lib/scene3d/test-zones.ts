// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Zones for the scene3d tests: a default drawn zone to override, and the real
 * flight square over the CTR and TMA of Santander (Miengo). Not a test file
 * (no `.test.ts`): `view.test.ts` and `volumes.test.ts` both import it.
 */

import type { SceneZone } from '@/lib/api';

export function zone(over: Partial<SceneZone>): SceneZone {
  return {
    identifier: 'X',
    name: 'X',
    type: 'REQ_AUTHORIZATION',
    family: 'CTR',
    lower_text: '0 M AGL',
    upper_text: '120 M AGL',
    lower_m: 0,
    lower_reference: 'AGL',
    upper_m: 120,
    upper_reference: 'AGL',
    drawn: true,
    base_m: 0,
    top_m: 120,
    approximate: false,
    capped: false,
    reason: null,
    terrain_m: null,
    over_point: false,
    updated_at: null,
    rings: [
      [
        [0, 0],
        [1, 0],
        [1, 1],
        [0, 0],
      ],
    ],
    ...over,
  };
}

/**
 * The real flight square over the CTR and TMA of Santander (Miengo, 2026-09-24):
 * the box travels unrounded and `scene3d.clip_ring` rounds every vertex to 6
 * decimals, so the border vertices sit up to 5e-7° off it.
 */
export function miengo() {
  const box = {
    west: -4.042585346786363,
    south: 43.429206796362756,
    east: -4.0178146532136365,
    north: 43.44719320363725,
  };
  const r6 = (v: number) => Math.round(v * 1e6) / 1e6;
  const corner = (x: number, y: number) => [r6(x), r6(y)];
  // The TMA covers the whole square: its clipped ring IS the border.
  const tma = zone({
    name: 'TMA SANTANDER',
    family: 'TMA',
    lower_text: '305 M AGL',
    upper_text: '4420 M AMSL',
    lower_m: 305,
    lower_reference: 'AGL',
    upper_m: 4420,
    upper_reference: 'AMSL',
    terrain_m: 18,
    base_m: 305,
    top_m: 600,
    capped: true,
    rings: [
      [
        corner(box.east, box.north),
        corner(box.east, box.south),
        corner(box.west, box.south),
        corner(box.west, box.north),
        corner(box.east, box.north),
      ],
    ],
  });
  // The CTR has ONE real edge inside the square, the diagonal; the rest is border.
  const ctr = zone({
    name: 'CTR SANTANDER',
    lower_text: '60 M AGL',
    upper_text: '305 M AGL',
    lower_m: 60,
    upper_m: 305,
    base_m: 60,
    top_m: 305,
    rings: [
      [
        corner(box.west, box.north),
        corner(box.east, box.north),
        [r6(box.east), 43.43666],
        [r6(box.west), 43.44419],
        corner(box.west, box.north),
      ],
    ],
  });
  return { box, tma, ctr };
}
