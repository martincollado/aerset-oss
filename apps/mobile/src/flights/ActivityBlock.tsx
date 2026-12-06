// SPDX-License-Identifier: AGPL-3.0-or-later
import { useRouter } from 'expo-router';
import { Text, View } from 'react-native';
import { formatCount, formatDate, formatDuration, formatMetres } from '@/format';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { EmptyState, Kicker, LoadingLine, Notice, SectionHeader, StudioButton } from '@/ui';
import {
  type ActivityList,
  type ActivityRow,
  byAircraft,
  byBattery,
  byHour,
  byMonth,
  type FlightStats,
  flewNothing,
  type MonthRow,
  type TopFlight,
  topLongest,
} from './activity';

/**
 * «ACTIVIDAD» ON THE PHONE'S LOGBOOK — the CHEAP half of the studio's own block
 * (`apps/web/src/components/flights/ActivityBlock.astro`, wave 77a).
 *
 * That block is a year of squares plus three charts, and 77a priced the two halves
 * in one sentence: «three lists of rows; the year grid is the expensive half». This
 * is the cheap half, drawn as what a phone is good at — rows.
 *
 * ## No charting library, and not one either: the bar is a `View` with a width
 *
 * The studio draws its three charts with uPlot, which is already in that project
 * for the replay's ten panels. Nothing of the sort is in this app and nothing is
 * added: a proportional bar is a box inside a box, `flights / the busiest row of
 * its own list` expressed as a percentage width. That is the whole drawing, and it
 * is why this block costs one component and no dependency.
 *
 * **The figure is always printed beside the bar.** A length is not a fact for
 * anybody who cannot see it, and on this platform there is no `title` to hover:
 * the studio's own grid puts the count in an attribute, which is a channel a phone
 * does not have. So the number is ink, the bar is the comparison, and each row
 * publishes one accessible sentence («DJI Mavic 3 Pro, 4 vuelos, 3 h 44 min»).
 *
 * ## THE YEAR IS HERE AS TWELVE MONTH ROWS, and the grid is still not
 *
 * The 53×7 grid was measured rather than skipped and it failed twice: **454 host
 * nodes** against a budget of 400, and — the one that closes it — cells of **5,4 pt**
 * once a year of 53 columns is squeezed into 440, whose only channel is colour
 * because a phone has no `title` to hover. A drawing nobody can read is not cheaper
 * than no drawing. The numbers are in `docs/MOBILE.md` («El bloque de actividad en
 * el teléfono», oleada 78 carril b).
 *
 * What that measurement left on the table was the cheap shape, and wave 79d drew it:
 * **twelve rows of MONTH** (`MonthList`), which is a fourth list and costs **five
 * host nodes a row**. The year keeps its answer — when this studio flies — at a
 * scale a thumb can aim at and with the figure in ink beside every bar.
 *
 * The row is ONE line and not two, and that is what the five nodes buy: the month on
 * the left, the track in the middle, the count and the flight time on the right. The
 * other three lists stack their bar UNDER their words (six nodes and no ceiling,
 * because those lists are as long as a studio's inventory); twelve rows of a fixed
 * length can afford a shape where every track starts and ends at the same x, which
 * is the only way twelve bars are a comparison at all.
 *
 * ## Three states, and a failed read paints NOTHING
 *
 * `loading` is a line and not a blank: this block hangs under a list that is
 * already on screen, so an empty gap where a section belongs reads as a section
 * with nothing in it. `failed` says so and offers the way back. **Neither ever
 * paints a zero**: «0 vuelos por aeronave» over a read that did not arrive is the
 * screen asserting something about the world, which is the one thing `flight_stats`
 * itself refuses to do (`coverage`, and the eight `notes` it publishes).
 */
export type ActivityState =
  | { kind: 'loading' }
  /** The API answered and said no, or there was no line at all. Same sentence:
   *  what a reader can do about either is identical, which is to ask again. */
  | { kind: 'failed' }
  | { kind: 'read'; stats: FlightStats };

