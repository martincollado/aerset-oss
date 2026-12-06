// SPDX-License-Identifier: AGPL-3.0-or-later
import { Mic, Settings2 } from 'lucide-react-native';
import { Children, type ReactElement, type ReactNode, useState } from 'react';
import { Pressable, ScrollView, Text, TextInput, View } from 'react-native';
import type { Locale } from '@/i18n';
import type { LiveMessages } from '@/i18n/messages';
import { useTheme } from '@/theme/useTheme';
import { Checkbox, Icon, StudioButton } from '@/ui';
import { AskProgressView } from './AskProgress';
import type { AskPhase } from './ask';
import {
  ageShort,
  announcerFor,
  clockOf,
  countdown,
  countdownText,
  type IndicatorState,
  kitLinesOf,
  liveFrequency,
  type QueueEntry,
  type SocketState,
  splitSentence,
  toneOf,
  type VoiceSource,
  windFigure,
  windScale,
} from './core';
import {
  FLIGHT_PHASES,
  frequencyView,
  type LiveAlert,
  type LiveChecklist,
  type LiveChecklistItem,
  type LivePhase,
  type LiveWatcher,
  phaseTabs,
  phaseView,
  plainAnswer,
  type ScreenAlert,
  type ShootLive,
} from './model';

/**
 * The command post's pieces (#341). Every block FILLS the column it is put in —
 * the owner's rule «los anchos los decide el contenedor»: no card narrower than its
 * neighbour, no button that sizes itself to its word, text that wraps instead of
 * ending in «…». A tile is never alone: tiles come in a complete grid (`TileGrid`).
 */

export function fill(template: string, values: Record<string, string | number>): string {
  return Object.entries(values).reduce((s, [k, v]) => s.split(`{${k}}`).join(String(v)), template);
}

/** A served age plus the seconds since the answer arrived. */
export function plus(age: number | null | undefined, since: number | null): number | null {
  return age === null || age === undefined ? null : age + Math.max(0, since ?? 0);
}

export function ago(seconds: number | null | undefined, words: LiveMessages): string | null {
  const age = ageShort(seconds, words.units);
  return age ? fill(words.ago, { age }) : null;
}

/** `// 02 · Viento ............ hace 3 min` */
export function Numeral({ n, label, right }: { n: string; label: string; right?: string | null }) {
  const { colors, type, space } = useTheme();
  return (
    <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: space.sm }}>
      <Text style={[type.metaXs, { color: colors.mutedForeground, flexShrink: 1 }]}>
        {`// ${n} · ${label}`}
      </Text>
      {right ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground, textAlign: 'right' }]}>
          {right}
        </Text>
      ) : null}
    </View>
  );
}

/** The frame every block wears, full width of its container. */
export function Panel({
  children,
  tone,
  grow = false,
  testID,
}: {
  children: ReactNode;
  tone?: 'warn' | 'destructive' | 'ink' | null;
  grow?: boolean;
  testID?: string;
}) {
  const { colors, radius, space, border } = useTheme();
  const edge =
    tone === 'warn'
      ? colors.warn
      : tone === 'destructive'
        ? colors.destructive
        : tone === 'ink'
          ? colors.foreground
          : colors.border;
  return (
    <View
      testID={testID}
      style={{
        alignSelf: 'stretch',
        ...(grow ? { flex: 1, minHeight: 0 } : {}),
        borderWidth: border.regular,
        borderColor: edge,
        borderLeftWidth: tone ? 4 : border.regular,
        borderRadius: radius.lg,
        backgroundColor: colors.card,
        padding: space.md,
        gap: space.sm,
      }}
    >
      {children}
    </View>
  );
}

/** Tiles in rows of `columns`, every row FULL: the grid is complete or not drawn. */
export function TileGrid({ columns, children }: { columns: number; children: ReactNode }) {
  const { space } = useTheme();
  const items = Children.toArray(children) as ReactElement[];
  const rows: ReactElement[][] = [];
  for (let at = 0; at < items.length; at += columns) rows.push(items.slice(at, at + columns));
  return (
    <View style={{ gap: space.sm, alignSelf: 'stretch', flexShrink: 0 }}>
      {rows.map((row) => (
        <View
          key={`row-${String(row[0]?.key)}`}
          style={{ flexDirection: 'row', gap: space.sm, alignItems: 'stretch' }}
        >
          {row.map((cell) => (
            <View key={`cell-${String(cell.key)}`} style={{ flex: 1, minWidth: 0 }}>
              {cell}
            </View>
          ))}
        </View>
      ))}
    </View>
  );
}

