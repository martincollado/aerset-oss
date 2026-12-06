// SPDX-License-Identifier: AGPL-3.0-or-later
import { useFocusEffect, useLocalSearchParams } from 'expo-router';
import type { ReactNode } from 'react';
import { useCallback, useState } from 'react';
import { RefreshControl, Text, TextInput, View } from 'react-native';
import { refusalText } from '@/api/client';
import {
  type AircraftHours,
  type BatteryHealth,
  classMarkingLabel,
  classNeedsAnAnswer,
  type EquipmentDetail,
  emptyRepairDraft,
  formatPercent,
  formatVolts,
  isAircraft,
  isBattery,
  isoDay,
  lastServiceOf,
  type Maintenance,
  nameOf,
  type Repair,
  type RepairDraft,
  repairBody,
  repairDraftIsComplete,
  repairTone,
  serviceMightBeInARepair,
  statusTone,
} from '@/equipment/model';
import { formatCount, formatDate, formatDuration } from '@/format';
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
  Row,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
} from '@/ui';

/**
 * THE SHEET OF ONE PIECE OF KIT, and the one thing this app writes about it.
 *
 * ## Why the sheet re-reads instead of carrying the row the list handed it
 *
 * Because `GET /v1/equipment/{id}` answers `EquipmentDetailOut`, which the list's
 * model deliberately is not: the firmware pair costs a `GROUP BY` over the
 * logbook, so `routes/equipment.py` keeps it off the list. That is the opposite of
 * the logbook's sheet, which paints the row it was given because
 * `GET /v1/flights/{id}` does not exist — the two screens differ because the two
 * contracts differ, not by taste.
 *
 * ## Four reads, each failing on its own
 *
 * The sheet and its faults, then — depending on what this thing IS — the hours and
 * the recorded services, or the pack's health. `Promise.allSettled` and never
 * `all`: a transport failure REJECTS out of `openapi-fetch`, so `all` would throw
 * out of this callback and leave a red screen where a sentence belongs. Losing the
 * hours cannot take down a fault list that did arrive, and the other way round.
 *
 * ## The two ways this screen can be RED, and neither of them is the form
 *
 * `DESIGN.md` (#113): «la pregunta va en gris y el impedimento en `destructive`».
 * The impediment is the pending service. The questions — does this airframe carry
 * its class label, did that repair include the service, what failed — are all grey,
 * because there is nothing broken in a question: there is something only a person
 * can answer, and two of those three are answered in the studio.
 */
