// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from 'react';
import type { ReplayMessages } from '@/lib/i18n/messages';
import type { ChartPanel } from '@/lib/replay/charts';
import { CHART_IDS, type ChartId } from '@/lib/replay/view';

/**
 * WHICH GRAPHS TO SEE. open-dronelog fixes six; here the reader chooses.
 *
 * The contract carries thirty-one columns and `lib/replay/charts.ts` groups them
 * into ten panels. Nobody wants ten open — that is ten canvases and a column
 * nobody can scan — and the five somebody wants are not the same five for
 * everybody: a reader checking battery health wants the cells and the mAh, and
 * one checking framing wants the gimbal. So the choice is theirs and it is
 * remembered (`lib/replay/view.ts`), per viewer, in their own browser.
 *
 * ## It is a disclosure, like the map's layers, and for the same reason
 *
 * The picker is a list of ten checkboxes. Permanently open it is the tallest
 * thing in the right-hand column and it pushes the charts off the screen; behind
 * a button it costs one line. Same shape as `LayerPanel`, deliberately: two
 * pickers on one screen that behave differently is two things to learn.
 *
 * ## «Ninguna» is a legitimate answer and is not corrected
 *
 * A reader who closes all ten wanted the map and the timeline and nothing else,
 * and quietly reopening five would be the product deciding what they meant. The
 * empty state says so in words and the reset button is right there.
 *
 * ## It takes the LIST and not the view, and that is what makes it reusable
 *
 * There are two screens choosing out of the same ten panels now (issue #254) and
 * they remember their choice in two different documents — the cockpit's view
 * and the analysis screen's, which are deliberately separate (`analysis-view.ts`
 * says why). A picker that took a `ReplayView` could only ever serve one of
 * them, so what travels is the chosen ids plus the defaults its reset button
 * goes back to. The picker owns the ORDER and neither caller does.
 */

interface Props {
  copy: ReplayMessages;
  panels: ChartPanel[];
  /** The ids on screen, in `CHART_IDS` order. */
  charts: readonly ChartId[];
  /** What the reset button goes back to. Not the same list on both screens: the
   *  cockpit opens with five and the analysis view with six. */
  defaults: readonly ChartId[];
  onChange: (charts: ChartId[]) => void;
}

export default function ChartPicker({ copy, panels, charts, defaults, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const chosen = new Set(charts);

  const toggle = (id: ChartId) => {
    const next = new Set(chosen);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    // Filtered THROUGH the canonical order, never appended: the column and this
    // list have to agree about where a panel sits, and «the order I clicked
    // them» is not an order anybody can find a chart in again.
    onChange(CHART_IDS.filter((candidate) => next.has(candidate)));
  };

  const title = (id: ChartId) => panels.find((panel) => panel.id === id)?.title ?? id;

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className={`shrink-0 whitespace-nowrap rounded-md border border-border px-2 py-1 text-[11px] ${
          open ? 'bg-accent text-accent-foreground' : 'text-foreground hover:bg-accent'
        }`}
      >
        {copy.chartPickerLabel}
      </button>

      {open && (
        // `right-0` and not `left-0`: this button lives at the right edge of a
        // 380 px column, and a sheet opening rightwards from there is a sheet
        // half off the screen.
        <div className="absolute right-0 z-30 mt-1 w-[15rem] rounded-lg border border-border bg-card p-3 shadow-lg">
          <fieldset className="border-0 p-0">
            <legend className="text-meta text-muted-foreground">{copy.chartPickerLabel}</legend>
            <div className="mt-1 flex flex-col gap-1">
              {CHART_IDS.map((id) => (
                <label key={id} className="flex items-center gap-2 text-xs text-foreground">
                  <input
                    type="checkbox"
                    checked={chosen.has(id)}
                    onChange={() => toggle(id)}
                    className="accent-foreground"
                  />
                  {title(id)}
                </label>
              ))}
            </div>
          </fieldset>
          <button
            type="button"
            onClick={() => onChange([...defaults])}
            className="mt-3 rounded-md border border-border px-2 py-1 text-[11px] text-foreground hover:bg-accent"
          >
            {copy.chartPickerReset}
          </button>
        </div>
      )}
    </div>
  );
}