export function Tile({
  n,
  label,
  right,
  children,
}: {
  n: string;
  label: string;
  right?: string | null;
  children: ReactNode;
}) {
  const { colors, radius, space, border } = useTheme();
  return (
    <View
      style={{
        flexGrow: 1,
        borderWidth: border.regular,
        borderColor: colors.border,
        borderRadius: radius.lg,
        backgroundColor: colors.card,
        padding: space.md,
        gap: space.xs,
      }}
    >
      <Numeral n={n} label={label} right={right} />
      {children}
    </View>
  );
}

// ---- 01 · the active alert ---------------------------------------------------------

/**
 * The words of an alert in the SCREEN's language. The API composes `message` in the
 * ACCOUNT's language (`user."preferredLanguage"`), and the app speaks the phone's
 * when nobody chose one — so a phone in English showed a Spanish sentence. When the
 * two differ, the sentence is composed here from `reason` + `facts` by the same
 * announcer the voice uses; a reason it does not know keeps the API's sentence.
 */
export function alertText(
  alert: LiveAlert,
  locale: 'es' | 'en',
  apiLocale: 'es' | 'en' | null,
): string {
  if (apiLocale === locale) return alert.message;
  // WRITTEN, not spoken: no opening, no «nótam», the identifier as it is.
  return announcerFor('natural').written(
    {
      reason: alert.reason ?? null,
      facts: (alert.facts ?? {}) as Record<string, unknown>,
      message: alert.message,
    },
    locale,
  );
}

export function AlertCard({
  queue,
  words,
  locale,
  apiLocale,
  compact = false,
}: {
  queue: readonly QueueEntry<ScreenAlert>[];
  words: LiveMessages;
  locale: 'es' | 'en';
  apiLocale: 'es' | 'en' | null;
  compact?: boolean;
}) {
  const { colors, type } = useTheme();
  const active = queue[0] ?? null;
  if (active?.alert.crew) {
    return (
      <CrewAlertCard
        alert={active.alert}
        more={queue.length - 1}
        words={words}
        locale={locale}
        apiLocale={apiLocale}
      />
    );
  }
  if (!active) {
    return (
      <Panel testID="live-alert-none">
        <Numeral n="01" label={words.sections.alert} />
        <Text style={[type.heading, { color: colors.foreground }]}>{words.noAlertTitle}</Text>
        {compact ? null : (
          <Text style={[type.caption, { color: colors.mutedForeground }]}>{words.noAlertBody}</Text>
        )}
      </Panel>
    );
  }
  const tone = toneOf(active.alert);
  const ink =
    tone === 'destructive' ? colors.destructive : tone === 'ink' ? colors.foreground : colors.warn;
  const { title, body } = splitSentence(alertText(active.alert, locale, apiLocale));
  const more = queue.length - 1;
  return (
    <Panel tone={tone} testID="live-alert">
      <Numeral
        n="01"
        label={`${words.sections.alert} · ${words.alertTypes[active.alert.type] ?? active.alert.type}`}
        right={ago(active.alert.facts.age_s ?? null, words)}
      />
      <Text style={[type.heading, { color: ink }]}>{title}</Text>
      {body ? <Text style={[type.caption, { color: colors.foreground }]}>{body}</Text> : null}
      {more > 0 ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
          {fill(words.queueMore, { n: more })}
        </Text>
      ) : null}
    </Panel>
  );
}

/**
 * A crew call (#372) on top of the queue: the call's WORD big («PARA»), the API's
 * sentence under it in the screen's language, and who called it from the tower —
 * name, role and the hour. Same frame and tone as any alert (`toneOf` paints a crew
 * call `--warn`): a person calling is information to act on, never «all clear».
 */
export function CrewAlertCard({
  alert,
  more,
  words,
  locale,
  apiLocale,
}: {
  alert: ScreenAlert;
  more: number;
  words: LiveMessages;
  locale: 'es' | 'en';
  apiLocale: 'es' | 'en' | null;
}) {
  const { colors, type } = useTheme();
  const crew = alert.crew;
  const t = words.tower;
  const call = (crew?.alertType ? t.calls[crew.alertType] : null) ?? words.alertTypes.crew ?? '';
  const source = fill(t.alertSource, {
    who: crew?.senderName ?? t.someone,
    role: crew ? (t.roles[crew.crewRole] ?? crew.crewRole) : '',
    clock: crew ? clockOf(crew.createdAt) : '',
  });
  return (
    <Panel tone="warn" testID="live-alert-crew">
      <Numeral n="01" label={`${words.sections.alert} · ${words.alertTypes.crew ?? t.title}`} />
      <Text
        accessibilityRole="header"
        style={[type.display, { color: colors.warn, fontSize: 40, lineHeight: 44 }]}
      >
        {call.toLocaleUpperCase(locale)}
      </Text>
      <Text style={[type.body, { color: colors.foreground }]}>
        {alertText(alert, locale, apiLocale)}
      </Text>
      <Text testID="live-alert-crew-source" style={[type.meta, { color: colors.mutedForeground }]}>
        {source}
      </Text>
      {more > 0 ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
          {fill(words.queueMore, { n: more })}
        </Text>
      ) : null}
    </Panel>
  );
}

