// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect, useRouter } from 'expo-router';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import {
  classMarkingLabel,
  classNeedsAnAnswer,
  type Equipment,
  groupFleet,
  isAircraft,
  nameOf,
  statusTone,
} from '@/equipment/model';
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
  SectionHeader,
  StudioHeader,
} from '@/ui';

/**
 * EQUIPO — the fleet, read where the kit is.
 *
 * Mirrors `apps/web/src/pages/studio/equipo/index.astro`, group by group and in
 * its order (`src/equipment/model.ts` holds the table and says why the phone does
 * not sort by what the API sends). What does NOT come across is the half of that
 * screen that WRITES: registering an item, correcting its weight, proposing a
 * model to the catalogue and recording a service. Two of those decide a legal
 * verdict — the weight and the class marking, whose provenance
 * `routes/equipment.py` derives and never accepts from a body — and one of them
 * moves the next service threshold. What the phone writes is the one thing that
 * happens beside the case: a fault, from the sheet.
 *
 * ## The two claims on a card are TWO chips and never one
 *
 * `DESIGN.md` (#113): the status is DECLARED by the operator and the fault is told
 * by the register, so an item can read «Operativo» and «Reparación sin cerrar» at
 * the same time. Merging them would force a choice about which one wins when they
 * disagree, which is exactly when somebody has to look.
 *
 * ## What the ROW cannot carry, said here rather than faked
 *
 * A battery's health and an aircraft's hours are NOT fields of `EquipmentOut`:
 * each is a `GROUP BY` over the logbook per item, which is why
 * `routes/equipment.py` keeps them off the list model on purpose. So they live on
 * the sheet, one call per item, and this list shows what the row really holds —
 * the serial, the declared status, the open faults and, for an aircraft, the class
 * marking, which is the one figure here that changes the regime.
 */
export default function FleetScreen() {
  const { client, copy, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();

  const [fleet, setFleet] = useState<Equipment[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const load = useCallback(async () => {
    try {
      const answer = await client.GET('/v1/equipment');
      if (answer.error || !answer.data) {
        setOffline(false);
        setError(copy.equipment.failed);
        return;
      }
      setOffline(false);
      setError(null);
      setFleet(answer.data);
    } catch {
      // The page STAYS: `setFleet` is deliberately not touched. Somebody who
      // opened their fleet in a field does not stop being able to read it because
      // the aerial dropped — the logbook's decision, applied here.
      setOffline(true);
    }
  }, [client, copy]);

  // ON FOCUS and not on mount: coming back from a sheet where a fault was just
  // recorded is exactly when `open_repairs` has changed, and it is what puts the
  // new chip on the card without splicing anything locally.
  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  if (fleet === null && !error && !offline) return <Loading label={copy.common.loading} />;

  const rows = fleet ?? [];
  const words = copy.equipment;
  const groups = groupFleet(rows, words.categories);
  const names = new Map(rows.map((item) => [item.id, nameOf(item)]));
  const countLine = `${rows.length} ${rows.length === 1 ? words.countItem : words.countItems}`;

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && rows.length > 0} />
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
      <PageHeader n="01" kicker={words.kicker} title={words.title} />
      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.lg }]}>
        {words.lead}
      </Text>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && rows.length === 0 ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      {rows.length === 0 ? (
        error || offline ? null : (
          // No way out: nothing on this phone can register a piece of kit.
          <EmptyState title={words.empty} description={words.emptyBody} />
        )
      ) : (
        <>
          <View style={{ marginBottom: space.md }}>
            <Kicker label={countLine} />
          </View>
          {groups.map((group) => (
            <View key={group.key} style={{ marginBottom: space.xl }}>
              <SectionHeader label={group.label} />
              {group.items.map((item) => (
                <FleetCard
                  key={item.id}
                  item={item}
                  parentName={item.parent_id ? (names.get(item.parent_id) ?? null) : null}
                  onOpen={() => router.push(`/(app)/studio/equipo/${item.id}`)}
                />
              ))}
            </View>
          ))}
        </>
      )}
    </Screen>
  );
}

/**
 * One item, as a card. Top level for the reason `FlightCard` and `ReportCard`
 * are: a component declared inside another is a new type on every render, so the
 * whole list would be unmounted and rebuilt on every focus.
 *
 * The headline is brand + model, with the brand in grey — the studio's own
 * treatment of that cell. The serial is mono because it is what somebody
 * transcribes onto a form, and «sin número de serie» is said out loud rather than
 * left as a dash: for a battery that absence is why no health figure will ever
 * appear, since the records join a pack BY its serial.
 */
function FleetCard({
  item,
  parentName,
  onOpen,
}: {
  item: Equipment;
  parentName: string | null;
  onOpen: () => void;
}) {
  const { copy } = useSession();
  const { colors, space, type, touch } = useTheme();
  const words = copy.equipment;
  const open = item.open_repairs;

  return (
    <Card
      onPress={onOpen}
      accessibilityLabel={nameOf(item)}
      style={{ marginBottom: space.sm, minHeight: touch }}
    >
      <Text style={[type.heading, { color: colors.foreground }]}>
        {item.brand ? (
          <Text style={{ color: colors.mutedForeground }}>{`${item.brand} `}</Text>
        ) : null}
        {item.model}
      </Text>

      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {item.serial ?? words.serialMissing}
      </Text>

      {parentName ? (
        <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {`${words.belongsToBefore}${parentName}`}
        </Text>
      ) : null}
      {item.parent_id && !parentName ? (
        <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {`${words.belongsToBefore}${words.belongsToUnknown}`}
        </Text>
      ) : null}

      {/* The marking, on the card and not only on the sheet: carrying the label
          and not carrying it are two different REGIMES (#232). */}
      {isAircraft(item) ? (
        <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
          {classMarkingLabel(item, words.classMarking)}
        </Text>
      ) : null}

      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        <Chip label={words.statuses[item.status]} tone={statusTone(item.status)} />
        {open > 0 ? (
          <Chip
            label={open === 1 ? words.openRepairOne : `${open} ${words.openRepairMany}`}
            tone="warn"
          />
        ) : null}
      </View>

      {/* Migration 0090's question, in GREY and never a reclassification: the
          class stays as it is and whoever has the aircraft in front of them is
          asked. `DESIGN.md`: the question is grey, the impediment is red. */}
      {classNeedsAnAnswer(item) ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
          {words.classAsk}
        </Text>
      ) : null}
    </Card>
  );
}
