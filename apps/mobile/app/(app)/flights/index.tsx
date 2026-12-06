// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { type ReactNode, useCallback, useEffect, useState } from 'react';
import { RefreshControl, ScrollView, Text, View } from 'react-native';
import type { components } from '@/api/schema';
import { ActivityBlock, type ActivityState } from '@/flights/ActivityBlock';
import { rememberFlights } from '@/flights/cache';
import { FlightDetail } from '@/flights/FlightDetail';
import { sourceName } from '@/flights/source';
import { formatCount, formatDate, formatDuration, formatMetres } from '@/format';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import {
  Card,
  Chip,
  EmptyState,
  Kicker,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Screen,
  SplitPane,
  StudioButton,
  StudioHeader,
  useLayout,
} from '@/ui';

type Flight = components['schemas']['FlightOut'];
type Equipment = components['schemas']['EquipmentOut'];

/**
 * THE LOGBOOK, which is the studio's `/studio/vuelos` read on a phone — and, on
 * a REGULAR window, read the way a logbook is read on a desk: the book on the
 * left and the page it is open at on the right.
 *
 * The facts on a card are the columns of `components/flights/Logbook.astro`, in
 * its order — date, aircraft, place, duration — plus the two lines that table
 * tucks under those cells: what the log measured (`↑ altura · → distancia`) and
 * where the row came from (the exporter's name with its sample count). What is
 * NOT here is the half of that table that is a control: the filters, the order,
 * the CSV, editing and deleting. A phone READS the book; the studio keeps it.
 *
 * `GET /v1/flights` answers newest first already, so nothing is sorted here: the
 * order is the API's decision and re-sorting on the phone would be a second
 * place that can disagree with the studio's list.
 *
 * ## Two panes on a regular window, and a PUSH on a compact one
 *
 * On an iPad — and on a phone on its side, which crosses the same threshold —
 * tapping a flight SELECTS it and its sheet is drawn beside the list, with no
 * navigation at all. On a phone it pushes `/flights/<id>`, exactly as before:
 * nothing on a compact window changed, which is what lets this screen's existing
 * suite pass without an edit.
 *
 * The sheet in the pane is `FlightDetail`, the same component `[id].tsx` frames,
 * so there is ONE implementation of a flight's sheet and not two that drift.
 *
 * ## The index runs over the WHOLE screen, so the sheet in the pane opens at `03`
 *
 * `01` is the book and `02` is «Actividad» under it, in BOTH shapes — the section
 * is written once and the two panes do not get two different readings of the same
 * twelve months. So on a regular window the left column has spent `01` and `02`,
 * and the sheet on the right continues at `03` rather than restarting: the rule of
 * #204, and the same decision `studio/spots/index.tsx` writes down for its own
 * sheet (`startAt={4}`, under a column that spent three numerals).
 *
 * **The alternative was putting «Actividad» in the second pane** — where it would
 * take `02`, the sheet's own slot, since the two are never on screen at once — and
 * it was measured rather than reasoned about: that pane already answers a question
 * (`SplitPane`'s `emptyTitle`, «Elige un vuelo de la lista»), and evicting that
 * copy to make room is a change to what wave 69m shipped, decided by a section
 * that only needed somewhere to live. The master column costs one numeral.
 *
 * **Selection lives here and only here.** `[id].tsx` on a regular window
 * redirects to `?selected=<id>` rather than drawing a second split — that
 * decision is written down in that file, and this screen's job is to honour the
 * parameter it arrives with.
 *
 * ## This screen does NOT ask `paneSplit`, and the divergence is deliberate
 *
 * `src/ui/Grid.tsx` (wave 69m, lane c) answers «do two panes fit» for the
 * screens that got a grid, and its floor is `MIN_SECOND_PANE = 360` — the
 * narrowest phone this app supports — so an iPad in PORTRAIT comes out single
 * column. That is the right answer for what it was written for: «Hoy»'s blocks
 * and a spot's sheet are phone-shaped screens put side by side, and neither
 * survives being narrower than a phone.
 *
 * A flight's sheet is not one of those. It is a stack of short label-over-value
 * rows plus one three-line note, and **it was photographed rather than reasoned
 * about**: on an iPad Air 11" in portrait (820 pt) the detail pane is 228 pt and
 * reads cleanly — `docs/mobile/shots/ipad-flights-split.png`, taken 2026-09-10.
 * Adopting that floor here would turn the two panes off on the one device and
 * orientation the owner opens the app in, to protect a width this screen has
 * been seen working at.
 *
 * So the two answers differ ON PURPOSE and neither is hidden: where they AGREE
 * is every regular window at or above ~1000 pt, which is every iPad in landscape
 * and every phone on its side. If this ever has to become one answer, the shape
 * of it is a floor per screen rather than a floor per app — `paneSplit` takes
 * the first pane's width and not the second's minimum, which is the reason it
 * cannot express this case today.
 *
 * ## The three ways this screen can be wrong, and each one says something else
 *
 * - **A refusal** (the API answered, and said no) — `Notice tone="bad"` with the
 *   way back, because trying again is the only thing that helps.
 * - **No line at all with a page already on screen** — the `OfflineBanner`, and
 *   the list STAYS. Somebody who opened the book in a field does not stop being
 *   able to read it because the aerial dropped, and replacing the flights with a
 *   red sentence would be the app throwing away data it is still holding.
 * - **No line at all and nothing read yet** — the sentence, because there is
 *   nothing to keep.
 *
 * A transport failure is told from a refusal by `Promise.allSettled`: a rejection
 * out of `openapi-fetch` IS «there was no answer», the same `status === null` the
 * session and the offline queue already read that way.
 */