/**
 * Glue the words of ONE reading together with no-break spaces, so a narrow tile wraps
 * BETWEEN readings («Rachas 5,7 · Medio 4,1 m/s») and never inside one («A» on one
 * line, «80 m 4,8 m/s» on the next). Measured on the iPhone 17 Pro Max capture of the
 * 0.4.0 store set (ADR-058 sweep): both of those broke mid-reading.
 */
export function keepTogether(text: string): string {
  return text.replace(/ /g, '\u00A0');
}

// ---- 02 · wind against the limit ---------------------------------------------------

export function WindTile({
  live,
  liveAge,
  words,
  locale,
}: {
  live: ShootLive | null;
  liveAge: number | null;
  words: LiveMessages;
  locale: Locale;
}) {
  const { colors, type, radius, space } = useTheme();
  const wind = live?.wind ?? null;
  const limit = wind?.gust_limit_ms ?? wind?.wind_limit_ms ?? null;
  const gusts = wind?.now?.gusts_ms ?? null;
  const bar = windScale(gusts, limit);
  const over = gusts !== null && limit !== null && gusts >= limit;
  return (
    <Tile n="02" label={words.sections.wind} right={ago(plus(wind?.age_s, liveAge), words)}>
      {wind?.available && wind.now ? (
        <>
          <Text style={[type.mono, { color: over ? colors.destructive : colors.foreground }]}>
            {`${keepTogether(`${words.wind.gusts} ${windFigure(gusts, locale)}`)} · ${keepTogether(
              `${words.wind.mean} ${windFigure(wind.now.wind_ms, locale)} ${words.wind.unit}`,
            )}`}
          </Text>
          <View
            accessible={false}
            style={{
              height: 8,
              borderRadius: radius.full,
              backgroundColor: colors.muted,
              overflow: 'hidden',
            }}
          >
            {bar.valueAt !== null ? (
              <View
                style={{
                  width: `${Math.round(bar.valueAt * 100)}%`,
                  height: 8,
                  backgroundColor: over ? colors.destructive : colors.foreground,
                }}
              />
            ) : null}
            {bar.limitAt !== null ? (
              <View
                style={{
                  position: 'absolute',
                  left: `${Math.round(bar.limitAt * 100)}%`,
                  top: 0,
                  bottom: 0,
                  width: 2,
                  backgroundColor: colors.warn,
                }}
              />
            ) : null}
          </View>
          <Text style={[type.caption, { color: colors.mutedForeground, marginTop: space.xs }]}>
            {limit !== null
              ? `${wind.own_limit ? words.wind.limitOwn : words.wind.limitGeneric} · ${keepTogether(`${windFigure(limit, locale)} ${words.wind.unit}`)}`
              : words.wind.noLimit}
            {wind.aloft_height_m && wind.now.wind_aloft_ms != null
              ? ` · ${keepTogether(
                  `${fill(words.wind.aloft, { m: wind.aloft_height_m })} ${windFigure(
                    wind.now.wind_aloft_ms,
                    locale,
                  )} ${words.wind.unit}`,
                )}`
              : ''}
          </Text>
        </>
      ) : (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {words.wind.unavailable}
        </Text>
      )}
    </Tile>
  );
}

// ---- 03 · light --------------------------------------------------------------------

export function LightTile({
  live,
  sinceLive,
  words,
}: {
  live: ShootLive | null;
  sinceLive: number;
  words: LiveMessages;
}) {
  const { colors, type } = useTheme();
  const light = live?.light ?? null;
  const left = light?.sunset ? countdown(light.sunset.in_s - sinceLive) : null;
  return (
    <Tile n="03" label={words.sections.light} right={words.sources.noaa_solar_calculator}>
      {light?.available ? (
        <>
          <Text
            style={[type.mono, { color: light.after_civil_dusk ? colors.warn : colors.foreground }]}
          >
            {light.after_civil_dusk
              ? words.light.afterDusk
              : left
                ? `${words.light.sunsetIn} ${countdownText(left, words.units)}`
                : words.light.sunsetPassed}
          </Text>
          <Text style={[type.caption, { color: colors.mutedForeground }]}>
            {[
              light.sunset ? keepTogether(`${words.light.sunset} ${light.sunset.clock}`) : null,
              light.civil_dusk
                ? keepTogether(`${words.light.civilDusk} ${light.civil_dusk.clock}`)
                : null,
            ]
              .filter(Boolean)
              .join(' · ')}
          </Text>
        </>
      ) : (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {words.light.unavailable}
        </Text>
      )}
    </Tile>
  );
}

