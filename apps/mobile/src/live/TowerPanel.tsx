// SPDX-License-Identifier: AGPL-3.0-or-later
import * as Haptics from 'expo-haptics';
import { Check, Mic, Navigation2, Play, Square, TriangleAlert } from 'lucide-react-native';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import {
  AccessibilityInfo,
  ActivityIndicator,
  type GestureResponderEvent,
  Keyboard,
  Platform,
  Pressable,
  ScrollView,
  Text,
  TextInput,
  View,
} from 'react-native';
import type { LiveMessages } from '@/i18n/messages';
import type { Palette } from '@/theme/tokens';
import { useTheme } from '@/theme/useTheme';
import { Icon, StudioButton } from '@/ui';
import { dismissOnBareTouch, useKeyboardShown } from '@/ui/keyboard';
import { mix } from '@/ui/StudioButton';
import {
  type CallPresses,
  type CallStatus,
  callGroupStatus,
  callKey,
  callStatus,
  clockOf,
  nextPruneIn,
  pressBegin,
  pressDone,
  pressPrune,
  SHARED_ANSWER_KIND,
  toolStepKey,
  transcriptState,
} from './core';
import { CREW_CALLS, type CrewCallType, SECTORS, type Sector, type TowerMessage } from './model';
import { fill, Numeral, Panel, TileGrid } from './parts';
import type { TalkPhase, Tower } from './useTower';

/**
 * «Rodando»'s TOWER (#372) as a panel: who is here, the seven calls, the log, a line
 * to type and a button to talk. It FILLS the container it is put in — a full-screen
 * sheet on a phone, the right column of a tablet in landscape, a block under the map
 * in portrait — and decides nothing: `useTower` holds the behaviour.
 *
 * Two sentences are permanent, because they are what a person on the field must
 * not assume: this does not replace the aeronautical radio or ATC, and a locked phone
 * receives nothing (there are no VoIP alerts). Nothing here reads as «all clear»
 * (#223): a quiet log is just quiet.
 */

/** How far (pt) a finger may slide off the talk button before releasing cancels. */
const SECTOR_DEGREES: Record<Sector, number> = {
  n: 0,
  ne: 45,
  e: 90,
  se: 135,
  s: 180,
  sw: 225,
  w: 270,
  nw: 315,
};

const SLIDE_OFF_SLOP = 24;

export type TowerLayout = 'sheet' | 'column' | 'inline';

