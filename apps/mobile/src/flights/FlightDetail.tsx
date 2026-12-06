// SPDX-License-Identifier: AGPL-3.0-or-later
import { useRouter } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { useCallback, useEffect, useState } from 'react';
import { Text, View } from 'react-native';
import type { components } from '@/api/schema';
import { type Flight, rememberedFlight, rememberFlights } from '@/flights/cache';
import { sourceName } from '@/flights/source';
import { formatClock, formatCount, formatDate, formatDuration, formatMetres } from '@/format';
import { useSession } from '@/session/SessionProvider';
import { ShareAction } from '@/share/ShareAction';
import { useTheme } from '@/theme/useTheme';
import { LoadingLine, Notice, PageHeader, Row, SectionHeader, StudioButton } from '@/ui';
import { studioReplayUrl } from '@/web';

type Equipment = components['schemas']['EquipmentOut'];

/** A label and its value, where the value may not exist. */
type Fact = [label: string, value: string | null];

/**
 * ONE FLIGHT, in the shape of the studio's own sheet — and it is the SAME
 * component in both places it is read.
 *
 * Three blocks in reading order, which on a phone is also the order somebody
 * needs them in: **who and where**, **what the log measured** and **the black
 * box**. The rows are `Row`, which is the phone's version of the `<table>`
 * `global.css` styles at element level.
 *
 * ## Why this is a component and not the body of `app/(app)/flights/[id].tsx`
 *
 * Since wave 69m the logbook is master-detail on a regular window: the list on
 * the left, THIS on the right, with no push. So the sheet has two homes — a
 * route on a phone and a pane on an iPad — and the only way to keep them from
 * drifting is for there to be one implementation. `[id].tsx` is now a thin
 * frame around this; the pane mounts it directly.
 *
 * ## The numerals travel as a NUMBER, because the sheet is not always the screen
 *
 * `DESIGN.md` (issue #204): a screen's index starts at `01` and its sections
 * follow in reading order — an index that starts halfway is not an index. In the
 * route this sheet IS the screen, so it opens at `01` and its blocks are `02`,
 * `03`, `04`. In the pane the screen is the LOGBOOK, whose own header already
 * took `01`, so the sheet opens at `02` and its blocks run `03`, `04`, `05`.
 * Either way the numerals a reader sees are one continuous index over one
 * screen, which is what the rule is for. `startAt` is that first number, and it
 * is a number rather than a string so the blocks can be derived from it instead
 * of being four props that can disagree.
 *
 * ## Only what `FlightOut` carries, and that is shorter than the web's replay
 *
 * The studio's replay prints `travelled_m`, `max_speed_kmh`, the photos and the
 * videos, and **the logbook row carries none of them**: they live in the stored
 * telemetry, behind an address this app does not call. So they are not here, and
 * they are not faked from what is: a figure that looks aeronautical without being
 * one is worse than not having it (`DESIGN.md`, on altitude over sea level).
 *
 * ## The row it was opened with, and a cold start
 *
 * **There is no `GET /v1/flights/{id}` in contract 1.5.0** — see
 * `@/flights/cache`, which is the whole reason this carries its row. On a deep
 * link, or after the app was killed, the cache is cold and the page is re-read;
 * the fleet is always read, because the aircraft's NAME is not on the flight
 * (`FlightOut` publishes `equipment_id` and nothing else).
 */