export default function EquipmentSheetScreen() {
  const { client, copy, locale, state } = useSession();
  const { colors, space, type, radius, border, touch } = useTheme();
  const { id } = useLocalSearchParams<{ id: string }>();
  const words = copy.equipment;

  const [item, setItem] = useState<EquipmentDetail | null>(null);
  const [repairs, setRepairs] = useState<Repair[]>([]);
  const [hours, setHours] = useState<AircraftHours | null>(null);
  const [services, setServices] = useState<Maintenance[]>([]);
  const [health, setHealth] = useState<BatteryHealth | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  // The fault form and the closing confirmation. Both live here and not inside a
  // card: a component that owns its own draft loses it on every re-read, and this
  // screen re-reads on focus.
  const [formOpen, setFormOpen] = useState(false);
  const [draft, setDraft] = useState<RepairDraft>(emptyRepairDraft);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [closing, setClosing] = useState<string | null>(null);
  const [closeError, setCloseError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!id) return;
    const [sheet, faults] = await Promise.allSettled([
      client.GET('/v1/equipment/{equipment_id}', { params: { path: { equipment_id: id } } }),
      client.GET('/v1/equipment/{equipment_id}/repairs', {
        params: { path: { equipment_id: id } },
      }),
    ]);

    if (sheet.status === 'rejected') {
      // The sheet STAYS on screen: see the list's header.
      setOffline(true);
      return;
    }
    if (sheet.value.response.status === 404) {
      // «Ya no está» is not «no se ha podido leer»: one is somebody having
      // removed it from the studio and the other is a failure of ours.
      setOffline(false);
      setMissing(true);
      return;
    }
    if (sheet.value.error || !sheet.value.data) {
      setOffline(false);
      setError(words.sheetFailed);
      return;
    }
    setOffline(false);
    setError(null);
    setMissing(false);
    const row = sheet.value.data;
    setItem(row);
    if (faults.status === 'fulfilled' && faults.value.data) setRepairs(faults.value.data);

    // What only THIS kind of thing can be asked. Neither figure is a field of the
    // list's row on purpose, so it is asked for one sheet at a time.
    if (isAircraft(row)) {
      const [worked, serviced] = await Promise.allSettled([
        client.GET('/v1/equipment/{equipment_id}/hours', {
          params: { path: { equipment_id: id } },
        }),
        client.GET('/v1/equipment/{equipment_id}/maintenance', {
          params: { path: { equipment_id: id } },
        }),
      ]);
      if (worked.status === 'fulfilled' && worked.value.data) setHours(worked.value.data);
      if (serviced.status === 'fulfilled' && serviced.value.data) setServices(serviced.value.data);
    }
    if (isBattery(row)) {
      const pack = await Promise.allSettled([
        client.GET('/v1/equipment/{equipment_id}/battery-health', {
          params: { path: { equipment_id: id } },
        }),
      ]);
      if (pack[0].status === 'fulfilled' && pack[0].value.data) setHealth(pack[0].value.data);
    }
  }, [client, id, words]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  const report = async () => {
    if (!id) return;
    if (!repairDraftIsComplete(draft)) {
      setFormError(words.missingFields);
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      const answer = await client.POST('/v1/repairs', {
        body: repairBody(id, draft, new Date()),
      });
      if (answer.error || !answer.data) {
        // The API answers RFC 7807 with the sentence already in the reader's
        // language, so it is SHOWN rather than re-worded.
        setFormError(refusalText(answer.error, words.saveFailed));
        return;
      }
      setDraft(emptyRepairDraft());
      setFormOpen(false);
      // Re-read rather than splicing: the order is the API's (open ones first)
      // and `open_repairs` on the sheet is derived, so the only way both agree is
      // to ask again.
      await load();
    } catch {
      setFormError(copy.common.networkDown);
    } finally {
      setSaving(false);
    }
  };

  const close = async (repairId: string) => {
    setClosing(repairId);
    setCloseError(null);
    try {
      const answer = await client.POST('/v1/repairs/{repair_id}/close', {
        params: { path: { repair_id: repairId } },
        // Today, off this phone's clock. The API refuses a date before the one the
        // fault was reported on, and that refusal is shown as it arrives.
        body: { closed_on: isoDay(new Date()) },
      });
      if (answer.error || !answer.data) {
        setCloseError(refusalText(answer.error, words.closeFailed));
        return;
      }
      setConfirming(null);
      await load();
    } catch {
      setCloseError(copy.common.networkDown);
    } finally {
      setClosing(null);
    }
  };

  if (item === null && !error && !offline && !missing) {
    return <Loading label={copy.common.loading} />;
  }

  const aircraft = item !== null && isAircraft(item);
  const battery = item !== null && isBattery(item);
  const hasLimits =
    item !== null &&
    (item.max_wind_ms != null ||
      item.temp_min_c != null ||
      item.temp_max_c != null ||
      item.ip_rating != null);

  // The numerals are COMPUTED and not written down, exactly like
  // `studio/sections.ts::groupNumeral`: which blocks render is a property of what
  // this thing is, and a numeral typed beside a block is one that stops matching
  // the day a block becomes conditional. `PageHeader` is `01`.
  const blocks: string[] = ['record'];
  if (hasLimits) blocks.push('limits');
  if (aircraft) blocks.push('hours');
  if (battery) blocks.push('battery');
  blocks.push('repairs');
  const numeral = (key: string) => String(blocks.indexOf(key) + 2).padStart(2, '0');

  const lastService = lastServiceOf(services);
  const askAboutTheService = serviceMightBeInARepair(
    hours?.service_due === true,
    lastService?.performed_on ?? null,
    repairs,
  );

  const inputStyle = {
    borderWidth: border.regular,
    borderColor: colors.input,
    borderRadius: radius.button,
    color: colors.foreground,
    backgroundColor: colors.card,
    minHeight: touch,
    paddingHorizontal: space.md,
    paddingVertical: space.sm,
  };

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={words.offlineBanner} visible={offline && item !== null} />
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
      <PageHeader n="01" kicker={words.sheetKicker} title={item ? nameOf(item) : words.title} />

      {missing ? (
        <Notice tone="warn" title={words.notFound} description={words.notFoundBody} />
      ) : null}
      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}
      {offline && item === null ? (
        <Notice
          tone="warn"
          kicker={copy.common.problem}
          title={copy.common.networkDown}
          description={words.offlineBanner}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      {item === null ? null : (
        <>
          {/* ── The record ─────────────────────────────────────────────────── */}
          <SectionHeader n={numeral('record')} label={words.identityLabel} />
          <Card style={{ marginBottom: space.xl }}>
            {/* The rows are BUILT and then rendered, so the last one can drop its
                hairline: with them written inline the divider of whichever row
                happened to be last drew a line under nothing — and which row is
                last depends on what this thing IS. Looked at on the phone. */}
            {(() => {
              const rows: {
                key: string;
                label: string;
                value: string;
                mono?: boolean;
                trailing?: ReactNode;
              }[] = [
                {
                  key: 'category',
                  label: words.categoryLabel,
                  value: words.categories[item.category] ?? item.category,
                  mono: false,
                },
                {
                  key: 'status',
                  label: words.statusLabel,
                  // The state as a CHIP and not as a chip plus its own word:
                  // looked at on the phone it came out as the same fact twice,
                  // four points apart — the logbook's sheet made exactly that
                  // mistake with the date.
                  value: '',
                  mono: false,
                  trailing: (
                    <Chip label={words.statuses[item.status]} tone={statusTone(item.status)} />
                  ),
                },
                {
                  key: 'serial',
                  label: words.serialLabel,
                  value: item.serial ?? words.serialMissing,
                },
                {
                  key: 'weight',
                  label: words.weightLabel,
                  value: item.weight_g
                    ? `${formatCount(item.weight_g, locale)} g`
                    : words.unknownValue,
                  // Aircraft only: on a battery or a filter the weight decides
                  // nothing, and a tag where it does not matter stops being read
                  // where it does.
                  trailing: aircraft ? (
                    <Chip label={words.specSources[item.specs_source]} />
                  ) : undefined,
                },
              ];
              if (aircraft) {
                rows.push({
                  key: 'class',
                  label: words.classLabel,
                  value: classMarkingLabel(item, words.classMarking),
                  mono: false,
                });
              }
              if (item.registration) {
                rows.push({
                  key: 'registration',
                  label: words.registrationLabel,
                  value: item.registration,
                });
              }
              if (item.notes) {
                rows.push({
                  key: 'notes',
                  label: words.notesLabel,
                  value: item.notes,
                  mono: false,
                });
              }
              return rows.map((row, index) => (
                <Row
                  key={row.key}
                  label={row.label}
                  value={row.value}
                  mono={row.mono}
                  trailing={row.trailing}
                  divider={index < rows.length - 1}
                />
              ));
            })()}
          </Card>

          {/* The question of migration 0090, in GREY. */}
          {classNeedsAnAnswer(item) ? <Notice tone="neutral" title={words.classAsk} /> : null}

          {/* ── The manufacturer's limits ──────────────────────────────────── */}
          {hasLimits ? (
            <>
              <SectionHeader n={numeral('limits')} label={words.limitsLabel} />
              <Card style={{ marginBottom: space.xl }}>
                {item.max_wind_ms != null ? (
                  <Row label={words.maxWindLabel} value={`${item.max_wind_ms} m/s`} />
                ) : null}
                {item.temp_min_c != null || item.temp_max_c != null ? (
                  <Row
                    label={words.tempRangeLabel}
                    value={`${item.temp_min_c ?? words.unknownValue} / ${
                      item.temp_max_c ?? words.unknownValue
                    } ${words.celsiusUnit}`}
                  />
                ) : null}
                {item.ip_rating ? (
                  <Row label={words.ipRatingLabel} value={item.ip_rating} divider={false} />
                ) : null}
              </Card>
            </>
          ) : null}

          {/* ── The hours and the service, for an aircraft ─────────────────── */}
          {aircraft ? (
            <>
              <SectionHeader n={numeral('hours')} label={words.hoursKicker} />
              {/* The IMPEDIMENT, and the only red thing on this screen. */}
              {hours?.service_due ? (
                <Notice
                  tone="bad"
                  kicker={words.serviceDueKicker}
                  title={words.serviceDueTitle}
                  description={words.serviceDueBody}
                />
              ) : null}
              {hours === null ? (
                <Notice
                  tone="warn"
                  kicker={copy.common.problem}
                  title={words.hoursUnavailable}
                  actionLabel={words.retry}
                  onAction={() => void load()}
                />
              ) : (
                <Card style={{ marginBottom: space.md }}>
                  <Row
                    label={words.totalLabel}
                    value={formatDuration(hours.total_minutes, copy.common.minutesShort)}
                  />
                  <Row label={words.flightsLabel} value={formatCount(hours.flights, locale)} />
                  <Row
                    label={words.fromLogLabel}
                    value={formatDuration(hours.from_log_min, copy.common.minutesShort)}
                  />
                  <Row
                    label={words.typedLabel}
                    value={formatDuration(hours.typed_min, copy.common.minutesShort)}
                  />
                  {lastService ? (
                    <Row
                      label={words.lastServiceLabel}
                      value={formatDate(lastService.performed_on, locale)}
                    />
                  ) : null}
                  {hours.next_due_date ? (
                    <Row
                      label={words.nextDueDateLabel}
                      value={formatDate(hours.next_due_date, locale)}
                    />
                  ) : null}
                  {hours.next_due_minutes != null ? (
                    <Row
                      label={words.nextDueMinutesLabel}
                      value={formatDuration(hours.next_due_minutes, copy.common.minutesShort)}
                    />
                  ) : null}
                  <Row
                    label={words.firmwareLabel}
                    value={item.last_firmware ?? words.unknownValue}
                    divider={item.firmware_seen.length > 0}
                  />
                  {item.firmware_seen.length > 0 ? (
                    <Text
                      style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}
                    >
                      {`${words.firmwareSeenBefore}${item.firmware_seen
                        .map((seen) => seen.firmware)
                        .join(' · ')}`}
                    </Text>
                  ) : null}
                  {item.last_firmware === null ? (
                    <Text
                      style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}
                    >
                      {words.firmwareNone}
                    </Text>
                  ) : null}
                </Card>
              )}
              {/* The grey QUESTION, under the red impediment and never in red:
                  there is nothing broken here. `DESIGN.md`, #113. */}
              {askAboutTheService ? (
                <View
                  style={{
                    borderWidth: border.regular,
                    borderColor: colors.border,
                    borderRadius: radius.lg,
                    padding: space.md,
                    marginBottom: space.xl,
                  }}
                >
                  <Text style={[type.caption, { color: colors.mutedForeground }]}>
                    {words.serviceInRepairQuestion}
                  </Text>
                </View>
              ) : (
                <View style={{ marginBottom: space.md }} />
              )}
            </>
          ) : null}

          {/* ── The pack's health, for a battery ───────────────────────────── */}
          {battery ? (
            <>
              <SectionHeader n={numeral('battery')} label={words.batteryKicker} />
              {health === null ? (
                <Notice
                  tone="warn"
                  kicker={copy.common.problem}
                  title={words.batteryUnavailable}
                  actionLabel={words.retry}
                  onAction={() => void load()}
                />
              ) : (
                <BatteryBlock health={health} />
              )}
              <View style={{ marginBottom: space.md }} />
            </>
          ) : null}

          {/* ── The faults ────────────────────────────────────────────────── */}
          <SectionHeader n={numeral('repairs')} label={words.repairsKicker} />
          {!formOpen ? (
            <View style={{ marginBottom: space.md }}>
              <StudioButton
                label={words.newAction}
                onPress={() => {
                  setFormOpen(true);
                  setFormError(null);
                }}
              />
            </View>
          ) : null}

          {formOpen ? (
            <Card style={{ marginBottom: space.lg }}>
              <Kicker label={words.formKicker} />
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {words.formLead}
              </Text>

              {formError ? (
                <View style={{ marginTop: space.md }}>
                  <Notice tone="bad" kicker={copy.common.problem} title={formError} />
                </View>
              ) : null}

              <View style={{ marginTop: space.lg }}>
                <Kicker label={words.failureLabel} />
                <TextInput
                  value={draft.failure}
                  onChangeText={(value) => setDraft((old) => ({ ...old, failure: value }))}
                  // The label is the `Kicker` above, which a screen reader does
                  // not associate with the field: on this platform there is no
                  // `<label for>`, so every field carries its own name.
                  accessibilityLabel={words.failureLabel}
                  placeholder={words.failurePlaceholder}
                  placeholderTextColor={colors.mutedForeground}
                  multiline
                  numberOfLines={3}
                  style={[
                    type.body,
                    inputStyle,
                    { marginTop: space.sm, minHeight: 96, textAlignVertical: 'top' },
                  ]}
                />
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                >
                  {words.failureHint}
                </Text>
              </View>

              <View style={{ marginTop: space.lg }}>
                <Kicker label={words.faultNotesLabel} />
                <TextInput
                  value={draft.notes}
                  onChangeText={(value) => setDraft((old) => ({ ...old, notes: value }))}
                  accessibilityLabel={words.faultNotesLabel}
                  placeholderTextColor={colors.mutedForeground}
                  multiline
                  numberOfLines={2}
                  style={[
                    type.body,
                    inputStyle,
                    { marginTop: space.sm, minHeight: 72, textAlignVertical: 'top' },
                  ]}
                />
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                >
                  {words.faultNotesHint}
                </Text>
              </View>

              {/* Both of these are QUESTIONS and neither is an accusation, so
                  both are grey: the date this is filed under, and the two figures
                  this form deliberately does not touch. */}
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.lg }]}>
                {words.dateNote}
              </Text>
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
                {words.affectsSpecsNote}
              </Text>

              <View
                style={{
                  flexDirection: 'row',
                  gap: space.sm,
                  marginTop: space.lg,
                  flexWrap: 'wrap',
                }}
              >
                <StudioButton
                  label={saving ? words.submitting : words.submit}
                  busy={saving}
                  onPress={() => void report()}
                />
                {/* Rule (c): a «no» answer goes NOWHERE, so it does not compete.
                    Framed, it was a second box the same weight as the «Enviar»
                    beside it, which is a screen asking twice. */}
                <StudioButton
                  label={words.cancel}
                  variant="quiet"
                  disabled={saving}
                  onPress={() => {
                    setFormOpen(false);
                    setFormError(null);
                  }}
                />
              </View>
            </Card>
          ) : null}

          {closeError ? (
            <Notice tone="bad" kicker={copy.common.problem} title={closeError} />
          ) : null}

          {repairs.length === 0 ? (
            <EmptyState title={words.repairsEmpty} description={words.repairsEmptyBody} />
          ) : (
            <>
              <View style={{ marginBottom: space.md }}>
                <Kicker
                  label={`${repairs.length} ${
                    repairs.length === 1 ? words.countRepair : words.countRepairs
                  }`}
                />
              </View>
              {repairs.map((repair) => (
                <RepairCard
                  key={repair.id}
                  repair={repair}
                  confirming={confirming === repair.id}
                  closing={closing === repair.id}
                  onAsk={() => {
                    setConfirming(repair.id);
                    setCloseError(null);
                  }}
                  onCancel={() => setConfirming(null)}
                  onClose={() => void close(repair.id)}
                />
              ))}
            </>
          )}
        </>
      )}
    </Screen>
  );
}

