// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef, useState } from 'react';
import type { AnchorId, AnchorPoint, HeroScene, Layout } from '@/lib/hero3d/scene';
import type { HomeHeroStageMessages } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

/**
 * The hero's 3D stage (issue #275): a POSTER that is always there, and the live
 * scene on top of it only when the device has earned it.
 *
 * ## The poster is not the fallback, it is the first paint
 *
 * three.js is ~600 KB the front page never paid for before. So the page paints
 * the poster —two rasters derived at build time, a wide one and a narrow one,
 * rendered FROM the scene (`?hero-still` in development) so they are its exact
 * framing— and three.js is imported after `load` and on idle, behind the gates
 * below. The headline stays the largest paint; the stage never moves a pixel of
 * layout (it is `absolute inset-0`), so it costs nothing to CLS either.
 *
 * ## The gates, each one a reason to stay on the poster
 *
 * - narrower than `md`: a phone gets the narrow poster and keeps its battery;
 * - `prefers-reduced-motion`: the whole point of the stage is motion;
 * - `Save-Data`, or `deviceMemory` under 4 GB;
 * - no WebGL2.
 *
 * And one gate that only a running scene can answer: `onDegrade`, when the
 * median frame time says the device cannot hold it. Then the poster comes back.
 *
 * ## The callouts are HTML on purpose
 *
 * Real text, in the page's language and fonts, that a translation reaches and a
 * screen reader could — where text drawn into the canvas would be pixels. The
 * scene only reports where each anchor lands; this file places the four labels
 * by writing `transform` on refs, never through React state, because a
 * `setState` sixty times a second is a re-render sixty times a second.
 *
 * ## The credit is a licence obligation
 *
 * The aircraft is «DJI Inspire 2» by Leon Heytens under CC BY 4.0 — a clean
 * model, chosen over DJI's own files because this is the most public surface we
 * have (`docs/decisiones/modelos-3d-de-dji.md`). CC BY asks for the title, the
 * author and the licence wherever the work is shown, and a poster rendered from
 * it is the work shown, so the credit is printed in BOTH states — by the section, see `HeroCredit`.
 */

export interface HeroPoster {
  /** `srcset` strings, AVIF first. */
  avif: string;
  webp: string;
  /** The `src` for a browser that reads neither `srcset`. */
  fallback: string;
}

export interface HeroStageProps {
  modelUrl: string;
  wide: HeroPoster;
  narrow: HeroPoster;
  copy: HomeHeroStageMessages;
}

/** The work's own facts: not copy, and not translated. */
export const WORK = {
  title: 'DJI Inspire 2',
  author: 'Leon Heytens',
  url: 'https://sketchfab.com/3d-models/dji-inspire-2-c0e0841b557446b0926476152456dbbb',
  licence: 'CC BY 4.0',
  licenceUrl: 'https://creativecommons.org/licenses/by/4.0/',
} as const;

const ORDER: AnchorId[] = ['battery', 'camera', 'arm', 'sky'];

/** Where each label sits relative to its anchor, in CSS px. */
const LABEL_OFFSET: Record<AnchorId, [number, number]> = {
  battery: [-190, -96],
  camera: [-210, 74],
  arm: [70, 92],
  sky: [64, -84],
};

const LABEL_WIDTH = 210;

/** Stage width from which the four callouts are drawn at all. */
const CALLOUTS_FROM = 1280;

/** The floating navbar ends around here; a label above it would hide behind it. */
const LABEL_TOP = 112;

/** The same breakpoint as the poster's `<source media>`: `md`, 768 px. */
function layoutFor(width: number): Layout {
  return width >= 768 ? 'wide' : 'narrow';
}

function canStage(): boolean {
  if (!window.matchMedia('(min-width: 768px)').matches) return false;
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return false;
  const nav = navigator as Navigator & {
    connection?: { saveData?: boolean };
    deviceMemory?: number;
  };
  if (nav.connection?.saveData) return false;
  if (nav.deviceMemory !== undefined && nav.deviceMemory < 4) return false;
  try {
    const probe = document.createElement('canvas').getContext('webgl2');
    if (!probe) return false;
    probe.getExtension('WEBGL_lose_context')?.loseContext();
  } catch {
    return false;
  }
  return true;
}

