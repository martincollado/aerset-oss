// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef, useState } from 'react';
import ModelCredit from '@/components/equipment/ModelCredit';
import type { AircraftModel3D } from '@/lib/aircraft3d/models';
import type { Studio } from '@/lib/aircraft3d/studio';
import type { Model3DMessages } from '@/lib/i18n/messages';

/**
 * THE CATALOGUE'S TURNTABLE: the aircraft in a product studio, slowly orbiting,
 * with the pointer free to turn it.
 *
 * It replaces the photo where a model exists and says underneath whose model it
 * is (`ModelCredit`). It draws level with the rotors still — this screen is
 * about what the aircraft IS, not what it did; the replay screen is where it
 * flies. three.js loads on demand, and until the file is in the scene the box
 * says so rather than sitting empty: a 1,7 MB download on a slow link is a
 * couple of seconds of «nothing», and nothing reads as broken.
 */
export default function ModelViewer({
  aircraft,
  copy,
}: {
  aircraft: AircraftModel3D;
  copy: Model3DMessages;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let studio: Studio | null = null;
    let cancelled = false;
    (async () => {
      try {
        const { createStudio } = await import('@/lib/aircraft3d/studio');
        if (cancelled) return;
        studio = createStudio(el, { interactive: true, autoRotate: true });
        await studio.load(aircraft);
        if (!cancelled) setState('ready');
      } catch {
        if (!cancelled) setState('failed');
      }
    })();
    return () => {
      cancelled = true;
      studio?.dispose();
    };
  }, [aircraft]);

  return (
    <div className="w-full">
      <div className="relative h-[320px] w-full">
        <div ref={box} className="absolute inset-0" aria-label={aircraft.title} role="img" />
        {state !== 'ready' && (
          <p className="absolute inset-0 flex items-center justify-center font-mono text-xs uppercase tracking-[0.12em] text-muted-foreground">
            {state === 'loading' ? copy.loading : copy.failed}
          </p>
        )}
      </div>
      <div className="mt-2 flex items-baseline justify-between gap-3">
        <p className="font-mono text-[11px] uppercase tracking-[0.12em] text-muted-foreground">
          {copy.hint}
        </p>
        <ModelCredit aircraft={aircraft} copy={copy} />
      </div>
    </div>
  );
}
