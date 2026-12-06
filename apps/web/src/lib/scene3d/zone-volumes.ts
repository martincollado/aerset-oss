// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * THE ZONES AS BLOCKS OF AIR (#308, 2026-09-25): one MapLibre custom layer drawn
 * by three.js, shared by the flight's view and the shoot's.
 *
 * Each zone that reaches into the study area (`volumes.ts::zoneBlocks`) is a
 * translucent block from its floor to its top in ITS OWN colour: faces almost
 * clear, edges strong — the floor's outline, the top's, and a vertical at each
 * corner —, so it reads as a volume without tinting the scene behind it (the
 * failure of the plates and the walls, #308). A block that floats (the CTR over
 * Miengo from 60 m) floats: the gap under it is the point.
 *
 * ## What the clipping made is drawn apart
 *
 * A face or an edge along the study area's side is not a limit of the zone: its
 * faces are fainter and its edges DASHED, and the top of a zone capped at the
 * drawing's ceiling (600 m) is dashed too. A zone that covers the whole study
 * area is still a block — all its sides are cut faces.
 *
 * ## Why three.js and not `fill-extrusion`
 *
 * Measured traps of MapLibre's extrusions (CLAUDE.md): each piece is lifted by
 * the terrain at its CENTROID (a block the size of the area is a flat slab), and
 * a translucent extrusion drawn first hides whatever is behind it in the shared
 * depth buffer. Here every vertex stands on the relief read from the SAME tiles
 * the view draws (`dem.ts`), the faces do not write depth (nothing behind them
 * vanishes), the lines are real lines with a width in pixels, and a dashed line
 * is one flag.
 *
 * ## One frame with the track
 *
 * The same local frame as `flight-layer.ts`: metres from an origin (east, up,
 * SOUTH), hung from the ground at the origin as MapLibre draws it (`groundM`).
 * Vertex heights are relative to the origin's ground in OUR read of the relief
 * (`referenceM`), exactly like the track's heights are relative to the take-off,
 * so a block and the aircraft agree with each other to the centimetre and with
 * the drawn relief to the metre.
 *
 * Heavy (three.js): only reached from `flight-map.ts` and, dynamically, from
 * `map.ts`. `test_scene3d_gate.py` names it.
 */

import { type CustomLayerInterface, type Map as LibreMap, MercatorCoordinate } from 'maplibre-gl';
import * as THREE from 'three';
import { LineMaterial } from 'three/examples/jsm/lines/LineMaterial.js';
import { LineSegments2 } from 'three/examples/jsm/lines/LineSegments2.js';
import { LineSegmentsGeometry } from 'three/examples/jsm/lines/LineSegmentsGeometry.js';
import type { SceneBox, SceneZone } from '@/lib/api';
import type { Relief } from './dem';
import { insideRings } from './view';
import { bandAt, densify, type ZoneBlock } from './volumes';

export const ZONE_VOLUMES_LAYER_ID = 'escena-zonas-volumenes';

/** Metres between two points of a wall or an outline: the relief model's own
 *  resolution, so an edge follows the ground it stands on. */
const EDGE_STEP_M = 25;

/** A line on the ground floats this much over it, or the relief's own mesh
 *  (interpolated differently) cuts it into pieces. */
const GROUND_LIFT_M = 1.5;

/** How clear each kind of face is. Measured by looking (2026-09-25): above ~0,15
 *  a block seen through two faces tints the map; under ~0,05 a face is gone and
 *  only the edges say there is a volume. */
const FACE_OPACITY = {
  wall: 0.13,
  cutWall: 0.05,
  floor: 0.12,
  coveringFloor: 0.04,
  top: 0.09,
  cappedTop: 0.04,
} as const;

/** Faces start to show this far from the camera, and are whole from here on. */
const FADE_NEAR_M = 150;
const FADE_FAR_M = 700;

/** The stem under a label, and where it sits from the label's left edge
 *  (`scene3d.css`, `.scene3d-volume-label::after`). */
const LABEL_STEM_PX = 22;
const LABEL_STEM_X = 10;

