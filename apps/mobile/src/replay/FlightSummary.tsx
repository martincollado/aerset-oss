// SPDX-License-Identifier: AGPL-3.0-or-later
import { Text, View } from 'react-native';
import { formatCount, formatDuration, formatMetres } from '@/format';
import type { Locale } from '@/i18n';
import type { Messages } from '@/i18n/messages';
import { useTheme } from '@/theme/useTheme';
import { Chip, type ChipTone, Divider, Row, SectionHeader } from '@/ui';
import type { FlightContext } from './context';
import { type MediaSummary, spanText, summaryText } from './media';
import { TrackMap } from './TrackMap';
import type { Replay, ReplayEvent } from './telemetry';

/**
 * THE FLIGHT ON A PHONE — the black box read out, instead of a replay.
 *
 * The owner looked at the `WebView` on an iPhone and said it plainly: «el visor
 * de reproducir vuelo en el móvil queda fatal; en un dispositivo tan pequeño no
 * aporta. En el móvil un resumen, y si quieres ver más, ábrelo en el iPad o en la
 * web». This component is that summary. It is not a smaller replay and it is not
 * a second flight sheet — it is the ANSWER the replay was being opened for, in
 * the four things a phone can show well: the figures, the shape of the track, the
 * events, and what the platform knows about that day.
 *
 * ## What it deliberately repeats, and what it does not
 *
 * Three of its figures — duration, maximum height, maximum distance — are also on
 * the flight's own sheet, and that overlap is a decision. The sheet is a RECORD:
 * who flew, where, and what was logged. This is a READING of the black box, and a
 * reading missing three of its eight numbers would send somebody back a screen to
 * assemble the flight in their head. The five that are only here — the distance
 * flown, the top speed, the battery at each end, the photographs and the seconds
 * of video — cannot be on the sheet at all: `FlightOut` does not publish them,
 * they live in the stored telemetry.
 *
 * The context block, on the other hand, is drawn ONLY here: the sheet does not
 * show it today, and the day it does this block goes rather than the sheet's.
 *
 * ## No verdicts, anywhere on this screen
 *
 * A severity colours a chip and decides nothing else; a zone that was crossed is
 * printed with its catalogue word and no tone at all. That is #223's rule and it
 * is the same rule the web's own panel follows: this screen MEASURES a flight, it
 * does not judge one.
 */

/**
 * How many events are listed before the screen stops and points at the replay.
 *
 * A DJI record raises between a handful and a few hundred, and a phone summary
 * that is nine tenths timeline is the thing the owner rejected, in a different
 * shape. Twelve is about a screenful on a 393 pt device; what is left is counted
 * out loud, so the list never quietly ends.
 */
export const EVENTS_SHOWN = 12;

/**
 * The numerals of the two blocks the SCREEN draws AFTER the summary.
 *
 * The summary opens at `02` and its last block is the context — which is drawn
 * ONLY when there is a document to draw. So the way out is `05` on a flight
 * nobody has computed the context for and `06` on one that has, and the caller
 * asks instead of hard-coding a numeral: on the simulator, on 2026-09-10, the
 * screen printed `// 04` and then `// 06`, and an index that skips is not an
 * index (the rule of #204). It lives beside the component that decides, because
 * a second place that decides the same thing is a second place that can be wrong.
 *
 * The link's block takes the numeral after the way out, and NOT the one before
 * it, which is the whole reason the column is ordered this way: that block only
 * exists once a link of this flight does, so numbering it first would renumber
 * «Verlo entero» underneath the finger that just pressed it — `// 05` before the
 * tap and `// 06` after. A numeral that dances is not identity (DESIGN.md,
 * #114); one that ends the column can appear and disappear without moving
 * anything.
 *
 * Both are returned at once because renumbering a column means renumbering the
 * WHOLE column, and a column numbered in two places is a column that will
 * eventually be numbered twice differently.
 */
export function numeralsAfterSummary(context: FlightContext | null): {
  /** «Verlo entero» — the way out, always drawn. */
  full: string;
  /** «El enlace» — the band and the live links, drawn only when one exists. */
  link: string;
} {
  return context ? { full: '06', link: '07' } : { full: '05', link: '06' };
}

/** `serious` → destructive, `warning` → warn, `info` → muted. The web's own map
 *  (`components/replay/EventList.tsx`), which is why an unknown word is neutral
 *  and not a fourth colour. */
function toneFor(severity: string): ChipTone {
  if (severity === 'serious') return 'bad';
  if (severity === 'warning') return 'warn';
  return 'neutral';
}