export function ActivityBlock({
  n,
  state,
  onRetry,
}: {
  /** The section's numeral. `02` under the logbook's `01` — `DESIGN.md`, #204. */
  n: string;
  state: ActivityState;
  onRetry: () => void;
}) {
  const { copy } = useSession();
  const words = copy.flights.stats;

  return (
    <View>
      <SectionHeader n={n} label={words.kicker} />
      {state.kind === 'loading' ? <LoadingLine label={copy.common.loading} /> : null}
      {state.kind === 'failed' ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={words.failed}
          description={words.failedBody}
          actionLabel={copy.flights.retry}
          onAction={onRetry}
        />
      ) : null}
      {state.kind === 'read' ? <Read stats={state.stats} /> : null}
    </View>
  );
}

/** The block once the answer is in hand. Split out so the states above stay flat. */
function Read({ stats }: { stats: FlightStats }) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.flights.stats;

  if (flewNothing(stats)) {
    // No action: the way the book fills is the header's «Importar un registro»,
    // one section above, and a second button pointing at it would be the same
    // door twice. The sentence says what the WINDOW holds and not what the book
    // holds — a studio with flights from two years ago is not a studio with none.
    return <EmptyState title={words.empty} description={words.emptyBody} />;
  }

  const labels = {
    minutesShort: copy.common.minutesShort,
    unpaired: words.unpaired,
    hourSuffix: words.hourSuffix,
  };

  return (
    <View style={{ gap: space.xl }}>
      {/* The provenance, and it is the first line for a reason: every figure below
          is «in this window» and nothing else. The dates are the API's own answer
          (`range`), never a window this phone computed — the route can CLAMP what
          it was asked for and says so. */}
      <Text style={[type.caption, { color: colors.mutedForeground }]}>
        {`${words.window} · ${formatDate(stats.range.from, locale)} – ${formatDate(
          stats.range.to,
          locale,
        )}`}
      </Text>

      {/* The year, FIRST — the slot the studio's own block gives `ActivityMap`, and
          for the same reason: «when does this studio fly» is the question the other
          three lists then break down. */}
      <MonthList label={words.byMonth} rows={byMonth(stats, locale, labels.minutesShort)} />
      <BarList label={words.byAircraft} list={byAircraft(stats, labels)} empty={words.noAircraft} />
      <BarList label={words.byBattery} list={byBattery(stats, labels)} empty={words.noBattery} />
      <BarList label={words.byHour} list={byHour(stats, labels)} empty={words.noHour} />
      <TopThree flights={topLongest(stats)} />
    </View>
  );
}

/**
 * HOW THE ROW DIVIDES ITS WIDTH, as three flex shares and not three measures in
 * points.
 *
 * The three numbers are what makes twelve bars a comparison: each child takes its
 * share of whatever is left after the two gaps, so **every track in the list is
 * exactly as long as every other one**, on a 440 pt phone and in the master column
 * of an iPad alike. A figures column sized by its own text would be a different
 * width on the row that says «7 · 1 h 5 min» and on the one that says
 * «119 · 29 h 29 min» — and twelve bars that start and end at different places are
 * twelve lengths nobody can put side by side.
 *
 * **The three numbers come out of the WORST STRING each column can hold**, and
 * both of the columns that hold text are mono, so a glyph is a known width. The
 * advance was MEASURED on the device rather than taken from the font's metrics
 * (`docs/MOBILE.md`, oleada 79d): `monoSmall` at 13 pt lands at **7,86 pt a
 * character** on the simulator, so
 *
 * | column | worst string it must hold | glyphs | needs |
 * |---|---|---|---|
 * | the month | `sept 25` (the widest Spanish short month; `Sept 25` in English) | 7 | 55 pt |
 * | the figures | `119 · 29 h 29 min` (the sample's busiest month) | 17 | 134 pt |
 *
 * The narrowest place this list is ever drawn is **not a phone**: it is the master
 * column of an iPad in portrait, measured at 359 pt against the 360 pt of the
 * narrowest phone this app supports. That leaves 312 pt to divide once the two
 * `space.sm` gaps are out, and 5/8/12 of twenty-five gives **62 · 100 · 150 pt** —
 * eight points of room on the month and sixteen on the figures. The track is the
 * column that gives, because it is the one channel that degrades gracefully: a
 * 100 pt bar is still a comparison, and the figure beside it is ink rather than
 * length, which is the rule that lets it be.
 *
 * `numberOfLines={1}` on both texts is the belt: a column that guessed wrong
 * ELLIPSISES rather than pushing the track to a different width on one row, so the
 * failure mode of a bad measure is an unreadable label and never twelve bars that
 * silently stop lining up.
 */
