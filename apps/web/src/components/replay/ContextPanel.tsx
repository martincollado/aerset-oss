// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatDecimals, type NumberLocale } from '@numbers';
import { useState } from 'react';
import ContextSection, { keyed } from '@/components/replay/ContextSection';
import PapersBlock, { PaperRow } from '@/components/replay/PapersBlock';
import { studioButtonVariants } from '@/components/ui/button-studio';
import type { ReplayMessages } from '@/lib/i18n/messages';
import type { AboveLimit, ContextSegment, FlightContext, FlightPapers } from '@/lib/replay/context';
import { compassIndex } from '@/lib/replay/context';
import { clock } from '@/lib/replay/model';
import { cn } from '@/lib/utils';

/**
 * WHAT NO LOG VIEWER HAS: the flight, crossed with what the platform knows
 * (issue #244).
 *
 * open-dronelog, Airdata and the phone app all draw the same thing — the numbers
 * the aircraft recorded. This panel draws the other half: what OUR catalogue,
 * ENAIRE, MITECO, the AIS, the weather archive and NOAA said about that flight **at
 * the hour it happened**, plus the paperwork the studio held on that date. It is
 * the reason this screen is part of a product rather than a viewer.
 *
 * ## THE VOICE, which is the hardest requirement in the file (#223)
 *
 * Not one sentence here rules on the flight. The height block is the case that
 * proves it: it holds three numbers — what the catalogue says the limit at that
 * point was, what the log measured, and what ceiling the aircraft itself had
 * configured — and what it writes is «según nuestro catálogo, el límite en este
 * punto era X; la altura volada llegó a Y». There is no «infracción», no «ilegal»,
 * no green tick and no red cross, and the state of every section is carried by a
 * WORD rather than by a colour. The reader gets the halves and the sources; the
 * verdict belongs to whoever signs it.
 *
 * ## MOST OF THE SENTENCES ARE THE API'S, and that is deliberate
 *
 * `routes/flight_context.py` and `routes/flight_papers.py` compose their own
 * wording out of the shared catalogue in the reader's language, and store a KEY
 * rather than a phrase so that a flight sheet printed next year is not stuck in the
 * language of whoever pressed the button. That includes the ones that matter most:
 * why the AIS cannot answer for a flight from 2022, that ENAIRE's zones are «the
 * ones published today» because their service publishes no per-zone validity, that
 * the serial in the record is not the one in the inventory and what to do about it.
 * This component prints them and adds LABELS. A second wording on this side would
 * be two sentences about one fact — the #65 failure — and the server's is the one
 * that wins.
 *
 * ## An empty answer is an ANSWER, and it says whose
 *
 * «En la consulta a ENAIRE no consta ninguna zona UAS sobre el recorrido» is not
 * «no hay zonas», and the difference is the whole design: our base is not the
 * world. Every empty section names who was asked and with what date.
 *
 * ## The recompute is a REAL FORM, and there is exactly one of it
 *
 * `POST /v1/flights/{id}/context/recompute` is the API's, and the browser holds no
 * API token — it never has. So the button is a `<form method="post">` at the page's
 * own address, which the page answers by asking the API and redirecting back to
 * itself (`reproducir.astro`). That buys three things a `fetch` would not: it works
 * before this island hydrates, the wait is the browser's own and therefore honest,
 * and what comes back is the SERVER's answer rather than a repaint of this
 * component's hopes.
 *
 * ONE form and not one per section, because the crossing is one computation: nine
 * buttons for one job is nine ways to ask for it twice.
 *
 * ## The links are composed HERE, because the API sends ids and not addresses
 *
 * `flight_papers.py` answers `shoot_id`, `project_id`, `client_id` and the
 * storyboard's `project_id`; the studio's own routes are what turn those into
 * places. They were read off `pages/studio/` rather than remembered:
 * `rodajes/[id]`, `proyectos/[id]`, `clientes/[id]`,
 * `proyectos/[id]/storyboard` and `rodajes/[id]/operaciones` — that last one being
 * where the permit engine for a shoot actually lives, which is why the permits
 * block links to the shoot and not to a `/permisos` screen that does not exist.
 *
 * ## Nothing in here moves with the cursor
 *
 * The context is about the flight and not about the instant, so this panel does not
 * subscribe to the player at all. One exception, and it goes the other way:
 * clicking a stretch — above the limit, or inside a zone — SEEKS to it, because the
 * reason somebody reads that line is to go and look at it. Same promise the event
 * list makes with words.
 */

