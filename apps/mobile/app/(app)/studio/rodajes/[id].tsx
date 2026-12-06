// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import { Check } from 'lucide-react-native';
import { useCallback, useRef, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import { refusalText } from '@/api/client';
import {
  applySent,
  type ChecklistItem,
  groupBySection,
  type MergedItem,
  mergeQueue,
  progress,
  timeWindow,
  todayIso,
} from '@/field/today';
import { formatPoint } from '@/fly/point';
import { formatDate } from '@/format';
import {
  enqueueTick,
  flushQueue,
  type PendingTick,
  readQueue,
  type SendOutcome,
} from '@/offline/queue';
import { useSession } from '@/session/SessionProvider';
import {
  type Briefing,
  briefingBlocks,
  citationMeta,
  daysBetween,
  equipmentName,
  numeral,
  permitSummary,
  pilotsWithoutCompetency,
  type Shoot,
  statusTone,
} from '@/shoots/model';
import { useTheme } from '@/theme/useTheme';
import { shootPoint } from '@/today/panel';
import {
  Card,
  Chip,
  Divider,
  EmptyState,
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
 * ONE SHOOT, in the shape of the studio's own sheet.
 *
 * ## What it mirrors, and the five panels it does NOT carry
 *
 * The register is `/studio/rodajes/[id]`. Its numerals run to thirteen because
 * five of them are PANELS that write — assign kit, add crew, change the operator,
 * move the shoot, delete it — and a closed panel still leaves its gap there. None
 * of the five is on the phone: each one re-derives the paperwork of a flight, and
 * that is a decision made with a keyboard and a calendar in front of you. So this
 * sheet has six blocks in reading order, which on a phone is the order somebody
 * needs them in: the operation (`02`), the kit (`03`), who flies (`04`), the
 * operational checklist (`05`) and the assistant (`06`).
 *
 * What it also does not carry is the map, the weather panel and Operaciones. The
 * first two are the shoot's LOCATION and the phone already has a whole screen for
 * a point («Volar aquí»); the third is where the permit engine is re-run, which is
 * a write. The quiet action of block `02` is the bridge, and it is honest about
 * what it can and cannot hand over — see `flyHereNote`.
 *
 * ## The checklist is the FIELD screen's machinery, on ANY shoot
 *
 * `@/field/today` and `@/offline/queue` are reused whole: the grouping into blocks
 * in the order the API returned them, the queue laid over the list, the absolute
 * state that makes a replay safe. **The queue already keys by `shootId:itemId`**
 * (`tickKey`), so ticking a line of NEXT week's shoot from here and a line of
 * today's shoot from «Hoy» cannot collide, and neither screen can drain the
 * other's intents into the wrong shoot. That was checked in `queue.ts` before this
 * screen was written, not assumed.
 *
 * What is NOT reused is the rendering, and that is deliberate rather than lazy:
 * `app/(app)/field.tsx` paints its own cards inline, so there is nothing to import
 * — extracting them would mean editing that screen while another lane owns it. The
 * duplication is written down here so the next person joins the two instead of
 * discovering them.
 */
export default function ShootScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { client, copy, locale, queueStorage, state } = useSession();
  const { colors, space, type } = useTheme();
  const router = useRouter();
  const words = copy.shoots;

  const [shoot, setShoot] = useState<Shoot | null>(null);
  const [items, setItems] = useState<ChecklistItem[] | null>(null);
  const [pending, setPending] = useState<PendingTick[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const [briefing, setBriefing] = useState<Briefing | null>(null);
  const [briefingError, setBriefingError] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);

  /** One tick, sent. Every outcome the queue knows how to act on, and no throw. */
  const send = useCallback(
    async (tick: PendingTick): Promise<SendOutcome> => {
      try {
        const { error: failed, response } = await client.PATCH(
          '/v1/shoots/{shoot_id}/operational-checklist/items/{item_id}',
          {
            params: {
              path: { shoot_id: tick.shootId, item_id: tick.itemId },
              query: { state: tick.state },
            },
          },
        );
        return failed ? { ok: false, status: response?.status ?? null } : { ok: true };
      } catch {
        // A fetch that throws is the aerial: no status, and the queue reads that
        // as «stop, keep everything».
        return { ok: false, status: null };
      }
    },
    [client],
  );

  const drain = useCallback(async () => {
    const report = await flushQueue(queueStorage, send);
    setPending(report.remaining);
    // What was sent stops being an overlay and becomes the list, so the counter
    // does not go backwards the moment the queue empties.
    setItems((current) => (current ? applySent(current, report.sent) : current));
    // The band is for a TRANSPORT failure and nothing else: `stoppedAt === null`
    // is «fetch never answered». A 401 or a 500 leaves work in the queue too and
    // is not «no tienes cobertura», so it must not raise this band.
    setOffline(report.stoppedAt === null && report.remaining.length > 0);
  }, [queueStorage, send]);

  const load = useCallback(async () => {
    if (!id) return;
    setPending(await readQueue(queueStorage));
    // `allSettled` and not `all`: a transport failure REJECTS out of
    // `openapi-fetch`, so `all` would throw out of this callback and leave a red
    // screen where a sentence belongs. And the checklist failing on its own
    // cannot take down a sheet whose shoot did arrive.
    const [sheet, list] = await Promise.allSettled([
      client.GET('/v1/shoots/{shoot_id}', { params: { path: { shoot_id: id } } }),
      client.GET('/v1/shoots/{shoot_id}/operational-checklist', {
        params: { path: { shoot_id: id } },
      }),
    ]);

    if (sheet.status === 'rejected') {
      // `setShoot` is deliberately not touched: somebody who opened a shoot in a
      // field keeps being able to read it when the aerial drops.
      setOffline(true);
      return;
    }
    if (sheet.value.error || !sheet.value.data) {
      setOffline(false);
      setError(
        sheet.value.response?.status === 404
          ? words.notFound
          : refusalText(sheet.value.error, words.failed),
      );
      return;
    }
    setOffline(false);
    setError(null);
    setShoot(sheet.value.data);

    if (list.status === 'fulfilled' && list.value.data) setItems(list.value.data);
    await drain();
  }, [client, drain, id, queueStorage, words]);

  /**
   * Read again on FOCUS, and the loader goes through a REF.
   *
   * `load` closes over nothing that changes per tick, but `drain` does, so listing
   * it in the effect's dependencies would re-read the whole sheet on every tap.
   * The ref is stable and always holds the latest — the same shape `field.tsx`
   * uses, and for the same reason.
   */
  const loader = useRef(load);
  loader.current = load;
  useFocusEffect(
    useCallback(() => {
      void loader.current();
    }, []),
  );

  async function toggle(item: MergedItem) {
    if (!shoot) return;
    const next: PendingTick = {
      shootId: shoot.id,
      itemId: item.id,
      // An ABSOLUTE state and not a toggle — the reason is in `queue.ts`, and it
      // is what makes replaying the queue safe.
      state: item.state === 'DONE' ? 'TODO' : 'DONE',
      at: new Date().toISOString(),
    };
    setPending(await enqueueTick(queueStorage, next));
    await drain();
  }

  async function ask() {
    if (!shoot) return;
    setAsking(true);
    setBriefingError(null);
    try {
      const answer = await client.POST('/v1/agent/shoot/{shoot_id}/briefing', {
        params: { path: { shoot_id: shoot.id } },
        body: {},
      });
      if (answer.error || !answer.data) {
        // The API answers RFC 7807 with its own sentence — the monthly cap, the
        // plan gate — already written for a reader. It is SHOWN and not re-worded:
        // a screen that rewrites a server's refusal is a second authority on what
        // happened, and here the server is the one that knows the figure.
        setBriefingError(refusalText(answer.error, words.assistant.failed));
        return;
      }
      setBriefing(answer.data);
    } catch {
      setBriefingError(words.assistant.unexpected);
    } finally {
      setAsking(false);
    }
  }

  const studio = state.status === 'linked' ? state.studio : null;

  if (error && !shoot) {
    return (
      <Screen header={<StudioHeader studio={studio} />}>
        <PageHeader n="01" kicker={words.kicker} title={words.title} />
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      </Screen>
    );
  }
  if (!shoot) return <Loading label={copy.common.loading} />;

  const today = todayIso();
  const window = timeWindow(shoot);
  const permits = permitSummary(shoot, today);
  const point = shootPoint(shoot);
  const days = daysBetween(today, shoot.scheduled_date);
  const merged = items ? mergeQueue(items, pending, shoot.id) : [];
  const count = progress(merged);
  const blocks = groupBySection(merged);
  const unsent = pending.filter((tick) => tick.shootId === shoot.id).length;
  const missingCompetency = pilotsWithoutCompetency(shoot.crew);

  return (
    <Screen
      header={
        <>
          <StudioHeader studio={studio} />
          <OfflineBanner label={words.offlineBanner} visible={offline} />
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
        kicker={`${shoot.project_title} · ${shoot.location_name}`}
        title={formatDate(shoot.scheduled_date, locale)}
        action={
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <Chip label={words.statuses[shoot.status]} tone={statusTone()} />
            <Chip label={permitChip(permits, words)} tone={permits.tone} />
            {shoot.is_night ? <Chip label={words.night} tone="neutral" /> : null}
          </View>
        }
      />
      <Text style={[type.metaXs, { color: colors.mutedForeground, marginBottom: space.lg }]}>
        {days === 0
          ? words.daysToday
          : days > 0
            ? `${words.daysToBefore}${days}${words.daysToAfter}`
            : words.daysAgoTemplate.replace('{n}', String(Math.abs(days)))}
      </Text>

      {/* «Rodando» (#341): the command post of the day. Outline and not filled —
          the sheet's own filled action stays the only one of its block — and the
          sentence under it says what opens, because the word alone does not. */}
      <View style={{ gap: space.xs, marginBottom: space.xl }}>
        <StudioButton
          label={copy.live.openFromSheet}
          variant="outline"
          glyph="go"
          onPress={() => router.push(`/studio/rodajes/${shoot.id}/rodando` as Href)}
        />
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {copy.live.openFromSheetHint}
        </Text>
      </View>

      {error ? (
        <Notice
          tone="bad"
          kicker={copy.common.problem}
          title={error}
          actionLabel={words.retry}
          onAction={() => void load()}
        />
      ) : null}

      {/* 02 · The operation, as the sheet's own rows. */}
      <View style={{ marginBottom: space.xl }}>
        <SectionHeader n={numeral(2)} label={words.operation.kicker} />
        <Row label={words.operation.date} value={formatDate(shoot.scheduled_date, locale)} />
        <Row label={words.operation.window} value={window ?? words.noTime} />
        <Row label={words.operation.location} value={shoot.location_name} mono={false} />
        {/* Drawn only when there IS one. `null` is ordinary — a location written
            down by name and never pinned — and the row is dropped rather than
            printed at `0, 0`, which is a real place in the Gulf of Guinea. Five
            decimals with a DOT in both languages: this is a code somebody
            transcribes into ENAIRE, not a quantity they read. */}
        {point ? (
          <Row label={words.operation.coordinate} value={formatPoint(point.lat, point.lon)} />
        ) : null}
        {shoot.max_height_m != null ? (
          <Row
            label={words.operation.maxHeight}
            value={`${shoot.max_height_m} ${copy.common.metresShort}`}
          />
        ) : null}
        {shoot.operation_type ? (
          <Row label={words.operation.operationType} value={shoot.operation_type} />
        ) : null}
        <Row
          label={words.operation.operator}
          value={shoot.operator_name ?? words.operation.ownOperator}
          mono={false}
        />
        {shoot.notes ? (
          <Row label={words.operation.notes} value={shoot.notes} mono={false} />
        ) : null}
        <View style={{ marginTop: space.md }}>
          {/* The bridge to «Volar aquí», and since contract 1.9.0 it can keep the
              promise it makes. `/fly` has read `?lat&lon` since wave 68 and this
              screen now HAS the pair (`location_lat`/`location_lon` on the
              shoot's own row), so where the location is pinned the point
              travels and the note says so. Where it is not — ordinary, a place
              written down by name — the bare route stays and the old note keeps
              applying word for word: it opens for where the PHONE is, and says
              where the point is one tap away. Two sentences because they are two
              promises and one of them would be false in the other case. */}
          <StudioButton
            label={words.operation.flyHere}
            variant="outline"
            glyph="go"
            onPress={() =>
              router.push(
                (point
                  ? `/(app)/fly?lat=${point.lat}&lon=${point.lon}`
                  : '/(app)/fly') as unknown as Href,
              )
            }
          />
          <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
            {point ? words.operation.flyHerePointNote : words.operation.flyHereNote}
          </Text>
        </View>
      </View>

      {/* 03 · The kit that is going out, and what should not. */}
      <View style={{ marginBottom: space.xl }}>
        <SectionHeader n={numeral(3)} label={words.gear.kicker} />
        {shoot.equipment_warnings.length > 0 ? (
          <Notice
            tone="warn"
            kicker={words.gear.warningsLabel}
            title={shoot.equipment_warnings.join(' · ')}
            description={words.gear.warningsAfter}
          />
        ) : null}
        {shoot.equipment.length === 0 ? (
          <EmptyState title={words.gear.empty} />
        ) : (
          <>
            {shoot.equipment.map((item) => (
              <Row
                key={item.id}
                label={equipmentName(item)}
                value={item.weight_g != null ? `${item.weight_g} g` : '—'}
                stacked={false}
              />
            ))}
            <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.sm }]}>
              {words.gear.weightNote}
            </Text>
          </>
        )}
      </View>

      {/* 04 · Who flies. */}
      <View style={{ marginBottom: space.xl }}>
        <SectionHeader n={numeral(4)} label={words.crew.kicker} />
        {shoot.crew.length === 0 ? (
          <EmptyState title={words.crew.empty} />
        ) : (
          shoot.crew.map((member) => (
            <Card key={member.id} style={{ marginBottom: space.sm }}>
              <View
                style={{
                  flexDirection: 'row',
                  alignItems: 'baseline',
                  justifyContent: 'space-between',
                  gap: space.md,
                }}
              >
                <Text style={[type.body, { color: colors.foreground, flexShrink: 1 }]}>
                  {member.name}
                </Text>
                {member.signs ? <Chip label={words.crew.signs} tone="ok" /> : null}
              </View>
              <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.xs }]}>
                {member.role === 'PILOT' ? words.crew.rolePilot : words.crew.roleObserver}
                {member.doc_number ? ` · ${member.doc_number}` : ''}
              </Text>
              {/* Said here and not only on the flight manual: the gap is fixed on
                  that person's record, and whoever is reading the shoot is the one
                  who can ask for it now. */}
              {member.role === 'PILOT' && !member.competency_cert ? (
                <Text style={[type.caption, { color: colors.destructive, marginTop: space.xs }]}>
                  {words.crew.noCompetency}
                </Text>
              ) : null}
            </Card>
          ))
        )}
        {missingCompetency.length > 0 ? (
          <Text style={[type.metaXs, { color: colors.mutedForeground, marginTop: space.xs }]}>
            {missingCompetency.map((member) => member.name).join(' · ')}
          </Text>
        ) : null}
      </View>

      {/* 05 · The operational checklist of THIS shoot, tickable with no signal. */}
      <View style={{ marginBottom: space.xl }}>
        <SectionHeader n={numeral(5)} label={words.checklist.kicker} />
        {merged.length > 0 ? (
          <View
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              gap: space.sm,
              marginBottom: space.md,
              flexWrap: 'wrap',
            }}
          >
            <Text style={[type.monoSmall, { color: colors.foreground }]}>
              {count.done}/{count.total}
              {words.checklist.progressMiddle}
              {count.total - count.done}
              {words.checklist.progressAfter}
            </Text>
            {unsent > 0 ? (
              <>
                <Chip label={`${unsent} ${words.checklist.queued}`} tone="warn" />
                {/* The way to force a flush without leaving the screen. Pull to
                    refresh does it too, but somebody who has just walked back
                    into coverage should not have to discover a gesture to find
                    out whether the work went. */}
                <StudioButton
                  label={words.checklist.retry}
                  variant="outline"
                  onPress={() => void drain()}
                />
              </>
            ) : null}
          </View>
        ) : null}

        {blocks.length === 0 ? (
          <EmptyState title={words.checklist.empty} description={words.checklist.emptyBody} />
        ) : (
          blocks.map((block) => (
            // Keyed by the block's FIRST line and not by its heading: two
            // consecutive runs can share a name (two lists copied onto the same
            // shoot), and an index would re-key every block when one is added.
            <View key={block.items[0]?.id ?? block.section} style={{ marginBottom: space.lg }}>
              <Text style={[type.meta, { color: colors.mutedForeground, marginBottom: space.sm }]}>
                {block.section}
              </Text>
              {block.items.map((item) => (
                <ChecklistLine key={item.id} item={item} onPress={() => void toggle(item)} />
              ))}
            </View>
          ))
        )}
      </View>

      {/* 06 · The assistant, LAST: it explains, it does not decide. */}
      <View style={{ marginBottom: space.xl }}>
        <SectionHeader n={numeral(6)} label={words.assistant.kicker} />
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {words.assistant.leadBefore}
          <Text style={{ color: colors.foreground }}>{words.assistant.leadStrong}</Text>
          {words.assistant.leadAfter}
        </Text>
        <View style={{ marginTop: space.md }}>
          {/* The shoot detail's own verb, and its only one: everything else on
              this screen either READS or goes somewhere else (and what goes
              somewhere else is framed with its glyph, rule (b)). Asking for the
              flight's requirements is the thing that happens HERE, so it is the
              fill. */}
          <StudioButton
            label={asking ? words.assistant.generating : words.assistant.cta}
            busy={asking}
            onPress={() => void ask()}
          />
        </View>
        {briefingError ? (
          <View style={{ marginTop: space.md }}>
            <Notice tone="bad" kicker={copy.common.problem} title={briefingError} />
          </View>
        ) : null}
        {briefing ? <BriefingCard briefing={briefing} /> : null}
      </View>
    </Screen>
  );
}