const MONTH_LABEL_FLEX = 5;
const MONTH_TRACK_FLEX = 8;
const MONTH_FIGURES_FLEX = 12;

/**
 * THE YEAR, AS TWELVE ROWS OF MONTH — the fourth list, and the one that replaces the
 * 371-square grid this block measured and refused (see the header).
 *
 * ## The node budget was written BEFORE the drawing, and it is five a row
 *
 * **60 host nodes for twelve rows**, i.e. five each, and that is exactly what this
 * shape spends: the row's own `View` (which is also the one accessibility element),
 * the month, the track, the fill inside it, and the figures. There is no second
 * line, no separate count node and no wrapper per column — a six-node row would be
 * 72 for the same twelve months, which is the kind of drift the grid's 454 came
 * from. `activity.test.tsx` measures the cost of one row by rendering two lists and
 * subtracting, so the budget fails the build rather than ageing in a comment.
 *
 * **What the real answer costs is 68**, and the arithmetic is worth writing down
 * rather than rounding: a 365-day window ENDS mid-month, so it touches thirteen
 * calendar months and not twelve (`MAX_MONTH_ROWS`, and the reason is there). So
 * 13 × 5 = 65, plus three for the section itself — this `View`, the kicker's `Text`
 * and the `View` that holds the rows. Against the 454 the grid wanted for the same
 * year, and the 191 the three lists below cost.
 *
 * ## An empty month is DRAWN, and it is the reason this list exists
 *
 * A month with no flights is a row with `0`, no bar and no flight time. That is the
 * one thing a grid of squares gives away for free and a list has to be told to do —
 * and it is information: «no volé en abril» is an answer, and a list that skipped
 * April would be answering «April is not in the window», which is false.
 *
 * ## No `FlatList`, and it is not an oversight
 *
 * Twelve rows are twelve rows. A virtualised list inside a `ScrollView` that is
 * already scrolling is the one thing React Native's own documentation tells you not
 * to do, and the whole point of a node budget is that the twelve fit in it.
 */
export function MonthList({ label, rows }: { label: string; rows: MonthRow[] }) {
  const { space } = useTheme();

  // No empty sentence and no section at all: the rows come from `range.from`/`to`,
  // so the only way this is empty is a window whose own dates did not parse, and
  // then the line above it is already printing them raw. There is nothing true to
  // say here that is not said three lines up.
  if (rows.length === 0) return null;

  return (
    <View>
      <Kicker label={label} />
      <View style={{ marginTop: space.sm, gap: space.sm }}>
        {rows.map((row) => (
          <MonthBar key={row.key} row={row} />
        ))}
      </View>
    </View>
  );
}

/**
 * ONE MONTH: its name, one track, and the two figures.
 *
 * The bar is the same box-inside-a-box as every other bar in this block, with the
 * same ink (`--foreground` on `--muted`, no hue) and the same floor — a month with
 * one flight out of a hundred and nineteen rounds to a width of nothing, and a bar
 * that is absent says «no flights» while the figure beside it says «1».
 *
 * **The accessible sentence uses the LONG month.** «sept 25 · 42 vuelos» read out
 * loud is «sept twenty-five», which is not a date; `row.spoken` is «septiembre de
 * 2025», composed by `activity.ts` with the account's locale. One element, one
 * sentence — three nodes read separately («sept 25», «42 · 10 h 37 min» and a box
 * with no name) is the same information in an order nobody asked for.
 */