/** «0:12» — a note's length. */
export function noteDuration(ms: number | null | undefined): string {
  const total = Math.max(0, Math.round((ms ?? 0) / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`;
}

/** The transcript line of a voice note, in the screen's words. */
export function transcriptLine(
  m: TowerMessage,
  now: number,
  words: LiveMessages,
  reason: string | null,
): string {
  const note = words.tower.note;
  switch (transcriptState(m, now)) {
    case 'done':
      return `«${m.transcript ?? ''}»`;
    case 'empty':
      return note.empty;
    case 'pending':
      return note.pending;
    case 'failed':
      return note.failed;
    default:
      return (reason ? note.none[reason] : null) ?? note.none.other ?? '';
  }
}

/** «Ana · Observadora · 17:42», or «Ana · Piloto · tú · 17:42» for my own. */
function senderLine(m: TowerMessage, words: LiveMessages): string {
  const t = words.tower;
  return [
    m.sender_name ?? t.someone,
    t.roles[m.crew_role] ?? m.crew_role,
    m.by_me ? t.you : null,
    clockOf(m.created_at),
  ]
    .filter(Boolean)
    .join(' · ');
}

/** The tools a shared answer consulted, as nouns («la normativa»), once each, in order. */
export function consultedLine(
  consulted: readonly string[] | null | undefined,
  sources: LiveMessages['tower']['sharedAnswer']['sources'],
): string | null {
  if (!consulted?.length) return null;
  const words: string[] = [];
  for (const name of consulted) {
    const word = sources[toolStepKey(name)];
    if (!words.includes(word)) words.push(word);
  }
  return words.join(' · ');
}

export function TowerPanel({
  tower,
  words,
  now,
  layout,
}: {
  tower: Tower;
  words: LiveMessages;
  now: number;
  layout: TowerLayout;
}) {
  const { colors, type, space } = useTheme();
  const t = words.tower;
  const keyboardShown = useKeyboardShown();
  // Only the CHAT line turns the sheet into a chat: the «other call» field lives inside
  // the calls grid, and hiding the grid under it would close its own keyboard.
  const [composing, setComposing] = useState(false);

  const lines = (
    <View style={{ gap: 2 }}>
      <Text testID="tower-not-radio" style={[type.caption, { color: colors.foreground }]}>
        {t.notRadio}
      </Text>
      <Text testID="tower-foreground" style={[type.caption, { color: colors.mutedForeground }]}>
        {t.foregroundOnly}
      </Text>
    </View>
  );

  if (!tower.open) {
    return (
      <Panel testID="tower-closed">
        <Numeral n="07" label={t.title} />
        <Text style={[type.heading, { color: colors.foreground }]}>{t.closedTitle}</Text>
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{t.closedBody}</Text>
        {lines}
      </Panel>
    );
  }

  // Typing on a phone the sheet becomes a chat: the calls, the talk button and the two
  // sentences step aside so the log sits right above the line to type, newest first so
  // the last messages stay in sight; they come back the moment the keyboard goes. The
  // line to type keeps its place in the tree, so it keeps its focus and its text.
  const typing = layout === 'sheet' && keyboardShown && composing;
  const bottom = (
    <View style={{ gap: space.sm }}>
      <Composer tower={tower} words={words} onFocusChange={setComposing} />
      {typing ? null : <TalkButton tower={tower} words={words} now={now} />}
      {typing ? null : lines}
    </View>
  );

  if (layout === 'inline') {
    return (
      <View testID="tower-panel" style={{ alignSelf: 'stretch', gap: space.sm }}>
        <TowerHeader tower={tower} words={words} />
        <CallGrid tower={tower} words={words} />
        <TowerLog tower={tower} words={words} now={now} scroll />
        {bottom}
      </View>
    );
  }
  // A sheet scrolls the header with the rest; a tablet column keeps who-is-here in
  // sight. Both pin the line to type and the button to talk at the bottom. Dragging
  // the log, or touching anything that is not a control, closes the keyboard.
  return (
    <View
      testID="tower-panel"
      onStartShouldSetResponder={dismissOnBareTouch}
      style={{ alignSelf: 'stretch', flex: 1, minHeight: 0, gap: space.sm }}
    >
      {layout === 'column' ? <TowerHeader tower={tower} words={words} /> : null}
      <ScrollView
        testID={typing ? 'tower-typing-log' : undefined}
        style={{ flex: 1 }}
        contentContainerStyle={{ gap: space.sm }}
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode={Platform.OS === 'ios' ? 'interactive' : 'on-drag'}
      >
        {typing ? (
          <Pressable accessible={false} onPress={Keyboard.dismiss}>
            <TowerLog tower={tower} words={words} now={now} scroll={false} />
          </Pressable>
        ) : (
          <>
            {layout === 'sheet' ? <TowerHeader tower={tower} words={words} /> : null}
            <CallGrid tower={tower} words={words} />
            <TowerLog tower={tower} words={words} now={now} scroll={false} />
          </>
        )}
      </ScrollView>
      {bottom}
    </View>
  );
}

// ---- who is here and how we are connected ---------------------------------------------

function TowerHeader({ tower, words }: { tower: Tower; words: LiveMessages }) {
  const { colors, type, space, radius, border } = useTheme();
  const t = words.tower;
  const live = tower.connection === 'live';
  const hint = t.connectionHint[tower.connection] ?? null;
  const others = tower.presence.filter((p) => !p.me);
  return (
    <Panel testID="tower-header">
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
        <Text style={[type.heading, { color: colors.foreground, flex: 1 }]}>{t.title}</Text>
        <View
          testID="tower-connection"
          accessible
          accessibilityLabel={t.connection[tower.connection] ?? tower.connection}
          style={{ flexDirection: 'row', alignItems: 'center', gap: space.xs }}
        >
          <View
            style={{
              width: 10,
              height: 10,
              borderRadius: 5,
              backgroundColor: live ? colors.foreground : 'transparent',
              borderWidth: 2,
              borderColor: tower.connection === 'off' ? colors.warn : colors.foreground,
            }}
          />
          <Text style={[type.meta, { color: colors.foreground }]}>
            {t.connection[tower.connection] ?? tower.connection}
          </Text>
        </View>
      </View>
      {hint ? <Text style={[type.caption, { color: colors.mutedForeground }]}>{hint}</Text> : null}
      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{`// ${t.here}`}</Text>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: space.xs }}>
        {tower.presence.map((p) => (
          <View
            key={`${p.user_name ?? '?'}-${p.crew_role}-${p.since}`}
            style={{
              borderWidth: border.regular,
              borderColor: p.me ? colors.foreground : colors.border,
              borderRadius: radius.full,
              paddingHorizontal: space.sm,
              paddingVertical: 2,
            }}
          >
            <Text style={[type.caption, { color: colors.foreground }]}>
              {[
                p.user_name ?? words.tower.someone,
                words.tower.roles[p.crew_role] ?? p.crew_role,
                p.me ? words.tower.you : null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </Text>
          </View>
        ))}
      </View>
      {others.length === 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{t.nobodyElse}</Text>
      ) : null}
    </Panel>
  );
}

// ---- the seven calls --------------------------------------------------------------------

/**
 * The paint of ONE call, at rest and under the thumb. Exported, like `lookFor`, because
 * a render test cannot reach `Pressable`'s pressed half. The pressed fill used to be
 * `primary`, which IS the ink of the four ink calls — so a tap changed nothing on the
 * button and the only visible reaction was the whole grid dimming (build 7). Now the
 * thumb lightens the button it is on, in both palettes, and nothing else.
 */
export function callLook(
  call: CrewCallType,
  colors: Palette,
): { fill: string; pressedFill: string; ink: string } {
  // «Para» and «Aterriza» in the warm colour: the two that ask the hand to act now.
  const urgent = call === 'stop' || call === 'land';
  const fill = urgent ? colors.destructive : colors.foreground;
  return { fill, pressedFill: mix(fill, colors.background, 0.7), ink: colors.background };
}

function CallButton({
  call,
  words,
  status,
  onPress,
}: {
  call: CrewCallType;
  words: LiveMessages;
  /** Only the call that was tapped is ever not `idle` (`callStatus`). */
  status: CallStatus;
  onPress(): void;
}) {
  const { colors, type, radius, space } = useTheme();
  const t = words.tower;
  const label = t.calls[call] ?? call;
  const look = callLook(call, colors);
  const sending = status === 'sending';
  const sent = status === 'sent';
  return (
    <Pressable
      testID={`tower-call-${call}`}
      accessibilityRole="button"
      accessibilityLabel={fill(t.callLabel, { call: label })}
      accessibilityHint={t.callHints[call]}
      accessibilityState={{ disabled: sending, busy: sending }}
      // Only the call in flight refuses a second tap: the others stay live.
      disabled={sending}
      onPress={onPress}
      style={({ pressed }) => ({
        minHeight: 64,
        borderRadius: radius.lg,
        backgroundColor: pressed ? look.pressedFill : look.fill,
        transform: [{ scale: pressed ? 0.97 : 1 }],
        paddingHorizontal: space.md,
        paddingVertical: space.sm,
        justifyContent: 'center',
      })}
    >
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
        <Icon icon={sent ? Check : TriangleAlert} size={18} tone="inverse" />
        <View style={{ flexShrink: 1 }}>
          <Text style={[type.button, { color: look.ink, fontSize: 16, lineHeight: 20 }]}>
            {label}
          </Text>
          {sending ? (
            <View
              testID={`tower-call-${call}-sending`}
              style={{ flexDirection: 'row', alignItems: 'center', gap: space.xs }}
            >
              <ActivityIndicator size="small" color={look.ink} />
              <Text style={[type.caption, { color: look.ink }]}>{t.callSending}</Text>
            </View>
          ) : sent ? (
            <Text
              testID={`tower-call-${call}-sent`}
              style={[type.caption, { color: look.ink, fontWeight: '600' }]}
            >
              {t.callSent}
            </Text>
          ) : (
            <Text style={[type.caption, { color: look.ink, opacity: 0.85 }]}>
              {t.callHints[call]}
            </Text>
          )}
        </View>
      </View>
    </Pressable>
  );
}

function CallGrid({ tower, words }: { tower: Tower; words: LiveMessages }) {
  const { colors, type, space, radius, border } = useTheme();
  const t = words.tower;
  const [picking, setPicking] = useState<'none' | 'sector' | 'custom'>('none');
  const [text, setText] = useState('');
  // PER CALL, never one flag for the grid: a shared «busy» dimmed every call at once
  // and read as «I pressed them all» (build 7).
  const [presses, setPresses] = useState<CallPresses>({});
  const [error, setError] = useState<string | null>(null);

  // Each «Enviado» goes back to rest on its own after its moment.
  useEffect(() => {
    const wait = nextPruneIn(presses, Date.now());
    if (wait === null) return;
    const id = setTimeout(() => setPresses((p) => pressPrune(p, Date.now())), wait + 20);
    return () => clearTimeout(id);
  }, [presses]);

  const send = async (key: string, label: string, body: Parameters<Tower['send']>[0]) => {
    if (presses[key]?.phase === 'sending') return;
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium).catch(() => undefined);
    setPresses((p) => pressBegin(p, key, Date.now()));
    setError(null);
    const r = await tower.send(body);
    setPresses((p) => pressDone(p, key, r.ok, Date.now()));
    if (r.ok) {
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => undefined);
      AccessibilityInfo.announceForAccessibility(fill(t.callSentA11y, { call: label }));
      setPicking((was) => (key.startsWith('traffic') || key === 'custom' ? 'none' : was));
      if (key === 'custom') setText('');
      return;
    }
    setError(r.reason === 'offline' ? t.sendOffline : (r.detail ?? t.sendFailed));
  };

  const press = (call: CrewCallType) => {
    if (call === 'traffic') {
      setPicking((p) => (p === 'sector' ? 'none' : 'sector'));
      return;
    }
    if (call === 'custom') {
      setPicking((p) => (p === 'custom' ? 'none' : 'custom'));
      return;
    }
    void send(call, t.calls[call] ?? call, { kind: 'alert', alert_type: call });
  };
  const now = Date.now();
  const statusOf = (call: CrewCallType): CallStatus =>
    call === 'traffic'
      ? callGroupStatus(Object.values(presses), 'traffic', now)
      : callStatus(presses[callKey(call)] ?? null, callKey(call), now);

  return (
    <Panel testID="tower-calls">
      <Numeral n="07" label={`${t.title} · ${t.sections.calls}`} />
      <TileGrid columns={2}>
        {CREW_CALLS.map((call) => (
          <CallButton
            key={call}
            call={call}
            words={words}
            status={statusOf(call)}
            onPress={() => press(call)}
          />
        ))}
      </TileGrid>
      {picking === 'sector' ? (
        <View testID="tower-sector-picker" style={{ gap: space.sm }}>
          <Text style={[type.meta, { color: colors.foreground }]}>{t.sectorTitle}</Text>
          <TileGrid columns={4}>
            {SECTORS.map((sector: Sector) => {
              const key = callKey('traffic', sector);
              const sending = callStatus(presses[key] ?? null, key, now) === 'sending';
              const label = `${t.calls.traffic} · ${t.sectorsLong[sector] ?? sector}`;
              return (
                <Pressable
                  key={sector}
                  testID={`tower-sector-${sector}`}
                  accessibilityRole="button"
                  accessibilityLabel={label}
                  accessibilityState={{ disabled: sending, busy: sending }}
                  disabled={sending}
                  onPress={() =>
                    void send(key, label, { kind: 'alert', alert_type: 'traffic', sector })
                  }
                  style={({ pressed }) => ({
                    minHeight: 52,
                    borderRadius: radius.md,
                    backgroundColor: pressed
                      ? mix(colors.foreground, colors.background, 0.7)
                      : colors.foreground,
                    transform: [{ scale: pressed ? 0.95 : 1 }],
                    alignItems: 'center',
                    justifyContent: 'center',
                  })}
                >
                  <View style={{ transform: [{ rotate: `${SECTOR_DEGREES[sector]}deg` }] }}>
                    <Icon icon={Navigation2} size={14} tone="inverse" />
                  </View>
                  {sending ? (
                    <ActivityIndicator size="small" color={colors.background} />
                  ) : (
                    <Text style={[type.button, { color: colors.background, fontSize: 16 }]}>
                      {t.sectors[sector] ?? sector}
                    </Text>
                  )}
                </Pressable>
              );
            })}
          </TileGrid>
          <StudioButton label={t.cancel} variant="outline" onPress={() => setPicking('none')} />
        </View>
      ) : null}
      {picking === 'custom' ? (
        <View testID="tower-custom" style={{ gap: space.sm }}>
          <TextInput
            testID="tower-custom-input"
            value={text}
            onChangeText={setText}
            maxLength={tower.limits.custom}
            placeholder={t.customPlaceholder}
            placeholderTextColor={colors.mutedForeground}
            accessibilityLabel={t.calls.custom}
            autoFocus
            returnKeyType="send"
            onSubmitEditing={() => {
              if (text.trim())
                void send('custom', t.calls.custom ?? 'custom', {
                  kind: 'alert',
                  alert_type: 'custom',
                  text: text.trim(),
                });
            }}
            style={[
              type.body,
              {
                minHeight: 48,
                color: colors.foreground,
                borderWidth: border.regular,
                borderColor: colors.controlBorder,
                backgroundColor: colors.control,
                borderRadius: radius.md,
                padding: space.sm,
              },
            ]}
          />
          <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
            {fill(t.count, { n: text.length, max: tower.limits.custom })}
          </Text>
          <TileGrid columns={2}>
            <StudioButton label={t.cancel} variant="outline" onPress={() => setPicking('none')} />
            <StudioButton
              label={t.sendCall}
              busy={presses.custom?.phase === 'sending'}
              disabled={!text.trim()}
              onPress={() =>
                void send('custom', t.calls.custom ?? 'custom', {
                  kind: 'alert',
                  alert_type: 'custom',
                  text: text.trim(),
                })
              }
            />
          </TileGrid>
        </View>
      ) : null}
      {error ? (
        <Text accessibilityRole="alert" style={[type.caption, { color: colors.warn }]}>
          {error}
        </Text>
      ) : null}
    </Panel>
  );
}