export interface ZoneVolumesCopy {
  unnamed: string;
  /** Under the name of a block that covers the whole study area. */
  covers: string;
  /** Under the name of a block whose top is the drawing's ceiling. */
  capped: string;
}

export interface ZoneVolumesOptions {
  /** The origin of the local frame (the take-off, or the operation's point). */
  home: { lat: number; lon: number };
  /** Metres above the sea the origin is hung at: the ground there as DRAWN. */
  groundM: number;
  /** The ground at the origin in `relief`: vertex heights are relative to it. */
  referenceM: number;
  zones: SceneZone[];
  blocks: ZoneBlock[];
  /** The relief read; `null` draws every block over a flat ground at the origin. */
  relief: Relief | null;
  /** `#rrggbb` per zone index (`null` for a zone that is not drawn). */
  colours: (string | null)[];
  /** `#rrggbb` of the ink, for the study area's outline. */
  inkColour: string;
  /** Where the floating labels go: a box over the canvas. */
  overlay: HTMLElement;
  /** The study area, outlined on the ground (dashed: it is the cut, not a limit). */
  study: SceneBox | null;
  copy: ZoneVolumesCopy;
}

export interface ZoneVolumesLayer extends CustomLayerInterface {
  setVisible(visible: boolean): void;
  setColours(colours: (string | null)[], ink: string): void;
  setGround(groundM: number): void;
  /** The zones under a screen point (CSS pixels), nearest first. */
  pick(x: number, y: number): number[];
  /** A point of the local frame on screen, CSS pixels, or `null` behind the camera. */
  project(x: number, y: number, z: number): [number, number] | null;
  /** Runs after every frame is drawn (the callers' own overlays follow). */
  onFrame: (() => void) | null;
  dispose(): void;
}

interface BlockParts {
  i: number;
  meshes: THREE.Mesh[];
  lines: LineSegments2[];
  label: HTMLElement;
  /** Where the label may stand; the one nearest the camera that is on screen
   *  wins on every frame, so a block's name sits on the side the person sees. */
  anchors: THREE.Vector3[];
  /** It covers the whole study area: its anchors are the area's corners. */
  covers: boolean;
  rings: number[][][];
  /** The block's floor and top at a point, in the local frame. */
  heights: (p: number[]) => { floor: number; top: number };
  /** The faces' own opacities, to restore when the camera leaves the block. */
  opacities: number[];
}