const HeroStage = ({ modelUrl, wide, narrow, copy }: HeroStageProps) => {
  const stageRef = useRef<HTMLDivElement>(null);
  const hostRef = useRef<HTMLDivElement>(null);
  const lineRefs = useRef<Partial<Record<AnchorId, SVGLineElement | null>>>({});
  const dotRefs = useRef<Partial<Record<AnchorId, SVGCircleElement | null>>>({});
  const labelRefs = useRef<Partial<Record<AnchorId, HTMLDivElement | null>>>({});
  const [live, setLive] = useState(false);

  useEffect(() => {
    // Development only: render the two posters from the scene itself.
    if (import.meta.env.DEV) {
      const still = new URLSearchParams(window.location.search).get('hero-still');
      if (still === 'wide' || still === 'narrow') {
        void exportStill(still, modelUrl);
        return;
      }
    }
    if (!canStage()) return;

    let scene: HeroScene | null = null;
    let cancelled = false;
    const stage = stageRef.current;
    const host = hostRef.current;
    if (!stage || !host) return;

    function place(points: AnchorPoint[]) {
      const w = host?.clientWidth ?? 0;
      // Below `CALLOUTS_FROM` the aircraft is close enough to the headline that
      // four labels would sit ON the copy: the stage shows the aircraft alone.
      const room = w >= CALLOUTS_FROM;
      for (const p of points) {
        const [dx, dy] = LABEL_OFFSET[p.id];
        const lx = Math.max(16, Math.min(w - LABEL_WIDTH - 16, p.x + dx));
        // Never under the floating navbar.
        const ly = Math.max(LABEL_TOP, p.y + dy);
        const line = lineRefs.current[p.id];
        const dot = dotRefs.current[p.id];
        const label = labelRefs.current[p.id];
        // The leader ends at the label's near edge, so it reads as pointing at it.
        const ex = dx < 0 ? lx + LABEL_WIDTH : lx;
        line?.setAttribute('x1', String(p.x));
        line?.setAttribute('y1', String(p.y));
        line?.setAttribute('x2', String(ex));
        line?.setAttribute('y2', String(ly + 10));
        dot?.setAttribute('cx', String(p.x));
        dot?.setAttribute('cy', String(p.y));
        const shown = p.visible && room ? 'visible' : 'hidden';
        line?.style.setProperty('visibility', shown);
        dot?.style.setProperty('visibility', shown);
        if (label) {
          label.style.transform = `translate(${lx}px, ${ly}px)`;
          label.style.visibility = shown;
        }
      }
    }

    const start = () => {
      const idle = window.requestIdleCallback ?? ((cb: () => void) => window.setTimeout(cb, 250));
      idle(
        async () => {
          const { createHeroScene } = await import('@/lib/hero3d/scene');
          if (cancelled) return;
          // No build-up sweep: the poster underneath already shows the built
          // aircraft, so an intro that starts from «all wireframe» reads as the
          // page going BACKWARDS at the crossfade. The live scene takes over
          // from exactly the frame the poster shows and only adds motion.
          scene = createHeroScene(host, {
            introSeconds: 0,
            onReady: () => setLive(true),
            onDegrade: () => {
              setLive(false);
              scene?.dispose();
              scene = null;
            },
            onAnchors: place,
          });
          scene.setLayout(layoutFor(window.innerWidth));
          try {
            await scene.load(modelUrl);
          } catch {
            // A model that does not arrive leaves the poster where it is.
            scene?.dispose();
            scene = null;
          }
        },
        { timeout: 2500 },
      );
    };
    if (document.readyState === 'complete') start();
    else window.addEventListener('load', start, { once: true });

    const onPointer = (e: PointerEvent) => {
      const r = stage.getBoundingClientRect();
      scene?.setPointer(
        ((e.clientX - r.left) / r.width) * 2 - 1,
        ((e.clientY - r.top) / r.height) * 2 - 1,
      );
    };
    const onScroll = () => {
      const r = stage.getBoundingClientRect();
      scene?.setScroll(-r.top / Math.max(r.height, 1));
    };
    const onResize = () => scene?.setLayout(layoutFor(window.innerWidth));
    const onVisibility = () => (document.hidden ? scene?.pause() : scene?.resume());
    // Off screen, the loop stops: the page below the hero owes the GPU nothing.
    const seen = new IntersectionObserver(([entry]) =>
      entry?.isIntersecting ? scene?.resume() : scene?.pause(),
    );
    seen.observe(stage);
    window.addEventListener('pointermove', onPointer, { passive: true });
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onResize);
    document.addEventListener('visibilitychange', onVisibility);

    return () => {
      cancelled = true;
      window.removeEventListener('load', start);
      window.removeEventListener('pointermove', onPointer);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onResize);
      document.removeEventListener('visibilitychange', onVisibility);
      seen.disconnect();
      scene?.dispose();
    };
  }, [modelUrl]);

  return (
    <div ref={stageRef} aria-hidden="true" className="pointer-events-none absolute inset-0 z-0">
      <picture>
        <source media="(max-width: 767px)" type="image/avif" srcSet={narrow.avif} />
        <source media="(max-width: 767px)" type="image/webp" srcSet={narrow.webp} />
        <source type="image/avif" srcSet={wide.avif} sizes="100vw" />
        <source type="image/webp" srcSet={wide.webp} sizes="100vw" />
        <img
          src={wide.fallback}
          alt=""
          decoding="async"
          fetchPriority="low"
          className={cn(
            'absolute inset-0 size-full object-cover object-bottom transition-opacity duration-700 md:object-right',
            live ? 'opacity-0' : 'opacity-100',
          )}
        />
      </picture>
      <div
        ref={hostRef}
        className={cn(
          'absolute inset-0 transition-opacity duration-700',
          live ? 'opacity-100' : 'opacity-0',
        )}
      />
      <svg
        aria-hidden="true"
        className={cn(
          'absolute inset-0 size-full overflow-visible transition-opacity delay-[1600ms] duration-700',
          live ? 'opacity-100' : 'opacity-0',
        )}
      >
        {ORDER.map((id) => (
          <g key={id}>
            <line
              ref={(el) => {
                lineRefs.current[id] = el;
              }}
              className="stroke-info/50"
              strokeWidth={1}
            />
            <circle
              ref={(el) => {
                dotRefs.current[id] = el;
              }}
              r={3.5}
              className="fill-background stroke-info"
              strokeWidth={1.5}
            />
          </g>
        ))}
      </svg>
      {ORDER.map((id, i) => (
        <div
          key={id}
          ref={(el) => {
            labelRefs.current[id] = el;
          }}
          style={{ width: LABEL_WIDTH, transitionDelay: `${1700 + i * 120}ms` }}
          className={cn(
            'absolute top-0 left-0 transition-opacity duration-500',
            live ? 'opacity-100' : 'opacity-0',
          )}
        >
          <p className="text-info font-mono text-[11px] tracking-[0.18em] uppercase">
            {copy[id].title}
          </p>
          <p className="text-muted-foreground mt-1 text-[13px] leading-snug">{copy[id].body}</p>
        </div>
      ))}
    </div>
  );
};

