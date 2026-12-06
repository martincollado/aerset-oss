// SPDX-License-Identifier: AGPL-3.0-or-later
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { bodyRotation, gimbalRotationX } from './attitude.ts';
import type { AircraftModel3D } from './models.ts';

/**
 * A PRODUCT STUDIO for one aircraft: the renderer, the light, the floor and the
 * rig, behind a handful of verbs the two screens call.
 *
 * This module is the only one that imports three.js, and both screens reach it
 * through a dynamic `import()`, so three.js (about 600 KB minified) is a chunk of
 * its own that loads when a viewer is on screen and never otherwise.
 *
 * ## The light is a ROOM, not a file
 *
 * A studio look is mostly reflections: a matte grey airframe reads as plastic
 * only when there is a soft, bright environment for it to reflect. three.js ships
 * `RoomEnvironment` — a procedural softbox room — and the PMREM generator turns
 * it into the environment map the physically-based materials sample. That buys
 * the product-shot look with ZERO bytes downloaded, where an HDRI is a few MB
 * per viewer. On top of it: a key light that casts the one shadow, a cool fill
 * from the other side, and a rim from behind to separate the silhouette from
 * the card. ACES tone mapping and sRGB output, which is what every reference
 * render is judged under.
 *
 * ## The floor is a shadow and nothing else
 *
 * `ShadowMaterial` draws the shadow the key light casts and is transparent
 * everywhere else, so the aircraft sits on the card's own background (the
 * canvas is `alpha: true`) and follows the theme without a single colour
 * written here. What the shadow buys is contact: without it a model on a
 * transparent canvas floats.
 *
 * ## What it does NOT do
 *
 * It never decides an angle: attitude comes in as degrees from the log and is
 * turned into a rotation by `attitude.ts`, which is tested without a renderer.
 * And it draws only while it is on screen and only while the tab is visible
 * (an `IntersectionObserver` gates the loop), because the replay screen already
 * runs a map and six charts and a fourth `requestAnimationFrame` under the fold
 * is what turns a cockpit into a space heater.
 */
export interface Studio {
  /** Pitch, roll and yaw in the log's degrees. `NaN` draws level on that axis. */
  setAttitude(pitchDeg: number, rollDeg: number, yawDeg: number): void;
  /** The gimbal's pitch in the log's degrees (−90 straight down). */
  setGimbal(pitchDeg: number): void;
  /** Loads the file; resolves once it is in the scene and framed. */
  load(model: AircraftModel3D): Promise<void>;
  dispose(): void;
}

export interface StudioOptions {
  /** Turntable: the camera orbits slowly on its own. For the catalogue. */
  autoRotate?: boolean;
  /** Whether the reader may orbit with the pointer. */
  interactive?: boolean;
}