// ---- the log ----------------------------------------------------------------------------

function LogRow({
  m,
  tower,
  words,
  now,
}: {
  m: TowerMessage;
  tower: Tower;
  words: LiveMessages;
  now: number;
}) {
  const { colors, type, space, radius, border } = useTheme();
  const t = words.tower;
  const meta = (
    <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{senderLine(m, words)}</Text>
  );
  if (m.kind === 'alert') {
    const word = (m.alert_type ? t.calls[m.alert_type] : null) ?? words.alertTypes.crew ?? '';
    return (
      <View
        testID={`tower-row-${m.id}`}
        style={{
          borderLeftWidth: 4,
          borderLeftColor: colors.warn,
          paddingLeft: space.sm,
          gap: 2,
        }}
      >
        {meta}
        <Text style={[type.heading, { color: colors.warn }]}>{word.toUpperCase()}</Text>
        {m.message ? (
          <Text style={[type.caption, { color: colors.foreground }]}>{m.message}</Text>
        ) : null}
      </View>
    );
  }
  if (m.kind === SHARED_ANSWER_KIND) {
    // A «Preguntar» answer SHARED by its asker (migration 0160): who, the question, the
    // assistant's words and its rule (#223). A neutral row: shown, never spoken.
    const s = t.sharedAnswer;
    const by = m.by_me ? s.byYou : fill(s.by, { who: m.sender_name ?? t.someone });
    const consulted = consultedLine(m.consulted, s.sources);
    const foot = [
      consulted ? fill(s.consulted, { list: consulted }) : null,
      m.answered_at ? fill(s.answeredAt, { clock: clockOf(m.answered_at) }) : null,
    ]
      .filter(Boolean)
      .join(' · ');
    return (
      <View
        testID={`tower-row-${m.id}`}
        style={{
          gap: 4,
          borderWidth: border.hairline,
          borderColor: colors.border,
          borderRadius: radius.md,
          padding: space.sm,
        }}
      >
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
          {`${s.kicker} · ${by} · ${clockOf(m.created_at)}`}
        </Text>
        {m.question ? (
          <Text style={[type.caption, { color: colors.mutedForeground }]}>{m.question}</Text>
        ) : null}
        <Text style={[type.body, { color: colors.foreground }]} selectable>
          {m.answer ?? m.text ?? ''}
        </Text>
        {foot ? <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{foot}</Text> : null}
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{s.advisory}</Text>
      </View>
    );
  }
  if (m.kind === 'voice') {
    const error = tower.noteErrors[m.id];
    const expired = !m.audio_available || error === 'expired';
    const playing = tower.playing === m.id;
    const duration = noteDuration(m.audio_ms);
    return (
      <View testID={`tower-row-${m.id}`} style={{ gap: 2 }}>
        {meta}
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
          {expired ? null : (
            <Pressable
              testID={`tower-play-${m.id}`}
              accessibilityRole="button"
              accessibilityLabel={`${playing ? t.note.stop : t.note.play}. ${fill(t.note.label, {
                who: m.sender_name ?? t.someone,
                duration,
              })}`}
              onPress={() => (playing ? tower.stopPlaying() : tower.play(m.id))}
              style={({ pressed }) => ({
                width: 44,
                height: 44,
                borderRadius: radius.full,
                backgroundColor: pressed ? colors.primary : colors.foreground,
                alignItems: 'center',
                justifyContent: 'center',
              })}
            >
              <Icon icon={playing ? Square : Play} size={18} tone="inverse" />
            </Pressable>
          )}
          <Text style={[type.mono, { color: colors.foreground }]}>{duration}</Text>
          <View style={{ flex: 1 }}>
            <Text
              testID={`tower-transcript-${m.id}`}
              style={[type.caption, { color: colors.foreground }]}
            >
              {transcriptLine(m, now, words, tower.transcriptionReason)}
            </Text>
            {expired ? (
              <Text style={[type.caption, { color: colors.mutedForeground }]}>
                {fill(t.note.expired, { days: tower.limits.retentionDays })}
              </Text>
            ) : null}
            {error === 'failed' ? (
              <Text style={[type.caption, { color: colors.warn }]}>{t.note.playFailed}</Text>
            ) : null}
          </View>
        </View>
      </View>
    );
  }
  return (
    <View
      testID={`tower-row-${m.id}`}
      style={{
        gap: 2,
        ...(m.by_me
          ? {
              borderWidth: border.hairline,
              borderColor: colors.border,
              borderRadius: radius.md,
              padding: space.xs,
            }
          : {}),
      }}
    >
      {meta}
      <Text style={[type.body, { color: colors.foreground }]} selectable>
        {m.text ?? ''}
      </Text>
    </View>
  );
}