/**
 * The CC BY credit. Rendered by the SECTION and not inside the stage: the stage
 * is `z-0` and the section's bottom fade is `z-30`, so a credit inside it would
 * be painted over — and an attribution nobody can see does not attribute.
 */
export const HeroCredit = ({ copy }: { copy: HomeHeroStageMessages }) => (
  <p className="text-muted-foreground absolute right-4 bottom-4 z-40 font-mono text-[10px] tracking-wide md:right-8 md:bottom-6">
    {copy.modelBy}{' '}
    <a href={WORK.url} className="hover:text-foreground underline underline-offset-2">
      {WORK.title}
    </a>{' '}
    {copy.by} {WORK.author} ·{' '}
    <a href={WORK.licenceUrl} className="hover:text-foreground underline underline-offset-2">
      {WORK.licence}
    </a>{' '}
    · {copy.adapted}
  </p>
);

/**
 * Development only: mount an off-screen scene at poster size, render the resting
 * frame synchronously and hand it to the browser as a PNG. The two outputs go to
 * `src/assets/hero-stage-{wide,narrow}.png` and `scripts/optimize_images.mjs`
 * derives what the page serves.
 */
async function exportStill(which: Layout, modelUrl: string) {
  const [w, h] = which === 'wide' ? [2560, 1440] : [1170, 1800];
  const box = document.createElement('div');
  Object.assign(box.style, {
    position: 'fixed',
    left: '-99999px',
    top: '0',
    width: `${w}px`,
    height: `${h}px`,
  });
  document.body.appendChild(box);
  const { createHeroScene } = await import('@/lib/hero3d/scene');
  const scene = createHeroScene(box, { introSeconds: 0 });
  scene.pause();
  scene.setLayout(which);
  await scene.load(modelUrl);
  const canvas = scene.renderStill();
  canvas.toBlob((blob) => {
    if (!blob) return;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `hero-stage-${which}.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    document.title = `hero-still ${which} ${blob.size}`;
  }, 'image/png');
}

export default HeroStage;