function MonthBar({ row }: { row: MonthRow }) {
  const { copy, locale } = useSession();
  const { colors, radius, space, type } = useTheme();

  const count = formatCount(row.flights, locale);
  const unit = row.flights === 1 ? copy.flights.countFlight : copy.flights.countFlights;
  const figures = [count, row.note].filter(Boolean).join(' · ');

  return (
    <View
      accessible
      accessibilityLabel={[row.spoken, `${count} ${unit}`, row.note].filter(Boolean).join(' · ')}
      style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}
    >
      <Text
        style={[type.monoSmall, { color: colors.foreground, flex: MONTH_LABEL_FLEX }]}
        numberOfLines={1}
      >
        {row.label}
      </Text>
      <View
        style={{
          flex: MONTH_TRACK_FLEX,
          height: BAR_HEIGHT,
          borderRadius: radius.sm,
          backgroundColor: colors.muted,
          overflow: 'hidden',
        }}
      >
        <View
          style={{
            width: `${Math.round(row.fraction * 100)}%`,
            minWidth: row.flights > 0 ? BAR_FLOOR : 0,
            height: '100%',
            borderRadius: radius.sm,
            backgroundColor: colors.foreground,
          }}
        />
      </View>
      <Text
        style={[
          type.monoSmall,
          { color: colors.foreground, flex: MONTH_FIGURES_FLEX, textAlign: 'right' },
        ]}
        numberOfLines={1}
      >
        {figures}
      </Text>
    </View>
  );
}

/**
 * One of the three lists: a label, its rows, and what the API left out.
 *
 * A list with no rows says WHICH fact is missing and never «no has volado»: an
 * empty battery list over seven flights means no flight named a pack, which is the
 * ordinary state of a book somebody typed, and the same sentence for all three
 * would hide that.
 */
function BarList({ label, list, empty }: { label: string; list: ActivityList; empty: string }) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();

  return (
    <View>
      <Kicker label={label} />
      {list.rows.length === 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {empty}
        </Text>
      ) : (
        <View style={{ marginTop: space.sm, gap: space.md }}>
          {list.rows.map((row) => (
            <Bar key={row.key} row={row} />
          ))}
        </View>
      )}
      {list.omitted > 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {`${formatCount(list.omitted, locale)} ${copy.flights.stats.omitted}`}
        </Text>
      ) : null}
    </View>
  );
}

/** How tall a bar is. Thin enough to read as a rule under the row's own words. */
const BAR_HEIGHT = 6;
/**
 * The narrowest a bar may be when the row is not zero, in points.
 *
 * A row with one flight out of five hundred is 0,2 % of the track, which rounds to
 * a width of nothing — and a bar that is absent says «no flights» while the figure
 * beside it says «1». Four points is the smallest mark that still reads as a mark
 * at this height, so the two channels agree.
 */
const BAR_FLOOR = 4;

/**
 * ONE ROW: a name, a count, a proportional bar and a second line.
 *
 * The ink is `--foreground` and the track is `--muted` — the max-contrast pair the
 * brand reserves for «the figure that matters», which is the same decision the
 * shoot's point on the map already takes. **No hue at all**: `destructive` means
 * «this is wrong» and `ok` is an operational state, so a colour here would invent
 * a third meaning for a bar that is neither.
 *
 * The whole row is ONE accessibility element with one sentence, because three
 * nodes read out separately («DJI Mavic 3 Pro», «4», and a box with no name) is
 * the same information in an order nobody asked for.
 */