function severityWord(severity: string, copy: Messages): string {
  const words = copy.replay.severity;
  if (severity === 'serious') return words.serious;
  if (severity === 'warning') return words.warning;
  if (severity === 'info') return words.info;
  // A vocabulary that grew, printed as it arrived. See `ReplayMessages.severity`.
  return severity;
}

/** `93412` → `1:33`. The timeline's own clock: minutes since take-off. */
/**
 * A stable key per row, and the counter is why this is not just the composite.
 *
 * A log legitimately raises the same code twice in the same millisecond — an
 * `AppWarn` mirrored by an `AppSeriousWarn` is one of the shapes `djilog` reads
 * — so `t_ms + kind + code` is not unique. The position in the array is not a
 * key either: this list is sorted, so a row inserted earlier would renumber
 * every row after it and React would re-mount the tail. The occurrence number
 * belongs to the EVENT and survives that.
 */
function keyed(events: readonly ReplayEvent[]): { key: string; event: ReplayEvent }[] {
  const seen = new Map<string, number>();
  return events.map((event) => {
    const composite = `${event.tMs}-${event.kind}-${event.code}`;
    const nth = (seen.get(composite) ?? 0) + 1;
    seen.set(composite, nth);
    return { key: `${composite}-${nth}`, event };
  });
}

export function sinceTakeoff(tMs: number): string {
  const total = Math.max(0, Math.round(tMs / 1000));
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

export function FlightSummary({
  replay,
  context,
  copy,
  locale,
}: {
  replay: Replay;
  /** `null` when nobody has computed it, or when the read failed. Then no block. */
  context: FlightContext | null;
  copy: Messages;
  locale: Locale;
}) {
  const { colors, space, type } = useTheme();
  const { figures, media } = replay;

  const metres = (value: number | null): string | null =>
    value === null ? null : formatMetres(value, locale, copy.common.metresShort);
  const count = (value: number | null): string | null =>
    value === null ? null : formatCount(value, locale);

  const rows: [string, string | null][] = [
    [
      copy.flights.duration,
      figures.durationMin === null
        ? null
        : formatDuration(figures.durationMin, copy.common.minutesShort),
    ],
    [copy.flights.maxAltitude, metres(figures.maxAltitudeM)],
    [copy.flights.maxDistance, metres(figures.maxDistanceM)],
    [copy.replay.travelled, metres(figures.travelledM)],
    [
      copy.replay.maxSpeed,
      figures.maxSpeedKmh === null
        ? null
        : `${formatCount(figures.maxSpeedKmh, locale)} ${copy.replay.speedShort}`,
    ],
    [
      copy.replay.battery,
      replay.battery === null
        ? null
        : `${formatCount(replay.battery.start, locale)} ${copy.replay.percent} → ${formatCount(
            replay.battery.end,
            locale,
          )} ${copy.replay.percent}`,
    ],
    // The photos and the video as the record MARKED them, one by one (2026-10-01):
    // the header's own two figures are checked against these under the track,
    // and where they disagree these win and the sentence says so.
    [copy.replay.photos, count(media.summary.photos)],
    [
      copy.replay.video,
      media.summary.videos === 0 ? count(0) : videoText(media.summary, copy, locale),
    ],
  ];

  const shown = keyed(replay.events.slice(0, EVENTS_SHOWN));
  const rest = replay.events.length - shown.length;
  const home = replay.track[0] ?? null;

  return (
    <View testID="replay-summary">
      <SectionHeader n="02" label={copy.replay.blockFigures} />
      {rows.map(([label, value], index) => (
        <Row key={label} label={label} value={value} last={index === rows.length - 1} />
      ))}
      {/* Verbatim from the studio's replay, and from the flight's own sheet:
          every height in this product is over the take-off point. */}
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
        {copy.flights.heightNote}
      </Text>

      <View style={{ height: space.xl }} />
      <SectionHeader n="03" label={copy.replay.blockTrack} />
      <TrackMap
        points={replay.track}
        home={home}
        emptyLabel={copy.replay.trackEmpty}
        label={`${copy.replay.trackLabel} ${mediaWords(copy, locale).summary(media.summary)}`}
        shots={media.shots.flatMap((shot) =>
          shot.lat === null || shot.lon === null ? [] : [{ lat: shot.lat, lon: shot.lon }],
        )}
        clips={media.clips.map((clip) => clip.points)}
      />
      <MediaBlock summary={media.summary} copy={copy} locale={locale} />

      <View style={{ height: space.xl }} />
      <SectionHeader n="04" label={copy.replay.blockEvents} />
      {shown.length === 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {copy.replay.eventsEmpty}
        </Text>
      ) : (
        shown.map(({ key, event }, index) => (
          <EventRow key={key} event={event} copy={copy} last={index === shown.length - 1} />
        ))
      )}
      {rest > 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {`${formatCount(rest, locale)} ${copy.replay.eventsMore}`}
        </Text>
      ) : null}

      {context ? (
        <>
          <View style={{ height: space.xl }} />
          <SectionHeader n="05" label={copy.replay.blockContext} />
          <ContextBlock context={context} copy={copy} locale={locale} />
        </>
      ) : null}
    </View>
  );
}