/**
 * One line of the checklist. The whole card is the target — 44 pt of minimum
 * height with the tick drawn inside it, rather than a 22 pt box a thumb has to
 * find.
 */
function ChecklistLine({ item, onPress }: { item: MergedItem; onPress: () => void }) {
  const { copy } = useSession();
  const { colors, radius, space, type, touch, border } = useTheme();
  const words = copy.shoots.checklist;
  const done = item.state === 'DONE';

  return (
    <Card
      onPress={onPress}
      // The STATE travels in the label because `Card` publishes
      // `accessibilityRole="button"` and takes no state — so a screen reader
      // would announce «botón, colocar las hélices» identically before and after
      // the tick. Named here rather than left silent; the kit gap is in the report.
      accessibilityLabel={`${item.label} · ${done ? words.done : words.pending}`}
      style={{ minHeight: touch, marginBottom: space.sm, paddingVertical: space.md }}
    >
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.md }}>
        <View
          style={{
            width: 24,
            height: 24,
            alignItems: 'center',
            justifyContent: 'center',
            borderWidth: border.regular,
            borderColor: done ? colors.ok : colors.border,
            backgroundColor: done ? colors.ok : 'transparent',
            borderRadius: radius.sm,
          }}
        >
          {done ? <Check size={16} color={colors.background} strokeWidth={3} /> : null}
        </View>
        <View style={{ flexShrink: 1 }}>
          <Text
            style={[
              type.body,
              {
                color: done ? colors.mutedForeground : colors.foreground,
                textDecorationLine: done ? 'line-through' : 'none',
              },
            ]}
          >
            {item.label}
          </Text>
          {item.queued ? (
            <Text style={[type.metaXs, { color: colors.warn, marginTop: space.xs }]}>
              {words.queued}
            </Text>
          ) : null}
        </View>
      </View>
    </Card>
  );
}