/**
 * The log, NEWEST FIRST, right under the calls: a person who opens the tower to see
 * what was just said finds it without scrolling, and the grid of calls stays where
 * the thumb expects it. Inline (a tablet in portrait) it scrolls inside its own frame;
 * in a sheet or a column the frame around it scrolls.
 */
function TowerLog({
  tower,
  words,
  now,
  scroll,
}: {
  tower: Tower;
  words: LiveMessages;
  now: number;
  scroll: boolean;
}) {
  const { colors, type, space } = useTheme();
  const rows = [...tower.messages]
    .reverse()
    .map((m) => <LogRow key={m.id} m={m} tower={tower} words={words} now={now} />);
  return (
    <Panel testID="tower-log">
      <Numeral n="07" label={`${words.tower.title} · ${words.tower.sections.log}`} />
      {rows.length === 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{words.tower.empty}</Text>
      ) : scroll ? (
        <ScrollView
          style={{ maxHeight: 420 }}
          contentContainerStyle={{ gap: space.md }}
          nestedScrollEnabled
        >
          {rows}
        </ScrollView>
      ) : (
        <View style={{ gap: space.md }}>{rows}</View>
      )}
    </Panel>
  );
}

// ---- typing and talking -----------------------------------------------------------------

function Composer({
  tower,
  words,
  onFocusChange,
}: {
  tower: Tower;
  words: LiveMessages;
  onFocusChange?(focused: boolean): void;
}) {
  const { colors, type, space, radius, border } = useTheme();
  const t = words.tower;
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async () => {
    const body = text.trim();
    if (!body) return;
    setBusy(true);
    setError(null);
    const r = await tower.send({ kind: 'text', text: body });
    setBusy(false);
    if (r.ok) setText('');
    else setError(r.reason === 'offline' ? t.sendOffline : (r.detail ?? t.sendFailed));
  };
  return (
    <View testID="tower-composer" style={{ gap: space.xs }}>
      <View style={{ flexDirection: 'row', gap: space.sm, alignItems: 'stretch' }}>
        <TextInput
          testID="tower-composer-input"
          value={text}
          onChangeText={setText}
          maxLength={tower.limits.text}
          placeholder={t.composerPlaceholder}
          placeholderTextColor={colors.mutedForeground}
          accessibilityLabel={t.composerLabel}
          onFocus={() => onFocusChange?.(true)}
          onBlur={() => onFocusChange?.(false)}
          multiline
          style={[
            type.body,
            {
              flex: 1,
              minHeight: 48,
              maxHeight: 120,
              color: colors.foreground,
              borderWidth: border.regular,
              borderColor: colors.controlBorder,
              backgroundColor: colors.control,
              borderRadius: radius.md,
              padding: space.sm,
            },
          ]}
        />
        <View style={{ width: 110 }}>
          <StudioButton
            label={t.send}
            variant="outline"
            busy={busy}
            disabled={!text.trim()}
            onPress={() => void send()}
          />
        </View>
      </View>
      {text.length > tower.limits.text * 0.8 ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
          {fill(t.count, { n: text.length, max: tower.limits.text })}
        </Text>
      ) : null}
      {error ? (
        <Text accessibilityRole="alert" style={[type.caption, { color: colors.warn }]}>
          {error}
        </Text>
      ) : null}
    </View>
  );
}