interface Props {
  copy: ReplayMessages;
  /** The id of the ROW, taken from the address like `FlightIdentity`'s. It is the
   *  form's action and the sheet's address, and nothing else. */
  flightId: string;
  context: FlightContext | null;
  papers: FlightPapers | null;
  /** The flight's own date, already written in this reader's convention by the
   *  page. Every document standing is printed beside it. */
  flightDateText: string;
  /** What the flown height did against the catalogue's limit, worked out from the
   *  column this screen already holds (`lib/replay/context.ts`). */
  above: AboveLimit | null;
  /** True when the page's own POST to the API came back a failure. */
  recomputeFailed?: boolean;
  numbers: NumberLocale;
  onSeek: (tMs: number) => void;
}

/** A figure with its unit, or the dash. Every number on this panel goes through
 *  `formatDecimals` with the READER's convention (issue #178). */
function figure(
  value: number | null,
  unit: string,
  decimals: number,
  copy: ReplayMessages,
  numbers: NumberLocale,
): string {
  if (value === null) return copy.unknownValue;
  return `${formatDecimals(value, decimals, copy.unknownValue, numbers)}${unit}`;
}

/** One label over one value, which is how the whole panel prints a datum. */
function Datum({ name, value }: { name: string; value: string }) {
  return (
    <div className="flex flex-col">
      <span className="text-[11px] text-muted-foreground">{name}</span>
      <span className="font-mono text-xs text-foreground">{value}</span>
    </div>
  );
}

/**
 * A bearing drawn as a small compass, with its cardinal and its degrees beside it.
 *
 * **The needle points where the wind CAME FROM**, which is the convention every
 * meteorological service publishes and the opposite of what an arrow suggests, so
 * the section says that in words once (`weatherDirectionNote`) rather than trusting
 * a drawing to carry it.
 *
 * Three things it deliberately does not do. It does not replace the number: the
 * cardinal rounds away up to eleven degrees, so both are printed and the degrees
 * are what somebody comparing this against a METAR needs. It carries
 * `aria-hidden` on the drawing and puts the reading in the text, because a needle
 * is not a reading to a screen reader. And it draws nothing at all when the
 * bearing is missing — a compass stuck at north would be a measurement this panel
 * invented, which is the one thing this whole feature exists to prevent.
 */
function Compass({
  deg,
  label,
  copy,
  numbers,
}: {
  deg: number | null;
  label: string;
  copy: ReplayMessages;
  numbers: NumberLocale;
}) {
  const point = compassIndex(deg);
  if (deg === null || point === null) return null;
  const said = `${copy.context.compassPoints[point]} (${figure(deg, '°', 0, copy, numbers)})`;
  return (
    <div className="flex items-center gap-1.5">
      <svg
        viewBox="0 0 24 24"
        className="size-5 shrink-0 text-muted-foreground"
        aria-hidden="true"
        focusable="false"
      >
        <circle cx="12" cy="12" r="9.5" fill="none" stroke="currentColor" strokeWidth="1" />
        {/* The four cardinal ticks, so the needle is read against something. */}
        {[0, 90, 180, 270].map((tick) => (
          <line
            key={tick}
            x1="12"
            y1="2.5"
            x2="12"
            y2="4.5"
            stroke="currentColor"
            strokeWidth="1"
            transform={`rotate(${tick} 12 12)`}
          />
        ))}
        <g transform={`rotate(${deg} 12 12)`} className="text-foreground">
          <line x1="12" y1="12" x2="12" y2="4" stroke="currentColor" strokeWidth="1.6" />
          <circle cx="12" cy="4" r="1.6" fill="currentColor" />
        </g>
      </svg>
      <Datum name={label} value={said} />
    </div>
  );
}

/** A studio link, and never one for an id the API did not send. */
function Link({ href, text }: { href: string; text: string }) {
  return (
    <a href={href} className={cn('text-[11px]', studioButtonVariants({ variant: 'row' }))}>
      {text}
    </a>
  );
}

