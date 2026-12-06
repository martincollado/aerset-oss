// SPDX-License-Identifier: AGPL-3.0-or-later
'use client';

/**
 * The studio's panel, relabelled, as a marketing mock-up.
 *
 * **It is painted with TOKENS and not with Tailwind's `neutral-*` scale since
 * issue #215.** What was there was the raw scale —`text-neutral-500` over
 * `bg-neutral-900`— and that is **3,79:1** measured with the arithmetic of
 * `packages/shared-domain/tests/test_raw_neutral_scale.py`, below the 4,5:1 WCAG
 * AA asks for on normal text; with `text-neutral-600` (the chart's footings and
 * the activity's timestamp) it was **2,30:1**. As it is the home page's biggest
 * piece, that was ~154 text nodes below the threshold on the product's first
 * screen.
 *
 * Two things to know before touching a colour in here:
 *
 * - **This mock-up ALWAYS lives inside a `.dark` container** —the home hero
 *   (`sections/home/hero.tsx`) and the `/producto` window
 *   (`sections/producto/Superficies.tsx`)—, so the tokens resolve to the dark
 *   palette and the look is the usual one. That container is part of the
 *   component: whoever mounts it in a third place without `.dark` will see a
 *   light panel, which is correct but not what they expect.
 * - **The alpha over `--foreground` is deliberate and does NOT contradict
 *   `DESIGN.md`'s rule**: what is forbidden there is alpha over the TEXT's
 *   colour. Here it is used only on hairlines, dots and bar fills, the pattern
 *   `log-stream.tsx` (`border-foreground/15`, `divide-foreground/5`) and
 *   `watch-alert.tsx` already brought. It reproduces the scale's intermediate
 *   greys without inventing tokens: `foreground/15` composes `#393939` where
 *   `neutral-700` gave `#404040`, and `foreground/20` over `--muted` gives
 *   `#505050` where `neutral-600` gave `#525252`.
 *
 * **Its copy arrives as a PROPERTY since issue #226 (pages phase, second
 * batch).** The owner decided that this file is marketing FICTION and not a
 * photograph of the product — no pixel of it comes from a running screen — so
 * its words translate, and they travel the way the chrome's do: an island that
 * imports the catalogue drags `es.ts` and `en.ts` into the browser bundle, page
 * copy included, and object properties do not tree-shake. What stays here is the
 * DRAWING: the twelve bar heights, the twenty-four wind readings, the six
 * province shares and the seven conversion points are the shape of a picture and
 * not sentences. See `DashboardMessages` in `lib/i18n/messages.ts`.
 */

import { Fragment, useState } from 'react';
import { AersetMark } from '@/components/icons/aerset-mark';

import type { DashboardMessages, MockFiling } from '@/lib/i18n/messages';
import { cn } from '@/lib/utils';

/** The bar heights. Their twelve month labels are copy and come from above. */
const FLIGHTS_BY_MONTH = [18, 22, 19, 28, 32, 26, 34, 38, 42, 36, 48, 52];

const WIND_READINGS = [
  12, 18, 14, 22, 19, 26, 24, 31, 28, 35, 32, 38, 36, 42, 39, 45, 41, 48, 44, 52, 49, 55, 51, 58,
];

/** The six shares, in the order their labels are written. */
const PROVINCE_SHARES = [42, 18, 14, 11, 8, 7];

const CONVERSION_POINTS = [2.8, 3.1, 2.9, 3.4, 3.2, 3.0, 3.24];

/** The sidebar's glyphs. Drawing, not words: they never change with language. */
const SIDEBAR_GLYPHS = ['◫', '⊞', '⊠', '◇', '⚙'];

/** «Faro de Cabo Mayor» → «FdCM». Derived, so an avatar cannot drift from its row. */
const initials = (name: string) =>
  name
    .split(' ')
    .map((word) => word[0])
    .join('');

/** The colour of a status badge is picked by its KEY, never by its word. */
const STATUS_TONE: Record<MockFiling['status'], string> = {
  approved: 'bg-muted text-foreground',
  filed: 'bg-amber-950 text-amber-400',
  expired: 'bg-red-950 text-red-400',
};