/** Seconds left of a recording that began at `since`, against the API's ceiling. */
export function secondsLeft(since: number, now: number, ceilingMs: number): number {
  return Math.max(0, Math.ceil((ceilingMs - Math.max(0, now - since)) / 1000));
}

function talkText(talk: TalkPhase, words: LiveMessages, left: number): ReactNode {
  const t = words.tower;
  if (talk.kind === 'recording') {
    if (talk.outside) return t.talk.releaseToCancel;
    // The countdown starts when the microphone REALLY records, never before.
    return talk.ready ? fill(t.talk.recording, { s: left }) : t.talk.opening;
  }
  if (talk.kind === 'sending') return t.talk.sending;
  return t.talk.idle;
}

/**
 * Push-to-talk: press in records, release ON the button sends, release OFF it (more
 * than `SLIDE_OFF_SLOP` away) drops it. Raw responder events and not a `Pressable`:
 * a `Pressable` says nothing when the finger lifts outside it, which is exactly the
 * cancel gesture. The responder is kept (`onResponderTerminationRequest`) so the
 * sheet does not scroll away under a held finger. A screen reader cannot hold, so
 * its «activate» toggles: once to start, again to send.
 */
function TalkButton({ tower, words, now }: { tower: Tower; words: LiveMessages; now: number }) {
  const { colors, type, radius, space } = useTheme();
  const t = words.tower;
  const origin = useRef<{ x: number; y: number } | null>(null);
  const size = useRef({ w: 0, h: 0 });
  const talk = tower.talk;
  const recording = talk.kind === 'recording';
  const left =
    recording && talk.ready
      ? secondsLeft(talk.since, Math.max(now, talk.since), tower.limits.noteMs)
      : Math.round(tower.limits.noteMs / 1000);

  const inside = (e: GestureResponderEvent) => {
    const o = origin.current;
    if (!o) return true;
    const { pageX, pageY } = e.nativeEvent;
    return (
      pageX >= o.x - SLIDE_OFF_SLOP &&
      pageX <= o.x + size.current.w + SLIDE_OFF_SLOP &&
      pageY >= o.y - SLIDE_OFF_SLOP &&
      pageY <= o.y + size.current.h + SLIDE_OFF_SLOP
    );
  };

  const error =
    talk.kind === 'error' ? (talk.detail ?? t.talkErrors[talk.reason] ?? t.sendFailed) : null;

  return (
    <View style={{ gap: space.xs }}>
      <View
        testID="tower-talk"
        accessible
        accessibilityRole="button"
        accessibilityLabel={t.talk.label}
        accessibilityHint={t.talk.a11yHint}
        accessibilityState={{ busy: talk.kind === 'sending' }}
        accessibilityActions={[{ name: 'activate' }]}
        onAccessibilityAction={() => (recording ? tower.endTalk() : tower.beginTalk())}
        onLayout={(e) => {
          size.current = { w: e.nativeEvent.layout.width, h: e.nativeEvent.layout.height };
        }}
        onStartShouldSetResponder={() => talk.kind !== 'sending'}
        onResponderTerminationRequest={() => false}
        onResponderGrant={(e) => {
          const { pageX, pageY, locationX, locationY } = e.nativeEvent;
          origin.current = { x: pageX - locationX, y: pageY - locationY };
          tower.clearTalkError();
          tower.beginTalk();
        }}
        onResponderMove={(e) => tower.setTalkOutside(!inside(e))}
        onResponderRelease={(e) => (inside(e) ? tower.endTalk() : tower.cancelTalk())}
        onResponderTerminate={() => tower.cancelTalk()}
        style={{
          alignSelf: 'stretch',
          minHeight: 64,
          borderRadius: radius.lg,
          backgroundColor: recording
            ? talk.outside
              ? colors.mutedForeground
              : colors.destructive
            : colors.foreground,
          paddingHorizontal: space.lg,
          flexDirection: 'row',
          alignItems: 'center',
          justifyContent: 'center',
          gap: space.md,
          opacity: talk.kind === 'sending' ? 0.7 : 1,
        }}
      >
        <View
          pointerEvents="none"
          style={{ flexDirection: 'row', alignItems: 'center', gap: space.md }}
        >
          <Icon icon={Mic} size={20} tone="inverse" />
          <View style={{ flexShrink: 1 }}>
            <Text style={[type.button, { color: colors.background, fontSize: 15, lineHeight: 20 }]}>
              {talkText(talk, words, left)}
            </Text>
            <Text style={[type.caption, { color: colors.background, opacity: 0.85 }]}>
              {recording && !talk.outside
                ? t.talk.releaseToSend
                : fill(t.talk.hint, { s: Math.round(tower.limits.noteMs / 1000) })}
            </Text>
          </View>
        </View>
      </View>
      {error ? (
        <Text accessibilityRole="alert" style={[type.caption, { color: colors.warn }]}>
          {error}
        </Text>
      ) : null}
    </View>
  );
}