/**
 * The pack, its figures and the TWO thresholds they are read against.
 *
 * The thresholds are printed beside their figure and are not written here: they
 * travel in the answer (`routes/battery_health.py`) precisely so the phone does not
 * carry a fourth copy of a number this product measured once over thirty-five real
 * records — and so the nightly warning and this screen cannot disagree about
 * whether a pack is in trouble.
 *
 * The two alerts are `warn` and never `bad`: a worn pack advises, and whether it is
 * retired is its owner's call. Nothing on this screen may read as permission or as
 * a prohibition.
 */
function BatteryBlock({ health }: { health: BatteryHealth }) {
  const { copy, locale } = useSession();
  const { colors, type } = useTheme();
  const words = copy.equipment;

  const nothingMeasured =
    health.cycles == null &&
    health.full_capacity_mah == null &&
    health.cell_deviation_last_v == null;

  if (nothingMeasured) {
    return <EmptyState title={words.batteryNoFigures} description={words.batteryNoFiguresBody} />;
  }

  return (
    <>
      {health.health_alert ? (
        <Notice
          tone="warn"
          kicker={words.healthAlertKicker}
          title={words.healthAlertTitle}
          description={words.healthAlertBody}
        />
      ) : null}
      {health.cell_deviation_alert ? (
        <Notice
          tone="warn"
          kicker={words.healthAlertKicker}
          title={words.deviationAlertTitle}
          description={words.deviationAlertBody}
        />
      ) : null}

      <Card>
        <Row label={words.flightsLabel} value={formatCount(health.flights, locale)} />
        <Row
          label={words.totalLabel}
          value={formatDuration(health.total_minutes, copy.common.minutesShort)}
        />
        {health.cycles != null ? (
          <Row label={words.cyclesLabel} value={formatCount(health.cycles, locale)} />
        ) : null}
        {health.full_capacity_mah != null ? (
          <Row
            label={words.capacityLabel}
            value={`${formatCount(health.full_capacity_mah, locale)}${
              health.designed_capacity_mah != null
                ? ` / ${formatCount(health.designed_capacity_mah, locale)}`
                : ''
            } ${words.mahUnit}`}
          />
        ) : null}
        {health.health_pct != null ? (
          <Row
            label={words.healthLabel}
            value={formatPercent(health.health_pct, locale)}
            trailing={
              <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                {`${words.thresholdBefore}${formatPercent(health.health_threshold_pct, locale)}`}
              </Text>
            }
          />
        ) : null}
        {health.cell_deviation_last_v != null ? (
          <Row
            label={words.deviationLastLabel}
            value={formatVolts(health.cell_deviation_last_v, locale, words.voltUnit)}
            trailing={
              <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                {`${words.thresholdBefore}${formatVolts(
                  health.cell_deviation_threshold_v,
                  locale,
                  words.voltUnit,
                )}`}
              </Text>
            }
          />
        ) : null}
        {health.cell_deviation_worst_v != null ? (
          <Row
            label={words.deviationWorstLabel}
            value={formatVolts(health.cell_deviation_worst_v, locale, words.voltUnit)}
          />
        ) : null}
        {health.cell_deviation_trend_v != null ? (
          <Row
            label={words.deviationTrendLabel}
            value={formatVolts(health.cell_deviation_trend_v, locale, words.voltUnit)}
          />
        ) : null}
        {health.max_temperature_c != null ? (
          <Row
            label={words.temperatureLabel}
            value={`${health.max_temperature_c} ${words.celsiusUnit}`}
            divider={false}
          />
        ) : null}
      </Card>
    </>
  );
}

