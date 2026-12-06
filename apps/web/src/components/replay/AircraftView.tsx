// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useRef } from 'react';
import ModelCredit from '@/components/equipment/ModelCredit';
import type { AircraftModel3D } from '@/lib/aircraft3d/models';
import type { Studio } from '@/lib/aircraft3d/studio';
import type { Model3DMessages } from '@/lib/i18n/messages';
import { indexAt, type ReplayModel } from '@/lib/replay/model';
import type { ReplayPlayer } from '@/lib/replay/player';

/**
 * THE AIRCRAFT IN 3D, wearing the attitude the log recorded at the cursor.
 *
 * The stick gauges answer «what was the pilot doing at 6:38»; this answers
 * «what was the AIRCRAFT doing» — nose down and rolled right, gimbal pointed at
 * the ground — which is the other half of the same sentence in an occurrence
 * report, and the half that a chart of three angles never turns into a picture.
 *
 * ## Same trade as the gauges: no React state on the tick
 *
 * The scene is built once, and the player's listener writes three numbers into
 * it per tick. As state it would be a re-render of the tree at the clock's rate
 * on the screen whose point is that the map and the charts stay smooth. The
 * listener is NOT throttled to 10 Hz like the gauges' — a 3D body stepping ten
 * times a second reads as a stutter where a dot does not — so the attitude is
 * written on every player tick and the studio draws on its own frame clock.
 *
 * ## three.js arrives on demand
 *
 * `studio.ts` is imported dynamically inside the effect, so the replay chunk
 * does not carry three.js and a reader who switches the layer off never pays
 * for it. A failed import (an old cached chunk, a blocked worker) leaves the box
 * empty with the heading, not a broken screen.
 */
interface Props {
  model: ReplayModel;
  player: ReplayPlayer;
  aircraft: AircraftModel3D;
  copy: Model3DMessages;
  /** `large` on the analysis screen (mounted there since 2026-09-20), `small`
   *  beside the cockpit's live figures. */
  size: 'small' | 'large';
}

export default function AircraftView({ model, player, aircraft, copy, size }: Props) {
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let studio: Studio | null = null;
    let cancelled = false;
    let unsubscribe = () => {};

    (async () => {
      const { createStudio } = await import('@/lib/aircraft3d/studio');
      if (cancelled) return;
      studio = createStudio(el, { interactive: true, autoRotate: false });
      await studio.load(aircraft);
      if (cancelled) return;
      const s = studio;
      const apply = (tMs: number) => {
        const i = indexAt(model, tMs);
        s.setAttitude(model.pitch[i], model.roll[i], model.yaw[i]);
        s.setGimbal(model.gimbalPitch[i]);
      };
      apply(player.time);
      unsubscribe = player.subscribe(apply);
    })();

    return () => {
      cancelled = true;
      unsubscribe();
      studio?.dispose();
    };
  }, [model, player, aircraft]);

  if (size === 'small') {
    // In the cockpit's figures bar, BESIDE the sticks and never under them: the
    // bar is what the map pane gives its height to (measured for the sticks in
    // `StickGauges.tsx`), and a second row there costs the map a hundred pixels.
    // Same anatomy and the SAME 64 px as the small gauges — a label at the
    // left, the instrument at the right — so that when it fits on the sticks'
    // line it costs the map nothing, and when it wraps it costs one line and
    // not two. The credit sits under the label, compact, where it costs no
    // height: measured at 1440×900 with the aside open, the sticks' line ends
    // at ~710 px of the 1020 px column and this block is ~270 px.
    return (
      <div className="flex min-w-0 items-end gap-2">
        <div className="flex min-w-0 flex-col gap-1">
          <h3 className="text-meta text-muted-foreground">{copy.heading}</h3>
          <ModelCredit aircraft={aircraft} copy={copy} compact />
        </div>
        <div
          ref={box}
          className="h-[64px] w-[114px] shrink-0 overflow-hidden rounded-md border border-border bg-card"
          aria-label={copy.heading}
          role="img"
        />
      </div>
    );
  }

  // The large box is 4:3 OF ITS COLUMN and not a fixed height: it lives in the
  // analysis screen's readout column, which is 22 rem wide and 26 rem from
  // `xl`, and on a phone it spans the viewport. A fixed 360 px in a 352 px
  // column is a portrait frame around a landscape body, and it eats the readout
  // table under it — measured on a 900 px viewport, where the sticky aside has
  // ~700 px for the body, the sticks and the table together. The studio fits
  // the body to the box's footprint (`studio.ts`), so the frame's shape is what
  // decides how big the aircraft comes out, and 4:3 is the one a multirotor
  // fills. `min-h` so the readout toggle cannot squeeze it into a strip.
  return (
    <div className="min-w-0">
      <div className="mb-1 flex items-baseline justify-between gap-2">
        <h3 className="text-meta text-muted-foreground">{copy.heading}</h3>
        <ModelCredit aircraft={aircraft} copy={copy} />
      </div>
      <div
        ref={box}
        className="aspect-[4/3] min-h-[200px] w-full min-w-[180px] overflow-hidden rounded-md border border-border bg-card"
        aria-label={copy.heading}
        role="img"
      />
    </div>
  );
}
