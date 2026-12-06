// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useFocusEffect, useRouter } from 'expo-router';
import { Check } from 'lucide-react-native';
import { useCallback, useRef, useState } from 'react';
import { RefreshControl, Text, View } from 'react-native';
import {
  applySent,
  type ChecklistItem,
  groupBySection,
  type MergedItem,
  mergeQueue,
  progress,
  type Shoot,
  timeWindow,
  todayIso,
  todaysShoots,
} from '@/field/today';
import { formatDate } from '@/format';
import {
  enqueueTick,
  flushQueue,
  type PendingTick,
  readQueue,
  type SendOutcome,
} from '@/offline/queue';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { HereNow } from '@/today/HereNow';
import { NoticesBlock } from '@/today/NoticesBlock';
import { PapersBlock } from '@/today/PapersBlock';
import { PendingBlock } from '@/today/PendingBlock';
import { nextShoot, panelNumeral, shootPoint } from '@/today/panel';
import {
  Card,
  Chip,
  CONTENT_MAX_WIDTH,
  EmptyState,
  Notice,
  OfflineBanner,
  PageHeader,
  paneSplit,
  Screen,
  SectionHeader,
  StudioButton,
  StudioHeader,
  useLayout,
} from '@/ui';

/**
 * «HOY» — THE STUDIO'S PANEL, COMPOSED FOR A FIELD.
 *
 * ## What it mirrors, and what it deliberately reorders
 *
 * `apps/web/src/pages/studio/index.astro` — the screen somebody opens first in
 * the morning. On a computer that panel leads with the warnings and the deadlines
 * and puts the next shoot fourth; here the shoot of the day is FIRST, because the
 * person reading this is not deciding what to work on, they are standing next to a
 * van. Everything under it is arranged by what it has to be read AGAINST
 * (`DESIGN.md`, «una rejilla bento se compone por lo que se lee CONTRA qué»): the
 * weather over the shoot's own location, the warnings, the paperwork that writes
 * most of those warnings, and last the only block that is about this PHONE rather
 * than about the studio.
 *
 * ## The five blocks are `02`…`06` and the numerals DO NOT close up
 *
 * `PageHeader` is `01` — «lo lleva la cabecera cuando la cabecera tiene
 * antetítulo», the rule of #204 — and the five follow it, fixed, whatever any
 * reader answers. A panel is an index somebody refers to («mira el 04»), so a
 * numeral that moved because the API returned one checklist block fewer would stop
 * naming a section and start naming a position, which is the failure #204 and #100
 * both write down. That is also why the checklist's own blocks are painted with
 * UNNUMBERED headings: how many of them there are is the API's answer, so they
 * cannot be allowed to spend the panel's numerals. `field/today.ts::sectionNumeral`
 * survives for lane j, which reuses that module read-only.
 *
 * ## Every block reads on its OWN and fails on its own
 *
 * The four blocks under the checklist own their reads (`src/today/*`), and the
 * screen only hands them a `revision` — bumped on focus and on pull — plus a way
 * to report a TRANSPORT failure. So one dead route paints one `Notice bad` with a
 * retry beside it and the other four keep answering, which is the property this
 * screen exists for: a panel that blanks because the bell is down is a panel that
 * cannot be trusted on the morning it matters. `OfflineBanner` is raised ONCE, at
 * the top, when any reader saw a transport failure — the reason `/fly` writes down:
 * a 401 or a 500 is not «no tienes cobertura».
 */
