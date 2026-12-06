// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { timeWindow, todayIso } from '@/field/today';
import { formatPoint } from '@/fly/point';
import { formatDate } from '@/format';
import { useSession } from '@/session/SessionProvider';
import {
  daysBetween,
  numeral,
  type PermitSummary,
  permitSummary,
  type Shoot,
  splitDiary,
  statusTone,
} from '@/shoots/model';
import { useTheme } from '@/theme/useTheme';
import { shootPoint } from '@/today/panel';
import {
  Card,
  Chip,
  EmptyState,
  Loading,
  Notice,
  OfflineBanner,
  PageHeader,
  Screen,
  SectionHeader,
  StudioHeader,
} from '@/ui';

/**
 * RODAJES — the studio's diary, read where the work happens.
 *
 * This is `/studio/rodajes` with the half that CREATES taken out. That screen's
 * eleven-field panel plans a shoot; planning is a decision made with a calendar,
 * a client and a location in front of you, and it is what re-derives the whole
 * paperwork. The phone READS the diary and opens one shoot.
 *
 * ## What it adds to the register, and it is the one thing
 *
 * The web's table is ONE list — readable at 1.400 px with five columns and a
 * header row. On a 393 pt phone that buries tomorrow's shoot under last spring's,
 * so the list splits in two: «Próximos» soonest first and «Pasados» most recent
 * first, with today filed under the first because a shoot on today's date has not
 * happened yet. The split lives in `@/shoots/model` and is pure.
 *
 * ## The three ways it can be wrong, and each says something else
 *
 * Same shape as the logbook and the papers, deliberately: a refusal is a `bad`
 * notice with the way back; no line with a diary already on screen keeps the
 * diary and raises the band, because somebody who opened their agenda in a field
 * does not stop being able to read it because the aerial dropped; no line and
 * nothing read yet is the sentence.
 */
export default function ShootsScreen() {
  const { client, copy, locale, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [shoots, setShoots] = useState<Shoot[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    try {
      const { data, error: failed } = await client.GET('/v1/shoots');
      if (failed || !data) {
        // `setShoots` is deliberately not touched: a refusal does not wipe a
        // diary that is already on screen.
        setOffline(false);
        setError(copy.shoots.failed);
        return;
      }
      setOffline(false);
      setError(null);
      setShoots(data);
    } catch {
      // A transport failure REJECTS out of `openapi-fetch`; on this screen that
      // is the ordinary case — the pilot is in a field — so it is a band and
      // never an uncaught rejection.
      setOffline(true);
    }
  }, [client, copy]);

  // ON FOCUS and not on mount: coming back to this tab is exactly when somebody
  // has just moved a shoot on the computer beside them.
  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (shoots === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const rows = shoots ?? [];
  // ONE clock per render. Reading `todayIso()` inside each group would let the
  // two halves of the split land on opposite sides of midnight.
  const today = todayIso();
  const { upcoming, past } = splitDiary(rows, today);

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={copy.shoots.offlineBanner} visible={offline && rows.length > 0} />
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
      <PageHeader n="01" kicker={copy.shoots.kicker} title={copy.shoots.title} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
        {copy.shoots.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={copy.shoots.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={copy.shoots.offlineBanner}
          actionLabel={copy.shoots.retry}
          onAction={() => void load()}
        />
      ) : null}

      {rows.length === 0 ? (
        error || offline ? null : (
          // No way out: nothing on this phone can plan a shoot.
          <EmptyState title={copy.shoots.empty} description={copy.shoots.emptyBody} />
        )
      ) : (
        <>
          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={numeral(2)} label={copy.shoots.upcoming} />
            {upcoming.length === 0 ? (
              <EmptyState title={copy.shoots.empty} description={copy.shoots.emptyBody} />
            ) : (
              upcoming.map((shoot) => (
                <ShootCard
                  key={shoot.id}
                  shoot={shoot}
                  today={today}
                  locale={locale}
                  onPress={() =>
                    router.push(`/(app)/studio/rodajes/${shoot.id}` as unknown as Href)
                  }
                />
              ))
            )}
          </View>

          <View style={{ marginBottom: space.xl }}>
            <SectionHeader n={numeral(3)} label={copy.shoots.past} />
            {past.length === 0 ? (
              <EmptyState title={copy.shoots.emptyPast} />
            ) : (
              past.map((shoot) => (
                <ShootCard
                  key={shoot.id}
                  shoot={shoot}
                  today={today}
                  locale={locale}
                  onPress={() =>
                    router.push(`/(app)/studio/rodajes/${shoot.id}` as unknown as Href)
                  }
                />
              ))
            )}
          </View>
        </>
      )}
    </Screen>
  );
}