export default function FlightsScreen() {
  const { client, copy, state } = useSession();
  const { colors, space } = useTheme();
  const { isRegular } = useLayout();
  const router = useRouter();
  const { selected: fromLink } = useLocalSearchParams<{ selected?: string }>();

  const [flights, setFlights] = useState<Flight[] | null>(null);
  const [fleet, setFleet] = useState<Map<string, Equipment>>(new Map());
  /**
   * What «Actividad» has to show. It is the SCREEN's state and not the block's,
   * so the pull-to-refresh and the focus re-read reach it: a section with its own
   * `useFocusEffect` would be a second read on a screen that already has one, and
   * the gesture that refreshes the book would leave the sums as they were.
   */
  const [activity, setActivity] = useState<ActivityState>({ kind: 'loading' });
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  /**
   * Which flight the right pane is open at. Only ever read on a regular window;
   * on a compact one a tap navigates and this stays untouched, so rotating back
   * does not resurrect a selection nobody made on this shape of window.
   */
  const [selected, setSelected] = useState<string | null>(fromLink ?? null);

  // A deep link, or the redirect `[id].tsx` performs on a regular window. It is
  // an effect and not just the initial state because the parameter can change
  // while this screen is already mounted — which is exactly what that redirect
  // does when somebody rotates an iPad with a sheet open.
  useEffect(() => {
    if (fromLink) setSelected(fromLink);
  }, [fromLink]);

  const load = useCallback(async () => {
    // `Promise.allSettled` and not `all`, and it is not belt and braces: a
    // transport failure REJECTS out of `openapi-fetch`, so `all` would throw out
    // of this callback and leave a red screen where a sentence belongs.
    const [book, gear, sums] = await Promise.allSettled([
      client.GET('/v1/flights'),
      client.GET('/v1/equipment'),
      // No window: `from`/`to` default to the last 365 days, which is exactly what
      // this section says it shows. Narrowing would only make the answer's own
      // `range` — which is what gets printed — disagree with the figures under it.
      client.GET('/v1/flights/stats'),
    ]);
    // The sums fail on their OWN, and that is the same rule the fleet already
    // follows one line below: losing them costs one section and must not take down
    // a logbook that did arrive. A refusal and no line at all are one state here —
    // what a reader can do about either is ask again.
    setActivity(
      sums.status === 'fulfilled' && sums.value.data
        ? { kind: 'read', stats: sums.value.data }
        : { kind: 'failed' },
    );

    if (book.status === 'rejected') {
      // `setFlights` is deliberately not touched: see the header.
      setOffline(true);
      return;
    }
    if (book.value.error || !book.value.data) {
      setOffline(false);
      setError(copy.flights.failed);
      return;
    }
    setOffline(false);
    setError(null);
    setFlights(book.value.data);
    rememberFlights(book.value.data);
    // The fleet failing is NOT the list failing: without it the rows lose the
    // aircraft's name and keep every other figure, which is worth more than an
    // error screen over a logbook that did arrive. And a failed re-read does not
    // wipe the fleet already in hand.
    const fleetRows = gear.status === 'fulfilled' ? (gear.value.data ?? []) : [];
    if (fleetRows.length > 0) setFleet(new Map(fleetRows.map((item) => [item.id, item])));
  }, [client, copy]);

  // ON FOCUS and not on mount. Coming back from a flight's sheet, or from the
  // checklist tab, is exactly when somebody has just written a flight down on
  // the computer beside them — and a tab that keeps for ever the page it read
  // when the app started is the failure #257 already cost the web.
  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  // The first read is the ONLY one that takes the screen. A refresh on focus
  // that blanked the list every time the tab came back would be a flicker and
  // not a load.
  if (flights === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const rows = flights ?? [];
  const totalMin = rows.reduce((sum, flight) => sum + flight.duration_min, 0);
  const countLine = `${rows.length} ${
    rows.length === 1 ? copy.flights.countFlight : copy.flights.countFlights
  } · ${formatDuration(totalMin, copy.common.minutesShort)} ${copy.flights.countTotal}`;

  const chrome = (
    <>
      <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
      <OfflineBanner label={copy.flights.offlineBanner} visible={offline && rows.length > 0} />
    </>
  );
  const pull = (
    <RefreshControl
      refreshing={refreshing}
      tintColor={colors.mutedForeground}
      onRefresh={() => {
        setRefreshing(true);
        void load().finally(() => setRefreshing(false));
      }}
    />
  );

  /**
   * The book itself, identical in both shapes but for two things: how tall a
   * card is and what a tap does. Written once, because a list of flights drawn
   * twice is a list of flights that will one day say two different things.
   */
  const book = (
    <>
      <PageHeader
        n="01"
        kicker={copy.flights.kicker}
        title={copy.flights.title}
        // The ONE thing this phone can add to the book, and it is not «anotar»:
        // it hands over the file the aircraft wrote and the studio's own rule
        // holds — reading a record proposes, a person confirms.
        action={
          <StudioButton
            label={copy.import.fromLogbook}
            variant="outline"
            glyph="go"
            onPress={() => router.push('/(app)/flights/import')}
          />
        }
      />
      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.flights.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={copy.flights.offlineBanner}
          actionLabel={copy.flights.retry}
          onAction={() => void load()}
        />
      ) : null}

      {rows.length === 0 ? (
        error || offline ? null : (
          // The way in is the header's action («Importar un registro», lane f):
          // the empty state says where the book fills from and does not repeat
          // the button one line above it.
          <EmptyState title={copy.flights.empty} description={copy.flights.emptyBody} />
        )
      ) : (
        <>
          {/* The count describes what is on the screen, which here is the whole
              book: a phone offers no filters, so there is no second answer to
              reconcile the way the studio's table has to. */}
          <View style={{ marginBottom: space.md }}>
            <Kicker label={countLine} />
          </View>
          {rows.map((flight) => (
            <FlightCard
              key={flight.id}
              flight={flight}
              aircraft={fleet.get(flight.equipment_id) ?? null}
              // On a regular window the card is a CHOICE and on a compact one it
              // is a door. That is the only branch in this screen's behaviour,
              // and it is here rather than inside the card so the card stays a
              // drawing.
              compact={isRegular}
              selected={isRegular && flight.id === selected}
              onPress={() =>
                isRegular ? setSelected(flight.id) : router.push(`/(app)/flights/${flight.id}`)
              }
            />
          ))}

          {/* `// 02`, and ONLY under a book that has rows.
              With an empty book the state above already says what is missing and
              where it fills from, so a second dashed box would be the same
              sentence twice; with a failed read the notice above is already about
              this outage. What stays reachable — and is the reason this section has
              an empty state of its own — is the honest case the logbook cannot
              express: a studio whose flights are all older than twelve months. */}
          <View style={{ height: space.xl }} />
          <ActivityBlock n="02" state={activity} onRetry={() => void load()} />
        </>
      )}
    </>
  );

  if (!isRegular) {
    return (
      <Screen header={chrome} refreshControl={pull}>
        {book}
      </Screen>
    );
  }

  return (
    // `wide`, so `Screen` hands over the whole window instead of centring one
    // 720 pt column: the panes own their own measures. `scroll={false}` and
    // `padded={false}` because each pane scrolls and pads itself — a single
    // scroll area over both would carry the list off the top of the window as
    // soon as somebody read to the end of a long sheet.
    <Screen wide scroll={false} padded={false} header={chrome}>
      <SplitPane
        emptyTitle={copy.flights.choose}
        emptyDescription={copy.flights.chooseBody}
        master={
          <ScrollView
            contentContainerStyle={{ padding: space.lg, paddingBottom: space.xxl }}
            refreshControl={pull}
          >
            {book}
          </ScrollView>
        }
        detail={
          selected ? (
            <ScrollView contentContainerStyle={{ padding: space.xl, paddingBottom: space.xxl }}>
              {/* `key` so choosing another flight REMOUNTS the sheet: the scroll
                  position of the previous one belongs to the previous one, and a
                  reader who had scrolled to the black box of a long flight would
                  otherwise land halfway down a short one. */}
              <FlightDetail key={selected} id={selected} startAt={3} />
            </ScrollView>
          ) : null
        }
      />
    </Screen>
  );
}

