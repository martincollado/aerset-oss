// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import {
  formatInstant,
  linkedFlightLine,
  type Occurrence,
  occurrenceClassTone,
  occurrenceStatusTone,
  termLabel,
  type Vocabulary,
} from '@/occurrences/model';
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
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * SUCESOS — the studio's occurrence reports, read on a phone.
 *
 * Mirrors `apps/web/src/pages/studio/incidencias/index.astro`. What does NOT come
 * across is the half of that screen that is a control: the four filters, the CSV
 * of the history, naming who handles the reports, and the state machine. A report
 * gets MOVED from the studio; a phone reads the list and writes a new one, which
 * is what somebody standing where it happened can do and a computer cannot.
 *
 * ## The frontier is said BEFORE the list and it is the web's sentence
 *
 * A list where some rows come out identified and others do not is the normal
 * result and not a bug — that is article 16(2), and it is why `identified` is a
 * field of the ROW and not a property of the response. So the sentence goes above
 * the table and the chip goes on the row: somebody reading a list of four wants to
 * know which of them they are seeing whole, and the sentence is four lines wide
 * inside a card and would bury the row it explains.
 *
 * ## The vocabulary is served and the phone holds none
 *
 * The class, the section and the status are labelled from
 * `GET /v1/occurrences/vocabulary` in the reader's language. A failure there is
 * NOT a failure of the list: the rows still carry their dates, their places and
 * their linked flights, and a value with no label comes out as its own raw value
 * (`termLabel`) rather than as a blank.
 */
export default function OccurrencesScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [reports, setReports] = useState<Occurrence[] | null>(null);
  const [vocabulary, setVocabulary] = useState<Vocabulary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    const [list, words] = await Promise.allSettled([
      client.GET('/v1/occurrences'),
      client.GET('/v1/occurrences/vocabulary'),
    ]);

    if (list.status === 'rejected') {
      // The page STAYS: see the logbook's header for why a lost aerial does not
      // throw away data the phone is still holding.
      setOffline(true);
      return;
    }
    if (list.value.error || !list.value.data) {
      setOffline(false);
      setError(copy.occurrences.failed);
      return;
    }
    setOffline(false);
    setError(null);
    setReports(list.value.data);
    if (words.status === 'fulfilled' && words.value.data) setVocabulary(words.value.data);
  }, [client, copy]);

  // ON FOCUS: coming back from the form is exactly when a report has just been
  // written, and it is what puts the new one on top without any local splicing —
  // the order is the API's decision (`occurred_at DESC`) and re-sorting on the
  // phone would be a second answer to it.
  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (reports === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const rows = reports ?? [];
  const countLine = `${rows.length} ${
    rows.length === 1 ? copy.occurrences.countReport : copy.occurrences.countReports
  }`;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner
            label={copy.occurrences.offlineBanner}
            visible={offline && rows.length > 0}
          />
        </>
      }
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          tintColor={colors.mutedForeground}
          onRefresh={() => {
            setRefreshing(true);
            void load().finally(() => setRefreshing(false));
          }}
        />
      }
    >
      <PageHeader
        n="01"
        kicker={copy.occurrences.kicker}
        title={copy.occurrences.title}
        action={
          <StudioButton
            label={copy.occurrences.newAction}
            onPress={() => router.push('/(app)/studio/sucesos/nuevo')}
          />
        }
      />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
        {copy.occurrences.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.occurrences.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={copy.occurrences.offlineBanner}
          actionLabel={copy.occurrences.retry}
          onAction={() => void load()}
        />
      ) : null}

      {/* The frontier, said before the list and not after it. */}
      <Notice tone="neutral" title={copy.occurrences.restrictedNote} />

      {rows.length === 0 ? (
        error || offline ? null : (
          <EmptyState
            title={copy.occurrences.empty}
            description={copy.occurrences.emptyBody}
            actionLabel={copy.occurrences.newAction}
            onAction={() => router.push('/(app)/studio/sucesos/nuevo')}
          />
        )
      ) : (
        <>
          <View style={{ marginBottom: space.md }}>
            <Kicker label={countLine} />
          </View>
          {rows.map((report) => (
            <ReportCard key={report.id} report={report} vocabulary={vocabulary} />
          ))}
        </>
      )}
    </Screen>
  );
}

/**
 * One report, as a card. Top level for the reason `FlightCard` is: a component
 * declared inside another is a new type on every render, so the list would be
 * unmounted and rebuilt on every focus.
 *
 * The title is the INSTANT and not `title`: the subject is in the identifying half
 * (`OccurrenceOut.title` is `None` for a colleague), so leaning on it would leave
 * de-identified rows with an empty heading. The date and the place travel to the
 * whole studio, which is exactly what makes them the name of a row here.
 */
function ReportCard({ report, vocabulary }: { report: Occurrence; vocabulary: Vocabulary | null }) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.occurrences;

  const sectionText =
    // The annex's own heading for the section, served by the API. Never a blank:
    // a section we do not recognise is a list that grew, not a hole.
    report.section_label ?? termLabel(vocabulary?.section, report.section) ?? words.unknownValue;
  const classText = termLabel(vocabulary?.occurrence_class, report.occurrence_class);
  const statusText = termLabel(vocabulary?.status, report.status);
  const phaseText = termLabel(vocabulary?.flight_phase, report.flight_phase);
  const flightLine = linkedFlightLine(report, words.flightBefore);

  return (
    <Card style={{ marginBottom: space.sm }}>
      <View
        style={{
          flexDirection: 'row',
          justifyContent: 'space-between',
          alignItems: 'baseline',
          gap: space.sm,
        }}
      >
        <Text style={[type.heading, { color: colors.foreground, flexShrink: 1 }]}>
          {formatInstant(report.occurred_at, locale)}
        </Text>
      </View>

      <Text style={[type.body, { color: colors.foreground, marginTop: space.xs }]}>
        {report.place || words.unknownValue}
      </Text>
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {sectionText}
      </Text>

      {/* The subject only exists for whoever wrote it and whoever handles the
          reports; on a colleague's row it is `null` and nothing is painted, which
          is what a de-identified projection looks like when it is honest. */}
      {report.title ? (
        <Text style={[type.body, { color: colors.foreground, marginTop: space.sm }]}>
          {report.title}
        </Text>
      ) : null}

      {flightLine ? (
        <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.sm }]}>
          {flightLine}
        </Text>
      ) : null}

      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        {classText ? (
          <Chip label={classText} tone={occurrenceClassTone(report.occurrence_class)} />
        ) : null}
        {statusText ? <Chip label={statusText} tone={occurrenceStatusTone(report.status)} /> : null}
        {phaseText ? <Chip label={phaseText} /> : null}
        {/* Said on the ROW and not only in the notice above. */}
        {report.identified ? null : <Chip label={words.restrictedTag} />}
      </View>
    </Card>
  );
}
