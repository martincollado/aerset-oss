// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import type { FlightAnalysisMessages, ReplayMessages } from '@/lib/i18n/messages';
import type { RecordFigures } from '@/lib/replay/analysis';
import { label } from '@/lib/replay/dji';
import { clock } from '@/lib/replay/model';
import type { ReplayFlight } from '@/lib/replay/types';

/**
 * WHAT THE RECORD KNEW AND THE HEADER DID NOT SAY (issue #254).
 *
 * The page's own header prints eleven figures — the aircraft, the clock, the
 * distances, the battery arc, the media — and all eleven come off the `flights`
 * row or off `_flight_header`. This strip is the other half, measured in the
 * browser from the payload that is already downloaded (`lib/replay/analysis.ts`).
 *
 * ## It is ONE component and TWO screens
 *
 * The cockpit paints it under the identity row and the analysis view paints it
 * in its header. A figure written twice is a figure corrected once, and these
 * are the ones somebody quotes into an occurrence report.
 *
 * ## Every absence is the DASH and never a zero
 *
 * A record that did not publish a satellite count prints «—». Zero satellites is
 * a state an aircraft can genuinely be in for a few seconds after power-up, so
 * printing it where the answer is «we do not know» is inventing a fix loss —
 * ADR-026's rule, in the smallest possible place.
 *
 * ## What it does NOT print, and why
 *
 * There is no «señal RC mínima». `lib/replay/analysis.ts` has the measurement:
 * the record publishes the downlink about once a second and the samples in
 * between read 0, so a minimum taken off that column is 0 % on a flight whose
 * link was never in trouble. What is printed instead is the link LOSSES, counted
 * from the parser's own events, which is the honest source — and zero is a real
 * answer there.
 */

interface Props {
  figures: RecordFigures;
  /** For the two figures that come off the WIRE rather than off the series:
   *  the flight controller's firmware and the app that recorded it. */
  flight: ReplayFlight;
  copy: FlightAnalysisMessages;
  /** The DJI vocabulary, for naming the cause of a return home. */
  replay: ReplayMessages;
  locale: NumberLocale;
  absent: string;
  /**
   * Whether this is the ANALYSIS view rather than the cockpit.
   *
   * It governs two things and they are the two the cockpit cannot afford: the
   * breakdown by flight mode, and the note about where these figures come from.
   * On the replay screen every line of this strip is height taken off the map,
   * and the two figures whose provenance is not obvious already carry it in
   * their own LABEL — «(sobre la altura)» and «Ninguna anotada». The full
   * explanation lives one click away, on the screen that has room for it.
   */
  modes?: boolean;
}

/** One figure, in the shape the page header already uses. */
function Figure({ name, value }: { name: string; value: string }) {
  return (
    <div className="flex shrink-0 flex-col">
      <span className="text-meta text-muted-foreground">{name}</span>
      <span className="font-mono text-sm text-foreground">{value}</span>
    </div>
  );
}

export default function FlightFigures({
  figures,
  flight,
  copy,
  replay,
  locale,
  absent,
  modes = false,
}: Props) {
  const metres = (value: number | null, decimals: number) =>
    value === null ? absent : `${formatDecimals(value, decimals, absent, locale)} m`;

  const climb = figures.vertical.climbMs;
  const descent = figures.vertical.descentMs;

  const linkLoss = (() => {
    if (figures.linkLoss.count === 0) return copy.linkLossNone;
    const count = formatDecimals(figures.linkLoss.count, 0, absent, locale);
    // The duration is a stopwatch and not a clock, so it goes through `clock`
    // like every other elapsed time on this screen.
    const spent = clock(figures.linkLoss.totalMs);
    return figures.linkLoss.openAtTheEnd
      ? `${count} · ${spent} ${copy.linkLossUnfinished}`
      : `${count} · ${spent}`;
  })();

  const goHome = (() => {
    if (figures.goHome.count === 0) return copy.goHomeNone;
    const count = formatDecimals(figures.goHome.count, 0, absent, locale);
    const causes = figures.goHome.causes
      // `goHome` first and the flight modes second, in that order, because the
      // two dictionaries can name the same code and the specific one is the one
      // that carries the cause. An unknown code is printed raw rather than
      // dropped — firmware ships faster than anybody transcribes enums.
      .map((code) => label(replay.goHome, code) || label(replay.modes, code) || code)
      .filter(Boolean);
    return causes.length > 0 ? `${count} · ${causes.join(' · ')}` : count;
  })();

  return (
    <div className="flex shrink-0 flex-col gap-2 border-b border-border bg-card px-3 py-2 md:px-4">
      {/* ONE scrolling strip on a phone and not six wrapped rows, which is the
          shape the page header already took for the same reason: wrapped, this
          eats the height the map needs. */}
      <div className="flex gap-x-6 gap-y-2 overflow-x-auto pb-1 md:flex-wrap md:overflow-x-visible md:pb-0">
        <Figure
          name={copy.minSatellites}
          value={formatDecimals(figures.minSatellites, 0, absent, locale)}
        />
        <Figure
          name={copy.maxBatteryTemp}
          value={
            figures.maxBatteryTempC === null
              ? absent
              : `${formatDecimals(figures.maxBatteryTempC, 1, absent, locale)} °C`
          }
        />
        <Figure
          name={copy.maxClimb}
          value={climb === null ? absent : `${formatDecimals(climb, 1, absent, locale)} m/s`}
        />
        <Figure
          name={copy.maxDescent}
          value={descent === null ? absent : `${formatDecimals(descent, 1, absent, locale)} m/s`}
        />
        <Figure name={copy.linkLosses} value={linkLoss} />
        <Figure
          name={copy.seriousEvents}
          value={formatDecimals(figures.seriousCount, 0, absent, locale)}
        />
        <Figure name={copy.goHomeCount} value={goHome} />
        {/* Only where the record carried the pilot's own series — which means
            only to whoever the API served it to. */}
        {figures.maxPilotDistanceM !== null && (
          <Figure name={copy.maxPilotDistance} value={metres(figures.maxPilotDistanceM, 0)} />
        )}
        <Figure name={copy.firmware} value={flight.firmware ?? absent} />
        <Figure name={copy.appVersion} value={flight.app_version ?? absent} />
      </div>

      {modes && figures.modes.length > 0 && (
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <span className="text-meta text-muted-foreground">{copy.modeShare}</span>
          {figures.modes.map((share) => (
            <span key={share.code} className="font-mono text-[11px] text-foreground">
              {label(replay.modes, share.code) || share.code}{' '}
              <span className="text-muted-foreground">{clock(share.ms)}</span>
            </span>
          ))}
        </div>
      )}

      {/* Said where there is room for it. See `modes`: in the cockpit this note is
          three lines of map, and the two figures it qualifies carry their
          provenance in their own label. */}
      {modes && (
        <p className="max-w-[90ch] text-[11px] text-muted-foreground">{copy.figuresNote}</p>
      )}
    </div>
  );
}
