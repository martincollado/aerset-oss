// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { FlightScene, SceneZone } from '@/lib/api';
import type { FlightScene3dMessages, StudioScene3dMessages } from '@/lib/i18n/messages';
import { clock, type ReplayModel } from '@/lib/replay/model';
import type { ReplayPlayer } from '@/lib/replay/player';
import {
  axisTicks,
  ESTIMATE_MARGIN_M,
  type GroundUnderTrack,
  type HeightProfile,
  heightProfile,
  located,
  profileAxisTop,
  timeTicks,
  type ZoneProfile,
  type ZoneStretch,
  zoneProfiles,
} from '@/lib/scene3d/flight-view';
import { zoneBandLine } from '@/lib/scene3d/view';
import { zoneColourTokens } from '@/lib/scene3d/volumes';

/**
 * THE VERTICAL PROFILE under the flight's 3D view (2026-09-24).
 *
 * The owner over Miengo, on the first day: «acabo de cargar el mapa 3D y no se
 * entiende nada». The scene answered «there is a zone here» with a tint, and the
 * question a flight asks — was I inside a zone, at what height, and WHEN — had no
 * answer anywhere. This is that answer, on the analysis screen's own clock: the
 * aircraft's height over time, and behind it each zone's band painted ONLY for
 * the stretches the aircraft was inside that zone's published outline. The same
 * facts are written out beside it, which is also its accessible version.
 *
 * Light by construction: the arithmetic is `flight-view.ts` (pure), and the relief
 * under the track arrives from the drawing (`groundUnderTrack`), so this renders
 * only where the 3D view does — a computer or a tablet — and never on a phone.
 *
 * It advises (#223): «inside the published outline», «below its floor», «at the
 * height of its band» — never «infringed», «allowed» or «legal». Heights are
 * estimates and a stretch within ten metres of a limit says so.
 */

interface Props {
  model: ReplayModel;
  player: ReplayPlayer;
  scene: FlightScene;
  /** `undefined` while the relief is read; `null` when it could not be. */
  ground: GroundUnderTrack | null | undefined;
  copy: FlightScene3dMessages;
  scene3d: StudioScene3dMessages;
  numbers: NumberLocale;
  /** The profile the chrome reads its «above the ground» figure from. */
  onProfile?: (profile: HeightProfile) => void;
}

const PLOT_H = 190;
const PAD = { top: 36, right: 12, bottom: 24, left: 40 };

/** The tick labels' type: the analysis screen's mono, muted. */
const TICK = {
  fontSize: 10,
  fontFamily: 'var(--font-mono)',
  fill: 'var(--muted-foreground)',
} as const;

/** A band's label: ink on a paper halo, so it reads over a band and the line. */
const LABEL = {
  fontSize: 11,
  fontWeight: 600,
  fill: 'var(--foreground)',
  stroke: 'var(--card)',
  strokeWidth: 3,
  paintOrder: 'stroke',
} as const;

/** A label's width per character at 11 px, generous, to keep it inside the plot. */
const LABEL_CHAR_PX = 6.4;

/** How many stretches of one zone are written out before «and N more». */
const MAX_SENTENCES = 3;