export function createStudio(container: HTMLElement, options: StudioOptions = {}): Studio {
  const reducedMotion =
    typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const renderer = new THREE.WebGLRenderer({
    antialias: true,
    alpha: true,
    powerPreference: 'low-power',
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  // `PCFShadowMap` and not `PCFSoftShadowMap`: three 0.186 removed the soft one
  // and falls back to this one with a console warning, so the picture is the
  // same and only the warning goes.
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.setClearColor(0x000000, 0);
  renderer.domElement.style.display = 'block';
  renderer.domElement.style.width = '100%';
  renderer.domElement.style.height = '100%';
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.9;

  const camera = new THREE.PerspectiveCamera(32, 1, 0.01, 50);

  const key = new THREE.DirectionalLight(0xffffff, 2.2);
  key.position.set(0.6, 1.2, 0.9);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.radius = 4;
  key.shadow.bias = -0.0002;
  scene.add(key);
  const fill = new THREE.DirectionalLight(0xdbe6ff, 0.7);
  fill.position.set(-1, 0.6, 0.4);
  scene.add(fill);
  const rim = new THREE.DirectionalLight(0xffffff, 1.1);
  rim.position.set(0.2, 0.8, -1.2);
  scene.add(rim);

  const floor = new THREE.Mesh(
    new THREE.CircleGeometry(1, 64),
    new THREE.ShadowMaterial({ opacity: 0.28, transparent: true }),
  );
  floor.rotation.x = -Math.PI / 2;
  floor.receiveShadow = true;
  scene.add(floor);

  /** The body: what the attitude rotates. Its child `frame` carries the file's
   *  own normalisation (centre, floor, yaw offset), so the body's rotation is
   *  exactly the one `attitude.ts` computes and nothing else. */
  const body = new THREE.Group();
  const frame = new THREE.Group();
  body.add(frame);
  scene.add(body);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.enablePan = false;
  controls.enabled = options.interactive ?? true;
  controls.autoRotate = (options.autoRotate ?? false) && !reducedMotion;
  controls.autoRotateSpeed = 0.8;
  controls.minPolarAngle = 0.25;
  controls.maxPolarAngle = Math.PI / 2 - 0.05;

  let gimbal: THREE.Group | null = null;
  let disposed = false;
  let onScreen = true;
  let raf = 0;

  const resize = () => {
    const w = container.clientWidth;
    const h = container.clientHeight;
    if (w === 0 || h === 0) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  };
  const ro = new ResizeObserver(resize);
  ro.observe(container);
  resize();

  const io = new IntersectionObserver(
    (entries) => {
      onScreen = entries.some((e) => e.isIntersecting);
      if (onScreen && !raf) tick();
    },
    { threshold: 0.05 },
  );
  io.observe(container);

  const tick = () => {
    raf = 0;
    if (disposed) return;
    controls.update();
    renderer.render(scene, camera);
    if (onScreen && !document.hidden) raf = requestAnimationFrame(tick);
  };
  const onVisibility = () => {
    if (!document.hidden && onScreen && !raf) tick();
  };
  document.addEventListener('visibilitychange', onVisibility);
  tick();

  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);

  return {
    setAttitude(pitchDeg, rollDeg, yawDeg) {
      const r = bodyRotation(pitchDeg, rollDeg, yawDeg);
      body.rotation.set(r.x, r.y, r.z, r.order);
    },
    setGimbal(pitchDeg) {
      if (gimbal) gimbal.rotation.x = gimbalRotationX(pitchDeg);
    },
    async load(model) {
      const gltf = await loader.loadAsync(model.url);
      if (disposed) return;
      const root = gltf.scene;
      root.traverse((o) => {
        if ((o as THREE.Mesh).isMesh) {
          o.castShadow = true;
          o.receiveShadow = false;
        }
      });

      // Normalise: yaw so the nose is +Z, centre on X/Z, feet on Y = 0.
      frame.clear();
      const inner = new THREE.Group();
      inner.rotation.y = model.yawOffset;
      inner.add(root);
      const box = new THREE.Box3().setFromObject(inner);
      const centre = box.getCenter(new THREE.Vector3());
      inner.position.set(-centre.x, -box.min.y, -centre.z);
      frame.add(inner);

      // NO RIG (2026-09-21, the owner's decision): the file is shown AS IT IS.
      // Two attempts at spinning the propellers — by node name, then by
      // geometry — spun the wrong parts on the served file and, when they got
      // the right ones, «rompía por completo el modelo». Nothing in a glTF
      // says «this is a propeller», the optimiser joins meshes by material,
      // and a feature that has to guess which mesh to turn is worth less than
      // an aircraft that looks like the aircraft. The gimbal is not
      // articulated either: there is no shape a camera has that a leg does not.
      gimbal = null;

      // Frame the camera on the aircraft's FOOTPRINT and not on its bounding
      // sphere: a multirotor is a flat cross, so the sphere is all diagonal and
      // fitting it leaves the airframe at a quarter of the box (measured: the
      // Mini 3 Pro filled ~25 % of the width on the first try). Fit the widest
      // horizontal extent to ~70 % of the view, whichever of width or height
      // binds at this aspect, from the front-left and above.
      const sphere = box.getBoundingSphere(new THREE.Sphere());
      const size = box.getSize(new THREE.Vector3());
      const extent = Math.max(size.x, size.z) * 1.1;
      const vfov = (camera.fov * Math.PI) / 180;
      const hfov = 2 * Math.atan(Math.tan(vfov / 2) * camera.aspect);
      const dist = Math.max(
        extent / 2 / Math.tan(hfov / 2) / 0.7,
        (extent * 0.6) / 2 / Math.tan(vfov / 2) / 0.7,
        sphere.radius * 1.2,
      );
      const target = new THREE.Vector3(0, (box.max.y - box.min.y) * 0.45, 0);
      camera.position.set(-dist * 0.72, dist * 0.5, dist * 0.6).add(target);
      camera.near = dist / 100;
      camera.far = dist * 20;
      camera.updateProjectionMatrix();
      controls.target.copy(target);
      controls.minDistance = dist * 0.5;
      controls.maxDistance = dist * 2.5;
      controls.update();
      floor.scale.setScalar(sphere.radius * 2.2);
      key.shadow.camera.left = key.shadow.camera.bottom = -sphere.radius * 2;
      key.shadow.camera.right = key.shadow.camera.top = sphere.radius * 2;
      key.shadow.camera.near = 0.01;
      key.shadow.camera.far = 6;
      key.shadow.camera.updateProjectionMatrix();
      if (!raf && onScreen) tick();
    },
    dispose() {
      disposed = true;
      if (raf) cancelAnimationFrame(raf);
      document.removeEventListener('visibilitychange', onVisibility);
      ro.disconnect();
      io.disconnect();
      controls.dispose();
      pmrem.dispose();
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.isMesh) {
          m.geometry?.dispose();
          const mats = Array.isArray(m.material) ? m.material : [m.material];
          for (const mat of mats) {
            for (const v of Object.values(mat)) if (v instanceof THREE.Texture) v.dispose();
            mat.dispose();
          }
        }
      });
      renderer.dispose();
      renderer.domElement.remove();
    },
  };
}
