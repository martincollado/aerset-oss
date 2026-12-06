// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * A recorded flight inside the 3D scene (#303): the track as a line at its real
 * altitude, the part already flown in ink and the rest in grey, a line down to the
 * ground under the aircraft, and the aircraft itself wearing the attitude the log
 * recorded — one MapLibre custom layer drawn by three.js.
 *
 * Heavy (three.js and its fat-line and glTF modules): only reached from
 * `flight-map.ts`, itself only reached through a dynamic `import()` behind the
 * gate. `test_scene3d_gate.py` names it.
 *
 * ## One frame, and the altitude reference it hangs from
 *
 * Everything is placed in METRES relative to an origin at the TAKE-OFF point, at
 * the altitude of the ground there (`flight-view.ts::takeoffGround`). A vertex is
 * `(east, height over the take-off, south)`; the drone is the same. So the whole
 * flight hangs from ONE number — the ground at the take-off — and when the drawn
 * relief answers a better one, only the origin moves (`setGround`), not a vertex.
 *
 * The matrix is the aircraft layer's of #292: MapLibre's `mainMatrix` times a
 * translation to the origin, a scale of metres to Mercator units (with the Y flip
 * — Mercator's y grows SOUTH) and a quarter turn from three.js's Y-up to the map's
 * Z-up. Composed on the CPU in doubles, so the vertices stay small numbers and a
 * 32-bit GPU keeps centimetres.
 *
 * ## The attitude, and the half turn that makes it right
 *
 * `attitude.ts` is tested in a frame where the nose is +Z = NORTH and −X = EAST.
 * This layer's frame is +X = east and +Z = south: the same frame turned half a
 * turn about the vertical. So the aircraft hangs from a group turned π about Y and
 * wears `bodyRotation` untouched inside it — the tested function decides the pose
 * and this file decides nothing about it.
 *
 * ## It repaints only when something moves
 *
 * No `triggerRepaint` loop of its own: `flight-map.ts` asks for a frame when the
 * clock moves, and MapLibre draws when somebody moves the camera.
 */

import { type CustomLayerInterface, type Map as LibreMap, MercatorCoordinate } from 'maplibre-gl';
import * as THREE from 'three';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { Line2 } from 'three/examples/jsm/lines/Line2.js';
import { LineGeometry } from 'three/examples/jsm/lines/LineGeometry.js';
import { LineMaterial } from 'three/examples/jsm/lines/LineMaterial.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { bodyRotation } from '@/lib/aircraft3d/attitude';
import type { AircraftModel3D } from '@/lib/aircraft3d/models';
import { AIRCRAFT_SCREEN_PX, metresPerPixel, type Pose } from './flight-view';

export const FLIGHT_LAYER_ID = 'vuelo-trayectoria';

export interface FlightLayerColors {
  /** The part already flown: ink. */
  flown: string;
  /** The part still ahead of the cursor: grey. */
  ahead: string;
  /** The line down to the ground under the aircraft. */
  drop: string;
  /** The fallback aircraft, when the catalogue has no model. */
  aircraft: string;
}

export interface FlightLayerOptions {
  home: { lat: number; lon: number };
  /** The DRAWN vertices (decimated), each with its moment and its colours. */
  vertices: TrackVertex[];
  /** Metres above sea level of the ground at the take-off. */
  groundM: number;
  model: AircraftModel3D | null;
  colors: FlightLayerColors;
}

/** The pole under the aircraft, in the layer's frame (metres over the ground at
 *  the take-off): from the ground under the aircraft, up to the aircraft and on
 *  up to the highest zone floor above it (dashed there). `null` ends: unknown. */
export interface Pole {
  bottom: number | null;
  top: number | null;
}

/** A drawn vertex of the track, with the colours of the segment that ENDS at it
 *  (`#rrggbb`): flown and still ahead. */
export interface TrackVertex {
  lat: number;
  lon: number;
  height: number;
  tMs: number;
  flown: string;
  ahead: string;
}

export interface FlightLayer extends CustomLayerInterface {
  /** Where the aircraft is at moment `tMs`, how it sits, and its pole. */
  setPose(pose: Pose, tMs: number, pole: Pole, zoom: number): void;
  /** The track again, with its colours: by the aircraft's state against the
   *  zones' volumes (#308), once the relief under it is read. */
  setTrack(vertices: TrackVertex[]): void;
  /** A point of the layer's frame on screen, CSS pixels, or `null` behind the camera. */
  project(x: number, y: number, z: number): [number, number] | null;
  /** `(lat, lon)` in the layer's frame: `[east, south]`, metres. */
  localOf(lat: number, lon: number): [number, number];
  /** Runs after every frame is drawn. */
  onFrame: (() => void) | null;
  /** The ground at the take-off moved (a better relief tile answered). */
  setGround(groundM: number): void;
  setTrackVisible(visible: boolean): void;
  setColors(colors: FlightLayerColors): void;
  /**
   * The stretches the camera was RECORDING (2026-10-01), as `[startMs, endMs]`,
   * drawn as a wide dashed band along the track in `colour`. A band and dashed,
   * so it reads as «video» by its SHAPE and not by a colour a zone may also wear.
   */
  setClips(clips: readonly [number, number][], colour: string): void;
  /** The drawn vertices on screen, `[x0, y0, x1, y1, …]` in CSS pixels, NaN when
   *  behind the camera — for the click that seeks the clock. */
  screenPoints(): Float32Array;
  vertexTime(k: number): number;
  /** Resolves when the aircraft (model or fallback) is in the scene. */
  ready: Promise<'model' | 'fallback'>;
}

const HALF_TURN = Math.PI;

/** A chevron pointing at +Z (the nose), for when the catalogue has no model: the
 *  attitude still reads, and nothing pretends to be the airframe. */
function fallbackAircraft(color: string): THREE.Object3D {
  const shape = new THREE.Shape();
  shape.moveTo(0, 0.6);
  shape.lineTo(0.45, -0.4);
  shape.lineTo(0, -0.15);
  shape.lineTo(-0.45, -0.4);
  shape.lineTo(0, 0.6);
  const geometry = new THREE.ExtrudeGeometry(shape, { depth: 0.12, bevelEnabled: false });
  // The shape is drawn in X/Y with its point at +Y: lay it flat, point to +Z.
  geometry.rotateX(Math.PI / 2);
  geometry.center();
  const mesh = new THREE.Mesh(
    geometry,
    new THREE.MeshStandardMaterial({ color, roughness: 0.6, metalness: 0.1 }),
  );
  const holder = new THREE.Group();
  holder.add(mesh);
  return holder;
}

async function loadModel(model: AircraftModel3D): Promise<THREE.Object3D> {
  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  const gltf = await loader.loadAsync(model.url);
  const inner = new THREE.Group();
  inner.rotation.y = model.yawOffset;
  inner.add(gltf.scene);
  const box = new THREE.Box3().setFromObject(inner);
  const size = box.getSize(new THREE.Vector3());
  const centre = box.getCenter(new THREE.Vector3());
  inner.position.set(-centre.x, -centre.y, -centre.z);
  // Normalised to ONE metre across its widest horizontal side; `setPose` scales it
  // to a constant size on screen.
  const unit = new THREE.Group();
  unit.add(inner);
  unit.scale.setScalar(1 / Math.max(size.x, size.z, 1e-6));
  return unit;
}

export function createFlightLayer(options: FlightLayerOptions): FlightLayer {
  const { home } = options;
  let vertices = options.vertices;
  const originMerc = MercatorCoordinate.fromLngLat([home.lon, home.lat], 0);
  const scale = originMerc.meterInMercatorCoordinateUnits();

  // The vertices in the layer's frame: (east, height, south), metres.
  let local = new Float32Array(0);
  const localVertices = () => {
    local = new Float32Array(vertices.length * 3);
    for (let k = 0; k < vertices.length; k++) {
      const v = vertices[k];
      const m = MercatorCoordinate.fromLngLat([v.lon, v.lat], 0);
      local[k * 3] = (m.x - originMerc.x) / scale;
      local[k * 3 + 1] = Number.isFinite(v.height) ? v.height : 0;
      local[k * 3 + 2] = (m.y - originMerc.y) / scale;
    }
  };
  localVertices();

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

  const scene = new THREE.Scene();
  scene.add(new THREE.AmbientLight(0xffffff, 1.5));
  const key = new THREE.DirectionalLight(0xffffff, 1.6);
  key.position.set(0.4, 1, -0.6);
  scene.add(key);

  const lineMaterial = (color: string, width: number, opacity = 1, vertexColors = false) =>
    new LineMaterial({
      color: vertexColors ? 0xffffff : new THREE.Color(color).getHex(),
      linewidth: width,
      transparent: opacity < 1,
      opacity,
      vertexColors,
      worldUnits: false,
    });

  /** Per-vertex RGB (three.js's linear space) of one of the two colourings. */
  const colourArray = (key: 'flown' | 'ahead') => {
    const out = new Float32Array(vertices.length * 3);
    const c = new THREE.Color();
    for (let k = 0; k < vertices.length; k++) {
      // A segment takes the colour of the vertex it ENDS at: a line from k−1 to
      // k is coloured by k at both ends, so the change sits on the transition.
      c.set(vertices[k][key]);
      out[k * 3] = c.r;
      out[k * 3 + 1] = c.g;
      out[k * 3 + 2] = c.b;
    }
    return out;
  };

  // The whole track — the part still ahead of the cursor, lighter.
  const aheadGeometry = new LineGeometry();
  const aheadMaterial = lineMaterial(options.colors.ahead, 2, 0.6, true);
  const ahead = new Line2(aheadGeometry, aheadMaterial);

  // The flown part: the SAME vertices, drawn up to the cursor by `instanceCount`.
  const flownGeometry = new LineGeometry();
  const flownMaterial = lineMaterial(options.colors.flown, 3.5, 1, true);
  const flown = new Line2(flownGeometry, flownMaterial);

  /** `LineGeometry` keeps its buffers' sizes: a track with another vertex count
   *  needs a new geometry, not new values in the old one. */
  const fillTrack = () => {
    ahead.geometry.dispose();
    flown.geometry.dispose();
    const a = new LineGeometry();
    a.setPositions(local);
    a.setColors(segmentColours(colourArray('ahead')));
    const f = new LineGeometry();
    f.setPositions(local);
    f.setColors(segmentColours(colourArray('flown')));
    f.instanceCount = 0;
    ahead.geometry = a;
    flown.geometry = f;
  };
  /** `setColors` reads a colour per vertex and gives each segment its two ends;
   *  the segment from k−1 to k must be k's colour at BOTH ends. */
  const segmentColours = (perVertex: Float32Array) => {
    const out = new Float32Array(perVertex.length);
    for (let k = 0; k < vertices.length; k++) {
      const from = Math.min(vertices.length - 1, k + 1);
      out[k * 3] = perVertex[from * 3];
      out[k * 3 + 1] = perVertex[from * 3 + 1];
      out[k * 3 + 2] = perVertex[from * 3 + 2];
    }
    return out;
  };
  fillTrack();

  // The last stretch: from the last flown vertex to the aircraft, one segment.
  const tipGeometry = new LineGeometry();
  tipGeometry.setPositions([0, 0, 0, 0, 0, 0]);
  const tipMaterial = lineMaterial(options.colors.flown, 3.5);
  const tip = new Line2(tipGeometry, tipMaterial);

  // The pole: down to the ground under the aircraft…
  const dropGeometry = new LineGeometry();
  dropGeometry.setPositions([0, 0, 0, 0, 0, 0]);
  const dropMaterial = lineMaterial(options.colors.drop, 2, 0.95);
  const drop = new Line2(dropGeometry, dropMaterial);
  // …and on up, dashed, to the highest zone floor over the aircraft.
  const riseGeometry = new LineGeometry();
  riseGeometry.setPositions([0, 0, 0, 0, 1, 0]);
  const riseMaterial = lineMaterial(options.colors.drop, 1.5, 0.8);
  riseMaterial.dashed = true;
  riseMaterial.dashSize = 4;
  riseMaterial.gapSize = 3;
  const rise = new Line2(riseGeometry, riseMaterial);
  rise.visible = false;

  for (const line of [ahead, flown, tip, drop, rise]) {
    // They are drawn with a matrix of our own: three.js must not cull them.
    line.frustumCulled = false;
    scene.add(line);
  }
  const materials = [aheadMaterial, flownMaterial, tipMaterial, dropMaterial, riseMaterial];
  let trackVisible = true;

  // The recording stretches: one dashed band per clip, wider than the track so
  // it shows on both sides of it, and rebuilt whenever the track is.
  let clipRanges: readonly [number, number][] = [];
  let clipColour = options.colors.flown;
  let clipLines: Line2[] = [];
  const clipMaterial = lineMaterial(clipColour, 7, 0.85);
  clipMaterial.dashed = true;
  clipMaterial.dashSize = 6;
  clipMaterial.gapSize = 3;
  materials.push(clipMaterial);
  const fillClips = () => {
    for (const line of clipLines) {
      scene.remove(line);
      line.geometry.dispose();
    }
    clipLines = [];
    for (const [from, to] of clipRanges) {
      const points: number[] = [];
      for (let k = 0; k < vertices.length; k++) {
        const t = vertices[k].tMs;
        // The vertex either side of the stretch too, so a short clip between two
        // decimated vertices is still a segment and never nothing.
        const next = vertices[k + 1]?.tMs ?? Number.POSITIVE_INFINITY;
        const prev = vertices[k - 1]?.tMs ?? Number.NEGATIVE_INFINITY;
        if ((t >= from && t <= to) || (t < from && next > from) || (t > to && prev < to)) {
          points.push(local[k * 3], local[k * 3 + 1], local[k * 3 + 2]);
        }
      }
      if (points.length < 6) continue;
      const geometry = new LineGeometry();
      geometry.setPositions(points);
      const line = new Line2(geometry, clipMaterial);
      line.computeLineDistances();
      line.frustumCulled = false;
      line.visible = trackVisible;
      // Under the track, so the ink of the flown part stays on top.
      line.renderOrder = -1;
      scene.add(line);
      clipLines.push(line);
    }
  };

  // The aircraft: a half turn (see the header) around the body's own rotation.
  const frameFix = new THREE.Group();
  frameFix.rotation.y = HALF_TURN;
  const body = new THREE.Group();
  frameFix.add(body);
  const aircraft = new THREE.Group();
  aircraft.add(frameFix);
  aircraft.visible = false;
  scene.add(aircraft);

  const ready: Promise<'model' | 'fallback'> = (async () => {
    if (options.model) {
      try {
        body.add(await loadModel(options.model));
        return 'model' as const;
      } catch {
        // A model that does not load is the fallback, never an empty sky.
      }
    }
    body.add(fallbackAircraft(options.colors.aircraft));
    return 'fallback' as const;
  })();

  const camera = new THREE.Camera();
  let renderer: THREE.WebGLRenderer | null = null;
  let map: LibreMap | null = null;
  const lastMatrix = new THREE.Matrix4();
  let hasMatrix = false;
  let tMs = vertices.map((v) => v.tMs);

  function localOf(lat: number, lon: number): [number, number] {
    const m = MercatorCoordinate.fromLngLat([lon, lat], 0);
    return [(m.x - originMerc.x) / scale, (m.y - originMerc.y) / scale];
  }

  const layer: FlightLayer = {
    id: FLIGHT_LAYER_ID,
    type: 'custom',
    renderingMode: '3d',
    ready,
    onFrame: null,
    onAdd(m: LibreMap, gl: WebGLRenderingContext | WebGL2RenderingContext) {
      map = m;
      renderer = new THREE.WebGLRenderer({ canvas: m.getCanvas(), context: gl, antialias: true });
      renderer.autoClear = false;
    },
    render(gl, args) {
      if (!renderer) return;
      const w = gl.drawingBufferWidth;
      const h = gl.drawingBufferHeight;
      for (const material of materials) material.resolution.set(w, h);
      const m = new THREE.Matrix4().fromArray(
        args.defaultProjectionData.mainMatrix as unknown as number[],
      );
      camera.projectionMatrix = m.multiply(place);
      lastMatrix.copy(camera.projectionMatrix);
      hasMatrix = true;
      renderer.resetState();
      renderer.render(scene, camera);
      layer.onFrame?.();
    },
    onRemove() {
      scene.traverse((o) => {
        const mesh = o as THREE.Mesh;
        if (mesh.isMesh || (o as Line2).isLine2) {
          mesh.geometry?.dispose();
          const list = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
          for (const material of list) material?.dispose();
        }
      });
      renderer = null;
      map = null;
    },
    setPose(pose, t, pole, zoom) {
      if (!Number.isFinite(pose.lat) || !Number.isFinite(pose.lon)) {
        aircraft.visible = false;
        return;
      }
      const [x, z] = localOf(pose.lat, pose.lon);
      const y = Number.isFinite(pose.height) ? pose.height : 0;
      aircraft.visible = true;
      aircraft.position.set(x, y, z);
      aircraft.scale.setScalar(AIRCRAFT_SCREEN_PX * metresPerPixel(pose.lat, zoom));
      const r = bodyRotation(pose.pitch, pose.roll, pose.yaw);
      body.rotation.set(r.x, r.y, r.z, r.order);

      // The flown part: every whole segment whose far end is at or before now.
      let k = 0;
      while (k + 1 < tMs.length && tMs[k + 1] <= t) k++;
      (flown.geometry as LineGeometry).instanceCount = k;
      tipGeometry.setPositions([local[k * 3], local[k * 3 + 1], local[k * 3 + 2], x, y, z]);
      // The tip wears the colour of the segment it continues.
      tipMaterial.color.set(vertices[Math.min(vertices.length - 1, k + 1)]?.flown ?? '#000000');

      dropGeometry.setPositions([x, y, z, x, pole.bottom ?? y, z]);
      drop.visible = trackVisible && pole.bottom != null;
      if (pole.top != null && pole.top > y) {
        riseGeometry.setPositions([x, y, z, x, pole.top, z]);
        rise.computeLineDistances();
        rise.visible = trackVisible;
      } else {
        rise.visible = false;
      }
    },
    setTrack(next) {
      vertices = next;
      tMs = vertices.map((v) => v.tMs);
      localVertices();
      fillTrack();
      fillClips();
      map?.triggerRepaint();
    },
    setClips(clips, colour) {
      clipRanges = clips;
      clipColour = colour;
      clipMaterial.color.set(clipColour);
      fillClips();
      map?.triggerRepaint();
    },
    project(x, y, z) {
      if (!map || !hasMatrix) return null;
      const v = new THREE.Vector4(x, y, z, 1).applyMatrix4(lastMatrix);
      if (v.w <= 0) return null;
      const canvas = map.getCanvas();
      return [
        ((v.x / v.w + 1) / 2) * canvas.clientWidth,
        ((1 - v.y / v.w) / 2) * canvas.clientHeight,
      ];
    },
    localOf(lat, lon) {
      return localOf(lat, lon);
    },
    setGround(value) {
      if (!Number.isFinite(value) || value === groundM) return;
      groundM = value;
      composePlace();
    },
    setTrackVisible(visible) {
      trackVisible = visible;
      for (const line of [ahead, flown, tip, drop, ...clipLines]) line.visible = visible;
      if (!visible) rise.visible = false;
    },
    setColors(colors) {
      // The track's own colours come with it (`setTrack`); these are the rest.
      dropMaterial.color.set(colors.drop);
      riseMaterial.color.set(colors.drop);
    },
    screenPoints() {
      const out = new Float32Array(vertices.length * 2).fill(Number.NaN);
      if (!map) return out;
      const canvas = map.getCanvas();
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      const e = lastMatrix.elements;
      for (let k = 0; k < vertices.length; k++) {
        const x = local[k * 3];
        const y = local[k * 3 + 1];
        const z = local[k * 3 + 2];
        const cx = e[0] * x + e[4] * y + e[8] * z + e[12];
        const cy = e[1] * x + e[5] * y + e[9] * z + e[13];
        const cw = e[3] * x + e[7] * y + e[11] * z + e[15];
        if (cw <= 0) continue;
        out[k * 2] = ((cx / cw + 1) / 2) * width;
        out[k * 2 + 1] = ((1 - cy / cw) / 2) * height;
      }
      return out;
    },
    vertexTime(k) {
      return tMs[k];
    },
  };

  return layer;
}