const Dashboard = ({ copy }: { copy: DashboardMessages }) => {
  const [hoveredMetric, setHoveredMetric] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState(0);
  const [hoveredBar, setHoveredBar] = useState<number | null>(null);

  return (
    <div className="overflow-hidden rounded-sm border border-foreground/15 bg-card shadow-2xl select-none">
      {/* Window chrome */}
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <div className="flex items-center gap-2">
          <span className="size-2.5 rounded-full bg-foreground/15" />
          <span className="size-2.5 rounded-full bg-foreground/15" />
          <span className="size-2.5 rounded-full bg-foreground/15" />
          <span className="ml-4 hidden font-mono text-xs text-muted-foreground sm:inline">
            aerset &middot; studio
          </span>
        </div>
        <div className="text-meta flex items-center gap-2 text-muted-foreground">
          <span className="hidden rounded border border-foreground/15 px-2 py-0.5 sm:inline">
            ⌘K
          </span>
          <span className="size-5 rounded-full border border-foreground/15 bg-muted" />
        </div>
      </div>

      <div className="grid grid-cols-1 text-left md:grid-cols-[160px_1fr]">
        {/* Sidebar */}
        <aside className="hidden border-r border-border py-4 md:block">
          <div className="px-4 pb-4">
            <div className="flex items-center gap-2">
              <span className="flex size-6 items-center justify-center rounded bg-primary text-primary-foreground">
                <AersetMark className="size-6" strokeWidth={6} />
              </span>
              <span className="font-mono text-xs font-medium tracking-[0.2em] text-foreground">
                AERSET
              </span>
            </div>
          </div>
          <nav className="space-y-0.5 text-sm">
            {copy.sidebar.map((label, i) => (
              <button
                key={label}
                type="button"
                className={cn(
                  'flex w-full items-center gap-2.5 border-l-2 px-4 py-1.5 text-left text-xs transition-colors',
                  i === 0
                    ? 'border-foreground bg-muted font-medium text-foreground'
                    : 'border-transparent text-muted-foreground hover:bg-accent hover:text-foreground',
                )}
              >
                <span className="text-[0.65rem] opacity-60">{SIDEBAR_GLYPHS[i]}</span>
                {label}
              </button>
            ))}
          </nav>
          <div className="mt-6 border-t border-border px-4 pt-4">
            <div className="text-meta text-muted-foreground">{copy.planLabel}</div>
            <div className="mt-2 flex items-baseline gap-1">
              {/* The plan NAME is not translated in any locale: it is what a 402,
                  an invoice and the end-of-trial mail call the plan (issue #65).
                  It says «Estudio» and not «Pro» because #175 renamed the four
                  plans for the public: a hero showing a plan that no longer
                  appears on `/precios` is the mockup contradicting the price
                  list two scrolls below it. */}
              <span className="text-xs font-medium text-foreground">Estudio</span>
              <span className="font-mono text-[0.55rem] text-muted-foreground">
                {copy.planTrial}
              </span>
            </div>
            <div className="mt-2 h-1 overflow-hidden rounded-full bg-muted">
              <div className="h-full bg-muted-foreground" style={{ width: '53%' }} />
            </div>
          </div>
        </aside>

        {/* Main content */}
        <div className="p-4 md:p-5">
          {/* Tab bar */}
          <div className="flex items-center gap-4 border-b border-border pb-3">
            {copy.tabs.map((tab, i) => (
              <button
                key={tab}
                type="button"
                onClick={() => setActiveTab(i)}
                className={cn(
                  'text-meta pb-1 transition-colors',
                  activeTab === i
                    ? 'border-b border-foreground text-foreground'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {tab}
              </button>
            ))}
          </div>

          {/* Metrics grid */}
          <div className="mt-4 grid grid-cols-2 gap-2 md:grid-cols-4">
            {copy.metrics.map((m, i) => (
              <div
                key={m.label}
                onMouseEnter={() => setHoveredMetric(i)}
                onMouseLeave={() => setHoveredMetric(null)}
                className={cn(
                  'cursor-default border border-border p-2.5 transition-colors md:p-3',
                  hoveredMetric === i && 'border-foreground/15 bg-card/50',
                )}
              >
                <div className="text-meta text-muted-foreground">{m.label}</div>
                <div className="mt-1 flex items-baseline gap-1.5">
                  <span className="font-display text-base tracking-tight text-foreground md:text-xl">
                    {m.value}
                  </span>
                </div>
                <span className="mt-0.5 inline-block font-mono text-[0.55rem] text-muted-foreground">
                  {`${m.change} ${copy.metricChangeNote}`}
                </span>
              </div>
            ))}
          </div>

          {/* Chart + Sales */}
          <div className="mt-4 grid gap-3 md:grid-cols-[1.4fr_1fr]">
            {/* Activity chart */}
            <div className="border border-border p-3 md:p-4">
              <div className="flex items-center justify-between">
                <div>
                  <div className="text-meta text-muted-foreground">{copy.chartLabel}</div>
                  <div className="mt-1 flex items-baseline gap-1.5">
                    <span className="font-display text-2xl tracking-tight text-foreground md:text-3xl">
                      {copy.chartValue}
                    </span>
                    <span className="font-mono text-[0.55rem] text-muted-foreground">
                      {copy.chartChange}
                    </span>
                  </div>
                </div>
                <div className="text-meta flex items-center gap-1 text-muted-foreground">
                  <span className="rounded border border-foreground/15 bg-muted px-1.5 py-0.5">
                    {copy.chartRangeMonthly}
                  </span>
                  <span className="rounded border border-border px-1.5 py-0.5">
                    {copy.chartRangeWeekly}
                  </span>
                </div>
              </div>
              <div className="mt-4 h-28 text-foreground md:h-36">
                <BarChart
                  months={copy.chartMonths}
                  hoveredBar={hoveredBar}
                  onHover={setHoveredBar}
                />
              </div>
            </div>

            {/* Recent sales */}
            <div className="border border-border p-3 md:p-4">
              <div className="flex items-center justify-between">
                <div className="text-meta text-muted-foreground">{copy.shootsLabel}</div>
                <span className="rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[0.55rem] text-muted-foreground">
                  {`${copy.shoots.length} ${copy.shootsCountNote}`}
                </span>
              </div>
              <ul className="mt-3 space-y-3">
                {copy.shoots.map((shoot) => (
                  <li key={shoot.kind} className="flex items-center justify-between">
                    <div className="flex items-center gap-2.5">
                      <span className="flex size-6 items-center justify-center rounded-full bg-muted font-mono text-[0.55rem] text-foreground">
                        {initials(shoot.name)}
                      </span>
                      <div>
                        <div className="text-xs leading-tight font-medium text-foreground">
                          {shoot.name}
                        </div>
                        <div className="font-mono text-[0.55rem] text-muted-foreground">
                          {shoot.kind}
                        </div>
                      </div>
                    </div>
                    <span className="font-mono text-xs text-foreground tabular-nums">
                      {shoot.day}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {/* Traffic area chart + Geography */}
          <div className="mt-4 grid gap-3 md:grid-cols-[1.4fr_1fr]">
            <div className="border border-border p-3 md:p-4">
              <div className="flex items-center justify-between">
                <div>
                  <div className="text-meta text-muted-foreground">{copy.windLabel}</div>
                  <div className="mt-1 flex items-baseline gap-1.5">
                    <span className="font-display text-2xl tracking-tight text-foreground md:text-3xl">
                      {copy.windValue}
                    </span>
                    <span className="font-mono text-[0.55rem] text-muted-foreground">
                      {copy.windGust}
                    </span>
                  </div>
                </div>
                <div className="text-meta flex items-center gap-1 text-muted-foreground">
                  {copy.windRanges.map((range, i) => (
                    <span
                      key={range}
                      className={cn(
                        'rounded px-1.5 py-0.5',
                        i === 0 ? 'border border-foreground/15 bg-muted' : 'border border-border',
                      )}
                    >
                      {range}
                    </span>
                  ))}
                </div>
              </div>
              <div className="mt-4 h-28 text-foreground md:h-36">
                <AreaChart data={WIND_READINGS} />
              </div>
            </div>

            <div className="border border-border p-3 md:p-4">
              <div className="text-meta text-muted-foreground">{copy.provincesLabel}</div>
              <ul className="mt-4 space-y-3">
                {copy.provinces.map((name, i) => (
                  <li key={name}>
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-foreground">{name}</span>
                      <span className="font-mono text-muted-foreground">
                        {`${PROVINCE_SHARES[i]}%`}
                      </span>
                    </div>
                    <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full bg-foreground/20"
                        style={{ width: `${PROVINCE_SHARES[i]}%` }}
                      />
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          {/* Top pages */}
          <div className="mt-4 border border-border p-3 md:p-4">
            <div className="flex items-center justify-between">
              <div className="text-meta text-muted-foreground">{copy.zonesLabel}</div>
              <span className="text-meta text-muted-foreground">{copy.zonesRange}</span>
            </div>
            <div className="mt-3 overflow-hidden">
              <div className="grid grid-cols-[1fr_auto_auto_auto] gap-x-6 gap-y-0 text-xs">
                <div className="text-meta border-b border-border py-2 text-muted-foreground">
                  {copy.zonesColumns[0]}
                </div>
                <div className="text-meta border-b border-border py-2 text-right text-muted-foreground">
                  {copy.zonesColumns[1]}
                </div>
                <div className="text-meta border-b border-border py-2 text-right text-muted-foreground">
                  {copy.zonesColumns[2]}
                </div>
                <div className="text-meta border-b border-border py-2 text-right text-muted-foreground">
                  {copy.zonesColumns[3]}
                </div>
                {copy.zones.map((row) => (
                  <Fragment key={row.name}>
                    <div className="border-b border-foreground/5 py-2.5 font-mono text-[0.65rem] text-foreground">
                      {row.name}
                    </div>
                    <div className="border-b border-foreground/5 py-2.5 text-right font-mono text-[0.65rem] text-foreground tabular-nums">
                      {row.hits}
                    </div>
                    <div className="border-b border-foreground/5 py-2.5 text-right font-mono text-[0.65rem] text-muted-foreground tabular-nums">
                      {row.requirement}
                    </div>
                    <div className="border-b border-foreground/5 py-2.5 text-right font-mono text-[0.65rem] text-muted-foreground tabular-nums">
                      {row.ceiling}
                    </div>
                  </Fragment>
                ))}
              </div>
            </div>
          </div>

          {/* Transactions table */}
          <div className="mt-4 border border-border p-3 md:p-4">
            <div className="flex items-center justify-between">
              <div className="text-meta text-muted-foreground">{copy.filingsLabel}</div>
              <span className="rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[0.55rem] text-muted-foreground">
                {`${copy.filings.length} ${copy.filingsCountNote}`}
              </span>
            </div>
            <div className="mt-3 overflow-hidden">
              <div className="grid grid-cols-[auto_1fr_auto_auto_auto_auto] gap-x-4 gap-y-0 text-xs">
                {copy.filingsColumns.map((column, i) => (
                  <div
                    key={column}
                    className={cn(
                      'text-meta border-b border-border py-2 text-muted-foreground',
                      i >= 4 && 'text-right',
                    )}
                  >
                    {column}
                  </div>
                ))}
                {copy.filings.map((row) => (
                  <Fragment key={row.id}>
                    <div className="border-b border-foreground/5 py-2.5 font-mono text-[0.65rem] text-muted-foreground">
                      {row.id}
                    </div>
                    <div className="border-b border-foreground/5 py-2.5 text-xs text-foreground">
                      {row.shoot}
                    </div>
                    <div className="border-b border-foreground/5 py-2.5">
                      <span
                        className={cn(
                          'rounded-full px-1.5 py-0.5 font-mono text-[0.55rem]',
                          STATUS_TONE[row.status],
                        )}
                      >
                        {copy.statuses[row.status]}
                      </span>
                    </div>
                    <div className="border-b border-foreground/5 py-2.5 font-mono text-[0.65rem] text-muted-foreground">
                      {row.authority}
                    </div>
                    <div className="border-b border-foreground/5 py-2.5 text-right font-mono text-[0.65rem] text-foreground tabular-nums">
                      {row.margin}
                    </div>
                    <div className="border-b border-foreground/5 py-2.5 text-right font-mono text-[0.65rem] text-muted-foreground tabular-nums">
                      {row.due}
                    </div>
                  </Fragment>
                ))}
              </div>
            </div>
          </div>

          {/* Activity feed + Quick stats */}
          <div className="mt-4 grid gap-3 md:grid-cols-[1fr_1fr]">
            <div className="border border-border p-3 md:p-4">
              <div className="text-meta text-muted-foreground">{copy.activityLabel}</div>
              <ul className="mt-3 space-y-0">
                {copy.activity.map((item, i) => (
                  <li
                    key={i}
                    className="flex items-start gap-3 border-b border-foreground/5 py-3 last:border-0"
                  >
                    <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-muted font-mono text-[0.45rem] text-foreground">
                      {initials(item.who)}
                    </span>
                    <div className="flex-1">
                      <div className="text-xs">
                        <span className="font-medium text-foreground">{item.who}</span>{' '}
                        <span className="text-muted-foreground">{item.what}</span>
                      </div>
                      <div className="mt-0.5 font-mono text-[0.55rem] text-muted-foreground">
                        {item.when}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            </div>

            <div className="space-y-3">
              <div className="border border-border p-3 md:p-4">
                <div className="text-meta text-muted-foreground">{copy.conversionLabel}</div>
                <div className="mt-2 flex items-baseline gap-2">
                  <span className="font-display text-3xl tracking-tight text-foreground">
                    {copy.conversionValue}
                  </span>
                  <span className="font-mono text-[0.55rem] text-muted-foreground">
                    {copy.conversionChange}
                  </span>
                </div>
                <div className="mt-3 grid grid-cols-7 gap-1">
                  {CONVERSION_POINTS.map((v, i) => (
                    <div key={i} className="flex flex-col items-center gap-1">
                      <div className="relative h-12 w-full overflow-hidden rounded-[1px] bg-muted">
                        <div
                          className="absolute inset-x-0 bottom-0 bg-foreground/20"
                          style={{ height: `${(v / 4) * 100}%` }}
                        />
                      </div>
                      <span className="text-[0.45rem] text-muted-foreground">
                        {copy.weekdayInitials[i]}
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="border border-border p-3 md:p-4">
                <div className="text-meta text-muted-foreground">{copy.windowLabel}</div>
                <div className="mt-2 flex items-baseline gap-2">
                  <span className="font-display text-3xl tracking-tight text-foreground">
                    {copy.windowValue}
                  </span>
                  <span className="font-mono text-[0.55rem] text-muted-foreground">
                    {copy.windowNote}
                  </span>
                </div>
                <div className="mt-3 flex gap-0.5">
                  {Array.from({ length: 30 }, (_, i) => (
                    <div
                      key={i}
                      className={cn(
                        'h-4 flex-1 rounded-[1px]',
                        i === 17 ? 'bg-muted-foreground' : 'bg-muted/60',
                      )}
                    />
                  ))}
                </div>
                <div className="mt-1.5 flex justify-between text-[0.45rem] text-muted-foreground">
                  <span>{copy.windowFrom}</span>
                  <span>{copy.windowTo}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

const BarChart = ({
  months,
  hoveredBar,
  onHover,
}: {
  months: readonly string[];
  hoveredBar: number | null;
  onHover: (i: number | null) => void;
}) => {
  const max = Math.max(...FLIGHTS_BY_MONTH);

  return (
    <div className="flex h-full items-end gap-1">
      {months.map((month, i) => {
        const value = FLIGHTS_BY_MONTH[i] ?? 0;
        const height = `${(value / max) * 100}%`;
        return (
          <div
            key={month}
            className="group flex flex-1 flex-col items-center gap-1"
            onMouseEnter={() => onHover(i)}
            onMouseLeave={() => onHover(null)}
          >
            <div className="relative flex w-full flex-1 items-end">
              {hoveredBar === i && (
                <div className="absolute -top-5 left-1/2 -translate-x-1/2 rounded border border-foreground/15 bg-card px-1.5 py-0.5 font-mono text-[0.5rem] whitespace-nowrap text-foreground shadow-lg">
                  ${value}K
                </div>
              )}
              <div
                className={cn(
                  'w-full rounded-[1px] transition-all duration-200',
                  hoveredBar === i ? 'bg-foreground/85' : 'bg-foreground/15',
                )}
                style={{ height }}
              />
            </div>
            <span
              className={cn(
                'text-[0.45rem] transition-colors',
                hoveredBar === i ? 'text-foreground' : 'text-muted-foreground',
              )}
            >
              {month}
            </span>
          </div>
        );
      })}
    </div>
  );
};

const AreaChart = ({ data }: { data: number[] }) => {
  const max = Math.max(...data);
  const min = Math.min(...data);
  const range = max - min || 1;
  const W = 100;
  const H = 100;
  const pt = (v: number, i: number) => {
    const x = (i / (data.length - 1)) * W;
    const y = H - ((v - min) / range) * 78 - 10;
    return { x, y };
  };
  const points = data.map((v, i) => pt(v, i));
  const lineStr = points.map((p) => `${p.x},${p.y}`).join(' ');
  const tip = points[points.length - 1];

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio="none"
      className="h-full w-full"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="dash-area-fill" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="currentColor" stopOpacity="0.2" />
          <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>
      {[25, 50, 75].map((y) => (
        <line
          key={y}
          x1={0}
          x2={W}
          y1={y}
          y2={y}
          stroke="currentColor"
          strokeOpacity={0.08}
          strokeDasharray="1 2"
          vectorEffect="non-scaling-stroke"
        />
      ))}
      <polyline points={`0,${H} ${lineStr} ${W},${H}`} fill="url(#dash-area-fill)" />
      <polyline
        points={lineStr}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        vectorEffect="non-scaling-stroke"
      />
      <circle cx={tip.x} cy={tip.y} r="1.2" fill="currentColor" vectorEffect="non-scaling-stroke" />
      <circle
        cx={tip.x}
        cy={tip.y}
        r="2.5"
        fill="currentColor"
        fillOpacity="0.18"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
};

export default Dashboard;