function Bar({ row }: { row: ActivityRow }) {
  const { copy, locale } = useSession();
  const { colors, radius, space, type } = useTheme();

  const count = formatCount(row.flights, locale);
  const unit = row.flights === 1 ? copy.flights.countFlight : copy.flights.countFlights;
  const second = [row.note, row.tag].filter(Boolean).join(' · ');

  return (
    <View
      accessible
      accessibilityLabel={[row.label, `${count} ${unit}`, second || null]
        .filter(Boolean)
        .join(' · ')}
    >
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'baseline',
          justifyContent: 'space-between',
          gap: space.sm,
        }}
      >
        <Text style={[type.body, { color: colors.foreground, flexShrink: 1 }]} numberOfLines={1}>
          {row.label}
        </Text>
        <Text style={[type.monoSmall, { color: colors.foreground }]}>{count}</Text>
      </View>
      <View
        style={{
          height: BAR_HEIGHT,
          marginTop: space.xs,
          borderRadius: radius.sm,
          backgroundColor: colors.muted,
          overflow: 'hidden',
        }}
      >
        <View
          style={{
            width: `${Math.round(row.fraction * 100)}%`,
            minWidth: row.flights > 0 ? BAR_FLOOR : 0,
            height: '100%',
            borderRadius: radius.sm,
            backgroundColor: colors.foreground,
          }}
        />
      </View>
      {second ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {second}
        </Text>
      ) : null}
    </View>
  );
}

/**
 * THE THREE LONGEST FLIGHTS, each with its way into the replay.
 *
 * The action is `row` and not `outline`: it belongs to a ROW of a list, which is
 * the level `DESIGN.md` rule (b) reserves for exactly that — «una tabla de diez
 * filas con diez `.btn-line` son ochenta cajas compitiendo». The glyph is «→»,
 * because the replay is another screen of this app and not a departure from it.
 *
 * **A flight with no black box gets no button.** `has_telemetry` is what the route
 * publishes, and offering the action anyway would land somebody on a screen whose
 * only sentence is «este vuelo no guarda telemetría» — the reason the sheet hides
 * it too. The row says so in grey instead, which is a fact and not a warning.
 */
function TopThree({ flights }: { flights: TopFlight[] }) {
  const { copy } = useSession();
  const { space } = useTheme();
  const words = copy.flights.stats;

  if (flights.length === 0) return null;

  return (
    <View>
      <Kicker label={words.topLongest} />
      <View style={{ marginTop: space.sm, gap: space.md }}>
        {flights.map((flight) => (
          <TopRow key={flight.id} flight={flight} />
        ))}
      </View>
    </View>
  );
}

function TopRow({ flight }: { flight: TopFlight }) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();
  const words = copy.flights.stats;

  const date = formatDate(flight.flown_on, locale);
  // `name` is never empty on this wire: `display_name` when somebody named the
  // flight, and the ISO date otherwise. Where it IS the date, printing it twice —
  // once raw and once formatted — would be the same fact in two spellings.
  const named = flight.name !== flight.flown_on;
  const second = [
    named ? date : null,
    formatDuration(flight.duration_min, copy.common.minutesShort),
    flight.distance_from_home_m == null
      ? null
      : `→ ${formatMetres(flight.distance_from_home_m, locale, copy.common.metresShort)}`,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <View
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: space.md,
      }}
    >
      <View style={{ flexShrink: 1 }}>
        <Text style={[type.body, { color: colors.foreground }]} numberOfLines={1}>
          {named ? flight.name : date}
        </Text>
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{second}</Text>
      </View>
      {flight.has_telemetry ? (
        <StudioButton
          label={copy.replay.open}
          variant="row"
          glyph="go"
          // The replay is a FULL-WINDOW thing — a map, a scrubber and two charts —
          // so it PUSHES on both shapes of window and never opens in the pane.
          // That is the decision the sheet's own «Reproducir» already writes down:
          // squeezing a map, a scrubber and two charts into a column beside a list
          // is a worse drawing than the one that already exists.
          onPress={() => router.push(`/(app)/flights/${flight.id}/replay`)}
        />
      ) : (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{words.noBlackBox}</Text>
      )}
    </View>
  );
}