/** The words of the media sentence, with the reader's number format. */
function mediaWords(copy: Messages, locale: Locale) {
  const r = copy.replay;
  const words = {
    photoOne: r.mediaPhotoOne,
    photoMany: r.mediaPhotoMany,
    videoOne: r.mediaVideoOne,
    videoMany: r.mediaVideoMany,
    none: r.mediaNone,
    hours: r.mediaHours,
    minutes: r.mediaMinutes,
    seconds: r.secondsShort,
  };
  const count = (n: number) => formatCount(n, locale);
  return {
    words,
    count,
    summary: (summary: MediaSummary) => summaryText(summary, words, count),
  };
}

/** «3 vídeos · 4 min 20 s» — the figure row's value. */
function videoText(summary: MediaSummary, copy: Messages, locale: Locale): string {
  const { words, count } = mediaWords(copy, locale);
  const n = (summary.videos === 1 ? words.videoOne : words.videoMany).replace(
    '{n}',
    count(summary.videos),
  );
  return `${n} · ${spanText(summary.videoMs, words)}`;
}

/**
 * The photos and the videos under the track's picture: the sentence, the legend
 * of the two shapes, and what did not add up — said, never smoothed over.
 */
function MediaBlock({
  summary,
  copy,
  locale,
}: {
  summary: MediaSummary;
  copy: Messages;
  locale: Locale;
}) {
  const { colors, space, type } = useTheme();
  const { words, count, summary: sentence } = mediaWords(copy, locale);
  const r = copy.replay;
  const fill = (template: string, values: Record<string, string>) =>
    template.replace(/\{(\w+)\}/g, (whole, key: string) => values[key] ?? whole);

  const notes: string[] = [];
  if (summary.photosDiffer && summary.declaredPhotos !== null) {
    notes.push(
      fill(r.mediaPhotosDiffer, {
        declared: (summary.declaredPhotos === 1 ? words.photoOne : words.photoMany).replace(
          '{n}',
          count(summary.declaredPhotos),
        ),
        counted: count(summary.photos),
      }),
    );
  }
  if (summary.videoDiffers && summary.declaredVideoSeconds !== null) {
    notes.push(
      fill(r.mediaVideoDiffers, {
        declared: spanText(summary.declaredVideoSeconds * 1000, words),
        counted: spanText(summary.videoMs, words),
      }),
    );
  }
  if (summary.openEnds > 0) {
    notes.push(
      summary.openEnds === 1
        ? r.mediaOpenEndsOne
        : r.mediaOpenEndsMany.replace('{n}', count(summary.openEnds)),
    );
  }
  if (summary.openStarts > 0) {
    notes.push(
      summary.openStarts === 1
        ? r.mediaOpenStartsOne
        : r.mediaOpenStartsMany.replace('{n}', count(summary.openStarts)),
    );
  }
  const any = summary.photos + summary.videos > 0;

  return (
    <View style={{ marginTop: space.md, gap: space.xs }} testID="replay-media">
      <Text style={[type.body, { color: colors.foreground }]}>{sentence(summary)}</Text>
      {any ? (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.md }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.xs }}>
            <View
              style={{
                width: 10,
                height: 10,
                borderRadius: 5,
                backgroundColor: colors.info,
              }}
            />
            <Text style={[type.caption, { color: colors.mutedForeground }]}>
              {r.mediaLegendPhoto}
            </Text>
          </View>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.xs }}>
            <View
              style={{
                width: 18,
                height: 0,
                borderTopWidth: 3,
                borderStyle: 'dashed',
                borderColor: colors.info,
              }}
            />
            <Text style={[type.caption, { color: colors.mutedForeground }]}>
              {r.mediaLegendVideo}
            </Text>
          </View>
        </View>
      ) : null}
      {notes.map((note) => (
        <Text key={note} style={[type.caption, { color: colors.mutedForeground }]}>
          {note}
        </Text>
      ))}
    </View>
  );
}

