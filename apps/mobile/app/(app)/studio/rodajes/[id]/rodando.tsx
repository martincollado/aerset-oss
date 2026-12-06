// SPDX-License-Identifier: AGPL-3.0-or-later
import { type Href, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { KeyboardAvoidingView, Modal, Platform, ScrollView, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import {
  indicatorState,
  kitLinesOf,
  minutesToBrief,
  sessionClock,
  sharedAnswerOf,
  sizeShort,
  voiceSource,
} from '@/live/core';
import { KitScanner } from '@/live/KitScanner';
import { LiveMap } from '@/live/LiveMap';
import { alertedAircraft, currentPhase, type LivePhase } from '@/live/model';
import { PreflightVideoCard } from '@/live/PreflightVideoCard';
import {
  AlertCard,
  AnswerPanel,
  type AnswerShare,
  AskButton,
  Band,
  ChecklistBlock,
  ConnectionLine,
  DataTile,
  FrequencyTile,
  LightTile,
  TileGrid,
  VoiceLine,
  VoiceSettingsPanel,
  voiceLine,
  WindTile,
} from '@/live/parts';
import type { PreflightVideo } from '@/live/preflight-video';
import { StatusTowerTabs, TowerButton, TowerPanel } from '@/live/TowerPanel';
import { clock, type RodandoFixture, useRodando } from '@/live/useRodando';
import { useBack } from '@/nav/back';
import { useSession } from '@/session/SessionProvider';
import { useTheme } from '@/theme/useTheme';
import { Chip, Loading, PageHeader, Screen, StudioButton, useFormFactor } from '@/ui';
import { dismissOnBareTouch, useKeyboardShown } from '@/ui/keyboard';

/**
 * «Rodando» (#341): the command post of the day of the shoot, on the phone and the
 * tablet. Same behaviour as the web (`src/live/useRodando.ts` over
 * `packages/live-core`), two EXPERIENCES chosen by the window and never by the
 * device model (`useFormFactor`, short side ≥ 600 pt):
 *
 * - **tablet, landscape** — the command post: the 2D map on the left with the voice
 *   bar under it, and the status column on the right, which FITS without scrolling
 *   (alert, the four tiles as a complete 2×2 grid, the checklist of the phase);
 * - **tablet, portrait** — the map on top, the voice bar, and the same blocks below;
 * - **phone** — one column: map, alert, the four tiles, the checklist, and the
 *   action bar pinned at the bottom with «Preguntar» across its whole width.
 *
 * Nothing 3D on either: the owner's rule is that 3D lives on the desktop web only.
 *
 * The TOWER (#372, `src/live/TowerPanel.tsx`) — the crew's calls, chat and voice
 * notes — is a «Torre» button with its unread count in the phone's action bar that
 * opens a full-screen sheet, and a «Estado | Torre» tab in a tablet's status column.
 * The alert card stays above the tab either way: a traffic alert must not hide
 * behind the chat, and a crew call shows BIG there whichever tab is open.
 * Without the switch (`Me.live_mode`) the screen explains what this is and that it
 * is in trials, and offers Support.
 */
export default function RodandoScreen() {
  const params = useLocalSearchParams<{ id: string; fixture?: string; escaneo?: string }>();
  const id = params.id;
  const { client, copy, locale, account } = useSession();
  const words = copy.live;
  const router = useRouter();
  const back = useBack();
  const form = useFormFactor();
  const { colors, space, type, border } = useTheme();

  const fixture = useMemo<RodandoFixture | null>(() => {
    // The URL wins; `EXPO_PUBLIC_DEV_RODANDO_FIXTURE` is the same switch from Metro's
    // environment, for a simulator that cannot be handed a deep link.
    const name = params.fixture ?? process.env.EXPO_PUBLIC_DEV_RODANDO_FIXTURE;
    if (!__DEV__ || !name) return null;
    // Development only: `__DEV__` is folded to `false` in a release build and Metro
    // drops this `require` (and the sample JSON) before it collects dependencies.
    return require('@/live/fixture').liveFixture(name);
  }, [params.fixture]);
  // The site video's frozen states (`?fixture=video-analyzing|video-reading|video-failed`),
  // development only for the same reason as the line above.
  const videoFixture = useMemo<PreflightVideo[] | null>(() => {
    const name = params.fixture ?? process.env.EXPO_PUBLIC_DEV_RODANDO_FIXTURE;
    if (!__DEV__ || !name) return null;
    return require('@/live/fixture').videoFixture(name);
  }, [params.fixture]);

  const [shoot, setShoot] = useState<{ title: string; place: string } | null>(null);
  useEffect(() => {
    if (fixture) {
      setShoot({ title: 'Campaña de verano', place: 'Magdalena · Santander' });
      return;
    }
    if (!id) return;
    client
      .GET('/v1/shoots/{shoot_id}', { params: { path: { shoot_id: id } } })
      .then((r) => {
        if (r.data) setShoot({ title: r.data.project_title, place: r.data.location_name });
      })
      .catch(() => undefined);
  }, [client, fixture, id]);

  const r = useRodando({
    client,
    shootId: id ?? '',
    locale,
    // `null` (the account not read yet, or no line) is not «off»: the API decides.
    enabled: account?.live_mode !== false,
    device: form.isTablet ? 'tablet' : 'phone',
    fixture,
    words: {
      startFailed: words.startFailed,
      endFailed: words.endFailed,
      markQueued: words.checklist.markQueued,
      markFailed: words.checklist.markFailed,
      offlineTitle: (at) => `${words.offlineTitle.replace('{clock}', at)} ${words.offlineBody}`,
    },
  });
  const [askEnd, setAskEnd] = useState(false);
  // «Escanear equipo» (#371): `?escaneo=1` opens it in a fixture, for screenshots.
  const [scanOpen, setScanOpen] = useState(Boolean(fixture && params.escaneo));
  const [voiceSettings, setVoiceSettings] = useState(false);
  const [voiceNote, setVoiceNote] = useState<string | null>(null);
  const [towerOpen, setTowerOpen] = useState(false);
  const keyboardShown = useKeyboardShown();
  const [statusTab, setStatusTab] = useState<'status' | 'tower'>('status');
  /** The share the asker just pressed (migration 0160): which answer, in flight, why not. */
  const [shareTry, setShareTry] = useState<{
    id: string;
    sending: boolean;
    problem: string | null;
  } | null>(null);

  // What the person is LOOKING at is read: the sheet on a phone, the tab on a tablet.
  const towerVisible = form.isTablet ? statusTab === 'tower' : towerOpen;
  const markTowerSeen = r.tower.markSeen;
  const towerCount = r.tower.messages.length;
  useEffect(() => {
    if (towerVisible && towerCount >= 0) markTowerSeen();
  }, [towerVisible, towerCount, markTowerSeen]);

  const goBack = () => (back ? back.go() : router.back());

  if (!r.ready) return <Loading label={copy.common.loading} />;

  if (r.notEnabled) {
    return (
      <Screen>
        <View style={{ marginBottom: space.lg }}>
          <StudioButton label={words.back} glyph="back" variant="quiet" onPress={goBack} />
        </View>
        <PageHeader n="01" kicker={words.notEnabled.kicker} title={words.notEnabled.title} />
        <Text style={[type.body, { color: colors.foreground, marginBottom: space.xl }]}>
          {words.notEnabled.body}
        </Text>
        <StudioButton
          label={words.notEnabled.support}
          glyph="go"
          variant="outline"
          onPress={() => router.push('/studio/soporte' as Href)}
        />
      </Screen>
    );
  }

  const live = r.live;
  const located = live?.lat != null && live?.lon != null;
  const sinceLive = Math.max(0, Math.round((r.now - r.liveAt) / 1000));
  const trafficAge = r.traffic ? Math.round((r.now - r.trafficAt) / 1000) : null;
  const trafficAlert = r.present.find((a) => a.type === 'traffic') ?? null;
  const alerted = alertedAircraft(r.traffic, trafficAlert);
  const phase: LivePhase = currentPhase(r.checklist, r.running, r.phase);
  const indicator = indicatorState({ voice: r.voice, muted: r.muted, briefing: r.brief !== null });
  // WHO speaks, always, and why the system voice when it is (the coordinator's rule).
  const source = voiceSource({
    status: r.voiceStatus ? { ...r.voiceStatus, reason: r.voiceStatus.reason ?? null } : null,
    online: r.online,
    premiumFailed: r.premiumFailed,
    statusFailed: r.voiceStatusFailed,
  });
  const nextIn =
    r.flyingSince !== null ? minutesToBrief(r.flyingSince, r.now, r.reportEvery) : null;
  const line = voiceLine(indicator, words, nextIn, r.reportEvery, source);
  const voiceLineView = (
    <VoiceLine
      title={line.title}
      detail={line.detail}
      source={line.source}
      on={indicator !== 'muted'}
      label={words.voice.settingsOpen}
      onPress={() => {
        setVoiceNote(null);
        setVoiceSettings((open) => !open);
      }}
    />
  );
  const voiceSettingsView = voiceSettings ? (
    <VoiceSettingsPanel
      gender={r.voiceStatus?.preferences.voice_gender === 'f' ? 'f' : 'm'}
      words={words}
      note={voiceNote}
      onPick={(gender) => {
        void r.saveGender(gender).then((ok) => {
          setVoiceNote(ok ? words.voice.saved : words.voice.saveFailed);
        });
      }}
      onTest={r.testVoice}
      onClose={() => setVoiceSettings(false)}
    />
  ) : null;
  // No aircraft seen: SAID, never silent, never «no hay tráfico» (#223). The radius is
  // the API's (`radius_km`), so this line and the map's outer ring agree.
  const trafficNone =
    r.online && r.traffic?.available && r.traffic.aircraft.length === 0 ? (
      <Text
        testID="traffic-none"
        style={[
          type.caption,
          {
            color: colors.foreground,
            borderLeftWidth: 4,
            borderLeftColor: colors.info,
            paddingLeft: space.sm,
          },
        ]}
      >
        {words.map.noneVisible.replace('{km}', String(r.traffic.radius_km))}
      </Text>
    ) : null;
  // The session's time on the SERVER's clock (#369), kept counting offline.
  const clockNow = r.session?.started_at ? sessionClock(r.session.started_at, r.now, r.skewMs) : '';

  // ---- the pieces, composed differently per experience -----------------------------
  // BIG, mono and tabular (#369): read at arm's length in full sun; nothing moves
  // but the seconds. Only while a session is open.
  const chip = r.running ? (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
      <Chip label={words.chipRunning} tone="neutral" />
      <Text
        testID="live-session-clock"
        accessibilityRole="timer"
        accessibilityLabel={`${words.sessionElapsed}: ${clockNow}`}
        style={{
          fontFamily: type.meta.fontFamily,
          fontSize: 28,
          lineHeight: 32,
          fontWeight: '600',
          fontVariant: ['tabular-nums'],
          color: colors.foreground,
        }}
      >
        {clockNow}
      </Text>
    </View>
  ) : (
    <Chip label={r.ended ? words.chipEnded : words.chipNotStarted} tone="neutral" />
  );

  const bands = (
    <>
      {!r.online ? (
        <Band
          title={words.offlineBand.replace('{clock}', clock(r.lastOkAt))}
          body={words.offlineBody}
        />
      ) : null}
      {r.backFromBackground !== null ? (
        <Band
          tone="warn"
          title={words.backgroundBand.replace(
            '{minutes}',
            String(Math.max(1, Math.round(r.backFromBackground / 60000))),
          )}
          action={
            <StudioButton label={words.backgroundOk} variant="outline" onPress={r.ackBackground} />
          }
        />
      ) : null}
      {r.notice ? <Band tone="warn" title={r.notice} /> : null}
      {askEnd ? (
        <Band
          title={words.endQuestion}
          action={
            <TileGrid columns={2}>
              <StudioButton
                label={words.endCancel}
                variant="outline"
                onPress={() => setAskEnd(false)}
              />
              <StudioButton
                label={words.endConfirm}
                variant="danger"
                busy={r.busy}
                onPress={() => {
                  setAskEnd(false);
                  void r.end();
                }}
              />
            </TileGrid>
          }
        />
      ) : null}
      {r.ended ? (
        <Band
          title={words.ended.title}
          body={words.ended.summary
            .replace('{alerts}', String(r.ended.alerts))
            .replace('{marks}', String(r.ended.checklist_marks))}
          action={
            <StudioButton
              label={words.ended.logbook}
              variant="outline"
              glyph="go"
              onPress={() => router.push('/flights' as Href)}
            />
          }
        />
      ) : null}
    </>
  );

  const tiles = (columns: number) => (
    <TileGrid columns={columns}>
      <WindTile live={live} liveAge={sinceLive} words={words} locale={locale} />
      <LightTile live={live} sinceLive={sinceLive} words={words} />
      <FrequencyTile live={live} words={words} />
      <DataTile
        live={live}
        liveAge={sinceLive}
        trafficAge={trafficAge}
        online={r.online}
        words={words}
      />
    </TileGrid>
  );

  const map = located ? (
    <LiveMap
      lat={live?.lat as number}
      lon={live?.lon as number}
      zones={r.zones}
      aircraft={r.traffic?.aircraft ?? []}
      alerted={alerted}
      label={words.map.label}
      words={{
        loading: words.map.loading,
        unavailable: words.map.unavailable,
        recenter: words.map.recenter,
        caveat: words.map.caveat,
        trafficScope: words.map.trafficScope,
      }}
      scopeKm={r.traffic?.radius_km ?? null}
    />
  ) : (
    <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', padding: space.lg }}>
      <Text style={[type.caption, { color: colors.mutedForeground, textAlign: 'center' }]}>
        {words.noCoords}
      </Text>
    </View>
  );

  const mapFrame = (height: number | null) => (
    <View
      style={{
        ...(height === null ? { flex: 1 } : { height }),
        alignSelf: 'stretch',
        borderWidth: border.regular,
        borderColor: colors.border,
        borderRadius: 10,
        overflow: 'hidden',
        backgroundColor: colors.muted,
      }}
    >
      {map}
    </View>
  );

  const typing = r.ask.phase.kind === 'typing';
  // «Compartir con la tripulación» (migration 0160): only with the tower open (a
  // session) and an answer the API named. `shared` is read from the LOG, so my other
  // device's share shows here too. Nothing is spoken.
  const answerId = r.ask.phase.kind === 'answer' ? r.ask.phase.answer.message_id || null : null;
  const answerShare: AnswerShare | null =
    r.tower.open && answerId
      ? {
          status: sharedAnswerOf(r.tower.messages, answerId)
            ? 'shared'
            : shareTry?.id === answerId && shareTry.sending
              ? 'sending'
              : 'idle',
          problem: shareTry?.id === answerId ? shareTry.problem : null,
          onShare: () => {
            setShareTry({ id: answerId, sending: true, problem: null });
            void r.tower.share(answerId).then((outcome) =>
              setShareTry({
                id: answerId,
                sending: false,
                problem: outcome.ok
                  ? null
                  : outcome.reason === 'offline'
                    ? words.tower.sendOffline
                    : (outcome.detail ?? words.tower.shareFailed),
              }),
            );
          },
        }
      : null;
  const answer = (
    <AnswerPanel
      share={answerShare}
      phase={r.ask.phase}
      words={words}
      upgradable={r.voiceStatus?.assistant_upgradable ?? true}
      onClose={r.ask.close}
      onSubmit={r.ask.submit}
      onReplay={r.ask.replay}
      onSupport={() => router.push('/studio/soporte' as Href)}
    />
  );

  const askButton = (
    <AskButton
      phase={r.ask.phase}
      mode={r.ask.mode}
      words={words}
      onBegin={r.ask.begin}
      onRelease={r.ask.release}
    />
  );

  const secondary = (
    <TileGrid columns={2}>
      <StudioButton label={words.ask.repeat} variant="outline" onPress={r.repeat} />
      <StudioButton
        label={r.muted ? words.ask.unmute : words.ask.mute}
        variant="outline"
        onPress={r.toggleMute}
      />
    </TileGrid>
  );

  const towerPanel = (layout: 'sheet' | 'column' | 'inline') => (
    <TowerPanel tower={r.tower} words={words} now={r.now} layout={layout} />
  );
  const statusTabs = (
    <StatusTowerTabs
      value={statusTab}
      unread={r.tower.unread}
      words={words}
      onChange={setStatusTab}
    />
  );

  const sessionAction = r.running ? (
    <StudioButton label={words.end} variant="outline" onPress={() => setAskEnd(true)} />
  ) : (
    <StudioButton label={words.start} busy={r.busy} onPress={() => void r.start()} />
  );

  const brief = r.brief ? (
    <Text style={[type.caption, { color: colors.mutedForeground }]}>
      {words.briefTitle.replace('{clock}', clock(r.brief.at))}
    </Text>
  ) : null;

  const keepOpen = r.running ? (
    <Text style={[type.caption, { color: colors.mutedForeground }]}>
      {[
        words.keepOpen,
        r.packageBytes !== null
          ? words.data.packageSaved.replace('{size}', sizeShort(r.packageBytes, locale))
          : null,
      ]
        .filter(Boolean)
        .join(' ')}
    </Text>
  ) : (
    <Text style={[type.caption, { color: colors.mutedForeground }]}>{words.data.packageNone}</Text>
  );

  const kitLines = kitLinesOf(r.checklist?.phases ?? []);
  const checklist = (maxItems: number | null, grow: boolean) => (
    <>
      <ChecklistBlock
        checklist={r.checklist}
        phase={phase}
        onPhase={r.setPhase}
        onTick={(item) => void r.tick(item)}
        words={words}
        maxItems={maxItems}
        grow={grow}
        onScan={() => {
          setScanOpen(true);
          void r.refreshKit();
        }}
      />
      <KitScanner
        visible={scanOpen}
        lines={kitLines}
        words={words}
        online={r.online}
        markHere={r.markHere}
        lookupPiece={r.lookupPiece}
        onClose={() => setScanOpen(false)}
      />
    </>
  );

  // The site filmed before take-off (#370): a summary row that opens a sheet in the
  // landscape command post (the column must not scroll), the whole card elsewhere.
  const siteVideo = (compact: boolean) =>
    r.ended ? null : (
      <PreflightVideoCard
        shootId={id ?? ''}
        sessionId={r.running && r.session ? r.session.id : null}
        checklist={r.checklist}
        onTick={(item) => void r.tick(item)}
        compact={compact}
        fixture={videoFixture}
        pushed={r.socketVideos}
        socketLive={r.socket.state === 'open'}
      />
    );

  // The shoot's name on its own (two lines at most at a tablet's width) and the place
  // on a smaller line under it; the session chip rides in the kicker so the name keeps
  // the width.
  const title = (withChip: boolean) => (
    <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: space.sm }}>
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
          {`${words.kicker} · ${words.experimental}`}
        </Text>
        {withChip ? chip : null}
      </View>
      <Text numberOfLines={2} style={[type.heading, { color: colors.foreground }]}>
        {shoot ? shoot.title : words.kicker}
      </Text>
      {shoot?.place ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{shoot.place}</Text>
      ) : null}
      {fixture ? null : (
        <ConnectionLine
          state={r.socket.state}
          online={r.online}
          watchers={r.socket.watchers}
          words={words}
          wide={form.isTablet}
        />
      )}
    </View>
  );

  // ---- TABLET -----------------------------------------------------------------------
  if (form.isTablet) {
    const landscape = form.orientation === 'landscape';
    const topBar = (
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          gap: space.lg,
          paddingHorizontal: space.lg,
          paddingVertical: space.sm,
          borderBottomWidth: border.hairline,
          borderBottomColor: colors.border,
        }}
      >
        <StudioButton label={words.back} glyph="back" variant="outline" onPress={goBack} />
        {title(true)}
        <View style={{ width: 220 }}>{sessionAction}</View>
      </View>
    );
    const voiceBar = (
      <View style={{ gap: space.sm, alignSelf: 'stretch' }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.lg }}>
          <View style={{ flex: 1, gap: 2 }}>
            {voiceLineView}
            {brief}
          </View>
          <View style={{ width: 300 }}>{askButton}</View>
        </View>
        {voiceSettingsView}
        {secondary}
      </View>
    );
    if (landscape) {
      const column = Math.min(480, Math.round(form.width * 0.4));
      return (
        <KeyboardAvoidingView
          behavior={Platform.OS === 'ios' ? 'padding' : undefined}
          style={{ flex: 1 }}
        >
          <SafeAreaView
            edges={['top', 'left', 'right', 'bottom']}
            style={{ flex: 1, backgroundColor: colors.background }}
          >
            {topBar}
            <View style={{ flex: 1, flexDirection: 'row', gap: space.lg, padding: space.lg }}>
              {typing ? (
                // Typing a question: the keyboard takes half the screen, so the left
                // half is the question alone until it is sent or closed.
                <View style={{ flex: 1, gap: space.md }}>{answer}</View>
              ) : (
                <View style={{ flex: 1, gap: space.md }}>
                  {/* The bands (offline, back from background, end, ended) sit over the
                    map so the status column keeps its height and never scrolls. */}
                  {bands}
                  <View style={{ flex: 1 }}>
                    {mapFrame(null)}
                    <View
                      style={{
                        position: 'absolute',
                        left: space.md,
                        right: space.md,
                        bottom: space.xxl,
                      }}
                    >
                      {answer}
                    </View>
                  </View>
                  {trafficNone}
                  {voiceBar}
                  {keepOpen}
                </View>
              )}
              <View style={{ width: column, gap: space.sm }}>
                <AlertCard
                  queue={r.queue}
                  words={words}
                  locale={locale}
                  apiLocale={account?.preferred_language ?? null}
                  compact
                />
                {statusTabs}
                {statusTab === 'tower' ? (
                  towerPanel('column')
                ) : (
                  <>
                    {tiles(2)}
                    {siteVideo(true)}
                    {checklist(3, true)}
                  </>
                )}
              </View>
            </View>
          </SafeAreaView>
        </KeyboardAvoidingView>
      );
    }
    return (
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={{ flex: 1 }}
      >
        <SafeAreaView
          edges={['top', 'left', 'right', 'bottom']}
          style={{ flex: 1, backgroundColor: colors.background }}
        >
          {topBar}
          <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
            <View>
              {mapFrame(Math.round(form.height * 0.38))}
              <View
                style={{ position: 'absolute', left: space.md, right: space.md, bottom: space.xxl }}
              >
                {answer}
              </View>
            </View>
            {trafficNone}
            {voiceBar}
            {bands}
            <AlertCard
              queue={r.queue}
              words={words}
              locale={locale}
              apiLocale={account?.preferred_language ?? null}
            />
            {statusTabs}
            {statusTab === 'tower' ? (
              towerPanel('inline')
            ) : (
              <>
                {tiles(2)}
                {siteVideo(false)}
                {checklist(null, false)}
              </>
            )}
            {keepOpen}
          </ScrollView>
        </SafeAreaView>
      </KeyboardAvoidingView>
    );
  }

  // ---- PHONE ------------------------------------------------------------------------
  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      style={{ flex: 1 }}
    >
      <SafeAreaView
        edges={['top', 'left', 'right']}
        style={{ flex: 1, backgroundColor: colors.background }}
      >
        <View
          style={{
            flexDirection: 'row',
            alignItems: 'center',
            gap: space.md,
            paddingHorizontal: space.lg,
            paddingVertical: space.sm,
            borderBottomWidth: border.hairline,
            borderBottomColor: colors.border,
          }}
        >
          <StudioButton label={words.back} glyph="back" variant="quiet" onPress={goBack} />
          <View style={{ flex: 1 }} />
          {chip}
        </View>
        <ScrollView contentContainerStyle={{ padding: space.lg, gap: space.md }}>
          {title(false)}
          {mapFrame(form.orientation === 'landscape' ? 180 : 210)}
          {trafficNone}
          {bands}
          <AlertCard
            queue={r.queue}
            words={words}
            locale={locale}
            apiLocale={account?.preferred_language ?? null}
          />
          {sessionAction}
          {tiles(2)}
          {siteVideo(false)}
          {checklist(null, false)}
          {keepOpen}
        </ScrollView>
        <SafeAreaView
          edges={['bottom']}
          style={{
            paddingHorizontal: space.lg,
            paddingTop: space.sm,
            gap: space.sm,
            borderTopWidth: border.hairline,
            borderTopColor: colors.border,
            backgroundColor: colors.background,
          }}
        >
          {answer}
          {voiceSettingsView}
          {voiceLineView}
          {askButton}
          <TileGrid columns={3}>
            <TowerButton unread={r.tower.unread} words={words} onPress={() => setTowerOpen(true)} />
            <StudioButton label={words.ask.repeat} variant="outline" onPress={r.repeat} />
            <StudioButton
              label={r.muted ? words.ask.unmute : words.ask.mute}
              variant="outline"
              onPress={r.toggleMute}
            />
          </TileGrid>
          <View style={{ height: space.xs }} />
        </SafeAreaView>
      </SafeAreaView>
      <Modal
        visible={towerOpen}
        animationType="slide"
        presentationStyle="fullScreen"
        onRequestClose={() => setTowerOpen(false)}
      >
        {/* A Modal is a new native root: the safe-area context has to start again. */}
        <SafeAreaProvider>
          <KeyboardAvoidingView
            behavior={Platform.OS === 'ios' ? 'padding' : undefined}
            style={{ flex: 1 }}
          >
            <SafeAreaView
              testID="tower-sheet"
              // With the keyboard up its own height already clears the home indicator;
              // the bottom inset on top of it was a dead strip over the keys.
              edges={keyboardShown ? ['top', 'left', 'right'] : ['top', 'left', 'right', 'bottom']}
              onStartShouldSetResponder={dismissOnBareTouch}
              style={{
                flex: 1,
                backgroundColor: colors.background,
                paddingHorizontal: space.lg,
                gap: space.sm,
              }}
            >
              <View
                style={{
                  flexDirection: 'row',
                  alignItems: 'center',
                  gap: space.md,
                  paddingVertical: space.sm,
                }}
              >
                <View style={{ flex: 1 }}>{title(true)}</View>
                <StudioButton
                  label={words.tower.close}
                  variant="outline"
                  onPress={() => setTowerOpen(false)}
                />
              </View>
              {/* The active alert rides on top of the sheet too: a call opened from
                  the chat must still be seen big. */}
              {r.queue[0]?.alert.crew ? (
                <AlertCard
                  queue={r.queue}
                  words={words}
                  locale={locale}
                  apiLocale={account?.preferred_language ?? null}
                />
              ) : null}
              {towerPanel('sheet')}
            </SafeAreaView>
          </KeyboardAvoidingView>
        </SafeAreaProvider>
      </Modal>
    </KeyboardAvoidingView>
  );
}