// ---- 04 · frequencies --------------------------------------------------------------

export function FrequencyTile({ live, words }: { live: ShootLive | null; words: LiveMessages }) {
  const { colors, type } = useTheme();
  const view = frequencyView(live);
  return (
    <Tile n="04" label={words.sections.frequencies} right={view.icao}>
      {view.rows.length > 0 ? (
        <>
          {view.rows.map((row) => (
            <View
              key={`${row.label}-${row.value}`}
              style={{ flexDirection: 'row', justifyContent: 'space-between', gap: 8 }}
            >
              <Text style={[type.monoSmall, { color: colors.mutedForeground }]}>{row.label}</Text>
              <Text style={[type.mono, { color: colors.foreground }]} selectable>
                {liveFrequency(row.value)}
              </Text>
            </View>
          ))}
          <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
            {words.frequencies.provenance}
          </Text>
        </>
      ) : (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {words.frequencies.none}
        </Text>
      )}
    </Tile>
  );
}

// ---- 05 · data and their ages ------------------------------------------------------

export function DataTile({
  live,
  liveAge,
  trafficAge,
  online,
  words,
}: {
  live: ShootLive | null;
  liveAge: number;
  trafficAge: number | null;
  online: boolean;
  words: LiveMessages;
}) {
  const { colors, type } = useTheme();
  const source = (key: string) => live?.sources.find((s) => s.source === key) ?? null;
  const rows: { label: string; value: string; bad: boolean }[] = [
    {
      label: words.data.traffic,
      value: online ? (ago(trafficAge, words) ?? words.data.unavailable) : words.data.offline,
      bad: !online,
    },
    ...(
      [
        ['weather', words.data.weather],
        ['notam', words.data.notam],
        ['kp', words.data.kp],
      ] as const
    ).map(([key, label]) => {
      const s = source(key);
      const age = s?.available ? plus(s.age_s, liveAge) : null;
      return {
        label,
        value: s?.available ? (ago(age, words) ?? words.data.unavailable) : words.data.unavailable,
        bad: !s?.available || Boolean(s?.stale),
      };
    }),
  ];
  return (
    <Tile
      n="05"
      label={words.sections.data}
      right={online ? words.data.online : words.data.offline}
    >
      {rows.map((row) => (
        <View
          key={row.label}
          style={{ flexDirection: 'row', justifyContent: 'space-between', gap: 8 }}
        >
          <Text style={[type.monoSmall, { color: colors.mutedForeground }]}>{row.label}</Text>
          <Text style={[type.monoSmall, { color: row.bad ? colors.warn : colors.foreground }]}>
            {row.value}
          </Text>
        </View>
      ))}
    </Tile>
  );
}

// ---- 06 · the checklist by phase ---------------------------------------------------