export function FlightDetail({
  id,
  startAt = 1,
}: {
  id: string;
  /**
   * The numeral this sheet's own header takes; its three blocks follow. `1` in
   * the route, where the sheet is the screen; `3` in the logbook's pane, which is
   * a continuation and not a restart — that column has spent `01` on the book and
   * `02` on «Actividad» (`DESIGN.md`, #204).
   */
  startAt?: number;
}) {
  const { client, copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [flight, setFlight] = useState<Flight | null>(() => (id ? rememberedFlight(id) : null));
  const [aircraft, setAircraft] = useState<Equipment | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!id) return;
    // Both reads are started together and neither can reject: a transport failure
    // REJECTS out of `openapi-fetch`, so an unguarded `await` would throw out of
    // this callback and leave a red screen where a sentence belongs.
    //
    // The book is only re-read when the row is NOT in hand: on a cold start the
    // whole page is the only honest way to find one line of it, and when the row
    // came with the tap there is nothing to look for.
    const bookRead = rememberedFlight(id) ? null : settle(client.GET('/v1/flights'));
    const gearRead = settle(client.GET('/v1/equipment'));

    const book = bookRead ? await bookRead : null;
    if (book) {
      // «There was no answer at all» is a different sentence from a refusal, and
      // on this screen the two also differ in what can be done about them.
      if (!book.ok) {
        setError(copy.common.networkDown);
        return;
      }
      if (book.answer.error || !book.answer.data) {
        setError(copy.flights.failed);
        return;
      }
      rememberFlights(book.answer.data);
      const found = rememberedFlight(id);
      if (!found) {
        // The book arrived and this flight is not in it — deleted from the studio
        // while the phone held its address. Not «the read failed», but the same
        // way out, which is the honest one: go back to the book.
        setError(copy.flights.failed);
        return;
      }
      setError(null);
      setFlight(found);
    }

    const gear = await gearRead;
    // The fleet failing is NOT the sheet failing: without it the flight loses the
    // aircraft's name and keeps every other figure.
    if (!gear.ok || !gear.answer.data) return;
    const wanted = rememberedFlight(id)?.equipment_id;
    const row = gear.answer.data.find((item) => item.id === wanted);
    if (row) setAircraft(row);
  }, [client, copy, id]);

  // `id` is in `load`'s own dependencies, so choosing another flight in the pane
  // re-runs this — which is what makes one mounted sheet able to serve a whole
  // list. What it does NOT do is clear `flight` first: the row of the flight
  // just tapped is already in the cache, so the initial state of the next render
  // is the right sheet, and blanking would be a flicker between two answers that
  // are both correct.
  useEffect(() => {
    setFlight(rememberedFlight(id));
    setAircraft(null);
    setError(null);
    void load();
  }, [load, id]);

  const numeral = (offset: number) => String(startAt + offset).padStart(2, '0');
  if (error && !flight) {
    return (
      <>
        <PageHeader
          n={numeral(0)}
          kicker={copy.flights.detailKicker}
          title={copy.flights.detailTitle}
        />
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.flights.retry}
          onAction={() => void load()}
        />
      </>
    );
  }
  // `LoadingLine` and not `Loading`: `Loading` is the whole device, and in the
  // pane the device is mostly the list, which has already answered.
  if (!flight) return <LoadingLine label={copy.common.loading} centered />;

  const metres = (value: number | null | undefined): string | null =>
    value === null || value === undefined
      ? null
      : formatMetres(value, locale, copy.common.metresShort);

  const date = formatDate(flight.flown_on, locale);
  // The date IS the name of a flight, and `display_name` — what a black box
  // called it — takes its place when there is one.
  const name = flight.display_name?.trim() || null;

  const identity: Fact[] = [
    // Only when the headline is NOT already the date. Looked at on the phone: a
    // `// 02 · FECHA · 31 may 2026` four points under a headline reading «31 MAY
    // 2026» is the same fact twice, and a sheet that repeats itself in its first
    // row teaches the reader to skim the rest.
    [copy.flights.date, name ? date : null],
    [copy.flights.time, clockRange(flight.start_time, flight.end_time)],
    [copy.flights.aircraft, aircraft ? `${aircraft.brand ?? ''} ${aircraft.model}`.trim() : null],
    [copy.flights.pilot, flight.pilot_name],
    [copy.flights.place, flight.place],
    [copy.flights.activity, flight.activity],
    [copy.flights.notes, flight.notes],
  ];
  const prose = new Set([
    copy.flights.aircraft,
    copy.flights.pilot,
    copy.flights.place,
    copy.flights.activity,
    copy.flights.notes,
  ]);

  const figures: Fact[] = [
    [copy.flights.duration, formatDuration(flight.duration_min, copy.common.minutesShort)],
    [copy.flights.maxAltitude, metres(flight.max_altitude_m)],
    [copy.flights.maxDistance, metres(flight.max_distance_m)],
  ];

  const blackBox: Fact[] = [
    [
      copy.flights.trackPoints,
      flight.track_points === null || flight.track_points === undefined
        ? null
        : formatCount(flight.track_points, locale),
    ],
    [copy.flights.logSource, sourceName(flight.log_source)],
    [copy.flights.battery, flight.battery_sn ?? null],
  ];
  const hasBlackBoxRows = blackBox.some(([, value]) => value);

  return (
    <>
      <PageHeader n={numeral(0)} kicker={copy.flights.detailKicker} title={name ?? date} />
      {/* A re-read that failed with the row already in hand: the sheet stays and
          the band says the aircraft's name may be the one it had. */}
      {error ? <Notice tone="warn" kicker={copy.common.problem} title={error} /> : null}

      <SectionHeader n={numeral(1)} label={copy.flights.blockFlight} />
      {rows(identity, prose)}

      <View style={{ height: space.xl }} />
      <SectionHeader n={numeral(2)} label={copy.flights.blockFigures} />
      {rows(figures, prose)}
      {/* Verbatim from the studio's replay: every height in this product is over
          the take-off point, never over sea level. */}
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
        {copy.flights.heightNote}
      </Text>

      <View style={{ height: space.xl }} />
      <SectionHeader n={numeral(3)} label={copy.flights.blockBlackBox} />
      {hasBlackBoxRows ? rows(blackBox, prose) : null}
      <View style={{ height: space.md }} />
      {flight.has_telemetry ? (
        // THE REPLAY IS ON THE PHONE since wave 68 (lane o): «Reproducir» opens
        // `flights/[id]/replay`, which frames the public page — the one that
        // already draws the map, the scrubber and the charts — inside a
        // `WebView`. It PUSHES from the pane too, which is deliberate: a replay
        // is a full-window thing, and squeezing a map, a scrubber and two charts
        // into a 774 pt column beside a list is a worse drawing than the one
        // that already exists. The studio's own address stays as the second way
        // out, for the analysis screens a phone does not carry.
        //
        // Both buttons go through ONE share link, and the contract is why the
        // screens are shaped this way: `GET /v1/flights/{id}/shares` answers
        // `token: null` on every row but the one just created, so the phone can
        // only re-open the links it minted itself. `src/share/store.ts` carries
        // that argument in full.
        <View style={{ gap: space.sm }}>
          <StudioButton
            label={copy.replay.open}
            glyph="go"
            onPress={() => router.push(`/(app)/flights/${flight.id}/replay`)}
          />
          <ShareAction flightId={flight.id} />
          <StudioButton
            label={copy.flights.openReplay}
            variant="outline"
            glyph="out"
            onPress={() => void WebBrowser.openBrowserAsync(studioReplayUrl(flight.id))}
          />
        </View>
      ) : (
        // `neutral` and not `bad`: there is nothing wrong here, there is a closed
        // door — the tone the kit reserves for exactly this. And the sentence is
        // «no guarda telemetría», the studio's own, because the rows above may
        // well say this flight HAS a log: a CSV brings a track count and no
        // track, and only the second one can be replayed.
        <Notice title={copy.flights.noTelemetry} description={copy.flights.noTelemetryBody} />
      )}
    </>
  );
}