/**
 * One fault, as a card.
 *
 * ## Closing is an ACT and it has its own button, and the confirmation is in the ROW
 *
 * `DESIGN.md`: a native `confirm()` is walked through with the Return key without
 * being read, so the question is drawn where the action was — and **«cancelar»
 * takes the place the first button was in**, because the second tap of somebody in
 * a hurry lands exactly where the first one did. Reopening is an EDIT and is not
 * offered here: breaking again is a new fault, and correcting a closure made by
 * mistake is done in the studio.
 */
function RepairCard({
  repair,
  confirming,
  closing,
  onAsk,
  onCancel,
  onClose,
}: {
  repair: Repair;
  confirming: boolean;
  closing: boolean;
  onAsk: () => void;
  onCancel: () => void;
  onClose: () => void;
}) {
  const { copy, locale } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.equipment;

  const who =
    repair.repaired_by === 'CREW'
      ? (repair.crew_member_name ?? words.repairedByCrew)
      : repair.repaired_by === 'WORKSHOP'
        ? (repair.workshop ?? words.repairedByWorkshop)
        : words.repairedByOperator;

  return (
    <Card style={{ marginBottom: space.sm }}>
      <Text style={[type.body, { color: colors.foreground, fontSize: 16 }]}>{repair.failure}</Text>

      <Text style={[type.monoSmall, { color: colors.mutedForeground, marginTop: space.xs }]}>
        {`${words.reportedBefore}${formatDate(repair.reported_on, locale)}`}
        {repair.closed_on
          ? ` · ${words.closedOnBefore}${formatDate(repair.closed_on, locale)}`
          : ''}
      </Text>

      {repair.work_done ? (
        <View style={{ marginTop: space.md }}>
          <Kicker label={words.workDoneLabel} />
          <Text style={[type.body, { color: colors.foreground, marginTop: space.xs }]}>
            {repair.work_done}
          </Text>
        </View>
      ) : null}

      {repair.parts.length > 0 ? (
        <View style={{ marginTop: space.md }}>
          <Kicker label={words.partsLabel} />
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
            {repair.parts.map((part) => part.part_equipment_name ?? part.description).join(' · ')}
          </Text>
        </View>
      ) : null}

      {repair.notes ? (
        <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.md }]}>
          {repair.notes}
        </Text>
      ) : null}

      <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.md, flexWrap: 'wrap' }}>
        <Chip label={repair.open ? words.openTag : words.closedTag} tone={repairTone(repair)} />
        <Chip label={`${words.whoLabel}: ${who}`} />
      </View>

      {repair.open ? (
        confirming ? (
          <View style={{ marginTop: space.md }}>
            {/* The question in GREY: nothing is broken by asking it. */}
            <Text style={[type.caption, { color: colors.mutedForeground }]}>
              {words.closeQuestion}
            </Text>
            <View style={{ flexDirection: 'row', gap: space.sm, marginTop: space.sm }}>
              {/* «Cancelar» FIRST, where «cerrar» was. */}
              <StudioButton label={words.closeCancel} variant="row" onPress={onCancel} />
              <StudioButton
                label={closing ? words.closing : words.closeConfirm}
                variant="row"
                busy={closing}
                onPress={onClose}
              />
            </View>
          </View>
        ) : (
          <View style={{ marginTop: space.md, alignSelf: 'flex-start' }}>
            <StudioButton label={words.closeAction} variant="row" onPress={onAsk} />
          </View>
        )
      ) : null}
    </Card>
  );
}
