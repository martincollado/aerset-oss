// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The assigned aircraft's catalogue model, standing at the planned height over the
 * take-off point, as a MapLibre custom layer drawn by three.js (issue #292).
 *
 * three.js is already the hero's and the catalogue viewer's dependency (#273,
 * #275), so this adds no package — but it is ~160 KB gzip of chunk, which is why
 * this module is only `import()`ed when the aircraft layer is switched on, after
 * the relief and the zones have painted, and never on a phone (`view.ts`).
 *
 * ## It is drawn BIG on purpose, and the legend says so
 *
 * A consumer drone is 30-50 cm across: at the scale of a 3 km scene it would be a
 * pixel. The model is normalised to `spanM` metres across its widest horizontal
 * extent, so it reads as «the aircraft is here, at this height» and never as a
 * measurement of its size.
 *
 * ## It does not animate
 *
 * No `triggerRepaint` loop: the model is still, so it is drawn when MapLibre
 * draws — when somebody moves the camera. A layer that repaints every frame on its
 * own is the heaviness this view was asked not to have.
 */

import { type CustomLayerInterface, type Map as LibreMap, MercatorCoordinate } from 'maplibre-gl';
import * as THREE from 'three';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { AircraftModel3D } from '@/lib/aircraft3d/models';

export interface AircraftLayerOptions {
  lon: number;
  lat: number;
  /** Metres above sea level: the terrain under the point plus the planned height. */
  altitudeM: number;
  model: AircraftModel3D;
  spanM: number;
}

export async function createAircraftLayer(
  options: AircraftLayerOptions,
): Promise<CustomLayerInterface> {
  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  const gltf = await loader.loadAsync(options.model.url);

  // Normalise: nose along +Z (the catalogue's own yaw offset), centred, and
  // `spanM` metres across its widest horizontal side.
  const inner = new THREE.Group();
  inner.rotation.y = options.model.yawOffset;
  inner.add(gltf.scene);
  const box = new THREE.Box3().setFromObject(inner);
  const size = box.getSize(new THREE.Vector3());
  const centre = box.getCenter(new THREE.Vector3());
  inner.position.set(-centre.x, -centre.y, -centre.z);
  const holder = new THREE.Group();
  holder.add(inner);
  holder.scale.setScalar(options.spanM / Math.max(size.x, size.z, 1e-6));

  const scene = new THREE.Scene();
  scene.add(holder);
  scene.add(new THREE.AmbientLight(0xffffff, 1.4));
  const key = new THREE.DirectionalLight(0xffffff, 1.6);
  key.position.set(0.5, 1, 0.8);
  scene.add(key);

  const origin = MercatorCoordinate.fromLngLat([options.lon, options.lat], options.altitudeM);
  const scale = origin.meterInMercatorCoordinateUnits();
  // three.js is Y-up; the map is Z-up: a quarter turn about X.
  const place = new THREE.Matrix4()
    .makeTranslation(origin.x, origin.y, origin.z)
    .scale(new THREE.Vector3(scale, -scale, scale))
    .multiply(new THREE.Matrix4().makeRotationX(Math.PI / 2));

  const camera = new THREE.Camera();
  let renderer: THREE.WebGLRenderer | null = null;

  return {
    id: 'escena-aeronave',
    type: 'custom',
    renderingMode: '3d',
    onAdd(map: LibreMap, gl: WebGLRenderingContext | WebGL2RenderingContext) {
      renderer = new THREE.WebGLRenderer({ canvas: map.getCanvas(), context: gl, antialias: true });
      renderer.autoClear = false;
    },
    render(_gl, args) {
      if (!renderer) return;
      const m = new THREE.Matrix4().fromArray(
        args.defaultProjectionData.mainMatrix as unknown as number[],
      );
      camera.projectionMatrix = m.multiply(place);
      renderer.resetState();
      renderer.render(scene, camera);
    },
    onRemove() {
      // The context is MapLibre's: nothing to dispose but our own objects.
      scene.traverse((o) => {
        const mesh = o as THREE.Mesh;
        if (mesh.isMesh) {
          mesh.geometry?.dispose();
          const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
          for (const material of materials) material.dispose();
        }
      });
      renderer = null;
    },
  };
}