export default function FlightProfile({
  model,
  player,
  scene,
  ground,
  copy,
  scene3d,
  numbers,
  onProfile,
}: Props) {
  const said = copy.profile;
  const frame = useRef<HTMLDivElement>(null);
  const cursor = useRef<SVGLineElement>(null);
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const el = frame.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setWidth(el.clientWidth));
    observer.observe(el);
    setWidth(el.clientWidth);
    return () => observer.disconnect();
  }, []);

  const zones = scene.zones.items;
  const colourTokens = useMemo(() => zoneColourTokens(zones), [zones]);
  const computed = useMemo(() => {
    if (ground === undefined || !scene.box) return null;
    const profile = heightProfile(model, ground);
    const bands = zoneProfiles(model, zones, scene.box, profile, ground);
    let max = Number.NEGATIVE_INFINITY;
    for (const m of profile.metres) if (Number.isFinite(m)) max = Math.max(max, m);
    const top = profileAxisTop(max, scene.open_category_ceiling_m);
    return { profile, bands, top };
  }, [model, zones, scene.box, scene.open_category_ceiling_m, ground]);

  useEffect(() => {
    if (computed) onProfile?.(computed.profile);
  }, [computed, onProfile]);

  // The type grows with the chart (2026-09-24): at a fixed 10 px it was a speck on
  // the owner's 4K screen. Laptop width keeps 11 px; the ceiling keeps it a chart.
  // The margins grow WITH it: at 17 px the axis title and a band's «above» label
  // shared the top margin and printed over each other.
  const fontPx = Math.min(17, Math.max(11, Math.round(width * 0.009)));
  const tick = { ...TICK, fontSize: fontPx };
  const label = { ...LABEL, fontSize: fontPx + 1 };
  const scale = fontPx / 11;
  const pad = {
    top: Math.round(PAD.top * scale),
    right: PAD.right,
    bottom: Math.round(PAD.bottom * scale),
    left: Math.round(PAD.left * scale),
  };
  const padLeft = pad.left;
  const plotW = Math.max(0, width - pad.left - pad.right);
  const duration = Math.max(1, model.durationMs);
  const x = (t: number) => pad.left + (Math.min(duration, Math.max(0, t)) / duration) * plotW;
  const y = (m: number, top: number) =>
    pad.top + PLOT_H * (1 - Math.min(top, Math.max(0, m)) / top);

  // The cursor follows the analysis screen's clock without a React render.
  useEffect(() => {
    if (!computed || plotW <= 0) return;
    return player.subscribe((t) => {
      const line = cursor.current;
      if (!line) return;
      const cx = String(padLeft + (Math.min(duration, Math.max(0, t)) / duration) * plotW);
      line.setAttribute('x1', cx);
      line.setAttribute('x2', cx);
    });
  }, [computed, plotW, player, duration, padLeft]);

  const seekAt = (clientX: number) => {
    const el = frame.current;
    if (!el || plotW <= 0) return;
    const rect = el.getBoundingClientRect();
    const f = (clientX - rect.left - pad.left) / plotW;
    player.seek(Math.min(1, Math.max(0, f)) * duration);
  };

  const figure = (v: number) => formatDecimals(v, 0, '—', numbers);

  const drawing = (() => {
    if (!computed || plotW <= 0) return null;
    const { profile, bands, top } = computed;
    const t = model.tMs;

    // The aircraft's height, broken where a sample has none.
    const steps: string[] = [];
    let pen = false;
    for (let i = 0; i < model.n; i++) {
      const m = profile.metres[i];
      if (!Number.isFinite(m)) {
        pen = false;
        continue;
      }
      steps.push(`${pen ? 'L' : 'M'}${x(t[i]).toFixed(1)} ${y(m, top).toFixed(1)}`);
      pen = true;
    }
    const path = steps.join('');

    const bandShapes = bands.zones.flatMap((zp) => {
      // The zone's own colour, the one its block and its track wear in 3D (#308).
      const tone = `var(${colourTokens[zp.i] ?? '--muted-foreground'})`;
      return zp.stretches.map((s, k) => {
        const key = `${zp.i}-${k}`;
        const lowerAbove = rangeAll(zp.lowerM, s, (v) => v >= top);
        if (lowerAbove) {
          // The band starts above the axis: marked at its top edge, not stretched.
          return (
            <g key={key}>
              <rect
                x={x(s.tFromMs)}
                y={pad.top - 5}
                width={Math.max(2, x(s.tToMs) - x(s.tFromMs))}
                height={5}
                style={{ fill: tone, opacity: 0.55 }}
              />
            </g>
          );
        }
        const upper: string[] = [];
        const lower: string[] = [];
        const floor: string[] = [];
        const ceiling: string[] = [];
        for (let i = s.from; i <= s.to; i++) {
          if (!Number.isFinite(zp.lowerM[i])) continue;
          const px = x(t[i]).toFixed(1);
          const up = `${px} ${y(zp.upperM[i], top).toFixed(1)}`;
          const lo = `${px} ${y(zp.lowerM[i], top).toFixed(1)}`;
          upper.push(up);
          lower.push(lo);
          if (zp.lowerM[i] > 0) floor.push(lo);
          if (zp.upperM[i] <= top) ceiling.push(up);
        }
        const area = `M${upper.join('L')}L${lower.reverse().join('L')}Z`;
        return (
          <g key={key}>
            <path d={area} style={{ fill: tone, opacity: 0.14 }} />
            {floor.length > 1 && (
              <path
                d={`M${floor.join('L')}`}
                fill="none"
                style={{ stroke: tone, opacity: 0.85 }}
                strokeWidth={1.5}
              />
            )}
            {ceiling.length > 1 && (
              <path
                d={`M${ceiling.join('L')}`}
                fill="none"
                style={{ stroke: tone, opacity: 0.85 }}
                strokeWidth={1.5}
              />
            )}
          </g>
        );
      });
    });

    // One label per zone, on its longest stretch: the published band, not ours.
    const labels = bands.zones.flatMap((zp) => {
      if (zp.stretches.length === 0) return [];
      const z = zones[zp.i];
      const s = zp.stretches.reduce((a, b) => (b.tToMs - b.tFromMs > a.tToMs - a.tFromMs ? b : a));
      const lowerAbove = rangeAll(zp.lowerM, s, (v) => v >= top);
      // Inside the band at its visible TOP, where the flight line is not (the
      // flight lives near the floor it is compared with); above the plot for a
      // band that starts over the axis.
      const ceilingM = Math.min(top, maxOf(zp.upperM, s));
      const text = lowerAbove
        ? `↑ ${z.name ?? scene3d.zonesUnnamed} · ${said.aboveAxis} ${z.lower_text ?? '—'}`
        : zoneBandLine(z, scene3d.zonesUnnamed);
      const lx = Math.max(
        pad.left + 2,
        Math.min(x(s.tFromMs) + 4, pad.left + plotW - text.length * LABEL_CHAR_PX * scale),
      );
      const ly = lowerAbove
        ? pad.top - Math.round(9 * scale)
        : y(ceilingM, top) + Math.round(13 * scale);
      return [
        <text key={`label-${zp.i}`} x={lx} y={ly} style={label}>
          {text}
        </text>,
      ];
    });

    const outside = bands.outsideSquare.map((r) => (
      <g key={`out-${r.from}`}>
        <rect
          x={x(t[r.from])}
          y={pad.top}
          width={Math.max(1, x(t[r.to]) - x(t[r.from]))}
          height={PLOT_H}
          style={{ fill: 'var(--muted-foreground)', opacity: 0.12 }}
        />
        <text x={x(t[r.from]) + 4} y={pad.top + PLOT_H - 6} style={tick}>
          {said.outsideSquare}
        </text>
      </g>
    ));

    const ceilingM = scene.open_category_ceiling_m;
    return (
      <svg
        width={width}
        height={pad.top + PLOT_H + pad.bottom}
        role="img"
        aria-label={`${said.label}. ${said.lead}`}
        className="block select-none"
      >
        {axisTicks(top).map((v) => (
          <g key={`y-${v}`}>
            <line
              x1={pad.left}
              x2={pad.left + plotW}
              y1={y(v, top)}
              y2={y(v, top)}
              style={{ stroke: 'var(--border)' }}
            />
            <text
              x={pad.left - 6}
              y={y(v, top) + Math.round(fontPx * 0.35)}
              textAnchor="end"
              style={tick}
            >
              {figure(v)}
            </text>
          </g>
        ))}
        {timeTicks(duration).map((v) => (
          <text
            key={`x-${v}`}
            x={x(v)}
            y={pad.top + PLOT_H + fontPx + 4}
            textAnchor="middle"
            style={tick}
          >
            {clock(v)}
          </text>
        ))}
        <text x={pad.left} y={fontPx + 1} style={tick}>
          {profile.reference === 'ground' ? said.axisGround : said.axisTakeoff}
        </text>
        {outside}
        {bandShapes}
        {ceilingM <= top && (
          <g>
            <line
              x1={pad.left}
              x2={pad.left + plotW}
              y1={y(ceilingM, top)}
              y2={y(ceilingM, top)}
              strokeDasharray="4 4"
              style={{ stroke: 'var(--info)' }}
            />
            <text
              x={pad.left + plotW - 2}
              y={y(ceilingM, top) - 4}
              textAnchor="end"
              style={{ ...TICK, fill: 'var(--info)' }}
            >
              {said.openCeiling}
            </text>
          </g>
        )}
        <path d={path} fill="none" strokeWidth={2} style={{ stroke: 'var(--foreground)' }} />
        {labels}
        <line
          ref={cursor}
          x1={x(player.time)}
          x2={x(player.time)}
          y1={pad.top - 6}
          y2={pad.top + PLOT_H}
          strokeWidth={1.5}
          style={{ stroke: 'var(--foreground)' }}
        />
      </svg>
    );
  })();

  const sentences = computed
    ? summary(computed.bands, zones, model, copy, scene3d, figure, numbers)
    : [];

  return (
    <div className="border-t border-border px-3 py-3 md:px-4" data-flight3d-profile>
      <h3 className="text-meta text-muted-foreground">{said.label}</h3>
      <p className="mt-1 text-xs text-muted-foreground">{said.lead}</p>
      {/* The pointer half of the shared clock; the scrubber below is the
          keyboard's, and the list under the drawing is its text. */}
      <div
        ref={frame}
        className="mt-2 w-full cursor-crosshair"
        onPointerDown={(e) => {
          (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
          seekAt(e.clientX);
        }}
        onPointerMove={(e) => {
          if (e.buttons & 1) seekAt(e.clientX);
        }}
        style={{ minHeight: pad.top + PLOT_H + pad.bottom }}
      >
        {drawing ?? (
          <p
            className="grid h-[240px] place-items-center text-xs text-muted-foreground"
            aria-live="polite"
          >
            {said.loading}
          </p>
        )}
      </div>
      {computed && (
        <>
          <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
            <li className="flex items-center gap-2">
              <span className="inline-block h-[2px] w-5 bg-foreground" aria-hidden="true" />
              {computed.profile.reference === 'ground'
                ? said.legendHeightGround
                : said.legendHeightTakeoff}
            </li>
            <li className="flex items-center gap-2">
              <span
                className="inline-block h-3 w-5 rounded-sm bg-muted-foreground/25"
                aria-hidden="true"
              />
              {said.legendBand}
            </li>
          </ul>
          <h4 className="text-meta mt-3 text-muted-foreground">{said.summaryLabel}</h4>
          <ul className="mt-1 space-y-1 text-sm text-foreground" aria-live="polite">
            {sentences.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <div className="mt-2 space-y-1 text-xs text-muted-foreground">
            <p>
              {computed.profile.reference === 'ground'
                ? `${said.referenceGroundBefore} ${formatDecimals(computed.profile.maxShiftM, 0, '—', numbers)} ${said.referenceGroundAfter}`
                : said.referenceTakeoff}
            </p>
            <p>{said.bandsNote}</p>
            <p className="text-foreground">{said.advisory}</p>
          </div>
        </>
      )}
    </div>
  );
}

function rangeAll(values: Float32Array, s: ZoneStretch, test: (v: number) => boolean): boolean {
  let any = false;
  for (let i = s.from; i <= s.to; i++) {
    if (!Number.isFinite(values[i])) continue;
    any = true;
    if (!test(values[i])) return false;
  }
  return any;
}

function maxOf(values: Float32Array, s: ZoneStretch): number {
  let m = Number.NEGATIVE_INFINITY;
  for (let i = s.from; i <= s.to; i++) if (Number.isFinite(values[i])) m = Math.max(m, values[i]);
  return Number.isFinite(m) ? m : 0;
}

/** The profile in sentences: one per stretch, per zone in the list's order. */
function summary(
  bands: { zones: ZoneProfile[]; outsideSquare: { from: number; to: number }[] },
  zones: SceneZone[],
  model: ReplayModel,
  copy: FlightScene3dMessages,
  scene3d: StudioScene3dMessages,
  figure: (v: number) => string,
  numbers: NumberLocale,
): string[] {
  const said = copy.profile;
  const out: string[] = [];
  let first = -1;
  let last = -1;
  for (let i = 0; i < model.n; i++) {
    if (!located(model.lat[i], model.lon[i])) continue;
    if (first < 0) first = i;
    last = i;
  }
  const byZone = new Map(bands.zones.map((zp) => [zp.i, zp]));
  zones.forEach((z, i) => {
    const name = z.name ?? scene3d.zonesUnnamed;
    const zp = byZone.get(i);
    if (!zp) {
      const why = z.reason ? scene3d.notDrawn[z.reason] : '';
      out.push(
        `${zoneBandLine(z, scene3d.zonesUnnamed)}: ${why ? `${why} ` : ''}${said.notPlotted}`,
      );
      return;
    }
    if (zp.stretches.length === 0) {
      out.push(`${name}: ${said.never}`);
      return;
    }
    for (const s of zp.stretches.slice(0, MAX_SENTENCES)) {
      const when =
        s.from === first && s.to === last
          ? `${said.wholeFlight} (${clock(s.tFromMs)}–${clock(s.tToMs)})`
          : `${said.between} ${clock(s.tFromMs)} ${said.and} ${clock(s.tToMs)}`;
      const band = `${z.lower_text ?? '—'} – ${z.upper_text ?? '—'}`;
      let side: string;
      if (s.sides.includes('within')) {
        side = `${said.withinBefore} (${band}) ${said.withinAfter} ${formatDecimals(s.withinMs / 1000, 0, '—', numbers)} s`;
      } else if (s.sides.includes('below') && s.sides.includes('above')) {
        side = `${said.belowAndAbove} (${band})`;
      } else if (s.sides.includes('above')) {
        side = `${said.above} (${z.upper_text ?? '—'})`;
      } else {
        side = `${said.below} (${z.lower_text ?? '—'})`;
      }
      const whole = s.from === first && s.to === last;
      const max = Number.isFinite(s.maxM)
        ? `; ${whole ? said.maxWholeBefore : said.maxBefore} ${figure(s.maxM)} m`
        : '';
      const near = s.closestM < ESTIMATE_MARGIN_M ? ` ${said.nearLimit}` : '';
      out.push(`${when} ${said.inside} ${name}, ${side}${max}.${near}`);
    }
    if (zp.stretches.length > MAX_SENTENCES) {
      out.push(`${said.moreBefore} ${zp.stretches.length - MAX_SENTENCES} ${said.moreAfter}`);
    }
  });
  for (const r of bands.outsideSquare) {
    out.push(
      `${said.between} ${clock(model.tMs[r.from])} ${said.and} ${clock(model.tMs[r.to])} ${said.outsideSquareSentence}`,
    );
  }
  return out;
}