/**
 * «Torre» with its unread count, for the phone's bottom bar. A real button (filled
 * when something is unread), never a word that looks like text.
 */
export function TowerButton({
  unread,
  words,
  onPress,
}: {
  unread: number;
  words: LiveMessages;
  onPress(): void;
}) {
  const { colors, type, radius, space, border } = useTheme();
  const t = words.tower;
  const lit = unread > 0;
  return (
    <Pressable
      testID="tower-open"
      accessibilityRole="button"
      accessibilityLabel={
        lit ? `${t.buttonLabel}. ${fill(t.unread, { n: unread })}` : t.buttonLabel
      }
      onPress={onPress}
      style={({ pressed }) => ({
        minHeight: 44,
        borderRadius: radius.md,
        borderWidth: border.regular,
        borderColor: colors.foreground,
        backgroundColor: pressed ? colors.primary : lit ? colors.foreground : colors.background,
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'center',
        gap: space.xs,
        paddingHorizontal: space.sm,
      })}
    >
      <Text style={[type.button, { color: lit ? colors.background : colors.foreground }]}>
        {t.button}
      </Text>
      {lit ? (
        <View
          testID="tower-unread"
          style={{
            minWidth: 20,
            height: 20,
            borderRadius: 10,
            backgroundColor: colors.destructive,
            alignItems: 'center',
            justifyContent: 'center',
            paddingHorizontal: 4,
          }}
        >
          <Text style={[type.metaXs, { color: colors.background, fontSize: 11 }]}>
            {unread > 99 ? '99+' : String(unread)}
          </Text>
        </View>
      ) : null}
    </Pressable>
  );
}

