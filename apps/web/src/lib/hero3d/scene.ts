// SPDX-License-Identifier: AGPL-3.0-or-later
import * as THREE from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { bodyRotation } from '@/lib/aircraft3d/attitude';

/**
 * THE FRONT PAGE'S SKY (issue #275): an aircraft of the catalogue half drawn,
 * half built, over a slow mist and the operations console's horizon grid.
 *
 * The direction was chosen from sketches before a line of this was written —
 * `docs/decisiones/hero-bocetos/` keeps the nine of them and why each lost or
 * won. Framing of «esquema vivo», atmosphere of «cielo de operaciones».
 *
 * ## Why it is NOT `aircraft3d/studio.ts`
 *
 * That module is a product studio: a floor, a contact shadow, a turntable and a
 * gimbal rig driven by a flight log. This is a stage. It shares the one thing
 * that must agree — `attitude.ts`, the convention for pitch, roll and yaw — and
 * nothing else, because a hero that learns a studio trick (or the reverse) is
 * how two things with different jobs start to rot together.
 *
 * ## Everything that moves every frame runs on the GPU
 *
 * The mist is three `Points` layers whose drift is a `mod()` in the vertex
 * shader, so there is no per-particle work on the CPU at all; the grid is one
 * quad whose lines are a `fwidth` in the fragment shader. The CPU per frame is:
 * a few uniforms, the aircraft's pose, the camera, and four projected anchors.
 *
 * ## The «half built» look is two clipping planes, not two models
 *
 * The solid airframe is clipped to world `x <= seam` and its sharp edges —
 * `EdgesGeometry`, which is what reads as a technical drawing, where a full
 * triangle wireframe of 54k triangles reads as noise — to `x >= seam`. A third
 * copy of the edges, clipped to a thin slab around the seam, is the bright scan
 * line. The intro sweeps the seam from «all drawing» to its resting place, which
 * is the whole «power on» of the page and costs one uniform per frame.
 *
 * ## It degrades, and the caller is told why
 *
 * `onDegrade` fires once when the device cannot hold the frame (median frame
 * time over two seconds past `DEGRADE_MS`) or the WebGL context is lost. The
 * stage then puts the poster back and calls `dispose()`: a hero that stutters
 * is worse than a still one.
 */

/** Parts of the airframe the stage annotates, and one point of sky. */
export type AnchorId = 'battery' | 'camera' | 'arm' | 'sky';

export interface AnchorPoint {
  id: AnchorId;
  /** Host-relative CSS pixels. */
  x: number;
  y: number;
  /** In front of the camera and inside the host. */
  visible: boolean;
}

export type Layout = 'wide' | 'narrow';

export interface HeroSceneOptions {
  /** The first frame with the aircraft is on screen. */
  onReady?: () => void;
  /** The device cannot hold the frame; the caller falls back to the poster. */
  onDegrade?: (reason: 'frame-time' | 'context-lost') => void;
  /** Every rendered frame, the anchors projected to host pixels. */
  onAnchors?: (points: AnchorPoint[]) => void;
  /** Seconds the seam takes to sweep in. 0 renders the resting state at once. */
  introSeconds?: number;
}

export interface HeroScene {
  load(url: string): Promise<void>;
  /** Pointer position over the hero, each axis in -1…1. */
  setPointer(nx: number, ny: number): void;
  /** How far the hero has scrolled out of view, 0…1. */
  setScroll(t: number): void;
  setLayout(layout: Layout): void;
  /**
   * One synchronous frame in the RESTING state, with no `requestAnimationFrame`:
   * the posters are rendered from this, so they are the scene's own framing and
   * not a screenshot someone lined up by hand. Works in a hidden tab.
   */
  renderStill(): HTMLCanvasElement;
  /** Stop the loop (off screen, tab hidden) without losing anything. */
  pause(): void;
  resume(): void;
  dispose(): void;
}