/**
 * One row of the timeline: when, how bad, and what the log said.
 *
 * It is not a `Row`, and the reason is the chip. `Row` pairs a label with a
 * value; here the label IS the severity and it has to carry a tone, so the pair
 * would be a chip in a `trailing` slot with the message as the value — which
 * reads as «the message is the answer to the severity» and is backwards. What a
 * reader wants is the minute, then the word, then the sentence.
 */
function EventRow({ event, copy, last }: { event: ReplayEvent; copy: Messages; last: boolean }) {
  const { colors, space, type } = useTheme();
  const word = event.code || event.kind;
  return (
    <View>
      <View style={{ paddingVertical: space.sm, gap: space.xs }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
          <Text style={[type.monoSmall, { color: colors.mutedForeground }]}>
            {sinceTakeoff(event.tMs)}
          </Text>
          <Chip label={severityWord(event.severity, copy)} tone={toneFor(event.severity)} />
          {word ? (
            <Text style={[type.monoSmall, { color: colors.foreground, flexShrink: 1 }]}>
              {word}
            </Text>
          ) : null}
        </View>
        {event.message ? (
          <Text style={[type.caption, { color: colors.mutedForeground }]}>{event.message}</Text>
        ) : null}
      </View>
      {last ? null : <Divider />}
    </View>
  );
}

/**
 * The weather of the hour and the zones the track crossed.
 *
 * **The three states of a section are all drawn** (`src/replay/context.ts` argues
 * why they are three and not two): a section that could not be consulted says so
 * with the API's own sentence, and never falls back to «ninguna» — reporting no
 * zones because a query broke is the one answer this block must not give.
 *
 * And `reason` is printed on a READY section too. `zones` always carries one,
 * because ENAIRE publishes no per-zone temporal validity, so what is being
 * answered is «the zones published today» and not «the ones in force at the hour
 * of the flight» — a block that hid that sentence would be answering a different
 * question than the one it looks like it is answering.
 */
function ContextBlock({
  context,
  copy,
  locale,
}: {
  context: FlightContext;
  copy: Messages;
  locale: Locale;
}) {
  const { colors, space, type } = useTheme();
  const { weather, zones } = context;

  const figure = (value: number | null, unit: string): string | null =>
    value === null ? null : `${formatCount(value, locale)} ${unit}`;

  const weatherRows: [string, string | null][] =
    weather.state === 'ready'
      ? [
          [copy.replay.contextWind, figure(weather.data.windMs, copy.replay.metresPerSecondShort)],
          [
            copy.replay.contextGusts,
            figure(weather.data.gustsMs, copy.replay.metresPerSecondShort),
          ],
          [
            copy.replay.contextTemperature,
            figure(weather.data.temperatureC, copy.replay.celsiusShort),
          ],
        ]
      : [];

  const zoneNames = zones.data
    .map((zone) => [zone.identifier, zone.name].filter(Boolean).join(' · '))
    .filter(Boolean);

  /**
   * The API's sentence about the zones, on every state, and our own only when
   * the section broke without one.
   *
   * A READY section that carries no sentence prints nothing: there is nothing to
   * add, and «no se ha podido consultar» under a list that WAS consulted would
   * be the block contradicting itself.
   */
  const zonesNote =
    zones.reason ?? (zones.state === 'unavailable' ? copy.replay.contextUnavailable : null);

  return (
    <View>
      {weather.state === 'ready' ? (
        weatherRows.map(([label, value], index) => (
          <Row key={label} label={label} value={value} last={index === weatherRows.length - 1} />
        ))
      ) : (
        <Row
          label={copy.replay.contextWind}
          value={null}
          trailing={
            <Text style={[type.caption, { color: colors.mutedForeground }]}>
              {weather.reason ?? copy.replay.contextUnavailable}
            </Text>
          }
          last
        />
      )}

      <View style={{ height: space.md }} />
      <Row
        label={copy.replay.contextZones}
        value={
          zones.state === 'ready'
            ? zoneNames.length === 0
              ? copy.replay.contextZonesNone
              : zoneNames.join('\n')
            : null
        }
        mono={false}
        last
      />
      {/* On EVERY state, ready included. See this component's header. */}
      {zonesNote ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {zonesNote}
        </Text>
      ) : null}
    </View>
  );
}