export default function FieldScreen() {
  const { client, copy, locale, queueStorage, state } = useSession();
  const { colors, radius, space, type, touch, border } = useTheme();
  const layout = useLayout();
  const router = useRouter();

  const [diary, setDiary] = useState<Shoot[]>([]);
  const [shootId, setShootId] = useState<string | null>(null);
  const [items, setItems] = useState<ChecklistItem[] | null>(null);
  const [pending, setPending] = useState<PendingTick[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  /**
   * What every block hangs its read off, and the only thing they take from here.
   *
   * A counter and not a callback each block calls: the screen does not know how
   * many reads a block makes, and a `reload()` prop would put the order of five
   * independent reads in this file. Bumped on focus and on pull, which are the two
   * moments a phone's panel can be stale.
   */
  const [revision, setRevision] = useState(0);

  /**
   * Which blocks saw the wire die. Four stable callbacks and not one factory: a
   * `report('here')` built during the render would be a new function on every
   * render, so the block's effect would re-read for ever.
   */
  const [transport, setTransport] = useState<Record<string, boolean>>({});
  const flag = (key: string) => (failed: boolean) =>
    setTransport((current) => (current[key] === failed ? current : { ...current, [key]: failed }));
  const onHere = useCallback(flag('here'), []);
  const onNotices = useCallback(flag('notices'), []);
  const onPapers = useCallback(flag('papers'), []);
  const onPending = useCallback(flag('pending'), []);

  const today = todaysShoots(diary, todayIso());
  const shoot = today.find((each) => each.id === shootId) ?? today[0] ?? null;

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
    return report;
  }, [queueStorage, send]);

  /** The checklist of ONE shoot. Split out because the chooser re-reads it. */
  const loadChecklist = useCallback(
    async (id: string) => {
      try {
        const list = await client.GET('/v1/shoots/{shoot_id}/operational-checklist', {
          params: { path: { shoot_id: id } },
        });
        if (list.error || !list.data) {
          setError(copy.field.failed);
          return;
        }
        setItems(list.data);
        setError(null);
      } catch {
        // Same as everywhere in this app: a transport failure REJECTS out of
        // `openapi-fetch`. On this screen it is the ORDINARY case — the pilot is
        // in a field — so it is a band and never an uncaught rejection.
        setOffline(true);
      }
    },
    [client, copy],
  );

  const load = useCallback(async () => {
    setPending(await readQueue(queueStorage));
    let shoots: Shoot[] = [];
    try {
      const { data, error: failed } = await client.GET('/v1/shoots');
      if (failed || !data) {
        setError(copy.field.failed);
        setLoading(false);
        return;
      }
      shoots = data;
    } catch {
      setOffline(true);
      setLoading(false);
      return;
    }

    setDiary(shoots);
    setOffline(false);
    const chosen = todaysShoots(shoots, todayIso());
    // The one being shown survives a refresh: re-reading the diary must not
    // bounce somebody back to the first shoot of the morning while they are
    // half way down the second one's list.
    const keep = chosen.find((each) => each.id === shootId) ?? chosen[0] ?? null;
    setShootId(keep?.id ?? null);
    if (!keep) {
      setItems([]);
      setError(null);
      setLoading(false);
      return;
    }
    await loadChecklist(keep.id);
    setLoading(false);
    await drain();
  }, [client, copy, drain, loadChecklist, queueStorage, shootId]);

  /**
   * Read again on FOCUS, which is also the first read.
   *
   * A phone does not reload: this screen is left for the logbook and comes back
   * minutes later, and in between somebody in the studio may have added a list
   * to today's shoot. Without this the pilot would see the list of whenever the
   * app last cold-started, with nothing on screen saying so. The queue is
   * drained on the same beat, which is what makes walking back into coverage
   * enough to send what was ticked in the field.
   *
   * The loader goes through a REF and not through the effect's dependencies:
   * `load` closes over which shoot is being shown, so listing it would rebuild
   * the callback on every pick and re-run the whole read. The ref is stable and
   * always holds the latest.
   */
  const loader = useRef(load);
  loader.current = load;
  useFocusEffect(
    useCallback(() => {
      void loader.current();
      setRevision((current) => current + 1);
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

  async function choose(next: Shoot) {
    if (next.id === shoot?.id) return;
    setShootId(next.id);
    setItems(null);
    await loadChecklist(next.id);
  }

  const merged = shoot && items ? mergeQueue(items, pending, shoot.id) : [];
  const count = progress(merged);
  const blocks = groupBySection(merged);
  const unsent = pending.filter((tick) => tick.shootId === shoot?.id).length;
  const window = shoot ? timeWindow(shoot) : null;
  const next = nextShoot(diary, todayIso());
  const anyOffline = offline || Object.values(transport).some(Boolean);

  /**
   * TWO COLUMNS, and only where two columns fit.
   *
   * `paneSplit` measures what is left of the window after the rail and the
   * gutters, so an iPad in PORTRAIT and a phone on its side come out single —
   * they are regular by width class and they do not have the room. Where it does
   * split, the reading pane holds the shoot and its checklist and the flexible
   * one holds everything that is read against them.
   *
   * `wide` is asked for **only when splitting**: on a regular window that stays
   * one column, `Screen`'s own cap and gutters are exactly right and nothing on
   * this screen changes at all.
   */
  const panes = paneSplit(layout, space.lg, space.xl);

  /**
   * THE THREE PIECES THE TWO-PANE COMPOSITION MOVES, named so they can be
   * placed and never duplicated.
   *
   * They are the same JSX in both widths — a fragment adds no host node, so on
   * a compact window the rendered tree is exactly the one this screen has
   * always had, which is what its suite asserts by still passing untouched.
   */
  const columnHeader = (
    <>
      <PageHeader n="01" kicker={copy.today.kicker} title={copy.today.title} />

      <Text style={[type.caption, { color: colors.mutedForeground, marginBottom: space.xl }]}>
        {copy.today.lead}
      </Text>
    </>
  );

  const shootOfTheDay = (
    <>
      {/* // 02 · THE SHOOT OF THE DAY — unchanged from when this screen was only
        the checklist: the same identity, the same count in the studio's own
        words, the same queue chip and the same chooser. */}
      <View style={{ marginBottom: space.xl }}>
        <SectionHeader n={panelNumeral('shoot')} label={copy.today.shootLabel} />

        {error ? (
          <Notice
            tone="bad"
            kicker={copy.common.problem}
            title={error}
            actionLabel={copy.field.retryLoad}
            onAction={() => void load()}
          />
        ) : null}

        {loading && items === null && !error ? (
          <Text style={[type.caption, { color: colors.mutedForeground }]}>
            {copy.common.loading}
          </Text>
        ) : shoot ? (
          <>
            {/* The shoot's identity, as the studio writes it over its checklist:
              the project, where, and the date with the window it is flown in. */}
            <View style={{ marginBottom: space.lg }}>
              <Text style={[type.heading, { color: colors.foreground }]}>
                {shoot.project_title}
              </Text>
              <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
                {shoot.location_name}
              </Text>
              <Text style={[type.meta, { color: colors.mutedForeground, marginTop: space.sm }]}>
                {shoot.scheduled_date}
                {' · '}
                {window ?? copy.field.noTime}
              </Text>
              <View
                style={{
                  flexDirection: 'row',
                  alignItems: 'center',
                  gap: space.sm,
                  marginTop: space.md,
                  flexWrap: 'wrap',
                }}
              >
                <Text style={[type.monoSmall, { color: colors.foreground }]}>
                  {count.done}/{count.total}
                  {copy.field.progressMiddle}
                  {count.total - count.done}
                  {copy.field.progressAfter}
                </Text>
                {unsent > 0 ? (
                  <>
                    <Chip label={`${unsent} ${copy.field.queued}`} tone="warn" />
                    {/* The way to force a flush without leaving the screen. Pull
                      to refresh does it too, but a pilot who has just walked
                      back into coverage should not have to discover a gesture
                      to find out whether the work went. */}
                    <StudioButton
                      label={copy.field.retry}
                      variant="outline"
                      onPress={() => void drain()}
                    />
                  </>
                ) : null}
              </View>
            </View>

            {/* More than one unit out today. The first is the one shown, which is
              the one this screen used to show when there was no way to reach
              the second. */}
            {today.length > 1 ? (
              <View style={{ marginBottom: space.lg }}>
                <Text
                  style={[type.caption, { color: colors.mutedForeground, marginBottom: space.sm }]}
                >
                  {copy.field.chooseShoot}
                </Text>
                {today.map((each) => {
                  const chosen = each.id === shoot.id;
                  return (
                    <Card
                      key={each.id}
                      onPress={() => void choose(each)}
                      accessibilityLabel={each.project_title}
                      style={{
                        minHeight: touch,
                        justifyContent: 'center',
                        marginBottom: space.sm,
                        paddingVertical: space.md,
                        borderColor: chosen ? colors.foreground : colors.border,
                      }}
                    >
                      <View
                        style={{
                          flexDirection: 'row',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          gap: space.md,
                        }}
                      >
                        <View style={{ flexShrink: 1 }}>
                          <Text style={[type.body, { color: colors.foreground }]}>
                            {each.project_title}
                          </Text>
                          <Text style={[type.meta, { color: colors.mutedForeground }]}>
                            {timeWindow(each) ?? copy.field.noTime}
                          </Text>
                        </View>
                        {chosen ? <Chip label={copy.field.selectedShoot} tone="ok" /> : null}
                      </View>
                    </Card>
                  );
                })}
              </View>
            ) : null}

            {blocks.length === 0 ? (
              <EmptyState title={copy.field.noItems} description={copy.field.noItemsBody} />
            ) : null}

            {blocks.map((block) => (
              // Keyed by the block's FIRST line and not by its heading: two
              // consecutive runs can share a name (two lists copied onto the same
              // shoot), and an index would re-key every block when one is added.
              // UNNUMBERED: these are the API's blocks inside the panel's `02`,
              // and their count is not ours to spend the column's numerals on.
              <View key={block.items[0]?.id ?? block.section} style={{ marginBottom: space.lg }}>
                <SectionHeader label={block.section} />
                {block.items.map((item) => {
                  const done = item.state === 'DONE';
                  return (
                    <Card
                      key={item.id}
                      onPress={() => void toggle(item)}
                      // The STATE travels in the label because `Card` publishes
                      // `accessibilityRole="button"` and takes no state — so a
                      // screen reader would announce «botón, colocar las hélices»
                      // identically before and after the tick. Named here rather
                      // than left silent; the kit gap is written in the report.
                      accessibilityLabel={`${item.label} · ${done ? copy.field.done : copy.field.pending}`}
                      style={{
                        minHeight: touch,
                        marginBottom: space.sm,
                        paddingVertical: space.md,
                      }}
                    >
                      {/* The whole card is the target: 44 pt of minimum height and
                        the tick drawn inside it, rather than a 22 pt box a thumb
                        has to find. */}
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
                          {done ? (
                            <Check size={16} color={colors.background} strokeWidth={3} />
                          ) : null}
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
                            <Text
                              style={[type.metaXs, { color: colors.warn, marginTop: space.xs }]}
                            >
                              {copy.field.queued}
                            </Text>
                          ) : null}
                        </View>
                      </View>
                    </Card>
                  );
                })}
              </View>
            ))}
          </>
        ) : error ? // «No se ha podido leer» and «hoy no hay rodaje» are two
        // DIFFERENT answers and only one of them can be true: the first says we
        // do not know, the second asserts there is nothing. Printed together —
        // which is what a failed read did — the screen contradicts itself in the
        // one place a pilot is deciding whether to drive somewhere.
        null : (
          <>
            <EmptyState title={copy.field.noShootToday} />
            {/* Why an empty day is an ANSWER and not a failure: the diary decides,
              and «today» is the phone's own calendar (`today.ts`). Without this
              the screen reads as a product that could not find something. And
              the next entry in the diary is the only useful thing an empty day
              can add — with the way to the whole diary beside it. */}
            <View style={{ marginTop: space.lg }}>
              <Notice
                tone="info"
                kicker={copy.field.noShootTodayKicker}
                title={copy.field.noShootTodayBody}
              />
            </View>
            <View style={{ marginTop: space.lg }}>
              {next ? (
                <Text style={[type.body, { color: colors.foreground }]}>
                  {copy.today.nextShootBefore}
                  {formatDate(next.scheduled_date, locale)}
                  {' · '}
                  {next.project_title}
                </Text>
              ) : (
                <>
                  <Text style={[type.body, { color: colors.foreground }]}>
                    {copy.today.nextShootNone}
                  </Text>
                  <Text
                    style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}
                  >
                    {copy.today.nextShootNoneBody}
                  </Text>
                </>
              )}
              <StudioButton
                label={copy.today.openShoots}
                glyph="go"
                variant="outline"
                onPress={() => router.push('/(app)/studio/rodajes' as Href)}
                style={{ alignSelf: 'flex-start', marginTop: space.md }}
              />
            </View>
          </>
        )}
      </View>
    </>
  );

  const secondaryBlocks = (
    <>
      {/* // 03 · The weather over the point that is going to be flown, read
        AGAINST the shoot above: the block takes its location from it. */}
      {/* The point comes off the shoot's own row (`location_lat`/`location_lon`,
        contract 1.9.0) and no longer costs a read of its own. `null` — a location
        written down by name and never pinned — falls through to the phone's fix
        inside the block. */}
      <HereNow at={shootPoint(shoot)} revision={revision} onTransport={onHere} />

      {/* // 04 · What has happened while nobody was looking. */}
      <NoticesBlock revision={revision} onTransport={onNotices} />

      {/* // 05 · The paperwork most of those warnings come from. */}
      <PapersBlock revision={revision} onTransport={onPapers} />

      {/* // 06 · The only block about THIS PHONE, and last for that reason. */}
      <PendingBlock unsentTicks={unsent} revision={revision} onTransport={onPending} />
    </>
  );

  return (
    <Screen
      wide={panes.split}
      header={
        <>
          <StudioHeader studio={state.status === 'linked' ? state.studio : null} />
          <OfflineBanner label={copy.today.offlineBanner} visible={anyOffline} />
        </>
      }
      refreshControl={
        <RefreshControl
          refreshing={refreshing}
          tintColor={colors.mutedForeground}
          onRefresh={() => {
            setRefreshing(true);
            setRevision((current) => current + 1);
            void load().finally(() => setRefreshing(false));
          }}
        />
      }
    >
      {/* The title and its lead are prose, so they keep the reading measure even
          when the columns underneath do not — on a 1366 pt landscape iPad the
          window past the rail is 1102, and a paragraph that wide loses the eye
          on its way to the next line. */}
      {panes.split ? (
        <View style={{ width: '100%', maxWidth: CONTENT_MAX_WIDTH }}>{columnHeader}</View>
      ) : (
        columnHeader
      )}

      {panes.split ? (
        // The reading pane on the left and everything that is read AGAINST it on
        // the right. `flex-start` and not `stretch`: the two columns hold
        // different numbers of blocks, so stretching would make the shorter one
        // grow a card-shaped hole at the bottom.
        <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: panes.gap }}>
          <View style={{ width: panes.first }}>{shootOfTheDay}</View>
          {/* Capped at the reading measure of its own: this column is where the
              weather sentence and the paperwork's prose are. */}
          <View style={{ flex: 1, maxWidth: CONTENT_MAX_WIDTH }}>{secondaryBlocks}</View>
        </View>
      ) : (
        <>
          {shootOfTheDay}
          {secondaryBlocks}
        </>
      )}
    </Screen>
  );
}