/**
 * A read that cannot reject: `{ ok: true, answer }` or `{ ok: false }`.
 *
 * `Promise.allSettled` gives the same thing, and it is not used here because the
 * two reads are not symmetric — one of them may not happen at all — and a
 * positional tuple whose length changes is how the wrong half gets read.
 */
function settle<T>(read: Promise<T>): Promise<{ ok: true; answer: T } | { ok: false }> {
  return read.then(
    (answer) => ({ ok: true as const, answer }),
    () => ({ ok: false as const }),
  );
}

/** `12:30:00` + `13:05:00` → `12:30 – 13:05`. Either half may be missing. */
function clockRange(start: string | null, end: string | null): string | null {
  const from = start ? formatClock(start) : null;
  const to = end ? formatClock(end) : null;
  if (from && to) return `${from} – ${to}`;
  return from ?? to;
}

/** The facts that exist, as `Row`s. An absent one paints nothing at all. */
function rows(facts: Fact[], prose: Set<string>) {
  const present = facts.filter(([, value]) => value);
  return present.map(([label, value], index) => (
    <Row
      key={label}
      label={label}
      value={value as string}
      mono={!prose.has(label)}
      // The last row of a block carries no line: the block's own gap is the
      // separator, and a hairline under the last one reads as a row missing.
      divider={index < present.length - 1}
    />
  ));
}
