// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from 'react';
import { ActivityIndicator, Text, View } from 'react-native';
import type { LiveMessages } from '@/i18n/messages';
import { useTheme } from '@/theme/useTheme';
import { type AskProgress, currentStep, elapsedSeconds, progressRows, took } from './core';

/**
 * «Rodando» on the phone: what «Preguntar» is doing NOW, while the answer is being
 * made — the web's `AskProgressCard.tsx`, from the same stream and the same reducer
 * (`packages/live-core/ask-progress.ts`). The owner, 2026-10-01: «que por streaming
 * te diga qué está haciendo en ese momento como lo hace el asistente».
 *
 * The headline names the step under way and the stopwatch counts in whole seconds
 * (the studio assistant's own format, `activity-core.ts`), the CLIENT's clock; the
 * list ticks each step that ended. Painted, never spoken: in flight a voice saying
 * «consultando la meteo» is noise. Ticks in ink-grey, never green — the card is
 * neutral, a voice is not a condition of the flight.
 */
export function AskProgressView({
  progress,
  words,
}: {
  progress: AskProgress | null;
  words: LiveMessages;
}) {
  const { colors, type, space } = useTheme();
  const a = words.answer;
  const [now, setNow] = useState(() => Date.now());
  const startedAt = progress?.startedAt ?? null;
  useEffect(() => {
    if (startedAt === null) return;
    setNow(Date.now());
    const tick = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(tick);
  }, [startedAt]);
  const rows = progress ? progressRows(progress) : [];
  const step = progress ? currentStep(progress) : 'thinking';
  const heard = progress?.heard ?? null;
  return (
    <View style={{ gap: space.sm }} testID="live-ask-progress">
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}>
        <ActivityIndicator size="small" color={colors.foreground} />
        <Text
          accessibilityRole="text"
          accessibilityLiveRegion="polite"
          style={[type.heading, { color: colors.foreground, flex: 1, minWidth: 0 }]}
        >
          {a.steps[step]}
        </Text>
        {startedAt !== null ? (
          <Text
            accessibilityLabel={`${a.elapsedLabel}: ${elapsedSeconds(Math.max(0, now - startedAt))}`}
            style={[type.meta, { color: colors.mutedForeground, fontVariant: ['tabular-nums'] }]}
          >
            {elapsedSeconds(Math.max(0, now - startedAt))}
          </Text>
        ) : null}
      </View>
      {heard ? (
        <Text style={[type.caption, { color: colors.mutedForeground }]}>{heard}</Text>
      ) : null}
      {progress?.answer ? (
        <Text style={[type.body, { color: colors.foreground }]}>{progress.answer}</Text>
      ) : null}
      {rows.length ? (
        <View style={{ gap: space.xs }}>
          {rows.map((row) => (
            <View
              key={row.id}
              style={{ flexDirection: 'row', alignItems: 'center', gap: space.sm }}
              testID={`live-ask-step-${row.key}-${row.state}`}
            >
              {row.state === 'running' ? (
                <ActivityIndicator size="small" color={colors.mutedForeground} />
              ) : (
                <Text
                  accessibilityElementsHidden
                  importantForAccessibility="no"
                  style={[
                    type.body,
                    { color: colors.mutedForeground, width: 20, textAlign: 'center' },
                  ]}
                >
                  {row.state === 'failed' ? '✕' : '✓'}
                </Text>
              )}
              <Text
                style={[
                  type.body,
                  {
                    flex: 1,
                    minWidth: 0,
                    color: row.state === 'running' ? colors.foreground : colors.mutedForeground,
                  },
                ]}
              >
                {a.steps[row.key]}
                {row.state === 'failed' ? ` · ${a.stepFailed}` : ''}
              </Text>
              {row.ms > 0 ? (
                <Text style={[type.metaXs, { color: colors.mutedForeground }]}>{took(row.ms)}</Text>
              ) : null}
            </View>
          ))}
        </View>
      ) : null}
      <Text style={[type.caption, { color: colors.mutedForeground }]}>{a.thinkingBody}</Text>
    </View>
  );
}