export function ChecklistBlock({
  checklist,
  phase,
  onPhase,
  onTick,
  words,
  maxItems,
  grow = false,
  onScan,
}: {
  checklist: LiveChecklist | null;
  phase: LivePhase;
  onPhase(p: LivePhase): void;
  onTick(item: LiveChecklistItem): void;
  words: LiveMessages;
  maxItems: number | null;
  grow?: boolean;
  /** #371: «Escanear equipo», offered when the shoot has kit lines. */
  onScan?: (() => void) | null;
}) {
  const { colors, type, radius, space, border } = useTheme();
  const view = phaseView(checklist, phase);
  const tabs = phaseTabs(checklist);
  const kit = kitLinesOf(checklist?.phases ?? []);
  const total = view.items.length;
  // A window that keeps the NEXT item in sight: the two done before it, then forward.
  const nextAt = view.next ? view.items.indexOf(view.next) : total;
  const startAt = maxItems === null ? 0 : Math.max(0, Math.min(nextAt - 1, total - maxItems));
  const shown = maxItems === null ? view.items : view.items.slice(startAt, startAt + maxItems);
  const hidden = total - shown.length;
  return (
    <Panel grow={grow} testID="live-checklist">
      <Numeral
        n="06"
        label={words.sections.checklist}
        right={total > 0 ? fill(words.checklist.done, { done: view.ticked, total }) : null}
      />
      <View style={{ flexDirection: 'row', gap: space.xs }} accessibilityRole="tablist">
        {tabs.map((p) => {
          const on = p === phase;
          return (
            <Pressable
              key={p}
              accessibilityRole="tab"
              accessibilityState={{ selected: on }}
              onPress={() => onPhase(p)}
              style={{ flex: 1 }}
            >
              <View
                style={{
                  minHeight: 36,
                  justifyContent: 'center',
                  alignItems: 'center',
                  paddingHorizontal: space.xs,
                  borderRadius: radius.md,
                  borderWidth: border.regular,
                  borderColor: on ? colors.foreground : colors.border,
                  backgroundColor: on ? colors.foreground : colors.background,
                }}
              >
                <Text
                  style={[
                    type.metaXs,
                    { color: on ? colors.background : colors.foreground, textAlign: 'center' },
                  ]}
                >
                  {words.checklist.phases[p] ?? p}
                </Text>
              </View>
            </Pressable>
          );
        })}
      </View>
      {checklist === null || checklist.total === 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {words.checklist.none}
        </Text>
      ) : total === 0 ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {words.checklist.phaseEmpty}
        </Text>
      ) : (
        <View style={{ gap: 2 }}>
          {view.next === null ? (
            <Text style={[type.metaXs, { color: colors.foreground }]}>
              {words.checklist.phaseDone}
            </Text>
          ) : null}
          {shown.map((item) => (
            <Pressable
              key={item.id}
              accessibilityRole="checkbox"
              accessibilityState={{ checked: item.state === 'DONE' }}
              accessibilityLabel={item.label}
              accessibilityHint={words.checklist.tickLabel}
              onPress={() => onTick(item)}
              style={({ pressed }) => ({ opacity: pressed ? 0.6 : 1 })}
            >
              <View
                style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm, minHeight: 40 }}
              >
                <Checkbox checked={item.state === 'DONE'} />
                <Text
                  style={[
                    type.body,
                    {
                      flex: 1,
                      color: item.state === 'DONE' ? colors.mutedForeground : colors.foreground,
                      textDecorationLine: item.state === 'DONE' ? 'line-through' : 'none',
                    },
                  ]}
                >
                  {item.label}
                </Text>
              </View>
            </Pressable>
          ))}
          {hidden > 0 ? (
            <Text style={[type.metaXs, { color: colors.mutedForeground }]}>
              {fill(words.checklist.more, { n: hidden })}
            </Text>
          ) : null}
        </View>
      )}
      {onScan && kit.length > 0 ? (
        <StudioButton
          label={fill(words.scan.open, {
            here: kit.filter((l) => l.state === 'DONE').length,
            total: kit.length,
          })}
          variant="outline"
          onPress={onScan}
        />
      ) : null}
    </Panel>
  );
}

export const PHASES_IN_ORDER = FLIGHT_PHASES;

// ---- the voice line and «Preguntar» ------------------------------------------------

/** «Voz premium» / «Voz del sistema · sin conexión»: WHO speaks, always. */
export function sourceLine(source: VoiceSource, words: LiveMessages): string {
  const v = words.voice;
  if (source.source === 'premium') return v.premiumVoice;
  if (source.why === null) return v.systemVoice;
  return fill(v.sourceWhy, { voice: v.systemVoice, why: v.why[source.why] });
}

export function voiceLine(
  indicator: IndicatorState,
  words: LiveMessages,
  nextIn: number | null,
  reportEvery: number,
  source: VoiceSource,
): { title: string; detail: string; source: string } {
  const v = words.voice;
  const who = sourceLine(source, words);
  switch (indicator) {
    case 'muted':
      return { title: v.muted, detail: v.mutedDetail, source: who };
    case 'landed':
      return { title: v.landed, detail: v.landedDetail, source: who };
    case 'waiting':
      return { title: v.waiting, detail: v.waitingDetail, source: who };
    case 'briefing':
      return { title: v.briefing, detail: '', source: who };
    default:
      return {
        title: v.active,
        detail:
          reportEvery === 0 ? v.briefOff : nextIn !== null ? fill(v.nextIn, { n: nextIn }) : '',
        source: who,
      };
  }
}