/**
 * One flight, as a card. Top level and not nested inside the screen: a component
 * declared inside another is a NEW type on every render, so React unmounts and
 * remounts the whole list each time the book is re-read — a scroll position and
 * a press state thrown away on every focus.
 *
 * ## `compact` is the card in a 360 pt column, and what it drops is chosen
 *
 * Beside a sheet that is showing all of it anyway, the measured line, the source
 * chip and the pilot are the same facts twice — and a list whose rows are five
 * lines tall shows four flights on an iPad in portrait. What stays is what the
 * studio's own table puts in its columns and what somebody scans a logbook FOR:
 * the date, the aircraft, the duration and the place.
 *
 * ## Selected is INK, not a colour
 *
 * `accent` is the neutral the kit already uses for a press, and the border goes
 * to `foreground`. No hue: `destructive` means «this is wrong» and `ok` is an
 * operational state, so a third colour here would invent a third meaning — the
 * rule `TabBar` and `NavRail` follow for their active entry. The state is also
 * PUBLISHED (`accessibilityState.selected`), because a border is not a fact for
 * whoever is not looking at it.
 */
function FlightCard({
  flight,
  aircraft,
  onPress,
  compact = false,
  selected = false,
}: {
  flight: Flight;
  aircraft: Equipment | null;
  onPress: () => void;
  compact?: boolean;
  selected?: boolean;
}) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();

  const date = formatDate(flight.flown_on, locale);
  const duration = formatDuration(flight.duration_min, copy.common.minutesShort);
  // The date IS the name of a flight, and `display_name` —what a black box called
  // it— takes its place when there is one. Both absent is the ordinary state of
  // every row somebody typed, and then nothing extra is painted: a placeholder
  // where a name is not is worse than the date.
  const name = flight.display_name?.trim() || null;

  // «↑ 118 m  ·  → 336 m», the studio's own line under the duration. No colour:
  // it is not a warning, it is data.
  const measured = [
    flight.max_altitude_m == null
      ? null
      : `↑ ${formatMetres(flight.max_altitude_m, locale, copy.common.metresShort)}`,
    flight.max_distance_m == null
      ? null
      : `→ ${formatMetres(flight.max_distance_m, locale, copy.common.metresShort)}`,
  ]
    .filter(Boolean)
    .join('  ·  ');

  const source = sourceName(flight.log_source);
  const sourceLine =
    source === null
      ? null
      : flight.track_points == null
        ? source
        : `${source} · ${formatCount(flight.track_points, locale)} ${copy.flights.samplesSuffix}`;

  const details: ReactNode = compact ? null : (
    <>
      {flight.pilot_name ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{flight.pilot_name}</Text>
      ) : null}
      {measured ? (
        <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {measured}
        </Text>
      ) : null}

      {sourceLine || flight.has_telemetry ? (
        <View
          style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}
        >
          {sourceLine ? <Chip label={sourceLine} /> : null}
          {/* Only a flight that carries a stored black box says so, because only
              that one can be replayed. */}
          {flight.has_telemetry ? <Chip label={copy.flights.telemetryTag} tone="info" /> : null}
        </View>
      ) : null}
    </>
  );

  return (
    <Card
      onPress={onPress}
      style={[
        { marginBottom: space.sm },
        selected ? { backgroundColor: colors.accent, borderColor: colors.foreground } : null,
      ]}
      accessibilityLabel={`${name ?? date} · ${duration}`}
      accessibilityState={{ selected }}
    >
      <View
        style={{
          flexDirection: 'row',
          justifyContent: 'space-between',
          alignItems: 'baseline',
          gap: space.sm,
        }}
      >
        <Text style={[type.heading, { color: colors.foreground, flexShrink: 1 }]}>
          {name ?? date}
        </Text>
        <Text style={[type.mono, { color: colors.foreground }]}>{duration}</Text>
      </View>

      {name ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {date}
        </Text>
      ) : null}

      <Text style={[type.body, { color: colors.foreground, marginTop: space.sm }]}>
        {aircraft ? `${aircraft.brand ?? ''} ${aircraft.model}`.trim() : copy.flights.aircraft}
      </Text>
      <Text style={[type.caption, { color: colors.mutedForeground }]}>
        {flight.place ?? copy.flights.unknownPlace}
      </Text>
      {details}
    </Card>
  );
}