export default function ContextPanel({
  copy,
  flightId,
  context,
  papers,
  flightDateText,
  above,
  recomputeFailed = false,
  numbers,
  onSeek,
}: Props) {
  /**
   * True from the moment the form is submitted until the browser leaves.
   *
   * The wait is honest because it says what is being waited for — five providers
   * over one window — instead of spinning: a button that goes grey with no sentence
   * is a screen that looks broken for the seconds an ENAIRE query takes.
   */
  const [asking, setAsking] = useState(false);

  const basisWord =
    context?.height.data.limitBasis === 'zone'
      ? copy.context.heightBasisZone
      : context?.height.data.limitBasis === 'catalogue'
        ? copy.context.heightBasisCatalogue
        : null;

  /** «01:12 → 07:12», clickable, for each stretch of the track inside something.
   *  A segment with no moment at either end is not drawn: a button that seeks
   *  nowhere is worse than no button. */
  const segmentButtons = (segments: ContextSegment[], label: string) => {
    const usable = segments.filter((segment) => segment.fromMs !== null);
    if (usable.length === 0) return null;
    return (
      <span className="flex flex-wrap items-baseline gap-1">
        <span className="text-[11px] text-muted-foreground">{label}:</span>
        {keyed(usable, (segment) => `${segment.fromMs}-${segment.toMs}`).map(({ item, key }) => (
          <button
            key={key}
            type="button"
            onClick={() => onSeek(item.fromMs as number)}
            className="rounded border border-border px-1.5 py-0.5 font-mono text-[11px] text-foreground hover:bg-accent"
          >
            {clock(item.fromMs as number)}
            {item.toMs !== null ? ` → ${clock(item.toMs)}` : ''}
          </button>
        ))}
      </span>
    );
  };

  const recompute = (
    /* At the PAGE's address and not the API's: the browser has no token. See the
       header. */
    <form
      method="post"
      action={`/studio/vuelos/${flightId}/reproducir`}
      onSubmit={() => setAsking(true)}
      className="flex flex-col gap-1"
    >
      {/* No named field: this page answers one POST and one only, so the
          submission itself is the whole message. */}
      <button
        type="submit"
        disabled={asking}
        className="w-fit rounded-md border border-border px-2 py-1 text-[11px] text-foreground hover:bg-accent disabled:opacity-60"
      >
        {copy.context.recomputeCta}
      </button>
      {asking && (
        <p className="max-w-[62ch] text-[11px] text-muted-foreground" role="status">
          {copy.context.recomputing}
        </p>
      )}
    </form>
  );

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="shrink-0 border-b border-border px-3 pt-3 pb-2">
        <h2 className="text-meta text-muted-foreground">{copy.context.heading}</h2>
        <p className="mt-1 max-w-[62ch] text-[11px] text-muted-foreground">{copy.context.note}</p>
        <div className="mt-2 flex flex-wrap items-start gap-x-3 gap-y-2">
          {recompute}
          {/* The sheet already exists (`/studio/vuelos/<id>/hoja`, #241) and it is
              reachable from here because this is the screen where somebody wants
              it. A plain link and not a `fetch`: the file lands on the device and
              opens later with no coverage. */}
          <a
            href={`/studio/vuelos/${flightId}/hoja`}
            className="w-fit rounded-md border border-border px-2 py-1 text-[11px] text-foreground hover:bg-accent"
          >
            {copy.context.sheetCta}
          </a>
        </div>
        <p className="mt-1 max-w-[62ch] text-[11px] text-muted-foreground">
          {copy.context.sheetNote}
        </p>
        {context?.computedAt && (
          <p className="mt-1 text-[11px] text-muted-foreground">
            {copy.context.computedLabel} {context.computedAt}
          </p>
        )}
        {recomputeFailed && (
          <p className="mt-1 max-w-[62ch] text-[11px] text-destructive" role="alert">
            {copy.context.recomputeFailed}
          </p>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {context === null ? (
          /* The API answers 404 for this, and it is NOT an error: work nobody has
             asked for. The offer is the form above, which is why this says so in
             words and does not carry a second button. */
          <div className="px-3 py-4">
            <h3 className="text-meta text-foreground">{copy.context.pendingTitle}</h3>
            <p className="mt-2 max-w-[62ch] text-xs text-muted-foreground">
              {copy.context.pendingBody}
            </p>
          </div>
        ) : (
          <>
            <ContextSection
              copy={copy}
              title={copy.context.sectionWindow}
              envelope={context.window}
            >
              <div className="flex flex-wrap gap-x-5 gap-y-2">
                <Datum
                  name={copy.context.windowDateLabel}
                  value={context.window.data.date ?? copy.unknownValue}
                />
                <Datum
                  name={copy.context.windowStartLabel}
                  value={context.window.data.start ?? copy.unknownValue}
                />
                <Datum
                  name={copy.context.windowEndLabel}
                  value={context.window.data.end ?? copy.unknownValue}
                />
                <Datum
                  name={copy.context.windowDurationLabel}
                  value={figure(context.window.data.durationMin, ' min', 0, copy, numbers)}
                />
                <Datum
                  name={copy.context.windowTimezoneLabel}
                  value={context.window.data.timezone ?? copy.unknownValue}
                />
              </div>
            </ContextSection>

            <ContextSection copy={copy} title={copy.context.sectionTrack} envelope={context.track}>
              <div className="flex flex-wrap gap-x-5 gap-y-2">
                <Datum
                  name={copy.context.trackSourceLabel}
                  value={
                    context.track.data.source
                      ? /* An unknown geometry prints raw rather than being dropped:
                           a source that grew is not a bug here. */
                        (copy.context.trackSources[context.track.data.source] ??
                        context.track.data.source)
                      : copy.unknownValue
                  }
                />
                <Datum
                  name={copy.context.trackPointsLabel}
                  value={figure(context.track.data.pointCount, '', 0, copy, numbers)}
                />
                <Datum
                  name={copy.context.trackSampledLabel}
                  value={figure(context.track.data.sampled, '', 0, copy, numbers)}
                />
                <Datum
                  name={copy.context.trackStepLabel}
                  value={figure(context.track.data.stepM, ' m', 0, copy, numbers)}
                />
                <Datum
                  name={copy.context.trackLengthLabel}
                  value={figure(context.track.data.lengthM, ' m', 0, copy, numbers)}
                />
              </div>
            </ContextSection>

            <ContextSection copy={copy} title={copy.context.sectionZones} envelope={context.zones}>
              {context.zones.data.length === 0 ? (
                <p className="max-w-[62ch] text-xs text-muted-foreground">
                  {copy.context.zonesEmpty}
                </p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {keyed(
                    context.zones.data,
                    (zone) => `${zone.identifier ?? ''}-${zone.name ?? ''}`,
                  ).map(({ item: zone, key }) => (
                    <li key={key} className="flex flex-col gap-0.5">
                      <span className="text-xs text-foreground">
                        {zone.name ?? zone.identifier ?? copy.unknownValue}
                      </span>
                      {zone.kind && (
                        <span className="text-[11px] text-warn">
                          {/* An ENAIRE kind this catalogue has never met prints raw
                              rather than being dropped: a gap in a list is
                              invisible. */}
                          {copy.context.zoneKinds[zone.kind] ?? zone.kind}
                        </span>
                      )}
                      {(zone.lowerLimit || zone.upperLimit) && (
                        <span className="font-mono text-[11px] text-muted-foreground">
                          {copy.context.zonesLimitsLabel}: {zone.lowerLimit ?? copy.unknownValue} →{' '}
                          {zone.upperLimit ?? copy.unknownValue}
                        </span>
                      )}
                      {segmentButtons(zone.segments, copy.context.zonesSegmentsLabel)}
                      {/* ENAIRE's own condition, printed as it arrives. Rewriting
                          somebody else's requirement is rewriting the evidence. */}
                      {zone.message && (
                        <span className="text-[11px] text-muted-foreground">{zone.message}</span>
                      )}
                      {zone.updatedAt && (
                        <span className="text-[11px] text-muted-foreground">
                          {copy.context.zonesUpdatedLabel} {zone.updatedAt}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </ContextSection>

            <ContextSection copy={copy} title={copy.context.sectionNotam} envelope={context.notam}>
              {context.notam.data.length === 0 ? (
                <p className="max-w-[62ch] text-xs text-muted-foreground">
                  {copy.context.notamEmpty}
                </p>
              ) : (
                <ul className="flex flex-col gap-2">
                  {keyed(
                    context.notam.data,
                    (notam) => `${notam.notamId ?? ''}-${notam.validFrom ?? ''}`,
                  ).map(({ item: notam, key }) => (
                    <li key={key} className="flex flex-col gap-0.5">
                      <span className="font-mono text-xs text-foreground">
                        {notam.notamId ?? copy.unknownValue}
                      </span>
                      {(notam.validFrom || notam.validTo) && (
                        <span className="font-mono text-[11px] text-muted-foreground">
                          {copy.context.notamValidityLabel}: {notam.validFrom ?? copy.unknownValue}{' '}
                          → {notam.validTo ?? copy.unknownValue}
                        </span>
                      )}
                      {(notam.lowerText || notam.upperText) && (
                        /* Items F and G VERBATIM, with their unit and their
                           vertical reference. The Q-line's feet are printed
                           nowhere: as metres they inflate a ceiling by three,
                           which `geo.py` writes down. */
                        <span className="font-mono text-[11px] text-muted-foreground">
                          {copy.context.notamLimitsLabel}: {notam.lowerText ?? copy.unknownValue} →{' '}
                          {notam.upperText ?? copy.unknownValue}
                        </span>
                      )}
                      {notam.text && (
                        <span className="text-[11px] break-words text-muted-foreground">
                          {notam.text}
                        </span>
                      )}
                      {notam.notes.map((note) => (
                        <span key={note} className="text-[11px] text-muted-foreground">
                          {note}
                        </span>
                      ))}
                    </li>
                  ))}
                </ul>
              )}
            </ContextSection>

            <ContextSection
              copy={copy}
              title={copy.context.sectionProtected}
              envelope={context.protectedAreas}
            >
              {context.protectedAreas.data.length === 0 ? (
                <p className="max-w-[62ch] text-xs text-muted-foreground">
                  {copy.context.protectedEmpty}
                </p>
              ) : (
                <>
                  <ul className="flex flex-col gap-2">
                    {keyed(context.protectedAreas.data, (area) => area.name).map(
                      ({ item: area, key }) => (
                        <li key={key} className="flex flex-col gap-0.5">
                          <span className="text-xs text-foreground">{area.name}</span>
                          {area.designation && (
                            <span className="text-[11px] text-muted-foreground">
                              {copy.context.protectedDesignationLabel}: {area.designation}
                            </span>
                          )}
                          {/* WHO to ask is the useful output, which is why it is the
                              line in the strongest ink. */}
                          {area.authority && (
                            <span className="text-[11px] text-foreground">
                              {copy.context.protectedAuthorityLabel}: {area.authority}
                            </span>
                          )}
                          {segmentButtons(area.segments, copy.context.zonesSegmentsLabel)}
                          {area.region && (
                            <span className="text-[11px] text-muted-foreground">{area.region}</span>
                          )}
                        </li>
                      ),
                    )}
                  </ul>
                  <p className="max-w-[62ch] text-[11px] text-muted-foreground">
                    {copy.context.protectedNote}
                  </p>
                </>
              )}
            </ContextSection>

            <ContextSection
              copy={copy}
              title={copy.context.sectionHeight}
              envelope={context.height}
            >
              <div className="flex flex-wrap gap-x-5 gap-y-2">
                <Datum
                  name={
                    basisWord
                      ? `${copy.context.heightLimitLabel} (${basisWord})`
                      : copy.context.heightLimitLabel
                  }
                  value={figure(context.height.data.limitM, ' m', 0, copy, numbers)}
                />
                <Datum
                  name={copy.context.heightFlownLabel}
                  value={figure(context.height.data.flownMaxM, ' m', 0, copy, numbers)}
                />
                {/* Always a dash today, and the label still shows: the record has
                    the field and our columns do not store it (0107). A 120 under
                    this label would be a measurement we invented. */}
                <Datum
                  name={copy.context.heightLoggedLabel}
                  value={figure(context.height.data.loggedAllowedM, ' m', 0, copy, numbers)}
                />
              </div>
              {context.height.data.limitZone && (
                <p className="text-[11px] text-muted-foreground">{context.height.data.limitZone}</p>
              )}

              {/* THE SENTENCE. Two halves out of the catalogue with the two figures
                  between them, and nothing after them: the reader is told what the
                  catalogue says and what the log measured, and the conclusion is
                  theirs (#223). */}
              {above && above.spans.length > 0 ? (
                <>
                  <p className="max-w-[62ch] text-xs text-foreground">
                    {copy.context.heightAdviceLead}{' '}
                    <span className="font-mono">
                      {figure(above.limitM, ' m', 0, copy, numbers)}
                    </span>
                    {copy.context.heightAdviceThen}{' '}
                    <span className="font-mono">
                      {figure(
                        Number.isFinite(above.peakM) ? above.peakM : null,
                        ' m',
                        0,
                        copy,
                        numbers,
                      )}
                    </span>
                    .
                  </p>
                  <div className="flex flex-col gap-1">
                    <span className="text-[11px] text-muted-foreground">
                      {copy.context.heightAboveLabel}
                    </span>
                    <ul className="flex flex-wrap gap-1">
                      {keyed(above.spans, (span) => `${span.fromMs}-${span.toMs}`).map(
                        ({ item: span, key }) => (
                          <li key={key}>
                            {/* Clicking goes there, which is the same promise the
                                event list makes with words. */}
                            <button
                              type="button"
                              onClick={() => onSeek(span.fromMs)}
                              className="rounded-md border border-border px-2 py-1 font-mono text-[11px] text-foreground hover:bg-accent"
                            >
                              {clock(span.fromMs)} → {clock(span.toMs)} ·{' '}
                              {copy.context.heightPeakLabel}{' '}
                              {figure(span.peakM, ' m', 0, copy, numbers)}
                            </button>
                          </li>
                        ),
                      )}
                    </ul>
                  </div>
                </>
              ) : (
                above && (
                  <p className="max-w-[62ch] text-xs text-muted-foreground">
                    {copy.context.heightAboveNone}
                  </p>
                )
              )}
            </ContextSection>

            <ContextSection
              copy={copy}
              title={copy.context.sectionTerrain}
              envelope={context.terrain}
            >
              <Datum
                name={copy.context.terrainElevationLabel}
                value={figure(context.terrain.data.elevationM, ' m', 0, copy, numbers)}
              />
              {/* The obstacle survey carries its OWN availability inside the
                  terrain, and it is drawn as its own block for that reason: an
                  empty list is not a clear sky — the survey only covers aerodrome
                  surroundings, and `geo.py` says so about the same data. */}
              <ContextSection
                copy={copy}
                title={copy.context.obstaclesLabel}
                envelope={context.terrain.data.obstacles}
              >
                {context.terrain.data.obstacles.obstacles.length === 0 ? (
                  <p className="max-w-[62ch] text-xs text-muted-foreground">
                    {copy.context.obstaclesEmpty}
                  </p>
                ) : (
                  <ul className="flex flex-col gap-1">
                    {keyed(
                      context.terrain.data.obstacles.obstacles,
                      (obstacle) => `${obstacle.name ?? ''}-${obstacle.kind ?? ''}`,
                    ).map(({ item: obstacle, key }) => (
                      <li key={key} className="flex flex-col">
                        <span className="text-xs text-foreground">
                          {obstacle.name ?? obstacle.kind ?? copy.unknownValue}
                        </span>
                        <span className="font-mono text-[11px] text-muted-foreground">
                          {copy.context.obstacleTopLabel}{' '}
                          {figure(obstacle.topM, ' m', 0, copy, numbers)} ·{' '}
                          {copy.context.obstacleHeightLabel}{' '}
                          {figure(obstacle.heightM, ' m', 0, copy, numbers)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </ContextSection>
            </ContextSection>

            <ContextSection
              copy={copy}
              title={copy.context.sectionWeather}
              envelope={context.weather}
            >
              <div className="flex flex-wrap items-start gap-x-5 gap-y-2">
                <Datum
                  name={copy.context.weatherWindLabel}
                  value={figure(context.weather.data.windMs, ' m/s', 1, copy, numbers)}
                />
                <Datum
                  name={copy.context.weatherGustsLabel}
                  value={figure(context.weather.data.gustsMs, ' m/s', 1, copy, numbers)}
                />
                <Compass
                  deg={context.weather.data.windDirectionDeg}
                  label={copy.context.weatherDirectionLabel}
                  copy={copy}
                  numbers={numbers}
                />
                {/* What a drone at the top of the open category was actually in.
                    The height comes from the payload — see `ContextWeather`. */}
                {context.weather.data.aloftM !== null && (
                  <Datum
                    name={copy.context.weatherAloftLabel.replace(
                      '{m}',
                      figure(context.weather.data.aloftM, '', 0, copy, numbers),
                    )}
                    value={figure(context.weather.data.windMsAloft, ' m/s', 1, copy, numbers)}
                  />
                )}
                <Compass
                  deg={context.weather.data.windDirectionDegAloft}
                  label={copy.context.weatherDirectionAloftLabel.replace(
                    '{m}',
                    figure(context.weather.data.aloftM, '', 0, copy, numbers),
                  )}
                  copy={copy}
                  numbers={numbers}
                />
                <Datum
                  name={copy.context.weatherTemperatureLabel}
                  value={figure(context.weather.data.temperatureC, ' °C', 1, copy, numbers)}
                />
                <Datum
                  name={copy.context.weatherPrecipitationLabel}
                  value={figure(context.weather.data.precipitationMm, ' mm', 1, copy, numbers)}
                />
                <Datum
                  name={copy.context.weatherCloudLabel}
                  value={figure(context.weather.data.cloudCoverPct, ' %', 0, copy, numbers)}
                />
                <Datum
                  name={copy.context.weatherPressureLabel}
                  value={figure(context.weather.data.pressureHpa, ' hPa', 0, copy, numbers)}
                />
              </div>
              {/* Said once, in words, because a needle cannot carry it and a reader
                  who assumes the other way reads every wind on this panel backwards. */}
              {context.weather.data.windDirectionDeg !== null && (
                <p className="mt-2 max-w-[62ch] text-[11px] text-muted-foreground">
                  {copy.context.weatherDirectionNote}
                </p>
              )}
            </ContextSection>

            <ContextSection copy={copy} title={copy.context.sectionKp} envelope={context.kp}>
              <div className="flex flex-wrap gap-x-5 gap-y-2">
                <Datum
                  name={
                    context.kp.data.at
                      ? `${copy.context.kpLabel} (${copy.context.kpAtLabel} ${context.kp.data.at})`
                      : copy.context.kpLabel
                  }
                  value={figure(context.kp.data.value, '', 1, copy, numbers)}
                />
                {context.kp.data.scale && (
                  <Datum name={copy.context.kpScaleLabel} value={context.kp.data.scale} />
                )}
              </div>
            </ContextSection>
          </>
        )}

        {papers !== null && (
          <>
            <div className="border-t border-border px-3 pt-3 pb-1">
              <h2 className="text-meta text-muted-foreground">{copy.papers.heading}</h2>
              {/* The API's own sentence about the date everything below is judged
                  against. Ours is the fallback for a body that carried none. */}
              <p className="mt-1 max-w-[62ch] text-[11px] text-muted-foreground">
                {papers.asOf ?? copy.papers.note}
              </p>
            </div>

            <PapersBlock
              copy={copy}
              title={copy.papers.pilotHeading}
              block={papers.pilot}
              flightDateText={flightDateText}
              lead={
                <>
                  <div className="flex flex-wrap gap-x-5 gap-y-2">
                    {papers.pilot.nameOnTheFlight && (
                      <Datum
                        name={copy.papers.pilotNameLabel}
                        value={papers.pilot.nameOnTheFlight}
                      />
                    )}
                    {papers.pilot.competencyCert && (
                      <Datum
                        name={copy.papers.pilotCompetencyLabel}
                        value={papers.pilot.competencyCert}
                      />
                    )}
                  </div>
                  {/* The matched crew file, with a way to open it. Whether it
                      matched at all is said by the API's own sentence above. */}
                  {papers.pilot.crewMemberName && (
                    <span className="flex flex-wrap items-baseline gap-x-2">
                      <span className="text-[11px] text-muted-foreground">
                        {copy.papers.pilotCrewLabel}:
                      </span>
                      <span className="text-xs text-foreground">{papers.pilot.crewMemberName}</span>
                      {papers.pilot.crewMemberId && (
                        <Link
                          href={`/studio/tripulacion/${papers.pilot.crewMemberId}`}
                          text={copy.papers.openLink}
                        />
                      )}
                    </span>
                  )}
                  {/* More than one file matched, and the API chose none. Neither
                      does this screen: attributing documents to one of them would
                      be a guess printed as a fact. */}
                  {papers.pilot.candidates.length > 0 && (
                    <span className="flex flex-wrap items-baseline gap-x-2">
                      <span className="text-[11px] text-muted-foreground">
                        {copy.papers.pilotCandidatesLabel}:
                      </span>
                      {papers.pilot.candidates.map((candidate) => (
                        <Link
                          key={candidate.id}
                          href={`/studio/tripulacion/${candidate.id}`}
                          text={candidate.name}
                        />
                      ))}
                    </span>
                  )}
                  {papers.pilot.insuranceNote && (
                    <span className="text-[11px] text-muted-foreground">
                      {copy.papers.insuranceLabel}: {papers.pilot.insuranceNote}
                    </span>
                  )}
                </>
              }
            />

            <PapersBlock
              copy={copy}
              title={copy.papers.operatorHeading}
              block={papers.operator}
              flightDateText={flightDateText}
              lead={
                <>
                  <div className="flex flex-wrap gap-x-5 gap-y-2">
                    {papers.operator.registrationNumber && (
                      <Datum
                        name={copy.papers.operatorRegistrationLabel}
                        value={papers.operator.registrationNumber}
                      />
                    )}
                  </div>
                  {papers.operator.isTheAccountHolder && (
                    <span className="text-[11px] text-muted-foreground">
                      {copy.papers.operatorIsAccountHolder}
                    </span>
                  )}
                  {papers.operator.insuranceNote && (
                    <span className="text-[11px] text-muted-foreground">
                      {copy.papers.insuranceLabel}: {papers.operator.insuranceNote}
                    </span>
                  )}
                </>
              }
            />

            <PapersBlock
              copy={copy}
              title={copy.papers.aircraftHeading}
              block={papers.aircraft}
              flightDateText={flightDateText}
              lead={
                <>
                  <div className="flex flex-wrap gap-x-5 gap-y-2">
                    {papers.aircraft.name && (
                      <Datum name={copy.papers.aircraftNameLabel} value={papers.aircraft.name} />
                    )}
                    {papers.aircraft.registration && (
                      <Datum
                        name={copy.papers.aircraftRegistrationLabel}
                        value={papers.aircraft.registration}
                      />
                    )}
                    {/* The serials are printed HERE and nowhere else on this
                        screen: the header deliberately shows the aircraft's name
                        and never its serial, and this block is the one place where
                        the two figures ARE the point. */}
                    {papers.aircraft.serial && (
                      <Datum
                        name={copy.papers.aircraftSerialLabel}
                        value={papers.aircraft.serial}
                      />
                    )}
                    {papers.aircraft.serialInTheRecord && (
                      <Datum
                        name={copy.papers.aircraftSerialInRecordLabel}
                        value={papers.aircraft.serialInTheRecord}
                      />
                    )}
                  </div>
                  {/* The API's own sentence for a discrepancy: a fact about our two
                      records plus what to do, never an accusation. Ours only covers
                      the case where there is nothing to compare. */}
                  {papers.aircraft.discrepancy ? (
                    <p className="max-w-[62ch] text-[11px] text-warn">
                      {papers.aircraft.discrepancy}
                    </p>
                  ) : (
                    papers.aircraft.serialMatches === null && (
                      <p className="max-w-[62ch] text-[11px] text-muted-foreground">
                        {copy.papers.aircraftSerialUnknown}
                      </p>
                    )
                  )}
                </>
              }
            />

            <ContextSection copy={copy} title={copy.papers.shootHeading} envelope={papers.shoot}>
              <div className="flex flex-wrap gap-x-5 gap-y-2">
                {papers.shoot.scheduledDate && (
                  <Datum name={copy.papers.shootDateLabel} value={papers.shoot.scheduledDate} />
                )}
              </div>
              {papers.shoot.shootId && (
                <Link
                  href={`/studio/rodajes/${papers.shoot.shootId}`}
                  text={copy.papers.openLink}
                />
              )}
              {papers.shoot.projectTitle && (
                <span className="flex flex-wrap items-baseline gap-x-2">
                  <span className="text-[11px] text-muted-foreground">
                    {copy.papers.projectLabel}:
                  </span>
                  <span className="text-xs text-foreground">{papers.shoot.projectTitle}</span>
                  {papers.shoot.projectId && (
                    <Link
                      href={`/studio/proyectos/${papers.shoot.projectId}`}
                      text={copy.papers.openLink}
                    />
                  )}
                </span>
              )}
              {papers.shoot.clientName && (
                <span className="flex flex-wrap items-baseline gap-x-2">
                  <span className="text-[11px] text-muted-foreground">
                    {copy.papers.clientLabel}:
                  </span>
                  <span className="text-xs text-foreground">{papers.shoot.clientName}</span>
                  {papers.shoot.clientId && (
                    <Link
                      href={`/studio/clientes/${papers.shoot.clientId}`}
                      text={copy.papers.openLink}
                    />
                  )}
                </span>
              )}
              {/* The storyboard hangs off the shoot's PROJECT, and so does its
                  address. It is nested here because that is where the API nests it:
                  a flight with no shoot has no storyboard section at all, which is
                  a different fact from one that could not be consulted. */}
              {papers.shoot.storyboard && (
                <ContextSection
                  copy={copy}
                  title={copy.papers.storyboardLabel}
                  envelope={papers.shoot.storyboard}
                >
                  <div className="flex flex-wrap gap-x-5 gap-y-2">
                    <Datum
                      name={copy.papers.storyboardFramesLabel}
                      value={figure(papers.shoot.storyboard.frames, '', 0, copy, numbers)}
                    />
                    <Datum
                      name={copy.papers.storyboardHereLabel}
                      value={figure(
                        papers.shoot.storyboard.framesForThisShoot,
                        '',
                        0,
                        copy,
                        numbers,
                      )}
                    />
                  </div>
                  {papers.shoot.storyboard.projectId && (
                    <Link
                      href={`/studio/proyectos/${papers.shoot.storyboard.projectId}/storyboard`}
                      text={copy.papers.openLink}
                    />
                  )}
                </ContextSection>
              )}
            </ContextSection>

            <ContextSection
              copy={copy}
              title={copy.papers.permitsHeading}
              envelope={papers.permits}
            >
              {papers.permits.requirements.length === 0 ? (
                <p className="max-w-[62ch] text-xs text-muted-foreground">
                  {copy.papers.permitsEmpty}
                </p>
              ) : (
                <ul className="flex flex-col gap-3">
                  {keyed(papers.permits.requirements, (requirement) => requirement.code).map(
                    ({ item: requirement, key }) => (
                      <li key={key} className="flex flex-col gap-0.5">
                        <span className="text-xs text-foreground">{requirement.title}</span>
                        {requirement.authority && (
                          <span className="text-[11px] text-muted-foreground">
                            {copy.papers.permitAuthorityLabel}: {requirement.authority}
                          </span>
                        )}
                        {requirement.proofs.length > 0 && (
                          <span className="text-[11px] text-muted-foreground">
                            {copy.papers.permitProofsLabel}: {requirement.proofs.join(' · ')}
                          </span>
                        )}
                        {requirement.papers.length > 0 && (
                          <ul className="mt-1 flex flex-col gap-1">
                            {keyed(
                              requirement.papers,
                              (paper) => `${paper.id ?? ''}-${paper.kind}`,
                            ).map(({ item, key: paperKey }) => (
                              <li key={paperKey}>
                                <PaperRow
                                  copy={copy}
                                  paper={item}
                                  flightDateText={flightDateText}
                                />
                              </li>
                            ))}
                          </ul>
                        )}
                        {/* A gap NAMED, which is the opposite of a verdict: it says
                            what is not on record, not that the flight was wrong. */}
                        {requirement.gaps.map((gap) => (
                          <span key={gap} className="text-[11px] text-warn">
                            {gap}
                          </span>
                        ))}
                      </li>
                    ),
                  )}
                </ul>
              )}
              {/* The permit engine for a shoot lives on the shoot's own operations
                  screen, so that is where this links: there is no `/permisos`
                  screen, and inventing one is how a link outlives its page. */}
              {papers.shoot.shootId && (
                <Link
                  href={`/studio/rodajes/${papers.shoot.shootId}/operaciones`}
                  text={copy.papers.openLink}
                />
              )}
            </ContextSection>
          </>
        )}
      </div>
    </div>
  );
}