export function VoiceLine({
  title,
  detail,
  source,
  on,
  onPress,
  label,
}: {
  title: string;
  detail: string;
  /** Who speaks: «Voz premium» or «Voz del sistema · sin minutos…». Never empty. */
  source: string;
  on: boolean;
  /** Opens the voice settings (the gender and «Probar la voz»). */
  onPress?: () => void;
  label?: string;
}) {
  const { colors, type, space } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      disabled={!onPress}
      accessibilityRole={onPress ? 'button' : 'text'}
      accessibilityLabel={[title, source, detail, label].filter(Boolean).join('. ')}
      style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm, minHeight: 44 }}
    >
      <View
        style={{
          width: 10,
          height: 10,
          borderRadius: 5,
          backgroundColor: on ? colors.foreground : 'transparent',
          borderWidth: 2,
          borderColor: on ? colors.foreground : colors.mutedForeground,
        }}
      />
      <View style={{ flex: 1 }}>
        <Text style={[type.meta, { color: colors.foreground }]}>{title}</Text>
        <Text testID="voice-source" style={[type.caption, { color: colors.foreground }]}>
          {source}
        </Text>
        {detail ? (
          <Text style={[type.caption, { color: colors.mutedForeground }]}>{detail}</Text>
        ) : null}
      </View>
      {onPress ? <Icon icon={Settings2} size={18} tone="muted" /> : null}
    </Pressable>
  );
}

/**
 * The voice settings of the app: «Voz: masculina / femenina» and «Probar la voz» —
 * the owner's decision is that the pilot chooses the GENDER (and the language, from
 * the account) and nothing else; which voice is ours. Saved as the PERSON's
 * preference (`PUT /v1/live/voice/preferences`), so it follows the pilot to the web.
 */
export function VoiceSettingsPanel({
  gender,
  words,
  note,
  onPick,
  onTest,
  onClose,
}: {
  gender: 'm' | 'f';
  words: LiveMessages;
  note: string | null;
  onPick(gender: 'm' | 'f'): void;
  onTest(): void;
  onClose(): void;
}) {
  const { colors, type, space } = useTheme();
  const v = words.voice;
  return (
    <Panel tone="ink" testID="voice-settings">
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
        <Text style={[type.heading, { color: colors.foreground, flex: 1 }]}>{v.settingsTitle}</Text>
        <StudioButton label={v.close} variant="quiet" onPress={onClose} />
      </View>
      <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{`// ${v.gender}`}</Text>
      <TileGrid columns={2}>
        {(['m', 'f'] as const).map((g) => (
          <StudioButton
            key={g}
            label={v.genders[g]}
            variant={gender === g ? 'default' : 'outline'}
            onPress={() => onPick(g)}
          />
        ))}
      </TileGrid>
      <Text style={[type.caption, { color: colors.mutedForeground }]}>{v.genderNote}</Text>
      <StudioButton label={v.test} variant="outline" onPress={onTest} />
      <Text style={[type.caption, { color: colors.mutedForeground }]}>{v.testNote}</Text>
      {note ? (
        <Text accessibilityRole="alert" style={[type.caption, { color: colors.foreground }]}>
          {note}
        </Text>
      ) : null}
    </Panel>
  );
}

/**
 * «Preguntar»: the one big control. Premium is HOLD to talk (press in starts the
 * recording, release sends it); text and no-quota are a tap. It is a Pressable and
 * not a `StudioButton` because a hold has two edges a button does not have.
 */
export function AskButton({
  phase,
  mode,
  words,
  onBegin,
  onRelease,
}: {
  phase: AskPhase;
  mode: 'premium' | 'browser' | 'text' | 'no_quota';
  words: LiveMessages;
  onBegin(): void;
  onRelease(): void;
}) {
  const { colors, type, radius, space } = useTheme();
  const listening = phase.kind === 'listening';
  const thinking = phase.kind === 'thinking';
  const hold = mode === 'premium' || mode === 'browser';
  const hint = listening
    ? words.ask.releaseHint
    : mode === 'no_quota'
      ? words.ask.noQuotaHint
      : hold
        ? words.ask.holdHint
        : words.ask.tapHint;
  return (
    <Pressable
      testID="live-ask"
      accessibilityRole="button"
      accessibilityLabel={words.ask.label}
      accessibilityHint={hint}
      accessibilityState={{ busy: thinking }}
      disabled={thinking}
      {...(hold ? { onPressIn: onBegin, onPressOut: onRelease } : { onPress: onBegin })}
      style={({ pressed }) => ({
        alignSelf: 'stretch',
        minHeight: 60,
        borderRadius: radius.lg,
        backgroundColor: listening
          ? colors.destructive
          : pressed
            ? colors.primary
            : colors.foreground,
        paddingHorizontal: space.lg,
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'center',
        gap: space.md,
        opacity: thinking ? 0.7 : 1,
      })}
    >
      <Icon icon={Mic} size={20} tone="inverse" />
      <View style={{ flexShrink: 1 }}>
        <Text style={[type.button, { color: colors.background, fontSize: 15 }]}>
          {listening ? words.ask.listening : thinking ? words.ask.thinking : words.ask.idle}
        </Text>
        <Text style={[type.caption, { color: colors.background, opacity: 0.8 }]}>{hint}</Text>
      </View>
    </Pressable>
  );
}