/**
 * The briefing, rendered as text blocks. No markdown library — see
 * `briefingBlocks` for why the emphasis markers are removed and nothing is added.
 *
 * The DISCLAIMER is printed verbatim from the answer and never from the catalogue:
 * it is the API's own standing sentence, and safety copy travels verbatim when a
 * section moves (`DESIGN.md`). The citation markers the model wrote —`[5]`— stay
 * as they are, because they point at the «Fuentes» block underneath.
 */
function BriefingCard({ briefing }: { briefing: Briefing }) {
  const { copy } = useSession();
  const { colors, space, type } = useTheme();
  const words = copy.shoots.assistant;
  const blocks = briefingBlocks(briefing.answer);

  return (
    <Card style={{ marginTop: space.md }}>
      {briefing.backend === 'stub' ? (
        <Text style={[type.meta, { color: colors.mutedForeground, marginBottom: space.sm }]}>
          {words.preliminary}
        </Text>
      ) : null}
      {blocks.map((block) => (
        <View
          // The key is the BLOCK's own id, minted in `briefingBlocks` — see there
          // for why position plus text is legitimate here and why the renderer
          // never touches an array index.
          key={block.id}
          style={{
            flexDirection: 'row',
            gap: space.sm,
            marginTop: block === blocks[0] ? 0 : space.md,
          }}
        >
          {block.kind === 'bullet' ? (
            <Text style={[type.body, { color: colors.mutedForeground }]}>·</Text>
          ) : null}
          <Text style={[type.body, { color: colors.foreground, flexShrink: 1 }]}>{block.text}</Text>
        </View>
      ))}

      {briefing.citations.length > 0 ? (
        <>
          <Divider />
          <Text style={[type.meta, { color: colors.mutedForeground }]}>{words.sources}</Text>
          {briefing.citations.map((citation) => (
            <View key={citation.n} style={{ marginTop: space.sm }}>
              <Text style={[type.monoSmall, { color: colors.foreground }]}>
                [{citation.n}] {citation.title}
              </Text>
              {citationMeta(citation) ? (
                <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
                  {citationMeta(citation)}
                </Text>
              ) : null}
            </View>
          ))}
        </>
      ) : null}

      <Divider />
      <Text style={[type.monoSmall, { color: colors.mutedForeground }]}>{briefing.disclaimer}</Text>
    </Card>
  );
}

function permitChip(
  summary: ReturnType<typeof permitSummary>,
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