/**
 * Where each anchor sits, in the glTF scene space of `hero-inspire-2.glb`.
 *
 * Read off the SOURCE with `@gltf-transform/core`'s `getBounds` on 2026-09-22,
 * per named node — `Battery_LowPoly3`, `Camera_LowPoly`, `Motor_LowPoly2` —
 * before `gltf-transform optimize` joined every mesh sharing a material and the
 * names went with it. The optimiser keeps positions in the same scene space, so
 * these still land on the parts; the battery anchor is lifted to the top of its
 * box so the dot sits on the cover and not inside the body.
 */
const ANCHORS_IN_MODEL: Record<AnchorId, [number, number, number]> = {
  battery: [0.031, 0.139, 0.122],
  camera: [-0.011, -0.147, -0.189],
  arm: [-0.297, 0.013, -0.256],
  sky: [0, 0.42, 0],
};

/**
 * The file's nose points to -Z (the gimbal hangs there, the battery sits at +Z),
 * and `attitude.ts` assumes +Z. Half a turn, the same reading the worker's nose
 * detector gave (−178°) without clearing its own confidence threshold.
 */
const MODEL_YAW = Math.PI;

/** Resting seam, in world X of the unit-sized aircraft: a little more built than drawn. */
/** The posters' aspects (2560x1440 and 1170x1800): the live crop copies them. */
const POSTER_WIDE = 16 / 9;
const POSTER_NARROW = 1170 / 1800;

const SEAM_REST = 0.06;
/** Where the intro starts: everything drawn. */
const SEAM_START = -0.75;
/** Half the width of the bright scan line. */
const SEAM_GLOW = 0.012;

/** Median frame time, in ms, past which the stage gives up. ~30 fps. */
const DEGRADE_MS = 34;
/** Frames skipped after load (shader compile, texture upload) and then measured. */
const SAMPLE_SKIP = 20;
const SAMPLE_COUNT = 120;

/** Cold rim, `--info` of the brand; warm key opposite it. The palette is otherwise achromatic. */
const RIM = 0x60b0ff;
const KEY = 0xffe4c8;
const MIST = 0xa9bbd2;
const GRID = 0x6f8198;
const EDGE = 0x7ab8ff;
const SEAM = 0xd6ecff;
/** `--background` in the dark theme, `oklch(0.145 0 0)`: Tailwind's neutral-950. */
const BACKGROUND = 0x0a0a0a;

const RAD = Math.PI / 180;