/**
 * «Estado | Torre» for a tablet's status column: two tabs, the tower one with its
 * unread count. A segmented control, the checklist's phase tabs' shape.
 */
export function StatusTowerTabs({
  value,
  unread,
  words,
  onChange,
}: {
  value: 'status' | 'tower';
  unread: number;
  words: LiveMessages;
  onChange(v: 'status' | 'tower'): void;
}) {
  const { colors, type, radius, space, border } = useTheme();
  const t = words.tower;
  return (
    <View
      accessibilityRole="tablist"
      style={{ flexDirection: 'row', gap: space.xs, alignSelf: 'stretch' }}
    >
      {(['status', 'tower'] as const).map((tab) => {
        const on = tab === value;
        const label = tab === 'tower' && unread > 0 ? `${t.tabs.tower} · ${unread}` : t.tabs[tab];
        return (
          <Pressable
            key={tab}
            testID={`tab-${tab}`}
            accessibilityRole="tab"
            accessibilityState={{ selected: on }}
            accessibilityLabel={
              tab === 'tower' && unread > 0
                ? `${t.tabs.tower}. ${fill(t.unread, { n: unread })}`
                : t.tabs[tab]
            }
            onPress={() => onChange(tab)}
            style={{ flex: 1 }}
          >
            <View
              style={{
                minHeight: 44,
                justifyContent: 'center',
                alignItems: 'center',
                borderRadius: radius.md,
                borderWidth: border.regular,
                borderColor: on ? colors.foreground : colors.border,
                backgroundColor: on ? colors.foreground : colors.background,
              }}
            >
              <Text style={[type.button, { color: on ? colors.background : colors.foreground }]}>
                {label}
              </Text>
            </View>
          </Pressable>
        );
      })}
    </View>
  );
}