/**
 * «Compartir con la tripulación» (migration 0160): the answer is the asker's until they
 * share it. `null` = no button (no open session, no answer id). `shared` is read from
 * the tower's log, so a share made on my other device shows here too.
 */
export type AnswerShare = {
  status: 'idle' | 'sending' | 'shared';
  problem: string | null;
  onShare(): void;
};

/** The answer of «Preguntar», over the map (tablet) or above the action bar (phone). */
export function AnswerPanel({
  phase,
  words,
  upgradable,
  onClose,
  onSubmit,
  onReplay,
  onSupport,
  share = null,
}: {
  phase: AskPhase;
  words: LiveMessages;
  upgradable: boolean;
  onClose(): void;
  onSubmit(text: string): void;
  onReplay(): void;
  onSupport(): void;
  share?: AnswerShare | null;
}) {
  const { colors, type, radius, space, border } = useTheme();
  const [text, setText] = useState('');
  if (phase.kind === 'idle') return null;
  const a = words.answer;
  let body: ReactNode = null;
  if (phase.kind === 'listening') {
    body = <Text style={[type.heading, { color: colors.foreground }]}>{a.speakNow}</Text>;
  } else if (phase.kind === 'thinking') {
    // What is being done NOW, as the stream tells it (`AskProgress.tsx`).
    body = <AskProgressView progress={phase.progress} words={words} />;
  } else if (phase.kind === 'typing') {
    body = (
      <>
        <Text style={[type.meta, { color: colors.mutedForeground }]}>{a.typing}</Text>
        <TextInput
          testID="live-ask-input"
          value={text}
          onChangeText={setText}
          placeholder={a.placeholder}
          placeholderTextColor={colors.mutedForeground}
          autoFocus
          multiline
          returnKeyType="send"
          blurOnSubmit
          onSubmitEditing={() => onSubmit(text)}
          style={[
            type.body,
            {
              alignSelf: 'stretch',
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
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{a.typingWhy}</Text>
        <StudioButton label={a.send} onPress={() => onSubmit(text)} disabled={!text.trim()} />
      </>
    );
  } else if (phase.kind === 'answer') {
    body = (
      <>
        <ScrollView style={{ maxHeight: 220 }} contentContainerStyle={{ gap: space.sm }}>
          <Text style={[type.caption, { color: colors.mutedForeground }]}>
            {phase.answer.question}
          </Text>
          <Text style={[type.body, { color: colors.foreground }]} selectable>
            {plainAnswer(phase.answer.answer)}
          </Text>
        </ScrollView>
        {phase.answer.truncated ? (
          <Text style={[type.caption, { color: colors.warn }]}>{a.truncated}</Text>
        ) : null}
        {phase.interrupted ? (
          <Text style={[type.caption, { color: colors.warn }]}>
            {fill(a.interrupted, {
              type: (words.alertTypes[phase.interrupted] ?? phase.interrupted).toLowerCase(),
            })}
          </Text>
        ) : null}
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{a.advisory}</Text>
        <StudioButton label={a.replay} variant="outline" onPress={onReplay} />
        {share ? (
          <>
            <StudioButton
              label={
                share.status === 'shared'
                  ? a.shared
                  : share.status === 'sending'
                    ? a.sharing
                    : a.share
              }
              variant="outline"
              onPress={share.onShare}
              disabled={share.status !== 'idle'}
            />
            {share.status === 'shared' ? null : (
              <Text
                style={[
                  type.caption,
                  { color: share.problem ? colors.destructive : colors.mutedForeground },
                ]}
              >
                {share.problem ?? a.shareHint}
              </Text>
            )}
          </>
        ) : null}
      </>
    );
  } else if (phase.kind === 'no_quota') {
    body = (
      <>
        <Text style={[type.heading, { color: colors.foreground }]}>{a.noQuota}</Text>
        <Text style={[type.caption, { color: colors.mutedForeground }]}>
          {upgradable ? a.noQuotaBody : a.noQuotaTop}
        </Text>
        {/* A cap is said, never sold (App Store 3.1.1, Google Play payments):
            no way to a plan. Support only at the very top, where there is no
            plan above and «escríbenos» is the honest next step. */}
        {upgradable ? null : (
          <StudioButton label={a.support} variant="outline" glyph="go" onPress={onSupport} />
        )}
      </>
    );
  } else {
    const message =
      phase.reason === 'no_microphone'
        ? a.noMicrophone
        : phase.reason === 'mic_unavailable'
          ? a.micUnavailable
          : phase.reason === 'nothing_heard'
            ? a.nothingHeard
            : phase.reason === 'offline'
              ? a.offline
              : (phase.detail ?? a.failed);
    body = <Text style={[type.body, { color: colors.foreground }]}>{message}</Text>;
  }
  return (
    <View
      testID="live-answer"
      style={{
        alignSelf: 'stretch',
        borderWidth: border.regular,
        borderColor: colors.foreground,
        borderRadius: radius.lg,
        backgroundColor: colors.background,
        padding: space.md,
        gap: space.sm,
        shadowColor: '#000',
        shadowOpacity: 0.15,
        shadowRadius: 12,
        shadowOffset: { width: 0, height: 4 },
        elevation: 6,
      }}
    >
      <Text style={[type.meta, { color: colors.mutedForeground }]}>{`// ${a.title}`}</Text>
      {body}
      <StudioButton label={a.close} variant="quiet" onPress={onClose} />
    </View>
  );
}

/** A full-width band: offline, back from the background, a refused mark. */
export function Band({
  title,
  body,
  tone = 'ink',
  action,
}: {
  title: string;
  body?: string | null;
  tone?: 'ink' | 'warn';
  action?: ReactNode;
}) {
  const { colors, type, radius, space, border } = useTheme();
  return (
    <View
      testID="live-band"
      accessibilityRole="alert"
      style={{
        alignSelf: 'stretch',
        borderWidth: border.regular,
        borderColor: tone === 'warn' ? colors.warn : colors.foreground,
        borderLeftWidth: 4,
        borderRadius: radius.lg,
        backgroundColor: colors.card,
        padding: space.md,
        gap: space.xs,
      }}
    >
      <Text style={[type.body, { color: colors.foreground }]}>{title}</Text>
      {body ? <Text style={[type.caption, { color: colors.mutedForeground }]}>{body}</Text> : null}
      {action}
    </View>
  );
}

/** The words of the presence line: «Tú · tableta», «Ana · web (en segundo plano)». */
export function watcherNames(watchers: readonly LiveWatcher[], words: LiveMessages): string[] {
  const w = words.connection;
  return watchers.map((watcher) => {
    const who = watcher.me ? w.you : (watcher.user_name ?? '—');
    const device = w.devices[watcher.device as keyof typeof w.devices] ?? watcher.device;
    return `${who} · ${device}${watcher.visible ? '' : ` (${w.hidden})`}`;
  });
}

/**
 * Where the live connection stands (ADR-059) and who else has the screen open.
 * «En directo»: the WebSocket is up and everything is pushed. «Respaldo»: it is down
 * and the screen polls until it is back. Offline altogether is the band, not this.
 * Ink and a warning tone, never green: a connection is not a verdict on the sky (#223).
 */
export function ConnectionLine({
  state,
  online,
  watchers,
  words,
  wide,
}: {
  state: SocketState;
  online: boolean;
  watchers: readonly LiveWatcher[];
  words: LiveMessages;
  /** The tablet names who is watching; the phone counts them. */
  wide: boolean;
}) {
  const { colors, space, type } = useTheme();
  if (!online || state === 'closed') return null;
  const live = state === 'open';
  const w = words.connection;
  const label = live ? w.live : state === 'connecting' ? w.connecting : w.fallback;
  const names = watcherNames(watchers, words);
  const count =
    live && watchers.length > 1
      ? fill(w.watching, { n: watchers.length })
      : live && watchers.length === 1
        ? w.watchingOne
        : null;
  return (
    <View
      testID="live-connection"
      accessible
      accessibilityLabel={[
        label,
        count,
        names.length ? `${w.watchersLabel}: ${names.join(', ')}` : null,
      ]
        .filter(Boolean)
        .join('. ')}
      style={{ flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: space.xs }}
    >
      <View
        style={{
          width: 8,
          height: 8,
          borderRadius: 4,
          backgroundColor: live ? colors.foreground : colors.warn,
        }}
      />
      <Text style={[type.metaXs, { color: live ? colors.foreground : colors.warn }]}>{label}</Text>
      {count ? (
        <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{`· ${count}`}</Text>
      ) : null}
      {wide && live && names.length > 1 ? (
        <Text style={[type.caption, { color: colors.mutedForeground, flexShrink: 1 }]}>
          {`(${names.join(' · ')})`}
        </Text>
      ) : null}
    </View>
  );
}