/**
 * One shoot, as a card: the date at the height of the headline and the project,
 * the place and the counts underneath.
 *
 * The two chips are the studio's two columns: the STATUS, neutral in all five
 * states because that is the register's own decision (see `statusTone`), and the
 * PERMITS, which is where the web keeps its colours.
 *
 * **The coordinate is drawn only when there IS one** (contract 1.9.0 puts
 * `location_lat`/`location_lon` on the listing's own row). `null` is the ordinary
 * case — a location written down by name and never pinned — and the line is
 * dropped rather than printed at `0, 0`, which is a real place in the Gulf of
 * Guinea and the one answer here that would be wrong rather than absent.
 */
function ShootCard({
  shoot,
  today,
  locale,
  onPress,
}: {
  shoot: Shoot;
  today: string;
  locale: 'es' | 'en';
  onPress: () => void;
}) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.shoots;

  const window = timeWindow(shoot);
  const permits = permitSummary(shoot, today);
  const point = shootPoint(shoot);
  const counts = [
    shoot.equipment.length > 0
      ? shoot.equipment.length === 1
        ? words.countEquipmentOne
        : `${shoot.equipment.length} ${words.countEquipmentMany}`
      : null,
    shoot.crew.length > 0
      ? shoot.crew.length === 1
        ? words.countCrewOne
        : `${shoot.crew.length} ${words.countCrewMany}`
      : null,
  ].filter(Boolean) as string[];

  return (
    <Card
      onPress={onPress}
      accessibilityLabel={`${formatDate(shoot.scheduled_date, locale)} · ${shoot.project_title}`}
      style={{ marginBottom: space.md }}
    >
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'baseline',
          justifyContent: 'space-between',
          gap: space.md,
        }}
      >
        <Text style={[type.mono, { color: colors.foreground }]}>
          {formatDate(shoot.scheduled_date, locale)}
        </Text>
        {/* No alpha on this one: it marks that the flight is at NIGHT, which is
            half a paperwork decision — the register's own note. */}
        {shoot.is_night ? (
          <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{words.night}</Text>
        ) : null}
      </View>
      <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {window ?? words.noTime}
      </Text>
      <Text style={[type.body, { color: colors.foreground, marginTop: space.sm }]}>
        {shoot.project_title}
      </Text>
      <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {shoot.location_name}
      </Text>
      {/* Five decimals with a DOT in both languages: a coordinate is a code
          somebody transcribes into ENAIRE and into the Ministry's form. */}
      {point ? (
        <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {formatPoint(point.lat, point.lon)}
        </Text>
      ) : null}
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: space.sm,
          marginTop: space.md,
        }}
      >
        <Chip label={words.statuses[shoot.status]} tone={statusTone()} />
        <Chip label={permitLabel(permits, words)} tone={permits.tone} />
        {counts.length > 0 ? (
          <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{counts.join(' · ')}</Text>
        ) : null}
      </View>
      <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
        {distanceLine(shoot.scheduled_date, today, words)}
      </Text>
    </Card>
  );
}

/** The permits badge, in the studio's own singular and plural. */
function permitLabel(
  summary: PermitSummary,
  words: ReturnType<typeof useSession>['copy']['shoots'],
): string {
  if (summary.kind === 'overdue') {
    return summary.count === 1 ? words.overdueOne : `${summary.count} ${words.overdueMany}`;
  }
  if (summary.kind === 'pending') {
    return summary.count === 1 ? words.pendingOne : `${summary.count} ${words.pendingMany}`;
  }
  return words.upToDate;
}

/** «Faltan 4 días» / «Hoy» / «Hace 12 días» — the sheet's own line, on the card. */
function distanceLine(
  scheduled: string,
  today: string,
  words: ReturnType<typeof useSession>['copy']['shoots'],
): string {
  const days = daysBetween(today, scheduled);
  if (days === 0) return words.daysToday;
  if (days > 0) return `${words.daysToBefore}${days}${words.daysToAfter}`;
  return words.daysAgoTemplate.replace('{n}', String(Math.abs(days)));
}