export function createHeroScene(host: HTMLElement, options: HeroSceneOptions = {}): HeroScene {
  const renderer = new THREE.WebGLRenderer({
    antialias: true,
    alpha: true,
    powerPreference: 'high-performance',
  });
  // 1.5 and not the device's 2 or 3: the canvas is full-bleed, and past 1.5 the
  // fill cost grows with the square while the eye stops telling them apart.
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.localClippingEnabled = true;
  renderer.setClearColor(0x000000, 0);
  const canvas = renderer.domElement;
  canvas.style.display = 'block';
  canvas.style.width = '100%';
  canvas.style.height = '100%';
  host.appendChild(canvas);

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  // Low on purpose: the room gives the metal something to reflect, the two
  // directional lights do the drawing.
  scene.environmentIntensity = 0.35;

  const camera = new THREE.PerspectiveCamera(30, 1, 0.05, 60);

  const key = new THREE.DirectionalLight(KEY, 2.4);
  key.position.set(-2.4, 0.6, 2.2);
  scene.add(key);
  const rim = new THREE.DirectionalLight(RIM, 4.2);
  rim.position.set(1.2, 2.2, -2.6);
  scene.add(rim);
  scene.add(new THREE.AmbientLight(0x9aa8bb, 0.12));

  // --- the seam: two world planes that share one number ---------------------
  const solidPlane = new THREE.Plane(new THREE.Vector3(-1, 0, 0), SEAM_START);
  const edgePlane = new THREE.Plane(new THREE.Vector3(1, 0, 0), -SEAM_START);
  const glowLow = new THREE.Plane(new THREE.Vector3(1, 0, 0), -(SEAM_START - SEAM_GLOW));
  const glowHigh = new THREE.Plane(new THREE.Vector3(-1, 0, 0), SEAM_START + SEAM_GLOW);
  function setSeam(x: number) {
    solidPlane.constant = x;
    edgePlane.constant = -x;
    glowLow.constant = -(x - SEAM_GLOW);
    glowHigh.constant = x + SEAM_GLOW;
  }

  // --- mist -----------------------------------------------------------------
  const mist = new THREE.Group();
  scene.add(mist);
  const mistMaterials: THREE.ShaderMaterial[] = [];
  const layers = [
    // count, x span, y range, z range, size range, speed
    { n: 1500, span: 14, y: [-1.05, -0.5], z: [-4.5, -0.4], size: [0.05, 0.14], speed: 0.05 },
    { n: 1100, span: 12, y: [-0.85, -0.32], z: [-1.6, 1.4], size: [0.04, 0.11], speed: 0.08 },
    { n: 900, span: 22, y: [-0.35, 0.8], z: [-10, -5.5], size: [0.14, 0.32], speed: 0.03 },
  ] as const;
  const pixelRatio = renderer.getPixelRatio();
  for (const [i, layer] of layers.entries()) {
    const positions = new Float32Array(layer.n * 3);
    const sizes = new Float32Array(layer.n);
    const seeds = new Float32Array(layer.n);
    // A fixed generator, so a reload paints the same sky and the poster matches.
    let s = 1337 + i * 7919;
    const rnd = () => {
      s = (s * 16807) % 2147483647;
      return (s - 1) / 2147483646;
    };
    for (let p = 0; p < layer.n; p++) {
      positions[p * 3] = (rnd() - 0.5) * layer.span;
      // Squared towards the lower bound: the mist thickens downwards, like a deck.
      positions[p * 3 + 1] = layer.y[0] + (layer.y[1] - layer.y[0]) * rnd() ** 1.6;
      positions[p * 3 + 2] = layer.z[0] + (layer.z[1] - layer.z[0]) * rnd();
      sizes[p] = layer.size[0] + (layer.size[1] - layer.size[0]) * rnd();
      seeds[p] = rnd();
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    geometry.setAttribute('aSize', new THREE.BufferAttribute(sizes, 1));
    geometry.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 1));
    const material = new THREE.ShaderMaterial({
      uniforms: {
        uTime: { value: 0 },
        uSpeed: { value: layer.speed },
        uSpan: { value: layer.span },
        uPixelRatio: { value: pixelRatio },
        uOpacity: { value: 0 },
        uColor: { value: new THREE.Color(MIST) },
      },
      vertexShader: /* glsl */ `
        attribute float aSize;
        attribute float aSeed;
        uniform float uTime, uSpeed, uSpan, uPixelRatio, uOpacity;
        varying float vAlpha;
        void main() {
          vec3 p = position;
          p.x = mod(p.x + uTime * uSpeed * (0.6 + aSeed * 0.8) + uSpan * 0.5, uSpan) - uSpan * 0.5;
          p.y += sin(uTime * 0.2 + aSeed * 6.2831) * 0.02;
          vec4 mv = modelViewMatrix * vec4(p, 1.0);
          gl_Position = projectionMatrix * mv;
          gl_PointSize = aSize * uPixelRatio * (320.0 / -mv.z);
          float edge = 1.0 - smoothstep(uSpan * 0.36, uSpan * 0.5, abs(p.x));
          float depth = smoothstep(13.0, 1.8, -mv.z);
          vAlpha = uOpacity * edge * depth * (0.3 + aSeed * 0.7);
        }`,
      fragmentShader: /* glsl */ `
        uniform vec3 uColor;
        varying float vAlpha;
        void main() {
          float d = length(gl_PointCoord - 0.5);
          float a = smoothstep(0.5, 0.0, d);
          gl_FragColor = vec4(uColor, a * a * vAlpha * 0.24);
        }`,
      transparent: true,
      depthWrite: false,
    });
    mistMaterials.push(material);
    mist.add(new THREE.Points(geometry, material));
  }

  // --- horizon grid ---------------------------------------------------------
  const gridMaterial = new THREE.ShaderMaterial({
    uniforms: {
      uColor: { value: new THREE.Color(GRID) },
      uOpacity: { value: 0 },
      uCell: { value: 0.5 },
    },
    vertexShader: /* glsl */ `
      varying vec3 vWorld;
      void main() {
        vec4 w = modelMatrix * vec4(position, 1.0);
        vWorld = w.xyz;
        gl_Position = projectionMatrix * viewMatrix * w;
      }`,
    fragmentShader: /* glsl */ `
      uniform vec3 uColor;
      uniform float uOpacity, uCell;
      varying vec3 vWorld;
      void main() {
        vec2 g = vWorld.xz / uCell;
        vec2 grid = abs(fract(g - 0.5) - 0.5) / fwidth(g);
        float line = 1.0 - min(min(grid.x, grid.y), 1.0);
        float fade = smoothstep(13.0, 1.2, length(vWorld.xz - cameraPosition.xz));
        gl_FragColor = vec4(uColor, line * fade * uOpacity * 0.55);
      }`,
    transparent: true,
    depthWrite: false,
  });
  const grid = new THREE.Mesh(new THREE.PlaneGeometry(60, 60), gridMaterial);
  grid.rotation.x = -Math.PI / 2;
  grid.position.y = -1.2;
  scene.add(grid);

  // --- the aircraft ---------------------------------------------------------
  const pose = new THREE.Group(); // attitude and float
  const inner = new THREE.Group(); // the file's own yaw offset
  inner.rotation.y = MODEL_YAW;
  pose.add(inner);
  scene.add(pose);
  const anchors = new Map<AnchorId, THREE.Object3D>();
  const disposables: { dispose(): void }[] = [];

  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);

  function adopt(root: THREE.Object3D) {
    // Anchors join the file's own scene space BEFORE it is framed, so they ride
    // every transform the model gets from here on.
    for (const [id, [x, y, z]] of Object.entries(ANCHORS_IN_MODEL) as [
      AnchorId,
      [number, number, number],
    ][]) {
      const a = new THREE.Object3D();
      a.position.set(x, y, z);
      root.add(a);
      anchors.set(id, a);
    }

    // Unit size, centred on the origin: the camera numbers below assume it.
    const box = new THREE.Box3().setFromObject(root);
    const size = box.getSize(new THREE.Vector3());
    const centre = box.getCenter(new THREE.Vector3());
    const scale = 1 / (Math.max(size.x, size.y, size.z) || 1);
    root.scale.setScalar(scale);
    root.position.copy(centre.multiplyScalar(-scale));

    const edgeMaterial = new THREE.LineBasicMaterial({
      color: EDGE,
      transparent: true,
      opacity: 0.55,
      depthWrite: false,
      clippingPlanes: [edgePlane],
    });
    const glowMaterial = new THREE.LineBasicMaterial({
      color: SEAM,
      transparent: true,
      opacity: 0.95,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      clippingPlanes: [glowLow, glowHigh],
    });
    disposables.push(edgeMaterial, glowMaterial);

    const meshes: THREE.Mesh[] = [];
    root.traverse((o) => {
      if ((o as THREE.Mesh).isMesh) meshes.push(o as THREE.Mesh);
    });
    for (const mesh of meshes) {
      const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const m of materials) {
        m.clippingPlanes = [solidPlane];
        m.needsUpdate = true;
      }
      // 22°: the panel breaks and the arm tubes survive; the curved shell's
      // tessellation does not, which is what keeps the drawing clean.
      const edges = new THREE.EdgesGeometry(mesh.geometry, 22);
      disposables.push(edges);
      mesh.add(new THREE.LineSegments(edges, edgeMaterial));
      mesh.add(new THREE.LineSegments(edges, glowMaterial));
    }
    inner.add(root);
  }

  // --- camera and layout ----------------------------------------------------
  let layout: Layout = 'wide';
  const target = new THREE.Vector3();
  const pointer = { x: 0, y: 0, sx: 0, sy: 0 };
  let scroll = 0;

  function placeCamera() {
    const wide = layout === 'wide';
    // Wide: the aircraft sits right of the headline, shifted by the LENS
    // (`filmOffset`) rather than by aiming at empty air, so the perspective stays
    // a straight three-quarter view. Narrow: centred and low, headline above.
    camera.filmOffset = wide ? -7.0 : 0;
    const distance = wide ? 2.15 : 3.2;
    const azimuth = (wide ? 26 : 18) * RAD + pointer.sx * 7 * RAD;
    const elevation = (wide ? 11 : 14) * RAD + pointer.sy * 4 * RAD;
    target.set(0, wide ? 0.02 : 0.42, 0);
    camera.position.set(
      target.x + distance * Math.sin(azimuth) * Math.cos(elevation),
      target.y + distance * Math.sin(elevation) + scroll * 0.25,
      target.z + distance * Math.cos(azimuth) * Math.cos(elevation),
    );
    camera.lookAt(target);
    camera.updateProjectionMatrix();
  }

  /**
   * The live stage crops EXACTLY like the poster under it, so the crossfade
   * cannot move the aircraft. The poster is `object-cover` — `object-right`
   * (right edge, centred vertically) from `md`, `object-bottom` (centred, bottom
   * edge) below — over a raster rendered at a fixed aspect. So the camera
   * renders that same fixed-aspect frame and `setViewOffset` cuts out the part
   * the box shows, the way the browser crops the image. At the poster's own
   * size (`renderStill`) the offset is the whole frame, which is why the two
   * agree by construction rather than by tuning.
   */
  function resize() {
    const { clientWidth: w, clientHeight: h } = host;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    const wide = layout === 'wide';
    const posterAspect = wide ? POSTER_WIDE : POSTER_NARROW;
    let fullW = w;
    let fullH = h;
    let x = 0;
    let y = 0;
    if (w / h < posterAspect) {
      fullW = h * posterAspect;
      x = wide ? fullW - w : (fullW - w) / 2;
    } else {
      fullH = w / posterAspect;
      y = wide ? (fullH - h) / 2 : fullH - h;
    }
    camera.aspect = fullW / fullH;
    camera.setViewOffset(fullW, fullH, x, y, w, h);
    placeCamera();
  }
  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(host);
  resize();

  // --- loop -----------------------------------------------------------------
  const intro = options.introSeconds ?? 1.8;
  let loaded = false;
  let loadedAt = 0;
  let running = true;
  let disposed = false;
  let frame = 0;
  let last = performance.now();
  let clock = 0;
  const samples: number[] = [];
  let degraded = false;
  const projected: AnchorPoint[] = [];
  const v = new THREE.Vector3();

  function ease(t: number) {
    return t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2;
  }

  function degrade(reason: 'frame-time' | 'context-lost') {
    if (degraded) return;
    degraded = true;
    options.onDegrade?.(reason);
  }

  canvas.addEventListener('webglcontextlost', () => degrade('context-lost'));

  function step(now: number) {
    if (disposed) return;
    const dtMs = now - last;
    last = now;
    const dt = Math.min(dtMs / 1000, 0.05);
    clock += dt;

    // Pointer follows with a frame-rate-independent lag.
    const k = 1 - Math.exp(-dt * 5);
    pointer.sx += (pointer.x - pointer.sx) * k;
    pointer.sy += (pointer.y - pointer.sy) * k;

    if (loaded) {
      const since = clock - loadedAt;
      const p = intro > 0 ? Math.min(since / intro, 1) : 1;
      setSeam(SEAM_START + (SEAM_REST - SEAM_START) * ease(p));
      const fade = intro > 0 ? Math.min(since / (intro * 0.8), 1) : 1;
      for (const m of mistMaterials) {
        m.uniforms.uTime.value = clock;
        m.uniforms.uOpacity.value = fade;
      }
      gridMaterial.uniforms.uOpacity.value = fade;

      // A hover that breathes, and a forward lean as the page scrolls away.
      const pitch = -14 * scroll + Math.sin(clock * 0.5) * 0.8;
      const roll = Math.sin(clock * 0.6) * 1.2;
      const r = bodyRotation(pitch, roll, 0);
      pose.rotation.set(r.x, r.y, r.z, r.order);
      pose.position.y = Math.sin(clock * 0.9) * 0.012 + scroll * 0.18;
    }

    placeCamera();
    renderer.render(scene, camera);

    if (loaded && options.onAnchors) {
      const w = host.clientWidth;
      const h = host.clientHeight;
      projected.length = 0;
      for (const [id, obj] of anchors) {
        obj.getWorldPosition(v);
        v.project(camera);
        const x = (v.x * 0.5 + 0.5) * w;
        const y = (-v.y * 0.5 + 0.5) * h;
        projected.push({ id, x, y, visible: v.z < 1 && x > 0 && x < w && y > 0 && y < h });
      }
      options.onAnchors(projected);
    }

    if (loaded) {
      frame++;
      if (frame === 1) options.onReady?.();
      if (frame > SAMPLE_SKIP && samples.length < SAMPLE_COUNT) {
        samples.push(dtMs);
        if (samples.length === SAMPLE_COUNT) {
          const sorted = [...samples].sort((a, b) => a - b);
          if (sorted[Math.floor(sorted.length / 2)] > DEGRADE_MS) degrade('frame-time');
        }
      }
    }
    if (running) requestAnimationFrame(step);
  }
  requestAnimationFrame(step);

  return {
    async load(url) {
      const gltf = await loader.loadAsync(url);
      if (disposed) return;
      adopt(gltf.scene);
      loaded = true;
      loadedAt = clock;
    },
    setPointer(nx, ny) {
      pointer.x = Math.max(-1, Math.min(1, nx));
      pointer.y = Math.max(-1, Math.min(1, ny));
    },
    setScroll(t) {
      scroll = Math.max(0, Math.min(1, t));
    },
    setLayout(next) {
      layout = next;
      // The crop depends on which poster is underneath, so the whole frame is
      // recomputed, not just the camera's position.
      resize();
    },
    renderStill() {
      if (!loaded) throw new Error('renderStill() before load()');
      pointer.x = pointer.y = pointer.sx = pointer.sy = 0;
      scroll = 0;
      setSeam(SEAM_REST);
      for (const m of mistMaterials) {
        m.uniforms.uTime.value = 0;
        m.uniforms.uOpacity.value = 1;
      }
      gridMaterial.uniforms.uOpacity.value = 1;
      const r = bodyRotation(0, 0, 0);
      pose.rotation.set(r.x, r.y, r.z, r.order);
      pose.position.y = 0;
      placeCamera();
      // Opaque, on the brand's dark `--background` (neutral-950): the image
      // pipeline strips the alpha channel of every raster it derives, and a
      // transparent still would come out pure black behind the headline.
      renderer.setClearColor(BACKGROUND, 1);
      renderer.render(scene, camera);
      renderer.setClearColor(0x000000, 0);
      return canvas;
    },
    pause() {
      running = false;
    },
    resume() {
      if (running || disposed) return;
      running = true;
      // A long pause must not arrive as one enormous frame, nor count against
      // the frame-time sample.
      last = performance.now();
      requestAnimationFrame(step);
    },
    dispose() {
      disposed = true;
      running = false;
      resizeObserver.disconnect();
      scene.traverse((o) => {
        const mesh = o as THREE.Mesh;
        mesh.geometry?.dispose();
        const material = mesh.material;
        if (Array.isArray(material)) for (const m of material) m.dispose();
        else material?.dispose();
      });
      for (const d of disposables) d.dispose();
      pmrem.dispose();
      renderer.dispose();
      canvas.remove();
    },
  };
}