export function createZoneVolumesLayer(options: ZoneVolumesOptions): ZoneVolumesLayer {
  const { home, zones, blocks, relief, referenceM } = options;
  const originMerc = MercatorCoordinate.fromLngLat([home.lon, home.lat], 0);
  const scale = originMerc.meterInMercatorCoordinateUnits();
  let groundM = options.groundM;
  let place = new THREE.Matrix4();
  const composePlace = () => {
    const o = MercatorCoordinate.fromLngLat([home.lon, home.lat], groundM);
    place = new THREE.Matrix4()
      .makeTranslation(o.x, o.y, o.z)
      .scale(new THREE.Vector3(scale, -scale, scale))
      .multiply(new THREE.Matrix4().makeRotationX(Math.PI / 2));
  };
  composePlace();

  const local = (lon: number, lat: number): [number, number] => {
    const m = MercatorCoordinate.fromLngLat([lon, lat], 0);
    return [(m.x - originMerc.x) / scale, (m.y - originMerc.y) / scale];
  };
  /** The ground at a point, relative to the origin's ground, and the relief read
   *  there (for AMSL limits); flat at the origin when the relief is unknown. */
  const groundAt = (lon: number, lat: number): { rel: number; abs: number | null } => {
    const g = relief ? relief(lon, lat) : null;
    return g == null ? { rel: 0, abs: null } : { rel: g - referenceM, abs: g };
  };

  const scene = new THREE.Scene();
  const parts: BlockParts[] = [];

  /**
   * A face fades out close to the camera: from `FADE_NEAR_M` it starts to show
   * and by `FADE_FAR_M` it has its full opacity. Measured following the aircraft
   * over Miengo: a chasing camera a few hundred metres from a 245 m thick block
   * sees it fill the whole canvas, and at any opacity that is a tint over
   * everything; the far faces are the ones that say «volume». The distance is
   * the fragment's depth (`1 / gl_FragCoord.w`), turned into metres per frame.
   */
  const fade = { value: new THREE.Vector2(0, 1) };
  function fadeNearTheCamera(material: THREE.MeshBasicMaterial) {
    material.onBeforeCompile = (shader) => {
      shader.uniforms.uFade = fade;
      shader.fragmentShader = `uniform vec2 uFade;\n${shader.fragmentShader}`.replace(
        '#include <opaque_fragment>',
        '#include <opaque_fragment>\n\tgl_FragColor.a *= smoothstep(uFade.x, uFade.y, 1.0 / gl_FragCoord.w);',
      );
    };
  }
  let studyLine: LineSegments2 | null = null;
  const allLines: LineSegments2[] = [];
  const allMeshes: THREE.Mesh[] = [];

  for (const block of blocks) {
    const z = zones[block.i];
    const colour = new THREE.Color(options.colours[block.i] ?? '#888888');
    const floats = (z.base_m ?? 0) > 0;
    const capped = z.capped;

    /** The floor and the top at a point, in the local frame (y up). */
    const heights = (p: number[]) => {
      const g = groundAt(p[0], p[1]);
      const band = bandAt(z, g.abs);
      const floor = band ? band.floor : (z.base_m ?? 0);
      const top = band ? band.top : (z.top_m ?? floor);
      return { ground: g.rel, floor: g.rel + floor, top: g.rel + top };
    };

    const walls: number[] = [];
    const cutWalls: number[] = [];
    const solid: number[] = [];
    const dashed: number[] = [];
    /** A floating zone's real edge, also on the GROUND: under the block, the
     *  outline the aircraft crosses horizontally; the gap between the two lines
     *  is the air under the zone's floor. */
    const footprint: number[] = [];
    const push = (arr: number[], ...vs: number[][]) => {
      for (const v of vs) arr.push(v[0], v[1], v[2]);
    };

    for (const edge of block.edges) {
      const pts = densify(edge.a, edge.b, EDGE_STEP_M).map((p) => {
        const [x, zz] = local(p[0], p[1]);
        return { x, z: zz, ...heights(p) };
      });
      const faces = edge.cut ? cutWalls : walls;
      // Which side of the edge is OUT: the side a step off its middle is not in
      // the zone. The wall's triangles are wound to face that way, so only the
      // walls turned towards the camera are drawn (see `side` below).
      const mid = [(edge.a[0] + edge.b[0]) / 2, (edge.a[1] + edge.b[1]) / 2];
      const [ax, az] = local(edge.a[0], edge.a[1]);
      const [bx, bz] = local(edge.b[0], edge.b[1]);
      const len = Math.hypot(bx - ax, bz - az) || 1;
      // Left of a→b in the local frame (x east, z south), one metre away.
      const [mx, mz] = local(mid[0], mid[1]);
      const leftX = mx + (bz - az) / len;
      const leftZ = mz - (bx - ax) / len;
      const leftLonLat = new MercatorCoordinate(
        originMerc.x + leftX * scale,
        originMerc.y + leftZ * scale,
        0,
      ).toLngLat();
      const outIsLeft = !insideRings(block.rings, leftLonLat.lng, leftLonLat.lat);
      for (let k = 0; k + 1 < pts.length; k++) {
        const p = pts[k];
        const q = pts[k + 1];
        const pf = [p.x, p.floor, p.z];
        const qf = [q.x, q.floor, q.z];
        const pt = [p.x, p.top, p.z];
        const qt = [q.x, q.top, q.z];
        // (pf, qf, qt) has its normal to the RIGHT of a→b (x east, z south,
        // seen from above); reversed when the outside is on the left.
        if (outIsLeft) push(faces, pf, qt, qf, pf, pt, qt);
        else push(faces, pf, qf, qt, pf, qt, pt);
        // The floor's outline (the ground line when the zone starts at the ground)
        // and the top's: solid along a real edge, dashed along a cut one — and the
        // top dashed everywhere when it is the drawing's ceiling, not the zone's.
        const lift = floats ? 0 : GROUND_LIFT_M;
        // A FLOATING floor is the zone's own limit all the way round, cut edges
        // included (the TMA over Miengo: its 305 m floor is the one thing about
        // it that is real inside the study area), so its outline stays solid; on
        // the ground a cut edge is only the cut.
        push(
          edge.cut && !floats ? dashed : solid,
          [p.x, p.floor + lift, p.z],
          [q.x, q.floor + lift, q.z],
        );
        push(edge.cut || capped ? dashed : solid, pt, qt);
        if (floats && !edge.cut) {
          push(
            footprint,
            [p.x, p.ground + GROUND_LIFT_M, p.z],
            [q.x, q.ground + GROUND_LIFT_M, q.z],
          );
        }
      }
    }
    for (const corner of block.corners) {
      const [x, zz] = local(corner.at[0], corner.at[1]);
      const h = heights(corner.at);
      push(corner.cut ? dashed : solid, [x, h.floor, zz], [x, h.top, zz]);
    }

    // The floor (when it floats) and the top, cell by cell over the relief.
    const floorFaces: number[] = [];
    const topFaces: number[] = [];
    for (const piece of block.surface) {
      const flat = [piece.contour, ...piece.holes].flat();
      const hs = flat.map((p) => heights(p));
      const xy = flat.map((p) => local(p[0], p[1]));
      const contour = piece.contour.map((_, k) => new THREE.Vector2(xy[k][0], xy[k][1]));
      let offset = piece.contour.length;
      const holes = piece.holes.map((h) => {
        const out = h.map((_, k) => new THREE.Vector2(xy[offset + k][0], xy[offset + k][1]));
        offset += h.length;
        return out;
      });
      for (const [a, b, c] of THREE.ShapeUtils.triangulateShape(contour, holes)) {
        // The top faces UP and the floor DOWN: from above only the top is drawn,
        // from under the floor only the floor — never both, one through the other.
        const up =
          (xy[b][1] - xy[a][1]) * (xy[c][0] - xy[a][0]) -
            (xy[b][0] - xy[a][0]) * (xy[c][1] - xy[a][1]) >
          0;
        const [t1, t2, t3] = up ? [a, b, c] : [a, c, b];
        const [f1, f2, f3] = up ? [a, c, b] : [a, b, c];
        for (const k of [t1, t2, t3]) topFaces.push(xy[k][0], hs[k].top, xy[k][1]);
        if (floats) for (const k of [f1, f2, f3]) floorFaces.push(xy[k][0], hs[k].floor, xy[k][1]);
      }
    }

    const meshes: THREE.Mesh[] = [];
    const face = (positions: number[], opacity: number, floor = false) => {
      if (positions.length === 0) return;
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
      const material = new THREE.MeshBasicMaterial({
        color: colour,
        transparent: true,
        opacity,
        // One side: a block reads as a box by its faces turned to the camera and
        // by ALL its edges; drawing the far faces too doubled the tint (measured).
        // The floor is seen from both sides: from above it is the plane the
        // aircraft flies under, which is the point of a floating zone.
        side: floor ? THREE.DoubleSide : THREE.FrontSide,
        depthWrite: false,
      });
      fadeNearTheCamera(material);
      const mesh = new THREE.Mesh(geometry, material);
      mesh.userData.i = block.i;
      mesh.userData.floor = floor;
      mesh.frustumCulled = false;
      meshes.push(mesh);
    };
    face(walls, FACE_OPACITY.wall);
    face(cutWalls, FACE_OPACITY.cutWall);
    // A zone over the whole study area: its floor is everywhere, so as a face it
    // would be a wash over the scene (measured on the shoot's view of Miengo);
    // its solid outline says the height, the face stays a breath.
    face(floorFaces, block.coversStudy ? FACE_OPACITY.coveringFloor : FACE_OPACITY.floor, true);
    face(topFaces, capped ? FACE_OPACITY.cappedTop : FACE_OPACITY.top);

    const lines: LineSegments2[] = [];
    const segments = (positions: number[], isDashed: boolean, faint = false) => {
      if (positions.length === 0) return;
      const geometry = new LineSegmentsGeometry();
      geometry.setPositions(positions);
      const material = new LineMaterial({
        color: colour.getHex(),
        linewidth: isDashed || faint ? 1.5 : 2.5,
        transparent: true,
        opacity: faint ? 0.6 : isDashed ? 0.75 : 0.95,
        dashed: isDashed,
        dashSize: 9,
        gapSize: 7,
        worldUnits: false,
      });
      const line = new LineSegments2(geometry, material);
      if (isDashed) line.computeLineDistances();
      line.frustumCulled = false;
      lines.push(line);
    };
    segments(solid, false);
    segments(dashed, true);
    segments(footprint, false, true);

    for (const object of [...lines, ...meshes]) scene.add(object);
    allLines.push(...lines);
    allMeshes.push(...meshes);

    // The label: the name and the band AS ENAIRE PUBLISHES IT, on the block's own
    // edge, at the floor when it floats (that height is the question) and at the
    // top otherwise. `textContent`, never HTML: the names are ENAIRE's text.
    const anchorAt = (lon: number, lat: number) => {
      const [x, zz] = local(lon, lat);
      const h = heights([lon, lat]);
      return new THREE.Vector3(x, floats ? h.floor : h.top, zz);
    };
    // A block with a real edge is named on it; one that covers the whole study
    // area at whichever corner of it is nearest the camera — a corner and not the
    // middle of a side, so the name stands to one side of the scene and not over
    // the track in its middle.
    const anchors = block.coversStudy
      ? block.corners.map((k) => anchorAt(k.at[0], k.at[1]))
      : [anchorAt(block.label.lon, block.label.lat)];
    const label = document.createElement('div');
    label.className = 'scene3d-volume-label';
    // Hidden until the first frame places it: at (0, 0) it would sit on the page.
    label.style.display = 'none';
    label.style.setProperty('--zone', options.colours[block.i] ?? 'currentColor');
    const name = document.createElement('span');
    name.className = 'scene3d-volume-label__name';
    name.textContent = z.name ?? options.copy.unnamed;
    const band = document.createElement('span');
    band.className = 'scene3d-volume-label__band';
    band.textContent = `${z.lower_text ?? '—'} – ${z.upper_text ?? '—'}`;
    label.append(name, band);
    const notes = [
      block.coversStudy ? options.copy.covers : null,
      capped ? options.copy.capped : null,
    ].filter((n): n is string => n != null);
    for (const text of notes) {
      const note = document.createElement('span');
      note.className = 'scene3d-volume-label__note';
      note.textContent = text;
      label.append(note);
    }
    options.overlay.append(label);
    parts.push({
      i: block.i,
      meshes,
      lines,
      label,
      anchors,
      covers: block.coversStudy,
      // The zone's outline in the whole square, not the block's: a camera outside
      // the study area can still be inside the zone, looking at the block through
      // the faces the clipping made.
      rings: z.rings,
      heights,
      opacities: meshes.map((m) => (m.material as THREE.MeshBasicMaterial).opacity),
    });
  }

  // The study area on the ground, dashed in ink: the cut every block shares.
  if (options.study) {
    const b = options.study;
    const corners = [
      [b.west, b.south],
      [b.east, b.south],
      [b.east, b.north],
      [b.west, b.north],
    ];
    const outline: number[] = [];
    for (let k = 0; k < 4; k++) {
      const pts = densify(corners[k], corners[(k + 1) % 4], EDGE_STEP_M);
      for (let j = 0; j + 1 < pts.length; j++) {
        for (const q of [pts[j], pts[j + 1]]) {
          const [x, zz] = local(q[0], q[1]);
          outline.push(x, groundAt(q[0], q[1]).rel + GROUND_LIFT_M, zz);
        }
      }
    }
    const geometry = new LineSegmentsGeometry();
    geometry.setPositions(outline);
    studyLine = new LineSegments2(
      geometry,
      new LineMaterial({
        color: new THREE.Color(options.inkColour).getHex(),
        linewidth: 1.5,
        transparent: true,
        opacity: 0.55,
        dashed: true,
        dashSize: 9,
        gapSize: 7,
        worldUnits: false,
      }),
    );
    studyLine.computeLineDistances();
    studyLine.frustumCulled = false;
    scene.add(studyLine);
    allLines.push(studyLine);
  }

  const camera = new THREE.Camera();
  let renderer: THREE.WebGLRenderer | null = null;
  let map: LibreMap | null = null;
  let visible = true;
  const lastMatrix = new THREE.Matrix4();
  let hasMatrix = false;
  const raycaster = new THREE.Raycaster();

  const project = (x: number, y: number, z: number): [number, number] | null => {
    if (!map || !hasMatrix) return null;
    const v = new THREE.Vector4(x, y, z, 1).applyMatrix4(lastMatrix);
    if (v.w <= 0) return null;
    const canvas = map.getCanvas();
    return [
      ((v.x / v.w + 1) / 2) * canvas.clientWidth,
      ((1 - v.y / v.w) / 2) * canvas.clientHeight,
    ];
  };

  /**
   * The labels on the canvas. Each goes to its nearest anchor on screen; then,
   * lowest first, a label that would overlap one already placed — or a mark of
   * the pole under the aircraft, which the flight's view writes into the same
   * overlay — is lifted until it does not, its stem growing to keep pointing at
   * its block. Measured on Miengo: the TMA's name and the CTR's printed on each
   * other at the default camera.
   */
  const placeLabels = () => {
    if (!map) return;
    const canvas = map.getCanvas();
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    const origin = options.overlay.getBoundingClientRect();
    const taken: { l: number; t: number; r: number; b: number }[] = [];
    // The pole's marks (same overlay) and whatever the page lays over the canvas
    // and marks `data-scene3d-avoid` (the study-area chip).
    const stage = options.overlay.parentElement?.parentElement ?? options.overlay;
    const avoid = [
      ...options.overlay.querySelectorAll<HTMLElement>('.scene3d-pole-mark'),
      ...stage.querySelectorAll<HTMLElement>('[data-scene3d-avoid]'),
    ];
    for (const el of avoid) {
      if (el.style.display === 'none' || el.offsetParent === null) continue;
      const r = el.getBoundingClientRect();
      taken.push({
        l: r.left - origin.left,
        t: r.top - origin.top,
        r: r.right - origin.left,
        b: r.bottom - origin.top,
      });
    }
    type Box = { l: number; t: number; r: number; b: number };
    const hits = (box: Box) =>
      taken.find((o) => box.l < o.r && box.r > o.l && box.t < o.b && box.b > o.t);
    // Each label's anchors on screen, nearest (lowest) first; the labels whose
    // nearest anchor is lowest are placed first.
    const candidates = parts
      .map((part) => {
        const on: [number, number][] = [];
        for (const anchor of visible ? part.anchors : []) {
          const s = project(anchor.x, anchor.y, anchor.z);
          if (s && s[0] >= 8 && s[0] <= w - 8 && s[1] >= 60 && s[1] <= h - 8) on.push(s);
        }
        // A block on its own edge: that one anchor. A block over the whole area:
        // the corner furthest to a side first — its name belongs to no place in
        // particular, so it keeps out of the middle, where the track and the
        // other blocks are.
        on.sort((a, b) =>
          part.covers ? Math.abs(b[0] - w / 2) - Math.abs(a[0] - w / 2) : b[1] - a[1],
        );
        return { part, on };
      })
      // The blocks on their own edge first (they have one place to go), then
      // the rest.
      .sort(
        (a, b) =>
          Number(a.part.covers) - Number(b.part.covers) ||
          (b.on[0]?.[1] ?? -1) - (a.on[0]?.[1] ?? -1),
      );
    for (const { part, on } of candidates) {
      part.label.style.display = on.length ? '' : 'none';
      if (!on.length) continue;
      const width = part.label.offsetWidth;
      const height = part.label.offsetHeight;
      const at = (x: number, flip: boolean) =>
        flip ? Math.round(x) - width + LABEL_STEM_X : Math.round(x) - LABEL_STEM_X;
      // Wholly inside the canvas (clear of the map's controls on the right) and
      // touching nothing already placed: the first anchor, either side of it,
      // standing on its normal stem; failing that, lifted clear, its stem growing
      // to keep pointing at its block; failing that, not drawn at all — the
      // legend and the card still name it (the owner, second pass: no label may
      // leave the canvas or cover another).
      const inside = (box: Box) => box.l >= 4 && box.r <= w - 56 && box.t >= 4 && box.b <= h - 4;
      const boxAt = (x: number, y: number, flip: boolean, stem: number): Box => {
        const l = at(x, flip);
        return { l, r: l + width, b: y - stem, t: y - stem - height };
      };
      let choice: { x: number; y: number; flip: boolean; stem: number } | null = null;
      for (const lift of [false, true]) {
        for (const [x, y] of on) {
          for (const flip of [false, true]) {
            let stem = LABEL_STEM_PX;
            let box = boxAt(x, y, flip, stem);
            for (let step = 0; lift && step < 8; step++) {
              const hit = hits(box);
              if (!hit) break;
              stem += box.b - hit.t + 4;
              box = boxAt(x, y, flip, stem);
            }
            if (inside(box) && !hits(box)) {
              choice = { x, y, flip, stem };
              break;
            }
          }
          if (choice) break;
        }
        if (choice) break;
      }
      if (!choice) {
        part.label.style.display = 'none';
        continue;
      }
      const { y, flip, stem } = choice;
      const left = at(choice.x, flip);
      taken.push({ l: left, r: left + width, b: y - stem, t: y - stem - height });
      part.label.dataset.align = flip ? 'right' : 'left';
      part.label.style.setProperty('--stem', `${Math.round(stem)}px`);
      // Its bottom corner over the anchor, lifted by the stem (`scene3d.css`).
      part.label.style.transform = `translate(${left}px, ${Math.round(y - stem - height)}px)`;
    }
  };

  /**
   * A block whose ZONE holds the camera loses its faces but its floor (its edges
   * stay): seen from inside, every face lies between the eye and everything else, and the
   * whole canvas went pink — measured following the aircraft under the Miengo
   * CTR, where the chasing camera sits above the 60 m floor, outside the study
   * area and inside the CTR.
   */
  const inverse = new THREE.Matrix4();
  const clearFacesAroundTheCamera = () => {
    inverse.copy(lastMatrix).invert();
    // The eye is the point the projection sends to (0, 0, z, 0): whatever the
    // depth convention, the inverse of that direction is the camera itself.
    const eye = new THREE.Vector4(0, 0, 1, 0).applyMatrix4(inverse);
    if (!(Math.abs(eye.w) > 1e-12)) return;
    const x = eye.x / eye.w;
    const y = eye.y / eye.w;
    const z = eye.z / eye.w;
    // Clip-space depth per metre, along the centre of the view: a point on the
    // central ray, its depth, and its distance from the eye.
    const q = new THREE.Vector4(0, 0, 0, 1).applyMatrix4(inverse);
    if (Math.abs(q.w) > 1e-12) {
      const qx = q.x / q.w;
      const qy = q.y / q.w;
      const qz = q.z / q.w;
      const depth = new THREE.Vector4(qx, qy, qz, 1).applyMatrix4(lastMatrix).w;
      const metres = Math.hypot(qx - x, qy - y, qz - z);
      if (metres > 0 && depth > 0) {
        const perMetre = depth / metres;
        fade.value.set(FADE_NEAR_M * perMetre, FADE_FAR_M * perMetre);
      }
    }
    const at = new MercatorCoordinate(
      originMerc.x + x * scale,
      originMerc.y + z * scale,
      0,
    ).toLngLat();
    for (const part of parts) {
      let inside = insideRings(part.rings, at.lng, at.lat);
      if (inside) {
        const h = part.heights([at.lng, at.lat]);
        inside = y >= h.floor && y <= h.top;
      }
      // Inside, only the floor stays: below the eye, over the aircraft.
      part.meshes.forEach((mesh, k) => {
        const keep = !inside || mesh.userData.floor === true;
        (mesh.material as THREE.MeshBasicMaterial).opacity = keep ? part.opacities[k] : 0;
      });
    }
  };

  const layer: ZoneVolumesLayer = {
    id: ZONE_VOLUMES_LAYER_ID,
    type: 'custom',
    renderingMode: '3d',
    onFrame: null,
    onAdd(m: LibreMap, gl: WebGLRenderingContext | WebGL2RenderingContext) {
      map = m;
      renderer = new THREE.WebGLRenderer({ canvas: m.getCanvas(), context: gl, antialias: true });
      renderer.autoClear = false;
    },
    render(gl, args) {
      if (!renderer) return;
      const m = new THREE.Matrix4().fromArray(
        args.defaultProjectionData.mainMatrix as unknown as number[],
      );
      camera.projectionMatrix = m.multiply(place);
      camera.projectionMatrixInverse.copy(camera.projectionMatrix).invert();
      lastMatrix.copy(camera.projectionMatrix);
      hasMatrix = true;
      if (visible) {
        clearFacesAroundTheCamera();
        for (const line of allLines) {
          (line.material as LineMaterial).resolution.set(
            gl.drawingBufferWidth,
            gl.drawingBufferHeight,
          );
        }
        renderer.resetState();
        renderer.render(scene, camera);
      }
      placeLabels();
      layer.onFrame?.();
    },
    onRemove() {
      renderer = null;
    },
    setVisible(value) {
      visible = value;
      placeLabels();
      map?.triggerRepaint();
    },
    setColours(colours, ink) {
      (studyLine?.material as LineMaterial | undefined)?.color.set(ink);
      for (const part of parts) {
        const c = colours[part.i];
        if (!c) continue;
        for (const mesh of part.meshes) (mesh.material as THREE.MeshBasicMaterial).color.set(c);
        for (const line of part.lines) (line.material as LineMaterial).color.set(c);
        part.label.style.setProperty('--zone', c);
      }
      map?.triggerRepaint();
    },
    setGround(value) {
      if (!Number.isFinite(value) || value === groundM) return;
      groundM = value;
      composePlace();
      map?.triggerRepaint();
    },
    pick(x, y) {
      if (!map || !hasMatrix || !visible) return [];
      const canvas = map.getCanvas();
      const nx = (x / canvas.clientWidth) * 2 - 1;
      const ny = 1 - (y / canvas.clientHeight) * 2;
      const inverse = lastMatrix.clone().invert();
      const near = new THREE.Vector4(nx, ny, -1, 1).applyMatrix4(inverse);
      const far = new THREE.Vector4(nx, ny, 1, 1).applyMatrix4(inverse);
      const a = new THREE.Vector3(near.x / near.w, near.y / near.w, near.z / near.w);
      const b = new THREE.Vector3(far.x / far.w, far.y / far.w, far.z / far.w);
      raycaster.set(a, b.sub(a).normalize());
      const hits = raycaster.intersectObjects(allMeshes, false);
      const out: number[] = [];
      for (const hit of hits) {
        const i = hit.object.userData.i as number;
        if (!out.includes(i)) out.push(i);
      }
      return out;
    },
    project,
    dispose() {
      for (const part of parts) part.label.remove();
      scene.traverse((o) => {
        const mesh = o as THREE.Mesh;
        if (mesh.isMesh || (o as LineSegments2).isLineSegments2) {
          mesh.geometry?.dispose();
          const list = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
          for (const material of list) material?.dispose();
        }
      });
    },
  };
  return layer;
}
